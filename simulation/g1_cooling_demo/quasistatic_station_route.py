"""Follow declared station waypoints with one encoder/IMU stance estimator."""
import numpy as np

from quasistatic_turning import QuasistaticTurner, yaw_rotation
from quasistatic_walking import QuasistaticWalker


class QuasistaticStationRoute(QuasistaticTurner):
    def __init__(self, model, data, initial_xy, route):
        if not route or route[0]['kind'] != 'walk' or route[-1]['kind'] != 'walk':
            raise ValueError('Station route must begin and finish with a walking goal')
        self.route = []
        for segment in route:
            if segment['kind'] == 'walk':
                goal = np.array(segment['goal_xy_m'],dtype=float)
                if goal.shape!=(2,) or not np.isfinite(goal).all():raise ValueError('Invalid route waypoint')
                step=float(segment.get('step_length_m',.08))
                if not 0.<step<=.12:raise ValueError('Station step length must be at most 12 cm')
                self.route.append(dict(kind='walk',goal_xy_m=goal,step_length_m=step))
            elif segment['kind'] == 'turn':
                angle = float(segment['relative_yaw_rad'])
                if not np.isfinite(angle) or not 0.<abs(angle)<=np.pi:raise ValueError('Invalid turn')
                self.route.append(dict(kind='turn',relative_yaw_rad=angle))
            else:raise ValueError('Unknown station route segment')
        super().__init__(model,data,initial_xy,.01)
        self.segment = 0
        self.step_length = self.route[0]['step_length_m']
        self.goal = self.route[0]['goal_xy_m'].copy()
        self.heading = None

    def select_walking_swing(self):
        """Start lateral travel with the trailing foot, preserving stance width.

        Always lifting the left foot first expands the stance when moving
        left. After turning, that expansion can exhaust ankle/hip range before
        the second foot moves. Choose once at a segment boundary; subsequent
        steps still alternate and retain the native landing/support guards.
        """
        feet=np.asarray(self.balance.foot_positions)[:,:2]
        separation=feet[0]-feet[1]
        width=float(np.linalg.norm(separation))
        if width<.05:raise RuntimeError('Invalid foot separation for lateral walking')
        lateral=float(np.dot(self.goal-feet.mean(axis=0),separation/width))
        if abs(lateral)>.02:
            self.swing=1 if lateral>0. else 0

    @property
    def turning(self):
        return self.route[self.segment]['kind']=='turn'

    def before_control(self,t):
        if self.heading is None:
            forward=self.d.body('pelvis').xmat.reshape(3,3)[:,0]
            self.heading=float(np.arctan2(forward[1],forward[0]))
            self.select_walking_swing()
            self.events.append(dict(state='station_route_started',time_s=t,segment=0))
        if self.turning:
            super().before_control(t)
        else:
            self.balance.pelvis_rotation=yaw_rotation(self.heading)
        if self.segment == len(self.route)-1:return
        # Keep intermediate park states from being reported as a finished route.
        self.finished=False
        if self.phase!='parked' or t-self.parking_time<2.:return
        if np.linalg.norm(self.d.qvel[:6])>=.03:
            if t-self.parking_time>8.:raise RuntimeError('Station route handoff did not settle')
            return
        if self.turning:self.heading=self.target_heading
        self.segment+=1
        segment=self.route[self.segment]
        feet=np.array(self.balance.foot_positions)
        self.foot_offsets=feet[:,:2]-feet[:,:2].mean(axis=0)
        self.initial_separation=feet[0,:2]-feet[1,:2]
        self.parking_time=None
        if self.turning:
            self.relative_yaw=segment['relative_yaw_rad'];self.turn_initialized=False
            # Initialize the new turn using the same estimator and current sole anchors.
            QuasistaticTurner.before_control(self,t)
        else:
            self.goal=segment['goal_xy_m'].copy()
            self.step_length=segment['step_length_m']
            self.select_walking_swing()
        self.events.append(dict(state='station_route_handoff',time_s=t,segment=self.segment,
            kind=segment['kind'],completed_steps=self.steps,estimated_root_m=self.d.qpos[:3].tolist()))
        self.begin_step(t)

    def begin_step(self,t):
        if self.turning:
            return QuasistaticTurner.begin_step(self,t)
        return QuasistaticWalker.begin_step(self,t)

    def landing_orientation_ready(self):
        return super().landing_orientation_ready() if self.turning else True
