"""MSK-AFA-III top-heater configuration. Closed dimensions and vacuum table
from MTI top-heat product photo and dimension graphic. No slot die or UV hood.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "blade_coater"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.16
HINGES={"hood":(.275,0,-.004),"strut":(.249,-.156,-.081),"rod":(.182,-.156,.094)}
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
ROOT_OBJ = bpy.data.objects.new("MTI_MSK_AFA_III", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "MTI MSK-AFA-III top heater"
ROOT_OBJ["device_type"] = "blade_coater"


groups={}
for name in ["housing","hood","table","blade","carriage","sample","strut","rod"]:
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







g,h,t,b="housing","hood","table","blade"
A=(0,math.pi/2,0)
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
panel=make_material("panel",(.187,.192,.23),roughness=.41)
green=make_material("indicator",(.061,.656,.399),emission_srgb=(.046,.44,.252),emission_strength=.67)
red=make_material("badge",(.746,.179,.182),roughness=.43)




paint=make_material("enamel",(.842,.824,.753),roughness=.42)
sky=make_material("sky",(.165,.555,.912),roughness=.51)
yellow=make_material("yellow",(.91,.79,.075))
digits=make_material("readout",(.83,.09,.065),emission_srgb=(.59,.04,.02),emission_strength=.35)
smoke=make_material("slate",(.425,.46,.493))
# Front panel has two independent rockers, the travel adjustment and its stop.
for x in [-.247,.247]:
    for y in [-.11,.138]:
        cyl("foot",.015,.013,(x,y,-.1535),black,group=g)
shell(g,"base",(-.275,-.143,-.147),(.275,.165,-.012),paint,.004)
shell(g,"deck",(-.275,-.143,-.012),(.275,.165,-.004),sky,.002)
for y in [-.109,.13]:
    box("track",(.385,.006,.0006),(.018,y,-.004),black,.0002,group=g)
for group,x0,x1,z0,z1 in [(g,-.156,.219,-.123,-.027),(h,-.092,.126,.032,.108)]:
    box("inset",(x1-x0,.001,z1-z0),((x0+x1)/2,-.143,(z0+z1)/2),smoke,.00045,group=group)
    x=x0+.029
    z=z1-.028
    shell(group,"power",(x-.012,-.152,z-.016),(x+.012,-.143,z+.016),black,.001)
    box("rocker",(.018,.006,.023),(x,-.153,z),red,.0007,group=group)
    label("switch","I   O",(x,-.1561,z),.005,white,group=group)
    label("caption","POWER",(x,-.1438,z-.021),.005,black,group=group)
    w=x1-.036
    box("display",(.047,.001,.022),(w,-.144,z),black,.001,group=group)
    label("value","100" if group==g else "022",(w,-.1446,z),.018,digits,group=group)
box("adjustment_track",(.357,.001,.009),(.032,-.144,-.1),panel,.0004,group=g)
for name,x,z,mat,r in [("limit",-.11,-.1,steel,.012),("green",.012,-.055,green,.009),
                       ("yellow",.065,-.055,yellow,.009),("speed",.117,-.055,black,.013)]:
    cyl(name+"_base",r+.002,.004,(x,-.145,z),black,32,.0005,F,group=g)
    cyl(name,r,.015,(x,-.151,z),mat,32,.001,F,group=g)
    contacts[g].append(make_cbox(name,x-r,x+r,-.1585,-.143,z-r,z+r))
label("speed","mm/sec",(.183,-.144,-.075),.006,black,group=g)
label("model","MTI   CORPORATION",(.121,-.144,-.114),.006,black,group=g)
label("dryer","Drying Box",(-.012,-.144,.093),.010,black,group=h)
for i,text in enumerate(["SET","<",">"]):
    x=.071+i*.016
    shell(h,"temperature_key",(x-.0065,-.146,.045),(x+.0065,-.143,.056),sky,.001)
    label("legend",text,(x,-.1462,.0505),.005,white,group=h)
# 365 x 200 mm stationary chuck. Hole marks are visual, no vacuum computation.
shell(t,"vacuum_chuck",(-.168,-.089,-.004),(.197,.111,.018),silver,.001)
for i in range(25):
    for j in range(14):
        cyl("hole",.0005,.00006,(.0145+(i-12)*.0143,.011+(j-6.5)*.0143,.018),
            dark,10,0,group=t)
shell(g,"catch_tray",(-.23,-.092,-.004),(-.168,.114,.006),paint)
shell(g,"lip",(-.23,-.092,.006),(-.226,.114,.021),paint)
for y in [-.09,.112]:
    shell(g,"side_lip",(-.229,y-.002,.004),(-.168,y+.002,.021),paint)
shell("sample","example_foil",(-.145,-.039,.01804),(.095,.061,.01819),stone,.00003)
# Removable 100 mm film applicator, twin micrometer heads and separate pusher.
for y in [-.043,.065]:
    shell(b,"blade_cheek",(.109,y-.004,.01804),(.181,y+.004,.05),steel,.0006)
shell(b,"blade",(.168,-.039,.01845),(.175,.061,.062),steel,.0004)
shell(b,"cross_tie",(.113,-.039,.029),(.117,.061,.038),silver,.0005)
shell(b,"blade_bridge",(.158,-.047,.05),(.184,.069,.057),steel,.0006)
for y in [-.021,.043]:
    cyl("micrometer",.006,.034,(.17,y,.074),steel,32,.0005,group=b)
    cyl("sleeve",.007,.016,(.17,y,.082),silver,40,.0003,group=b)
    for i in range(7):
        cyl("graduation",.0061,.00023,(.17,y,.063+i*.0015),dark,24,0,group=b)
    contacts[b].append(make_cbox("micrometer",.163,.177,y-.007,y+.007,.057,.091))
for y in [-.109,.13]:
    shell("carriage","guide",(.192,y-.005,-.004),(.204,y+.005,.036),steel,.001)
shell("carriage","pusher",(.184,-.113,.026),(.198,.135,.039),steel,.001)
# Right-hand hood hinge. Open underside leaves clearance for both micrometers.
shell(h,"roof",(-.275,-.143,.115),(.275,.165,.138),paint,.003)
for y in [-.13,.152]:
    shell(h,"wall",(-.275,y-.013,-.003),(.275,y+.013,.116),paint,.002)
for x0,x1 in [(-.275,-.231),(.226,.274)]:
    shell(h,"end_wall",(x0,-.117,-.003),(x1,.139,.115),paint,.002)
for y in [-.113,.134]:
    box("seal",(.39,.005,.002),(.003,y,-.002),black,.001,group=h)
for y in [-.091,.115]:
    cyl("hinge",.006,.054,(.269,y,-.004),steel,28,.0005,F,group=h)
for x in [-.13,-.05,.03,.11]:
    for j in range(12):
        box("vent",(.029,.002,.0003),(x,-.059+j*.012,.138),smoke,.0001,group=h)
for i in range(9):
    for j in range(5):
        cyl("perforation",.002,.0005,(-.155+i*.038,-.073+j*.042,.115),smoke,14,0,group=h)
for y in [-.053,.075]:
    cyl("handle_post",.006,.019,(-.245,y,.147),steel,group=h)
cyl("handle",.005,.139,(-.245,.011,.155),steel,32,.0005,F,group=h)
contacts[h].append(make_cbox("handle",-.525,-.515,-.0585,.0805,.154,.164))
# Telescopic strut ends follow the cabinet and hood mounts in both poses.
link=Vector(HINGES["rod"])-Vector(HINGES["strut"])
angle=math.atan2(link.x,link.z)
for k,sign,mat,r in [("strut",1,black,.009),("rod",-1,steel,.004)]:
    p=Vector(HINGES[k])
    cyl("link",r,.155,p+sign*.0775*link.normalized(),mat,24,.0006,(0,angle,0),group=k)
    cyl("pin",.007,.019,(p.x,-.152,p.z),steel,24,.0004,F,group=k)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "mti_afa3_blade_coater.glb"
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
        lines = [f"# MTI MSK-AFA-III top heater {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"blade_coater/{fn}",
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
    """Dry loading configuration. The carriage pushes a separate loose tool."""
    def vec(v):
        return " ".join(f"{x:.10g}" for x in v)

    def site(body, name, pos):
        ET.SubElement(body, "site", name=name, pos=vec(pos), size=".0015", rgba="0 0 0 0")

    model = ET.Element("mujoco", model="MTI_MSK_AFA_III")
    ET.SubElement(model, "compiler", angle="radian")
    ET.SubElement(model, "option", timestep=".0002", integrator="implicitfast")
    assets = ET.SubElement(model, "asset")
    world = ET.SubElement(model, "worldbody")
    base = ET.SubElement(world, "body", name="housing")
    site(base, "chuck_surface", (.0145,.011,.018))
    # Start past vertical at the open stop. Gas spring internals are omitted.
    alpha = math.radians(105)
    hood = ET.SubElement(base, "body", name="hood", pos=vec(HINGES["hood"]),
                         quat=vec((math.cos(alpha/2),0,math.sin(alpha/2),0)))
    ET.SubElement(hood, "joint", name="hood_angle", type="hinge", axis="0 1 0",
                  ref=str(alpha), range=vec((0,alpha)), damping="2", frictionloss=".6",
                  solreflimit=".002 1")
    ET.SubElement(hood, "inertial", pos="-.275 .011 .092", mass="5", diaginertia=".046 .135 .16")
    site(hood, "hood_grip", (-.52,.011,.159))
    carriage = ET.SubElement(base, "body", name="carriage")
    ET.SubElement(carriage, "joint", name="travel", type="slide", axis="-1 0 0",
                  range="0 .320", damping="5", frictionloss=".4", solreflimit=".002 1")
    ET.SubElement(carriage, "inertial", pos=".193 .011 .028", mass=".45", diaginertia=".003 .00008 .003")
    site(carriage, "push_bar", (.198,.011,.0325))
    # Only the carriage follows the rails. The applicator can be lifted off
    # the bed and must separate when the bar retracts.
    origin = Vector((.152,.011,.043))
    tool = ET.SubElement(world, "body", name="applicator", pos=vec(origin))
    ET.SubElement(tool, "freejoint", name="applicator_free")
    ET.SubElement(tool, "inertial", pos="0 0 0", mass=".65", diaginertia=".0011 .00052 .00135")
    site(tool, "blade_edge", Vector((.1715,.011,.01845))-origin)
    site(tool, "applicator_grip", Vector((.171,.011,.0535))-origin)
    for key, body in (("housing",base),("table",base),("hood",hood),
                      ("carriage",carriage),("blade",tool)):
        offset = origin if key == "blade" else Vector((0,0,0))
        for part in submeshes[key]:
            path = Path(part["obj"])
            ET.SubElement(assets, "mesh", name=path.stem, file=path.name, inertia="shell")
            ET.SubElement(body, "geom", type="mesh", mesh=path.stem, pos=vec(-offset),
                          rgba=vec(part["rgba"]), contype="0", conaffinity="0", mass="0", group="2")
        for i, cb in enumerate(contacts[key]):
            ET.SubElement(body, "geom", type="box", name=f'{key}_{cb["name"]}_{i}',
                          pos=vec(Vector(cb["pos"])-offset), size=vec(cb["half_size"]),
                          group="3", mass="0", friction=".3 .002 .0001",
                          solref=".0015 1", solimp=".99 .999 .0001", rgba="0 0 0 0")
    sensors = ET.SubElement(model, "sensor")
    ET.SubElement(sensors, "jointpos", name="hood_rad", joint="hood_angle")
    ET.SubElement(sensors, "jointpos", name="travel_m", joint="travel")
    path = HUB_EXPORT_DIR / "blade_coater.xml"
    ET.indent(model)
    ET.ElementTree(model).write(path, encoding="utf-8")
    return dict(mjcf=path.name, lid_joint="hood_angle", handle_site="hood_grip",
                carriage_joint="travel", carriage_site="push_bar", applicator_joint="applicator_free",
                grip_site="applicator_grip", edge_site="blade_edge", support_site="chuck_surface",
                state="Open hood, stationary dry chuck, removable applicator. No substrate or suction.")


contract={
    "schema":"sciencegym.afa.geometry_study.v1","device_type":"blade_coater",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.55,.33,.32],
    "dimension_scope":"MTI MSK-AFA-III top heater closed, long axis along X",
    "dimension_status":"official_envelope_and_chuck",
    "estimated_features":"Control positions, hood angle and pivot, gas spring, applicator profile and gap",
    "manual_source":"assets/mti_afa3_blade_coater_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "hinge":{"origin_m":HINGES[h],"axis":[0,1,0],"open_rad":math.radians(105)},
    "link_anchors_m":HINGES,"chuck_size_m":[.365,.2],"blade_width_m":.1,
    "sample_port_local_m":[.0145,.011,.018],
    "static_submeshes":submeshes[g]+submeshes[t],
    "door_mechanism":dict(kind="hinge",origin_local_m=HINGES[h],joint_axis=[0,1,0],
                          joint_range=[0,math.radians(105)],entry_side="top",
                          handle_closed_local_m=[-.245,.011,.155],submeshes=submeshes[h]),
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
    scene.render.filepath=str(EVIDENCE_DIR / ("mti_afa3_blade_coater_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-1.06,-3,1.09),(0,0,0),.77)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(-1,-3,.86),(0,0,0),.76)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"mti_afa3_blade_coater.blend"),compress=True)
from mathutils import Matrix
alpha=contract["hinge"]["open_rad"]
rot=Matrix.Rotation(alpha,3,"Y")
groups[h].rotation_euler.y=alpha
pivot=Vector(HINGES[h])
groups["rod"].location=pivot+rot@(Vector(HINGES["rod"])-pivot)
delta=groups["rod"].location-groups["strut"].location
for group in ["rod","strut"]:
    groups[group].rotation_euler.y=math.atan2(delta.x,delta.z)-angle
render("open",(-1,-3,1.05),(.037,0,.188),1.21)
