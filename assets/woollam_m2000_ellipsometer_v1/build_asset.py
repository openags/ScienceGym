"""J.A. Woollam M-2000XI medium auto-angle base, 200 mm mapping.
Photo-scaled study. Hardware Manual figs 2-15, 3-7, 4-10, 4-25.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "ellipsometer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


Z_BOTTOM=-.278
NORM_SCALE=1.
SAMPLE_PORT=Vector((0,0,0))
DEFAULT_AOI=65.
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
scene.view_settings.exposure = -1.53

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
ROOT_OBJ = bpy.data.objects.new("WOOLLAM_M2000XI", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "J.A. Woollam M-2000XI medium auto-angle base"
ROOT_OBJ["device_type"] = "ellipsometer"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ


# Separate mirrored motor pivots. Arm meshes are authored at straight-through.
groups={"static":STATIC_ROOT}
for name in ("source","receiver","stage"):
    groups[name]=bpy.data.objects.new(name,None)
    groups[name].parent=ROOT_OBJ
    scene.collection.objects.link(groups[name])
parts={name:[] for name in groups}


def set_angle(aoi):
    if not 45 <= aoi <= 90:
        raise ValueError(aoi)
    for sign,name in [(-1,"source"),(1,"receiver")]:
        groups[name].rotation_euler.y=sign*math.radians(aoi-90.)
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
    return Vector(pos)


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




dark=make_material("anodized",(.16,.16,.18),metallic=.41,roughness=.42)
grey=make_material("graphite",(.245,.242,.26),metallic=.29,roughness=.47)
black=make_material("black",(.061,.061,.071),roughness=.57)
steel=make_material("steel",(.74,.74,.76),metallic=.84,roughness=.27)
al=make_material("alloy",(.56,.57,.58),metallic=.61,roughness=.39)
white=make_material("print",(.78,.79,.80),roughness=.52)
chuck=make_material("wafer_chuck",(.34,.345,.37),metallic=.64,roughness=.36)
toggle=make_material("vacuum_switch",(.52,.53,.54),metallic=.60,roughness=.35)
box,cyl,label=make_box,make_cylinder,make_text_mesh
F=(math.pi/2,0,0)
S=(0,math.pi/2,0)
ST="stage"

# Steel base plate and perimeter lift loops.
box("bed",(.464,.472,.016),(0,.013,-.235),dark,.005,4)
box("apron",(.246,.078,.016),(0,-.262,-.235),dark,.006,4)
for sign in (-1,1):
    for side in (-1,1):
        x,y=sign*.205,side*.188
        cyl("foot",.017,.035,(x,y,-.2605),black)
        box("handle",(.013,.114,.016),(sign*.277,y,-.235),dark,.004)
        for end in (-1,1):
            box("eye",(.045,.013,.016),(sign*.253,y+end*.0505,-.235),dark,.004)
            cyl("bed_screw",.005,.001,(x,y+end*.037,-.2265),black)
box("vacuum_block",(.029,.031,.029),(-.169,-.2075,-.2575),dark)
cyl("switch_bezel",.008,.004,(-.169,-.225,-.254),steel,rot=F)
cyl("vacuum_switch",.0035,.010,(-.169,-.232,-.254),toggle,rot=F,role="switch")

# Rear column, angle drive, and alignment unit. External housings only.
for x in (-.030,.030):
    cyl("plug",.005,.022,(x,-.260,-.188),steel,rot=F)
for i in range(6):
    cyl("terminal",.002,.014,(.246,-.031,-.165+i*.005),steel,rot=F)
box("drive_foot",(.20,.123,.041),(0,.1805,-.2065),black)
box("drive_tower",(.156,.085,.368),(0,.211,-.002),dark,.005)
box("drive_top",(.172,.096,.026),(0,.201,.195),grey,.005)
label("brand","J.A. Woollam Co.",(0,.161,.158),.015,white)
for j in range(3):
    box("index",(.024,.001,.001),(.050,.162,.135-.014*j),al,rot=(0,-.38,0))
cyl("motor_hub",.058,.006,(0,.165,0),dark,64,rot=F)
cyl("shaft",.014,.061,(0,.137,0),al,rot=F)
for sign in (-1,1):
    x=.064*sign
    for z in (.128,.161):
        box("align_rail",(.008,.17,.007),(x,.083,z),dark)
    for i in range(4):
        box("truss",(.007,.054,.006),(x,.02+.04*i,.1445),dark,rot=(.68*(-1)**i,0,0))
box("alignment_plate",(.142,.088,.015),(0,0,.144),dark)
box("align_base",(.118,.067,.018),(0,0,.161),black)
box("align_unit",(.057,.052,.051),(0,0,.1955),grey)
cyl("align_side",.012,.095,(.076,0,.198),black,rot=S)
cyl("align_tube",.024,.068,(0,0,.103),dark,56)
cyl("align_ring",.026,.011,(0,0,.0745),black,48)

# Front Y motor, right X motor, crossed guides and cable carrier.
box("carriage_base",(.302,.363,.014),(0,-.039,-.220),grey)
for sign in (-1,1):
    box("guide_Y",(.022,.364,.019),(sign*.108,-.041,-.2035),al)
    box("runner",(.038,.133,.023),(sign*.108,-.005,-.1825),black)
box("Y_spindle",(.07,.401,.044),(0,-.066,-.188),dark)
box("X_slide",(.369,.146,.038),(0,0,-.152),dark)
for side in (-1,1):
    box("X_guide",(.367,.023,.026),(0,.078*side,-.151),al)
    box("X_strip",(.334,.004,.018),(0,.091*side,-.150),dark)
    for j in range(9):
        cyl("bolt",.0034,.004,((j-4)*.039,.093*side,-.15),steel,rot=F)
for sign in (-1,1):
    box("guide_flange",(.014,.184,.042),(.178*sign,0,-.152),al)
for front in (True,False):
    for d,length,mat in [(0,.024,grey),(.024,.006,steel),(.030,.036,black),(.066,.008,al)]:
        r=(.2665 if front else .185)+d+length/2
        box("stepper",(.051,length,.051) if front else (length,.051,.051),
            (0,-r,-.188) if front else (r,0,-.152),mat,.002)
    cyl("motor_cap",.020,.013,(0,-.347,-.188) if front else (.2655,0,-.152),dark,rot=F if front else S)
for i in range(14):
    box("carrier",(.026,.012,.018),(-.077,-.241+i*.013,-.154),black,.002)
    cyl("carrier_link",.003,.028,(-.077,-.241+i*.013,-.154),grey,rot=S)

# Mapping stage at centre, four thumb screws and side vacuum quick disconnect.
box("translation",(.200,.177,.024),(0,0,-.121),dark,group=ST)
box("tilt",(.168,.149,.029),(0,0,-.0945),grey,group=ST)
box("levelling",(.218,.174,.014),(0,0,-.073),dark,group=ST)
for sign in (-1,1):
    for side in (-1,1):
        x,y=sign*.074,side*.075
        cyl("post",.009,.025,(x,y,-.0535),steel,group=ST)
        cyl("thumb_screw",.016,.011,(x,y,-.0605),black,group=ST)
cyl("vacuum_union",.007,.065,(-.089,0,-.054),steel,rot=S,group=ST)
box("table",(.218,.205,.012),(0,0,-.035),dark,.006,group=ST)
cyl("lower_plate",.102,.011,(0,0,-.0235),grey,80,group=ST)
# Open-ended recess beneath the front edge of the wafer, visible in the cover photo.
disk=cyl("chuck",.102,.018,(0,0,-.009),chuck,128,bevel=0,group=ST)
bpy.ops.mesh.primitive_cube_add(size=1,location=(0,-.085,-.009))
tool=bpy.context.object
tool.dimensions=(.052,.062,.025)
mod=disk.modifiers.new("front_recess","BOOLEAN")
mod.operation="DIFFERENCE"
mod.object=tool
bpy.context.view_layer.objects.active=disk
bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.data.objects.remove(tool,do_unlink=True)
add_bevel_and_wn(disk,.0007,3)

# Straight-through optical head meshes in pivot coordinates.
for sign,name in [(-1,"source"),(1,"receiver")]:
    def plate(part,x,y,z,sx,sy,sz,mat=dark,b=.001):
        return box(name+"_"+part,(sx,sy,sz),(sign*x,y,z),mat,b,group=name)
    def axial(part,x,length,r,mat):
        return cyl(name+"_"+part,r,length,(sign*x,0,0),mat,52,rot=S,group=name)
    y=.122 if sign<0 else .149
    cyl("hub",.055,.025,(0,y,0),dark,48,rot=F,group=name)
    plate("arm",.116,y,0,.163,.023,.083)
    plate("tilt_mount",.186,y/2+.023,0,.044,y-.046,.089)
    for j in range(4):
        cyl("fastener",.0025,.003,(sign*(.048+j*.041),y-.014,(-1)**j*.027),al,rot=F,group=name)
    for j,mat in enumerate([dark,al,black,grey]):
        plate("tilt",.182+j*.011,0,0,.010,.106,.102,mat)
    for k in (-1,1):
        for h in (-1,1):
            axial_x=.18*sign
            cyl("screw",.004,.022,(axial_x,k*.045,h*.043),steel,rot=S,group=name)
    axial("nose",.162,.032,.034,black)
    axial("ring",.163,.006,.039,al)
    axial("outer",.237,.036,.040,dark)
    axial("collar",.25,.009,.041,steel)
    if sign<0:
        axial("source_tube",.292,.075,.032,grey)
        for z in (-.052,.052):
            plate("support",.260,0,z,.094,.083,.006)
        plate("housing",.411,0,0,.193,.119,.145,grey,.010)
        plate("flange",.320,0,0,.013,.120,.146,black)
        for j in range(8):
            plate("vent",.343+.008*j,-.0595,.042,.003,.001,.043,black)
    else:
        plate("barrel",.285,0,0,.067,.066,.072)
        plate("housing",.362,0,0,.109,.079,.078,grey,.007)
        plate("hood",.263,0,.055,.119,.119,.005)
        for j in range(7):
            plate("louvre",.263,-.045+j*.015,.058,.092,.010,.002,black)

set_angle(DEFAULT_AOI)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "woollam_m2000_ellipsometer.glb"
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
        lines = [f"# J.A. Woollam M-2000XI medium auto-angle base {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"ellipsometer/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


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






# Export in the zero-tilt (90 degree) frame. Absolute AOI drives both arms.
set_angle(90.)
submeshes={}
for name,objs in parts.items():
    submeshes[name],_,_=_export_group_objs(objs,name,Vector((0,0,0)),1.,HUB_EXPORT_DIR)
set_angle(DEFAULT_AOI)
dg=bpy.context.evaluated_depsgraph_get()
points=[obj.matrix_world @ v.co for group in parts.values() for obj in group for v in obj.evaluated_get(dg).data.vertices]
bounds=[[min(p[i] for p in points),max(p[i] for p in points)] for i in range(3)]
span=[round(hi-lo,6) for lo,hi in bounds]


def export_loading_model():
    """Centered stage, fixed optical housings, open approach from the front."""
    def vec(v):
        return " ".join(f"{x:.11g}" for x in v)

    model=ET.Element("mujoco",model="m2000xi_medium")
    ET.SubElement(model,"compiler",angle="radian")
    ET.SubElement(model,"option",timestep=".00005",integrator="implicitfast")
    assets=ET.SubElement(model,"asset")
    world=ET.SubElement(model,"worldbody")
    # OBJ coordinates have the sample surface at zero. IR uses an envelope
    # center height so that the feet sit exactly on the supporting bench.
    z0=-Z_BOTTOM-span[2]/2
    base=ET.SubElement(world,"body",name="ellipsometer",pos=vec((0,0,z0)))
    st=ET.SubElement(base,"body",name="centered_stage")
    style=dict(group="3",rgba="0 0 0 0",solref=".0005 1",solimp=".999 .9999 .00001")

    def visuals(parent,key):
        for part in submeshes[key]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(parent,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          contype="0",conaffinity="0",mass="0",group="2")

    def surface(parent,name,center,full_size,kind="box",**kwargs):
        size=[s/2 for s in full_size] if kind=="box" else full_size
        ET.SubElement(parent,"geom",name=name,type=kind,pos=vec(center),size=vec(size),**style,**kwargs)

    def site(parent,name,center):
        ET.SubElement(parent,"site",name=name,pos=vec(center),size=".001",group="4",rgba="0 0 0 0")

    visuals(base,"static")
    visuals(st,"stage")
    # The exposed exterior, with separate foot and switch clearances.
    for name,center,size in (
        ("base_plate",(0,.013,-.235),(.464,.472,.016)),
        ("apron",(0,-.262,-.235),(.246,.078,.016)),
        ("vacuum_block",(-.169,-.2075,-.2575),(.029,.031,.029)),
        ("y_drive",(0,-.287,-.188),(.051,.133,.051)),
        ("carriage",(0,-.04,-.204),(.302,.363,.046)),
        ("x_drive",(.042,0,-.152),(.454,.184,.042)),
        ("column",(0,.211,-.002),(.156,.085,.368)),
        ("column_top",(0,.201,.195),(.172,.096,.026)),
        ("alignment_housing",(0,0,.153),(.142,.088,.034)),
        ("alignment_head",(0,0,.1955),(.057,.052,.051)),
    ):
        surface(base,name,center,size)
    for i in (-1,1):
        for j in (-1,1):
            surface(base,f"foot_{i}_{j}",(.205*i,.188*j,-.2605),(.017,.0175),"cylinder")
        surface(base,f"rear_bracket_{i}",(.064*i,.083,.1445),(.008,.17,.04))
    surface(base,"alignment_barrel",(0,0,.1025),(.026,.0335),"cylinder")
    surface(base,"vacuum_switch",(-.169,-.232,-.254),(.0035,.005),"cylinder",euler=vec(F))
    site(base,"vacuum_switch_face",(-.169,-.237,-.254))
    for sign,key,y in [(-1,"source",.122),(1,"receiver",.149)]:
        arm=ET.SubElement(base,"body",name=key,pos="0 0 0",
                          euler=vec((0,sign*math.radians(DEFAULT_AOI-90),0)))
        visuals(arm,key)
        surface(arm,key+"_arm",(sign*.116,y,0),(.163,.023,.083))
        surface(arm,key+"_mount",(sign*.186,y/2+.023,0),(.044,y-.046,.089))
        surface(arm,key+"_nose",(sign*.162,0,0),(.034,.016),"cylinder",euler=vec(S))
        surface(arm,key+"_shield",(sign*.198,0,0),(.042,.106,.102))
        surface(arm,key+"_barrel",(sign*.268,0,0),(.041,.049),"cylinder",euler=vec(S))
        if sign<0:
            surface(arm,"source_case",(-.411,0,0),(.193,.119,.145))
        else:
            surface(arm,"receiver_case",(.362,0,0),(.109,.079,.078))

    surface(st,"stage_plinth",(0,0,-.0995),(.20,.177,.067))
    surface(st,"table",(0,0,-.035),(.218,.205,.012))
    surface(st,"lower_plate",(0,0,-.0235),(.102,.0055),"cylinder")
    surface(st,"disconnect",(-.089,0,-.054),(.007,.0325),"cylinder",euler=vec(S))
    for i in (-1,1):
        for j in (-1,1):
            surface(st,f"mount_{i}_{j}",(.074*i,.075*j,-.0535),(.009,.0125),"cylinder")
            surface(st,f"thumb_screw_{i}_{j}",(.074*i,.075*j,-.0605),(.016,.0055),"cylinder")

    # Partition the disk into convex pieces. A hull over the whole visual
    # mesh would close the front recess and trap a lower jaw on withdrawal.
    radius=.102
    half=.054
    slot=.026
    edge=math.sqrt(radius**2-half**2)
    surface(st,"chuck_center",(0,0,-.009),(2*edge,2*half,.018))
    a=math.asin(half/radius)
    b=math.acos(slot/radius)
    for name,start,end,corner in [
        ("right",-a,a,None),("left",math.pi-a,math.pi+a,None),
        ("rear",a,math.pi-a,None),("front_right",-b,-a,(slot,-half)),
        ("front_left",math.pi+a,math.pi+b,(-slot,-half))]:
        points=[(radius*math.cos(start+(end-start)*i/32),
                 radius*math.sin(start+(end-start)*i/32)) for i in range(33)]
        if corner:
            points.append(corner)
        key="chuck_"+name
        ET.SubElement(assets,"mesh",name=key,vertex=vec(
            k for z in (-.018,0) for x,y in points for k in (x,y,z)))
        ET.SubElement(st,"geom",name=key,type="mesh",mesh=key,**style)
    site(st,"chuck_top",(0,0,0))
    site(st,"front_entry",(0,-.15,.025))
    site(st,"finger_recess",(0,-.078,-.009))
    ET.indent(model)
    path=HUB_EXPORT_DIR/"ellipsometer.xml"
    ET.ElementTree(model).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,sample_port_local_m=[0,0,z0],support_site="chuck_top",
                entry_site="front_entry",recess_site="finger_recess",
                handle_sites=["vacuum_switch_face"],passive=True,
                estimated_chuck_diameter_m=.204,estimated_slot_width_m=.052,
                estimated_slot_floor_m=-.018,estimated_head_clearance_m=.069,
                scope="Front loading at fixed 65 degrees, centered stage. Switch face contact only. No vacuum holding force.")


articulation={
    "schema":"sciencegym.articulated_instrument.v1",
    "device_type":"ellipsometer",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "manual_source":"assets/woollam_m2000_ellipsometer_v1/equipment_research.json",
    "real_dimensions_m":span,
    "dimension_status":"estimated_photo_envelope_at_65_deg",
    "estimated_dimensions_m":span,
    "front_axis":[0,-1,0],"up_axis":[0,0,1],
    "bottom_z_local_m":Z_BOTTOM,
    "static_submeshes":submeshes["static"],
    "sample_port_local_m":list(SAMPLE_PORT),
    "stage":{"submeshes":submeshes["stage"],"mapping_area_mm":[200,200],"pose":"centered_only"},
    "buttons_local_m":{},
    "switches":{"vacuum":{"surface_m":[-.169,-.237,-.254],"normal":[0,-1,0],"geometry":"estimated"}},
    "arms":{name:{"origin_m":[0,0,0],"axis":[0,sign,0],"angle_deg":"AOI - 90",
                  "submeshes":submeshes[name]} for name,sign in (("source",-1),("receiver",1))},
    "aoi_deg":DEFAULT_AOI,"aoi_range_deg":[45,90],
    "registration_status":"isolated_manual_loading_model",
    "operation_model":export_loading_model(),
}
art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")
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
    scene.render.filepath=str(EVIDENCE_DIR / ("woollam_m2000_ellipsometer_"+name+".png"))
    bpy.ops.render.render(write_still=True)

fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(-.32,-3,.33),(-.049,0,.003),1.05)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("perspective",(-1.04,-2.5,.88),(-.03,0,.01),1.1)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"woollam_m2000_ellipsometer.blend"),compress=True)
render("chamber",(-.24,-.85,.36),(0,0,-.03),.419)
set_angle(45.)
render("aoi45",(0,-3,.24),(-.029,0,.067),1.04)
set_angle(90.)
render("aoi90",(0,-3,.24),(-.046,0,-.02),1.08)
