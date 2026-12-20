"""Micromeritics ASAP 2020 Plus, physical adsorption variant.
Brochure p.4, open service geometry without the optional cold trap.
"""
from __future__ import annotations
import json
import math
import os
import sys
from pathlib import Path

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name


def connector_model():
    """Cold joint, with nut engaged on the thread but no seal compression."""
    import xml.etree.ElementTree as ET
    import numpy as np

    def vec(values):
        return " ".join(f"{x:.12g}" for x in values)

    add = ET.SubElement
    segments = 12
    tube_radius = .00635
    model = ET.Element("mujoco", model="asap_seal")
    add(model, "compiler", angle="radian")
    add(model, "option", timestep="1.4e-06", integrator="discrete", cone="elliptic",
        impratio="100", solver="Newton", iterations="18", tolerance="1e-9")
    world = add(model, "worldbody")
    contact = dict(solref=".000025 1", solimp=".95 .99 .000035",
                   friction=".45 .00004 .00001", density="0")

    def ring(body, name, inner, outer, z0, z1, n=segments, mu=.4):
        # No convex collision geometry may bridge the central bore.
        radius = (inner + outer) / 2
        size = vec([(outer - inner) / 2, outer * math.tan(math.pi / n), (z1 - z0) / 2])
        opts = dict(contact, friction=f"{mu} .00004 .00001")
        for i in range(n):
            angle = math.tau * i / n
            pos = vec([radius * math.cos(angle), radius * math.sin(angle), (z0 + z1) / 2])
            add(body, "geom", type="box", name=f"{name}_{i}", size=size,
                pos=pos, euler=vec([0, 0, angle]), **opts)

    # O-ring center z=0. Rev C p.12-20 positions it 1/4 inch below the tube end.
    tube = add(world, "body", name="tube")
    add(tube, "freejoint", name="tube_free")
    add(tube, "inertial", mass=".031", pos="0 0 -.138", diaginertia=".00018 .00018 .00000188")
    add(tube, "geom", name="glass", type="cylinder", size=".00635 .113", pos="0 0 -.10665",
        rgba=".65 .8 .85 .4", **dict(contact, friction=".68 .00004 .00001"))
    add(tube, "geom", name="bulb", type="sphere", size=".014", pos="0 0 -.23165",
        rgba=".65 .8 .85 .4", **contact)
    ring(world, "seat", .00652, .0090, .000855, .0067)
    ring(world, "gland", .00858, .009, -.0025, .000855)

    # Turning the nut moves its shoulder. Load passes by contact to the
    # independently rotating and translating ferrule, then to the ring.
    nut = add(world, "body", name="nut")
    add(nut, "joint", name="nut_spin", type="hinge", axis="0 0 1", frictionloss=".003",
        solreffriction=".00004 1", solimpfriction=".999 .9999 .0001")
    add(nut, "joint", name="nut_lift", type="slide", axis="0 0 1")
    add(nut, "inertial", mass=".021", pos="0 0 -.004", diaginertia=".000002 .000002 .000003")
    ring(nut, "nutbase", .00675, .013, -.01087, -.00887, n=8, mu=.04)
    ring(nut, "knurl", .011, .013, -.00887, .005, n=8)
    ferrule = add(world, "body", name="ferrule")
    add(ferrule, "joint", name="ferrule_lift", type="slide", axis="0 0 1")
    add(ferrule, "joint", name="ferrule_turn", type="hinge", axis="0 0 1")
    add(ferrule, "inertial", mass=".0016", pos="0 0 -.005", diaginertia="6e-8 6e-8 9e-8")
    ring(ferrule, "nose", .00649, .0081, -.00685, -.000855, mu=.23)
    ring(ferrule, "heel", .00649, .009, -.008855, -.00685, n=8, mu=.04)

    # Approximate the mounted cross-section with six vertices. Its relaxed
    # polygon has a 6 um gap to the glass after the 40 um contact margin.
    # This deliberately omits the unmeasured prestress of the stretched ring.
    points = []
    for i in range(segments):
        angle = math.tau * (i + .5) / segments
        for j in range(6):
            phase = math.tau * j / 6
            radius = (tube_radius + .000046) / math.cos(math.pi / segments) + .00091 * (1 + math.cos(phase))
            points.append([radius * math.cos(angle), radius * math.sin(angle), .00091 * math.sin(phase)])

    # Four triangular prisms per sector, each split into three positively
    # oriented tetrahedra. Share nodes across every sector including the seam.
    elements = []
    for i in range(segments):
        for face in [(0, 1, 5), (1, 2, 5), (2, 4, 5), (2, 3, 4)]:
            a, b, c = [6 * i + j for j in face]
            u, v, h = [6 * ((i + 1) % segments) + j for j in face]
            for tet in [[a, b, c, h], [a, b, v, h], [a, u, v, h]]:
                q = np.array([points[j] for j in tet])
                if np.linalg.det(q[1:] - q[0]) < 0:
                    tet[0], tet[1] = tet[1], tet[0]
                elements.extend(tet)
    flex = add(add(world, "body", name="seal_frame"), "flexcomp", type="direct", dim="3",
               mass=".000108", name="seal", radius=".00004", point=vec(np.ravel(points)),
               element=vec(elements), rgba=".13 .14 .18 1")
    add(flex, "elasticity", young="2200000", poisson=".43", damping=".0000018")
    add(flex, "contact", selfcollide="none", friction=".68 .00004 .00001",
        solref=".00002 1", solimp=".97 .999 .00003")
    add(add(model, "equality"), "joint", name="thread", joint1="nut_lift", joint2="nut_spin",
        polycoef=vec([0, .0015 / math.tau, 0, 0, 0]), solref=".00003 1", solimp=".999 .9999 .00001")
    ET.indent(model)
    return ET.ElementTree(model)


def run_connector_test(path, hold_ms, withdraw=False):
    """Apply torque and hand support only to the connector test, never to scene XML."""
    import time
    import mujoco as mj
    import numpy as np

    model = mj.MjModel.from_xml_path(str(path))
    data = mj.MjData(model)
    mj.mj_forward(model, data)
    start = time.monotonic()
    tube = model.body("tube").id
    spin = model.joint("nut_spin")
    weight = model.body_mass[tube] * 9.81
    release = .018
    pitch = .0015
    dt = model.opt.timestep
    reverse_at = release + hold_ms / 1000
    pull_at = reverse_at + .022
    steps = math.ceil((pull_at + .095 if withdraw else reverse_at) / dt) + 1
    out = dict(mujoco=mj.__version__, dt=dt, hold_target_ms=hold_ms, tube_weight_N=weight,
               control="nut torque clipped to +/-45 mNm until 16 ms, tube weight supported until 18 ms",
               contact_columns=["normal_N", "vertical_on_second_N", "peak_penetration_m"],
               state_time="post-step poses and velocities, solver forces one native step earlier",
               rows=[])
    force = np.zeros(6)
    first_free = None
    if withdraw:
        out.update(reverse_at=reverse_at, pull_at=pull_at, pull_limit_N=.9,
                   motion="Support the tube against gravity. Turn nut back, then draw tube down 21 mm.")
    for step in range(steps):
        t = data.time
        tau = .26 * (.72 - data.qpos[spin.qposadr[0]]) - .0015 * data.qvel[spin.dofadr[0]]
        data.qfrc_applied[spin.dofadr[0]] = np.clip(tau, -.045, .045) if t < .016 else 0.
        data.xfrc_applied[tube, 2] = weight if t < release else 0.
        reversing = withdraw and t >= reverse_at
        if reversing:
            # Hand guidance is a torque on the nut and a limited axial force on
            # the glass. No applied forces act on the elastomer or ferrule.
            tau = .26 * (-.45 - data.qpos[spin.qposadr[0]]) - .0015 * data.qvel[spin.dofadr[0]]
            data.qfrc_applied[spin.dofadr[0]] = np.clip(tau, -.045, .045) if t < pull_at else 0.
            vz_target = 0. if t < pull_at else np.clip(250 * (-.021 - data.qpos[2]), -.35, .35)
            data.xfrc_applied[tube, 2] = np.clip(weight + 14. * (vz_target - data.qvel[2]), -.9, .9)
        if t >= release and first_free is None:
            first_free = dict(time=t, z=data.qpos[2], vz=data.qvel[2], min_z=data.qpos[2], max_z=data.qpos[2])
            out["release"] = first_free
        mj.mj_step(model, data)
        if first_free and not reversing:
            first_free["min_z"] = min(first_free["min_z"], data.qpos[2])
            first_free["max_z"] = max(first_free["max_z"], data.qpos[2])
        if step % 2500 and step != steps - 1 and not any(data.warning.number):
            continue
        loads = {}
        for i, contact in enumerate(data.contact):
            key = "/".join("seal" if j < 0 else model.geom(j).name.split("_")[0] for j in contact.geom)
            mj.mj_contactForce(model, data, i, force)
            values = loads.setdefault(key, [0., 0., 0.])
            values[0] += force[0]
            values[1] += (force[:3] @ contact.frame.reshape(3, 3))[2]
            values[2] = max(values[2], -contact.dist)
        theta = data.qpos[7]
        row = dict(t=data.time, theta=theta, nut_z=data.qpos[8], ferrule_z=data.qpos[9],
                   thread_error_m=data.qpos[8]-theta*pitch/math.tau,
                   tube_z=data.qpos[2], tube_vz=data.qvel[2], tube_xy=np.linalg.norm(data.qpos[:2]),
                   ncon=data.ncon, force=loads)
        out["rows"].append(row)
        out.update(elapsed_s=time.monotonic()-start, steps=step+1, warnings=data.warning.number.tolist())
        if reversing:
            out["withdrawal"] = dict(tube_top=data.qpos[2] + .00635,
                                      nut_bottom=data.qpos[8] - .01087,
                                      clearance_m=data.qpos[8] - .01087 - data.qpos[2] - .00635)
        elif first_free:
            duration = data.time-first_free["time"]
            # Impulse balance is exact for the free tube and includes all native steps.
            out.update(free_s=duration, drift_m=data.qpos[2]-first_free["z"],
                       mean_contact_z_N=weight+model.body_mass[tube]*(data.qvel[2]-first_free["vz"])/duration)
        path.with_name("connector_withdraw.json" if withdraw else "connector_test.json").write_text(json.dumps(out, indent=2, default=float)+"\n")
        if any(data.warning.number) or abs(data.qpos[2]) > (.025 if reversing else .001) or out["elapsed_s"] > 1800:
            break


if __name__ == "__main__" and "--connector-hold-ms" in sys.argv:
    output = ASSET_ROOT / "connector.xml"
    ASSET_ROOT.mkdir(parents=True, exist_ok=True)
    connector_model().write(output, encoding="utf-8")
    run_connector_test(output, float(sys.argv[sys.argv.index("--connector-hold-ms")+1]), "--withdraw" in sys.argv)
    raise SystemExit


import bmesh
import bpy
from mathutils import Vector

GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "bet_surface_analyzer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.495
HINGES={}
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
ROOT_OBJ = bpy.data.objects.new("ASAP_2020_PLUS", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Micromeritics ASAP 2020 Plus Physisorption"
ROOT_OBJ["device_type"] = "bet_surface_analyzer"


groups={}
for name in ["housing","elevator","dewar","cover","sample","sample_nut","sample_ferrule","degas1","degas2","saturation"]:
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






g,t,d="housing","elevator","dewar"
X,Y=.124,-.165
A=(0,math.pi/2,0)
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("borosilicate",(.76,.86,.94),roughness=.19,alpha=.28)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.28)
panel=make_material("panel",(.187,.192,.23),roughness=.41)
green=make_material("indicator",(.061,.656,.399),emission_srgb=(.046,.44,.252),emission_strength=.67)

paint=make_material("warm_enamel",(.87,.865,.84),roughness=.39)
grey=make_material("plate",(.56,.596,.593),metallic=.36,roughness=.41)
recess=make_material("recess",(.27,.29,.304),roughness=.45)
# Physical adsorption configuration. Power light is not a command button.
for x in (-.374,.374):
    for y in (-.236,.236):
        cyl("isolation_foot",.017,.023,(x,y,-.4835),black,group=g)
shell(g,"base",(-.424,-.305,-.472),(.424,.305,-.354),paint,.009)
shell(g,"spine",(-.415,-.023,-.357),(.415,.305,.301),silver,.006)
shell(g,"header",(-.417,-.304,.291),(.417,.305,.495),paint,.012)
for z in [-.401,.355]:
    box("molding",(.819,.003,.012),(0,-.3035,z),grey,.001,group=g)
for side in (-1,1):
    x=.417*side
    shell(g,"top_cheek",(x-.008,-.305,.286),(x+.008,.305,.495),paint,.004)
    shell(g,"lower_cheek",(x-.008,-.305,-.473),(x+.008,.305,-.351),paint,.004)
    shell(g,"side_skin",(x-.006,-.019,-.36),(x+.006,.305,.295),paint,.004)
for x,w,txt in [(-.311,.165,"mi   micromeritics"),(.344,.115,"ASAP 2020 Plus")]:
    box("badge",(w,.0016,.035),(x,-.304,.401),stone,.0005,group=g)
    label("mark",txt,(x,-.30486,.402),.015,recess,F,.00008,group=g)
cyl("power_rim",.006,.002,(-.38,-.304,.326),black,24,.0004,F,group=g)
cyl("power_led",.0037,.001,(-.38,-.3045,.326),green,24,.0002,F,group=g)
shell(g,"deck",(-.408,-.292,-.355),(.408,-.022,-.347),panel)
# Removable pump access panels and the four shield hanging points.
for x0,x1,z0,z1 in [(-.407,-.027,-.347,.052),(-.407,-.156,.053,.191),
                   (-.154,-.027,.053,.191),(-.025,.188,-.347,.191),
                   (.19,.407,-.347,.191),(-.407,.407,.193,.29)]:
    box("pump_panel",(x1-x0,.006,z1-z0),((x0+x1)/2,-.026,(z0+z1)/2),grey,.001,group=g)
    for x in [x0+.014,x1-.014]:
        for z in [z0+.013,z1-.013]:
            cyl("fastener",.004,.002,(x,-.03,z),steel,12,.0003,F,group=g)
for x in (-.377,-.183,.03,.229):
    shell(g,"shield_hanger",(x-.021,-.051,.228),(x+.021,-.028,.233),steel,.001)
    shell(g,"hook",(x-.021,-.051,.231),(x+.021,-.047,.24),steel,.0008)
for x in (-.113,-.067):
    box("cold_trap_blanking",(.044,.003,.119),(x,-.0305,.114),dark,.001,group=g)
# Right side service panel. No chemisorption furnace hardware.
for i in range(8):
    y=-.120+i*.041
    cyl("inlet",.008,.005,(.4225,y,.325),steel,12,.0006,A,group=g)
    cyl("cap",.004,.001,(.4245,y,.325),grey,18,.0002,A,group=g)
shell(g,"electrical_plate",(.422,.078,-.323),(.424,.262,-.218),stone,.001,False)
shell(g,"power_switch",(.422,.182,-.294),(.425,.207,-.268),black,.0008)
shell(g,"connector",(.422,.125,-.296),(.425,.163,-.264),dark,.001,False)
# Open connector nuts. Stem OD is published, bore and insertion depth estimated.
ports={"degas1":(-.321,Y,.226),"degas2":(-.237,Y,.226),
       "sample":(.14,Y,.226),"saturation":(.108,Y,.226)}
annuli=[]
for k,(x,y,z) in ports.items():
    if k == "sample":
        # The analysis connector is separate from the sealed auxiliary ports.
        make_ring("socket", .0051, .011, .0327, (x,y,.27465), steel, 36, group=g)
        make_ring("threaded_shank", .00858, .009, .0092, (x,y,.25375), steel, 36, group=g)
        make_ring("nut", .011, .013, .01387, (x,y,.249715), steel, 36, group="sample_nut")
        make_ring("shoulder", .00675, .013, .002, (x,y,.24178), steel, 36, group="sample_nut")
        for i in range(24):
            a=math.tau*i/24
            cyl("knurl", .00045, .012, (x+.013*math.cos(a),y+.013*math.sin(a),.249715),
                grey, 8,.00008,group="sample_nut")
        make_ring("ferrule",.00649,.0081,.005995,(x,y,.2477975),white,36,group="sample_ferrule")
        make_ring("ferrule_heel",.00649,.009,.002005,(x,y,.2437975),white,36,group="sample_ferrule")
        continue
    make_ring("socket",.007,.011,.05,(x,y,.266),steel,36,group=g)
    make_ring("nut",.007,.014,.017,(x,y,.2345),steel,36,group=g)
    annuli.append([x,y,.2585,.007,.014,.065])
    for i in range(24):
        angle=math.tau*i/24
        cyl("knurl",.00054,.013,(x+.014*math.cos(angle),y+.014*math.sin(angle),.2345),
            grey,8,.00008,group=g)
    if k=="saturation":
        cyl("p0_stem",.004,.245,(x,y,.1355),poly,36,group=k)
        cyl("p0_foot",.005,.003,(x,y,.014),steel,group=k)
        continue
    make_ring("standard_stem",.0051,.00635,.226,(x,y,.145),poly,44,bevel=.0002,group=k)
    # Round bulb silhouette only. Nominal 9 cc is not inferred from the mesh.
    bpy.ops.mesh.primitive_uv_sphere_add(segments=36,ring_count=20,radius=.014,
                                       location=(x,y,.020))
    bulb=bpy.context.object
    for face in bulb.data.polygons:
        face.use_smooth=True
    _register_part(bulb,"bulb",poly,k)

make_ring("analysis_stem",.0051,.00635,.226,(.14,Y,.145),poly,44,bevel=.0002,group="sample")
bpy.ops.mesh.primitive_uv_sphere_add(segments=36, ring_count=20, radius=.014, location=(.14,Y,.020))
sample_bulb=bpy.context.object
for face in sample_bulb.data.polygons:
    face.use_smooth=True
_register_part(sample_bulb,"analysis_bulb",poly,"sample")

# Moving elevator and separate hollow Dewar. Opening shown concentric to two ports.
shell(t,"platform",(X-.1,Y-.1,-.347),(X+.1,Y+.1,-.333),silver,.006)
shell(t,"lift_link",(X-.035,-.068,-.347),(X+.035,-.031,-.333),steel)
make_ring("vacuum_vessel",.074,.091,.278,(X,Y,-.185),white,96,bevel=.002,group=d)
cyl("bottom",.091,.009,(X,Y,-.3285),white,96,.001,group=d)
make_ring("dewar_lid",.041,.091,.010,(X,Y,-.041),dark,96,group="cover")
make_ring("liner",.074,.075,.266,(X,Y,-.191),steel,96,group=d)
for z in (-.309,-.063):
    make_ring("band",.090,.0915,.004,(X,Y,z),stone,96,group=d)
for j in range(16):
    a=math.tau*j/16
    for z in (-.057,-.315):
        cyl("rivet",.0025,.001,(X+.091*math.sin(a),Y-.091*math.cos(a),z),steel,16,
            .0001,(math.pi/2,0,a),group=d)
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "micromeritics_asap2020_bet.glb"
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
        lines = [f"# Micromeritics ASAP 2020 Plus Physisorption {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"bet_surface_analyzer/{fn}",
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
    """Build the unloaded analysis bay around the tested cold joint."""
    import xml.etree.ElementTree as ET

    tree = connector_model()
    root = tree.getroot()
    root.set("model", "bet_surface_analyzer")
    world = root.find("worldbody")
    add = ET.SubElement
    assets = ET.Element("asset")
    root.insert(2, assets)

    def vec(values):
        return " ".join(f"{x:.12g}" for x in values)

    def visual(body, group, origin=(0, 0, 0)):
        for item in submeshes[group]:
            path = Path(item["obj"])
            add(assets, "mesh", name=path.stem, file=path.name, inertia="shell")
            add(body, "geom", type="mesh", mesh=path.stem, pos=vec(-x for x in origin),
                rgba=vec(item["rgba"]), density="0", contype="0", conaffinity="0", group="2")

    invisible = dict(group="3", rgba="0 0 0 0")
    def annulus(body, name, x, y, z, inner, outer, height, count=24):
        for i in range(count):
            angle = math.tau * i / count
            radius = (inner + outer) / 2
            pos = (x + radius * math.cos(angle), y + radius * math.sin(angle), z)
            add(body, "geom", type="box", name=f"{name}_{i}", pos=vec(pos), euler=vec([0,0,angle]),
                size=vec([(outer-inner)/2, outer*math.tan(math.pi/count), height/2]), **invisible)

    def site(body, name, point):
        add(body, "site", name=name, pos=vec(point), size=".001", rgba="0 0 0 0")

    # Keep all moving bodies at world level. The dynamically generated flex
    # nodes follow their static parent through the scene loader's placement.
    center = (.14, Y, .25165)
    x, y, z = center
    socket = add(world, "body", name="sample_fitting", pos=vec(center))
    for geom in world.findall("geom"):
        world.remove(geom)
        socket.append(geom)
    for name in ("nut", "ferrule", "seal_frame"):
        world.find(f"body[@name='{name}']").set("pos", vec(center))
    nut = world.find("body[@name='nut']")
    annulus(socket, "tube_stop", 0, 0, .006525, .0051, .0089, .00015, count=12)
    annulus(socket, "neck", 0, 0, .023, .0051, .011, .0327, count=12)
    site(socket, "entry", (0, 0, -.01087))
    site(socket, "stem_stop", (0, 0, .00645))
    site(nut, "nut_grip", (0, -.013, -.002))
    # Hide overlapping contact sectors behind the matching turned parts.
    for body, key in [(nut, "sample_nut"), (world.find("body[@name='ferrule']"), "sample_ferrule")]:
        for geom in body.findall("geom"):
            geom.attrib.update(invisible)
        visual(body, key, center)

    housing = add(world, "body", name="housing")
    for group in (g, t, "degas1", "degas2", "saturation"):
        visual(housing, group)
    for group in (g,t):
        for i, b in enumerate(contacts[group]):
            add(housing, "geom", type="box", name=f"{group}_{i}_{b['name']}", pos=vec(b["pos"]),
                size=vec(b["half_size"]), **invisible)
    for key, (px,py,pz) in ports.items():
        if key == "sample":
            continue
        # Neighbouring occupied ports are clearance obstacles only.
        add(housing, "geom", name=key+"_connector", type="cylinder",
            pos=vec([px,py,.2585]), size=".014 .0325", **invisible)
        if key == "saturation":
            add(housing, "geom", name="P0_parked", type="cylinder",
                pos=vec([px,py,.136]), size=".005 .124", **invisible)
        else:
            add(housing, "geom", name=key+"_stem", type="cylinder",
                pos=vec([px,py,.145]), size=".00635 .113", **invisible)
            add(housing, "geom", name=key+"_bulb", type="sphere",
                pos=vec([px,py,.020]), size=".014", **invisible)

    # The existing horizontal deck supports the bulb and lip. Solve for
    # the angle between their unequal radii, with no welded storage fixture.
    tube = world.find("body[@name='tube']")
    span = .238
    slope = math.asin(.014 / math.hypot(span, .00635)) - math.atan2(.00635, span)
    tube.set("euler", vec([-math.pi/2-slope,0,0]))
    tube.set("pos", vec([.325, -.272+.23165*math.cos(slope), -.347+.014-.23165*math.sin(slope)]))
    for geom in tube.findall("geom"):
        geom.attrib.update(invisible)
    visual(tube, "sample", center)
    site(tube, "tube_lip", (0,0,.00635))
    site(tube, "tube_grip", (0,0,-.12))

    # Empty Dewar, cover loose on the rim, motorized lift parked at bottom.
    vessel = add(world, "body", name="dewar", pos=vec([X,Y,-.333]))
    add(vessel, "freejoint", name="dewar_free")
    add(vessel, "inertial", pos="0 0 .132", mass="1.42", diaginertia=".014 .014 .009")
    visual(vessel, d, (X,Y,-.333))
    add(vessel, "geom", name="dewar_base", type="cylinder", size=".091 .0045",
        pos="0 0 .0045", **invisible)
    annulus(vessel, "wall", 0,0,.148,.074,.091,.278)
    site(vessel, "dewar_rim", (0,0,.287))
    cover = add(world, "body", name="cover", pos=vec([X,Y,-.041]))
    add(cover, "freejoint", name="cover_free")
    add(cover, "inertial", pos="0 0 0", mass=".11", diaginertia=".00028 .00028 .00055")
    visual(cover, "cover", (X,Y,-.041))
    annulus(cover, "cover", 0,0,0,.041,.091,.010)
    site(cover, "cover_edge", (0,-.091,0))
    ET.indent(tree)
    tree.write(HUB_EXPORT_DIR/"bet_surface_analyzer.xml", encoding="utf-8")
    return dict(mjcf="bet_surface_analyzer.xml", nut_joint="nut_spin", nut_grip_site="nut_grip",
                thread_joint="nut_lift", tube_joint="tube_free", aperture_site="entry",
                support_site="stem_stop", tube_site="tube_grip", cover_joint="cover_free",
                dewar_joint="dewar_free", sample_port_local_m=[x,y,z-.01087],
                scope="Cold analysis port with captive threaded nut. Bare tube initially rests on the deck. "
                      "Dewar and cover removable. No heating, pressure control, probe or elevator motion.")


contract={
    "schema":"sciencegym.articulated_instrument.v1","device_type":"bet_surface_analyzer",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.85,.61,.99],
    "dimension_scope":"ASAP 2020 Plus physical adsorption configuration, instrument only. 202-42800-01 Rev C p.1-9.",
    "dimension_status":"official_envelope_only",
    "estimated_features":"Ports, collars, tube length and bulb, panel cutouts, elevator stroke, Dewar profile and cover",
    "geometry_pose":"Display meshes are in the installed position. Operation XML starts with the free tube on the deck and an unloaded, threaded connector.",
    "manual_source":"assets/micromeritics_asap2020_bet_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "annulus_format":"x y z inner_radius outer_radius full_height",
    "annulus_contacts_m":{"housing":annuli,"dewar":[[X,Y,-.185,.074,.091,.278]], "cover":[[X,Y,-.041,.041,.091,.01]]},
    "cylinder_format":"x y z radius full_height",
    "cylinder_contacts_m":{"dewar":[[X,Y,-.3285,.091,.009]],
        "saturation":[[.108,Y,.1355,.005,.245]],
        **{k:[[x,y,.145,.00635,.226],[x,y,.02,.014,.028]] for k,(x,y,z) in ports.items() if k!="saturation"}},
    "tube_ports_m":{**ports, "sample":(.14,Y,.24078)},"standard_stem_od_m":.0127,"elevator_offset_m":[0,0,.232],
    "normalized_size_m":[.85,.61,.99],"bottom_z_local_m":Z_BOTTOM,
    "buttons_local_m":{}, "control_faces":{},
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
    if "--skip-render" in sys.argv:
        return
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("micromeritics_asap2020_bet_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.99,-3,.42),(0,0,0),1.57)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("lowered",(0,-3,.24),(0,0,0),1.50)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"micromeritics_asap2020_bet.blend"),compress=True)
render("ports",(.47,-2,-.82),(-.08,-.166,.209),.718)
for group in (t,d,"cover"):
    groups[group].location.z=.232
render("raised",(.96,-3,.41),(0,0,0),1.56)
