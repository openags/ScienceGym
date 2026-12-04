"""Acceleration constraints from the robot's own encoder-derived geometry.

This reads a controller model, never live plant contacts or object poses. The
native collision shapes and independent runtime thresholds remain unchanged.
"""
import mujoco
import numpy as np


class RobotSeparation:
    def __init__(self, model, pairs, margin=.003, activation=.025, frequency=12.):
        if not 0. < margin < activation or frequency <= 0.:
            raise ValueError('Invalid robot separation margin')
        self.m = model
        self.pairs = [(model.geom(a).id, model.geom(b).id) for a,b in pairs]
        self.margin, self.activation, self.frequency = margin, activation, frequency
        self.previous = {}
        self.latest = []

    def constraints(self, data, time_s):
        rows = []; self.latest = []
        for pair in self.pairs:
            segment = np.zeros(6)
            distance = float(mujoco.mj_geomDistance(self.m, data, *pair, self.activation, segment))
            if distance >= self.activation:
                self.previous.pop(pair, None)
                continue
            if distance <= 0.:
                raise RuntimeError('Controller geometry entered a protected self-collision pair')
            normal = (segment[3:]-segment[:3])/distance
            jacobians = []
            for geom, point in zip(pair, [segment[:3], segment[3:]]):
                jp = np.zeros((3,self.m.nv)); jr = np.zeros_like(jp)
                mujoco.mj_jac(self.m,data,jp,jr,point,int(self.m.geom_bodyid[geom]))
                jacobians.append(jp)
            row = normal@(jacobians[1]-jacobians[0])
            speed = float(row@data.qvel)
            derivative = 0.
            if pair in self.previous:
                last_time, last_row = self.previous[pair]
                dt = time_s-last_time
                if not 0. < dt <= .02:
                    raise ValueError('Self-clearance constraint clock is not consecutive')
                derivative = float((row-last_row)@data.qvel/dt)
            self.previous[pair] = (time_s,row.copy())
            bound = -2*self.frequency*speed-self.frequency**2*(distance-self.margin)-derivative
            rows.append((row,bound))
            self.latest.append(dict(parts=[self.m.geom(g).name for g in pair],
                                    distance_m=distance,speed_m_s=speed))
        return rows
