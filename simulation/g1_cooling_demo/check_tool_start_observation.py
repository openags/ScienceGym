"""Check one native start RGB-D observation before a fresh tool trial.

Only the declared initial own-robot state, public bench map, pixels and unposed
tool mesh enter detection and fitting. One static frame does not qualify visual
servoing, approach, grasp accuracy, physical interaction or a full task.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
from PIL import Image
import trimesh

from device_contact_scope import sha
from tool_cameras import ToolCameras
from tool_observation import detect
from tool_pose import ToolPose


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('station',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();station,out=args.station,args.output
    contract=json.loads((station/'contract.json').read_text());shape=contract['unposed_tool_shape']
    assert contract['plant_sha256']==sha(station/'world.xml') and shape['sha256']==sha(Path(shape['path']))
    model=mujoco.MjModel.from_xml_path(str(station/'world.xml'));data=mujoco.MjData(model)
    data.qpos[:]=contract['initial_qpos'];data.qvel[:]=contract['initial_qvel'];mujoco.mj_forward(model,data)
    public=mujoco.MjModel.from_xml_path(str(station/'robot_predictor.xml'));own=mujoco.MjData(public)
    assert all(public.body(b).name not in {'tweezer','optical_witness_white'} for b in range(public.nbody))
    for j in range(public.njnt):
        name=public.joint(j).name;own.joint(name).qpos[:]=data.joint(name).qpos;own.joint(name).qvel[:]=data.joint(name).qvel
    mujoco.mj_forward(public,own)
    cameras=ToolCameras(model)
    try:images=cameras.read(data)
    finally:cameras.close()
    def camera(name):
        i=public.camera(name).id;T=np.eye(4)
        T[:3,:3]=own.cam_xmat[i].reshape(3,3);T[:3,3]=own.cam_xpos[i]
        return T,float(public.cam_fovy[i])
    D,df=camera('head_depth');C,cf=camera('head_rgb')
    g=public.geom('lab_part_1514').id;k=int(public.geom_dataid[g])
    assert public.body(public.geom_bodyid[g]).name=='lab_architecture'
    vertices=public.mesh_vert[public.mesh_vertadr[k]:public.mesh_vertadr[k]+public.mesh_vertnum[k]]
    vertices=vertices@own.geom_xmat[g].reshape(3,3).T+own.geom_xpos[g]
    lo,hi=vertices.min(0),vertices.max(0);lo[2]=hi[2]+.002;hi[2]+=.18
    detection,cloud=detect(images['head_rgb'],images['head_depth'],D,C,df,cf,[lo,hi],shape['appearance_threshold_uint8'],
        appearance_comparison=shape.get('appearance_comparison','below'))
    mesh=trimesh.load(shape['path'],force='scene',process=False).to_geometry()
    fit=ToolPose(mesh.vertices,mesh.faces).estimate(cloud) if detection['candidate_found'] else None
    accepted=bool(fit and fit['candidate_found'] and fit['best']['median_surface_distance_m']<=.0007 and fit['best']['inlier_fraction']>=.9)
    out.mkdir(parents=True,exist_ok=False);np.savez_compressed(out/'native_rgbd.npz',**images)
    Image.fromarray(images['head_rgb']).save(out/'head_rgb.png')
    (out/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    report=dict(scope=__doc__,single_frame_fit_accepted=accepted,detection=detection,fit=fit,
        source_contract_sha256=sha(station/'contract.json'),source_world_sha256=sha(station/'world.xml'),
        public_model_sha256=sha(station/'robot_predictor.xml'),unposed_shape_sha256=shape['sha256'],
        camera_record_sha256=sha(out/'native_rgbd.npz'),source_sha256=sha(out/Path(__file__).name),
        own_robot_pose_source='Declared start state',handled_object_truth_input=False,
        qualified_perception=False,qualified_grasp=False,qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(single_frame_fit_accepted=accepted,detection=detection)),flush=True)
    raise SystemExit(0 if accepted else 1)


if __name__=='__main__':main()
