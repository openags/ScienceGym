"""Thermo Scientific K-Alpha exterior and automatic load lock.
Study in metres. Overall dimensions and loader geometry are photo estimates.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "xps_spectrometer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


TARGET_SIZE = NORM_SIZE = (1.51,.90,1.50)
NORM_SCALE = 1.
Z_BOTTOM = -.75
X,Y = -.149,-.104
HINGE_ORIGIN = Vector((X+.081,Y,.094))
HINGE_AXIS = (0.,1.,0.)
HINGE_OPEN_RAD = math.radians(92)
SAMPLE_PORT = Vector((X,Y,.079))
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
scene.view_settings.exposure = -2.43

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
ROOT_OBJ = bpy.data.objects.new("THERMO_K_ALPHA", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Thermo Scientific K-Alpha"
ROOT_OBJ["device_type"] = "xps_spectrometer"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

DOOR_PIVOT = bpy.data.objects.new("door_assembly", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = HINGE_ORIGIN
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
DOOR_PIVOT["joint_kind"] = "hinge"
DOOR_PIVOT["entry_side"] = "top"
DOOR_PIVOT["joint_axis"] = list(HINGE_AXIS)
DOOR_PIVOT["joint_range_rad"] = [0.0, HINGE_OPEN_RAD]

STATIC_PARTS: list[bpy.types.Object] = []
DOOR_PARTS: list[bpy.types.Object] = []


def _register_part(
    obj: bpy.types.Object,
    name: str,
    mat: bpy.types.Material | None,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    obj.name = name
    if mat is not None:
        if len(obj.data.materials) == 0:
            obj.data.materials.append(mat)
        else:
            obj.data.materials[0] = mat
    obj["role"] = role
    obj["part_group"] = group
    if group == "door":
        obj.parent = DOOR_PIVOT
        DOOR_PARTS.append(obj)
    else:
        obj.parent = STATIC_ROOT
        STATIC_PARTS.append(obj)
    return obj


def _to_group_loc(pos: tuple[float, float, float] | Vector, group: str) -> Vector:
    v = Vector(pos)
    return (v - HINGE_ORIGIN) if group == "door" else v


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



white = make_material("white_enamel",(.91,.92,.92),metallic=.04,roughness=.42)
black = make_material("shadow",(.073,.080,.092),roughness=.52)
al = make_material("anodized",(.54,.545,.53),metallic=.59,roughness=.37)
steel = make_material("steel",(.79,.79,.82),metallic=.93,roughness=.18)
silver = make_material("satin",(.76,.76,.74),metallic=.74,roughness=.39)
green = make_material("green",(.07,.58,.29),roughness=.3)
red = make_material("red",(.88,.08,.073),roughness=.34)
box,cyl,label=make_box,make_cylinder,make_text_mesh
F=(math.pi/2,0,0)
S=(0,math.pi/2,0)


charcoal = make_material("tower",(.376,.38,.395),metallic=.24,roughness=.47)
accent = make_material("blue",(.29,.65,.798),roughness=.44)
seat = make_material("holder_rest",(.55,.55,.57),metallic=.70,roughness=.27)
blue = make_material("blue_print",(.13,.33,.55),roughness=.44)


def capsule(name,x,y,start,end,r,length,mat):
    outline = []
    for side in (0,1):
        for i in range(41):
            angle = math.pi*(side+i/40)
            outline.append((x+r*math.cos(angle),y+(-1)**side*length+r*math.sin(angle)))
    n=len(outline)
    vertices=[(*p,z) for z in (start,end) for p in outline]
    faces=[list(reversed(range(n))),list(range(n,2*n))]
    faces.extend((i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n))
    mesh=bpy.data.meshes.new(name+"_mesh")
    mesh.from_pydata(vertices,[],faces)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    add_bevel_and_wn(obj,.003,4)
    _register_part(obj,name,mat)


# Full-height rounded column and split cabinets, Thermo Figure 1.
capsule("column_base",.197,0,-.706,.065,.204,.246,charcoal)
capsule("column_reveal",.197,0,.065,.071,.200,.245,black)
capsule("column_upper",.197,0,.071,.678,.204,.246,charcoal)
capsule("cap_reveal",.197,0,.678,.683,.201,.245,black)
capsule("column_cap",.197,0,.683,.750,.204,.246,charcoal)
box("plinth",(1.35,.638,.044),(.009,.016,-.728),black)
box("column_toe",(.296,.120,.044),(.197,-.335,-.728),black)
box("left_side",(.074,.657,1.294),(-.709,.095,-.059),white,.006)
box("rear_wall",(.665,.372,1.294),(-.3395,.238,-.059),white)
box("lower_cupboard",(.661,.39,.735),(-.3375,-.143,-.3385),white,.005)
box("worktop",(.665,.477,.04),(-.3395,-.1865,.049),white,.008,5)
box("canopy",(.665,.322,.296),(-.3395,-.109,.436),white,.004)
box("left_upright",(.074,.037,1.295),(-.709,-.251,-.0595),white)
box("top_shadow",(.726,.659,.01),(-.377,.095,.589),charcoal)
box("roof",(.748,.730,.03),(-.381,.075,.658),white,.005)
box("right_base",(.33,.655,.679),(.566,.020,-.3665),white,.004)
box("right_top",(.354,.786,.029),(.578,.009,.052),white,.006)
for j,(x0,x1,y,z) in enumerate([(-.683,-.008,-.272,.618),(.401,.722,-.302,.006)]):
    box("recess"+str(j),(x1-x0,.61,.050),((x0+x1)/2,y+.305,z),charcoal)
    for i in range(int((x1-x0)/.014)):
        box(f"vent_{j}_{i}",(.005,.014,.049),(x0+.006+i*.014,y-.007,z),silver,.001)
box("corner_accent",(.067,.002,.628),(.681,-.309,-.361),accent,.001)
label("wordmark","Thermo",(-.567,-.2705,.541),.050,red)
label("brand","S C I E N T I F I C",(-.568,-.2705,.515),.016,black)
label("model","K-Alpha",(-.074,-.2705,.541),.028,blue)
for i in range(4):
    cyl(f"status_lens_{i}",.003,.001,(X-.018+.012*i,-.2704,.307),green,rot=F,role="indicator")

# Locating pins and the seal stay on the fixed deck.
cyl("load_lock_base",.080,.006,(X,Y,.072),silver,64)
make_ring("seal",.071,.075,.001,(X,Y,.0755),black,64)
box("holder_rest",(.067,.067,.004),(X,Y,.077),seat,.0006)
pins=[(-.019,.035),(.019,.035),(.035,-.013)]
for i,(u,v) in enumerate(pins):
    cyl("locating_pin_"+str(i),.0015,.009,(X+u,Y+v,.0795),steel)
box("side_stop",(.012,.055,.004),(X+.041,Y,.077),steel)
for v in (-.020,.020):
    cyl("fastener",.003,.0008,(X+.041,Y+v,.0794),black)
box("hinge_mount",(.010,.112,.017),(X+.085,Y,.0775),al)
for sign in (-1,1):
    cyl("pivot",.007,.014,(X+.081,Y+sign*.054,.094),steel,rot=F)
    box("bearing",(.01,.013,.012),(X+.085,Y+sign*.054,.089),al)
cyl("axle",.005,.094,HINGE_ORIGIN,steel,rot=F,group="door")
# Automatic opening toward the column. Direction and travel are estimated.
make_ring("lid_skirt",.054,.076,.026,(X,Y,.089),steel,72,group="door")
make_ring("lip",.054,.078,.005,(X,Y,.0785),silver,72,group="door")
box("lid_bridge",(.025,.094,.012),(X+.069,Y,.103),steel,group="door")
cyl("cover",.076,.007,(X,Y,.1055),steel,72,group="door")
cyl("inspection_disc",.043,.001,(X,Y,.1095),charcoal,64,group="door")
make_ring("bezel",.043,.046,.002,(X,Y,.110),silver,64,group="door")

# The stage and plate travel together here. Thermo Fig. 4 shows a 3x3
# indexed platen, a stepped lower body and strip clips on opposite edges.
# The SOP p.4 photo places A at the back right, facing the column (+X).
brass = make_material("carrier_base", (.69,.51,.29), metallic=.77, roughness=.35)
copper = make_material("carrier_straps", (.81,.53,.33), metallic=.77, roughness=.3)
carrier_parts = []
def carrier_box(name, size, center, mat, bevel=.0002):
    pos = SAMPLE_PORT + Vector(center)
    obj = box(name, size, pos, mat, bevel=bevel, group="holder")
    carrier_parts.append((name, size, center))
    return obj

carrier_box("carrier_foot", (.067,.067,.005), (0,0,.0025), brass)
carrier_box("carrier_web", (.043,.065,.004), (0,0,.007), brass)
carrier_box("stage_block", (.066,.062,.004), (0,0,.011), seat)
carrier_box("indexed_plate", (.066,.066,.002), (0,0,.014), silver)
for sign in (-1,1):
    carrier_box(f"rail_{sign}",(.009,.067,.002),(.027*sign,0,.006),brass)
    for axis in (0,1):
        size = [.066,.066,.00002]
        size[axis] = .00013
        point = [X,Y,.09402]
        point[axis] += .011*sign
        box("division",size,point,seat,0,group="holder")
    for end in (-1,1):
        carrier_box(f"clip_{sign}_{end}",(.002,.017,.0007),
                    (.032*sign,.012*end,.01535),copper,.00008)
        cyl("strap_head",.00072,.00016,(X+.032*sign,Y+.012*end,.09478),steel,16,group="holder")
for row in range(3):
    for col in range(3):
        x,y = X+.022*(1-row), Y+.022*(1-col)
        letter = "ABCDEFGHI"[3*row+col]
        label("index_"+letter,letter,(x+.006,y+.006,.09404),.0027,black,
              rot=(0,0,-math.pi/2),extrude=.000018,group="holder")
        box("index_x",(.012,.00016,.00002),(x,y,.09402),seat,0,group="holder")
        box("index_y",(.00016,.012,.00002),(x,y,.09402),seat,0,group="holder")
        for dx,dy in [(-1,-1),(-1,1),(1,-1),(1,1)]:
            cyl("recess_mark",.00087,.00003,(x+.008*dx,y+.008*dy,.09402),
                black,16,0,group="holder")

# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
DOOR_PIVOT.select_set(True)
for o in STATIC_PARTS + DOOR_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "thermo_k_alpha_xps.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 8B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (Z-up, Exact Hinge-Local Origin!)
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
        mats_list = [m.name if m else "tower" for m in mesh.materials] or ["tower"]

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
        lines = [f"# Thermo Scientific K-Alpha {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"xps_spectrometer/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


static_subs, s_min, s_max = _export_group_objs(
    [o for o in STATIC_PARTS if o["part_group"] != "holder"], "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
)
holder_subs, _, _ = _export_group_objs(
    [o for o in STATIC_PARTS if o["part_group"] == "holder"], "holder", SAMPLE_PORT, 1., HUB_EXPORT_DIR
)
# CRITICAL: door_m*.obj vertices authored strictly in lid_body local frame relative to HINGE_ORIGIN!
door_subs, d_min, d_max = _export_group_objs(
    DOOR_PARTS, "door", HINGE_ORIGIN, NORM_SCALE, HUB_EXPORT_DIR
)

print(f"[BOUNDS] Static normalized min={tuple(round(x, 5) for x in s_min)}, max={tuple(round(x, 5) for x in s_max)}")
print(f"[BOUNDS] Door hinge-local  min={tuple(round(x, 5) for x in d_min)}, max={tuple(round(x, 5) for x in d_max)}")


def norm_pt(v: Vector) -> list[float]:
    return [round(v.x * NORM_SCALE, 4), round(v.y * NORM_SCALE, 4), round(v.z * NORM_SCALE, 4)]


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





collision_boxes=[
    make_cbox("lower",-.746,-.007,-.338,.424,-.706,.029),
    make_cbox("worktop",-.672,-.007,-.425,.052,.029,.069),
    make_cbox("side",-.746,-.672,-.270,.424,.029,.588),
    make_cbox("back",-.672,-.007,.052,.424,.029,.588),
    make_cbox("overhang",-.672,-.007,-.270,.052,.288,.584),
    make_cbox("roof",-.755,-.007,-.290,.44,.584,.673),
    make_cbox("column",-.007,.401,-.450,.45,-.706,.750),
    make_cbox("right",.401,.755,-.384,.402,-.706,.0665),
    make_cbox("base",X-.08,X+.08,Y-.08,Y+.08,.069,.075),
    make_cbox("stage",X-.0335,X+.0335,Y-.0335,Y+.0335,.075,.079),
    make_cbox("side_stop",X+.035,X+.047,Y-.0275,Y+.0275,.075,.079),
    make_cbox("hinge",X+.080,X+.09,Y-.056,Y+.056,.069,.086),
]
for i,(u,v) in enumerate(pins):
    collision_boxes.append(make_cbox(f"pin_{i}",X+u-.0015,X+u+.0015,Y+v-.0015,Y+v+.0015,.075,.084))
for i,length in enumerate(TARGET_SIZE):
    extrema=[s_min[i], s_max[i], d_min[i]+HINGE_ORIGIN[i],d_max[i]+HINGE_ORIGIN[i]]
    if abs(max(extrema)-min(extrema)-length)>2e-6:
        raise ValueError(f"Assembly bounds mismatch: {extrema}")
def export_operation_model():
    """Vented loading state. Only the complete carrier is moved by hand."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{x:.10g}" for x in values)

    add = ET.SubElement
    model = ET.Element("mujoco", model="xps_spectrometer")
    add(model,"compiler",angle="radian")
    add(model,"option",integrator="implicitfast",timestep=".0002",cone="elliptic")
    assets = add(model,"asset")
    world = add(model,"worldbody")
    housing = add(world,"body",name="instrument")
    lid = add(housing,"body",name="automatic_lid_open",pos=vec(HINGE_ORIGIN),
              axisangle=vec([*HINGE_AXIS,HINGE_OPEN_RAD]))
    holder = add(world,"body",name="holder",pos=vec((X,Y,.079)))
    add(holder,"freejoint",name="holder_free")
    add(holder,"inertial",mass=".225",pos="0 0 .007",diaginertia=".000089 .000089 .00017")
    for body, items in [(housing,static_subs),(lid,door_subs),(holder,holder_subs)]:
        for item in items:
            path = Path(item["obj"])
            add(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=path.stem,rgba=vec(item["rgba"]),
                density="0",group="2",contype="0",conaffinity="0")

    contact = dict(group="3",rgba="0 0 0 0",solref=".002 1",friction=".35 .001 .0001")
    for item in collision_boxes:
        name = item["name"]
        if name.startswith("pin_") or name == "base":
            continue
        add(housing,"geom",name=name,type="box",pos=vec(item["pos"]),size=vec(item["half_size"]),**contact)
    add(housing,"geom",name="load_lock_base",type="cylinder",pos=vec((X,Y,.072)),size=".08 .003",**contact)
    for i,(u,v) in enumerate(pins):
        add(housing,"geom",name=f"pin_{i}",type="cylinder",pos=vec((X+u,Y+v,.0795)),size=".0015 .0045",**contact)
    for i in range(24):
        angle = i*math.tau/24
        c,s = math.cos(angle), math.sin(angle)
        add(housing,"geom",name=f"seal_{i}",type="box",pos=vec((X+.073*c,Y+.073*s,.0755)),
            size=".002 .0099 .0005",euler=vec((0,0,angle)),**contact)
        add(lid,"geom",name=f"skirt_{i}",type="box",pos=vec((-.081+.066*c,.066*s,-.005)),
            size=".012 .01025 .013",euler=vec((0,0,angle)),**contact)
    add(lid,"geom",name="cover",type="cylinder",pos="-.081 0 .0125",size=".076 .0045",**contact)
    add(lid,"geom",name="bridge",type="box",pos="-.012 0 .009",size=".0125 .047 .006",**contact)
    for name,size,pos in carrier_parts:
        add(holder,"geom",name=name,type="box",pos=vec(pos),size=vec(v/2 for v in size),**contact)
    for body,name,pos in [(housing,"seat",(X,Y,.079)),(holder,"bottom",(0,0,0)),
                          (holder,"A",(.028,.028,.015)),(holder,"platen",(0,0,.015)),
                          (holder,"left_edge",(-.033,0,.012)),(holder,"right_edge",(.033,0,.012))]:
        add(body,"site",name=name,pos=vec(pos),size=".001",rgba="0 0 0 0")
    ET.indent(model)
    ET.ElementTree(model).write(HUB_EXPORT_DIR/"xps_spectrometer.xml",encoding="utf-8")
    return dict(mjcf="xps_spectrometer.xml",holder_joint="holder_free",
                support_site="seat",carrier_base_site="bottom",orientation_site="A",
                grip_sites=["left_edge","right_edge"],sample_site="platen",controls={},
                scope="Vented automatic load lock held open. Empty carrier and stage moved together. "
                      "Only whole-carrier loading and removal. Clips, pump and transfer inactive.")


articulation = {
    "operation_model": export_operation_model(),
    "support_surface": "floor",
    "removable_submeshes": {"holder": holder_subs},
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "xps_spectrometer",
    "commercial_model": "Thermo Scientific K-Alpha",
    "manual_source": "assets/thermo_k_alpha_xps_v1/equipment_research.json",
    "real_dimensions_m": list(TARGET_SIZE),
    "dimension_status": "photo_estimate_only",
    "estimated_dimensions_m": list(TARGET_SIZE),
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 6),
    "normalized_size_m": [round(x, 4) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(Z_BOTTOM * NORM_SCALE, 4),
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "hinge",
        "entry_side": "top",
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": norm_pt(HINGE_ORIGIN),
        "actuation":"automatic_software",
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT),

    "buttons_local_m": {},
    "control_faces": {},
    "limitations":"Photo-estimated equipment envelope. Automatic lid parked open. No clips, X-rays, pumping or transfer actuation.",
    "collision_boxes_local":collision_boxes,
}
art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
print(f"[EXPORT] Static submeshes: {len(static_subs)} ({sum(s['tris'] for s in static_subs)} tris)")
print(f"[EXPORT] Door submeshes:   {len(door_subs)} ({sum(s['tris'] for s in door_subs)} tris)")


# ===========================================================================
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
    scene.render.filepath=str(EVIDENCE_DIR / ("thermo_k_alpha_xps_"+name+".png"))
    bpy.ops.render.render(write_still=True)

fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-1.6,-2.35,.94),(0,0,0),1.98)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(0,-3,.15),(0,0,0),1.88)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"thermo_k_alpha_xps.blend"),compress=True)
DOOR_PIVOT.rotation_euler.y=HINGE_OPEN_RAD
render("open",(-1.1,-3,.63),(0,0,0),1.98)
render("chamber",(-.37,-.86,.387),(X,Y,.143),.325)
