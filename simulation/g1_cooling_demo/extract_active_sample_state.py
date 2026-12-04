"""Export an intermediate sample-controller state from public sensor replay.

The source controller replay must already pass. No physical world, trajectory,
object pose or contact labels are read. The export supports future public
planning and initialized diagnostics; it transfers no physical qualification.
"""
import argparse
import importlib
import json
from pathlib import Path
import sys

import mujoco
import numpy as np

from device_contact_scope import sha


def plain(value):
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,dict):return {k:plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    return value


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','replay','output']:p.add_argument(key,type=Path)
    p.add_argument('--time',type=float,required=True);a=p.parse_args();run=a.run.resolve()
    c=json.loads((run/'contract.json').read_text());review=json.loads((a.replay/'review.json').read_text())
    assert review['passed'] and review['source_contract_sha256']==sha(run/'contract.json')
    assert review['source_sensors_sha256']==sha(run/'sensors.npz')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    source=Path(c['source_run']);robot=source/'controller_model/world.xml'
    assert c['public_robot_sha256']==sha(robot)
    prior=json.loads((source/'policy_source/tool_prior.json').read_text());shape=source/'object_shape_source/tool_shape.glb'
    assert sha(shape)==prior['tool_shape_sha256']
    sys.path.insert(0,str(run))
    Held=importlib.import_module('held_arm_approach').HeldArmApproach
    Adapter=importlib.import_module('active_inspection_sample_suffix').ActiveInspectionSampleSuffix
    Cycle=importlib.import_module('settled_grasp_gate').SettledGraspGatedRimReturn
    captured={};original=Cycle.__init__
    def capture(self,model,own,torque,cycle_prior,memory,commands,**kwargs):
        captured.update(prior=cycle_prior,observed_memory=memory,initial_cycle_arguments=kwargs)
        return original(self,model,own,torque,cycle_prior,memory,commands,**kwargs)
    Cycle.__init__=capture
    m=mujoco.MjModel.from_xml_path(str(robot))
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white'} for i in range(m.nbody))
    with np.load(run/'paths.npz') as z:path=z['path']
    initial=Held(m,np.asarray(c['initial_controller_qpos']),np.asarray(c['initial_controller_qvel']),
        np.asarray(c['initial_robot_torque']),None,None,prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],
        motion_seconds=c['request']['motion_seconds'],authored_path=path,visual_map_feedback=True)
    actor=Adapter(m,initial,prior,shape,c['sample_request'])
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0;count=0;now=0.;states=None;last_image=None
    try:
        for i,now in enumerate(sensors['time_s']):
            if now>a.time+1e-8:break
            packet={k:sensors[k][i] for k in sensors};packet['depth']=None;images=None
            if fi<len(frames) and abs(float(now)-frames[fi]['time_s'])<1e-8:
                frame=run/'camera_frames'/frames[fi]['file'];assert sha(frame)==frames[fi]['sha256']
                with np.load(frame) as z:
                    packet['depth']=z['head_depth'].copy()
                    if 'sample_head_depth' in z:
                        images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                        last_image=dict(file=str(frame),sha256=sha(frame),time_s=float(now))
                fi+=1
            command=actor.torque(packet,images);count+=1
            if i%10000==0:print(json.dumps(dict(time_s=float(now),phase=actor.stage)),flush=True)
            if abs(float(now)-a.time)<1e-8:
                assert actor.cycle is not None
                cycle=actor.cycle;grip=cycle.grip_feedback
                states=dict(qpos=cycle.d.qpos.copy(),qvel=cycle.d.qvel.copy(),torque=command.copy())
                fields=['command','reference','initial_force','force_proxy','filtered','previous_velocity','previous_torque',
                    'closed_force_target','balance_reference','moment_reference','mean_closing_squeeze','release_start_s']
                captured.update(source_time_s=float(now),phase=actor.stage,latest_sample_image=last_image,
                    sample_observations=cycle.observation_events,grip_observer={key:plain(getattr(grip,key)) for key in fields},
                    source_cycle_request=c['sample_request']['sample_approach']['retained_cycle'])
                break
        if states is None:raise ValueError('Requested sensor time not present in the source record')
    finally:Cycle.__init__=original;actor.close()
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    np.savez_compressed(a.output/'own_state.npz',**states)
    (a.output/'inputs.json').write_text(json.dumps(plain(captured),indent=2)+'\n')
    report=dict(scope=__doc__,passed=True,source_run=str(run),source_time_s=float(now),replayed_packets=count,
        public_model=str(robot),public_model_sha256=sha(robot),source_contract_sha256=sha(run/'contract.json'),
        source_controller_review_sha256=sha(a.replay/'review.json'),source_sensors_sha256=sha(run/'sensors.npz'),
        source_camera_index_sha256=sha(run/'camera_frames/index.json'),source_modules_sha256=c['source_sha256'],
        inputs_sha256=sha(a.output/'inputs.json'),own_state_sha256=sha(a.output/'own_state.npz'),
        extractor_sha256=sha(a.output/Path(__file__).name),physical_plant_or_trajectory_loaded=False,
        physical_sample_hold_qualified=False,preceding_continuity_credited=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
