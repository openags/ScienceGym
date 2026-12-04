"""Preserve observed normal force and width-axis moment while closing a tool.

Use only own fingertip geometry, motor-load proxies and public mass/COM.
The original mean opposing squeeze stays fixed. This is a source-model
command hypothesis, not a calibrated force sensor or specimen contact gate.
"""
import numpy as np

from gravity_balanced_grip import GravityBalancedGrip
from retained_grip_feedback import RetainedGripFeedback


def balanced_wrench_targets(x,net,moment,mean_squeeze):
    x=np.asarray(x,dtype=float)
    if x.shape!=(3,) or not np.isfinite(np.r_[x,net,moment,mean_squeeze]).all():
        raise ValueError('Finite three-contact geometry and closing wrench are required')
    if not min(x[1:])<=x[0]<=max(x[1:]) or abs(x[1]-x[2])<.005:
        raise ValueError('Source thumb must lie between separated opposing contacts')
    signs=np.array([1.,-1.,-1.]);matrix=np.vstack([signs,signs*x,np.full(3,.5)])
    scaled=matrix.copy();scaled[1]/=float(np.ptp(x))
    if np.linalg.cond(scaled)>20.:raise ValueError('Ill-conditioned closing-wrench distribution')
    target=np.linalg.solve(matrix,[net,moment,mean_squeeze])
    if min(target)<=.1 or max(target)>=4.:raise ValueError('Balanced wrench exceeds original retained force bounds')
    return target


class WrenchBalancedGrip(GravityBalancedGrip):
    @classmethod
    def inherit(cls,feedback,mass,request,com_in_wrist,mean_squeeze=None):
        own=super().inherit(feedback,mass,request)
        own.source_com_in_wrist=np.asarray(com_in_wrist,dtype=float)
        if own.source_com_in_wrist.shape!=(3,) or not np.isfinite(own.source_com_in_wrist).all():raise ValueError('Public COM must be a finite wrist-frame point')
        own.moment_reference=None
        own.mean_closing_squeeze=float(np.sum(own.nominal_closed_force)*.5)
        own.sample_squeeze_request=None
        if mean_squeeze is not None:
            value=float(mean_squeeze)
            if not np.isfinite(value) or not own.mean_closing_squeeze<=value<=3.3:
                raise ValueError('Specimen squeeze must stay within the original 3.3 N command envelope')
            own.sample_squeeze_request=value
            own.mean_closing_squeeze=value
        return own

    def wrench_geometry(self,data):
        wrist=data.site('right_wrist_reference');rotation=wrist.xmat.reshape(3,3)
        axes=self.axes@rotation.T
        points=np.array([data.xpos[b]+data.xmat[b].reshape(3,3)@p for b,p in self.features])
        local=(points-wrist.xpos)@axes.T
        gravity=axes@(self.m.opt.gravity*self.tool_mass)
        com=axes@(rotation@self.source_com_in_wrist)
        return local[:,0],float(gravity[1]),float(np.cross(com,gravity)[2])

    def update(self,data,time_s):
        x,gravity,moment=self.wrench_geometry(data)
        if self.moment_reference is None:
            command=super().update(data,time_s)
            if self.balance_reference is not None:
                measured=float(self.initial_force@(x*np.array([1.,-1.,-1.])))
                if abs(measured+moment)>.002:raise RuntimeError('Open-tool moment reference exceeds the declared source-model envelope')
                self.moment_reference=dict(initial_moment_proxy_nm=measured,gravity_moment_nm=moment,
                    source_contact_longitudinal_positions_m=x.tolist(),native_contact_input=False)
                self.balance_reference['moment_reference']=self.moment_reference
                if self.sample_squeeze_request is not None:
                    self.balance_reference['sample_squeeze_request']=dict(mean_squeeze_n=self.sample_squeeze_request,
                        nominal_free_tool_command_n=float(np.sum(self.nominal_closed_force)*.5),
                        source_stroke_success_transferred=False,hardware_calibration_claimed=False)
                self.closed_force_target=balanced_wrench_targets(x,self.balance_reference['initial_net_normal_proxy_n'],measured,self.mean_closing_squeeze)
            return command
        desired_net=self.balance_reference['initial_net_normal_proxy_n']-(gravity-self.balance_reference['gravity_projection_n'])
        desired_moment=self.moment_reference['initial_moment_proxy_nm']-(moment-self.moment_reference['gravity_moment_nm'])
        self.closed_force_target=balanced_wrench_targets(x,desired_net,desired_moment,self.mean_closing_squeeze)
        return RetainedGripFeedback.update(self,data,time_s)
