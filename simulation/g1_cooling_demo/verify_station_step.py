"""Replay an empty-hand station step and audit native contacts and sensors."""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter, Setup

HERE = Path(__file__).resolve().parent
SOURCE_BYTES = Path(__file__).read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    run, out = args.run.resolve(), args.output.resolve()
    contract = json.loads((run/'contract.json').read_text())
    review = json.loads((run/'review.json').read_text())
    assert review['contract_sha256'] == sha(run/'contract.json')
    assert contract['world_sha256'] == sha(run/'world.xml')
    for name, digest in contract['source_sha256'].items():
        assert sha(run/name) == digest
    assert review['trace_sha256'] == sha(run/'trace.npz')
    assert review['sensors_sha256'] == sha(run/'sensors.npz')
    key_mode=bool(contract.get('key_sequence'))
    key_component=bool(contract.get('key_component_initialization'))
    controller_record=None
    if key_mode:
        for name in ['controller_record','device_process','camera_manifest']:
            assert review[name+'_sha256']==sha(run/(name+'.json'))
        controller_record=json.loads((run/'controller_record.json').read_text())
        cameras=json.loads((run/'camera_manifest.json').read_text())
        for frame in cameras:assert sha(run/frame['file'])==frame['sha256']
        for name in ['ftir_mount_audit.py','ftir_process.py','ftir_process_adapter.py']:
            assert sha(HERE/name)==contract['source_sha256'][name]
    assert contract['plant_resets_after_initialization'] == 0
    model = mujoco.MjModel.from_xml_path(str(run/'world.xml'))
    data = mujoco.MjData(model)
    assert model.nu == 43 and model.nplugin == 0 and model.neq == 0
    trace = dict(np.load(run/'trace.npz'))
    sensors = dict(np.load(run/'sensors.npz'))
    assert np.array_equal(trace['initial_qpos'], contract['initial_qpos'])
    assert np.array_equal(trace['initial_qvel'], contract['initial_qvel'])
    data.qpos[:] = trace['initial_qpos']; data.qvel[:] = trace['initial_qvel']
    mujoco.mj_forward(model, data)
    mujoco.mju_threadpool(data, 4)
    dt = float(model.opt.timestep)
    assert dt == contract['physics_timestep_s']
    stride = round(contract['controller_period_s']/dt)
    assert abs(stride*dt-contract['controller_period_s']) < 1e-12
    robot = {model.body('pelvis').id}
    for body in range(model.nbody):
        if int(model.body_parentid[body]) in robot:
            robot.add(body)
    robot_geom = np.isin(model.geom_bodyid, list(robot))
    process=FTIRProcedureAudit() if key_mode else None
    adapter=NativeInstrumentAdapter(model,NativeMountAudit(model)) if key_mode else None
    imported = HERE/'runs/ftir_approach_11/laboratory_import.json'
    floors = {model.geom(part['geom']).id for part in json.loads(imported.read_text())['parts']
              if part['source_part'] in {'indoor_floor','annex_floor','outdoor_floor','outdoor_access_path'}}
    source = HERE/'analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf'
    limits = {joint.get('name'): joint.find('limit').attrib
              for joint in ET.parse(source).getroot().findall('joint') if joint.find('limit') is not None}
    joints = model.actuator_trnid[:,0]
    qa, va = model.jnt_qposadr[joints], model.jnt_dofadr[joints]
    motor_names = [model.joint(int(joint)).name for joint in joints]
    assert motor_names == contract['motor_order']
    names = contract['sensor_joint_order']
    feet_initial = np.array([data.site(side+'_sole').xpos.copy() for side in ['left','right']])
    sensor_error = {name: 0. for name in sensors}
    peak_speed = np.zeros(model.nu); peak_effort = np.zeros(model.nu)
    max_q = max_v = max_tilt = max_drop = max_joint = max_command_excess = 0.
    min_height = float('inf'); min_load = float('inf')
    max_sole = max_other = max_key = 0.; force = np.zeros(6)
    external = False; violations = []; compared = 0
    samples, controls = trace['samples'], trace['motor_controls']
    assert len(samples) == len(sensors['time_s']) == (len(controls)+stride-1)//stride
    for step, control in enumerate(controls):
        if step % stride == 0:
            actual = dict(time_s=float(data.time),
                joint_position=np.array([data.sensor(name+'_encoder').data[0] for name in names]),
                joint_velocity=np.array([data.sensor(name+'_velocity').data[0] for name in names]),
                imu_quaternion=data.sensor('imu_orientation').data.copy(),
                imu_gyro=data.sensor('imu_angular_velocity').data.copy())
            for name, value in actual.items():
                sensor_error[name] = max(sensor_error[name], float(np.max(abs(value-sensors[name][compared]))))
        data.ctrl[:] = control
        mujoco.mj_step(model, data)
        if step % stride == 0:
            sample = samples[compared]
            assert abs(sample[0]-data.time) < 1e-8
            max_q = max(max_q, float(np.max(abs(sample[1:1+model.nq]-data.qpos))))
            max_v = max(max_v, float(np.max(abs(sample[1+model.nq:]-data.qvel))))
            compared += 1
        load = 0.
        active_key=int(trace['active_key'][step]) if key_mode else -1
        for ci in np.flatnonzero(np.any(robot_geom[data.contact.geom], axis=1)):
            contact = data.contact[int(ci)]; geoms = list(map(int, contact.geom))
            parts = [model.geom(geom).name for geom in geoms]
            sole = bool(floors.intersection(geoms)) and any('ankle_roll_link_collision' in name for name in parts)
            key_contact=(active_key>=0 and set(map(int,model.geom_bodyid[geoms]))==
                {model.body('right_hand_index_1_link').id,model.body('nicolet_key_'+str(active_key)).id})
            mujoco.mj_contactForce(model, data, int(ci), force)
            if sole:
                load += max(0., float(force[0])); max_sole = max(max_sole, -float(contact.dist))
            elif key_contact:
                max_key=max(max_key,-float(contact.dist))
            else:
                max_other = max(max_other, -float(contact.dist))
            if contact.dist < (-.001 if sole else -.00025 if key_contact else -.00002) and len(violations) < 20:
                violations.append(dict(time_s=float(data.time), parts=parts, depth_m=-float(contact.dist)))
        if key_mode and step%round(.005/dt)==0:
            process.update(adapter.observe(data,setup=Setup()))
        if data.time > .5:
            min_load = min(min_load, load)
        min_height = min(min_height, float(data.qpos[2]))
        max_drop = max(max_drop, float(trace['initial_qpos'][2]-data.qpos[2]))
        max_tilt = max(max_tilt, float(np.arccos(np.clip(data.body('pelvis').xmat[8], -1, 1))))
        ranges = model.jnt_range[joints]
        max_joint = max(max_joint, float(np.max(np.maximum(ranges[:,0]-data.qpos[qa], data.qpos[qa]-ranges[:,1]))))
        peak_speed = np.maximum(peak_speed, abs(data.qvel[va]))
        peak_effort = np.maximum(peak_effort, abs(data.actuator_force*model.actuator_gear[:,0]))
        max_command_excess = max(max_command_excess, float(np.max(np.maximum(model.actuator_ctrlrange[:,0]-control, control-model.actuator_ctrlrange[:,1]))))
        external |= bool(np.any(data.xfrc_applied) or np.any(data.qfrc_applied))
        if step % round(5./dt) == 0:
            print(json.dumps(dict(time_s=float(data.time), maximum_q_error=max_q)), flush=True)
    feet_final = np.array([data.site(side+'_sole').xpos.copy() for side in ['left','right']])
    foot_displacements = np.linalg.norm(feet_final[:,:2]-feet_initial[:,:2], axis=1)
    goal_error = float(np.linalg.norm(feet_final[:,:2].mean(0)-contract['goal_xy_m']))
    rows = [dict(joint=name, maximum_speed_rad_s=float(peak_speed[i]),
                 maximum_effort_nm=float(peak_effort[i]),
                 speed_limit_rad_s=float(limits[name]['velocity']), effort_limit_nm=float(limits[name]['effort']))
            for i, name in enumerate(motor_names)]
    checks = dict(completed_attempt=review['passed_development_diagnostic'],
        exact_position_replay=max_q<1e-9, exact_velocity_replay=max_v<1e-8,
        all_saved_states_compared=compared==len(samples), native_sensor_replay=max(sensor_error.values())<1e-8,
        continuous_physics_clock=abs(data.time-len(controls)*dt)<1e-8,
        both_feet_moved=bool(np.all(foot_displacements>.03)), final_foot_center_goal=goal_error<.02,
        no_excess_contact=not violations, stable_body=max_tilt<.2 and max_drop<.05 and min_height>.65,
        supported=min_load>100., joint_limits=max_joint<.01,
        source_motor_limits=all(row['maximum_speed_rad_s']<=row['speed_limit_rad_s']+1e-3 and
                               row['maximum_effort_nm']<=row['effort_limit_nm']+1e-9 for row in rows),
        command_limits=max_command_excess<=1e-9, no_external_forces=not external,
        no_numerical_warning=not np.any(data.warning.number))
    route=contract.get('station_route')
    if key_component:checks.pop('both_feet_moved')
    route_summary=None
    if route:
        route_events=controller_record['route_events'] if key_mode else review['events']
        handoffs=[event for event in route_events if event['state']=='station_route_handoff']
        q0=trace['initial_qpos'][3:7];q1=data.qpos[3:7]
        def yaw(q):
            return np.arctan2(2*(q[0]*q[3]+q[1]*q[2]),1-2*(q[2]**2+q[3]**2))
        target=yaw(q0)+sum(segment['relative_yaw_rad'] for segment in route if segment['kind']=='turn')
        angle_error=float(abs(np.arctan2(np.sin(yaw(q1)-target),np.cos(yaw(q1)-target))))
        checks.update(all_route_segments_executed=[event['segment'] for event in handoffs]==list(range(1,len(route))),
                      final_heading=angle_error<.02,final_root_settled=float(np.linalg.norm(data.qvel[:6]))<.03)
        route_summary=dict(requested=route,handoffs=handoffs,final_heading_error_rad=angle_error)
        if 'root_goal_xy_m' in route[-1]:
            root_error=float(np.linalg.norm(data.qpos[:2]-route[-1]['root_goal_xy_m']))
            checks['final_root_goal']=root_error<.02
            route_summary['final_root_goal_error_m']=root_error
    key_summary=None
    if key_mode:
        recorded_process=json.loads((run/'device_process.json').read_text())
        labels=[e['label'] for e in process.console.events if e['kind']=='physical_button']
        expected=['ENTER' if label=='OK / ENTER' else label for label in contract['key_sequence']]
        # Raw button travel/contact is replayed independently; motion-complete
        # events from the actor alone never qualify a physical key operation.
        checks.update(actual_requested_switches=labels==expected,
            exact_process_replay=process.console.events==recorded_process['events'] and
                process.receipts==recorded_process['receipts'] and
                process.console.operator_status()==recorded_process['final_status'],
            no_unprepared_acquisition=not process.receipts and not process.console.completed,
            continuous_walking_key_handoff=len(controller_record['handoff_events'])==1 and
                not controller_record['handoff_events'][0]['plant_reset'],
            all_keys_released=all(abs(float(data.joint('nicolet_key_slide_'+str(i)).qpos[0]))<.00005 for i in range(4)))
        key_summary=dict(actual_keys=labels,maximum_intended_penetration_m=max_key,
                         recorded_native_camera_frames=len(cameras),camera_images_independently_rerendered=False)
        if key_component:
            checks.pop('continuous_walking_key_handoff')
            checks['preceding_walking_not_credited']=not contract['key_component_initialization']['preceding_walking_or_key_continuity_credited']
    out.mkdir(parents=True, exist_ok=False)
    (out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    result = dict(scope=__doc__, passed_independent_station_step=bool(all(checks.values())),
        checks={name:bool(value) for name,value in checks.items()}, replayed_native_steps=len(controls),
        compared_states=compared, simulated_seconds=float(data.time), maximum_q_error=max_q, maximum_v_error=max_v,
        maximum_sensor_errors=sensor_error, maximum_sole_penetration_m=max_sole, maximum_other_penetration_m=max_other,
        minimum_sole_load_n=min_load, maximum_body_tilt_rad=max_tilt, maximum_body_drop_m=max_drop,
        minimum_body_height_m=min_height, maximum_joint_limit_excess_rad=max_joint, violations=violations,
        foot_displacements_m=foot_displacements.tolist(), foot_center_goal_error_m=goal_error, motor_limits=rows,
        station_route=route_summary,
        key_sequence=key_summary,
        world_sha256=sha(run/'world.xml'), trace_sha256=sha(run/'trace.npz'), sensors_sha256=sha(run/'sensors.npz'),
        source_world_sha256=sha(run/'world.xml'), source_trace_sha256=sha(run/'trace.npz'),
        contract_sha256=sha(run/'contract.json'), source_review_sha256=sha(run/'review.json'),
        source_urdf_sha256=sha(source), floor_import_sha256=sha(imported), verifier_sha256=sha(out/Path(__file__).name),
        qualified_loaded_navigation=False, qualified_visual_navigation=False, controller_isolation_qualified=False,
        qualified_complete_experiment=False)
    if key_mode:
        result['passed_independent_station_key_component' if key_component else 'passed_independent_station_key_sequence']=result['passed_independent_station_step']
    (out/'review.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(dict(passed=result['passed_independent_station_step'], checks=result['checks'])), flush=True)
    raise SystemExit(0 if result['passed_independent_station_step'] else 1)


if __name__ == '__main__':
    main()
