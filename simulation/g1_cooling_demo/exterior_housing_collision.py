"""Replace vent-level cells while retaining the concave scan-control profile.

Only the Nicolet right-source and rear-optics housings change. Their source
visual meshes are preserved. The right housing uses clipped profile hulls;
one whole hull incorrectly fills its concave control shoulder. Vent recesses become collision-solid;
sample-bay access, moving lid/window, keys, reference and sample contacts do not
change. This approximation does not qualify inserting objects into these vents.
"""
from pathlib import Path
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from device_contact_scope import sha

PARTS = {'lab_part_2343': 'right_source_housing', 'lab_part_2338': 'rear_optics_housing'}


def profile_cells(model, gid):
    """Clip the original surface at its sculpted profile breaks before hulls.

    Coordinates and bevel vertices come from the existing source mesh. Thin
    slabs around the reentrant shoulder limit conservative chord filling.
    Side service recesses and vents are outside this demo's manipulation scope.
    """
    mid=int(model.geom_dataid[gid]);start=int(model.mesh_vertadr[mid]);count=int(model.mesh_vertnum[mid])
    vertices=model.mesh_vert[start:start+count].astype(float)
    vertices=vertices@Rotation.from_quat(model.geom_quat[gid],scalar_first=True).as_matrix().T+model.geom_pos[gid]
    start=int(model.mesh_faceadr[mid]);count=int(model.mesh_facenum[mid]);faces=model.mesh_face[start:start+count]
    edges=np.unique(np.sort(np.concatenate([faces[:,[0,1]],faces[:,[1,2]],faces[:,[2,0]]]),axis=1),axis=0)
    lo,hi=vertices[:,1].min(),vertices[:,1].max();offset=(lo+hi)/2.
    if abs(hi-lo-.655)>1e-6:raise ValueError('Source housing profile changed')
    breaks=np.unique(np.r_[lo,hi,np.array([-.302,-.255,-.060,.020])+offset,
        -.060+offset+np.linspace(-.006,.006,13)])
    result=[]
    for lower,upper in zip(breaks[:-1],breaks[1:]):
        if upper-lower<1e-8:continue
        points=[vertices[(vertices[:,1]>=lower-1e-12)&(vertices[:,1]<=upper+1e-12)]]
        begin,end=vertices[edges[:,0]],vertices[edges[:,1]];delta=end-begin
        for plane in [lower,upper]:
            crossing=(begin[:,1]-plane)*(end[:,1]-plane)<0
            u=(plane-begin[crossing,1])/delta[crossing,1]
            points.append(begin[crossing]+u[:,None]*delta[crossing])
        cloud=np.unique(np.concatenate(points),axis=0);hull=ConvexHull(cloud)
        selected=cloud[hull.vertices];compact=ConvexHull(selected)
        result.append((selected,compact.simplices))
    return result,breaks.tolist()


def bind(path):
    path = Path(path)
    original = mujoco.MjModel.from_xml_path(str(path))
    old_digest = sha(path)
    xml = ET.parse(path)
    protected = {n.get(k) for n in xml.findall('contact/pair') for k in ['geom1', 'geom2']}
    groups = []
    added_names=[]
    changed_bodies = set()
    for name, label in PARTS.items():
        visual = xml.find(".//geom[@name='"+name+"']")
        if visual is None:
            raise ValueError('Missing source visual: '+name)
        source_id = original.geom(name).id
        cells = [n for n in xml.iter('geom') if n.get('name', '').startswith(name+'_cell_')]
        assert len(cells) > 100
        assert all(n.get('name') not in protected for n in cells)
        cell_ids = [original.geom(n.get('name')).id for n in cells]
        assert all(original.geom_bodyid[g] == original.geom_bodyid[source_id] for g in cell_ids)
        assert original.geom_contype[source_id] == original.geom_conaffinity[source_id] == 0
        first = cells[0]
        for attr in ['contype', 'conaffinity', 'friction', 'solref', 'solimp', 'condim', 'margin', 'gap', 'priority']:
            if first.get(attr) is not None:
                visual.set(attr, first.get(attr))
        if name=='lab_part_2343':
            visual.set('contype','0');visual.set('conaffinity','0')
            profiles,breaks=profile_cells(original,source_id)
            parent=next(b for b in xml.iter('body') if visual in list(b))
            for i,(vertices,faces) in enumerate(profiles):
                mesh_name=name+'_external_profile_mesh_'+str(i);geom_name=name+'_external_profile_'+str(i)
                ET.SubElement(xml.getroot().find('asset'),'mesh',name=mesh_name,
                    vertex=' '.join(format(float(x),'.17g') for x in vertices.ravel()),
                    face=' '.join(str(int(x)) for x in faces.ravel()))
                attrs=dict(first.attrib);attrs.update(name=geom_name,mesh=mesh_name,contype='2',conaffinity='1')
                ET.SubElement(parent,'geom',**attrs);added_names.append(geom_name)
        else:
            profiles=None;breaks=None;visual.set('contype','2');visual.set('conaffinity','1')
        for body in xml.iter('body'):
            for node in cells:
                if node in list(body):
                    body.remove(node)
                    changed_bodies.add(body.get('name'))
        groups.append(dict(source_geom=name, source_part=label,
            removed_collision_cells=[n.get('name') for n in cells],
            proxy='Piecewise native hulls of the clipped original source profile' if profiles else 'Native convex hull of the unchanged source exterior mesh',
            profile_hulls=len(profiles) if profiles else 1,source_profile_partitions_y_m=breaks,
            limitation='Vent/service recesses and sub-millimetre concave bevel chords are conservatively collision-solid; control shoulder remains concave'))
    # Preserve even inferred fixed-body inertia; geometry detail must not
    # silently alter mass when the source compiler infers it from geoms.
    for name in changed_bodies:
        body = xml.find(".//body[@name='"+name+"']")
        bid = original.body(name).id
        if body.find('inertial') is None and original.body_mass[bid] > 0:
            ET.SubElement(body, 'inertial', mass=str(original.body_mass[bid]),
                pos=' '.join(map(str, original.body_ipos[bid])),
                quat=' '.join(map(str, original.body_iquat[bid])),
                diaginertia=' '.join(map(str, original.body_inertia[bid])))
    xml.write(path, encoding='unicode')
    current = mujoco.MjModel.from_xml_path(str(path))
    fields = ['body_mass', 'body_inertia', 'body_ipos', 'body_iquat', 'body_parentid',
        'jnt_type', 'jnt_bodyid', 'jnt_qposadr', 'jnt_dofadr', 'jnt_range', 'jnt_stiffness',
        'dof_damping', 'dof_frictionloss', 'actuator_ctrlrange', 'actuator_forcerange',
        'actuator_gear', 'actuator_trnid']
    checks = {f: bool(np.allclose(getattr(original, f), getattr(current, f), rtol=0, atol=1e-14)) for f in fields}
    visible = [g for g in range(original.ngeom) if original.geom_group[g] in [0, 1, 2] and original.geom_rgba[g, 3] > 0]
    for field in ['geom_type', 'geom_dataid', 'geom_size', 'geom_pos', 'geom_quat', 'geom_rgba', 'geom_matid', 'geom_group']:
        checks['visible_'+field] = all(np.array_equal(getattr(original, field)[g],
            getattr(current, field)[current.geom(original.geom(g).name).id]) for g in visible)
    unchanged = [g for g in range(current.ngeom) if current.geom(g).name not in PARTS and current.geom(g).name not in added_names]
    for field in ['geom_type', 'geom_dataid', 'geom_size', 'geom_pos', 'geom_quat', 'geom_contype',
                  'geom_conaffinity', 'geom_friction', 'geom_solref', 'geom_solimp', 'geom_margin']:
        checks['other_'+field] = all(np.array_equal(getattr(current, field)[g],
            getattr(original, field)[original.geom(current.geom(g).name).id]) for g in unchanged)
    assert all(checks.values()), [k for k, v in checks.items() if not v]
    return dict(scope=__doc__, source_world_sha256=old_digest, world_sha256=sha(path), groups=groups,
        before_geoms=original.ngeom, after_geoms=current.ngeom, visible_geoms_checked=len(visible),
        compiled_preservation=checks, qualification_transfer_allowed=False,
        full_scene_adopted=False, required_checks=['Bay/keys/cover access', 'Fresh native contact replay'])
