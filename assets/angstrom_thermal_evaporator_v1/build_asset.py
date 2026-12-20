"""Angstrom Nexdep Series thermal evaporation configuration.
16 by 20 inch chamber per original series brochure. Rack dimensions estimated.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "thermal_evaporator"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.95
Y=-.041
HINGES={'door':(-.216,-.26,.28),"sample":(0,Y,.3915)}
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
ROOT_OBJ = bpy.data.objects.new("ANGSTROM_NEXDEP", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Angstrom Engineering Nexdep Series"
ROOT_OBJ["device_type"] = "thermal_evaporator"


groups={}
for name in ["rack","chamber","door","sample"]:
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








g,c,h="rack","chamber","door"
A=(0,math.pi/2,0)
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("borosilicate",(.76,.86,.94),roughness=.19,alpha=.19)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.19)
panel=make_material("panel",(.187,.192,.23),roughness=.41)

grey=make_material("grey",(.4,.433,.454),metallic=.25,roughness=.39)
brushed=make_material("brushed",(.61,.65,.68),metallic=.74,roughness=.27)

brass=make_material("brass",(.66,.56,.25),metallic=.58)
red=make_material("red",(.78,.105,.069))
amber=make_material("amber",(.96,.68,.09))
cream=make_material("beige",(.89,.86,.72))
# The equipment bay contains a 19-inch control rack. No transparent cutaway.
for x in (-.251,.251):
    for y in (-.37,.37):
        cyl("leveler",.032,.027,(x,y,-.9365),steel,group=g)
        cyl("foot",.011,.043,(x,y,-.902),brushed,group=g)
shell(g,"cabinet",(-.298,-.415,-.885),(.298,.422,-.016),grey,.007)
for z in (-.867,.002):
    shell(g,"rail",(-.3,-.425,z-.019),(.3,.425,z+.019),silver)
for sign in [-1,1]:
    x=sign*.271
    box("post",(.057,.034,.84),(x,-.406,-.426),silver,.003,group=g)
    for i in range(27):
        for y in [-.23,0,.23]:
            box("vent",(.001,.113,.005),(sign*.298,y,-.719+.022*i),dark,.0004,group=g)
for z0,z1 in [(-.846,-.614),(-.61,-.267),(-.263,-.171),(-.167,-.019)]:
    box("panel",(.4826,.01,z1-z0),(0,-.419,(z0+z1)/2),panel,.001,group=g)
for x,w in [(-.118,.234),(.134,.126)]:
    box("controller",(w,.004,.136),(x,-.425,-.093),cream,.001,group=g)
    box("display",(w*.5,.003,.078 if x<0 else .046),(x,-.428,-.09),dark,.001,group=g)
for i in range(6):
    cyl("menu",.006,.006,(-.21,-.43,-.044-.019*i),steel,20,.0005,F,group=g)
for i in range(4):
    box("gauge_key",(.012,.006,.012),(.096+.025*i,-.430,-.138),grey,.001,group=g)
cyl("dial",.016,.018,(-.035,-.437,-.065),brushed,28,.001,F,group=g)
box("utility_panel",(.119,.004,.064),(-.159,-.424,-.219),stone,.002,group=g)
for name,x,r,mat in [("pilot",-.147,.011,amber),("estop_back",-.048,.028,amber),("estop",-.048,.021,red)]:
    cyl(name,r,.023 if mat==red else .009,(x,-.436 if mat==red else -.428,-.219),mat,36,.001,F,group=g)
contacts[g].append(make_cbox("estop",-.07,-.026,-.4475,-.421,-.24,-.198))
# D-shaped rear wall and square front flange, 406.4 wide, 508 high.
W=.2032
z0,z1=.021,.529
for z in [.033,.517]:
    outline=[(-W,-.228),(W,-.228)]
    outline.extend((W*math.cos(i*math.pi/64),Y+W*math.sin(i*math.pi/64)) for i in range(65))
    count=len(outline)
    verts=[(x,y,z+dz) for dz in (-.012,.012) for x,y in outline]
    faces=[tuple(reversed(range(count))),tuple(range(count,2*count))]
    for i in range(count):
        j=(i+1)%count
        faces.append((i,j,j+count,i+count))
    mesh=bpy.data.meshes.new("D_cap")
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    cap=bpy.data.objects.new("cap",mesh)
    scene.collection.objects.link(cap)
    _register_part(cap,"cap",steel,c)
for i in range(40):
    a=(i+.5)*math.pi/40
    box("arc",(.009,.0164,.464),(.1985*math.cos(a),Y+.1985*math.sin(a),.275),steel,
        .00018,rot=(0,0,a),group=c)
for sign in (-1,1):
    x=sign*.197
    shell(c,"side",(x-.006,-.228,.045),(x+.006,Y,.505),steel)
    x=sign*.18
    shell(c,"flange",(x-.0232,-.249,z0),(x+.0232,-.228,z1),silver)
for z in [.044,.506]:
    shell(c,"face",( -W,-.249,z-.023),(W,-.228,z+.023),silver)
contacts[c].append(make_cbox("rear",-.200,.2,.08,.162,.021,.529))
# Substrate holder underside and external rotation feedthrough. Sources omitted.
cyl("shaft",.011,.108,(0,Y,.457),brushed,group=c)
cyl("platen",.079,.009,(0,Y,.401),steel,72,group=c)
# Lab adapter, shown assembled in its inverted working orientation. The
# source establishes two bolted plates, not the dimensions of this coupon seat.
cyl("adapter_back",.046,.004,(0,Y,.3945),brushed,64,.0001,group=c)
make_ring("adapter_pocket",.0256,.046,.0015,(0,Y,.39175),steel,32,bevel=0,group=c)
make_ring("adapter_rim",.0215,.046,.003,(0,Y,.3895),brushed,32,bevel=0,group=c)
studs=[(x,Y+y,.387) for x in (-.025,.025) for y in (-.025,.025)]
for pos in studs:
    cyl("cover_fastener",.003,.002,pos,steel,24,.0001,group=c)
cyl("test_coupon",.025,.001,HINGES["sample"],stone,56,.0001,group="sample")
for x,y,r,z,hgt,mat in [(0,Y,.039,.55,.042,steel),(0,Y,.031,.625,.12,brass),
        (-.099,Y,.019,.721,.38,brass),(-.099,Y,.025,.895,.032,brass),
        (0,Y,.034,.72,.086,grey),(.085,Y,.035,.73,.11,grey)]:
    cyl("drive",r,hgt,(x,y,z),mat,36,.001,group=g)
shell(g,"drive_arm",(-.122,Y-.033,.603),(.04,Y+.033,.627),brass)
shell(g,"belt_guard",(-.03,Y-.03,.751),(.128,Y+.03,.779),brass)
for y,r in [(.153,.06),(.192,.068),(.231,.059)]:
    cyl("rear_coupling",r,.046,(0,y,.445),brushed,48,.002,F,group=g)
# Opaque metal door and a single small circular viewport. A drawn cutaway
# in the brochure does not establish full-door transparency.
for name,x0,x1,z0,z1 in [("left",-W,-.044,.021,.529),("right",.044,W,.021,.529),
                           ("bottom",-.044,.044,.021,.231),("top",-.044,.044,.319,.529)]:
    shell(h,name,(x0,-.267,z0),(x1,-.25,z1),silver,.0003)
make_ring("viewport",.030,.062,.018,(0,-.258,.275),silver,64,F,group=h)
make_ring("rim",.030,.041,.029,(0,-.281,.275),steel,56,F,group=h)
cyl("glass",.030,.006,(0,-.278,.275),poly,56,.0003,F,group=h)
label("brand","angstrom",(0,-.2676,.458),.046,black,group=h)
label("series","neXdep",(.028,-.2676,.415),.043,black,group=h)
for z in [.133,.418]:
    cyl("hinge",.021,.066,(-.216,-.26,z),brushed,32,group=h)
    shell(h,"latch",(.189,-.275,z-.012),(.212,-.251,z+.012),red)
for z in [.191,.363]:
    shell(h,"handle_foot",(.141,-.315,z-.011),(.164,-.266,z+.011),brushed)
shell(h,"handle",(.141,-.324,.18),(.164,-.312,.374),brushed,.003)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "angstrom_thermal_evaporator.glb"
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
        lines = [f"# Angstrom Engineering Nexdep Series {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"thermal_evaporator/{fn}",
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
    """Cold access only. The platen is parked and the door catches are released."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{x:.11g}" for x in values)

    root=ET.Element("mujoco", model="nexdep_cold_access")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="frame")
    hinge=Vector(HINGES[h])
    door=ET.SubElement(base,"body",name="door",pos=vec(hinge))
    ET.SubElement(door,"joint",name="door_angle",type="hinge",axis="0 0 -1",
                  range=vec((0,math.radians(105))),limited="true",damping=".42",
                  frictionloss=".24",solreflimit=".003 1")
    ET.SubElement(door,"inertial",mass="10",pos=".216 -.001 -.005",
                  diaginertia=".218 .142 .356")

    def contact(body,name,pos,size,kind="box",**kw):
        ET.SubElement(body,"geom",name=name,type=kind,pos=vec(pos),size=vec(size),
                      group="3",rgba="0 0 0 0",friction=".5 .001 .0001",
                      solref=".002 1",solimp=".98 .999 .0001",**kw)

    coupon=ET.SubElement(world,"body",name="inert_coupon",pos=vec(HINGES["sample"]))
    ET.SubElement(coupon,"freejoint",name="coupon_free")
    for group,body in ((g,base),(c,base),(h,door),("sample",coupon)):
        for part in submeshes[group]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          mass="0",contype="0",conaffinity="0",group="2")
        for i,item in enumerate(contacts[group]):
            if item["name"]=="rear":
                continue
            contact(body,f"{group}_{item['name']}_{i}",item["pos"],item["half_size"])

    # Front floor and roof plus the round end of the D chamber.
    for i,z in enumerate((.033,.517)):
        contact(base,f"cap_front_{i}",(0,(-.228+Y)/2,z),(W,(Y+.228)/2,.012))
        contact(base,f"cap_back_{i}",(0,Y,z),(W,.012),"cylinder")
    for i in range(10):
        a=(i+.5)*math.pi/10
        contact(base,f"rear_{i}",(.1985*math.cos(a),Y+.1985*math.sin(a),.275),
                (.0045,.032,.23),quat=vec((math.cos(a/2),0,0,math.sin(a/2))))
    contact(base,"platen",(0,Y,.401),(.079,.0045),"cylinder")
    contact(base,"shaft",(0,Y,.457),(.011,.054),"cylinder")
    contact(base,"adapter_back",(0,Y,.3945),(.046,.002),"cylinder")
    for i,pos in enumerate(studs):
        contact(base,f"cover_fastener_{i}",pos,(.003,.001),"cylinder")
    # Each octet of vertices is one convex sector, leaving the aperture open.
    for label,inner,z,dz in (("pocket",.0256,.39175,.00075),("rim",.0215,.3895,.0015)):
        for i in range(32):
            mesh=f"adapter_{label}_{i}"
            vertices=[v for a in (i*math.pi/16,(i+1)*math.pi/16)
                      for r in (inner,.046) for height in (-dz,dz)
                      for v in (r*math.cos(a),r*math.sin(a),height)]
            ET.SubElement(assets,"mesh",name=mesh,vertex=vec(vertices))
            ET.SubElement(base,"geom",type="mesh",mesh=mesh,name=mesh,pos=vec((0,Y,z)),
                          group="3",rgba="0 0 0 0",friction=".5 .001 .0001",
                          solref=".002 1",solimp=".98 .999 .0001")
    contact(coupon,"glass_coupon",(0,0,0),(.025,.0005),"cylinder",density="2500")
    ET.SubElement(coupon,"site",name="coupon_center",size=".001",group="4")
    ET.SubElement(base,"site",name="adapter_opening",pos=vec((0,Y,.391)),size=".001",group="4")
    for i in range(12):
        a=i*math.pi/6
        centre=(.036*math.cos(a),-.281,.275+.036*math.sin(a))
        contact(door,f"rim_{i}",Vector(centre)-hinge,(.005,.0145,.0105),
                quat=vec((math.cos(a/2),0,-math.sin(a/2),0)))
    contact(door,"sealed_viewport",Vector((0,-.266,.275))-hinge,(.062,.015),
            "cylinder",quat=".70710678 .70710678 0 0")
    ET.SubElement(door,"site",name="handle_grip",pos=vec(Vector((.1525,-.318,.277))-hinge),
                  size=".003",group="4")
    ET.SubElement(base,"site",name="platen_underside",pos=vec((0,Y,.3965)),size=".002",group="4")
    path=HUB_EXPORT_DIR/"thermal_evaporator.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,lid_joint="door_angle",handle_site="handle_grip",
                sample_port_local_m=None,platen_landmark="platen_underside",
                coupon_joint="coupon_free",support_site="adapter_opening",
                initial_state="Vented, catches released, door closed. Laboratory adapter installed with free coupon.",
                scope="Door access and passive support in assembled adapter. Opening exposes the coupon face only. No fastener actuation or exchange.")


contract={
    "schema":"sciencegym.articulated_instrument.v1","device_type":"thermal_evaporator",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.60,.8725,1.861],
    "support_surface":"floor","bottom_z_local_m":Z_BOTTOM,
    "estimated_assembly_dimensions_m":[.60,.8725,1.861],
    "dimension_scope":"Scene dimensions use the estimated model envelope. Only nominal D-chamber width and height and 19-inch rack are published.",
    "dimension_status":"estimated_assembly",
    "nominal_chamber_wh_m":[.4064,.508],
    "manual_source":"assets/angstrom_thermal_evaporator_v1/equipment_research.json",
    "normalized_size_m":[.60,.8725,1.861],
    "submeshes_by_group":dict(submeshes,housing=submeshes[g]+submeshes[c]),"collision_boxes_by_group_local":contacts,
    "cylinder_contacts_m":{"chamber":[[0,Y,.401,.079,.009]],"sample":[[0,Y,.3915,.025,.001]]},
    "cylinder_format":"x y z radius full_height",
    "hinge":{"origin_m":HINGES[h],"axis":[0,0,-1],"open_rad":math.radians(105)},
    "platen_underside_m":[0,Y,.3965],"operation_model":export_operation(),
    "registration_status":"cold_door_and_installed_lab_adapter"}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("angstrom_thermal_evaporator_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(1.6,-3,.94),(0,0,-.035),2.83)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(1.65,-3,.87),(0,0,-.03),2.84)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"angstrom_thermal_evaporator.blend"),compress=True)
groups[h].rotation_euler.z=-contract["hinge"]["open_rad"]
render("open",(.55,-3,-.44),(-.074,-.11,.282),1.17)
