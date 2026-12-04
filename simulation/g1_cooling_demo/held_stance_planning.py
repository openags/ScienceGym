"""Screen a G1 work stance from its current public sensor estimate.

Only the planning copy is changed. A path is a geometric screen, not native
execution or grasp retention. Both feet and the held wrist remain constrained.
"""
import copy

import fcl
import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation
import trimesh

from carry_tool_actor import declared_sole_support, validate_support_prior
from held_arm_planning import pose
from robot_source_meshes import robot_source_meshes, source_adjacency
from source_proximity import SourceClearance


def screen_stance(m,d,prior,tool,*,raise_m=.055,waist_pitch=-.3,base_shift_radius_m=0.,source_assembly=None):
    if not 0.<=raise_m<=.065 or not -.4<=waist_pitch<=.4 or not 0.<=base_shift_radius_m<=.05:
        raise ValueError('Work-stance request exceeds the declared geometric bounds')
    if any(m.body(b).name in {'tweezer','optical_witness_white'} for b in range(m.nbody)):
        raise ValueError('Stance planning requires the public robot/static-map model')
    initial=d.qpos.copy()
    relative=np.linalg.inv(prior['grasp_geometry']['source_tool_from_wrist'])
    joint_ids=[int(j) for j in m.actuator_trnid[:,0] if '_hand_' not in m.joint(int(j)).name
        and not any(m.joint(int(j)).name.startswith('left_'+part) for part in ['shoulder','elbow','wrist'])]
    addresses=m.jnt_qposadr[joint_ids];low,high=m.jnt_range[joint_ids].T
    waist=np.array([joint_ids.index(m.joint('waist_'+axis+'_joint').id) for axis in ['yaw','roll','pitch']])
    # The empty left arm keeps its own joint posture and follows the torso.
    # Constraining its wrist to the old world point can prevent standing up.
    targets={name:pose(d.site(name)) for name in ['left_sole','right_sole','right_wrist_reference']}
    sources=robot_source_meshes(m,visual_groups=(1,2));robot=trimesh.collision.CollisionManager()
    for name,mesh in sources.items():robot.add_object(name,mesh,pose(d.body(name)))
    env=trimesh.collision.CollisionManager();environment={}
    for g in range(m.ngeom):
        if not m.body(m.geom_bodyid[g]).name.startswith('lab_') or m.geom_group[g]!=2:continue
        mid=int(m.geom_dataid[g]);va,vn=m.mesh_vertadr[mid],m.mesh_vertnum[mid];fa,fn=m.mesh_faceadr[mid],m.mesh_facenum[mid]
        mesh=trimesh.Trimesh(vertices=m.mesh_vert[va:va+vn],faces=m.mesh_face[fa:fa+fn],process=False)
        transform=pose(d.geom(g));points=mesh.vertices@transform[:3,:3].T+transform[:3,3]
        if np.any(points.max(0)<d.qpos[:3]-1.3) or np.any(points.min(0)>d.qpos[:3]+1.3):continue
        name=m.geom(g).name;environment[name]=mesh;env.add_object(name,mesh,transform)
    root_joint=next(j for j in range(m.njnt) if m.jnt_type[j]==mujoco.mjtJoint.mjJNT_FREE)
    # Floor support is evaluated by the unchanged native sole contact bound.
    # Source triangles touching that floor are the deliberate support pair.
    floor_names=set(prior['carry_support_contacts']['floor_geoms'])
    allowed=[]
    for body in sources:
        if 'ankle_roll_link' in body:
            allowed.extend((body,name) for name in environment if name in floor_names)
    adjacency=source_adjacency(m,sources);assembly=[]
    if source_assembly is not None:
        classification=source_assembly
        assert classification['native_contact_acceptance_changed'] is False and classification['source_visual_geometry_changed'] is False
        assembly=classification['pairs']
        assert {tuple(x['bodies']) for x in assembly}=={(s+'_knee_link',s+'_ankle_roll_link') for s in ['left','right']}
        adjacency.update(tuple(sorted(x['bodies'])) for x in assembly)
    guard=SourceClearance(m,d,robot,sources,env,environment,joint_ids,adjacency,
        active_free_joints=[root_joint],allowed_environment_pairs=allowed)
    collision=copy.copy(m);collision.opt.disableflags &= ~int(mujoco.mjtDisableBit.mjDSBL_CONTACT)
    cd=mujoco.MjData(collision);support=validate_support_prior(collision,prior['carry_support_contacts'])
    separation_pairs=[(m.geom(x).id,m.geom(y).id) for x,y in [
        ('right_wrist_roll_link_collision_0','dex3_right_geom_1'),
        ('right_shoulder_roll_link_collision_0','torso_link_collision_0')]]
    distance_points=np.zeros(6)
    rows=[];path=[];failure=None
    for fraction in np.linspace(0.,1.,61):
        d.qpos[2]=initial[2]+raise_m*fraction
        anchor=d.qpos[addresses].copy();waist_target=(1-fraction)*initial[addresses[waist]]+fraction*np.array([0.,0.,waist_pitch])
        def assign(values):
            if base_shift_radius_m:
                d.qpos[:2]=values[:2];values=values[2:]
            d.qpos[addresses]=values
            return values
        def residual(values):
            values=assign(values);mujoco.mj_kinematics(m,d)
            error=[]
            for name,target in targets.items():
                site=d.site(name)
                error.extend((site.xpos-target[:3,3])/.005)
                error.extend(Rotation.from_matrix(target[:3,:3]@site.xmat.reshape(3,3).T).as_rotvec()/.05)
            gaps=[min(0.,mujoco.mj_geomDistance(m,d,x,y,.01,distance_points)-.0008)/.001 for x,y in separation_pairs]
            return np.r_[error,(values[waist]-waist_target)/.02,.0001*(values-anchor),gaps]
        seed=np.clip(anchor,low+.005,high-.005);lower,upper=low+.005,high-.005
        if base_shift_radius_m:
            half=base_shift_radius_m/np.sqrt(2.)
            seed=np.r_[d.qpos[:2],seed];lower=np.r_[initial[:2]-half,lower];upper=np.r_[initial[:2]+half,upper]
        fit=least_squares(residual,seed,bounds=(lower,upper),max_nfev=180,
            ftol=1e-10,xtol=1e-10,gtol=1e-10)
        error=residual(fit.x);assign(fit.x);mujoco.mj_forward(m,d)
        positions=[float(np.linalg.norm(error[i:i+3])*.005) for i in range(0,6*len(targets),6)]
        rotations=[float(np.linalg.norm(error[i+3:i+6])*.05) for i in range(0,6*len(targets),6)]
        clearance=guard.check(.003,allow_intended_contacts=True)
        assembly_checks=[]
        for case in assembly:
            for name in case['bodies']:robot.set_transform(name,pose(d.body(name)))
            contact_result=fcl.CollisionResult()
            fcl.collide(*[robot._objs[name]['obj'] for name in case['bodies']],
                fcl.CollisionRequest(num_max_contacts=10000,enable_contact=True),contact_result)
            points=np.array([c.pos for c in contact_result.contacts]);body=d.body(case['contact_frame'])
            local=(points-body.xpos)@body.xmat.reshape(3,3) if len(points) else np.zeros((0,3))
            low_box,high_box=np.asarray(case['allowed_contact_box_m'])
            bounded=bool(len(points)<10000 and np.all(local>=low_box) and np.all(local<=high_box))
            assembly_checks.append(dict(bodies=case['bodies'],contacts=len(points),within_declared_joint_housing=bounded))
        cd.qpos[:]=d.qpos;mujoco.mj_forward(collision,cd);contacts=[]
        for contact in cd.contact:
            if contact.dist>=-.00002:continue
            if declared_sole_support(collision,contact,support) and contact.dist>=-.001:continue
            contacts.append(dict(parts=[collision.geom(int(g)).name for g in contact.geom],penetration_m=-float(contact.dist)))
        held=pose(d.site('right_wrist_reference'))@relative;gap=float(env.min_distance_single(tool,held))
        row=dict(fraction=float(fraction),maximum_position_error_m=max(positions),maximum_rotation_error_rad=max(rotations),
            robot_clearance=clearance,native_contacts=contacts,nominal_tool_environment_gap_m=gap,source_assembly_checks=assembly_checks)
        rows.append(row)
        if max(positions)>.001 or max(rotations)>.02 or not clearance['clear'] or contacts or gap<.008 or not all(x['within_declared_joint_housing'] for x in assembly_checks):
            failure=row;break
        path.append(d.qpos.copy())
    return path,rows,failure
