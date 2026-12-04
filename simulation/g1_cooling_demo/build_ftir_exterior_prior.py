"""Export unposed source housings and key landmarks for visual registration.

Only two rigid external housings and object-local key-cap geometry are exported.
Room placement, robot state, device joint state and collision contacts are absent.
The private build receipt records the pinned source, separately from actor data.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np

from device_contact_scope import sha
from frozen_collision_plugins import load


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();scene=args.scene.resolve();out=args.output.resolve()
    binding=json.loads((scene/'binding.json').read_text())
    assert sha(scene/'world.xml')==binding['world_sha256']
    load(binding['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    model=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));data=mujoco.MjData(model)
    mujoco.mj_forward(model,data);origin=data.body('lab_nicolet').xpos.copy()
    rotation=data.body('lab_nicolet').xmat.reshape(3,3).copy()
    def mesh(gid):
        mid=model.geom_dataid[gid];va=model.mesh_vertadr[mid];vn=model.mesh_vertnum[mid]
        fa=model.mesh_faceadr[mid];fn=model.mesh_facenum[mid]
        vertices=model.mesh_vert[va:va+vn]@data.geom_xmat[gid].reshape(3,3).T+data.geom_xpos[gid]
        return (vertices-origin)@rotation,model.mesh_face[fa:fa+fn].copy()
    normal=(-data.xaxis[model.joint('nicolet_key_slide_0').id])@rotation
    keys=[]
    for k in range(4):
        bid=model.body('nicolet_key_'+str(k)).id
        geoms=np.flatnonzero((model.geom_bodyid==bid)&(model.geom_group==2))
        assert len(geoms)==1
        vertices,_=mesh(int(geoms[0]));heights=vertices@normal
        keys.append(vertices[heights>=heights.max()-1e-6].mean(axis=0))
    arrays=dict(keys=np.array(keys),normal=normal)
    parts=['lab_part_2338','lab_part_2343']
    for i,name in enumerate(parts):
        vertices,faces=mesh(model.geom(name).id)
        arrays['housing_'+str(i)+'_vertices']=vertices;arrays['housing_'+str(i)+'_faces']=faces
    out.mkdir(parents=True,exist_ok=False);np.savez_compressed(out/'ftir_exterior_prior.npz',**arrays)
    shutil.copyfile(__file__,out/Path(__file__).name)
    report=dict(scope=__doc__,source_world_sha256=sha(scene/'world.xml'),parts=parts,
        artifact_sha256=sha(out/'ftir_exterior_prior.npz'),source_sha256=sha(out/Path(__file__).name),
        exported_fields=sorted(arrays),world_pose_exported=False,device_state_exported=False,
        source_housing_triangles=[len(arrays['housing_'+str(i)+'_faces']) for i in range(2)],
        qualified_robot_operation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))


if __name__=='__main__':main()
