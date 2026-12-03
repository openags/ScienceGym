"""Motor-continuous handoff from an acquired grasp to official GR00T walking.

Only the preceding controller's torque command and current encoders/IMU are
used to initialize holding targets. No object state, contact oracle or physical
attachment enters the controller. Policy weights and source limits are intact.
"""
import mujoco
import numpy as np

from groot_walking_actor import GrootWalkingActor
from observations import robot_joints
from walking_actor import SDK_JOINTS


class HoldingHandController:
    """The separate hand regulator used by the executed station-carry controller."""
    def __init__(self,model,data,initial_torque,damping_scale=1.):
        if not 1.<=damping_scale<=2.:raise ValueError('Hand damping scale must be between one and two')
        self.m=model;self.d=data;self.damping_scale=float(damping_scale)
        joints=model.actuator_trnid[:,0]
        self.motors=np.array([i for i,j in enumerate(joints) if '_hand_' in model.joint(int(j)).name])
        self.qa=model.jnt_qposadr[joints[self.motors]];self.va=model.jnt_dofadr[joints[self.motors]]
        self.selector=np.eye(model.nv)[:,self.va];self.target=data.qpos[self.qa].copy()
        _,damping=self.gains()
        self.residual=np.asarray(initial_torque)[self.motors]-(data.qfrc_bias-data.qfrc_passive)[self.va]+damping@data.qvel[self.va]

    def gains(self):
        mass=np.empty((self.m.nv,self.m.nv));mujoco.mj_fullM(self.m,self.d,mass)
        effective=np.linalg.inv(self.selector.T@np.linalg.solve(mass,self.selector))
        values,axes=np.linalg.eigh(effective)
        if min(values)<=0.:raise ValueError('Nonpositive own-hand inertia')
        kp=np.minimum(3.,.25*values/.001**2)
        kd=self.damping_scale*np.minimum(2*np.sqrt(kp*values),.4*values/.001)
        return (axes*kp)@axes.T,(axes*kd)@axes.T

    def torque(self):
        stiffness,damping=self.gains()
        return (self.d.qfrc_bias-self.d.qfrc_passive)[self.va]+self.residual+\
            stiffness@(self.target-self.d.qpos[self.qa])-damping@self.d.qvel[self.va]


class GrootPayloadController:
    def __init__(self, model, policy_directory, packet, initial_torque, *,
                 backward_speed=.1, duration=12., hold_waist=False,
                 navigation_request=None, initial_map_xy=None, handoff_seconds=2., separate_hand_damping=None, heading_gain=1.2, heading_integral_gain=0., contact_point_odometry=False, settle_position_feedback=False, stationary_support=False, stationary_heading_target=False):
        if not 0.<=backward_speed<=.15 or not 2.<duration<=(300. if navigation_request else 20.):
            raise ValueError('Invalid bounded carrying request')
        if abs(float(packet['time_s']))>1e-8:
            raise ValueError('Controller handoff clock must start at zero')
        if not 2.<=handoff_seconds<=6. or duration-handoff_seconds<4.:
            raise ValueError('Holding transition needs 2 to 6 seconds and a remaining motion interval')
        self.handoff_seconds=float(handoff_seconds)
        names=[model.joint(j).name for j in robot_joints(model)]
        q=np.asarray(packet['joint_position'])
        if q.shape!=(len(names),) or not np.isfinite(q).all():raise ValueError('Invalid initial encoders')
        angles=dict(zip(names,map(float,q)))
        self.initial_torque=np.array(initial_torque,copy=True)
        if self.initial_torque.shape!=(model.nu,) or not np.isfinite(self.initial_torque).all():
            raise ValueError('Invalid preceding motor command')
        if not .6<=heading_gain<=4.:raise ValueError('Heading gain is outside the declared range')
        self.prior=dict(control_period_s=.001,speed_m_s=-backward_speed,stop_at_s=max(2.,duration-2.),start_at_s=self.handoff_seconds,heading_gain=float(heading_gain),
            target_body_pose_rad=[angles[n] for n in SDK_JOINTS],
            hand_pose={n:angles[n] for n in names if '_hand_' in n})
        self.actor=GrootWalkingActor(model,policy_directory,self.prior)
        actor=self.actor
        baseline,_=actor.torque(packet)
        mass=np.empty((model.nv,model.nv));mujoco.mj_fullM(model,actor.d,mass)
        effective=np.linalg.inv(actor.selector.T@np.linalg.solve(mass,actor.selector))
        values,axes=np.linalg.eigh(effective)
        root=(axes*np.sqrt(values))@axes.T;inverse=(axes/np.sqrt(values))@axes.T
        frequencies,modes=np.linalg.eigh(inverse@np.diag(actor.posture_stiffness)@inverse)
        frequencies=np.minimum(np.maximum(frequencies,0.),.25/.001**2)
        stiffness=root@(modes*frequencies)@modes.T@root
        correction=np.linalg.solve(stiffness,self.initial_torque[actor.posture_motors]-baseline[actor.posture_motors])
        actor.posture_target+=correction
        joints=model.actuator_trnid[actor.posture_motors,0]
        if np.any(actor.posture_target<model.jnt_range[joints,0]) or np.any(actor.posture_target>model.jnt_range[joints,1]):
            raise ValueError('Holding targets exceed source joint ranges')
        calibrated,_=actor.torque(packet)
        error=float(np.max(abs(calibrated[actor.posture_motors]-self.initial_torque[actor.posture_motors])))
        if error>1e-8:raise ValueError('Holding command is discontinuous at initialization')
        self.handoff=dict(upper_target_correction_rad=correction.tolist(),maximum_initial_torque_error_nm=error,
            initial_source='Native encoders/IMU and preceding own motor command',object_pose_input=False)
        self.initial_body_position=q[actor.body_encoders[:15]].copy()
        self.initial_body_velocity=np.asarray(packet['joint_velocity'])[actor.body_encoders[:15]].copy()
        self.hold_waist=bool(hold_waist)
        self.duration=float(duration);self.last_time=None
        self.hand_control=None
        if separate_hand_damping is not None:
            self.hand_control=HoldingHandController(model,actor.d,self.initial_torque,separate_hand_damping)
            hand_error=float(np.max(abs(self.hand_control.torque()-self.initial_torque[self.hand_control.motors])))
            if hand_error>1e-8:raise ValueError('Separate hand controller is discontinuous at initialization')
            self.handoff.update(separate_hand_regulator=True,separate_hand_damping=float(separate_hand_damping),
                maximum_initial_hand_torque_error_nm=hand_error)
        self.navigation=None
        if navigation_request is not None:
            from groot_carry_navigation import CarryNavigation
            self.navigation=CarryNavigation(model,mujoco.MjData(model),initial_map_xy,
                packet['imu_quaternion'],navigation_request,heading_gain=heading_gain,heading_integral_gain=heading_integral_gain,
                contact_point_odometry=contact_point_odometry,settle_position_feedback=settle_position_feedback)
        self.parking=None
        self.stationary_heading_target=bool(stationary_heading_target)
        if self.stationary_heading_target and not stationary_support:raise ValueError('A parking heading target requires stationary support')
        if stationary_support:
            if self.navigation is None or not contact_point_odometry:raise ValueError('Stationary support requires contact-point route odometry')
            from groot_parking_controller import StationarySupport
            self.parking=StationarySupport(model)

    def torque(self,packet):
        t=float(packet['time_s'])
        if self.last_time is not None and abs(t-self.last_time-.001)>1e-8:
            raise ValueError('Carrying needs consecutive native 1 ms packets')
        self.last_time=t
        actor=self.actor
        body_command=None if self.navigation is None else self.navigation.command(packet)
        command,_=actor.torque(packet,body_command=body_command)
        x=float(np.clip(t/self.handoff_seconds,0.,1.));blend=x*x*(3.-2.*x)
        lower=actor.body_motors[:15]
        hold=self.initial_torque[lower]+actor.kp*(self.initial_body_position-packet['joint_position'][actor.body_encoders[:15]])\
            -actor.kd*(packet['joint_velocity'][actor.body_encoders[:15]]-self.initial_body_velocity)
        command[lower]=(1.-blend)*hold+blend*command[lower]
        if self.hold_waist:command[lower[12:15]]=hold[12:15]
        if self.hand_control is not None:command[self.hand_control.motors]=self.hand_control.torque()
        if self.parking is not None:
            from groot_carry_navigation import yaw,wrap
            nav=self.navigation
            angle=wrap(nav.goals[min(nav.index,len(nav.goals)-1)]['yaw_rad']-yaw(packet['imu_quaternion']))
            limit=.06 if self.stationary_heading_target and self.parking.balance is not None else .035
            requested=nav.phase in {'settle','finished'} and abs(angle)<limit
            target=nav.goals[min(nav.index,len(nav.goals)-1)]['yaw_rad'] if self.stationary_heading_target else None
            command=self.parking.torque(nav.odometry.d,command,t,requested,target_yaw=target)
        return np.clip(command,actor.m.actuator_ctrlrange[:,0],actor.m.actuator_ctrlrange[:,1])
