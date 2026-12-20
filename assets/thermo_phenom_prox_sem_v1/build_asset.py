"""Build the Phenom ProX G6 enclosure, sliding shutter and removable carrier."""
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
MUJOCO_DIR = ASSET_ROOT / "lab_meshes_extracted" / "electron_microscope"
for directory in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    directory.mkdir(parents=True, exist_ok=True)
DIMS = (.286, .566, .495)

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


ROOT_OBJ = make_empty("PHENOM_PROX_G6")
ROOT_OBJ["commercial_model"] = "Thermo Scientific Phenom ProX G6"
ROOT_OBJ["device_type"] = "electron_microscope"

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
BODY = make_material("powder_graphite", (.213,.222,.244), metallic=.28, roughness=.44)
FRONT = make_material("front_graphite", (.24,.25,.27), metallic=.19, roughness=.35)
DARK = make_material("charcoal", (.078,.084,.10),roughness=.43)
SILVER = make_material("badge", (.71,.73,.76),metallic=.51,roughness=.34)
STEEL = make_material("polished_steel", (.83,.83,.84),metallic=.84,roughness=.21)
RED = make_material("thermo_red", (.84,.065,.12))
WHITE = make_material("legend", (.96,.96,.96))
GREEN = make_material("unlock_light",(.58,.80,.58),emission_srgb=(.57,.91,.56),emission_strength=1.1)
BLACK = make_material("port_shadow", (.03,.032,.036))
SIDE = (0,math.pi/2,0)
FACE = (math.pi/2,0,0)
TRAVEL = .186
DOOR_ZERO = (0,0,0)
SEATED = (0,-.166,-.145)
PULL = (0,-.0475,.003)
door = make_empty("vertical_shutter", DOOR_ZERO, parent=ROOT_OBJ)
door['estimated_travel_m'] = TRAVEL


def box(name, size, center, mat, bevel=.0014, parent=STATIC_ROOT):
    return add_box(name, size, center, mat, parent, bevel=bevel, segments=4)


def shell(name, points, low, high, material):
    # Extrude a custom planform so the front corners curve in plan, not in elevation.
    n = len(points)
    verts = [(x,y,z) for z in (low,high) for x,y in points]
    faces = [list(reversed(range(n))),list(range(n,2*n))]
    for i in range(n):
        j = (i+1)%n
        faces.append((i,j,j+n,i+n))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.recalc_face_normals(bm,faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    obj = _bind(name,mesh,(0,0,0),material,STATIC_ROOT)
    bevel = obj.modifiers.new("fine_edge","BEVEL")
    bevel.width,bevel.segments,bevel.angle_limit = .0014,3,.26
    for poly in mesh.polygons:
        poly.use_smooth = True
    obj.modifiers.new("weighted","WEIGHTED_NORMAL")


# Main imaging module with a narrowed front projection and chamfered shoulders.
for sign in (-1,1):
    for y in (-.054,.227):
        add_cyl("isolator",.015,.016,(sign*.114,y,-.2395),DARK,STATIC_ROOT)
    for low, high, width, nose, inner in [
        (-.235,-.046,.126,-.249,.041),(-.0455,.2475,.131,-.257,.042)
    ]:
        outline = [(inner,nose)]
        for step in range(17):
            theta = (step/16-1)*math.pi/2
            outline.append((width-.036+.036*math.cos(theta),nose+.036+.036*math.sin(theta)))
        outline.extend([(width,-.099),(inner,-.099)])
        shell("front_cheek",[(sign*x,y) for x,y in outline],low,high,FRONT)
    for i in range(12):
        for j in range(5):
            add_cyl("rear_vent",.0017,.0010,(sign*.1425,.147+j*.009,-.185+i*.009),
                    DARK,STATIC_ROOT,rot=SIDE,segs=10,bevel=.00012)

shell("main_chassis",[(-.119,-.120),(.119,-.120),(.1425,-.074),(.1425,.207),
                      (-.1425,.207),(-.1425,-.074)],-.232,.238,BODY)
box("rear_shell",(.280,.074,.462),(0,.246,.001),BODY,.006)
box("rear_reveal",(.279,.004,.454),(0,.208,.001),DARK,.001)
box("top_return",(.083,.154,.022),(0,-.177,.2365),FRONT,.001)
box("upper_backing",(.083,.088,.279),(0,-.153,.093),FRONT,.001)
box("upper_shutter_pocket",(.084,.016,.273),(0,-.207,.098),DARK,.001)
box("face_plaque",(.084,.004,.282),(0,-.256,.102),SILVER,.001)
for name, text, size, z, mat in [
    ("brand","thermo",.021,.225,RED),
    ("brand_sub","scientific",.017,.209,WHITE),
    ("model","Phenom ProX",.0085,-.004,BODY)
]:
    add_label(name,text,(0,-.2582,z),size,mat,STATIC_ROOT,rot=FACE)
for x in (-.009,.009):
    lamp = GREEN if x>0 else WHITE
    box("lock_indicator",(.005,.00035,.0048),(x,-.2583,-.027),lamp,.00015)
    for off in (-.0017,.0017):
        if x>0 and off>0: continue
        box("shackle",(.00065,.0003,.0028),(x+off,-.2583,-.0234),lamp,.00008)
    box("shackle_top",(.004,.0003,.00065),(x,-.2583,-.022),lamp,.00008)

# Narrow opaque door slides up in a pocket behind the fixed nameplate. The
# projecting lower lip remains below the upper fascia throughout the stroke.
box("shutter",(.080,.007,.194),(0,-.242,-.139),FRONT,.001,door)
box("lower_grip_support",(.077,.015,.009),(0,-.250,-.232),DARK,.001,door)
box("lower_lip",(.078,.030,.005),(0,-.268,-.2335),STEEL,.0013,door)
box("usb_surround",(.015,.009,.056),(.134,-.103,-.174),DARK,.002)
for z in (-.187,-.161):
    box("usb_rim",(.008,.002,.016),(.134,-.108,z),STEEL,.0006)
    box("usb_recess",(.005,.001,.013),(.134,-.109,z),BLACK,.0004)
# Holder enters along +Y. The stops and shelf are estimates from the loading photo.
box("bay_back",(.082,.012,.184),(0,-.126,-.138),DARK)
box("bay_ceiling",(.082,.112,.010),(0,-.177,-.052),SILVER)
box("bay_sill",(.082,.110,.014),(0,-.176,-.226),SILVER)
for sign in (-1,1):
    box("entry_jamb",(.008,.108,.165),(sign*.037,-.178,-.138),SILVER,.002)
    box("guide",(.010,.096,.006),(sign*.028,-.182,-.148),STEEL,.0009)
    box("lower_cup_relief",(.004,.085,.064),(sign*.031,-.173,-.183),DARK)
box("slot_shadow",(.061,.002,.086),(0,-.131,-.142),BLACK)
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
            f"# Thermo Scientific Phenom ProX G6 enclosure metric Z-up mesh ({mat_name})",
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
            "obj": f"electron_microscope/{filename}",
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
    raise ValueError(f"Phenom ProX G6 envelope mismatch {size}")
boxes = []


def barrier(name, center, dims):
    boxes.append(dict(name=name,pos=center,half_size=[v/2 for v in dims]))


barrier('main_case',(0,.0815,.003),(.285,.403,.470))
# Leave the vertical pocket behind the nameplate open for the sliding shutter.
barrier('upper_backing',(0,-.1675,.101),(.262,.095,.292))
barrier('nameplate',(0,-.256,.102),(.084,.004,.282))
barrier('top_return',(0,-.177,.2365),(.083,.154,.022))
barrier('slot_ceiling',(0,-.177,-.052),(.082,.112,.010))
barrier('slot_floor',(0,-.176,-.226),(.082,.110,.014))
barrier('holder_stop',(0,-.126,-.138),(.082,.012,.184))
for sign in (-1,1):
    barrier(f'upper_cheek_{sign}',(sign*.0865,-.236,.101),(.089,.042,.292))
    barrier(f'lower_cheek_{sign}',(sign*.0835,-.2405,-.1405),(.085,.017,.189))
    barrier(f'jamb_{sign}',(sign*.0795,-.176,-.138),(.093,.112,.165))
    barrier(f'rail_{sign}',(sign*.028,-.182,-.148),(.010,.096,.006))
    barrier(f'cup_guide_{sign}',(sign*.031,-.173,-.183),(.004,.085,.064))
doc = dict(schema='sciencegym.articulated_instrument.v1',device_type='electron_microscope',
           commercial_model='Thermo Scientific Phenom ProX G6 Desktop SEM',
           manual_source='assets/thermo_phenom_prox_sem_v1/equipment_research.json',
           real_dimensions_m=DIMS,target_size_m=DIMS,normalized_size_m=DIMS,normalization_scale=1.0,
           closed_mesh_extents_m=size,front_axis=[0,-1,0],up_axis=[0,0,1],bottom_z_local_m=-.2475,
           static_submeshes=static,collision_boxes_local=boxes,buttons_local_m={},
           control_surface='external_workstation',sample_port_local_m=SEATED,
           sample_entry_axis=[0,1,0],sample_interface='removable carrier between support rails, not bare specimen',
           verification='passive loading approximation, estimated mechanics',
           door_mechanism=dict(kind='slide',joint_axis=[0,0,1],joint_range=[0,TRAVEL],entry_side='front',
                               origin_local_m=DOOR_ZERO,handle_closed_local_m=[0,-.268,-.236],
                               submeshes=moving))


def export_operation_model(holder_meshes):
    """The unlocked shutter is the only module-side joint. No sample exchange drive."""
    root=ET.Element("mujoco",model="Phenom_ProX_G6")
    add=ET.SubElement
    def vec(v):
        return " ".join(f"{x:.12g}" for x in v)

    add(root,"compiler",angle="radian")
    add(root,"option",timestep=".0002",integrator="implicitfast")
    asset=add(root,"asset")
    world=add(root,"worldbody")
    case=add(world,"body",name="module")
    shutter=add(world,"body",name="shutter")
    add(shutter,"joint",type="slide",axis="0 0 1",range=vec((0,TRAVEL)),
        name="shutter_slide",damping="3",frictionloss=".65")
    add(shutter,"inertial",mass=".24",pos="0 -.244 -.15",diaginertia=".0009 .001 .00014")
    # Holder rests on the host bench before insertion. No invisible tray or weld.
    holder=add(world,"body",name="carrier",pos=vec((0,-.405,doc["bottom_z_local_m"]+.044)))
    add(holder,"freejoint",name="carrier_free")
    add(holder,"inertial",mass=".16",pos="0 -.005 -.002",diaginertia=".00014 .00010 .00011")
    for body,items in ((case,static),(shutter,moving),(holder,holder_meshes)):
        for item in items:
            file=Path(item["obj"])
            add(asset,"mesh",name=file.stem,file=file.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=file.stem,rgba=vec(item["rgba"]),
                mass="0",contype="0",conaffinity="0")
    response=dict(mass="0",rgba="0 0 0 0",friction=".5 .003 .0001",solref=".002 1")
    for item in boxes:
        add(case,"geom",name=item["name"],type="box",pos=vec(item["pos"]),
            size=vec(item["half_size"]),**response)
    for body,name,pos,dims in [
        (shutter,"panel",(0,-.242,-.139),(.080,.007,.194)),
        (shutter,"support",(0,-.250,-.232),(.077,.015,.009)),
        (shutter,"lip",(0,-.268,-.2335),(.078,.030,.005)),
        (holder,"sled",(0,-.001,.003),(.060,.070,.006)),
        (holder,"pull",PULL,(.043,.045,.006)),
        (holder,"grip",(0,-.054,.006),(.037,.031,.002))]:
        add(body,"geom",name=name,type="box",pos=vec(pos),size=vec(v/2 for v in dims),**response)
    for name,z,radius,height in [
        ("cup_lower",-.022,.019,.044),("flange",-.0045,.022,.009),
        ("seat",.007,.029,.004),("cup",.017,.025,.018),("cap",.029,.021,.006)]:
        add(holder,"geom",name=name,type="cylinder",pos=vec((0,0,z)),size=vec((radius,height/2)),**response)
    for body,name,pos in [(case,"dock",SEATED),(shutter,"finger_lip",(0,-.268,-.236)),
                           (holder,"carrier_grip",(0,-.054,.007)),(holder,"sled_base",(0,0,0))]:
        add(body,"site",name=name,pos=vec(pos),size=".002",rgba="0 0 0 0")
    add(add(root,"sensor"),"jointpos",name="shutter_height",joint="shutter_slide")
    path=MUJOCO_DIR/"electron_microscope.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8")
    return dict(mjcf=path.name,lid_joint="shutter_slide",lid_site="finger_lip",
                carrier_joint="carrier_free",carrier_site="carrier_grip",support_site="dock",
                carrier_datum="sled_base",initial_state="closed_unlocked_carrier_on_host_bench",
                scope="Manual carrier insertion only. Geometry and dynamic parameters estimated.")


bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR/'thermo_phenom_prox_sem.glb'), export_format='GLB',
                          export_extras=True, export_apply=True)
box("studio_floor",(22,22,.04),(0,0,-.2675),make_material('floor',(.82,.83,.85)),parent=None)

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


scene.render.resolution_x = 1000
scene.render.resolution_y = 1000
aim_camera((.74,-1.20,.135),(0,0,0))
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/'thermo_phenom_prox_sem.blend'),compress=True)
for label, travel, position, target in [
    ('closed',0,(.74,-1.20,.135),(0,0,0)),
    ('open',TRAVEL,(.48,-1.27,.157),(0,0,0)),
    ('slot',TRAVEL,(.068,-.825,-.086),(0,-.210,-.124)),
]:
    door.location.z = travel
    aim_camera(position,target)
    scene.render.filepath = str(EVIDENCE_DIR/f"thermo_phenom_prox_sem_{label}.png")
    bpy.ops.render.render(write_still=True)
# Separate carrier. Its dimensions do not contribute to the closed envelope.
carrier = make_empty("holder_visual_estimate")
ALLOY = make_material("holder_alloy",(.78,.72,.63),metallic=.66,roughness=.31)
add_cyl("cup_lower",.019,.044,(0,0,-.022),ALLOY,carrier,segs=48)
add_cyl("cup_flange",.022,.009,(0,0,-.0045),DARK,carrier,segs=48)
box("sled",(.060,.070,.006),(0,-.001,.003),DARK,.002,carrier)
box("pull",(.043,.045,.006),PULL,FRONT,.002,carrier)
box("grip",(.037,.031,.002),(0,-.054,.006),DARK,.001,carrier)
add_cyl("seat",.029,.004,(0,0,.007),BLACK,carrier,segs=64)
add_cyl("knurled_cup",.025,.018,(0,0,.017),ALLOY,carrier,segs=48,radius2=.022)
for i in range(24):
    t = math.tau * i / 24
    add_cyl("rib",.0012,.016,(.0234*math.cos(t),.0234*math.sin(t),.017),
            ALLOY,carrier,rot=(0,-.165,t),segs=12)
add_cyl("cap",.021,.006,(0,0,.029),STEEL,carrier,segs=48)
add_cyl("stub_recess",.015,.0005,(0,0,.032),DARK,carrier,segs=48)
add_cyl("pin_bore",.002,.0005,(0,0,.0324),BLACK,carrier)
bpy.context.view_layer.update()
carrier_meshes,_,_=export_subtree_to_mujoco_objs(carrier,"carrier",1.)
doc["operation_model"]=export_operation_model(carrier_meshes)
(MUJOCO_DIR/'articulation.json').write_text(json.dumps(doc,indent=2)+'\n',encoding='utf-8')
bpy.ops.object.select_all(action='DESELECT')
for obj in [carrier, *carrier.children]:
    obj.select_set(True)
bpy.ops.export_scene.gltf(filepath=str(GEOM_DIR/'carrier_visual_estimate.glb'), export_format='GLB',
                          use_selection=True, export_apply=True)
carrier.location = (0,-.243,-.145)
aim_camera((.136,-.605,-.007),(0,-.244,-.138))
scene.render.filepath = str(EVIDENCE_DIR/'thermo_phenom_prox_sem_carrier.png')
bpy.ops.render.render(write_still=True)
print(f"Phenom G6 bounds {size}")
