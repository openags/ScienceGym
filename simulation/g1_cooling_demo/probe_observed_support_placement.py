"""Run supported placement from a freshly reproduced successful-turn handoff.

This is an initialized diagnostic in the same original laboratory and model.
It does not inherit the source trajectory's sleep history or route continuity.
The public controller receives own sensors and RGB-D only. Native placement,
motor and contact checks stop a failing trial and retain its partial recording.
"""
import argparse
import json
from pathlib import Path
import signal
import time
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from laboratory_actuation import LaboratoryActuation
from observations import robot_joints
from observed_support_placement import ObservedSupportPlacement
from probe_observed_rim_flip import original_guard_contract
from sample_contact_checks import CachedToolContactGuard
from support_placement_metrics import SupportPlacementMetrics
from tool_cameras import HeadDepthCamera,ToolCameras


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','inputs','proposal','preparation','load_gate','audit_check','output']:p.add_argument(name,type=Path)
    p.add_argument('--staging-fixture-compliance',action='store_true',help='Bind declared 2-pair staging glass-slide compliance matching check_coupon_support_settling')
    p.add_argument('--guard-contract',type=Path,default=None,help='Explicit contract.json containing original_guard_contract if intermediate analysis chain was pruned')
    p.add_argument('--workers',type=int,default=2)
    a=p.parse_args();source=a.source.resolve();out=a.output.resolve()
    c=json.loads((source/'contract.json').read_text());r=json.loads((source/'review.json').read_text())
    er=json.loads((a.inputs/'review.json').read_text());exported=json.loads((a.inputs/'inputs.json').read_text())
    proposal=json.loads(a.proposal.read_text());pr=json.loads(a.preparation.read_text())
    assert r['passed_runtime_diagnostic'] and r['contract_sha256']==sha(source/'contract.json')
    assert r['trace_sha256']==sha(source/'trace.npz') and c['world_sha256']==sha(source/'world.xml')
    assert er['passed'] and er['source_contract_sha256']==sha(source/'contract.json') and er['source_trace_sha256']==r['trace_sha256']
    assert er['inputs_sha256']==sha(a.inputs/'inputs.json') and er['own_state_sha256']==sha(a.inputs/'own_state.npz')
    assert er['public_model_sha256']==c['public_model_sha256']==sha(er['public_model'])
    assert exported['source_flip_contract_sha256']==sha(source/'contract.json') and exported['public_only_export']
    assert pr['passed_public_preparation'] and pr['source_proposal_sha256']==sha(a.proposal)
    load_check=json.loads(a.load_gate.read_text());audit_check=json.loads(a.audit_check.read_text())
    assert load_check['passed'] and load_check['source_proposal_sha256']==sha(a.proposal)
    assert audit_check['passed'] and audit_check['source_recipe_sha256']==sha(source/'recipe.json')
    for check in [load_check,audit_check]:
        for name,digest in check['source_sha256'].items():assert sha(Path(__file__).with_name(name))==digest,name
    for name,digest in pr['source_sha256'].items():assert sha(Path(__file__).with_name(name))==digest,name
    for evidence in proposal['evidence'].values():assert sha(evidence['path'])==evidence['sha256']
    recipe=exported['completed_flip_recipe'];assert proposal['source_recipe_sha256']==sha(source/'recipe.json')
    cm=mujoco.MjModel.from_xml_path(er['public_model']);own=mujoco.MjData(cm)
    with np.load(a.inputs/'own_state.npz') as z:own.qpos[:]=z['qpos'];own.qvel[:]=z['qvel'];initial_torque=z['torque'].copy()
    mujoco.mj_forward(cm,own)
    out.mkdir(parents=True,exist_ok=False);(out/'world.xml').write_bytes((source/'world.xml').read_bytes())
    staging_rev=None
    if a.staging_fixture_compliance:
        import staging_slide_contact_revision
        staging_rev=staging_slide_contact_revision.bind(out)
    m=mujoco.MjModel.from_xml_path(str(out/'world.xml'));m.opt.timestep=c['physics_timestep_s'];assert m.opt.timestep==.0000125
    assert abs(float(m.body_mass[m.body('optical_witness_white').id])-proposal['known_specimen_mass_kg'])<1e-12
    d=mujoco.MjData(m);index=round(er['source_time_s']/.001)
    with zipfile.ZipFile(source/'trace.npz') as z:state=rows(z,'samples',index,index+1)[0]
    assert abs(state[0]-er['source_time_s']-m.opt.timestep)<1e-8
    q=state[1:1+m.nq].copy();v=state[1+m.nq:].copy();d.qpos[:]=q;d.qvel[:]=v;mujoco.mj_forward(m,d);mujoco.mju_threadpool(d,a.workers)
    actor=ObservedSupportPlacement(cm,own,initial_torque,exported,proposal)
    physical=json.loads(a.guard_contract.read_text())['original_guard_contract'] if a.guard_contract else original_guard_contract(source)
    guard=CachedToolContactGuard(m,dict(physical,retained_specimen_contract={'guard_only':True}),
        json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text()))
    actuation=LaboratoryActuation(m,cm,vacuum_contact=True);metrics=SupportPlacementMetrics(m,d,guard,actuation,recipe)
    names=[cm.joint(j).name for j in robot_joints(cm)]
    (out/'inputs.json').write_bytes((a.inputs/'inputs.json').read_bytes());(out/'proposal.json').write_bytes(a.proposal.read_bytes())
    (out/'recipe.json').write_bytes((source/'recipe.json').read_bytes());(out/'camera_frames').mkdir()
    key_py=['sample_contact_checks.py','sample_cycle_monitor.py','tool_contact_guard.py','laboratory_actuation.py',
            'tool_cameras.py','sensor_rendering.py','observations.py','support_placement_metrics.py',
            'support_placement_audit.py','observed_support_placement.py','held_arm_approach.py','staging_slide_contact_revision.py']
    files=[Path(__file__).with_name(n) for n in key_py if Path(__file__).with_name(n).exists()]
    np.savez_compressed(out/'public_start.npz',qpos=own.qpos,qvel=own.qvel,torque=initial_torque)
    contract=dict(scope=__doc__,source_run=str(source),source_contract_sha256=sha(source/'contract.json'),
        source_trace_sha256=r['trace_sha256'],source_inputs_review_sha256=sha(a.inputs/'review.json'),
        source_state_time_s=float(state[0]),source_controller_time_s=er['source_time_s'],source_state_after_controller_offset_s=m.opt.timestep,
        initial_qpos=q.tolist(),initial_qvel=v.tolist(),public_model=er['public_model'],public_model_sha256=er['public_model_sha256'],
        inputs_sha256=sha(out/'inputs.json'),proposal_sha256=sha(out/'proposal.json'),recipe_sha256=sha(out/'recipe.json'),
        public_start_sha256=sha(out/'public_start.npz'),world_sha256=sha(out/'world.xml'),
        preparation_sha256=sha(a.preparation),load_gate_check_sha256=sha(a.load_gate),audit_check_sha256=sha(a.audit_check),
        physical_acceptance=c['physical_acceptance'],original_guard_contract=physical,
        physics_timestep_s=float(m.opt.timestep),controller_period_s=.001,worker_threads=a.workers,
        laboratory_actuation=actuation.describe(),maximum_duration_s=actor.duration,
        staging_slide_contact_revision=staging_rev,source_sha256={file.name:sha(file) for file in files},controller_isolated=False,
        native_object_state_input=False,plant_history_restored=False,initialization_only=True,
        preceding_continuity_credited=False,source_qualification_transferred=False,complete_demo_qualified=False)
    (out/'contract.json').write_text(json.dumps(contract,indent=2)+'\n')
    camera=HeadDepthCamera(m);sample_camera=ToolCameras(m,height=720,width=1280)
    samples=[];commands=[];sensors=[];frames=[];loads=[];phases=[];step=0;failure=None
    next_camera=.5;next_progress=0.;command=initial_torque.copy();started=time.monotonic()
    stop={'signal':None};handlers={n:signal.signal(n,lambda n,f:stop.update(signal=n)) for n in [signal.SIGINT,signal.SIGTERM]}
    try:
        while not actor.finished:
            if stop['signal'] is not None:raise RuntimeError('Interrupted; partial trace retained, signal '+str(stop['signal']))
            control=step%80==0
            if control:
                packet=dict(time_s=float(d.time),depth=None,
                    joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                images=None
                if d.time>=next_camera-1e-8:
                    packet['depth']=camera.read(d);images=sample_camera.read(d);name=f'{len(frames):05d}.npz'
                    np.savez_compressed(out/'camera_frames'/name,head_depth=packet['depth'],sample_head_rgb=images['head_rgb'],sample_head_depth=images['head_depth'])
                    frames.append(dict(time_s=float(d.time),file=name,sha256=sha(out/'camera_frames'/name)));next_camera+=.5
                sensors.append({key:value for key,value in packet.items() if key!='depth'});command=actor.torque(packet)
                if images is not None:actor.observe(float(d.time),images)
                metrics.placement.set_events(actor.events);phases.append(dict(time_s=float(d.time),phase=actor.stage))
            actuation.write_robot(d,command);actuation.idle_devices(d);commands.append(d.ctrl.copy());mujoco.mj_step(m,d)
            problem=metrics.update(d,command)
            if problem:raise RuntimeError(problem)
            if control:
                samples.append(np.r_[d.time,d.qpos,d.qvel]);loads.append([d.time,metrics.maximum_drift,*metrics.contacts.loads.values(),*metrics.contacts.jaw_loads.values()])
            if d.time>=next_progress-1e-8:
                print(json.dumps(dict(time_s=float(d.time),phase=actor.stage,maximum_tool_drift_m=metrics.maximum_drift,
                    maximum_finger_load_n=metrics.maximum_load,public_unloading_n=actor.support_load.current_unloading_n,
                    private_support_not_sent_to_controller=metrics.placement.latest)),flush=True);next_progress+=.5
            step+=1
    except (ValueError,RuntimeError) as error:failure=str(error)
    finally:
        actor.close();camera.close();sample_camera.close()
        for number,handler in handlers.items():signal.signal(number,handler)
    np.savez_compressed(out/'trace.npz',samples=np.asarray(samples),motor_controls=np.asarray(commands),initial_qpos=q,initial_qvel=v,
        final_qpos=d.qpos,final_qvel=d.qvel,loads=np.asarray(loads))
    np.savez_compressed(out/'sensors.npz',**{key:np.array([packet[key] for packet in sensors]) for key in sensors[0]})
    np.savez_compressed(out/'controller_history.npz',tracking=np.asarray(actor.tracking),grip=np.asarray(actor.grip_feedback.history))
    for name,value in [('camera_frames/index.json',frames),('events.json',actor.events),('phases.json',phases),
                       ('placement_observations.json',actor.observations),('map_events.json',actor.map_events),('support_load_events.json',actor.support_load.records)]:
        (out/name).write_text(json.dumps(value,indent=2)+'\n')
    native=metrics.report(float(d.time));checks=dict(completed=failure is None and actor.finished,
        original_native_invariants=native['passed'],fresh_placed_back_observations=actor.placement_gate.complete)
    report=dict(scope=__doc__,passed_runtime_diagnostic=all(checks.values()),checks=checks,failure=failure,
        simulated_seconds=float(d.time),wall_seconds=time.monotonic()-started,native=native,
        contract_sha256=sha(out/'contract.json'),trace_sha256=sha(out/'trace.npz'),sensors_sha256=sha(out/'sensors.npz'),
        events_sha256=sha(out/'events.json'),phases_sha256=sha(out/'phases.json'),observations_sha256=sha(out/'placement_observations.json'),
        controller_history_sha256=sha(out/'controller_history.npz'),support_load_events_sha256=sha(out/'support_load_events.json'),
        independent_replay_required=True,source_qualification_transferred=False,preceding_continuity_credited=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed_runtime_diagnostic']:raise SystemExit(1)


if __name__=='__main__':main()
