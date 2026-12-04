"""Reconstruct a raised-turn controller using only its recorded public inputs."""
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha
from observed_rim_flip_controller import ObservedRimFlipWithObservation
from visual_refined_rim_flip import VisualRefinedRimFlip


def reproduce(run,time_s=32.):
    run=Path(run).resolve();c=json.loads((run/'contract.json').read_text())
    r=json.loads((run/'review.json').read_text())
    if not 28.5<=time_s<=35.+1e-8 or abs(time_s/.5-round(time_s/.5))>2e-8:
        raise ValueError('Select a recorded raised-view camera packet')
    assert c['required_back_observation'] and c['physics_timestep_s']==.0000125
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert r['sensors_sha256']==sha(run/'sensors.npz') and c['public_model_sha256']==sha(c['public_model'])
    assert c['inputs_sha256']==sha(run/'inputs.json') and c['recipe_sha256']==sha(run/'recipe.json')
    assert c['public_path_sha256']==sha(run/'public_path.npz')
    assert r['controller_history_sha256']==sha(run/'controller_history.npz')
    assert r['back_observation_events_sha256']==sha(run/'back_observation_events.json')
    for name,digest in c['source_sha256'].items():
        assert sha(run/name)==digest,name
        if name not in {'probe_observed_rim_flip.py','terminal_response_candidate.py'}:
            assert sha(Path(__file__).with_name(name))==digest,name
    m=mujoco.MjModel.from_xml_path(c['public_model']);own=mujoco.MjData(m)
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white','vacuum_pen'} for i in range(m.nbody))
    exported=json.loads((run/'inputs.json').read_text());recipe=json.loads((run/'recipe.json').read_text())
    with np.load(run/'public_path.npz') as z:
        own.qpos[:]=z['initial_own_qpos'];own.qvel[:]=z['initial_own_qvel'];initial=z['initial_torque'].copy()
        expected_path=z['qpos'].copy()
    mujoco.mj_forward(m,own)
    actor=ObservedRimFlipWithObservation(m,own,initial,exported,recipe,c['motion_seconds'])
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=count=0;maximum=0.;last=None
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream)
            shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran;cursor=0;stride=dtype.itemsize*shape[1]
            for i,t in enumerate(sensors['time_s']):
                if t>time_s+1e-8:break
                packet={k:sensors[k][i] for k in sensors};packet['depth']=None;images=None
                if fi<len(frames) and abs(float(t)-frames[fi]['time_s'])<1e-8:
                    file=run/'camera_frames'/frames[fi]['file'];assert sha(file)==frames[fi]['sha256']
                    with np.load(file) as z:
                        packet['depth']=z['head_depth'].copy()
                        images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                    fi+=1
                command=actor.torque(packet)
                if images is not None:actor.observe_back(float(t),images)
                step=round(float(t)/c['physics_timestep_s']);assert cursor<=step<shape[0]
                stream.read((step-cursor)*stride)
                recorded=np.frombuffer(stream.read(stride),dtype=dtype)[c['laboratory_actuation']['robot_motor_ids']]
                cursor=step+1;maximum=max(maximum,float(np.max(abs(command-recorded))));count+=1;last=float(t)
                if maximum>=1e-8:raise ValueError('Raised-turn public prefix command mismatch')
                if count%10000==1:print(json.dumps(dict(prefix_time_s=last,maximum_command_error_nm=maximum)),flush=True)
        assert last is not None and abs(last-time_s)<1e-8 and actor.back_observation is None
        expected_events=[e for e in json.loads((run/'back_observation_events.json').read_text()) if e['time_s']<=time_s+1e-8]
        assert actor.back_events==expected_events and np.array_equal(actor.path,expected_path)
        with np.load(run/'controller_history.npz') as z:
            expected=z['path_clock'];expected=expected[expected[:,0]<=time_s+1e-8]
            assert np.array_equal(np.asarray(actor.clock_records),expected)
        review=dict(passed=True,source_run=str(run),source_contract_sha256=sha(run/'contract.json'),
            source_trace_sha256=r['trace_sha256'],source_sensors_sha256=r['sensors_sha256'],
            source_controller_time_s=last,compared_commands=count,maximum_command_error_nm=maximum,
            camera_frames_consumed=fi,back_decisions_reproduced=True,path_clock_reproduced=True,
            physical_plant_loaded=False,public_only=True,preceding_continuity_credited=False)
        actor.__class__=VisualRefinedRimFlip;actor.install_visual_refinement(exported['prior'])
        # Keep odometry, integral terms, wrench history, and the last command.
        # New trial records contain only the follow-up segment, never a splice.
        actor.tracking=[];actor.clock_records=[];actor.back_events=[];actor.map_events=[]
        actor.grip_feedback.history=[]
        return RebasedRefinedFlip(actor,last,command),review
    except BaseException:
        actor.close();raise


class RebasedRefinedFlip:
    def __init__(self,actor,offset,command):
        self.actor=actor;self.offset=float(offset);self.initial_torque=command.copy()

    def __getattr__(self,name):return getattr(self.actor,name)

    @property
    def duration(self):return self.actor.duration-self.offset

    def torque(self,packet):
        if float(packet['time_s'])==0.:return self.initial_torque.copy()
        return self.actor.torque(dict(packet,time_s=float(packet['time_s'])+self.offset))

    def observe_back(self,t,images):return self.actor.observe_back(float(t)+self.offset,images)

    def close(self):self.actor.close()
