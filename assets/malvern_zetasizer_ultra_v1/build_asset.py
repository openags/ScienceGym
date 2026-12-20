"""Zetasizer Ultra. MRK2351-01 p.10, MAN0593-06-EN figs.4.2, 4.4, 5.7.
Only the overall dimensions are installation dimensions. Passive loading study.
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
HUB_EXPORT_DIR = ASSET_ROOT / "lab_meshes_extracted" / "dls_zetasizer"
for d in (GEOM_DIR, EVIDENCE_DIR, HUB_EXPORT_DIR):
    d.mkdir(parents=True, exist_ok=True)


NORM_SCALE=1.
Z_BOTTOM=-.1225
HINGES={'lid':(.055,.056,.025),'button':(.055,-.1575,.010)}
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
ROOT_OBJ = bpy.data.objects.new("ZETASIZER_ULTRA", None)
scene.collection.objects.link(ROOT_OBJ)
ROOT_OBJ["commercial_model"] = "Malvern Panalytical Zetasizer Ultra"
ROOT_OBJ["device_type"] = "dls_zetasizer"


groups={}
for name in ["housing","lid","cell","button"]:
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





g,d,c="housing","lid","cell"
X,Y=.055,-.088
S=-.031
silver=make_material("silver",(.766,.782,.803),metallic=.50,roughness=.46)
white=make_material("upper_shell",(.977,.975,.971),roughness=.46)
poly=make_material("polystyrene",(.76,.86,.94),roughness=.19,alpha=.28)
poly.surface_render_method="BLENDED"
poly.diffuse_color=(*poly.diffuse_color[:3],.28)
panel=make_material("panel",(.187,.192,.23),roughness=.41)
green=make_material("indicator",(.061,.656,.399),emission_srgb=(.046,.44,.252),emission_strength=.67)
red=make_material("badge",(.746,.179,.182),roughness=.43)


def ramp(value,lo,hi):
    t=max(0,min(1,(value-lo)/(hi-lo)))
    return t*t*(3-2*t)


def body_surface(upper):
    """Rounded footprint, stepped white shoulder and offset open cell bay."""
    xs=sorted(set([i*.005 for i in range(-31,32)]+[-.161,.161,-.16,.16,-.158,.158,-.132,.132]))
    ys=sorted(set([i*.005 for i in range(-55,56)]+[-.2825,.28179,-.281,.281,-.279,.279]))
    verts=[]
    polys=[]
    indices={}

    def idx(i,j,top):
        key=(i,j,top)
        if key not in indices:
            x,y=xs[i],ys[j]
            u,v=max(0,abs(x)-.12),max(0,abs(y)-.2415)
            if u and v:
                k=max(u,v)/math.hypot(u,v)
                x=math.copysign(.12+u*k,x)
                y=math.copysign(.2415+v*k,y)
            if upper:
                slope=ramp(y,-.204,-.095)
                left=1-ramp(x,-.044,-.012)
                back=ramp(y,.090,.189)
                z=.017+.1055*(back+(1-back)*left*slope)
                z-=.028*(1-ramp(y,-.281,-.227))
                z-=.005*ramp(x,.130,.160)*slope*(1-back)
                if not top:z=-.014
            else:
                z=-.014 if top else -.1225+.021*max(
                    (1-ramp(abs(x),.064,.08))*(1-ramp(abs(y)*-1,-.255,-.24)),
                    (1-ramp(abs(y),.168,.192))*ramp(abs(x),.135,.154))
            indices[key]=len(verts)
            verts.append((x,y,z))
        return indices[key]

    def filled(i,j):
        if not (0<=i<len(xs)-1 and 0<=j<len(ys)-1):
            return False
        return not (upper and -.010<=xs[i]<.120 and -.165<=ys[j]<.06)

    for i in range(len(xs)-1):
        for j in range(len(ys)-1):
            if not filled(i,j):
                continue
            loop=[(i,j),(i+1,j),(i+1,j+1),(i,j+1)]
            hi=[idx(x,y,True) for x,y in loop]
            lo=[idx(x,y,False) for x,y in loop]
            polys.extend([hi,lo[::-1]])
            for k,(dx,dy) in enumerate(((0,-1),(1,0),(0,1),(-1,0))):
                if not filled(i+dx,j+dy):
                    l=(k+1)%4
                    polys.append([lo[k],lo[l],hi[l],hi[k]])
    mesh=bpy.data.meshes.new("shell")
    mesh.from_pydata(verts,[],polys)
    mesh.update()
    obj=bpy.data.objects.new("spine",mesh)
    scene.collection.objects.link(obj)
    _register_part(obj,"offset_shoulder" if upper else "skirt",white if upper else silver,g)
    add_bevel_and_wn(obj,.0012,3)


body_surface(False)
body_surface(True)
# The cell seat extends below the exterior seam. Open through the metal skirt.
lower=parts[g][0]
cutter=box("cutter",(.13,.225,.040),(X,-.0525,-.011),panel,0,group=g)
cut=lower.modifiers.new("well","BOOLEAN")
cut.operation='DIFFERENCE'
cut.object=cutter
bpy.context.view_layer.objects.active=lower
for mod in list(lower.modifiers)[:-1]:
    bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.ops.object.modifier_apply(modifier=cut.name)
parts[g].remove(cutter)
bpy.data.objects.remove(cutter,do_unlink=True)
# Exterior boundaries only. Shoulder and corner radii remain visual estimates.
contacts[g].extend([make_cbox("base",-.161,.161,-.2825,.2825,-.1225,S-.002),
    make_cbox("left",-.161,-.01,-.165,.06,S,.017),
    make_cbox("right",.12,.161,-.165,.06,S,.017),
    make_cbox("nose",-.161,.161,-.2825,-.165,S,.017),
    make_cbox("rear",-.161,.161,.06,.28179,S,.017),
    make_cbox("shoulder",-.161,-.035,-.134,.2825,.017,.1225),
    make_cbox("back",-.035,.161,.167,.28179,.017,.1225)])
label("mark","Malvern",(0,-.2827,-.057),.012,black,group=g)
label("manufacturer","PANALYTICAL",(0,-.2827,-.067),.005,black,group=g)
for sign in (-1,1):
    for y in (-.178,0,.178):
        cyl("fastener",.0033,.0006,(sign*.1606,y,-.084),steel,18,.0002,(0,math.pi/2,0),group=g)
# Recessed basin and square opening. No collision plate across the cell path.
for name,x0,x1,y0,y1 in [
        ("left_bank",-.010,X-.007,-.165,.06),("right_bank",X+.007,.120,-.165,.06),
        ("fore_bank",X-.007,X+.007,-.165,Y-.007),("aft_bank",X-.007,X+.007,Y+.007,.06)]:
    shell(g,name,(x0,y0,S),(x1,y1,-.003),panel,.0004)
shell(g,"cell_floor",(X-.007,Y-.007,S-.002),(X+.007,Y+.007,S),black,.0001)
for i in [-1,1]:
    x=X+i*.010
    y=Y+i*.010
    shell(g,"clamp_side",(x-.003,Y-.013,-.003),(x+.003,Y+.013,.004),steel,.0004)
    shell(g,"clamp_end",(X-.007,y-.003,-.003),(X+.007,y+.003,.004),dark,.0003)
    x=X+i*.060
    shell(g,"rim",(x-.004,-.155,-.003),(x+.004,.059,.018),dark,.001)
shell(g,"latch_panel",(-.01,-.197,.010),(.12,-.128,.019),panel,.002)
for side,x0,x1,y0,y1 in [('left',-.009,.019,-.195,-.158),('right',.091,.119,-.195,-.158),
                         ('front',.019,.091,-.195,-.188),('rear',.019,.091,-.165,-.158)]:
    shell(g,"latch_"+side,(x0,y0,.018),(x1,y1,.024),panel,.0006)
shell("button","access_cap",(.020,-.185,.024),(.090,-.166,.027),stone,.003)
shell(g,"status_light",(.022,-.194,.024),(.088,-.191,.025),green,.0004,False)
for x,y in [(.055,-.023),(.055,.017)]:
    box("storage",(.037,.032,.007),(x,y,.0005),black,.003,group=g)
    box("insert",(.027,.023,.010),(x,y,.007),dark,.002,group=g)
    contacts[g].append(make_cbox("storage",x-.0185,x+.0185,y-.016,y+.016,-.003,.012))
box("tubing_channel",(.049,.006,.003),(.135,-.04,.016),panel,.0007,group=g)
# Front switch releases a rear hinge. The status bar is not a second button.
shell(d,"access_lid",(-.0005,-.156,.019),(.1105,.056,.028),panel,.0024)
for x in [.012,.098]:
    cyl("pivot",.006,.023,(x,.056,.025),dark,36,.0004,(0,math.pi/2,0),group=d)
shell(d,"inset",(.023,-.053,.017),(.087,.038,.019),stone,.0008,False)
box("fill_guide",(.003,.033,.0005),(.055,-.022,.0167),black,.0001,group=d)
for i in [-1,1]:
    label("level_mark","15mm" if i==1 else "10mm",(.075,-.022+i*.009,.0166),
          .0045,panel,(math.pi,0,0),.00009,group=d)
    box("fill_tick",(.014,.001,.0005),(.055,-.022+i*.009,.0167),black,.0001,group=d)
box("product_badge",(.067,.021,.0004),(.055,-.132,.0281),stone,.00015,group=d)
box("red_label",(.019,.021,.0004),(.079,-.132,.0282),red,.00012,group=d)
label("name","Zetasizer",(.045,-.132,.0285),.008,panel,(0,0,0),.0001,group=d)
label("type","ULTRA",(.079,-.132,.0286),.004,white,(0,0,0),.0001,group=d)

# Nominal DTS0012 square cell. Use the cell bottom as the local origin.
HINGES[c]=(X,Y,S)
groups[c].location=HINGES[c]
shell(c,"bottom",(X-.006,Y-.006,S),(X+.006,Y+.006,S+.001),poly,.0001,False)
for i in [-1,1]:
    x=X+i*.0055
    y=Y+i*.0055
    shell(c,"wall_x",(x-.0005,Y-.006,S+.001),(x+.0005,Y+.006,S+.045),poly,.0001,False)
    shell(c,"wall_y",(X-.005,y-.0005,S+.001),(X+.005,y+.0005,S+.045),poly,.0001,False)
contacts[c].append(make_cbox("cuvette",-.006,.006,-.006,.006,0,.045))
# 8. EXPORT COMPACT GLB + NORMALIZED Z-UP MUJOCO OBJs + ARTICULATION.JSON
# ===========================================================================
bpy.context.view_layer.update()

# 8A. Export compact GLB of instrument only (CLOSED pose, before studio floor/lights!)
bpy.ops.object.select_all(action="DESELECT")
for obj in scene.objects:
    obj.select_set(True)
glb_path = GEOM_DIR / "malvern_zetasizer_ultra.glb"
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
        lines = [f"# Malvern Panalytical Zetasizer Ultra {prefix} submesh ({mname}: {len(b['verts'])} verts, {len(b['faces'])} tris)"]
        for vx, vy, vz in b["verts"]:
            lines.append(f"v {vx:.6f} {vy:.6f} {vz:.6f}")
        for f0, f1, f2 in b["faces"]:
            lines.append(f"f {f0} {f1} {f2}")
        fpath.write_text("\n".join(lines) + "\n", encoding="utf-8")

        meta = MAT_META.get(mname, {"rgba": [0.22, 0.24, 0.28, 1.0], "specular": 0.45, "shininess": 0.55})
        submeshes.append({
            "obj": f"dls_zetasizer/{fn}",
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



def export_loading_model():
    """Passive catch surrogate for the observed press-to-open, push-to-lock sequence."""
    def vec(values):
        return " ".join(f"{x:.10g}" for x in values)

    model=ET.Element("mujoco",model="zetasizer_ultra_loading")
    ET.SubElement(model,"compiler",angle="radian",autolimits="true")
    ET.SubElement(model,"option",timestep=".0001",integrator="implicitfast")
    assets=ET.SubElement(model,"asset")
    world=ET.SubElement(model,"worldbody")
    base=ET.SubElement(world,"body",name="zetasizer")
    sensors=ET.SubElement(model,"sensor")

    def parts_for(parent,group):
        for part in submeshes[group]:
            obj=Path(part["obj"])
            ET.SubElement(assets,"mesh",name=obj.stem,file=obj.name,inertia="shell")
            ET.SubElement(parent,"geom",type="mesh",mesh=obj.stem,rgba=vec(part["rgba"]),
                          group="2",mass="0",contype="0",conaffinity="0")
        for i,item in enumerate(contacts[group]):
            name=item["name"]
            if name in ("clamp_side","clamp_end","rim","storage"):
                name+=f"_{i}"
            ET.SubElement(parent,"geom",name=name,type="box",pos=vec(item["pos"]),
                          size=vec(item["half_size"]),group="3",rgba="0 0 0 0",
                          solref=".0007 1",solimp=".999 .9999 .00001")

    def site(body,name,pos):
        ET.SubElement(body,"site",name=name,pos=vec(pos),size=".001",group="4",rgba="0 0 0 0")

    parts_for(base,g)
    site(base,"cell_seat",(X,Y,S))
    site(base,"cell_mouth",(X,Y,.004))
    # Two contact pins represent the catch only. Neither pin is an asserted
    # production part. Button travel moves the stop clear of the lid edge.
    for group,joint,axis,limit,k,rest,damping,mass,com,inertia,pin in [
        (d,"lid_angle","-1 0 0",math.radians(98),.06,2.2,.017,.075,
         (0,-.106,-.0015),(.000282,.000078,.000358),(-.023,-.21265,.001)),
        ("button","access","1 0 0",.08,.15,-.04,.0014,.006,
         (0,-.018,.0155),(.00000019,.00000246,.00000263),(-.023,0,.01716))]:
        body=ET.SubElement(base,"body",name=group,pos=vec(HINGES[group]))
        ET.SubElement(body,"joint",name=joint,type="hinge",axis=axis,range=vec((0,limit)),
                      limited="true",stiffness=str(k),springref=str(rest),damping=str(damping),
                      solreflimit=".0007 1",solimplimit=".999 .9999 .00001")
        ET.SubElement(body,"inertial",mass=str(mass),pos=vec(com),diaginertia=vec(inertia))
        parts_for(body,group)
        ET.SubElement(body,"geom",name=group+"_catch",type="sphere",pos=vec(pin),size=".0007",
                      group="3",rgba="0 0 0 0",friction=".08 .00001 .000001",
                      solref=".0005 1",solimp=".999 .9999 .00001")
        ET.SubElement(sensors,"jointpos",name=joint+"_rad",joint=joint)
        if group==d:
            site(body,"close_surface",(0,-.185,.003))
        else:
            site(body,"ACCESS",(0,-.018,.017))
    # The empty instrument can accept an external cell. A separate fixture
    # XML adds one free, open-top cuvette above the entire lid sweep.
    def write(name):
        ET.indent(model)
        ET.ElementTree(model).write(HUB_EXPORT_DIR/name,encoding="utf-8",xml_declaration=True)

    write("dls_zetasizer.xml")
    cell=ET.SubElement(world,"body",name="DTS0012",pos=vec((X,Y,.26)))
    ET.SubElement(cell,"freejoint",name="cell_free")
    ET.SubElement(cell,"inertial",mass=".00218",pos="0 0 .02145",
                  diaginertia="4.36e-7 4.36e-7 8.68e-8")
    parts_for(cell,c)
    site(cell,"cell_bottom",(0,0,0))
    site(cell,"cell_grasp",(0,0,.040))
    write("loading_with_cell.xml")

    # The scene's object frame is the envelope center, not the seat datum.
    kind="malvern_dts0012"
    folder=HUB_EXPORT_DIR.parent/"labware"/kind
    folder.mkdir(parents=True,exist_ok=True)
    height=.045
    meshes,_,_=_export_group_objs(parts[c],"cell",Vector((X,Y,S+height/2)),1.,folder)
    for part in meshes:
        part["obj"]=f"labware/{kind}/"+Path(part["obj"]).name
    inertia=cell.find("inertial")
    asset=dict(schema="sciencegym.labware_asset.v1",kind=kind,parent_kind="optical_cuvette",
               commercial_model="Malvern Panalytical DTS0012",
               manual_source="assets/malvern_zetasizer_ultra_v1/equipment_research.json",
               real_dimensions_m=[.012,.012,height],submeshes=meshes,
               inertial_local=dict(mass=float(inertia.get("mass")),pos=[0,0,.02145-height/2],
                                   diaginertia=list(map(float,inertia.get("diaginertia").split()))),
               collision_geoms_local=[dict(type="box",pos=[0,0,0],size=contacts[c][0]["half_size"])],
               sites_local_m=dict(cell_bottom=[0,0,-height/2],cell_grasp=[0,0,.040-height/2]),
               solref=[.0007,1],solimp=[.999,.9999,.00001],timestep_s=.0001)
    (folder/"asset.json").write_text(json.dumps(asset,indent=2)+"\n",encoding="utf8")
    return dict(mjcf="dls_zetasizer.xml",loading_fixture_mjcf="loading_with_cell.xml",
                passive=True,lid_joint="lid_angle",lid_sites=["close_surface"],
                controls={"ACCESS":dict(press_joint="access",cap_site="ACCESS",
                                        estimated_stroke_m=.00149,estimated_angle_rad=.08)},
                sample_port_local_m=[X,Y,S],support_site="cell_seat",entry_site="cell_mouth",
                insertion_axis=[0,0,-1],seat_width_m=.014,seat_depth_m=.035,
                accessory="DTS0012 nominal exterior collision envelope, empty",
                mechanism="Estimated passive catch and opening spring. Press ACCESS to open, push lid to re-engage.")


contract={
    "schema":"sciencegym.articulated_instrument.v1","device_type":"dls_zetasizer",
    "commercial_model":ROOT_OBJ["commercial_model"],
    "real_dimensions_m":[.322,.565,.245],
    "dimension_scope":"Zetasizer Ultra, closed, MRK2351-01 p.19 and MAN0593-06-EN Table 3.3.",
    "dimension_status":"official_envelope_only",
    "estimated_features":"Profile, controls, storage, seat depth, hole width, hinge and cuvette height",
    "manual_source":"assets/malvern_zetasizer_ultra_v1/equipment_research.json",
    "submeshes_by_group":submeshes,"collision_boxes_by_group_local":contacts,
    "hinge":{"origin_m":HINGES[d],"axis":[-1,0,0],"open_rad":math.radians(98)},
    "button_surface_m":[X,-.1755,.027],"button_normal":[0,0,1],
    "cell_seat_m":[X,Y,S],"test_cell_m":[.012,.012,.045],
    "bottom_z_local_m":Z_BOTTOM,"operation_model":export_loading_model(),
    "registration_status":"isolated_passive_loading_model"}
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
    scene.render.filepath=str(EVIDENCE_DIR / ("malvern_zetasizer_ultra_"+name+".png"))
    bpy.ops.render.render(write_still=True)





fl_obj.hide_render=True
scene.render.film_transparent=True
render("front",(2,-2.4,1.83),(0,0,0),.79)
fl_obj.hide_render=False
scene.render.film_transparent=False
render("closed",(2,-2.4,2.6),(0,0,0),.8)
bpy.ops.wm.save_as_mainfile(filepath=str(GEOM_DIR/"malvern_zetasizer_ultra.blend"),compress=True)
groups[d].rotation_euler.x=-contract["hinge"]["open_rad"]
render("open",(2,-2.3,1.8),(0,0,.044),.812)
render("cell",(.56,-1.22,1.52),(.06,-.073,.039),.475)
