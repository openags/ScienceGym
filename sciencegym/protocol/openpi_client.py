"""Lightweight client speaking Physical Intelligence's official openpi WebSocket protocol.

Compatible with `openpi/scripts/serve_policy.py` (pi0, pi0-FAST, pi0.5 checkpoints)
using MessagePack + NumPy array binary serialization over websockets.
"""
from __future__ import annotations

import time
from typing import Any

import numpy as np


def _pack_array(obj: Any) -> Any:
    if isinstance(obj, np.ndarray):
        if obj.dtype.kind in ('V', 'O', 'c'):
            raise ValueError(f'Unsupported ndarray dtype: {obj.dtype}')
        return {
            b'__ndarray__': True,
            b'data': np.ascontiguousarray(obj).tobytes(),
            b'dtype': obj.dtype.str,
            b'shape': obj.shape,
        }
    if isinstance(obj, np.generic):
        return {
            b'__npgeneric__': True,
            b'data': obj.item(),
            b'dtype': obj.dtype.str,
        }
    return obj


def _unpack_array(obj: Any) -> Any:
    if isinstance(obj, dict):
        if b'__ndarray__' in obj:
            return np.ndarray(buffer=obj[b'data'], dtype=np.dtype(obj[b'dtype']), shape=obj[b'shape']).copy()
        if b'__npgeneric__' in obj:
            return np.dtype(obj[b'dtype']).type(obj[b'data'])
    return obj


class OpenPIClient:
    """Synchronous WebSocket client matching `openpi_client.WebsocketClientPolicy` wire format."""

    def __init__(self, host: str = '127.0.0.1', port: int = 8000, timeout_s: float = 60.0):
        import msgpack
        import websockets.sync.client as ws_client

        self.uri = f'ws://{host}:{port}'
        self._packer = msgpack.Packer(default=_pack_array, use_bin_type=True)
        self._unpackb = lambda data: msgpack.unpackb(data, object_hook=_unpack_array, raw=False)
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                self._ws = ws_client.connect(self.uri, compression=None, max_size=None)
                raw_meta = self._ws.recv()
                self.server_metadata = self._unpackb(raw_meta)
                break
            except (ConnectionRefusedError, OSError):
                if time.monotonic() >= deadline:
                    raise TimeoutError(f'Could not connect to openpi server at {self.uri}')
                time.sleep(1.5)

    def infer(self, observation: dict[str, Any]) -> dict[str, Any]:
        payload = self._packer.pack(observation)
        self._ws.send(payload)
        resp = self._ws.recv()
        if isinstance(resp, str):
            raise RuntimeError(f'openpi server returned error: {resp}')
        return self._unpackb(resp)

    def close(self) -> None:
        if getattr(self, '_ws', None) is not None:
            self._ws.close()
            self._ws = None
