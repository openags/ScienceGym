"""Screen stance, work approach and rim hover from this arrival's public images.

Only a public planning copy moves between predicted endpoints. Actual motion
must replan each handoff from live sensors; these paths are not execution or
contact evidence and cannot replace the current grasp or specimen state.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from held_arm_planning import screen_paths
from held_stance_planning import screen_stance
from observed_rim_planning import observed_memory, plan_hover


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['source','observation','surfaces','request','output']:p.add_argument(name,type=Path)
    a=p.parse_args();source=a.source;out=a.output
    observation=json.loads((a.observation/'review.json').read_text());surfaces=json.loads((a.surfaces/'review.json').read_text())
    assert surfaces['passed_input_and_negative_checks'] and surfaces['source_observation_sha256']==sha(a.observation/'review.json')
    assert observation['inputs_sha256']==surfaces['source_inputs_sha256']==sha(a.observation/'inputs.npz')
    request=json.loads(a.request.read_text());prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    assert {k:v for k,v in request.items() if k not in {'sample_approach','active_retained_inspection'}}==prior['carrying_station_stand']
    memory=observed_memory(surfaces['observation']);robot=source/'controller_model/world.xml'
    assert observation['public_robot_sha256']==sha(robot)
    model=mujoco.MjModel.from_xml_path(str(robot));shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    tool=trimesh.load(shape,force='scene',process=False).to_geometry()
    with np.load(a.observation/'inputs.npz') as z:inputs={k:z[k] for k in z.files}
    packet={k:inputs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']};packet.update(time_s=0.,depth=None)
    own,localization=localize_station(model,packet,inputs['map_head_depth'],inputs['estimated_xy_m'])
    initial=own.qpos.copy();initial_velocity=own.qvel.copy();plans={};records=[];failure=None
    out.mkdir(parents=True,exist_ok=False)
    try:
        path,rows,reason=screen_stance(model,own,prior,tool,raise_m=request['raise_m'],waist_pitch=request['waist_pitch_rad'],
            base_shift_radius_m=request.get('base_shift_radius_m',0.),source_assembly=request['source_assembly'])
        records.append(dict(stage='stance',failure=reason,rows=rows))
        if reason is not None:raise RuntimeError('No screened work stance: '+str(reason))
        plans['stance']=np.asarray(path);own.qpos[:]=path[-1];own.qvel[:]=0.;mujoco.mj_forward(model,own)
        work=request['sample_approach'];height=work['height_above_target_m']
        paths,rows=screen_paths(model,own,prior,tool,work['authored_wrist_pose'],heights=[height],joint_space=True)
        records.append(dict(stage='work',rows=rows));key=f'{height:.3f}'
        if key not in paths:raise RuntimeError('No screened work approach')
        plans['work']=paths[key];own.qpos[:]=paths[key][-1];own.qvel[:]=0.;mujoco.mj_forward(model,own)
        paths,evidence=plan_hover(model,own,prior,tool,memory,hover_m=work['hover_m'])
        if '0.000' not in paths and work.get('hover_waist_motion_limit_rad',0.):
            first=evidence;paths,evidence=plan_hover(model,own,prior,tool,memory,hover_m=work['hover_m'],waist_motion_limit_rad=work['hover_waist_motion_limit_rad'])
            evidence['preceding_fixed_waist_attempt']=first
        records.append(dict(stage='hover',evidence=evidence))
        if '0.000' not in paths:raise RuntimeError('No screened observed rim hover')
        plans['hover']=paths['0.000']
    except (ValueError,RuntimeError) as error:failure=str(error)
    np.savez_compressed(out/'paths.npz',**plans);np.savez_compressed(out/'initial_public_estimate.npz',qpos=initial,qvel=initial_velocity)
    files=[Path(__file__).name,'held_stance_planning.py','held_arm_planning.py','observed_rim_planning.py','carry_station_localization.py']
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,passed_static_sequence=failure is None and len(plans)==3,failure=failure,
        stages=records,path_states={name:len(path) for name,path in plans.items()},observed_memory=memory,localization=localization,
        source_observation_sha256=sha(a.observation/'review.json'),source_surface_review_sha256=sha(a.surfaces/'review.json'),
        source_request_sha256=sha(a.request),public_robot_sha256=sha(robot),paths_sha256=sha(out/'paths.npz'),
        source_sha256={name:sha(out/name) for name in files},physical_plant_loaded=False,native_object_state_input=False,
        predicted_endpoint_handoffs_only=True,live_handoff_replanning_required=True,physical_execution_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps({k:report[k] for k in ['passed_static_sequence','failure','path_states']}),flush=True)
    if failure:raise SystemExit(1)


if __name__=='__main__':main()
