"""Laurell WS-650-23 NPP desktop. Dimensional drawing 10077301 B.
Exact unit reference: WS-650Mz-23NPPB at NIT Calicut. Local profiles estimated.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "spin_coater"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.14732
HINGES={'lid':(-.0635,.133,.091533)}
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
ROOT_OBJ = bpy.data.objects.new("LAURELL_WS650", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Laurell WS-650Mz-23NPPB"
ROOT_OBJ["device_type"] = "spin_coater"


groups={}
for name in ["housing","lid","wafer"]:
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






g,h,t="housing","lid","wafer"
X=-.0635
A=(0,math.pi/2,0)
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("window",(.76,.86,.94),roughness=.19,alpha=.31)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.31)
panel=make_material("panel",(.187,.192,.23),roughness=.41)
green=make_material("indicator",(.061,.656,.399),emission_srgb=(.046,.44,.252),emission_strength=.67)
red=make_material("badge",(.746,.179,.182),roughness=.43)



pp=make_material("natural_pp",(.90,.90,.865),roughness=.48)
silicon=make_material("silicon",(.136,.165,.212),roughness=.22,metallic=.55)
magenta=make_material("magenta",(.78,.045,.39))
key=make_material("mode_key",(.21,.22,.46))
yellow=make_material("yellow",(.96,.82,.18))
# Desktop 23 case. Closed OD 10 in. The lower body does not cap the bowl.
for x in [X-.075,X+.075]:
    for y in [-.075,.075]:
        cyl("foot",.011,.010,(x,y,-.14232),dark,group=g)
cyl("drive_body",.127,.121,(X,0,-.07682),pp,112,.002,group=g)
make_ring("process_bowl",.106,.127,.07132,(X,0,.01934),pp,112,bevel=.0018,group=g)
cyl("bowl_floor",.106,.003,(X,0,-.01482),stone,96,group=g)
cyl("spindle",.014,.037,(X,0,.00518),steel,group=g)
cyl("chuck",.032,.009,(X,0,.02818),black,64,.001,group=g)
cyl("example_150mm",.075,.0007,(X,0,.03303),silicon,112,.00012,group=t)
# Rear rigid exhaust connection. Loose hoses excluded from the reference depth.
cyl("exhaust",.028,.109,(X,.172,.002),pp,48,.001,F,group=g)
cyl("elbow",.031,.125,(X,.22218,-.032),pp,56,.004,group=g)
cyl("coupling",.053,.019,(X,.22218,-.066),pp,56,.001,group=g)
cyl("outlet",.041,.057,(X,.22218,-.10),pp,56,.001,group=g)
contacts[g].append(make_cbox("rear",X-.053,X+.053,.118,.27518,-.129,.03))
# Rear hinge and front latch. The pivot is fitted to the drawn open height.
shell(g,"hinge_base",(X-.064,.102,.027),(X+.064,.149,.056),pp,.003)
for side in [-1,1]:
    x=X+side*.055
    shell(g,"pivot_support",(x-.012,.128,.038),(x+.012,.148,.103),pp,.002)
    cyl("axle",.005,.027,(x,.133,.091533),steel,28,.0003,A,group=g)
shell(h,"hinge_link",(X-.041,.114,.063),(X+.041,.144,.104),pp)
shell(g,"latch_base",(X-.026,-.145,-.035),(X+.026,-.122,.055),pp,.001)
shell(h,"handle",(X-.026,-.149,.056),(X+.026,-.123,.079),white,.0001)
make_ring("lid_skirt",.111,.127,.084,(X,0,.098),pp,112,bevel=.0015,group=h)
make_ring("window_retainer",.105,.127,.00732,(X,0,.14366),pp,112,bevel=.0008,group=h)
make_ring("transparent_window",.010,.109,.005,(X,0,.1425),poly,112,bevel=.0004,group=h)
cyl("plug",.017,.006,(X,0,.14432),pp,48,.001,group=h)
for i in range(10):
    a=i*math.tau/10
    cyl("retainer_screw",.0022,.0004,(X+.116*math.cos(a),.116*math.sin(a),.14712),
        steel,18,.0001,group=h)
for i,ch in enumerate("WS-650Mz-23NPPB"):
    a=(i-7)*.059
    label("model",ch,(X+.1272*math.sin(a),-.1272*math.cos(a),.126),.011,black,
          (math.pi/2,0,a),.00008,group=h)
for side in [-1,1]:
    for group,z in [(h,.087),(g,.015)]:
        a=side*.39
        loc=(X+.1274*math.sin(a),-.1274*math.cos(a),z)
        cyl("warning_mark",.014,.00025,loc,yellow,3,.00005,(math.pi/2,0,a),group=group)
        label("warning_symbol","!",(X+.128*math.sin(a),-.128*math.cos(a),z),
              .012,black,(math.pi/2,0,a),.00008,group=group)
box("serial",(.032,.001,.018),(X,-.145,.002),magenta,.0003,group=g)
# Right-side 650 membrane controller. Mapping from Laurell's 650-controller_l.jpg.
shell(g,"panel_bracket",(.061,-.017,-.072),(.093,.021,-.023),pp)
origin=Vector((.131,-.011,-.041))
tilt=.115
N=Vector((0,-math.cos(tilt),math.sin(tilt)))
U=Vector((0,math.sin(tilt),math.cos(tilt)))
R=(math.pi/2-tilt,0,0)
def panel_point(x,y,z):
    return origin+Vector((x,0,0))+U*y+N*z
def patch(name,w,l,x,y,z,mat,th=.00035):
    box(name,(w,l,th),panel_point(x,y,z),mat,.0001,rot=R,group=g)
def word(txt,x,y,z,size,mat):
    label("legend",txt,panel_point(x,y,z),size,mat,R,.000025,group=g)
box("controller",(.119,.157,.037),origin,pp,.003,rot=R,group=g)
contacts[g].append(make_cbox("controller",.0715,.1905,-.040,.016,-.122,.04))
patch("edge",.114,.152,0,0,.0185,black)
patch("face",.111,.149,0,0,.0189,stone)
word("Laurell",-.036,.069,.01925,.007,magenta)
patch("display_border",.087,.050,0,.036,.01925,black)
patch("display",.083,.045,0,.036,.0197,panel)
controls={}
def pad(name,x,y,w=.015,l=.012,mat=white,ink=black):
    patch("outline",w,l,x,y,.01925,dark)
    patch("pad",w-.0008,l-.0008,x,y,.01965,mat)
    word(name,x,y,.01995,.0036 if len(name)>3 else .005,ink)
    controls[name]=list(panel_point(x,y,.01983))
for i,name in enumerate(["SELECT","RUN","EDIT","INFO"]):
    pad(name,-.042,.002-.015*i,.016,.013,key,white)
for i,name in enumerate(["F1","F2"]):
    pad(name,.027+i*.017,.002)
pad("VAC",0,.002,.015,.014,dark,white)
for x,y,name in [(0,-.02,"UP"),(-.017,-.036,"<"),(0,-.036,"DN"),(.017,-.036,">"),
                 (.043,-.020,"PgUp"),(.043,-.036,"PgDn")]:
    pad(name,x,y)
for i,(name,ink) in enumerate([("START",green),("STOP",red),("PAUSE",black),("REV",black),("FWD",black)]):
    pad(name,-.042+.021*i,-.061,.018,.016,white,ink)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "laurell_ws650_spincoater.glb"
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
        lines = [f"# Laurell WS-650Mz-23NPPB {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"spin_coater/{fn}",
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



def export_loading_model(spec):
    """Stationary, unlatched sample loading with a freely supported wafer."""
    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    root=ET.Element("mujoco",model="laurell_ws650_loading")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name=g)
    pivot=Vector(spec["hinge"]["origin_m"])
    lid=ET.SubElement(base,"body",name=h,pos=vec(pivot),gravcomp="1")
    ET.SubElement(lid,"joint",name="lid_angle",type="hinge",axis=vec(spec["hinge"]["axis"]),
                  range=vec((0,spec["hinge"]["open_rad"])),damping=".08",frictionloss=".04",solreflimit=".001 1")
    ET.SubElement(lid,"inertial",mass="1.1",pos="0 -.133 .018",diaginertia=".009 .009 .015")
    ET.SubElement(ET.SubElement(root,"sensor"),"jointpos",name="lid_angle_rad",joint="lid_angle")
    center=Vector(spec["cylinder_contacts_m"][t][0][:3])
    wafer=ET.SubElement(world,"body",name=t,pos=vec(center))
    ET.SubElement(wafer,"freejoint",name="wafer_free")

    def contact(body,name,pos,kind,**attrs):
        ET.SubElement(body,"geom",name=name,pos=vec(pos),type=kind,group="3",rgba="0 0 0 0",
                      solref=".001 1",solimp=".999 .9999 .00001",**attrs)

    names={g:("bowl_base","exposed_post","chuck"),h:("lid_window",),t:("sample_disk",)}
    for key,body in ((g,base),(h,lid),(t,wafer)):
        shift=center if key==t else Vector((0,0,0))
        for part in spec["submeshes_by_group"][key]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,pos=vec(-shift),rgba=vec(part["rgba"]),
                          group="2",contype="0",conaffinity="0",mass="0")
        for i,item in enumerate(spec["collision_boxes_by_group_local"][key]):
            contact(body,item["name"]+f"_{i}",item["pos"],"box",size=vec(item["half_size"]))
        for name,cylinder in zip(names[key],spec["cylinder_contacts_m"][key],strict=True):
            x,y,z,r,height=cylinder
            contact(body,name,Vector((x,y,z))-shift,"cylinder",size=vec((r,height/2)),density="2330")

        # Reuse one convex sector per ring so that the mouth and lid stay hollow.
        for x,y,z,inner,outer,height in spec["annulus_contacts_m"].get(key,[]):
            mesh=key+"_sector"
            angle=math.tau/32
            points=[(r*math.cos(a),r*math.sin(a),dz) for r in (inner,outer)
                    for a in (0,angle) for dz in (-height/2,height/2)]
            ET.SubElement(assets,"mesh",name=mesh,vertex=vec(v for pt in points for v in pt))
            for i in range(32):
                contact(body,mesh+f"_{i}",(x,y,z),"mesh",mesh=mesh,euler=vec((0,0,i*angle)))

    for body,name,pos in ((base,"chuck_top",spec["chuck_center_m"]),(wafer,"wafer_center",(0,0,0)),
                          (lid,"lift_edge",Vector((X,-.147,.056))-pivot),
                          (lid,"press_handle",Vector((X,-.139,.079))-pivot)):
        ET.SubElement(body,"site",name=name,pos=vec(pos),size=".001",group="4")
    path=HUB_EXPORT_DIR/"spin_coater.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,lid_joint="lid_angle",lid_sites=["lift_edge","press_handle"],
                sample_joint="wafer_free",sample_center="wafer_center",support_site="chuck_top",
                state="unlatched, stationary, free wafer resting on chuck without suction")


contract={
    "schema":"sciencegym.ws650.geometry_study.v1","device_type":"spin_coater",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.381,.42418,.29464],
    "dimension_scope":"Closed desktop WS-650-23NPP per 10077301 Rev B. Inch callouts govern. No free hose or dispenser.",
    "dimension_status":"official_desktop_family_reference_not_suffix_measurement",
    "estimated_features":"Pivot position, handle, latch, chamber profile, window, exhaust, controller alignment and chuck",
    "manual_source":"assets/laurell_ws650_spincoater_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "hinge":{"origin_m":HINGES[h],"axis":[-1,0,0],"open_rad":math.radians(75)},
    "cylinder_format":"x y z radius full_height",
    "cylinder_contacts_m":{"housing":[[X,0,-.07532,.127,.124],[X,0,.00518,.014,.037],[X,0,.02818,.032,.009]],
        "wafer":[[X,0,.03303,.075,.0007]],"lid":[[0,-.133,.0516,.127,.008]]},
    "annulus_format":"x y z inner_radius outer_radius full_height",
    "annulus_contacts_m":{"housing":[[X,0,.01934,.106,.127,.07132]],"lid":[[0,-.133,.006467,.111,.127,.084]]},
    "controls_m":controls,"panel_normal":list(N),
    "chuck_center_m":[X,0,.03268],"test_wafer_diameter_m":.15,
    "registration_status":"geometry_study_only_do_not_deploy"}
contract["operation_model"]=export_loading_model(contract)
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
    scene.render.filepath=str(EVIDENCE_DIR / ("laurell_ws650_spincoater_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.96,-3,1.18),(0,.027,0),.626)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(.45,-3,.82),(0,.014,0),.564)
render("controls",(.131,-3,.307),origin,.226)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"laurell_ws650_spincoater.blend"),compress=True)
groups[h].rotation_euler.x=-contract["hinge"]["open_rad"]
render("open",(1.66,-3,1.81),(0,.033,.087),.92)
