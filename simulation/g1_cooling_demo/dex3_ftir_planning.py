"""Plan a Dex3 approach from encoders, native depth and a public room map.

No posed instrument model, physical object state or stored path is consumed.
The sampled clearance screen does not certify unseen surfaces or execution.
"""
import mujoco
import numpy as np
import trimesh
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from dex3_ftir_hand import Dex3PointingHand
from ftir_hand import ArmIK
from joint_rrt import plan as plan_rrt
from robot_source_meshes import robot_source_meshes, source_adjacency
from source_proximity import SourceClearance
from tool_approach_planning import depth_surface


def split_target_cap(surface,center,normal,row,radius=.006):
    """Partition triangles at the observed cap boundary without eroding it."""
    row=np.asarray(row);row=row-normal*(row@normal);row/=np.linalg.norm(row)
    basis=np.column_stack([row,np.cross(normal,row),normal])
    local=(surface.vertices-center)@basis;triangles=local[surface.faces]
    extent=np.array([radius,radius,.0025])
    near=np.all(triangles.max(axis=1)>=-extent,axis=1)&np.all(triangles.min(axis=1)<=extent,axis=1)
    planes=[(np.array([np.cos(t),np.sin(t),0.]),radius*np.cos(np.pi/32)) for t in np.arange(32)*2*np.pi/32]
    planes += [(np.array([0.,0.,1.]),.0025),(np.array([0.,0.,-1.]),.0025)]
    inside=[];outside=[]
    def clip(poly,axis,limit,keep_inside):
        result=[]
        for first,last in zip(poly,np.roll(poly,-1,axis=0)):
            a=float(first@axis-limit);b=float(last@axis-limit)
            ka=a<=0 if keep_inside else a>=0;kb=b<=0 if keep_inside else b>=0
            if ka:result.append(first)
            if ka!=kb:result.append(first+(last-first)*(a/(a-b)))
        return np.asarray(result)
    def retain(poly,destination):
        if len(poly)>=3:
            destination.extend(np.array([poly[0],poly[i],poly[i+1]]) for i in range(1,len(poly)-1))
    for triangle in triangles[near]:
        poly=triangle
        for axis,limit in planes:
            if len(poly)<3:break
            retain(clip(poly,axis,limit,False),outside);poly=clip(poly,axis,limit,True)
        retain(poly,inside)
    def from_triangles(parts):
        points=np.asarray(parts).reshape(-1,3)@basis.T+center
        return trimesh.Trimesh(vertices=points,faces=np.arange(len(points)).reshape(-1,3),process=False)
    if not inside:return None,None
    remaining=trimesh.Trimesh(vertices=surface.vertices,faces=surface.faces[~near],process=False)
    remaining.remove_unreferenced_vertices()
    if outside:remaining=trimesh.util.concatenate([remaining,from_triangles(outside)])
    return remaining,from_triangles(inside)


class ObservedKeyApproach:
    def __init__(self, model, estimated, depth,hand_q=None,exterior_prior=None,housing_clearance=.002,plan_waist=False,
                 refine_ik=False):
        if not .002<=housing_clearance<=.02:raise ValueError('Housing planning margin outside 2–20 mm')
        self.housing_clearance=float(housing_clearance)
        self.m, self.d = model, mujoco.MjData(model)
        self.d.qpos[:] = estimated.qpos
        mujoco.mj_forward(model, self.d)
        self.initial = self.d.qpos.copy()
        self.ik = ArmIK(model,with_waist=plan_waist)
        self.plan_waist=bool(plan_waist)
        self.refine_ik=bool(refine_ik)
        self.hand = Dex3PointingHand(model,hand_q)
        self.exterior_prior=exterior_prior;self.registration=None
        self.source = robot_source_meshes(model, visual_groups=(1, 2))
        self.robot = trimesh.collision.CollisionManager()
        for name, mesh in self.source.items():
            body = self.d.body(name)
            transform = np.eye(4)
            transform[:3, :3], transform[:3, 3] = body.xmat.reshape(3, 3), body.xpos
            self.robot.add_object(name, mesh, transform)
        self.environment = trimesh.collision.CollisionManager()
        meshes = {}
        for g in range(model.ngeom):
            if model.body(model.geom_bodyid[g]).name != 'lab_architecture' or model.geom_group[g] != 2:
                continue
            mid = model.geom_dataid[g]
            va, vn = model.mesh_vertadr[mid], model.mesh_vertnum[mid]
            fa, fn = model.mesh_faceadr[mid], model.mesh_facenum[mid]
            mesh = trimesh.Trimesh(vertices=model.mesh_vert[va:va+vn],
                                  faces=model.mesh_face[fa:fa+fn], process=False)
            transform = np.eye(4)
            transform[:3, :3] = self.d.geom_xmat[g].reshape(3, 3)
            transform[:3, 3] = self.d.geom_xpos[g]
            points = mesh.vertices @ transform[:3, :3].T + transform[:3, 3]
            if np.any(points.max(0) < self.initial[:3]-1.3) or np.any(points.min(0) > self.initial[:3]+1.3):
                continue
            name = 'architecture::'+model.geom(g).name
            meshes[name] = mesh
            self.environment.add_object(name, mesh, transform)
        camera = model.camera('head_depth').id
        transform = np.eye(4)
        transform[:3, :3] = self.d.cam_xmat[camera].reshape(3, 3)
        transform[:3, 3] = self.d.cam_xpos[camera]
        surface = depth_surface(depth, transform, float(model.cam_fovy[camera]))
        points = surface.vertices
        keep = np.all(abs(points-self.initial[:3]) < 1.2, axis=1) & (points[:, 2] > .82)
        faces = surface.faces[np.all(keep[surface.faces], axis=1)]
        if not len(faces):
            raise ValueError('No observed instrument surface')
        surface = trimesh.Trimesh(vertices=points, faces=faces, process=False)
        surface.remove_unreferenced_vertices()
        meshes['observed_depth_surface'] = surface
        self.environment_meshes=meshes
        self.environment.add_object('observed_depth_surface', surface)
        self.observed_faces = len(faces)
        self.clearance = SourceClearance(model, self.d, self.robot, self.source,
            self.environment, meshes, list(self.ik.joints), source_adjacency(model, self.source),
            check_fixed_environment=False)
        self.last_clearance = None
        # The official collision hull of the wrist cuff reaches beyond its
        # visual mesh. Visual-mesh adjacency alone missed this articulation
        # in the actual walking-to-ENTER handoff. Screen the source hulls too.
        self.wrist_pair=tuple(model.geom(n).id for n in
            ['right_wrist_roll_link_collision_0','dex3_right_geom_1'])
        self.wrist_clearance_m=.0005

    def solve_wrist(self,target,rotation,seed):
        arm,pe,re=self.ik.solve(self.d,target,rotation,seed)
        if not self.refine_ik or (pe<=.001 and re<=.025):return arm,pe,re
        probe=self.ik.data;probe.qpos[:]=self.d.qpos
        def residual(q):
            probe.qpos[self.ik.qa]=q;mujoco.mj_kinematics(self.m,probe)
            wrist=probe.site('right_wrist_reference')
            return np.r_[(wrist.xpos-target)/.01,
                Rotation.from_matrix(rotation@wrist.xmat.reshape(3,3).T).as_rotvec()/.1,
                .0001*(q-seed)]
        best=(arm,pe,re)
        for initial in [arm,seed]:
            fit=least_squares(residual,np.clip(initial,self.ik.low,self.ik.high),
                bounds=(self.ik.low,self.ik.high),max_nfev=200,ftol=1e-9,xtol=1e-9,gtol=1e-9)
            e=residual(fit.x);position=float(np.linalg.norm(e[:3])*.01);angle=float(np.linalg.norm(e[3:6])*.1)
            if position/.001+angle/.025<best[1]/.001+best[2]/.025:best=(fit.x,position,angle)
            if position<=.001 and angle<=.025:break
        return best

    def valid(self, arm, contact=False):
        self.d.qpos[:] = self.initial
        self.d.qpos[self.ik.qa] = arm
        mujoco.mj_kinematics(self.m, self.d)
        mujoco.mj_comPos(self.m, self.d)
        wrist_distance=float(mujoco.mj_geomDistance(self.m,self.d,*self.wrist_pair,.05,None))
        if wrist_distance<self.wrist_clearance_m:
            self.last_clearance=dict(clear=False,kind='native_wrist_hand_clearance',
                parts=['right_wrist_roll_link_collision_0','dex3_right_geom_1'],
                distance_m=wrist_distance,required_distance_m=self.wrist_clearance_m)
            return False
        margins={(body,obstacle):self.housing_clearance for body in self.source if body!=self.hand.body_name
                 for obstacle in self.environment_meshes if obstacle.startswith('registered_exterior_')}
        if contact:margins[(self.hand.body_name,'observed_depth_surface')]=.0005
        self.last_clearance = self.clearance.check(.002,allow_intended_contacts=contact,
            environment_margins=margins)
        return self.last_clearance['clear']

    def build(self, detection, label='BACKGROUND', press_depth=.001):
        if not .0005<=press_depth<=.002:raise ValueError('Invalid commanded press depth')
        normal = np.asarray(detection['outward_normal'])
        center = np.asarray(detection['buttons'][label])
        # Separate only the observed target cap. The distal index may contact
        # this small patch; it must still clear the remaining instrument and
        # every other robot part must clear the cap itself.
        if self.exterior_prior:
            from ftir_exterior_prior import register
            meshes,self.registration=register(self.exterior_prior,detection)
            for name,mesh in meshes.items():
                self.environment_meshes[name]=mesh;self.environment.add_object(name,mesh)
        surface=self.environment_meshes['observed_depth_surface']
        remaining,cap=split_target_cap(surface,center,normal,np.asarray(detection['row_direction']))
        if cap is None:return dict(planned=False,reason='observed_target_cap_patch_missing')
        self.environment.remove_object('observed_depth_surface')
        for name,patch in [('observed_depth_surface',remaining),('observed_target_key_patch',cap)]:
            self.environment_meshes[name]=patch
            self.environment.add_object(name,patch)
        self.clearance=SourceClearance(self.m,self.d,self.robot,self.source,self.environment,
            self.environment_meshes,list(self.ik.joints),source_adjacency(self.m,self.source),
            check_fixed_environment=False,
            allowed_environment_pairs=[(self.hand.body_name,'observed_target_key_patch')])
        home = self.initial[self.ik.qa].copy()
        rows = []
        if not self.valid(home):
            return dict(planned=False, reason='initial_arm_clearance', detail=self.last_clearance)
        # Prefer a near-normal press when reachable. A highly oblique index
        # puts the folded proximal fingers low against the panel's shoulder.
        for lean in [0., .2, .4, .6, .8]:
            for roll in [np.pi, np.pi-.3, np.pi+.3, 0.]+([np.pi/2,-np.pi/2] if self.refine_ik else []):
                self.valid(home)
                contact_wrist, rotation, point = self.hand.at_surface(
                    center, normal, detection['row_direction'], lean, roll)
                target = contact_wrist+.03*normal
                arm, pe, re = self.solve_wrist(target,rotation,home)
                row = dict(lean_rad=lean, roll_rad=roll, position_error_m=pe, rotation_error_rad=re)
                rows.append(row)
                if pe > .001 or re > .025:
                    row['failure'] = 'endpoint_ik'
                    continue
                if not self.valid(arm):
                    row.update(failure='endpoint_clearance', detail=self.last_clearance)
                    continue
                # Checking only the 30 mm standoff misses proximal fingers
                # sweeping into a neighbouring housing during the press.
                # Include the final commanded press with only the bounded
                # target-cap contact exception, never the rest of the device.
                stroke_arm=arm.copy();stroke=[];stroke_clear=True
                for distance in np.linspace(.03,-press_depth,33):
                    goal=contact_wrist+distance*normal
                    stroke_arm,stroke_pe,stroke_re=self.solve_wrist(goal,rotation,stroke_arm)
                    if stroke_pe>.001 or stroke_re>.025:
                        row.update(failure='press_stroke_ik',distance_to_cap_m=float(distance),
                                   position_error_m=stroke_pe,rotation_error_rad=stroke_re)
                        stroke_clear=False;break
                    if not self.valid(stroke_arm,contact=distance<=.003):
                        row.update(failure='press_stroke_clearance',distance_to_cap_m=float(distance),
                                   detail=self.last_clearance)
                        stroke_clear=False;break
                    stroke.append(stroke_arm.tolist())
                if not stroke_clear:continue
                path, metrics = plan_rrt(home, arm, self.ik.low, self.ik.high,
                    self.valid, seed=7363, iterations=3000)
                row['rrt'] = metrics
                if path is None:
                    continue
                return dict(planned=True, label=label, arm_path_rad=[q.tolist() for q in path],
                    surface_m=center.tolist(), normal=normal.tolist(),
                    contact_wrist_m=contact_wrist.tolist(), wrist_rotation=rotation.tolist(),
                    screened_press_stroke_rad=stroke,screened_commanded_press_depth_m=press_depth,
                    intended_contact_patch_radius_m=.006,
                    near_contact_distal_clearance_m=.0005,other_body_clearance_m=.002,
                    noncontact_body_housing_clearance_m=self.housing_clearance,
                    intended_index_housing_clearance_m=.002,
                    planned_waist_joints=self.plan_waist,
                    bounded_ik_refinement=self.refine_ik,
                    intended_contact_parts=[self.hand.body_name,'observed_target_key_patch'],
                    wrist_local_contact_m=point.tolist(), lean_rad=lean, roll_rad=roll,
                    attempts=rows, observed_faces=self.observed_faces,
                    exterior_registration=self.registration,
                    clearance_metrics=self.clearance.metrics(), physical_execution=False,
                    unobserved_free_space_certified=False)
        return dict(planned=False, attempts=rows, observed_faces=self.observed_faces,
                    exterior_registration=self.registration)
