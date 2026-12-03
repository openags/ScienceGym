"""Check rigid-rotation invariance of the original copper/tip collision meshes.

Extract only the three compiled collision meshes at a recorded pose, verify
their world vertices, then rotate all three rigidly together. Their physical
overlap is constant. This is collision attribution, not a manipulation run.
"""
import argparse
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from device_contact_scope import sha


def words(values):return ' '.join(format(float(v),'.17g') for v in np.asarray(values).ravel())


def vertices(model,gid):
    mesh=int(model.geom_dataid[gid]);start=int(model.mesh_vertadr[mesh]);count=int(model.mesh_vertnum[mesh])
    return model.mesh_vert[start:start+count].astype(float)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path);p.add_argument('output',type=Path);p.add_argument('--time',type=float)
    p.add_argument('--state',choices=['recorded','final','inverse_final_step'],default='recorded')
    a=p.parse_args();c=json.loads((a.run/'contract.json').read_text());r=json.loads((a.run/'review.json').read_text())
    assert sha(a.run/'world.xml')==c['world_sha256'] and sha(a.run/'trace.npz')==r['trace_sha256']
    original=mujoco.MjModel.from_xml_path(str((a.run/'world.xml').resolve()));od=mujoco.MjData(original)
    with np.load(a.run/'trace.npz') as z:
        if a.state=='recorded':
            if a.time is None:p.error('A recorded sample requires --time')
            samples=z['samples'];row=samples[int(np.argmin(abs(samples[:,0]-a.time)))]
            od.qpos[:]=row[1:1+original.nq];state_time=float(row[0])
        else:
            od.qpos[:]=z['final_qpos'];state_time=float(r['simulated_seconds'])
            if a.state=='inverse_final_step':
                # Candidate pre-step pose, not a restored native checkpoint.
                # Its collision depth must be compared with the recorded abort.
                mujoco.mj_integratePos(original,od.qpos,z['final_qvel'],-float(c['physics_timestep_s']))
                state_time-=float(c['physics_timestep_s'])
    mujoco.mj_fwdPosition(original,od)
    names=['optical_copper_witness','negative_steel_arm_22','positive_steel_arm_22']
    ids=[original.geom(n).id for n in names];center=od.geom_xpos[ids[0]].copy()
    root=ET.Element('mujoco',model='original_tip_rotation_diagnostic')
    ET.SubElement(root,'compiler',angle='radian')
    ET.SubElement(root,'option',gravity='0 0 0',ccd_tolerance=str(original.opt.ccd_tolerance),ccd_iterations=str(original.opt.ccd_iterations))
    asset=ET.SubElement(root,'asset');world=ET.SubElement(root,'worldbody');contact=ET.SubElement(root,'contact')
    frames=[];expected=[]
    for gid,name in zip(ids,names):
        if original.geom_type[gid]!=mujoco.mjtGeom.mjGEOM_MESH:raise ValueError('Only the original mesh pairs are supported')
        mesh=int(original.geom_dataid[gid]);start=int(original.mesh_faceadr[mesh]);count=int(original.mesh_facenum[mesh])
        verts=vertices(original,gid);faces=original.mesh_face[start:start+count]
        ET.SubElement(asset,'mesh',name=name,vertex=words(verts),face=' '.join(map(str,faces.ravel())))
        body=ET.SubElement(world,'body',name=name);ET.SubElement(body,'freejoint',name=name+'_free')
        ET.SubElement(body,'geom',name=name,type='mesh',mesh=name,mass='1',contype='0',conaffinity='0')
        rotation=od.geom_xmat[gid].reshape(3,3).copy();position=od.geom_xpos[gid]-center
        frames.append((position,rotation));expected.append(verts@rotation.T+position)
    for name in names[1:]:ET.SubElement(contact,'pair',geom1=names[0],geom2=name,margin='0',gap='0')
    a.output.mkdir(parents=True,exist_ok=False);ET.ElementTree(root).write(a.output/'pair.xml',encoding='unicode')
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    m=mujoco.MjModel.from_xml_path(str((a.output/'pair.xml').resolve()));d=mujoco.MjData(m)
    def set_pose(turn):
        for name,(position,rotation) in zip(names,frames):
            d.joint(name+'_free').qpos[:]=np.r_[turn@position,Rotation.from_matrix(turn@rotation).as_quat(scalar_first=True)]
        mujoco.mj_fwdPosition(m,d)
    set_pose(np.eye(3));geometry_error=0.
    for name,reference in zip(names,expected):
        g=m.geom(name).id;actual=vertices(m,g)@d.geom_xmat[g].reshape(3,3).T+d.geom_xpos[g]
        geometry_error=max(geometry_error,float(cKDTree(reference).query(actual)[0].max()),float(cKDTree(actual).query(reference)[0].max()))
    if geometry_error>1e-8:raise ValueError('Extracted geometry differs by over 10 nm: '+str(geometry_error))
    records=[];summaries=[]
    cases=[('native_multi',0),('native_single',int(mujoco.mjtDisableBit.mjDSBL_MULTICCD)),
        ('legacy_multi',int(mujoco.mjtDisableBit.mjDSBL_NATIVECCD))]
    for variant,flags in cases:
        m.opt.disableflags=flags;values={name:[] for name in names[1:]}
        for axis in np.eye(3):
            for angle in np.linspace(-180.,180.,361):
                turn=Rotation.from_rotvec(axis*np.deg2rad(angle)).as_matrix();set_pose(turn)
                for name in names[1:]:
                    gid=m.geom(name).id;cs=[cc for cc in d.contact if gid in cc.geom]
                    deepest=max([-float(cc.dist) for cc in cs],default=0.)
                    values[name].append(deepest)
                    pair_normals=[(turn.T@cc.frame[:3]).tolist() for cc in cs]
                    records.append(dict(variant=variant,axis=axis.tolist(),angle_degrees=float(angle),tip=name,
                        maximum_penetration_m=deepest,contact_count=len(cs),normal_in_unrotated_frame=pair_normals))
        summary=dict(variant=variant,by_tip={name:dict(minimum_depth_m=min(v),maximum_depth_m=max(v),
            depth_range_m=max(v)-min(v)) for name,v in values.items()})
        summaries.append(summary);print(json.dumps(summary),flush=True)
    report=dict(scope=__doc__,source_contract_sha256=sha(a.run/'contract.json'),source_trace_sha256=r['trace_sha256'],
        source_state_time_s=state_time,source_state_kind=a.state,
        native_checkpoint_restored=False,source_failure_contact=r.get('violation'),
        source_world_sha256=c['world_sha256'],maximum_vertex_copy_error_m=geometry_error,
        model_sha256=sha(a.output/'pair.xml'),source_sha256=sha(a.output/Path(__file__).name),cases=summaries,
        records=records,original_acceptance_changed=False,source_model_changed=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')


if __name__=='__main__':main()
