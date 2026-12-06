#!/usr/bin/env python3
"""Unit test for ScienceGymVLAWrapper and OpenPIClient binary MessagePack framing."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import msgpack
import numpy as np
import websockets.sync.server as ws_server

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sciencegym import make_env
from sciencegym.env.vla_wrapper import ScienceGymVLAWrapper, VLATaskSpec
from sciencegym.protocol.openpi_client import OpenPIClient, _pack_array, _unpack_array


def test_openpi_wire_roundtrip_and_vla_wrapper() -> None:
    packer = msgpack.Packer(default=_pack_array, use_bin_type=True)

    def handler(ws):
        ws.send(packer.pack({'policy': 'mock_pi05', 'action_horizon': 10, 'action_dim': 7}))
        for raw in ws:
            obs = msgpack.unpackb(raw, object_hook=_unpack_array, raw=False)
            assert obs['observation/image'].shape == (224, 224, 3)
            assert obs['observation/wrist_image'].shape == (224, 224, 3)
            assert obs['observation/state'].shape == (8,)
            assert isinstance(obs['prompt'], str)
            chunk = np.zeros((10, 7), dtype=np.float32)
            chunk[:, 1] = 0.25
            ws.send(packer.pack({'actions': chunk}))

    srv = ws_server.serve(handler, '127.0.0.1', 0)
    port = srv.socket.getsockname()[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()

    try:
        client = OpenPIClient('127.0.0.1', port, timeout_s=5.0)
        assert client.server_metadata['policy'] == 'mock_pi05'
        env = make_env('cooling', branch_id='OPT_HEMISPHERICAL', backend='kinematic', embodiment='fixed_arm', bench_layout='compact')
        task = VLATaskSpec(
            task_id='T_unit', paper_id='cooling', branch_id='OPT_HEMISPHERICAL',
            prompt='open the FTIR spectrometer cover lid', task_kind='open_lid',
            target_device_id='ftir', station_id='ws_optical', max_steps=6,
        )
        wrap = ScienceGymVLAWrapper(env, task)
        obs = wrap.reset()
        resp = client.infer(obs)
        assert resp['actions'].shape == (10, 7)
        obs2, done, info = wrap.step_vla(resp['actions'][0])
        assert obs2['observation/image'].shape == (224, 224, 3)
        comp = wrap.render_composite_frame()
        assert comp.shape == (224, 448, 3)
        m = wrap.summarize(policy_name='mock_pi05', mode='zeroshot_vla', infer_ms_list=[12.5])
        assert m.physics_audit_passed
        client.close()
        env.close()
    finally:
        srv.shutdown()
    print('ALL VLA WRAPPER & OPENPI PROTOCOL TESTS PASSED (1/1)')


if __name__ == '__main__':
    test_openpi_wire_roundtrip_and_vla_wrapper()
