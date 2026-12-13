"""Pure-Python glTF2 (.glb) CAD Instrument Extractor for MuJoCo & OpenUSD.

Extracts real Blender-authored laboratory instruments from `assets/*_scene_assets_*/*.glb`
into clean multi-material `.obj` sub-meshes + `lab_cad_manifest.json`, converting glTF Y-up
coordinates to MuJoCo/OpenUSD Z-up, filtering out static text/signboard plaques, and fitting
each CAD instrument cleanly to its physical `DeviceSpec.size_m` envelope.
"""
from __future__ import annotations

import json
import os
import struct
from pathlib import Path
from typing import Any

import numpy as np

from sciencegym.devices.catalog import DEVICE_CATALOG

REPO_ROOT = Path(__file__).resolve().parents[2]

# Skip non-physical static text/signboard/banner nodes authored for static audit diagrams
SKIP_SUBSTRINGS = (
    'text', 'title', 'banner', 'disabled', 'hold', 'line.', 'label.', 'label_',
    'sign', 'identity', 'limit.', 'record', 'receipt', 'quarantine',
    'bench.base', 'bench.top', 'bench.title', 'bench.foot', 'bench.boundary',
    'no_beam', 'not_safe', 'no_recipe', 'no_data', 'readout_hold', 'readout_note',
    'chamber_status', 'caution', 'warning', 'subtitle', 'heading', 'footer',
    'control.none', 'control.settings', 'display_label', 'profile_mapping',
)
SKIP_EXACT = {
    'cut.closed', 'cut.settings', 'open_loop.cal', 'open_loop.readouts',
}

COMPONENT_DTYPES: dict[int, tuple[str, int]] = {
    5120: ('<i1', 1),
    5121: ('<u1', 1),
    5122: ('<i2', 2),
    5123: ('<u2', 2),
    5125: ('<u4', 4),
    5126: ('<f4', 4),
}
TYPE_COUNTS: dict[str, int] = {
    'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT2': 4, 'MAT3': 9, 'MAT4': 16,
}


def find_lab_meshes_root() -> Path | None:
    """Locate the extracted real CAD lab instrument mesh directory if installed."""
    candidates: list[Path] = []
    env_p = os.environ.get('SCIENCEGYM_LAB_ASSETS')
    if env_p:
        candidates.append(Path(env_p))
    candidates.extend([
        Path('/home/amax/data/media/xyl_ps/scigym/lab_meshes_extracted'),
        Path(r'F:\ScienceGym_hub\lab_meshes_extracted'),
        REPO_ROOT / 'assets' / 'lab_meshes_extracted',
    ])
    for c in candidates:
        if (c / 'lab_cad_manifest.json').exists():
            return c
    return None


def _read_glb(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    magic, _, _ = struct.unpack_from('<4sII', raw, 0)
    if magic != b'glTF':
        raise ValueError(f'Not a valid GLB file: {path}')
    off = 12
    gltf_json: dict[str, Any] = {}
    bin_chunk = b''
    while off < len(raw):
        clen, ctype = struct.unpack_from('<I4s', raw, off)
        off += 8
        chunk = raw[off:off + clen]
        off += clen
        if ctype == b'JSON':
            gltf_json = json.loads(chunk.decode('utf-8'))
        elif ctype == b'BIN\x00':
            bin_chunk = chunk
    return gltf_json, bin_chunk


def _read_accessor(gltf: dict[str, Any], bin_chunk: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf['accessors'][acc_idx]
    bv = gltf['bufferViews'][acc['bufferView']]
    comp_dt, comp_sz = COMPONENT_DTYPES[acc['componentType']]
    n_comp = TYPE_COUNTS[acc['type']]
    count = acc['count']
    byte_off = bv.get('byteOffset', 0) + acc.get('byteOffset', 0)
    stride = bv.get('byteStride', comp_sz * n_comp)
    dt = np.dtype(comp_dt)
    if stride == comp_sz * n_comp:
        arr = np.frombuffer(bin_chunk, dtype=dt, count=count * n_comp, offset=byte_off)
        return arr.reshape(count, n_comp) if n_comp > 1 else arr.copy()
    out = np.empty((count, n_comp), dtype=dt)
    for i in range(count):
        out[i] = np.frombuffer(bin_chunk, dtype=dt, count=n_comp, offset=byte_off + i * stride)
    return out.reshape(count) if n_comp == 1 else out


def _quat_xyzw_to_mat4(q: list[float]) -> np.ndarray:
    x, y, z, w = q
    m = np.eye(4, dtype=np.float64)
    m[0, 0] = 1 - 2 * (y * y + z * z); m[0, 1] = 2 * (x * y - z * w); m[0, 2] = 2 * (x * z + y * w)
    m[1, 0] = 2 * (x * y + z * w); m[1, 1] = 1 - 2 * (x * x + z * z); m[1, 2] = 2 * (y * z - x * w)
    m[2, 0] = 2 * (x * z - y * w); m[2, 1] = 2 * (y * z + x * w); m[2, 2] = 1 - 2 * (x * x + y * y)
    return m


def _node_local_mat(node: dict[str, Any]) -> np.ndarray:
    if 'matrix' in node:
        return np.array(node['matrix'], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4, dtype=np.float64)
    if 'translation' in node:
        m[:3, 3] = node['translation']
    if 'rotation' in node:
        m = m @ _quat_xyzw_to_mat4(node['rotation'])
    if 'scale' in node:
        s = node['scale']
        m = m @ np.diag([s[0], s[1], s[2], 1.0])
    return m


def _extract_root_meshes(
    glb_path: Path,
    root_name: str,
    *,
    extra_skip: tuple[str, ...] = (),
    rot_z_deg: float = 0.0,
) -> dict[int, dict[str, Any]]:
    """Extract all physical triangle meshes under `root_name` grouped by glTF material index."""
    gltf, bin_chunk = _read_glb(glb_path)
    nodes = gltf.get('nodes', [])
    meshes = gltf.get('meshes', [])
    mats = gltf.get('materials', [])

    root_idx = next((i for i, n in enumerate(nodes) if n.get('name') == root_name), None)
    if root_idx is None:
        raise KeyError(f'Root node {root_name!r} not found in {glb_path.name}')

    # glTF is Y-up (+X right, +Y up, +Z out); convert to MuJoCo Z-up: (x, -z, y)
    yup_to_zup = np.array([
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 0.0, -1.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ], dtype=np.float64)
    if abs(rot_z_deg) > 1e-6:
        rad = np.deg2rad(rot_z_deg)
        c, s = float(np.cos(rad)), float(np.sin(rad))
        rz = np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]], dtype=np.float64)
        yup_to_zup = rz @ yup_to_zup

    by_mat: dict[int, dict[str, Any]] = {}
    skip_tokens = SKIP_SUBSTRINGS + extra_skip

    def _walk(idx: int, parent_m: np.ndarray) -> None:
        node = nodes[idx]
        nname = (node.get('name') or '').lower()
        if idx != root_idx and (nname in SKIP_EXACT or any(tok in nname for tok in skip_tokens)):
            return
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
                if 'indices' in prim:
                    inds = _read_accessor(gltf, bin_chunk, prim['indices']).astype(np.int64).reshape(-1, 3)
                else:
                    inds = np.arange(len(pos), dtype=np.int64).reshape(-1, 3)
                # Apply local-to-root world transform + Y-up -> Z-up
                full_m = yup_to_zup @ cur_m
                pos_h = np.hstack([pos, np.ones((len(pos), 1), dtype=np.float64)])
                pos_w = (full_m @ pos_h.T).T[:, :3]

                mat_idx = int(prim.get('material', -1))
                if mat_idx not in by_mat:
                    rgba = [0.85, 0.87, 0.89, 1.0]
                    metallic = 0.2
                    roughness = 0.4
                    if 0 <= mat_idx < len(mats):
                        pbr = mats[mat_idx].get('pbrMetallicRoughness', {})
                        if 'baseColorFactor' in pbr:
                            rgba = [float(x) for x in pbr['baseColorFactor']]
                        metallic = float(pbr.get('metallicFactor', 0.2))
                        roughness = float(pbr.get('roughnessFactor', 0.4))
                    # Convert linear glTF RGB gently to display sRGB so MuJoCo lighting matches Blender renders!
                    srgb = [min(1.0, max(0.04, c ** (1.0 / 2.2))) for c in rgba[:3]] + [rgba[3]]
                    by_mat[mat_idx] = {
                        'rgba': srgb,
                        'specular': round(min(0.85, 0.25 + 0.55 * metallic + 0.2 * (1.0 - roughness)), 3),
                        'shininess': round(min(0.90, max(0.15, 1.0 - roughness)), 3),
                        'verts': [],
                        'faces': [],
                        'v_count': 0,
                    }
                bucket = by_mat[mat_idx]
                base_v = bucket['v_count']
                bucket['verts'].append(pos_w)
                bucket['faces'].append(inds + base_v + 1)
                bucket['v_count'] += len(pos_w)

        for child_idx in node.get('children', []):
            _walk(child_idx, cur_m)

    # Start root at identity so instrument is extracted in its own clean local frame
    _walk(root_idx, np.eye(4, dtype=np.float64))
    return by_mat


def _write_obj(path: Path, verts: np.ndarray, faces: np.ndarray) -> None:
    lines = [f'# ScienceGym extracted CAD submesh ({len(verts)} verts, {len(faces)} tris)']
    lines.extend(f'v {v[0]:.5f} {v[1]:.5f} {v[2]:.5f}' for v in verts)
    lines.extend(f'f {int(f[0])} {int(f[1])} {int(f[2])}' for f in faces)
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')


def extract_flagship_lab_cad_library(output_dir: Path) -> dict[str, Any]:
    """Extract curated high-detail Blender GLB instruments into MuJoCo/USD-ready `.obj` packs."""
    output_dir.mkdir(parents=True, exist_ok=True)
    cooling_glb = REPO_ROOT / 'assets' / 'cooling_scene_assets_v2' / 'geometry' / 'cooling_pilot.glb'
    origami_glb = REPO_ROOT / 'assets' / 'lockable_origami_scene_assets_v1' / 'geometry' / 'lockable_origami_lab.glb'
    wetting_glb = REPO_ROOT / 'assets' / 'wetting_scene_assets_v1' / 'geometry' / 'wetting_lab.glb'
    afm_glb = REPO_ROOT / 'assets' / 'afm_scene_assets_v1' / 'geometry' / 'afm_operations_lab.glb'
    laser_glb = REPO_ROOT / 'assets' / 'laser_scene_assets_v1' / 'geometry' / 'laser_control_lab.glb'
    varactor_glb = REPO_ROOT / 'assets' / 'varactor_scene_assets_v1' / 'geometry' / 'varactor_lab.glb'
    sucrose_glb = REPO_ROOT / 'assets' / 'sucrose_scene_assets_v1' / 'geometry' / 'sucrose_operations_lab.glb'
    thermal_glb = REPO_ROOT / 'assets' / 'thermalmeta_scene_assets_v1' / 'geometry' / 'thermalmeta_lab.glb'
    transistor_glb = REPO_ROOT / 'assets' / 'transistor_scene_assets_v1' / 'geometry' / 'transistor_operations_lab.glb'

    # Mapping: device_type -> (source_glb, root_node, rot_z_deg, extra_skip_substrings)
    extractions: dict[str, tuple[Path, str, float, tuple[str, ...]]] = {
        'ftir_spectrometer': (cooling_glb, 'THERMO_NICOLET_6700', 0.0, ()),
        'uv_vis_spectrometer': (cooling_glb, 'AGILENT_CARY_5000', 0.0, ()),
        'electrical_prober': (cooling_glb, 'KEITHLEY_2425', 0.0, ()),
        'cleaning_bath': (cooling_glb, 'THERMO_A25_AC150_HYPOTHESIS', 0.0, ()),
        'outdoor_test_rig': (cooling_glb, 'COOLER_WHITE', 0.0, ()),
        'tensile_tester': (origami_glb, 'A_COMPRESSION_FIXTURE', 0.0, ('plaque', 'body', 'face', 'frame')),
        'fabrication_station': (origami_glb, 'A_CUT_SERVICE', 0.0, ('plaque',)),
        'glovebox': (wetting_glb, 'A05', 0.0, ('plaque', 'plate')),
        'pipetting_station': (wetting_glb, 'A06', 0.0, ('plaque', 'plate')),
        'fume_hood_reactor': (wetting_glb, 'A01', 0.0, ('plaque', 'plate')),
        'optical_microscope': (wetting_glb, 'A10', 0.0, ('plaque', 'plate')),
        # Expanded real Blender CAD instrument pack (+11 instruments -> 22 total!)
        'afm_microscope': (afm_glb, 'afm.characterization_instrument', 0.0, ('plate',)),
        'electron_microscope': (afm_glb, 'afm.parallel_instrument', 0.0, ('plate',)),
        'cryostat_stage': (varactor_glb, 'A_CRYOSTAT_SERVICE', 0.0, ('plate', 'status')),
        'vacuum_oven': (varactor_glb, 'A_CLEANROOM_SERVICE', 0.0, ('plate', 'status')),
        'optical_bench': (laser_glb, 'A_OPEN_LOOP_STATION', 0.0, ('plate', 'face', 'body')),
        'sputter_evaporator': (laser_glb, 'A_SAFETY_ENCLOSURE', 0.0, ('plate', 'energy')),
        'raman_spectrometer': (sucrose_glb, 'A_OPTICAL_ENCLOSURE', 0.0, ('plate', 'footprint')),
        'plate_reader': (sucrose_glb, 'A_REFERENCE_STATION', 0.0, ('plate', 'wipe')),
        'analytical_balance': (sucrose_glb, 'A_STANDARDS_BENCH', 0.0, ('plate', 'bench', 'tray', 'cup', 'vial', 'flask', 'bottle', 'beaker', 'cartridge', 'rack')),
        'potentiostat_cell': (transistor_glb, 'A_PROBE_READOUT', 0.0, ('plate', 'chamber_label')),
        'hotplate_stirrer': (thermal_glb, 'A06', 0.0, ('plate', 'boundary', 'leg', 'shelf', 'top')),
    }

    manifest: dict[str, Any] = {'schema': 'sciencegym.lab_cad_manifest.v1', 'devices': {}}
    for dev_type, (glb_p, root_name, rot_z, extra_skip) in extractions.items():
        if not glb_p.exists() or dev_type not in DEVICE_CATALOG:
            continue
        by_mat = _extract_root_meshes(glb_p, root_name, extra_skip=extra_skip, rot_z_deg=rot_z)
        if not by_mat:
            continue
        all_v = np.vstack([np.vstack(b['verts']) for b in by_mat.values() if b['verts']])
        vmin = all_v.min(axis=0)
        vmax = all_v.max(axis=0)
        ext = np.maximum(vmax - vmin, 1e-4)
        center_xy = (vmin[:2] + vmax[:2]) * 0.5
        base_z = vmin[2]

        # Scale uniformly to fit cleanly within DeviceSpec.size_m while preserving authentic CAD aspect ratio!
        target_sz = np.array(DEVICE_CATALOG[dev_type].size_m, dtype=np.float64)
        scale = float(min(target_sz[0] / ext[0], target_sz[1] / ext[1], (target_sz[2] * 1.15) / ext[2]))
        scaled_hz = target_sz[2] * 0.5

        submeshes: list[dict[str, Any]] = []
        dev_dir = output_dir / dev_type
        dev_dir.mkdir(parents=True, exist_ok=True)
        for m_ord, (mat_idx, b) in enumerate(sorted(by_mat.items())):
            if not b['verts']:
                continue
            v = np.vstack(b['verts'])
            f = np.vstack(b['faces'])
            # Center XY at 0, place bottom flush at -target_sz[2]/2 inside device body
            v_norm = np.empty_like(v)
            v_norm[:, 0] = (v[:, 0] - center_xy[0]) * scale
            v_norm[:, 1] = (v[:, 1] - center_xy[1]) * scale
            v_norm[:, 2] = (v[:, 2] - base_z) * scale - scaled_hz
            obj_name = f'{dev_type}_m{m_ord:02d}.obj'
            _write_obj(dev_dir / obj_name, v_norm, f)
            submeshes.append({
                'obj': f'{dev_type}/{obj_name}',
                'rgba': [round(x, 4) for x in b['rgba']],
                'specular': b['specular'],
                'shininess': b['shininess'],
                'tris': int(len(f)),
            })

        manifest['devices'][dev_type] = {
            'source_glb': str(glb_p.relative_to(REPO_ROOT)).replace('\\', '/'),
            'root_node': root_name,
            'target_size_m': list(DEVICE_CATALOG[dev_type].size_m),
            'submeshes': submeshes,
            'total_tris': sum(s['tris'] for s in submeshes),
        }

    (output_dir / 'lab_cad_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


if __name__ == '__main__':
    out = Path(r'F:\ScienceGym_hub\lab_meshes_extracted')
    m = extract_flagship_lab_cad_library(out)
    for k, v in m['devices'].items():
        print(f'  {k:24s} | {v["root_node"]:28s} | submeshes={len(v["submeshes"]):2d} | tris={v["total_tris"]:6d}')
