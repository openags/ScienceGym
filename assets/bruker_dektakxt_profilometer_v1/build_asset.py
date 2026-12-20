"""Bruker DektakXT with motorized XY option and acrylic environmental enclosure.
Use the engineering figure callouts, with the B516 Rev A0 discrepancy recorded.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "stylus_profilometer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.2225
HINGES={'door':(0,.015,.2165)}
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
ROOT_OBJ = bpy.data.objects.new("BRUKER_DEKTAKXT", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Bruker DektakXT enclosed, automated XY stage"
ROOT_OBJ["device_type"] = "stylus_profilometer"


groups={}
for name in ["frame","enclosure","table","door","sample"]:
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





g,e,t,h="frame","enclosure","table","door"
UNLOAD_Y=-.055  # Vision64 Unload Sample, Bruker User Manual p. 3-4
contact_hulls=[]
cobalt=make_material("cobalt",(.075,.233,.355),metallic=.38,roughness=.42)
indigo=make_material("indigo",(.061,.118,.21),metallic=.43,roughness=.29)
grey=make_material("stage_grey",(.21,.215,.223),roughness=.36)
smoke=make_material("acrylic",(.13,.158,.167),roughness=.22,alpha=.45)
smoke.surface_render_method="BLENDED"
smoke.diffuse_color=(*smoke.diffuse_color[:3],.45)
rubin=make_material("locator",(.67,.058,.048),roughness=.44)
A=(0,math.pi/2,0)


def sweep(name,sections,mat,group,b=.001):
    """Connect matching four-point section contours."""
    verts=[_to_group_loc(p,group) for section in sections for p in section]
    faces=[(3,2,1,0)]
    for k in range(4,len(verts),4):
        for i in range(4):
            j=(i+1)%4
            faces.append((k-4+i,k-4+j,k+j,k+i))
    k=len(verts)-4
    faces.append((k,k+1,k+2,k+3))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    bm=bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    _register_part(obj,name,mat,group)
    add_bevel_and_wn(obj,b)
    return obj


# Bare instrument datum and single continuous arch. Manual Fig 2-3 auto chuck.
for x in (-.238,.238):
    for y in (-.174625,.174625):
        cyl("foot",.023,.006,(x,y,-.2195),black,group=g)
shell(g,"plinth",(-.2745,-.2275,-.2165),(.2745,.2275,-.151),cobalt,.01)
shell(g,"scan_track",(-.213,-.056,-.151),(.213,.176,-.134),indigo,.007)
for sign in [-1,1]:
    x=sign*.241
    box("pillar",(.044,.061,.119),(x,0,-.0915),stone,.005,group=g)
    sections=[]
    for i in range(31):
        a=math.pi*i/60
        sections.append([(sign*(.097+r*math.cos(a)),y,-.032+r*math.sin(a))
                        for r,y in [(.122,-.0305),(.166,-.0305),(.166,.0305),(.122,.0305)]])
    sweep("arch",sections,stone,g,.004)
    for k in range(0,30,5):
        contact_hulls.append((g,f"arch_{sign}_{k}",sections[k]+sections[k+5]))
    contacts[g].append(make_cbox("pillar",x-.022,x+.022,-.0305,.0305,-.151,-.032))
# The closed sloping window limits the upper housing's forward extent.
# The stylus and sensor stay on the scan datum.
shell(g,"tower",(-.107,-.049,.041),(.107,.101,.140),indigo,.01)
shell(g,"cap",(-.112,-.054,.134),(.112,.106,.1495),cobalt,.005)
label("logo","BRUKER",(0,-.0495,.085),.015,ivory,group=g)
cyl("sensor_housing",.034,.023,(0,0,.030),black,48,.003,group=g)
shell(g,"stylus_carrier",(-.009,-.012,.012),(.009,.012,.02),steel)
cyl("probe",.0008,.007,(0,0,.0085),steel,20,.0001,group=g)
cyl("locator",.001,.001,(0,0,.005),rubin,20,.0001,group=g)

for i in range(2):
    shell(t,"linear_stage",(-.119+i*.016,-.104,-.148+i*.017),(.119-i*.016,.115,-.131+i*.017),grey,.002)
shell(t,"carriage",(-.093,-.082,-.114),(.093,.082,-.081),black,.003)
cyl("level_knob",.014,.028,(0,-.096,-.097),grey,40,.001,F,group=t)
cyl("level_hub",.008,.006,(0,-.112,-.097),steel,36,.001,F,group=t)
cyl("chuck_base",.074,.014,(0,0,-.074),grey,60,group=t)
cyl("vacuum_chuck",.1015,.007,(0,0,-.0635),cobalt,96,.0008,group=t)
for r in [.026,.051,.076,.094]:
    make_ring("groove",r-.0005,r,.00012,(0,0,-.06),indigo,88,bevel=0,group=t)
for i in range(8):
    a=i*math.pi/4
    box("radial_track",(.001,.091,.0001),(.048*math.sin(a),-.048*math.cos(a),-.05994),
        steel,.00003,rot=(0,0,a),group=t)
shell("sample","coupon",(-.018,-.018,-.05989),(.018,.018,-.05889),stone,.00015)

# Keep both the gallery and the operation model in the parked unload pose.
for group in (t,"sample"):
    groups[group].location.y=UNLOAD_Y
    for contact in contacts[group]:
        contact["pos"][1]+=UNLOAD_Y

# No integral front keys. EMO is a separate box (User Manual Fig 2-10).
shell(e,"apron",(-.297,-.254,-.2225),(.297,-.238,-.085),ivory,.005)
label("model","DektakXT",(-.164,-.2543,-.156),.029,blue,group=e)
label("name","BRUKER",(.204,-.2545,-.13),.017,black,group=e)
for sign in (-1,1):
    sections=[]
    for z,front,back,outer,inner in [
            (-.2225,-.252,.273,.297,.282),(-.084,-.251,.273,.294,.28),
            (-.007,-.25,.271,.292,.278),(.145,-.067,.235,.262,.245),
            (.191,-.011,.209,.222,.19),(.211,.014,.182,.19,.172)]:
        sections.append([(sign*outer,front,z),(sign*inner,front,z),
                         (sign*inner,back,z),(sign*outer,back,z)])
    sweep("side_shell",sections,ivory,e,.003)
    for k in range(2,len(sections)-1):
        contact_hulls.append((e,f"side_{sign}_{k}",sections[k]+sections[k+1]))
    x=sign*.285
    contacts[e].append(make_cbox("side_panel",x-.009,x+.009,-.245,.263,-.2225,-.007))
    rim=[]
    for y,z,wi,wo in [(-.25,-.085,.257,.292),(-.25,-.007,.257,.292),
                         (-.067,.145,.201,.262),(-.011,.191,.184,.222),(.013,.211,.177,.19)]:
        rim.append([(sign*x,y+offset,z) for x,offset in [(wi,0),(wo,0),(wo,.023),(wi,.023)]])
    sweep("jamb",rim,ivory,e,.001)
    for k in range(len(rim)-1):
        contact_hulls.append((e,f"edge_{sign}_{k}",rim[k]+rim[k+1]))
shell(e,"rear",(-.289,.256,-.2225),(.289,.273,-.007),ivory,.005)
sections=[]
for y,z,w in [(.256,-.007,.287),(.222,.145,.255),(.195,.191,.216),(.161,.211,.188)]:
    sections.append([(x,y+offset,z) for x,offset in [(-w,0),(w,0),(w,.015),(-w,.015)]])
sweep("back_curve",sections,ivory,e,.001)
for k in range(len(sections)-1):
    contact_hulls.append((e,f"back_{k}",sections[k]+sections[k+1]))
shell(e,"roof",(-.188,.022,.201),(.188,.181,.215),ivory,.005)
# Acrylic hatch folded from the front sill over the sloping face.
window=[
    [(-w,y,z),(w,y,z),(w,y+.006,z),(-w,y+.006,z)]
    for w,y,z in [(.255,-.251,-.082),(.255,-.251,-.007),(.174,.010,.214)]]
sweep("acrylic_door",window,smoke,h,.0008)
contact_hulls.append((h,"sloping_pane",window[1]+window[2]))
for sign in [-1,1]:
    cyl("hinge",.006,.024,(sign*.103,.015,.2165),steel,32,.0003,A,group=h)
    box("strap",(.019,.022,.005),(sign*.103,.01,.211),dark,.001,group=h)
    shell(h,"standoff",(sign*.122-.004,-.273,-.018),(sign*.122+.004,-.249,-.010),steel,.001)
shell(h,"grip",(-.126,-.273,-.018),(.126,-.265,-.010),steel,.002)
contacts[h].append(make_cbox("window",-.255,.255,-.266,-.260,-.2985,-.2235))
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "bruker_dektakxt_profilometer.glb"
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
        lines = [f"# Bruker DektakXT enclosed, automated XY stage {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"stylus_profilometer/{fn}",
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
    """Passive acrylic hatch. Powered axes are stationary at Unload Sample."""
    root=ET.Element("mujoco",model="DektakXT")
    add=ET.SubElement
    def vec(xs):
        return " ".join(f"{x:.12g}" for x in xs)

    add(root,"compiler",angle="radian")
    add(root,"option",timestep=".0002",integrator="implicitfast")
    asset=add(root,"asset")
    world=add(root,"worldbody")
    fixed=add(world,"body",name="instrument")
    door=add(world,"body",name="door",pos=vec(HINGES[h]))
    add(door,"joint",type="hinge",name="door_angle",axis="-1 0 0",range=vec((0,math.pi/2)),
        damping=".35",frictionloss=".25")
    add(door,"inertial",mass="1.46",pos="0 -.16 -.14",diaginertia=".026 .043 .044")
    add(door,"site",name="handle",pos=vec(_to_group_loc((0,-.269,-.014),h)),size=".002",rgba="0 0 0 0")
    add(fixed,"site",name="chuck_surface",pos=vec((0,UNLOAD_Y,-.060)),size=".002",rgba="0 0 0 0")
    add(add(root,"sensor"),"jointpos",name="door_position",joint="door_angle")
    contact=dict(mass="0",rgba="0 0 0 0",friction=".5 .004 .0001",solref=".002 1")
    for group in (g,e,t,h):
        body=door if group==h else fixed
        for item in submeshes[group]:
            file=Path(item["obj"])
            add(asset,"mesh",name=file.stem,file=file.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=file.stem,rgba=vec(item["rgba"]),
                mass="0",contype="0",conaffinity="0")
        for i,item in enumerate(contacts[group]):
            add(body,"geom",type="box",name=f"{item['name']}_{i}",size=vec(item["half_size"]),
                pos=vec(item["pos"]),**contact)
    for group,name,points in contact_hulls:
        vertices=[v for point in points for v in _to_group_loc(point,group)]
        add(asset,"mesh",name=name,vertex=vec(vertices))
        add(door if group==h else fixed,"geom",type="mesh",name=name,mesh=name,**contact)
    for name,radius,height,y,z in [
            ("chuck",.1015,.007,UNLOAD_Y,-.0635),("chuck_base",.074,.014,UNLOAD_Y,-.074),
            ("sensor_housing",.034,.023,0,.030),("stylus",.001,.0075,0,.00825),
            ("level_knob",.014,.028,UNLOAD_Y-.096,-.097),("level_hub",.008,.006,UNLOAD_Y-.112,-.097)]:
        add(fixed,"geom",type="cylinder",name=name,pos=vec((0,y,z)),size=vec((radius,height/2)),
            euler=vec(F if name.startswith("level_") else (0,0,0)),**contact)
    path=HUB_EXPORT_DIR/"stylus_profilometer.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8")
    return dict(mjcf=path.name,lid_joint="door_angle",lid_site="handle",support_site="chuck_surface",
                initial_state="door_closed_tower_raised_stage_forward_55mm",
                scope="Dry loading. Fixed motorized axes. No chuck suction or scan. Hinge response estimated.")


contract={
    "schema":"sciencegym.dektak.articulation.v1","device_type":"stylus_profilometer",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.594,.546,.445],
    "dimension_scope":"Facility Specification Figures 1 and 2. Enclosed, door closed. Height at hinge top.",
    "dimension_status":"official_figure_callouts_conflicting_brochure",
    "alternative_brochure_wdh_m":[.585,.55,.445],
    "estimated_features":"Hinge pivot and travel, chuck location, clearances, stylus and grip",
    "manual_source":"assets/bruker_dektakxt_profilometer_v1/equipment_research.json",
    "static_submeshes":submeshes[g]+submeshes[e]+submeshes[t],"collision_boxes_by_group_local":contacts,
    "cylinder_contact_table":{"radius_m":.1015,"height_m":.007,"center_m":[0,UNLOAD_Y,-.0635]},
    "door_mechanism":dict(kind="hinge",origin_local_m=HINGES[h],joint_axis=[-1,0,0],
                          joint_range=[0,math.pi/2],entry_side="front",
                          handle_closed_local_m=[0,-.269,-.014],submeshes=submeshes[h]),
    "stage_center_m":[0,UNLOAD_Y,-.06],"sample_port_local_m":[0,UNLOAD_Y,-.06],
    "coupon_dimensions_m":[.036,.036,.001],"operation_model":export_operation_model()}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("bruker_dektakxt_profilometer_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-1,-3,.78),(0,0,-.015),.94)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(-.21,-3,.56),(0,0,-.01),.863)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"bruker_dektakxt_profilometer.blend"),compress=True)
groups[h].rotation_euler.x=-math.pi/2
render("open",(-1.12,-3,.41),(0,0,.115),1.16)
render("stage",(.2,-3,.37),(0,0,.005),.55)
