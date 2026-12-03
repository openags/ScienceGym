"""Preflight the observed return with a recorded native held-coupon image.

This checks perception/control interfaces and unchanged pickup targets. It is
not a native execution and does not qualify sample placement or continuity.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from carry_station_localization import localize_station
from coupon_camera_observation import observe
from device_contact_scope import sha
from observed_rim_return import ObservedRimReturn
from retained_rim_controller import RimCycle


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','robot','grasp','memory','observation','held_observation','output']:p.add_argument(n,type=Path)
    a=p.parse_args();c=json.loads((a.run/'contract.json').read_text())
    raw_memory=json.loads((a.memory/'review.json').read_text())
    observed=json.loads((a.observation/'review.json').read_text())
    memory={k:raw_memory[k] for k in ['observed_tip_positions_in_wrist_m','observed_specimen_center_m','source_radius_m']}
    memory['observed_specimen_normal']=observed['specimen_observation']['candidate']['normal_toward_camera']
    m=mujoco.MjModel.from_xml_path(str(a.robot))
    def local(raw,depth,xy):
        packet={k:raw[k] for k in ['time_s','joint_position','joint_velocity','imu_quaternion','imu_gyro']};packet['depth']=None
        return localize_station(m,packet,depth,xy)[0]
    with np.load(a.run/'initial_observation.npz') as z:raw={k:z[k] for k in z.files}
    own=local(raw,raw['head_depth'],np.asarray(c['localization']['initial_estimated_position_m'])[:2])
    source=Path(c['source_run']);old_c=json.loads((source/'contract.json').read_text())
    with np.load(source/'trace.npz') as z:u=z['motor_controls'][round(c['retained_state_time_s']/old_c['physics_timestep_s'])-1].copy()
    prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    parts=json.loads((Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
    worktop=next(v['geom'] for v in parts if v['source_part']=='cary_bench_worktop')
    kwargs=dict(grip_feedback=True,rim_inset_m=c['declared_rim_inset_m'],lift_start_s=17.,
        closure_wrist_rise_m=c['inferred_closure_wrist_rise_m'],grip_gain=c['closing_load_feedback_gain_m_per_n_s'],
        plane_alignment=c['observed_plane_alignment'])
    baseline=RimCycle(m,own,u,prior,memory,None,**kwargs)
    actor=ObservedRimReturn(m,own,u,prior,memory,None,worktop_geom=worktop,**kwargs)
    pos=own.site('right_wrist_reference').xpos.copy();rot=own.site('right_wrist_reference').xmat.reshape(3,3).copy()
    unchanged=all(all(np.array_equal(x,y) for x,y in zip(baseline.wrist_target(t,pos,rot),actor.wrist_target(t,pos,rot))) for t in np.linspace(0.,20.,2001))
    actor.goal_position,actor.goal_rotation=baseline.wrist_target(20.,pos,rot)
    with np.load(a.held_observation/'inputs.npz') as z:held={k:z[k] for k in z.files}
    held_own=local(held,held['map_head_depth'],held['estimated_xy_m'])
    actor.d.qpos[:]=held_own.qpos;actor.d.qvel[:]=held_own.qvel;mujoco.mj_forward(m,actor.d)
    actor.observe_sample(20.,held)
    plan=actor.level_plan
    preserved_center=False;finite=False
    if plan is not None:
        target=np.asarray(plan['target_position_m'])+np.asarray(plan['target_rotation'])@np.asarray(plan['sample_in_wrist_m'])
        preserved_center=bool(np.allclose(target,plan['observed_center_m'],atol=1e-12,rtol=0.))
        finite=all(np.isfinite(v).all() for t in np.linspace(20.,22.,101) for v in actor.interpolated(plan,t))
    blank=observe(m,held_own,np.zeros_like(held['head_rgb']),held['head_depth'],worktop)
    deadline=False
    try:actor.wrist_target(23.01,pos,rot)
    except RuntimeError:deadline=True
    checks=dict(public_model_only=all(m.body(b).name not in {'tweezer','optical_witness_white'} for b in range(m.nbody)),
        pickup_targets_unchanged=unchanged,real_image_accepted=plan is not None,
        leveling_preserves_observed_center=preserved_center,finite_level_path=finite,
        blank_image_rejected=not blank['candidate_found'],missing_second_observation_stops=deadline)
    actor.close();baseline.close()
    report=dict(scope=__doc__,passed=all(checks.values()),checks={k:bool(v) for k,v in checks.items()},
        level_plan=plan,source_contract_sha256=sha(a.run/'contract.json'),
        native_image_sha256=sha(a.held_observation/'inputs.npz'),private_evaluation_used=False,
        source_sha256={n:sha(Path(__file__).with_name(n)) for n in [Path(__file__).name,'observed_rim_return.py','coupon_camera_observation.py','optical_coupon_observation.py']},
        native_execution_qualified=False,complete_demo_qualified=False)
    a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report));raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
