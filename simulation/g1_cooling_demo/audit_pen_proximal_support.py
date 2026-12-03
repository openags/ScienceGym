"""Inspect one proposed auxiliary finger/pen grip contact at a retained failure.

The recorded trial remains failed. This inspection distinguishes a source
surface contact from an instrument or paint collision and proposes a separate
bounded grip revision for a new run. It is not manufacturer calibration.
"""
import argparse
import json
from pathlib import Path

import mujoco
import numpy as np
import trimesh

from device_contact_scope import sha
from robot_source_meshes import robot_source_meshes


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    r=json.loads((a.run/'review.json').read_text())
    assert not r['passed_development_suction_cycle'] and r['trace_sha256']==sha(a.run/'trace.npz')
    assert r['world_sha256']==sha(a.run/'world.xml')
    m=mujoco.MjModel.from_xml_path(str(a.run/'world.xml'));d=mujoco.MjData(m)
    with np.load(a.run/'trace.npz') as z:row=z['samples'][-1];command=z['motor_controls'][-1]
    d.qpos[:]=row[1:1+m.nq];d.qvel[:]=row[1+m.nq:];d.ctrl[:]=command;mujoco.mj_forward(m,d)
    ring=m.geom('vacuum_pen_grip_ring_4').id;finger=m.geom('dex3_right_geom_15').id;body=int(m.geom_bodyid[finger])
    assert m.body(body).name=='right_hand_index_0_link'
    contacts=[];force=np.zeros(6)
    for i,contact in enumerate(d.contact):
        if set(map(int,contact.geom))!={ring,finger}:continue
        mujoco.mj_contactForce(m,d,i,force)
        contacts.append(dict(depth_m=max(0.,-float(contact.dist)),normal_force_n=float(force[0]),
            point_in_pen_m=((contact.pos-d.body('vacuum_pen').xpos)@d.body('vacuum_pen').xmat.reshape(3,3)).tolist()))
    mesh=robot_source_meshes(m,visual_groups=(1,2))[m.body(body).name]
    manager=trimesh.collision.CollisionManager();transform=np.eye(4)
    transform[:3,:3]=d.xmat[body].reshape(3,3);transform[:3,3]=d.xpos[body];manager.add_object('finger',mesh,transform)
    rubber=trimesh.creation.cylinder(radius=m.geom_size[ring,0],height=2*m.geom_size[ring,1],sections=256)
    transform[:3,:3]=d.geom_xmat[ring].reshape(3,3);transform[:3,3]=d.geom_xpos[ring]
    visual_gap=float(manager.min_distance_single(rubber,transform))
    assert contacts and max(c['normal_force_n'] for c in contacts)<.5 and visual_gap<.0001
    a.output.mkdir(parents=True,exist_ok=False);(a.output/Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    result=dict(scope=__doc__,source_review_sha256=sha(a.run/'review.json'),source_world_sha256=sha(a.run/'world.xml'),
        source_trace_sha256=sha(a.run/'trace.npz'),retained_time_s=float(row[0]),native_contacts=contacts,
        source_visual_surface_gap_m=visual_gap,
        proposed_auxiliary_support=dict(geoms=['vacuum_pen_grip_ring_4','dex3_right_geom_15'],
            body='right_hand_index_0_link',force_aggregate_with='right_hand_index_1_link',
            maximum_normal_force_n=.5,maximum_penetration_m=.00025,maximum_aggregate_index_force_n=4.,
            interpretation='Light proximal index support on the external rubber ring while three distal fingers remain engaged',
            physics_geometry_or_response_changed=False,previous_forbidden_contact_now_explicit=True,
            manufacturer_calibrated=False,requires_fresh_execution=True),
        source_failure_reclassified=False,grip_revision_qualified=False,complete_demo_qualified=False)
    (a.output/'review.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
