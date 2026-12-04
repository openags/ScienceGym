"""Inspect retained carried-tool geometry using native depth and own sensors.

This is an observation diagnostic, not a new manipulation execution. Public
grasp geometry bounds the search; physical object poses only score the result
after registration. A partial CAD surface fit is not a qualified tip estimate.
"""
import argparse
import json
from pathlib import Path
import zipfile

import mujoco
import numpy as np
from PIL import Image
from scipy.spatial.transform import Rotation
import trimesh

from carry_station_localization import localize_station
from device_contact_scope import sha
from observations import robot_joints
from tool_cameras import ToolCameras
from retained_rim_observation import RetainedRimObservation


def frame(position, rotation):
    result=np.eye(4);result[:3,3]=position;result[:3,:3]=np.asarray(rotation).reshape(3,3)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['run','robot','grasp_run','output']:parser.add_argument(n,type=Path)
    parser.add_argument('--estimated-xy',nargs=2,type=float,required=True)
    parser.add_argument('--hd',action='store_true',help='Render a separate native 1280 x 720 D435i mode for distal surfaces; do not rescale pixels')
    parser.add_argument('--physics-report',help='Explicit independent report filename for a fresh pickup/transport run')
    parser.add_argument('--runtime-only',action='store_true',help='Observe a fresh-run recording before independent qualification; diagnostic evidence only')
    parser.add_argument('--time-s',type=float,help='Inspect a selected recorded component state instead of its last sample')
    parser.add_argument('--diagnose-failed',action='store_true',help='Allow observation-only diagnosis of a failed component; no execution qualification')
    parser.add_argument('--robust-rim-depth',action='store_true',help='Use deterministic observed-plane consensus to reject mixed RGB/depth edge points; original geometric gates remain unchanged')
    a=parser.parse_args();run,robot,grasp,out=a.run,a.robot,a.grasp_run,a.output
    if a.runtime_only and a.physics_report:parser.error('Choose either an independent report or explicit runtime-only diagnosis')
    fresh_record=bool(a.physics_report or a.runtime_only)
    c=json.loads((run/'contract.json').read_text())
    if a.runtime_only:
        r=json.loads((run/'result.json').read_text())
        assert r['failure'] is None or a.diagnose_failed
        assert r['trace_sha256']==sha(run/'trace.npz') and r['contract_sha256']==sha(run/'contract.json')
        assert c['model_sha256']==sha(run/'world.xml')
    elif a.physics_report:
        if Path(a.physics_report).name!=a.physics_report:parser.error('Physics report must be local to the source run')
        r=json.loads((run/a.physics_report).read_text())
        assert r['passed'] and r['source_trace_sha256']==sha(run/'trace.npz')
        assert r['source_model_sha256']==c['model_sha256']==sha(run/'world.xml')
    else:
        r=json.loads((run/'review.json').read_text())
        completed=r.get('passed_development_diagnostic',r.get('passed_runtime_diagnostic',False))
        assert (completed or a.diagnose_failed) and r['trace_sha256']==sha(run/'trace.npz')
        assert c['world_sha256']==sha(run/'world.xml')
    prior=json.loads((grasp/'policy_source/tool_prior.json').read_text())
    shape=grasp/'object_shape_source/tool_shape.glb'
    assert sha(shape)==prior['tool_shape_sha256']
    m=mujoco.MjModel.from_xml_path(str(run/'world.xml'));d=mujoco.MjData(m)
    if fresh_record:
        from evaluate_tool_actuation_recording import rows
        with zipfile.ZipFile(run/'trace.npz') as archive:
            times=rows(archive,'time')
            last=len(times)-1 if a.time_s is None else int(np.argmin(abs(times-a.time_s)))
            d.qpos[:]=rows(archive,'qpos',last,last+1)[0]
            d.qvel[:]=rows(archive,'qvel',last,last+1)[0]
    else:
        with np.load(run/'trace.npz') as z:
            samples=z['samples'];row=samples[-1] if a.time_s is None else samples[np.argmin(abs(samples[:,0]-a.time_s))]
        d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:]
    mujoco.mj_forward(m,d)
    cm=mujoco.MjModel.from_xml_path(str(robot))
    camera=ToolCameras(m)
    try:images=camera.read(d)
    finally:camera.close()
    names=[cm.joint(j).name for j in robot_joints(cm)]
    packet=dict(time_s=0.,depth=None,joint_position=np.array([d.sensor(n+'_encoder').data[0] for n in names]),
        joint_velocity=np.array([d.sensor(n+'_velocity').data[0] for n in names]),
        imu_quaternion=d.sensor('imu_orientation').data.copy(),imu_gyro=d.sensor('imu_angular_velocity').data.copy())
    cd,localization=localize_station(cm,packet,images['head_depth'],a.estimated_xy)
    map_images={}
    if a.hd:
        from sensor_rendering import depth_renderer
        map_images={('map_'+name):value for name,value in images.items()}
        camera=ToolCameras(m);camera.rgb.close();camera.depth.close()
        camera.rgb=mujoco.Renderer(m,height=720,width=1280,max_geom=m.ngeom+1000)
        camera.depth=depth_renderer(m,720,1280)
        try:images=camera.read(d)
        finally:camera.close()
    tool_scene=trimesh.load(shape,force='scene',process=False)
    parts=json.loads(Path('runs/ftir_approach_11/laboratory_import.json').read_text())['parts']
    worktop=next(part['geom'] for part in parts if part['source_part']=='cary_bench_worktop')
    observed,points,pixels,camera_args=RetainedRimObservation(cm,prior,tool_scene,worktop).detect(cd,images['head_rgb'],images['head_depth'],robust_depth_edges=a.robust_rim_depth)
    observation=observed['observation'];distal=observed['distal_observation'];specimen=observed['specimen_observation']
    wrist_frame=np.asarray(observed['sensed_wrist_frame']);expected=np.asarray(observed['nominal_cad_frame'])
    from optical_coupon_observation import detect
    blank_specimen=detect(np.zeros_like(images['head_rgb']),*camera_args,robust_depth_edges=a.robust_rim_depth)
    out.mkdir(parents=True,exist_ok=False)
    Image.fromarray(images['head_rgb']).save(out/'head_rgb.png')
    np.savez_compressed(out/'inputs.npz',**images,**map_images,**{k:v for k,v in packet.items() if k!='depth'},estimated_xy_m=a.estimated_xy)
    np.savez_compressed(out/'visible_surface.npz',points=points,pixels=pixels)
    truth=frame(d.body('tweezer').xpos,d.body('tweezer').xmat)
    # The plant body is rooted at the heel; the public CAD uses the source
    # asset origin. This fixed station-builder transform is evaluator-only.
    root_in_asset=np.asarray(c.get('tool_physical_geometry',{}).get('root_in_asset_m',[.13,0.,.00575]),dtype=float)
    if root_in_asset.shape!=(3,) or not np.isfinite(root_in_asset).all():
        raise ValueError('Invalid public tool root transform')
    truth[:3,3]-=truth[:3,:3]@root_in_asset
    def score(transform):
        return dict(position_error_m=float(np.linalg.norm(transform[:3,3]-truth[:3,3])),
            rotation_error_rad=float(np.linalg.norm(Rotation.from_matrix(transform[:3,:3]@truth[:3,:3].T).as_rotvec())))
    evaluation=dict(initial=score(expected),body_estimate_error_m=(cd.qpos[:3]-d.qpos[:3]).tolist())
    if specimen['candidate_found']:
        g=m.geom('optical_copper_witness');normal=d.body('optical_witness_white').xmat.reshape(3,3)[:,2].copy()
        measured=specimen['candidate'];direction=np.asarray(measured['normal_toward_camera'])
        if normal@direction<0.:normal=-normal
        # Mesh compilation rotates principal axes; geom local Z and size[1]
        # are not a cylinder's source normal/half-thickness for this mesh.
        mid=int(m.geom_dataid[g.id])
        vertices=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
        world_vertices=vertices@d.geom(g.id).xmat.reshape(3,3).T+d.geom(g.id).xpos
        heights=world_vertices@normal
        surface=world_vertices[heights>=heights.max()-1e-7].mean(axis=0)
        evaluation['specimen']=dict(observed_rim_center_error_m=(np.asarray(measured['center_m'])-surface).tolist(),
            observed_normal_error_degrees=float(np.rad2deg(np.arccos(np.clip(normal@direction,-1.,1.)))))
    if 'surface_fit' in observation:
        fit=observation['surface_fit'];evaluation['fitted']=score(frame(fit['position_m'],fit['rotation_matrix']))
    evaluation['distal']={}
    for side,observed in distal['sides'].items():
        if 'tip_center_m' not in observed:continue
        terminal=max((b for b in range(m.nbody) if (m.body(b).name or '').startswith(side+'_beam_')),
                     key=lambda b:int(m.body(b).name.rsplit('_',1)[1]))
        suffix=m.body(terminal).name.rsplit('_',1)[1]
        g=m.geom(side+'_steel_arm_'+suffix).id;k=int(m.geom_dataid[g])
        vertices=m.mesh_vert[m.mesh_vertadr[k]:m.mesh_vertadr[k]+m.mesh_vertnum[k]]
        world=vertices@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g]
        body=d.body(terminal);local=(world-body.xpos)@body.xmat.reshape(3,3)
        tip=world[local[:,0]<=local[:,0].min()+1e-7].mean(axis=0)
        evaluation['distal'][side]=dict(tip_center_error_m=(np.array(observed['tip_center_m'])-tip).tolist())
    files=[Path(__file__).name,'retained_rim_observation.py','held_tool_observation.py','distal_tweezer_observation.py','optical_coupon_observation.py','tool_pose.py','robot_source_meshes.py','carry_station_localization.py']
    if fresh_record:files.append('evaluate_tool_actuation_recording.py')
    for name in files:(out/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    report=dict(scope=__doc__,observation=observation,distal_observation=distal,specimen_observation=specimen,
        blank_specimen_rejected=not blank_specimen['candidate_found'],localization=localization,private_evaluation=evaluation,
        sensed_wrist_frame=wrist_frame.tolist(),nominal_cad_frame=expected.tolist(),
        camera_mode=[1280,720] if a.hd else [640,480],native_rendering=True,image_upscaling=False,
        camera_mode_source='https://www.realsenseai.com/products/depth-camera-d435i/',
        simulated_depth_noise_or_hardware_accuracy_qualified=False,
        source_world_sha256=sha(run/'world.xml'),source_trace_sha256=sha(run/'trace.npz'),public_robot_sha256=sha(robot),
        source_grasp_prior_sha256=sha(grasp/'policy_source/tool_prior.json'),source_shape_sha256=sha(shape),
        source_root_in_asset_m=root_in_asset.tolist(),
        source_independent_report_sha256=sha(run/a.physics_report) if a.physics_report else None,
        source_runtime_only=bool(a.runtime_only),
        source_runtime_result_sha256=sha(run/'result.json') if a.runtime_only else None,
        selected_record_time_s=float(times[last]) if fresh_record else float(row[0]),
        source_failed_diagnostic=bool(a.diagnose_failed and (r['failure'] is not None if a.runtime_only else not r.get('passed_development_diagnostic',r.get('passed_runtime_diagnostic',r.get('passed',False))))),
        observed_depth_edge_consensus_enabled=a.robust_rim_depth,
        inputs_sha256=sha(out/'inputs.npz'),source_sha256={name:sha(out/name) for name in files},
        physical_execution_qualified=False,tip_pose_qualified=False,complete_demo_qualified=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(observation=observation,distal_observation=distal,private_evaluation=evaluation)))


if __name__=='__main__':main()
