"""Thermo Scientific Lindberg/Blue M Mini-Mite TF55035A-1. Closed shell and static sample access geometry in metres."""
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "tube_furnace"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=0
HINGES={"head":[0,0.1397,0.257]}
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 8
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
ROOT_OBJ = bpy.data.objects.new("LINDBERG_TUBEFURNACE", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Thermo Scientific Lindberg/Blue M Mini-Mite TF55035A-1"
ROOT_OBJ["device_type"] = "tube_furnace"


groups={}
for name in ["housing","head","sample"]:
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







g,h,t="housing","head","sample"
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("borosilicate",(.76,.86,.94),roughness=.19,alpha=.19)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.19)
panel=make_material("panel",(.187,.192,.23),roughness=.41)

grey=make_material("grey",(.4,.433,.454),metallic=.25,roughness=.39)
brushed=make_material("brushed",(.61,.65,.68),metallic=.74,roughness=.27)
red=make_material("red",(.79,.115,.08))


A=(0,math.pi/2,0)
def mm(v):
    return tuple(x*.001 for x in v)
def B(name,o,s,m,k=g,b=1,contact=True):
    a=Vector(mm(o))
    d=Vector(mm(s))/2
    return shell(k,name,a-d,a+d,m,b*.001,contact)
def C(name,o,r,l,m,k=g,rot=(0,0,0),verts=64,contact=False):
    if contact:
        loc=_to_group_loc(mm(o),k)
        dim=Vector(mm((r,r,l/2)))
        if rot==F:
            dim.y,dim.z=dim.z,dim.y
        elif rot==A:
            dim.x,dim.z=dim.z,dim.x
        contacts[k].append(make_cbox(name,loc.x-dim.x,loc.x+dim.x,loc.y-dim.y,loc.y+dim.y,loc.z-dim.z,loc.z+dim.z))
    return cyl(name,r*.001,l*.001,mm(o),m,verts,min(.00055,l*.00015),rot,group=k)
def R(name,o,ri,ro,l,m,k=g,rot=(0,0,0)):
    return make_ring(name,ri*.001,ro*.001,l*.001,mm(o),m,72,rot,.00025,k)
def L(txt,o,size,m=white,k=g,rot=F):
    return label("mark",txt,mm(o),size*.001,m,rot,extrude=.0001,group=k)

green=make_material("switch",(.06,.54,.49))
warning=make_material("caution",(.96,.71,.07))
for i in (-1,1):
    B("pier",(171*i,3,72),(64.4,267,122),ivory,b=4)
    for j in (-1,1):
        C("foot",(i*174,111*j,5.5),11,11,dark)
B("controller",(0,11,72),(278,256,122),blue)
B("PID frame",(20,-121,69),(50,9,52),black)
B("readout",(20,-126,75),(44,2,31),panel,contact=False)
for x in [6,20,34]:
    B("membrane",(x,-126,50),(10,2,6),silver)
B("power well",(82,-120,68),(26,6,33),black)
B("power rocker",(82,-126,68),(19,7,25),green)
C("indicator",(108,-118,68),4,3,red,g,F)
# Split refractory halves. The process tube is removable and not included with the furnace.
for side,k in [(-1,g),(1,h)]:
    B("shell",(0,4.6,257+side*74),(406.4,270.2,100),ivory,k,3)
    for sign in (-1,1):
        B("end block",(0,sign*77.5+4.5,257+side*12),(406.4,115,24),ivory,k,1)
    for y in range(-16,16):
        z0=math.sqrt(max(0,13.5**2-max(0,min(abs(y),abs(y+1)))**2))
        B("split refractory",(0,5+y,257+side*(24+z0)/2),(305,1,24-z0),white,k,0,False)
    for x in (-1,1):
        for i in range(6):
            ang=math.pi*(i+.5)/6
            box("insulator",mm((50.8,10,9)),mm((x*177.8,4.5+18*math.cos(ang),257+side*18*math.sin(ang))),
                white,.0004,rot=(side*ang,0,0),group=k)
B("latch",(0,-135.3,264),(36,8.8,52),brushed,h)
B("handle well",(0,-131,322),(147,2,34),dark,h)
B("recess",(0,-132.5,323),(140,1,27),black,h)
B("finger lip",(0,-135.5,312),(136,8,6),silver,h)
L("Thermo",(-132,-131,363),22,red,h)
L("SCIENTIFIC",(-132,-131,350),10,dark,h)
L("LINDBERG BLUE M",(133,-131,274),10,blue,h)
B("warning",(-148,-131,190),(64,1,89),white,b=0,contact=False)
for z in [155,168,181]:
    B("stripe",(-148,-132,z),(63,1,9),warning,b=0,contact=False)
    L("CAUTION",(-148,-133,z),8,black)
L("!",(-148,-132,210),30,red)
R("one inch tube",(0,4.5,257),10.7,12.7,508,poly,t,A)

# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "lindberg_tubefurnace.glb"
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
        lines = [f"# Thermo Scientific Lindberg/Blue M Mini-Mite TF55035A-1 {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"tube_furnace/{fn}",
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
    """Cold split housing with released latch, separate tube and ceramic boat."""
    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    root=ET.Element("mujoco",model="tf55035a_1")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0002",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="furnace",pos="0 0 -.1905")
    head=ET.SubElement(base,"body",name="head",pos=vec(HINGES[h]))
    ET.SubElement(head,"joint",name="head_angle",type="hinge",axis="-1 0 0",
                  range=vec((0,math.radians(100))),damping=".42",frictionloss=".23",
                  solreflimit=".001 1")
    ET.SubElement(head,"inertial",pos="0 -.135 .062",mass="3.4",diaginertia=".025 .051 .067")
    ET.SubElement(ET.SubElement(root,"sensor"),"jointpos",name="head_rad",joint="head_angle")
    tube=ET.SubElement(world,"body",name="process_tube",pos="0 .0045 .0665")
    ET.SubElement(tube,"freejoint",name="tube_free")
    ET.SubElement(tube,"inertial",pos="0 0 0",mass=".164",diaginertia=".0000226 .00354 .00354")
    boat=ET.SubElement(world,"body",name="sample_boat",pos="0 .0045 .0585")
    ET.SubElement(boat,"freejoint",name="boat_free")
    ET.SubElement(boat,"inertial",pos="0 0 .002",mass=".009",diaginertia=".00000017 .000002 .0000021")

    def contact(body,name,pos,size,**extra):
        extra.setdefault("rgba","0 0 0 0")
        ET.SubElement(body,"geom",name=name,type="box",pos=vec(pos),size=vec(size),
                      group="3" if body is not boat else "2",solref=".001 1",
                      solimp=".999 .9999 .00001",**extra)

    for group,body in ((g,base),(h,head),(t,tube)):
        for part in submeshes[group]:
            path=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(part["rgba"]),
                          pos="0 -.0045 -.257" if body is tube else "0 0 0",
                          group="2",contype="0",conaffinity="0",mass="0")
        for i,item in enumerate(contacts[group]):
            key=item["name"]
            if key in ("membrane","power well","power rocker","recess"):
                continue
            name="lip" if key=="finger lip" else f"{group}_{key.replace(' ','_')}_{i}"
            contact(body,name,item["pos"],item["half_size"])

    # Split bearing faces at each end. Preserve a clear vertical escape path
    # for the tube when the head lifts away from the lower cradle.
    for side,body in ((-1,base),(1,head)):
        y,z=(.0045,.257) if body is base else (-.1352,0)
        for sign in (-1,1):
            for i in range(6):
                angle=side*math.pi*(i+.5)/6
                pos=(sign*.1778,y+.018*math.cos(angle),z+.018*math.sin(angle))
                # Trim the two pads at the split so they do not cross it.
                width=.00346 if i in (0,5) else .0045
                contact(body,f"seat_{side}_{sign}_{i}",pos,(.0254,.005,width),
                        quat=vec((math.cos(angle/2),math.sin(angle/2),0,0)))
                if sign==1:
                    contact(body,f"groove_{side}_{i}",
                            (0,y+.01875*math.cos(angle),z+.01875*math.sin(angle)),
                            (.1524,.00525,width),quat=vec((math.cos(angle/2),math.sin(angle/2),0,0)))

    # Tangential segments leave both axial mouths and the full bore open.
    outer=.0127*math.cos(math.pi/24)
    radius=(outer+.0107)/2
    for i in range(24):
        angle=i*math.tau/24
        contact(tube,f"wall_{i}",(0,radius*math.cos(angle),radius*math.sin(angle)),
                (.254,outer-radius,.0127*math.sin(math.pi/24)),
                quat=vec((math.cos(angle/2),math.sin(angle/2),0,0)))
    ceramic=".91 .89 .83 1"
    contact(boat,"boat_floor",(0,0,0),(.025,.0055,.00075),rgba=ceramic)
    for sign in (-1,1):
        contact(boat,f"side_{sign}",(0,sign*.0049,.003),(.025,.0006,.00225),rgba=ceramic)
        contact(boat,f"end_{sign}",(sign*.0244,0,.003),(.0006,.0043,.00225),rgba=ceramic)
    for body,name,pos in ((head,"grip",(.045,-.2752,.055)),(tube,"mouth_right",(.254,0,0)),
                          (tube,"mouth_left",(-.254,0,0)),(boat,"boat_top",(0,0,.00075)),
                          (base,"tube_axis",(0,.0045,.257))):
        ET.SubElement(body,"site",name=name,pos=vec(pos),group="4",size=".0005")
    path=HUB_EXPORT_DIR/"tube_furnace.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,lid_joint="head_angle",handle_sites=["grip"],
                tube_joint="tube_free",boat_joint="boat_free",support_site="boat_top",
                sample_port_local_m=[.254,.0045,.0665],sample_port_state="right tube mouth at initial pose",
                mouth_sites=["mouth_right","mouth_left"],tube_length_m=.508,bore_m=.0214,
                boat_size_m=[.05,.011,.006],latch_state="released")


contract={
    "schema":"sciencegym.lindberg_tubefurnace.geometry_study.v1","device_type":"tube_furnace",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[0.4064,0.2794,0.381],
    "dimension_scope":"Furnace only, 16 x 11 x 15 in per Thermo brochure p.15. Separate 508 mm tube excluded.",
    "dimension_status":"official_envelope_only",
    "motions":{"head":{"origin_m":HINGES[h],"rotation_deg":[-100,0,0],"translation_m":[0,0,0]}},
    "tube_outer_diameter_m":.0254,"heated_zone_m":.3048,
    "manual_source":"assets/lindberg_tubefurnace_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "door_mechanism":{"kind":"hinge","entry_side":"top","joint_axis":[-1,0,0],
                      "origin_local_m":[0,.1397,.0665],"joint_range":[0,math.radians(100)],
                      "submeshes":submeshes[h]},
    "operation_model":export_operation(),
    "registration_status":"cold_passive_loading_only"}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("lindberg_tubefurnace_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.54,-1,.44),(0,0,.19),.7)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(0,-1,.255),(0,0,.19),.592)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"lindberg_tubefurnace.blend"),compress=True)
for key,motion in contract["motions"].items():
    groups[key].location+=Vector(motion["translation_m"])
    groups[key].rotation_euler=tuple(math.radians(x) for x in motion["rotation_deg"])
render("open",(.66,-1,.91),(0,.074,.26),.925)
