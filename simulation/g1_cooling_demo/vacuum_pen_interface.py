"""External button/seal interface for the uncalibrated vacuum-pen candidate.

This is a device-owned contact abstraction, not a robot policy input. Actual
passive button displacement and native cup/back-face contacts gate a bounded
native adhesion actuator. No object pose, velocity, weld or external wrench is
written. Internal pumps and airflow are intentionally outside the task scope.
The press/contact/release sequence is inferred; it is not a verified UVO manual.
"""
from dataclasses import dataclass
import math

import mujoco
import numpy as np


@dataclass
class VacuumValve:
    press_threshold_m: float = .0015
    release_threshold_m: float = .0005
    pressed: bool = False
    primed: bool = False
    active: bool = False

    def update(self, depression_m, sealed):
        if not math.isfinite(depression_m) or depression_m < -.0001:
            raise ValueError('Invalid physical button depression')
        was_pressed=self.pressed
        if depression_m>=self.press_threshold_m:self.pressed=True
        elif depression_m<=self.release_threshold_m:self.pressed=False
        if self.pressed:
            # A seal first detected on the release tick is too late. Loss of
            # contact while pressed also cancels the previous arming event.
            self.primed=bool(sealed)
            self.active=False
        elif was_pressed:
            self.active=bool(self.primed and sealed)
            self.primed=False
        elif not sealed:
            self.active=False
        return float(self.active)


class NativeVacuumPen:
    def __init__(self, model, specimen='optical_witness_white', *, contact_interface=False):
        self.model=model
        self.button_q=int(model.joint('vacuum_pen_button_slide').qposadr[0])
        self.actuator=model.actuator('vacuum_pen_suction').id
        self.lip=model.body('vacuum_pen_lip').id
        self.specimen=model.body(specimen).id
        self.contact_interface=contact_interface
        self.lip_geoms=model.geom_bodyid==self.lip
        self.specimen_geoms=model.geom_bodyid==self.specimen
        self.paint_geoms=np.array(['paint' in model.geom(g).name for g in range(model.ngeom)])
        if np.count_nonzero(self.lip_geoms)!=8:
            raise ValueError('Candidate seal audit expects the declared eight lip contacts')
        if not np.any(self.paint_geoms & self.specimen_geoms):
            raise ValueError('Painted functional surface must remain explicitly auditable')
        if model.actuator_trntype[self.actuator]!=mujoco.mjtTrn.mjTRN_BODY:
            raise ValueError('Expected native body adhesion transmission')
        if int(model.actuator_trnid[self.actuator,0])!=self.lip:
            raise ValueError('Adhesion actuator belongs to the contact lip only')
        if not 0.<model.actuator_gainprm[self.actuator,0]<=.2:
            raise ValueError('Candidate adhesion exceeds the declared finite-force envelope')
        if not np.array_equal(model.actuator_ctrlrange[self.actuator],[0.,1.]):
            raise ValueError('Adhesion command must be bounded to [0, 1]')
        self.valve=VacuumValve();self.events=[];self.previous=None
        self.profile='external_contact_v2' if contact_interface else 'strict_six_contact_diagnostic'
        self.contact_seen_during_press=False
        self.release_gap=float(np.max(model.geom_gap[self.lip_geoms]))
        if self.release_gap:
            if not contact_interface or self.release_gap>.0002 or not np.allclose(
                    model.geom_margin[self.lip_geoms],0.,atol=1e-12,rtol=0.):
                raise ValueError('Release layer must preserve the physical contact surface and stay within 0.2 mm')
        if contact_interface:
            # External operating envelope only, not a micro-sealing model.
            # The entire 6.5 mm cup must fit on the original copper back face.
            copper=[g for g in range(model.ngeom) if self.specimen_geoms[g] and 'copper' in model.geom(g).name]
            if len(copper)!=1:raise ValueError('Expected one source copper back-face geometry')
            g=copper[0];mid=int(model.geom_dataid[g])
            if model.geom_type[g]!=mujoco.mjtGeom.mjGEOM_MESH:raise ValueError('Expected source copper mesh')
            from scipy.spatial.transform import Rotation
            vertices=model.mesh_vert[model.mesh_vertadr[mid]:model.mesh_vertadr[mid]+model.mesh_vertnum[mid]]
            vertices=vertices@Rotation.from_quat(model.geom_quat[g],scalar_first=True).as_matrix().T+model.geom_pos[g]
            self.copper_bounds=np.array([vertices.min(0),vertices.max(0)])
            from scipy.spatial import ConvexHull
            self.copper_outline=ConvexHull(vertices[:,:2]).equations

    def update(self, data):
        gs=data.contact.geom
        mask=np.any(self.lip_geoms[gs],axis=1)&(data.contact.dist<=0.)
        contacts=gs[mask]
        touching=contacts[self.lip_geoms[contacts]]
        invalid=bool(np.any(~np.any(self.specimen_geoms[contacts],axis=1)) or
                     np.any(self.paint_geoms[contacts]))
        # Six separated native lip contacts approximate a seal. No distance-
        # only attachment is allowed; a release in air cannot lift a specimen.
        sealed=len(np.unique(touching))>=6 and not invalid
        ready=sealed
        if self.contact_interface:
            R=data.xmat[self.specimen].reshape(3,3)
            local=R.T@(data.xpos[self.lip]-data.xpos[self.specimen])
            aligned=float(data.xmat[self.lip].reshape(3,3)[:,2]@R[:,2])>=np.cos(np.deg2rad(5.))
            inside=bool(np.all(self.copper_outline[:,:2]@local[:2]+self.copper_outline[:,2]<=-.00325))
            actual_ready=bool(len(contacts)>0 and not invalid and aligned and inside)
            depression = -float(data.qpos[self.button_q])
            if actual_ready and (depression >= self.valve.press_threshold_m or
                                 (self.valve.pressed and depression > self.valve.release_threshold_m)):
                self.contact_seen_during_press=True
            qualifying_contacts=contacts
            # Native adhesion needs a finite release layer for suction. An
            # actual contact during this press cycle is mandatory; its small
            # compliance gap may persist through button release. Pressing and
            # releasing entirely in air never qualifies capture.
            if (self.valve.active or self.contact_seen_during_press) and self.release_gap:
                near=np.any(self.lip_geoms[gs],axis=1)&(data.contact.dist<=self.release_gap)
                qualifying_contacts=gs[near]
            valid=bool(len(qualifying_contacts)>0 and
                np.all(np.any(self.specimen_geoms[qualifying_contacts],axis=1)) and
                not np.any(self.paint_geoms[qualifying_contacts]))
            ready=bool(valid and aligned and inside)
            if not ready:self.contact_seen_during_press=False
        command=self.valve.update(-float(data.qpos[self.button_q]),ready)
        if not self.valve.pressed:self.contact_seen_during_press=False
        data.ctrl[self.actuator]=command
        state=(self.valve.pressed,sealed,bool(command),invalid)
        if self.contact_interface:state=(*state,ready)
        if state!=self.previous:
            self.events.append(dict(time_s=float(data.time),button_pressed=state[0],
                native_seal=state[1],adhesion_active=state[2],invalid_surface=state[3]))
            if self.contact_interface:self.events[-1]['external_contact_ready']=ready
            self.previous=state
        result=dict(button_pressed=state[0],native_seal=state[1],
            adhesion_active=state[2],invalid_surface=state[3],lip_contacts=len(np.unique(touching)))
        if self.contact_interface:result['external_contact_ready']=ready
        return result
