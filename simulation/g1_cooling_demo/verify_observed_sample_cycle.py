"""Independently replay every native step of an initialized sample cycle.

No controller is evaluated here. Motors, sensors, images, native contacts and
sample outcomes must agree with the stored recording and original bounds.
This never transfers the source route's qualification or continuity.
"""
import argparse
import json
from pathlib import Path
import time
import xml.etree.ElementTree as ET
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from sample_contact_checks import CachedToolContactGuard, CachedSampleCycleMonitor
from tool_cameras import HeadDepthCamera, ToolCameras


def error(a,b):
    a=np.asarray(a);b=np.asarray(b)
    if a.shape!=b.shape:return float('inf')
    if np.array_equal(a,b):return 0.
    delta=np.abs(a.astype(float)-b.astype(float))
    return float(delta.max()) if np.isfinite(delta).all() else float('inf')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);a=p.parse_args();run=a.run
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert c['world_sha256']==sha(run/'world.xml') and c['physics_timestep_s'] in {.00005,.000025,.0000125}
    original_period=float(c.get('source_record_after_handoff_offset_s',.00005))
    assert original_period in {.00005,.000025,.0000125}
    assert c['sample_period_revision']==dict(original_s=original_period,selected_s=c['physics_timestep_s'],control_period_s=.001,physical_bounds_changed=False)
    assert c['public_model_sha256']==sha(c['public_model']) and c['inputs_sha256']==sha(run/'inputs.json')
    source=Path(c['source_run']);sc=json.loads((source/'contract.json').read_text())
    assert c['source_contract_sha256']==sha(source/'contract.json') and c['source_trace_sha256']==sha(source/'trace.npz')
    assert c['physical_acceptance']==sc['physical_acceptance']
    transition=None
    if c.get('lift_period_refinement') is not None:
        from lift_period_transition import read
        assert sha(Path(__file__).with_name('lift_period_transition.py'))==c['source_sha256']['lift_period_transition.py']
        transition=read(run,c,r)
    if c.get('contact_response_revision') is None and c.get('idle_pen_sleep_revision') is None:
        assert c['world_sha256']==sc['world_sha256']
    else:
        import tempfile
        with tempfile.TemporaryDirectory() as temporary:
            expected=Path(temporary)/'world.xml'
            revision=c.get('contact_response_revision')
            if revision is not None:
                from probe_tip_contact_response import contact_variant
                assert revision['kind']=='terminal_copper_response' and revision['source_world_sha256']==sc['world_sha256']
                assert sha(Path(__file__).with_name('probe_tip_contact_response.py'))==c['source_sha256']['probe_tip_contact_response.py']
                assert revision['physical_bounds_changed'] is False and revision['source_qualification_transferred'] is False
                pairs=contact_variant(source/'world.xml',expected,revision['time_constant_s'])
                assert pairs==revision['pairs']
            else:expected.write_bytes((source/'world.xml').read_bytes())
            if c.get('idle_pen_sleep_revision') is not None:
                from idle_pen_sleep import bind
                assert sha(Path(__file__).with_name('idle_pen_sleep.py'))==c['source_sha256']['idle_pen_sleep.py']
                assert bind(expected)==c['idle_pen_sleep_revision']
            assert sha(expected)==c['world_sha256']

    physical=json.loads((Path(sc['source_run'])/'contract.json').read_text())
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=c['physics_timestep_s'];d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(c['public_model']);actuation=LaboratoryActuation(m,cm,vacuum_contact=True)
    assert actuation.describe()==c['laboratory_actuation']
    with np.load(run/'trace.npz') as z:
        samples=z['samples'];q=z['initial_qpos'];v=z['initial_qvel'];fq=z['final_qpos'];fv=z['final_qvel']
    assert np.array_equal(q,c['initial_qpos']) and np.array_equal(v,c['initial_qvel'])
    with zipfile.ZipFile(source/'trace.npz') as z:
        i=round(c['source_controller_handoff_time_s']/.001);state=rows(z,'samples',i,i+1)[0]
    assert abs(state[0]-c['source_state_time_s'])<1e-8
    if 'source_record_after_handoff_offset_s' in c:
        changes=json.loads((source/'physics_period_transitions.json').read_text())
        sr=json.loads((source/'review.json').read_text())
        assert changes==sr['period_transitions'] and len(changes)==1
        assert changes[0]['selected_s']==original_period
        assert abs(changes[0]['time_s']-c['source_controller_handoff_time_s'])<1e-8
        assert abs(state[0]-c['source_controller_handoff_time_s']-original_period)<1e-8
    initial_preserved=np.array_equal(q,state[1:1+m.nq]) and np.array_equal(v,state[1+m.nq:])
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,c['worker_threads'])
    guard=CachedToolContactGuard(m,dict(physical,retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    expected_end=c['controller_schedule']['end'];completion_rule=True
    if c.get('adaptive_completion'):
        events=json.loads((run/'events.json').read_text());release=events['release']
        if release:
            assert len(release)==1
            expected_end=release[0]['retreat_start_s']+7.
            assert 0.<expected_end<=c['controller_schedule']['end']+1e-8
        else:completion_rule=False
    monitor=CachedSampleCycleMonitor(m,d,guard.tool,guard.allowed,{'final_support_window_start_s':expected_end-1.})
    wrist=d.body('right_wrist_yaw_link');relative=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
    joints=m.actuator_trnid[actuation.motor_ids,0];qa=m.jnt_qposadr[joints];va=m.jnt_dofadr[joints]
    urdf=Path('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf')
    limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
    names=[cm.joint(j).name for j in robot_joints(cm)]
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());map_camera=HeadDepthCamera(m);sample_camera=ToolCameras(m,height=720,width=1280)
    si=fi=qi=0;qerror=verror=sensor_error=depth_error=rgb_error=0.;peak_load=peak_drift=held=tilt=drop=excess=0.
    speed=np.zeros(len(joints));effort=speed.copy();contact_failure=sample_failure=None;device_idle=True;external=False
    def compare():
        nonlocal si,fi,sensor_error,depth_error,rgb_error
        packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        for k,value in packet.items():sensor_error=max(sensor_error,error(value,sensors[k][si]))
        if fi<len(frames) and abs(d.time-frames[fi]['time_s'])<1e-8:
            file=run/'camera_frames'/frames[fi]['file'];assert sha(file)==frames[fi]['sha256']
            with np.load(file) as z:
                depth_error=max(depth_error,error(map_camera.read(d),z['head_depth']))
                if 'sample_head_depth' in z:
                    images=sample_camera.read(d);depth_error=max(depth_error,error(images['head_depth'],z['sample_head_depth']))
                    rgb_error=max(rgb_error,error(images['head_rgb'],z['sample_head_rgb']))
            fi+=1
        si+=1
    started=time.monotonic();next_progress=0.;steps=0
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive:
            with archive.open('motor_controls.npy') as stream:
                version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
                assert not fortran and shape[1]==m.nu
                for step in range(shape[0]):
                    if transition is not None and step==transition['native_step']:
                        assert abs(d.time-transition['time_s'])<1e-8
                        m.opt.timestep=transition['selected_s']
                    if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare()
                    command=np.frombuffer(stream.read(dtype.itemsize*m.nu),dtype=dtype);assert len(command)==m.nu
                    d.ctrl[:]=command;mujoco.mj_step(m,d);steps+=1
                    violation=guard.first_violation(d,float(d.time-m.opt.timestep))
                    if contact_failure is None and violation is not None:contact_failure=violation
                    failure=monitor.update(d,float(d.time-m.opt.timestep),0.)
                    if sample_failure is None and failure is not None:sample_failure=failure
                    peak_load=max(peak_load,max(monitor.loads.values()))
                    if all(load>(.2 if 'thumb' in m.body(body).name else .1) for body,load in monitor.loads.items()):held+=float(m.opt.timestep)
                    wrist=d.body('right_wrist_yaw_link');observed=wrist.xmat.reshape(3,3).T@(d.body('tweezer').xpos-wrist.xpos)
                    peak_drift=max(peak_drift,float(np.linalg.norm(observed-relative)))
                    speed=np.maximum(speed,abs(d.qvel[va]));effort=np.maximum(effort,abs(command[actuation.motor_ids]))
                    excess=max(excess,float(np.max(np.maximum(m.jnt_range[joints,0]-d.qpos[qa],d.qpos[qa]-m.jnt_range[joints,1]))))
                    tilt=max(tilt,float(np.arccos(np.clip(d.body('pelvis').xmat[8],-1.,1.))));drop=max(drop,float(q[2]-d.qpos[2]))
                    external|=bool(np.any(d.xfrc_applied) or np.any(d.qfrc_applied));device_idle &= all(command[i]==0. for i in actuation.device_ids.values())
                    if qi<len(samples) and abs(d.time-samples[qi,0])<1e-8:
                        qerror=max(qerror,error(d.qpos,samples[qi,1:1+m.nq]));verror=max(verror,error(d.qvel,samples[qi,1+m.nq:]));qi+=1
                    if d.time>=next_progress-1e-8:
                        print(json.dumps(dict(time_s=float(d.time),maximum_q_error=qerror,maximum_v_error=verror)),flush=True);next_progress+=2.
        if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare()
    finally:map_camera.close();sample_camera.close()
    qerror=max(qerror,error(d.qpos,fq));verror=max(verror,error(d.qvel,fv));sample=monitor.report(d)
    checks=dict(runtime_completed=r['passed_runtime_diagnostic'],initial_state_preserved=initial_preserved,
        all_recorded_states_replayed=qi==len(samples),native_position_replay=qerror<1e-10,native_velocity_replay=verror<1e-10,
        all_sensor_packets_replayed=si==len(sensors['time_s']) and sensor_error<1e-10,
        all_camera_frames_replayed=fi==len(frames) and depth_error==rgb_error==0.,original_contact_bound=contact_failure is None,
        original_drift_bound=peak_drift<=.003,original_finger_force_bound=peak_load<=4.,
        three_finger_retention=held/max(float(d.time),1e-12)>=.9,standing_balance=tilt<=.2 and drop<=.05,
        official_joint_ranges=excess<=.001,official_motor_limits=all(speed[i]<=float(limits[m.joint(int(j)).name]['velocity'])+1e-8 and effort[i]<=float(limits[m.joint(int(j)).name]['effort'])+1e-8 for i,j in enumerate(joints)),
        unused_device_channel_off=device_idle,no_external_forces=not external,no_native_warnings=not np.any(d.warning.number),
        all_original_sample_checks=sample['passed'] and sample_failure is None)
    if c.get('adaptive_completion'):checks['complete_retreat_and_settling']=completion_rule and abs(d.time-expected_end)<.0011
    checks={k:bool(v) for k,v in checks.items()}
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,native_steps_replayed=steps,simulated_seconds=float(d.time),
        maximum_q_error=qerror,maximum_v_error=verror,maximum_sensor_error=sensor_error,maximum_depth_error=depth_error,
        maximum_rgb_error=rgb_error,maximum_tool_drift_m=peak_drift,maximum_finger_load_n=peak_load,
        three_finger_held_fraction=held/max(float(d.time),1e-12),sample_cycle=sample,first_contact_violation=contact_failure,
        source_contract_sha256=sha(run/'contract.json'),source_trace_sha256=sha(run/'trace.npz'),
        source_review_sha256=sha(run/'review.json'),source_sensor_sha256=sha(run/'sensors.npz'),
        source_camera_index_sha256=sha(run/'camera_frames/index.json'),verifier_sha256=sha(Path(__file__)),
        expected_complete_cycle_seconds=expected_end,contact_reader_sha256=sha(Path(__file__).with_name('sample_contact_checks.py')),wall_seconds=time.monotonic()-started,
        native_period_transition=transition,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (run/'physical_review.json').write_text(json.dumps(report,indent=2)+'\n');(run/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
