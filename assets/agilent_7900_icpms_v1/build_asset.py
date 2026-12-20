"""Agilent 7900 ICP-MS. G8400-90020 fig.2 and 5991-3719EN (2020).
Closed covers. No autosampler, plasma, chemistry or internal ion optics.
"""
from __future__ import annotations
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "icp_ms"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.3275
HINGES={}
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 18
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
scene.cycles.transparent_max_bounces = 8

scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"

scene.view_settings.view_transform = "Standard"
try:
    scene.view_settings.look = "None"
except Exception:
    pass
scene.view_settings.exposure = -2.33

world = bpy.data.worlds.new("StudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.58, 0.63, 0.68, 1.0)
bg.inputs[1].default_value = 0.66


# ---------------------------------------------------------------------------
# Materials Registry (Blender PBR + MuJoCo sRGB export metadata)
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
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    bump_strength: float = 0.0,
    bump_scale: float = 280.0,
    anisotropic_bump: bool = False,
    alpha: float = 1.0,
    ior: float = 1.48,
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
    bsdf.inputs["IOR"].default_value = ior
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = alpha
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.09
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    if bump_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if anisotropic_bump:
            mp.inputs["Scale"].default_value = (1.0, 14.0, 1.0)
        tex = nt.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = bump_scale
        tex.inputs["Detail"].default_value = 4.0
        bmp = nt.nodes.new("ShaderNodeBump")
        bmp.inputs["Strength"].default_value = bump_strength
        bmp.inputs["Distance"].default_value = 0.00012
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Fac"], bmp.inputs["Height"])
        nt.links.new(bmp.outputs["Normal"], bsdf.inputs["Normal"])

    MAT_META[name] = {
        "rgba": [round(srgb[0], 4), round(srgb[1], 4), round(srgb[2], 4), round(alpha, 4)],
        "specular": round(min(0.92, 0.24 + 0.55 * metallic + 0.20 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat

# ---------------------------------------------------------------------------
# Hierarchy & Clean Procedural Mesh Builders (Blender 5.3 Safe)
# ---------------------------------------------------------------------------
ROOT_OBJ = bpy.data.objects.new("AGILENT_7900", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Agilent 7900 ICP-MS G8403A"
ROOT_OBJ["device_type"] = "icp_ms"


groups={}
for name in ["body","collar","rear","pump","tray","lines","cup"]:
    groups[name]=bpy.data.objects.new(name,None)
    groups[name].parent=ROOT_OBJ
    scene.collection.objects.link(groups[name])
    groups[name].location=HINGES.get(name,(0,0,0))
parts={name:[] for name in groups}
contacts={name:[] for name in groups}



def _register_part(obj,name,mat,group="static",role="structural"):
    obj.name=name
    if len(obj.data.materials)==0:
        obj.data.materials.append(mat)
    else:
        obj.data.materials[0]=mat
    obj["role"]=role
    obj["part_group"]=group
    obj.parent=groups[group]
    parts[group].append(obj)
    return obj


def _to_group_loc(pos,group):
    return Vector(pos)-Vector(HINGES.get(group,(0,0,0)))


def add_bevel_and_wn(obj: bpy.types.Object, width: float, segments: int = 3, angle_deg: float = 28.0) -> None:
    if width <= 0.0:
        return
    for p in obj.data.polygons:
        p.use_smooth = True
    bev = obj.modifiers.new("Bevel", "BEVEL")
    bev.width = width
    bev.segments = segments
    bev.limit_method = "ANGLE"
    bev.angle_limit = math.radians(angle_deg)
    bev.use_clamp_overlap = True
    wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    wn.keep_sharp = False


def make_box(
    name: str,
    size: tuple[float, float, float],
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    bevel: float = 0.0020,
    segments: int = 2,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    sx, sy, sz = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((sx, sy, sz)), verts=bm.verts)
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, min(sx, sy, sz) * 0.28)
        if b > 1e-5:
            add_bevel_and_wn(obj, b, segments=segments)
    return _register_part(obj, name, mat, group, role)


def make_cylinder(
    name: str,
    radius: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    verts: int = 28,
    bevel: float = 0.0008,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    radius2: float | None = None,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    r2 = radius if radius2 is None else radius2
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=verts,
        radius1=radius,
        radius2=r2,
        depth=height,
    )
    mesh = bpy.data.meshes.new(name + "_mesh")
    bm.to_mesh(mesh)
    bm.free()
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.72
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, min(radius, r2 if r2 > 1e-4 else radius) * 0.25, height * 0.28)
        if b > 1e-5:
            bev = obj.modifiers.new("Bevel", "BEVEL")
            bev.width = b
            bev.segments = 2
            bev.limit_method = "ANGLE"
            bev.angle_limit = math.radians(35.0)
            bev.use_clamp_overlap = True
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return _register_part(obj, name, mat, group, role)


def make_text_mesh(
    name: str,
    text: str,
    pos: tuple[float, float, float] | Vector,
    size: float,
    mat: bpy.types.Material,
    rot: tuple[float, float, float] = (math.pi / 2.0, 0.0, 0.0),
    extrude: float = 0.00045,
    align_x: str = "CENTER",
    resolution_u: int = 2,
    group: str = "static",
) -> bpy.types.Object:
    font_curve = bpy.data.curves.new(name + "_font", "FONT")
    font_curve.body = text
    font_curve.size = size
    font_curve.extrude = extrude
    font_curve.bevel_depth = 0.00006
    font_curve.bevel_resolution = 1
    font_curve.resolution_u = resolution_u
    font_curve.align_x = align_x
    font_curve.align_y = "CENTER"
    fobj = bpy.data.objects.new(name + "_tmp", font_curve)
    scene.collection.objects.link(fobj)
    fobj.location = _to_group_loc(pos, group)
    fobj.rotation_euler = rot

    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(fobj.evaluated_get(dg))
    bpy.data.objects.remove(fobj, do_unlink=True)
    bpy.data.curves.remove(font_curve, do_unlink=True)

    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    return _register_part(obj, name, mat, group, "identity_label")



def make_ring(
    name: str,
    r_in: float,
    r_out: float,
    height: float,
    pos: tuple[float, float, float] | Vector,
    mat: bpy.types.Material,
    segs: int = 40,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.0006,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    verts = []
    faces = []
    hh = height * 0.5
    for z, r in ((-hh, r_out), (+hh, r_out), (-hh, r_in), (+hh, r_in)):
        for i in range(segs):
            ang = 2.0 * math.pi * i / segs
            verts.append((r * math.cos(ang), r * math.sin(ang), z))
    for i in range(segs):
        j = (i + 1) % segs
        faces.append((i, j, segs + j, segs + i))
        faces.append((2 * segs + j, 2 * segs + i, 3 * segs + i, 3 * segs + j))
        faces.append((segs + i, segs + j, 3 * segs + j, 3 * segs + i))
        faces.append((j, i, 2 * segs + i, 2 * segs + j))

    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for p in mesh.polygons:
        p.use_smooth = abs(p.normal.z) < 0.72
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(pos, group)
    obj.rotation_euler = rot
    if bevel > 0.0:
        b = min(bevel, (r_out - r_in) * 0.22, height * 0.22)
        if b > 1e-5:
            bev = obj.modifiers.new("Bevel", "BEVEL")
            bev.width = b
            bev.segments = 2
            bev.limit_method = "ANGLE"
            bev.angle_limit = math.radians(38.0)
            bev.use_clamp_overlap = True
    return _register_part(obj, name, mat, group, role)




def make_cbox(name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> dict:
    return {
        "name": name,
        "pos": [
            round((x0 + x1) * 0.5 * NORM_SCALE, 6),
            round((y0 + y1) * 0.5 * NORM_SCALE, 6),
            round((z0 + z1) * 0.5 * NORM_SCALE, 6),
        ],
        "half_size": [
            round((x1 - x0) * 0.5 * NORM_SCALE, 6),
            round((y1 - y0) * 0.5 * NORM_SCALE, 6),
            round((z1 - z0) * 0.5 * NORM_SCALE, 6),
        ],
    }




def make_tube_path(
    name: str,
    points: list[tuple[float, float, float]],
    radius: float,
    mat: bpy.types.Material,
    segs: int = 10,
    group: str = "static",
    role: str = "cable",
) -> bpy.types.Object:
    """Swept cylindrical cable/tubing along a 3D polyline with parallel-transport frames."""
    pts = [Vector(p) for p in points]
    for _ in range(2):
        pts = [pts[0]] + [a.lerp(b,t) for a,b in zip(pts,pts[1:]) for t in (.25,.75)] + [pts[-1]]
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, ...]] = []

    tangents: list[Vector] = []
    for idx in range(len(pts)):
        if idx == 0:
            t = (pts[1] - pts[0]).normalized()
        elif idx == len(pts) - 1:
            t = (pts[-1] - pts[-2]).normalized()
        else:
            t = ((pts[idx] - pts[idx - 1]).normalized() + (pts[idx + 1] - pts[idx]).normalized())
            t = t.normalized() if t.length > 1e-8 else (pts[idx + 1] - pts[idx]).normalized()
        tangents.append(t)

    up = Vector((0.0, 0.0, 1.0)) if abs(tangents[0].z) < 0.92 else Vector((1.0, 0.0, 0.0))
    n_vec = tangents[0].cross(up).normalized()
    b_vec = tangents[0].cross(n_vec).normalized()

    for idx, (pt, t) in enumerate(zip(pts, tangents)):
        if idx > 0:
            rot_q = tangents[idx - 1].rotation_difference(t)
            n_vec = (rot_q @ n_vec).normalized()
            b_vec = t.cross(n_vec).normalized()
        for s in range(segs):
            ang = 2.0 * math.pi * s / segs
            offset = (n_vec * math.cos(ang) + b_vec * math.sin(ang)) * radius
            p_w = pt + offset
            verts.append((p_w.x, p_w.y, p_w.z))

    for k in range(len(pts) - 1):
        b0 = k * segs
        b1 = (k + 1) * segs
        for s in range(segs):
            s2 = (s + 1) % segs
            faces.append((b0 + s, b0 + s2, b1 + s2, b1 + s))
    faces.append(tuple(range(segs - 1, -1, -1)))
    end_b = (len(pts) - 1) * segs
    faces.append(tuple(range(end_b, end_b + segs)))

    mesh = bpy.data.meshes.new(name + "_mesh")
    mesh.from_pydata(verts, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for p in mesh.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = _to_group_loc(Vector((0.0, 0.0, 0.0)), group)
    return _register_part(obj, name, mat, group, role)

ivory=make_material("porcelain",(.89,.90,.91),roughness=.45)
stone=make_material("side",(.74,.75,.77),roughness=.51)
dark=make_material("graphite",(.17,.19,.23),roughness=.48)
black=make_material("black",(.06,.08,.108),roughness=.55)
steel=make_material("steel",(.69,.71,.74),metallic=.72,roughness=.34)
blue=make_material("mark",(.11,.48,.74),roughness=.47)
green=make_material("status",(.59,.76,.22),roughness=.36)
power=make_material("power_switch",(.51,.56,.58),roughness=.39)
smoke=make_material("tinted_cover",(.108,.111,.133),roughness=.27,alpha=.89)
glass=make_material("sample_line",(.72,.81,.88),roughness=.23,alpha=.59)
for material in (smoke,glass):
    material.surface_render_method="BLENDED"
    material.diffuse_color=(*material.diffuse_color[:3],MAT_META[material.name]["rgba"][3])
box,cyl,label=make_box,make_cylinder,make_text_mesh
F=(math.pi/2,0,0)


def shell(group,name,lo,hi,mat,b=.0015,contact=True):
    a=Vector(lo)
    bmax=Vector(hi)
    obj=box(name,bmax-a,(a+bmax)/2,mat,b,4,group=group)
    if contact:
        a=_to_group_loc(a,group)
        bmax=_to_group_loc(bmax,group)
        contacts[group].append(make_cbox(name,a.x,bmax.x,a.y,bmax.y,a.z,bmax.z))
    return obj



carbon=make_material("panel",(.304,.307,.325),roughness=.46)
coal=make_material("baffle",(.245,.246,.26),roughness=.5)
brass=make_material("brass",(.75,.64,.44),metallic=.72,roughness=.32)
S=(0,math.pi/2,0)

g="body"
# Reference coordinates in metres. Origin centered on main chassis footprint.
shell(g,"lower_cabinet",(-.365,-.292,-.2975),(.365,.300,.0765),stone,.004)
shell(g,"front",(-.365,-.300,-.297),(.365,-.291,.076),ivory,.002)
shell(g,"side_service",(-.365,-.289,-.292),(-.362,-.006,.078),carbon)
shell(g,"rail",(-.365,-.295,-.307),(.365,.296,-.2975),stone,.002)
shell(g,"left_base",(-.365,-.299,Z_BOTTOM),(-.041,.298,-.307),ivory)
shell(g,"right_base",(.283,-.299,Z_BOTTOM),(.365,.298,-.307),ivory)
box("recess",(.068,.001,.012),(-.075,-.299,-.312),stone,group=g)
shell(g,"power",(-.086,-.300,-.316),(-.065,-.299,-.308),power,.0005)
box("switch_light",(.004,.0003,.0018),(-.0755,-.29985,-.312),green,group=g,role="indicator")
shell(g,"rear_lid",(-.365,.003,.0765),(.365,.300,.2675),ivory,.004)
box("dark_seam",(.725,.282,.004),(0,-.143,.078),dark,group=g)
# Extrude a curved front profile. Both covers are fixed closed.
def canopy(name,x0,x1,bottom,mat):
    contour=[(.002,bottom),(.002,.2675),(-.264,.2675)]
    for i in range(25):
        t=i/24
        contour.append((-.268-.032*(1-(1-t)**2),.2675-(.2675-bottom)*t))
    size=len(contour)
    verts=[(x,y,z) for x in (x0,x1) for y,z in contour]
    faces=[list(reversed(range(size))),list(range(size,2*size))]
    faces.extend((j,(j+1)%size,size+(j+1)%size,size+j) for j in range(size))
    mesh=bpy.data.meshes.new(name+"_mesh")
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    ob=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(ob)
    add_bevel_and_wn(ob,.003,4)
    _register_part(ob,name,mat,g)
    for j in range(4):
        y,z=contour[3+(j+1)*6]
        contacts[g].append(make_cbox(name+str(j),x0,x1,y,.002,z,contour[3+j*6][1]))


canopy("small_cover",-.365,-.136,.079,smoke)
canopy("large_cover",-.134,.365,.104,ivory)
box("opaque_backing",(.217,.201,.171),(-.25,-.131,.167),dark,group=g)
shell(g,"status_fascia",(-.134,-.299,.078),(.365,-.004,.102),ivory,.001)
box("small_grip",(.125,.004,.022),(-.201,-.298,.091),stone,.002,group=g)
box("brand",(.084,.0005,.024),(-.092,-.2994,.090),blue,group=g)
for i in range(8):
    box("star",(.0004,.0003,.018),(-.091,-.2998,.090),ivory,rot=(0,i*math.pi/8,0),group=g)
label("wordmark","Agilent",(-.068,-.2998,.090),.0085,ivory,extrude=.00005,group=g)
label("model","7900 ICP-MS",(-.021,-.2998,.090),.008,dark,extrude=.00005,group=g)
box("status",(.020,.0006,.005),(.335,-.2995,.090),green,group=g,role="indicator")
for x in (.070,.158):
    box("seam",(.001,.0004,.023),(x,-.2992,.090),dark,group=g)
for i in range(3):
    cyl("fitting",.004,.007,(-.365+.0035,.092+i*.017,.19),steel,rot=S,group=g)

# Main exhaust collar, datum from top view 110 mm from left and 175 mm from rear.
g="collar"
make_ring("exhaust",.072,.075,.060,(-.255,.125,.2975),ivory,80,group=g)
for j in range(4):
    a=j*math.pi/2
    cyl("screw",.0035,.003,(-.255+.0735*math.cos(a),.125+.0735*math.sin(a),.283),steel,
        rot=(0,math.pi/2,a),group=g)
contacts[g].append(make_cbox("collar",-.330,-.180,.05,.20,.2675,.3275))

# External connector projection per table 2 footnote. Ports are visual-only.
g="rear"
shell(g,"connector",(.128,.30,-.262),(.183,.345,-.202),dark)
cyl("strain_relief",.022,.080,(.155,.385,-.232),black,rot=F,group=g)
contacts[g].append(make_cbox("rear_guard",.133,.177,.345,.425,-.254,-.210))
for j in range(18):
    box("vent",(.224,.001,.004),(-.151,.300,-.272+j*.006),dark,group=g)
for j in range(3):
    cyl("union",.007,.021,(.277,.308,-.255+.04*j),steel,rot=F,group=g)

# External introduction housing and peristaltic rotor. No internal plasma geometry.
g="pump"
shell(g,"backing",(-.370,-.296,-.279),(-.365,-.006,.077),carbon)
shell(g,"pump_case",(-.410,-.264,-.092),(-.368,-.175,-.001),coal,.007)
cyl("head",.038,.028,(-.424,-.218,-.047),dark,52,.002,rot=S,group=g)
cyl("rotor",.027,.006,(-.441,-.218,-.047),steel,52,rot=S,group=g)
cyl("hub",.014,.012,(-.449,-.218,-.047),black,36,rot=S,group=g)
for i in range(10):
    a=i*math.pi/5
    cyl("roller",.004,.010,(-.442,-.218+.022*math.cos(a),-.047+.022*math.sin(a)),black,rot=S,group=g)
contacts[g].append(make_cbox("rotor_guard",-.455,-.410,-.256,-.180,-.085,-.009))
for y in (-.24,-.223,-.206):
    cyl("clamp",.005,.025,(-.432,y,-.004),dark,group=g)
    cyl("stud",.003,.004,(-.432,y,.009),steel,group=g)
box("chamber_case",(.071,.144,.072),(-.401,-.174,.057),dark,.006,rot=(.19,0,0),group=g)
cyl("upper_collar",.028,.054,(-.402,-.228,.086),black,40,rot=F,group=g)
cyl("spray_inlet",.020,.023,(-.402,-.260,.094),ivory,40,rot=F,group=g)
cyl("union",.006,.019,(-.402,-.270,.112),steel,group=g)
contacts[g].append(make_cbox("chamber_guard",-.437,-.365,-.272,-.096,.009,.124))

# Separate spill tray. Plan dimensions read from the photo, not the optional ASX.
g="tray"
deck=-.316
shell(g,"tray_floor",(-.501,-.300,Z_BOTTOM),(-.365,.008,deck),coal,.004)
shell(g,"outside",(-.501,-.300,deck),(-.496,.008,-.301),coal)
shell(g,"inside",(-.375,-.300,deck),(-.365,.008,-.284),carbon)
shell(g,"front_lip",(-.496,-.300,deck),(-.375,-.295,-.301),coal)
shell(g,"back_lip",(-.496,.003,deck),(-.375,.008,-.301),coal)

g="lines"
# Two slack service lines. Fixed shape only. Keep the forward tray region free.
make_tube_path("umbilical",[(-.402,-.115,.049),(-.412,-.067,.027),(-.415,-.036,-.026),
    (-.415,-.020,-.102),(-.414,-.014,-.208),(-.416,.032,-.275),(-.396,.082,-.281),
    (-.366,.117,-.256)],.012,black,18,group=g)
make_tube_path("nebulizer_line",[(-.402,-.270,.121),(-.405,-.263,.126),(-.410,-.243,.126),
    (-.431,-.211,.113),(-.449,-.177,.077),(-.448,-.177,.041),(-.432,-.206,.011)],.0016,glass,group=g)
tube_path=[(-.432,-.240,.010),(-.447,-.254,.014),(-.456,-.257,-.004),
    (-.461,-.244,-.038),(-.463,-.223,-.075),(-.466,-.175,-.112),(-.467,-.133,-.148),
    (-.466,-.106,-.184),(-.466,-.101,-.228),(-.466,-.101,-.26)]
make_tube_path("sample_tube",tube_path,.0015,glass,group=g)
cyl("tube_tip",.0017,.015,(-.466,-.101,-.2675),stone,group=g)
# Generic empty labware. No indexed positions or receptacles in this tray.
cup_origin=(-.435,-.225,deck)
target=(-.426,-.154,deck)
cyl("cup_base",.019,.002,(*cup_origin[:2],deck+.001),ivory,48,.00025,group="cup")
make_ring("cup_wall",.0175,.019,.053,(*cup_origin[:2],deck+.0285),ivory,48,bevel=.00018,group="cup")
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "agilent_7900_icpms.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 8B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Pivot Coordinates)
def _export_group_objs(
    objs: list[bpy.types.Object],
    prefix: str,
    origin_shift: Vector,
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
        eval_obj = obj.evaluated_get(dg)
        mesh = eval_obj.to_mesh()
        mesh.calc_loop_triangles()

        mat_w = eval_obj.matrix_world
        mats_list = [m.name if m else "anodized" for m in mesh.materials] or ["anodized"]

        verts_norm: list[tuple[float, float, float]] = []
        for v in mesh.vertices:
            pw = mat_w @ v.co
            pn = (pw - origin_shift) * scale
            verts_norm.append((pn.x, pn.y, pn.z))
            bmin.x = min(bmin.x, pn.x)
            bmin.y = min(bmin.y, pn.y)
            bmin.z = min(bmin.z, pn.z)
            bmax.x = max(bmax.x, pn.x)
            bmax.y = max(bmax.y, pn.y)
            bmax.z = max(bmax.z, pn.z)

        tris_by_mat: dict[str, list[tuple[int, int, int]]] = {}
        for tri in mesh.loop_triangles:
            m_idx = tri.material_index
            m_name = mats_list[m_idx] if 0 <= m_idx < len(mats_list) else mats_list[0]
            i0, i1, i2 = tri.vertices[0], tri.vertices[1], tri.vertices[2]
            p0 = Vector(verts_norm[i0])
            p1 = Vector(verts_norm[i1])
            p2 = Vector(verts_norm[i2])
            if 0.5 * (p1 - p0).cross(p2 - p0).length < 1e-12:
                continue
            tris_by_mat.setdefault(m_name, []).append((i0, i1, i2))

        for m_name, tri_list in tris_by_mat.items():
            if m_name not in buckets:
                buckets[m_name] = {"verts": [], "faces": []}
            b = buckets[m_name]
            local_remap: dict[int, int] = {}
            for i0, i1, i2 in tri_list:
                out_f = []
                for vi in (i0, i1, i2):
                    if vi not in local_remap:
                        local_remap[vi] = len(b["verts"]) + 1
                        b["verts"].append(verts_norm[vi])
                    out_f.append(local_remap[vi])
                b["faces"].append((out_f[0], out_f[1], out_f[2]))

        eval_obj.to_mesh_clear()

    for old_obj in out_dir.glob(f"{prefix}_m*.obj"):
        old_obj.unlink()

    submeshes: list[dict] = []
    for idx, (mname, b) in enumerate(sorted(buckets.items())):
        if not b["faces"]:
            continue
        fn = f"{prefix}_m{idx:02d}.obj"
        fpath = out_dir / fn
        lines = [f"# Agilent 7900 ICP-MS G8403A {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"icp_ms/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax



submeshes={}
for name,objs in parts.items():
    submeshes[name],lo,hi=_export_group_objs(objs,name,Vector(cup_origin if name=="cup" else (0,0,0)),1.,HUB_EXPORT_DIR)


def export_operation_model():
    """Loading the open tray with a loose, dry laboratory vessel."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    add = ET.SubElement
    model = ET.Element("mujoco", model="icp_ms")
    add(model,"compiler",angle="radian")
    add(model,"option",timestep=".0002",cone="elliptic",integrator="implicitfast")
    assets = add(model,"asset")
    world = add(model,"worldbody")
    frame = add(world,"body",name="chassis")
    style = dict(group="3",rgba="0 0 0 0",friction=".42 .0003 .00001",solref=".002 1")
    def ring(body,name,r1,r2,z1,z2,n=24):
        # A repeated convex trapezoid leaves the bore open to physical contact.
        a = math.pi/n
        add(assets,"mesh",name=name,vertex=vec(v for z in (z1,z2)
            for r in (r1,r2) for sign in (-1,1)
            for v in (r*math.cos(a),sign*r*math.sin(a),z)))
        for i in range(n):
            t = a*(i+.5)
            add(body,"geom",name=f"{name}_{i}",type="mesh",mesh=name,
                quat=vec((math.cos(t),0,0,math.sin(t))),**style)

    def cylinder(body,name,r,z1,z2):
        add(body,"geom",name=name,type="cylinder",pos=vec((0,0,(z1+z2)/2)),
            size=vec((r,(z2-z1)/2)),**style)

    def visual(body,items):
        for item in items:
            obj = Path(item["obj"])
            add(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=obj.stem,group="2",density="0",
                contype="0",conaffinity="0",rgba=vec(item["rgba"]))

    def site(body,name,pos):
        add(body,"site",name=name,pos=vec(pos),size=".001",rgba="0 0 0 0")

    for group,items in submeshes.items():
        if group=="cup":
            continue
        visual(frame,items)
        for i,b in enumerate(contacts[group]):
            add(frame,"geom",name=f"{group}_{i}",type="box",pos=vec(b["pos"]),
                size=vec(b["half_size"]),**style)
    for i,(a,b) in enumerate(zip(tube_path,tube_path[1:])):
        add(frame,"geom",name=f"uptake_{i}",type="capsule",size=".0015",
            fromto=vec((*a,*b)),**style)
    add(frame,"geom",name="tip",type="cylinder",size=".0017 .0075",pos="-.466 -.101 -.2675",**style)
    cup = add(world,"body",name="cup",pos=vec(cup_origin))
    add(cup,"freejoint",name="cup_free")
    visual(cup,submeshes["cup"])
    cylinder(cup,"base",.019,0,.002)
    ring(cup,"wall",.0175,.019,.002,.055)
    # The tray and cup are dry. Density approximates unfilled polypropylene.
    for geom in cup.findall("geom"):
        if geom.get("group")=="3":
            geom.set("density","900")
    site(cup,"grip",(0,0,.042))
    site(cup,"mouth",(0,0,.055))
    site(frame,"support",cup_origin)
    site(frame,"target",target)
    ET.indent(model)
    ET.ElementTree(model).write(HUB_EXPORT_DIR/"icp_ms.xml",encoding="utf-8")
    return dict(mjcf="icp_ms.xml",cup_joint="cup_free",grip_site="grip",mouth_site="mouth",
                target_site="target",support_site="support",sample_port_local_m=target,
                controls={},scope="Loose dry cup on the spill tray. Fixed uptake line and pump. No fluid transfer.")

contract={
    "schema":"sciencegym.icp_ms.v2",
    "device_type":"icp_ms",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "manual_source":"assets/agilent_7900_icpms_v1/equipment_research.json",
    "nominal_chassis_dimensions_m":[.730,.600,.595],
    "nominal_chassis_with_duct_and_connector_m":[.730,.725,.655],
    "estimated_assembly_dimensions_m":[.866,.725,.655],
    "front_axis":[0,-1,0],"up_axis":[0,0,1],
    "bottom_z_local_m":Z_BOTTOM,
    "submeshes_by_group":dict(submeshes,housing=submeshes["body"]),
    "collision_boxes_by_group_local":contacts,
    "buttons_local_m":{"main":[-.0755,-.300,-.312]},
    "control_outward_normal":[0,-1,0],
    "tray_rest_m":[-.435,-.225,deck],
    "estimated_sample_tube_tip_m":[-.466,-.101,-.275],
    "real_dimensions_m":[.866,.725,.655],"normalized_size_m":[.866,.725,.655],
    "static_submeshes":[item for name,items in submeshes.items() if name!="cup" for item in items],
    "sample_port_local_m":target,"operation_model":export_operation_model(),
}
(HUB_EXPORT_DIR/"articulation.json").write_text(json.dumps(contract,indent=2)+"\n",encoding="utf8")
# 9. BRIGHT CLEAN STUDIO CYCLORAMA & DUAL-STATE CYCLES RENDERS (960x720)
# ===========================================================================
studio_floor_mat = make_material("studio_sweep_floor", (0.77, 0.79, 0.80), metallic=0.02, roughness=0.56)
bm_fl = bmesh.new()
bmesh.ops.create_cube(bm_fl, size=1.0)
bmesh.ops.scale(bm_fl, vec=Vector((42.0, 42.0, 0.02)), verts=bm_fl.verts)
fl_mesh = bpy.data.meshes.new("studio_floor_mesh")
bm_fl.to_mesh(fl_mesh)
bm_fl.free()
fl_obj = bpy.data.objects.new("StudioFloor", fl_mesh)
scene.collection.objects.link(fl_obj)
fl_obj.location = Vector((0.0, 0.0, Z_BOTTOM - 0.010))
fl_obj.data.materials.append(studio_floor_mat)


def add_area_light(
    name: str,
    pos: tuple[float, float, float],
    target: tuple[float, float, float],
    energy: float,
    size: float,
    color: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.size = size
    ldata.color = color
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj


add_area_light("KeySoftboxFrontLeft", (-1.55, -2.10, 1.85), (0.0, -0.02, 0.02), energy=260.0, size=1.95, color=(1.0, 0.995, 0.98))
add_area_light("RimSoftboxRight", (1.95, -0.75, 1.55), (0.0, -0.02, 0.03), energy=215.0, size=1.55, color=(0.95, 0.98, 1.0))
add_area_light("FillSoftboxRear", (-1.10, 1.85, 1.45), (0.0, 0.0, 0.05), energy=120.0, size=1.80, color=(0.92, 0.96, 1.0))
add_area_light("BayInteriorFill", (-0.10, -1.45, 0.22), (-0.095, -0.10, -0.04), energy=9.0, size=0.65, color=(1.0, 0.995, 0.98))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 52.0
cam_data.clip_start = 0.05
cam_data.clip_end = 60.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj



scene.render.resolution_x=900
scene.render.resolution_y=900
cam_data.type="ORTHO"
def render(name,pos,target,width):
    if "--skip-render" in sys.argv:
        return
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("agilent_7900_icpms_"+name+".png"))
    bpy.ops.render.render(write_still=True)




fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(0,-3,.075),(-.068,0,0),.995)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(-1.17,-3,.62),(-.06,0,0),1.195)
render("tray",(-1.25,-1.40,.223),(-.416,-.173,-.085),.574)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"agilent_7900_icpms.blend"),compress=True)
