"""Estimate terminal contact planes from actual depth points and public tool CAD.

The source planar flexure constrains a common width axis. RANSAC then fits each
terminal inward surface independently. The wider rigid-arm ICP fit only bounds
the search; it is not treated as a measurement of the terminal contact plane.
"""
from itertools import combinations

import numpy as np
import trimesh

from device_contact_scope import sha


def estimate(observed,points,shape,planar_prior):
    if planar_prior['source_shape_sha256']!=sha(shape):
        raise ValueError('Contact-plane prior and public CAD differ')
    distal=observed['distal_observation']['sides']
    if not all(distal[s]['candidate_found'] for s in ['negative','positive']):
        raise ValueError('Both terminal surfaces must have valid prior observations')
    anchor=min(distal,key=lambda s:distal[s]['fit']['median_surface_distance_m'])
    width=np.asarray(distal[anchor]['fit']['rotation_matrix'])@np.array([0.,0.,1.])
    width/=np.linalg.norm(width)
    scene=trimesh.load(shape,force='scene',process=False)
    points=np.asarray(points);surfaces={}
    for side,sign in [('negative',1.),('positive',-1.)]:
        fit=distal[side]['fit'];rotation=np.asarray(fit['rotation_matrix']);translation=np.asarray(fit['position_m'])
        mesh=scene.geometry[side+'_steel_arm_22']
        inward=(sign*mesh.face_normals[:,1]>.85)&(mesh.triangles[:,:,0].min(axis=1)<mesh.bounds[0,0]+.002)
        local_normal=np.average(mesh.face_normals[inward],axis=0,weights=mesh.area_faces[inward]);local_normal/=np.linalg.norm(local_normal)
        origin=np.average(mesh.triangles_center[inward],axis=0,weights=mesh.area_faces[inward])
        local=(points-translation)@rotation
        mask=np.all((local>=mesh.bounds[0]-.0003)&(local<=mesh.bounds[1]+.0003),axis=1)
        mask&=abs((local-origin)@local_normal)<.00025
        selected=points[mask];indices=np.flatnonzero(mask)
        predicted=rotation@local_normal;predicted-=width*(predicted@width);predicted/=np.linalg.norm(predicted)
        candidates=[]
        for i,j in combinations(range(len(selected)),2):
            along=selected[j]-selected[i];along-=width*(along@width)
            if np.linalg.norm(along)<.0015:continue
            normal=np.cross(width,along);normal/=np.linalg.norm(normal)
            if normal@predicted<0.:normal=-normal
            if normal@predicted<np.cos(np.deg2rad(6.)):continue
            distance=abs((selected-selected[i])@normal);inside=distance<.000015
            if inside.sum()<6:continue
            candidates.append((int(inside.sum()),-float(np.median(distance[inside])),inside,normal))
        if not candidates:
            surfaces[side]=dict(accepted=False,selected_points=len(selected),reason='No supported terminal plane');continue
        _,_,inside,normal=max(candidates,key=lambda c:c[:2]);inliers=selected[inside]
        # Project to the source plane of bending; its principal line plus the
        # common width axis determines a contact-plane normal without inventing
        # a second pixel row on a narrow, partially visible surface.
        centered=inliers-inliers.mean(0);projected=centered-(centered@width)[:,None]*width
        _,singular,basis=np.linalg.svd(projected,full_matrices=False)
        normal=np.cross(width,basis[0]);normal/=np.linalg.norm(normal)
        if normal@predicted<0.:normal=-normal
        residual=abs(centered@normal);span=float(np.ptp(centered@basis[0]))
        angle=float(np.rad2deg(np.arccos(np.clip(normal@predicted,-1.,1.))))
        accepted=span>=.002 and residual.max()<.000015 and angle<=6.
        surfaces[side]=dict(accepted=bool(accepted),normal_world=normal.tolist(),source_face_normal=local_normal.tolist(),
            selected_points=len(selected),inlier_point_indices=indices[inside].tolist(),inlier_count=len(inliers),
            span_m=span,maximum_plane_residual_m=float(residual.max()),
            correction_from_projected_icp_degrees=angle,principal_values=singular.tolist())
    return dict(scope=__doc__,accepted=all(s['accepted'] for s in surfaces.values()),surfaces=surfaces,
        width_axis_anchor=anchor,observed_common_width_axis=width.tolist(),source_shape_sha256=sha(shape),
        source_planar_prior=planar_prior,native_object_state_input=False,contact_precision_qualified=False)
