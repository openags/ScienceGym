"""Bransonic CPX2800H, 120 V, bare dry tank and detachable plastic cover."""
from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

# ---------------------------------------------------------------------------
# Directories & Verified Branson CPX2800H Specifications (1:1 meters)
# Coordinate frame: Right-handed Z-up, front facing -Y, XY centered
# ---------------------------------------------------------------------------
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "cleaning_bath"

for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)

REAL_W, REAL_D, REAL_H = TARGET_SIZE = NORM_SIZE = (.337,.304,.302)
NORM_SCALE = 1.
Z_BOTTOM = -.151
COVER_ORIGIN = Vector((0,-.032,.048))

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 12
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.015
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.cycles.max_bounces = 8
scene.cycles.diffuse_bounces = 4
scene.cycles.glossy_bounces = 4
scene.cycles.transmission_bounces = 6
scene.cycles.transparent_max_bounces = 10

scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"

scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -2.32

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.50, 0.54, 0.60, 1.0)
bg.inputs[1].default_value = 0.48


# ---------------------------------------------------------------------------
# Materials Registry (Blender PBR + MuJoCo sRGB metadata)
# ---------------------------------------------------------------------------
MAT_META: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(
    name: str,
    srgb: tuple[float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.35,
    coat: float = 0.0,
    alpha: float = 1.0,
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    bump_strength: float = 0.0,
    bump_scale: float = 240.0,
    specular_ior_level: float | None = None,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, alpha)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if "Specular IOR Level" in bsdf.inputs and specular_ior_level is not None:
        bsdf.inputs["Specular IOR Level"].default_value = specular_ior_level
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.12
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    if bump_strength > 0.0:
        tex = nt.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = bump_scale
        tex.inputs["Detail"].default_value = 4.0
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = bump_strength
        bmp.inputs["Distance"].default_value = 0.00010
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), round(alpha, 4)],
        "specular": round(min(0.92, 0.24 + 0.55 * metallic + 0.20 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat

ROOT_OBJ = bpy.data.objects.new("BRANSON_CPX2800H_ROOT", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Branson CPX2800H Ultrasonic Cleaner"
ROOT_OBJ["device_type"] = "cleaning_bath"

STATIC_ROOT = bpy.data.objects.new("STATIC_CHASSIS", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

COVER_ROOT = bpy.data.objects.new("DETACHABLE_COVER", None)
scene.collection.objects.link(COVER_ROOT)
COVER_ROOT.parent = ROOT_OBJ
COVER_ROOT.location = COVER_ORIGIN.copy()

STATIC_PARTS: list[bpy.types.Object] = []
COVER_PARTS: list[bpy.types.Object] = []


def _register_part(
    obj: bpy.types.Object,
    name: str,
    mat: bpy.types.Material,
    group: str = "static",
    role: str = "structure",
) -> bpy.types.Object:
    obj.name = name
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    obj["role"] = role
    if group == "cover":
        obj.parent = COVER_ROOT
        COVER_PARTS.append(obj)
    else:
        obj.parent = STATIC_ROOT
        STATIC_PARTS.append(obj)
    return obj


def _rounded_rect_loop_2d(
    x0: float, x1: float, y0: float, y1: float, radius: float, segs_per_corner: int = 6
) -> list[tuple[float, float]]:
    """Counter-clockwise 2D rounded rectangle contour with fixed point count (4 * (segs + 1))."""
    r = min(radius, (x1 - x0) * 0.45, (y1 - y0) * 0.45)
    corners = [
        (x1 - r, y0 + r, -math.pi * 0.5, 0.0),
        (x1 - r, y1 - r, 0.0, math.pi * 0.5),
        (x0 + r, y1 - r, math.pi * 0.5, math.pi),
        (x0 + r, y0 + r, math.pi, math.pi * 1.5),
    ]
    pts: list[tuple[float, float]] = []
    for cx, cy, a0, a1 in corners:
        for k in range(segs_per_corner + 1):
            ang = a0 + (a1 - a0) * (k / segs_per_corner)
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
    return pts


def make_rounded_slab(
    name: str,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
    corner_r: float,
    mat: bpy.types.Material,
    bevel_z: float = 0.0025,
    inset_top: float = 0.0,
    inset_bot: float = 0.0,
    segs: int = 6,
    group: str = "static",
    role: str = "chassis",
) -> bpy.types.Object:
    """Watertight solid rounded-rectangle prism with optional top/bottom chamfered bevels."""
    bm = bmesh.new()
    z_levels: list[tuple[float, float]] = []
    bz = min(bevel_z, (z1 - z0) * 0.25)
    if bz > 1e-5:
        z_levels.append((z0, inset_bot + bz))
        z_levels.append((z0 + bz, inset_bot))
        z_levels.append((z1 - bz, inset_top))
        z_levels.append((z1, inset_top + bz))
    else:
        z_levels.append((z0, inset_bot))
        z_levels.append((z1, inset_top))

    rings: list[list[bmesh.types.BMVert]] = []
    for zv, ins in z_levels:
        pts = _rounded_rect_loop_2d(x0 + ins, x1 - ins, y0 + ins, y1 - ins, max(0.002, corner_r - ins * 0.5), segs)
        ring = [bm.verts.new((px, py, zv)) for px, py in pts]
        rings.append(ring)

    n = len(rings[0])
    for r_i in range(len(rings) - 1):
        r0, r1 = rings[r_i], rings[r_i + 1]
        for i in range(n):
            ni = (i + 1) % n
            bm.faces.new((r0[i], r0[ni], r1[ni], r1[i]))

    # Cap bottom & top cleanly via center fan for crisp flat shading & zero n-gon artifacts
    cx = 0.5 * (x0 + x1)
    cy = 0.5 * (y0 + y1)
    v_bot = bm.verts.new((cx, cy, z0))
    v_top = bm.verts.new((cx, cy, z1))
    for i in range(n):
        ni = (i + 1) % n
        bm.faces.new((rings[0][ni], rings[0][i], v_bot))
        bm.faces.new((rings[-1][i], rings[-1][ni], v_top))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    if group == "cover":
        obj.location = -COVER_ORIGIN
    return _register_part(obj, name, mat, group, role)


def make_hollow_rounded_ring(
    name: str,
    outer_box: tuple[float, float, float, float],
    inner_box: tuple[float, float, float, float],
    z0: float,
    z1: float,
    outer_r: float,
    inner_r: float,
    mat: bpy.types.Material,
    bevel_top: float = 0.0020,
    bevel_bot: float = 0.0015,
    segs: int = 6,
    group: str = "static",
    role: str = "hollow_chassis",
) -> bpy.types.Object:
    """Watertight hollow rounded-rectangle shell with real through-cavity (zero occluding faces inside!)."""
    ox0, ox1, oy0, oy1 = outer_box
    ix0, ix1, iy0, iy1 = inner_box

    bm = bmesh.new()
    out_z: list[tuple[float, float]] = []
    if bevel_bot > 1e-5:
        out_z.append((z0, bevel_bot))
        out_z.append((z0 + bevel_bot, 0.0))
    else:
        out_z.append((z0, 0.0))
    if bevel_top > 1e-5:
        out_z.append((z1 - bevel_top, 0.0))
        out_z.append((z1, bevel_top))
    else:
        out_z.append((z1, 0.0))

    outer_rings: list[list[bmesh.types.BMVert]] = []
    for zv, ins in out_z:
        pts = _rounded_rect_loop_2d(ox0 + ins, ox1 - ins, oy0 + ins, oy1 - ins, max(0.002, outer_r - ins * 0.5), segs)
        outer_rings.append([bm.verts.new((px, py, zv)) for px, py in pts])

    in_pts_bot = _rounded_rect_loop_2d(ix0, ix1, iy0, iy1, inner_r, segs)
    in_ring_bot = [bm.verts.new((px, py, z0)) for px, py in in_pts_bot]
    in_ring_top = [bm.verts.new((px, py, z1)) for px, py in in_pts_bot]

    n = len(outer_rings[0])
    # Outer vertical/beveled walls
    for r_i in range(len(outer_rings) - 1):
        r0, r1 = outer_rings[r_i], outer_rings[r_i + 1]
        for i in range(n):
            ni = (i + 1) % n
            bm.faces.new((r0[i], r0[ni], r1[ni], r1[i]))

    # Inner vertical cavity walls (facing INWARD into the hollow bath)
    for i in range(n):
        ni = (i + 1) % n
        bm.faces.new((in_ring_bot[ni], in_ring_bot[i], in_ring_top[i], in_ring_top[ni]))

    # Top bridge ring & bottom bridge ring
    top_out = outer_rings[-1]
    bot_out = outer_rings[0]
    for i in range(n):
        ni = (i + 1) % n
        bm.faces.new((top_out[i], top_out[ni], in_ring_top[ni], in_ring_top[i]))
        bm.faces.new((bot_out[ni], bot_out[i], in_ring_bot[i], in_ring_bot[ni]))

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    if group == "cover":
        obj.location = -COVER_ORIGIN
    return _register_part(obj, name, mat, group, role)


def make_box(
    name: str,
    size: tuple[float, float, float],
    pos: tuple[float, float, float],
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.0,
    segments: int = 2,
    group: str = "static",
    role: str = "detail",
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    if bevel > 1e-5:
        b = min(bevel, min(size) * 0.42)
        bmesh.ops.bevel(
            bm,
            geom=list(bm.edges),
            offset=b,
            segments=segments,
            affect="EDGES",
            clamp_overlap=True,
        )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    pvec = Vector(pos)
    obj.location = (pvec - COVER_ORIGIN) if group == "cover" else pvec
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, role)


def make_cylinder(
    name: str,
    radius: float,
    height: float,
    pos: tuple[float, float, float],
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    verts: int = 28,
    bevel: float = 0.0,
    group: str = "static",
    role: str = "hardware",
) -> bpy.types.Object:
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=verts,
        radius1=radius,
        radius2=radius,
        depth=height,
    )
    if bevel > 1e-5:
        b = min(bevel, radius * 0.35, height * 0.35)
        cap_edges = [e for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) < 1e-5]
        if cap_edges:
            bmesh.ops.bevel(bm, geom=cap_edges, offset=b, segments=2, affect="EDGES", clamp_overlap=True)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        if abs(p.normal.z) < 0.7:
            p.use_smooth = True

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    pvec = Vector(pos)
    obj.location = (pvec - COVER_ORIGIN) if group == "cover" else pvec
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, role)


def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float],
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi * 0.5, 0.0, 0.0),
    extrude: float = 0.00035,
    align_x: str = "CENTER",
    group: str = "static",
) -> bpy.types.Object:
    font_curve = bpy.data.curves.new(name + "_font", "FONT")
    font_curve.body = text
    font_curve.size = size
    font_curve.extrude = extrude
    font_curve.bevel_depth = 0.0
    font_curve.resolution_u = 3
    font_curve.align_x = align_x
    font_curve.align_y = "CENTER"
    fobj = bpy.data.objects.new(name + "_tmp", font_curve)
    scene.collection.objects.link(fobj)
    pvec = Vector(pos)
    fobj.location = (pvec - COVER_ORIGIN) if group == "cover" else pvec
    fobj.rotation_euler = rot

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    eval_obj = fobj.evaluated_get(dg)
    mesh = bpy.data.meshes.new_from_object(eval_obj)
    bpy.data.objects.remove(fobj, do_unlink=True)
    bpy.data.curves.remove(font_curve, do_unlink=True)

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = (pvec - COVER_ORIGIN) if group == "cover" else pvec
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, "identity_label")

def make_cbox_1to1(name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> dict:
    return {
        "name": name,
        "pos": [
            round(0.5 * (x0 + x1) * NORM_SCALE, 4),
            round(0.5 * (y0 + y1) * NORM_SCALE, 4),
            round(0.5 * (z0 + z1) * NORM_SCALE, 4),
        ],
        "half_size": [
            round(0.5 * (x1 - x0) * NORM_SCALE, 4),
            round(0.5 * (y1 - y0) * NORM_SCALE, 4),
            round(0.5 * (z1 - z0) * NORM_SCALE, 4),
        ],
    }


# CPXH 2800. Housing and membrane geometry estimated from the exact-model
# photograph, control functions from Fig. 6.4, sizes from the CPXH metric table.
ivory = make_material("warm_white",(.93,.92,.90),roughness=.42)
trim = make_material("edge",(.83,.82,.81),roughness=.43)
steel = make_material("steel",(.77,.78,.79),metallic=.86,roughness=.34,bump_strength=.018)
blue = make_material("branson_blue",(.025,.303,.603),roughness=.43,specular_ior_level=.12)
key_mat = make_material("keys",(.08,.275,.53),roughness=.5)
ice = make_material("legend",(.90,.95,.99),roughness=.46)
dark = make_material("rubber",(.086,.088,.09),roughness=.5)
lcd = make_material("reflective_display",(.43,.51,.45),roughness=.24)
collision_boxes=[]
keys={}
faces={}


def contact(name,*ext):
    collision_boxes.append(make_cbox_1to1(name,*ext))


# Tapered housing with an offset raised branding panel. Keep the basin
# open and dry. No drain or accessory basket in this standard configuration.
for x in (-.128,.128):
    for y in (-.111,.109):
        make_cylinder("foot",.010,.010,(x,y,-.146),trim,bevel=.002)
        contact("foot_%s_%s"%(x,y),x-.008,x+.008,y-.008,y+.008,-.151,-.141)
make_rounded_slab("base",-.156,.156,-.140,.138,-.141,-.095,.015,ivory,.003,inset_bot=.004)
make_rounded_slab("body",-.160,.160,-.143,.141,-.095,-.057,.015,ivory,.002,inset_bot=.003)
contact("base",-.156,.156,-.140,.138,-.141,-.057)
outside=(-.160,.160,-.143,.141)
rim=(-.1685,.1685,-.152,.146)
outer=(-.119,.119,-.106,.042)
tank=(-.115,.115,-.102,.038)
make_hollow_rounded_ring("housing",outside,outer,-.057,.019,.014,.026,ivory,0,0)
make_hollow_rounded_ring("rim_edge",rim,outer,.019,.029,.016,.026,ivory,.001,.002)
make_rounded_slab("floor",*outer,-.058,-.052,.025,steel,.0006)
make_hollow_rounded_ring("tank",outer,tank,-.052,.044,.025,.021,steel,.0004,0,segs=20)
# Sculpted left pour dip (manual section 2.2). Retain the steel lip.
make_hollow_rounded_ring("rim_wall",rim,outer,.029,.044,.016,.025,ivory,.002,0,segs=20)
deck=make_hollow_rounded_ring("top",rim,tank,.044,.048,.016,.021,ivory,.001,0,segs=20)
for vertex in deck.data.vertices:
    x,y,z=vertex.co
    if z>.0441:
        vertex.co.x*=.980 if abs(x)>.144 else 1
        if x<-.11:
            vertex.co.z-=.0025*math.exp(-((y-.016)/.020)**2)
deck.data.update()
contact("floor",-.160,.160,-.143,.141,-.062,-.052)
for side,a,b in (("left",-.1685,-.115),("right",.115,.1685)):
    contact(side,a,b,-.152,.146,-.052,.048)
contact("front",-.115,.115,-.152,-.102,-.052,.048)
contact("rear",-.115,.115,.038,.146,-.052,.048)
make_box("fill_line",(.052,.0003,.0007),(0,.0378,.021),dark)
make_text_mesh("operating_level","OPERATING LEVEL",(0,.0377,.025),.0047,dark,extrude=.0001)
make_box("raised_front",(.172,.010,.117),(.068,-.145,-.040),ivory,bevel=.004,segments=4)
make_box("model_panel",(.153,.0008,.108),(.073,-.1504,-.040),blue,bevel=.0003)
make_text_mesh("brand","BRANSON",(.089,-.151,.001),.022,ice,extrude=.0002)
make_text_mesh("model","2800",(.116,-.151,-.082),.016,ice,extrude=.0002)

# Inclined membrane geometry uses one orthonormal frame for both visible
# surfaces and contact targets. v points upward in the panel, n faces out.
angle=math.radians(60)
V=Vector((0,math.cos(angle),math.sin(angle)))
N=Vector((0,-math.sin(angle),math.cos(angle)))
C=Vector((0,.097,.101))
rot=(angle,0,0)


def panel(x,v,n=0.):
    return C+Vector((x,0,0))+V*v+N*n


def hood(name,half_width,height,curve,front_depth,back_depth,mat,back=False):
    outline=[]
    for i in range(33):
        t=i/16-1
        outline.append((half_width*t,-height+curve*t*t))
    for i in range(33):
        t=1-i/16
        outline.append(((half_width-.015)*t,height-curve*max(abs(t)-.0625,0)**2))
    count=len(outline)
    verts=[]
    for k,n in enumerate((front_depth,back_depth)):
        for x,v in outline:
            p=panel(x,v,n)
            if back and k:
                p.y=.147
                p.z=C.z+V.z*v
            verts.append(tuple(p))
    polys=[tuple(range(count)),tuple(reversed(range(count,2*count)))]
    for i in range(count):
        j=(i+1)%count
        polys.append((j,i,i+count,j+count))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],polys)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    if back:
        mod=obj.modifiers.new("moulded_edges","BEVEL")
        mod.width=.003
        mod.segments=4
    return _register_part(obj,name,mat)


hood("pod",.118,.050/math.sin(angle),.009,0,-.001,ivory,True)
hood("panel",.105,.041,.010,.0006,0,blue)
# Extend the shell down to the deck beneath the lowest membrane edge.
make_rounded_slab("pod_foot",-.117,.117,.075,.146,.048,.061,.010,ivory,.002)
# Stepped boxes stay behind the plane of the functional targets.
for i in range(8):
    lo=.048+i*.0128
    start=C.y+(lo+.0128-C.z)/math.tan(angle)
    contact("hood_%d"%i,-.108,.108,start,.147,lo,min(.151,lo+.0128))


def tile(name,x,v,n,w,h,depth,material):
    return make_box(name,(w,depth,h),panel(x,v,n),material,
                    rot=(angle-math.pi/2,0,0),bevel=.0003,segments=3)


def legend(name,text,x,v,size,n=.00125):
    make_text_mesh(name,text,panel(x,v,n),size,ice,rot=rot,extrude=.000045)


tile("lcd_edge",0,.007,.00078,.101,.035,.00035,dark)
tile("inactive_LCD",0,.007,.001,.099,.033,.0002,lcd)
legend("caution","WARNING",-.076,-.016,.0035,.0008)
legend("level_note","FILL TO OPERATING LEVEL",-.076,-.021,.0025,.0008)
for key,x,v,w,h in (("ON_STANDBY",-.062,.015,.016,.016),
                   ("UP",.062,.015,.016,.016),("DOWN",.062,-.001,.016,.016),
                   ("HEAT",-.041,-.023,.015,.019),("SONIC",-.0205,-.023,.015,.019),
                   ("DEGAS",0,-.023,.015,.019),("AUTO",.0205,-.023,.015,.019),
                   ("FN",.041,-.023,.015,.019)):
    tile("rim_"+key,x,v,.0008,w,h,.0004,ice)
    tile("face_"+key,x,v,.001,w-.0016,h-.0016,.0004,key_mat)
    keys[key]=list(panel(x,v,.0012))
    faces[key]=dict(width_m=w-.0016,height_m=h-.0016,depth_m=.0012)
    if key in ("UP","DOWN"):
        sign=1 if key=="UP" else -1
        for s in (-1,1):
            obj=tile("arrow",x+.002*s,v,.0013,.0008,.008,.00015,ice)
            obj.rotation_euler=(Matrix.Rotation(angle-math.pi/2,3,"X") @
                                Matrix.Rotation(-s*sign*.52,3,"Y")).to_euler()
        tile("arrow_base",x,v-.0034*sign,.0013,.0085,.0007,.00015,ice)
    elif key=="ON_STANDBY":
        legend("standby_ring","O",x,v-.0007,.010)
        tile("standby_stem",x,v+.0028,.00134,.0009,.005,.00015,ice)
    elif key in ("FN","AUTO"):
        legend("label_"+key,"Fn" if key=="FN" else key,x,v,.0065 if key=="FN" else .004)
    else:
        legend("label_"+key,key,x,v-.005,.0036)
        for s in (-1,1):
            tile("basin",x+s*.0035,v+.0015,.0013,.0005,.004,.00015,ice)
        tile("basin",x,v-.0005,.0013,.007,.0005,.00015,ice)
        if key=="HEAT":
            legend("heat","III",x,v+.004,.006)
        elif key=="DEGAS":
            legend("degas","o O",x,v+.004,.004)
        else:
            legend("sonic",")))",x,v+.004,.0045)
# Back-panel rocker adjacent to the IEC connector, not a membrane key.
make_box("iec",(.032,.006,.023),(-.083,.149,.091),dark,bevel=.001)
make_box("rear_power",(.016,.006,.022),(-.054,.149,.091),dark,bevel=.001)
contact("power",-.062,-.046,.142,.152,.080,.102)

# Standalone tank cover, 100-032-517. No hinge, rail or locking mechanism.
# Its local origin is the center of the underside. The handle has no bore.
make_rounded_slab("lid_skin",-.127,.127,-.1082,.0442,.048,.051,.007,ivory,.0007,group="cover")
make_hollow_rounded_ring("lid_rim",(-.127,.127,-.1082,.0442),(-.111,.111,-.097,.033),
                         .051,.054,.007,.012,ivory,.0009,0,group="cover")
make_rounded_slab("lid_grip",-.014,.014,-.038,-.026,.051,.075,.002,ivory,
                  .001,inset_top=.001,group="cover",role="handle")

# 7A. Export GLB in CLOSED pose before adding studio sweep / lights / camera
COVER_ROOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
COVER_ROOT.select_set(True)
for o in STATIC_PARTS + COVER_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "branson_cpx2800h_cleaning_bath.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 7B. Pure-Python Evaluated Triangle Mesh OBJ Exporter (Exact Z-up & Cover-Local Origin!)
def _export_group_objs(
    objs: list[bpy.types.Object],
    prefix: str,
    origin_shift_1to1: Vector,
    scale: float,
    out_dir: Path,
) -> tuple[list[dict], Vector, Vector]:
    dg = bpy.context.evaluated_depsgraph_get()
    buckets: dict[str, dict] = {}
    bmin = Vector((1e9, 1e9, 1e9))
    bmax = Vector((-1e9, -1e9, -1e9))

    for obj in objs:
        if obj.type != "MESH":
            continue
        mat_name = obj.data.materials[0].name if obj.data.materials else "branson_deep_navy_housing"
        eval_obj = obj.evaluated_get(dg)
        mesh = eval_obj.to_mesh()
        mesh.calc_loop_triangles()

        if mat_name not in buckets:
            buckets[mat_name] = {"verts": [], "faces": []}
        b = buckets[mat_name]
        base_idx = len(b["verts"])

        mat_w = eval_obj.matrix_world
        local_verts: list[tuple[float, float, float]] = []
        for v in mesh.vertices:
            pw = mat_w @ v.co
            pn = (pw - origin_shift_1to1) * scale
            local_verts.append((pn.x, pn.y, pn.z))
            bmin.x = min(bmin.x, pn.x)
            bmin.y = min(bmin.y, pn.y)
            bmin.z = min(bmin.z, pn.z)
            bmax.x = max(bmax.x, pn.x)
            bmax.y = max(bmax.y, pn.y)
            bmax.z = max(bmax.z, pn.z)

        b["verts"].extend(local_verts)
        for tri in mesh.loop_triangles:
            i0, i1, i2 = tri.vertices[0], tri.vertices[1], tri.vertices[2]
            p0 = Vector(local_verts[i0])
            p1 = Vector(local_verts[i1])
            p2 = Vector(local_verts[i2])
            area = 0.5 * (p1 - p0).cross(p2 - p0).length
            if area < 1e-12:
                continue
            b["faces"].append((base_idx + i0 + 1, base_idx + i1 + 1, base_idx + i2 + 1))

        eval_obj.to_mesh_clear()

    submeshes: list[dict] = []
    for idx, (mname, b) in enumerate(sorted(buckets.items())):
        if not b["faces"]:
            continue
        fn = f"{prefix}_m{idx:02d}.obj"
        fpath = out_dir / fn
        lines = [
            f"# Branson CPX2800H Ultrasonic Cleaner {prefix} submesh "
            f"({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"
        ]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.12, 0.18, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"cleaning_bath/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax

bpy.context.view_layer.update()

static_subs, s_min, s_max = _export_group_objs(
    STATIC_PARTS, "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
)
cover_subs, d_min, d_max = _export_group_objs(
    COVER_PARTS, "cover", COVER_ORIGIN, NORM_SCALE, HUB_EXPORT_DIR
)


assert max(abs((s_max[i]-s_min[i])-TARGET_SIZE[i]) for i in range(3)) < 1e-5, (s_min,s_max)
def export_loading_model(spec):
    """Dry bath with the optional 2800 solid insert, both removable parts free."""
    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    root=ET.Element("mujoco", model="branson_cpx2800h_loading")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    bath=ET.SubElement(world,"body",name="bath")
    # Estimated handle return bars rest on the rim and lift the cover by 4 mm.
    cover=ET.SubElement(world,"body",name="tank_cover",pos=vec(COVER_ORIGIN+Vector((0,0,.004))))
    ET.SubElement(cover,"freejoint",name="cover_free")
    tray=ET.SubElement(world,"body",name="solid_insert",pos=vec(COVER_ORIGIN))
    ET.SubElement(tray,"freejoint",name="insert_free")

    def box(body,name,pos,half):
        attrs=dict(group="3",rgba="0 0 0 0",density="950")
        if body is tray:
            # Contact primitives also draw the accessory, keeping the bare-unit GLB intact.
            attrs=dict(group="0",rgba=".63 .66 .68 1",density="7900")
        ET.SubElement(body,"geom",name=name,type="box",pos=vec(pos),size=vec(half),
                      solref=".001 1",solimp=".999 .9999 .00001",**attrs)

    def site(body,name,pos):
        ET.SubElement(body,"site",name=name,pos=vec(pos),size=".001",group="4")

    for body,record in ((bath,spec),(cover,spec["removable_parts"][0])):
        for part in record.get("submeshes",record.get("static_submeshes")):
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          group="2",contype="0",conaffinity="0",mass="0")
        for item in record["collision_boxes_local"]:
            box(body,item["name"],item["pos"],item["half_size"])

    site(cover,"cover_grip",spec["removable_parts"][0]["grasp_local_m"])
    site(bath,"tank_mouth",COVER_ORIGIN)
    site(tray,"tray_support",(0,0,-.072))
    box(tray,"tray_deck",(0,0,-.0726),(.103,.058,.0006))
    for side,sign in (("left",-1),("right",1)):
        box(cover,"cover_edge_"+side,(sign*.119,0,.0045),(.008,.0762,.0015))
        box(tray,"tray_"+side,(sign*.1024,0,-.036),(.0006,.058,.036))
        box(tray,side+"_grip",(sign*.139,0,.034),(.002,.032,.002))
        site(tray,side+"_grip",(sign*.139,0,.034))
        for end,y in (("front",-.030),("rear",.030)):
            tag=side+"_"+end
            box(tray,tag+"_rest",(sign*.1214,y,.002),(.0196,.002,.002))
            box(tray,tag+"_post",(sign*.139,y,.018),(.002,.002,.014))
    for name,sign in (("front",-1),("rear",1)):
        box(cover,"cover_edge_"+name,(0,sign*.0706,.0045),(.111,.0056,.0015))
        box(tray,"tray_"+name,(0,sign*.0574,-.036),(.1018,.0006,.036))

    path=HUB_EXPORT_DIR/"cleaning_bath.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,cover_joint="cover_free",cover_site="cover_grip",
                tray_joint="insert_free",tray_sites=["left_grip","right_grip"],
                support_site="tray_support",mouth_site="tank_mouth",
                accessory="100-410-172",state="dry, optional suspended insert under loose cover")


articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "cleaning_bath",
    "commercial_model": "Branson CPX2800H Ultrasonic Cleaner",
    "manual_source": "assets/branson_cpx2800h_cleaning_bath_v1/equipment_research.json",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 6),
    "normalized_size_m": [round(x, 4) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(Z_BOTTOM * NORM_SCALE, 4),
    "static_submeshes": static_subs,

    "door_mechanism": None,
    "removable_parts": [{
        "name": "tank_cover",
        "kind": "free",
        "origin_local_m": list(COVER_ORIGIN),
        "quat_wxyz": [1.,0.,0.,0.],
        "grasp_local_m": [0.,0.,.016],
        "mass_kg": None,
        "mass_status": "unmeasured",
        "submeshes": cover_subs,
        "collision_boxes_local": [
            make_cbox_1to1("cover",-.127,.127,-.0762,.0762,0,.003),
            make_cbox_1to1("grip",-.014,.014,-.006,.006,.003,.027),
        ],
    }],
    "sample_port_local_m": None,
    "tank_center_local_m": [0.,-.032,-.002],
    "tank_size_m": [.230,.140,.100],
    "buttons_local_m": keys,
    "control_faces": faces,
    "control_outward_normal": list(N),
    "rear_power_switch": {"center_local_m": [-.054,.152,.091],"outward_normal":[0.,1.,0.]},
    "collision_boxes_local": collision_boxes,
}
articulation["operation_model"] = export_loading_model(articulation)
art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Cover submeshes:   {len(cover_subs)} ({sum(s['tris'] for s in cover_subs)} tris)")
studio_sweep_mat = make_material("studio_bright_sweep", (0.62, 0.66, 0.72), metallic=0.0, roughness=0.76)


def build_studio_sweep() -> bpy.types.Object:
    bm = bmesh.new()
    prof_yz: list[tuple[float, float]] = [(-3.0, Z_BOTTOM), (0.85, Z_BOTTOM)]
    r_curve = 1.35
    cy = 0.85
    cz = Z_BOTTOM + r_curve
    for k in range(1, 17):
        ang = -math.pi * 0.5 + (math.pi * 0.5) * (k / 16)
        prof_yz.append((cy + r_curve * math.cos(ang), cz + r_curve * math.sin(ang)))
    prof_yz.append((cy + r_curve, cz + 1.8))

    half_w = 4.2
    v_l = [bm.verts.new((-half_w, y, z)) for y, z in prof_yz]
    v_r = [bm.verts.new((+half_w, y, z)) for y, z in prof_yz]
    for i in range(len(prof_yz) - 1):
        bm.faces.new((v_l[i], v_r[i], v_r[i + 1], v_l[i + 1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("studio_sweep_mesh")
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new("StudioSweep", mesh)
    scene.collection.objects.link(obj)
    obj.data.materials.append(studio_sweep_mat)
    return obj


build_studio_sweep()


def add_area_light(
    name: str,
    pos: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    size: float,
    size_y: float | None = None,
    color: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = color
    if size_y is not None:
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size_y
    else:
        ldata.size = size
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj


add_area_light("KeySoftboxLeft", (-1.10, -0.75, 1.25), (0.0, -0.02, 0.02), energy=145.0, size=0.95, color=(1.0, 0.99, 0.97))
add_area_light("RimStripRight", (1.25, 0.25, 1.15), (0.0, 0.02, 0.08), energy=130.0, size=0.55, size_y=1.25, color=(0.91, 0.96, 1.0))
add_area_light("FrontFillSoft", (0.25, -1.25, 0.35), (0.0, -0.14, -0.02), energy=48.0, size=0.85, color=(0.98, 0.99, 1.0))
add_area_light("BackSweepGlow", (-0.10, 1.45, 1.35), (0.0, 0.65, 0.15), energy=95.0, size=1.80, color=(0.96, 0.98, 1.0))
add_area_light("OverheadTankSpot", (-0.05, -0.02, 1.20), (0,-.032,.014), energy=55.0, size=0.38, color=(1.0, 1.0, 1.0))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 50.0
cam_data.clip_start = 0.05
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

def camera(eye,target,lens):
    cam_data.lens=lens
    cam_obj.location=Vector(eye)
    cam_obj.rotation_euler=(Vector(target)-Vector(eye)).to_track_quat("-Z","Y").to_euler()


def render(name):
    scene.render.filepath=str(EVIDENCE_DIR/("branson_cpx2800h_"+name+".png"))
    bpy.ops.render.render(write_still=True)


camera((-.218,-.768,.355),(0,-.008,-.018),48)
# Save native Blender 5.3 .blend in CLOSED pose
COVER_ROOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "branson_cpx2800h_cleaning_bath.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)
print(f"[EXPORT] BLEND saved: {blend_path} ({blend_path.stat().st_size / 1024:.1f} KB)")

render("closed")
# Presentation only. Parked at left on the studio floor, not on an invented guide.
COVER_ROOT.location=(-.650,-.032,Z_BOTTOM)
bpy.context.view_layer.update()
render("open")
COVER_ROOT.location=(-.310,-.032,Z_BOTTOM)
camera((-.32,-.90,.691),(-.110,0,-.005),51)
render("cover_aside")
camera(C+N*.39,C,51)
render("panel")
COVER_ROOT.location=COVER_ORIGIN
if (ASSET_ROOT/"references"/"3.jpg").exists():
    rows="".join(f'<h2>{caption}</h2><div><img src="../references/{ref}"><img src="branson_cpx2800h_{pose}.png"></div>'
                 for ref,pose,caption in (("3.jpg","open","CPX2800H distributor photograph"),
                         ("3-50.png","panel","Branson manual, Figure 6.4"),
                         ("cover.jpg","closed","100-032-517 cover"),
                         ("1-1.png","cover_aside","CPXH metric table and loose cover")))
    (EVIDENCE_DIR/"comparison.html").write_text(
        '<!doctype html><meta charset="utf-8"><title>CPX2800H</title>'
        '<style>body{font:17px system-ui;color:#172536}div{display:flex}img{width:49%;object-fit:contain}</style>'
        '<h1>Bransonic CPX2800H</h1>References (left) and reconstruction (right)'+rows,encoding="utf-8")
print("CPX2800H_BUILD_COMPLETE")
