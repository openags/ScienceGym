"""Discovery TGA 5500. Metric static geometry for the 25-position configuration.
Site preparation guide Rev L p.6 constrains the overall envelope only.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "tga_analyzer"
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
ROOT_OBJ = bpy.data.objects.new("TA_DISCOVERY_TGA5500", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "TA Instruments Discovery TGA 5500"
ROOT_OBJ["device_type"] = "tga_analyzer"


groups={}
for name in ["body","furnace","tray","cover","pan"]:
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



brass=make_material("brass",(.86,.66,.32),metallic=.73,roughness=.26)
clear=make_material("tray_cover",(.77,.83,.87),roughness=.15,alpha=.21)
clear.surface_render_method="BLENDED"
clear.diffuse_color=(*clear.diffuse_color[:3],.21)
X,Y=-.19,-.165
U,V=-.062,-.165
t,h,f="tray","cover","furnace"


def rod(name,a,b,r,mat,group):
    d=Vector(b)-Vector(a)
    return cyl(name,r,d.length,(Vector(a)+Vector(b))/2,mat,16,r*.12,
               d.to_track_quat("Z","Y").to_euler(),group=group)


def pipe(name,points,r,mat,group):
    for a,b in zip(points,points[1:]):
        rod(name,a,b,r,mat,group)


# The control unit and the balance column have different heights.
shell(g,"base",(-.243,-.232,-.305),(.246,.249,-.283),black,.007)
loft("scale_base",[(-.295,-.280,.28,-.145,.135),(-.258,-.279,.28,-.145,.135),
                   (-.175,-.257,.28,-.145,.13)],dark,b=.008)
contacts[g].append(make_cbox("scale_base",-.28,-.01,-.28,.28,-.295,-.175))
shell(g,"lift_bed",(-.264,-.249,-.175),(-.024,-.094,-.172),steel)
shell(g,"backplane",(-.263,-.089,-.175),(-.022,.28,.145),dark,.008)
loft("balance_hood",[(.125,-.247,.28,-.143,.131),(.19,-.243,.28,-.143,.127),
                     (.303,-.228,.27,-.143,.115)],navy,b=.011)
shell(g,"top_seam",(-.253,-.224,.301),(-.033,.265,.305),dark,.002,False)
contacts[g].append(make_cbox("hood",-.274,-.012,-.247,.28,.125,.305))
shell(g,"brand_frame",(-.245,-.249,.142),(-.039,-.235,.169),black,.001,False)
shell(g,"brand_bar",(-.243,-.250,.144),(-.041,-.249,.167),steel,.0004,False)
label("brand","TA  |  TGA5500",(-.199,-.2505,.154),.011,dark,group=g)
cx=.135
loft("control_module",[(-.295,-.28,.28,cx,.145),(-.195,-.276,.28,cx,.145),
                       (-.126,-.265,.28,cx,.137),(-.06,-.242,.28,cx,.132),
                       (-.015,-.217,.28,cx,.126),(-.006,-.149,.274,cx,.124)],navy,b=.011)
contacts[g].append(make_cbox("console",-.01,.28,-.28,.28,-.295,-.167))
contacts[g].append(make_cbox("upper_console",.009,.261,-.211,.27,-.167,-.006))
shell(g,"service_recess",(.062,-.176,-.011),(.206,-.126,-.005),black,.002,False)
shell(g,"inset",(.068,-.167,-.008),(.2,-.13,-.0045),steel,.001,False)
loft("copper_fascia",[(z,y,-.172,cx,w) for z,y,w in [
    (-.268,-.278,.069),(-.259,-.279,.086),(-.167,-.28,.103),
    (-.143,-.277,.108),(-.021,-.233,.109)]],copper,b=.005)
shell(g,"medallion",(.107,-.2793,-.243),(.163,-.275,-.231),steel,.002,False)
label("series","DISCOVERY",(cx,-.2794,-.237),.007,black,group=g)
theta=math.atan(.36)
normal=Vector((0,-math.cos(theta),math.sin(theta)))
up=Vector((0,math.sin(theta),math.cos(theta)))
rot=(math.pi/2-theta,0,0)
origin=Vector((cx,-.256,-.082))
box("bezel",(.17,.104,.008),origin,panel,.003,rot=rot,group=g)
face=origin+.0042*normal
box("display",(.154,.085,.0004),face,lcd,.00015,rot=rot,group=g)
label("header","TGA5500",face+.00025*normal+.033*up+Vector((-.055,0,0)),.007,dark,rot,.00004,group=g)

for i in range(25):
    a=i*math.tau/25
    c=face+Vector((.045+.026*math.sin(a),0,0))+(.026*math.cos(a))*up
    cyl("display_index",.0022,.00024,c+.00031*normal,navy,12,.00004,rot,group=g)
for i,text in enumerate(("Autosampler","Front")):
    label("display_text",text,face+.00031*normal+(.008-.021*i)*up+Vector((-.035,0,0)),.008,navy,rot,.00004,group=g)

# Exposed moving furnace. The central opening is kept empty around the hanger.
make_ring("furnace",.012,.049,.116,(X,Y,-.031),navy,64,bevel=.002,group=f)
make_ring("seam",.048,.0492,.001,(X,Y,-.016),dark,64,bevel=.0002,group=f)
make_ring("heat_shield",.012,.048,.003,(X,Y,.0285),black,64,group=f)
make_ring("mouth",.010,.017,.006,(X,Y,.031),brass,48,group=f)
yellow=make_material("hot_surface",(.98,.79,.09),roughness=.43)
pipe("warning",[(X-.009,Y-.049,-.009),(X,Y-.049,.007),(X+.009,Y-.049,-.009),
                (X-.009,Y-.049,-.009)],.0008,yellow,f)
for x in (X-.002,X,X+.002):
    pipe("heat",[(x,Y-.049,-.006),(x-.00045,Y-.049,-.004),(x,Y-.049,-.002)],.00048,yellow,f)
for i in range(44):
    a=math.tau*i/44
    box("vent",(.0016,.023,.00025),(X+.033*math.sin(a),Y-.033*math.cos(a),.0301),
        navy,.0001,rot=(0,0,a),group=f)
for i in [-1,1]:
    y=Y+.0295*i
    contacts[f].append(make_cbox("rim",X-.049,X+.049,y-.0195,y+.0195,-.089,.034))
    x=X+.0295*i
    contacts[f].append(make_cbox("sides",x-.0195,x+.0195,Y-.01,Y+.01,-.089,.034))
shell(f,"lift_link",(-.175,-.151,-.09),(-.158,-.122,-.076),steel)
cyl("lift_rod",.005,.166,(-.161,-.129,-.089),steel,group=g)
pipe("exhaust",[(X-.046,Y,-.016),(-.259,Y,-.016),(-.273,Y,-.024),(-.273,Y,-.052)],.003,steel,f)
rod("outlet",(-.252,Y,-.016),(-.233,Y,-.016),.007,steel,f)
rod("inlet",(-.148,Y,-.016),(-.134,Y,-.016),.006,brass,f)
rod("inlet_joint",(-.135,Y,-.016),(-.135,Y,-.056),.005,steel,f)
for i,txt in enumerate(("AIR COOL","PURGE")):
    x=-.092+.028*i
    cyl("port",.006,.01,(x,-.092,-.069),steel,rot=F,group=g)
    label("port_text",txt,(x,-.09,-.058),.0055,stone,group=g)
pipe("external_line",[(-.135,Y,-.056),(-.135,-.164,-.1),(-.125,-.15,-.129),
     (-.108,-.142,-.133),(-.082,-.124,-.113),(-.064,-.097,-.069)],.00165,black,g)
pipe("air_line",[(X,Y,-.089),(X,Y,-.112),(-.245,-.191,-.118),(-.270,-.231,-.122),
     (-.26,-.243,-.13),(-.202,-.245,-.139),(-.143,-.236,-.137),
     (-.111,-.194,-.128),(-.092,-.137,-.099),(-.092,-.097,-.069)],.0022,dark,g)
for x in (-.135,-.19):
    rod("line_nut",(x,Y,-.048 if x>-.15 else -.094),(x,Y,-.056 if x>-.15 else -.105),.006,steel,f)
# External wire and pan clearance only. No internal weighing components.
cyl("tube",.0034,.022,(X,Y,.114),steel,group=g)
rod("wire",(X,Y,.103),(X,Y,.082),.00055,steel,g)
pipe("hook",[(X,Y,.084),(X,Y,.079),(X+.002,Y,.079),(X+.002,Y,.081)],.00045,steel,g)
# Sealed pan punch location below the hood is indicative only.
cyl("punch_mount",.023,.007,(U-.026,V,.1215),black,group=g)
cyl("punch",.011,.019,(U-.026,V,.1085),steel,group=g)
contacts[g].append(make_cbox("punch",U-.038,U-.014,V-.012,V+.012,.099,.125))
shell(g,"tray_support",(-.09,-.123,.023),(-.021,-.085,.036),dark,.004)
shell(g,"arm",(-.024,-.170,.019),(.029,-.091,.032),dark,.003)
shell(g,"tray_carriage",(.009,-.143,.019),(.044,-.083,.123),navy,.006)
cyl("spindle",.028,.017,(U,V,.0275),dark,group=g)
cyl("holder",.065,.005,(U,V,.0385),navy,64,group=g)
# 25 independent pan positions around a center knob and removable transparent cover.
cyl("base_disc",.055,.002,(U,V,.042),steel,96,.0003,group=t)
plate=cyl("tray",.055,.003,(U,V,.0445),black,96,0,group=t)
wells=[(U+.047*math.sin(i*math.tau/25),V-.047*math.cos(i*math.tau/25),.043) for i in range(25)]
subtract(plate,[(x,y,.0445) for x,y,z in wells],.0051,.012)
for i,(x,y,z) in enumerate(wells):
    label("index",str(i+1),(U+.78*(x-U),V+.78*(y-V),.04602),.0033,stone,
          (0,0,math.tau*i/25),.000035,group=t)
for i in range(3):
    cyl("tray_knob",.014-i*.0005,.005,(U,V,.0485+i*.005),dark,48,.001,group=t)
make_ring("skirt",.059,.061,.026,(U,V,.054),clear,80,bevel=.0004,group=h)
cyl("lid",.061,.002,(U,V,.068),clear,80,.0006,group=h)
rod("cover_grip",(U-.015,V,.071),(U+.015,V,.071),.0025,clear,h)
x,y,z=wells[0]
cyl("pan_base",.0039,.00045,(x,y,z+.000225),steel,40,.00009,group="pan")
make_ring("pan_wall",.00355,.0039,.0033,(x,y,z+.0021),steel,40,bevel=.00007,group="pan")
pipe("bail",[(x-.0038,y,z+.003),(x-.0038,y,z+.009),(x,y,z+.013),
             (x+.0038,y,z+.009),(x+.0038,y,z+.003)],.00025,steel,"pan")
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "ta_discovery_tga5500.glb"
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
        lines = [f"# TA Instruments Discovery TGA 5500 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"tga_analyzer/{fn}",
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



def export_operation_model():
    """Manual on-instrument pan loading, with the carousel and furnace parked."""
    add=ET.SubElement
    def vec(v):
        return " ".join(f"{x:.12g}" for x in v)

    root=ET.Element("mujoco",model="Discovery_TGA5500")
    add(root,"compiler",angle="radian")
    add(root,"option",timestep=".0002",integrator="implicitfast")
    asset=add(root,"asset")
    world=add(root,"worldbody")
    fixed=add(world,"body",name="instrument")
    cover=add(world,"body",name="cover",pos=vec((U,V,.055)))
    add(cover,"freejoint",name="cover_free")
    add(cover,"inertial",mass=".05",pos="0 0 .007",diaginertia=".000075 .000075 .00013")
    # The separate pan is seated at the front well by default.
    x,y,z=wells[0]
    pan=add(world,"body",name="pan",pos=vec((x,y,z)))
    add(pan,"freejoint",name="pan_free")
    add(pan,"inertial",mass=".00020",pos="0 0 .002",diaginertia="1.6e-9 1.6e-9 2e-9")
    response=dict(mass="0",rgba="0 0 0 0",solref=".002 1",friction=".42 .0003 .00001")

    for group,body,offset in [(g,fixed,(0,0,0)),(f,fixed,(0,0,0)),(t,fixed,(0,0,0)),
                              (h,cover,(U,V,.055)),("pan",pan,(x,y,z))]:
        for item in submeshes[group]:
            file=Path(item["obj"])
            add(asset,"mesh",name=file.stem,file=file.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=file.stem,rgba=vec(item["rgba"]),
                pos=vec(-Vector(offset)),mass="0",contype="0",conaffinity="0")
        for i,item in enumerate(contacts[group]):
            add(body,"geom",name=f"{group}_{i}",type="box",size=vec(item["half_size"]),
                pos=vec(item["pos"]),**response)

    def disc(body,name,pos,radius,height):
        add(body,"geom",name=name,type="cylinder",pos=vec(pos),size=vec((radius,height/2)),**response)

    def capsule(body,name,p,q,radius):
        add(body,"geom",name=name,type="capsule",fromto=vec((*p,*q)),size=str(radius),**response)

    def prism(name,points,z0,z1):
        vertices=[v for level in (z0,z1) for px,py in points for v in (px,py,level)]
        add(asset,"mesh",name=name,vertex=vec(vertices))

    def repeat(body,name,n,pos):
        for i in range(n):
            add(body,"geom",name=f"{name}_{i}",type="mesh",mesh=name,
                pos=vec(pos),euler=vec((0,0,math.tau*i/n)),**response)

    # Separate lid roof and hollow skirt allow the actual cover to lift clear
    # of the knob and bails before withdrawal through the front opening.
    disc(cover,"lid",(0,0,.013),.061,.002)
    capsule(cover,"grip",(-.015,0,.016),(.015,0,.016),.0025)
    for body,name,n,inner,outer,z0,z1 in [
            (cover,"skirt",24,.059,.061,-.014,.012),
            (pan,"wall",12,.00355,.0039,.00045,.00375)]:
        angle=math.pi/n
        prism(name,[(r,sign*r*math.tan(angle)) for r in (inner,outer*math.cos(angle))
                    for sign in (-1,1)],z0,z1)
        repeat(body,name,n,(0,0,0))
    disc(pan,"pan_base",(0,0,.000225),.0039,.00045)
    wire=[(-.0038,0,.003),(-.0038,0,.009),(0,0,.013),(.0038,0,.009),(.0038,0,.003)]
    for i,(p,q) in enumerate(zip(wire,wire[1:])):
        capsule(pan,f"bail_{i}",p,q,.00025)

    disc(fixed,"spindle",(U,V,.0275),.028,.017)
    disc(fixed,"holder",(U,V,.0385),.065,.005)
    disc(fixed,"well_floor",(U,V,.042),.055,.002)
    disc(fixed,"tray_core",(U,V,.0445),.040,.003)
    disc(fixed,"knob",(U,V,.0535),.014,.015)
    # Split one 14.4-degree sector around its pan hole; replicate around the
    # disk. A single convex tray mesh would block all 25 pockets.
    slope=math.tan(math.pi/25)
    profile=[(.040,0.)]+[(.047-.0051*math.cos(i*math.pi/6),.0051*math.sin(i*math.pi/6))
                         for i in range(7)]+[(.055*math.cos(math.pi/25),0.)]
    for i,((r0,w0),(r1,w1)) in enumerate(zip(profile,profile[1:])):
        for side in (-1,1):
            name=f"rim_{i}_{side}"
            prism(name,[(side*w0,-r0),(side*slope*r0,-r0),
                        (side*slope*r1,-r1),(side*w1,-r1)],0,.003)
            repeat(fixed,name,25,(U,V,.043))
    for i,pos in enumerate(wells):
        add(fixed,"site",name=f"well_{i}",pos=vec(pos),size=".0005",rgba="0 0 0 0")
    for body,name,pos in [(pan,"bail_top",(0,0,.013)),(cover,"cover_grip",(0,0,.016))]:
        add(body,"site",name=name,pos=vec(pos),size=".0005",rgba="0 0 0 0")
    capsule(fixed,"hanger",(X,Y,.079),(X,Y,.103),.00055)
    disc(fixed,"hanger_tube",(X,Y,.114),.0034,.022)
    add(fixed,"geom",name="display",type="box",pos=vec(face),size=".077 .0425 .0002",
        euler=vec(rot),**response)
    path=HUB_EXPORT_DIR/"tga_analyzer.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8")
    return dict(mjcf=path.name,cover_joint="cover_free",cover_site="cover_grip",
                pan_joint="pan_free",pan_site="bail_top",support_site="well_0",
                tray_sites=[f"well_{i}" for i in range(25)],
                initial_state="covered_pan_in_front_well_furnace_lowered",
                scope="Cold loading only. Carousel fixed at installed index. No punch, heating or weighing.")


contract={
    "schema":"sciencegym.tga.articulation.v1","device_type":"tga_analyzer",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.56,.56,.61],
    "dimension_scope":"Main instrument only. External heat exchanger excluded. TA TGA55XX Rev L p.6.",
    "dimension_status":"official_envelope_only",
    "estimated_features":"Cover and tray clearances, pan and bail, furnace mouth, travel, panel profiles",
    "manual_source":"assets/ta_discovery_tga5500_v1/equipment_research.json",
    "static_submeshes":submeshes[g]+submeshes[t]+submeshes[f],
    "removable_submeshes":{"pan":submeshes["pan"],"cover":submeshes[h]},
    "door_mechanism":None,"sample_port_local_m":wells[0],
    "collision_boxes_by_group_local":contacts,
    "touch_surface":{"center_m":list(face+.0002*normal),"normal":list(normal),"width_height_m":[.154,.085]},
    "cylinder_contacts_m":{"tray":[[U,V,.042,.055,.002],[U,V,.0535,.014,.015]],
        "cover":[[U,V,.068,.061,.002]],"pan":[[x,y,z+.000225,.0039,.00045]],
        "body":[[U,V,.0385,.065,.005],[X,Y,.102,.0034,.046]]},
    "cylinder_format":"x y z radius full_height",
    "annulus_contacts_m":{"cover":[[U,V,.054,.059,.061,.026]],"pan":[[x,y,z+.0021,.00355,.0039,.0033]]},
    "annulus_format":"x y z inner_radius outer_radius full_height",
    "tray_seats_m":wells,"occupied_zero_based":{"pan":0},
    "hanger_pan_base_m":[X,Y,.066],"furnace_vertical_travel_m":.091,
    "operation_model":export_operation_model()}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("ta_discovery_tga5500_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-.54,-3,.64),(0,0,0),1.02)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("open",(0,-3,.29),(0,0,0),.937)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"ta_discovery_tga5500.blend"),compress=True)
for obj in parts[h]:
    obj.hide_render=True
render("tray",(.03,-1,.32),(U,V,.057),.169)
for obj in parts[h]:
    obj.hide_render=False
groups[f].location.z=contract["furnace_vertical_travel_m"]
for token in ("air_line","external_line"):
    for obj in parts[g]:
        if obj.name.startswith(token):
            obj.hide_render=True
render("closed",(-.64,-3,.34),(-.14,-.16,.029),.458)
