"""Check free-tool gravity balance using recorded public proprioception only.

This is a force-target design diagnostic. Unknown sample support, proxy error,
inertia and tangential contacts can change the measured balance; this does not
prove a native contact, clamp, or physically impossible execution.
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
    for name in ['run','controller_replay','output']:p.add_argument(name,type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    replay=json.loads((a.controller_replay/'review.json').read_text())
    assert replay['source_contract_sha256']==sha(run/'contract.json')
    assert replay['source_sensors_sha256']==sha(run/'sensors.npz')
    assert replay['maximum_command_error_nm']<=1e-8
    source=Path(c['source_run']);prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    robot=source/'controller_model/world.xml';assert c['public_robot_sha256']==sha(robot)
    m=mujoco.MjModel.from_xml_path(str(robot));d=mujoco.MjData(m)
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in ['time_s','joint_position','imu_quaternion']}
    with np.load(a.controller_replay/'grip_observer.npz') as z:history=z['history']
    event=next(e for e in json.loads((run/'events.json').read_text()) if e.get('kind')=='sensor_based_sample_cycle_handoff')
    # Packet encoders follow robot_joints(), not actuator declaration order.
    # G1's actuator order differs, so using it silently rotates the wrong arm.
    start=event['time_s'];joints=robot_joints(m);qa=m.jnt_qposadr[joints]
    records=[]
    selected=sorted(set([8000,17000,min(25000,len(history)-1),len(history)-1]))
    for index in selected:
        if not 0<=index<len(history):continue
        t=start+index*.001;i=int(np.argmin(abs(sensors['time_s']-t)))
        assert abs(float(sensors['time_s'][i])-t)<1e-7
        d.qpos[qa]=sensors['joint_position'][i];d.qpos[3:7]=sensors['imu_quaternion'][i]
        mujoco.mj_kinematics(m,d)
        normal=(np.asarray(prior['grasp_geometry']['source_tool_from_wrist'])[:3,:3]@
            d.site('right_wrist_reference').xmat.reshape(3,3).T)[1]
        gravity=float(prior['known_tool_mass_kg']*np.dot(m.opt.gravity,normal))
        force=history[index,1:4];target=history[index,4:7]
        target_residual=float(target[0]-target[1]-target[2]+gravity)
        records.append(dict(real_time_s=t,motion_time_s=float(history[index,0]),
            normal_world=normal.tolist(),tool_gravity_along_normal_n=gravity,
            force_proxy_n=force.tolist(),target_force_proxy_n=target.tolist(),
            target_free_tool_balance_residual_n=target_residual,
            sensed_proxy_free_tool_balance_residual_n=float(force[0]-force[1]-force[2]+gravity),
            minimum_uniform_target_error_if_free_static_n=abs(target_residual)/3.,
            actual_maximum_target_error_n=float(np.max(abs(force-target)))))
    report=dict(scope=__doc__,records=records,source_contract_sha256=sha(run/'contract.json'),
        source_runtime_review_sha256=sha(run/'review.json'),source_controller_replay_sha256=sha(a.controller_replay/'review.json'),
        source_sensors_sha256=sha(run/'sensors.npz'),observer_sha256=sha(a.controller_replay/'grip_observer.npz'),
        public_robot_sha256=sha(robot),source_sha256=sha(Path(__file__)),
        sensor_joint_order=[m.joint(j).name for j in joints],
        plant_model_loaded=False,contact_state_read=False,physical_outcome_qualified=False,
        runtime_failure=r.get('failure'))
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    for record in records:print(json.dumps(record),flush=True)


if __name__=='__main__':main()
