"""Level and replace a held coupon using its observed pose relative to the wrist.

The pickup is inherited unchanged. Two native RGB-D observations, after lift
and after leveling, determine the return transform. No object truth is input.
"""
import numpy as np
from scipy.spatial.transform import Rotation

from coupon_camera_observation import observe
from retained_rim_controller import RimCycle, smooth


def align_normal(source,target):
    source=np.asarray(source,dtype=float);source/=np.linalg.norm(source)
    target=np.asarray(target,dtype=float);target/=np.linalg.norm(target)
    angle=float(np.arccos(np.clip(source@target,-1.,1.)))
    if angle>.2:raise RuntimeError('Observed coupon tilt exceeds the declared 0.2 rad return range')
    axis=np.cross(source,target)
    return Rotation.from_rotvec(axis*(angle/max(np.linalg.norm(axis),1e-12))).as_matrix(),angle


class ObservedRimReturn(RimCycle):
    def __init__(self,model,own,torque,prior,memory,commands,*,worktop_geom,return_clearance_m=.0002,**kwargs):
        super().__init__(model,own,torque,prior,memory,commands,**kwargs)
        if self.grip_feedback is None or self.lift_start_s!=17.:
            raise ValueError('Observed return currently requires the verified 17 s lift and load feedback')
        if not .0001<=return_clearance_m<=.0005:
            raise ValueError('Return clearance must be 0.1 to 0.5 mm above the observed copper plane')
        self.worktop_geom=worktop_geom
        self.destination=np.asarray(memory['observed_specimen_center_m'])+return_clearance_m*self.normal
        self.return_clearance_m=return_clearance_m
        self.level_plan=None;self.return_plan=None;self.observation_events=[]
        self.duration=36.;self.grip_feedback.release_start_s=27.

    def wants_sample_image(self,t):
        return self.wants_sample_at_motion_time(t)

    def wants_sample_at_motion_time(self,t):
        return (20.-1e-8<=t<=20.5+1e-8 and self.level_plan is None) or \
            (22.5-1e-8<=t<=23.+1e-8 and self.return_plan is None)

    def observe_sample(self,t,images):
        if not self.wants_sample_at_motion_time(t):raise ValueError('Unrequested sample image')
        result=observe(self.m,self.d,images['head_rgb'],images['head_depth'],self.worktop_geom)
        event=dict(time_s=float(t),observation=result,accepted=False,native_object_state_input=False)
        self.observation_events.append(event)
        if not result['candidate_found']:return
        sample=result['candidate'];center=np.asarray(sample['center_m']);normal=np.asarray(sample['normal_toward_camera'])
        wrist=self.d.site('right_wrist_reference');position=wrist.xpos.copy();rotation=wrist.xmat.reshape(3,3).copy()
        relative=rotation.T@(center-position)
        if not .04<=np.linalg.norm(relative)<=.25:raise RuntimeError('Observed coupon is outside the declared held-tool reach')
        correction,angle=align_normal(normal,self.normal)
        target_rotation=correction@rotation
        start_position=self.goal_position.copy();start_rotation=self.goal_rotation.copy()
        leveling=self.level_plan is None
        target_center=center if leveling else self.destination
        target_position=target_center-target_rotation@relative
        if np.linalg.norm(target_position-start_position)>.04:raise RuntimeError('Observed return correction exceeds 4 cm')
        plan=dict(start_time_s=float(t) if leveling else max(23.,float(t)),end_time_s=22. if leveling else 27.,
            start_position_m=start_position.tolist(),start_rotation=start_rotation.tolist(),
            target_position_m=target_position.tolist(),target_rotation=target_rotation.tolist(),
            observed_center_m=center.tolist(),observed_normal=normal.tolist(),
            sample_in_wrist_m=relative.tolist(),normal_correction_rad=angle)
        if leveling:self.level_plan=plan
        else:self.return_plan=plan
        event.update(accepted=True,phase='level' if leveling else 'replace',plan=plan)

    @staticmethod
    def interpolated(plan,t):
        f=smooth((t-plan['start_time_s'])/(plan['end_time_s']-plan['start_time_s']))
        start=np.asarray(plan['start_position_m']);target=np.asarray(plan['target_position_m'])
        r0=np.asarray(plan['start_rotation']);r1=np.asarray(plan['target_rotation'])
        turn=Rotation.from_matrix(r1@r0.T).as_rotvec()
        return (1-f)*start+f*target,Rotation.from_rotvec(f*turn).as_matrix()@r0

    def wrist_target(self,t,position,rotation):
        if t<20. or self.level_plan is None:
            if t>20.5+1e-8:raise RuntimeError('No accepted held-coupon observation before leveling')
            return super().wrist_target(min(t,20.),position,rotation)
        if t<23. or self.return_plan is None:
            if t>23.+1e-8:raise RuntimeError('No accepted coupon observation after leveling')
            return self.interpolated(self.level_plan,t)
        position,rotation=self.interpolated(self.return_plan,t)
        position+=self.outward*.004*smooth((t-30.)/2.)+self.normal*.01*smooth((t-32.)/3.)
        return position,rotation

    def schedule(self):
        return dict(lower_outside=[1.,5.],insert=[5.,7.],close=[8.,17.],lift=[17.,20.],
            level_observation=[20.,20.5],level=[20.,22.],return_observation=[22.5,23.],
            replace=[23.,27.],open=[27.,29.],withdraw=[30.,32.],raise_clear=[32.,35.],end=self.duration)
