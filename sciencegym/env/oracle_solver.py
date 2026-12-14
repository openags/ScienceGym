"""Generic skill-based Oracle solver verifying solvability of ANY compiled ScienceGym paper."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

import numpy as np

from sciencegym.env.sciencegym_env import ScienceGymEnv
from sciencegym.env.verifier import VerificationReport


@dataclass
class OracleResult:
    paper_id: str
    branch_id: str
    backend: str
    embodiment: str
    bench_layout: str
    passed: bool
    failure_reason: str | None
    steps_executed: int
    sim_time_s: float
    report: dict[str, Any]
    frames_captured: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_oracle(
    env: ScienceGymEnv,
    *,
    record_frames: bool = False,
    frame_camera: str = 'overview_cam',
    inject_mid_interruption: tuple[str, str] | None = None,
) -> tuple[OracleResult, list[np.ndarray]]:
    """Execute an entire compiled paper branch end-to-end using universal robot skills."""
    obs, _ = env.reset()
    op_map = env.spec.operation_map()
    frames: list[np.ndarray] = []
    if record_frames:
        img = env.backend.render_camera(frame_camera)
        if img is not None:
            frames.append(img)

    failure: str | None = None
    interrupted_once = False
    branch_ops = list(env.branch.operation_ids)

    for op_idx, op_id in enumerate(branch_ops):
        op = op_map[op_id]

        # Optional controlled mid-run interruption to verify autonomous recovery!
        if inject_mid_interruption and not interrupted_once and op_idx == max(1, len(branch_ops) // 2):
            env.inject_interruption(*inject_mid_interruption)
            interrupted_once = True

        # Autonomous public-observation recovery check BEFORE running operation:
        if op.device_id and op.device_id in obs['devices']:
            dev_obs = obs['devices'][op.device_id]
            dspec = env.devices[op.device_id].spec
            if dspec.requires_calibration and not dev_obs['calibrated']:
                cbtn = next((b for b in dspec.default_buttons if b in {'CAL', 'ALIGN', 'TARE', 'ZERO'}), 'CAL')
                st_owner = env.deployment_plan.get('station_owner', {}).get(op.station_id)
                if st_owner is None or st_owner == 'mobile_0':
                    obs, _, _, _, info = env.step({'skill': 'navigate', 'args': {'station_id': op.station_id}, 'robot_id': st_owner})
                    if not info['step_result']['ok']:
                        failure = info['error']
                        break
                obs, _, _, _, info = env.step({'skill': 'press_button', 'args': {'device_id': op.device_id, 'button': cbtn}, 'robot_id': st_owner})
                if not info['step_result']['ok']:
                    failure = info['error']
                    break

        for sk in op.skills:
            # Skip redundant lid close/open if already in desired state
            if sk.skill == 'open' and obs['devices'][sk.args['device_id']]['lid_open']:
                continue
            if sk.skill == 'close' and not obs['devices'][sk.args['device_id']]['lid_open']:
                continue
            obs, _, _, truncated, info = env.step({'skill': sk.skill, 'args': dict(sk.args), 'robot_id': sk.robot_id})
            if record_frames and sk.skill in {'navigate', 'pick', 'mount', 'unmount', 'open', 'close', 'press_button', 'place', 'aspirate', 'dispense', 'change_tip'}:
                img = env.backend.render_camera(frame_camera)
                if img is not None:
                    frames.append(img)
            if not info['step_result']['ok']:
                failure = f'{op_id}/{sk.skill}: {info["error"]}'
                break
            if truncated:
                failure = f'Max steps exceeded at {op_id}'
                break
        if failure:
            break

        obs, _, _, _, info = env.step({'skill': 'complete_op', 'args': {'op_id': op_id}})
        if not info['step_result']['ok']:
            failure = f'{op_id}/complete_op: {info["error"]}'
            break

    # Autonomous public-observation closeout check: close any instrument lid left open (e.g., mid-run perturbation)
    if failure is None:
        dmap = env.scene_ir.device_map()
        st_owners = env.deployment_plan.get('station_owner', {})
        for did, dev_obs in list(obs['devices'].items()):
            if dev_obs.get('lid_open') and did in dmap:
                st_id = dmap[did].bench_id
                owner = st_owners.get(st_id)
                if owner is None or owner == 'mobile_0':
                    obs, _, _, _, info = env.step({'skill': 'navigate', 'args': {'station_id': st_id}, 'robot_id': owner})
                    if not info['step_result']['ok']:
                        failure = f'closeout/navigate: {info["error"]}'
                        break
                obs, _, _, _, info = env.step({'skill': 'close', 'args': {'device_id': did}, 'robot_id': owner})
                if not info['step_result']['ok']:
                    failure = f'closeout/close: {info["error"]}'
                    break

    report: VerificationReport = env.verify()
    passed = bool(report.passed and failure is None)
    if failure is None and not report.passed:
        failed_checks = [k for k, v in report.checks.items() if not v]
        failure = f'Verification checks failed: {failed_checks}'

    return OracleResult(
        paper_id=env.paper_id,
        branch_id=env.branch.branch_id,
        backend=env.backend_name,
        embodiment=env.embodiment_id,
        bench_layout=env.bench_layout,
        passed=passed,
        failure_reason=failure,
        steps_executed=env.step_count,
        sim_time_s=report.sim_time_s,
        report=report.to_dict(),
        frames_captured=len(frames),
    ), frames
