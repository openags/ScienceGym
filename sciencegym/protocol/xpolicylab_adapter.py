"""XPolicyLab-compatible WebSocket Client/Server evaluation protocol for ScienceGym.

Implements the dependency-isolated O(N + M) policy evaluation pattern pioneered by
XPolicyLab / RoboDojo (arXiv:2608.09892, arXiv:2607.04434):
  - Policy Server runs inside the model's own environment (VLA, LLM, or Memory Agent).
  - Environment Client runs inside MuJoCo or Isaac Sim.
  - Lifecycle messages: HELLO, PREPARE_CASE, RESET, INFER, TRIAL_END, HEARTBEAT, CLOSE.
  - Framing: MessagePack (with NumPy ndarray encoding) when available, JSON fallback otherwise.
"""
from __future__ import annotations

import asyncio
import base64
import json
from abc import ABC, abstractmethod
from typing import Any

import numpy as np

PROTOCOL_VERSION = 'sciencegym-xpolicylab-1.0'


def _encode_payload(obj: Any) -> Any:
    if isinstance(obj, np.ndarray):
        return {
            '__ndarray__': True,
            'dtype': str(obj.dtype),
            'shape': list(obj.shape),
            'b64': base64.b64encode(np.ascontiguousarray(obj).tobytes()).decode('ascii'),
        }
    if isinstance(obj, dict):
        return {str(k): _encode_payload(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_encode_payload(v) for v in obj]
    if isinstance(obj, (np.floating,)):
        return float(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    return obj


def _decode_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        if obj.get('__ndarray__'):
            raw = base64.b64decode(obj['b64'])
            return np.frombuffer(raw, dtype=np.dtype(obj['dtype'])).reshape(tuple(obj['shape'])).copy()
        return {k: _decode_payload(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decode_payload(v) for v in obj]
    return obj


def serialize_message(msg: dict[str, Any], *, use_msgpack: bool = True) -> bytes | str:
    encoded = _encode_payload(msg)
    if use_msgpack:
        try:
            import msgpack

            return msgpack.packb(encoded, use_bin_type=True)
        except Exception:
            pass
    return json.dumps(encoded)


def deserialize_message(raw: bytes | str) -> dict[str, Any]:
    if isinstance(raw, (bytes, bytearray)):
        try:
            import msgpack

            return _decode_payload(msgpack.unpackb(raw, raw=False))
        except Exception:
            return _decode_payload(json.loads(raw.decode('utf-8')))
    return _decode_payload(json.loads(raw))


class BasePolicyAdapter(ABC):
    """Minimal XPolicyLab-style policy adapter contract (O(N+M) integration)."""

    policy_name: str = 'unnamed_policy'
    action_mode: str = 'skill'  # 'skill' | 'low_level'

    def prepare_case(self, case_meta: dict[str, Any]) -> None:
        pass

    @abstractmethod
    def reset(self) -> None:
        ...

    @abstractmethod
    def update_obs(self, obs: dict[str, Any]) -> None:
        ...

    @abstractmethod
    def get_action(self) -> dict[str, Any] | list[float]:
        ...

    def trial_end(self, summary: dict[str, Any]) -> None:
        pass


class PolicyServer:
    """Async WebSocket Policy Server hosting any BasePolicyAdapter in its own process/venv."""

    def __init__(self, adapter: BasePolicyAdapter, *, host: str = '127.0.0.1', port: int = 0, use_msgpack: bool = True):
        self.adapter = adapter
        self.host = host
        self.port = port
        self.use_msgpack = use_msgpack
        self._server: Any = None
        self.bound_port: int = port

    async def _handle_connection(self, websocket: Any) -> None:
        async for raw in websocket:
            req = deserialize_message(raw)
            msg_type = req.get('type', '')
            req_id = req.get('request_id')
            try:
                if msg_type == 'HELLO':
                    resp = {
                        'type': 'HELLO_ACK',
                        'request_id': req_id,
                        'protocol_version': PROTOCOL_VERSION,
                        'policy_name': self.adapter.policy_name,
                        'action_mode': self.adapter.action_mode,
                    }
                elif msg_type == 'PREPARE_CASE':
                    self.adapter.prepare_case(req.get('case_meta', {}))
                    resp = {'type': 'PREPARE_CASE_ACK', 'request_id': req_id, 'ok': True}
                elif msg_type == 'RESET':
                    self.adapter.reset()
                    resp = {'type': 'RESET_ACK', 'request_id': req_id, 'ok': True}
                elif msg_type == 'INFER':
                    self.adapter.update_obs(req['obs'])
                    act = self.adapter.get_action()
                    resp = {'type': 'INFER_ACK', 'request_id': req_id, 'ok': True, 'action': act}
                elif msg_type == 'TRIAL_END':
                    self.adapter.trial_end(req.get('summary', {}))
                    resp = {'type': 'TRIAL_END_ACK', 'request_id': req_id, 'ok': True}
                elif msg_type == 'HEARTBEAT':
                    resp = {'type': 'HEARTBEAT_ACK', 'request_id': req_id, 'ok': True}
                elif msg_type == 'CLOSE':
                    resp = {'type': 'CLOSE_ACK', 'request_id': req_id, 'ok': True}
                    await websocket.send(serialize_message(resp, use_msgpack=self.use_msgpack))
                    break
                else:
                    resp = {'type': 'ERROR', 'request_id': req_id, 'ok': False, 'error': f'Unknown message {msg_type!r}'}
            except Exception as exc:
                resp = {'type': 'ERROR', 'request_id': req_id, 'ok': False, 'error': str(exc)}
            await websocket.send(serialize_message(resp, use_msgpack=self.use_msgpack))

    async def start(self) -> int:
        import websockets

        self._server = await websockets.serve(self._handle_connection, self.host, self.port, max_size=32 * 1024 * 1024)
        self.bound_port = int(self._server.sockets[0].getsockname()[1])
        return self.bound_port

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None


class PolicyClient:
    """Async WebSocket Client invoked by MuJoCo / Isaac Sim evaluation runners."""

    def __init__(self, uri: str, *, use_msgpack: bool = True):
        self.uri = uri
        self.use_msgpack = use_msgpack
        self._ws: Any = None
        self._seq: int = 0

    async def connect(self) -> dict[str, Any]:
        import websockets

        self._ws = await websockets.connect(self.uri, max_size=32 * 1024 * 1024)
        return await self._rpc({'type': 'HELLO', 'protocol_version': PROTOCOL_VERSION})

    async def _rpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        assert self._ws is not None
        self._seq += 1
        payload = dict(payload, request_id=self._seq)
        await self._ws.send(serialize_message(payload, use_msgpack=self.use_msgpack))
        raw = await self._ws.recv()
        return deserialize_message(raw)

    async def prepare_case(self, case_meta: dict[str, Any]) -> dict[str, Any]:
        return await self._rpc({'type': 'PREPARE_CASE', 'case_meta': case_meta})

    async def reset(self) -> dict[str, Any]:
        return await self._rpc({'type': 'RESET'})

    async def infer(self, obs: dict[str, Any]) -> dict[str, Any] | list[float]:
        resp = await self._rpc({'type': 'INFER', 'obs': obs})
        if not resp.get('ok'):
            raise RuntimeError(f'Policy server error: {resp}')
        return resp['action']

    async def trial_end(self, summary: dict[str, Any]) -> dict[str, Any]:
        return await self._rpc({'type': 'TRIAL_END', 'summary': summary})

    async def close(self) -> None:
        if self._ws is not None:
            try:
                await self._rpc({'type': 'CLOSE'})
            finally:
                await self._ws.close()
                self._ws = None
