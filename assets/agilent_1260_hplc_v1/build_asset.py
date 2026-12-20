"""Agilent 1260 Infinity II stack, with G7129A door and tray studies.
The nominal module envelopes and 66-place tray layout are manufacturer data.
Positions within these envelopes, hinges and drawer strokes are estimates.
"""
from __future__ import annotations
import json
import math
import os
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "hplc_chromatograph"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


Z_BOTTOM=-.366
NORM_SCALE=1.
MODULES={
    "G7111B":(-.366,.180,.436),
    "G7115A":(-.186,.140,.436),
    "G7129A":(-.046,.320,.468),
    "5067-6871":(.274,.092,.436),
}
HINGES={"door_left":(-.196,-.228,.157),"door_right":(.196,-.228,.157)}
TRAYS={"P1":-.116,"P2":-.008}
STROKE=.200
OPEN=math.radians(104.)
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 24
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
ROOT_OBJ = bpy.data.objects.new("AGILENT_1260", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Agilent 1260 Infinity II LC"
ROOT_OBJ["device_type"] = "hplc_chromatograph"


groups={}
for name in [*MODULES,*HINGES,*TRAYS,"bottles"]:
    groups[name]=bpy.data.objects.new(name,None)
    groups[name].parent=ROOT_OBJ
    scene.collection.objects.link(groups[name])
    groups[name].location=HINGES.get(name,(0,0,0))
parts={name:[] for name in groups}
contacts={name:[] for name in groups}


def set_pose(left,right,p1,p2):
    groups["door_left"].rotation_euler.z=-OPEN*left
    groups["door_right"].rotation_euler.z=OPEN*right
    groups["P1"].location.y=-STROKE*p1
    groups["P2"].location.y=-STROKE*p2
    bpy.context.view_layer.update()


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
smoke=make_material("smoked_panel",(.083,.101,.175),roughness=.27,alpha=.53)
glass=make_material("bottle_glass",(.72,.81,.88),roughness=.23,alpha=.20)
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


# Manufacturer stack photo 5991-8031EN, printed p.135.
# Each switch is at the lower left, separate from the upper status light.
switches={}
for name,title in (("G7111B","Quaternary Pump"),("G7115A","DAD WR"),("G7129A","Vialsampler")):
    z,h,d=MODULES[name]
    hi=z+h
    back=d-.234
    shell(name,"bottom",(-.161,-.223,z),(.161,back-.006,z+.019),stone)
    shell(name,"lower_trim",(-.195,-.227,z+.005),(.195,-.201,z+.019),ivory)
    shell(name,"top",(-.17,-.213,hi-.014),(.17,back-.001,hi),stone)
    shell(name,"header",(-.198,-.2337,hi-.037),(.198,-.191,hi-.015),ivory)
    shell(name,"ceiling",(-.184,-.191,hi-.021),(.184,-.012,hi-.014),stone)
    shell(name,"back",(-.198,-.013,z+.019),(.198,back,hi-.014),stone)
    for sign in (-1,1):
        x=sign*.191
        shell(name,"cheek"+str(sign),(x-.007,-.221,z+.019),(x+.007,-.013,hi-.015),stone)
        for j in range(int((h-.055)/.008)):
            box("louvre",(.0006,.133,.003),(sign*.1977,.093,z+.026+j*.008),dark,.0002,group=name)
    shell(name,"power_frame",(-.161,-.230,z+.006),(-.107,-.227,z+.018),dark,contact=False)
    shell(name,"power",(-.154,-.231,z+.008),(-.114,-.230,z+.016),power,.0004)
    switches[name+"_power"]=[-.134,-.231,round(z+.012,5)]
    label("module_id","1260 Infinity II     "+title,(-.095,-.23387,hi-.025),.0075,dark,extrude=.00005,group=name)
    box("status_strip",(.036,.001,.004),(.155,-.2335,hi-.026),green,.0003,group=name,role="indicator")
    if name=="G7129A":
        continue
    # Detector and pump service panels fixed in the closed pose.
    for k,(a,b) in enumerate([(-.198,-.050),(-.048,.198)]):
        shell(name,"service_window"+str(k),(a,-.233,z+.019),(b,-.227,hi-.037),smoke)
        for y in (z+.027,hi-.046):
            box("tinted_border",(b-a,.003,.015),((a+b)/2,-.226,y),dark,group=name)
        x=a+.010 if k==0 else b-.010
        box("trim",(.016,.005,h-.057),(x,-.224,z+h/2-.009),dark,group=name)
    box("shadow",(.368,.010,h-.058),(0,-.176,z+h/2-.009),black,group=name)
    box("service_silhouette",(.126,.041,h-.105),(.082,-.198,z+h/2-.008),dark,group=name)

# Cabinet floor is 25 mm above the detector/sampler stack. SD-29001837 p.5.
cab="5067-6871"
shell(cab,"tray_floor",(-.19,-.221,.274),(.19,.195,.299),stone)
shell(cab,"front",(-.198,-.2337,.289),(.198,-.222,.366),ivory,.0028)
shell(cab,"back",(-.198,.192,.295),(.198,.202,.366),stone)
for sign in (-1,1):
    x=sign*.193
    shell(cab,"rim"+str(sign),(x-.005,-.229,.294),(x+.005,.198,.366),stone)
label("brand","Agilent Technologies",(-.094,-.23382,.327),.011,dark,group=cab,extrude=.0001)
for i in range(8):
    box("star",(.0005,.0004,.015),(-.163,-.2338,.327),blue,rot=(0,i*math.pi/8,0),group=cab)
# Two empty bottle proxies shown separately. No fluid paths or active contact.
for x in (-.055,.055):
    g="bottles"
    make_ring("foot_ring",.042,.046,.004,(x,-.080,.301),steel,60,group=g)
    cyl("bottle",.046,.157,(x,-.080,.3775),glass,56,.004,group=g)
    cyl("shoulder",.046,.019,(x,-.080,.4655),glass,56,.001,radius2=.022,group=g)
    cyl("neck",.022,.016,(x,-.080,.483),glass,44,group=g)
    cyl("seal",.023,.003,(x,-.080,.489),black,group=g)
    cyl("cap",.026,.023,(x,-.080,.5025),dark,40,group=g)
    for dx in (-.011,.011):
        cyl("connector",.005,.017,(x+dx,-.080,.5225),black,group=g)
    cyl("cap_vent",.008,.008,(x+.011,-.080,.535),black,group=g)

# G7129A front and independent outward-opening doors (manual pp.10, 65).
g="G7129A"
shell(g,"icc_cover",(-.198,-.233,-.027),(.198,-.193,.039),ivory)
cyl("icc_latch",.013,.005,(-.049,-.2315,.012),steel,36,rot=F,group=g)
shell(g,"drawer_base",(-.184,-.221,.039),(.184,-.012,.049),stone)
shell(g,"partition",(.058,-.206,.049),(.071,-.011,.237),stone)
box("drive_silhouette",(.078,.118,.108),(-.104,-.075,.180),stone,group=g)
box("sampling_head",(.025,.035,.052),(-.089,-.126,.124),dark,group=g)
for z in (.100,.185):
    cyl("valve_silhouette",.033,.041,(.127,-.158,z),dark,28,rot=F,group=g)
    cyl("centre",.019,.003,(.127,-.179,z),steel,28,rot=F,group=g)
for name,x0,x1 in [("door_left",-.197,-.047),("door_right",-.045,.197)]:
    shell(name,"window",(x0,-.233,.040),(x1,-.229,.236),smoke,.001)
    for z in (.051,.225):
        box("lip",(x1-x0,.006,.020),((x0+x1)/2,-.226,z),dark,.001,group=name)
    x=HINGES[name][0]
    box("hinge_trim",(.014,.002,.143),(x+(.007 if x<0 else -.007),-.2321,.136),dark,.0007,group=name)
    cyl("pivot",.002,.178,(x,-.228,.138),dark,group=name)
    box("edge",(.006,.006,.184),(x0+.004 if name=="door_right" else x1-.004,-.226,.138),dark,group=name)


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


# G7129-60010 x 2. Well pitch, radius and drawer stroke estimated.
# The thin grid proxies are inscribed ribs, not a solid slab over the wells.
well_centers={}
for name,x in TRAYS.items():
    wells={f"{name}-{chr(65+r)}{c+1}":[round(x+(r-2.5)*.016,5),round(-.202+c*.016,5),.057]
           for r in range(6) for c in range(11)}
    well_centers.update(wells)
    shell(name,"bottom",(x-.053,-.213,.049),(x+.053,-.014,.057),dark)
    deck=box("well_plate",(.106,.191,.023),(x,-.1175,.0685),stone,bevel=0,group=name)
    subtract(deck,[(wx,wy,.0685) for wx,wy,_ in wells.values()],.0068,.031)
    for i in range(7):
        xx=x+(i-3)*.016
        contacts[name].append(make_cbox(f"rib_{i}",xx-.001,xx+.001,-.213,-.022,.057,.080))
    for i in range(12):
        y=-.210+i*.016
        contacts[name].append(make_cbox(f"strip_{i}",x-.053,x+.053,y-.001,y+.001,.057,.080))
    face=box("drawer_face",(.106,.008,.034),(x,-.217,.066),dark,bevel=0,group=name)
    subtract(face,[(x,-.217,.049)],.016,.016,F)
    for sign in (-1,1):
        xx=x+sign*.0345
        contacts[name].append(make_cbox("grip"+str(sign),xx-.0185,xx+.0185,-.221,-.213,.049,.083))
    contacts[name].append(make_cbox("bridge",x-.016,x+.016,-.221,-.213,.065,.083))

set_pose(0,0,0,0)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "agilent_1260_hplc.glb"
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
        lines = [f"# Agilent 1260 Infinity II LC {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"hplc_chromatograph/{fn}",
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
    if name in MODULES:
        z,h,d=MODULES[name]
        # Raised printed marks are recessed within the bounding envelope.
        if ((hi-lo)-Vector((.396,d,h))).length>2.e-6:
            raise ValueError((name,lo,hi))
def export_operation():
    """G7129A with two removable 66-place G7129-60010 drawers, sampler parked."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{x:.11g}" for x in values)

    root=ET.Element("mujoco",model="infinity_ii_g7129a")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="stack")

    def contact(body,name,pos,size,**kw):
        ET.SubElement(body,"geom",name=name,type="box",pos=vec(pos),size=vec(size),
                      group="3",rgba="0 0 0 0",solref=".001 1",
                      solimp=".995 .999 .00005",friction=".24 .0002 .00001",**kw)

    def attach(name,body,offset=(0,0,0)):
        for part in submeshes[name]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          pos=vec(-Vector(offset)),mass="0",contype="0",conaffinity="0",group="2")
        for i,item in enumerate(contacts[name]):
            half=item["half_size"].copy()
            if item["name"].startswith("rib_"):
                half[0]=.0012
            elif item["name"].startswith("strip_"):
                half[1]=.0012
            contact(body,f"{name}_{i}_{item['name']}",Vector(item['pos'])-Vector(offset),half)

    for name in MODULES:
        attach(name,base)
    attach("bottles",base)
    for name,pivot in HINGES.items():
        direction=-1 if name=="door_left" else 1
        width=.150 if direction==-1 else .242
        x=-direction*(width/2-.001)
        body=ET.SubElement(base,"body",name=name,pos=vec(pivot))
        ET.SubElement(body,"joint",name=name+"_angle",type="hinge",axis=vec((0,0,direction)),
                      limited="true",range=vec((0,OPEN)),damping=".018",frictionloss=".012")
        mass=.19 if direction==-1 else .3
        ix=mass*.196**2/12
        iz=mass*width**2/12
        ET.SubElement(body,"inertial",pos=vec((x,-.003,-.019)),mass=str(mass),
                      diaginertia=vec((ix,ix+iz,iz)))
        attach(name,body)
        for i,z in enumerate((.051,.225)):
            contact(body,f"{name}_lip{i}",(x,.002,z-pivot[2]),(width/2,.003,.010))
        edge=(2*x+direction*.003,.002,-.019)
        contact(body,name+"_pull",edge,(.003,.003,.092))
        ET.SubElement(body,"site",name=name+"_grip",pos=vec(edge),size=".002",group="4")

    # The manual requires lifting the front before taking a drawer out (pp. 63–64).
    # A one-axis slide would prevent that motion. The drawer rests on the shelf.
    for name,x in TRAYS.items():
        centre=Vector((x,-.1175,.064))
        tray=ET.SubElement(world,"body",name=name,pos=vec(centre))
        ET.SubElement(tray,"freejoint",name=name+"_free")
        ET.SubElement(tray,"inertial",mass=".24",pos="0 0 0",diaginertia=".00088 .00025 .00109")
        attach(name,tray,centre)
        # Chamfer the rib intersections to make open octagonal seats with
        # 13.6 mm across flats. All wells share this one grid and one floor.
        half=.008*math.sqrt(2)-.0068
        for r in range(7):
            for col in range(12):
                xx=(r-3)*.016
                yy=-.210+col*.016
                dx=.002 if r in (0,6) else 0.
                dy=.003 if col==0 else 0.
                a=half-(dx+dy)/math.sqrt(2)
                contact(tray,f"{name}_corner_{r}_{col}",
                        (xx-math.copysign(dx,xx),yy+.1175+dy,.0045),(a,a,.0115),
                        quat=".92387953 0 0 .38268343")
        for slot,pos in well_centers.items():
            if slot.startswith(name+"-"):
                ET.SubElement(tray,"site",name=slot,pos=vec(Vector(pos)-centre),
                              size=".0005",group="4")
        ET.SubElement(tray,"site",name=name+"_grip",pos=vec(Vector((x,-.221,.065))-centre),
                      size=".001",group="4")

    # One empty 2 mL vial in P2. P1 is free for loading through the left door.
    origin=Vector(well_centers["P2-A1"])+Vector((0,0,.016))
    vial=ET.SubElement(world,"body",name="vial",pos=vec(origin))
    ET.SubElement(vial,"freejoint",name="vial_free")
    ET.SubElement(vial,"inertial",mass=".004",pos="0 0 0",diaginertia="4e-7 4e-7 9e-8")
    ET.SubElement(vial,"geom",name="vial_body",type="cylinder",size=".006 .0125",
                  pos="0 0 -.0035",rgba=".74 .85 .93 .6",solref=".001 1",
                  solimp=".995 .999 .00005",friction=".28 .0002 .00001")
    ET.SubElement(vial,"geom",name="vial_neck",type="cylinder",size=".0045 .0035",
                  pos="0 0 .0125",rgba=".74 .85 .93 .6")
    ET.SubElement(vial,"site",name="vial_base",pos="0 0 -.016",size=".0005",group="4")
    path=HUB_EXPORT_DIR/"hplc_chromatograph.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,lid_joint="door_left_angle",
                door_joints=[n+"_angle" for n in HINGES],drawer_joints=[n+"_free" for n in TRAYS],
                vial_joint="vial_free",well_sites=list(well_centers),
                support_site="P1-A1",sample_port_local_m=well_centers["P1-A1"],
                insertion_axis=[0,0,-1],initial_state="Doors closed, drawers seated. One empty 2 mL vial in P2-A1.",
                scope="Idle G7129A. Manual access and vial seating only. Slot sites move with each drawer.")


contract={
    "schema":"sciencegym.hplc.geometry_study.v1",
    "device_type":"hplc_chromatograph",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "manual_source":"assets/agilent_1260_hplc_v1/equipment_research.json",
    "real_dimensions_m":[.396,.468,.732],
    "dimension_scope":"Stack, empty solvent cabinet, aligned fronts. Bottles excluded.",
    "front_axis":[0,-1,0],"up_axis":[0,0,1],
    "bottom_z_local_m":Z_BOTTOM,
    "submeshes_by_group":dict(submeshes,housing=[s for n in MODULES for s in submeshes[n]]),
    "collision_boxes_by_group_local":contacts,
    "buttons_local_m":switches,
    "control_outward_normal":[0,-1,0],
    "doors":{k:{"origin_m":v,"axis":[0,0,-1 if k=="door_left" else 1],"open_rad":OPEN}
             for k,v in HINGES.items()},
    "drawers":{k:{"pull_direction":[0,-1,0],"display_offset_m":STROKE,"grip_edge_m":[x,-.221,.065]} for k,x in TRAYS.items()},
    "slot_bottom_drawer_m":well_centers,
    "operation_model":export_operation(),
    "registration_status":"manual_drawer_and_vial_access_only",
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
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("agilent_1260_hplc_"+name+".png"))
    bpy.ops.render.render(write_still=True)


fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(0,-3,.086),(0,0,.086),.976)
scene.render.film_transparent=False
fl_obj.hide_render=False
render("closed",(-1.1,-3,.78),(0,0,.08),1.104)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"agilent_1260_hplc.blend"),compress=True)
set_pose(1,0,1,0)
render("left",(-.21,-1.55,.88),(-.092,-.270,.099),.434)
set_pose(1,1,1,0)
render("open",(.12,-2,.68),(0,-.243,.138),.712)
