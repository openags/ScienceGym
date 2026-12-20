"""Build the Talos F200X G2 enclosure as an isolated, metre-scale visual reference in Blender."""
from __future__ import annotations

import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Euler, Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "tem_microscope"
for directory in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    directory.mkdir(parents=True, exist_ok=True)
DIMS = (1.38, 1.68, 2.32)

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


ROOT_OBJ = make_empty("TALOS_F200X_G2")
ROOT_OBJ["commercial_model"] = "Thermo Scientific Talos F200X G2"
ROOT_OBJ["device_type"] = "tem_microscope"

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
# Floor-standing G2. Dimensions are working estimates from the face proportions
# in BR52986 p.19 and the three-quarter view in the battery note p.2.
WHITE = make_material("enamel",(.845,.857,.88),metallic=.17,roughness=.42)
FASCIA = make_material("front_panel",(.176,.178,.18),metallic=.085,roughness=.44)
DARK = make_material("anthracite",(.123,.124,.13),roughness=.47)
BLACK = make_material("seal",(.055,.059,.064))
STEEL = make_material("nickel",(.67,.66,.64),metallic=.72)
CHALK = make_material("stage_white",(.96,.945,.93))
GLASS = make_material("smoke",(.28,.275,.29),alpha=.39,coat=.44)
RED = make_material("red",(.81,.08,.09))
BLUE = make_material("alignment_blue",(.08,.20,.48))
FACE = (math.pi/2,0,0)
DOOR_ZERO = (-.516,-.768,.155)
TRAVEL = math.radians(90)
door = make_empty("acoustic_window_estimated_left_pivot", DOOR_ZERO, parent=ROOT_OBJ)
door["estimated_swing_rad"] = TRAVEL
X, Y, Z = -.133, -.609, .057


def box(name, size, center, mat, bevel=.0014, parent=STATIC_ROOT):
    return add_box(name, size, center, mat, parent, bevel=bevel, segments=5)


def plate(text, x, y, z, size, mat, align="CENTER"):
    add_label("print",text,(x,y,z),size,mat,STATIC_ROOT,align,FACE,extrude=.00007)


def section(name, points, low, high, mat, axis=2):
    # Cross section extruded along Z, or along X for the fascia returns.
    n = len(points)
    verts = [(a,b,c) if axis==2 else (c,a,b) for c in (low,high) for a,b in points]
    faces = [list(reversed(range(n))),list(range(n,2*n))]
    faces += [[i,(i+1)%n,(i+1)%n+n,i+n] for i in range(n)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    return _bind(name,mesh,(0,0,0),mat,STATIC_ROOT)


box("plinth",(1.316,1.594,.035),(0,.015,-1.1425),BLACK,.007)
box("cabinet_core",(1.350,1.224,1.954),(0,.224,-.148),DARK,.012)
box("column_crown",(.774,1.046,.341),(0,.030,.9895),FASCIA,.033)
for s in (-1,1):
    curve = [(.605+.085*math.cos(t),-.755+.085*math.sin(t))
             for t in [math.pi*(i/28-.5) for i in range(15)]]
    pts = [(.573,-.840),*curve,(.690,-.401),(.573,-.401)]
    if s<0:
        pts = [(-x,y) for x,y in reversed(pts)]
    section("rolled_front_post",pts,-1.125,.830,WHITE)
    box("side_panel_front",(.117,.540,1.955),(s*.6315,-.127,-.1475),WHITE,.006)
    box("side_panel_rear",(.117,.681,1.955),(s*.6315,.4995,-.1475),WHITE,.006)
    box("side_panel_join",(.006,.016,1.95),(s*.683,.151,-.1475),STEEL)
    box("front_gasket",(.014,.431,1.946),(s*.566,-.602,-.146),BLACK)
    for i in range(4):
        for j in range(3):
            box("rear_louvre",(.002,.119,.019),(s*.689,.275+.136*i,-.015+.035*j),BLACK)
box("lower_storage_panel",(1.127,.428,.820),(0,-.606,-.715),FASCIA,.007)
box("brow",(1.127,.428,.260),(0,-.606,.699),WHITE,.005)
section("brow_return",[(-.820,.569),(-.795,.537),(-.772,.468),(-.391,.468),(-.391,.569)],-.563,.563,WHITE,0)
section("sill_return",[(-.820,-.305),(-.39,-.305),(-.39,-.150),(-.771,-.150),(-.787,-.207),(-.820,-.255)],-.563,.563,WHITE,0)
for z in (-.727,.702):
    add_cyl("service_latch",.016,.016,(-.538,-.827,z),STEEL,STATIC_ROOT,FACE)
    box("keyway",(.003,.001,.015),(-.538,-.835,z),BLACK)
plate("thermo",-.020,-.8205,.761,.045,RED,"RIGHT")
plate("scientific",-.019,-.8205,.761,.045,DARK,"LEFT")
plate("Talos",.515,-.8205,.605,.024,BLUE)
# Integrated OSD, approximate static state based on McGill Fig. 4.
box("OSD_fascia",(.325,.39,.616),(.401,-.582,.159),DARK,.004)
box("panel_bezel",(.254,.009,.190),(.4,-.778,.321),BLACK)
LCD = make_material("lcd",(.81,.81,.81),emission_srgb=(.7,.7,.7),emission_strength=.55)
GREEN = make_material("lcd_green",(.30,.62,.31),emission_srgb=(.25,.55,.20),emission_strength=.37)
box("OSD",(.218,.002,.149),(.4,-.783,.321),LCD)
plate("AVAILABLE",.327,-.7843,.386,.009,GREEN)
for i,word in enumerate(["Lock Display","Reset xyz","Vacuum to Ready","Close Valves","Load Sample"]):
    z = [.356,.337,.318,.299,.261][i]
    box("UI_tile",(.063,.0003,.015),(.327,-.7842,z),GREEN if i in (0,1,4) else FASCIA)
    plate(word,.327,-.7845,z,.0068,CHALK)
for i,word in enumerate(["Pressure readouts","Accelerator         Column","Nitrogen level","Stage position","X     Y     Z      Alpha"]):
    plate(word,.369,-.7843,.385-i*.021,.009,DARK,"LEFT")
# Window frame. No pull bar in the reference. Pivot, opening direction
# and frame edge grasp are hypotheses until inspected on hardware.
for x in (.026,.724):
    box("window_stile",(.052,.041,.589),(x,0,0),FASCIA,.007,door)
for z in (-.27,.27):
    box("window_rail",(.650,.041,.049),(.375,0,z),FASCIA,.006,door)
box("acoustic_glazing",(.65,.013,.492),(.375,0,0),GLASS,.003,door)
box("hinge_reveal",(.044,.340,.616),(-.538,-.561,.159),DARK)
# Open central sleeve. Keep a real bore through every layer to the blind
# stop. Outer contour follows a rectangle, inner contour a circle.
def sleeve(name, outer, inner, near, far, mat):
    n = 96
    verts, faces = [], []
    for y,r in ((near,outer),(near,inner),(far,inner),(far,outer)):
        for i in range(n):
            a = math.tau*i/n
            if isinstance(outer,tuple):
                # Include the four corners exactly even at low tessellation.
                turn = math.atan2(outer[1],outer[0])
                knots = [0,turn,math.pi/2,math.pi-turn,math.pi,math.pi+turn,
                         1.5*math.pi,math.tau-turn,math.tau]
                k, t = divmod(i,n//8)
                a = knots[k]+(knots[k+1]-knots[k])*t/(n//8)
            dx,dz = math.cos(a),math.sin(a)
            radius = min(r[0]/max(abs(dx),1e-9),r[1]/max(abs(dz),1e-9)) if isinstance(r,tuple) else r
            verts.append((X+dx*radius,y,Z+dz*radius))
    for k in range(4):
        for i in range(n):
            j=(i+1)%n
            m=(k+1)%4
            faces.append((k*n+i,k*n+j,m*n+j,m*n+i))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    _bind(name,mesh,(0,0,0),mat,STATIC_ROOT)


sleeve("alcove",(.375,.206),.010,-.565,-.387,DARK)
box("alcove_ceiling",(.754,.178,.206),(-.139,-.476,.365),DARK)
sleeve("stage_block",(.13,.18),.010,-.589,-.565,FASCIA)
sleeve("airlock_housing",.084,.010,-.594,-.589,DARK)
sleeve("white_index",.051,.012,Y,-.594,CHALK)
sleeve("entry_liner",.012,.010,Y,-.594,STEEL)
for i in range(4):
    t = math.tau*(i+.5)/4
    add_cyl("recessed_fastener",.0021,.001,(X+.026*math.cos(t),Y,Z+.026*math.sin(t)),STEEL,STATIC_ROOT,FACE)
plate("Open",X,Y-.0002,Z+.043,.006,DARK)
plate("Close",X+.037,Y-.0002,Z-.011,.005,DARK)
box("alignment",(.0016,.0004,.009),(X,Y-.0002,Z+.0165),BLUE)
box("aux_socket",(.032,.002,.018),(X-.057,-.595,Z-.042),STEEL)
box("aux_recess",(.027,.001,.013),(X-.057,-.596,Z-.042),BLACK)
add_cyl("stage_indicator",.003,.002,(X-.043,-.595,Z-.062),RED,STATIC_ROOT,FACE)
for i in range(9):
    box("pin",(.001,.0005,.002),(X-.067+.0025*i,-.5967,Z-.042),STEEL)
for i in range(35):
    t = .21+i*.036
    add_cyl("rotation_index",.0007,.0003,(X+.035*math.cos(t),Y-.0001,Z+.035*math.sin(t)),
            DARK,STATIC_ROOT,FACE,segs=8,bevel=0)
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
            f"# Thermo Scientific Talos F200X G2 enclosure metric Z-up mesh ({mat_name})",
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
            "obj": f"tem_microscope/{filename}",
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
    raise ValueError(f"Talos F200X G2 envelope mismatch {size}")
boxes = []


def barrier(name, center, dims):
    boxes.append(dict(name=name,pos=center,half_size=[v/2 for v in dims]))


barrier("body",(0,.226,-.148),(1.372,1.228,1.954))
barrier("top",(0,.03,.9895),(.774,1.046,.341))
barrier("lower",(0,-.607,-.638),(1.14,.438,.974))
barrier("upper",(0,-.607,.649),(1.14,.438,.362))
barrier("left_post",(-.62,-.607,-.1475),(.14,.45,1.955))
barrier("right_post",(.63,-.607,-.1475),(.120,.45,1.955))
barrier("osd",(.401,-.586,.159),(.325,.396,.616))
barrier("floor_plinth",(0,.015,-1.1425),(1.316,1.594,.035))
barrier("hinge_reveal",(-.538,-.561,.159),(.044,.340,.616))
barrier("alcove_ceiling",(-.139,-.476,.365),(.754,.178,.206))
for prefix,w,h,y1,y2 in [("stage",.130,.180,-.589,-.565),("alcove",.375,.206,-.565,-.388)]:
    for sign in (-1,1):
        barrier(f"{prefix}_side_{sign}",(X+sign*(w+.016)/2,(y1+y2)/2,Z),(w-.016,y2-y1,2*h))
        barrier(f"{prefix}_guide_{sign}",(X,(y1+y2)/2,Z+sign*(h+.016)/2),(.032,y2-y1,h-.016))


def export_operation_model():
    """Manual acoustic door and passive entry clearance. No vacuum hardware."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    add = ET.SubElement
    model = ET.Element("mujoco", model="tem_microscope")
    add(model,"compiler",angle="radian")
    add(model,"option",timestep=".0002",cone="elliptic",integrator="implicitfast")
    assets = add(model,"asset")
    world = add(model,"worldbody")
    frame = add(world,"body",name="chassis")
    style = dict(group="3",rgba="0 0 0 0",friction=".45 .0003 .00001",solref=".002 1")
    def visual(body,items):
        for item in items:
            obj = Path(item["obj"])
            add(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=obj.stem,group="2",density="0",
                contype="0",conaffinity="0",rgba=vec(item["rgba"]))

    def site(body,name,pos):
        add(body,"site",name=name,pos=vec(pos),size=".001",rgba="0 0 0 0")

    def box_contacts(body,items):
        for b in items:
            add(body,"geom",name=b["name"],type="box",pos=vec(b["pos"]),
                size=vec(b["half_size"]),**style)

    visual(frame,static)
    box_contacts(frame,boxes)
    # Approximate the circular entry with a 24-sided open bore. Never bridge
    # the passage with a convex hull of the surrounding stage or enclosure.
    for i in range(24):
        def point(j,r):
            a = math.pi*j/12
            return X+r*math.cos(a), Z+r*math.sin(a)
        for key,r,y1,y2 in [("mouth",.051,Y,-.594),("stage",.084,-.594,-.589),
                            ("sleeve",.025,-.589,-.388)]:
            name = f"{key}_{i}"
            xy = [point(i,.010),point(i,r),point(i+1,r),point(i+1,.010)]
            add(assets,"mesh",name=name,vertex=vec(v for y in (y1,y2) for x,z in xy for v in (x,y,z)))
            add(frame,"geom",type="mesh",mesh=name,name=name,**style)
    panel = add(world,"body",name="acoustic_door",pos=vec(DOOR_ZERO))
    add(panel,"joint",name="door_hinge",type="hinge",axis="0 0 -1",limited="true",
        range=vec((0,TRAVEL)),damping=".85",frictionloss=".35",solreflimit=".002 1")
    visual(panel,moving)
    add(panel,"inertial",pos=".375 0 0",mass="9",diaginertia=".31 .85 .55")
    for key,x,z,size in [("hinge_stile",.026,0,(.026,.0205,.2945)),("free_stile",.724,0,(.026,.0205,.2945)),
                         ("lower_rail",.375,-.27,(.325,.0205,.0245)),("upper_rail",.375,.27,(.325,.0205,.0245)),
                         ("glazing",.375,0,(.325,.0065,.246))]:
        add(panel,"geom",type="box",name=key,pos=vec((x,0,z)),size=vec(size),**style)
    site(panel,"frame_edge",(.724,-.0205,0))
    site(frame,"entry",(X,Y,Z))
    ET.indent(model)
    ET.ElementTree(model).write(MUJOCO_DIR/"tem_microscope.xml",encoding="utf-8")
    return dict(mjcf="tem_microscope.xml",door_joint="door_hinge",grip_site="frame_edge",
                entry_site="entry",sample_port_local_m=[X,Y,Z],controls={},
                scope="Passive acoustic door and straight clearance only. No holder seal, rotation, pumping or imaging.")

doc = dict(schema='sciencegym.articulated_instrument.v1',device_type='tem_microscope',
           commercial_model=ROOT_OBJ["commercial_model"],
           manual_source='assets/fei_talos_f200x_tem_v1/equipment_research.json',
           real_dimensions_m=DIMS,target_size_m=DIMS,normalized_size_m=DIMS,normalization_scale=1.0,
           dimensions_status="estimated, uncalibrated",closed_mesh_extents_m=size,
           front_axis=[0,-1,0],up_axis=[0,0,1],bottom_z_local_m=-1.16,
           static_submeshes=static,collision_boxes_local=boxes,buttons_local_m={},
           control_surface='on_system_touchscreen_and_external_workstation',
           touchscreen=dict(center_m=[.4,-.784,.321],size_m=[.218,.149],
                            load_sample_region_center_m=[.327,-.7845,.261],state="illustrative only"),
           control_outward_normal=[0,-1,0],sample_port_local_m=[X,Y,Z],
           sample_entry_axis=[0,1,0],sample_interface="single tilt TEM holder",
           verification="Estimated dimensions, hinge motion and bore.",
           support_surface="floor",operation_model=export_operation_model(),
           door_mechanism=dict(kind='hinge',joint_axis=[0,0,-1],joint_range=[0,TRAVEL],entry_side='front',
                               origin_local_m=DOOR_ZERO,handle_closed_local_m=[.208,-.7885,.155],
                               handle_type="frame edge estimate",submeshes=moving))
(MUJOCO_DIR/'articulation.json').write_text(json.dumps(doc,indent=2)+'\n',encoding='utf-8')
bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR/'fei_talos_f200x_tem.glb'), export_format='GLB',
                          export_extras=True, export_apply=True)
box("studio_floor",(180,180,.04),(0,0,-1.18),make_material('floor',(.82,.83,.85)),parent=None)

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
aim_camera((2.37,-4.95,.245),(0,0,0))
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/'fei_talos_f200x_tem.blend'),compress=True)
for label, travel, position, target in [
    ('closed',0,(2.37,-4.95,.245),(0,0,0)),
    ('open',TRAVEL,(1.31,-5.85,.166),(0,0,0)),
    ('stage',TRAVEL,(.12,-2.64,.21),(0,-.679,.156)),
    ('port',TRAVEL,(X+.027,-.96,Z+.030),(X,Y,Z)),
]:
    if "--skip-render" in sys.argv:
        break
    door.rotation_euler.z = -travel
    aim_camera(position,target)
    scene.render.filepath = str(EVIDENCE_DIR/f"fei_talos_f200x_tem_{label}.png")
    bpy.ops.render.render(write_still=True)
