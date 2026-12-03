"""Reproduce loaded-flip motor commands from public inputs, without a plant."""
import argparse
import json
from pathlib import Path
import time
import zipfile

import numpy as np

from device_contact_scope import sha
from reproduce_raised_flip_prefix import reproduce


def main():
    source_code=Path(__file__).read_bytes()
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--wait',action='store_true');a=p.parse_args();run=a.run.resolve()
    if a.wait:
        while not (run/'review.json').exists():time.sleep(5.)
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    assert r['sensors_sha256']==sha(run/'sensors.npz') and c['inputs_sha256']==sha(run/'inputs.json')
    assert c['recipe_sha256']==sha(run/'recipe.json') and c['public_path_sha256']==sha(run/'public_path.npz')
    assert c['public_model_sha256']==sha(c['public_model'])
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    actor,prefix=reproduce(Path(c['source_run']),c['source_controller_time_s'])
    assert prefix==json.loads((run/'prefix_review.json').read_text())
    assert c['prefix_review_sha256']==sha(run/'prefix_review.json')
    with np.load(run/'public_path.npz') as z:
        initial=z['initial_torque'].copy();expected_path=z['qpos'].copy()
        assert np.array_equal(actor.d.qpos,z['initial_own_qpos']) and np.array_equal(actor.d.qvel,z['initial_own_qvel'])
    assert np.array_equal(actor.path,expected_path)
    with np.load(run/'sensors.npz') as z:sensors={key:z[key] for key in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=count=0;maximum=0.;failure=None;boundary=False
    first_equal=False;started=time.monotonic()
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran;cursor=0;stride=dtype.itemsize*shape[1]
            for i,t in enumerate(sensors['time_s']):
                packet={key:sensors[key][i] for key in sensors};packet['depth']=None;images=None
                if fi<len(frames) and abs(float(t)-frames[fi]['time_s'])<1e-8:
                    path=run/'camera_frames'/frames[fi]['file'];assert sha(path)==frames[fi]['sha256']
                    with np.load(path) as z:
                        packet['depth']=z['head_depth'].copy()
                        if c.get('required_back_observation'):images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                    fi+=1
                try:
                    command=actor.torque(packet)
                    if images is not None:actor.observe_back(float(t),images)
                except (ValueError,RuntimeError) as error:
                    boundary=str(error)==r['failure'] and i==len(sensors['time_s'])-1
                    if not boundary:raise
                    break
                step=round(float(t)/c['physics_timestep_s'])
                assert cursor<=step<shape[0]
                stream.read((step-cursor)*stride);recorded=np.frombuffer(stream.read(stride),dtype=dtype)[c['laboratory_actuation']['robot_motor_ids']]
                cursor=step+1;maximum=max(maximum,float(np.max(abs(command-recorded))));count+=1
                if i==0:first_equal=np.array_equal(command,initial)
                if i%10000==0:print(json.dumps(dict(time_s=float(t),maximum_command_error_nm=maximum)),flush=True)
    except (ValueError,RuntimeError,AssertionError) as error:failure=repr(error)
    finally:actor.close()
    checks=dict(no_replay_exception=failure is None,commands_reproduced=maximum<1e-8,
        all_sensor_packets_consumed=count+int(boundary)==len(sensors['time_s']),all_camera_frames_consumed=fi==len(frames),
        inherited_first_torque_unchanged=first_equal,public_path_reproduced=np.array_equal(actor.original_path,expected_path))
    if c.get('required_back_observation'):
        assert r['back_observation_events_sha256']==sha(run/'back_observation_events.json')
        assert r['controller_history_sha256']==sha(run/'controller_history.npz')
        checks['observation_decisions_reproduced']=actor.back_events==json.loads((run/'back_observation_events.json').read_text())
        with np.load(run/'controller_history.npz') as z:checks['gated_path_clock_reproduced']=np.array_equal(np.asarray(actor.clock_records),z['path_clock'])
    assert r['refinement_events_sha256']==sha(run/'refinement_events.json')
    assert r['refinement_paths_sha256']==sha(run/'refinement_paths.npz')
    checks['refinement_decisions_reproduced']=actor.refinement_events==json.loads((run/'refinement_events.json').read_text())
    with np.load(run/'refinement_paths.npz') as z:
        for key,value in [('correction',actor.refinement_path),('remaining',actor.refined_path),
                          ('remaining_wrists',actor.refined_wrists),('effective_targets',actor.effective_targets)]:
            checks[key+'_reproduced']=np.array_equal(z[key],np.asarray(value if value is not None else []))
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(source_code)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,
        maximum_command_error_nm=maximum,compared_commands=count,camera_frames_consumed=fi,
        source_failure_boundary_verified=boundary,source_contract_sha256=sha(run/'contract.json'),
        source_review_sha256=sha(run/'review.json'),source_trace_sha256=r['trace_sha256'],
        source_sensors_sha256=r['sensors_sha256'],public_model_sha256=c['public_model_sha256'],
        source_sha256=sha(a.output/Path(__file__).name),controller_source_sha256=c['source_sha256'],
        physical_plant_loaded=False,wall_seconds=time.monotonic()-started,
        initialized_runtime_passed=r['passed_runtime_diagnostic'],complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
