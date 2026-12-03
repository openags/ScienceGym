"""Check the retained control shoulder against the original source surface.

Vertical rays cover the operating upper surface; side vents/service recesses
are deliberately excluded. A real failed SAMPLE posture guards against the
previous whole-hull obstruction. This does not qualify robot manipulation.
"""
import argparse
import json
from pathlib import Path
import shutil

import mujoco
import numpy as np
import trimesh
from scipy.spatial.transform import Rotation

from device_contact_scope import sha
from frozen_collision_plugins import load


def body_mesh(model, gid):
    mid=model.geom_dataid[gid]
    vertices=model.mesh_vert[model.mesh_vertadr[mid]:model.mesh_vertadr[mid]+model.mesh_vertnum[mid]].astype(float)
    vertices=vertices@Rotation.from_quat(model.geom_quat[gid],scalar_first=True).as_matrix().T+model.geom_pos[gid]
    faces=model.mesh_face[model.mesh_faceadr[mid]:model.mesh_faceadr[mid]+model.mesh_facenum[mid]]
    return trimesh.Trimesh(vertices=vertices,faces=faces,process=False)


def middle_contacts(model,qpos):
    data=mujoco.MjData(model);data.qpos[:]=qpos;mujoco.mj_fwdPosition(model,data)
    rows=[]
    for contact in data.contact:
        names=[model.geom(int(g)).name for g in contact.geom]
        if 'dex3_right_geom_11' in names:
            rows.append(dict(parts=names,distance_m=float(contact.dist)))
    return rows


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for n in ['scene','candidate','regression_run','output']:parser.add_argument(n,type=Path)
    args=parser.parse_args();scene,candidate,regression,out=[getattr(args,n).resolve() for n in
        ['scene','candidate','regression_run','output']]
    binding=json.loads((scene/'binding.json').read_text());revision=json.loads((candidate/'revision.json').read_text())
    assert binding['world_sha256']==revision['source_world_sha256']==sha(scene/'world.xml')
    assert revision['world_sha256']==sha(candidate/'world.xml')
    result=json.loads((regression/'result.json').read_text())
    assert result['trace_sha256']==sha(regression/'trace.npz')
    load(binding['collision_plugins'],sha(Path(__file__).with_name('frozen_collision_plugins.py')))
    original=mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    current=mujoco.MjModel.from_xml_path(str(candidate/'world.xml'))
    source=body_mesh(original,original.geom('lab_part_2343').id)
    proxies=[body_mesh(current,g) for g in range(current.ngeom)
        if current.geom(g).name.startswith('lab_part_2343_external_profile_')]
    assert len(proxies)>1
    ys=np.linspace(source.bounds[0,1]+.005,source.bounds[1,1]-.005,1301)
    origins=np.array([[x,y,.5] for x in [.12,.18,.23,.29,.334] for y in ys])
    directions=np.tile([0.,0.,-1.],(len(origins),1))
    def heights(surface):
        points,indices,_=surface.ray.intersects_location(origins,directions,multiple_hits=True)
        z=np.full(len(origins),-np.inf);np.maximum.at(z,indices,points[:,2]);return z
    source_top=heights(source);proxy_top=np.maximum.reduce([heights(p) for p in proxies]);error=proxy_top-source_top
    with np.load(regression/'trace.npz') as trace:qpos=trace['qpos'][-1].copy()
    before=middle_contacts(original,qpos);after=middle_contacts(current,qpos)
    checks=dict(all_rays_hit=bool(np.isfinite(error).all()),
        maximum_top_overfill=float(error.max())<=.0005,
        maximum_top_underfill=float(-error.min())<=.000001,
        original_regression_posture_clear=not before,profile_regression_posture_clear=not after)
    out.mkdir(parents=True,exist_ok=False);shutil.copyfile(__file__,out/Path(__file__).name)
    np.savez_compressed(out/'surface_samples.npz',ray_origins=origins,source_top=source_top,proxy_top=proxy_top)
    report=dict(scope=__doc__,passed=all(checks.values()),checks=checks,rays=len(origins),
        maximum_conservative_overfill_m=float(error.max()),maximum_underfill_m=float(-error.min()),
        maximum_allowed_top_overfill_m=.0005,maximum_allowed_underfill_m=.000001,
        original_middle_contacts=before,profile_middle_contacts=after,
        source_world_sha256=sha(scene/'world.xml'),candidate_world_sha256=sha(candidate/'world.xml'),
        regression_trace_sha256=sha(regression/'trace.npz'),verifier_sha256=sha(out/Path(__file__).name),
        samples_sha256=sha(out/'surface_samples.npz'),qualified_robot_manipulation=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report),flush=True)
    raise SystemExit(0 if report['passed'] else 1)


if __name__=='__main__':main()
