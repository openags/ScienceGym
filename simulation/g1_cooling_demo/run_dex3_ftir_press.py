"""Run a fresh isolated G1/Dex3 key press in the unchanged complete laboratory.

Authored initial station and pointing posture receive no navigation/preparation
credit. The controller never receives device state or physics contact truth.
"""
import argparse
import hashlib
import json
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
import time

import mujoco
import numpy as np

from carry_tool_actor import declared_sole_support, public_support_prior
from isolation import prepare
from observations import robot_joints
from sensor_rendering import depth_renderer

HERE = Path(__file__).resolve().parent


def sha(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


def plain(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(type(value).__name__)


def run(source, frame, output, duration, com_lowering=0., leg_posture_weight=1., body_joint_damper=False,
        com_target_mode='sole_center', press_force=.45, press_depth=.001,
        physics_timestep=None, physics_threads=0, sleep_idle_keys=False, task_device_collision=False,
        target_key='BACKGROUND', measurement_scene=None, simplify_static_housings=False,
        compensate_finger_deflection=False,pointing_middle_curl=None,trajectory_feedforward=False,
        exterior_prior=None, preserve_key_contact=False,housing_clearance=.002,plan_waist=False,key_sequence=None):
    source, frame, out = map(lambda p:Path(p).resolve(), [source, frame, output])
    key_names=['SAMPLE','BACKGROUND','ENTER','STOP']
    key_sequence=list(key_sequence or [target_key])
    if not 1<=len(key_sequence)<=8 or any(k not in key_names for k in key_sequence):
        raise ValueError('Expected one to eight known physical keys')
    target_key=key_sequence[0]
    if target_key not in key_names:raise ValueError('Unknown FTIR key')
    key_index=key_names.index(target_key)
    target_label=['SAMPLE','BACKGROUND','OK / ENTER','STOP'][key_index]
    sequence_labels=[['SAMPLE','BACKGROUND','OK / ENTER','STOP'][key_names.index(k)] for k in key_sequence]
    if physics_timestep is not None and physics_timestep not in {.0001,.0002,.00025,.0005,.001}:
        raise ValueError('Physics step must divide the unchanged 1 ms control period')
    if physics_threads not in {0,2,4,8}:raise ValueError('Use zero, two, four or eight physics workers')
    source_contract = json.loads((source/'contract.json').read_text())
    assert sha(source/'world.xml') == source_contract['model_sha256']
    assert not source_contract.get('collision_plugins')
    scene=Path(measurement_scene).resolve() if measurement_scene else None
    binding=None
    if scene:
        if task_device_collision:raise ValueError('The measurement scene already declares its task collision scope')
        binding=json.loads((scene/'binding.json').read_text())
        assert binding['world_sha256']==sha(scene/'world.xml')
        assert binding['initial_state_sha256']==sha(scene/'initial_state.json')
        from frozen_collision_plugins import load
        load(binding['collision_plugins'],sha(HERE/'frozen_collision_plugins.py'))
    prior=None
    if exterior_prior:
        prior=Path(exterior_prior).resolve();receipt=json.loads((prior.parent/'review.json').read_text())
        assert scene and receipt['source_world_sha256']==binding['world_sha256']
        assert receipt['artifact_sha256']==sha(prior)
        assert not receipt['world_pose_exported'] and not receipt['device_state_exported']
    out.mkdir(parents=True, exist_ok=False)
    snapshot = out/'source_snapshot'
    snapshot.mkdir()
    modules = ['dex3_ftir_actor.py', 'dex3_ftir_hand.py', 'dex3_ftir_planning.py',
        'ftir_hand.py', 'ftir_vision.py', 'robot_source_meshes.py', 'source_proximity.py',
        'joint_rrt.py', 'tool_approach_planning.py', 'conic_balance.py']
    if prior:modules.append('ftir_exterior_prior.py')
    plant_modules=['idle_key_sleep.py'] if sleep_idle_keys else []
    if task_device_collision:
        plant_modules.extend(['device_contact_scope.py', 'scan_panel_collision.py'])
    if scene:plant_modules.append('frozen_collision_plugins.py')
    if simplify_static_housings:plant_modules.extend(['exterior_housing_collision.py','device_contact_scope.py'])
    if preserve_key_contact:plant_modules.append('key_contact_parameters.py')
    for name in sorted(set([Path(__file__).name, 'balance.py', 'observations.py',
                           'sensor_rendering.py', 'isolation.py', *modules, *plant_modules])):
        shutil.copyfile(HERE/name, snapshot/name)
    for name in ['world.xml', 'laboratory_import.json', 'model_inputs.json']:
        shutil.copyfile(source/name, out/name)
    if scene:
        shutil.copyfile(scene/'world.xml',out/'world.xml')
        shutil.copyfile(scene/'binding.json',out/'measurement_scene_binding.json')
        shutil.copyfile(scene/'initial_state.json',out/'measurement_initial_state.json')
    if physics_timestep is not None:
        import xml.etree.ElementTree as ET
        xml=ET.parse(out/'world.xml');xml.getroot().find('option').set('timestep',str(physics_timestep))
        xml.write(out/'world.xml',encoding='unicode')
    sleep_revision=None
    if sleep_idle_keys:
        from idle_key_sleep import bind
        sleep_revision=bind(out/'world.xml')
    task_device_revision=None
    if task_device_collision:
        from device_contact_scope import bind as bind_contact_scope
        from scan_panel_collision import bind as bind_panel
        scope_revision=bind_contact_scope(out/'world.xml')
        panel_revision=bind_panel(out/'world.xml', out/'laboratory_import.json')
        imported=json.loads((out/'laboratory_import.json').read_text())
        panel=next(p for p in imported['parts'] if p['instance']=='nicolet' and p['source_part']=='scan_panel')
        panel['contact_geoms']=panel_revision['proxy_geom_names']
        panel['contact']='task_proxy_with_four_recessed_button_wells'
        imported['task_device_collision_revision']=dict(scope=scope_revision, panel=panel_revision)
        (out/'laboratory_import.json').write_text(json.dumps(imported,indent=2)+'\n')
        task_device_revision=dict(scope=scope_revision, panel=panel_revision,
                                  laboratory_import_sha256=sha(out/'laboratory_import.json'))
    housing_revision=None
    if simplify_static_housings:
        from exterior_housing_collision import bind as bind_housings
        housing_revision=bind_housings(out/'world.xml')
    key_contact_revision=None
    if preserve_key_contact:
        from key_contact_parameters import bind as bind_key_contact
        key_contact_revision=bind_key_contact(out/'world.xml')
    shutil.copytree(source/'controller_model', out/'controller_model')
    m = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    d = mujoco.MjData(m)
    assert m.nu == 43 and m.neq == 0 and abs(round(.001/m.opt.timestep)*m.opt.timestep-.001)<1e-12
    if physics_threads:mujoco.mju_threadpool(d,physics_threads)
    with np.load(frame) as f:authored=f['authored_qpos'].copy()
    initial_revision=None
    if scene:
        source_model=mujoco.MjModel.from_xml_path(str(source/'world.xml'))
        assert authored.shape==(source_model.nq,)
        state=json.loads((scene/'initial_state.json').read_text())
        d.qpos[:]=state['qpos'];d.qvel[:]=state.get('qvel',np.zeros(m.nv))
        initial_q=d.qpos.copy();initial_v=d.qvel.copy();robot_bodies={m.body('pelvis').id}
        for b in range(m.nbody):
            if int(m.body_parentid[b]) in robot_bodies:robot_bodies.add(b)
        transferred=[];environment_q=[];environment_v=[]
        for j in range(m.njnt):
            width=7 if m.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE else 4 if m.jnt_type[j]==mujoco.mjtJoint.mjJNT_BALL else 1
            qw=int(m.jnt_qposadr[j]);vw=int(m.jnt_dofadr[j]);vn=6 if width==7 else 3 if width==4 else 1
            if int(m.jnt_bodyid[j]) in robot_bodies:
                old=source_model.joint(m.joint(j).name)
                assert old.type==m.joint(j).type
                d.qpos[qw:qw+width]=authored[old.qposadr[0]:old.qposadr[0]+width]
                d.qvel[vw:vw+vn]=0.;transferred.append(m.joint(j).name)
            else:
                environment_q.extend(range(qw,qw+width));environment_v.extend(range(vw,vw+vn))
        assert np.array_equal(d.qpos[environment_q],initial_q[environment_q])
        assert np.array_equal(d.qvel[environment_v],initial_v[environment_v])
        initial_revision=dict(source_binding_sha256=sha(out/'measurement_scene_binding.json'),
            initial_state_sha256=sha(out/'measurement_initial_state.json'),robot_joints_authored=transferred,
            environment_qpos_qvel_preserved=True,navigation_or_prior_actions_credited=False)
    else:d.qpos[:]=authored
    pointing_revision=None
    if pointing_middle_curl is not None:
        from dex3_ftir_hand import Dex3PointingHand
        pose={'right_hand_middle_'+str(i)+'_joint':float(value) for i,value in enumerate(pointing_middle_curl)}
        if len(pose)!=2:raise ValueError('Two middle-finger joint angles are required')
        Dex3PointingHand(m,pose)  # Check the unchanged official joint limits.
        pointing_revision={n:dict(before=float(d.joint(n).qpos[0]),after=value) for n,value in pose.items()}
        for n,value in pose.items():d.joint(n).qpos[0]=value
    mujoco.mj_forward(m, d)
    joints = robot_joints(m)
    names = [m.joint(j).name for j in joints]
    robot = {m.body('pelvis').id}
    for b in range(m.nbody):
        if int(m.body_parentid[b]) in robot:
            robot.add(b)
    imported = json.loads((out/'laboratory_import.json').read_text())
    support = public_support_prior(m, imported,
        source_contract['physical_acceptance']['maximum_sole_penetration_m'])
    bad = [dict(parts=[m.geom(int(g)).name for g in c.geom], distance_m=float(c.dist))
        for c in d.contact if c.dist < -.00002
        and any(int(m.geom_bodyid[int(g)]) in robot for g in c.geom)
        and not declared_sole_support(m, c, support)]
    (out/'initial_contact_review.json').write_text(json.dumps(dict(passed=not bad, violations=bad), indent=2)+'\n')
    if bad:
        raise ValueError('Initial robot contacts violate the original bounds')
    policy = out/'policy_source'
    policy.mkdir()
    setup = dict(root_qpos=d.qpos[:7].tolist(),
        joints={m.joint(j).name:float(d.qpos[m.jnt_qposadr[j]]) for j in joints},
        com_lowering_m=com_lowering, leg_posture_weight=leg_posture_weight,
        body_joint_damper=body_joint_damper,
        com_target_mode=com_target_mode,
        press_force_n=press_force,
        press_depth_m=press_depth,
        target_key_label=target_label,
        key_sequence=sequence_labels,
        compensate_finger_deflection=compensate_finger_deflection,
        trajectory_feedforward=trajectory_feedforward,
        housing_clearance_m=housing_clearance,
        plan_waist=plan_waist,
        exterior_prior_file='/model/policy/'+prior.name if prior else None,
        scope='Authored component starting pose; no executed navigation or preparation')
    setup_path = policy/'robot_setup.json'
    setup_path.write_text(json.dumps(setup, indent=2)+'\n')
    command = [sys.executable, str(HERE/'dex3_ftir_actor.py'), '--model',
        str(out/'controller_model/world.xml'), '--setup', '/model/policy/robot_setup.json']
    command, environment, isolation = prepare(out, out/'controller_model/world.xml',
        command, extra_modules=modules, policy_files=[setup_path]+([prior] if prior else []))
    thresholds = dict(key_press_m=.00024, key_return_m=.00005, minimum_press_s=.05,
        unintended_penetration_m=.00002, intended_pad_penetration_m=.00025,
        sole_penetration_m=.001, maximum_body_tilt_rad=.2,
        maximum_joint_limit_excess_rad=.01, maximum_replay_q_error=1e-9,
        maximum_replay_v_error=1e-8)
    robot_geom=np.array([int(m.geom_bodyid[g]) in robot for g in range(m.ngeom)])
    intended_bodies={m.body('right_hand_index_1_link').id,m.body('nicolet_key_'+str(key_index)).id}
    contact_violation=None
    contract = dict(scope=__doc__, hand_kind='unitree_three_finger',
        task='observed_'+target_key.lower()+'_key_press_withdraw_return', model_sha256=sha(out/'world.xml'),
        source_run=str(source), source_contract_sha256=sha(source/'contract.json'),
        authored_frame_sha256=sha(frame), setup_sha256=sha(setup_path),
        initial_qpos=d.qpos.tolist(), initial_qvel=d.qvel.tolist(),
        physical_timestep_s=float(m.opt.timestep), controller_period_s=.001,
        physics_worker_threads=physics_threads,
        native_idle_key_sleep_revision=sleep_revision,
        task_device_collision_revision=task_device_revision,
        measurement_scene_revision=initial_revision,static_housing_revision=housing_revision,
        key_contact_revision=key_contact_revision,
        collision_plugins=binding['collision_plugins'] if binding else [],
        camera_period_s=.1, camera_resolution=[640, 360],
        intended_finger_body='right_hand_index_1_link', intended_key_body='nicolet_key_'+str(key_index),
        intended_key_joint='nicolet_key_slide_'+str(key_index),target_key_label=target_label,physical_acceptance=thresholds,
        intended_key_sequence=[key_names.index(k) for k in key_sequence],
        plant_initializations=1,plant_resets_after_initialization=0,
        balance_development=dict(com_lowering_m=com_lowering, leg_posture_weight=leg_posture_weight,
                                body_joint_damper=body_joint_damper, com_target_mode=com_target_mode),
        press_force_feedforward_n=press_force,
        commanded_press_depth_m=press_depth,
        own_finger_deflection_compensation=compensate_finger_deflection,
        authored_pointing_revision=pointing_revision,
        unposed_exterior_prior_sha256=sha(prior) if prior else None,
        trajectory_feedforward=trajectory_feedforward,
        planning_housing_clearance_m=housing_clearance,
        planned_waist_joints=plan_waist,
        acceptance_basis='Unchanged key travel, dwell, return, contact and support bounds from verify_ftir_press.py; source embodiment rebound to Dex3 index',
        source_sha256={p.name:sha(p) for p in snapshot.iterdir()},
        actor_isolation_sha256=sha(out/'actor_isolation.json'), qualified_ftir_press=False)
    (out/'contract.json').write_text(json.dumps(contract, indent=2)+'\n')
    (out/'camera_frames').mkdir()
    color = mujoco.Renderer(m, height=360, width=640, max_geom=m.ngeom+1000)
    depth = depth_renderer(m, 360, 640)
    option = mujoco.MjvOption()
    option.geomgroup[3] = 0
    option.sitegroup[:] = 0
    stride, camera_stride = round(.001/m.opt.timestep), round(.1/m.opt.timestep)
    records, sensors, responses, cameras, events = [], [], [], [], []
    failure, response = None, {}
    active_key_index=key_index
    started = time.monotonic()
    with (out/'actor_stderr.log').open('w') as stderr, (out/'monitor.jsonl').open('w') as monitor:
        process = subprocess.Popen(command, env=environment, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=stderr, close_fds=True)
        try:
            for i in range(round(duration/m.opt.timestep)):
                if i % stride == 0:
                    packet = dict(time_s=float(d.time),
                        joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                        joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                        imu_quaternion=d.sensor('imu_orientation').data.copy(),
                        imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                    retained = dict(packet)
                    rgb, z, frame_id = None, None, -1
                    if i % camera_stride == 0:
                        color.update_scene(d, camera='head_rgb', scene_option=option)
                        rgb = color.render().copy()
                        depth.update_scene(d, camera='head_depth', scene_option=option)
                        z = depth.render().copy()
                        frame_id = len(cameras)
                        path = out/'camera_frames'/('%05d.npz' % frame_id)
                        np.savez_compressed(path, rgb=rgb, depth=z)
                        cameras.append(dict(id=frame_id, time_s=float(d.time),
                            file=str(path.relative_to(out)), sha256=sha(path)))
                    packet.update(rgb=rgb, depth=z)
                    retained['camera_frame_id'] = frame_id
                    sensors.append(retained)
                    pickle.dump(packet, process.stdin, protocol=5)
                    process.stdin.flush()
                    response = pickle.load(process.stdout)
                    events = response.get('events', events)
                    responses.append({k:v for k, v in response.items() if k != 'events'})
                    if response['error']:
                        raise RuntimeError(response['error'])
                    active_label=response['active_key_label']
                    if active_label not in sequence_labels:raise ValueError('Actor selected an undeclared key')
                    active_key_index=['SAMPLE','BACKGROUND','OK / ENTER','STOP'].index(active_label)
                    intended_bodies={m.body('right_hand_index_1_link').id,m.body('nicolet_key_'+str(active_key_index)).id}
                    d.ctrl[:] = response['torque']
                    if i % camera_stride == 0:
                        monitor.write(json.dumps(dict(time_s=float(d.time),
                            **{k:v for k, v in response.items() if k not in {'torque', 'events'}}), default=plain)+'\n')
                        monitor.flush()
                records.append((float(d.time), d.qpos.copy(), d.qvel.copy(), d.ctrl.copy(), d.qacc_warmstart.copy(),active_key_index))
                if response.get('policy_complete'):
                    break
                mujoco.mj_step(m, d)
                for ci in np.flatnonzero(np.any(robot_geom[d.contact.geom],axis=1)):
                    contact=d.contact[int(ci)]
                    if declared_sole_support(m,contact,support):bound=thresholds['sole_penetration_m']
                    elif set(map(int,m.geom_bodyid[contact.geom]))==intended_bodies:bound=thresholds['intended_pad_penetration_m']
                    else:bound=thresholds['unintended_penetration_m']
                    if contact.dist < -bound:
                        contact_violation=dict(time_s=float(d.time),parts=[m.geom(int(g)).name for g in contact.geom],
                            distance_m=float(contact.dist),allowed_m=bound)
                        raise RuntimeError('Private evaluator stopped a contact boundary violation')
                if not np.isfinite(d.qpos).all() or np.any(d.warning.number):
                    raise RuntimeError('Physics numerical failure')
                if d.qpos[2] < .6 or d.body('pelvis').xmat.reshape(3, 3)[2, 2] < .85:
                    raise RuntimeError('Body support lost')
                if np.any(d.xfrc_applied) or np.any(d.qfrc_applied):
                    raise RuntimeError('Unexpected external force')
                if i % round(.5/m.opt.timestep) == 0:
                    print('dex3_ftir', round(float(d.time), 3), response.get('policy_state'),
                          'wall_s', round(time.monotonic()-started, 1), flush=True)
            if not response.get('policy_complete'):
                failure = 'Duration exhausted before the press/return attempt ended'
            elif response.get('policy_failure'):
                failure = response['policy_failure']
        except Exception as error:
            failure = str(error)
            print('failed', failure, flush=True)
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            color.close()
            depth.close()
    if not records or abs(records[-1][0]-d.time) > 1e-12:
        records.append((float(d.time), d.qpos.copy(), d.qvel.copy(), d.ctrl.copy(), d.qacc_warmstart.copy(),active_key_index))
    np.savez_compressed(out/'trace.npz', **{k:np.asarray([r[i] for r in records])
        for i, k in enumerate(['time', 'qpos', 'qvel', 'ctrl', 'qacc_warmstart','active_key'])})
    np.savez_compressed(out/'sensors.npz', **{k:np.asarray([r[k] for r in sensors]) for k in sensors[0]})
    (out/'responses.pkl').write_bytes(pickle.dumps(responses, protocol=5))
    (out/'events.json').write_text(json.dumps(events, indent=2)+'\n')
    (out/'camera_index.json').write_text(json.dumps(cameras, indent=2)+'\n')
    result = dict(scope=__doc__, status='failed' if failure else 'attempt_finished_pending_independent_switch_verification',
        failure=failure, simulated_seconds=float(d.time), wall_seconds=time.monotonic()-started,
        contract_sha256=sha(out/'contract.json'), model_sha256=sha(out/'world.xml'),
        trace_sha256=sha(out/'trace.npz'), sensors_sha256=sha(out/'sensors.npz'),
        responses_sha256=sha(out/'responses.pkl'), events_sha256=sha(out/'events.json'),
        camera_index_sha256=sha(out/'camera_index.json'), actor_access_isolated=isolation['passed'],
        contact_violation=contact_violation,
        qualified_ftir_press=False, qualified_paper_branch=False)
    (out/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result), flush=True)
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source_run')
    p.add_argument('authored_frame')
    p.add_argument('output')
    p.add_argument('--duration', type=float, default=70.)
    p.add_argument('--com-lowering', type=float, default=0.)
    p.add_argument('--leg-posture-weight', type=float, default=1.)
    p.add_argument('--body-joint-damper', action='store_true')
    p.add_argument('--com-target-mode', choices=['sole_center', 'initial'], default='sole_center')
    p.add_argument('--press-force', type=float, default=.45,
                   help='Normal wrist force feedforward; zero tests pure position control with unchanged switch acceptance')
    p.add_argument('--press-depth', type=float, default=.001,
                   help='Commanded travel beyond the observed key surface in metres; physical key and contact bounds are unchanged')
    p.add_argument('--physics-timestep',type=float,
                   help='Explicit step-size trial; source geometry, controller period and acceptance remain unchanged')
    p.add_argument('--physics-threads',type=int,choices=[0,2,4,8],default=0)
    p.add_argument('--sleep-idle-keys',action='store_true',
                   help='Candidate native contact-wake sleeping for idle keys; requires fresh physical verification')
    p.add_argument('--task-device-collision',action='store_true',
                   help='External-only instrument contacts and simplified panel wells; requires fresh execution checks')
    p.add_argument('--target-key',choices=['SAMPLE','BACKGROUND','ENTER','STOP'],default='BACKGROUND')
    p.add_argument('--measurement-scene',type=Path,
                   help='Use the selected measurement scene and preserve all non-robot initial states')
    p.add_argument('--simplify-static-housings',action='store_true')
    p.add_argument('--compensate-finger-deflection',action='store_true',
                   help='Use only measured own-finger geometry to correct the contact-point command')
    p.add_argument('--pointing-middle-curl',type=float,nargs=2,
                   help='Authored source middle-finger posture; no preparation execution credit')
    p.add_argument('--trajectory-feedforward',action='store_true',
                   help='Use the planned own-robot wrist velocity and angular velocity in tracking')
    p.add_argument('--exterior-prior',type=Path,
                   help='Unposed rigid housing geometry, registered only from observed key caps')
    p.add_argument('--preserve-key-contact',action='store_true',
                   help='Use existing cap contact parameters for index/cap pairs; requires fresh verification')
    p.add_argument('--housing-clearance',type=float,default=.002,
                   help='Planning-only housing margin in metres; actual contact bounds stay unchanged')
    p.add_argument('--plan-waist',action='store_true',
                   help='Include the three source waist joints in collision-screened key-reaching plans')
    p.add_argument('--key-sequence',nargs='+',choices=['SAMPLE','BACKGROUND','ENTER','STOP'],
                   help='Continuous hardware key exercise in one plant; no specimen/acquisition credit')
    a = p.parse_args()
    if run(a.source_run, a.authored_frame, a.output, a.duration,
           a.com_lowering, a.leg_posture_weight, a.body_joint_damper, a.com_target_mode, a.press_force, a.press_depth,
           a.physics_timestep,a.physics_threads,a.sleep_idle_keys,a.task_device_collision,a.target_key,
           a.measurement_scene,a.simplify_static_housings,a.compensate_finger_deflection,a.pointing_middle_curl,
           a.trajectory_feedforward,a.exterior_prior,a.preserve_key_contact,a.housing_clearance,a.plan_waist,a.key_sequence)['failure']:
        raise SystemExit(1)
