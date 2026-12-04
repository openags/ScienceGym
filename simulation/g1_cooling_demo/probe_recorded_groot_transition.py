"""Diagnose a GR00T handoff from a recorded grasp, without prefix credit.

The selected source is a failed long-run diagnostic. Its native state is an
explicit preheld initial condition for this component, never a continuation or
evidence that the preceding pickup was physically qualified. The original
plant model, motor bounds and passive tool contacts are retained.
"""
import argparse
import json
from pathlib import Path
import shutil
import time
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from groot_payload_controller import GrootPayloadController
from observations import robot_joints

HERE=Path(__file__).resolve().parent


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path);parser.add_argument('output',type=Path)
    parser.add_argument('--handoff-seconds',type=float,choices=[2.,4.,6.],required=True)
    parser.add_argument('--separate-hand-damping',type=float,choices=[1.,1.5,2.])
    parser.add_argument('--crouch-before-handoff',type=float,default=0.,
        help='An 8 second live sensor-based COM lowering before GR00T; not a plant pose assignment')
    parser.add_argument('--start-at-carry-handoff',action='store_true')
    parser.add_argument('--carrying-wrist-height',type=float,default=.30)
    parser.add_argument('--heading-gain',type=float,default=1.2)
    parser.add_argument('--groot-duration',type=float,
        help='Full GR00T interval after the live posture transition, from 6 to 20 seconds')
    args=parser.parse_args();source=args.source.resolve();out=args.output.resolve()
    original=json.loads((source/'contract.json').read_text());result=json.loads((source/'result.json').read_text())
    assert original['task']=='visual_pickup_groot_transport'
    assert result['contract_sha256']==sha(source/'contract.json') and result['trace_sha256']==sha(source/'trace.npz')
    assert original['model_sha256']==sha(source/'world.xml')
    event_kind='sensor_based_loaded_route_handoff' if args.start_at_carry_handoff else 'sensor_based_groot_loaded_handoff'
    event=next(e for e in json.loads((source/'events.json').read_text()) if e.get('kind')==event_kind)
    if args.start_at_carry_handoff and not args.crouch_before_handoff:parser.error('Carry handoff requires a live carrying-posture transition')
    groot_duration=args.groot_duration or (args.handoff_seconds+2.)
    if args.groot_duration is not None and not 6.<=groot_duration<=20.:parser.error('Invalid GR00T duration')
    model=mujoco.MjModel.from_xml_path(str(source/'world.xml'));data=mujoco.MjData(model)
    assert model.nu==43 and model.neq==model.nplugin==model.nmocap==0 and model.opt.timestep==.0002
    with np.load(source/'trace.npz') as trace:
        index=int(np.argmin(abs(trace['time']-event['time_s'])))
        assert abs(trace['time'][index]-event['time_s'])<1e-8
        data.qpos[:]=trace['qpos'][index];data.qvel[:]=trace['qvel'][index]
        initial_torque=trace['ctrl'][index].copy()
    mujoco.mj_forward(model,data);mujoco.mju_threadpool(data,4)
    initial_q=data.qpos.copy();initial_v=data.qvel.copy()
    names=tuple(model.joint(j).name for j in robot_joints(model))
    def observe():
        return dict(time_s=float(data.time),
            joint_position=np.array([data.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([data.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=data.sensor('imu_orientation').data.copy(),imu_gyro=data.sensor('imu_angular_velocity').data.copy(),depth=None)
    controller=mujoco.MjModel.from_xml_path(str(source/'controller_model/world.xml'))
    policy=source/'actor_bundle/model/policy'
    for entry in original['groot_transport_contract']['policy_source']['files']:
        file=policy/entry['path']
        if file.exists():assert sha(file)==entry['sha256']
    crouch=None;actor=None;preceding_torque=initial_torque.copy()
    if args.crouch_before_handoff:
        if not -.08<=args.crouch_before_handoff<0.:parser.error('Crouch must be a negative COM target change up to 80 mm')
        from payload_station_controller import PayloadStationController
        qmap=[];vmap=[]
        for j in range(controller.njnt):
            source_joint=model.joint(controller.joint(j).name);free=controller.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE
            qmap.extend(range(source_joint.qposadr[0],source_joint.qposadr[0]+(7 if free else 1)))
            vmap.extend(range(source_joint.dofadr[0],source_joint.dofadr[0]+(6 if free else 1)))
        foot_center=np.mean([data.site(side+'_sole').xpos[:2] for side in ['left','right']],axis=0)
        prior=json.loads((source/'policy_source/tool_prior.json').read_text())
        crouch=PayloadStationController(controller,data.qpos[qmap],data.qvel[vmap],initial_torque,
            [dict(kind='walk',goal_xy_m=foot_center.tolist())],prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],
            carrying_posture=True,carrying_com_height_change=args.crouch_before_handoff,
            carrying_wrist_height=args.carrying_wrist_height)
    urdf=HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    tree=ET.parse(urdf).getroot();joints=model.actuator_trnid[:,0];va=model.jnt_dofadr[joints]
    limits=np.array([float(tree.find(f"joint[@name='{model.joint(int(j)).name}']/limit").get('velocity')) for j in joints])
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(source/'world.xml',out/'world.xml')
    modules=[Path(__file__).name,'groot_payload_controller.py','groot_carry_navigation.py',
             'groot_walking_actor.py','observations.py','walking_actor.py','odometry.py']
    if crouch is not None:modules+=['payload_station_controller.py','quasistatic_station_route.py','quasistatic_turning.py',
        'quasistatic_walking.py','balance.py','conic_balance.py','robot_separation.py']
    for name in modules:(out/name).write_bytes((HERE/name).read_bytes())
    contract=dict(scope=__doc__,world_sha256=sha(out/'world.xml'),
        source_sha256={name:sha(out/name) for name in modules},
        source_contract_sha256=sha(source/'contract.json'),source_trace_sha256=sha(source/'trace.npz'),
        source_event_time_s=event['time_s'],initial_qpos=initial_q.tolist(),initial_qvel=initial_v.tolist(),
        initial_torque=initial_torque.tolist(),preheld_tool_initialization=True,tool_acquisition_credited=False,
        source_long_run_qualified=False,physics_timestep_s=.0002,minimum_retreat_m=0.,
        handoff_seconds=args.handoff_seconds,separate_hand_damping=args.separate_hand_damping,
        source_event_kind=event_kind,carrying_wrist_height_m=args.carrying_wrist_height,
        heading_gain=args.heading_gain,groot_duration_s=groot_duration,
        crouch_com_target_change_m=args.crouch_before_handoff,crouch_duration_s=8. if crouch is not None else 0.,
        source_urdf_sha256=sha(urdf),planned_duration_s=groot_duration+(8. if crouch is not None else 0.),
        motor_velocity_guard_tolerance_rad_s=.001,plant_resets_after_initialization=0,qualified_complete_experiment=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    controls=[];samples=[];packets=[];failure=None;peaks=np.zeros(model.nu);started=time.monotonic()
    for step in range(round(contract['planned_duration_s']/.0002)):
        if step%5==0:
            packet=observe()
            if crouch is not None and data.time<8.-1e-8:
                data.ctrl[:]=crouch.torque(packet);preceding_torque=data.ctrl.copy()
            else:
                relative_packet=dict(packet,time_s=packet['time_s']-contract['crouch_duration_s'])
                if actor is None:
                    actor=GrootPayloadController(controller,policy,relative_packet,preceding_torque,backward_speed=.1,
                        duration=max(12.,groot_duration),handoff_seconds=args.handoff_seconds,separate_hand_damping=args.separate_hand_damping,
                        heading_gain=args.heading_gain)
                    (out/'actual_handoff.json').write_text(json.dumps(dict(time_s=float(data.time),
                        own_root_height_m=float(data.qpos[2]),plant_reset=False,**actor.handoff),indent=2)+'\n')
                data.ctrl[:]=actor.torque(relative_packet)
            packets.append({key:value for key,value in packet.items() if key!='depth'})
        controls.append(data.ctrl.copy());mujoco.mj_step(model,data)
        if step%5==0:samples.append(np.r_[data.time,data.qpos,data.qvel])
        peaks=np.maximum(peaks,abs(data.qvel[va]))
        if np.any(peaks>limits+.001):
            i=int(np.argmax(peaks-limits))
            failure=f'Source speed exceeded: {model.joint(int(joints[i])).name}, {peaks[i]:.6f} > {limits[i]:.6f} rad/s';break
        if not np.isfinite(data.qpos).all() or np.any(data.warning.number):failure='Numerical failure';break
        if step%5000==0:print(json.dumps(dict(time_s=float(data.time),maximum_hand_speed_rad_s=float(max(peaks[-14:])))),flush=True)
    np.savez_compressed(out/'trace.npz',samples=np.asarray(samples),motor_controls=np.asarray(controls),
        initial_qpos=initial_q,initial_qvel=initial_v)
    np.savez_compressed(out/'sensors.npz',**{key:np.asarray([packet[key] for packet in packets]) for key in packets[0]})
    report=dict(scope=__doc__,passed_development_diagnostic=failure is None,failure=failure,
        simulated_seconds=float(data.time),wall_seconds=time.monotonic()-started,
        source_motor_speed_peaks=[dict(joint=model.joint(int(j)).name,speed_rad_s=float(v),limit_rad_s=float(bound))
            for j,v,bound in zip(joints,peaks,limits)],
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),sensors_sha256=sha(out/'sensors.npz'),
        independent_contact_and_motor_verification_required=True,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if failure is None else 1)


if __name__=='__main__':main()
