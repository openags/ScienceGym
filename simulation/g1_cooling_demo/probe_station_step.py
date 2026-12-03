"""Test an empty-hand station adjustment in the composed full laboratory.

The initial pointing/rest posture is authored. The controller receives native
encoders and IMU, with a declared level floor and initial station prior. This
does not credit preceding cover work, loaded transport, or visual navigation.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from quasistatic_walking import QuasistaticWalker
from quasistatic_station_route import QuasistaticStationRoute
from observations import robot_joints

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'quasistatic_walking.py','quasistatic_station_route.py','quasistatic_turning.py','balance.py','conic_balance.py','observations.py']
SOURCE_BYTES={n:(HERE/n).read_bytes() for n in MODULES}


class EmptyHandWalker:
    def __init__(self,model,initial_qpos,goal,route=None):
        self.m=model;self.d=mujoco.MjData(model);self.d.qpos[:]=initial_qpos;mujoco.mj_forward(model,self.d)
        self.walker=(QuasistaticWalker(model,self.d,self.d.qpos[:2],goal,step_length=.08) if route is None else
                     QuasistaticStationRoute(model,self.d,self.d.qpos[:2],route))
        joints=model.actuator_trnid[:,0];self.qa=model.jnt_qposadr[joints];self.va=model.jnt_dofadr[joints]
        self.hands=np.array([i for i,j in enumerate(joints) if '_hand_' in model.joint(j).name])
        self.selector=np.eye(model.nv)[:,self.va[self.hands]];self.posture=self.d.qpos[self.qa].copy()

    def torque(self,packet):
        m,d=self.m,self.d;u,_=self.walker.torque(packet)
        u=u.copy();mass=np.empty((m.nv,m.nv));mujoco.mj_fullM(m,d,mass)
        inertia,axes=np.linalg.eigh(np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector)))
        if min(inertia)<=0:raise RuntimeError('Nonpositive hand inertia')
        kp=np.minimum(3.,.25*inertia/.001**2);kd=np.minimum(2*np.sqrt(kp*inertia),.4*inertia/.001)
        u[self.hands]=(d.qfrc_bias-d.qfrc_passive)[self.va[self.hands]]+axes@(
            kp*(axes.T@(self.posture[self.hands]-d.qpos[self.qa[self.hands]]))-kd*(axes.T@d.qvel[self.va[self.hands]]))
        return np.clip(u,m.actuator_ctrlrange[:,0],m.actuator_ctrlrange[:,1])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','key_run','output']:p.add_argument(n,type=Path)
    p.add_argument('--base-xy',nargs=2,type=float)
    p.add_argument('--terminal-run',type=Path,
        help='Initialize a declared component diagnostic from an actual passed terminal state; no continuity credit')
    p.add_argument('--delta-xy',nargs=2,type=float)
    p.add_argument('--route',type=Path)
    p.add_argument('--duration',type=float,default=50.)
    a=p.parse_args();scene,source,out=[getattr(a,n).resolve() for n in ['scene','key_run','output']]
    if (a.base_xy is None)==(a.terminal_run is None):p.error('Choose an authored base or a recorded terminal state')
    if a.terminal_run is not None and a.route is None:p.error('Terminal-state diagnostic requires an explicit route')
    b=json.loads((scene/'binding.json').read_text());assert not b['collision_plugins'] and b['world_sha256']==sha(scene/'world.xml')
    out.mkdir(parents=True,exist_ok=False)
    tree=ET.parse(scene/'world.xml');tree.find('option').set('timestep','.0002');tree.write(out/'world.xml',encoding='unicode')
    for n,contents in SOURCE_BYTES.items():(out/n).write_bytes(contents)
    setup=json.loads((source/'policy_source/robot_setup.json').read_text())
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
    state=json.loads((scene/'initial_state.json').read_text());d.qpos[:]=state['qpos'];d.qvel[:]=state['qvel']
    terminal_basis=None
    if a.terminal_run is None:
        d.qpos[:7]=setup['root_qpos'];d.qpos[:2]=a.base_xy;d.qpos[3:7]=[1.,0.,0.,0.]
        for n,v in setup['joints'].items():d.joint(n).qpos[0]=v
    else:
        terminal=a.terminal_run.resolve();previous=json.loads((terminal/'review.json').read_text())
        previous_contract=json.loads((terminal/'contract.json').read_text())
        assert previous['passed_development_diagnostic'] and previous['contract_sha256']==sha(terminal/'contract.json')
        assert previous['trace_sha256']==sha(terminal/'trace.npz')
        assert previous_contract['world_sha256']==sha(terminal/'world.xml')==sha(out/'world.xml')
        with np.load(terminal/'trace.npz') as z:row=z['samples'][-1].copy()
        d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
        terminal_basis=dict(source_contract_sha256=sha(terminal/'contract.json'),
            source_trace_sha256=sha(terminal/'trace.npz'),source_review_sha256=sha(terminal/'review.json'),
            source_time_s=float(row[0]),all_recorded_joint_and_object_states_preserved=True,
            component_initialization_only=True,continuous_source_execution_credited=False)
    mujoco.mj_forward(m,d);qmap=[]
    for j in range(cm.njnt):
        src=m.joint(cm.joint(j).name);width=7 if cm.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 1
        qmap.extend(range(src.qposadr[0],src.qposadr[0]+width))
    if (a.route is None)==(a.delta_xy is None):raise ValueError('Specify one delta or route')
    route=None if a.route is None else json.loads(a.route.read_text())
    goal=np.array(a.base_xy)+a.delta_xy if route is None else np.array(route[-1]['goal_xy_m'])
    controller=EmptyHandWalker(cm,d.qpos[qmap],goal,route=route)
    initial_q=d.qpos.copy();initial_v=d.qvel.copy();names=[m.joint(int(j)).name for j in robot_joints(m)]
    assert names==[cm.joint(int(j)).name for j in robot_joints(cm)]
    robot={m.body('pelvis').id}
    for body in range(m.nbody):
        if int(m.body_parentid[body]) in robot:robot.add(body)
    robot_geom=np.isin(m.geom_bodyid,list(robot));qa=m.jnt_qposadr[m.actuator_trnid[:,0]];ranges=m.jnt_range[m.actuator_trnid[:,0]]
    imported=json.loads((HERE/'runs/ftir_approach_11/laboratory_import.json').read_text())
    floors={m.geom(x['geom']).id for x in imported['parts'] if x['source_part'] in
        {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),source_world_sha256=b['world_sha256'],
        robot_model_sha256=sha(source/'controller_model/world.xml'),source_sha256={n:sha(out/n) for n in MODULES},
        source_setup_sha256=sha(source/'policy_source/robot_setup.json'),initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),
        goal_xy_m=goal.tolist(),physics_timestep_s=.0002,controller_period_s=.001,maximum_duration_s=a.duration,
        maximum_step_length_m=.08 if route is None else max(float(s.get('step_length_m',.08)) for s in route if s['kind']=='walk'),
        plant_resets_after_initialization=0,carried_object=None,qualified_navigation=False)
    contract['sensor_joint_order']=names
    contract['motor_order']=[m.joint(int(j)).name for j in m.actuator_trnid[:,0]]
    contract['station_route']=route
    contract['terminal_state_initialization']=terminal_basis
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    controls=[];samples=[];packets=[];failure=None;violations=[];peaks=dict(sole=0.,other=0.,tilt=0.,drop=0.,joint=0.)
    begun=time.monotonic();mujoco.mju_threadpool(d,4)
    for step in range(round(a.duration/.0002)):
        if step%5==0:
            packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy(),depth=None)
            try:d.ctrl[:]=controller.torque(packet)
            except RuntimeError as error:failure=str(error);break
            packets.append({k:v for k,v in packet.items() if k!='depth'})
        controls.append(d.ctrl.copy());mujoco.mj_step(m,d)
        for ci in np.flatnonzero(np.any(robot_geom[d.contact.geom],axis=1)):
            contact=d.contact[int(ci)];g=list(map(int,contact.geom));parts=[m.geom(i).name for i in g]
            sole=bool(floors.intersection(g)) and any('ankle_roll_link_collision' in n for n in parts)
            kind='sole' if sole else 'other';peaks[kind]=max(peaks[kind],-float(contact.dist))
            if contact.dist<(-.001 if sole else -.00002):violations.append(dict(time_s=float(d.time),parts=parts,depth_m=-float(contact.dist)))
        peaks['tilt']=max(peaks['tilt'],float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1,1))))
        peaks['drop']=max(peaks['drop'],float(initial_q[2]-d.qpos[2]))
        peaks['joint']=max(peaks['joint'],float(np.max(np.maximum(ranges[:,0]-d.qpos[qa],d.qpos[qa]-ranges[:,1]))))
        if step%5==0:samples.append(np.r_[d.time,d.qpos,d.qvel])
        if violations or peaks['tilt']>.2 or peaks['drop']>.05 or peaks['joint']>.01 or np.any(d.warning.number):
            failure='Private physical-boundary stop';break
        if controller.walker.finished and d.time-controller.walker.parking_time>=2.:break
        if step%10000==0:print(json.dumps(dict(time_s=float(d.time),phase=controller.walker.phase,root=d.qpos[:3].tolist())),flush=True)
    feet=np.array([d.site(side+'_sole').xpos for side in ['left','right']]);error=float(np.linalg.norm(feet[:,:2].mean(0)-goal))
    np.savez_compressed(out/'trace.npz',samples=np.array(samples),motor_controls=np.array(controls),initial_qpos=initial_q,initial_qvel=initial_v)
    np.savez_compressed(out/'sensors.npz',**{k:np.array([v[k] for v in packets]) for k in packets[0]})
    passed=not failure and controller.walker.finished and error<.02
    root_goal_error=None
    if route is not None and 'root_goal_xy_m' in route[-1]:
        root_goal_error=float(np.linalg.norm(d.qpos[:2]-route[-1]['root_goal_xy_m']))
        passed=passed and root_goal_error<.02
    report=dict(scope=__doc__,passed_development_diagnostic=bool(passed),failure=failure,peaks=peaks,violations=violations[:10],
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-begun,completed_steps=controller.walker.steps,
        foot_center_goal_error_m=error,root_goal_error_m=root_goal_error,root_translation_m=(d.qpos[:3]-initial_q[:3]).tolist(),events=controller.walker.events,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),sensors_sha256=sha(out/'sensors.npz'),
        independent_replay_required=True,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if passed else 1)


if __name__=='__main__':main()
