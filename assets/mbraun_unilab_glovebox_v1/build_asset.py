"""MBRAUN UNIlab pro sp 1250. Passive access to the main transfer chamber in metres."""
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "glovebox"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=0
# The 600 mm shell connects to the cabinet through an estimated wall sleeve.
CENTER_Z=1.216
PIVOT_DY,PIVOT_DZ=.104,.201
OPEN_ANGLE=2*math.atan2(PIVOT_DZ,PIVOT_DY)
TRAVEL=.34
HINGES={name:[x,.018+PIVOT_DY,CENTER_Z+PIVOT_DZ]
        for name,x in (("outer_gate",.962),("inner_gate",.212))}
HINGES["tray"]=[.613,.018,CENTER_Z-.117]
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
ROOT_OBJ = bpy.data.objects.new("MBRAUN_UNILAB_GLOVEBOX", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "MBRAUN UNIlab pro sp 1250"
ROOT_OBJ["device_type"] = "glovebox"


groups={}
for name in ["housing","outer_gate","inner_gate","tray","sample"]:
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







g,h,t="housing","outer_gate","sample"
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

# Single-sided cabinet. External purifier below the transfer chamber.
X=-375
for i in (-1,1):
    for j in (-1,1):
        B("stand",(X+i*592,j*359,483),(53,53,868),white,b=4)
        C("foot",(X+i*592,j*359,25),34,50,dark)
    if i<0:
        B("frame",(X+i*646,0,1410),(42,780,985),ivory)
    else:
        # No solid panel behind the inner door. The collars fill the cutout.
        for y0,y1,z0,z1 in [(-390,390,918,1000),(-390,390,1432,1902),
                            (-390,-198,1000,1432),(234,390,1000,1432)]:
            B("side panel",(271,(y0+y1)/2,(z0+z1)/2),(42,y1-y0,z1-z0),ivory)
    B("front flange",(X+i*646,-409,1410),(42,40,985),ivory)
    for j in range(13):
        C("fastener",(X+i*646,-432,971+70*j),6,6,brushed,g,F)
B("cross brace",(X,224,135),(1183,216,44),ivory)
B("floor",(X,0,932),(1339,801,44),ivory)
B("roof",(X,0,1891),(1339,801,74),ivory)
B("rear",(X,399,1404),(1250,18,900),steel)
B("window",(X,-400,1404),(1250,20,900),poly)
B("light bar",(X,-447,1857),(1315,86,126),white)
L("UNIlab",(-906,-491,1861),51,blue)
L("MBRAUN",(116,-491,1861),44,blue)
for i in (-1,1):
    x=X+i*264
    R("glove port",(x,-436,1197),110,135,60,white,g,F)
    R("retainer",(x,-481,1197),93,121,37,black,g,F)
    C("glove cuff",(x,-500,1197),93,37,black,g,F,contact=True)
    B("fold",(x,-531,1171),(124,52,78),black,b=25)
    B("shelf",(-438,285,1438+i*126),(1076,200,10),steel)
B("controller arm",(343,-205,1630),(188,61,57),grey)
B("HMI",(471,-245,1700),(259,75,200),white)
B("bezel",(471,-284,1700),(207,5,151),panel)
B("touch",(471,-288,1700),(168,4,118),blue)
B("purifier",(650,151,461),(744,812,808),ivory,b=17)
B("service panel",(650,-259,461),(710,16,736),white,b=7)
L("MBRAUN",(831,-268,772),47,blue)
for i in (-1,1):
    for j in (-1,1):
        C("caster",(650+i*335,151+350*j,31),27,62,grey)
# Main antechamber, released clamp configuration. Both doors lift in their
# end plane. Rotary spindle handles are rigidly attached in this configuration.
rings=[("tube",.613,.206,.600),("sleeve",.2815,.216,.063),("flange",.913,.216,.023)]
for name,x,radius,length in rings:
    R(name,(x*1000,18,CENTER_Z*1000),195,radius*1000,length*1000,ivory if name=="tube" else steel,g,A)
gate_parts={}
for group,side in ((h,1),("inner_gate",-1)):
    pivot=Vector(HINGES[group])
    center=Vector((pivot.x,.018,CENTER_Z))
    gate_parts[group]=[]
    def gate_cylinder(name,p,radius,length,mat):
        C(name,1000*p,1000*radius,1000*length,mat,group,A)
        gate_parts[group].append((name,p-pivot,radius,length))
    gate_cylinder("plate",center-Vector((side*.030,0,0)),.205,.010,brushed)
    gate_cylinder("spindle",center+Vector((side*.010,0,0)),.016,.072,steel)
    gate_cylinder("hub",center+Vector((side*.048,0,0)),.023,.025,dark)
    C("pivot pin",1000*(pivot-Vector((side*.024,0,0))),11,78,steel,g,A)
    axis=Vector((0,PIVOT_DY,PIVOT_DZ)).normalized()
    box("bridge",(.022,.035,.473),center,silver,.002,rot=(OPEN_ANGLE/2-math.pi/2,0,0),group=group)
    for i in range(6):
        angle=i*math.pi/3
        v=Vector((0,math.cos(angle),math.sin(angle)))
        box("spoke",(.010,.074,.010),center+Vector((side*.049,0,0))+v*.054,
            brushed,.002,rot=(angle,0,0),group=group)
        gate_cylinder("knob_"+str(i),center+Vector((side*.064,0,0))+v*.09,.012,.037,dark)
B("sliding tray",(613,18,1099),(575,290,9),silver,"tray")
B("coupon",(613,18,1106),(90,90,5),ivory,t)
C("gauge stem",(630,18,1449),9,64,steel)
C("gauge",(630,18,1496),35,19,steel,g,F)
C("gauge face",(630,7,1496),31,4,white,g,F)

# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "mbraun_unilab_glovebox.glb"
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
        lines = [f"# MBRAUN UNIlab pro sp 1250 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"glovebox/{fn}",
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
    root=ET.Element("mujoco",model="UNIlab_pro_sp_1250")
    add=ET.SubElement
    def vec(v):
        return " ".join(f"{x:.12g}" for x in v)

    add(root,"compiler",angle="radian")
    add(root,"option",timestep=".0002",integrator="implicitfast")
    asset=add(root,"asset")
    world=add(root,"worldbody")
    sensors=add(root,"sensor")
    contact=dict(mass="0",rgba="0 0 0 0",solref=".002 1",friction=".52 .003 .0001")
    for group in (g,h,"inner_gate","tray"):
        body=add(world,"body",name=group,pos=vec(HINGES.get(group,(0,0,0))))
        if group in gate_parts:
            add(body,"joint",name=group+"_angle",type="hinge",axis="-1 0 0",
                range=vec((0,OPEN_ANGLE)),damping="2.2",frictionloss="1")
            add(body,"inertial",pos=vec((-.014 if group==h else .014,-PIVOT_DY,-PIVOT_DZ)),
                mass="5.5",diaginertia=".106 .064 .054")
            for name,pos,r,length in gate_parts[group]:
                add(body,"geom",name=group+"_"+name,type="cylinder",size=vec((r,length/2)),
                    euler=vec(A),pos=vec(pos),**contact)
            hub=gate_parts[group][2][1]
            add(body,"geom",name=group+"_bridge",type="box",size=".011 .0175 .2365",
                pos=vec((0,-PIVOT_DY,-PIVOT_DZ)),euler=vec((OPEN_ANGLE/2-math.pi/2,0,0)),**contact)
            for i in range(3):
                angle=i*math.pi/3
                add(body,"geom",name=f"{group}_spokes_{i}",type="box",size=".005 .091 .005",
                    pos=vec(hub),euler=vec((angle,0,0)),**contact)
            add(body,"site",name=group+"_grip",pos=vec(hub),size=".003",rgba="0 0 0 0")
            add(sensors,"jointpos",joint=group+"_angle",name=group+"_position")
        elif group=="tray":
            add(body,"joint",name="tray_slide",type="slide",axis="1 0 0",range=vec((-TRAVEL,TRAVEL)),
                damping="6",frictionloss="2.5")
            add(body,"inertial",mass="3.1",pos="0 0 0",diaginertia=".022 .086 .107")
            for name,x in (("tray_top",0),("outer_edge",.2875),("inner_edge",-.2875)):
                add(body,"site",name=name,pos=vec((x,0,.0045)),size=".002",rgba="0 0 0 0")
            add(sensors,"jointpos",joint="tray_slide",name="tray_position")
        else:
            # Each ring stays hollow under convex collision processing.
            n=32
            for name,x,radius,length in rings:
                vertices=[v for dx in (-length/2,length/2)
                          for r in (.195,radius*math.cos(math.pi/n)) for sign in (-1,1)
                          for v in (dx,r,sign*r*math.tan(math.pi/n))]
                add(asset,"mesh",name=name,vertex=vec(vertices))
                for k in range(n):
                    add(body,"geom",name=f"{name}_{k}",type="mesh",mesh=name,
                        pos=vec((x,.018,CENTER_Z)),euler=vec((k*math.tau/n,0,0)),**contact)
        for item in submeshes[group]:
            file=Path(item["obj"])
            add(asset,"mesh",name=file.stem,file=file.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=file.stem,rgba=vec(item["rgba"]),
                mass="0",contype="0",conaffinity="0")
        for i,item in enumerate(contacts[group]):
            add(body,"geom",type="box",name=f"{group}_{i}",size=vec(item["half_size"]),
                pos=vec(item["pos"]),**contact)
    path=HUB_EXPORT_DIR/"glovebox.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8")
    return dict(mjcf=path.name,lid_joint="outer_gate_angle",lid_site="outer_gate_grip",
                inner_joint="inner_gate_angle",inner_site="inner_gate_grip",tray_joint="tray_slide",
                support_site="tray_top",tray_sites=["outer_edge","inner_edge"],
                initial_state="gates_lowered_spindles_released_tray_centered",
                scope="Passive mechanical access only. External hold required. No pressure, interlock or clamp actuation.")


gate_motion=lambda group:dict(origin_m=HINGES[group],rotation_deg=[-math.degrees(OPEN_ANGLE),0,0],
                              translation_m=[0,0,0])
tray_motion=dict(rotation_deg=[0,0,0],translation_m=[TRAVEL,0,0])
contract={
    "schema":"sciencegym.mbraun_unilab_glovebox.articulation.v1","device_type":"glovebox",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[2.089,1.114,1.928],
    "support_surface":"floor","bottom_z_local_m":Z_BOTTOM,
    "dimension_scope":"UNIlab pro sp single-sided 1250 x 780 box. Brochure p.4, standalone pump excluded.",
    "dimension_status":"official_envelope_only",
    "motions":{"outer_gate":gate_motion(h),"tray":tray_motion,"sample":tray_motion},
    "antechamber_id_length_m":[.390,.6],"tray_length_width_m":[.575,.290],"glove_port_diameter_m":.220,
    "door_mechanism":dict(kind="hinge",origin_local_m=HINGES[h],joint_axis=[-1,0,0],
                         joint_range=[0,OPEN_ANGLE],entry_side="right",submeshes=submeshes[h],
                         handle_closed_local_m=[1.01,.018,CENTER_Z]),
    "sample_port_local_m":[.613,.018,CENTER_Z-.1125],
    "manual_source":"assets/mbraun_unilab_glovebox_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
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
    scene.render.filepath=str(EVIDENCE_DIR / ("mbraun_unilab_glovebox_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(2,-4,1.93),(0,0,.96),3.24)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(2,-4,1.93),(0,0,.96),3.24)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"mbraun_unilab_glovebox.blend"),compress=True)
for key,motion in contract["motions"].items():
    groups[key].location+=Vector(motion["translation_m"])
    groups[key].rotation_euler=tuple(math.radians(x) for x in motion["rotation_deg"])
render("open",(3,-3.3,2.34),(.22,0,1),3.41)
