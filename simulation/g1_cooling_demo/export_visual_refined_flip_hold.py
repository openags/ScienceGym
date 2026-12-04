"""Export a retained-turn handoff by reproducing its public sensor history.

Only the robot/static-map model is loaded. The accepted back image is bound
to the own-wrist estimate on that exact camera packet. Native object poses,
contacts and the full laboratory model are never inputs to this export.
Runtime success is required; an export does not replace independent physics.
"""
import argparse
import copy
import json
from pathlib import Path
import zipfile

import numpy as np

from copper_back_precision import detect as precise_back
from coupon_camera_observation import camera_arguments
from device_contact_scope import sha
from reproduce_raised_flip_prefix import reproduce


def serial(value):
    if isinstance(value,np.ndarray):return value.tolist()
    if isinstance(value,np.generic):return value.item()
    if isinstance(value,dict):return {k:serial(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [serial(v) for v in value]
    return value


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['passed_runtime_diagnostic'] and c['required_back_observation']
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert r['sensors_sha256']==sha(run/'sensors.npz') and c['inputs_sha256']==sha(run/'inputs.json')
    assert c['recipe_sha256']==sha(run/'recipe.json') and c['public_path_sha256']==sha(run/'public_path.npz')
    assert c['public_model_sha256']==sha(c['public_model'])
    assert r['back_observation_events_sha256']==sha(run/'back_observation_events.json')
    assert r['controller_history_sha256']==sha(run/'controller_history.npz')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    for name in ['optical_coupon_observation.py','coupon_camera_observation.py']:
        assert sha(Path(__file__).with_name(name))==c['source_sha256'][name],name
    assert c['visual_refinement'] and c['prefix_review_sha256']==sha(run/'prefix_review.json')
    actor,prefix=reproduce(Path(c['source_run']),c['source_controller_time_s'])
    assert prefix==json.loads((run/'prefix_review.json').read_text());m=actor.m
    exported=json.loads((run/'inputs.json').read_text());recipe=json.loads((run/'recipe.json').read_text())
    with np.load(run/'public_path.npz') as z:
        expected_path=z['qpos'].copy()
        assert np.array_equal(actor.d.qpos,z['initial_own_qpos']) and np.array_equal(actor.d.qvel,z['initial_own_qvel'])
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=count=0;maximum=0.;memory=None
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream)
            shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran;cursor=0;stride=dtype.itemsize*shape[1]
            for i,t in enumerate(sensors['time_s']):
                packet={key:sensors[key][i] for key in sensors};packet['depth']=None;images=None
                if fi<len(frames) and abs(float(t)-frames[fi]['time_s'])<1e-8:
                    path=run/'camera_frames'/frames[fi]['file'];assert sha(path)==frames[fi]['sha256']
                    with np.load(path) as z:
                        packet['depth']=z['head_depth'].copy()
                        images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                    fi+=1
                command=actor.torque(packet)
                if images is not None:
                    before=actor.back_observation;actor.observe_back(float(t),images)
                    if before is None and actor.back_observation is not None:
                        original_event=actor.back_observation
                        args=list(camera_arguments(m,actor.d,images['head_depth'],actor.worktop_geom))
                        args[-1]=np.array(args[-1],copy=True);args[-1][1,2]+=.07
                        refined=precise_back(images['head_rgb'],*args)
                        if not refined['candidate_found']:raise ValueError('Accepted turn image has no precision plane estimate')
                        candidate=refined['candidate']
                        if candidate['plane_error_p95_m']>.000005:raise ValueError('Back plane is too uncertain for close placement')
                        previous=original_event['observation']['candidate']
                        if (np.linalg.norm(np.asarray(candidate['center_m'])-previous['center_m'])>.001
                                or np.asarray(candidate['normal_toward_camera'])@np.asarray(previous['normal_toward_camera'])<np.cos(.01)):
                            raise ValueError('Precision estimate contradicts the accepted turn image')
                        event=copy.deepcopy(original_event);event.update(observation=refined,source_turn_observation=copy.deepcopy(original_event))
                        wrist=actor.d.site('right_wrist_reference');R=wrist.xmat.reshape(3,3)
                        memory=dict(observation=copy.deepcopy(event),frame=copy.deepcopy(frames[fi-1]),
                            observed_time_s=float(t),back_center_in_own_wrist_m=(R.T@(np.asarray(candidate['center_m'])-wrist.xpos)).tolist(),
                            back_normal_in_own_wrist=(R.T@np.asarray(candidate['normal_toward_camera'])).tolist(),
                            own_wrist_position_at_observation_m=wrist.xpos.tolist(),own_wrist_rotation_at_observation=R.tolist(),
                            known_copper_thickness_m=.0005,retention_is_an_assumption_until_independent_audit=True,
                            native_object_pose_input=False)
                step=round(float(t)/c['physics_timestep_s']);assert cursor<=step<shape[0]
                stream.read((step-cursor)*stride)
                recorded=np.frombuffer(stream.read(stride),dtype=dtype)[c['laboratory_actuation']['robot_motor_ids']]
                cursor=step+1;maximum=max(maximum,float(np.max(abs(command-recorded))));count+=1
                if maximum>=1e-8:raise ValueError('Public command replay diverged')
                if i%10000==0:print(json.dumps(dict(time_s=float(t),maximum_command_error_nm=maximum)),flush=True)
        checks=dict(commands_reproduced=maximum<1e-8,all_packets_consumed=count==len(sensors['time_s']),
            all_camera_frames_consumed=fi==len(frames),public_path_reproduced=np.array_equal(actor.original_path,expected_path),
            unique_accepted_back_memory=memory is not None,
            back_decisions_reproduced=actor.back_events==json.loads((run/'back_observation_events.json').read_text()),
            runtime_completed=r['passed_runtime_diagnostic'])
        with np.load(run/'controller_history.npz') as z:
            checks['gated_path_clock_reproduced']=np.array_equal(np.asarray(actor.clock_records),z['path_clock'])
        assert r['refinement_paths_sha256']==sha(run/'refinement_paths.npz')
        assert r['refinement_events_sha256']==sha(run/'refinement_events.json')
        checks['visual_refinement_reproduced']=actor.refinement_events==json.loads((run/'refinement_events.json').read_text())
        with np.load(run/'refinement_paths.npz') as z:
            checks['effective_targets_reproduced']=np.array_equal(z['effective_targets'],np.asarray(actor.effective_targets))
        if not all(checks.values()):raise ValueError('Turn export failed: '+str(checks))
        exported['hand_controller']={key:getattr(actor,key).copy() for key in ['hand_target','hand_residual']}
        exported['grip_observer']={key:copy.deepcopy(value) for key,value in actor.grip_feedback.__dict__.items()
            if key not in {'m','history','right','va','features','pairs','axes','names','low','high','gain','tool_mass','source_com_in_wrist'}}
        # The restore helper reconstructs fixed geometry and parameters from
        # their original public declarations; all dynamic observer state is kept.
        exported.update(retained_back_memory=memory,completed_flip_recipe=recipe,
            source_flip_controller_time_s=float(sensors['time_s'][-1]),source_flip_run=str(run),
            source_flip_contract_sha256=sha(run/'contract.json'),source_flip_trace_sha256=r['trace_sha256'],
            public_only_export=True,preceding_continuity_credited=False,placement_qualified=False)
        out.mkdir(parents=True,exist_ok=False);(out/'inputs.json').write_text(json.dumps(serial(exported),indent=2)+'\n')
        np.savez_compressed(out/'own_state.npz',qpos=actor.d.qpos,qvel=actor.d.qvel,torque=command)
        (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
        (out/'copper_back_precision.py').write_bytes(Path(__file__).with_name('copper_back_precision.py').read_bytes())
        review=dict(scope=__doc__,passed=True,checks=checks,compared_commands=count,maximum_command_error_nm=maximum,
            source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
            source_trace_sha256=r['trace_sha256'],source_sensors_sha256=r['sensors_sha256'],
            source_time_s=float(sensors['time_s'][-1]),source_initialization_native_offset_s=c['physics_timestep_s'],
            public_model=c['public_model'],public_model_sha256=c['public_model_sha256'],
            inputs_sha256=sha(out/'inputs.json'),own_state_sha256=sha(out/'own_state.npz'),source_sha256=sha(__file__),
            precision_detector_sha256=sha(out/'copper_back_precision.py'),source_turn_decisions_modified=False,
            physical_plant_loaded=False,complete_demo_qualified=False)
        (out/'review.json').write_text(json.dumps(review,indent=2)+'\n');print(json.dumps(review),flush=True)
    finally:actor.close()


if __name__=='__main__':main()
