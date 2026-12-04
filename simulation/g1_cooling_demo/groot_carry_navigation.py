"""Coarse carrying waypoints from encoders/IMU and an explicit map prior.

Goals are authored relative to the initial heading. Only leg odometry and IMU
enter feedback; no live object, contact or plant pose is available. This coarse
route does not establish the final precise pose needed for manipulation.
"""
import numpy as np

from odometry import LegOdometry


def wrap(angle):
    return float(np.arctan2(np.sin(angle),np.cos(angle)))


def yaw(quaternion):
    w,x,y,z=quaternion
    return float(np.arctan2(2*(w*z+x*y),1-2*(y*y+z*z)))


class CarryNavigation:
    def __init__(self, model, data, initial_xy, initial_quaternion, request, *, heading_gain=1.2, heading_integral_gain=0., contact_point_odometry=False, settle_position_feedback=False):
        origin=np.asarray(initial_xy,dtype=float)
        if origin.shape!=(2,) or not np.isfinite(origin).all():
            raise ValueError('A finite initial map prior is required')
        self.initial_yaw=yaw(initial_quaternion)
        rotation=np.array([[np.cos(self.initial_yaw),-np.sin(self.initial_yaw)],
                           [np.sin(self.initial_yaw),np.cos(self.initial_yaw)]])
        if not isinstance(request,list) or not request or len(request)>20:
            raise ValueError('Expected one to twenty carrying waypoints')
        self.goals=[]
        for item in request:
            offset=np.asarray(item['goal_in_initial_heading_m'],dtype=float)
            heading=float(item['heading_offset_rad'])
            speed=float(item.get('speed_m_s',.1));timeout=float(item.get('timeout_s',60.))
            if offset.shape!=(2,) or not np.isfinite(offset).all() or np.linalg.norm(offset)>20.:
                raise ValueError('Invalid carrying waypoint')
            if not np.isfinite([heading,speed,timeout]).all() or abs(heading)>2*np.pi or not .065<=speed<=.15 or not 5.<=timeout<=240.:
                raise ValueError('Invalid route speed, heading or timeout')
            self.goals.append(dict(xy_m=(origin+rotation@offset).tolist(),
                yaw_rad=wrap(self.initial_yaw+heading),speed_m_s=speed,timeout_s=timeout))
            if item.get('lateral_position_gain_per_s') is not None:
                gain=float(item['lateral_position_gain_per_s'])
                if not np.isfinite(gain) or not .4<=gain<=1.2:raise ValueError('Invalid bounded lateral position feedback')
                self.goals[-1]['lateral_position_gain_per_s']=gain
        if contact_point_odometry:
            from rolling_foot_odometry import RollingFootOdometry
            self.odometry=RollingFootOdometry(model,data,origin)
        else:self.odometry=LegOdometry(model,data,origin)
        self.index=0;self.phase='initial_settle';self.events=[];self.finished=False
        self.started=0.;self.phase_started=0.;self.stable_since=None
        self.velocity=np.zeros(2);self.position=origin.copy();self.last_time=None
        if not .6<=heading_gain<=4. or not 0.<=heading_integral_gain<=1.:
            raise ValueError('Invalid bounded heading controller')
        self.heading_gain=float(heading_gain);self.heading_integral_gain=float(heading_integral_gain)
        self.heading_integral=0.;self.last_advance_time=None
        self.settle_position_feedback=bool(settle_position_feedback);self.position_integral=np.zeros(2)

    def command(self, packet):
        now=float(packet['time_s'])
        if self.last_time is not None and abs(now-self.last_time-.001)>1e-8:
            raise ValueError('Navigation needs consecutive native 1 ms observations')
        self.last_time=now
        self.position=self.odometry.update(packet)[:2]
        self.velocity+=(1.-np.exp(-.001/.15))*(self.odometry.d.qvel[:2]-self.velocity)
        heading=yaw(packet['imu_quaternion'])
        return self.advance(now,self.position,heading,self.velocity)

    def advance(self, now, estimated_xy, heading, velocity):
        """State machine over estimated quantities; callers must not use plant truth."""
        command=np.zeros(3)
        if self.finished:return command
        goal=self.goals[self.index]
        error=np.asarray(goal['xy_m'])-estimated_xy;distance=float(np.linalg.norm(error))
        angle=wrap(goal['yaw_rad']-heading)
        dt=0. if self.last_advance_time is None else min(.1,max(0.,now-self.last_advance_time))
        self.last_advance_time=now
        if self.phase=='initial_settle':
            if now<2.:return command
            self.phase='turn';self.started=now;self.phase_started=now
        if now-self.started>goal['timeout_s']:
            raise RuntimeError('Carrying waypoint timed out: '+str(self.index))
        # Compensate a small sustained heading bias from an asymmetric load.
        # Integrate only near the requested heading; retain the original 0.2
        # rad/s command cap and all physical/arrival acceptance conditions.
        if abs(angle)<.12:
            self.heading_integral=float(np.clip(self.heading_integral+self.heading_integral_gain*angle*dt,-.15,.15))
        yaw_command=float(np.clip(self.heading_gain*angle+self.heading_integral,-.2,.2))
        if not self.heading_integral_gain:
            yaw_command=float(np.sign(angle)*np.clip(self.heading_gain*abs(angle),.06,.2))
        if self.phase=='turn' and abs(angle)<.035:
            self.phase='translate';self.phase_started=now
        if self.phase=='translate' and distance<=.06:
            self.phase='settle';self.phase_started=now;self.stable_since=None
        if self.phase=='settle':
            if distance>.10 or abs(angle)>.10:
                self.phase='turn';self.phase_started=now;self.stable_since=None
            elif abs(angle)>.035:
                command[2]=yaw_command
                self.stable_since=None
            elif now-self.phase_started>=2. and np.linalg.norm(velocity)<.05 and abs(angle)<.06:
                if self.stable_since is None:self.stable_since=now
                if now-self.stable_since>=1.:
                    self.events.append(dict(kind='coarse_waypoint_reached',time_s=now,index=self.index,
                        estimated_xy_m=np.asarray(estimated_xy).tolist(),estimated_yaw_rad=heading,
                        goal=goal.copy(),precise_manipulation_arrival_credited=False))
                    self.index+=1
                    if self.index==len(self.goals):self.finished=True;self.phase='finished'
                    else:self.phase='turn';self.started=now;self.phase_started=now
                    self.stable_since=None
            else:self.stable_since=None
            if self.heading_integral_gain and abs(angle)<=.035 and not self.finished:command[2]=yaw_command
            if self.settle_position_feedback and not self.finished and abs(angle)<.1:
                # Zero commanded velocity does not park a loaded humanoid.
                # Correct estimated drift while retaining the same arrival,
                # speed and heading checks; no plant pose enters this loop.
                self.position_integral+=.15*error*dt
                self.position_integral*=min(1.,.05/max(np.linalg.norm(self.position_integral),1e-12))
                world_velocity=error-.3*np.asarray(velocity)+self.position_integral
                # The unmodified upstream policy selects walking for command
                # norm >= .05. Once heading is inside its existing deadband,
                # remove yaw bias and allow the policy's balance mode to park.
                if abs(angle)<=.035:command[2]=0.
                world_velocity*=min(1.,.045/max(np.linalg.norm(world_velocity),1e-12))
                rotation=np.array([[np.cos(heading),-np.sin(heading)],[np.sin(heading),np.cos(heading)]])
                command[:2]=rotation.T@world_velocity
            return command
        if abs(angle)>.03:
            command[2]=yaw_command
        elif self.heading_integral_gain:command[2]=yaw_command
        if self.phase=='translate' and abs(angle)<.12:
            rotation=np.array([[np.cos(heading),-np.sin(heading)],[np.sin(heading),np.cos(heading)]])
            local=rotation.T@error
            command[:2]=local/max(distance,1e-12)*np.clip(.8*distance,.065,goal['speed_m_s'])
            if goal.get('lateral_position_gain_per_s') is not None:
                from carry_lateral_feedback import corrected_command
                command=corrected_command(command,goal,estimated_xy,heading,self.phase)
        return command
