"""DataPhysics OCA 35, standard table with illustrative E-MD/6 configuration.
Dimensions from DS/OCA 35-1004-1.4/E p.3. No 35L, ETT/VAC or TBU frame.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "contact_angle_goniometer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.275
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
ROOT_OBJ = bpy.data.objects.new("DATAPHYSICS_OCA35", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "DataPhysics OCA 35 with E-MD/6"
ROOT_OBJ["device_type"] = "contact_angle_goniometer"


groups={}
for name in ["body","table","dosing","sample"]:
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




g,t,d="body","table","dosing"
graphite=make_material("graphite_satin",(.23,.24,.246),metallic=.42,roughness=.34)
satin=make_material("anodized",(.82,.822,.803),metallic=.54,roughness=.41)
trim=make_material("accent",(.74,.08,.08))
shine=make_material("diffuser",(.98,.93,.81),emission_srgb=(.99,.95,.8),emission_strength=3)
glass=make_material("syringe_glass",(.74,.82,.88),roughness=.15,alpha=.27)
glass.surface_render_method="BLENDED"
glass.diffuse_color=(*glass.diffuse_color[:3],.27)
optic=make_material("objective",(.056,.094,.132),coat=.75,roughness=.11)
chip=make_material("coupon",(.17,.34,.45),metallic=.56,roughness=.29)
axis=(0,math.pi/2,0)
X=.009
TOP=-.045
TIP=.012
def rod(name,a,b,r,mat,group):
    d=Vector(b)-Vector(a)
    return cyl(name,r,d.length,(Vector(a)+Vector(b))/2,mat,16,r*.12,
               d.to_track_quat("Z","Y").to_euler(),group=group)


def pipe(name,points,r,mat,group):
    for a,b in zip(points,points[1:]):
        rod(name,a,b,r,mat,group)



def bellows(x1,x2):
    shell(g,"boot_core",(x1,-.064,-.19),(x2,.064,-.049),black,.003,False)
    count=round((x2-x1)/.0045)
    for i in range(count):
        x=x1+(i+.5)*(x2-x1)/count
        box("fold",(.0026,.135,.146),(x,0,-.120),graphite,.001,group=g)


# Isolated base. The TBU tilt frame in the brochure photo is an accessory.
for x in (-.266,.266):
    for y in (-.072,.072):
        cyl("leveling_foot",.018,.04,(x,y,-.255),black,32,.002,group=g)
        cyl("adjuster",.01,.009,(x,y,-.232),steel,32,.001,group=g)
shell(g,"longitudinal_bed",(-.31,-.11,-.229),(.31,.11,-.191),satin,.002)
for sign in [-1,1]:
    y=sign*.10905
    box("extrusion_groove",(.617,.0019,.004),(0,y,-.211),graphite,.0004,group=g)
    y=sign*.079
    box("track",(.590,.018,.006),(0,y,-.188),steel,.001,group=g)
for x in (-.303,.303):
    box("endcap",(.014,.219,.041),(x,0,-.2085),dark,.001,group=g)
shell(g,"camera_slider",(-.295,-.092,-.191),(-.121,.092,-.180),black)
shell(g,"camera_tower",(-.228,-.079,-.18),(-.182,.079,-.017),satin,.004)
bellows(-.287,-.227)
bellows(-.182,-.124)
contacts[g].append(make_cbox("camera_bellows",-.287,-.124,-.068,.068,-.18,-.047))
shell(g,"optical_rail",(-.267,-.055,-.026),(-.156,.055,-.018),dark)
shell(g,"camera_body",(-.287,-.020,-.014),(-.225,.020,.026),black,.003)
shell(g,"camera_end",(-.293,-.022,-.016),(-.283,.022,.028),steel,.001,False)
pipe("camera_cable",[(-.293,0,.006),(-.305,0,.001),(-.306,.014,-.015),
    (-.301,.038,-.03),(-.262,.048,-.037),(-.226,.048,-.037)],.0027,black,g)
shell(g,"lens_stand",(-.221,-.025,-.018),(-.181,.025,.029),graphite,.002)
for x0,x1,r,mat in [(-.231,-.207,.017,dark),(-.191,-.147,.021,black),
        (-.147,-.14,.022,graphite),(-.140,-.108,.018,black),(-.108,-.100,.019,dark)]:
    cyl("barrel",r,x1-x0,((x0+x1)/2,0,.006),mat,56,.0007,axis,group=g)
for i in range(13):
    cyl("focus_ring",.0214,.001,(-.172+.0018*i,0,.006),graphite,44,.00025,axis,group=g)
cyl("lens",.015,.0006,(-.0998,0,.006),optic,64,.00015,axis,group=g)
contacts[g].append(make_cbox("lens_shroud",-.185,-.0995,-.022,.022,-.016,.028))
label("mark","dataphysics",(-.205,-.0795,-.057),.007,black,group=g)
box("brand_line",(.038,.0004,.0009),(-.205,-.0794,-.059),trim,.0001,group=g)

# XYZ table. Exposed stage is a separate group, all numerical stroke limits
# are total travel. The parked Z datum and needle lengths are estimated.
shell(g,"x_track",(-.100,-.083,-.191),(.116,.083,-.171),black,.003)
shell(g,"y_track",(-.063,-.097,-.171),(.081,.097,-.151),steel,.002)
shell(g,"stage_lift",(-.048,-.053,-.151),(.066,.053,-.061),satin,.004)
shell(g,"lift_guide",(-.044,-.051,-.064),(.062,.051,-.059),black,.002)
for x in (X-.032,X+.032):
    for y in (-.029,.029):
        cyl("column",.005,.057,(x,y,-.0835),steel,group=t)
shell(t,"plate",(X-.05,-.05,TOP-.010),(X+.05,.05,TOP),graphite,.001)
shell("sample","example_coupon",(X-.015,-.015,TOP),(X+.015,.015,TOP+.002),chip,.0003)

# Illumination and dosing head opposite the camera.
shell(g,"illumination_base",(.134,-.091,-.191),(.288,.091,-.171),dark)
shell(g,"lamp_housing",(.139,-.074,-.171),(.216,.074,.118),graphite,.003)
shell(g,"backlight_bezel",(.13,-.066,-.021),(.139,.066,.052),black)
cyl("illuminator",.024,.004,(.128,0,.006),shine,64,.0007,axis,group=g)
make_ring("illuminator_rim",.024,.028,.005,(.128,0,.006),steel,56,axis,group=g)
for y in (-.073,.073):
    shell(g,"gantry",(.155,y-.006,-.171),(.183,y+.006,.154),black)
    rod("guide_rod",(.151,y,-.155),(.151,y,.157),.004,steel,g)
shell(g,"bridge",(.106,-.082,.121),(.21,.082,.160),black,.002)
shell(d,"head",(-.059,-.079,.148),(.208,.079,.201),satin,.005)
shell(d,"head_undertray",(-.056,-.075,.143),(.11,.075,.148),dark,.001)
shell(d,"head_top",(-.051,-.073,.201),(.202,.073,.203),graphite,.001)
cyl("head_cap",.022,.067,(.096,-.005,.2365),black,48,.002,group=d)
cyl("cap_rim",.024,.005,(.096,-.005,.2725),dark,group=d)
# Six visual channels on the standard chassis. The data sheet does not specify
# exact tip coordinates, channel spacing, or the tube routes.
tips=[]
for i in range(6):
    y=(i-2)*.021
    x=X
    z=TIP if i==2 else TIP+.015
    tips.append([x,y,z])
    cyl("fitting",.007,.031,(x,y,.1275),steel,32,.0006,group=d)
    cyl("luer",.004,.014,(x,y,.105),dark,28,.0004,group=d)
    cyl("needle",.00045,.098-z,(x,y,(.098+z)/2),steel,20,.00006,group=d)
    contacts[d].append(make_cbox("tip_"+str(i),x-.00045,x+.00045,y-.00045,y+.00045,z,.098))
    contacts[d].append(make_cbox("hub_"+str(i),x-.007,x+.007,y-.007,y+.007,.098,.143))
    sy=(i-2.5)*.031
    sx=.25
    shell(g,"drive",(.218,sy-.015,-.172),(.276,sy+.015,-.069),graphite,.002)
    shell(g,"drive_face",(.276,sy-.012,-.162),(.278,sy+.012,-.079),black,.001,False)
    rod("actuator",(sx,sy,-.069),(sx,sy,.026),.004,steel,g)
    cyl("collar",.010,.011,(sx,sy,.023),dark,group=g)
    make_ring("barrel_glass",.0051,.0065,.097,(sx,sy,.077),glass,36,bevel=.0002,group=g)
    cyl("plunger",.0026,.051,(sx,sy,.054),steel,group=g)
    cyl("end",.007,.018,(sx,sy,.1345),steel,group=g)
    cyl("adapter",.004,.014,(sx,sy,.150),dark,group=g)
    contacts[g].append(make_cbox("syringe_"+str(i),sx-.007,sx+.007,sy-.007,sy+.007,-.069,.157))
    route_y=.031+.014*(i-3) if i>=3 else -.040-.014*(2-i)
    pipe("line",[(sx,sy,.157),(sx,sy,.203),(.232,sy,.225),(.191,sy*.85,.233),
        (.122,route_y,.238),(.069,route_y,.247),(.04,y,.263),(.020,y,.265),(.009,y,.255),(.009,y,.203)],.001,stone,d)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "dataphysics_oca35_goniometer.glb"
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
        lines = [f"# DataPhysics OCA 35 with E-MD/6 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"contact_angle_goniometer/{fn}",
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
    """Empty standard table in a fixed loading pose, with exposed tip obstacles."""
    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    root=ET.Element("mujoco",model="oca35_loading")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    base=ET.SubElement(ET.SubElement(root,"worldbody"),"body",name="oca35")
    # The XYZ table and E-MD are software driven. Keep both parked.
    for group in (g,t,d):
        for part in submeshes[group]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(base,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          group="2",contype="0",conaffinity="0",mass="0")
        for i,item in enumerate(contacts[group]):
            key=item["name"]
            name=key if group!=g else f"{key}_{i}"
            kind="cylinder" if key.startswith(("tip_","hub_","syringe_")) else "box"
            half=item["half_size"]
            ET.SubElement(base,"geom",name=name,type=kind,pos=vec(item["pos"]),
                          size=vec(half if kind=="box" else (half[0],half[2])),
                          group="3",rgba="0 0 0 0",friction=".5 .002 .0001",
                          solref=".001 1",solimp=".999 .9999 .00001")
    ET.SubElement(base,"geom",name="dosing_cap",type="cylinder",pos=".096 -.005 .239",
                  size=".024 .036",group="3",rgba="0 0 0 0")
    for idx,(x,y,z) in enumerate(tips):
        ET.SubElement(base,"site",name=f"needle_{idx}",pos=vec((x,y,z)),size=".0002",group="4")
    for name,pos in (("table_center",(X,0,TOP)),("front_edge",(X,-.05,TOP))):
        ET.SubElement(base,"site",name=name,pos=vec(pos),size=".0005",group="4")
    path=HUB_EXPORT_DIR/"contact_angle_goniometer.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,support_site="table_center",support_normal=[0,0,1],
                sample_port_local_m=[X,0,TOP],sample_port_state="empty standard table parked low",
                table_size_m=[.1,.1],entry_side="front",center_tip_site="needle_2",
                estimated_center_clearance_m=TIP-TOP)


contract={
    "schema":"sciencegym.oca.geometry_study.v1","device_type":"contact_angle_goniometer",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.62,.22,.55],
    "dimension_scope":"OCA 35 standard housing, centered standard table. No TBU, ETT/VAC, controller or 35L bed.",
    "dimension_status":"official_nominal_instrument_envelope_only",
    "estimated_features":"Local profiles, support heights, drives, E-MD/6 fit and tip locations, tubing routes",
    "manual_source":"assets/dataphysics_oca35_goniometer_v1/equipment_research.json",
    "submeshes_by_group":dict(submeshes,housing=submeshes[g]),"collision_boxes_by_group_local":contacts,
    "stage_size_m":[.10,.10],"xyz_total_travel_m":[.10,.10,.05],
    "stage_loading_center_m":[X,0,TOP],"illustrative_stage_offset_m":[0,0,.050],
    "tip_positions_m":tips,"coupon_dimensions_m":[.03,.03,.002],
    "operation_model":export_operation(),
    "registration_status":"passive_loading_on_parked_stage_only"}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("dataphysics_oca35_goniometer_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-1.7,-3,1.05),(0,0,0),.91)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("loading",(-2.6,-2.4,1.05),(0,0,0),.93)
render("stage",(-.86,-2.6,.78),(.01,0,.011),.31)
for group in ("sample","table"):
    groups[group].location.z=.05
render("raised",(-.86,-2.6,.78),(.01,0,.011),.31)
for group in ("sample","table"):
    groups[group].location.z=0
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"dataphysics_oca35_goniometer.blend"),compress=True)
