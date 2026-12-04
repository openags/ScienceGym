"""Reproduce station-entry commands using only recorded public controller inputs."""
import argparse
import importlib
import json
from pathlib import Path
import sys
import time

import mujoco
import numpy as np

from device_contact_scope import sha


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);a=p.parse_args();run=a.run.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert r['contract_sha256']==sha(run/'contract.json') and r['trace_sha256']==sha(run/'trace.npz')
    for name,digest in c['source_sha256'].items():assert sha(run/name)==digest,name
    sys.path.insert(0,str(run))
    Arm=importlib.import_module('held_arm_approach').HeldArmApproach
    Arrival=importlib.import_module('payload_station_controller').PayloadStationController
    geometry=importlib.import_module('carry_station_localization')
    source=Path(c['source_run']);prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    plan=Path(c['plan']);assert sha(plan/'review.json')==c['plan_review_sha256']
    assert sha(c['public_model'])==c['public_model_sha256']
    model=mujoco.MjModel.from_xml_path(c['public_model'])
    assert model.nu==43 and not any(model.body(b).name in {'tweezer','optical_witness_white'} for b in range(model.nbody))
    with np.load(plan/'paths.npz') as z:path=z['path']
    arm=Arm(model,np.asarray(c['initial_controller_qpos']),np.asarray(c['initial_controller_qvel']),
        np.asarray(c['initial_robot_torque']),None,None,prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],
        authored_path=path,motion_seconds=12.,visual_map_feedback=True)
    with np.load(run/'sensors.npz') as z:sensors={k:z[k] for k in z.files}
    with np.load(run/'trace.npz') as z:controls=z['motor_controls']
    frames=json.loads((run/'camera_frames/index.json').read_text());fi=0;arrival=None;begin=None;handoff=None
    motor_ids=np.asarray(json.loads((source/'contract.json').read_text())['laboratory_actuation']['robot_motor_ids'])
    error=0.;first=None;failure=None;compared=0;started=time.monotonic();next_progress=0.
    try:
        for i,now in enumerate(sensors['time_s']):
            packet={k:v[i] for k,v in sensors.items()};packet['depth']=None
            if fi<len(frames) and abs(now-frames[fi]['time_s'])<1e-8:
                frame=frames[fi];fp=run/'camera_frames'/frame['file'];assert sha(fp)==frame['sha256']
                with np.load(fp) as z:packet['depth']=z['head_depth'].copy()
                fi+=1
            if arrival is None:
                command=arm.torque(packet)
                if arm.finished:
                    own,localization=geometry.localize_station(model,dict(packet,time_s=0.,depth=None),packet['depth'],arm.d.qpos[:2])
                    route=geometry.station_route(model,own,prior['carrying_station_arrival'])
                    kwargs={'protect_retained_wrist':True} if c.get('protect_retained_wrist') else {}
                    arrival=Arrival(model,own.qpos.copy(),own.qvel.copy(),command,route,
                        prior['known_tool_mass_kg'],prior['known_tool_com_in_wrist_m'],**kwargs)
                    begin=float(now);handoff=dict(time_s=begin,localization=localization,route=route,
                        inherited_torque=command.tolist(),initial_controller_qpos=own.qpos.tolist(),
                        initial_controller_qvel=own.qvel.tolist(),plant_reset=False,object_pose_input=False)
            if arrival is not None:command=arrival.torque(dict(packet,time_s=float(now-begin),depth=None))
            step=round(float(now)/c['physics_period_s'])
            if step<len(controls):
                diff=float(np.max(abs(command-controls[step,motor_ids])));error=max(error,diff);compared+=1
                if diff>1e-8 and first is None:first=dict(time_s=float(now),maximum_command_error_nm=diff)
            if now>=next_progress-1e-8:
                print(json.dumps(dict(time_s=float(now),maximum_command_error_nm=error)),flush=True);next_progress+=5.
    except Exception as e:failure=type(e).__name__+': '+str(e)
    finally:arm.close()
    checks=dict(no_exception=failure is None,all_commands_reproduced=error<=1e-8 and compared>0,
        all_camera_frames_consumed=fi==len(frames),handoff_reproduced=handoff==json.loads((run/'arrival_handoff.json').read_text()),
        plant_model_not_loaded=True)
    result=dict(scope=__doc__,passed=all(checks.values()),checks=checks,failure=failure,first_command_mismatch=first,
        maximum_command_error_nm=error,compared_commands=compared,camera_frames_consumed=fi,wall_seconds=time.monotonic()-started,
        source_trace_sha256=sha(run/'trace.npz'),source_contract_sha256=sha(run/'contract.json'),source_review_sha256=sha(run/'review.json'),
        source_sensors_sha256=sha(run/'sensors.npz'),source_camera_index_sha256=sha(run/'camera_frames/index.json'),
        public_model_sha256=c['public_model_sha256'],controller_source_sha256=c['source_sha256'],
        replayer_sha256=sha(__file__),preceding_continuity_credited=False,complete_demo_qualified=False)
    (run/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    (run/'controller_replay.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
    if not result['passed']:raise SystemExit(1)


if __name__=='__main__':main()
