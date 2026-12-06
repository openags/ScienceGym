"""Unified 3D Asset Registry & Dual-Engine (.obj + .usda) Mesh Exporter for ScienceGym.

Unifies:
  1. All curated Blender/GLB laboratory scene asset packages under `assets/*_scene_assets_*`
  2. All 33 modular laboratory instrument digital twins (`DEVICE_CATALOG`)
  3. All 14 standardized labware, vessel, specimen, and tool assets (`LABWARE_CATALOG`)
  4. All 5 heterogeneous robot embodiments (`EMBODIMENT_CATALOG`)
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from sciencegym.assets.labware_catalog import LABWARE_CATALOG
from sciencegym.devices.catalog import DEVICE_CATALOG
from sciencegym.embodiments.catalog import EMBODIMENT_CATALOG

REPO_ROOT = Path(__file__).resolve().parents[2]
ASSETS_ROOT = REPO_ROOT / 'assets'


def scan_curated_asset_packages(assets_root: Path = ASSETS_ROOT) -> list[dict[str, Any]]:
    """Index all curated Blender/GLB/STL scene asset packages stored in `assets/`."""
    packages: list[dict[str, Any]] = []
    if not assets_root.exists():
        return packages
    for d in sorted(assets_root.iterdir()):
        if not d.is_dir() or d.name.startswith('generated_'):
            continue
        glbs = sorted(str(p.relative_to(REPO_ROOT)).replace('\\', '/') for p in d.rglob('*.glb'))
        stls = sorted(str(p.relative_to(REPO_ROOT)).replace('\\', '/') for p in d.rglob('*.stl'))
        objs = sorted(str(p.relative_to(REPO_ROOT)).replace('\\', '/') for p in d.rglob('*.obj'))
        ev_pngs = sorted(str(p.relative_to(REPO_ROOT)).replace('\\', '/') for p in d.rglob('*.png'))
        inv_path = d / 'asset_inventory.json'
        aff_path = d / 'affordances.json'
        mat_path = d / 'materials' / 'materials.json'
        part_count = 0
        asset_count = 0
        if inv_path.exists():
            try:
                inv = json.loads(inv_path.read_text(encoding='utf-8'))
                items = inv.get('assets', []) if isinstance(inv, dict) else []
                asset_count = len(items)
                part_count = sum(len(a.get('parts', [])) for a in items if isinstance(a, dict))
            except Exception:
                pass
        packages.append({
            'package_id': d.name,
            'glb_files': glbs,
            'stl_files': stls,
            'obj_files': objs,
            'evidence_images': ev_pngs[:6],
            'has_affordances': aff_path.exists(),
            'has_materials': mat_path.exists(),
            'indexed_asset_groups': asset_count,
            'indexed_mesh_parts': part_count,
        })
    return packages


def build_unified_asset_manifest(output_path: Path | None = None) -> dict[str, Any]:
    """Assemble and optionally persist the unified ScienceGym 3D asset manifest."""
    curated = scan_curated_asset_packages()
    instruments = {
        k: {
            'display_name': v.display_name,
            'category': v.category,
            'size_m': list(v.size_m),
            'color_rgba': list(v.color_rgba),
            'has_lid': v.has_lid,
            'requires_calibration': v.requires_calibration,
            'requires_background_before_sample': v.requires_background_before_sample,
            'buttons': list(v.default_buttons),
            'friction': v.friction,
        }
        for k, v in sorted(DEVICE_CATALOG.items())
    }
    labware = {k: v.to_dict() for k, v in sorted(LABWARE_CATALOG.items())}
    embodiments = {
        k: {
            'display_name': v.display_name,
            'morphology': v.morphology,
            'can_navigate': v.can_navigate,
            'num_arms': v.num_arms,
            'reach_radius_m': v.reach_radius_m,
            'max_payload_kg': v.max_payload_kg,
            'rail_span_x_m': v.rail_span_x_m,
        }
        for k, v in sorted(EMBODIMENT_CATALOG.items())
    }
    manifest = {
        'schema': 'sciencegym.asset_manifest.v1',
        'counts': {
            'curated_3d_packages': len(curated),
            'curated_glb_models': sum(len(p['glb_files']) for p in curated),
            'curated_stl_obj_meshes': sum(len(p['stl_files']) + len(p['obj_files']) for p in curated),
            'modular_instruments': len(instruments),
            'labware_and_tools': len(labware),
            'robot_embodiments': len(embodiments),
            'total_modular_assets': len(instruments) + len(labware) + len(embodiments),
        },
        'curated_scene_packages': curated,
        'modular_instruments': instruments,
        'labware_and_tools': labware,
        'robot_embodiments': embodiments,
    }
    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return manifest


def _box_mesh_obj(cx: float, cy: float, cz: float, hx: float, hy: float, hz: float, v_offset: int) -> tuple[list[str], list[str], int]:
    verts = [
        (cx - hx, cy - hy, cz - hz), (cx + hx, cy - hy, cz - hz),
        (cx + hx, cy + hy, cz - hz), (cx - hx, cy + hy, cz - hz),
        (cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
        (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz),
    ]
    tris = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7),
    ]
    vlines = [f'v {x:.5f} {y:.5f} {z:.5f}' for x, y, z in verts]
    flines = [f'f {a + v_offset} {b + v_offset} {c + v_offset}' for a, b, c in tris]
    return vlines, flines, v_offset + 8


def _cylinder_mesh_obj(cx: float, cy: float, cz: float, radius: float, hz: float, v_offset: int, segs: int = 16) -> tuple[list[str], list[str], int]:
    vlines: list[str] = [f'v {cx:.5f} {cy:.5f} {cz - hz:.5f}', f'v {cx:.5f} {cy:.5f} {cz + hz:.5f}']
    bot_c = v_offset
    top_c = v_offset + 1
    ring_start = v_offset + 2
    for i in range(segs):
        ang = 2.0 * math.pi * i / segs
        x = cx + radius * math.cos(ang)
        y = cy + radius * math.sin(ang)
        vlines.append(f'v {x:.5f} {y:.5f} {cz - hz:.5f}')
        vlines.append(f'v {x:.5f} {y:.5f} {cz + hz:.5f}')
    flines: list[str] = []
    for i in range(segs):
        j = (i + 1) % segs
        b0, t0 = ring_start + 2 * i, ring_start + 2 * i + 1
        b1, t1 = ring_start + 2 * j, ring_start + 2 * j + 1
        flines.append(f'f {bot_c} {b1} {b0}')
        flines.append(f'f {top_c} {t0} {t1}')
        flines.append(f'f {b0} {b1} {t1}')
        flines.append(f'f {b0} {t1} {t0}')
    return vlines, flines, ring_start + 2 * segs


def export_procedural_obj_and_usd_catalog(output_dir: Path) -> dict[str, Any]:
    """Export watertight .obj meshes and PBR .usda templates for all 33 instruments + 14 labware assets."""
    obj_dir = output_dir / 'obj'
    usd_dir = output_dir / 'usd'
    obj_dir.mkdir(parents=True, exist_ok=True)
    usd_dir.mkdir(parents=True, exist_ok=True)

    exported_objs = 0
    exported_usds = 0

    for dev_type, spec in sorted(DEVICE_CATALOG.items()):
        hx, hy, hz = spec.size_m[0] * 0.5, spec.size_m[1] * 0.5, spec.size_m[2] * 0.5
        vlines, flines = [f'# ScienceGym modular instrument mesh: {dev_type}'], []
        vo = 1
        # Main chassis
        vl, fl, vo = _box_mesh_obj(0.0, 0.0, 0.0, hx, hy, hz, vo)
        vlines.extend(vl); flines.extend(fl)
        # Front console / bezel
        vl, fl, vo = _box_mesh_obj(0.0, -hy - 0.01, -hz * 0.12, hx * 0.78, 0.01, hz * 0.42, vo)
        vlines.extend(vl); flines.extend(fl)
        # Sample port collar on top
        vl, fl, vo = _cylinder_mesh_obj(0.0, 0.0, hz + 0.006, min(hx, hy) * 0.34, 0.006, vo)
        vlines.extend(vl); flines.extend(fl)
        # Signature upper structure by category
        if spec.category in {'microscopy', 'mechanical'}:
            vl, fl, vo = _box_mesh_obj(0.0, hy * 0.5, hz + 0.09, hx * 0.25, hy * 0.22, 0.09, vo)
            vlines.extend(vl); flines.extend(fl)
            vl, fl, vo = _box_mesh_obj(0.0, 0.0, hz + 0.16, hx * 0.80, hy * 0.28, 0.025, vo)
            vlines.extend(vl); flines.extend(fl)
        elif spec.category == 'liquid_handling':
            vl, fl, vo = _box_mesh_obj(-hx * 0.85, 0.0, hz + 0.075, 0.018, 0.024, 0.075, vo)
            vlines.extend(vl); flines.extend(fl)
            vl, fl, vo = _box_mesh_obj(hx * 0.85, 0.0, hz + 0.075, 0.018, 0.024, 0.075, vo)
            vlines.extend(vl); flines.extend(fl)
            vl, fl, vo = _box_mesh_obj(0.0, 0.0, hz + 0.145, hx * 0.90, 0.020, 0.018, vo)
            vlines.extend(vl); flines.extend(fl)

        (obj_dir / f'device_{dev_type}.obj').write_text('\n'.join(vlines + flines) + '\n', encoding='utf-8')
        exported_objs += 1

        r, g, b, _ = spec.color_rgba
        usda = f"""#usda 1.0
(
    defaultPrim = "Asset"
    metersPerUnit = 1
    upAxis = "Z"
)
def Xform "Asset" (
    customData = {{
        string assetClass = "laboratory_instrument"
        string deviceType = "{dev_type}"
        string category = "{spec.category}"
    }}
) {{
    def Material "PBRMat" {{
        token outputs:surface.connect = </Asset/PBRMat/Shader.outputs:surface>
        def Shader "Shader" {{
            uniform token info:id = "UsdPreviewSurface"
            color3f inputs:diffuseColor = ({r:.3f}, {g:.3f}, {b:.3f})
            float inputs:roughness = 0.35
            float inputs:metallic = 0.20
            token outputs:surface
        }}
    }}
    def Material "PhysMat" (prepend apiSchemas = ["PhysicsMaterialAPI"]) {{
        float physics:staticFriction = {spec.friction:.4f}
        float physics:dynamicFriction = {spec.friction:.4f}
        float physics:restitution = 0.05
    }}
    def Cube "Chassis" (prepend apiSchemas = ["PhysicsCollisionAPI", "MaterialBindingAPI"]) {{
        double size = 1.0
        double3 xformOp:scale = ({spec.size_m[0]:.4f}, {spec.size_m[1]:.4f}, {spec.size_m[2]:.4f})
        uniform token[] xformOpOrder = ["xformOp:scale"]
        rel material:binding = </Asset/PBRMat>
        rel material:binding:physics = </Asset/PhysMat>
    }}
}}
"""
        (usd_dir / f'device_{dev_type}.usda').write_text(usda, encoding='utf-8')
        exported_usds += 1

    for lw_type, spec in sorted(LABWARE_CATALOG.items()):
        hx, hy, hz = spec.default_size_m[0] * 0.5, spec.default_size_m[1] * 0.5, spec.default_size_m[2] * 0.5
        vlines, flines = [f'# ScienceGym labware mesh: {lw_type}'], []
        vo = 1
        if spec.primitive_shape in {'cylinder', 'beaker', 'flask', 'vial'}:
            vl, fl, vo = _cylinder_mesh_obj(0.0, 0.0, 0.0, max(hx, hy), hz, vo)
            vlines.extend(vl); flines.extend(fl)
            if spec.primitive_shape == 'flask':
                vl, fl, vo = _cylinder_mesh_obj(0.0, 0.0, hz + 0.015, max(hx, hy) * 0.42, 0.018, vo)
                vlines.extend(vl); flines.extend(fl)
        else:
            vl, fl, vo = _box_mesh_obj(0.0, 0.0, 0.0, hx, hy, hz, vo)
            vlines.extend(vl); flines.extend(fl)
        (obj_dir / f'labware_{lw_type}.obj').write_text('\n'.join(vlines + flines) + '\n', encoding='utf-8')
        exported_objs += 1

        r, g, b, a = spec.default_rgba
        usda = f"""#usda 1.0
(
    defaultPrim = "Labware"
    metersPerUnit = 1
    upAxis = "Z"
)
def Xform "Labware" (
    customData = {{
        string assetClass = "{spec.category}"
        string labwareType = "{lw_type}"
        string graspAffordance = "{spec.grasp_affordance}"
    }}
) {{
    def Material "PBRMat" {{
        token outputs:surface.connect = </Labware/PBRMat/Shader.outputs:surface>
        def Shader "Shader" {{
            uniform token info:id = "UsdPreviewSurface"
            color3f inputs:diffuseColor = ({r:.3f}, {g:.3f}, {b:.3f})
            float inputs:opacity = {a:.3f}
            float inputs:roughness = 0.25
            token outputs:surface
        }}
    }}
    def Material "PhysMat" (prepend apiSchemas = ["PhysicsMaterialAPI"]) {{
        float physics:staticFriction = {spec.friction:.4f}
        float physics:dynamicFriction = {spec.friction:.4f}
        float physics:restitution = 0.05
    }}
    def Cube "Body" (prepend apiSchemas = ["PhysicsRigidBodyAPI", "PhysicsCollisionAPI", "PhysicsMassAPI", "MaterialBindingAPI"]) {{
        double size = 1.0
        float physics:mass = {spec.default_mass_kg:.4f}
        double3 xformOp:scale = ({spec.default_size_m[0]:.4f}, {spec.default_size_m[1]:.4f}, {spec.default_size_m[2]:.4f})
        uniform token[] xformOpOrder = ["xformOp:scale"]
        rel material:binding = </Labware/PBRMat>
        rel material:binding:physics = </Labware/PhysMat>
    }}
}}
"""
        (usd_dir / f'labware_{lw_type}.usda').write_text(usda, encoding='utf-8')
        exported_usds += 1

    return {'exported_obj_meshes': exported_objs, 'exported_usd_assets': exported_usds, 'output_dir': str(output_dir)}
