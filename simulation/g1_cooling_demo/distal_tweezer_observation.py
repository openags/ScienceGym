"""Fit each visible distal tweezer arm independently to public source CAD.

The known distal geometry is approximately rigid while the long steel arms
flex. Fits are observation candidates; missing surfaces or narrow viewpoints
must not be replaced with a guessed second tip or a simulator pose.
"""
import numpy as np
import trimesh

from tool_pose import ToolPose


class DistalTweezerObservation:
    def __init__(self, scene):
        self.parts={};self.fitters={};self.centers={}
        for side in ['negative','positive']:
            # Keep a source-shape buffer beyond the observed 33 mm ROI. A
            # cropped CAD ending inside that ROI attracts proximal surface
            # points to an artificial end face and biases the inferred tip.
            pieces=[mesh for name,mesh in scene.geometry.items()
                    if name.startswith(side+'_steel_arm_') and mesh.bounds[1,0]<=.044451]
            if not pieces:raise ValueError('Source CAD lacks independently named distal arms')
            mesh=trimesh.util.concatenate(pieces);self.parts[side]=mesh
            self.fitters[side]=ToolPose(mesh.vertices,mesh.faces)
            self.centers[side]=mesh.vertices[mesh.vertices[:,0]<=mesh.bounds[0,0]+1e-7].mean(axis=0)

    def detect(self, points, nominal, *, depth=None, world_from_camera=None, fovy=None):
        points=np.asarray(points,dtype=float);nominal=np.asarray(nominal,dtype=float)
        local=(points-nominal[:3,3])@nominal[:3,:3]
        rows={}
        for side,sign in [('negative',-1.),('positive',1.)]:
            mask=(local[:,0]>=-.008)&(local[:,0]<=.033)&(sign*local[:,1]>.0003)
            selected=points[mask]
            row=dict(visible_points=len(selected),candidate_found=False,tip_pose_qualified=False)
            if len(selected)<100:
                row['reason']='insufficient_independent_tip_surface';rows[side]=row;continue
            fit=self.fitters[side].refine(selected,nominal[:3,3],nominal[:3,:3])
            if fit is None:
                row['reason']='distal_surface_fit_failed';rows[side]=row;continue
            rotation=np.array(fit['rotation_matrix']);translation=np.array(fit['position_m'])
            # A straight arm's planar surfaces cannot constrain translation
            # along its length. Use an actually visible terminal depth edge;
            # reject an occluding hand/other arm instead of calling its edge
            # the tool tip. Pixel sampling leaves a declared half-pixel bound.
            boundary=None
            if depth is not None and world_from_camera is not None and fovy is not None:
                camera=np.asarray(world_from_camera);height,width=depth.shape
                focal=height/(2*np.tan(np.radians(fovy)/2))
                def project(world):
                    point=(world-camera[:3,3])@camera[:3,:3]
                    return np.array([width/2+focal*point[0]/(-point[2]),height/2-focal*point[1]/(-point[2])]),-point[2]
                fitted_local=(selected-translation)@rotation
                endpoint=selected[np.argmin(fitted_local[:,0])]
                pixel,z=project(endpoint);next_pixel,_=project(endpoint+.001*rotation[:,0])
                along=(next_pixel-pixel)/.001;pixels_per_m=float(np.linalg.norm(along))
                if pixels_per_m>200.:
                    outside=np.floor(pixel-3.*along/pixels_per_m).astype(int)
                    if 0<=outside[0]<width and 0<=outside[1]<height:
                        outside_depth=float(depth[outside[1],outside[0]])
                        visible=bool(np.isfinite(outside_depth) and outside_depth>z+.005)
                        pitch=1./pixels_per_m
                        correction=float(fitted_local[:,0].min()-self.parts[side].bounds[0,0]-.5*pitch)
                        boundary=dict(visible_terminal_edge=visible,depth_beyond_edge_m=outside_depth,
                            observed_surface_depth_m=float(z),axial_pixel_pitch_m=pitch,
                            half_pixel_sampling_bound_m=.5*pitch,proposed_axial_correction_m=correction,
                            correction_applied=visible and abs(correction)<.006)
                        if boundary['correction_applied']:
                            translation+=rotation[:,0]*correction
                            distance,_=self.fitters[side].tree.query((selected-translation)@rotation)
                            fit=dict(fit,position_m=translation.tolist(),
                                median_surface_distance_m=float(np.median(distance)),
                                inlier_fraction=float(np.mean(distance<.0015)),
                                score_m2=float(np.mean(np.minimum(distance,.005)**2)))
            center=rotation@self.centers[side]+translation
            surface_ok=bool(fit['median_surface_distance_m']<.0007 and fit['inlier_fraction']>=.90)
            terminal_observed=bool(boundary is not None and boundary['correction_applied'])
            row.update(fit=fit,tip_center_m=center.tolist(),terminal_boundary=boundary,
                surface_candidate_found=surface_ok,terminal_observed=terminal_observed,
                candidate_found=surface_ok and terminal_observed)
            if surface_ok and not terminal_observed:row['reason']='Longitudinal tip position is not resolved by an accepted visible terminal edge'
            rows[side]=row
        return dict(scope=__doc__,sides=rows,both_visible=all(row['candidate_found'] for row in rows.values()),
            contact_precision_qualified=False)
