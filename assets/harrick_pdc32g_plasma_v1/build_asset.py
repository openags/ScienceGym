"""Harrick Plasma PDC-32G-2 (230 V). Ambient loading model in metres."""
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "plasma_cleaner"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.10795
HINGES={'door':(-.098,-.111,.032)}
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
ROOT_OBJ = bpy.data.objects.new("HARRICK_PDC32G_PLASMA", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Harrick Plasma PDC-32G-2 (230 V)"
ROOT_OBJ["device_type"] = "plasma_cleaner"


groups={}
for name in ["housing","door","sample"]:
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







g,h,t="housing","door","sample"
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("borosilicate",(.76,.86,.94),roughness=.19,alpha=.19)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.19)
panel=make_material("panel",(.187,.192,.23),roughness=.41)

grey=make_material("grey",(.4,.433,.454),metallic=.25,roughness=.39)
brushed=make_material("brushed",(.61,.65,.68),metallic=.74,roughness=.27)
red=make_material("red",(.79,.115,.08))

X,Z=-.025,.032
cream=make_material("cream",(.84,.80,.705),roughness=.53)
gold=make_material("valve",(.77,.649,.435),metallic=.57)
lens=make_material("lens",(.36,.052,.038),roughness=.22)
A=(0,math.pi/2,0)
# The steel case and fascia surround an open glass tube. No solid plate across the bore.
shell(g,"top",(-.127,-.1016,.104),(.127,.1016,.10795),cream,.001)
shell(g,"base",(-.127,-.1016,-.101),(.127,.1016,-.097),cream,.001)
shell(g,"rear",(-.123,.097,-.097),(.123,.1016,.104),dark)
for i in (-1,1):
    shell(g,"side",(i*.125-.002,-.1016,-.101),(i*.125+.002,.1016,.10795),cream)
    for j in (-1,1):
        cyl("foot",.011,.00695,(i*.095,.079*j,-.104475),black,group=g)
for x0,x1,z0,z1 in [(-.123,.123,-.097,Z-.0381),(-.123,.123,Z+.0381,.104),
                      (-.123,X-.0381,Z-.0381,Z+.0381),(X+.0381,.123,Z-.0381,Z+.0381)]:
    shell(g,"face",(x0,-.098,z0),(x1,-.091,z1),black,0)
make_ring("front seat",.036,.055,.007,(X,-.1015,Z),dark,64,F,group=g)
make_ring("Pyrex chamber",.036,.0381,.1651,(X,-.02245,Z),poly,96,F,group=g)
cyl("end",.0381,.004,(X,.0621,Z),dark,rot=F,group=g)
# PDC-32T-P accessory. Flat nominal footprint with estimated thickness and height.
shell(t,"tray",(X-.034925,-.105,.0235),(X+.034925,.0601,.025),poly,.00035)
# A circular plate with the window below centre. Move the inner ring only.
plate=make_ring("door",.012,.054,.012,(X,-.111,Z),dark,80,F,group=h)
for v in plate.data.vertices:
    if v.co.xy.length<.02:
        v.co.y-=.021
plate.data.update()
make_ring("window bezel",.012,.022,.003,(X,-.1185,.011),black,64,F,group=h)
cyl("window",.012,.005,(X,-.115,.011),poly,64,rot=F,group=h)
shell(h,"hinge flange",(-.086,-.117,-.01),(-.05,-.105,.074),dark)
for z in (-.015,.079):
    shell(g,"hinge mount",(-.107,-.117,z-.006),(-.071,-.098,z+.006),black)
cyl("hinge",.007,.094,(-.098,-.111,.032),black,group=g)
shell(h,"swing arm",(-.098,-.116,-.008),(-.084,-.106,.072),dark)
for z in (.002,.062):
    cyl("bolt",.003,.002,(-.076,-.118,z),steel,rot=F,group=h)
contacts[h].append(make_cbox("plate",.019,.127,-.006,.006,-.054,.054))
# Valve assembly carried by door. No gas circuit.
cyl("branch",.006,.026,(X,-.13,.031),steel,rot=F,group=h)
cyl("valve stem",.0055,.103,(-.027,-.143,.031),silver,rot=A,group=h)
for x in (-.059,-.038,-.023,.001):
    cyl("compression nut",.009,.012,(x,-.143,.031),gold,6,rot=A,group=h)
cyl("metering",.005,.046,(-.059,-.143,.054),gold,group=h)
for z in [.056,.062,.076]:
    cyl("collar",.007,.004,(-.059,-.143,z),steel,10,group=h)
cyl("needle grip",.006,.019,(-.059,-.143,.082),gold,24,group=h)
shell(h,"three way handle",(-.004,-.159,.012),(.007,-.146,.063),black,.004)
contacts[h].append(make_cbox("metering valve",.032,.046,-.039,-.025,-.001,.0595))
contacts[h].append(make_cbox("cross fitting",.0195,.1225,-.041,-.023,-.01,.008))
# 230 V control panel per Fig. 3A. The 115 V pump switch is absent.
def legend(txt,x,z,size=.004):
    label("legend",txt,(x,-.09825,z),size,ivory,extrude=.0001,group=g)
legend("PLASMA CLEANER",.073,.089,.008)
legend("PDC-32G-2",.073,.081,.006)
legend("RF LEVEL",.083,-.01,.005)
legend("HARRICK",.014,-.062,.009)
legend("PLASMA",.014,-.071,.009)
for i in range(6):
    for j in range(5):
        cyl("dot",.00083,.0005,(-.031+i*.003+j*.0014,-.09825,-.073+j*.003+i*.0014),ivory,10,rot=F,group=g)
for x,name in [(-.049,"LINE"),(.083,"RF")]:
    legend(name,x,-.045)
    cyl("bezel",.007,.003,(x,-.0995,-.058),gold,rot=F,group=g)
    cyl("indicator",.005,.005,(x,-.101,-.058),lens,rot=F,group=g)
shell(g,"switch bezel",(-.1,-.101,-.071),(-.079,-.098,-.044),dark)
shell(g,"rocker",(-.098,-.107,-.069),(-.081,-.101,-.046),red)
legend("POWER",-.0895,-.035,.005)
legend("ON",-.0895,-.041)
legend("OFF",-.0895,-.077)
for z,txt in [(-.063,"O"),(-.053,"I")]:
    label("switch",txt,(-.0895,-.1071,z),.006,white,extrude=.0001,group=g)
cyl("RF level",.016,.015,(.083,-.1055,.017),dark,48,rot=F,group=g)
box("index grip",(.009,.008,.032),(.083,-.117,.017),black,.003,rot=(0,-.78,0),group=g)
box("index",(.002,.001,.009),(.076,-.121,.024),cream,.0003,rot=(0,-.78,0),group=g)
contacts[g].append(make_cbox("RF knob",.067,.099,-.121,-.098,.001,.033))
for i,txt in enumerate(["OFF","LOW","MED","HI"]):
    ang=-.87+.58*i
    dx,dz=math.sin(ang),math.cos(ang)
    legend(txt,.083+.028*dx,.017+.028*dz)
    cyl("tick",.0009,.0004,(.083+.022*dx,-.0982,.017+.022*dz),white,rot=F,group=g)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "harrick_pdc32g_plasma.glb"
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
        lines = [f"# Harrick Plasma PDC-32G-2 (230 V) {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"plasma_cleaner/{fn}",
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
    """Unpowered loading only. The optional glass plate rests freely in the bore."""
    def vec(values):
        return " ".join(f"{v:.12g}" for v in values)

    root=ET.Element("mujoco",model="harrick_pdc32g2_loading")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="housing")
    door=ET.SubElement(base,"body",name="door",pos=vec(HINGES[h]))
    ET.SubElement(door,"joint",name="door_angle",type="hinge",axis="0 0 -1",
                  range=vec((0,math.radians(100))),damping=".012",frictionloss=".016",
                  solreflimit=".001 1")
    ET.SubElement(door,"inertial",pos=".071 -.012 0",mass=".47",diaginertia=".00056 .00085 .00059")
    ET.SubElement(ET.SubElement(root,"sensor"),"jointpos",name="door_angle_rad",joint="door_angle")
    plate=contacts[t][0]
    tray=ET.SubElement(world,"body",name="PDC_32T_P",pos=vec(plate["pos"]))
    ET.SubElement(tray,"freejoint",name="tray_free")
    for key,parent in ((g,base),(h,door),(t,tray)):
        for part in submeshes[key]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(parent,"geom",type="mesh",mesh=path.stem,group="2",rgba=vec(part["rgba"]),
                          pos=vec(-v for v in plate["pos"]) if key==t else "0 0 0",
                          contype="0",conaffinity="0",mass="0")

    def surface(parent,name,pos,size,kind="box",**params):
        ET.SubElement(parent,"geom",name=name,type=kind,pos=vec(pos),size=vec(size),
                      group="3",rgba="0 0 0 0",solref=".001 1",solimp=".999 .9999 .00001",**params)

    for key,parent in ((g,base),(h,door)):
        for i,item in enumerate(contacts[key]):
            if item["name"]=="plate":
                surface(parent,"door_disc",item["pos"],(.054,.006),"cylinder",
                        zaxis="0 1 0",friction=".65 .0002 .00002")
            else:
                name=f"{key}_{i}_{item['name'].replace(' ','_')}"
                surface(parent,name,item["pos"],item["half_size"])
    # Joint limits govern the permanently mated flange and casing. The disc
    # still contacts the free tray, specimens and any external gripper.
    ET.SubElement(ET.SubElement(root,"contact"),"exclude",body1="housing",body2="door")
    surface(door,"window_bezel",(.073,-.0075,-.021),(.022,.0015),"cylinder",zaxis="0 1 0")
    surface(door,"valve_branch",(.073,-.019,-.001),(.006,.013),"cylinder",zaxis="0 1 0")

    # Tangential facets leave a hollow bore. Only the accessible tube wall,
    # seat and rear stop collide, never the decorative glass mesh hull.
    segments=52
    for i in range(segments):
        angle=2*math.pi*i/segments
        for name,y,length,inner,outer in (("tube",-.02245,.1651,.036,.0381),
                                         ("seat",-.1015,.007,.0381,.055)):
            radius=(inner+outer)/2
            surface(base,f"{name}_{i}",(X+radius*math.cos(angle),y,Z+radius*math.sin(angle)),
                    ((outer-inner)/2,length/2,outer*math.tan(math.pi/segments)),
                    euler=vec((0,-angle,0)),friction=".35 .0001 .00001")
    surface(base,"rear_stop",(X,.0621,Z),(.0381,.002),"cylinder",zaxis="0 1 0")
    surface(tray,"glass_support",(0,0,0),plate["half_size"],density="2230",friction=".35 .0001 .00001")
    # The opposed rim points avoid the valve train. No handle was added.
    for parent,name,point in ((door,"rim_top",(.073,0,.054)),(door,"rim_bottom",(.073,0,-.054)),
                              (door,"close_face",(.111,-.006,.021)),(base,"mouth",(X,-.105,Z)),
                              (tray,"tray_top",(0,0,.00075)),(tray,"tray_edge",(0,-.08255,0))):
        ET.SubElement(parent,"site",name=name,pos=vec(point),size=".001",group="4")
    path=HUB_EXPORT_DIR/"plasma_cleaner.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,state="ambient pressure, power off, optional Pyrex tray installed",
                joints=["door_angle","tray_free"],rim_sites=["rim_top","rim_bottom"],
                door_close_site="close_face",opening_site="mouth",shelf_site="tray_top",
                tray_body="PDC_32T_P",tray_edge_site="tray_edge",loading_axis=[0,1,0],
                mechanical_parameters="Estimates only. No RF, vacuum, gas flow or valve control.")


contract={
    "schema":"sciencegym.harrick_pdc32g_plasma.loading.v1","device_type":"plasma_cleaner",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.254,.2032,.2159],
    "dimension_scope":"Manual p.40 interpreted as case and feet only. Valve projection estimated separately.",
    "dimension_status":"official_case_only","estimated_assembly_dimensions_m":[.254,.2606,.2159],
    "chamber_nominal_diameter_length_m":[.0762,.1651],"estimated_bore_diameter_m":.072,
    "tray":{"nominal_size_m":[.06985,.1651],"loading_axis":[0,1,0],"part":"PDC-32T-P"},
    "hinge":{"origin_m":HINGES[h],"axis":[0,0,-1],"open_rad":math.radians(100)},
    "manual_source":"assets/harrick_pdc32g_plasma_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "operation_model":export_operation_model(),
    "registration_status":"isolated_loading_candidate_do_not_deploy"}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("harrick_pdc32g_plasma_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.92,-3,.88),(0,0,0),.425)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(0,-3,.13),(0,0,0),.344)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"harrick_pdc32g_plasma.blend"),compress=True)
groups[h].rotation_euler.z=-contract["hinge"]["open_rad"]
render("open",(.67,-3,.96),(-.038,-.1,.014),.463)
