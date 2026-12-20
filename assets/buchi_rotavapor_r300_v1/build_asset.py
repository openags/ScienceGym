"""BUCHI Rotavapor R-300 V with B-305. Closed shell and static sample access geometry in metres."""
from __future__ import annotations
import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "rotary_evaporator"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=0
HINGES={"lift":[0,0,0],"sample":[0,0,0]}
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 8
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
ROOT_OBJ = bpy.data.objects.new("BUCHI_ROTAVAPOR_R300", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "BUCHI Rotavapor R-300 V with B-305"
ROOT_OBJ["device_type"] = "rotary_evaporator"


groups={}
for name in ["housing","lift","sample","clip","receiver","fork","jaw"]:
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




ivory=make_material("porcelain",(.89,.90,.91),roughness=.45)
stone=make_material("side",(.74,.75,.77),roughness=.51)
dark=make_material("graphite",(.17,.19,.23),roughness=.48)
black=make_material("black",(.06,.08,.108),roughness=.55)
steel=make_material("steel",(.69,.71,.74),metallic=.72,roughness=.34)
blue=make_material("mark",(.11,.48,.74),roughness=.47)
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







g,h,t="housing","lift","sample"
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("borosilicate",(.76,.86,.94),roughness=.19,alpha=.19)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.19)
panel=make_material("panel",(.187,.192,.23),roughness=.41)

grey=make_material("grey",(.4,.433,.454),metallic=.25,roughness=.39)
brushed=make_material("brushed",(.61,.65,.68),metallic=.74,roughness=.27)
red=make_material("red",(.79,.115,.08))


A=(0,math.pi/2,0)
def mm(v):
    return tuple(x*.001 for x in v)
def B(name,o,s,m,k=g,b=1,contact=True):
    a=Vector(mm(o))
    d=Vector(mm(s))/2
    return shell(k,name,a-d,a+d,m,b*.001,contact)
def C(name,o,r,l,m,k=g,rot=(0,0,0),verts=64,contact=False):
    if contact:
        loc=_to_group_loc(mm(o),k)
        dim=Vector(mm((r,r,l/2)))
        if rot==F:
            dim.y,dim.z=dim.z,dim.y
        elif rot==A:
            dim.x,dim.z=dim.z,dim.x
        contacts[k].append(make_cbox(name,loc.x-dim.x,loc.x+dim.x,loc.y-dim.y,loc.y+dim.y,loc.z-dim.z,loc.z+dim.z))
    return cyl(name,r*.001,l*.001,mm(o),m,verts,min(.00055,l*.00015),rot,group=k)
def R(name,o,ri,ro,l,m,k=g,rot=(0,0,0)):
    return make_ring(name,ri*.001,ro*.001,l*.001,mm(o),m,72,rot,.00025,k)
def L(txt,o,size,m=white,k=g,rot=F):
    return label("mark",txt,mm(o),size*.001,m,rot,extrude=.0001,group=k)

green=make_material("clip",(.13,.57,.349))
def bulb(name,o,r,k):
    bm=bmesh.new()
    bmesh.ops.create_uvsphere(bm,u_segments=48,v_segments=28,radius=r/1000)
    mesh=bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    for face in mesh.polygons:
        face.use_smooth=True
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    obj.location=mm(o)
    _register_part(obj,name,poly,k)
# Lift column and controller base.
B("platform",(0,0,16),(607,429,32),ivory,b=9)
B("column",(-56,145,295),(109,112,526),white,b=8)
B("guide",(-56,86,295),(62,8,514),brushed)
B("carriage",(-56,35,354),(93,102,89),dark,h,b=5)
B("readout",(-226,-157,62),(130,102,60),white,b=9)
B("display",(-226,-157,93),(105,74,2),panel)
L("BUCHI",(-226,-209,62),15,green)
# B-305 with open stainless bath. Dimensions include controller.
X,Y=150,-77
B("bath base",(X,Y,54),(307,275,44),white,b=10)
C("bath floor",(X,Y,78),135,8,brushed,contact=True)
R("jacket",(X,Y,155),124,136,158,white)
R("basin",(X,Y,158),121,124,152,steel)
B("bath control",(X,-203,66),(156,23,51),white,b=5)
B("bath indicator",(131,-213,64),(78,3,25),black)
C("bath dial",(204,-207,66),16,15,dark,g,F,contact=True)
for i in (-1,1):
    for j in range(2):
        x,y=(0,128.5*i) if j else (128.5*i,0)
        w,d=(124,15) if j else (15,124)
        contacts[g].append(make_cbox("bath lip",.001*(X+x-w/2),.001*(X+x+w/2),.001*(Y+y-d/2),.001*(Y+y+d/2),.082,.234))
# Sloping drive axis and detachable evaporating flask, estimated 30 degree tilt.
rot=(0,-math.pi/3,0)
def shaft(s):
    return (X-math.cos(math.pi/6)*s,Y,185+.5*s)
bulb("flask",(X,Y,185),70,t)
R("neck",shaft(105),14,17,76,poly,t,rot)
R("Combi-Clip",shaft(153),17.5,29,20,green,"clip",rot)
C("spindle",shaft(190),31,54,dark,h,rot)
C("drive",shaft(255),66,100,white,h,rot)
box("motor",mm((133,135,105)),mm(shaft(258)),ivory,.011,rot=(0,math.pi/6,0),group=h)
C("return",shaft(345),22,94,poly,h,rot)
B("support",(-83,-17,335),(96,121,65),ivory,h,6)
C("rod",(-170,39,597),7,614,brushed,h)
C("clamp",(-187,-7,659),8,132,steel,h,F)
# Vertical condenser and receiving vessel. No internal cooling coils.
C("condenser",(-211,Y,687),56,456,poly,h)
for z in (473,724,901):
    R("collar",(-211,Y,z),54,59,14,white,h)
C("stopper",(-211,Y,931),23,32,grey,h,contact=True)
C("junction",(-211,Y,406),12,110,poly,h)
C("joint",(-191,Y,381),16,54,poly,h,A)
# BJ35/20. The upper ball is stationary and the socket withdraws downwards.
R("upper flange",(-211,Y,348),10,20.5,6,poly,h)
R("lower flange",(-211,Y,332.5),10,20.5,5,poly,"receiver")
for i in range(5):
    radius=math.sqrt(17.5**2-(13-2*i)**2)
    R("ball",(-211,Y,336+2*i),10,radius,2,poly,h)
    R("socket",(-211,Y,336+2*i),radius+.4,20.5,2,poly,"receiver")
R("receiver neck",(-211,Y,318),10,12,26,poly,"receiver")
bulb("receiver",(-211,Y,244),63,"receiver")
# Two open forks straddle the neck. The left handles squeeze together.
for group,z in (("fork",353),("jaw",328)):
    for sign in (-1,1):
        B("prong",(-216,Y+sign*16,z),(44,6,4),brushed,group,b=.7)
    B("bridge",(-241,Y,z),(7,38,4),brushed,group)
    B("handle",(-271,Y,z),(54,18,4),steel,group)
    B("pivot link",(-244,Y,(z+340)/2),(6,10,13),steel,group)
C("pin",(-244,Y,340),3,15,brushed,"fork",F)

# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "buchi_rotavapor_r300.glb"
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
        lines = [f"# BUCHI Rotavapor R-300 V with B-305 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"rotary_evaporator/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax



submeshes={}
for name,objs in parts.items():
    submeshes[name],lo,hi=_export_group_objs(objs,name,Vector(HINGES.get(name,(0,0,0))),1.,HUB_EXPORT_DIR)



def export_operation():
    """Raised drive, dry glassware, and a removable spring fork."""
    def vec(values):
        return " ".join(f"{x:.10g}" for x in values)

    root=ET.Element("mujoco",model="r300_v_b305")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0001",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    height=.170-.947/2
    base=ET.SubElement(world,"body",name="base",pos="0 0 -.4735")
    lift=ET.SubElement(world,"body",name="raised_drive",pos=vec((0,0,height)))
    clip=ET.SubElement(lift,"body",name="combi_clip")
    ET.SubElement(clip,"joint",name="clip_turn",type="hinge",axis="-.866025404 0 .5",
                  pos=vec(mm(shaft(153))),frictionloss=".08",damping=".012")
    ET.SubElement(clip,"inertial",pos=vec(mm(shaft(153))),mass=".034",
                  diaginertia=".000015 .000011 .000014")
    receiver_pos=(-.211,-.077,.244)
    pivot=(-.244,-.077,.340)
    def placed(origin):
        return vec((origin[0],origin[1],origin[2]+height))

    receiver=ET.SubElement(world,"body",name="receiver",pos=placed(receiver_pos))
    ET.SubElement(receiver,"freejoint",name="receiver_free")
    ET.SubElement(receiver,"inertial",mass=".240",pos="0 0 .012",diaginertia=".00082 .00082 .00056")
    fork=ET.SubElement(world,"body",name="ball_clamp",pos=placed(pivot))
    ET.SubElement(fork,"freejoint",name="clamp_free")
    jaw=ET.SubElement(fork,"body",name="lower_jaw")
    ET.SubElement(jaw,"joint",name="jaw_open",type="hinge",axis="0 1 0",range="0 .18",
                  stiffness="2.2",springref="-.075",damping=".013",solreflimit=".001 1")
    for body in (fork,jaw):
        ET.SubElement(body,"inertial",pos="0 0 .01" if body is fork else "0 0 -.01",
                      mass=".032",diaginertia=".000005 .000034 .000037")

    def contact(body,name,pos,size,kind="box",**kw):
        if size is not None:
            kw["size"]=vec(size)
        ET.SubElement(body,"geom",name=name,type=kind,pos=vec(pos),group="3",rgba="0 0 0 0",
                      friction=".48 .001 .0001",solref=".0006 1",solimp=".999 .9999 .00001",**kw)

    for group,body in ((g,base),(h,lift),(t,lift),("clip",clip),("receiver",receiver),
                       ("fork",fork),("jaw",jaw)):
        offset=Vector(receiver_pos if body is receiver else pivot if body in (fork,jaw) else (0,0,0))
        for part in submeshes[group]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          pos=vec(-offset),mass="0",contype="0",conaffinity="0",group="2")
        for i,item in enumerate(contacts[group]):
            if item["name"] in ("bath lip","bath floor","bath dial","stopper"):
                continue
            key=group+"_"+item["name"].replace(" ","_")+f"_{i}"
            contact(body,key,Vector(item["pos"])-offset,item["half_size"])

    contact(base,"bath_floor",(.150,-.077,.078),(.135,.004),"cylinder")
    for i in range(24):
        a=i*math.tau/24
        contact(base,f"bath_rim_{i}",(.15+.1285*math.cos(a),-.077+.1285*math.sin(a),.158),
                (.0075,.018,.076),quat=vec((math.cos(a/2),0,0,math.sin(a/2))))
    contact(lift,"evaporating_flask",(.15,-.077,.185),(.070,),"sphere")
    for name,s,r,l in (("neck",105,17,76),("spindle",190,31,54),("motor",255,68,110),
                       ("return",345,22,94),("clip_ring",153,29,19)):
        contact(clip if name=="clip_ring" else lift,name,mm(shaft(s)),mm((r,l/2)),
                "cylinder",quat=".866025404 0 -.5 0")
    for name,x,y,z,r,l in (("rod",-170,39,597,7,614),("condenser",-211,Y,687,56,456),
                            ("stopper",-211,Y,931,23,32),("joint_neck",-211,Y,406,12,110),
                            ("upper_flange",-211,Y,348,20.5,6)):
        contact(lift,name,mm((x,y,z)),mm((r,l/2)),"cylinder")
    contact(receiver,"receiver_bulb",(0,0,0),(.063,),"sphere")
    contact(receiver,"receiver_neck",(0,0,.074),(.012,.013),"cylinder")
    contact(receiver,"lower_flange",(0,0,.0885),(.0205,.0025),"cylinder")
    # Faceted ball and socket contact envelope. Keep the approach open
    # from below and leave both flange shoulders exposed to the fork.
    for i in range(16):
        for body,name,inner,outer,z0,z1 in (
            (lift,"ball",(.010,.010),(.0105,.01675),.336,.345),
            (receiver,"socket",(.011,.01725),(.0205,.0205),.091,.101)):
            key=f"{name}_{i}"
            verts=[]
            for z,ri,ro in zip((z0,z1),inner,outer):
                for r in (ri,ro):
                    for j in (i,i+1):
                        a=math.tau*j/16
                        verts.extend((r*math.cos(a),r*math.sin(a),z))
            ET.SubElement(assets,"mesh",name=key,vertex=vec(verts))
            contact(body,key,(-.211,-.077,0) if body is lift else (0,0,0),None,"mesh",mesh=key)
    for body,name,xyz in ((lift,"ball_seat",(-.211,-.077,.345)),
                          (receiver,"socket_face",(0,0,.101)),(receiver,"globe",(0,0,0)),
                          (fork,"upper_grip",(-.04,0,.013)),(jaw,"lower_grip",(-.04,0,-.012)),
                          (clip,"clip_face",mm(shaft(153)))):
        ET.SubElement(body,"site",name=name,pos=vec(xyz),group="4",size=".001")
    path=HUB_EXPORT_DIR/"rotary_evaporator.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,receiver_joint="receiver_free",clamp_joint="clamp_free",
                jaw_joint="jaw_open",clip_joint="clip_turn",handle_sites=["upper_grip","lower_grip","clip_face"],
                support_site="ball_seat",receiver_site="socket_face",sample_port_local_m=[-.211,-.077,.0415],
                insertion_axis=[0,0,1],clamp_removal_axis=[-1,0,0],
                initial_state="BJ35/20 receiver installed, drive parked 170 mm up, rotation stopped",
                scope="Combi-Clip rotation only. SJ29/32 flask fixed. No simulated locking mechanism.")


contract={
    "schema":"sciencegym.buchi_rotavapor_r300.geometry_study.v1","device_type":"rotary_evaporator",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[0.607,0.429,0.947],
    "dimension_scope":"TDS 11595198 p.7, assembly V as modeled in lowered pose. Raised height estimated.",
    "dimension_status":"official_envelope_only",
    "motions":{key:dict(origin_m=[0,0,0],rotation_deg=[0,0,0],translation_m=[0,0,.17])
               for key in (h,t,"clip","receiver","fork","jaw")},
    "bath_dimensions_m":[.307,.275,.202],"lift_range_m":.220,"estimated_motion_m":.170,
    "access_scope":"Raised stationary drive. BJ35/20 receiver and fork removable. SJ29/32 flask remains installed.",
    "manual_source":"assets/buchi_rotavapor_r300_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "operation_model":export_operation(),
    "registration_status":"dry_receiver_loading_only"}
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
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("buchi_rotavapor_r300_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.95,-1.6,.97),(0,0,.448),1.54)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(.95,-1.6,.97),(0,0,.448),1.54)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"buchi_rotavapor_r300.blend"),compress=True)
for key,motion in contract["motions"].items():
    groups[key].location+=Vector(motion["translation_m"])
    groups[key].rotation_euler=tuple(math.radians(x) for x in motion["rotation_deg"])
render("open",(.81,-1.52,.94),(0,0,.53),1.82)
