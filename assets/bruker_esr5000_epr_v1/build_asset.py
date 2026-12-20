"""Magnettech ESR5000 fitted with the E8000140 standards holder.
Coordinates are metres, with +Y along the front insertion axis.
"""
from __future__ import annotations

import json
import os
import math
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Vector

ASSET_ROOT = Path(__file__).resolve().parent
DEFAULT_BUILD_ROOT = ASSET_ROOT.parents[1].parent / "ScienceGym_hub" / "asset_builds"
OUTPUT_ROOT = Path(os.environ.get("SCIENCEGYM_ASSET_BUILD_ROOT", DEFAULT_BUILD_ROOT)) / ASSET_ROOT.name
GEOM_DIR = OUTPUT_ROOT / "geometry"
EVIDENCE_DIR = OUTPUT_ROOT / "evidence"
DEVICE = "epr_spectrometer"
MUJOCO_DIR = OUTPUT_ROOT / "lab_meshes_extracted" / DEVICE
for d in (GEOM_DIR, EVIDENCE_DIR, MUJOCO_DIR):
    d.mkdir(parents=True, exist_ok=True)

MODEL = "Bruker Magnettech ESR5000 with E8000140 front holder for standards"
SIZE = (.397, .262, .192)
Z_BOT = -.096
PORT_Y = -.148
TOP_Y = -.00525
STOP = .14275
LENGTH = .165
CLEAR_RADIUS = .00170

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
bpy.context.preferences.filepaths.save_version = 0
scene.unit_settings.system = "METRIC"
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 10
scene.cycles.use_adaptive_sampling = True
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.cycles.max_bounces = 8
scene.render.resolution_x = 960
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
for vt in ("AgX", "Filmic"):
    try:
        scene.view_settings.view_transform = vt
        break
    except Exception:
        pass
try:
    scene.view_settings.look = "AgX - Medium High Contrast" if scene.view_settings.view_transform == "AgX" else "Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = -2.0
bpy.context.preferences.filepaths.save_version = 0

world = bpy.data.worlds.new("StudioWorldESR5000")
scene.world = world
if world.node_tree is None:
    world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
bg.inputs[0].default_value = (0.78, 0.82, 0.87, 1.0)
bg.inputs[1].default_value = 0.65

# ---------------------------------------------------------------------------
# Materials
# ---------------------------------------------------------------------------
MATERIAL_SPECS: dict[str, dict] = {}


def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def make_material(name, srgb, metallic=0.0, roughness=0.35, coat=0.0, alpha=1.0,
                  emission=None, emission_strength=0.0, noise=0.0, noise_scale=300.0):
    mat = bpy.data.materials.new(name=name)
    lin = tuple(srgb_to_linear(c) for c in srgb)
    mat.diffuse_color = (*lin, alpha)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = (*lin, 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Alpha"].default_value = alpha
    if coat > 0 and "Coat Weight" in bsdf.inputs:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.08
    if emission is not None and emission_strength > 0:
        bsdf.inputs["Emission Color"].default_value = (*[srgb_to_linear(c) for c in emission], 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    if noise > 0:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = noise_scale
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = noise
        bump.inputs["Distance"].default_value = 0.0001
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
        nt.links.new(nz.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    MATERIAL_SPECS[name] = {
        "rgba": [round(float(c), 4) for c in (*srgb, alpha)],
        "specular": round(min(0.94, 0.24 + 0.56 * metallic + 0.18 * (1.0 - roughness)), 3),
        "shininess": round(min(0.95, max(0.16, 1.0 - roughness)), 3),
    }
    return mat


M_WHITE = make_material("esr_housing_white", (0.915, 0.925, 0.935), roughness=0.38, coat=0.15, noise=0.012, noise_scale=420)
M_ANTH = make_material("esr_anthracite_fascia", (0.135, 0.145, 0.165), metallic=0.05, roughness=0.42, coat=0.1, noise=0.015)
M_BLUE = make_material("bruker_blue_accent", (0.0, 0.30, 0.60), metallic=0.1, roughness=0.3, coat=0.3)

M_CHROME = make_material("polished_chrome_collet", (0.93, 0.94, 0.96), metallic=0.96, roughness=0.08)
M_PTFE = make_material("ptfe_tube_guide", (0.95, 0.955, 0.96), roughness=0.3)
M_BLACK = make_material("recess_black", (0.02, 0.022, 0.026), roughness=0.75)

M_RUBBER = make_material("rubber_feet", (0.05, 0.05, 0.055), roughness=0.85)

ROOT = bpy.data.objects.new("BRUKER_MAGNETTECH_ESR5000", None)
scene.collection.objects.link(ROOT)
STATIC = bpy.data.objects.new("STATIC_ASSEMBLY", None)
scene.collection.objects.link(STATIC)
STATIC.parent = ROOT

def _link(obj, parent, loc=(0, 0, 0), rot=(0, 0, 0)):
    scene.collection.objects.link(obj)
    obj.location = Vector(loc)
    obj.rotation_euler = Euler(rot, "XYZ")
    if parent is not None:
        obj.parent = parent
    return obj


def _finish(obj, mat, bevel=0.0, segs=2, smooth=True, angle=32.0):
    obj.data.materials.append(mat)
    if smooth:
        for p in obj.data.polygons:
            p.use_smooth = True
    if bevel > 0:
        b = obj.modifiers.new("Bevel", "BEVEL")
        b.width = bevel
        b.segments = segs
        b.limit_method = "ANGLE"
        b.angle_limit = math.radians(angle)
        obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
    return obj


def box(name, x0, x1, y0, y1, z0, z1, mat, parent=STATIC, bevel=0.0008, segs=2):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((x1 - x0, y1 - y0, z1 - z0)), verts=bm.verts)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent, (0.5 * (x0 + x1), 0.5 * (y0 + y1), 0.5 * (z0 + z1)))
    return _finish(obj, mat, bevel, segs, smooth=bevel > 0)


def frame_plate(name, x0, x1, y0, y1, hx0, hx1, hy0, hy1, z0, z1, mat, parent=STATIC, bevel=0.002):
    """Rectangular plate with a rectangular through-hole (no booleans)."""
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    outer = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    inner = [(hx0, hy0), (hx1, hy0), (hx1, hy1), (hx0, hy1)]
    ob = [bm.verts.new((x, y, z0)) for x, y in outer]
    ot = [bm.verts.new((x, y, z1)) for x, y in outer]
    ib = [bm.verts.new((x, y, z0)) for x, y in inner]
    it = [bm.verts.new((x, y, z1)) for x, y in inner]
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((ob[i], ob[j], ot[j], ot[i]))      # outer wall
        bm.faces.new((it[i], it[j], ib[j], ib[i]))      # inner wall
        bm.faces.new((ot[i], ot[j], it[j], it[i]))      # top
        bm.faces.new((ib[i], ib[j], ob[j], ob[i]))      # bottom
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent)
    return _finish(obj, mat, bevel, 2, smooth=bevel > 0)


def cyl(name, r, depth, loc, mat, parent=STATIC, rot=(0, 0, 0), segs=32, bevel=0.0003):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segs, radius1=r, radius2=r, depth=depth)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent, loc, rot)
    return _finish(obj, mat, bevel, 2, smooth=True)


def ring(name, r_in, r_out, depth, loc, mat, parent=STATIC, rot=(0, 0, 0), segs=48, bevel=0.0002):
    me = bpy.data.meshes.new(name)
    bm = bmesh.new()
    hz = depth * 0.5
    vb_i, vb_o, vt_i, vt_o = [], [], [], []
    for i in range(segs):
        a = 2 * math.pi * i / segs
        c, s = math.cos(a), math.sin(a)
        vb_i.append(bm.verts.new((r_in * c, r_in * s, -hz)))
        vb_o.append(bm.verts.new((r_out * c, r_out * s, -hz)))
        vt_i.append(bm.verts.new((r_in * c, r_in * s, hz)))
        vt_o.append(bm.verts.new((r_out * c, r_out * s, hz)))
    for i in range(segs):
        j = (i + 1) % segs
        bm.faces.new((vb_o[i], vb_o[j], vt_o[j], vt_o[i]))
        bm.faces.new((vt_i[i], vt_i[j], vb_i[j], vb_i[i]))
        bm.faces.new((vt_o[i], vt_o[j], vt_i[j], vt_i[i]))
        bm.faces.new((vb_i[i], vb_i[j], vb_o[j], vb_o[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    obj = _link(bpy.data.objects.new(name, me), parent, loc, rot)
    return _finish(obj, mat, bevel, 2, smooth=True)


def text(name, body, size, loc, rot, mat, parent=STATIC, extrude=0.00015, align="CENTER"):
    cu = bpy.data.curves.new(name, "FONT")
    cu.body = body
    cu.size = size
    cu.extrude = extrude
    cu.align_x = align
    cu.align_y = "CENTER"
    cu.resolution_u = 3
    tmp = bpy.data.objects.new(name + "_crv", cu)
    scene.collection.objects.link(tmp)
    bpy.context.view_layer.update()
    me = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp, do_unlink=True)
    obj = _link(bpy.data.objects.new(name, me), parent, loc, rot)
    obj.data.materials.clear()
    return _finish(obj, mat, 0.0, smooth=False)


FRONT_ROT = (math.pi / 2, 0.0, 0.0)          # text facing -Y


# Two white front cheeks with a shallow faceted centre, grey roof and side grilles.
silver=make_material("satin_steel",(.69,.70,.73),metallic=.67,roughness=.38)
grille=make_material("vent",(.34,.36,.39),metallic=.25)
red=make_material("red",(.79,.12,.13))
glass=make_material("quartz",(.8,.86,.92),alpha=.32)
glass.surface_render_method="BLENDED"
box("plinth",-.1985,.1985,-.131,.131,-.096,-.084,M_ANTH,bevel=.0018)
box("lower_panel",-.196,.196,-.122,.13,-.084,-.018,M_WHITE,bevel=.003)
box("back",-.196,.196,.07,.13,-.02,.095,M_WHITE,bevel=.003)
box("front_upper",-.051,.051,-.122,-.095,.018,.083,M_WHITE,bevel=.002)
face=frame_plate("front",-.052,.052,-.084,.083,-.013,.013,-.013,.013,
                 .122,.126,M_WHITE,bevel=.0008)
face.rotation_euler.x=math.pi/2
frame_plate("central_deck",-.051,.051,-.099,.074,-.013,.013,TOP_Y-.013,TOP_Y+.013,
            .078,.083,silver,bevel=.0005)
for sign in (-1,1):
    def side(a,b):
        return sorted([sign*a,sign*b])
    box("side_wall",*side(.018,.197),-.123,.124,-.084,.080,M_WHITE,bevel=.0025)
    box("cheek",*side(.050,.1985),-.131,-.099,-.084,.096,M_WHITE,bevel=.003)
    box("deck",*side(.051,.195),-.098,.103,.078,.094,silver,bevel=.0012)
    # Shallow bevel into the centre plate.
    ramp=box("slope",*side(.036,.071),-.098,.074,.078,.087,silver,bevel=.001)
    ramp.rotation_euler.y=-sign*math.radians(21)
    box("side_grille",*side(.1968,.198),-.093,.092,-.084,.069,M_BLACK,bevel=.001)
    for i in range(16):
        z=-.084+.0099*i
        box("slat",*side(.1965,.1985),-.095,.094,z,z+.004,silver,bevel=.001)
    for y in (-.031,.0205):
        cyl("top_fastener",.006,.002,(sign*.037,y,.084),M_ANTH)
        box("slot",sign*.037-.004,sign*.037+.004,y-.0006,y+.0006,.0849,.0851,M_BLACK)
    box("rear_grille",*side(.113,.179),.130,.131,-.072,.074,grille,bevel=0)
    for i in range(14):
        z=-.068+.010*i
        box("rear_slot",*side(.117,.175),.1309,.131,z,z+.004,M_BLACK,bevel=0)
text("brand","BRUKER",.011,(.164,-.13115,.064),FRONT_ROT,M_BLACK)
for sign in (-1,1):
    ellipse=ring("brand_loop",.0094,.010,.0002,(.164,-.13115,.064),M_BLUE,
                 rot=(math.pi/2,sign*.64,0),bevel=0)
    ellipse.scale=(1.8,.55,1)
text("model","Magnettech",.012,(.163,-.1312,-.003),(math.pi/2,-math.pi/2,0),grille)
text("model_id","ESR5000",.004,(.171,-.1312,-.020),(math.pi/2,-math.pi/2,0),grille)
box("badge",.160,.166,-.1313,-.131,-.05,-.044,red,bevel=0)

# Standard holder stays on the top deck. No hinged cover or operator panel.
ring("flange",.0022,.020,.003,(0,TOP_Y,.0845),silver)
ring("counter_nut",.0048,.014,.010,(0,TOP_Y,.091),silver)
ring("top_guide",.0022,.0048,.009,(0,TOP_Y,.0905),M_PTFE)
for i in range(3):
    a=math.tau*i/3
    cyl("screw",.0015,.001,(.017*math.cos(a),TOP_Y+.017*math.sin(a),.0864),M_CHROME)

# E8000140 installed in place of the front cowl, Fig. 4.109.
ring("mount",.010,.020,.004,(0,-.128,0),M_ANTH,rot=FRONT_ROT)
ring("standard_holder",.009,.014,.041,(0,-.126,0),silver,rot=FRONT_ROT)
ring("insert",CLEAR_RADIUS,.009,.064,(0,PORT_Y+.032,0),M_BLACK,rot=FRONT_ROT)
cyl("clamp_stem",.0025,.006,(0,-.136,.016),silver)
cyl("clamp_head",.0075,.003,(0,-.136,.020),silver)

# Removable standard. Local +Z is the axis into the holder.
TUBE=bpy.data.objects.new("STANDARD_3MM",None)
scene.collection.objects.link(TUBE)
TUBE.parent=ROOT
TUBE.location=(0,PORT_Y,0)
TUBE.rotation_euler=(-math.pi/2,0,0)
cyl("glass_tube",.0015,LENGTH,(0,0,STOP-LENGTH/2),glass,parent=TUBE,segs=48,bevel=.00025)
cyl("marker",.0010,.018,(0,0,STOP-.013),M_PTFE,parent=TUBE,bevel=0)
ring("stop",.0015,.005,.005,(0,0,-.0025),M_BLACK,parent=TUBE,bevel=.00025)
ring("red_grip",.0015,.003,.017,(0,0,-.0135),red,parent=TUBE)

def subtree(root_obj):
    out = []
    for o in scene.objects:
        p = o.parent
        while p is not None:
            if p == root_obj:
                out.append(o)
                break
            p = p.parent
    return out

bpy.context.view_layer.update()
bpy.ops.object.select_all(action="DESELECT")
for o in [ROOT, STATIC] + subtree(ROOT):
    o.select_set(True)
glb_path = GEOM_DIR / "bruker_esr5000_epr.glb"
bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", use_selection=True,
                          export_apply=True, export_extras=True, export_yup=True)
glb_kb = glb_path.stat().st_size / 1024
print(f"[EXPORT] GLB {glb_path} {glb_kb:.1f} KB")

def export_objs(sub_root, prefix, origin_shift):
    dg = bpy.context.evaluated_depsgraph_get()
    inv_root = ROOT.matrix_world.inverted()
    buckets: dict[str, dict] = {}
    for obj in subtree(sub_root):
        if obj.type != "MESH":
            continue
        ev = obj.evaluated_get(dg)
        me = ev.to_mesh()
        if me is None or not len(me.vertices):
            ev.to_mesh_clear()
            continue
        me.calc_loop_triangles()
        lm = inv_root @ ev.matrix_world
        nm = lm.to_3x3().inverted_safe().transposed()
        vs = [((lm @ v.co) - origin_shift) for v in me.vertices]
        mats = me.materials
        for tri in me.loop_triangles:
            v0, v1, v2 = (vs[i] for i in tri.vertices)
            cr = (v1 - v0).cross(v2 - v0)
            if cr.length < 1e-14:
                continue
            mi = tri.material_index
            mname = mats[mi].name if mats and mi < len(mats) and mats[mi] else "esr_housing_white"
            b = buckets.setdefault(mname, {"v": [], "n": [], "map": {}, "f": []})
            fn = cr.normalized()
            smooth = me.polygons[tri.polygon_index].use_smooth
            idx = []
            for k, vi in enumerate(tri.vertices):
                p = vs[vi]
                if smooth:
                    n = nm @ Vector(me.corner_normals[tri.loops[k]].vector) if hasattr(me, "corner_normals") else nm @ me.vertices[vi].normal
                    n = n.normalized() if n.length > 1e-9 else fn
                else:
                    n = fn
                key = (round(p.x, 6), round(p.y, 6), round(p.z, 6), round(n.x, 3), round(n.y, 3), round(n.z, 3))
                j = b["map"].get(key)
                if j is None:
                    b["v"].append((p.x, p.y, p.z)); b["n"].append((n.x, n.y, n.z))
                    j = len(b["v"]); b["map"][key] = j
                idx.append(j)
            b["f"].append(idx)
        ev.to_mesh_clear()
    for old in MUJOCO_DIR.glob(f"{prefix}_m*.obj"):
        old.unlink()
    entries, bmin, bmax = [], np.full(3, 1e9), np.full(3, -1e9)
    for i, mname in enumerate(sorted(buckets)):
        b = buckets[mname]
        fn_ = f"{prefix}_m{i:02d}.obj"
        V = np.array(b["v"])
        bmin, bmax = np.minimum(bmin, V.min(0)), np.maximum(bmax, V.max(0))
        lines = [f"# Bruker Magnettech ESR5000 metric Z-up {prefix} submesh ({mname})", f"o {prefix}_m{i:02d}"]
        lines += [f"v {x:.6f} {y:.6f} {z:.6f}" for x, y, z in b["v"]]
        lines += [f"vn {x:.5f} {y:.5f} {z:.5f}" for x, y, z in b["n"]]
        lines += [f"f {a}//{a} {c}//{c} {d}//{d}" for a, c, d in b["f"]]
        (MUJOCO_DIR / fn_).write_text("\n".join(lines) + "\n", encoding="utf-8")
        spec = MATERIAL_SPECS.get(mname, {"rgba": [0.9, 0.9, 0.9, 1.0], "specular": 0.4, "shininess": 0.6})
        entries.append({"obj": f"{DEVICE}/{fn_}", "material": mname, **spec, "tris": len(b["f"])})
    return entries, bmin, bmax




static_subs, lo, hi = export_objs(STATIC, "static", Vector((0, 0, 0)))
tube_subs, _, _ = export_objs(TUBE, "standard", Vector((0, PORT_Y, 0)))


def export_operation():
    def vec(v):
        return " ".join(f"{x:.10g}" for x in v)

    root=ET.Element("mujoco",model="esr5000_e8000140")
    ET.SubElement(root,"option",timestep=".0001",integrator="implicitfast")
    assets=ET.SubElement(root,"asset")
    world=ET.SubElement(root,"worldbody")
    base=ET.SubElement(world,"body",name="spectrometer")
    tube=ET.SubElement(world,"body",name="reference_tube",pos=vec((0,PORT_Y,0)))
    ET.SubElement(tube,"freejoint",name="tube_free")
    ET.SubElement(tube,"inertial",mass=".0025",pos="0 .041 0",diaginertia=".000007 .000000009 .000007")
    for body,entries in ((base,static_subs),(tube,tube_subs)):
        for item in entries:
            path=Path(item["obj"])
            ET.SubElement(assets,"mesh",name=path.stem,file=path.name,inertia="shell")
            ET.SubElement(body,"geom",type="mesh",mesh=path.stem,rgba=vec(item["rgba"]),
                          group="2",contype="0",conaffinity="0",mass="0")

    def contact(body,name,pos,size,kind="box",quat=(1,0,0,0)):
        ET.SubElement(body,"geom",name=name,type=kind,pos=vec(pos),size=vec(size),
                      quat=vec(quat),group="3",rgba="0 0 0 0",solref=".0006 1",
                      solimp=".999 .9999 .00001",friction=".35 .001 .00001")

    def shell(name,lo,hi):
        a,b=np.array(lo),np.array(hi)
        contact(base,name,(a+b)/2,(b-a)/2)

    # Leave the two axial entries unobstructed. Both open into the same
    # instrument and cannot be used simultaneously with the standard seated.
    for sign in (-1,1):
        contact(base,f"cheek_{sign}",(.12475*sign,0,0),(.07375,.131,.096))
        contact(base,f"centre_{sign}",(.0345*sign,.0025,-.0065),(.0165,.1285,.0895))
        for y in (-.031,.0205):
            contact(base,f"fastener_{sign}_{y}",(.037*sign,y,.084),(.006,.001),"cylinder")
    shell("lower",(-.051,-.126,-.096),(.051,.131,-.018))
    shell("rear",(-.051,.07,-.018),(.051,.131,.095))
    shell("upper_front",(-.018,-.126,.018),(.018,TOP_Y-.013,.083))
    shell("upper_rear",(-.018,TOP_Y+.013,.018),(.018,.07,.083))
    for sign in (-1,1):
        contact(base,f"deck_{sign}",(sign*.0155,TOP_Y,.0505),(.0025,.013,.0325))

    def guide(name,inner,outer,low,high,front):
        # Tangent faces preserve a true opening. Keep the front axis along +Y.
        for i in range(20):
            a=i*math.tau/20
            u,v=math.cos(a)*(inner+outer)/2,math.sin(a)*(inner+outer)/2
            half=(outer-inner)/2
            width=outer*math.tan(math.pi/20)
            mid,span=(low+high)/2,(high-low)/2
            c,s=math.cos(a/2),math.sin(a/2)
            if front:
                contact(base,f"{name}_{i}",(u,mid,v),(half,span,width),quat=(c,0,-s,0))
            else:
                contact(base,f"{name}_{i}",(u,TOP_Y+v,mid),(half,width,span),quat=(c,0,0,s))

    guide("standard_seat",CLEAR_RADIUS,.009,PORT_Y,PORT_Y+.064,True)
    guide("holder_body",.009,.014,-.1465,-.1055,True)
    guide("mount",.010,.020,-.13,-.126,True)
    guide("top_nut",.0022,.014,.083,.096,False)
    guide("top_flange",.0022,.020,.078,.086,False)
    contact(base,"clamp_head",(0,-.136,.020),(.0075,.0015),"cylinder")
    contact(base,"clamp_stem",(0,-.136,.016),(.0025,.003),"cylinder")
    for name,y,r,length in (("glass",STOP-LENGTH/2,.0015,LENGTH),
                             ("stop",-.0025,.005,.005),("cap",-.0135,.003,.017)):
        contact(tube,name,(0,y,0),(r,length/2),"cylinder",(.70710678,-.70710678,0,0))
    for body,name,xyz in ((base,"front_entry",(0,PORT_Y,0)),(base,"standard_top",(0,TOP_Y,.096)),
                          (tube,"stop_face",(0,0,0)),(tube,"tube_tip",(0,STOP,0)),
                          (tube,"grip",(0,-.0135,0))):
        ET.SubElement(body,"site",name=name,pos=vec(xyz),size=".0004",group="4")
    path=MUJOCO_DIR/"epr_spectrometer.xml"
    ET.indent(root)
    ET.ElementTree(root).write(path,encoding="utf-8",xml_declaration=True)
    return dict(mjcf=path.name,configuration=MODEL,holder="E8000140",holder_fixed=True,
                sample_port_local_m=[0,PORT_Y,0],insertion_axis=[0,1,0],tube_joint="tube_free",
                handle_sites=["grip"],support_site="front_entry",stop_site="stop_face",
                top_holder_site="standard_top",tube_od_m=.003,tube_length_m=LENGTH,
                stop_to_bottom_m=STOP,estimated_guide_id_m=2*CLEAR_RADIUS,
                initial_state="reference tube seated in optional front holder; top unused")


art=dict(schema="sciencegym.esr5000.loading.v1",device_type=DEVICE,commercial_model=MODEL,
         real_dimensions_m=SIZE,dimension_scope="Instrument only, excluding fitted E8000140 and standard",
         dimension_status="official_instrument_envelope_only",static_submeshes=static_subs,
         sample_port_local_m=[0,PORT_Y,0],sample_insertion_axis=[0,1,0],
         manual_source="assets/bruker_esr5000_epr_v1/equipment_research.json",
         operation_model=export_operation())
(MUJOCO_DIR/"articulation.json").write_text(json.dumps(art,indent=2)+"\n",encoding="utf8")

floor_mat = make_material("studio_floor", (0.17, 0.21, 0.27), roughness=0.65)
box("StudioFloor", -30, 30, -30, 30, Z_BOT - 0.02, Z_BOT, floor_mat, parent=None, bevel=0.0)


def area(name, pos, tgt, energy, size):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = energy
    ld.size = size
    lo = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(lo)
    lo.location = Vector(pos)
    lo.rotation_euler = (Vector(tgt) - lo.location).to_track_quat("-Z", "Y").to_euler()


area("Key", (-0.9, -0.9, 1.0), (0, 0, 0), 110, 1.2)
area("Rim", (1.1, -0.2, 0.7), (0, 0, 0), 80, 0.8)
area("Back", (-0.2, 1.3, 0.9), (0, 0, 0), 85, 1.2)
area("Fill", (0.0, -1.2, 0.1), (0, -0.1, 0), 30, 0.9)
area("Top", (0.0, 0.0, 1.2), (0, 0, 0), 40, 0.6)

cam_d = bpy.data.cameras.new("Cam")
cam_d.sensor_width = 36
cam_d.clip_start = 0.01
cam = bpy.data.objects.new("Cam", cam_d)
scene.collection.objects.link(cam)
scene.camera = cam



def render(path, pos, tgt, lens):

    cam_d.lens = lens
    cam.location = Vector(pos)
    cam.rotation_euler = (Vector(tgt) - cam.location).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)
    print(f"[RENDER] {path}")

cam.location = Vector((0.42, -0.85, 0.42))
cam.rotation_euler = (Vector((0, 0, -0.005)) - cam.location).to_track_quat("-Z", "Y").to_euler()
bpy.context.view_layer.update()
blend_path = GEOM_DIR / "bruker_esr5000_epr.blend"
bpy.ops.wm.save_as_mainfile(filepath=str(blend_path), compress=True)

render(EVIDENCE_DIR/"hero_closed.png",(.52,-.91,.48),(0,0,0),66)
render(EVIDENCE_DIR/"sample_port_closeup.png",(.10,-.38,.105),(0,PORT_Y,0),70)
TUBE.location.y-=.160
render(EVIDENCE_DIR/"hero_open.png",(.44,-1.06,.52),(0,-.055,0),62)
