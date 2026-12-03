"""Separate squeezed distal arms by observed surfaces, not rest-pose side signs.

This experimental observer uses two independently supported planes in the
original depth cloud. It keeps the original 100-point, surface residual,
inlier and terminal depth-edge gates. Source planarity constrains a shared
width axis; it never supplies a missing tip or unseen surface.
"""
import numpy as np
from scipy.optimize import least_squares

from distal_tweezer_observation import DistalTweezerObservation


def separate(points, nominal):
    """Deterministic two-plane consensus in the same 33 mm distal search ROI."""
    local=(np.asarray(points)-nominal[:3,3])@nominal[:3,:3]
    ids=np.flatnonzero((local[:,0]>=-.008)&(local[:,0]<=.033))
    cloud=local[ids];X=np.c_[cloud[:,0],cloud[:,2],np.ones(len(cloud))]
    remain=np.ones(len(cloud),dtype=bool);fits=[];rng=np.random.default_rng(710)
    for _ in range(2):
        available=np.flatnonzero(remain)
        if len(available)<3:break
        best=None
        for _ in range(2000):
            chosen=rng.choice(available,3,replace=False)
            if np.linalg.cond(X[chosen])>1e5:continue
            coef=np.linalg.solve(X[chosen],cloud[chosen,1])
            if np.max(abs(coef[:2]))>.5:continue
            distances=abs(X@coef-cloud[:,1])/np.sqrt(1+sum(coef[:2]**2))
            mask=remain&(distances<.00015);count=int(mask.sum())
            if best is None or count>best[0]:best=(count,coef,mask)
        if best is None or best[0]<3:break
        _,coef,mask=best
        for _ in range(3):
            coef=np.linalg.lstsq(X[mask],cloud[mask,1],rcond=None)[0]
            distances=abs(X@coef-cloud[:,1])/np.sqrt(1+sum(coef[:2]**2))
            mask=remain&(distances<.00015)
            if mask.sum()<3:break
        if mask.sum()<3:break
        fits.append(dict(indices=ids[mask],plane_y_from_xz=coef))
        remain &= ~mask
    # Side identity comes from observed ordering toward the wider, proximal
    # part of the common ROI. Reject intersecting/reversed assignments.
    fits.sort(key=lambda p:float(p['plane_y_from_xz']@np.array([.03,.005,1.])))
    if len(fits)!=2:return {},dict(two_surfaces_found=False,roi_points=len(ids))
    low,high=(row['plane_y_from_xz'] for row in fits)
    separation=float((high-low)@np.array([.03,.005,1.]))
    if separation<.0005:return {},dict(two_surfaces_found=False,reason='unresolved_surface_separation')
    normal=[np.array([-c[0],1.,-c[1]]) for c in [low,high]]
    width=np.cross(*normal);magnitude=float(np.linalg.norm(width))
    if magnitude<.02:return {},dict(two_surfaces_found=False,reason='shared_width_axis_not_observable')
    width/=magnitude
    if width[2]<0.:width=-width
    if width[2]<np.cos(np.deg2rad(20.)):
        return {},dict(two_surfaces_found=False,reason='observed_width_axis_outside_search_envelope')
    assigned={side:dict(**row,plane_normal_world=nominal[:3,:3]@n/np.linalg.norm(n))
        for side,row,n in zip(['negative','positive'],fits,normal)}
    return assigned,dict(two_surfaces_found=True,roi_points=len(ids),
        consensus_distance_m=.00015,observed_proximal_surface_separation_m=separation,
        common_width_axis_world=(nominal[:3,:3]@width).tolist(),
        observed_point_counts={side:len(row['indices']) for side,row in assigned.items()})


class ObservedSurfaceDistalObservation(DistalTweezerObservation):
    def __init__(self, scene, planar_prior):
        super().__init__(scene)
        if planar_prior.get('source_hinge_count')!=46 or planar_prior.get('native_joint_state_read') is not False:
            raise ValueError('An explicit public 46-hinge planarity prior is required')
        if planar_prior.get('common_width_axis_in_source')!=[0.,0.,1.]:
            raise ValueError('Unexpected source width axis')
        self.planar_prior=dict(planar_prior)

    def fit_surface(self, side, points, nominal, plane_normal, width_axis, camera_position):
        mesh=self.parts[side];tree=self.fitters[side].tree
        visible_sign=1. if (np.asarray(camera_position)-points.mean(0))@plane_normal>=0. else -1.
        normal=plane_normal*visible_sign
        faces=visible_sign*mesh.face_normals[:,1]>.85
        source=np.average(mesh.face_normals[faces],axis=0,weights=mesh.area_faces[faces])
        source[2]=0.;source/=np.linalg.norm(source)
        width=np.asarray(width_axis);width/=np.linalg.norm(width)
        normal-=width*(normal@width);normal/=np.linalg.norm(normal)
        rotation=np.column_stack([np.cross(normal,width),normal,width])@np.column_stack([
            np.cross(source,[0.,0.,1.]),source,[0.,0.,1.]]).T
        expected_tip=nominal[:3,:3]@self.centers[side]+nominal[:3,3]
        start=expected_tip-rotation@self.centers[side]
        # Longitudinal surface translation is unobservable: leave it at the
        # search prior until the actual terminal depth edge is accepted.
        def residual(offset):
            translation=start+rotation[:,1:]@offset
            distances,_=tree.query((points-translation)@rotation)
            return distances
        fit=least_squares(residual,np.zeros(2),bounds=(-.015,.015),
            loss='huber',f_scale=.0005,max_nfev=100,xtol=1e-10,ftol=1e-10,gtol=1e-10)
        translation=start+rotation[:,1:]@fit.x;dist=residual(fit.x)
        return dict(position_m=translation.tolist(),rotation_matrix=rotation.tolist(),
            median_surface_distance_m=float(np.median(dist)),inlier_fraction=float(np.mean(dist<.0015)),
            score_m2=float(np.mean(np.minimum(dist,.005)**2)),iterations=fit.nfev,
            common_axis_observed_from_two_surfaces=True,axial_position_requires_observed_terminal_edge=True)

    def detect(self, points, nominal, *, depth=None, world_from_camera=None, fovy=None):
        points=np.asarray(points,dtype=float);nominal=np.asarray(nominal,dtype=float)
        assigned,grouping=separate(points,nominal);rows={}
        for side in ['negative','positive']:
            item=assigned.get(side);selected=points[item['indices']] if item is not None else np.empty((0,3))
            row=dict(visible_points=len(selected),candidate_found=False,tip_pose_qualified=False)
            if len(selected)<100:
                row['reason']='insufficient_independent_tip_surface';rows[side]=row;continue
            if depth is None or world_from_camera is None or fovy is None:
                row['reason']='native_terminal_edge_measurement_required';rows[side]=row;continue
            camera=np.asarray(world_from_camera);height,width=depth.shape
            fit=self.fit_surface(side,selected,nominal,item['plane_normal_world'],
                grouping['common_width_axis_world'],camera[:3,3])
            rotation=np.array(fit['rotation_matrix']);translation=np.array(fit['position_m'])
            focal=height/(2*np.tan(np.radians(fovy)/2))
            def project(world):
                point=(world-camera[:3,3])@camera[:3,:3]
                return np.array([width/2+focal*point[0]/(-point[2]),
                    height/2-focal*point[1]/(-point[2])]),-point[2]
            fitted=(selected-translation)@rotation;endpoint=selected[np.argmin(fitted[:,0])]
            pixel,z=project(endpoint);next_pixel,_=project(endpoint+.001*rotation[:,0])
            along=(next_pixel-pixel)/.001;pixels_per_m=float(np.linalg.norm(along));boundary=None
            if pixels_per_m>200.:
                outside=np.floor(pixel-3.*along/pixels_per_m).astype(int)
                if 0<=outside[0]<width and 0<=outside[1]<height:
                    outside_depth=float(depth[outside[1],outside[0]])
                    visible=bool(np.isfinite(outside_depth) and outside_depth>z+.005)
                    pitch=1./pixels_per_m
                    correction=float(fitted[:,0].min()-self.parts[side].bounds[0,0]-.5*pitch)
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
            surface=bool(fit['median_surface_distance_m']<.0007 and fit['inlier_fraction']>=.90)
            terminal=bool(boundary is not None and boundary['correction_applied'])
            row.update(fit=fit,tip_center_m=(rotation@self.centers[side]+translation).tolist(),
                terminal_boundary=boundary,surface_candidate_found=surface,terminal_observed=terminal,
                candidate_found=surface and terminal)
            rows[side]=row
        return dict(scope=__doc__,sides=rows,both_visible=all(row['candidate_found'] for row in rows.values()),
            observed_surface_grouping=grouping,public_planar_prior=self.planar_prior,
            contact_precision_qualified=False)
