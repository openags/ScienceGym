"""Replay every native placement step without executing its controller."""
import argparse
import json
from pathlib import Path
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from sample_contact_checks import CachedToolContactGuard
import staging_slide_contact_revision
from support_placement_metrics import SupportPlacementMetrics
from tool_cameras import HeadDepthCamera,ToolCameras


def error(a,b):
    a=np.asarray(a);b=np.asarray(b)
    if a.shape!=b.shape:return float('inf')
    if np.array_equal(a,b):return 0.
    delta=abs(a.astype(float)-b.astype(float))
    return float(delta.max()) if np.isfinite(delta).all() else float('inf')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);a=p.parse_args();run=a.run.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    for key,file in [('contract_sha256','contract.json'),('trace_sha256','trace.npz'),('sensors_sha256','sensors.npz'),
                     ('events_sha256','events.json'),('observations_sha256','placement_observations.json')]:assert r[key]==sha(run/file)
    assert c['world_sha256']==sha(run/'world.xml') and c['public_model_sha256']==sha(c['public_model'])
    assert c['recipe_sha256']==sha(run/'recipe.json') and c['physics_timestep_s']==.0000125
    for name in ['sample_contact_checks.py','sample_cycle_monitor.py','tool_contact_guard.py','laboratory_actuation.py',
                 'tool_cameras.py','sensor_rendering.py','observations.py','support_placement_metrics.py','support_placement_audit.py']:
        assert c['source_sha256'][name]==sha(Path(__file__).with_name(name)),name
    source=Path(c['source_run']);sc=json.loads((source/'contract.json').read_text())
    assert c['source_contract_sha256']==sha(source/'contract.json') and c['source_trace_sha256']==sha(source/'trace.npz')
    staging_slide_contact_revision.verify(run,c,sc)
    assert c['physical_acceptance']==sc['physical_acceptance']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));m.opt.timestep=c['physics_timestep_s'];d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(c['public_model']);actuation=LaboratoryActuation(m,cm,vacuum_contact=True)
    assert actuation.describe()==c['laboratory_actuation']
    with np.load(run/'trace.npz') as z:
        samples=z['samples'];q=z['initial_qpos'];v=z['initial_qvel'];fq=z['final_qpos'];fv=z['final_qvel']
    assert np.array_equal(q,c['initial_qpos']) and np.array_equal(v,c['initial_qvel'])
    with zipfile.ZipFile(source/'trace.npz') as archive:
        i=round(c['source_controller_time_s']/.001);state=rows(archive,'samples',i,i+1)[0]
    initial_preserved=np.array_equal(q,state[1:1+m.nq]) and np.array_equal(v,state[1+m.nq:])
    assert abs(state[0]-c['source_state_time_s'])<1e-8 and abs(state[0]-c['source_controller_time_s']-m.opt.timestep)<1e-8
    d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,c['worker_threads'])
    guard=CachedToolContactGuard(m,dict(c['original_guard_contract'],retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    recipe=json.loads((run/'recipe.json').read_text());metrics=SupportPlacementMetrics(m,d,guard,actuation,recipe)
    events=json.loads((run/'events.json').read_text());open_events=[e for e in events if e.get('kind')=='oriented_tool_open_requested'];opened=False
    names=[cm.joint(j).name for j in robot_joints(cm)]
    with np.load(run/'sensors.npz') as z:sensors={key:z[key] for key in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());camera=HeadDepthCamera(m);sample_camera=ToolCameras(m,height=720,width=1280)
    si=fi=qi=steps=0;qerror=verror=sensor_error=depth_error=rgb_error=0.;device_idle=True
    next_progress=0.;started=time.monotonic()
    def compare():
        nonlocal si,fi,sensor_error,depth_error,rgb_error
        packet=dict(time_s=float(d.time),joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
            joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
            imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
        for key,value in packet.items():sensor_error=max(sensor_error,error(value,sensors[key][si]))
        if fi<len(frames) and abs(d.time-frames[fi]['time_s'])<1e-8:
            file=run/'camera_frames'/frames[fi]['file'];assert sha(file)==frames[fi]['sha256']
            with np.load(file) as z:
                depth_error=max(depth_error,error(camera.read(d),z['head_depth']))
                images=sample_camera.read(d)
                depth_error=max(depth_error,error(images['head_depth'],z['sample_head_depth']))
                rgb_error=max(rgb_error,error(images['head_rgb'],z['sample_head_rgb']))
            fi+=1
        si+=1
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran and shape[1]==m.nu
            for step in range(shape[0]):
                if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare()
                if open_events and not opened and d.time>=open_events[0]['time_s']-1e-8:
                    metrics.placement.set_events(open_events);opened=True
                command=np.frombuffer(stream.read(dtype.itemsize*m.nu),dtype=dtype);assert len(command)==m.nu
                d.ctrl[:]=command;mujoco.mj_step(m,d);steps+=1
                metrics.update(d,command[actuation.motor_ids])
                device_idle &= all(command[i]==0. for i in actuation.device_ids.values())
                if qi<len(samples) and abs(d.time-samples[qi,0])<1e-8:
                    qerror=max(qerror,error(d.qpos,samples[qi,1:1+m.nq]));verror=max(verror,error(d.qvel,samples[qi,1+m.nq:]));qi+=1
                if d.time>=next_progress-1e-8:
                    print(json.dumps(dict(time_s=float(d.time),maximum_q_error=qerror,maximum_v_error=verror)),flush=True);next_progress+=2.
        if si<len(sensors['time_s']) and abs(d.time-sensors['time_s'][si])<1e-8:compare()
    finally:camera.close();sample_camera.close()
    qerror=max(qerror,error(d.qpos,fq));verror=max(verror,error(d.qvel,fv));native=metrics.report(float(d.time))
    checks=dict(runtime_completed=r['passed_runtime_diagnostic'],initial_state_preserved=initial_preserved,
        all_recorded_states_replayed=qi==len(samples),native_position_replay=qerror<1e-10,native_velocity_replay=verror<1e-10,
        all_sensor_packets_replayed=si==len(sensors['time_s']) and sensor_error<1e-10,
        all_camera_frames_replayed=fi==len(frames) and depth_error==rgb_error==0.,
        native_placement_and_motor_bounds=native['passed'],native_report_reproduced=native==r['native'],unused_device_channels_off=device_idle)
    observations=json.loads((run/'placement_observations.json').read_text())
    accepted=[e for e in observations if e['accepted']]
    checks['two_fresh_placement_images_bound_to_native_frames']=len(accepted)>=2 and all(
        any(abs(e['time_s']-f['time_s'])<1e-8 for f in frames) for e in accepted)
    checks={key:bool(value) for key,value in checks.items()}
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,native_steps_replayed=steps,
        simulated_seconds=float(d.time),maximum_q_error=qerror,maximum_v_error=verror,maximum_sensor_error=sensor_error,
        maximum_depth_error=depth_error,maximum_rgb_error=rgb_error,native=native,
        source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),source_trace_sha256=r['trace_sha256'],
        source_sha256=sha(__file__),wall_seconds=time.monotonic()-started,controller_executed=False,
        preceding_continuity_credited=False,complete_demo_qualified=False)
    (run/'physical_review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
