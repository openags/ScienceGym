"""Move world-fixed lab geometry to the world body without simplifying shapes.

Keeps named bodies/sites and every moving mechanism. The candidate targets
static-child broadphase overhead, not equipment fidelity or contact scope.
Only a separate model is written; geometric/inertial checks do not qualify
dynamic equivalence, public-map compatibility, or an experiment.
"""
import argparse
import copy
import json
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from device_contact_scope import sha


def words(value):return ' '.join(format(float(x),'.17g') for x in np.asarray(value).ravel())


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('model',type=Path);p.add_argument('output',type=Path)
    a=p.parse_args();m=mujoco.MjModel.from_xml_path(str(a.model.resolve()));d=mujoco.MjData(m);mujoco.mj_forward(m,d)
    tree=ET.parse(a.model);root=tree.getroot();world=root.find('worldbody')
    if root.findall('contact/exclude'):raise ValueError('Body exclusions require a separate contact-scope migration')
    compiler=root.find('compiler')
    if compiler is None or compiler.get('inertiafromgeom')!='false':
        raise ValueError('Explicit original body inertias are required')
    original_geoms={g.get('name'):copy.deepcopy(g) for g in root.findall('.//geom') if g.get('name')}
    bodies={b.get('name'):b for b in root.findall('.//body')}
    moved=[];retained=[]
    def visit(body):
        name=body.get('name');bid=m.body(name).id
        fixed=m.body_weldid[bid]==0 and m.body_mocapid[bid]<0
        if fixed and body.get('childclass') is not None:
            raise ValueError('Inherited defaults must be expanded before moving static geometry')
        if fixed:
            position=d.xpos[bid].copy();rotation=d.xmat[bid].reshape(3,3)
            for geom in list(body.findall('geom')):
                if any(k in geom.attrib for k in ['euler','axisangle','xyaxes','zaxis']):
                    raise ValueError('Only explicit quaternion or fromto geometry is supported')
                if 'fromto' in geom.attrib:
                    # Recompiling transformed endpoints can pick a different
                    # rotation around a cylinder's axis, or lose a tiny tilt.
                    # Preserve the already compiled primitive frame and size.
                    gid=m.geom(geom.get('name')).id
                    kinds={int(mujoco.mjtGeom.mjGEOM_CAPSULE):'capsule',
                           int(mujoco.mjtGeom.mjGEOM_CYLINDER):'cylinder',
                           int(mujoco.mjtGeom.mjGEOM_SPHERE):'sphere'}
                    if int(m.geom_type[gid]) not in kinds:
                        raise ValueError('Unsupported fromto primitive: '+str((geom.get('name'),m.geom_type[gid])))
                    # MuJoCo compiles zero-length capsules to spheres.
                    geom.set('type',kinds[int(m.geom_type[gid])])
                    del geom.attrib['fromto']
                    geom.set('pos',words(d.geom_xpos[gid]))
                    geom.set('quat',words(Rotation.from_matrix(d.geom_xmat[gid].reshape(3,3)).as_quat(scalar_first=True)))
                    geom.set('size',words(m.geom_size[gid]))
                else:
                    local=np.fromstring(geom.get('pos','0 0 0'),sep=' ')
                    local_rotation=Rotation.from_quat(np.fromstring(geom.get('quat','1 0 0 0'),sep=' '),scalar_first=True).as_matrix()
                    geom.set('pos',words(rotation@local+position))
                    geom.set('quat',words(Rotation.from_matrix(rotation@local_rotation).as_quat(scalar_first=True)))
                moved.append(dict(geom=geom.get('name'),original_body=name))
                body.remove(geom);world.append(geom)
        else:retained.append(name)
        for child in list(body.findall('body')):visit(child)
    for body in list(world.findall('body')):visit(body)
    a.output.mkdir(parents=True,exist_ok=False);tree.write(a.output/'world.xml',encoding='unicode')
    (a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    cm=mujoco.MjModel.from_xml_path(str((a.output/'world.xml').resolve()));cd=mujoco.MjData(cm);mujoco.mj_forward(cm,cd)
    geom_order=np.array([cm.geom(m.geom(i).name).id for i in range(m.ngeom)])
    # Some nearly aligned compiled mesh frames change when their authoring
    # transform becomes world-local. Keep those individual geoms on their
    # original bodies rather than accepting any change to their world frame.
    errors=np.maximum(np.max(abs(d.geom_xpos-cd.geom_xpos[geom_order]),axis=1),
                      np.max(abs(d.geom_xmat-cd.geom_xmat[geom_order]),axis=1))
    changed={m.geom(int(i)).name for i in np.flatnonzero(errors>=1e-11)}
    fallback=[item for item in moved if item['geom'] in changed]
    if fallback:
        elements={g.get('name'):g for g in world.findall('geom')}
        for item in fallback:
            name=item['geom'];world.remove(elements[name])
            bodies[item['original_body']].append(copy.deepcopy(original_geoms[name]))
        moved=[item for item in moved if item['geom'] not in changed]
        tree.write(a.output/'world.xml',encoding='unicode')
        del cd,cm
        cm=mujoco.MjModel.from_xml_path(str((a.output/'world.xml').resolve()));cd=mujoco.MjData(cm);mujoco.mj_forward(cm,cd)
        geom_order=np.array([cm.geom(m.geom(i).name).id for i in range(m.ngeom)])
    fields=['geom_type','geom_size','geom_contype','geom_conaffinity','geom_condim','geom_friction',
        'geom_solref','geom_solimp','geom_margin','geom_gap','geom_group','geom_rgba','geom_matid','geom_dataid']
    checks={name:np.array_equal(getattr(m,name),getattr(cm,name)[geom_order]) for name in fields}
    preserved=['body_mass','body_inertia','body_ipos','body_iquat','body_parentid','body_weldid','body_mocapid',
        'jnt_type','jnt_bodyid','jnt_qposadr','jnt_dofadr','jnt_axis','jnt_pos','jnt_range','jnt_stiffness',
        'dof_damping','actuator_ctrlrange','actuator_forcerange','actuator_gear','actuator_trnid',
        'qpos0','mesh_vert','mesh_face','mesh_pos','mesh_quat','mesh_scale']
    checks.update({name:np.array_equal(getattr(m,name),getattr(cm,name)) for name in preserved})
    position_error=float(np.max(abs(d.geom_xpos-cd.geom_xpos[geom_order])))
    rotation_error=float(np.max(abs(d.geom_xmat-cd.geom_xmat[geom_order])))
    checks.update(geom_world_positions_preserved=position_error<1e-11,geom_world_rotations_preserved=rotation_error<1e-11,
        named_bodies_preserved=all(m.body(i).name==cm.body(i).name for i in range(m.nbody)),
        body_frames_preserved=np.max(abs(d.xpos-cd.xpos))<1e-11 and np.max(abs(d.xmat-cd.xmat))<1e-11,
        sites_preserved=np.array_equal(d.site_xpos,cd.site_xpos) and np.array_equal(d.site_xmat,cd.site_xmat),
        all_moved_geoms_now_world=all(cm.geom_bodyid[cm.geom(item['geom']).id]==0 for item in moved),
        all_moving_geom_bodies_preserved=all(m.geom_bodyid[i]==cm.geom_bodyid[geom_order[i]]
            for i in range(m.ngeom) if m.body_weldid[m.geom_bodyid[i]]!=0))
    old_pairs=[(m.geom(int(g1)).name,m.geom(int(g2)).name) for g1,g2 in zip(m.pair_geom1,m.pair_geom2)]
    new_pairs=[(cm.geom(int(g1)).name,cm.geom(int(g2)).name) for g1,g2 in zip(cm.pair_geom1,cm.pair_geom2)]
    # Compilation orders the two sides by geom id; ids change when moving
    # geoms. Compare the undirected named pair and every solver parameter.
    def pairs(model, names):
        fields=['pair_dim','pair_solref','pair_solreffriction','pair_solimp','pair_margin','pair_gap','pair_friction']
        return {tuple(sorted(pair)): {key:np.asarray(getattr(model,key)[i]).tolist() for key in fields}
                for i,pair in enumerate(names)}
    checks['explicit_contact_pairs_preserved']=pairs(m,old_pairs)==pairs(cm,new_pairs)
    checks={k:bool(v) for k,v in checks.items()}
    report=dict(scope=__doc__,passed_geometry_and_inertia=all(checks.values()),checks=checks,
        source_model_sha256=sha(a.model),selected_model_sha256=sha(a.output/'world.xml'),
        source_sha256=sha(a.output/Path(__file__).name),moved_geoms=moved,moved_count=len(moved),
        original_frame_fallbacks=fallback,
        retained_moving_bodies=retained,geom_world_position_error_m=position_error,geom_world_rotation_error=rotation_error,
        reference_issue='https://github.com/google-deepmind/mujoco/issues/3730',
        collision_shapes_removed=0,external_contact_limits_changed=False,production_model_changed=False,
        dynamic_equivalence_checked=False,public_map_compatibility_checked=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(passed=report['passed_geometry_and_inertia'],moved_geoms=len(moved),
        position_error_m=position_error,rotation_error=rotation_error,failed=[k for k,v in checks.items() if not v])),flush=True)
    if not report['passed_geometry_and_inertia']:raise SystemExit(1)


if __name__=='__main__':main()
