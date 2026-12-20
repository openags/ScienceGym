"""Rigaku MiniFlex600 (sixth generation, external chiller) passive loading model.
Single glass holder. No radiation or interlock behavior.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "xrd_diffractometer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


REAL_W, REAL_D, REAL_H = TARGET_SIZE = NORM_SIZE = (.620,.456,.722)
NORM_SCALE=1.
Z_BOTTOM=-.361
HINGE_ORIGIN=Vector((.196,-.198,.092))
HINGE_AXIS=(0.,0.,1.)
HINGE_OPEN_RAD=math.radians(95)
HANDLE_CLOSED=Vector((-.178,-.223,.046))
SAMPLE_PORT=Vector((0,-.069,.091))
BUTTONS={}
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
ROOT_OBJ = bpy.data.objects.new("MINIFLEX600", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Rigaku MiniFlex600 (sixth generation, external chiller)"
ROOT_OBJ["device_type"] = "xrd_diffractometer"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ

DOOR_PIVOT = bpy.data.objects.new("door_assembly", None)
scene.collection.objects.link(DOOR_PIVOT)
DOOR_PIVOT.parent = ROOT_OBJ
DOOR_PIVOT.location = HINGE_ORIGIN
DOOR_PIVOT.rotation_euler = (0.0, 0.0, 0.0)
DOOR_PIVOT["joint_kind"] = "hinge"
DOOR_PIVOT["entry_side"] = "front"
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



white = make_material("white_enamel",(.91,.92,.92),metallic=.04,roughness=.42)
navy = make_material("navy",(.111,.12,.259),metallic=.10,roughness=.39)
ink = make_material("ink",(.985,.985,.99),roughness=.55)
black = make_material("shadow",(.073,.080,.092),roughness=.52)
rubber = make_material("feet",(.12,.12,.14),roughness=.64)
al = make_material("anodized",(.54,.545,.53),metallic=.59,roughness=.37)
steel = make_material("steel",(.79,.79,.82),metallic=.93,roughness=.18)
silver = make_material("satin",(.76,.76,.74),metallic=.74,roughness=.39)
yellow = make_material("amber",(.98,.74,.016),roughness=.31)
green = make_material("green",(.07,.58,.29),roughness=.3)
red = make_material("red",(.88,.08,.073),roughness=.34)
glass = make_material("tray",(.55,.61,.63),roughness=.22,alpha=.48)
box,cyl,label=make_box,make_cylinder,make_text_mesh
F=(math.pi/2,0,0)
S=(0,math.pi/2,0)

def bevel_section(name, axis, base, crown, w, h, dw, dh, cx, cz, mat):
    # Tapered shells on the top cover and both side access panels.
    pts=[]
    for offset,s in ((base,0),(crown,1)):
        for i,j in [(-1,-1),(1,-1),(1,1),(-1,1)]:
            u,v=cx+i*(w/2-s*dw),cz+j*(h/2-s*dh)
            pts.append((u,v,offset) if axis=="z" else (offset,u,v))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(pts,[],[(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)])
    bm=bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    ob=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(ob)
    _register_part(ob,name,mat)
    add_bevel_and_wn(ob,.002)

# BR_23, printed p.11. Cabinet depth is 395 mm excluding handle and rear service projection.
box("base",(.560,.395,.271),(0,-.0005,-.2005),white,.006,4)
box("base_seam",(.555,.389,.003),(0,-.0005,-.0645),black,.001)
for sign in (-1,1):
    for yy in (-.165,.165):
        cyl("rubber_mount",.020,.025,(sign*.225,yy,-.3485),rubber,verts=36,radius2=.023)
    box("side",(.081,.395,.395),(sign*.2395,-.0005,.1345),white,.005,4)
    bevel_section("side_blister","x",sign*.279,sign*.31,.119,.234,.03,.03,-.044,.068,white)
    for y in (-.138,.033):
        for z in (-.032,.222):
            cyl("service_fastener",.004,.002,(sign*.280,y,z),silver,rot=S)
    for i in range(21):
        for j in range(3):
            box("air_slot",(.0006,.036,.0034),(sign*.28,-.121+.044*j,-.315+.006*i),black,.00025)
box("header",(.400,.395,.083),(0,-.0005,.2905),white,.003)
box("brand_strip",(.396,.005,.080),(0,-.197,.2905),navy,.001)
for k in range(3):
    mark=label("brand_print","Rigaku",(.0012*k,-.200-.00008*k,.291),.047,ink)
    mark.scale=(1.48,.79,1.)
bevel_section("roof","z",.331,.361,.337,.119,.019,.028,0,-.044,white)
for side in (-1,1):
    cyl("unlit_beacon",.027,.014,(side*.159,-.170,.339),glass,verts=40,bevel=.003)
    label("beacon_mark","X-RAYS ON",(side*.159,-.1973,.337),.005,ink)
box("upper_back",(.404,.087,.313),(0,.1535,.0935),white,.003)
for z in (.268,-.314):
    cyl("rear_projection",.008,.033,(.19,.2115,z),al,rot=F)
box("inner_floor",(.393,.3,.006),(0,-.041,-.060),black)
box("inner_back",(.397,.003,.305),(0,.109,.092),black,.001)
box("door_seal",(.395,.003,.011),(0,-.170,.242),black,.001)
# Right-hand hinge and opening angle are estimates. No interlock certification.
box("solid_blue_door",(.392,.024,.308),(0,-.186,.092),navy,.002,group="door")
label("model","MiniFlex",(0,-.1986,-.027),.022,ink,group="door").scale=(1.44,.93,1.)
for z in (-.004,.096):
    cyl("handle_post",.005,.025,(-.178,-.2105,z),steel,rot=F,group="door",role="grasp_handle")
    cyl("handle_foot",.007,.005,(-.178,-.2005,z),black,rot=F,group="door")
cyl("handle",.005,.110,HANDLE_CLOSED,steel,verts=32,bevel=.002,group="door",role="grasp_handle")

# Six visible elements, only the three operator controls documented in UNT's manual
# receive estimated contact landmarks. No software scan actions are mapped to the panel.
for x in (-.181,.181):
    cyl("panel_corner",.018,.004,(x,-.197,-.1425),navy,rot=F,verts=40,bevel=.0003)
box("navy_panel",(.398,.005,.077),(0,-.197,-.104),navy,.0006)
box("panel_lower",(.363,.0046,.02),(0,-.197,-.1505),navy,.0004)
for tag,x,col,legend in [
    ("DOOR_LOCK",-.151,yellow,"DOOR LOCK"),
    ("POWER_OFF",.015,white,"O"),
    ("POWER_ON",.070,green,"I")]:
    cyl(tag+"_surround",.014,.005,(x,-.201,-.117),steel,rot=F,verts=40)
    cyl(tag+"_gasket",.0125,.004,(x,-.203,-.117),black,rot=F,verts=40)
    cyl(tag,.011,.006,(x,-.205,-.117),col,rot=F,verts=40)
    label(tag+"_text",legend,(x,-.200,-.094),.005 if len(legend)>1 else .008,ink)
    BUTTONS[tag]=Vector((x,-.208,-.117))
cyl("operate_lamp",.008,.008,(-.096,-.202,-.117),white,rot=F)
label("operate","OPERATE",(-.096,-.200,-.094),.005,ink)
cyl("key_bezel",.011,.006,(-.041,-.202,-.117),steel,rot=F)
cyl("key",.009,.006,(-.041,-.204,-.117),black,rot=F)
box("key_slot",(.002,.001,.01),(-.041,-.207,-.117),silver,.0003)
label("power_label","POWER",(.043,-.200,-.094),.005,ink)
cyl("mushroom_rim",.023,.009,(.151,-.203,-.117),yellow,rot=F,verts=44)
cyl("mushroom_head",.019,.015,(.151,-.212,-.117),red,rot=F,verts=44,bevel=.003)
box("label_paper",(.021,.0008,.041),(-.182,-.200,-.124),white,.0003)
box("label_warning",(.020,.0008,.021),(-.182,-.2005,-.116),yellow,.0003)
label("warning","!",(-.182,-.201,-.116),.018,black)
# The UNT photograph shows a central single holder, cradle and lower drip tray.
cyl("backplate",.128,.022,(0,.094,.097),black,rot=F,verts=64)
cyl("carrier_rear",.091,.016,(0,.075,.097),al,rot=F,verts=64)
cyl("carrier",.064,.053,(0,.041,.097),silver,rot=F,verts=64)
cyl("carrier_front",.052,.054,(0,-.012,.097),steel,rot=F,verts=64)
box("sample_platform",(.071,.075,.008),(0,-.069,.087),silver,.001)
for i in (-1,1):
    box("guide",(.004,.06,.005),(.032*i,-.069,.0935),al,.0007)
    box("side_shroud",(.077,.113,.104),(i*.156,.016,.115),al,.005)
    box("side_face",(.035,.078,.061),(i*.100,-.008,.117),steel,.002)
    box("access_guard",(.019,.046,.036),(i*.073,-.012,.119),black,.001)
    for off in (-.021,.021):
        cyl("front_fastener",.003,.003,(i*.155+off,-.042,.141),steel,rot=F)
for sign in (-1,1):
    box("clip_face",(.006,.022,.012),(.0215*sign,-.057,.097),steel,.001)
    cyl("clip_screw",.0025,.004,(.0215*sign,-.056,.104),black,verts=20)
    cyl("wheel_pin",.003,.005,(.041*sign,-.041,.118),steel,rot=F)
    box("guide_arm",(.013,.041,.015),(.076*sign,-.033,.133),al)
    cyl("fastener",.004,.002,(.076*sign,-.038,.141),steel)
    box("inner_ledge",(.047,.09,.006),(.116*sign,-.042,.097),black)
    box("lower_stand",(.037,.15,.096),(.168*sign,.015,.01),al)
box("top_bracket",(.048,.019,.038),(0,-.041,.155),black,.005)
box("top_clamp",(.015,.029,.037),(0,-.047,.128),silver)
box("collector",(.142,.127,.006),(0,-.088,-.049),glass)
for i in (-1,1):
    box("tray_wall",(.003,.127,.018),(.069*i,-.088,-.038),glass,.001)
    box("tray_edge",(.14,.003,.018),(0,-.088+i*.062,-.038),glass,.001)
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

glb_path = GEOM_DIR / "miniflex600_xrd.glb"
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
        mats_list = [m.name if m else "renishaw_charcoal_chassis" for m in mesh.materials] or ["renishaw_charcoal_chassis"]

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
        lines = [f"# Rigaku MiniFlex600 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"xrd_diffractometer/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


static_subs, s_min, s_max = _export_group_objs(
    STATIC_PARTS, "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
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
    make_cbox("base",-.28,.28,-.198,.197,-.336,-.065),
    make_cbox("left_wall",-.28,-.199,-.198,.197,-.063,.332),
    make_cbox("right_wall",.199,.28,-.198,.197,-.063,.332),
    make_cbox("roof",-.199,.199,-.198,.197,.249,.332),
    make_cbox("back",-.199,.199,.11,.197,-.063,.249),
    make_cbox("stage",-.0355,.0355,-.1065,-.0315,.083,.091),
    make_cbox("rear_guard",-.052,.052,-.039,.11,.045,.149),
    make_cbox("upper_bracket",-.024,.024,-.0505,-.0315,.136,.174),
    make_cbox("upper_clamp",-.0075,.0075,-.0615,-.0325,.1095,.1465),
    make_cbox("front_panel",-.199,.199,-.1995,-.198,-.1425,-.0655),
    make_cbox("collector",-.071,.071,-.152,-.024,-.052,-.029),
]
for sign in (-1,1):
    x=.032*sign
    collision_boxes.append(make_cbox("clip_"+str(sign),*sorted((sign*.0185,sign*.0245)),-.068,-.046,.091,.106))
    collision_boxes.append(make_cbox("rail_"+str(sign),x-.002,x+.002,-.099,-.039,.091,.096))
    collision_boxes.append(make_cbox("external_guard_"+str(sign),*sorted((.064*sign,.196*sign)),-.048,.082,.060,.170))
    collision_boxes.append(make_cbox("side_"+str(sign),*sorted((.280*sign,.310*sign)),-.1035,.0155,-.049,.185))
for i,length in enumerate(TARGET_SIZE):
    extrema=[s_min[i], s_max[i], d_min[i]+HINGE_ORIGIN[i],d_max[i]+HINGE_ORIGIN[i]]
    if abs(max(extrema)-min(extrema)-length)>2e-6:
        raise ValueError(f"Assembly bounds mismatch: {extrema}")
def export_operation_model():
    """Unlocked right hinge, parked goniometer and loose 35 x 50 mm glass holder."""
    add=ET.SubElement
    def vec(v):
        return " ".join(f"{x:.12g}" for x in v)

    root=ET.Element("mujoco",model="MiniFlex600_6G")
    add(root,"compiler",angle="radian")
    add(root,"option",timestep=".0002",integrator="implicitfast")
    asset=add(root,"asset")
    world=add(root,"worldbody")
    case=add(world,"body",name="case")
    door=add(world,"body",name="door",pos=vec(HINGE_ORIGIN))
    add(door,"joint",name="door_angle",type="hinge",axis=vec(HINGE_AXIS),
        range=vec((0,HINGE_OPEN_RAD)),damping=".55",frictionloss=".32")
    add(door,"inertial",mass="5.5",pos="-.196 .012 0",diaginertia=".044 .071 .114")
    for body,items in ((case,static_subs),(door,door_subs)):
        for item in items:
            file=Path(item["obj"])
            add(asset,"mesh",name=file.stem,file=file.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=file.stem,rgba=vec(item["rgba"]),
                mass="0",contype="0",conaffinity="0")
    contact=dict(mass="0",rgba="0 0 0 0",solref=".002 1",friction=".50 .003 .0001")
    for item in collision_boxes:
        add(case,"geom",name=item["name"],type="box",pos=vec(item["pos"]),
            size=vec(item["half_size"]),**contact)
    add(door,"geom",name="leaf",type="box",pos="-.196 .012 0",size=".196 .012 .154",**contact)
    grip=HANDLE_CLOSED-HINGE_ORIGIN
    add(door,"geom",name="handle",type="cylinder",pos=vec(grip),size=".005 .055",**contact)
    for i,z in enumerate((-.004,.096)):
        add(door,"geom",name=f"post_{i}",type="cylinder",size=".005 .0125",
            pos=vec(Vector((-.178,-.2105,z))-HINGE_ORIGIN),euler=vec(F),**contact)
    # Inert fascia surfaces. No functional lock, controls or command signals.
    for name,pos in BUTTONS.items():
        add(case,"geom",name="fixed_"+name,type="cylinder",size=".011 .003",
            pos=vec(pos+Vector((0,.003,0))),euler=vec(F),**contact)
    add(case,"geom",name="mushroom",type="cylinder",size=".019 .0075",
        pos=".151 -.212 -.117",euler=vec(F),**contact)

    # The host bench extends in front of the device. The holder's body
    # frame is at the centre of its flat underside, matching the stage site.
    holder=add(world,"body",name="glass_holder",pos=vec((0,-.32,Z_BOTTOM)))
    add(holder,"freejoint",name="holder_free")
    glass=dict(type="box",rgba=".68 .84 .9 .61",density="2500",solref=".002 1",friction=".5 .003 .0001")
    add(holder,"geom",name="bottom",pos="0 0 .00055",size=".0175 .025 .00055",**glass)
    for s in (-1,1):
        add(holder,"geom",name=f"lip_x_{s}",pos=vec((s*.01375,0,.00135)),size=".00375 .025 .00025",**glass)
        add(holder,"geom",name=f"lip_y_{s}",pos=vec((0,s*.0175,.00135)),size=".010 .0075 .00025",**glass)
    for body,name,pos in [(door,"pull",grip),(case,"stage_top",SAMPLE_PORT),
                          (holder,"underside",(0,0,0)),(holder,"well_floor",(0,0,.0011))]:
        add(body,"site",name=name,pos=vec(pos),size=".001",rgba="0 0 0 0")
    add(add(root,"sensor"),"jointpos",name="door_position",joint="door_angle")
    path=HUB_EXPORT_DIR/"xrd_diffractometer.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8")
    return dict(mjcf=path.name,lid_joint="door_angle",lid_site="pull",support_site="stage_top",
                holder_joint="holder_free",holder_site="underside",well_site="well_floor",
                initial_state="unlocked_closed_single_stage_glass_on_host_bench",
                scope="Manual loading only. No ASC-8, motor operation, interlocks or X-rays.")


articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type": "xrd_diffractometer",
    "commercial_model": "Rigaku MiniFlex600 (sixth generation, external chiller)",
    "manual_source": "assets/miniflex600_xrd_v1/equipment_research.json",
    "real_dimensions_m": [REAL_W, REAL_D, REAL_H],
    "target_size_m": list(TARGET_SIZE),
    "normalization_scale": round(NORM_SCALE, 6),
    "normalized_size_m": [round(x, 4) for x in NORM_SIZE],
    "front_axis": [0.0, -1.0, 0.0],
    "up_axis": [0.0, 0.0, 1.0],
    "bottom_z_local_m": round(Z_BOTTOM * NORM_SCALE, 4),
    "static_submeshes": static_subs,
    "door_mechanism": {
        "kind": "hinge",
        "entry_side": "front",
        "joint_axis": list(HINGE_AXIS),
        "joint_range": [0.0, HINGE_OPEN_RAD],
        "origin_local_m": norm_pt(HINGE_ORIGIN),
        "handle_closed_local_m": norm_pt(HANDLE_CLOSED),
        "submeshes": door_subs,
    },
    "sample_port_local_m": norm_pt(SAMPLE_PORT),
    "buttons_local_m": {k:norm_pt(v) for k,v in BUTTONS.items()},
    "control_outward_normal":[0,-1,0],
    "operation_model":export_operation_model(),
    "limitations":"Estimated button centers, right hinge, opening angle and stage. No radiation, interlock or safety claims.",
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
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("miniflex600_xrd_"+name+".png"))
    bpy.ops.render.render(write_still=True)

fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(0,-3,.10),(0,0,0),.884)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(1.22,-3,.67),(0,0,0),.99)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"miniflex600_xrd.blend"),compress=True)
DOOR_PIVOT.rotation_euler.z=HINGE_OPEN_RAD
render("open",(-1.2,-3,.60),(.033,-.095,0),1.04)
render("chamber",(-.03,-1,.305),(0,-.034,.080),.435)
