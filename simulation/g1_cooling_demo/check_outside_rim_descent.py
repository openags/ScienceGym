"""Check the public planned descent stays outside the specimen perimeter.

This checks the planner/controller handoff and actual authored wrist targets,
not physical tracking, tip deformation, grasp success or native contact.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from device_contact_scope import sha
from observed_rim_planning import observed_memory, plan_hover
from retained_rim_controller import RimCycle


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','observation','output']:p.add_argument(name,type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());source=Path(c['source_run'])
    robot=source/'controller_model/world.xml';assert sha(robot)==c['public_robot_sha256']
    r=json.loads((a.observation/'056.000.json').read_text())
    assert r['input_sha256']==sha(a.observation/'056.000.npz')
    m=mujoco.MjModel.from_xml_path(str(robot));own=mujoco.MjData(m)
    with np.load(a.observation/'056.000.npz') as z:own.qpos[:]=z['own_qpos'];own.qvel[:]=z['own_qvel']
    mujoco.mj_forward(m,own);q=own.qpos.copy();v=own.qvel.copy()
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    memory=observed_memory(json.loads((run/'live_rim_observation.json').read_text()))
    paths,plan=plan_hover(m,own,prior,tool,memory,outside_rim_m=.002)
    if '0.000' not in paths:paths,plan=plan_hover(m,own,prior,tool,memory,outside_rim_m=.002,waist_motion_limit_rad=.02)
    assert '0.000' in paths,plan['rows']
    checks=dict(own_state_preserved=np.array_equal(q,own.qpos) and np.array_equal(v,own.qvel))
    own.qpos[:]=paths['0.000'][-1];own.qvel[:]=0.;mujoco.mj_forward(m,own)
    actor=RimCycle(m,own,np.zeros(m.nu),prior,memory,np.zeros((2,11)),rim_inset_m=.0015)
    wrist=own.site('right_wrist_reference');position=wrist.xpos.copy();rotation=wrist.xmat.reshape(3,3).copy()
    center=np.asarray(memory['observed_specimen_center_m']);normal=np.asarray(memory['observed_specimen_normal'])
    normal/=np.linalg.norm(normal);midpoint=np.asarray(memory['observed_tip_positions_in_wrist_m']).mean(0)
    radius=memory['source_radius_m'];records=[]
    try:
        for now in np.linspace(0.,7.,141):
            pos,rot=actor.wrist_target(float(now),position.copy(),rotation.copy())
            tip=pos+rot@midpoint;offset=tip-center
            records.append([float(now),float(np.linalg.norm(offset-normal*(offset@normal))-radius),float(offset@normal)])
    finally:actor.close()
    points=np.asarray(records);descending=points[points[:,0]<=5.]
    checks['descent_outside_perimeter']=bool(np.min(descending[:,1])>=.0015)
    checks['no_horizontal_insertion_during_descent']=bool(np.ptp(descending[:,1])<1e-8)
    checks['lowered_to_copper_midplane_before_insertion']=abs(float(descending[-1,2])+.00025)<1e-8
    checks['finished_at_declared_bare_rim_inset']=abs(float(points[-1,1])+.0015)<1e-8
    checks['insertion_stays_at_copper_midplane']=bool(np.max(abs(points[points[:,0]>=5.,2]+.00025))<1e-8)
    for value in [-.0004,0.,float('nan'),.005]:
        try:plan_hover(m,own,prior,tool,memory,outside_rim_m=value)
        except ValueError:checks['invalid_clearance_rejected_'+str(value)]=True
        else:checks['invalid_clearance_rejected_'+str(value)]=False
    out.mkdir(parents=True,exist_ok=False)
    np.savez_compressed(out/'targets.npz',time_radial_clearance_normal_height=np.asarray(records),hover_path=paths['0.000'])
    files=[Path(__file__).name,'observed_rim_planning.py','retained_rim_controller.py']
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,plan=plan,
        minimum_descent_clearance_m=float(np.min(descending[:,1])),
        source_observation_sha256=sha(run/'live_rim_observation.json'),
        source_public_inputs_sha256=sha(a.observation/'056.000.npz'),public_model_sha256=sha(robot),
        source_sha256={n:sha(out/n) for n in files},physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed'],checks=checks,minimum_descent_clearance_m=report['minimum_descent_clearance_m'])),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
