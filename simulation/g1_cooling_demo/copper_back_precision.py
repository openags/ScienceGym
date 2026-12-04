"""Fit copper-back plane orientation from interior RGB-D pixels.

Registered silhouette pixels may mix copper color with a neighboring depth
surface. Estimate the plane from eroded copper-mask interiors, then retain
only surface points close to that observed plane for the circle boundary.
The original radius, visibility, filling and pose acceptance bounds remain.
This detector alone cannot qualify placement or native physical support.
"""
import numpy as np
from scipy.ndimage import binary_dilation,binary_erosion,label
from scipy.spatial import ConvexHull,QhullError

from optical_coupon_observation import observed_plane_inliers


def detect(rgb,depth,world_from_depth_camera,world_from_rgb_camera,depth_fovy,rgb_fovy,bounds,radius_m=.0125):
    rgb=np.asarray(rgb);depth=np.asarray(depth,dtype=float)
    if rgb.ndim!=3 or rgb.shape[2]!=3 or depth.ndim!=2 or min(depth.shape)<3:
        raise ValueError('A calibrated RGB-D pair is required')
    D=np.asarray(world_from_depth_camera,dtype=float);C=np.asarray(world_from_rgb_camera,dtype=float)
    lower,upper=np.asarray(bounds,dtype=float)
    if D.shape!=(4,4) or C.shape!=(4,4) or not np.isfinite(np.r_[D.ravel(),C.ravel(),lower,upper,radius_m,depth_fovy,rgb_fovy]).all():
        raise ValueError('Finite camera calibration and bounds are required')
    if not .005<=radius_m<=.025 or not 1.<depth_fovy<170. or not 1.<rgb_fovy<170. or np.any(lower>=upper):
        raise ValueError('Invalid declared disk/camera/workspace geometry')
    h,w=depth.shape;rh,rw=rgb.shape[:2];fy=h/(2*np.tan(np.deg2rad(depth_fovy/2)))
    y,x=np.mgrid[:h,:w];safe=np.where(np.isfinite(depth)&(depth>0.),depth,0.)
    local=np.stack([(x+.5-w/2)*safe/fy,-(y+.5-h/2)*safe/fy,-safe],axis=-1)
    world=local@D[:3,:3].T+D[:3,3];color_local=(world-C[:3,3])@C[:3,:3];z=-color_local[:,:,2]
    f=rh/(2*np.tan(np.deg2rad(rgb_fovy/2)))
    u=np.rint(rw/2-.5+f*color_local[:,:,0]/np.maximum(z,1e-9)).astype(int)
    v=np.rint(rh/2-.5-f*color_local[:,:,1]/np.maximum(z,1e-9)).astype(int)
    valid=np.isfinite(depth)&(depth>.05)&(depth<2.)&(z>.05)&(u>=0)&(u<rw)&(v>=0)&(v<rh)
    valid &= np.all((world>=lower)&(world<=upper),axis=-1)
    color=np.zeros((h,w,3));color[valid]=rgb[v[valid],u[valid],:3]
    red,green,blue=np.moveaxis(color,-1,0);mask=valid&(red>12)&(red>1.35*green)&(green>1.20*blue)
    groups,count=label(binary_dilation(mask,structure=np.ones((3,3))),structure=np.ones((3,3)))
    records=[]
    for component in range(1,count+1):
        pixels=np.argwhere(mask&(groups==component));points=world[mask&(groups==component)]
        if len(points)<40:continue
        interior=mask&(groups==component)&binary_erosion(mask&(groups==component),structure=np.ones((3,3)))
        interior_points=world[interior]
        if len(interior_points)<40:
            records.append(dict(component=component,passed=False,reason='Insufficient interior copper surface'));continue
        interior_inliers=observed_plane_inliers(interior_points)
        if int(interior_inliers.sum())<40:
            records.append(dict(component=component,passed=False,reason='Insufficient interior planar surface'));continue
        stable=interior_points[interior_inliers];plane_origin=stable.mean(0)
        _,_,plane_axes=np.linalg.svd(stable-plane_origin,full_matrices=False)
        inliers=abs((points-plane_origin)@plane_axes[2])<.00005;retained=int(inliers.sum())
        if retained<max(40,.65*len(points)):
            records.append(dict(component=component,passed=False,reason='Insufficient observed planar surface'));continue
        points=points[inliers];pixels=pixels[inliers];origin=points.mean(0)
        axes=plane_axes;plane=(points-origin)@axes[:2].T
        try:
            hull=ConvexHull(plane);image_hull=ConvexHull(pixels)
        except QhullError:continue
        boundary=plane[hull.vertices]
        if len(boundary)<8:continue
        coefficients,_,rank,_=np.linalg.lstsq(np.c_[2*boundary,np.ones(len(boundary))],np.sum(boundary**2,axis=1),rcond=None)
        center=coefficients[:2];squared=coefficients[2]+center@center
        if rank<3 or squared<=0.:continue
        radius=float(np.sqrt(squared));radial=np.linalg.norm(boundary-center,axis=1)
        angles=np.sort(np.arctan2((boundary-center)[:,1],(boundary-center)[:,0]))
        arc=float(2*np.pi-np.max(np.diff(np.r_[angles,angles[0]+2*np.pi])))
        normal=axes[2].copy()
        if normal@(D[:3,3]-origin)<0.:normal=-normal
        plane_error=float(np.quantile(abs((points-origin)@normal),.95))
        radial_error=float(np.quantile(abs(radial-radius),.95))
        filled=min(1.,len(points)/max(1.,float(image_hull.volume)))
        checks=dict(source_radius=abs(radius-radius_m)<.0015,planar_surface=plane_error<.0006,
            circular_boundary=radial_error<.00075,visible_arc=arc>1.5*np.pi,filled_copper_face=filled>=.65)
        records.append(dict(component=component,passed=bool(all(checks.values())),checks=checks,
            observed_surface_pixels=len(points),observed_interior_pixels=len(stable),plane_from_interior_pixels=True,observed_boundary_pixels=len(boundary),center_m=(origin+center@axes[:2]).tolist(),
            normal_toward_camera=normal.tolist(),fitted_radius_m=radius,observed_arc_rad=arc,
            plane_error_p95_m=plane_error,circle_error_p95_m=radial_error,filled_copper_fraction=filled,
            boundary_uses_only_observed_points=True))
    candidates=[row for row in records if row['passed']]
    return dict(scope=__doc__,candidate_found=len(candidates)==1,ambiguous=len(candidates)>1,
        candidate=candidates[0] if len(candidates)==1 else None,components=records,source_radius_m=radius_m,
        estimated_surface='Observed uncoated copper back plane; not the painted-side face or specimen COM',
        native_object_pose_input=False,yaw_observable=False,runtime_manipulation_qualified=False)
