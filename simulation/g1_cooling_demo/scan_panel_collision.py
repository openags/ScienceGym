"""Replace the FTIR scan panel's tiny convex cells with a bounded task proxy.

The existing textured panel remains untouched. Four recessed button wells keep
their floor and access clearance. A 16-sided circumscribed well approximates
each existing inferred 6.2 mm radius; the original 1 mm edge bevel is omitted
only from collision. This does not model instrument internals or qualify a run.
"""
import argparse
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import manifold3d
import mujoco
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh

from device_contact_scope import copy_world, sha

ROOT = Path(__file__).resolve().parents[2]


def numbers(v):
    return ' '.join(format(float(x), '.17g') for x in np.asarray(v).ravel())


def bind(path, import_path):
    path, import_path = Path(path), Path(import_path)
    source_bytes = path.read_bytes()
    before = mujoco.MjModel.from_xml_path(str(path))
    part = next(p for p in json.loads(import_path.read_text())['parts']
                if p['instance'] == 'nicolet' and p['source_part'] == 'scan_panel')
    old_cells = set(part['contact_geoms'])
    if len(old_cells) < 100:
        raise ValueError('Expected the reviewed detailed source scan panel')
    visual_id = before.geom(part['geom']).id
    mesh_id = int(before.geom_dataid[visual_id])
    start, count = before.mesh_vertadr[mesh_id], before.mesh_vertnum[mesh_id]
    vertices = before.mesh_vert[start:start+count].astype(float)
    vertices = vertices @ Rotation.from_quat(before.geom_quat[visual_id], scalar_first=True).as_matrix().T + before.geom_pos[visual_id]
    normal = -before.joint('nicolet_key_slide_0').axis.copy()
    x = np.array([1., 0., 0.])
    axes = np.column_stack((x, np.cross(normal, x), normal))
    if not np.allclose(axes.T @ axes, np.eye(3), atol=1e-10):
        raise ValueError('Unexpected panel frame')
    local = vertices @ axes
    lo, hi = local.min(axis=0), local.max(axis=0)
    if not np.allclose(hi-lo, [.198, .060, .002], atol=1e-6):
        raise ValueError('Source panel size changed')
    keys = np.array([before.body('nicolet_key_'+str(k)).pos @ axes for k in range(4)])
    # Same inferred cutter radius/depth as the existing mechanism builder.
    radius = .0062
    sides = 16
    polygon_radius = radius / np.cos(np.pi / sides)
    floor = float(np.mean(keys[:, 2]) - .0012 - .0015/2)
    if np.ptp(keys[:, 2]) > 1e-8 or not lo[2] < floor < hi[2]:
        raise ValueError('Button-well floor is inconsistent with the source panel')
    rectangle = np.array([[lo[0], lo[1]], [hi[0], lo[1]], [hi[0], hi[1]], [lo[0], hi[1]]])
    angle = -np.arange(sides) * 2*np.pi/sides
    rings = [np.column_stack((np.cos(angle), np.sin(angle))) * polygon_radius + key[:2] for key in keys]
    if not all(np.all(r > lo[:2]) and np.all(r < hi[:2]) for r in rings):
        raise ValueError('Well crosses panel perimeter')
    contours = [rectangle, *rings]
    triangles = np.asarray(manifold3d.triangulate(contours, epsilon=1e-10), dtype=int)
    points = np.concatenate(contours)
    triangle_points = points[triangles]
    u, v = triangle_points[:, 1]-triangle_points[:, 0], triangle_points[:, 2]-triangle_points[:, 0]
    signed_area = (u[:, 0]*v[:, 1]-u[:, 1]*v[:, 0]) / 2
    expected_area = np.prod(hi[:2]-lo[:2]) - 4*sides*polygon_radius**2*np.sin(2*np.pi/sides)/2
    if np.any(signed_area <= 0) or abs(signed_area.sum()-expected_area) > 1e-12:
        raise ValueError('Panel triangulation does not preserve the four wells')
    tree = ET.ElementTree(ET.fromstring(source_bytes))
    root = tree.getroot()
    body = root.find(".//body[@name='lab_nicolet']")
    assets = root.find('asset')
    template = next(g for g in body.findall('geom') if g.get('name') in old_cells)
    if (template.get('contype'), template.get('conaffinity')) != ('2', '1'):
        raise ValueError('Apply the explicit external-only contact scope first')
    old_meshes = set()
    removed = set()
    for geom in list(body.findall('geom')):
        if geom.get('name') in old_cells:
            old_meshes.add(geom.get('mesh'))
            removed.add(geom.get('name'))
            body.remove(geom)
    if removed != old_cells:
        raise ValueError('Not all source cells belong to the expected fixed panel body')
    for pair in root.findall('contact/pair'):
        if pair.get('geom1') in old_cells or pair.get('geom2') in old_cells:
            raise ValueError('An external explicit contact references a replaced cell')
    referenced = {g.get('mesh') for g in root.iter('geom')}
    for mesh in list(assets.findall('mesh')):
        if mesh.get('name') in old_meshes and mesh.get('name') not in referenced:
            assets.remove(mesh)
    common = {k: v for k, v in template.attrib.items() if k not in ['name', 'type', 'mesh', 'pos', 'quat']}
    new_names = []
    def add_mesh(vertices, name):
        solid = trimesh.convex.convex_hull(vertices)
        mesh_name = name + '_mesh'
        ET.SubElement(assets, 'mesh', name=mesh_name, vertex=numbers(solid.vertices),
                      face=' '.join(map(str, solid.faces.ravel())), inertia='shell')
        ET.SubElement(body, 'geom', name=name, type='mesh', mesh=mesh_name, **common)
        new_names.append(name)
    base = trimesh.creation.box(extents=[hi[0]-lo[0], hi[1]-lo[1], floor-lo[2]])
    base.apply_translation([(hi[0]+lo[0])/2, (hi[1]+lo[1])/2, (floor+lo[2])/2])
    add_mesh(base.vertices @ axes.T, 'nicolet_panel_proxy_floor')
    for i, tri in enumerate(triangle_points):
        v = np.vstack((np.column_stack((tri, np.full(3, floor))),
                       np.column_stack((tri, np.full(3, hi[2])))))
        add_mesh(v @ axes.T, 'nicolet_panel_proxy_wall_' + str(i))
    try:
        ET.indent(tree); tree.write(path, encoding='unicode')
        after = mujoco.MjModel.from_xml_path(str(path))
        kept_geometry = True
        for gid in range(before.ngeom):
            name = before.geom(gid).name
            if name in old_cells:
                continue
            nid = after.geom(name).id
            for field in ['geom_type', 'geom_bodyid', 'geom_pos', 'geom_quat', 'geom_size',
                          'geom_group', 'geom_matid', 'geom_rgba', 'geom_contype', 'geom_conaffinity']:
                kept_geometry &= np.array_equal(getattr(before, field)[gid], getattr(after, field)[nid])
            if before.geom_type[gid] == mujoco.mjtGeom.mjGEOM_MESH:
                old_mid, new_mid = int(before.geom_dataid[gid]), int(after.geom_dataid[nid])
                for prefix, field in [('vert', 'mesh_vert'), ('face', 'mesh_face')]:
                    a0, an = getattr(before, 'mesh_'+prefix+'adr')[old_mid], getattr(before, 'mesh_'+prefix+'num')[old_mid]
                    b0, bn = getattr(after, 'mesh_'+prefix+'adr')[new_mid], getattr(after, 'mesh_'+prefix+'num')[new_mid]
                    kept_geometry &= an == bn and np.array_equal(getattr(before, field)[a0:a0+an], getattr(after, field)[b0:b0+bn])
        preserved = {key: bool(np.array_equal(getattr(before, key), getattr(after, key)))
            for key in ['body_mass', 'body_inertia', 'body_ipos', 'body_iquat', 'jnt_range',
                        'jnt_stiffness', 'dof_damping', 'dof_frictionloss', 'actuator_ctrlrange',
                        'actuator_gear', 'tex_data', 'mat_rgba']}
        if not kept_geometry or not all(preserved.values()):
            raise ValueError('Non-panel geometry, visuals or dynamics changed')
    except Exception:
        path.write_bytes(source_bytes)
        raise
    return dict(schema_version='sciencegym.scan_panel_task_collision.v1', scope=__doc__,
        source_world_sha256=__import__('hashlib').sha256(source_bytes).hexdigest(), world_sha256=sha(path),
        original_cells=len(old_cells), proxy_cells=len(new_names), proxy_geom_names=new_names,
        source_visual_geom=part['geom'], non_panel_geometry_and_all_visuals_preserved=bool(kept_geometry),
        compiled_preservation=preserved, instrument_frame_axes=axes.tolist(),
        panel_bounds_in_frame_m=[lo.tolist(), hi.tolist()], well_centers_in_frame_m=keys[:, :2].tolist(),
        well_floor_in_frame_m=floor, well_radius_m=radius, well_polygon_sides=sides,
        maximum_well_radial_clearance_increase_m=float(polygon_radius-radius),
        omitted_outer_edge_bevel_m=.001, source_dimensions_inferred=True,
        dimension_source='assets/nicolet_6700_mechanism_v1/build.py',
        dimension_source_sha256=sha(ROOT/'assets/nicolet_6700_mechanism_v1/build.py'),
        qualification_transfer_allowed=False, fresh_controller_run_required=True,
        entire_instrument_collision_simplification_complete=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path); p.add_argument('import_path', type=Path); p.add_argument('output', type=Path)
    a = p.parse_args()
    source, imported, out = [x.resolve() for x in [a.source, a.import_path, a.output]]
    out.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, out/Path(__file__).name)
    shutil.copyfile(Path(__file__).with_name('device_contact_scope.py'), out/'device_contact_scope.py')
    copy_world(source, out/'world.xml')
    report = bind(out/'world.xml', imported)
    report.update(input_world_sha256=sha(source), import_sha256=sha(imported), builder_sha256=sha(__file__))
    (out/'revision.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps({k: v for k, v in report.items() if k not in ['proxy_geom_names', 'compiled_preservation']}, indent=2))


if __name__ == '__main__':
    main()
