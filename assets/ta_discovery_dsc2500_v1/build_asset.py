"""Discovery DSC 2500. Metric static geometry for the 54-position configuration.
Site preparation guide Rev J p.5 constrains the overall envelope only.
"""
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "dsc_calorimeter"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.305
HINGES={}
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
ROOT_OBJ = bpy.data.objects.new("TA_DISCOVERY_DSC2500", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "TA Instruments Discovery DSC 2500"
ROOT_OBJ["device_type"] = "dsc_calorimeter"


groups={}
for name in ["body","head","tray","sample","reference"]:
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



def subtract(target,centres,radius,depth,rot=(0,0,0)):
    bm=bmesh.new()
    from mathutils import Euler, Matrix
    for center in centres:
        matrix=Matrix.Translation(center) @ Euler(rot).to_matrix().to_4x4()
        bmesh.ops.create_cone(bm,cap_ends=True,segments=32,radius1=radius,radius2=radius,
                              depth=depth,matrix=matrix)
    mesh=bpy.data.meshes.new("cutters")
    bm.to_mesh(mesh)
    bm.free()
    obj=bpy.data.objects.new("cutters",mesh)
    scene.collection.objects.link(obj)
    mod=target.modifiers.new("cut","BOOLEAN")
    mod.object=obj
    mod.operation="DIFFERENCE"
    bpy.context.view_layer.objects.active=target
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(obj,do_unlink=True)
    bpy.data.meshes.remove(mesh)




copper=make_material("copper",(.77,.472,.265),metallic=.46,roughness=.38)
panel=make_material("touch_glass",(.08,.095,.12),coat=.4,roughness=.18)
navy=make_material("navy",(.225,.26,.31),roughness=.4)
lcd=make_material("touch_face",(.86,.89,.9),emission_srgb=(.82,.83,.85),emission_strength=.8)
g="body"


def loft(name,sections,mat,group=g,b=.003):
    """Closed sections (height, front, rear, x center, half-width)."""
    v=[]
    f=[(3,2,1,0)]
    for z,y0,y1,x,w in sections:
        k=len(v)
        v.extend([(x-w,y0,z),(x+w,y0,z),(x+w,y1,z),(x-w,y1,z)])
        if k:
            for i in range(4):
                j=(i+1)%4
                f.append((k-4+i,k-4+j,k+j,k+i))
    f.append((k,k+1,k+2,k+3))
    m=bpy.data.meshes.new(name)
    m.from_pydata(v,[],f)
    m.update()
    o=bpy.data.objects.new(name,m)
    scene.collection.objects.link(o)
    _register_part(o,name,mat,group)
    add_bevel_and_wn(o,b,5)
    return o


# The raised center console shares the curved front profile of the cabinet.
shell(g,"base",(-.225,-.211,-.305),(.225,.218,-.281),black,.009)
profile=[(-.289,-.242),(-.25,-.241),(-.19,-.242),(-.143,-.245),
         (-.12,-.243),(-.09,-.238),(-.06,-.230),(-.03,-.218),(.005,-.200)]
loft("curved_housing",[(z,y,.253382,0,.263) for z,y in profile],dark,b=.008)
for (z,y),(h,u) in zip(profile,profile[1:]):
    contacts[g].append(make_cbox("shell",-.263,.263,min(y,u),.253382,z,h))
for sign in (-1,1):
    x=sign*.2605
    loft("side_cap",[(z,y+.008,.248,x,.004) for z,y in profile],navy,b=.003)
    for i in range(-9,10):
        a=i*.118
        box("vent",(.0006,.0045,.033),(sign*.2647,.043+.084*math.sin(a),.004-.084*math.cos(a)),
            black,.0002,rot=(a,0,0),group=g)
    cyl("fan_center",.060,.001,(sign*.2644,.043,-.06),dark,rot=(0,math.pi/2,0),group=g)
shell(g,"name_strip",(-.225,-.247,-.153),(.035,-.24,-.124),steel,.003,False)
label("brand","TA  |  DSC2500",(-.15,-.2475,-.138),.016,dark,group=g)
cx=.128
loft("bronze_fascia",[(z,y,-.171,cx,w) for z,y,w in [
    (-.263,-.248,.081),(-.207,-.249,.089),(-.152,-.255,.103),
    (-.129,-.254,.108),(-.100,-.247,.11),(-.05,-.229,.11),(.015,-.206,.11)]],copper,b=.006)
contacts[g].append(make_cbox("lower_console",.025,.231,-.255,-.187,-.263,-.135))
shell(g,"medallion",(.100,-.251,-.251),(.156,-.247,-.239),steel,.002,False)
label("series","DISCOVERY",(cx,-.2515,-.245),.007,black,group=g)
theta=math.atan(.36)
normal=Vector((0,-math.cos(theta),math.sin(theta)))
up=Vector((0,math.sin(theta),math.cos(theta)))
rot=(math.pi/2-theta,0,0)
origin=Vector((cx,-.236,-.063))
box("bezel",(.17,.104,.008),origin,panel,.003,rot=rot,group=g)
face=origin+.0042*normal
box("display",(.154,.085,.0004),face,lcd,.00015,rot=rot,group=g)
label("header","DSC2500",face+.00025*normal+.033*up+Vector((-.055,0,0)),.007,dark,rot,.00004,group=g)
for r in range(6):
    for c in range(9):
        xy=face+Vector((.007+.007*c,0,0))+(.018-.008*r)*up
        cyl("tray_map",.0022,.00025,xy+.00031*normal,navy,12,.00004,rot,group=g)
for i,t in enumerate(("Sample","Reference")):
    label("display_text",t,face+.00031*normal+(.008-.021*i)*up+Vector((-.038,0,0)),.008,navy,rot,.00004,group=g)


# Open top deck with annular cell rim and separate removable pan tray.
X,Y=-.121,-.070
for name,x0,x1,y0,y1 in [
    ("left",-.254,-.181,-.20,.245),("front",-.181,-.061,-.20,-.13),
    ("rear",-.181,-.061,-.01,.245),("bridge",-.061,.050,-.20,.245),
    ("apron",.05,.219,-.20,-.128),("back",.05,.219,-.012,.245),
    ("right",.219,.254,-.20,.245)]:
    shell(g,name,(x0,y0,.005),(x1,y1,.014),dark)
surround=shell(g,"cell_surround",(-.181,-.13,.005),(-.061,-.01,.014),dark,0,False)
subtract(surround,[(X,Y,.010)],.052,.04)
make_ring("cell_vent",.042,.052,.009,(X,Y,.0095),steel,88,group=g)
for i in range(64):
    a=i*math.pi/32
    box("radial_slot",(.0026,.006,.0005),(X+.047*math.sin(a),Y-.047*math.cos(a),.014),
        black,.0002,rot=(0,0,a),group=g)
make_ring("collar",.016,.042,.011,(X,Y,.0105),black,group=g)
make_ring("cell_mouth",.013,.017,.012,(X,Y,.011),steel,group=g)
cyl("floor",.013,.002,(X,Y,.006),ivory,group=g)
seats=[[X+dx,Y,.009] for dx in (-.005,.005)]
for x,y,z in seats:
    cyl("pan_support",.0038,.002,(x,y,z-.001),steel,32,.00015,group=g)
    contacts[g].append(make_cbox("pan_support",x-.0025,x+.0025,y-.0025,y+.0025,z-.002,z))
for dx in (-1,1):
    x=X+.0365*dx
    contacts[g].append(make_cbox("side_rim",x-.0235,x+.0235,Y-.06,Y+.06,.005,.016))
    y=Y+.0365*dx
    contacts[g].append(make_cbox("end_rim",X-.013,X+.013,y-.0235,y+.0235,.005,.016))

t="tray"
shell(t,"tray_base",(.051,-.127,.005),(.218,-.013,.010),steel,.001)
plate=shell(t,"tray_wells",(.061,-.124,.010),(.208,-.016,.0115),black,0,False)
wells=[(.1345+.016*c,Y+.017*r,.010) for r in range(-2,4) for c in range(-4,5)]
wells=[(x,y-.0085,z) for x,y,z in wells]
subtract(plate,[(x,y,z) for x,y,z in wells],.0065,.006)
for c in range(10):
    x=.0625+c*.016
    contacts[t].append(make_cbox("column",x-.0015,x+.0015,-.124,-.016,.010,.0115))
for r in range(7):
    y=-.121+r*.017
    contacts[t].append(make_cbox("row",.061,.208,y-.002,y+.002,.010,.0115))
for name,(x,y,z) in zip(("sample","reference"),wells):
    cyl(name+"_pan",.00325,.0022,(x,y,z+.0011),steel,40,.00015,group=name)
    cyl(name+"_lid",.0034,.0003,(x,y,z+.00235),stone,40,.0001,group=name)


# Rail and integrated XYZ head. Poses are geometric illustrations.
shell(g,"rail",(-.232,.107,.043),(.232,.188,.171),steel,.006)
for sign in (-1,1):
    loft("rail_cheek",[(.014,.112,.181,sign*.219,.028),(.05,.09,.194,sign*.222,.041),
                       (.11,.084,.197,sign*.222,.043),(.179,.093,.19,sign*.222,.038)],navy,b=.009)
    x=sign*.222
    contacts[g].append(make_cbox("rail_cheek",x-.043,x+.043,.084,.197,.014,.179))
h="head"
loft("tower",[(.031,.053,.107,-.046,.052),(.2,.053,.107,-.046,.051),
              (.305,.068,.107,-.046,.039)],dark,h,.009)
contacts[h].append(make_cbox("tower",-.098,.006,.053,.107,.031,.305))
loft("arm",[(.039,-.178,.058,-.046,.053),(.112,-.174,.058,-.046,.049),
            (.154,-.161,.058,-.046,.044),(.165,.03,.058,-.046,.044)],navy,h,.009)
contacts[h].append(make_cbox("arm",-.099,.007,-.178,.058,.039,.165))
loft("autolid_arm",[(.041,-.111,-.026,-.121,.044),(.073,-.105,-.031,-.121,.042),
                    (.088,-.093,-.037,-.121,.033)],dark,h,.009)
contacts[h].append(make_cbox("autolid_arm",-.165,-.077,-.111,-.026,.041,.088))
cyl("AutoLid",.039,.024,(X,Y,.029),steel,64,.004,group=h)
cyl("pickup",.013,.008,(-.046,Y,.035),steel,group=h)
for i in [-1,1]:
    box("jaw",(.002,.005,.007),(-.046+.004*i,Y,.0275),steel,.0003,group=h)
contacts[h].append(make_cbox("pickup",-.059,-.033,Y-.013,Y+.013,.024,.039))
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "ta_discovery_dsc2500.glb"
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
        lines = [f"# TA Instruments Discovery DSC 2500 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"dsc_calorimeter/{fn}",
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
    """Dry pan exchange on a removable tray, autosampler parked over the cell."""
    def vec(values):
        return " ".join(f"{x:.11g}" for x in values)

    root=ET.Element("mujoco",model="discovery_dsc_2500")
    ET.SubElement(root,"option",timestep=".0001",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="cabinet")

    def free(name,pos,mass,inertia):
        body=ET.SubElement(world,"body",name=name,pos=vec(pos))
        ET.SubElement(body,"freejoint",name=name+"_free")
        ET.SubElement(body,"inertial",mass=str(mass),pos="0 0 0",diaginertia=vec(inertia))
        return body

    def contact(body,name,pos,size,kind="box",**kw):
        ET.SubElement(body,"geom",name=name,type=kind,pos=vec(pos),size=vec(size),
                      group="3",rgba="0 0 0 0",solref=".0006 1",
                      solimp=".999 .9999 .00001",friction=".35 .0002 .00001",**kw)

    def visuals(group,body,origin):
        for part in submeshes[group]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          pos=vec(-Vector(origin)),mass="0",contype="0",conaffinity="0",group="2")

    for group in (g,h):
        visuals(group,base,(0,0,0))
        for i,item in enumerate(contacts[group]):
            if item["name"]=="pan_support":
                continue
            contact(base,group+"_"+str(i),item["pos"],item["half_size"])
    contact(base,"closed_autolid",(X,Y,.029),(.039,.012),"cylinder")
    contact(base,"touch_glass",face,(.077,.0425,.0002),
            quat=vec((math.cos(rot[0]/2),math.sin(rot[0]/2),0,0)))

    centre=Vector((.1345,Y,.0075))
    tray=free("tray",centre,.145,(.000166,.00034,.000506))
    visuals(t,tray,centre)
    for i,item in enumerate(contacts[t]):
        contact(tray,item["name"]+"_"+str(i),Vector(item["pos"])-centre,item["half_size"])
    # One diagonal block at each grid junction rounds the four adjoining
    # openings to octagons with a 13 mm minimum width. Trim the perimeter.
    for c in range(10):
        for row in range(7):
            x,y=.016*(c-4.5),.017*(row-3)
            dx=.003 if c in (0,9) else 0.
            dy=.0025 if row in (0,6) else 0.
            a=(.0165-dx-dy)/math.sqrt(2)-.0065
            pos=(x-math.copysign(dx,x),y-math.copysign(dy,y),.00325)
            contact(tray,f"corner_{c}_{row}",pos,(a,a,.00075),
                    quat=".92387953 0 0 .38268343")
    for i,well in enumerate(wells):
        ET.SubElement(tray,"site",name=f"well_{i:02d}",pos=vec(Vector(well)-centre),
                      size=".0003",group="4")
    for name,(x,y,z) in zip(("sample","reference"),wells):
        origin=(x,y,z+.00125)
        pan=free(name,origin,.00005,(1.62e-10,1.62e-10,2.7e-10))
        visuals(name,pan,origin)
        contact(pan,name+"_cup",(0,0,-.00015),(.00325,.0011),"cylinder")
        contact(pan,name+"_lid",(0,0,.0011),(.0034,.00015),"cylinder")
        ET.SubElement(pan,"site",name=name+"_top",pos="0 0 .00125",size=".0003",group="4")
    path=HUB_EXPORT_DIR/"dsc_calorimeter.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,tray_joint="tray_free",pan_joints=["sample_free","reference_free"],
                support_site="well_02",sample_port_local_m=wells[2],insertion_axis=[0,0,-1],
                well_sites=[f"well_{i:02d}" for i in range(len(wells))],
                initial_state="well_00 sample, well_01 reference, other 52 empty. AutoLid closed.")


contract={
    "schema":"sciencegym.dsc.geometry_study.v1","device_type":"dsc_calorimeter",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.53,.51,.61],
    "dimension_scope":"DSC with Autosampler, AutoLid and FACS. TA DSC25XX Rev J p.5.",
    "dimension_status":"official_envelope_only",
    "estimated_features":"Tray pitch and openings, pan and cell seats, head offsets, panel profiles",
    "manual_source":"assets/ta_discovery_dsc2500_v1/equipment_research.json",
    "submeshes_by_group":dict(submeshes,housing=submeshes[g]),"collision_boxes_by_group_local":contacts,
    "cylinder_contacts_m":{"head":[[X,Y,.029,.039,.024]],
                           **{n:[[x,y,z+.00125,.0034,.0025]] for n,(x,y,z) in zip(("sample","reference"),wells)}},
    "cylinder_format":"x y z radius full_height",
    "touch_surface":{"center_m":list(face+.0002*normal),"normal":list(normal),"width_height_m":[.154,.085]},
    "tray_seats_m":wells,"occupied_zero_based":{"sample":0,"reference":1},
    "cell_seats_m":seats,"illustrative_head_offset_m":[.105,0,.018],
    "operation_model":export_operation(),
    "registration_status":"manual_pan_and_tray_loading_only"}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("ta_discovery_dsc2500_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-.9,-3,.82),(0,0,0),1.02)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(-.59,-3,.45),(0,0,0),.985)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"ta_discovery_dsc2500.blend"),compress=True)
render("tray",(.29,-.45,2.4),(.133,Y,.011),.197)
groups["head"].location=contract["illustrative_head_offset_m"]
render("open",(-1,-2,3),(-.024,-.062,.065),.60)
render("cell",(-.19,-.25,2.2),(X,Y,.013),.122)
