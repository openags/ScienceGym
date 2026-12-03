"""Screen future work/hover paths from a planned work-stance endpoint.

This is a static forecast from a sensor-bound stance plan. Execution must
replan at the actual handoffs; no native execution or balance is credited.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from device_contact_scope import sha
from held_arm_planning import screen_paths
from observed_rim_planning import observed_memory,plan_hover


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['stance','observation','robot','grasp','request','output']:p.add_argument(n,type=Path)
    p.add_argument('--hover-waist-motion-limit-rad',type=float,default=0.)
    a=p.parse_args();stance=json.loads((a.stance/'review.json').read_text())
    if not 0.<=a.hover_waist_motion_limit_rad<=.05:p.error('Waist adjustment must be between 0 and 0.05 rad')
    observation=json.loads((a.observation/'review.json').read_text())
    assert stance['paths_sha256']==sha(a.stance/'paths.npz') and stance['passing_paths']==1
    assert stance['source_sensor_inputs_sha256']==observation['inputs_sha256']==sha(a.observation/'inputs.npz')
    assert stance['public_robot_sha256']==observation['public_robot_sha256']==sha(a.robot)
    request=json.loads(a.request.read_text())['sample_approach']
    prior=json.loads((a.grasp/'policy_source/tool_prior.json').read_text())
    shape=a.grasp/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    m=mujoco.MjModel.from_xml_path(str(a.robot));d=mujoco.MjData(m)
    with np.load(a.stance/'paths.npz') as z:d.qpos[:]=z['stand'][-1]
    mujoco.mj_forward(m,d)
    memory=observed_memory(observation);height=float(request['height_above_target_m'])
    work,work_rows=screen_paths(m,d,prior,tool,request['authored_wrist_pose'],heights=[height],joint_space=True)
    key=f'{height:.3f}';hover={};evidence=None
    if key in work:
        d.qpos[:]=work[key][-1];mujoco.mj_forward(m,d)
        hover,evidence=plan_hover(m,d,prior,tool,memory,hover_m=request['hover_m'],
            waist_motion_limit_rad=a.hover_waist_motion_limit_rad)
    a.output.mkdir(parents=True,exist_ok=False)
    np.savez_compressed(a.output/'paths.npz',**{'work_'+k:v for k,v in work.items()},**{'hover_'+k:v for k,v in hover.items()})
    files=[Path(__file__).name,'observed_rim_planning.py','held_arm_planning.py','joint_rrt.py','source_proximity.py']
    for name in files:(a.output/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=key in work and '0.000' in hover,work_rows=work_rows,hover_plan=evidence,
        work_paths=len(work),hover_paths=len(hover),source_stance_sha256=sha(a.stance/'review.json'),
        source_observation_sha256=sha(a.observation/'review.json'),request_sha256=sha(a.request),
        paths_sha256=sha(a.output/'paths.npz'),source_sha256={n:sha(a.output/n) for n in files},
        replanning_at_live_handoff_required=True,physical_execution_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ['passed','work_paths','hover_paths','work_rows']}),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
