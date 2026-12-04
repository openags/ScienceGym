"""Move from a sensed work stance to an observed rim without resetting the plant.

The two paths are planned at their actual control handoffs. Observed sample/tip
memory must come from the same episode. This controller ends at a no-contact
hover; a successful hover is not a sample pickup or complete experiment.
"""
import mujoco
import numpy as np

from held_arm_approach import HeldArmApproach
from held_arm_planning import screen_paths
from observed_rim_planning import plan_hover


class RetainedSampleApproach:
    def __init__(self,model,own,torque,prior,tool,memory,request):
        self.m=model;self.prior=prior;self.tool=tool;self.memory=memory;self.request=request
        if any(model.body(b).name in {'tweezer','optical_witness_white'} for b in range(model.nbody)):
            raise ValueError('Sample approach requires the public robot/static-map model')
        for key in ['work_motion_seconds','hover_motion_seconds']:
            if not 6.<=float(request[key])<=30.:raise ValueError('Invalid motion duration')
        if not 0.<=float(request.get('hover_waist_motion_limit_rad',0.))<=.05:
            raise ValueError('Hover waist adjustment must stay within 0.05 rad of the sensed pose')
        height=float(request['height_above_target_m'])
        if not .04<=height<=.12:raise ValueError('Work approach must stay 4 to 12 cm above the authored target')
        self.initial_sensor_qpos=own.qpos.copy();self.initial_sensor_qvel=own.qvel.copy()
        planning=mujoco.MjData(model);planning.qpos[:]=own.qpos;planning.qvel[:]=own.qvel;mujoco.mj_forward(model,planning)
        paths,rows=screen_paths(model,planning,prior,tool,request['authored_wrist_pose'],heights=[height],joint_space=True)
        key=f'{height:.3f}'
        if key not in paths:raise RuntimeError('No clear work approach from current sensed stance: '+str(rows))
        self.actor=self._controller(own,torque,paths[key],request['work_motion_seconds'])
        self.stage='work';self.stage_started=0.;self.last_time=None;self.finished=False
        self.events=[dict(kind='sensor_based_sample_work_handoff',time_s=0.,
            sampled_states=len(paths[key]),rows=rows,request=request,plant_reset=False,object_pose_input=False,
            initial_estimate_preserved=bool(np.array_equal(own.qpos,self.initial_sensor_qpos) and np.array_equal(own.qvel,self.initial_sensor_qvel)))]

    @property
    def d(self):return self.actor.d

    def _controller(self,own,torque,path,seconds):
        return HeldArmApproach(self.m,own.qpos.copy(),own.qvel.copy(),torque,None,None,
            self.prior['known_tool_mass_kg'],self.prior['known_tool_com_in_wrist_m'],
            authored_path=path,motion_seconds=float(seconds),position_integral_gain=2.,
            visual_map_feedback=True,heading_integral_gain=.5)

    def torque(self,packet):
        now=float(packet['time_s'])
        if self.last_time is not None and abs(now-self.last_time-.001)>1e-8:
            raise ValueError('Expected consecutive 1 ms sample-approach sensor packets')
        self.last_time=now
        local=dict(packet,time_s=now-self.stage_started)
        torque=self.actor.torque(local)
        if self.actor.finished and self.stage=='work':
            outside=float(self.request.get('hover_outside_rim_m',.002))
            paths,evidence=plan_hover(self.m,self.actor.d,self.prior,self.tool,self.memory,
                hover_m=float(self.request['hover_m']),outside_rim_m=outside)
            limit=float(self.request.get('hover_waist_motion_limit_rad',0.))
            if '0.000' not in paths and limit:
                failed=evidence
                paths,evidence=plan_hover(self.m,self.actor.d,self.prior,self.tool,self.memory,
                    hover_m=float(self.request['hover_m']),waist_motion_limit_rad=limit,outside_rim_m=outside)
                evidence['preceding_fixed_waist_attempt']=failed
            if '0.000' in paths and evidence.get('waist_motion_limit_rad'):
                qa=[int(self.m.joint('waist_'+n+'_joint').qposadr[0]) for n in ['yaw','roll','pitch']]
                change=float(np.max(abs(paths['0.000'][:,qa]-self.actor.d.qpos[qa])))
                if change>limit+1e-10:raise RuntimeError('Planned waist adjustment exceeded its declared bound')
                evidence['maximum_planned_waist_change_rad']=change
            if '0.000' not in paths:raise RuntimeError('No clear rim hover from the current sensed work pose: '+str(evidence['rows']))
            preceding=self.actor
            self.actor=self._controller(preceding.d,torque,paths['0.000'],self.request['hover_motion_seconds'])
            preceding.close();self.stage='hover';self.stage_started=now
            self.events.append(dict(kind='sensor_based_observed_rim_handoff',time_s=now,plan=evidence,
                sampled_states=len(paths['0.000']),plant_reset=False,object_pose_input=False))
            torque=self.actor.torque(dict(packet,time_s=0.))
        self.finished=self.stage=='hover' and self.actor.finished
        return torque

    def close(self):self.actor.close()
