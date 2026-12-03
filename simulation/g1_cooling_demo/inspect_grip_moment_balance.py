"""Inspect closing force and moment targets from public fingertip geometry.

Contact points are declared source hypotheses, not native contact locations.
This checks target feasibility; it does not prove specimen contact or a grip.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np

from device_contact_scope import sha
from observations import robot_joints


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ['run','replay','output']:p.add_argument(k,type=Path)
    a=p.parse_args();run=a.run;out=a.output
    c=json.loads((run/'contract.json').read_text());replay=json.loads((a.replay/'review.json').read_text())
    assert replay['passed'] and replay['source_contract_sha256']==sha(run/'contract.json')
    assert replay['source_sensors_sha256']==sha(run/'sensors.npz')
    source=Path(c['source_run']);prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    robot=source/'controller_model/world.xml';assert c['public_robot_sha256']==sha(robot)
    m=mujoco.MjModel.from_xml_path(str(robot));d=mujoco.MjData(m)
    assert not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    qa=m.jnt_qposadr[robot_joints(m)]
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in ['time_s','joint_position','imu_quaternion']}
    with np.load(a.replay/'grip_observer.npz') as z:history=z['history']
    start=next(e['time_s'] for e in json.loads((run/'events.json').read_text()) if e.get('kind')=='sensor_based_sample_cycle_handoff')
    records=[];baseline=None;signs=np.array([1.,-1.,-1.])
    for index in [8000,17000,len(history)-1]:
        now=start+index*.001;i=int(np.argmin(abs(sensors['time_s']-now)));assert abs(sensors['time_s'][i]-now)<1e-7
        d.qpos[qa]=sensors['joint_position'][i];d.qpos[3:7]=sensors['imu_quaternion'][i];mujoco.mj_kinematics(m,d)
        wrist=d.site('right_wrist_reference');axes=np.asarray(prior['grasp_geometry']['source_tool_from_wrist'])[:3,:3]@wrist.xmat.reshape(3,3).T
        points=np.array([d.body(r['body']).xpos+d.body(r['body']).xmat.reshape(3,3)@r['point_local_m'] for r in prior['robot_contact_features']])
        local=(points-wrist.xpos)@axes.T;x=local[:,0]
        gravity=axes@(m.opt.gravity*prior['known_tool_mass_kg']);com=axes@(wrist.xmat.reshape(3,3)@prior['known_tool_com_in_wrist_m'])
        gravity_moment=float(np.cross(com,gravity)[2]);force=history[index,1:4];target=history[index,4:7]
        net=float(force@signs);moment=float(force@(signs*x))
        if baseline is None:baseline=dict(net=net,moment=moment,gravity=float(gravity[1]),gravity_moment=gravity_moment)
        desired_net=baseline['net']-(gravity[1]-baseline['gravity'])
        desired_moment=baseline['moment']-(gravity_moment-baseline['gravity_moment'])
        mean_squeeze=1.85
        matrix=np.vstack([signs,signs*x,np.full(3,.5)])
        scale=max(float(np.ptp(x)),1e-6);scaled=matrix.copy();scaled[1]/=scale
        candidate=np.linalg.solve(matrix,[desired_net,desired_moment,mean_squeeze])
        row=dict(time_s=float(now),finger_points_in_tool_frame_m=local.tolist(),observed_force_proxy_n=force.tolist(),
            recorded_target_force_proxy_n=target.tolist(),recorded_target_net_n=float(target@signs),
            recorded_target_moment_nm=float(target@(signs*x)),open_reference=baseline,
            desired_net_n=float(desired_net),desired_moment_nm=float(desired_moment),
            current_target_moment_change_from_reference_nm=float(target@(signs*x)-desired_moment),
            force_and_moment_balanced_candidate_n=candidate.tolist(),normalized_system_condition=float(np.linalg.cond(scaled)),
            source_thumb_between_opposing_fingers=bool(min(x[1:])<=x[0]<=max(x[1:])),
            positive_bounded_candidate=bool(min(candidate)>.1 and max(candidate)<4.))
        records.append(row);print(json.dumps(row),flush=True)
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,records=records,source_contract_sha256=sha(run/'contract.json'),
        controller_replay_sha256=sha(a.replay/'review.json'),public_model_sha256=sha(robot),
        source_sha256=sha(Path(__file__)),physical_plant_loaded=False,native_contacts_read=False,physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
