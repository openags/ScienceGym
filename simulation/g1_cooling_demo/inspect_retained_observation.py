"""Check late tool visibility from a recorded initialized trial.

Rendering uses a recorded physical state. The detector sees only RGB-D,
proprioception, the public robot/map and source CAD. This poststate diagnostic
does not reproduce native history or qualify a live observation/interaction.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
from PIL import Image
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from evaluate_tool_actuation_recording import rows
from observations import robot_joints
from observed_distal_surfaces import ObservedSurfaceDistalObservation
from observed_rim_planning import observed_memory
from retained_rim_observation import RetainedRimObservation
from tool_cameras import ToolCameras, HeadDepthCamera


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['run','output']:p.add_argument(name,type=Path)
    p.add_argument('--times',nargs='+',type=float,required=True);a=p.parse_args()
    run=a.run.resolve();out=a.output.resolve()
    c=json.loads((run/'contract.json').read_text());r=json.loads((run/'review.json').read_text())
    assert sha(run/'contract.json')==r['contract_sha256']
    assert sha(run/'trace.npz')==r['trace_sha256'] and sha(run/'world.xml')==c['world_sha256']
    source=Path(c['source_run']);robot=source/'controller_model/world.xml'
    assert sha(robot)==c['public_robot_sha256']
    prior=json.loads((source/'policy_source/tool_prior.json').read_text())
    shape=source/'object_shape_source/tool_shape.glb';assert sha(shape)==prior['tool_shape_sha256']
    request=c['sample_request']['sample_approach']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(robot));names=[cm.joint(j).name for j in robot_joints(cm)]
    scene=trimesh.load(shape,force='scene',process=False)
    observer=RetainedRimObservation(cm,prior,scene,request['worktop_geom'])
    observer.distal=ObservedSurfaceDistalObservation(scene,request['retained_cycle']['planar_flexure_prior'])
    rgbd=ToolCameras(m,height=720,width=1280);mapping=HeadDepthCamera(m)
    out.mkdir(parents=True,exist_ok=False);records=[]
    try:
        with zipfile.ZipFile(run/'trace.npz') as archive:
            for now in a.times:
                row=rows(archive,'samples',round(now/.001),round(now/.001)+1)[0]
                d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];mujoco.mj_forward(m,d)
                images=rgbd.read(d);depth=mapping.read(d)
                packet=dict(time_s=0.,depth=None,
                    joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                    joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                    imu_quaternion=d.sensor('imu_orientation').data.copy(),
                    imu_gyro=d.sensor('imu_angular_velocity').data.copy())
                estimate=np.asarray(c['initial_controller_qpos'])[:2]
                own,localization=localize_station(cm,packet,depth,estimate)
                observed,points,pixels,_=observer.detect(own,images['head_rgb'],images['head_depth'],robust_depth_edges=True)
                prefix=f'{now:07.3f}'
                Image.fromarray(images['head_rgb']).save(out/(prefix+'.png'))
                np.savez_compressed(out/(prefix+'.npz'),**images,map_head_depth=depth,
                    **{k:v for k,v in packet.items() if k!='depth'},estimated_xy_m=estimate,
                    own_qpos=own.qpos,own_qvel=own.qvel,visible_points=points,visible_pixels=pixels)
                usable=observed['distal_observation']['both_visible'] and observed['specimen_observation']['candidate_found']
                record=dict(time_s=float(row[0]),observation=observed,localization=localization,
                    usable=bool(usable),memory=observed_memory(observed) if usable else None,
                    input_sha256=sha(out/(prefix+'.npz')),image_sha256=sha(out/(prefix+'.png')))
                (out/(prefix+'.json')).write_text(json.dumps(record,indent=2)+'\n');records.append(record)
                print(json.dumps(dict(time_s=float(row[0]),both_tips=observed['distal_observation']['both_visible'],
                    sample=observed['specimen_observation']['candidate_found'])),flush=True)
    finally:rgbd.close();mapping.close()
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,records=records,source_trace_sha256=r['trace_sha256'],
        source_contract_sha256=r['contract_sha256'],public_model_sha256=sha(robot),
        detector_received_native_object_state=False,initialized_render_only=True,
        native_history_replayed=False,source_sha256=sha(__file__),live_observation_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
