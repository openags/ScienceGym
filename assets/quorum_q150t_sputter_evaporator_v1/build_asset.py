"""Quorum Q150T ES Plus. Passive sample access under the hinged top assembly.
Case dimensions, chamber ID and height, stage and active screen from product page.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "sputter_evaporator"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.205
HINGES={'head':(-.111,.212,.127)}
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
ROOT_OBJ = bpy.data.objects.new("QUORUM_Q150TES", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Quorum Q150T ES Plus"
ROOT_OBJ["device_type"] = "sputter_evaporator"


groups={}
for name in ["housing","head","sample","glass_chamber","stage"]:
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







g,h,t,c="housing","head","sample","glass_chamber"
X,Y=-.111,-.01
A=(0,math.pi/2,0)
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("borosilicate",(.76,.86,.94),roughness=.19,alpha=.19)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.19)
panel=make_material("panel",(.187,.192,.23),roughness=.41)

grey=make_material("grey",(.4,.433,.454),metallic=.25,roughness=.39)
brushed=make_material("brushed",(.61,.65,.68),metallic=.74,roughness=.27)
display=make_material("screen",(.67,.783,.92),roughness=.25)
tile=make_material("tile",(.314,.54,.799),roughness=.35)
light=make_material("indicator",(.27,.43,.931),emission_srgb=(.19,.31,.90),emission_strength=1.2)


def rounded(name,levels,mat,group,bevel=.003):
    """Rounded housing contours. Width, depth and corner transitions vary with Z."""
    verts=[]
    faces=[]
    count=36
    for z,x0,x1,y0,y1,r in levels:
        k=len(verts)
        for i,(x,y) in enumerate([(x1-r,y1-r),(x0+r,y1-r),(x0+r,y0+r),(x1-r,y0+r)]):
            for j in range(9):
                a=(i+j/8)*math.pi/2
                verts.append(_to_group_loc((x+r*math.cos(a),y+r*math.sin(a),z),group))
        if k:
            for i in range(count):
                j=(i+1)%count
                faces.append((k-count+i,k-count+j,k+j,k+i))
    faces.extend([tuple(reversed(range(count))),tuple(range(k,k+count))])
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    _register_part(obj,name,mat,group)
    add_bevel_and_wn(obj,bevel,4)
    return obj


# Silver case and single status light across the lower front.
rounded("foot",[
    (-.205,-.251,.251,-.242,.24,.068),(-.17,-.258,.258,-.25,.247,.072)],grey,g)
rounded("base",[
    (-.173,-.284,.284,-.259,.26,.057),(-.166,-.2925,.2925,-.2675,.2675,.06),
    (-.118,-.2925,.2925,-.2675,.2675,.06),(-.104,-.287,.287,-.261,.26,.065),
    (-.063,-.274,.274,-.172,.246,.048)],silver,g,.004)
shell(g,"led",(-.080,-.252,-.196),(.08,-.248,-.181),light,.001,False)
contacts[g].append(make_cbox("base",-.2925,.2925,-.2675,.2675,-.205,-.063))

# Right instrument console, 115.5 x 86.4 mm active area.
C=.163
theta=math.pi/6
origin=Vector((C,-.134,.068))
N=Vector((0,-math.sin(theta),math.cos(theta)))
U=Vector((0,math.cos(theta),math.sin(theta)))
R=(theta,0,0)
def on_screen(x,y,z):
    return origin+Vector((x,0,0))+U*y+N*z
def rise(y):
    return origin.z+(y-origin.y)*math.tan(theta)
rounded("console",[
    (-.125,.039,.292,-.236,.24,.048),
    (rise(-.232),.040,.289,-.232,.24,.045),
    (rise(-.032),.058,.272,-.032,.221,.028)],silver,g,.006)
box("recess",(.135,.107,.009),on_screen(0,0,.002),brushed,.003,rot=R,group=g)
box("bezel",(.123,.094,.003),on_screen(0,0,.007),black,.001,rot=R,group=g)
box("display",(.1155,.0864,.001),on_screen(0,0,.009),display,0,rot=R,group=g)
for i in range(3):
    for j in range(4):
        box("screen_tile",(.034,.016,.00015),on_screen((i-1)*.037,(j-1.5)*.018+.005,.00955),
            tile,.00004,rot=R,group=g)
for y,name in [(.077,"Quorum"),(-.079,"Q150T ES plus")]:
    box("badge",(.09,.022,.003),on_screen(0,y,.003),blue,.0008,rot=R,group=g)
    label("legend",name,on_screen(0,y,.0048),.011,white,R,.00012,group=g)
contacts[g].append(make_cbox("console",.04,.289,-.232,.24,-.093,.011))
contacts[g].append(make_cbox("rear_console",.058,.272,-.032,.221,.011,.1269))

# The chamber wall is a through ring, never a solid collision cylinder.
cyl("flange",.098,.017,(X,Y,-.0545),brushed,96,.001,group=g)
make_ring("base_gasket",.081,.088,.010,(X,Y,-.041),black,96,group=c)
make_ring("borosilicate",.075,.081,.127,(X,Y,.0175),poly,128,bevel=.0006,group=c)
make_ring("upper_gasket",.081,.086,.010,(X,Y,.076),black,96,group=c)
make_ring("lip",.075,.086,.003,(X,Y,.0825),black,96,group=c)
# Standard stage 10067, collar adjusted for a 60 mm working height.
make_ring("drive_spigot",.0045,.008,.034,(X,Y,-.029),steel,64,bevel=.0002,group=g)
cyl("shaft",.004,.045,(X,Y,-.0145),steel,48,.00015,group="stage")
cyl("collar",.010,.008,(X,Y,-.008),steel,48,.00015,group="stage")
cyl("stage",.025,.006,(X,Y,.011),brushed,72,.0004,group="stage")
cyl("coupon",.0175,.001,(X,Y,.0145),stone,60,.00012,group=t)
# Top assembly. The exterior latch is distinct from the logo and LED.
shell(g,"hinge_post",(-.154,.17,-.063),(-.068,.24,.127),brushed,.01)
cyl("pivot",.015,.102,(X,.212,.127),steel,36,.002,A,group=h)
shell(h,"link",(X-.052,.052,.113),(X+.052,.164,.155),grey,.005)
for side in (-1,1):
    x=X+side*.048
    shell(h,f"fork_{side}",(x-.004,.164,.113),(x+.004,.212,.155),grey,.001)
cyl("head_seal",.089,.014,(X,Y,.091),steel,96,.001,group=h)
rounded("head_housing",[
    (.098,X-.082,X+.082,-.092,.124,.019),
    (.142,X-.082,X+.082,-.092,.124,.019),
    (.186,X-.079,X+.079,-.061,.121,.025),
    (.201,X-.073,X+.073,-.026,.107,.026)],grey,h,.004)
shell(h,"top_insert",(X-.026,-.018,.199),(X+.026,.074,.205),brushed,.002,False)
shell(h,"latch_plate",(X-.018,-.1,.088),(X+.018,-.082,.109),black,.001)
cyl("catch",.010,.009,(X,-.1015,.099),steel,36,.001,F,group=h)
contacts[h].append(make_cbox("grip",-.01,.01,-.318,-.309,-.038,-.018))
contacts[h].append(make_cbox("housing",-.082,.082,-.304,-.088,-.029,.074))
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "quorum_q150t_sputter_evaporator.glb"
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
        lines = [f"# Quorum Q150T ES Plus {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"sputter_evaporator/{fn}",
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



contract={
    "schema":"sciencegym.q150.articulation.v1","device_type":"sputter_evaporator",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.585,.535,.410],
    "dimension_scope":"Q150T ES Plus closed case per Quorum product page. External pump excluded.",
    "dimension_status":"official_case_open_height_chamber_display_stage",
    "estimated_features":"Wall thickness, mounting, hinge, latch, support post, stage elevation, screen tilt and external contours",
    "manual_source":"assets/quorum_q150t_sputter_evaporator_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "hinge":{"origin_m":HINGES[h],"axis":[-1,0,0],"open_rad":math.pi/2},
    "annulus_format":"x y z inner_radius outer_radius full_height",
    "annulus_contacts_m":{"glass_chamber":[[X,Y,-.041,.075,.088,.010],
        [X,Y,.0175,.075,.081,.107],[X,Y,.0775,.075,.086,.013]],
        "housing":[[X,Y,-.029,.0045,.008,.034]]},
    "cylinder_format":"x y z radius full_height",
    "cylinder_contacts_m":{"housing":[[X,Y,-.0545,.098,.017]],
        "stage":[[X,Y,-.0145,.004,.045],[X,Y,-.008,.010,.008],[X,Y,.011,.025,.006]],
        "sample":[[X,Y,.0145,.0175,.001]],"head":[[0,-.222,-.036,.089,.014]]},
    "touch_surface":{"center_m":list(on_screen(0,0,.0095)),"normal":list(N),"active_wh_m":[.1155,.0864]},
    "stage_center_m":[X,Y,.014],"sample_port_local_m":[X,Y,.014],
    "door_mechanism":dict(kind="hinge",origin_local_m=HINGES[h],joint_axis=[-1,0,0],
                          joint_range=[0.,math.pi/2],entry_side="top",submeshes=submeshes[h])}


def export_operation_model():
    """Start at the open stop, with the chamber and stage seated under gravity."""
    add=ET.SubElement
    def vec(values):
        return " ".join(f"{v:.12g}" for v in values)

    root=ET.Element("mujoco",model="Q150T_ES_Plus")
    add(root,"compiler",angle="radian")
    add(root,"option",timestep=".0002",integrator="implicitfast")
    asset=add(root,"asset")
    world=add(root,"worldbody")
    response=dict(rgba="0 0 0 0",mass="0",solref=".002 1",friction=".55 .004 .0001")

    def ring(body,name,pos,inner,outer,length,count=20):
        # Each prism covers a single sector. A single concave mesh would
        # close both the chamber and the shaft socket during convexification.
        half=math.pi/count
        vertices=[v for z in (-length/2,length/2)
                  for r in (inner,outer*math.cos(half)) for side in (-1,1)
                  for v in (r,side*r*math.tan(half),z)]
        add(asset,"mesh",name=name,vertex=vec(vertices))
        for i in range(count):
            add(body,"geom",name=f"{name}_{i}",type="mesh",mesh=name,pos=vec(pos),
                quat=vec((math.cos(i*half),0,0,math.sin(i*half))),**response)

    def site(body,name,pos):
        add(body,"site",name=name,pos=vec(pos),size=".002",rgba="0 0 0 0")

    for group in (g,h,c,"stage"):
        # Only head OBJs were exported in a hinge-local frame.
        offset=Vector({"stage":(X,Y,.014),c:(X,Y,.0175)}.get(group,(0.,0.,0.)))
        body=add(world,"body",name=group,pos=vec(HINGES.get(group,offset)))
        if group==h:
            body.set("quat","0.707106781187 -0.707106781187 0 0")
            add(body,"joint",name="cover_angle",type="hinge",axis="-1 0 0",
                ref=str(math.pi/2),range=vec((0,math.pi/2)),damping=".65",frictionloss=".18")
            add(body,"inertial",mass="3",pos="0 -.18 .012",diaginertia=".017 .008 .022")
            site(body,"cover_grip",(0,-.318,-.028))
        elif group in (c,"stage"):
            add(body,"freejoint",name=group+"_free")
            if group==c:
                add(body,"inertial",mass=".85",pos="0 0 0",diaginertia=".0038 .0038 .0052")
                site(body,"mouth",(0,0,.0665))
            else:
                add(body,"inertial",mass=".13",pos="0 0 -.010",diaginertia=".00003 .00003 .00004")
                site(body,"stage_surface",(0,0,0))
        else:
            site(body,"socket",(X,Y,-.012))
            add(body,"geom",name="screen",type="box",pos=vec(on_screen(0,0,.009)),
                size=".05775 .0432 .0005",euler=vec(R),**response)
        for item in submeshes[group]:
            file=Path(item["obj"])
            add(asset,"mesh",name=file.stem,file=file.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=file.stem,pos=vec(-offset),rgba=vec(item["rgba"]),
                contype="0",conaffinity="0",mass="0")
        for box in contacts[group]:
            add(body,"geom",name=box["name"],type="box",size=vec(box["half_size"]),
                pos=vec(Vector(box["pos"])-offset),**response)
        for i,(x,y,z,ri,ro,l) in enumerate(contract["annulus_contacts_m"].get(group,[])):
            ring(body,f"{group}_ring_{i}",Vector((x,y,z))-offset,ri,ro,l)
        for label,(x,y,z,r,l) in zip({g:["flange"],h:["seal"],c:[],
                "stage":["shaft","collar","platform"]}[group],
                contract["cylinder_contacts_m"].get(group,[]),strict=True):
            add(body,"geom",name=label,type="cylinder",pos=vec(Vector((x,y,z))-offset),
                size=vec((r,l/2)),**response)
    add(add(root,"sensor"),"jointpos",name="cover_position",joint="cover_angle")
    path=HUB_EXPORT_DIR/"sputter_evaporator.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8")
    return dict(mjcf=path.name,lid_joint="cover_angle",lid_site="cover_grip",
                chamber_joint="glass_chamber_free",mouth_site="mouth",stage_joint="stage_free",
                support_site="stage_surface",socket_site="socket",initial_state="open_unlatched",
                scope="Passive loading only. Collar fixed on shaft. Mechanical parameters estimated.")


contract["operation_model"]=export_operation_model()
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
    scene.render.filepath=str(EVIDENCE_DIR / ("quorum_q150t_sputter_evaporator_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.85,-3,1.21),(0,0,0),.902)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(-.14,-3,1.08),(0,0,0),.825)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"quorum_q150t_sputter_evaporator.blend"),compress=True)
groups[h].rotation_euler.x=-contract["hinge"]["open_rad"]
render("open",(-1.03,-3,1.99),(0,0,.093),1.167)
