"""Plant-only switch feedback for FTIRProcess; unknown setup fails closed."""
from dataclasses import dataclass
import mujoco
import numpy as np

from ftir_process import InstrumentObservation


@dataclass(frozen=True)
class Setup:
    powered: bool = False
    software_ready: bool = False
    accessory_connected: bool = False
    selector: str = 'UNKNOWN'
    configuration_id: str = ''


@dataclass(frozen=True)
class Mount:
    object_id: str | None = None
    kind: str | None = None
    valid: bool = False


class NativeInstrumentAdapter:
    def __init__(self, model, mount_audit=None):
        self.m = model
        self.mount_audit = mount_audit
        self.keys = {model.body('nicolet_key_'+str(i)).id:i for i in range(4)}
        root = model.body('lab_nicolet').id
        self.device_bodies = {root}
        for b in range(root+1,model.nbody):
            if int(model.body_parentid[b]) in self.device_bodies:self.device_bodies.add(b)

    def observe(self, data, setup=Setup(), mount=None):
        """Call after mj_forward at this state; mounting must be independently sensed."""
        if mount is None:
            mount=self.mount_audit.observe(data) if self.mount_audit is not None else Mount()
        if not isinstance(mount,Mount):raise TypeError('Expected private Mount assessment')
        contacts = [False]*4
        for i,c in enumerate(data.contact):
            bodies=[int(self.m.geom_bodyid[int(g)]) for g in c.geom]
            for a,b in [bodies,bodies[::-1]]:
                if a in self.keys and b not in self.device_bodies:
                    f=np.zeros(6);mujoco.mj_contactForce(self.m,data,i,f)
                    if f[0]>.01:contacts[self.keys[a]]=True
        closed=(abs(float(data.joint('nicolet_cover_hinge').qpos[0]))<.01 and
                abs(float(data.joint('nicolet_door_slide').qpos[0]))<.001)
        return InstrumentObservation(float(data.time), setup.powered,setup.software_ready,
            setup.accessory_connected,setup.selector,setup.configuration_id,closed,
            mount.object_id,mount.kind,mount.valid,
            tuple(float(data.joint('nicolet_key_slide_'+str(i)).qpos[0]) for i in range(4)),tuple(contacts))
