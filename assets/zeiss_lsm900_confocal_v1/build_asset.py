"""Build the LSM 900 / Observer 7 and a passive slide-loading model in metres."""
from __future__ import annotations

import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "confocal_microscope"
for directory in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    directory.mkdir(parents=True, exist_ok=True)
DIMS = (.8, .61, .65)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = int(os.getenv("SCIENCEGYM_RENDER_SAMPLES", "24"))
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
scene.cycles.transparent_max_bounces = 10


scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"

scene.view_settings.view_transform = "Filmic"
try:
    scene.view_settings.look = "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -0.48

world = bpy.data.worlds.new("BrightStudioWorld")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.93, 0.95, 0.98, 1.0)
bg.inputs[1].default_value = 0.48


# ---------------------------------------------------------------------------
# Material System (Cycles PBR + MuJoCo sRGB Export Metadata)
# ---------------------------------------------------------------------------
MATERIAL_SPECS: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(
    name: str,
    srgb: tuple[float, float, float],
    metallic: float = 0.0,
    roughness: float = 0.35,
    coat: float = 0.0,
    alpha: float = 1.0,
    emission_srgb: tuple[float, float, float] | None = None,
    emission_strength: float = 0.0,
    noise_strength: float = 0.0,
    noise_scale: float = 280.0,
    anisotropic_bump: bool = False,
    mujoco_rgba: tuple[float, float, float, float] | None = None,
) -> bpy.types.Material:
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    rgba_mj = mujoco_rgba if mujoco_rgba is not None else (srgb[0], srgb[1], srgb[2], alpha)
    mat.diffuse_color = (*lin, rgba_mj[3])
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if coat > 0.0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.12
    if emission_srgb is not None and emission_strength > 0.0:
        elin = tuple(srgb_to_linear(c) for c in emission_srgb)
        if "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = (*elin, 1.0)
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = emission_strength
    if noise_strength > 0.0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        if anisotropic_bump:
            mp.inputs["Scale"].default_value = (12.0, 1.0, 1.0)
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 4.0
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = noise_strength
        bump.inputs["Distance"].default_value = 0.00012
        nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    MATERIAL_SPECS[name] = {
        "rgba": [round(float(c), 4) for c in rgba_mj],
        "specular": round(min(0.92, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.94, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


def make_empty(name: str, loc=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0), parent=None) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, None)
    scene.collection.objects.link(obj)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler(rot, "XYZ")
    if parent is not None:
        obj.parent = parent
    return obj


ROOT_OBJ = make_empty("ZEISS_LSM900")
ROOT_OBJ["commercial_model"] = "ZEISS LSM 900 on Axio Observer 7"
ROOT_OBJ["device_type"] = "confocal_microscope"

STATIC_ROOT = make_empty("static_assembly", parent=ROOT_OBJ)


def _bind(name: str, mesh: bpy.types.Mesh, pos, mat, parent, rot=None) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = Vector(pos)
    if rot is not None:
        obj.rotation_euler = Euler(rot, "XYZ")
    if parent is not None:
        obj.parent = parent
    if mat is not None:
        obj.data.materials.append(mat)
    return obj


def add_box(name: str, size, pos, mat, parent, bevel: float = 0.0014, segments: int = 2, rot=None) -> bpy.types.Object:
    sx, sy, sz = size
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((sx, sy, sz)), verts=bm.verts)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    if bevel > 0.0:
        b = min(bevel, min(sx, sy, sz) * 0.28)
        if b > 1e-5:
            mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
            mod = obj.modifiers.new("Bevel", "BEVEL")
            mod.width = b
            mod.segments = segments
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(30.0)
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return obj


def add_cyl(
    name: str,
    radius: float,
    height: float,
    pos,
    mat,
    parent,
    rot=None,
    segs: int = 28,
    bevel: float = 0.0004,
    radius2: float | None = None,
) -> bpy.types.Object:
    r2 = radius if radius2 is None else radius2
    bm = bmesh.new()
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segs,
        radius1=radius,
        radius2=r2,
        depth=height,
    )
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = abs(poly.normal.z) < 0.65

    obj = _bind(name, mesh, pos, mat, parent, rot=rot)
    if bevel > 0.0 and abs(radius - r2) < 1e-5:
        b = min(bevel, radius * 0.24, height * 0.24)
        if b > 1e-5:
            mod = obj.modifiers.new("Bevel", "BEVEL")
            mod.width = b
            mod.segments = 2
            mod.limit_method = "ANGLE"
            mod.angle_limit = math.radians(40.0)
            wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
            wn.keep_sharp = False
    return obj


def add_label(
    name: str,
    text: str,
    pos,
    size: float,
    mat,
    parent,
    align_x: str = "CENTER",
    rot=(0.0, 0.0, 0.0),
    extrude: float = 0.00022,
    offset: float = 0.0,
) -> bpy.types.Object:
    fc = bpy.data.curves.new(name, "FONT")
    fc.body = text
    fc.size = size
    fc.extrude = extrude
    fc.offset = offset
    fc.resolution_u = 2
    fc.align_x = align_x
    fc.align_y = "CENTER"
    obj = bpy.data.objects.new(name, fc)
    scene.collection.objects.link(obj)
    obj.location = Vector(pos)
    obj.rotation_euler = Euler(rot, "XYZ")
    obj.parent = parent
    obj.data.materials.append(mat)
    return obj


# ===========================================================================
# ZEISS product information pp.1, 27 and 29. X runs along the scan
# module's long side. The external Airyscan 2 rack unit is not a scan head.
W = make_material("porcelain",(.90,.903,.93),roughness=.42)
S = make_material("pearl",(.779,.79,.825),metallic=.24)
G = make_material("graphite",(.285,.294,.331),metallic=.24)
B = make_material("black",(.089,.091,.109))
N = make_material("nickel",(.68,.704,.734),metallic=.78)
BLUE = make_material("zeiss_blue",(.035,.117,.436))
LENS = make_material("glass",(.139,.112,.127),coat=.98,metallic=.55)
LCD = make_material("LCD",(.46,.61,.706),emission_srgb=(.42,.54,.65),emission_strength=.53)
FACE = (math.pi/2,0,0)
SIDE = (0,math.pi/2,0)
X,Y,Z = .205,.036,-.038
DOOR_ZERO = (X,.221,.012)
TRAVEL = math.radians(55)
door = make_empty("transmitted_light_carrier",DOOR_ZERO,parent=ROOT_OBJ)
door["estimated_tilt_rad"] = TRAVEL


def box(name,size,pos,mat,r=.0015,parent=STATIC_ROOT,rot=None):
    return add_box(name,size,pos,mat,parent,bevel=r,segments=4,rot=rot)


def cyl(name,r,h,pos,mat,rot=None,parent=STATIC_ROOT):
    return add_cyl(name,r,h,pos,mat,parent,rot,segs=40,bevel=.0006)


def print_on(text,pos,size,mat=B,parent=STATIC_ROOT,rot=FACE):
    add_label("face_legend",text,pos,size,mat,parent,rot=rot,extrude=.00006)


def profile(name,pts,low,high,mat,axis=0,parent=STATIC_ROOT,bevel=.003):
    # Extrude a YZ profile along X or an XZ profile along -Y.
    n=len(pts)
    verts=[(c,a,b) if axis==0 else (a,-c,b) for c in (low,high) for a,b in pts]
    faces=[list(reversed(range(n))),list(range(n,2*n))]
    faces.extend([i,(i+1)%n,n+(i+1)%n,n+i] for i in range(n))
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    obj=_bind(name,mesh,(0,0,0),mat,parent)
    mod=obj.modifiers.new("edge_radius","BEVEL")
    mod.width=bevel
    mod.segments=4
    obj.modifiers.new("normals","WEIGHTED_NORMAL")
    return obj


# Left scan module, 400 x 255 x 280 mm including feet. Pitched and ribbed top.
shape=[(-.372,-.30),(-.011,-.30),(0,-.292),(0,-.144),
       (-.018,-.127),(-.121,-.057),(-.173,-.045),(-.352,-.045),
       (-.378,-.057),(-.39,-.084),(-.39,-.266)]
profile("scanner_shell",shape,-.1475,.1075,W,1,bevel=.008)
box("scanner_end",(.020,.206,.145),(-.390,.02,-.177),S,.005)
box("scanner_inset",(.312,.002,.154),(-.213,-.1077,-.184),W,.001)
for x in (-.33,-.04):
    for y in (-.068,.105):
        cyl("scanner_foot",.006,.026,(x,y,-.312),N)
for i in range(22):
    x=-.349+i*.008
    for y in (-.042,.078):
        box("vent",(.003,.092,.001),(x,y,-.0455),S,.0003)
for i in range(12):
    x=-.118+i*.008
    box("vent_pitch",(.003,.194,.001),(x,.027,-.057-.68*(x+.121)),S,.00025,
        rot=(0,.597,0))
print_on("LSM 900",(-.304,-.109,-.186),.018)
cyl("path_selector",.007,.021,(X+.026,-.279,-.124),B,FACE)
print_on("Airyscan 2",(-.319,-.109,-.202),.0055)
box("left_port",(.17,.100,.089),(.072,.020,-.223),B,.008)
box("interface_flange",(.022,.119,.111),(.008,.020,-.223),G,.003)
# Inverted stand, sculpted rear pillar and sloping front observation head.
box("stand_foot",(.152,.593,.030),(X,.007,-.310),S,.009)
profile("front", [(-.305,-.323),(-.084,-.323),(-.084,-.125),(-.161,-.124),
                  (-.212,-.085),(-.284,-.145)],X-.071,X+.071,W,bevel=.010)
profile("pillar",[(.12,-.303),(.305,-.303),(.263,-.066),(.246,.009),
                  (.19,.009),(.165,-.095)],X-.083,X+.083,W,bevel=.007)
box("lower_bridge",(.132,.301,.116),(X,.017,-.241),W,.008)
box("rear_heel",(.294,.122,.022),(X,.244,-.313),S,.005)
box("stage_bridge",(.153,.3,.029),(X,.025,-.164),G,.007)
# Right-side camera option visible on brochure cover.
cyl("camera_adapter",.032,.047,(X+.091,.04,-.224),B,SIDE)
box("right_camera",(.039,.098,.095),(X+.13,.040,-.224),BLUE,.009)
for i in range(7):
    box("camera_rib",(.004,.089,.003),(X+.115+.004*i,.04,-.177),G)
print_on("Axiocam",(X+.127,-.0095,-.224),.009,W,rot=(math.pi/2,-math.pi/2,0))
# Slanted tube, twin binoculars and inclined eyepiece rims.
profile("prism", [(-.282,-.148),(-.135,-.148),(-.129,-.004),(-.183,.017),
                  (-.235,-.019)],X-.072,X+.072,W,bevel=.005)
for sign in (-1,1):
    x=X+sign*.034
    cyl("binocular_base",.033,.066,(x,-.204,.008),G,(.92,0,0))
    for step,r,h,mat in [(.038,.027,.024,W),(.064,.0195,.037,S),
                         (.083,.020,.012,B),(.095,.018,.012,B),(.102,.014,.003,LENS)]:
        cyl("eyepiece",r,h,(x,-.204-step*math.sin(.92),.008+step*math.cos(.92)),mat,(.92,0,0))
# Front cap, intensity wheel, indicator and programmable control ring legend.
cyl("port_cap",.036,.004,(X,-.298,-.237),S,FACE)
cyl("port_cover",.035,.004,(X,-.301,-.237),W,FACE)
box("logo",(.024,.002,.024),(X,-.294,-.182),BLUE)
print_on("ZEISS",(X,-.2953,-.182),.007,W)
cyl("intensity_wheel",.019,.008,(X,-.286,-.295),B)
cyl("status",.0018,.002,(X+.028,-.304,-.292),BLUE,FACE)
for s in (-1,1):
    for i in range(5):
        # Labels on the housing are not pushbuttons.
        z=-.308+i*.011
        print_on('-',(X+s*.055,-.3068+.118*(z+.323),z),.005,G)
        box("keymap",(.016,.0014,.009),(X+s*.055,-.3057+.118*(z+.323),z),S,.0001)
    for offset,r,h,mat in [(.076,.031,.016,W),(.089,.030,.014,G),(.101,.026,.019,B),
                           (.118,.016,.016,B)]:
        cyl("focus_knob",r,h,(X+s*offset,-.151,-.249),mat,SIDE)
    for i in range(32):
        t=math.tau*i/32
        cyl("knurl",.001,.017,(X+s*.102,-.151+.026*math.cos(t),-.249+.026*math.sin(t)),G,SIDE)
# Manual pp.22-23. Two pairs and one single button on the right control ring.
controls={}
for i,t in enumerate((-.96,-.55,0,.55,.96)):
    pos=(X+.088,-.151+.030*math.sin(t),-.249+.030*math.cos(t))
    cyl("control_ring_key",.004,.004,pos,B,(-t,0,0))
    controls[f"ring_{i+1}"]=[pos[0],pos[1]+.002*math.sin(t),pos[2]+.002*math.cos(t)]
for i,name in enumerate(("RL","TL")):
    z=-.292+i*.018
    cyl(name,.005,.006,(X+.073,-.242,z),G,SIDE)
    controls[name]=[X+.076,-.242,z]
cyl("standby",.006,.006,(X-.073,-.239,-.29),G,SIDE)
controls["standby"]=[X-.076,-.239,-.29]
# Optional TFT display on the right. All screen tiles are visual only.
a=-.68
def display(name,size,u,v,depth,mat):
    box(name,size,(.336+u,-.202+depth*math.cos(a)-v*math.sin(a),
                   -.095+depth*math.sin(a)+v*math.cos(a)),mat,.003,rot=(a,0,0))


display("TFT_bezel",(.128,.017,.114),0,0,0,G)
display("TFT",(.102,.001,.088),0,0,-.009,LCD)
for u in (-.039,.039):
    for v in (-.032,-.012,.016):
        display("touch_target",(.021,.0004,.011),u,v,-.0097,BLUE)
for i in range(10):
    display("readout",(.042-.003*(i%3),.0004,.001),0,.038-i*.007,-.0097,G)

for u,v,word in [(-.039,.016,"Home"),(-.039,-.012,"Settings"),(-.039,-.032,"Display"),
                 (.039,.016,"Load"),(.039,-.012,"On"),(.039,-.032,"Focus")]:
    print_on(word,(.336+u,-.202-.0101*math.cos(a)-v*math.sin(a),
                   -.095-.0101*math.sin(a)+v*math.cos(a)),.004,W,rot=(math.pi/2+a,0,0))
# Mechanical stage 130x85 R/L, fixed at centre. The K frame is already
# seated. Its outer fit, sight opening and parked retainers are estimates.
stage_parts=[]
def deck(name,dims,pos,mat):
    stage_parts.append((name,pos,dims))
    box(name,dims,pos,mat,.0005)

red=make_material('register_dot',(.84,.08,.09))
for s in (-1,1):
    deck(f"stage_rail_{s}",(.341,.046,.022),(X,Y+s*.078,Z-.011),B)
    deck(f"stage_runner_{s}",(.355,.007,.007),(X,Y+s*.095,Z+.0035),N)
    deck(f"stage_wing_{s}",(.09,.110,.022),(X+s*.125,Y,Z-.011),B)
    deck(f"frame_K_side_{s}",(.0528,.1096,.005),(X+s*.0534,Y,Z-.0025),G)
    deck(f"frame_K_end_{s}",(.054,.0298,.005),(X,Y+s*.0399,Z-.0025),G)
    # Figured tabs stay parked outside the slide path. No clamp state.
    box("parked_retainer",(.006,.032,.001),(X+s*.047,Y-.006,Z+.0005),N,
        .0004,rot=(0,0,-s*.35))
    cyl("retainer_base",.003,.0018,(X+s*.0415,Y-.021,Z+.0009),N)
for x in (.075,.085):
    cyl("frame_index",.0018,.0003,(X+x,Y+.050,Z+.00015),red)
box("stage_drive",(.022,.094,.034),(.021,Y+.012,Z-.006),G)
cyl("manual_XY_spindle",.009,.158,(X+.154,Y+.064,Z-.095),S)
for z in (-.203,-.226):
    cyl("XY_wheel",.013,.019,(X+.154,Y+.064,z),G)
# Stylised nosepiece with a single installed objective at the optical axis.
cyl("objective_carrier",.064,.026,(X,Y+.041,-.138),G)
cyl("turret",.061,.012,(X,Y+.041,-.119),B)
for i in range(1,6):
    t=math.tau*i/6
    cyl("unoccupied_mount",.014,.005,(X+.041*math.sin(t),Y+.041*(1-math.cos(t)),-.111),N)
for z,r,h,mat in [(-.102,.018,.021,N),(-.081,.016,.022,S),(-.069,.0165,.004,BLUE),
                  (-.061,.014,.012,N),(-.051,.010,.009,N),(-.046,.005,.002,LENS)]:
    cyl("inverted_objective",r,h,(X,Y,z),mat)
# Carrier local origin at the assumed tilt axis. The same exported pivot
# moves the upper housing and condenser together without a fabricated hood.
cyl("tilt_bearing",.017,.114,DOOR_ZERO,S,SIDE)
profile("carrier", [(-.208,.159),(-.025,.159),(-.025,.0),(.022,.0),
                    (.022,.185),(-.186,.205)],-.033,.033,W,parent=door,bevel=.006)
profile("illumination_head",[(-.243,.184),(-.077,.184),(-.077,.313),
                             (-.195,.313),(-.243,.265)],-.048,.048,W,parent=door,bevel=.007)
for z in (.219,.229):
    box("head_join",(.094,.001,.001),(0,-.243,z),S,parent=door)
box("diaphragm",(.040,.005,.009),(0,-.243,.198),B,parent=door)
box("height_guide",(.057,.036,.106),(0,-.102,.117),S,parent=door)
box("condenser_support",(.066,.120,.015),(0,-.147,.071),W,parent=door)
for z,r,h,mat in [(.17,.033,.026,B),(.149,.032,.013,G),(.131,.027,.023,B),
                   (.116,.039,.010,S),(.102,.028,.017,B),(.076,.037,.038,W),
                   (.050,.044,.014,G),(.032,.023,.024,S),(.016,.013,.009,B)]:
    cyl("condenser",r,h,(0,-.185,z),mat,parent=door)
for s in (-1,1):
    cyl("adjuster_pin",.005,.039,(s*.044,-.185,.116),N,SIDE,door)
    cyl("condenser_adjuster",.013,.013,(s*.061,-.185,.116),G,SIDE,door)
bpy.context.view_layer.update()

def collect_subtree_objects(parent_obj: bpy.types.Object) -> list[bpy.types.Object]:
    out = []
    for obj in scene.objects:
        p = obj.parent
        while p is not None:
            if p == parent_obj:
                out.append(obj)
                break
            p = p.parent
    return out


def export_subtree_to_mujoco_objs(
    subtree_root: bpy.types.Object,
    prefix: str,
    scale_factor: float,
) -> tuple[list[dict], Vector, Vector]:
    """Evaluate all renderable objects under subtree_root in local root space,
    scale uniformly by scale_factor, group by material name, and write clean
    triangulated Z-up Wavefront OBJ files into MUJOCO_DIR."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    inv_root = subtree_root.matrix_world.inverted()
    mat_buckets: dict[str, dict] = {}

    for obj in collect_subtree_objects(subtree_root):
        if obj.type not in ("MESH", "CURVE", "FONT"):
            continue
        eval_obj = obj.evaluated_get(depsgraph)
        try:
            mesh = eval_obj.to_mesh()
        except RuntimeError:
            continue
        if mesh is None or len(mesh.vertices) == 0:
            eval_obj.to_mesh_clear()
            continue

        mesh.calc_loop_triangles()
        local_mat = inv_root @ eval_obj.matrix_world
        normal_mat = local_mat.to_3x3().inverted_safe().transposed()
        verts_scaled = [(local_mat @ v.co) * scale_factor for v in mesh.vertices]
        mats = mesh.materials

        for tri in mesh.loop_triangles:
            v0, v1, v2 = (
                verts_scaled[tri.vertices[0]],
                verts_scaled[tri.vertices[1]],
                verts_scaled[tri.vertices[2]],
            )
            cross = (v1 - v0).cross(v2 - v0)
            if cross.length < 1e-12:
                continue

            mat_idx = tri.material_index
            if mats and 0 <= mat_idx < len(mats) and mats[mat_idx] is not None:
                mat_name = mats[mat_idx].name
            else:
                mat_name = "unassigned"

            bucket = mat_buckets.setdefault(mat_name, {"verts": [], "norms": [], "faces": []})
            poly = mesh.polygons[tri.polygon_index]
            face_n = cross.normalized()
            tri_indices = []
            for vi in tri.vertices:
                v_pos = verts_scaled[vi]
                if poly.use_smooth:
                    vn = normal_mat @ mesh.vertices[vi].normal
                    vn = vn.normalized() if vn.length > 1e-9 else face_n
                else:
                    vn = face_n
                bucket["verts"].append((v_pos.x, v_pos.y, v_pos.z))
                bucket["norms"].append((vn.x, vn.y, vn.z))
                tri_indices.append(len(bucket["verts"]))
            bucket["faces"].append(tuple(tri_indices))

        eval_obj.to_mesh_clear()

    submesh_entries = []
    bbox_min = Vector((1e9, 1e9, 1e9))
    bbox_max = Vector((-1e9, -1e9, -1e9))

    for idx, mat_name in enumerate(sorted(mat_buckets.keys())):
        bucket = mat_buckets[mat_name]
        if not bucket["faces"]:
            continue
        filename = f"{prefix}_m{idx:02d}.obj"
        out_path = MUJOCO_DIR / filename

        lines = [
            f"# ZEISS LSM 900 on Axio Observer 7 enclosure metric Z-up mesh ({mat_name})",
            f"o {prefix}_m{idx:02d}",
        ]
        for vx, vy, vz in bucket["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
            bbox_min.x = min(bbox_min.x, vx)
            bbox_min.y = min(bbox_min.y, vy)
            bbox_min.z = min(bbox_min.z, vz)
            bbox_max.x = max(bbox_max.x, vx)
            bbox_max.y = max(bbox_max.y, vy)
            bbox_max.z = max(bbox_max.z, vz)
        for nx, ny, nz in bucket["norms"]:
            lines.append(f"vn {nx:.6f} {ny:.6f} {nz:.6f}")
        for i0, i1, i2 in bucket["faces"]:
            lines.append(f"f {i0}//{i0} {i1}//{i1} {i2}//{i2}")

        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        spec = MATERIAL_SPECS.get(
            mat_name,
            {"rgba": [0.76, 0.79, 0.83, 1.0], "specular": 0.65, "shininess": 0.72},
        )
        submesh_entries.append({
            "obj": f"confocal_microscope/{filename}",
            "material": mat_name,
            "rgba": spec["rgba"],
            "specular": spec["specular"],
            "shininess": spec["shininess"],
            "tris": len(bucket["faces"]),
        })

    return submesh_entries, bbox_min, bbox_max


static, lo, hi = export_subtree_to_mujoco_objs(STATIC_ROOT, 'static', 1.0)
moving, d_lo, d_hi = export_subtree_to_mujoco_objs(door, 'door', 1.0)
size = [round(max(hi[i], d_hi[i]+DOOR_ZERO[i])-min(lo[i], d_lo[i]+DOOR_ZERO[i]),6) for i in range(3)]
if any(abs(x-y) > .0001 for x,y in zip(size,DIMS)):
    raise ValueError(f"LSM 900 on Axio Observer 7 envelope mismatch {size}")
boxes = []


def barrier(name, center, dims):
    boxes.append(dict(name=name,pos=center,half_size=[v/2 for v in dims]))


barrier("lower_stand",(X,0,-.24),(.141,.595,.154))
barrier("observation_head",(X,-.214,-.087),(.148,.15,.137))
barrier("scanner",(-.2,.020,-.18),(.4,.255,.24))
barrier("left_port",(.071,.020,-.223),(.153,.100,.089))
barrier("pillar_below_bearing",(X,.219,-.105),(.154,.072,.190))
for part in stage_parts:
    barrier(*part)


def loading_model():
    def vec(v):
        return ' '.join(f'{x:.10g}' for x in v)
    def site(parent,name,p):
        ET.SubElement(parent,'site',name=name,pos=vec(p),size='.001',rgba='0 0 0 0',group='4')
    def surface(parent,name,kind,p,sz,**attrs):
        ET.SubElement(parent,'geom',type=kind,name=name,pos=vec(p),size=vec(sz),
                      group='3',rgba='0 0 0 0',solref='.0007 1',solimp='.999 .9999 .00001',**attrs)

    model=ET.Element('mujoco',model='ZEISS_Observer_7_LSM_900')
    ET.SubElement(model,'compiler',angle='radian')
    ET.SubElement(model,'option',timestep='.0001',integrator='implicitfast')
    assets=ET.SubElement(model,'asset')
    world=ET.SubElement(model,'worldbody')
    body=ET.SubElement(world,'body',name='observer')
    arm=ET.SubElement(body,'body',name='transmitted_light_carrier',pos=vec(DOOR_ZERO))
    ET.SubElement(arm,'joint',name='carrier_tilt',type='hinge',axis='-1 0 0',limited='true',
                  range=vec((0,TRAVEL)),damping='.32',frictionloss='.08',solreflimit='.001 1')
    ET.SubElement(arm,'inertial',mass='.65',pos='0 -.14 .175',diaginertia='.009 .006 .005')
    for parent,parts in ((body,static),(arm,moving)):
        for part in parts:
            mesh=Path(part['obj'])
            ET.SubElement(assets,'mesh',name=mesh.stem,file=mesh.name,inertia='shell')
            ET.SubElement(parent,'geom',type='mesh',mesh=mesh.stem,rgba=vec(part['rgba']),
                          group='2',mass='0',contype='0',conaffinity='0')
    for p in boxes:
        surface(body,p['name'],'box',p['pos'],p['half_size'])
    # External clearance envelopes only. No internal optics or moving XY stage.
    surface(body,'objective_housing','cylinder',(X,Y,-.085),(.017,.028))
    surface(body,'objective_tip','cylinder',(X,Y,-.051),(.010,.006))
    surface(arm,'arm_back','box',(0,0,.088),(.033,.022,.088))
    surface(arm,'arm_top','box',(0,-.152,.248),(.048,.075,.064))
    surface(arm,'front_grip','box',(0,-.235,.225),(.048,.008,.040))
    surface(arm,'carrier_bridge','box',(0,-.109,.172),(.033,.083,.013))
    surface(arm,'guide','box',(0,-.102,.117),(.0285,.018,.053))
    surface(arm,'support','box',(0,-.147,.071),(.033,.060,.0075))
    surface(arm,'condenser_housing','cylinder',(0,-.185,.111),(.039,.054))
    surface(arm,'condenser_rim','cylinder',(0,-.185,.050),(.044,.007))
    surface(arm,'condenser_end','cylinder',(0,-.185,.02725),(.023,.01575))
    site(arm,'housing_push',(0,-.243,.240))
    site(body,'slide_support',(X,Y,Z))
    site(body,'top_entry',(X,Y,Z+.09))
    site(body,'frame_red_dot',(X+.075,Y+.050,Z+.0003))
    slide=ET.SubElement(world,'body',name='specimen_slide',pos=vec((X,Y,Z+.0005)))
    ET.SubElement(slide,'freejoint',name='slide_free')
    ET.SubElement(slide,'geom',name='slide_glass',type='box',size='.038 .013 .0005',
                  mass='.00494',rgba='.35 .76 .82 .62',friction='.45 .003 .0001',
                  solref='.0007 1',solimp='.999 .9999 .00001')
    site(slide,'slide_center',(0,0,0))
    sensors=ET.SubElement(model,'sensor')
    ET.SubElement(sensors,'jointpos',name='tilt_rad',joint='carrier_tilt')
    path=MUJOCO_DIR/'confocal_microscope.xml'
    ET.indent(model)
    ET.ElementTree(model).write(path,encoding='utf-8',xml_declaration=True)
    return dict(mjcf=path.name,lid_joint='carrier_tilt',passive=True,
                support_site='slide_support',entry_site='top_entry',handle_sites=['housing_push'],
                sample_port_local_m=[X,Y,Z],free_parts=['specimen_slide'],
                scope='Tilt the illumination carrier and handle a loose slide on a seated K frame. No clamp, motor, optical or acquisition functions.')

doc = dict(schema='sciencegym.articulated_instrument.v1',device_type='confocal_microscope',
           commercial_model=ROOT_OBJ["commercial_model"],
           manual_source='assets/zeiss_lsm900_confocal_v1/equipment_research.json',
           real_dimensions_m=DIMS,target_size_m=DIMS,normalized_size_m=DIMS,normalization_scale=1.0,
           dimensions_status='nominal components, photo-estimated placement',
           closed_mesh_extents_m=size,front_axis=[0,-1,0],up_axis=[0,0,1],bottom_z_local_m=-.325,
           static_submeshes=static,collision_boxes_local=boxes,buttons_local_m=controls,
           control_surface='stand controls, optional right TFT and ZEN workstation',
           control_outward_normal=[0,-math.cos(a),-math.sin(a)],
           normal_scope="TFT only. Stand buttons do not share one normal.",
           sample_port_local_m=[X,Y,Z],sample_entry_axis=[0,0,-1],
           sample_interface='76 x 26 mm slide across the K frame aperture, retainers parked',
           operation_model=loading_model(),
           verification="Manual loading proxy. Dimensions and mechanical response partly estimated.",
           door_mechanism=dict(kind='hinge',component='transmitted_light_carrier',joint_axis=[-1,0,0],
                               joint_range=[0,TRAVEL],entry_side='top',origin_local_m=DOOR_ZERO,
                               handle_closed_local_m=[X,-.022,.252],handle_type='housing estimate',
                               submeshes=moving))
(MUJOCO_DIR/'articulation.json').write_text(json.dumps(doc,indent=2)+'\n',encoding='utf-8')
bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR/'zeiss_lsm900_confocal.glb'), export_format='GLB',
                          export_extras=True, export_apply=True)
box("studio_floor",(180,180,.04),(0,0,-.345),make_material('floor',(.82,.83,.85)),parent=None)

def add_area_light(name: str, pos, target, energy: float, size: float, size_y: float | None = None, color=(1.0, 1.0, 1.0)) -> bpy.types.Object:
    ldata = bpy.data.lights.new(name=name, type="AREA")
    ldata.energy = energy
    ldata.color = color
    if size_y is not None:
        ldata.shape = "RECTANGLE"
        ldata.size = size
        ldata.size_y = size_y
    else:
        ldata.size = size
    lobj = bpy.data.objects.new(name=name, object_data=ldata)
    scene.collection.objects.link(lobj)
    lobj.location = Vector(pos)
    lobj.rotation_euler = (Vector(target) - lobj.location).to_track_quat("-Z", "Y").to_euler()
    return lobj

add_area_light("Key",(-2.2,-4.5,3.5),(0,0,0),475.,4.)
add_area_light("Rim",(3.,-.5,2.7),(0,0,0),275.,3.)
add_area_light("Fill",(.7,-3.,.3),(0,0,0),80.,1.4)
cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 58.0
cam_data.sensor_width = 36.0
cam_data.clip_start = 0.02
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


def aim_camera(pos, target) -> None:
    cam_obj.location = Vector(pos)
    cam_obj.rotation_euler = (Vector(target) - cam_obj.location).to_track_quat("-Z", "Y").to_euler()


scene.render.resolution_x = 1000
scene.render.resolution_y = 1000
aim_camera((.18,-1.91,.322),(0,0,-.003))
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/'zeiss_lsm900_confocal.blend'),compress=True)
for label, travel, position, target in [
    ('front',0,(.190,-1.765,.087),(0,0,0)),
    ('hero',0,(1.03,-1.62,.76),(0,0,-.018)),
    ('access',TRAVEL,(.84,-.976,.695),(.108,.035,.022)),
    ('stage',TRAVEL,(.361,-.193,.434),(X,Y,-.05)),
]:
    door.rotation_euler.x = -travel
    aim_camera(position,target)
    scene.render.filepath = str(EVIDENCE_DIR/f"zeiss_lsm900_confocal_{label}.png")
    bpy.ops.render.render(write_still=True)

# Standalone rack component, never counted in the stand envelope.
for obj in [ROOT_OBJ,*collect_subtree_objects(ROOT_OBJ)]:
    obj.hide_render = True
rack = make_empty("Airyscan_2_rack_module")
profile("rack_unit",[(-.125,-.065),(-.118,-.0725),(.118,-.0725),(.125,-.065),
                     (.125,.065),(.118,.0725),(-.118,.0725),(-.125,.065)],
        -.20,.20,S,axis=1,parent=rack,bevel=.002)
box("face",(.231,.001,.122),(0,-.1995,0),W,parent=rack)
for s in (-1,1):
    for z in (-.029,.029):
        cyl("rack_screw",.0025,.001,(s*.112,-.1995,z),N,FACE,rack)
    for k in range(34):
        for z in (-.049,.049):
            box("vent",(.0004,.004,.019),(s*.1248,-.172+.0104*k,z),G,.0001,rack)
    box("side_seam",(.0004,.39,.001),(s*.1248,0,0),G,parent=rack)
bpy.context.view_layer.update()
rack_parts,lower,upper=export_subtree_to_mujoco_objs(rack,"airyscan2",1.)
(MUJOCO_DIR/'airyscan2.json').write_text(json.dumps(dict(submeshes=rack_parts,
    nominal_m=[.250,.400,.145],placement="separate rack"),indent=2)+'\n',encoding='utf8')
bpy.ops.object.select_all(action='DESELECT')
for obj in [rack,*rack.children]:
    obj.select_set(True)
bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR/'airyscan2.glb'),export_format='GLB',
                          use_selection=True,export_apply=True)
rack.location.z=-.2525
aim_camera((.66,-.726,.135),(0,0,-.2525))
scene.render.filepath=str(EVIDENCE_DIR/'airyscan2.png')
bpy.ops.render.render(write_still=True)
