"""Recover a sample-controller handoff by replaying only public sensor inputs.

This exports a controller initialization for short diagnostic trials. No plant
model, contact state, specimen pose or physical trajectory is loaded here.
"""
import argparse
import importlib
import json
from pathlib import Path
import sys

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['run','replay','output']:p.add_argument(key,type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());review=json.loads((a.replay/'review.json').read_text())
    assert review['passed'] and review['source_contract_sha256']==sha(run/'contract.json')
    assert review['source_sensors_sha256']==sha(run/'sensors.npz')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    source=Path(c['source_run']);robot=source/'controller_model/world.xml'
    assert c['public_robot_sha256']==sha(robot)
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    sys.path.insert(0,str(run))
    Held=importlib.import_module('held_arm_approach').HeldArmApproach
    Adapter=importlib.import_module('active_inspection_sample_suffix').ActiveInspectionSampleSuffix
    Cycle=importlib.import_module('settled_grasp_gate').SettledGraspGatedRimReturn
    captured={};original=Cycle.__init__
    def capture(self,model,own,torque,cycle_prior,memory,commands,**kwargs):
        assert commands is None
        captured.update(initial_own_qpos=own.qpos.tolist(),initial_own_qvel=own.qvel.tolist(),
            initial_torque=np.asarray(torque).tolist(),prior=cycle_prior,memory=memory,arguments=kwargs)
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
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0;count=0;now=0.
    try:
        for i,now in enumerate(sensors['time_s']):
            packet={k:sensors[k][i] for k in sensors};packet['depth']=None;images=None
            if fi<len(frames) and abs(float(now)-frames[fi]['time_s'])<1e-8:
                frame=run/'camera_frames'/frames[fi]['file'];assert sha(frame)==frames[fi]['sha256']
                with np.load(frame) as z:
                    packet['depth']=z['head_depth'].copy()
                    if 'sample_head_depth' in z:images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                fi+=1
            actor.torque(packet,images);count+=1
            if i%10000==0:print(json.dumps(dict(time_s=float(now),phase=actor.stage)),flush=True)
            if captured:break
        assert captured and actor.cycle is not None
        event=next(e for e in actor.events if e.get('kind')=='sensor_based_sample_cycle_handoff')
        original_event=next(e for e in json.loads((run/'events.json').read_text()) if e.get('kind')=='sensor_based_sample_cycle_handoff')
        assert event==original_event
        captured['load_balance']=c['sample_request']['sample_approach']['retained_cycle']['load_balance']
    finally:
        Cycle.__init__=original;actor.close()
    out.mkdir(parents=True,exist_ok=False);(out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (out/'inputs.json').write_text(json.dumps(captured,indent=2)+'\n')
    report=dict(scope=__doc__,passed=True,source_run=str(run),public_model=str(robot),
        source_contract_sha256=sha(run/'contract.json'),source_controller_replay_sha256=sha(a.replay/'review.json'),
        source_sensors_sha256=sha(run/'sensors.npz'),source_camera_index_sha256=sha(run/'camera_frames/index.json'),
        source_events_sha256=sha(run/'events.json'),public_model_sha256=sha(robot),
        source_handoff_time_s=float(now),replayed_packets=count,event_reproduced=True,
        inputs_sha256=sha(out/'inputs.json'),extractor_sha256=sha(out/Path(__file__).name),
        physical_plant_loaded=False,source_qualification_transferred=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)


if __name__=='__main__':main()
