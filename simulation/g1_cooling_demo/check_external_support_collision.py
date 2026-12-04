"""Independent compiled-geometry checks for the external support revision.

Check visible meshes and rigid-body properties, the open sample aperture,
the real gold-face recess, and the protective cup cavity/support surfaces.
These are geometry checks, not robot handling or manufacturer calibration.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load


def vertices(m,gid):
    mid=int(m.geom_dataid[gid]);v=m.mesh_vert[m.mesh_vertadr[mid]:m.mesh_vertadr[mid]+m.mesh_vertnum[mid]]
    return v@Rotation.from_quat(m.geom_quat[gid],scalar_first=True).as_matrix().T+m.geom_pos[gid]


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ['source','candidate','output']:p.add_argument(n,type=Path)
    a=p.parse_args();source,candidate,out=[getattr(a,n).resolve() for n in ['source','candidate','output']]
    models=[];bindings=[]
    for folder in [source,candidate]:
        b=json.loads((folder/'binding.json').read_text());assert sha(folder/'world.xml')==b['world_sha256']
        load(b['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
        models.append(mujoco.MjModel.from_xml_path(str(folder/'world.xml')));bindings.append(b)
    before,after=models;errors=[];compared=0
    for gid in range(before.ngeom):
        if before.geom_group[gid]==3:continue
        name=before.geom(gid).name
        if name=='pike_reference_holder':name+='_source_visual'
        new=after.geom(name).id
        for field in ['geom_pos','geom_quat','geom_size','geom_matid','geom_rgba','geom_bodyid']:
            if not np.array_equal(getattr(before,field)[gid],getattr(after,field)[new]):errors.append(name+':'+field)
        old_type,new_type=int(before.geom_type[gid]),int(after.geom_type[new])
        if old_type in [7,8] and new_type in [7,8]:
            if not np.array_equal(vertices(before,gid),vertices(after,new)):errors.append(name+':mesh')
        elif old_type!=new_type:errors.append(name+':type')
        compared+=1
    preserved={field:bool(np.array_equal(getattr(before,field),getattr(after,field)))
        for field in ['body_mass','body_inertia','body_ipos','body_iquat','jnt_range','qpos0','actuator_ctrlrange','actuator_gear','tex_data','mat_rgba']}
    groups={}
    for body in ['installed_pike_panel_source_frame','pike_reference','pike_reference_cap']:
        bid=after.body(body).id;planes=[]
        for gid in range(after.ngeom):
            if after.geom_bodyid[gid]!=bid or not (after.geom_contype[gid] or after.geom_conaffinity[gid]):continue
            if int(after.geom_type[gid])!=7:raise ValueError('Candidate must have native convex mesh contacts in these regions')
            planes.append(ConvexHull(vertices(after,gid)).equations)
        groups[body]=planes
    def occupied(body,points):
        result=np.zeros(len(points),dtype=bool)
        # The compiled mesh coordinates use float32. A 1 nm numerical margin
        # resolves coincident sector seams (measured excess 0.1235 nm); this
        # does not change the separate 20 micrometre physical-contact bound.
        for planes in groups[body]:result|=np.all(points@planes[:,:3].T+planes[:,3]<=1e-9,axis=1)
        return result
    def ring(r,z,center=(0.,0.)):
        theta=np.arange(128)*2*np.pi/128
        return np.c_[center[0]+r*np.cos(theta),center[1]+r*np.sin(theta),np.full(128,z)]
    pbody='installed_pike_panel_source_frame';ref='pike_reference';cap='pike_reference_cap'
    checks=dict(visible_geometry_preserved=not errors,body_and_actuator_properties_preserved=all(preserved.values()),
        same_initial_state=bindings[0]['initial_state_sha256']==bindings[1]['initial_state_sha256'],
        sample_aperture_open=not occupied(pbody,np.vstack([ring(.00899,z,(.04,-.01)) for z in [.1001,.101,.1019]])).any(),
        panel_seating_annulus=bool(occupied(pbody,ring(.011,.1019,(.04,-.01))).all()),
        gold_face_recess_open=not occupied(ref,ring(.008,.032975)).any(),
        reference_support_ring=bool(occupied(ref,ring(.016,.03299)).all()),
        cup_cavity_open=not occupied(cap,np.vstack([ring(.023,z) for z in [.004,.012,.023]])).any(),
        cup_floor=bool(occupied(cap,ring(.020,.0015)).all()),
        cup_wall=bool(occupied(cap,ring(.026,.012)).all()))
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    report=dict(scope=__doc__,passed=bool(all(checks.values())),checks={k:bool(v) for k,v in checks.items()},
        visible_geoms_compared=compared,visual_errors=errors,preserved=preserved,
        source_world_sha256=bindings[0]['world_sha256'],world_sha256=bindings[1]['world_sha256'],
        revision_sha256=sha(candidate/'external_support_collision.json'),source_sha256=sha(out/Path(__file__).name),
        sampled_occupancy_not_full_surface_distance_proof=True,robot_handling_qualified=False)
    report['compiled_occupancy_tolerance_m']=1e-9
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
