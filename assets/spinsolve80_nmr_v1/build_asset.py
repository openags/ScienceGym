"""Magritek Spinsolve 80 Carbon manual-load study. See equipment_research.json."""
from __future__ import annotations
import json
import math
import os
import xml.etree.ElementTree as ET
from pathlib import Path
import bpy
import bmesh
from mathutils import Vector
DEFAULT_BUILD_ROOT = Path(__file__).resolve().parents[2].parent / "ScienceGym_hub" / "asset_builds"
BUILD_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT))
ASSET_ROOT = BUILD_ROOT / Path(__file__).resolve().parent.name
GEOM_DIR = ASSET_ROOT / "geometry"
EVIDENCE_DIR = ASSET_ROOT / "evidence"
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "nmr_spectrometer"
for d in (GEOM_DIR,EVIDENCE_DIR,HUB_EXPORT_DIR):
    d.mkdir(parents=True,exist_ok=True)
# Magritek p.8 specifies D x W x H. X is width at the front indicator.
SIZE = (.430,.580,.400)
Z_BOTTOM = -.200
NORM_SCALE = 1.
Y = -.086
# Family manual pp. 16–19: the gauge measures exposed glass below the
# holder. The holder's stem and guide depths are photo-based estimates.
TUBE_LENGTH=.1778
TUBE_RADIUS=.0025
EXPOSED=.145
STEM=.066
GRIP_HEIGHT=.014
MOUTH=.199
SHOULDER=MOUTH-STEM-.004
FLOOR=MOUTH-STEM-EXPOSED-.008
# ---------------------------------------------------------------------------
# Reset Scene & Configure Cycles CPU + OpenImageDenoise (Blender 5.3)
# ---------------------------------------------------------------------------
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.unit_settings.system = "METRIC"
scene.unit_settings.scale_length = 1.0
bpy.context.preferences.filepaths.save_version = 0

scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 18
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
scene.view_settings.exposure = -2.54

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
ROOT_OBJ = bpy.data.objects.new("SPINSOLVE_80_CARBON", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Magritek Spinsolve 80 Carbon"
ROOT_OBJ["device_type"] = "nmr_spectrometer"

STATIC_ROOT = bpy.data.objects.new("static_assembly", None)
scene.collection.objects.link(STATIC_ROOT)
STATIC_ROOT.parent = ROOT_OBJ
STATIC_PARTS: list[bpy.types.Object] = []
def _register_part(
    obj: bpy.types.Object,
    name: str,
    mat: bpy.types.Material | None,
    group: str = "static",
    role: str = "structural",
) -> bpy.types.Object:
    obj.name = name
    if mat is not None:
        if len(obj.data.materials) == 0:
            obj.data.materials.append(mat)
        else:
            obj.data.materials[0] = mat
    obj["role"] = role
    obj["part_group"] = group

    obj.parent = STATIC_ROOT
    STATIC_PARTS.append(obj)
    return obj

def _to_group_loc(pos,group):
    return Vector(pos)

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

# 80 Carbon manual load variant. Profile and socket dimensions inferred from photographs.
from bisect import bisect_left
grey=make_material("satin_aluminium",(.735,.735,.745),metallic=.45,roughness=.39)
skin=make_material("warm_gray",(.53,.54,.53),metallic=.20,roughness=.4)
black=make_material("dark_openings",(.06,.064,.062),roughness=.63)
white=make_material("printed_white",(.99,.99,.99),roughness=.46)
chrome=make_material("fasteners",(.72,.73,.74),metallic=.87,roughness=.19)
led=make_material("temperature_indicator",(.61,.92,.48),emission_srgb=(.52,.95,.43),emission_strength=.65)
N=256

def profile(t,offset=0.):
    x,y=math.sin(t),-math.cos(t)
    rho=(abs(x/.215)**2.65+abs(y/.29)**2.65)**(-1/2.65)
    return Vector((x*(rho+offset),y*(rho+offset),0.))

def surface(name,verts,faces,mat,smooth=False):
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    mesh.update()
    if smooth:
        for f in mesh.polygons:f.use_smooth=True
    ob=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(ob)
    return _register_part(ob,name,mat)

def loft(name,levels,mat,arc=(0,math.tau),smooth=True):
    # Radius None denotes the outer shell. The deck is an annulus, never a sealed plane.
    pts,faces=[],[]
    for i in range(N+1):
        t=arc[0]+(arc[1]-arc[0])*i/N
        for z,r,offset in levels:
            c=profile(t,offset) if r is None else Vector((r*math.sin(t),Y-r*math.cos(t),0))
            pts.append((c.x,c.y,z))
    k=len(levels)
    for i in range(N):
        for j in range(k-1):
            a=i*k+j
            faces.append((a,a+k,a+k+1,a+1))
    surface(name,pts,faces,mat,smooth)

loft("skin",[(-.176,None,-.004),(.189,None,-.004)],skin)
loft("bottom_trim",[(-.184,None,-.004),(-.183,None,-.001),(-.181,None,0),(-.176,None,0),(-.175,None,-.004)],grey)
loft("bottom_pan",[(-.184,.0001,0),(-.184,None,-.004)],black,smooth=False)
loft("top_trim",[(.186,None,-.004),(.187,None,0),(.192,None,0),(.195,None,-.004)],grey)
loft("top_deck",[(.195,None,-.004),(.195,.129,0),(.194,.126,0),(.194,.086,0)],grey,smooth=False)
loft("bore_bezel",[(.194,.086,0),(.197,.086,0),(.198,.084,0),(.198,.012,0)],grey,smooth=False)
loft("guide",[(.198,.012,0),(MOUTH,.012,0),(MOUTH,.009,0),(.197,.008,0),(SHOULDER,.008,0),(SHOULDER,.0035,0)],white,smooth=False)
loft("sample_bore",[(SHOULDER,.0035,0),(FLOOR,.0035,0)],black)
make_cylinder("bore_floor",.0035,.002,(0,Y,FLOOR-.001),black,bevel=0)
for i in range(3):
    a=math.tau*i/3
    x,y=math.sin(a)*.066,Y+math.cos(a)*.066
    make_cylinder("deck_screw",.0035,.002,(x,y,.199),chrome,bevel=.0005)
    make_cylinder("hex_socket",.0013,.0002,(x,y,.1999),black,verts=6,bevel=0)
for x in (-.114,.114):
    for y in (-.18,.18):
        make_cylinder("foot",.028,.012,(x,y,-.190),grey,verts=36)
        make_cylinder("foot_pad",.026,.004,(x,y,-.198),black,verts=36)

loft("pillar",[(-.176,None,-.001),(.188,None,-.001)],grey,(-.132,.132))
for t in (-.133,.133):
    loft("trim",[(-.176,None,-.003),(.187,None,-.003)],black,(t-.0016,t+.0016))
for r,y,mat in [(.011,-.289,chrome),(.009,-.2894,white),(.006,-.2896,led)]:
    make_cylinder("temperature_indicator",r,.0008,(0,y,-.102),mat,verts=36,bevel=.00015,rot=(math.pi/2,0,0))

# Map printed ink onto the actual curved surface using arclength from the front.
P=[profile(math.pi*i/2048,-.004) for i in range(2049)]
L=[0.]
for a,b in zip(P,P[1:]):L.append(L[-1]+(b-a).length)
def wrap(u,z,lift=.00045):
    i=bisect_left(L,u)
    point=P[i-1].lerp(P[i],(u-L[i-1])/(L[i]-L[i-1]))
    point+=point.normalized()*lift
    return (point.x,point.y,z)

def print_text(name,text,center,z,size):
    ob=make_text_mesh(name,text,(0,0,0),size,white,rot=(0,0,0),extrude=.00013,resolution_u=4)
    for v in ob.data.vertices:
        x,y,depth=v.co
        v.co=wrap(center+x,z+y,.0006+depth)
    ob.data.update()

print_text("model","Spinsolve 80",.158,-.115,.032)
print_text("series","Carbon",.207,-.15,.016)
print_text("wordmark","magritek",.443,-.107,.046)
loft("rule",[(-.136,None,-.0035),(-.133,None,-.0035)],white,(.135,1.055))
loft("left_rule",[(-.136,None,-.0035),(-.133,None,-.0035)],white,(-1.055,-.135))
for j in range(6):
    pts=[]
    for i in range(31):
        f=i/30
        x=.274+j*.009+.033*f+.008*math.sin(math.pi*f)
        z=-.104+.052*f-.006*j
        pts.extend([wrap(x,z),wrap(x+.004*math.sin(math.pi*f),z)])
    surface("ink_curve",pts,[(i,i+1,i+3,i+2) for i in range(0,60,2)],white)

# Appearance-only perforations. No individual vent collision primitives.
pts,faces=[],[]
for j in range(14):
    for i in range(21):
        u=.393+i*.0078+.0039*(j%2)
        z=.119+.0048*j
        k=len(pts)
        pts.extend([wrap(u-.0031,z),wrap(u,z-.0037),wrap(u+.0031,z),wrap(u,z+.0037)])
        faces.append((k,k+1,k+2,k+3))
surface("vent_pattern",pts,faces,black)
bpy.context.view_layer.update()

bpy.ops.object.select_all(action="DESELECT")
ROOT_OBJ.select_set(True)
STATIC_ROOT.select_set(True)
for o in STATIC_PARTS:
    o.select_set(True)

glb_path = GEOM_DIR / "spinsolve80_nmr.glb"
bpy.ops.export_scene.gltf(
    filepath=str(glb_path),
    export_format="GLB",
    use_selection=True,
    export_extras=True,
    export_apply=True,
)
print(f"[EXPORT] GLB saved: {glb_path} ({glb_path.stat().st_size / 1024:.1f} KB)")


# 8B. Pure-Python Multi-Material Evaluated Triangle OBJ Exporter (metric Z-up)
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
        mats_list = [m.name if m else "renishaw_charcoal_chassis" for m in mesh.materials] or ["renishaw_charcoal_chassis"]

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
        lines = [f"# Magritek Spinsolve 80 Carbon {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"nmr_spectrometer/{fn}",
            "material": mname,
            "rgba": meta["rgba"],
            "specular": meta["specular"],
            "shininess": meta["shininess"],
            "tris": len(b["faces"]),
        })
    return submeshes, bmin, bmax


static_subs, s_min, s_max = _export_group_objs(
    STATIC_PARTS, "static", Vector((0.0, 0.0, 0.0)), NORM_SCALE, HUB_EXPORT_DIR
)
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


# Preserve open axial bore. Step the curved outer housing and throat separately.
collision_boxes=[]
def block(name,x0,x1,y0,y1,z0,z1):
    collision_boxes.append(make_cbox(name,x0,x1,y0,y1,z0,z1))

for i,(y0,y1) in enumerate(zip([-.29,-.26,-.21,-.16,.16,.21,.26],
                                [-.26,-.21,-.16,.16,.21,.26,.29])):
    w=[.087,.151,.186,.212,.186,.151,.087][i]
    if i==3:
        block("left",-w,-.09,y0,y1,-.184,.195)
        block("right",.09,w,y0,y1,-.184,.195)
        block("back",-.09,.09,Y+.074,y1,-.184,.195)
    else:
        block("shell_"+str(i),-w,w,y0,y1,-.184,.195)
block("well_floor",-.09,.09,Y-.074,Y+.074,-.184,FLOOR)
for level,r,z0,z1 in [('tube',.0035,FLOOR,SHOULDER),('holder',.008,SHOULDER,.198)]:
    block(level+'_left',-.09,-r,Y-.074,Y+.074,z0,z1)
    block(level+'_right',r,.09,Y-.074,Y+.074,z0,z1)
    block(level+'_front',-r,r,Y-.074,Y-r,z0,z1)
    block(level+'_rear',-r,r,Y+r,Y+.074,z0,z1)
    # Stair-step approximation to the circular clearance.
    for sx in (-1,1):
        for sy in (-1,1):
            inner=.708*r
            block(f'{level}_corner_{sx}_{sy}',*sorted((sx*inner,sx*r)),
                  *sorted((Y+sy*inner,Y+sy*r)),z0,z1)

# Four bearing sectors on the white ring. Leave the central opening free.
for i in (-1,1):
    block(f"rim_x_{i}",*sorted((i*.009,i*.0115)),Y-.003,Y+.003,.198,MOUTH)
    block(f"rim_y_{i}",-.003,.003,*sorted((Y+i*.009,Y+i*.0115)),.198,MOUTH)

# Catch unintended closure across the tube axis or a return to catalog rescaling.
if any(abs((s_max[i]-s_min[i])-SIZE[i]) > .000002 for i in range(3)):
    raise ValueError(f"Unexpected envelope: {s_max-s_min}")
for z, nominal in [(.18,.008), (.02,.0035)]:
    distances = []
    for c in collision_boxes:
        x,y,h = c["pos"]
        dx,dy,dz = c["half_size"]
        if abs(h-z)<dz:
            distances.append(math.hypot(max(0.,abs(x)-dx),max(0.,abs(y-Y)-dy)))
    if abs(min(distances)-nominal) > 1.e-6:
        raise ValueError(f"Check sample axis clearance at {z} m")

def export_loading_model():
    """Export the empty instrument and a second scene with a hand-loadable assembly."""
    def vec(values):
        return " ".join(f"{x:.10g}" for x in values)

    root=ET.Element("mujoco",model="spinsolve80_carbon")
    ET.SubElement(root,"compiler",angle="radian")
    ET.SubElement(root,"option",timestep=".0001",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="spinsolve")
    visual=dict(group="2",mass="0",contype="0",conaffinity="0")
    contact=dict(group="3",rgba="0 0 0 0",solref=".0007 1",solimp=".999 .9999 .00001")
    for part in static_subs:
        obj=Path(part["obj"])
        ET.SubElement(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
        ET.SubElement(base,"geom",type="mesh",mesh=obj.stem,rgba=vec(part["rgba"]),**visual)
    for box in collision_boxes:
        ET.SubElement(base,"geom",name=box["name"],type="box",pos=vec(box["pos"]),
                      size=vec(box["half_size"]),**contact)

    def site(body,name,pos):
        ET.SubElement(body,"site",name=name,pos=vec(pos),size=".0006",rgba="0 0 0 0",group="4")

    site(base,"entry",(0,Y,MOUTH))
    site(base,"holder_seat",(0,Y,MOUTH))
    site(base,"tube_tip_seated",(0,Y,MOUTH-STEM-EXPOSED))
    def write(name):
        ET.indent(root)
        ET.ElementTree(root).write(HUB_EXPORT_DIR/name,encoding="utf-8",xml_declaration=True)

    write("nmr_spectrometer.xml")
    # One free rigid body represents the already gauged tube + holder. The
    # leading end is rounded. Only the holder collar bears on the guide.
    carrier=ET.SubElement(world,"body",name="tube_in_holder",pos=vec((0,Y,MOUTH+.030)))
    ET.SubElement(carrier,"freejoint",name="tube_free")
    ET.SubElement(carrier,"geom",type="capsule",name="glass",size=vec((TUBE_RADIUS,)),
                  fromto=vec((0,0,TUBE_RADIUS,0,0,TUBE_LENGTH-TUBE_RADIUS)),
                  mass=".002",rgba=".66 .83 .94 .4",solref=".0007 1",solimp=".999 .9999 .00001")
    def cylinder(name,lo,hi,r,mass,rgba):
        ET.SubElement(carrier,"geom",name=name,type="cylinder",size=vec((r,(hi-lo)/2)),
                      pos=vec((0,0,(lo+hi)/2)),mass=str(mass),rgba=rgba,
                      solref=".0007 1",solimp=".999 .9999 .00001")

    flange=EXPOSED+STEM
    cylinder("stem",EXPOSED,flange,.0055,.005,".92 .92 .91 1")
    cylinder("grip_collar",flange,flange+GRIP_HEIGHT,.012,.0055,".96 .96 .95 1")
    # Visual recess at the top of the preassembled holder.
    ET.SubElement(carrier,"geom",type="cylinder",size=".0035 .00005",
                  pos=vec((0,0,flange+GRIP_HEIGHT)),rgba=".38 .38 .38 1",**visual)
    site(carrier,"tube_tip",(0,0,0))
    site(carrier,"holder_base",(0,0,EXPOSED))
    site(carrier,"collar_bottom",(0,0,flange))
    site(carrier,"grip",(0,0,flange+GRIP_HEIGHT/2))
    write("loading_with_tube.xml")

    # Export the pre-gauged assembly in the center-origin labware convention.
    kind="magritek_spinsolve_tube_holder"
    folder=HUB_EXPORT_DIR.parent/"labware"/kind
    folder.mkdir(parents=True,exist_ok=True)
    height=flange+GRIP_HEIGHT
    mid=height/2
    start=len(STATIC_PARTS)
    glass=make_material("tube_glass",(.66,.83,.94),alpha=.40,roughness=.15)
    arc=[(TUBE_RADIUS*(1-math.cos(i*math.pi/20)),TUBE_RADIUS*math.sin(i*math.pi/20),0)
         for i in range(1,11)]
    loft("glass",[(0,.00001,0),*arc,(TUBE_LENGTH,TUBE_RADIUS,0)],glass)
    loft("manual_holder",[(EXPOSED,.0035,0),(EXPOSED,.0055,0),(flange,.0055,0),
                          (flange,.012,0),(height,.012,0),(height,.0035,0),
                          (EXPOSED,.0035,0)],white,smooth=False)
    bpy.context.view_layer.update()
    meshes,_,_=_export_group_objs(STATIC_PARTS[start:],"assembly",Vector((0,Y,mid)),1.,folder)
    for obj in STATIC_PARTS[start:]:
        bpy.data.objects.remove(obj,do_unlink=True)
    del STATIC_PARTS[start:]
    for part in meshes:
        part["obj"]=f"labware/{kind}/"+Path(part["obj"]).name
    geoms=[]
    for geom in carrier.findall("geom[@name]"):
        pos,size=[0.,0.,0.],list(map(float,geom.get("size").split()))
        if geom.get("type")=="capsule":
            pos[2]=TUBE_LENGTH/2
            size.append(TUBE_LENGTH/2-TUBE_RADIUS)
        else:
            pos=list(map(float,geom.get("pos").split()))
        pos[2]-=mid
        geoms.append(dict(name=geom.get("name"),type=geom.get("type"),mass=float(geom.get("mass")),
                          pos=pos,size=size))
    sites={s.get("name"):[0,0,float(s.get("pos").split()[2])-mid] for s in carrier.findall("site")}
    asset=dict(schema="sciencegym.labware_asset.v1",kind=kind,parent_kind="nmr_tube",
               commercial_model="Magritek Spinsolve manual holder with 5 mm x 7 inch NMR tube",
               manual_source="assets/spinsolve80_nmr_v1/equipment_research.json",
               real_dimensions_m=[.024,.024,height],submeshes=meshes,collision_geoms_local=geoms,
               sites_local_m=sites,solref=[.0007,1],solimp=[.999,.9999,.00001],timestep_s=.0001)
    (folder/"asset.json").write_text(json.dumps(asset,indent=2)+"\n",encoding="utf8")
    return dict(mjcf="nmr_spectrometer.xml",loading_fixture_mjcf="loading_with_tube.xml",
                passive=True,entry_site="entry",support_site="holder_seat",
                sample_port_local_m=[0,Y,MOUTH],insertion_axis=[0,0,-1],
                tube_outer_diameter_m=2*TUBE_RADIUS,tube_length_m=TUBE_LENGTH,
                exposed_tube_m=EXPOSED,estimated_insertion_depth_m=STEM+EXPOSED,
                accessory="Free preassembled 5 mm tube in manual holder. Grip the white collar.")


articulation = {
    "schema": "sciencegym.articulated_instrument.v1",
    "device_type":"nmr_spectrometer",
    "commercial_model":"Magritek Spinsolve 80 Carbon",
    "manual_source":"assets/spinsolve80_nmr_v1/equipment_research.json",
    "real_dimensions_m":SIZE,"normalized_size_m":SIZE,"target_size_m":SIZE,
    "front_axis":[0,-1,0],"up_axis":[0,0,1],"bottom_z_local_m":Z_BOTTOM,
    "normalization_scale":1.0,"uniform_scale_factor":1.0,
    "static_submeshes":static_subs,"door_mechanism":None,"buttons_local_m":{},
    "sample_port_local_m":[0,Y,MOUTH],
    "sample_port_role":"vertical entry axis at the collar bearing plane",
    "assumed_bore_profile_m":{"guide_radius":.008,"shoulder_z":SHOULDER,"lower_radius":.0035,"floor_z":FLOOR},
    "registration_status":"isolated_manual_loading_model",
    "operation_model":export_loading_model(),
    "collision_boxes_local":collision_boxes,
}
art_path = HUB_EXPORT_DIR / "articulation.json"
art_path.write_text(json.dumps(articulation, indent=2) + "\n", encoding="utf-8")
print(f"[EXPORT] articulation.json saved: {art_path}")


# ===========================================================================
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
add_area_light("FrontFill", (-0.10, -1.45, 0.22), (-0.095, -0.10, -0.04), energy=9.0, size=0.65, color=(1.0, 0.995, 0.98))

cam_data = bpy.data.cameras.new("StudioCamera")
cam_data.type = "PERSP"
cam_data.lens = 52.0
cam_data.clip_start = 0.05
cam_data.clip_end = 60.0
cam_obj = bpy.data.objects.new("StudioCamera", cam_data)
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj


scene.render.resolution_x=1200
scene.render.resolution_y=824
cam_data.type="ORTHO"
def render(name,pos,target,width):
    cam_obj.location=Vector(pos)
    cam_obj.rotation_euler=(Vector(target)-cam_obj.location).to_track_quat("-Z","Y").to_euler()
    cam_data.ortho_scale=width
    bpy.context.view_layer.update()
    scene.render.filepath=str(EVIDENCE_DIR / ("spinsolve80_nmr_"+name+".png"))
    bpy.ops.render.render(write_still=True)

render('hero',(1.22,-1.52,.24),(0,0,0),.94)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"spinsolve80_nmr.blend"),compress=True)
render("front",(0,-1,.04),(0,0,0),.75)
render("entry",(0,-.31,1.3),(0,Y,.19),.39)
render("top",(0,-.00001,1),(0,0,0),.88)
