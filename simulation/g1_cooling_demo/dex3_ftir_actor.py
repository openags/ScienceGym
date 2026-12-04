"""Sensor-only G1/Dex3 FTIR key approach, press, withdrawal and return.

The component starts at an explicitly authored stationary pointing posture.
Only native images, encoders and IMU enter the actor. Native key displacement,
contact forces and whole-run success are independent evaluator measurements.
"""
import argparse
import json
import pickle
import sys

import mujoco
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from balance import Balance
from dex3_ftir_hand import Dex3PointingHand, POINTING
from dex3_ftir_planning import ObservedKeyApproach
from ftir_hand import ArmIK
from ftir_vision import KeyRowObservation
from observations import StateEstimate


def smooth(u):
    u = float(np.clip(u, 0., 1.))
    return u*u*u*(10.+u*(-15.+6.*u))


class Dex3FTIRActor:
    fields = {'time_s', 'joint_position', 'joint_velocity', 'imu_quaternion',
              'imu_gyro', 'depth', 'rgb'}

    def __init__(self, model, setup, label=None):
        label=label or setup.get('target_key_label','BACKGROUND')
        if label not in KeyRowObservation.labels:raise ValueError('Unknown observed FTIR key')
        self.m, self.d = model, mujoco.MjData(model)
        self.d.qpos[:7] = setup['root_qpos']
        for name, value in setup['joints'].items():
            self.d.joint(name).qpos[0] = value
        mujoco.mj_forward(model, self.d)
        self.estimate = StateEstimate(model, self.d)
        self.balance = Balance(model, self.d)
        self.balance.rotate_foot_constraints = True
        self.balance.solver_backend = 'clarabel'
        self.balance.pelvis_rotation = self.d.body('pelvis').xmat.reshape(3, 3).copy()
        self.com_start = self.d.subtree_com[model.body('pelvis').id].copy()
        self.com_goal = self.balance.com_target.copy()
        com_mode = setup.get('com_target_mode', 'sole_center')
        if com_mode not in {'sole_center', 'initial'}:
            raise ValueError('Unknown stationary COM target mode')
        if com_mode == 'initial':
            # A stationary reaching task need not translate the body to the
            # midpoint of the feet. Preserve the own-model starting COM;
            # the unchanged contact-wrench constraints must support it.
            self.com_goal = self.com_start.copy()
        self.press_force = float(setup.get('press_force_n', .45))
        if not np.isfinite(self.press_force) or not 0. <= self.press_force <= .45:
            raise ValueError('Press feedforward must be between zero and 0.45 N')
        self.press_depth = float(setup.get('press_depth_m', .001))
        if not np.isfinite(self.press_depth) or not .0005 <= self.press_depth <= .002:
            raise ValueError('Commanded press depth must be between 0.5 and 2 mm')
        lowering = float(setup.get('com_lowering_m', 0.))
        leg_weight = float(setup.get('leg_posture_weight', 1.))
        if not 0. <= lowering <= .04 or not .1 <= leg_weight <= 1.:
            raise ValueError('Station balance settings outside declared development bounds')
        self.com_goal[2] -= lowering
        self.vision = KeyRowObservation(model, self.d)
        self.hand = Dex3PointingHand(model,{n:setup['joints'][n] for n in POINTING})
        self.plan_waist=bool(setup.get('plan_waist',False))
        self.refine_ik=bool(setup.get('refine_ik',False))
        self.ik = ArmIK(model,with_waist=self.plan_waist)
        joints = model.actuator_trnid[:, 0]
        names = [model.joint(j).name for j in joints]
        self.posture_weights = np.ones(model.nu)
        for i, name in enumerate(names):
            if any('_'+part+'_' in name for part in ['hip', 'knee', 'ankle']):
                self.posture_weights[i] = leg_weight
        if setup.get('body_joint_damper', False):
            self.balance.joint_limit_indices = [i for i, n in enumerate(names) if '_hand_' not in n]
            self.balance.joint_limit_margin_rad = .01
            self.balance.joint_limit_frequency_rad_s = 12.
        self.qa, self.va = model.jnt_qposadr[joints], model.jnt_dofadr[joints]
        self.hands = np.array([i for i, name in enumerate(names) if '_hand_' in name])
        self.selector = np.eye(model.nv)[:, self.va[self.hands]]
        self.arm = np.array([names.index(model.joint(j).name) for j in self.ik.joints])
        self.original_posture = self.d.qpos[self.qa].copy()
        self.label = label
        self.key_sequence=list(setup.get('key_sequence',[label]))
        if not self.key_sequence or self.key_sequence[0]!=label or any(k not in KeyRowObservation.labels for k in self.key_sequence):
            raise ValueError('Invalid declared key sequence')
        self.completed_keys=[]
        self.observation_started=0.
        self.compensate_finger_deflection=bool(setup.get('compensate_finger_deflection',False))
        self.trajectory_feedforward=bool(setup.get('trajectory_feedforward',False))
        self.exterior_prior=setup.get('exterior_prior_file')
        self.housing_clearance=float(setup.get('housing_clearance_m',.002))
        self.observations, self.events = [], []
        self.next_balance = 0.
        self.body_torque = np.zeros(model.nu)
        self.plan, self.stages = None, None
        self.phase, self.phase_started = 0, 0.
        self.finished, self.failure = False, None
        self.reached_since = None
        self.last_tip = None
        self.contact_depth_samples = 0
        self.last_detection = None
        self.latest_ik = None
        self.tracking = None

    def solve_wrist(self, target, rotation):
        arm, pe, re = self.ik.solve(self.d, target, rotation, self.latest_ik)
        if pe <= .003 and re <= .035:
            return arm, pe, re
        measured, mpe, mre=self.ik.solve(self.d,target,rotation,self.d.qpos[self.ik.qa])
        if mpe <= .003 and mre <= .035:
            return measured,mpe,mre
        # A clipped Jacobian iteration can stagnate near a joint boundary.
        # Refine within the same official limits using only own kinematics;
        # retain the original reachability thresholds at the call site.
        probe=self.ik.data;probe.qpos[:]=self.d.qpos;anchor=arm.copy()
        def residual(q):
            probe.qpos[self.ik.qa]=q;mujoco.mj_kinematics(self.m,probe)
            site=probe.site('right_wrist_reference')
            return np.r_[(site.xpos-target)/.01,
                Rotation.from_matrix(rotation@site.xmat.reshape(3,3).T).as_rotvec()/.1,
                1e-4*(q-anchor)]
        fit=least_squares(residual,arm,bounds=(self.ik.low,self.ik.high),
            max_nfev=150,ftol=1e-10,xtol=1e-10,gtol=1e-10)
        error=residual(fit.x)
        return fit.x,float(np.linalg.norm(error[:3])*.01),float(np.linalg.norm(error[3:6])*.1)

    def make_plan(self, depth, t):
        recent = self.observations[-8:]
        positions = np.array([o['buttons'][self.label] for o in recent])
        if np.max(np.std(positions, axis=0)) > .002:
            raise RuntimeError('Observed key row is not stationary')
        self.planner = ObservedKeyApproach(self.m, self.d, depth,hand_q=self.hand.pose,
                                           exterior_prior=self.exterior_prior,housing_clearance=self.housing_clearance,
                                           plan_waist=self.plan_waist,refine_ik=self.refine_ik)
        self.plan = self.planner.build(recent[-1], self.label,press_depth=self.press_depth)
        if not self.plan['planned']:
            self.events.append(dict(time_s=t,kind='approach_planning_failed',label=self.label,plan=self.plan))
            raise RuntimeError('No sensor-derived collision-screened FTIR approach')
        self.surface = np.asarray(self.plan['surface_m'])
        self.normal = np.asarray(self.plan['normal'])
        self.contact_wrist = np.asarray(self.plan['contact_wrist_m'])
        self.rotation = np.asarray(self.plan['wrist_rotation'])
        self.material = np.asarray(self.plan['wrist_local_contact_m'])
        path = np.asarray(self.plan['arm_path_rad'])
        stages = []
        for i, (a, b) in enumerate(zip(path[:-1], path[1:])):
            duration = max(1., 1.875*float(np.max(abs(b-a)))/.45)
            stages.append(dict(name='approach_'+str(i), kind='joint', duration=duration, start=a, goal=b))
        for name, duration, a, b in [('press', 3., .03, -self.press_depth),
                                    ('hold', .65, -self.press_depth, -self.press_depth),
                                    ('withdraw', 2., -self.press_depth, .03)]:
            stages.append(dict(name=name, kind='cartesian', duration=duration,
                               start=self.contact_wrist+a*self.normal, goal=self.contact_wrist+b*self.normal))
        for i, (a, b) in enumerate(zip(path[:0:-1], path[-2::-1])):
            duration = max(1., 1.875*float(np.max(abs(b-a)))/.45)
            stages.append(dict(name='return_'+str(i), kind='joint', duration=duration, start=a, goal=b))
        stages.append(dict(name='rest', kind='joint', duration=2., start=path[0], goal=path[0]))
        self.stages, self.phase_started = stages, t
        self.kinematic = mujoco.MjData(self.m)
        self.kinematic.qpos[:] = self.d.qpos
        self.events.append(dict(time_s=t, kind='sensor_target_selected', label=self.label,
            source='native_head_rgb_depth_and_own_robot_state', plan=self.plan,
            commanded_press_depth_m=self.press_depth,
            nominal_motion_duration_s=sum(s['duration'] for s in stages)))

    def update(self, packet):
        if set(packet) != self.fields:
            raise ValueError('Unexpected input to the isolated FTIR actor')
        t = float(packet['time_s'])
        self.estimate.update({k:v for k, v in packet.items() if k != 'rgb'})
        m, d = self.m, self.d
        posture = self.original_posture.copy()
        # Camera arrivals follow the plant clock. After a walking handoff they
        # need not coincide with this actor's 10 ms balance clock. Consume each
        # supplied frame with its contemporaneous own-state estimate.
        if packet['rgb'] is not None and packet['depth'] is not None:
            detection = self.vision.observe(packet['rgb'], packet['depth'])
            self.last_detection = detection
            if detection and detection['accepted']:
                self.observations.append(detection)
            if self.plan is None and t >= self.observation_started+2. and len(self.observations) >= 8:
                self.make_plan(packet['depth'], t)
        if t+1e-8 >= self.next_balance:
            if self.plan is None and t > self.observation_started+5.:
                raise RuntimeError('Four FTIR controls were not observed reliably')
            self.balance.com_target = self.com_start+smooth(t/2.)*(self.com_goal-self.com_start)
            targets, forces = None, None
            velocities, angular = None, None
            if self.stages is not None and not self.finished:
                stage = self.stages[self.phase]
                elapsed = t-self.phase_started
                u = float(np.clip(elapsed/stage['duration'], 0., 1.))
                fraction = smooth(u)
                rate=30.*u*u*(1.-u)*(1.-u)/stage['duration'] if u<1. else 0.
                name = stage['name']
                if stage['kind'] == 'joint':
                    arm = stage['start']+fraction*(stage['goal']-stage['start'])
                    self.kinematic.qpos[self.ik.qa] = arm
                    mujoco.mj_kinematics(m, self.kinematic)
                    wrist = self.kinematic.site('right_wrist_reference')
                    target, rotation = wrist.xpos.copy(), wrist.xmat.reshape(3, 3).copy()
                    self.latest_ik = arm
                    if self.trajectory_feedforward:
                        mujoco.mj_comPos(m,self.kinematic)
                        jp,jr=np.zeros((3,m.nv)),np.zeros((3,m.nv))
                        mujoco.mj_jacSite(m,self.kinematic,jp,jr,self.ik.site)
                        speed=rate*(stage['goal']-stage['start'])
                        velocities={'right':jp[:,self.ik.va]@speed}
                        angular={'right':jr[:,self.ik.va]@speed}
                else:
                    target = stage['start']+fraction*(stage['goal']-stage['start'])
                    rotation = self.rotation
                    if self.compensate_finger_deflection:
                        wrist=d.site('right_wrist_reference')
                        point=self.hand.observed_contact_point(d,self.material)
                        correction=rotation@self.material-(point-wrist.xpos)
                        correction*=min(1.,.03/max(np.linalg.norm(correction),1e-12))
                        # IK and whole-body control must receive the same
                        # corrected wrist target. Solving the undeformed-hand
                        # target first can reject a reachable contact posture.
                        target=target+correction
                    arm, pe, re = self.solve_wrist(target, rotation)
                    if pe > .003 or re > .035:
                        raise RuntimeError(f'Observed key target became unreachable in {name}: {pe:.6g} m, {re:.6g} rad')
                    self.latest_ik = arm
                    if self.trajectory_feedforward:
                        velocities={'right':rate*(stage['goal']-stage['start'])}
                        angular={'right':np.zeros(3)}
                posture[self.arm] = arm
                if self.plan_waist:
                    # Keep the planned base/feet fixed while following the
                    # own-model COM of the moving arm and torso. Holding the
                    # original COM would translate the pelvis to cancel the
                    # planned torso motion and invalidate that reach.
                    self.kinematic.qpos[self.ik.qa]=arm
                    mujoco.mj_kinematics(m,self.kinematic);mujoco.mj_comPos(m,self.kinematic)
                    self.balance.com_target=self.kinematic.subtree_com[m.body('pelvis').id].copy()
                self.balance.palm_rotations = {'right':rotation}
                targets = {'right':target}
                if name in ['press', 'hold']:
                    force = self.press_force*(float(np.clip((u-.65)/.35, 0., 1.)) if name == 'press' else 1.)
                    forces = {'right':-self.normal*force}
                    point = self.hand.observed_contact_point(d, self.material)
                    delta = point-self.surface
                    gap = float(delta@self.normal)
                    lateral = float(np.linalg.norm(delta-gap*self.normal))
                    self.last_tip = dict(normal_gap_m=gap, lateral_error_m=lateral)
                    if name == 'hold' and gap < -.0001 and lateral < .003:
                        self.contact_depth_samples += 1
                error = float(np.linalg.norm(target-d.site('right_wrist_reference').xpos))
                rerror = float(np.linalg.norm(Rotation.from_matrix(
                    rotation@d.site('right_wrist_reference').xmat.reshape(3, 3).T).as_rotvec()))
                self.tracking = dict(wrist_position_error_m=error, wrist_rotation_error_rad=rerror,
                    wrist_target_m=target.tolist(), wrist_estimated_m=d.site('right_wrist_reference').xpos.tolist())
                ready = name in ['hold', 'rest'] or (error < .005 and rerror < .035)
                if u >= 1. and ready:
                    if self.reached_since is None:
                        self.reached_since = t
                    if t-self.reached_since >= .15:
                        if name == 'hold' and self.contact_depth_samples < 10:
                            self.failure = 'Insufficient proprioceptive press-depth evidence'
                        self.events.append(dict(time_s=t, kind='stage_completed', stage=name,
                            wrist_position_error_m=error, wrist_rotation_error_rad=rerror))
                        self.phase += 1
                        self.phase_started, self.reached_since = t, None
                        if self.phase == len(self.stages):
                            self.completed_keys.append(self.label)
                            self.events.append(dict(time_s=t,kind='key_motion_completed',label=self.label,
                                completed_keys=list(self.completed_keys),physical_activation_unverified=True))
                            if len(self.completed_keys)==len(self.key_sequence) or self.failure:
                                self.finished = True
                            else:
                                # Only controller bookkeeping changes. The
                                # running plant and proprioceptive estimator
                                # retain their continuous physical state.
                                self.label=self.key_sequence[len(self.completed_keys)]
                                self.plan,self.stages=None,None
                                self.phase=0;self.contact_depth_samples=0
                                self.last_tip,self.latest_ik=None,None
                                self.observations=[];self.observation_started=t
                elif elapsed > stage['duration']+5.:
                    raise RuntimeError('Robot pose did not reach '+name)
            self.body_torque = self.balance.torque(targets=targets, forces=forces, posture=posture,
                                                   posture_weights=self.posture_weights, dt=.01,
                                                   target_velocities=velocities,palm_angular_velocities=angular)
            self.next_balance = (round(t*100)+1)/100
        mass = np.zeros((m.nv, m.nv))
        mujoco.mj_fullM(m, d, mass)
        inertia = np.linalg.inv(self.selector.T@np.linalg.solve(mass, self.selector))
        values, axes = np.linalg.eigh(inertia)
        if np.min(values) <= 0.:
            raise RuntimeError('Nonpositive Dex3 hand inertia')
        kp = np.minimum(3., .25*values/.001**2)
        kd = np.minimum(2*np.sqrt(kp*values), .4*values/.001)
        error = axes.T@(self.original_posture-d.qpos[self.qa])[self.hands]
        speed = axes.T@d.qvel[self.va[self.hands]]
        torque = self.body_torque.copy()
        torque[self.hands] = (d.qfrc_bias-d.qfrc_passive)[self.va[self.hands]]+axes@(kp*error-kd*speed)
        torque = np.clip(torque, m.actuator_ctrlrange[:, 0], m.actuator_ctrlrange[:, 1])
        return dict(torque=torque, error=None, events=self.events,
            policy_state='finished' if self.finished else 'observe' if self.stages is None else self.stages[self.phase]['name'],
            policy_complete=self.finished, policy_failure=self.failure,
            accepted_key_observations=len(self.observations), estimated_tip=self.last_tip,
            contact_depth_samples=self.contact_depth_samples, tracking=self.tracking,
            active_key_label=self.label,completed_key_sequence=list(self.completed_keys))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--model', required=True)
    p.add_argument('--setup', required=True)
    a = p.parse_args()
    model = mujoco.MjModel.from_xml_path(a.model)
    actor = Dex3FTIRActor(model, json.load(open(a.setup)))
    while True:
        try:
            packet = pickle.load(sys.stdin.buffer)
        except EOFError:
            break
        try:
            response = actor.update(packet)
        except Exception as error:
            response = dict(torque=np.zeros(model.nu), error=str(error), events=actor.events)
        pickle.dump(response, sys.stdout.buffer, protocol=5)
        sys.stdout.buffer.flush()
        if response['error']:
            break


if __name__ == '__main__':
    main()
