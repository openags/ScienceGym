"""Articulated Commercial Laboratory Instrument Contract & Multi-Part Extractor.

Enforces the ScienceGym Asset Architect Agent standard:
  1. Every instrument asset must be grounded in a real commercial model & manual (`equipment_research.json`).
  2. Movable mechanical structures (sliding radiation doors, hinged bore caps, sliding compartment covers,
     removable reference caps, pressable console buttons) must be authored as separate sub-meshes with
     explicit joint axes, travel ranges, handle grasp coordinates, and hollow-chamber collision volumes
     (`articulation.json`, schema `sciencegym.articulated_instrument.v1`).
  3. Upgrades existing manual-grounded Blender `.glb` assets (e.g., Thermo Nicolet 6700 FTIR + IntegratIR)
     by preserving their separated movable parts instead of flattening them into static blocks.
"""
from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

import numpy as np

from sciencegym.assets.glb_extractor import (
    REPO_ROOT,
    _node_local_mat,
    _read_accessor,
    _read_glb,
    _write_obj,
    find_lab_meshes_root,
)

ARTICULATION_SCHEMA = 'sciencegym.articulated_instrument.v1'


def _operation_manifest(art: dict[str, Any], folder: Path) -> None:
    """Expose the same authored dimensions and loading landmarks to the planner."""
    path = (folder / art['operation_model']['mjcf']).resolve()
    if not path.is_file() or not path.is_relative_to(folder.resolve()):
        raise ValueError(f'Invalid instrument MJCF: {path}')
    art['_operation_path'] = str(path)
    art.setdefault('normalized_size_m', art['real_dimensions_m'])
    # A fitted accessory may replace the static instrument's sample holder.
    if 'sample_port_local_m' in art['operation_model']:
        art['sample_port_local_m'] = art['operation_model']['sample_port_local_m']
    # Early turntable and plasma-cleaner builders use grouped OBJ exports.
    groups = art.get('submeshes_by_group', {})
    if groups:
        art.setdefault('static_submeshes', groups['housing'])
        hinge = art.get('hinge')
        if hinge and 'door_mechanism' not in art:
            front = abs(hinge['axis'][2]) > .5
            art['door_mechanism'] = dict(kind='hinge', origin_local_m=hinge['origin_m'],
                joint_axis=hinge['axis'], joint_range=[0., hinge['open_rad']],
                entry_side='front' if front else 'top', submeshes=groups.get('door') or groups.get('lid'))
        if 'sample_port_local_m' not in art:
            trays = art.get('collision_boxes_by_group_local', {}).get('sample', [])
            if trays:
                x, y, z = trays[0]['pos']
                art['sample_port_local_m'] = [x, y, z + trays[0]['half_size'][2]]
            else:
                art['sample_port_local_m'] = art.get('chuck_center_m')


def operation_mjcf(art: dict[str, Any], device_id: str, position_m) -> tuple[ET.Element, dict]:
    """Namespace a passive SI instrument for insertion at the scene world level."""
    path = Path(art['_operation_path'])
    model = ET.parse(path).getroot()
    unexpected = {s.tag for s in model} - {'compiler', 'option', 'asset', 'worldbody', 'sensor', 'contact', 'equality'}
    unexpected.update(f'equality/{s.tag}' for s in model.findall('equality/*') if s.tag != 'joint')
    if unexpected:
        raise ValueError(f'{path}: unsupported instrument sections {sorted(unexpected)}')
    prefix = f'{device_id}__'
    op = art['operation_model']
    controls = {c['press_joint'] + '_cap': f'{device_id}_control_{label}'
                for label, c in op.get('controls', {}).items() if isinstance(c, dict) and 'press_joint' in c}
    info = dict(prefix=prefix, joints={}, sensors={}, sites={}, contact_geoms=[],
                timestep_s=float(model.find('option').get('timestep')), operation_model=op)
    for node in model.iter():
        if 'file' in node.attrib:
            file = (path.parent / node.get('file')).resolve()
            if not file.is_relative_to(path.parent) or not file.is_file():
                raise ValueError(f'Invalid instrument mesh: {file}')
            node.set('file', file.as_posix())
        name = node.get('name')
        if name:
            new = controls.get(name, prefix + name) if node.tag == 'geom' else prefix + name
            node.set('name', new)
            if node.tag in ('joint', 'freejoint') and 'joint1' not in node.attrib:
                info['joints'][name] = new
            elif node.tag == 'site':
                info['sites'][name] = new
        for key in ('mesh', 'material', 'texture', 'joint', 'joint1', 'joint2',
                    'body1', 'body2', 'site', 'objname', 'geom1', 'geom2'):
            if key in node.attrib:
                ref = node.get(key)
                node.set(key, controls.get(ref, prefix + ref) if key.startswith('geom') else prefix + ref)
        if node.tag == 'flexcomp':
            contact = node.find('contact')
            if contact is None:
                contact = ET.SubElement(node, 'contact')
            if int(contact.get('contype', '1')) or int(contact.get('conaffinity', '1')):
                contact.attrib.update(contype='4', conaffinity='7')
        if node.tag == 'geom' and (int(node.get('contype', '1')) or int(node.get('conaffinity', '1'))):
            # Scene bit 4 is an obstacle. Include 4 in the receiving mask to
            # keep tray-to-wall and free wafer-to-chuck contacts inside the asset.
            node.set('contype', '4')
            node.set('conaffinity', '7')
            if not name:
                node.set('name', prefix + 'contact_' + str(len(info['contact_geoms'])))
            info['contact_geoms'].append(node.get('name'))
    for sensor in model.findall('sensor/*'):
        if sensor.get('name'):
            info['sensors'][sensor.get('name').removeprefix(prefix)] = sensor.get('name')
    info['lid_joint'] = next((info['joints'][key] for key in
        (op.get('lid_joint'), 'door_angle', 'top_slide') if key in info['joints']), None)
    # A frame is folded into each top-level pose by MuJoCo. A parent body
    # would invalidate free joints on trays, removable covers and samples.
    world = model.find('worldbody')
    frame = ET.Element('frame', pos=' '.join(f'{v:.12g}' for v in position_m))
    frame.extend(world)
    world[:] = [frame]
    return model, info


def validate_articulation_manifest(art: dict[str, Any], meshes_root: Path) -> list[str]:
    """Validate an instrument `articulation.json` against the hard mechanical asset contract."""
    errors: list[str] = []
    if art.get('operation_model'):
        art = dict(art)
        try:
            _operation_manifest(art, meshes_root / art['device_type'])
        except (ValueError, KeyError, TypeError) as exc:
            return [str(exc)]
    elif art.get('schema') != ARTICULATION_SCHEMA:
        errors.append(f"Invalid schema: {art.get('schema')!r} (expected {ARTICULATION_SCHEMA!r})")
    for req in ('device_type', 'commercial_model', 'real_dimensions_m', 'normalized_size_m', 'static_submeshes', 'sample_port_local_m'):
        if req not in art:
            errors.append(f'Missing required key: {req}')
    if not art.get('static_submeshes'):
        errors.append('static_submeshes must be non-empty')
    for sub in art.get('static_submeshes', []):
        p = meshes_root / sub['obj']
        if not p.exists():
            errors.append(f'Missing static submesh file: {p}')
    dm = art.get('door_mechanism')
    if dm is not None:
        if dm.get('kind') not in {'slide', 'hinge'}:
            errors.append(f"Unsupported door_mechanism.kind: {dm.get('kind')!r}")
        for req in ('joint_axis', 'joint_range', 'origin_local_m', 'submeshes'):
            if req not in dm:
                errors.append(f'door_mechanism missing {req}')
        if dm.get('handle_closed_local_m') is not None:
            try:
                handle = np.asarray(dm['handle_closed_local_m'], dtype=float)
                valid_handle = handle.shape == (3,) and np.isfinite(handle).all()
            except (TypeError, ValueError):
                valid_handle = False
            if not valid_handle:
                errors.append('Invalid door handle coordinates')
        if not dm.get('submeshes'):
            errors.append('door_mechanism.submeshes must be non-empty (no invisible fake lids!)')
        for sub in dm.get('submeshes', []):
            p = meshes_root / sub['obj']
            if not p.exists():
                errors.append(f'Missing door submesh file: {p}')
    return errors


def load_articulated_instrument(device_type: str, meshes_root: Path | None = None) -> dict[str, Any] | None:
    """Load validated `articulation.json` for `device_type` if installed."""
    root = meshes_root or find_lab_meshes_root()
    # Only use isolated builds on explicit opt-in. A build directory may
    # contain independently exported instruments without a global manifest.
    if meshes_root is None:
        builds = os.environ.get('SCIENCEGYM_ASSET_BUILD_ROOT')
        if builds:
            candidates = [
                p for p in Path(builds).glob(f'*/lab_meshes_extracted/{device_type}/articulation.json')
                if json.loads(p.read_text(encoding='utf-8')).get('operation_model')
            ]
            if len(candidates) > 1:
                raise ValueError(f'Ambiguous instrument builds for {device_type}')
            if candidates:
                root = candidates[0].parent.parent
        direct = os.environ.get('SCIENCEGYM_LAB_ASSETS')
        if direct and (Path(direct) / device_type / 'articulation.json').exists():
            root = Path(direct)
    if root is None:
        return None
    art_path = root / device_type / 'articulation.json'
    if not art_path.exists():
        return None
    art = json.loads(art_path.read_text(encoding='utf-8'))
    if art.get('operation_model'):
        if art['device_type'] != device_type:
            raise ValueError(f'Instrument type mismatch in {art_path}')
        _operation_manifest(art, art_path.parent)
        return art
    if validate_articulation_manifest(art, root):
        return None
    return art


def _extract_split_glb_nodes(
    glb_path: Path,
    root_name: str,
    movable_tokens: tuple[str, ...],
    skip_tokens: tuple[str, ...] = ('identity', 'plaque', 'label', 'text', 'sign'),
) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
    """Split a real multi-part `.glb` instrument into static chassis vs movable door/cover sub-meshes (Z-up)."""
    gltf, bin_chunk = _read_glb(glb_path)
    nodes = gltf.get('nodes', [])
    meshes = gltf.get('meshes', [])
    mats = gltf.get('materials', [])
    root_idx = next((i for i, n in enumerate(nodes) if n.get('name') == root_name), None)
    if root_idx is None:
        raise KeyError(f'Root node {root_name!r} not found in {glb_path}')

    yup_to_zup = np.array([
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, -1.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=np.float64)

    static_by_mat: dict[int, dict[str, Any]] = {}
    door_by_mat: dict[int, dict[str, Any]] = {}

    def _add_to_bucket(bucket_map: dict[int, dict[str, Any]], mat_idx: int, pos_w: np.ndarray, inds: np.ndarray) -> None:
        if mat_idx not in bucket_map:
            rgba = [0.85, 0.87, 0.89, 1.0]
            metallic, roughness = 0.2, 0.4
            if 0 <= mat_idx < len(mats):
                pbr = mats[mat_idx].get('pbrMetallicRoughness', {})
                if 'baseColorFactor' in pbr:
                    rgba = [float(x) for x in pbr['baseColorFactor']]
                metallic = float(pbr.get('metallicFactor', 0.2))
                roughness = float(pbr.get('roughnessFactor', 0.4))
            srgb = [min(1.0, max(0.04, c ** (1.0 / 2.2))) for c in rgba[:3]] + [rgba[3]]
            bucket_map[mat_idx] = {
                'rgba': srgb,
                'specular': round(min(0.85, 0.25 + 0.55 * metallic + 0.2 * (1.0 - roughness)), 3),
                'shininess': round(min(0.90, max(0.15, 1.0 - roughness)), 3),
                'verts': [],
                'faces': [],
                'v_count': 0,
            }
        b = bucket_map[mat_idx]
        base_v = b['v_count']
        b['verts'].append(pos_w)
        b['faces'].append(inds + base_v + 1)
        b['v_count'] += len(pos_w)

    def _walk(idx: int, parent_m: np.ndarray, in_movable: bool) -> None:
        node = nodes[idx]
        nname = (node.get('name') or '').lower()
        if idx != root_idx and any(tok in nname for tok in skip_tokens):
            return
        is_mov = in_movable or any(tok in nname for tok in movable_tokens)
        cur_m = parent_m @ _node_local_mat(node)
        if 'mesh' in node:
            mesh = meshes[node['mesh']]
            for prim in mesh.get('primitives', []):
                if prim.get('mode', 4) != 4:
                    continue
                attrs = prim.get('attributes', {})
                if 'POSITION' not in attrs:
                    continue
                pos = _read_accessor(gltf, bin_chunk, attrs['POSITION']).astype(np.float64)
                inds = _read_accessor(gltf, bin_chunk, prim['indices']).astype(np.int64).reshape(-1, 3) if 'indices' in prim else np.arange(len(pos), dtype=np.int64).reshape(-1, 3)
                full_m = yup_to_zup @ cur_m
                pos_h = np.hstack([pos, np.ones((len(pos), 1), dtype=np.float64)])
                pos_w = (full_m @ pos_h.T).T[:, :3]
                _add_to_bucket(door_by_mat if is_mov else static_by_mat, int(prim.get('material', -1)), pos_w, inds)
        for ch in node.get('children', []):
            _walk(ch, cur_m, is_mov)

    _walk(root_idx, np.eye(4, dtype=np.float64), False)
    return static_by_mat, door_by_mat


def upgrade_nicolet6700_ftir_articulated(output_root: Path) -> dict[str, Any]:
    """Extract manual-grounded Thermo Nicolet 6700 + Pike IntegratIR with REAL separated sliding sample bay lid."""
    glb_p = REPO_ROOT / 'assets' / 'cooling_scene_assets_v2' / 'geometry' / 'cooling_pilot.glb'
    static_m, door_m = _extract_split_glb_nodes(
        glb_p,
        'THERMO_NICOLET_6700',
        movable_tokens=('sample_bay_lid',),
    )
    if not door_m:
        raise RuntimeError('THERMO_NICOLET_6700__sample_bay_lid not found in cooling_pilot.glb')

    # Also measure exact 3D mesh centroids of the real 18mm sample port and 5 physical scan keys!
    _, port_m = _extract_split_glb_nodes(glb_p, 'THERMO_NICOLET_6700', movable_tokens=('integratir_18mm_sample_port',))
    key_pts_raw: list[np.ndarray] = []
    for ki in range(5):
        _, km = _extract_split_glb_nodes(glb_p, 'THERMO_NICOLET_6700', movable_tokens=(f'scan_key_{ki}',))
        if km:
            kv = np.vstack([np.vstack(b['verts']) for b in km.values() if b['verts']])
            key_pts_raw.append(kv.mean(axis=0))

    all_v = np.vstack([
        np.vstack(b['verts'])
        for mdict in (static_m, door_m)
        for b in mdict.values()
        if b['verts']
    ])
    vmin, vmax = all_v.min(axis=0), all_v.max(axis=0)
    ext = np.maximum(vmax - vmin, 1e-4)
    center_xy = (vmin[:2] + vmax[:2]) * 0.5
    base_z = vmin[2]

    target_sz = np.array([0.40, 0.32, 0.24], dtype=np.float64)
    scale = float(min(target_sz[0] / ext[0], target_sz[1] / ext[1], target_sz[2] / ext[2]))
    norm_ext = (ext * scale).tolist()
    scaled_hz = norm_ext[2] * 0.5

    def _norm_pt(p: np.ndarray) -> list[float]:
        return [
            round(float((p[0] - center_xy[0]) * scale), 4),
            round(float((p[1] - center_xy[1]) * scale), 4),
            round(float((p[2] - base_z) * scale - scaled_hz), 4),
        ]

    dev_dir = output_root / 'ftir_spectrometer'
    dev_dir.mkdir(parents=True, exist_ok=True)

    def _export_group(mdict: dict[int, dict[str, Any]], prefix: str) -> tuple[list[dict[str, Any]], np.ndarray | None]:
        subs = []
        pts = []
        for idx, (_, b) in enumerate(sorted(mdict.items())):
            if not b['verts']:
                continue
            v = np.vstack(b['verts'])
            f = np.vstack(b['faces'])
            vn = np.empty_like(v)
            vn[:, 0] = (v[:, 0] - center_xy[0]) * scale
            vn[:, 1] = (v[:, 1] - center_xy[1]) * scale
            vn[:, 2] = (v[:, 2] - base_z) * scale - scaled_hz
            pts.append(vn)
            fn = f'{prefix}_m{idx:02d}.obj'
            _write_obj(dev_dir / fn, vn, f)
            subs.append({
                'obj': f'ftir_spectrometer/{fn}',
                'rgba': [round(x, 4) for x in b['rgba']],
                'specular': b['specular'],
                'shininess': b['shininess'],
                'tris': int(len(f)),
            })
        return subs, (np.vstack(pts) if pts else None)

    static_subs, _ = _export_group(static_m, 'static')
    door_subs, door_pts = _export_group(door_m, 'door')
    door_center = door_pts.mean(axis=0)
    door_min = door_pts.min(axis=0)
    door_max = door_pts.max(axis=0)

    if port_m:
        pv = np.vstack([np.vstack(b['verts']) for b in port_m.values() if b['verts']])
        port_top = np.array([pv[:, 0].mean(), pv[:, 1].mean(), pv[:, 2].max()])
        sample_port_local = _norm_pt(port_top)
    else:
        sample_port_local = [0.0, round(float(-norm_ext[1] * 0.10), 4), round(float(scaled_hz * 0.35), 4)]

    btn_names = ['BACKGROUND', 'SAMPLE', 'ENTER', 'STOP', 'CAL']
    buttons_local: dict[str, list[float]] = {}
    for bname, kp in zip(btn_names, key_pts_raw):
        p_norm = _norm_pt(kp)
        p_norm[2] = round(p_norm[2] + 0.008, 4)
        buttons_local[bname] = p_norm

    art = {
        'schema': ARTICULATION_SCHEMA,
        'device_type': 'ftir_spectrometer',
        'commercial_model': 'Thermo Nicolet 6700 + Pike IntegratIR',
        'manual_source': 'assets/cooling_scene_assets_v2/equipment_research.json',
        'real_dimensions_m': [round(float(x), 4) for x in ext],
        'normalized_size_m': [round(float(x), 4) for x in norm_ext],
        'static_submeshes': static_subs,
        'door_mechanism': {
            'kind': 'slide',
            'joint_axis': [0.0, 1.0, 0.0],
            'joint_range': [0.0, round(float(max(0.055, norm_ext[1] * 0.27)), 4)],
            'origin_local_m': [0.0, 0.0, 0.0],
            'handle_closed_local_m': [
                round(float(door_center[0]), 4),
                round(float(door_min[1] + 0.012), 4),
                round(float(door_max[2] + 0.006), 4),
            ],
            'submeshes': door_subs,
        },
        'sample_port_local_m': sample_port_local,
        'buttons_local_m': buttons_local,
        'collision_boxes_local': [
            # Left optics housing, right optics housing, rear optical bench, lower floor -> center sample bay HOLLOW!
            {'pos': [round(-norm_ext[0] * 0.34, 4), 0.0, 0.0], 'half_size': [round(norm_ext[0] * 0.16, 4), round(norm_ext[1] * 0.48, 4), round(scaled_hz * 0.92, 4)]},
            {'pos': [round(norm_ext[0] * 0.34, 4), 0.0, 0.0], 'half_size': [round(norm_ext[0] * 0.16, 4), round(norm_ext[1] * 0.48, 4), round(scaled_hz * 0.92, 4)]},
            {'pos': [0.0, round(norm_ext[1] * 0.30, 4), 0.0], 'half_size': [round(norm_ext[0] * 0.22, 4), round(norm_ext[1] * 0.18, 4), round(scaled_hz * 0.92, 4)]},
            {'pos': [0.0, 0.0, round(-scaled_hz * 0.68, 4)], 'half_size': [round(norm_ext[0] * 0.48, 4), round(norm_ext[1] * 0.48, 4), round(scaled_hz * 0.30, 4)]},
        ],
    }
    (dev_dir / 'articulation.json').write_text(json.dumps(art, indent=2) + '\n', encoding='utf-8')
    return art
