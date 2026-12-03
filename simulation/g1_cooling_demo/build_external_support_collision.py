"""Native contact models for the external reference seats and worktop.

Keep source visuals and inertias. Convex holder/worktop surfaces use their
unchanged native mesh hulls. Two blind recesses use 32 convex sectors instead
of triangle-distance SDF callbacks. Their floors and outer hulls are retained;
the slightly enlarged openings are an explicit, bounded collision revision.
No internal instrument physics or action success is introduced here.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
import trimesh
from scipy.spatial import ConvexHull

from build_pike_reference_runtime import recessed_cells, clipped_hull
from build_tool_station import absolve_assets, numbers
from device_contact_scope import sha
from frozen_collision_plugins import load

HERE = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('scene', type=Path); p.add_argument('output', type=Path)
    p.add_argument('--cap-contact-priority', action='store_true',
        help='Use the cap material contact law without averaging with the softer bench; explicit uncalibrated contact-model revision')
    p.add_argument('--native-panel', action='store_true',help='Also replace the sample-port SDF with native sectors; keep its aperture open')
    p.add_argument('--bonded-reference-envelope',action='store_true',help='Use a single external hull for the shoulder and bonded gold face; conservatively cover only their 50 micrometre recess')
    p.add_argument('--shoulder-sector-phase-degrees',type=float,default=0.,help='Stagger the native shoulder partition relative to the panel without filling its optical recess')
    a = p.parse_args(); scene, out = a.scene.resolve(), a.output.resolve()
    if not 0<=a.shoulder_sector_phase_degrees<=11.25:p.error('Partition phase must remain within one 32-sector period')
    binding = json.loads((scene/'binding.json').read_text())
    if sha(scene/'world.xml') != binding['world_sha256']:
        raise ValueError('Source world differs from its binding')
    load(binding['collision_plugins'], sha(HERE/'frozen_collision_plugins.py'))
    old = mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    xml = ET.parse(scene/'world.xml').getroot(); absolve_assets(xml, scene/'world.xml')
    assets = xml.find('asset'); rows = []; groups = {}
    def mesh_for(geom):
        node = assets.find("mesh[@name='"+geom.get('mesh')+"']")
        # Weld duplicate STL vertices for topology/convexity queries only.
        # The source asset itself is neither rewritten nor substituted.
        return trimesh.load(node.get('file'), force='mesh', process=True)
    # Native convex hulls preserve these complete external solids, including
    # the bench bevel. No box approximation closes a hole or changes the top.
    for name in ['lab_part_1514', 'pike_reference_holder']:
        geom = xml.find(".//geom[@name='"+name+"']")
        mesh = mesh_for(geom)
        if not mesh.is_convex:
            raise ValueError('Expected a proven convex source: '+name)
        if name == 'pike_reference_holder':
            parent = next(n for n in xml.iter() if geom in list(n))
            visual = deepcopy(geom); visual.set('name', name+'_source_visual')
            visual.set('type', 'mesh'); visual.remove(visual.find('plugin'))
            visual.set('contype', '0'); visual.set('conaffinity', '0'); visual.set('group', '2')
            parent.append(visual)
        geom.set('type', 'mesh'); geom.remove(geom.find('plugin'))
        geom.set('group', '3'); geom.set('rgba', '0 0 0 0')
        groups[name] = [name]
        rows.append(dict(geom=name, replacement='unchanged_convex_mesh',
            maximum_geometry_change_m=0., native_geoms=1))
    for name, radius, floor in [('pike_reference_cap_surface', .025, .003),
                                ('pike_reference_shoulder_surface', .009, .03245)]:
        geom = xml.find(".//geom[@name='"+name+"']")
        mesh = mesh_for(geom); parent = next(n for n in xml.iter() if geom in list(n))
        if a.bonded_reference_envelope and name=='pike_reference_shoulder_surface':
            gold=mesh_for(xml.find(".//geom[@name='pike_reference_optical_face']"))
            recess=float(mesh.bounds[1,2]-gold.bounds[1,2])
            gold_radius=float(np.linalg.norm(gold.vertices[:,:2],axis=1).max())
            if not 0<recess<.000051 or abs(gold_radius-.009)>1e-7:
                raise ValueError('Unexpected bonded reference recess')
            # The gold solid already fills all but the 50 micrometre surface
            # recess. Taking this shoulder hull does not close an operation
            # port. Its optical footprint remains a forbidden touch region.
            geom.set('type','mesh');geom.remove(geom.find('plugin'));geom.set('rgba','0 0 0 0')
            groups[name]=[name]
            rows.append(dict(geom=name,replacement='bonded_reference_external_envelope',native_geoms=1,
                maximum_external_surface_change_m=recess,original_gold_visual_and_inertia_preserved=True,
                optical_footprint_requires_geometric_no_touch_audit=True,
                optical_forbidden_region_body=dict(radius_m=gold_radius,minimum_z_m=float(gold.bounds[1,2]-.0001))))
            continue
        z = mesh.vertices[:, 2]; upper = float(z.max())
        rim = mesh.vertices[(abs(z-upper)<1e-7) & (np.linalg.norm(mesh.vertices[:, :2], axis=1)<radius+.0001)]
        source_polygon = np.unique(rim[:, :2], axis=0)
        hull = ConvexHull(source_polygon)
        source_min = float(np.min(-hull.equations[:, 2]))
        source_max = float(np.linalg.norm(source_polygon, axis=1).max())
        if abs(source_max-radius) > 1e-7:
            raise ValueError('Unexpected source recess radius')
        below = z[z<upper-1e-7]
        source_floor = float(below.max())
        if abs(source_floor-floor)>1e-7:
            raise ValueError('Unexpected source recess floor')
        # Circumscription never narrows the source opening. Up to 0.15 mm
        # radial change is declared before any fresh dynamic validation.
        polygon_radius = (source_max+1e-8)/np.cos(np.pi/32)
        error = polygon_radius-source_min
        if error>.00015: raise ValueError('Recess approximation exceeds 0.15 mm')
        phase=a.shoulder_sector_phase_degrees if name=='pike_reference_shoulder_surface' else 0.
        angle = np.arange(32)*2*np.pi/32+np.deg2rad(phase)
        polygon = polygon_radius*np.c_[np.cos(angle), np.sin(angle)]
        cells = recessed_cells(mesh, polygon, source_floor)
        parent.remove(geom); names = []
        for i, cell in enumerate(cells):
            label = name+('_floor' if i == 0 else '_wall_'+str(i-1))
            mn = label+'_mesh'
            ET.SubElement(assets, 'mesh', name=mn, vertex=numbers(cell.vertices.ravel()),
                face=' '.join(map(str, cell.faces.ravel())))
            g = deepcopy(geom); g.set('name', label); g.set('mesh', mn)
            g.set('type', 'mesh'); g.remove(g.find('plugin')); g.set('group', '3'); g.set('rgba', '0 0 0 0')
            if a.cap_contact_priority and name=='pike_reference_cap_surface':g.set('priority','1')
            parent.append(g); names.append(label)
        groups[name] = names
        rows.append(dict(geom=name, replacement='convex_blind_recess_sectors', native_geoms=len(cells),
            maximum_radial_opening_increase_m=error, source_recess_floor_m=source_floor,
            floor_and_outer_hull_preserved=True, source_optical_face_unchanged=True,
            radial_approximation_budget_m=.00015,sector_phase_degrees=phase))
    if a.native_panel:
        name='optical_source_panel_surface';geom=xml.find(".//geom[@name='"+name+"']")
        parent=next(n for n in xml.iter() if geom in list(n));mesh=mesh_for(geom)
        center=np.array([.04,-.01]);radius=.009
        xy=mesh.vertices[:,:2];ring=xy[abs(np.linalg.norm(xy-center,axis=1)-radius)<1e-7]
        bore=ConvexHull(ring-center);outer=ConvexHull(mesh.vertices)
        if abs(outer.volume-bore.volume*np.ptp(mesh.vertices[:,2])-mesh.volume)>1e-12:
            raise ValueError('Panel is not the declared bored convex solid')
        maximum_radius=float(np.linalg.norm(ring-center,axis=1).max())
        radius32=(maximum_radius+1e-8)/np.cos(np.pi/32)
        error=radius32-float(np.min(-bore.equations[:,2]))
        if error>.00005:raise ValueError('Port opening revision exceeds 50 micrometres')
        angle=np.arange(32)*2*np.pi/32;polygon=center+radius32*np.c_[np.cos(angle),np.sin(angle)]
        parent.remove(geom);names=[]
        for i,(left,right) in enumerate(zip(polygon,np.roll(polygon,-1,axis=0))):
            u,v,e=left-center,right-center,right-left;planes=[]
            for normal,point in [(np.r_[u[1],-u[0],0.],center),(np.r_[-v[1],v[0],0.],center),(np.r_[-e[1],e[0],0.],left)]:
                normal/=np.linalg.norm(normal);planes.append(np.r_[normal,-normal[:2]@point])
            cell=clipped_hull(np.vstack([outer.equations,planes]));label=name+'_sector_'+str(i)
            ET.SubElement(assets,'mesh',name=label+'_mesh',vertex=numbers(cell.vertices.ravel()),face=' '.join(map(str,cell.faces.ravel())))
            g=deepcopy(geom);g.set('name',label);g.set('mesh',label+'_mesh');g.set('type','mesh');g.remove(g.find('plugin'))
            g.set('rgba','0 0 0 0');parent.append(g);names.append(label)
        groups[name]=names
        rows.append(dict(geom=name,replacement='native_through_bore_sectors',native_geoms=len(names),
            maximum_radial_opening_increase_m=error,radial_approximation_budget_m=.00005,
            bore_center_source_m=center.tolist(),source_aperture_diameter_m=.018,
            support_planes_and_outer_hull_preserved=True,opening_filled=False))
    out.mkdir(parents=True, exist_ok=False)
    ET.indent(xml); ET.ElementTree(xml).write(out/'world.xml', encoding='unicode')
    shutil.copyfile(scene/'initial_state.json', out/'initial_state.json')
    new = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    kept = {}
    for field in ['body_mass','body_inertia','body_ipos','body_iquat','qpos0','jnt_range',
                  'jnt_stiffness','dof_damping','actuator_ctrlrange','actuator_gear','tex_data','mat_rgba']:
        kept[field] = bool(np.array_equal(getattr(old, field), getattr(new, field)))
    if not all(kept.values()):raise ValueError('Non-contact model properties changed')
    for name in [Path(__file__).name, 'build_pike_reference_runtime.py', 'build_tool_station.py']:
        shutil.copyfile(HERE/name, out/name)
    revision = dict(scope=__doc__, source_world_sha256=binding['world_sha256'],
        source_binding_sha256=sha(scene/'binding.json'), world_sha256=sha(out/'world.xml'),
        revisions=rows, support_geom_groups=groups, preserved=kept,
        original_visuals_preserved=True, contact_parameters_preserved=not a.cap_contact_priority,
        cap_contact_revision=(dict(priority=1,solref=[.002,1.],solimp=[.99,.99,.0001],
            friction=[.3,.002,.0001],calibrated_against_hardware=False,
            rationale='Native floor has fewer contact constraints; retain the cap material law rather than averaging its compliance with the bench. The prior native candidate exceeded the unchanged penetration limit.')
            if a.cap_contact_priority else None),
        collision_manifold_changed=True, dynamic_support_checked=False, robot_handling_qualified=False,
        source_sha256={n:sha(out/n) for n in [Path(__file__).name,'build_pike_reference_runtime.py','build_tool_station.py']})
    (out/'external_support_collision.json').write_text(json.dumps(revision, indent=2)+'\n')
    binding.update(world_sha256=sha(out/'world.xml'), upstream_scene=str(scene),
        upstream_binding_sha256=sha(scene/'binding.json'),
        support_geom_groups=groups, external_support_collision_sha256=sha(out/'external_support_collision.json'),
        passed_initial_support_clearance=False, qualification_transfer_allowed=False)
    (out/'binding.json').write_text(json.dumps(binding, indent=2)+'\n')
    print(json.dumps(dict(world_sha256=binding['world_sha256'], revisions=rows, preserved=kept)))


if __name__ == '__main__': main()
