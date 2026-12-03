"""Continuous pickup/carry actor with a live active inspection and specimen cycle.

This variant inherits the actual arrival's own estimate and motor command. Its
inspection and specimen controllers share the live plant; no recorded object
state, saved motion, or successful initialized episode enters control.
"""
import argparse
import json
from pathlib import Path
import pickle
import sys

import mujoco
import numpy as np
from scipy.spatial.transform import Rotation

from active_inspection_sample_suffix import ActiveInspectionSampleSuffix
from held_arm_approach import HeldArmApproach
from held_arm_planning import screen_paths
from pickup_groot_actor import ToolActor as PickupActor


class ToolActor(PickupActor):
    def __init__(self,model,prior):
        super().__init__(model,prior)
        if self.rim_request is None:raise ValueError('Continuous active inspection requires a specimen request')
        self.active_request=dict(self.stand_request['active_retained_inspection'])
        self.active_suffix=None;self.active_started=None;self.active_events=[];self.active_pending=False

    def observe_rim(self,obs):
        # The original arm has just finished. arm_update receives its freshly
        # computed command before constructing the additional inspection.
        self.active_pending=True
        return False

    def start_active_inspection(self,obs,torque,events):
        request=self.active_request;shift=np.asarray(request['shift_world_m'],dtype=float)
        roll=float(request['roll_about_nominal_tool_axis_degrees']);seconds=float(request['motion_seconds'])
        if shift.shape!=(3,) or not np.isfinite(shift).all() or np.linalg.norm(shift)>.12:
            raise ValueError('Active inspection shift exceeds the declared 12 cm envelope')
        if not np.isfinite(roll) or abs(roll)>30. or not 6.<=seconds<=20.:
            raise ValueError('Active inspection rotation/duration exceeds its declared envelope')
        own=mujoco.MjData(self.m);own.qpos[:]=self.arm.d.qpos;own.qvel[:]=self.arm.d.qvel;mujoco.mj_forward(self.m,own)
        q=own.qpos.copy();v=own.qvel.copy();wrist=own.site('right_wrist_reference')
        rotation=wrist.xmat.reshape(3,3).copy()
        relative=np.linalg.inv(self.arm_prior['grasp_geometry']['source_tool_from_wrist'])
        axis=rotation@relative[:3,0]
        target_rotation=Rotation.from_rotvec(np.deg2rad(roll)*axis).as_matrix()@rotation
        target=np.r_[wrist.xpos+shift,Rotation.from_matrix(target_rotation).as_quat(scalar_first=True)]
        paths,planning=screen_paths(self.m,own,self.arm_prior,self.mesh,target,heights=(0.,),joint_space=True)
        if '0.000' not in paths:raise RuntimeError('No source-clear active inspection from this arrival')
        path=paths['0.000'];joints=self.m.actuator_trnid[:,0];qa=self.m.jnt_qposadr[joints]
        arm=[i for i,j in enumerate(joints) if self.m.joint(j).name.startswith('right_') and '_hand_' not in self.m.joint(j).name]
        margin=float(np.min(np.minimum(path[-1,qa[arm]]-self.m.jnt_range[joints[arm],0],
            self.m.jnt_range[joints[arm],1]-path[-1,qa[arm]])))
        if margin<.08:raise RuntimeError('Active inspection endpoint exceeds the original joint-margin bound')
        inspection=HeldArmApproach(self.m,q,v,torque,None,None,self.tool_mass,self.tool_com,
            motion_seconds=seconds,authored_path=path,visual_map_feedback=True)
        shape=Path(self.arm_prior.get('tool_shape_path','/model/known_objects/tool_shape.glb'))
        self.active_suffix=ActiveInspectionSampleSuffix(self.m,inspection,self.arm_prior,shape,self.stand_request)
        self.active_started=float(obs['time_s'])
        self.active_events=list(events)+[dict(kind='sensor_based_active_inspection_handoff',time_s=self.active_started,
            request=request,target_position_m=target[:3].tolist(),target_rotation_matrix=target_rotation.tolist(),
            minimum_endpoint_joint_margin_rad=margin,planning=planning,sampled_states=len(path),
            plant_reset=False,object_pose_input=False)]

    def active_update(self,obs):
        packet={k:obs[k] for k in ['joint_position','joint_velocity','imu_quaternion','imu_gyro']}
        packet.update(time_s=float(obs['time_s'])-self.active_started,depth=obs['head_depth'])
        images=None
        if obs['sample_head_depth'] is not None:
            images=dict(head_rgb=obs['sample_head_rgb'],head_depth=obs['sample_head_depth'])
        torque=self.active_suffix.torque(packet,images)
        events=list(self.active_events)
        for original in self.active_suffix.events:
            event=dict(original,time_s=original['time_s']+self.active_started)
            if event.get('kind')=='sensor_based_active_rim_observation':event['kind']='sensor_based_rim_observation'
            events.append(event)
        self.phase=('station_active_inspection' if self.active_suffix.stage=='active_tool_inspection' else self.active_suffix.stage)
        return dict(torque=torque,error=None,failure=None,phase=self.phase,complete=self.active_suffix.finished,
            events=events,hold_phase_entered=True,tool_return_credited=False,
            sample_rgbd_requested=self.active_suffix.sample_rgbd_requested,
            accepted_tool_frames=len(self.poses),groot_started_s=self.groot_started)

    def arm_update(self,obs,preceding_torque,events):
        if self.active_suffix is not None:return self.active_update(obs)
        response=super().arm_update(obs,preceding_torque,events)
        if self.active_pending:
            self.start_active_inspection(obs,response['torque'],response['events'])
            return self.active_update(obs)
        return response

    def update(self,obs):
        if set(obs)!=self.fields:raise ValueError('Unexpected sensor fields')
        if self.active_suffix is not None:return self.active_update(obs)
        return super().update(obs)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--model',required=True)
    p.add_argument('--prior',default='/model/policy/tool_prior.json');a=p.parse_args()
    actor=ToolActor(mujoco.MjModel.from_xml_path(a.model),json.loads(Path(a.prior).read_text()))
    try:
        while True:
            try:packet=pickle.load(sys.stdin.buffer)
            except EOFError:break
            try:response=actor.update(packet)
            except Exception as error:response=dict(torque=np.zeros(actor.m.nu),error=str(error),phase=actor.phase)
            pickle.dump(response,sys.stdout.buffer,protocol=5);sys.stdout.buffer.flush()
            if response['error']:break
    finally:
        if actor.active_suffix is not None:actor.active_suffix.close()


if __name__=='__main__':main()
