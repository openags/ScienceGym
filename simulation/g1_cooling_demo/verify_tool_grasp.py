"""Independently replay and evaluate a recorded full-G1 tool attempt.

The evaluator reads plant truth. Its verdict is never supplied to the actor.
A passing single attempt would still not grant repeated skill qualification.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import pickle
import subprocess
import sys
import time

import mujoco
import numpy as np


def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# Capture the bytes actually loaded, not a possibly edited file at report time.
VERIFIER_SHA256 = sha(__file__)


def recorded_camera_class(folder, contract):
    """Load hash-bound capture code, independent of later workspace edits."""
    camera = contract['camera_contract']
    modules = {}
    for name, digest in [('sensor_rendering', camera['depth_helper_sha256']),
                         ('tool_cameras', camera['renderer_sha256'])]:
        frozen = folder/'source_snapshot'/(name+'.py')
        path = frozen if frozen.exists() else Path(__file__).with_name(name+'.py')
        if sha(path) != digest:
            raise ValueError('Recorded camera source hash mismatch: '+name)
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        previous = sys.modules.get('sensor_rendering')
        try:
            if 'sensor_rendering' in modules:
                sys.modules['sensor_rendering'] = modules['sensor_rendering']
            # Compile the checked bytes directly; do not trust stale bytecode.
            exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
        finally:
            if previous is None: sys.modules.pop('sensor_rendering', None)
            else: sys.modules['sensor_rendering'] = previous
        modules[name] = module
    return modules['tool_cameras'].ToolCameras


def retained_tool_loaded(loaded, support_force, height, minimum_lift, in_loaded_route):
    """Initial pickup needs a lift; subsequent carrying needs unsupported load."""
    return loaded and support_force < .01 and (in_loaded_route or height >= minimum_lift)


def carry_reference_index(contract, events, times):
    """Select a recorded stance, excluding preceding unloaded travel.

    The handoff event is checked against frozen isolated-controller replay.
    Missing, duplicate or off-grid handoffs cannot establish a carry origin.
    Historical standalone carrying contracts retain their initial stance.
    """
    reference = contract['carry_contract'].get('reference_state', 'initial_state')
    if reference == 'initial_state':
        return 0
    if reference != 'sensor_based_pickup_handoff' or contract.get('actor_module') != 'station_pickup_actor':
        raise ValueError('Unsupported carrying reference state')
    marks = [e for e in events if e.get('kind') == reference]
    if len(marks) != 1 or not np.isfinite(marks[0]['time_s']):
        return None
    index = int(np.argmin(abs(times-marks[0]['time_s'])))
    if abs(float(times[index])-marks[0]['time_s']) > 1e-8:
        return None
    return index


def difference(a, b):
    if isinstance(a, dict):
        if not isinstance(b, dict) or set(a) != set(b): return float('inf')
        return max([difference(a[k], b[k]) for k in a]+[0.])
    if isinstance(a, (list, tuple)):
        if not isinstance(b, (list, tuple)) or len(a) != len(b): return float('inf')
        return max([difference(x, y) for x, y in zip(a, b)]+[0.])
    if isinstance(a, np.ndarray):
        try:
            aa, bb = np.asarray(a), np.asarray(b)
            if aa.shape != bb.shape: return float('inf')
            if aa.dtype.kind == 'b': return 0. if np.array_equal(aa, bb) else float('inf')
            return float(np.max(abs(aa-bb), initial=0.))
        except (TypeError, ValueError): return float('inf')
    if isinstance(a, (float, int, np.number)) and not isinstance(a, bool): return abs(float(a)-float(b))
    return 0. if a == b else float('inf')


def controller(folder, report_name='controller_replay.json'):
    if Path(report_name).name != report_name or not report_name.endswith('.json'):
        raise ValueError('Controller report must be a JSON filename within the recording')
    result = json.loads((folder/'result.json').read_text())
    contract = json.loads((folder/'contract.json').read_text())
    assert sha(folder/'contract.json') == result['contract_sha256']
    assert sha(folder/'sensors.npz') == result['sensors_sha256']
    assert sha(folder/'responses.pkl') == result['responses_sha256']
    sensor = dict(np.load(folder/'sensors.npz'))
    # This is a locally generated, hash-pinned run artifact, not untrusted input.
    responses = pickle.loads((folder/'responses.pkl').read_bytes())
    receipt = json.loads((folder/'actor_isolation.json').read_text())
    if 'actor_isolation_sha256' in contract:
        assert sha(folder/'actor_isolation.json') == contract['actor_isolation_sha256']
        assert sha(folder/'policy_source/tool_prior.json') == contract['controller_prior_sha256']
        for name,digest in contract['source_snapshot_sha256'].items(): assert sha(folder/'source_snapshot'/name)==digest
    for name, digest in receipt['source_modules'].items(): assert sha(folder/'actor_bundle/code'/name) == digest
    assert sha(folder/'actor_bundle/model/world.xml') == receipt['bundled_model_sha256']
    for item in receipt.get('input_files', []):
        assert sha(folder/item['path']) == item['sha256']
    actor = contract.get('actor_module', 'tool_grasp_actor')
    assert actor in {'tool_grasp_actor', 'dex3_tool_actor','visual_tool_actor','carry_tool_actor','station_pickup_actor','pickup_transport_actor','pickup_groot_actor','active_pickup_sample_actor'}
    visual=bool(contract.get('observed_approach',False));camera_index=[]
    if visual:
        assert sha(folder/'camera_index.json')==result['camera_index_sha256']
        camera_index=json.loads((folder/'camera_index.json').read_text())
        for row in camera_index:assert sha(folder/row['file'])==row['sha256']
    command = receipt['command_prefix']+[sys.executable, '/actor/'+actor+'.py', '--model', '/model/world.xml']
    error = 0.; compared = 0; failure = None;camera_frames_replayed=0
    retained_events = []; response = {}; event_error = None
    with (folder/(Path(report_name).stem+'_stderr.log')).open('wb') as log:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, env=receipt['environment'])
        try:
            for i, expected in enumerate(responses):
                packet = {k: v[i] for k, v in sensor.items()}
                if visual:
                    if contract.get('carrying_sample_approach_contract'):
                        packet.update(sample_head_rgb=None,sample_head_depth=None)
                    frame=int(packet.pop('camera_frame_id'))
                    if frame>=0:
                        entry=camera_index[frame]
                        assert entry['id']==frame and abs(entry['time_s']-float(packet['time_s']))<1e-9
                        with np.load(folder/entry['file']) as values:packet.update({k:values[k] for k in values.files})
                        camera_frames_replayed+=1
                    else:packet.update(head_rgb=None,head_depth=None)
                pickle.dump(packet, process.stdin, protocol=5); process.stdin.flush()
                response = pickle.load(process.stdout)
                # Match the recorder: terminal exception replies may omit
                # events, while its event file retains the last actual list.
                if 'events' in response:
                    retained_events = response['events']
                actual = {k: v for k, v in response.items() if k != 'events'}
                error = max(error, difference(expected, actual)); compared += 1
                if response['error']: break
            expected_events = json.loads((folder/'events.json').read_text())
            # Older tool recordings predate the result-level event digest.
            # Still compare their full history against the replayed actor;
            # report the missing historical pin instead of inventing one.
            if result.get('events_sha256') is not None:
                assert sha(folder/'events.json') == result['events_sha256']
            event_error = difference(expected_events, retained_events)
            error = max(error, event_error)
        except Exception as exc: failure = str(exc)
        finally:
            process.stdin.close()
            try: process.wait(timeout=15)
            except subprocess.TimeoutExpired: process.kill(); process.wait()
    report = dict(passed=failure is None and compared == len(responses) == len(sensor['time_s']) and error < 1e-10,
        failure=failure, compared=compared, responses=len(responses), sensor_packets=len(sensor['time_s']),
        maximum_response_error=None if not np.isfinite(error) else error,
        final_event_history_error=None if event_error is None or not np.isfinite(event_error) else event_error,
        event_history_sha256=sha(folder/'events.json'),
        event_history_pinned_by_recording=result.get('events_sha256') is not None,
        recorded_actor_error=response.get('error'), recorded_execution_failure=result['failure'],
        replayed_frozen_isolated_actor=True, verifier_sha256=VERIFIER_SHA256, qualified_grasp=False)
    if visual:
        report.update(camera_frames_replayed=camera_frames_replayed,camera_frames_recorded=len(camera_index))
        report['passed']=bool(report['passed'] and camera_frames_replayed==len(camera_index)>0)
    (folder/report_name).write_text(json.dumps(report, indent=2)+'\n')
    return report


def physics(folder, report_name='physical_review.json', material_tip_endpoints=False):
    if Path(report_name).name!=report_name or not report_name.endswith('.json'):
        raise ValueError('Physics report must be a local JSON filename')
    result = json.loads((folder/'result.json').read_text()); contract = json.loads((folder/'contract.json').read_text())
    assert sha(folder/'contract.json') == result['contract_sha256']
    assert sha(folder/'trace.npz') == result['trace_sha256']
    assert sha(folder/'sensors.npz') == result['sensors_sha256']
    assert sha(folder/'world.xml') == contract['model_sha256']
    if contract.get('sample_tip_contact_revision') is not None:
        from sample_tip_response_revision import verify
        verify(folder,contract)
    trace = dict(np.load(folder/'trace.npz')); sensor = dict(np.load(folder/'sensors.npz'))
    plugins = contract.get('collision_plugins', [])
    if plugins:
        from frozen_collision_plugins import load, require_stateless
        load(plugins, contract['source_snapshot_sha256']['frozen_collision_plugins.py'])
    m = mujoco.MjModel.from_xml_path(str(folder/'world.xml')); d = mujoco.MjData(m)
    if plugins: require_stateless(m)
    d.qpos[:] = trace['qpos'][0]; d.qvel[:] = trace['qvel'][0]; mujoco.mj_forward(m, d)
    d.qacc_warmstart[:] = trace['qacc_warmstart'][0]
    worker_threads=int(contract.get('physics_worker_threads',0))
    if worker_threads not in {0,2,4,8}:raise ValueError('Invalid recorded native worker count')
    if worker_threads:mujoco.mju_threadpool(d,worker_threads)
    robot = {m.body('pelvis').id}; tool = {m.body('tweezer').id}
    for b in range(m.nbody):
        if m.body_parentid[b] in robot: robot.add(b)
        if m.body_parentid[b] in tool: tool.add(b)
    robot_motor_ids=np.arange(m.nu);device_review=None
    if contract.get('laboratory_actuation'):
        from laboratory_actuation import LaboratoryActuation
        public=mujoco.MjModel.from_xml_path(str(folder/'controller_model/world.xml'))
        mapping=LaboratoryActuation(m,public,vacuum_contact=True)
        declaration=contract['laboratory_actuation']
        assert declaration['device_mode']=='idle_only' and declaration['robot_motor_ids']==mapping.motor_ids.tolist()
        assert declaration['device_contact_channels']==mapping.device_ids
        assert declaration['source_sha256']==sha(folder/'source_snapshot/laboratory_actuation.py')
        robot_motor_ids=mapping.motor_ids
        device_review=dict(mode='idle_only',channels=mapping.device_ids,
            all_recorded_commands_zero=bool(np.all(trace['ctrl'][:,list(mapping.device_ids.values())]==0.)),
            helper_sha256=sha(Path(__file__).with_name('laboratory_actuation.py')))
    allowed = {m.body(n).id for n in contract['allowed_tool_contact_bodies']}
    tray = m.body('carrier_tray').id
    imported_path = folder/'laboratory_import.json'
    if imported_path.exists():
        assert sha(imported_path) == contract['laboratory_import_sha256']
    else: imported_path = Path(__file__).parent/'runs/ftir_approach_11/laboratory_import.json'
    imported = json.loads(imported_path.read_text())
    floor = {p['geom'] for p in imported['parts'] if p['source_part'] in {'indoor_floor', 'annex_floor', 'outdoor_floor', 'outdoor_access_path'}}
    bench = {p['geom'] for p in imported['parts'] if p['source_part'] == 'ftir_bench_worktop'}
    # Define physical material endpoints from the undeformed tool, not from
    # the already settled or grasped shape whose gap is being evaluated.
    rest = mujoco.MjData(m); rest.qpos[:] = trace['qpos'][0]
    for j in range(m.njnt):
        if int(m.jnt_bodyid[j]) in tool and m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE:
            rest.qpos[m.jnt_qposadr[j]] = 0.
    mujoco.mj_kinematics(m, rest); endpoints = {}
    root = m.body('tweezer').id
    for label, sign in [('negative', -1.), ('positive', 1.)]:
        b = max((b for b in tool if m.body(b).name.startswith(label+'_beam_')), key=lambda b: m.body(b).name)
        point = rest.xpos[root]+rest.xmat[root].reshape(3, 3)@np.array([-.130, sign*.004, 0.])
        endpoints[label] = (b, rest.xmat[b].reshape(3, 3).T@(point-rest.xpos[b]))
    endpoint_review=None
    if material_tip_endpoints:
        from tweezer_material_endpoints import endpoints as material_endpoints
        endpoints,endpoint_review=material_endpoints(m,trace['qpos'][0])
        helper=Path(__file__).with_name('tweezer_material_endpoints.py');digest=sha(helper)
        frozen=folder/('tweezer_material_endpoints_'+digest[:12]+'.py')
        if frozen.exists():assert sha(frozen)==digest
        else:frozen.write_bytes(helper.read_bytes())
        endpoint_review['helper_sha256']=digest
    joint = m.joint('tweezer_free'); qtool = int(joint.qposadr[0]); vtool = int(joint.dofadr[0])
    initial_z = float(trace['qpos'][0, qtool+2]); dt = float(m.opt.timestep);initial_dt=dt
    limits = contract['physical_acceptance']
    dex3 = contract.get('hand_kind') == 'unitree_three_finger'
    from tool_replay_contacts import ToolReplayContacts
    contact_reader=ToolReplayContacts(m,robot,tool,allowed,tray,floor,bench,limits,dex3)
    limited_ids=np.array([j for j in range(m.njnt) if m.jnt_limited[j] and int(m.jnt_bodyid[j]) in robot])
    limited_addresses=m.jnt_qposadr[limited_ids];limited_ranges=m.jnt_range[limited_ids]
    contact_helper_sha256=sha(Path(__file__).with_name('tool_replay_contacts.py'))
    frozen_helper=folder/('tool_replay_contacts_'+contact_helper_sha256[:12]+'.py')
    if frozen_helper.exists():assert sha(frozen_helper)==contact_helper_sha256
    else:frozen_helper.write_bytes(Path(__file__).with_name('tool_replay_contacts.py').read_bytes())
    visual=bool(contract.get('observed_approach',False));cameras=None;sample_cameras=None;camera_index=[]
    camera_depth_error=0.;camera_rgb_error=0.;compared_camera_frames=0
    sample_rgb_error=sample_depth_error=0.;sample_frame_times=[]
    if visual:
        ToolCameras=recorded_camera_class(folder,contract)
        assert sha(folder/'camera_index.json')==result['camera_index_sha256']
        camera_index=json.loads((folder/'camera_index.json').read_text())
        for row in camera_index:assert sha(folder/row['file'])==row['sha256']
        cameras=ToolCameras(m)
        if contract.get('carrying_sample_approach_contract'):sample_cameras=ToolCameras(m,height=720,width=1280)
    encoder_names = [m.joint(j).name for j in range(m.njnt) if int(m.jnt_bodyid[j]) in robot and m.jnt_type[j] == mujoco.mjtJoint.mjJNT_HINGE]
    qerr = verr = sensor_error = max_pen = support_pen = max_force = joint_excess = 0.
    bilateral = held_lift = final_support = 0.; min_gap = float('inf'); peak_height = 0.; unexpected_load = 0.
    unexpected = []; samples = []; released = []; minimum_height = float('inf'); minimum_upright = 1.
    groot_transport=contract.get('task')=='visual_pickup_groot_transport'
    loaded_station=groot_transport or contract.get('task')=='visual_pickup_loaded_station_route'
    carrying=loaded_station or contract.get('task')=='visual_pickup_loaded_out_and_back_release'
    if carrying:
        carry_limits=contract['carry_contract']
        carry_events=json.loads((folder/'events.json').read_text())
        assert sha(folder/'events.json') == result['events_sha256']
        carry_origin_index=carry_reference_index(contract,carry_events,trace['time'])
        carry_reference_valid=carry_origin_index is not None
        carry_origin_index=0 if carry_origin_index is None else carry_origin_index
        carry_reference=mujoco.MjData(m)
        carry_reference.qpos[:]=trace['qpos'][carry_origin_index]
        mujoco.mj_kinematics(m,carry_reference)
        carry_origin_xy=trace['qpos'][carry_origin_index,:2].copy()
        carry_phases={e['phase']:e['time_s'] for e in carry_events if 'phase' in e}
        carry_start=carry_phases.get('carry_preload',carry_phases.get('carry_raise',float('inf')))
        carry_end=carry_phases.get('lower',float(trace['time'][-1]))
        forward=carry_reference.body('pelvis').xmat.reshape(3,3)[:2,0].copy();forward/=np.linalg.norm(forward)
        sole_ids=[m.site(s+'_sole').id for s in ['left','right']]
        sole_floor=carry_reference.site_xpos[sole_ids,2].copy();sole_lifts=np.zeros(2)
        base_excursion=0.;lost_load=0.;maximum_lost_load=0.;held_carry_s=0.
        wrist_tool_initial=None;wrist_tool_drift=0.
        wrist_rotation_initial=None;wrist_rotation_change=0.
        prelift_loaded_s=0.
        first_lift=carry_phases.get('lift',float('inf'))
    if loaded_station:
        route_limits=contract['groot_transport_contract' if groot_transport else 'loaded_station_route_contract']
        groot_navigation=bool(groot_transport and route_limits['request'].get('navigation_request'))
        station_arrival=contract.get('carrying_station_arrival_contract')
        handoffs=[e for e in carry_events if e.get('kind')==('sensor_based_groot_loaded_handoff' if groot_transport else 'sensor_based_loaded_route_handoff')]
        route_start=handoffs[0]['time_s'] if len(handoffs)==1 else float('inf')
        route_relative=None;route_drift=0.;route_held_s=0.;route_start_yaw=None;route_start_xy=None
        route_open_marks=[e for e in carry_events if e.get('kind')=='sensor_based_retained_tool_opening']
        route_closed_end=route_open_marks[0]['time_s'] if (contract.get('retained_tool_opening_contract') and len(route_open_marks)==1) else float('inf')
    cycle_contract=contract.get('retained_specimen_contract');cycle_marks=[]
    coupon_lift=coupon_held=coupon_support=0.;coupon_paint=[];coupon_foreign=[];coupon_violations=[]
    if cycle_contract:
        cycle_contract=dict(cycle_contract)
        if cycle_contract['request'].get('adaptive_completion'):
            from sample_completion_window import end_from_release
            cycle_contract['cycle_duration_s']=end_from_release(carry_events,cycle_contract['cycle_duration_s'])
            cycle_contract['final_support_window_start_s']=cycle_contract['cycle_duration_s']-1.
        assert sha(folder/'retained_sample_review.json')==result['retained_sample_review_sha256']
        cycle_marks=[e for e in carry_events if e.get('kind')=='sensor_based_sample_cycle_handoff']
        cycle_begin=cycle_marks[0]['time_s'] if len(cycle_marks)==1 else float('inf')
        coupon=m.body(cycle_contract['body']).id;coupon_initial=d.body(coupon).xpos.copy()
        coupon_relevant=np.isin(m.geom_bodyid,list(tool|{coupon}));coupon_force=np.zeros(6)
    period_changes={0:dt};period_records=[]
    if contract.get('integration_period_schedule'):
        schedule=contract['integration_period_schedule']
        assert sha(folder/'integration_period_transitions.json')==result['integration_period_transitions_sha256']
        period_records=json.loads((folder/'integration_period_transitions.json').read_text())
        assert period_records and period_records[0]==dict(native_step=0,time_s=float(trace['time'][0]),period_s=dt)
        assert schedule['initial_period_s']==dt and schedule['control_period_s']==contract['control_period_s']
        assert len(period_records)==1+(len(cycle_marks)==1)
        if len(cycle_marks)==1:
            transition=period_records[1];index=transition['native_step']
            assert 0<index<len(trace['time']) and abs(trace['time'][index]-transition['time_s'])<1e-8
            assert abs(transition['time_s']-cycle_marks[0]['time_s'])<1e-8
            assert transition['period_s']==schedule['sample_period_s']==cycle_contract['request']['physics_timestep_s']
            assert transition['period_s'] in {.00005,.000025,.0000125,dt} and transition['period_s']<=dt
            period_changes[index]=transition['period_s']
    started = time.monotonic(); compared_sensors = 0
    def observe():
        packet = dict(time_s=float(d.time), joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in encoder_names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in encoder_names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(), imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        if not dex3:
            packet['right_touch_n'] = np.array([d.sensor(n+'_touch').data[0] for n in
                ['right_index_force_sensor_'+str(k) for k in range(1,4)]+['right_thumb_force_sensor_'+str(k) for k in range(1,5)]])
        return packet
    def compare_packet(row):
        nonlocal sensor_error,compared_sensors,camera_depth_error,camera_rgb_error,compared_camera_frames
        nonlocal sample_rgb_error,sample_depth_error
        expected={k:v[row] for k,v in sensor.items() if k!='camera_frame_id'}
        sensor_error=max(sensor_error,difference(expected,observe()));compared_sensors+=1
        if visual and int(sensor['camera_frame_id'][row])>=0:
            frame=int(sensor['camera_frame_id'][row]);entry=camera_index[frame]
            assert entry['id']==frame and abs(entry['time_s']-float(d.time))<1e-8
            actual=cameras.read(d)
            with np.load(folder/entry['file']) as expected:
                camera_rgb_error=max(camera_rgb_error,float(np.max(abs(actual['head_rgb'].astype(float)-expected['head_rgb'].astype(float)))))
                camera_depth_error=max(camera_depth_error,float(np.max(abs(actual['head_depth']-expected['head_depth']))))
                if 'sample_head_depth' in expected:
                    assert sample_cameras is not None and 'sample_head_rgb' in expected
                    detail=sample_cameras.read(d)
                    sample_rgb_error=max(sample_rgb_error,float(np.max(abs(detail['head_rgb'].astype(float)-expected['sample_head_rgb'].astype(float)))))
                    sample_depth_error=max(sample_depth_error,float(np.max(abs(detail['head_depth']-expected['sample_head_depth']))))
                    sample_frame_times.append(float(d.time))
            compared_camera_frames+=1
    next_sensor_step=0;control_steps=0
    for i in range(len(trace['time'])-1):
        if i in period_changes:dt=float(period_changes[i]);m.opt.timestep=dt
        assert abs(trace['time'][i+1]-trace['time'][i]-dt)<1e-10
        control_tick=i==next_sensor_step
        if control_tick and compared_sensors < len(sensor['time_s']):
            compare_packet(compared_sensors)
            next_sensor_step=i+round(contract['control_period_s']/dt);control_steps+=1
        d.ctrl[:] = trace['ctrl'][i]; mujoco.mj_step(m, d)
        qerr = max(qerr, float(np.max(abs(d.qpos-trace['qpos'][i+1]))))
        verr = max(verr, float(np.max(abs(d.qvel-trace['qvel'][i+1]))))
        forces = {'index': 0., 'thumb': 0., **({'middle': 0.} if dex3 else {})}; support_force = 0.
        contact_metrics=contact_reader.measure(d)
        forces=contact_metrics['forces'];support_force=contact_metrics['support_force']
        unexpected_load=max(unexpected_load,contact_metrics['unexpected_load'])
        max_pen=max(max_pen,contact_metrics['hand_pen']);support_pen=max(support_pen,contact_metrics['support_pen'])
        unexpected.extend(dict(time_s=float(trace['time'][i]),**item) for item in contact_metrics['violations'][:max(0,30-len(unexpected))])
        if cycle_contract:
            coupon_tool=coupon_supported=False
            for ci in np.flatnonzero(np.any(coupon_relevant[d.contact.geom],axis=1)):
                contact=d.contact[int(ci)];bodies=list(map(int,m.geom_bodyid[contact.geom]));bs=set(bodies)
                names=[m.geom(int(g)).name for g in contact.geom]
                mujoco.mj_contactForce(m,d,int(ci),coupon_force)
                if coupon in bs:
                    if contact.dist<-limits['maximum_other_penetration_m'] and len(coupon_violations)<20:
                        coupon_violations.append(dict(time_s=float(trace['time'][i]),parts=names,depth_m=-float(contact.dist)))
                    if bs&(robot|tool) and any(n.startswith(cycle_contract['protected_coating_prefix']) for n in names) and len(coupon_paint)<20:
                        coupon_paint.append(dict(time_s=float(trace['time'][i]),parts=names))
                    if coupon_force[0]>.001:
                        coupon_tool|=bool(bs&tool);coupon_supported|=bool(bs-{coupon}-tool)
                if trace['time'][i]>=cycle_begin and sum(b in tool for b in bodies)==1 and not bs&allowed and coupon not in bs and coupon_force[0]>cycle_contract['maximum_foreign_tool_support_n'] and len(coupon_foreign)<20:
                    coupon_foreign.append(dict(time_s=float(trace['time'][i]),parts=names,force_n=float(coupon_force[0])))
            if trace['time'][i]>=cycle_begin:
                lift=float(d.body(coupon).xpos[2]-coupon_initial[2]);coupon_lift=max(coupon_lift,lift)
                if coupon_tool and not coupon_supported and lift>cycle_contract['minimum_lift_m']:coupon_held+=dt
                if trace['time'][i]-cycle_begin>=cycle_contract['final_support_window_start_s'] and coupon_supported and not coupon_tool:coupon_support+=dt
        loaded = (forces['thumb'] > limits['minimum_thumb_load_n'] and
                  min(forces['index'],forces['middle']) > limits['minimum_each_opposing_finger_load_n']) if dex3 else min(forces.values()) > limits['minimum_bilateral_finger_load_n']
        if loaded: bilateral += dt
        if carrying and carry_limits.get('preload_before_lift'):
            window=carry_limits['minimum_native_loaded_before_lift_s']
            if first_lift-window<=trace['time'][i]<first_lift and loaded:prelift_loaded_s+=dt
        max_force = max(max_force, max(forces.values()))
        height = float(trace['qpos'][i, qtool+2]-initial_z); peak_height = max(peak_height, height)
        if loaded and height >= limits['minimum_actual_tool_lift_m'] and support_force < .01: held_lift += dt
        if carrying and carry_start<=trace['time'][i]<carry_end:
            # Initial pickup must demonstrate lift above its source tray.
            # Once the loaded route starts, a real grasp may lower relative to
            # that distant tray while remaining contact-held and unsupported.
            # Keep the native finger loads, forbidden contacts and wrist-drift
            # limits; source-tray height is not a contact-retention measurement.
            in_loaded_route=loaded_station and trace['time'][i]>=route_start
            held=retained_tool_loaded(loaded,support_force,height,limits['minimum_actual_tool_lift_m'],in_loaded_route)
            lost_load=0. if held else lost_load+dt
            maximum_lost_load=max(maximum_lost_load,lost_load)
            if held:
                held_carry_s+=dt
                base_excursion=max(base_excursion,float(-forward@(trace['qpos'][i,:2]-carry_origin_xy)))
                sole_lifts=np.maximum(sole_lifts,d.site_xpos[sole_ids,2]-sole_floor)
            wrist=d.site('right_wrist_reference')
            relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
            if wrist_tool_initial is None:wrist_tool_initial=relative.copy()
            wrist_tool_drift=max(wrist_tool_drift,float(np.linalg.norm(relative-wrist_tool_initial)))
            rotation=wrist.xmat.reshape(3,3)
            if wrist_rotation_initial is None:wrist_rotation_initial=rotation.copy()
            angle=float(np.arccos(np.clip((np.trace(rotation@wrist_rotation_initial.T)-1.)/2.,-1.,1.)))
            wrist_rotation_change=max(wrist_rotation_change,angle)
            if loaded_station and trace['time'][i]>=route_start:
                if route_relative is None:
                    route_relative=relative.copy()
                    R=d.body('pelvis').xmat.reshape(3,3)
                    route_start_yaw=float(np.arctan2(R[1,0],R[0,0]))
                    route_start_xy=d.qpos[:2].copy()
                if trace['time'][i]<route_closed_end:
                    route_drift=max(route_drift,float(np.linalg.norm(relative-route_relative)))
                if held:route_held_s+=dt
        points = {label: d.xpos[b]+d.xmat[b].reshape(3, 3)@point for label, (b, point) in endpoints.items()}
        gap = float(np.linalg.norm(points['positive']-points['negative']))
        if loaded: min_gap = min(min_gap, gap)
        if trace['time'][i] >= trace['time'][-1]-1.:
            released.append(gap)
            if (support_force >= limits.get('minimum_final_tool_support_force_n', .15)
                and max(forces.values()) <= limits.get('maximum_released_finger_force_n', .02)
                and np.linalg.norm(trace['qvel'][i, vtool:vtool+3]) <= limits.get('maximum_final_tool_speed_m_s', .005)):
                final_support += dt
        minimum_height = min(minimum_height, float(trace['qpos'][i, 2]))
        minimum_upright = min(minimum_upright, float(d.body('pelvis').xmat.reshape(3, 3)[2, 2]))
        values=trace['qpos'][i,limited_addresses]
        joint_excess=max(joint_excess,float(np.max(np.maximum(limited_ranges[:,0]-values,values-limited_ranges[:,1]),initial=0.)))
        if control_tick: samples.append([float(trace['time'][i]), height, gap, forces['index'], forces['thumb'], support_force]+([forces['middle']] if dex3 else []))
        if control_tick and (control_steps-1)%500==0: print('verify_tool', round(float(d.time), 3), 'wall_s', round(time.monotonic()-started, 1), 'q_error',qerr,'v_error',verr,flush=True)
    if compared_sensors == len(sensor['time_s'])-1 and abs(float(sensor['time_s'][-1])-d.time) < 1e-9:
        compare_packet(len(sensor['time_s'])-1)
    if cameras is not None:cameras.close()
    if sample_cameras is not None:sample_cameras.close()
    released_gap_target=limits.get('released_tip_gap_target_m',.008)
    checks = dict(attempt_completed=result['failure'] is None,
        exact_continuous_physics_replay=len(trace['time']) > 1 and max(qerr, verr) <= limits['maximum_replay_error'],
        native_sensor_replay=sensor_error <= 1e-10 and compared_sensors == len(sensor['time_s']),
        only_robot_actuators=all(int(m.jnt_bodyid[j]) in robot for j in m.actuator_trnid[robot_motor_ids, 0]) and m.nu == contract.get('actuator_count',41),
        only_robot_equalities=all(int(m.jnt_bodyid[j]) in robot for j in np.r_[m.eq_obj1id, m.eq_obj2id]),
        no_external_forces=not np.any(d.xfrc_applied) and not np.any(d.qfrc_applied),
        no_numerical_warnings=not any(d.warning.number), contact_bounds=not unexpected,
        bilateral_contact=bilateral >= limits['minimum_bilateral_contact_s'],
        tool_lifted_while_held=held_lift >= limits['minimum_lift_hold_s'],
        loaded_tool_closure=min_gap <= released_gap_target-limits['minimum_loaded_tip_closure_m'],
        released_gap_recovers=bool(released) and max(abs(g-released_gap_target) for g in released) <= limits['released_tip_gap_tolerance_m'],
        released_stable_support=final_support >= limits.get('final_released_support_hold_s', 1.)-dt*1.1,
        source_joint_limits=joint_excess <= limits['maximum_source_joint_limit_excess_rad'],
        supported_upright=minimum_height >= limits['minimum_pelvis_height_m'] and minimum_upright >= limits['minimum_upright_cosine'],
        bounded_finger_load=max_force <= limits['maximum_normal_force_n'])
    checks['no_unintended_hand_tool_load'] = unexpected_load <= limits.get('maximum_unintended_hand_tool_load_n', .05)
    if cycle_contract:
        checks.update(one_sample_cycle_handoff=len(cycle_marks)==1,
            original_coupon_lifted=coupon_lift>cycle_contract['minimum_lift_m'],
            original_coupon_held_without_external_support=coupon_held>=cycle_contract['minimum_unsupported_hold_s'],
            original_coupon_returned_to_support=coupon_support>=cycle_contract['minimum_final_support_s'],
            original_coupon_return_position=np.linalg.norm(d.body(coupon).xpos-coupon_initial)<cycle_contract['maximum_return_position_error_m'],
            original_coupon_paint_untouched=not coupon_paint,original_coupon_contact_bounds=not coupon_violations,
            no_foreign_tool_support_during_sample_cycle=not coupon_foreign)
        if len(cycle_marks)==1:
            mark=cycle_marks[0]
            checks.update(sample_cycle_request_unchanged=mark['request']==cycle_contract['request'],
                sample_cycle_without_reset=mark['plant_reset'] is False and mark['object_pose_input'] is False,
                sample_cycle_duration=abs(trace['time'][-1]-mark['time_s']-cycle_contract['cycle_duration_s'])<.002)
            observed=[e for e in carry_events if e.get('kind')=='sensor_based_held_sample_observation' and e['accepted']]
            checks['sample_level_and_return_observed']=len(observed)==2 and [e['phase'] for e in observed]==['level','replace']
            checks['held_sample_observations_from_native_frames']=len(observed)==2 and all(any(abs(t-e['time_s'])<1e-8 for t in sample_frame_times) for e in observed)
            if cycle_contract['request'].get('load_gated_release'):
                release=[e for e in carry_events if e.get('kind')=='sensor_based_release_feedback']
                checks['one_sensed_release_gate']=len(release)==1
                if len(release)==1:
                    gate=release[0]
                    checks['release_load_converged_before_retreat']=gate['maximum_load_error_n']<=.04 and gate['time_s']-mark['time_s']-gate['stable_since_s']>=.5-1e-8 and gate['native_contact_input'] is False
            if cycle_contract['request'].get('load_gated_lift'):
                grasp=[e for e in carry_events if e.get('kind')=='sensor_based_grasp_feedback']
                checks['one_sensed_grasp_gate']=len(grasp)==1
                if len(grasp)==1:
                    gate=grasp[0]
                    settling=cycle_contract['request'].get('load_settling')
                    if settling is None:
                        checks['grasp_load_converged_before_lift']=gate['maximum_load_error_n']<=.08 and gate['time_s']-mark['time_s']-gate['stable_since_s']>=.3-1e-8 and 17.<=gate['lift_start_s']<=25.0011 and gate['native_contact_input'] is False
                    else:
                        checks['grasp_load_converged_before_lift']=(gate['maximum_load_error_n']<=settling['maximum_load_error_n'] and
                            gate['time_s']-mark['time_s']-gate['stable_since_s']>=settling['stable_seconds']-1e-8 and
                            17.<=gate['lift_start_s']<=settling['deadline_s']+.0011 and gate['native_contact_input'] is False)
                        checks['grasp_load_window_stable']=gate['window_load_variation_n']<=settling['maximum_load_change_n_s']*settling['stable_seconds']
                        checks['load_gate_does_not_claim_contact']=gate.get('sample_contact_verified') is False
            balance_request=cycle_contract['request'].get('load_balance')
            if balance_request is not None:
                balances=[e for e in carry_events if e.get('kind')=='sensor_based_grip_balance_reference']
                checks['one_proprioceptive_grip_balance_reference']=len(balances)==1
                if len(balances)==1:
                    event=balances[0];reference=event['reference'];forces=reference['initial_force_proxy_n']
                    checks.update(grip_balance_uses_no_object_input=event['plant_reset'] is False and event['object_pose_input'] is False and reference['native_contact_input'] is False,
                        grip_balance_reference_consistent=abs(reference['initial_net_normal_proxy_n']-forces[0]+forces[1]+forces[2])<1e-10,
                        grip_balance_reference_bounded=abs(reference['residual_proxy_n'])<=balance_request['maximum_reference_balance_residual_n'],
                        grip_balance_reference_precedes_lift=len(grasp)==1 and mark['time_s']<event['time_s']<grasp[0]['time_s'])
    if device_review is not None:
        checks['only_robot_motor_commands']=checks.pop('only_robot_actuators') and len(robot_motor_ids)==43
        checks['declared_device_channel_inactive']=device_review['all_recorded_commands_zero']
    if dex3:
        assert contract['task'] in {'pickup_hold_replace_release','visual_pickup_loaded_out_and_back_release','visual_pickup_loaded_station_route','visual_pickup_groot_transport'} and limits['require_loaded_tool_closure'] is False
        del checks['loaded_tool_closure']
        del checks['bilateral_contact']
        checks['three_finger_contact'] = bilateral >= limits['minimum_three_finger_contact_s']
    if visual:
        checks['native_camera_replay']=compared_camera_frames==len(camera_index)>0 and camera_rgb_error==0. and camera_depth_error<=1e-7
        events=json.loads((folder/'events.json').read_text())
        phases={e['phase']:e['time_s'] for e in events if 'phase' in e}
        plans=[e for e in events if e.get('kind')=='observed_tool_plan']
        checks['observed_approach_before_grasp']=bool(len(plans)==1 and
            phases.get('approach',float('inf'))<phases.get('settle',-1)<phases.get('close',-1) and
            sum(e['time_s']<=phases.get('approach',-1) for e in camera_index)>=4)
    if carrying:
        expected=['carry_raise','carry_retract','carry_walk_out','carry_pause','carry_walk_back',
                  'carry_align','carry_extend','carry_descend','lower','release','withdraw','rest','finished']
        if loaded_station:
            expected=['carry_raise','carry_retract','carry_walk_out','carry_pause','finished']
            if contract.get('retained_observed_flip_contract'):
                expected=['carry_raise','carry_retract','carry_walk_out','carry_pause']
        if carry_limits.get('withdrawal_mode')=='body_translation':
            assert carry_limits['arm_withdrawal_m']==0.
            expected=[p for p in expected if p not in {'carry_retract','carry_extend'}]
            if not loaded_station:
                checks['held_wrist_orientation_stable']=(wrist_rotation_initial is not None and
                    wrist_rotation_change<=carry_limits['maximum_wrist_rotation_change_rad'])
        times=[carry_phases.get(p,float('nan')) for p in expected]
        if loaded_station and contract.get('retained_observed_flip_contract'):
            hover_end_marks=[e for e in carry_events if e.get('kind')=='sensor_based_retained_hover']
            times.append(hover_end_marks[0]['time_s'] if len(hover_end_marks)==1 else float('nan'))
        checks.update(carry_reference_established=carry_reference_valid,
            loaded_route_order=bool(np.isfinite(times).all() and np.all(np.diff(times)>0.)),
            base_moved_while_tool_held=base_excursion>=carry_limits['minimum_actual_base_excursion_m'],
            both_feet_stepped_while_tool_held=bool(np.all(sole_lifts>=carry_limits['minimum_each_sole_lift_m'])),
            carry_load_continuity=held_carry_s>0. and maximum_lost_load<=carry_limits['maximum_contiguous_lost_load_s'],
            carried_tool_wrist_drift=wrist_tool_initial is not None and wrist_tool_drift<=carry_limits['maximum_tool_wrist_position_drift_m'],
            returned_base=bool(carry_reference_valid and np.linalg.norm(trace['qpos'][-1,:2]-carry_origin_xy)<=carry_limits['maximum_final_base_xy_error_m']),
            returned_tool=bool(np.linalg.norm(trace['qpos'][-1,qtool:qtool+3]-trace['qpos'][0,qtool:qtool+3])<=carry_limits['maximum_final_tool_position_error_m']))
        if carry_limits.get('preload_before_lift'):
            configs=[e for e in carry_events if e.get('kind')=='carrying_force_before_lift']
            checks['carry_preload_before_lift']=bool(len(configs)==1 and
                carry_phases.get('close',float('inf'))<=configs[0]['time_s']<first_lift and
                prelift_loaded_s>=carry_limits['minimum_native_loaded_before_lift_s']-initial_dt-1e-9)
        elif carry_limits.get('preload_force_increase'):
            checks['carry_preload_before_motion']=carry_phases.get('carry_preload',float('inf'))<carry_phases.get('carry_raise',-1.)
    route_metrics=None
    if loaded_station:
        # This declared component ends holding the tool. Preserve all pickup,
        # contact, force, motor and continuity checks; do not report release.
        for name in ['released_gap_recovers','released_stable_support','returned_base','returned_tool']:
            del checks[name]
        handoff_valid=len(handoffs)==1 and route_relative is not None
        request=route_limits['request'];route_match=False;foot_error=yaw_error=float('inf')
        retreat=None;root_goal_error=None;waypoint_checks=[];coarse_end=None
        if handoff_valid and groot_transport:
            mark=handoffs[0];route_match=difference(mark['request'],request)<1e-12
            retreat=-float(np.dot(d.qpos[:2]-route_start_xy,[np.cos(route_start_yaw),np.sin(route_start_yaw)]))
            R=d.body('pelvis').xmat.reshape(3,3);final_yaw=float(np.arctan2(R[1,0],R[0,0]))
            yaw_error=abs(float(np.arctan2(np.sin(final_yaw-route_start_yaw),np.cos(final_yaw-route_start_yaw))))
            if groot_navigation:
                rotation=np.array([[np.cos(route_start_yaw),-np.sin(route_start_yaw)],
                    [np.sin(route_start_yaw),np.cos(route_start_yaw)]])
                origin=np.asarray(mark['estimated_origin_xy_m']);goals=[]
                for item in request['navigation_request']:
                    target_yaw=route_start_yaw+item['heading_offset_rad']
                    goals.append(dict(xy_m=(origin+rotation@item['goal_in_initial_heading_m']).tolist(),
                        yaw_rad=float(np.arctan2(np.sin(target_yaw),np.cos(target_yaw))),
                        speed_m_s=item.get('speed_m_s',.1),timeout_s=item.get('timeout_s',60.)))
                    if item.get('lateral_position_gain_per_s') is not None:
                        goals[-1]['lateral_position_gain_per_s']=float(item['lateral_position_gain_per_s'])
                route_match=route_match and difference(goals,mark['route'])<1e-6
                root_goal_error=float(np.linalg.norm(d.qpos[:2]-goals[-1]['xy_m']))
                yaw_error=abs(float(np.arctan2(np.sin(final_yaw-goals[-1]['yaw_rad']),np.cos(final_yaw-goals[-1]['yaw_rad']))))
                reached=[e for e in carry_events if e.get('kind')=='coarse_waypoint_reached']
                if station_arrival:
                    last=[e for e in reached if e.get('index')==len(goals)-1]
                    if len(last)!=1:raise ValueError('Missing coarse arrival before precise station approach')
                    coarse_end=float(last[0]['time_s'])
                    ci=int(np.searchsorted(trace['time'],coarse_end))
                    cq=trace['qpos'][ci];w,x,y,z=cq[3:7]
                    coarse_yaw=float(np.arctan2(2*(w*z+x*y),1-2*(y*y+z*z)))
                    root_goal_error=float(np.linalg.norm(cq[:2]-goals[-1]['xy_m']))
                    yaw_error=abs(float(np.arctan2(np.sin(coarse_yaw-goals[-1]['yaw_rad']),np.cos(coarse_yaw-goals[-1]['yaw_rad']))))
                for index,goal in enumerate(goals):
                    matches=[e for e in reached if e.get('index')==index]
                    valid=len(matches)==1
                    if valid:
                        event=matches[0];i=int(np.searchsorted(trace['time'],event['time_s']))
                        valid=(i<len(trace['time']) and route_start<=event['time_s']<=trace['time'][-1]
                            and abs(trace['time'][i]-event['time_s'])<.002
                            and np.linalg.norm(trace['qpos'][i,:2]-goal['xy_m'])<=route_limits['coarse_root_goal_tolerance_m'])
                    waypoint_checks.append(bool(valid))
                waypoint_checks.append(len(reached)==len(goals))
        elif handoff_valid:
            mark=handoffs[0];origin=np.asarray(mark['estimated_origin_xy_m'])
            expected_route=[]
            for segment in request:
                if segment['kind']=='walk':
                    expected_route.append(dict(kind='walk',goal_xy_m=(origin+segment['goal_offset_xy_m']).tolist(),
                        step_length_m=segment.get('step_length_m',.06)))
                else:expected_route.append(dict(kind='turn',relative_yaw_rad=segment['relative_yaw_rad']))
            route_match=difference(expected_route,mark['route'])<1e-12
            final_feet=np.mean([d.site(side+'_sole').xpos[:2] for side in ['left','right']],axis=0)
            foot_error=float(np.linalg.norm(final_feet-expected_route[-1]['goal_xy_m']))
            R=d.body('pelvis').xmat.reshape(3,3);final_yaw=float(np.arctan2(R[1,0],R[0,0]))
            target_yaw=route_start_yaw+sum(s.get('relative_yaw_rad',0.) for s in request)
            yaw_error=abs(float(np.arctan2(np.sin(final_yaw-target_yaw),np.cos(final_yaw-target_yaw))))
        route_duration=max(0.,float(trace['time'][-1])-route_start)
        checks.update(continuous_pickup_to_route_handoff=handoff_valid and carry_phases.get('carry_pause',float('inf'))<=route_start,
            declared_relative_route=route_match,
            loaded_route_arrival=((root_goal_error is not None and root_goal_error<=route_limits['coarse_root_goal_tolerance_m']) if groot_navigation
                else (retreat is not None and retreat>=route_limits['minimum_retreat_m'])) if groot_transport else foot_error<route_limits['final_foot_center_tolerance_m'],
            loaded_route_heading=yaw_error<(route_limits['maximum_final_heading_error_rad'] if groot_transport else .03),
            loaded_route_retention=handoff_valid and route_drift<=route_limits['maximum_tool_wrist_position_drift_m'],
            loaded_route_held_fraction=route_duration>0 and route_held_s>=route_limits['minimum_held_fraction']*route_duration)
        if groot_transport:
            if groot_navigation:
                checks['loaded_route_arrival']=root_goal_error is not None and root_goal_error<=route_limits['coarse_root_goal_tolerance_m']
                groot_duration=route_duration if coarse_end is None else coarse_end-route_start
                checks['groot_duration_completed']=0.<groot_duration<=request['duration_s']+.002
                checks['all_coarse_waypoints_reached']=bool(waypoint_checks and all(waypoint_checks))
                checks['settled_after_route']=bool(np.linalg.norm(d.qvel[:2])<route_limits['final_horizontal_speed_limit_m_s']
                    and abs(d.qvel[5])<route_limits['final_yaw_rate_limit_rad_s'])
            else:checks['groot_duration_completed']=abs(route_duration-request['duration_s'])<.002
            checks['groot_handoff_without_reset']=handoff_valid and handoffs[0]['plant_reset'] is False and handoffs[0]['object_pose_input'] is False
        if station_arrival:
            marks=[e for e in carry_events if e.get('kind')=='sensor_based_station_arrival_handoff']
            checks['one_depth_station_handoff']=len(marks)==1
            if len(marks)==1:
                sm=marks[0];goal=station_arrival['request']
                from station_entry_review import handoff_checks
                checks.update(handoff_checks(contract,carry_events,coarse_end,sm['time_s']))
                checks['depth_station_handoff_no_reset']=sm['plant_reset'] is False and sm['object_pose_input'] is False
                checks['depth_localization_accepted']=sm['localization']['registration']['accepted'] is True
                checks['station_route_declared_goal']=np.array_equal(sm['route'][-1]['goal_xy_m'],goal['foot_center_xy_m'])
                arm_marks=[e for e in carry_events if e.get('kind')=='sensor_based_station_arm_handoff']
                arrival_end=arm_marks[0]['time_s'] if arm_marks else trace['time'][-1]
                checks['station_arrival_duration']=0.<arrival_end-sm['time_s']<=goal.get('timeout_s',180.)+.002+(.2 if arm_marks else 0.)
                feet=np.mean([d.site(side+'_sole').xpos[:2] for side in ['left','right']],axis=0)
                foot_error=float(np.linalg.norm(feet-goal['foot_center_xy_m']))
                final_heading_error=abs(float(np.arctan2(np.sin(final_yaw-goal['heading_rad']),np.cos(final_yaw-goal['heading_rad']))))
                checks['precise_station_foot_center']=foot_error<station_arrival['foot_center_tolerance_m']
                checks['precise_station_heading']=final_heading_error<station_arrival['heading_tolerance_rad']
                checks['precise_station_settled']=np.linalg.norm(d.qvel[:6])<station_arrival['final_base_velocity_norm_limit']
        sample_contract=contract.get('carrying_sample_approach_contract')
        work_marks=[e for e in carry_events if e.get('kind')=='sensor_based_sample_work_handoff']
        # Boundary poses below come from the fully compared native trace.
        # They are offline evaluation inputs, never controller observations.
        stance_end_state=d
        if sample_contract and len(work_marks)==1:
            boundary=work_marks[0]['time_s'];idx=int(np.searchsorted(trace['time'],boundary))
            assert idx<len(trace['time']) and abs(trace['time'][idx]-boundary)<1e-8
            stance_end_state=mujoco.MjData(m);stance_end_state.qpos[:]=trace['qpos'][idx]
            stance_end_state.qvel[:]=trace['qvel'][idx];mujoco.mj_forward(m,stance_end_state)
        arm_contract=contract.get('carrying_station_arm_contract')
        active_contract=contract.get('active_retained_inspection_contract')
        active_marks=[e for e in carry_events if e.get('kind')=='sensor_based_active_inspection_handoff']
        def boundary_state(time_s):
            idx=int(np.searchsorted(trace['time'],time_s))
            if idx>=len(trace['time']) or abs(trace['time'][idx]-time_s)>1e-8:raise ValueError('Missing native boundary state')
            state=mujoco.MjData(m);state.qpos[:]=trace['qpos'][idx];state.qvel[:]=trace['qvel'][idx]
            mujoco.mj_forward(m,state);return state
        if arm_contract:
            from scipy.spatial.transform import Rotation
            marks=[e for e in carry_events if e.get('kind')=='sensor_based_station_arm_handoff']
            checks['one_sensor_arm_handoff']=len(marks)==1
            if len(marks)==1:
                mark=marks[0]
                arm_state=boundary_state(active_marks[0]['time_s']) if active_contract and len(active_marks)==1 else stance_end_state
                wrist=arm_state.site('right_wrist_reference')
                checks['arm_handoff_without_reset']=mark['plant_reset'] is False and mark['object_pose_input'] is False
                checks['arm_native_localization_accepted']=mark['localization']['registration']['accepted'] is True
                checks['arm_request_unchanged']=mark['request']==arm_contract['request'] and mark['screened_states']==61
                stand_marks=[e for e in carry_events if e.get('kind')=='sensor_based_station_stand_handoff']
                arm_end=stand_marks[0]['time_s'] if stand_marks else trace['time'][-1]
                if active_contract and len(active_marks)==1:arm_end=active_marks[0]['time_s']
                arm_overrun=arm_end-mark['time_s']-arm_contract['request']['motion_seconds']-4.
                allowed_wait=.202+(sample_contract['observation_deadline_s'] if sample_contract else 0.)
                checks['arm_motion_duration']=(-.002<=arm_overrun<=allowed_wait) if stand_marks else abs(arm_overrun)<.002
                checks['arm_target_reached']=np.linalg.norm(wrist.xpos-mark['target_position_m'])<arm_contract['position_tolerance_m']
                rotation_error=np.linalg.norm(Rotation.from_matrix(wrist.xmat.reshape(3,3)@np.asarray(mark['target_rotation_matrix']).T).as_rotvec())
                checks['arm_rotation_reached']=rotation_error<arm_contract['rotation_tolerance_rad']
        if active_contract:
            from scipy.spatial.transform import Rotation
            stand_marks=[e for e in carry_events if e.get('kind')=='sensor_based_station_stand_handoff']
            open_marks=[e for e in carry_events if e.get('kind')=='sensor_based_retained_tool_opening']
            opening_declared=bool(contract.get('retained_tool_opening_contract'))
            checks['one_active_inspection_handoff']=len(active_marks)==1
            checks['active_inspection_followed_by_stance']=bool(
                len(stand_marks)==1 and (not opening_declared or (
                    len(open_marks)==1 and len(active_marks)==1
                    and active_marks[0]['time_s']<open_marks[0]['time_s']<stand_marks[0]['time_s'])))
            if len(active_marks)==len(stand_marks)==1 and (not opening_declared or len(open_marks)==1):
                mark=active_marks[0];end=open_marks[0]['time_s'] if opening_declared else stand_marks[0]['time_s'];request=active_contract['request']
                elapsed=end-mark['time_s'];wrist=boundary_state(end).site('right_wrist_reference')
                checks.update(active_inspection_request_unchanged=mark['request']==request,
                    active_inspection_no_reset=mark['plant_reset'] is False and mark['object_pose_input'] is False,
                    active_inspection_path_screened=mark['sampled_states']==61 and bool(mark['planning']) and all(p['passed'] for p in mark['planning']),
                    active_inspection_endpoint_joint_margin=mark['minimum_endpoint_joint_margin_rad']>=.08,
                    active_inspection_duration=request['motion_seconds']+4.-.002<=elapsed<=request['motion_seconds']+4.+active_contract['observation_deadline_s']+.002,
                    active_inspection_position=np.linalg.norm(wrist.xpos-mark['target_position_m'])<active_contract['position_tolerance_m'],
                    active_inspection_rotation=np.linalg.norm(Rotation.from_matrix(wrist.xmat.reshape(3,3)@np.asarray(mark['target_rotation_matrix']).T).as_rotvec())<active_contract['rotation_tolerance_rad'])
        stand_contract=contract.get('carrying_station_stand_contract')
        if stand_contract:
            marks=[e for e in carry_events if e.get('kind')=='sensor_based_station_stand_handoff']
            checks['one_sensor_stand_handoff']=len(marks)==1
            if len(marks)==1:
                mark=marks[0];plan=mark['plan'];request=stand_contract['request']
                checks['stand_handoff_without_reset']=mark['plant_reset'] is False and mark['object_pose_input'] is False
                checks['stand_localization_accepted']=mark['localization']['registration']['accepted'] is True
                checks['stand_request_unchanged']=plan['request']==request and plan['sampled_states']==61
                checks['stand_initial_estimate_preserved']=plan['initial_estimate_preserved'] is True
                end=work_marks[0]['time_s'] if sample_contract and len(work_marks)==1 else trace['time'][-1]
                checks['stand_motion_duration']=abs(end-mark['time_s']-request['motion_seconds']-4.)<.002
                checks['stand_target_height_reached']=abs(stance_end_state.qpos[2]-plan['target_root_height_m'])<stand_contract['root_height_tolerance_m']
        if sample_contract:
            observation_marks=[e for e in carry_events if e.get('kind')=='sensor_based_rim_observation']
            hover_marks=[e for e in carry_events if e.get('kind')=='sensor_based_observed_rim_handoff']
            checks['one_same_episode_rim_observation']=len(observation_marks)==1
            checks['one_sample_work_and_hover_handoff']=len(work_marks)==len(hover_marks)==1
            checks['native_rim_rgbd_replay']=len(sample_frame_times)>0 and sample_rgb_error==0. and sample_depth_error==0.
            if len(observation_marks)==len(work_marks)==len(hover_marks)==1:
                observed=observation_marks[0];work=work_marks[0];hover=hover_marks[0];request=sample_contract['request']
                geometry=observed['observation'];plan=hover['plan']
                checks['observed_both_tips_and_sample']=geometry['distal_observation']['both_visible'] and geometry['specimen_observation']['candidate_found']
                checks['observation_from_compared_native_frame']=any(abs(t-observed['time_s'])<1e-8 for t in sample_frame_times)
                checks['observed_sample_handoff_order']=observed['time_s']<work['time_s']<hover['time_s']<trace['time'][-1]
                checks['sample_approach_without_reset']=all(e['plant_reset'] is False and e['object_pose_input'] is False for e in [observed,work,hover])
                checks['sample_approach_request_unchanged']=work['request']==request
                checks['sample_paths_screened']=work['sampled_states']==hover['sampled_states']==61 and all(row['passed'] for row in work['rows']+plan['rows'])
                checks['sample_initial_estimates_preserved']=work['initial_estimate_preserved'] is True and plan['initial_estimate_preserved'] is True
                if plan.get('waist_motion_limit_rad'):
                    limit=request.get('hover_waist_motion_limit_rad',0.)
                    checks['hover_waist_adjustment_declared']=0.<limit<=.05 and plan['waist_motion_limit_rad']==limit
                    checks['hover_planned_waist_motion_bounded']=0.<=plan['maximum_planned_waist_change_rad']<=limit+1e-10
                    checks['hover_waist_fallback_after_fixed_failure']=not any(row['passed'] for row in plan['preceding_fixed_waist_attempt']['rows'])
                checks['sample_work_duration']=abs(hover['time_s']-work['time_s']-request['work_motion_seconds']-4.)<.002
                end=cycle_marks[0]['time_s'] if len(cycle_marks)==1 else trace['time'][-1]
                checks['sample_hover_duration']=abs(end-hover['time_s']-request['hover_motion_seconds']-4.)<.002
                hover_end_state=d
                if len(cycle_marks)==1:
                    idx=int(np.searchsorted(trace['time'],end));assert abs(trace['time'][idx]-end)<1e-8
                    hover_end_state=mujoco.MjData(m);hover_end_state.qpos[:]=trace['qpos'][idx];mujoco.mj_forward(m,hover_end_state)
                target=np.asarray(plan['target_wrist']);wrist=hover_end_state.site('right_wrist_reference')
                checks['observed_hover_position_reached']=np.linalg.norm(wrist.xpos-target[:3])<sample_contract['position_tolerance_m']
                turn=Rotation.from_quat(target[3:],scalar_first=True).as_matrix()
                checks['observed_hover_rotation_reached']=np.linalg.norm(Rotation.from_matrix(wrist.xmat.reshape(3,3)@turn.T).as_rotvec())<sample_contract['rotation_tolerance_rad']
        route_metrics=dict(start_time_s=None if not np.isfinite(route_start) else route_start,
            held_seconds=route_held_s,maximum_wrist_relative_drift_m=route_drift,
            closed_carry_drift_end_s=None if not np.isfinite(route_closed_end) else route_closed_end,
            final_foot_center_error_m=None if not np.isfinite(foot_error) else foot_error,
            final_heading_error_rad=None if not np.isfinite(yaw_error) else yaw_error,
            groot_retreat_m=retreat,
            coarse_root_goal_error_m=root_goal_error,
            tool_return_evaluated=False,qualified_complete_experiment=False)
    report = dict(scope=__doc__, passed=bool(all(checks.values())), checks={k: bool(v) for k, v in checks.items()},
        contact_bookkeeping_helper_sha256=contact_helper_sha256,
        material_tip_measurement=endpoint_review,
        device_contact_channels=device_review,
        physics_worker_threads=worker_threads,
        max_q_replay_error=qerr, max_v_replay_error=verr, max_sensor_replay_error=sensor_error,
        compared_sensor_packets=compared_sensors, bilateral_contact_s=bilateral, held_lift_s=held_lift,
        peak_tool_height_change_m=peak_height, minimum_loaded_tip_gap_m=None if not np.isfinite(min_gap) else min_gap,
        final_released_support_s=final_support, maximum_finger_force_n=max_force,
        maximum_unintended_hand_tool_load_n=unexpected_load,
        maximum_joint_limit_excess_rad=float(joint_excess), unintended_contacts=unexpected,
        source_model_sha256=sha(folder/'world.xml'), source_trace_sha256=sha(folder/'trace.npz'),
        verifier_sha256=VERIFIER_SHA256,
        station_entry_review_sha256=sha(Path(__file__).with_name('station_entry_review.py')) if contract.get('carrying_station_arrival_contract') else None,
        qualified_grasp=False, qualified_paper_branch=False)
    if dex3:
        report['three_finger_contact_s'] = report.pop('bilateral_contact_s')
        report['tool_use_closure_evaluated'] = False
    if visual:report.update(compared_camera_frames=compared_camera_frames,maximum_rgb_error_uint8=camera_rgb_error,
        maximum_depth_error_m=camera_depth_error,qualified_approach=False)
    if contract.get('carrying_sample_approach_contract'):
        report.update(compared_sample_rgbd_frames=len(sample_frame_times),
            maximum_sample_rgb_error_uint8=sample_rgb_error,maximum_sample_depth_error_m=sample_depth_error)
    if cycle_contract:
        report['retained_sample_metrics']=dict(maximum_lift_m=coupon_lift,unsupported_hold_s=coupon_held,
            final_support_s=coupon_support,final_position_error_m=float(np.linalg.norm(d.body(coupon).xpos-coupon_initial)),
            paint_contacts=coupon_paint,contact_violations=coupon_violations,foreign_tool_contacts=coupon_foreign)
    if contract.get('integration_period_schedule'):report['replayed_integration_period_transitions']=period_records
    if loaded_station:
        report.update(scope='Independent continuous visual pickup and loaded station route component; ends holding the tool.',
            loaded_station_route_metrics=route_metrics,qualified_complete_experiment=False,
            retention_predicate_revision=dict(version='source_lift_then_contact_retention_v2',
                initial_lift_above_source_still_required=True,
                local_carry_before_route_keeps_original_lift_requirement=True,
                loaded_route_begin_s=route_start,
                loaded_route_requires='Original three-finger load thresholds and no tray support; contact violations and wrist drift checked independently',
                source_tray_height_is_not_a_route_retention_condition=True,
                force_drift_collision_and_gap_limits_changed=False,
                historical_reports_reclassified=False))
        if cycle_contract:
            report['scope']='Independent continuous visual tool pickup, laboratory transport, sensed sample approach and original-coupon pickup/return; no complete experiment or tool-return credit.'
    if carrying:
        report.update(qualified_carry=False,carry_metrics=dict(base_excursion_while_held_m=base_excursion,
            maximum_sole_lifts_while_held_m=sole_lifts.tolist(),held_carry_s=held_carry_s,
            maximum_contiguous_lost_load_s=maximum_lost_load,maximum_tool_wrist_position_drift_m=wrist_tool_drift))
        report['carry_metrics'].update(reference_state=carry_limits.get('reference_state','initial_state'),
            reference_established=carry_reference_valid,
            reference_time_s=float(trace['time'][carry_origin_index]) if carry_reference_valid else None,
            reference_base_xy_m=carry_origin_xy.tolist() if carry_reference_valid else None)
        if carry_limits.get('preload_before_lift'):report['carry_metrics']['native_prelift_loaded_s']=prelift_loaded_s
        if carry_limits.get('withdrawal_mode')=='body_translation':
            report['carry_metrics']['maximum_wrist_rotation_change_rad']=wrist_rotation_change
    sample_name='physical_samples.npz' if report_name=='physical_review.json' else Path(report_name).stem+'_samples.npz'
    np.savez_compressed(folder/sample_name, samples=np.asarray(samples))
    (folder/report_name).write_text(json.dumps(report, indent=2)+'\n')
    return report


if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('folder'); p.add_argument('--controller-only', action='store_true')
    p.add_argument('--physics-only', action='store_true')
    p.add_argument('--material-tip-endpoints',action='store_true',help='Measure the actual new tool terminal surfaces')
    p.add_argument('--physics-report',default='physical_review.json',help='Preserve earlier verification outputs under a distinct report filename')
    p.add_argument('--controller-report', default='controller_replay.json',
                   help='Separate report filename for an explicitly revised controller review')
    a = p.parse_args(); folder = Path(a.folder).resolve()
    if not a.physics_only: print(json.dumps(controller(folder, a.controller_report)), flush=True)
    if not a.controller_only: print(json.dumps(physics(folder,a.physics_report,a.material_tip_endpoints)), flush=True)
