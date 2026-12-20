"""Agilent 8890 + 5977C with optional 7693A G4513A standalone injector.
Individual envelopes from site preparation guides. Local dimensions estimated.
Free capped vial in parked standalone injector. Oven fixed closed in operation.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "gc_ms"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.450
HINGES={"oven":(-.142,-.269,-.238)}
X,Y=-.061,-.124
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
ROOT_OBJ = bpy.data.objects.new("AGILENT_8890_5977C", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Agilent 8890 GC and 5977C MSD, optional G4513A"
ROOT_OBJ["device_type"] = "gc_ms"


groups={}
for name in ["gc","ms","als","oven","turret","vial"]:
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
            round((x0 + x1) * 0.5 * NORM_SCALE, 4),
            round((y0 + y1) * 0.5 * NORM_SCALE, 4),
            round((z0 + z1) * 0.5 * NORM_SCALE, 4),
        ],
        "half_size": [
            round((x1 - x0) * 0.5 * NORM_SCALE, 4),
            round((y1 - y0) * 0.5 * NORM_SCALE, 4),
            round((z1 - z0) * 0.5 * NORM_SCALE, 4),
        ],
    }




ivory=make_material("porcelain",(.89,.90,.91),roughness=.45)
stone=make_material("side",(.74,.75,.77),roughness=.51)
dark=make_material("graphite",(.17,.19,.23),roughness=.48)
black=make_material("black",(.06,.08,.108),roughness=.55)
steel=make_material("steel",(.69,.71,.74),metallic=.72,roughness=.34)
blue=make_material("mark",(.11,.48,.74),roughness=.47)
green=make_material("status",(.59,.76,.22),roughness=.36)
power=make_material("power_switch",(.51,.56,.58),roughness=.39)
smoke=make_material("smart_cover",(.108,.111,.133),roughness=.27,alpha=.60)
glass=make_material("ms_window",(.04,.106,.15),roughness=.23,alpha=.72)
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



screen=make_material("screen",(.11,.13,.16),roughness=.22)
well=make_material("well_plate",(.36,.38,.43),metallic=.31,roughness=.34)
release=make_material("oven_release",(.12,.135,.165),roughness=.47)
navy=make_material("dark_blue",(.14,.18,.22),roughness=.4)
controls={}


def brand(group,x,y,z,caption):
    box("logo",(.056,.0006,.014),(x,y,z),blue,.0004,group=group)
    label("Agilent","Agilent",(x+.006,y-.0005,z),.006,ivory,extrude=.00005,group=group)
    for j in range(8):
        box("star",(.0004,.0003,.011),(x-.012,y-.00045,z),ivory,rot=(0,j*math.pi/8,0),group=group)
    label("nameplate",caption,(x+.058,y-.0003,z),.006,dark,extrude=.00005,group=group)


def main_switch(group,x):
    box("recess",(.057,.002,.010),(x,-.267,-.434),stone,group=group)
    shell(group,"main_switch",(x-.013,-.269,-.438),(x+.013,-.268,-.430),power,.0002)
    controls[group+"_power"]=[x,-.269,-.434]


# G7077-90046 fig.1. Left-hand MSD. Fixed service window and lower vent.
g="ms"
shell(g,"base",(-.445,-.266,-.450),(-.145,.270,-.419),ivory,.002)
shell(g,"case",(-.445,-.247,-.420),(-.145,.270,-.040),stone,.005)
shell(g,"top",(-.445,-.269,-.071),(-.145,-.247,-.040),ivory)
shell(g,"left_upper",(-.445,-.269,-.212),(-.338,-.247,-.041),ivory)
shell(g,"left_lower",(-.445,-.270,-.420),(-.338,-.247,-.215),ivory)
shell(g,"upper_view",(-.336,-.270,-.194),(-.146,-.266,-.071),glass)
box("backing",(.188,.004,.118),(-.241,-.251,-.133),dark,group=g)
shell(g,"bezel",(-.336,-.269,-.212),(-.146,-.247,-.194),ivory)
label("panel","Mass Selective Detector",(-.279,-.2693,-.203),.006,dark,group=g,extrude=.0001)
shell(g,"vent_base",(-.336,-.266,-.420),(-.146,-.247,-.215),carbon)
for i in range(28):
    box("louvre",(.187,.005,.0055),(-.241,-.2675,-.416+i*.0073),ivory,.001,group=g)
box("case_grip",(.003,.061,.035),(-.4435,-.076,-.082),black,group=g)
brand(g,-.401,-.2693,-.054,"5977C GC/MSD")
main_switch(g,-.369)
box("status",(.013,.002,.004),(-.330,-.267,-.433),green,group=g,role="indicator")

# 8890 front, G3540-90014 pp.12,18. Upper touch interface has no invented UI.
g="gc"
shell(g,"plinth",(-.145,-.266,-.450),(.445,.270,-.418),ivory,.003)
shell(g,"base_plate",(-.145,-.226,-.418),(.445,.270,-.391),stone)
shell(g,"rear",(-.145,.118,-.391),(.445,.270,-.067),stone)
shell(g,"left_jamb",(-.145,-.226,-.391),(-.109,.118,-.067),stone)
shell(g,"right_jamb",(.257,-.226,-.391),(.445,.118,-.067),stone)
shell(g,"ceiling",(-.109,-.226,-.093),(.257,.118,-.067),stone)
shell(g,"electronics",(.295,-.264,-.416),(.445,-.226,-.066),ivory)
shell(g,"detector_cover",(.023,-.222,-.066),(.445,.270,-.010),ivory,.004)
shell(g,"inlet_plate",(-.145,-.225,-.067),(.023,.270,-.060),carbon)
shell(g,"touch_frame",(.254,-.269,-.066),(.445,-.224,.050),dark,.005)
shell(g,"touch_surface",(.269,-.270,-.049),(.430,-.269,.032),screen,.0002)
box("status",(.040,.001,.005),(.420,-.2642,-.095),green,group=g,role="indicator")
shell(g,"smart_id_cover",(.296,-.268,-.220),(.445,-.265,-.119),smoke)
for x in (.348,.394):
    for j in range(3):
        box("column_key",(.014,.001,.006),(x,-.2643,-.139-j*.021),black,group=g)
box("slot",(.012,.001,.005),(.371,-.2643,-.204),black,group=g)
box("serial",(.058,.001,.011),(.397,-.266,-.433),stone,group=g)
main_switch(g,-.088)
# Only lower half of the disk is visible beneath the opaque oven door.
cyl("door_release",.024,.004,(.238,-.266,-.417),release,64,rot=F,group=g)
contacts[g].append(make_cbox("release",.222,.254,-.268,-.264,-.434,-.420))
controls["door_release"]=[.238,-.268,-.429]
# Heat shield, fan guard and column support are visual references only.
box("oven_back",(.363,.003,.294),(.074,.119,-.242),steel,group=g)
for radius in (.038,.063,.087,.111):
    make_ring("guard",radius-.002,radius,.004,(.074,.112,-.242),dark,60,rot=F,group=g)
for j in range(6):
    box("guard_strut",(.003,.005,.222),(.074,.109,-.242),carbon,rot=(0,j*math.pi/6,0),group=g)
g="oven"
shell(g,"opaque_door",(-.143,-.269,-.416),(.292,-.229,-.069),ivory,.004)
box("inside",(.339,.003,.273),(.073,-.2275,-.241),stone,.001,group=g)
brand(g,-.108,-.2693,-.088,"8890 GC System")
for z in (-.388,-.108):
    cyl("pin",.005,.024,(-.138,-.263,z),steel,group=g)
    box("hinge",(.002,.043,.024),(-.144,-.2475,z),steel,.0004,group="gc")

# Optional standalone G4513A. No G4514A transfer tray.
g="als"
shell(g,"pedestal",(X-.042,Y-.04,-.060),(X+.042,Y+.04,-.023),dark)
shell(g,"spine",(X+.017,Y+.031,.039),(X+.063,Y+.0825,.446),navy,.004)
shell(g,"lower_tower",(X-.039,Y+.019,.038),(X+.022,Y+.080,.244),stone)
shell(g,"injector",(X-.080,Y-.034,.183),(X+.021,Y+.077,.450),ivory,.015)
shell(g,"injector_window",(X+.022,Y+.026,.064),(X+.063,Y+.031,.442),smoke,.001)
box("tower_trim",(.038,.002,.253),(X-.039,Y-.034,.311),stone,group=g)
for z in (.210,.216,.222,.228):
    cyl("indicator",.0014,.001,(X-.038,Y-.035,z),dark,rot=F,group=g,role="indicator")
for i in range(8):
    box("mark",(.0006,.001,.022),(X-.041,Y-.035,.409),blue,rot=(0,i*math.pi/8,0),group=g)
cyl("central_shaft",.024,.102,(X,Y,.029),dark,48,group=g)
# No fluidic or powered syringe, hinge force, or interlock behavior.

# Open-sector indexer. G4513-90010 Fig.53 labels 1–16, W, B, A clockwise.
def sector(name,z0,z1,mat):
    outline=[(X,Y)]
    for j in range(155):
        t=math.radians(26+2*j)
        outline.append((X+.0825*math.sin(t),Y+.0825*math.cos(t)))
    count=len(outline)
    vertices=[(x,y,z) for z in (z0,z1) for x,y in outline]
    faces=[list(range(count)),list(reversed(range(count,2*count)))]
    faces.extend((j,j+count,count+(j+1)%count,(j+1)%count) for j in range(count))
    mesh=bpy.data.meshes.new(name+"_mesh")
    mesh.from_pydata(vertices,[],faces)
    mesh.update()
    ob=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(ob)
    return _register_part(ob,name,mat,"turret")


g="turret"
positions={}
for i,slot in enumerate([str(i) for i in range(1,17)]+["W","B","A"]):
    t=math.radians(36+16*i)
    positions[slot]=[round(X+.069*math.sin(t),6),round(Y+.069*math.cos(t),6),-.015]
    label("slot_"+slot,slot,(X+.058*math.sin(t),Y+.058*math.cos(t),.00915),.0045,ivory,rot=(0,0,0),extrude=.00005,group=g)
sector("seat",-.023,-.015,carbon)
plate=sector("open_turret",-.015,.009,well)
subtract(plate,[(x,y,0) for x,y,z in positions.values()],.0078,.040)
cyl("rim",.054,.005,(X,Y,.010),dark,72,group=g)
cyl("hub",.039,.017,(X,Y,.021),carbon,60,group=g)
# Carrier contacts cover the seat and thin inter-well separators.
for j in range(19):
    t=math.radians(36+16*j)
    x,y=X+.069*math.sin(t),Y+.069*math.cos(t)
    contacts[g].append(make_cbox(f"seat{j}",x-.008,x+.008,y-.008,y+.008,-.023,-.015))
    if j<18:
        t+=math.radians(8)
        x,y=X+.069*math.sin(t),Y+.069*math.cos(t)
        contacts[g].append(make_cbox(f"rib{j}",x-.001,x+.001,y-.001,y+.001,-.015,.009))
# G4513-90010 Fig. 44: one dry capped vial in unobstructed position 10.
vial_base = positions["10"]
vial_profile = [
    ("body",.00585,0,.025,glass),
    ("shoulder",.005,.025,.027,glass),
    ("neck",.0041,.027,.029,glass),
    ("cap",.00585,.029,.0335,navy),
]
for key,radius,low,high,material in vial_profile:
    cyl(key,radius,high-low,(*vial_base[:2],vial_base[2]+(low+high)/2),
        material,48,.0001,group="vial")
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "agilent_8890_5977c_gcms.glb"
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
        lines = [f"# Agilent 8890 GC and 5977C MSD, optional G4513A {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"gc_ms/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax



submeshes={}
for name,objs in parts.items():
    submeshes[name],lo,hi=_export_group_objs(objs,name,Vector(vial_base if name=="vial" else HINGES.get(name,(0,0,0))),1.,HUB_EXPORT_DIR)



def export_operation_model():
    """One free vial in the open, stopped standalone turret."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    add = ET.SubElement
    model = ET.Element("mujoco", model="gc_ms")
    add(model,"compiler",angle="radian")
    add(model,"option",timestep=".0002",cone="elliptic",integrator="implicitfast")
    assets = add(model,"asset")
    world = add(model,"worldbody")
    frame = add(world,"body",name="chassis")
    vial = add(world,"body",name="vial",pos=vec(vial_base))
    add(vial,"freejoint",name="vial_free")
    # Nominal 3 g empty vial. Inertia approximated as a uniform cylinder.
    add(vial,"inertial",pos="0 0 .01675",mass=".003",diaginertia="3.062e-7 3.062e-7 5.133e-8")
    style = dict(group="3",rgba="0 0 0 0",friction=".36 .0002 .00001",solref=".002 1")
    for key,radius,low,high,_ in vial_profile:
        add(vial,"geom",name="vial_"+key,type="cylinder",pos=vec((0,0,(low+high)/2)),
            size=vec((radius,(high-low)/2)),**style)
    add(vial,"site",name="cap_grip",pos="0 0 .03125",size=".001",rgba="0 0 0 0")
    for group,items in submeshes.items():
        parent = vial if group=="vial" else frame
        origin = HINGES.get(group,(0,0,0))
        for item in items:
            obj = Path(item["obj"])
            add(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
            add(parent,"geom",type="mesh",mesh=obj.stem,pos=vec(origin),
                density="0",group="2",contype="0",conaffinity="0",rgba=vec(item["rgba"]))
        if group not in ("vial","turret"):
            for i,b in enumerate(contacts[group]):
                pos = [x+y for x,y in zip(b["pos"],origin)]
                add(frame,"geom",name=f"{group}_{i}",type="box",pos=vec(pos),size=vec(b["half_size"]),**style)

    # Reuse a sector of solid material around each well. The central hole is
    # open down to the seat. Only the outside of the parked tower is active.
    def polar(r,deg):
        a = math.radians(deg)
        return r*math.cos(a),r*math.sin(a)

    def prism(name,points,z0,z1):
        add(assets,"mesh",name=name,vertex=vec(v for z in (z0,z1) for x,y in points for v in (x,y,z)))

    # Local +X points radially outwards. Bounds meet at +/-8 degrees.
    half = [(.0825,0),(.0825,4),(.0825,8),(.074,8),(.069,8),(.064,8),(.056,8),(.056,4),(.056,0)]
    outer = [polar(r,t) for r,t in half + [(r,-t) for r,t in half[-2:0:-1]]]
    inner = [(.069+x,y) for x,y in (polar(.0078,22.5*i) for i in range(16))]
    for i in range(16):
        j = (i+1)%16
        prism(f"wall{i}",[outer[i],outer[j],inner[j],inner[i]],-.015,.009)
    prism("seat",[(0,0)]+[polar(.0825,t) for t in range(-8,9,4)],-.023,-.015)
    prism("core",[(0,0)]+[polar(.056,t) for t in range(-8,9,4)],-.015,.009)
    prism("end",[(0,0),polar(.0825,-1),polar(.0825,1)],-.023,.009)
    for i,(slot,pos) in enumerate(positions.items()):
        yaw = math.radians(90-(36+16*i))
        for mesh in ["seat","core"]+[f"wall{k}" for k in range(16)]:
            add(frame,"geom",name=f"{slot}_{mesh}",type="mesh",mesh=mesh,
                pos=vec((X,Y,0)),quat=vec((math.cos(yaw/2),0,0,math.sin(yaw/2))),**style)
        add(frame,"site",name="seat_"+slot,pos=vec(pos),size=".001",rgba="0 0 0 0")
    for yaw in (63,117):
        add(frame,"geom",type="mesh",mesh="end",pos=vec((X,Y,0)),quat=vec((math.cos(math.radians(yaw)/2),0,0,math.sin(math.radians(yaw)/2))),**style)
    for key,radius,z0,z1 in [("rim",.054,.0075,.0125),("hub",.039,.0125,.0295),("shaft",.024,.0295,.080)]:
        add(frame,"geom",name=key,type="cylinder",pos=vec((X,Y,(z0+z1)/2)),
            size=vec((radius,(z1-z0)/2)),**style)
    ET.indent(model)
    ET.ElementTree(model).write(HUB_EXPORT_DIR/"gc_ms.xml",encoding="utf-8")
    return dict(mjcf="gc_ms.xml",vial_joint="vial_free",grip_site="cap_grip",
                support_site="seat_10",target_site="seat_11",sample_port_local_m=positions["11"],
                sample_sites=["seat_"+str(i) for i in range(1,17)],controls={},
                scope="Stationary turret. External vertical vial exchange only. Oven closed.")

contract={
    "schema":"sciencegym.gc_ms.v2","device_type":"gc_ms",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "manual_source":"assets/agilent_8890_5977c_gcms_v1/equipment_research.json",
    "module_wdh_m":{"gc":[.59,.54,.50],"ms":[.30,.54,.41],"als":[.165,.165,.51]},
    "estimated_assembly_dimensions_m":[.89,.54,.90],
    "front_axis":[0,-1,0],"up_axis":[0,0,1],"bottom_z_local_m":Z_BOTTOM,
    "submeshes_by_group":dict(submeshes,housing=submeshes["gc"]),"collision_boxes_by_group_local":contacts,
    "buttons_local_m":controls,"control_outward_normal":[0,-1,0],
    "touchscreen":{"center_m":[.3495,-.270,-.0085],"width_m":.161,"height_m":.081},
    "service_hinge":{"origin_m":HINGES["oven"],"axis":[0,0,-1],"open_rad":math.radians(97)},
    "turret":{"center_m":[X,Y,0],"slots_m":positions,"sample_ids":list(positions)[:16],
              "auxiliary":["W","B","A"],"pose":"fixed_index"},
    "real_dimensions_m":[.89,.54,.90],"normalized_size_m":[.89,.54,.90],
    "static_submeshes":[item for name,items in submeshes.items() if name!="vial" for item in items],
    "sample_port_local_m":positions["11"], "operation_model":export_operation_model(),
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
    scene.render.filepath=str(EVIDENCE_DIR / ("agilent_8890_5977c_gcms_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-1.16,-3,.37),(0,0,0),1.21)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(0,-3,.01),(0,0,0),1.064)
render("turret",(-.122,-.60,.682),(X,Y,.037),.262)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"agilent_8890_5977c_gcms.blend"),compress=True)
groups["oven"].rotation_euler.z=-math.radians(97)
render("open",(1.4,-3,.77),(0,-.205,-.061),1.269)
