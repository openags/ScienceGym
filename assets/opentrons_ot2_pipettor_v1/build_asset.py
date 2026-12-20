"""Build the OT-2 enclosure and passive deck interfaces in metres."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "pipetting_station"
for directory in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    directory.mkdir(parents=True, exist_ok=True)
DIMS = (.630, .570, .660)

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


ROOT_OBJ = make_empty("OPENTRONS_OT2")
ROOT_OBJ["commercial_model"] = "Opentrons OT-2"
ROOT_OBJ["device_type"] = "pipetting_station"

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
FRAME = make_material("powder_graphite", (.15,.15,.17), metallic=.16, roughness=.38)
DARK = make_material("hinge_polymer", (.075,.08,.09))
SHELL = make_material("silver", (.82,.83,.85), metallic=.58, roughness=.29)
SLATE = make_material("grey", (.49,.50,.54), metallic=.48)
INSET = make_material("shadow", (.23,.24,.26), metallic=.25)
GLASS = make_material("clear_polycarbonate", (.80,.86,.93), alpha=.105, roughness=.12, coat=.15)
EDGE = make_material("window_edge", (.52,.60,.67), alpha=.52, roughness=.25)
BLUE = make_material("indicator", (.11,.59,.94), emission_srgb=(.1,.63,1), emission_strength=2.1)
GREEN = make_material("led", (.16,.58,.32), emission_srgb=(.2,.76,.24), emission_strength=.8)
FRONT = (math.pi/2, 0, 0)
SIDE = (0, math.pi/2, 0)
DOOR_ZERO = (0,-.279,.023)
door = make_empty("lower_front_panel", DOOR_ZERO, parent=ROOT_OBJ)


def box(name, size, center, mat, bevel=.0014, parent=STATIC_ROOT):
    return add_box(name, size, center, mat, parent, bevel=bevel, segments=4)


def rounded_side(name, x):
    # One continuous extrusion per side with four radiused corners and an open centre.
    def outline(w, h, r):
        for j, (sy, sz) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
            for k in range(9):
                t = (j + k / 8) * math.pi / 2
                yield sy*(w-r)+r*math.cos(t), .005 + sz*(h-r)+r*math.sin(t)

    rings = [list(outline(.282,.325,.027)), list(outline(.239,.267,.010))]
    n = len(rings[0])
    vertices = [(x+dx,y,z) for dx in (-.026,.026) for ring in rings for y,z in ring]
    faces = []
    for i in range(n):
        j = (i+1) % n
        for a, b in [(0,n),(n,3*n),(3*n,2*n),(2*n,0)]:
            faces.append((a+i,a+j,b+j,b+i))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = _bind(name, mesh, (0,0,0), FRAME, STATIC_ROOT)
    bevel = obj.modifiers.new("Rounded shell", "BEVEL")
    bevel.width, bevel.segments = .003, 3
    obj.modifiers.new("Face normals", "WEIGHTED_NORMAL")


for sign in (-1,1):
    x = sign*.289
    rounded_side(f"SideFrame_{sign}", x)
    box("side_window", (.004,.485,.544), (x,0,.005), GLASS)
    box("side_inner_shroud", (.009,.473,.118), (sign*.269,0,.209), SHELL)
    for y in (-.241,.241):
        add_cyl("rubber_foot",.017,.010,(x,y,-.325),DARK,STATIC_ROOT)
        for z in (-.285,.295):
            add_cyl("frame_bolt",.004,.0018,(sign*.314,y,z),INSET,STATIC_ROOT,rot=SIDE)
    for z in (-.265,.285):
        add_cyl("corner_bolt",.004,.002,(sign*.252,-.274,z),INSET,STATIC_ROOT,rot=FRONT)
    box("lower_catch",(.043,.012,.024),(sign*.239,-.265,-.261),DARK)
    box("upper_hinge_leaf",(.048,.009,.018),(sign*.234,-.279,.036),DARK)
    box("moving_hinge_leaf",(.048,.009,.018),(sign*.234,-.005,-.013),DARK,parent=door)
    add_cyl("hinge_pin",.0055,.052,(sign*.234,-.279,.023),DARK,STATIC_ROOT,rot=SIDE)
    for dx in (-.014,.014):
        add_cyl("hinge_screw",.0025,.001,(sign*.234+dx,-.284,.036),INSET,STATIC_ROOT,rot=FRONT)
        add_cyl("hinge_screw",.0025,.001,(sign*.234+dx,-.010,-.013),INSET,door,rot=FRONT)

box("roof",(.530,.47,.004),(0,0,.323),GLASS)
box("rear",(.526,.004,.565),(0,.270,.012),GLASS)
box("upper_front_fixed",(.525,.004,.252),(0,-.274,.151),GLASS)
box("front_lower_clear",(.525,.004,.291),(0,0,-.148),GLASS,parent=door)
for x in (-.262,.262):
    box("door_perimeter",(.0015,.004,.290),(x,0,-.148),EDGE,parent=door)
box("door_lower_edge",(.525,.004,.0018),(0,0,-.293),EDGE,parent=door)
box("door_upper_edge",(.525,.004,.0018),(0,0,-.0025),EDGE,parent=door)
box("door_clear_lip",(.066,.009,.012),(0,-.0045,-.286),EDGE,parent=door)
# Panel sits 5 mm behind the pin in the closed pose.
for part in door.children:
    part.location.y += .005
for y in (-.246,.246):
    box("header",(.533,.054,.053),(0,y,.301),SHELL,.011)
    box("header_lip",(.530,.002,.003),(0,y-.027,.289),SLATE)
box("base",(.531,.546,.045),(0,0,-.293),SHELL,.012)
box("base_reveal",(.528,.002,.002),(0,-.272,-.273),SLATE)
add_label("wordmark","opentrons",(-.18,-.2736,.307),.026,FRAME,STATIC_ROOT,rot=FRONT)
for radius, offset, mat in [(.0135,-.283,SHELL),(.0108,-.284,DARK),(.0088,-.2845,BLUE)]:
    add_cyl("front_indicator",radius,.001,( -.289,offset,.260),mat,STATIC_ROOT,rot=FRONT)
box("left_service_strip",(.042,.014,.424),(-.286,.278,-.015),FRAME,.003)
for i in range(5):
    add_cyl("side_indicator",.0025,.002,(-.307,.276,.150-i*.012),GREEN,STATIC_ROOT,rot=SIDE)
for i, z in enumerate((-.111,-.140,-.174)):
    box("connection_outline",(.003,.015,.014),(-.308,.274,z),DARK)

# OT-2 Standard Deck v5 (mm converted to m). Axes point right and back.
# The defined corner offset is relative to slot 1, not the machine centre.
DECK_Z=-.260
slots={str(j*3+i+1):(-.1965+.1325*i+.064,-.21457+.0905*j+.043,DECK_Z)
       for j in range(4) for i in range(3)}
seats=[]
def seat(name,pos,size):
    seats.append((name,pos,size))
    box(name,size,pos,SLATE,.00025)

box("work_surface",(.495,.455,.010),(0,-.008,-.265),SHELL)
for name,(x,y,z) in slots.items():
    if name=="12":
        box("bin_shell",(.126,.085,.096),(x,y,z+.048),SHELL,.007)
        box("bin_lip",(.131,.089,.012),(x,y,z+.099),INSET,.003)
        box("bin_shadow",(.118,.079,.001),(x,y,z+.1055),DARK)
        continue
    # Shared boundaries separate adjacent slots. The front and right
    # registration contacts are compliant in MJCF.
    seat(name+"_left",(x-.06625,y+.005,z+.002),(.0045,.056,.004))
    seat(name+"_back",(x-.006,y+.04525,z+.002),(.100,.0045,.004))
    if name in ("3","6","9","11"):
        seat(name+"_right",(x+.06625,y+.005,z+.002),(.0045,.056,.004))
    if name in ("1","2","3"):
        seat(name+"_front",(x-.006,y-.04525,z+.002),(.100,.0045,.004))
    add_label("slot_number",name,(x,y,z+.00003),.024,SLATE,STATIC_ROOT,rot=(0,0,0),extrude=.00001)

# Home gantry is at the rear right. Tool envelopes and offsets are estimates.
for x in (-.224,.224):
    box("overhead_track",(.040,.47,.066),(x,0,.216),SLATE,.004)
    box("track_inset",(.017,.465,.005),(x,0,.183),INSET)
box("cross_beam",(.465,.092,.110),(0,.201,.204),SHELL,.006)
box("beam_reveal",(.456,.006,.020),(0,.153,.220),INSET)
box("carriage_casing",(.122,.103,.310),(.143,.103,.123),SHELL,.008)
box("carriage_cap",(.109,.007,.288),(.143,.05,.128),SHELL,.003)
for x in (.114,.172):
    box("tool_silhouette",(.041,.043,.039),(x,.091,-.049),INSET,.005)
    add_cyl("tool_lower",.008,.032,(x,.091,-.081),DARK,STATIC_ROOT)
for radius, y, mat in [(.034,.046,INSET),(.026,.0452,SHELL),(.011,.0444,BLUE)]:
    add_cyl("roundel",radius,.001,(.143,y,.027),mat,STATIC_ROOT,rot=FRONT)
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
                mat_name = "ot2_brushed_alu"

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
            f"# Opentrons OT-2 enclosure metric Z-up mesh ({mat_name})",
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
            "obj": f"pipetting_station/{filename}",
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
    raise ValueError(f"OT-2 envelope mismatch {size}")
boxes = []


def barrier(name, center, dims):
    boxes.append(dict(name=name,pos=center,half_size=[v/2 for v in dims]))


barrier('floor',(0,0,-.293),(.526,.546,.044))
barrier('rear',(0,.270,.012),(.526,.004,.565))
barrier('roof',(0,0,.323),(.530,.47,.004))
barrier('fixed_front',(0,-.274,.151),(.525,.004,.252))
barrier('header',(0,-.246,.301),(.533,.054,.053))
for x in (-.289,.289):
    barrier(f'wall_{x}',(x,0,.005),(.052,.564,.650))

# Corning 3596, Opentrons labware definition v1. Positions are measured
# from the lower left of the footprint. The contact shape is its outer skirt.
plate_size=(.12776,.08547,.01422)
well_positions={f"{chr(65+r)}{col+1}":(.01438+.009*col-.06388,.07424-.009*r-.042735)
                for r in range(8) for col in range(12)}
sx,sy,sz=slots["1"]
plate_origin=(sx-.00012,sy+.000265,sz+.00711)
plate_root=make_empty("Corning_3596",plate_origin,parent=ROOT_OBJ)
plate_mat=make_material("polystyrene",(.78,.84,.88),alpha=.73,roughness=.24)
plate=box("flat_bottom_96",plate_size,(0,0,0),plate_mat,bevel=0,parent=plate_root)
holes=bmesh.new()
from mathutils import Matrix
for x,y in well_positions.values():
    bmesh.ops.create_cone(holes,cap_ends=True,segments=24,radius1=.00343,radius2=.00343,
                          depth=.012,matrix=Matrix.Translation((x,y,.00244)))
mesh=bpy.data.meshes.new("well_cutters")
holes.to_mesh(mesh)
holes.free()
cutter=_bind("well_cutters",mesh,(0,0,0),plate_mat,plate_root)
mod=plate.modifiers.new("Wells","BOOLEAN")
mod.operation="DIFFERENCE"
mod.object=cutter
bpy.context.view_layer.objects.active=plate
bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.data.objects.remove(cutter,do_unlink=True)
bpy.data.meshes.remove(mesh)
bpy.context.view_layer.update()
plate_meshes,_,_=export_subtree_to_mujoco_objs(plate_root,"corning_3596",1.0)


def export_operation():
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{x:.11g}" for x in values)

    root=ET.Element("mujoco",model="ot2")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",integrator="implicitfast",timestep=".0002")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="enclosure")

    def visual(body,meshes):
        for part in meshes:
            p=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=p.stem,file=p.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=p.stem,rgba=vec(part["rgba"]),
                          group="2",mass="0",contype="0",conaffinity="0")

    def contact(body,name,pos,half):
        ET.SubElement(body,"geom",name=name,type="box",size=vec(half),pos=vec(pos),
                      group="3",rgba="0 0 0 0",friction=".23 .0002 .00001",
                      solref=".001 1",solimp=".995 .999 .00005")

    visual(base,static)
    for block in boxes:
        contact(base,block["name"],block["pos"],block["half_size"])
    for name,pos,dims in seats:
        contact(base,name,pos,[x/2 for x in dims])
    contact(base,"deck",(0,-.008,DECK_Z-.005),(.2475,.2275,.005))
    x,y,z=slots["12"]
    contact(base,"trash_body",(x,y,z+.048),(.063,.0425,.048))
    contact(base,"trash_lip",(x,y,z+.099),(.0655,.0445,.006))
    contact(base,"parked_head",(.143,.103,.123),(.061,.052,.155))
    for i,x in enumerate((.114,.172)):
        contact(base,f"parked_tool_{i}",(x,.091,-.0645),(.0205,.0215,.0325))
    panel=ET.SubElement(base,"body",name="window",pos=vec(DOOR_ZERO))
    ET.SubElement(panel,"joint",name="door_angle",type="hinge",axis="-1 0 0",
                  limited="true",range=vec((0,math.pi/2)),damping=".09",frictionloss=".14")
    ET.SubElement(panel,"inertial",mass=".75",pos="0 .005 -.148",
                  diaginertia=".0054 .0226 .0173")
    visual(panel,moving)
    contact(panel,"window_panel",(0,.005,-.148),(.2625,.002,.1455))
    contact(panel,"window_lip",(0,.0005,-.286),(.033,.0045,.006))
    ET.SubElement(panel,"site",name="pull_edge",pos="0 -.004 -.286",size=".002",group="4")

    for name,(x,y,z) in slots.items():
        if name=="12":
            continue
        ET.SubElement(base,"site",name="slot_"+name,pos=vec((x,y,z)),size=".001",group="4")
        # Deck v5 specifies back-left-bottom registration. These two rounded
        # contact patches approximate the front and right spring contacts.
        for edge,axis,pos in (("right",(1,0,0),(x+.06555,y-.030,z+.002)),
                              ("front",(0,-1,0),(x+.051,y-.0442,z+.002))):
            # Slot 1 starts populated. Preload the contacts against the
            # actual Corning footprint registered to the rear left corner.
            shift=(.00021 if edge=="right" else .00027) if name=="1" else 0.
            pos=tuple(q+shift*a for q,a in zip(pos,axis))
            key=f"slot_{name}_{edge}_spring"
            tab=ET.SubElement(base,"body",name=key,pos=vec(pos))
            ET.SubElement(tab,"joint",type="slide",axis=vec(axis),name=key+"_slide",
                          range=vec((-shift,.0008-shift)),limited="true",
                          springref=str(-shift),stiffness="260",damping=".95")
            ET.SubElement(tab,"geom",name=key+"_pad",type="sphere",size=".002",mass=".0009",
                          rgba=".33 .35 .38 1",friction=".16 .0002 .00001",solref=".001 1",
                          solimp=".995 .999 .00005")

    body=ET.SubElement(world,"body",name="corning_3596",pos=vec(plate_origin))
    ET.SubElement(body,"freejoint",name="plate_free")
    ET.SubElement(body,"inertial",mass=".04",pos="0 0 0",diaginertia=".000025 .000055 .000079")
    visual(body,plate_meshes)
    contact(body,"plate_skirt",(0,0,0),[x/2 for x in plate_size])
    for name,(x,y) in well_positions.items():
        ET.SubElement(body,"site",name="well_"+name,pos=vec((x,y,.00711)),size=".0004",group="4")
    path=MUJOCO_DIR/"pipetting_station.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,lid_joint="door_angle",plate_joint="plate_free",
                labware="corning_96_wellplate_360ul_flat/1",well_sites=["well_"+k for k in well_positions],
                slot_sites=[f"slot_{n}" for n in range(1,12)],sample_port_local_m=slots["2"],
                support_site="slot_2",insertion_axis=[0,0,-1],
                initial_state="Window closed. Corning 3596 seated in slot 1. Gantry parked rear right.",
                scope="Manual plate handling on an installed deck. Well landmarks only. No pipetting.")


doc = dict(schema='sciencegym.articulated_instrument.v1',device_type='pipetting_station',
           commercial_model='Opentrons OT-2',manual_source='assets/opentrons_ot2_pipettor_v1/equipment_research.json',
           coordinate_frame='metres, Z up, front -Y',real_dimensions_m=DIMS,
           target_size_m=DIMS,normalized_size_m=DIMS,normalization_scale=1.0,
           closed_mesh_extents_m=size,front_axis=[0,-1,0],up_axis=[0,0,1],bottom_z_local_m=-.330,
           static_submeshes=static,collision_boxes_local=boxes,buttons_local_m={},
           operation_model=export_operation(),scope='Installed deck, manual door and labware handling only.',
           door_mechanism=dict(kind='hinge',joint_axis=[-1,0,0],joint_range=[0,math.pi/2],
                               origin_local_m=DOOR_ZERO,handle_closed_local_m=[0,-.283,-.263],
                               contact_type='lower window edge',submeshes=moving))
(MUJOCO_DIR/'articulation.json').write_text(json.dumps(doc,indent=2)+'\n',encoding='utf-8')
bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR/'opentrons_ot2.glb'), export_format='GLB',
                          export_extras=True, export_apply=True)
box("studio_floor",(22,22,.04),(0,0,-.350),make_material('floor',(.82,.83,.85)),parent=None)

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

add_area_light("KeySoftboxLeft", (-1.35, -0.55, 1.55), (0.0, 0.00, 0.00), energy=175.0, size=1.40, color=(1.00, 0.99, 0.98))
add_area_light("RimStripRight", (+1.45, +0.30, 1.25), (0.0, 0.04, 0.02), energy=145.0, size=0.80, size_y=1.60, color=(0.94, 0.97, 1.00))
add_area_light("BackSweepGlow", (0.00, +1.70, 1.40), (0.0, 0.72, 0.12), energy=130.0, size=2.40, color=(0.98, 0.99, 1.00))
add_area_light("OverheadDeckSoft", (-0.10, +0.10, 1.55), (0.0, -0.02, -0.02), energy=45.0, size=1.10, color=(1.00, 1.00, 1.00))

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


scene.render.resolution_x = 1200
scene.render.resolution_y = 1000
aim_camera((1.13,-1.94,.32), (0,-.015,0))
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/'opentrons_ot2.blend'),compress=True)
for label, rotation, position, target in [
    ('closed',0,(1.13,-1.94,.32),(0,-.015,0)),
    ('open',-math.pi/2,(1.18,-2.18,.42),(0,-.117,-.01)),
    ('front',0,(0,-1.92,.04),(0,0,0)),
]:
    door.rotation_euler.x = rotation
    aim_camera(position,target)
    scene.render.filepath = str(EVIDENCE_DIR/f"ot2_{label}.png")
    bpy.ops.render.render(write_still=True)
print(f"OT-2 bounds {size}")
