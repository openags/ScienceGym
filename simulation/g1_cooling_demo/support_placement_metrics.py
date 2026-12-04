"""Native-only invariants for initialized supported placement and its replay."""
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np

from sample_contact_checks import CachedSampleCycleMonitor
from support_placement_audit import SupportPlacementAudit


class SupportPlacementMetrics:
    def __init__(self,model,data,guard,actuation,recipe):
        self.m=model;self.guard=guard
        self.contacts=CachedSampleCycleMonitor(model,data,guard.tool,guard.allowed,{'final_support_window_start_s':1e6})
        self.placement=SupportPlacementAudit(model,guard.tool,recipe)
        wrist=data.body('right_wrist_yaw_link')
        self.relative=wrist.xmat.reshape(3,3).T@(data.body('tweezer').xpos-wrist.xpos)
        self.feet={s:data.site(s+'_sole').xpos.copy() for s in ['left','right']};self.height=float(data.qpos[2])
        joints=model.actuator_trnid[actuation.motor_ids,0];self.qa=model.jnt_qposadr[joints];self.va=model.jnt_dofadr[joints]
        self.ranges=model.jnt_range[joints]
        urdf=Path('analysis/g1_dex3_comparison_01/g1_29dof_with_hand_rev_1_0.urdf')
        limits={j.get('name'):j.find('limit').attrib for j in ET.parse(urdf).getroot().findall('joint') if j.find('limit') is not None}
        self.speeds=np.array([float(limits[model.joint(int(j)).name]['velocity']) for j in joints])
        self.efforts=np.array([float(limits[model.joint(int(j)).name]['effort']) for j in joints])
        self.maximum_load=self.maximum_drift=self.maximum_sole=self.finger_seconds=0.
        self.steps=0;self.failure=None;self.violation=None

    def update(self,data,command):
        m=self.m;t=float(data.time-m.opt.timestep);self.steps+=1
        violation=self.guard.first_violation(data,t)
        if violation:self.violation=violation;self.failure='Original native contact boundary failed: '+str(violation);return self.failure
        problem=self.contacts.update(data,t,0.)
        if problem:self.failure=problem;return self.failure
        problem=self.placement.update(data,t)
        if problem:self.failure=problem;return self.failure
        if np.any(self.contacts.paint_geoms[data.contact.geom]):self.failure='Protected sample coating touched another object';return self.failure
        self.maximum_load=max(self.maximum_load,max(self.contacts.loads.values()))
        if all(load>(.2 if 'thumb' in m.body(body).name else .1) for body,load in self.contacts.loads.items()):self.finger_seconds+=m.opt.timestep
        wrist=data.body('right_wrist_yaw_link');now=wrist.xmat.reshape(3,3).T@(data.body('tweezer').xpos-wrist.xpos)
        self.maximum_drift=max(self.maximum_drift,float(np.linalg.norm(now-self.relative)))
        self.maximum_sole=max(self.maximum_sole,max(float(np.linalg.norm(data.site(s+'_sole').xpos-pos)) for s,pos in self.feet.items()))
        if self.maximum_drift>.003 or self.maximum_load>4.:self.failure='Original retained tool drift/load limit exceeded'
        elif np.max(np.maximum(self.ranges[:,0]-data.qpos[self.qa],data.qpos[self.qa]-self.ranges[:,1]))>.001:self.failure='Official joint range exceeded'
        elif np.any(abs(data.qvel[self.va])>self.speeds+1e-8) or np.any(abs(command)>self.efforts+1e-8):self.failure='Official motor speed/effort limit exceeded'
        elif data.body('pelvis').xmat[8]<np.cos(.2) or abs(data.qpos[2]-self.height)>.05 or self.maximum_sole>.02:self.failure='Original standing support boundary failed'
        elif np.any(data.xfrc_applied) or np.any(data.qfrc_applied) or np.any(data.warning.number) or not np.isfinite(data.qpos).all():self.failure='External force or native numerical failure'
        return self.failure

    def report(self,seconds):
        support=self.placement.report()
        checks=dict(no_native_failure=self.failure is None,original_contact_boundary=self.violation is None,
            three_finger_retention=self.finger_seconds/max(seconds,1e-12)>=.9,
            original_tool_drift=self.maximum_drift<=.003,original_finger_load=self.maximum_load<=4.,
            original_sole_translation=self.maximum_sole<=.02,qualified_native_placement=support['passed'])
        return dict(passed=all(checks.values()),checks=checks,failure=self.failure,violation=self.violation,
            native_steps=self.steps,maximum_finger_load_n=self.maximum_load,maximum_tool_drift_m=self.maximum_drift,
            maximum_sole_translation_m=self.maximum_sole,three_finger_retention_s=self.finger_seconds,placement=support)
