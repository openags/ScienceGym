"""Montana Instruments Cryostation s50 (4106-5000-00). Vented chamber and removable sample access geometry in metres."""
from __future__ import annotations
import json
import math
import os
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector

DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "cryostat_stage"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=0
HINGES={"lid":[0,0,0],"windows":[0,0,0],"cap":[0,0,0],"shield":[0,0,0]}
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
ROOT_OBJ = bpy.data.objects.new("MONTANA_CRYOSTATION_S50", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Montana Instruments Cryostation s50 (4106-5000-00)"
ROOT_OBJ["device_type"] = "cryostat_stage"


groups={}
for name in ["housing","lid","windows","cap","shield","sample"]:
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







g,h,t="housing","lid","sample"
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

# Cooling tower and narrow arm. The sample housing is on the right.
shellmat=make_material("tower",(.375,.39,.405),metallic=.26)
gold=make_material("platform",(.84,.64,.29),metallic=.6)
X=191
B("mounting base",(-133,0,8),(297,232,16),dark,b=5)
B("tower",(-178,0,245),(150,218,458),shellmat,b=5)
B("upper housing",(-106,0,374),(294,218,200),shellmat,b=7)
C("upper drum",(12,0,374),109,200,shellmat)
C("tower cap",(12,0,482),90,16,brushed)
C("support",(-19,0,145),49,258,shellmat)
B("arm",(54,0,24),(143,65,40),dark)
L("MONTANA",(-176,-110,433),19,white)
for z in (65,115,159,390):
    C("feedthrough",(-260,0,z),11,15,brushed,g,A)
# Upper vacuum housing, independent removable lid, radiation cap and shield.
C("base plate",(X,0,6),90.5,12,dark,verts=8)
C("vacuum base",(X,0,29),79,34,shellmat,verts=8,contact=True)
C("seat",(X,0,49),49,6,brushed)
B("mount lug",(269,0,5),(25,29,10),dark)
R("shield seat",(X,0,56),26,31,8,brushed)
C("sample platform",(X,0,56),26,8,gold,contact=True)
C("coupon",(X,0,61),10,2,ivory,t)
R("radiation shield",(X,0,91.5),26.5,29.5,63,brushed,"shield")
C("shield cap",(X,0,125),30,4,silver,"cap",contact=True)
# HC-4 p.37: the housing can rest on a flattened corner. Partition the
# clipped square around its clear bore for both the visuals and contact.
def panels(radius):
    for i in range(24):
        def edge(j):
            a = math.radians((j//6)*90 + (0,15,math.degrees(math.atan2(49,74)),45,math.degrees(math.atan2(74,49)),75)[j%6])
            c,s = math.cos(a),math.sin(a)
            r = min(74/max(abs(c),abs(s)),123/(abs(c)+abs(s)))
            return (radius*c,radius*s),(r*c,r*s)
        a,b = edge(i)
        d,c = edge(i+1)
        yield [a,b,c,d]


def enclosure(key,radius,z1,z2):
    for i,xy in enumerate(panels(radius)):
        vertices=[mm((X+x,y,z)) for z in (z1,z2) for x,y in xy]
        faces=[(3,2,1,0),(4,5,6,7)]+[(j,(j+1)%4,(j+1)%4+4,j+4) for j in range(4)]
        mesh=bpy.data.meshes.new(key+"_wall")
        mesh.from_pydata(vertices,[],faces)
        mesh.update()
        _register_part(bpy.data.objects.new(key,mesh),key+str(i),shellmat,key)
        scene.collection.objects.link(parts[key][-1])


enclosure("windows",59,46,144)
for i in range(4):
    a=math.pi*i/2
    axis=F if i%2==0 else A
    def radial(r):
        return (X+math.sin(a)*r,math.cos(a)*r,89.9)
    R("viewport ring",radial(73),21,26,15,dark,"windows",axis)
    C("window",radial(77),21,3,poly,"windows",axis)
    for key,r,th,z,height in [("windows",66,14,95,98),("shield",28,3,91.5,63)]:
        x,y,_=radial(r)
        w,d=(th,1.2*r) if i%2 else (1.2*r,th)
        contacts[key].append(make_cbox(key+str(i),(x-w/2)*.001,(x+w/2)*.001,(y-d/2)*.001,(y+d/2)*.001,(z-height/2)*.001,(z+height/2)*.001))
enclosure("lid",22,144,154)
for sign in (-1,1):
    B("boss",(X+48*sign,0,143),(6,42,2),dark,h,.2)
    B("boss",(X,48*sign,143),(42,6,2),dark,h,.2)
C("top window",(X,0,149),22,7,poly,h,contact=True)
R("top bezel",(X,0,155),21,26,2,dark,h)

# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "montana_cryostation_s50.glb"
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
        lines = [f"# Montana Instruments Cryostation s50 (4106-5000-00) {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"cryostat_stage/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax



origins = {name:mm((X,0,z)) for name,z in dict(lid=149,windows=95,cap=125,shield=91.5,sample=61).items()}
submeshes={}
for name,objs in parts.items():
    submeshes[name],lo,hi=_export_group_objs(objs,name,Vector(origins.get(name,(0,0,0))),1.,HUB_EXPORT_DIR)



def export_operation_model():
    """Vented chamber with the shield fasteners already out."""
    import xml.etree.ElementTree as ET

    def vec(values):
        return " ".join(f"{v:.10g}" for v in values)

    add = ET.SubElement
    model = ET.Element("mujoco", model="cryostat_stage")
    add(model,"compiler",angle="radian")
    add(model,"option",timestep=".0002",cone="elliptic",integrator="implicitfast")
    assets = add(model,"asset")
    world = add(model,"worldbody")
    frame = add(world,"body",name="chassis")
    style = dict(group="3",rgba="0 0 0 0",friction=".42 .0003 .00001",solref=".002 1")
    def ring(body,name,r1,r2,z1,z2,n=24):
        # A repeated convex trapezoid leaves the bore open to physical contact.
        a = math.pi/n
        add(assets,"mesh",name=name,vertex=vec(v for z in (z1,z2)
            for r in (r1,r2) for sign in (-1,1)
            for v in (r*math.cos(a),sign*r*math.sin(a),z)))
        for i in range(n):
            t = a*(i+.5)
            add(body,"geom",name=f"{name}_{i}",type="mesh",mesh=name,
                quat=vec((math.cos(t),0,0,math.sin(t))),**style)

    def cylinder(body,name,r,z1,z2):
        add(body,"geom",name=name,type="cylinder",pos=vec((0,0,(z1+z2)/2)),
            size=vec((r,(z2-z1)/2)),**style)

    def visual(body,items):
        for item in items:
            obj = Path(item["obj"])
            add(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
            add(body,"geom",type="mesh",mesh=obj.stem,group="2",density="0",
                contype="0",conaffinity="0",rgba=vec(item["rgba"]))

    def site(body,name,pos):
        add(body,"site",name=name,pos=vec(pos),size=".001",rgba="0 0 0 0")

    bodies = {}
    visual(frame,submeshes["housing"])
    for name,xyz in origins.items():
        body = add(world,"body",name=name,pos=vec(xyz))
        add(body,"freejoint",name=name+"_free")
        visual(body,submeshes[name])
        bodies[name] = body
    for box in contacts["housing"]:
        if box["name"] in ("vacuum base","sample platform"):
            continue
        add(frame,"geom",type="box",pos=vec(box["pos"]),size=vec(box["half_size"]),**style)
    for key,x,r,z1,z2 in [("drum",12,109,274,474),("tower_cap",12,90,474,490),("column",-19,49,16,274),
                         ("seat",X,49,46,52),
                         ("platform",X,31,52,60)]:
        add(frame,"geom",name=key,type="cylinder",pos=vec(mm((x,0,(z1+z2)/2))),
            size=vec(mm((r,(z2-z1)/2))),**style)
    for key,r,z1,z2 in [("foot",90.5,0,12),("vacuum_base",79,12,46)]:
        add(assets,"mesh",name=key,vertex=vec(v for z in (z1,z2) for i in range(8)
            for v in mm((X+r*math.cos(i*math.pi/4),r*math.sin(i*math.pi/4),z))))
        add(frame,"geom",type="mesh",mesh=key,name=key,**style)
    for key,radius,height in [("windows",59,98),("lid",22,10)]:
        for i,xy in enumerate(panels(radius)):
            name = f"{key}_wall_{i}"
            add(assets,"mesh",name=name,vertex=vec(v for z in (-height/2,height/2)
                for x,y in xy for v in mm((x,y,z))))
            add(bodies[key],"geom",type="mesh",mesh=name,name=name,**style)
    for i in range(4):
        a=math.pi*i/2
        axis=(math.sin(a),math.cos(a))
        add(bodies["windows"],"geom",name=f"viewport_{i}",type="cylinder",
            fromto=vec(v for r in (.074,.0805) for v in (r*axis[0],r*axis[1],-.0051)),size=".026",**style)
        add(bodies["lid"],"geom",name=f"boss_{i}",type="box",pos=vec((.048*axis[0],.048*axis[1],-.006)),
            size=vec((.021,.003,.001) if i%2==0 else (.003,.021,.001)),**style)
    cylinder(bodies["lid"],"top_window",.022,-.0035,.0035)
    ring(bodies["lid"],"bezel",.021,.026,.005,.007,12)
    ring(bodies["shield"],"shield_wall",.0265,.0295,-.0315,.0315)
    cylinder(bodies["cap"],"shield_cap",.030,-.002,.002)
    cylinder(bodies["sample"],"coupon",.010,-.001,.001)
    # Density proxies include unmodelled cavities and window hardware.
    for key,density in dict(lid=2400,windows=1250,shield=2700,cap=2700,sample=2500).items():
        for geom in bodies[key].findall("geom"):
            if geom.get("group")=="3":
                geom.set("density",str(density))
    for key,x in [("lid",.071),("windows",.073),("cap",.029),("shield",.029),("sample",.009)]:
        for side in (-1,1):
            site(bodies[key],key+("_left" if side<0 else "_right"),(side*x,.035 if key=="windows" else 0,0))
    site(frame,"platform_top",(.191,0,.060))
    site(frame,"mouth",(.191,0,.144))
    ET.indent(model)
    ET.ElementTree(model).write(HUB_EXPORT_DIR/"cryostat_stage.xml",encoding="utf-8")
    return dict(mjcf="cryostat_stage.xml",lid_joint="lid_free",housing_joint="windows_free",
                cap_joint="cap_free",shield_joint="shield_free",sample_joint="sample_free",
                support_site="platform_top",mouth_site="mouth",sample_port_local_m=[.191,0,.060],
                controls={},scope="Vented at room temperature. Fasteners removed. Dry coupon on an illustrative flat mount.")

contract={
    "schema":"sciencegym.montana_cryostation_s50.v2","device_type":"cryostat_stage",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[0.563,0.232,0.49],
    "dimension_scope":"HC-4 manual p.14. Cryostat only with long axis along X. No compressor or hoses.",
    "dimension_status":"official_envelope_only",
    "motions":{"lid":{"origin_m":[0,0,0],"rotation_deg":[0,0,0],"translation_m":[0.19,0,0.375]},"windows":{"origin_m":[0,0,0],"rotation_deg":[0,0,0],"translation_m":[0.19,0,0.225]},"cap":{"origin_m":[0,0,0],"rotation_deg":[0,0,0],"translation_m":[0.19,0,0.166]},"shield":{"origin_m":[0,0,0],"rotation_deg":[0,0,0],"translation_m":[0.19,0,0.095]}},
    "sample_space_diameter_height_m":[.053,.063],"beam_height_m":.0899,
    "removal_order":["lid","windows","cap","shield"],"motions_scope":"Exploded render offsets only. Dynamics use separate free bodies.",
    "manual_source":"assets/montana_cryostation_s50_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "bottom_z_local_m":0, "normalized_size_m":[.563,.232,.490],
    "part_origins_local_m":origins,"static_submeshes":submeshes["housing"],
    "sample_port_local_m":[.191,0,.060],"operation_model":export_operation_model()}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("montana_cryostation_s50_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(.45,-1,.61),(.01,0,.217),.875)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(.45,-1,.61),(.01,0,.217),.875)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"montana_cryostation_s50.blend"),compress=True)
for key,motion in contract["motions"].items():
    groups[key].location+=Vector(motion["translation_m"])
    groups[key].rotation_euler=tuple(math.radians(x) for x in motion["rotation_deg"])
render("open",(.43,-1,.64),(.08,0,.212),.958)
