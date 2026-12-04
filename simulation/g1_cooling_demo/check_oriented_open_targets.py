"""Check opening-load feasibility on a public planned whole-body half-turn.

This checks gravity/moment consistency and inherited controller memory using
public robot states, original tool mass/COM, and a reproduced motor observer.
It does not execute release or load a physical laboratory/specimen model.
"""
import argparse
import copy
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from observed_rim_flip_controller import restore_grip
from observed_sample_flip_handoff import same
from oriented_tool_release import OrientedToolRelease


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['inputs','plan','output']:p.add_argument(key,type=Path)
    a=p.parse_args();r=json.loads((a.inputs/'review.json').read_text());plan=json.loads((a.plan/'review.json').read_text())
    assert r['passed'] and r['inputs_sha256']==sha(a.inputs/'inputs.json')
    assert r['own_state_sha256']==sha(a.inputs/'own_state.npz') and r['public_model_sha256']==sha(r['public_model'])
    assert plan['passed_public_planning'] and plan['source_input_review_sha256']==sha(a.inputs/'review.json')
    assert plan['paths_sha256']==sha(a.plan/'paths.npz')
    exported=json.loads((a.inputs/'inputs.json').read_text());m=mujoco.MjModel.from_xml_path(r['public_model']);d=mujoco.MjData(m)
    source=restore_grip(m,exported)
    before={k:copy.deepcopy(v) for k,v in source.__dict__.items() if k!='m'}
    release=OrientedToolRelease.inherit(source)
    with np.load(a.plan/'paths.npz') as z:path=z['own_path']
    records=[];checks={}
    for i,q in enumerate(path):
        d.qpos[:]=q;d.qvel[:]=0.;mujoco.mj_forward(m,d)
        target,reference=release.open_target(d);x,gravity,moment=release.wrench_geometry(d)
        signs=np.array([1.,-1.,-1.]);net=float(signs@target);torque=float((signs*x)@target)
        records.append(dict(index=i,target_force_proxy_n=target.tolist(),
            net_residual_n=net-reference['net_normal_proxy_n'],
            moment_residual_nm=torque-reference['width_axis_moment_proxy_nm'],
            old_fixed_reference_net_residual_n=float(signs@source.initial_force-reference['net_normal_proxy_n']),
            old_fixed_reference_moment_residual_nm=float((signs*x)@source.initial_force-reference['width_axis_moment_proxy_nm']),
            source_gravity_projection_n=gravity,source_gravity_moment_nm=moment))
    targets=np.array([v['target_force_proxy_n'] for v in records])
    checks.update(all_81_public_states_checked=len(records)==81,
        original_force_command_envelope=bool(np.all(targets>.1) and np.all(targets<4.)),
        original_mean_open_squeeze_preserved=bool(np.max(abs(.5*targets.sum(axis=1)-release.mean_open_squeeze))<1e-12),
        source_gravity_and_normal_balance=max(abs(v['net_residual_n']) for v in records)<1e-12,
        source_gravity_and_moment_balance=max(abs(v['moment_residual_nm']) for v in records)<1e-12,
        original_observer_unchanged=all(same(v,source.__dict__[k]) for k,v in before.items()),
        hand_command_inherited=np.array_equal(release.command,source.command),
        previous_velocity_and_torque_inherited=np.array_equal(release.previous_velocity,source.previous_velocity)
            and np.array_equal(release.previous_torque,source.previous_torque),
        source_open_reference_preserved=np.array_equal(release.source_open_force,source.initial_force),
        future_release_initially_deferred=release.release_start_s==1e6)
    release.request_release(23.)
    checks['release_clock_explicit']=release.release_start_s==23.
    try:release.request_release(24.)
    except ValueError:checks['second_release_request_rejected']=True
    else:checks['second_release_request_rejected']=False
    checks={k:bool(v) for k,v in checks.items()}
    a.output.mkdir(parents=True,exist_ok=False)
    files=[Path(__file__).name,'oriented_tool_release.py','wrench_balanced_grip.py',
        'retained_grip_feedback.py','observed_rim_flip_controller.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,records=records,
        source_input_review_sha256=sha(a.inputs/'review.json'),plan_review_sha256=sha(a.plan/'review.json'),
        public_model_sha256=r['public_model_sha256'],source_sha256={n:sha(a.output/n) for n in files},
        maximum_old_fixed_reference_net_error_n=max(abs(v['old_fixed_reference_net_residual_n']) for v in records),
        physical_plant_loaded=False,release_executed=False,hardware_force_calibration_claimed=False,
        complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passed','checks','maximum_old_fixed_reference_net_error_n']}),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
