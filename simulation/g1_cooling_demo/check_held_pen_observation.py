"""Check visibility of a carried pen from native depth and public source CAD.

Retained plant state only produces sensor frames and scores them privately.
The pose proposal uses own sensors, static-map registration, and the earlier
encoder-derived grasp hypothesis. It receives no current pen or sample pose.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from held_tool_observation import HeldToolObservation
from observations import robot_joints
from robot_source_meshes import robot_source_meshes
from tool_cameras import ToolCameras
from sensor_rendering import depth_renderer


def frame(obj):
    result=np.eye(4);result[:3,3]=obj.xpos;result[:3,:3]=obj.xmat.reshape(3,3);return result


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['run','robot','asset','output']:p.add_argument(n,type=Path)
    p.add_argument('--times',type=float,nargs='+',default=[.8,13.5,18.,27.])
    a=p.parse_args();r=json.loads((a.run/'review.json').read_text())
    assert r['trace_sha256']==sha(a.run/'trace.npz') and r['world_sha256']==sha(a.run/'world.xml')
    source=json.loads((a.asset/'source.json').read_text());shape=a.asset/'tool.glb'
    assert source['geometry_sha256']==sha(shape)
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
    cm=mujoco.MjModel.from_xml_path(str(a.robot))
    with np.load(a.run/'trace.npz') as z:samples=z['samples'].copy()
    meshes=robot_source_meshes(cm,visual_groups=(1,2));mesh=trimesh.load(shape,force='scene',process=False).to_geometry()
    observer=HeldToolObservation(mesh,meshes)
    camera=ToolCameras(m);hd=ToolCameras(m);hd.rgb.close();hd.depth.close()
    hd.rgb=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000);hd.depth=depth_renderer(m,720,1280)
    names=[cm.joint(j).name for j in robot_joints(cm)];rows=[];a.output.mkdir(parents=True,exist_ok=False)
    try:
        for requested in a.times:
            row=samples[np.argmin(abs(samples[:,0]-requested))]
            d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];mujoco.mj_forward(m,d)
            packet=dict(time_s=0.,depth=None,joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
                joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
                imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
            map_images=camera.read(d)
            own,localization=localize_station(cm,packet,map_images['head_depth'],r['initial_xy_prior_m'])
            images=hd.read(d);cid=cm.camera('head_depth').id;camera_frame=np.eye(4)
            camera_frame[:3,3]=own.cam_xpos[cid];camera_frame[:3,:3]=own.cam_xmat[cid].reshape(3,3)
            expected=frame(own.site('right_wrist_reference'))@np.array(r['acquired_frame_in_wrist'])
            observation,points,pixels=observer.detect(images['head_depth'],camera_frame,float(cm.cam_fovy[cid]),
                expected,{name:frame(own.body(name)) for name in meshes})
            truth=frame(d.body('vacuum_pen'));evaluation={}
            for label,transform in [('prior',expected)]:
                evaluation[label]=dict(position_error_m=float(np.linalg.norm(transform[:3,3]-truth[:3,3])),
                    rotation_error_rad=float(Rotation.from_matrix(transform[:3,:3]@truth[:3,:3].T).magnitude()))
            if 'surface_fit' in observation:
                fit=observation['surface_fit'];evaluation['fitted']=dict(position_error_m=float(np.linalg.norm(np.array(fit['position_m'])-truth[:3,3])),
                    rotation_error_rad=float(Rotation.from_matrix(np.array(fit['rotation_matrix'])@truth[:3,:3].T).magnitude()))
            folder=a.output/f'{requested:.3f}';folder.mkdir();Image.fromarray(images['head_rgb']).save(folder/'head_rgb.png')
            np.savez_compressed(folder/'inputs.npz',**images,map_head_depth=map_images['head_depth'],**{k:v for k,v in packet.items() if k!='depth'})
            np.savez_compressed(folder/'visible_surface.npz',points=points,pixels=pixels)
            rows.append(dict(time_s=float(row[0]),observation=observation,localization=localization,private_evaluation=evaluation,
                sensor_inputs_sha256=sha(folder/'inputs.npz')))
            print(json.dumps(dict(time_s=float(row[0]),candidate=observation['candidate_found'],visible_points=len(points),private_evaluation=evaluation)),flush=True)
    finally:camera.close();hd.close()
    files=[Path(__file__).name,'held_tool_observation.py','tool_pose.py','robot_source_meshes.py','carry_station_localization.py']
    for n in files:(a.output/n).write_bytes(Path(__file__).with_name(n).read_bytes())
    report=dict(scope=__doc__,rows=rows,source_trace_sha256=sha(a.run/'trace.npz'),source_world_sha256=sha(a.run/'world.xml'),
        public_model_sha256=sha(a.robot),source_cad_sha256=sha(shape),source_sha256={n:sha(a.output/n) for n in files},
        real_sensor_noise_qualified=False,contact_precision_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
