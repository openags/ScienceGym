"""Infer a small clamp-plane correction from observed distal surfaces and CAD.

These partially observed surfaces are hypotheses with declared uncertainty.
No native tool or specimen pose, mesh transform, force, or contact enters here.
"""
import numpy as np
from scipy.spatial.transform import Rotation
import trimesh
import xml.etree.ElementTree as ET

from device_contact_scope import sha


def planar_flexure_prior(folder, shape):
    """Read only unposed source geometry and declared hinge axes, never qpos."""
    if sha(folder/'rest_geometry.glb')!=sha(shape):
        raise ValueError('Flexure prior and observed tool CAD differ')
    root=ET.parse(folder/'tool.xml').getroot()
    joints=root.findall('.//worldbody//joint')
    if len(joints)!=46 or any(j.get('type','hinge')!='hinge' or
        not np.array_equal(np.fromstring(j.get('axis',''),sep=' '),[0.,0.,1.]) for j in joints):
        raise ValueError('Source does not declare the planar two-arm flexure')
    if any(any(k in b.attrib for k in ['quat','euler','axisangle','xyaxes','zaxis'])
           for b in root.findall('.//worldbody//body')):
        raise ValueError('Source contains rotated beam frames; common axis not established')
    return dict(common_width_axis_in_source=[0.,0.,1.],source_xml_sha256=sha(folder/'tool.xml'),
        source_shape_sha256=sha(shape),source_hinge_count=len(joints),
        inferred_model_structure_not_hardware_calibration=True,native_joint_state_read=False)


def infer_alignment(observed, shape, current_wrist_rotation, planar_prior=None):
    old=np.asarray(observed['sensed_wrist_frame'])[:3,:3]
    normal=np.asarray(observed['specimen_observation']['candidate']['normal_toward_camera'],dtype=float)
    normal/=np.linalg.norm(normal)
    scene=trimesh.load(shape,force='scene',process=False);surfaces={}
    for side,sign in [('positive',-1.),('negative',1.)]:
        row=observed['distal_observation']['sides'][side]
        if not row['candidate_found'] or not row['terminal_observed']:
            raise ValueError('Both distal surface observations must be present')
        mesh=scene.geometry[side+'_steel_arm_22']
        # The source inward plane consists of two triangles spanning the
        # distal region. Its centroid need not lie inside the 2 mm strip.
        mask=(sign*mesh.face_normals[:,1]>.85)&(mesh.triangles[:,:,0].min(axis=1)<mesh.bounds[0,0]+.002)
        if not mask.any():raise ValueError('Source CAD lacks the distal inward face')
        local=np.average(mesh.face_normals[mask],axis=0,weights=mesh.area_faces[mask]);local/=np.linalg.norm(local)
        rotation=np.asarray(current_wrist_rotation)@old.T@np.asarray(row['fit']['rotation_matrix'])
        direction=rotation@local
        surfaces[side]=dict(source_face_normal=local.tolist(),predicted_world_normal=direction.tolist(),
            observed_width_axis=(rotation@np.array([0.,0.,1.])).tolist(),
            surface_residual_m=row['fit']['median_surface_distance_m'],
            source_half_pixel_bound_m=row['terminal_boundary']['half_pixel_sampling_bound_m'])
    constraint=None
    if planar_prior is not None:
        if planar_prior['source_shape_sha256']!=sha(shape):raise ValueError('Planarity prior shape mismatch')
        # The independent partial fits can introduce a spurious relative
        # twist. The public 46-hinge model bends both arms about a common
        # source width axis. Anchor that axis to the better surface fit.
        anchor=min(surfaces,key=lambda s:surfaces[s]['surface_residual_m'])
        axis=np.asarray(surfaces[anchor]['observed_width_axis']);axis/=np.linalg.norm(axis)
        for row in surfaces.values():
            direction=np.asarray(row['predicted_world_normal'])
            projected=direction-axis*(direction@axis);projected/=np.linalg.norm(projected)
            row['planar_projected_world_normal']=projected.tolist()
        constraint=dict(prior=planar_prior,anchor_side=anchor,
            selection='Smallest observed median source-surface residual; no evaluator error input',
            observed_common_width_axis=axis.tolist(),calibrated_perception=False)
    key='planar_projected_world_normal' if constraint else 'predicted_world_normal'
    lower=np.asarray(surfaces['positive'][key])
    upper=np.asarray(surfaces['negative'][key])
    if lower@normal<.9 or upper@normal>-.9:
        raise ValueError('Observed faces do not bracket the source specimen plane')
    middle=lower-upper;middle/=np.linalg.norm(middle)
    cross=np.cross(middle,normal);angle=float(np.arccos(np.clip(middle@normal,-1.,1.)))
    if angle>np.deg2rad(6.):raise ValueError('Observed plane correction exceeds six degrees')
    vector=cross*(angle/max(np.linalg.norm(cross),1e-12))
    rotation=Rotation.from_rotvec(vector).as_matrix()
    return dict(scope=__doc__,rotation_vector_world_rad=vector.tolist(),rotation_matrix=rotation.tolist(),
        correction_degrees=float(np.rad2deg(angle)),observed_midplane_normal=middle.tolist(),
        target_sample_normal=normal.tolist(),surfaces=surfaces,planar_constraint=constraint,
        retained_surface_rotation_is_hypothesis=True,contact_precision_qualified=False,
        native_object_state_input=False)
