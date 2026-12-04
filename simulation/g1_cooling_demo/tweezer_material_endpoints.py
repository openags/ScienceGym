"""Locate the actual inner tip surfaces in a compiled passive tweezer.

Evaluation only. The tool's undeformed root uses longitudinal X, spring Y and
blade-width Z. Points are measured from the terminal collision meshes; they
are material coordinates, not fictitious endpoints for a different product.
"""
import mujoco
import numpy as np


def endpoints(model, initial_qpos):
    rest=mujoco.MjData(model);rest.qpos[:]=initial_qpos
    root=model.body('tweezer').id;tool={root}
    for body in range(model.nbody):
        if int(model.body_parentid[body]) in tool:tool.add(body)
    for joint in range(model.njnt):
        if int(model.jnt_bodyid[joint]) in tool and model.jnt_type[joint]==mujoco.mjtJoint.mjJNT_HINGE:
            rest.qpos[model.jnt_qposadr[joint]]=0.
    mujoco.mj_kinematics(model,rest)
    R=rest.xmat[root].reshape(3,3);origin=rest.xpos[root]
    points={};measurements={}
    for label,sign in [('negative',-1.),('positive',1.)]:
        terminal=max((b for b in tool if model.body(b).name.startswith(label+'_beam_')),
                     key=lambda b:model.body(b).name)
        geom=model.geom(label+'_steel_arm_'+model.body(terminal).name.rsplit('_',1)[1]).id
        assert int(model.geom_bodyid[geom])==terminal and model.geom_type[geom]==mujoco.mjtGeom.mjGEOM_MESH
        mesh=int(model.geom_dataid[geom]);begin=int(model.mesh_vertadr[mesh]);count=int(model.mesh_vertnum[mesh])
        local=model.mesh_vert[begin:begin+count].astype(float)
        world=local@rest.geom_xmat[geom].reshape(3,3).T+rest.geom_xpos[geom]
        root_points=(world-origin)@R
        distal=root_points[root_points[:,0]<=root_points[:,0].min()+1e-8]
        assert len(distal)>=4 and np.all(sign*distal[:,1]>0.)
        x=float(distal[:,0].min());y=sign*float(np.min(sign*distal[:,1]))
        z=float((distal[:,2].min()+distal[:,2].max())/2)
        point=origin+R@np.array([x,y,z])
        points[label]=(terminal,rest.xmat[terminal].reshape(3,3).T@(point-rest.xpos[terminal]))
        measurements[label]=dict(body=model.body(terminal).name,geom=model.geom(geom).name,
                                 point_in_undeformed_root_m=[x,y,z],distal_vertices=len(distal))
    measurements['unloaded_inner_tip_gap_m']=float(np.linalg.norm(
        np.array(measurements['positive']['point_in_undeformed_root_m'])-
        np.array(measurements['negative']['point_in_undeformed_root_m'])))
    return points,measurements
