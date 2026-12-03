"""Represent proven rectangular static mesh hulls with native box colliders.

Original visual meshes, rigid transforms, contact parameters and dynamic-body
inertias are retained. This is an explicit candidate model revision: a native
box may generate a different contact manifold and needs fresh task validation.
Holes, bevels and nonrectangular hulls are not approximated by bounding boxes.
"""
import argparse
from copy import deepcopy
import hashlib
import itertools
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.spatial import ConvexHull, cKDTree
from scipy.spatial.transform import Rotation


TOLERANCE_M = 1e-8


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def numbers(values):
    return ' '.join(format(float(v), '.17g') for v in values)


def rectangular_hull(vertices):
    """Require eight hull corners and three orthogonal opposite plane pairs."""
    hull = ConvexHull(vertices)
    if len(hull.vertices) != 8:
        return None
    normals = []
    for normal in hull.equations[:, :3]:
        if not any(abs(normal @ other) > 1 - 1e-12 for other in normals):
            normals.append(normal)
    if len(normals) != 3:
        return None
    axes = np.array(normals).T
    if np.max(abs(axes.T @ axes - np.eye(3))) > 1e-6:
        return None
    u, _, vt = np.linalg.svd(axes)
    axes = u @ vt
    if np.linalg.det(axes) < 0:
        axes[:, -1] *= -1
    coordinates = vertices @ axes
    lower, upper = coordinates.min(axis=0), coordinates.max(axis=0)
    size = (upper - lower) / 2
    if np.min(size) < 1e-6:
        return None
    center = axes @ ((upper + lower) / 2)
    corners = np.asarray(list(itertools.product([-1., 1.], repeat=3))) * size
    corners = corners @ axes.T + center
    source_corners = vertices[hull.vertices]
    error = max(cKDTree(corners).query(source_corners)[0].max(),
                cKDTree(source_corners).query(corners)[0].max())
    if error > TOLERANCE_M:
        return None
    return center, axes, size, float(error)


def rewrite(path):
    """Rewrite an independently copied world, preserving source geom names."""
    path = Path(path)
    model = mujoco.MjModel.from_xml_path(str(path))
    xml = ET.parse(path)
    nodes = {g.get('name'): (body, g) for body in xml.iter('body') for g in body.findall('geom')}
    matches, rows = {}, []
    before_sha = sha(path)
    for gid in range(model.ngeom):
        if (model.geom_type[gid] != mujoco.mjtGeom.mjGEOM_MESH
                or not (model.geom_contype[gid] or model.geom_conaffinity[gid])
                or model.body_weldid[model.geom_bodyid[gid]] != 0):
            continue
        name = model.geom(gid).name
        if name not in nodes:
            continue
        mid = int(model.geom_dataid[gid])
        if mid not in matches:
            start, count = model.mesh_vertadr[mid], model.mesh_vertnum[mid]
            matches[mid] = rectangular_hull(model.mesh_vert[start:start + count].astype(float))
        match = matches[mid]
        if match is None:
            continue
        center, axes, size, error = match
        parent, geom = nodes[name]
        visual = deepcopy(geom)
        visual_name = name + '_source_visual'
        if visual_name in nodes:
            raise ValueError('Visual name collision: ' + visual_name)
        visual.set('name', visual_name)
        visual.set('contype', '0'); visual.set('conaffinity', '0')
        parent.append(visual)
        original_rotation = Rotation.from_quat(model.geom_quat[gid], scalar_first=True).as_matrix()
        position = model.geom_pos[gid] + original_rotation @ center
        orientation = Rotation.from_matrix(original_rotation @ axes).as_quat(scalar_first=True)
        for key in ['mesh', 'quat', 'axisangle', 'euler', 'xyaxes', 'zaxis', 'fromto']:
            geom.attrib.pop(key, None)
        geom.set('type', 'box'); geom.set('size', numbers(size))
        geom.set('pos', numbers(position)); geom.set('quat', numbers(orientation))
        geom.set('group', '3'); geom.set('rgba', '.2 .6 .2 0')
        rows.append(dict(geom=name, visual_geom=visual_name,
            body=model.body(int(model.geom_bodyid[gid])).name,
            source_mesh=model.mesh(mid).name, half_size_m=size.tolist(),
            maximum_corner_correspondence_error_m=error))
    if not rows:
        raise ValueError('No proven rectangular static collision hulls')
    ET.indent(xml); xml.write(path, encoding='unicode')
    return dict(scope=__doc__,source_world_sha256=before_sha,world_sha256=sha(path),
        corner_correspondence_tolerance_m=TOLERANCE_M,converted_geoms=len(rows),
        conversions=rows,geometry_approximation='Convex hull corner correspondence within 10 nm',
        contact_manifold_unchanged=False,qualified_robot_handling=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path); parser.add_argument('output', type=Path)
    args = parser.parse_args()
    source = args.source.resolve(); output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(__file__, output / Path(__file__).name)
    tree = ET.parse(source)
    compiler = tree.getroot().find('compiler')
    for node in tree.getroot().find('asset'):
        if node.get('file'):
            folder = compiler.get('meshdir' if node.tag == 'mesh' else 'texturedir', '')
            node.set('file', str((source.parent / folder / node.get('file')).resolve()))
    for key in ['meshdir', 'texturedir', 'assetdir']:
        compiler.attrib.pop(key, None)
    tree.write(output / 'world.xml', encoding='unicode')
    report = rewrite(output / 'world.xml')
    report.update(input_world_sha256=sha(source),script_sha256=sha(__file__))
    (output / 'revision.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k:v for k,v in report.items() if k != 'conversions'}), flush=True)


if __name__ == '__main__':
    main()
