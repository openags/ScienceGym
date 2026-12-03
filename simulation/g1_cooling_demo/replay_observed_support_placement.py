"""Reproduce placement commands and decisions from recorded public inputs only."""
import argparse
import importlib
import json
from pathlib import Path
import sys
import zipfile

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();run=a.run.resolve();c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    for key,file in [('contract_sha256','contract.json'),('trace_sha256','trace.npz'),('sensors_sha256','sensors.npz'),
                     ('events_sha256','events.json'),('phases_sha256','phases.json'),('observations_sha256','placement_observations.json'),
                     ('controller_history_sha256','controller_history.npz'),('support_load_events_sha256','support_load_events.json')]:
        assert r[key]==sha(run/file)
    for key,file in [('inputs_sha256','inputs.json'),('proposal_sha256','proposal.json'),('public_start_sha256','public_start.npz')]:
        assert c[key]==sha(run/file)
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    assert c['public_model_sha256']==sha(c['public_model'])
    sys.path.insert(0,str(run));module=importlib.import_module('observed_support_placement')
    m=mujoco.MjModel.from_xml_path(c['public_model']);own=mujoco.MjData(m)
    assert m.nu==43 and not any(m.body(i).name in {'tweezer','optical_witness_white','vacuum_pen'} for i in range(m.nbody))
    with np.load(run/'public_start.npz') as z:own.qpos[:]=z['qpos'];own.qvel[:]=z['qvel'];initial=z['torque'].copy()
    mujoco.mj_forward(m,own)
    actor=module.ObservedSupportPlacement(m,own,initial,json.loads((run/'inputs.json').read_text()),json.loads((run/'proposal.json').read_text()))
    with np.load(run/'sensors.npz') as z:sensors={key:z[key] for key in z.files}
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=count=0;maximum=0.;failure=None;boundary=False;phases=[]
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive,archive.open('motor_controls.npy') as stream:
            version=np.lib.format.read_magic(stream);shape,fortran,dtype={(1,0):np.lib.format.read_array_header_1_0,(2,0):np.lib.format.read_array_header_2_0}[version](stream)
            assert not fortran;cursor=0;stride=dtype.itemsize*shape[1]
            for i,t in enumerate(sensors['time_s']):
                packet={key:sensors[key][i] for key in sensors};packet['depth']=None;images=None
                if fi<len(frames) and abs(float(t)-frames[fi]['time_s'])<1e-8:
                    file=run/'camera_frames'/frames[fi]['file'];assert sha(file)==frames[fi]['sha256']
                    with np.load(file) as z:
                        packet['depth']=z['head_depth'].copy();images=dict(head_rgb=z['sample_head_rgb'].copy(),head_depth=z['sample_head_depth'].copy())
                    fi+=1
                try:
                    command=actor.torque(packet)
                    if images is not None:actor.observe(float(t),images)
                except (ValueError,RuntimeError) as error:
                    boundary=str(error)==r['failure'] and i==len(sensors['time_s'])-1
                    if not boundary:raise
                    break
                phases.append(dict(time_s=float(t),phase=actor.stage))
                step=round(float(t)/c['physics_timestep_s']);assert cursor<=step<shape[0]
                stream.read((step-cursor)*stride);recorded=np.frombuffer(stream.read(stride),dtype=dtype)[c['laboratory_actuation']['robot_motor_ids']]
                cursor=step+1;maximum=max(maximum,float(np.max(abs(command-recorded))));count+=1
                if i%10000==0:print(json.dumps(dict(time_s=float(t),maximum_command_error_nm=maximum)),flush=True)
    except (ValueError,RuntimeError,AssertionError) as error:failure=repr(error)
    finally:actor.close()
    checks=dict(no_replay_exception=failure is None,commands_reproduced=maximum<1e-8,
        all_sensor_packets_consumed=count+int(boundary)==len(sensors['time_s']),all_camera_frames_consumed=fi==len(frames),
        phase_decisions_reproduced=phases==json.loads((run/'phases.json').read_text()),
        motion_and_opening_events_reproduced=actor.events==json.loads((run/'events.json').read_text()),
        image_decisions_reproduced=actor.observations==json.loads((run/'placement_observations.json').read_text()),
        support_load_decisions_reproduced=actor.support_load.records==json.loads((run/'support_load_events.json').read_text()))
    with np.load(run/'controller_history.npz') as z:
        checks['tracking_reproduced']=np.array_equal(np.asarray(actor.tracking),z['tracking'])
        checks['grip_observer_reproduced']=np.array_equal(np.asarray(actor.grip_feedback.history),z['grip'])
    checks={key:bool(value) for key,value in checks.items()};a.output.mkdir(parents=True,exist_ok=False)
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,compared_commands=count,
        maximum_command_error_nm=maximum,source_failure_boundary_verified=boundary,
        source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
        source_trace_sha256=r['trace_sha256'],source_sensors_sha256=r['sensors_sha256'],source_sha256=sha(__file__),
        physical_plant_loaded=False,source_runtime_passed=r['passed_runtime_diagnostic'],complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
