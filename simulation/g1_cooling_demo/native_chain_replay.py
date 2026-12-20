"""One continuous FTIR plant. Record held controls and replay without any policy."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryFile, TemporaryDirectory
import shutil
import zipfile

import mujoco
import numpy as np

from continuous_contact_audit import integration_digest


SPEC = mujoco.mjtState.mjSTATE_INTEGRATION
PERIOD = .0000125
SEGMENTS = ('1-4', '5-6', '7-8', '9a', '9b', '10', '11-12')
ROW = np.dtype([('step', '<u8'), ('ctrl', '<f8', (44,))])


def state(m, d):
    values = np.empty(mujoco.mj_stateSize(m, SPEC))
    mujoco.mj_getState(m, d, values, SPEC)
    return values


def sha(path):
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _cache_model(model, directory):
    """Publish a completed MJB once, even when episodes finish concurrently."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    raw = np.empty(mujoco.mj_sizeModel(model), dtype=np.uint8)
    mujoco.mj_saveModel(model, buffer=raw)
    digest = hashlib.sha256(raw).hexdigest()
    target = directory / (digest + '.mjb')
    if not target.exists():
        with TemporaryDirectory(dir=directory) as tmp:
            staged = Path(tmp) / 'plant.mjb'
            staged.write_bytes(raw)
            try:
                os.link(staged, target)
                return digest
            except FileExistsError:
                pass  # A different writer published this digest first.
    if sha(target) != digest:
        raise ValueError('Compiled model mismatch')
    return digest


def episode_budget_steps(contract, budget_s=None):
    """A common host limit, never a duration inferred from the recorded policy."""
    declared = contract.get('episode_budget_s')
    if budget_s is None:
        budget_s = declared
    if budget_s is None:
        raise ValueError('Provide a common episode_budget_s or --budget-s for independent policies')
    if not np.isfinite(budget_s) or budget_s<=0 or (declared is not None and declared!=budget_s):
        raise ValueError('Invalid or inconsistent episode budget')
    steps = round(budget_s/PERIOD)
    if steps%80 or abs(steps*PERIOD-budget_s)>1e-8:
        raise ValueError('Episode budget must contain whole 1 ms control periods')
    return steps


class NativeChain:
    """Stream once per motor update or device transition, counting every native step."""
    def __init__(self, directory, model, data, workers, before_forward, *, budget_s=None):
        if model.nu != 44 or model.opt.timestep != PERIOD:
            raise ValueError('Expected the 43-motor G1 and one device on the 12.5 us clock')
        self.directory, self.model, self.data = directory, model, data
        self.budget_s = budget_s
        self.device = None
        # Unlinked scratch file. Failed chains retain no control or model archive.
        self.stream = TemporaryFile(dir=directory)
        self.archive = zipfile.ZipFile(self.stream, 'w', zipfile.ZIP_DEFLATED, compresslevel=1)
        self.meta = dict(mujoco=mujoco.__version__, workers=workers, dt=PERIOD,
                         world_sha256=sha(directory/'world.xml'), contract_sha256=sha(directory/'contract.json'),
                         initial=integration_digest(model, data), phases=[],captures=[],
                         active_key=[],planned_crouch_m=[])
        self._save('before_forward', before_forward)
        self._save('initial_integration', state(model, data))
        self.rows = np.empty(32768, ROW)
        self.count = self.blocks = self.steps = 0
        self.last = self.phase = None

    def capture(self, segment, stream):
        """Index exposures at the input state, before advancing the plant."""
        frames = self.meta['captures']
        frames.append([self.steps,segment,stream,len(frames)])

    def mark(self, name, value):
        rows = self.meta[name]
        if not rows or rows[-1][1]!=value:
            rows.append([self.steps,value])

    def navigation(self, events):
        """Keep only public route origin, declared targets and waypoint clock."""
        self.meta['navigation'] = []
        for e in events:
            kind = e.get('kind')
            if kind not in ('sensor_based_groot_loaded_handoff','coarse_waypoint_reached'):
                continue
            row = dict(step=round(e['time_s']/PERIOD),kind=kind)
            if kind=='sensor_based_groot_loaded_handoff':
                row.update(origin=e['estimated_origin_xy_m'],route=e['route'])
            else:
                row['index'] = int(e['index'])
            self.meta['navigation'].append(row)

    def _save(self, name, values):
        with self.archive.open(name+'.npy', 'w') as f:
            np.lib.format.write_array(f, values, allow_pickle=False)

    def _flush(self):
        if self.count:
            self._save(f'controls_{self.blocks}', self.rows[:self.count])
            self.blocks += 1
            self.count = 0

    def policy_step(self, torque43):
        """Host entry for a policy with no demonstration phases. Advances exactly 1 ms.

        Start after the common initial mj_forward. The host alone owns the plant,
        supplies observations and calls finish() on termination or timeout.
        """
        command = np.asarray(torque43,dtype=float)
        if command.shape!=(43,) or not np.isfinite(command).all():
            raise ValueError('Policy must supply exactly 43 finite motor commands')
        m,d = self.model,self.data
        if self.device is None:
            from laboratory_actuation import ftir_motor_ids
            from vacuum_pen_interface import NativeVacuumPen
            c = json.loads((self.directory/'contract.json').read_bytes())
            if (self.steps or c['model_sha256']!=self.meta['world_sha256']
                    or not np.array_equal(c['initial_qpos'],d.qpos) or not np.array_equal(c['initial_qvel'],d.qvel)
                    or integration_digest(m,d)!=self.meta['initial']):
                raise ValueError('Policy did not start from the common initial plant')
            self.meta['episode_budget_steps'] = episode_budget_steps(c,self.budget_s)
            self.motors = ftir_motor_ids(m)
            self.device = NativeVacuumPen(m,contact_interface=True)
        if self.steps+80>self.meta['episode_budget_steps']:
            raise TimeoutError('FTIR episode budget exhausted')
        limited = m.actuator_ctrllimited[self.motors] != 0
        low, high = m.actuator_ctrlrange[self.motors].T
        if np.any(limited & ((command < low) | (command > high))):
            raise ValueError('Policy command exceeds the G1/Dex3 motor control range')
        d.ctrl[self.motors] = command
        for substep in range(80):
            self.device.update(d)
            self.before_step(d,None,None,substep==0)
            mujoco.mj_step(m,d)

    def before_step(self, data, segment, phase, tick):
        if data is not self.data:
            raise ValueError('Plant replaced during recording')
        # Detect even a one-substep device transition between motor packets.
        command = data.ctrl.tobytes()
        key = (segment, phase) if segment is not None else None
        if (key is None)!=(self.device is not None):
            raise ValueError('Cannot mix policy and demonstration recording')
        if tick or command != self.last or key != self.phase:
            if key != self.phase:
                self.meta['phases'].append(dict(segment=segment, phase=phase, step=self.steps,
                                                digest=integration_digest(self.model, data)))
                self.phase = key
            self.rows[self.count] = (self.steps, data.ctrl)
            self.last = command
            self.count += 1
            if self.count == len(self.rows):
                self._flush()
        self.steps += 1

    def finish(self, *, model_cache=None):
        self._flush()
        self.meta.update(steps=self.steps, blocks=self.blocks, terminal=integration_digest(self.model, self.data))
        if model_cache is None:
            with TemporaryDirectory(dir=self.directory) as tmp:
                mjb = Path(tmp)/'plant.mjb'
                mujoco.mj_saveModel(self.model, str(mjb))
                self.meta['mjb_sha256'] = sha(mjb)
                self.archive.write(mjb, 'plant.mjb')
        else:
            self.meta.update(model_storage='cache', mjb_sha256=_cache_model(self.model, model_cache))
        self.archive.writestr('metadata.json', json.dumps(self.meta))
        self.archive.close()
        self.stream.seek(0)
        path = self.directory/'native_chain.zip'
        with path.open('xb') as dst:
            shutil.copyfileobj(self.stream, dst, 1 << 20)
        self.stream.close()
        print(f'Native chain {self.steps} steps sha256={sha(path)}', flush=True)


class MeasurementComponent:
    """One uninterrupted instrument observer, independent of policy and demo phases."""

    def __init__(self, configuration_id, model=None):
        from ftir_process import FTIRProcedureAudit
        self.configuration_id = configuration_id
        self.procedure = FTIRProcedureAudit()
        if model is not None:
            from ftir_mount_audit import NativeMountAudit
            from ftir_process_adapter import NativeInstrumentAdapter
            self.adapter = NativeInstrumentAdapter(model, NativeMountAudit(model))

    def observe_native(self, data, setup):
        """Supply consecutive native states at 5 ms intervals, including specimen exchange."""
        self.procedure.update(self.adapter.observe(data, setup=setup))

    def report(self):
        # The console only emits completed receipts after physical key contact,
        # dwell, ENTER and uninterrupted acquisition. Use the actual linked
        # background, never a different good reference from earlier in the run.
        receipts = self.procedure.receipts
        sample = next((r for r in reversed(receipts) if r['kind']=='sample'), None)
        source = sample['background_receipt'] if sample else None
        background = next((r for r in reversed(receipts) if r['kind']=='background'
                           and (source is None or r['sequence']==source['sequence'])), None)
        checks = dict(
            reference=bool(background and background['physical_procedure_valid']
                           and background['object_id']=='pike_reference'),
            witness=bool(sample and sample['physical_procedure_valid']
                         and sample['object_id']=='optical_witness_white'),
            configuration=bool(background and sample and self.configuration_id and
                               background['configuration_id']==sample['configuration_id']==self.configuration_id),
            linked_acquisition=bool(background and sample and
                                    sample.get('qualified_background_sequence')==background['sequence']
                                    and background['finished_s']<=sample['started_s']))
        return dict(scope='measurement_component', passed=all(checks.values()), checks=checks,
                    background=background, sample=sample, scientific_spectrum_generated=False,
                    includes_cleanup=False)


class OutcomeHistory:
    """Physical handovers and the last uninterrupted support intervals, in native ticks."""
    # Scene design: 0.15 m working clearance plus the 0.20 m exit allowance.
    REQUIRED_CLEARANCE_M = .35
    # Use the reference return's last second of support, independent of lid timing.
    REQUIRED_CAP_SUPPORT_S = 1.

    def __init__(self, start, dt):
        self.dt = dt
        self.start = self.last = float(start)
        self.steps = 0
        self.gap = False
        self.failure = None
        self.carried = set()
        self.tail = dict.fromkeys(('gold', 'cap', 'pen', 'tweezers', 'face_up'), 0)
        self.sample = self.opened = self.clearance = None
        self.unloaded = False
        self.clear = self.closed = self.empty = False

    def observe(self, t, *, sample, held, supported, settled, cover, slide, distance, clear, empty, failure):
        self.steps += 1
        if not np.isfinite(t) or abs(t-self.last-self.dt)>1e-8:
            self.gap = True
        self.last = t
        self.failure = self.failure or failure
        # A hand or tool may withdraw only once a real reaction exists.
        # Resting objects may remain untouched throughout the experiment.
        for name in held:
            if held[name] and not supported[name]:
                self.carried.add(name)
            if name in self.carried and not supported[name] and not held[name]:
                self.failure = self.failure or 'unsupported_release_'+name
            if supported[name]:
                self.carried.discard(name)
        for name in self.tail:
            self.tail[name] = self.tail[name]+1 if settled[name] and not held[name] else 0
        if sample != self.sample:
            self.sample, self.opened = sample, None
            self.tail['face_up'] = 0
            self.unloaded = False
        self.closed = abs(cover)<.01 and abs(slide)<.001
        self.clear, self.empty = clear, empty
        if sample is not None and t>sample:
            if cover<=-.95:
                self.opened = t
                if empty:
                    self.unloaded = True
            if not empty:
                self.unloaded = False
        self.clearance = distance

    def report(self, measurement, expected_steps):
        sample = measurement['sample']
        covered = self.steps>1 and self.steps==expected_steps and not self.gap
        duration = {k:v*self.dt for k,v in self.tail.items()}
        checks = dict(continuous_native_history=covered, safe_handling=self.failure is None,
            linked_measurement=bool(measurement['passed'] and sample and
                self.start<=measurement['background']['started_s'] and
                self.sample==sample['finished_s'] and self.sample<self.last),
            reference_in_cap=duration['gold']>=self.REQUIRED_CAP_SUPPORT_S,
            pen_released_on_rest=duration['pen']>=.99,
            tweezers_released_on_tray=duration['tweezers']>=.2,
            unloaded_face_up=duration['face_up']>=.5 and self.unloaded and self.empty,
            reopened_and_closed=self.opened is not None and self.closed,
            withdrawn=self.clear and self.clearance is not None and self.clearance>=self.REQUIRED_CLEARANCE_M)
        return dict(scope='task_outcome', passed=all(checks.values()), incomplete=not covered or self.clearance is None,
                    checks=checks, native_steps=self.steps, failure=self.failure,
                    stable_support_s=duration, bench_clearance_m=self.clearance,
                    required_cap_support_s=self.REQUIRED_CAP_SUPPORT_S,
                    required_bench_clearance_m=self.REQUIRED_CLEARANCE_M,
                    support_scope='Continuous final physical support on the declared cap, pen rest, tray and unload slides')


class TaskOutcome:
    """Observe the integrated plant, with no controller, phase index or trajectory input."""
    def __init__(self, m, d, contract, imported, bg, setup):
        from support_placement_audit import SupportPlacementAudit
        from tool_contact_guard import ToolContactGuard
        self.m, self.setup = m, setup
        self.history = OutcomeHistory(d.time,m.opt.timestep)
        self.measurement = MeasurementComponent(bg['device_process_configuration_id'], m)
        self.mount = self.measurement.adapter.mount_audit
        self.guard = ToolContactGuard(m,contract,imported)
        self.device = np.isin(m.geom_bodyid,list(self.measurement.adapter.device_bodies))
        self.bench = self._worktop_bounds(d)
        self.initial = set()
        self.accessed = set()
        self.source_slide = m.geom('materials_glass_slide_contact').id
        self.limits = self.guard.limits
        self.port = {m.geom(n).id for n in self.mount.geoms}
        self.robot, self.gold, self.cup, self.pen, self.rest, self.tool, self.white = [
            m.body(n).id for n in ('pelvis','pike_reference','pike_reference_cap','vacuum_pen',
                                   'pen_parking_rest','tweezer','optical_witness_white')]
        self.home = d.xpos.copy()
        gold_velocity = d.joint('pike_reference_free').qvel
        self.gold_linear,self.gold_angular = gold_velocity[:3],gold_velocity[3:]
        self.gold_weight = float(-m.body_mass[self.gold]*m.opt.gravity[2])
        self._bind_cap(d)
        self.root = m.body_rootid[m.geom_bodyid]
        self.names = {self.gold:'gold',self.cup:'cap',self.tool:'tweezers',self.pen:'pen',self.white:'face_up'}
        self.track = np.isin(self.root,list(self.names))
        self.copper = m.geom('optical_copper_witness').id
        self.lip = m.body('vacuum_pen_lip').id
        self._bind_pen_rest(d)
        self.optical = m.geom('pike_reference_optical_face').id
        self.valve = m.actuator('vacuum_pen_suction').id
        self.force = np.empty(6)
        self._bind_contact_roles(bg)
        self.support = SupportPlacementAudit(m, self.guard.tool|{self.lip},
            contract['retained_specimen_contract']['observed_flip'],back_down=True)
        # Translate the declared staging face to the actual second glass pair.
        delta = [d.joint(f'unload_{s}_materials_glass_slide_free').qpos[:3] -
                 d.joint(f'staging_{s}_materials_glass_slide_free').qpos[:3] for s in 'ab']
        if np.linalg.norm(delta[0]-delta[1])>1e-6 or np.linalg.norm(delta[0])<.05:
            raise ValueError('Missing parallel unload bridge')
        self.support.center += delta[0]
        self.glass = self.support.supports | {m.geom('materials_glass_slide_contact').id}
        self.support.supports = {m.geom(f'unload_{s}_materials_glass_slide_contact').id for s in 'ab'}
        self.glass |= self.support.supports
        self.support.support_names = {g:m.geom(g).name for g in self.support.supports}
        self._bind_unload_bridge()
        self.probe = self.sleep_key = None
        # Gold-to-cap reactions are counted only from the gold side. The cap's
        # own support is the fixed worktop, so a moving gold piece cannot
        # invalidate a sleeping cap's bench cache on every native step.
        self.pairs = [(self.gold,self.cup),(self.pen,self.rest),(self.tool,self.guard.tray)]
        self.sample = None

    @classmethod
    def from_evidence(cls,root,meta,m,d,*,instrument_contract=None,setup=None):
        # Same fixed initial state and instrument setup as the demonstration.
        # No navigation record, closeout schedule or reference recipe is required.
        from ftir_process_adapter import Setup
        def read(path,digest=None):
            if digest is not None and sha(path)!=digest:
                raise ValueError('Outcome input digest mismatch: '+str(path))
            return json.loads(path.read_bytes())
        c = read(root/'contract.json',meta['contract_sha256'])
        s = root/'placement/stage78'
        bg = read(instrument_contract or s/'contract.json')
        prep = read(setup or (instrument_contract.parent if instrument_contract else s)/'prepared_setup_review.json',
                    bg['prepared_setup_review_sha256'])
        if (c['model_sha256']!=meta['world_sha256']
                or (instrument_contract is None and bg['world_sha256']!=meta['world_sha256'])
                or m.neq or m.nplugin or not np.array_equal(c['initial_qpos'],d.qpos)
                or not np.array_equal(c['initial_qvel'],d.qvel)):
            raise ValueError('Task did not start from the declared intact plant')
        return cls(m,d,c,read(root/'laboratory_import.json',c['laboratory_import_sha256']),
                   bg,Setup(**prep['setup']))

    def _contacts(self,d,selected):
        """Yield oriented target/other pairs and actual vertical reactions."""
        for i in selected:
            c = d.contact[int(i)]
            a,b = map(int,c.geom)
            ra,rb = self.root[a],self.root[b]
            if ra==rb:
                continue
            mujoco.mj_contactForce(self.m,d,int(i),self.force)
            z = float(c.frame.reshape(3,3)[:,2]@self.force[:3])
            for own,other,r,s,up in ((a,b,ra,rb,-z),(b,a,rb,ra,z)):
                if r in self.names and not (r==self.cup and s==self.gold):
                    yield own,other,r,s,up,float(self.force[0]),float(c.dist),c.pos

    def _sleeping(self,d):
        # Native sleep omits constraints. Recompute on a separate plant state,
        # keyed by sleeping island pose, never by a previously recorded load.
        m = self.m
        bodies = [r for r in self.names if d.tree_asleep[m.body_treeid[r]]>=0]
        if not bodies:
            self.sleep_key = None
            return ()
        neighbors = [s for r,s in self.pairs if r in bodies]
        key = (tuple(bodies),d.xpos[bodies+neighbors].tobytes(),d.xquat[bodies+neighbors].tobytes())
        if key!=self.sleep_key:
            if self.probe is None:
                self.probe = mujoco.MjData(m)
            p = self.probe
            p.time = d.time
            for field in ('qpos','qvel','act','ctrl','qfrc_applied','xfrc_applied',
                          'mocap_pos','mocap_quat','eq_active','qacc_warmstart'):
                getattr(p,field)[:] = getattr(d,field)
            mujoco.mj_forward(m,p)
            if np.any(p.warning.number):
                raise ValueError('Cannot recover sleeping support forces')
            self.sleep_contacts = [row for row in self._contacts(p,range(p.ncon)) if row[2] in bodies]
            self.sleep_key = key
        return self.sleep_contacts

    def _worktop_bounds(self,d):
        """Bind the actual fixed FTIR worktop from the hash-checked laboratory import."""
        m = self.m
        if len(self.guard.bench)!=1:
            return None
        name = next(iter(self.guard.bench))
        g = mujoco.mj_name2id(m,mujoco.mjtObj.mjOBJ_GEOM,name)
        if (g<0 or m.body_weldid[m.geom_bodyid[g]]!=0 or
                not (m.geom_contype[g] or m.geom_conaffinity[g])):
            return None
        R = d.geom_xmat[g].reshape(3,3)[:2]
        pos = d.geom_xpos[g,:2]
        if m.geom_type[g]==mujoco.mjtGeom.mjGEOM_MESH:
            mesh = m.geom_dataid[g]
            start = m.mesh_vertadr[mesh]
            vertices = m.mesh_vert[start:start+m.mesh_vertnum[mesh]] @ R.T + pos
            low,high = vertices.min(axis=0),vertices.max(axis=0)
        elif m.geom_type[g]==mujoco.mjtGeom.mjGEOM_BOX:
            half = abs(R) @ m.geom_size[g]
            low,high = pos-half,pos+half
        else:
            return None
        if not np.all(np.isfinite([low,high])) or not np.all(high>low):
            return None
        self.device[g] = True  # Only the terminal contact check uses this mask.
        return name,low,high

    def _exit_state(self,d):
        distance = None if self.bench is None else float(np.linalg.norm(
            d.qpos[:2]-np.clip(d.qpos[:2],*self.bench[1:])))
        g = d.contact.geom
        contact = np.any(np.any(self.device[g],axis=1) & np.any(self.root[g]==self.robot,axis=1)
                         & (d.contact.dist<=0))
        return distance,not contact

    def _bind_contact_roles(self,bg):
        """Mirror only the named Dex3 distal pads on this observer's private guard."""
        m = self.m
        tips = {digit:{m.body(f'{side}_hand_{digit}_link').id for side in ('left','right')}
                for digit in ('index_1','middle_1','thumb_2')}
        equivalents = {b:pair for pair in tips.values() for b in pair}
        def paired(ids):
            return {pad for b in ids for pad in equivalents.get(b,(b,))}
        self.guard.allowed = paired(self.guard.allowed)
        self.intended = set()
        def allow(geoms,pads):
            self.intended.update((m.geom(g).id,b) for g in geoms for b in pads)
        for kind in ('opening','closing'):
            allow(bg[kind+'_intended_parts'],paired(m.body(n).id for n in bg[kind+'_finger_bodies']))
        allow(['pike_reference_holder'],paired(m.body(n).id for n in bg['reference_finger_bodies']))
        allow(['vacuum_pen_button_cap'],tips['index_1'])
        allow(['vacuum_pen_barrel'],equivalents)
        self.key = {m.body(f'nicolet_key_{i}').id for i in range(4)}
        self.indices = tips['index_1']

    def _depth(self,g,h):
        m = self.m
        a,b = m.geom_bodyid[g],m.geom_bodyid[h]
        if ((g,b) in self.intended or (h,a) in self.intended
                or (a in self.key and b in self.indices) or (b in self.key and a in self.indices)):
            return .00025
        if self.pen in (self.root[g],self.root[h]) or self.gold in (a,b):
            return .00002
        return self.guard.bound((g,h))

    def _bind_unload_bridge(self):
        m = self.m
        self.bridge = tuple(sorted(self.support.supports))
        if len(self.bridge)!=2 or any(m.geom_type[g]!=mujoco.mjtGeom.mjGEOM_BOX for g in self.bridge):
            raise ValueError('Expected two rectangular unload slides')
        self.slide_axes = [int(np.argmax(m.geom_size[g,:2])) for g in self.bridge]
        mid = m.geom_dataid[self.copper]
        start = m.mesh_vertadr[mid]
        self.copper_vertices = m.mesh_vert[start:start+m.mesh_vertnum[mid]].astype(float)

    def _unloaded(self,d):
        # Keep all native placement checks except the controller's chosen XY point.
        row = self.support.latest
        if (not row or not self.bench or not row['face_angle_rad']<.03 or
                not all(v for k,v in row['checks'].items() if k!='face_at_declared_support')):
            return False
        # SupportPlacementAudit just solved sleeping contacts in its private
        # MjData. Read that same frame, without waking the plant or solving twice.
        tree = self.m.body_treeid[self.white]
        if tree>=0 and d.tree_asleep[tree]>=0:
            d = self.support.probe
        center = d.geom_xpos[self.copper]
        face = d.xpos[self.white]+d.xmat[self.white].reshape(3,3)@self.support.face
        copper = d.geom_xmat[self.copper].reshape(3,3)
        for i,(g,long) in enumerate(zip(self.bridge,self.slide_axes)):
            R = d.geom_xmat[g].reshape(3,3)
            half = self.m.geom_size[g]
            offset = center-d.geom_xpos[g]
            inward = R[:,1-long]
            if inward @ (d.geom_xpos[self.bridge[1-i]]-d.geom_xpos[g])<0:
                inward = -inward
            # The disk center must span the gap. Both glass edges must reach
            # beneath the disk, and neither end of the slide may be overhung.
            if (inward@(d.xipos[self.white]-d.geom_xpos[g])<half[1-long]
                    or R[:,2]@self.support.normal<=self.alignment_cos
                    or abs((face-d.geom_xpos[g])@R[:,2]-half[2])>=.001):
                return False
            projection = self.copper_vertices @ (copper.T @ R[:,long])+offset@R[:,long]
            if np.max(np.abs(projection))>half[long]+1e-8:  # float32 mesh roundoff
                return False
            if np.min(self.copper_vertices @ (copper.T @ inward))+offset@inward>=half[1-long]:
                return False
            reaction = 0.
            top_contact = False
            for ci in np.flatnonzero(np.any(d.contact.geom==g,axis=1) & (d.contact.dist<=0)):
                c = d.contact[int(ci)]
                first = c.geom[0]==g
                other = c.geom[int(first)]
                if other==self.copper:
                    top_contact |= (1 if first else -1)*(c.frame[:3]@R[:,2])>self.alignment_cos
                    continue
                if other!=self.cap_bench:
                    return False
                mujoco.mj_contactForce(self.m,d,int(ci),self.force)
                reaction += (-1 if first else 1)*float(c.frame.reshape(3,3)[:,2]@self.force[:3])
            if not top_contact or reaction<=.001:
                return False
        return True

    def _bind_cap(self,d):
        m = self.m
        self.cap_base = m.geom('pike_reference_cap_surface_floor').id
        self.cap_rim = {m.geom(f'pike_reference_cap_surface_wall_{i}').id for i in range(32)}
        self.cap_bench = m.geom(self.bench[0]).id if self.bench else -1
        self.holder = m.geom('pike_reference_holder').id
        self.cap_weight = float(-m.body_mass[self.cup]*m.opt.gravity[2])
        v = d.joint('pike_reference_cap_free').qvel
        self.cap_linear,self.cap_angular = v[:3],v[3:]
        # Seating depth from the holder end and the rim, not from the initial pose.
        def top(g):
            mesh = m.geom_dataid[g]
            if mesh<0:
                raise ValueError('Missing PIKE seating surface mesh')
            start = m.mesh_vertadr[mesh]
            body = m.geom_bodyid[g]
            p = m.mesh_vert[start:start+m.mesh_vertnum[mesh]] @ d.geom_xmat[g].reshape(3,3).T
            return float(((p+d.geom_xpos[g]-d.xpos[body]) @ d.xmat[body,2::3]).max())
        self.seat_height = top(self.holder)+max(top(g) for g in self.cap_rim)
        self.cap_offset,self.seat_error = np.empty(3),np.empty(3)
        self.alignment_cos = float(np.cos(.03))

    def _cap_seated(self,d,bench_load,reference_load):
        # The worktop bears both the cap and whatever load is on its rim.
        return (self.cap_weight>0 and abs(bench_load-reference_load-self.cap_weight)<=.1*self.cap_weight
                and d.xmat[self.cup,8]>self.alignment_cos
                and mujoco.mju_norm3(self.cap_linear)<.005 and mujoco.mju_norm3(self.cap_angular)<.02)

    def _gold_seated(self,d):
        if d.xmat[self.cup,2::3] @ d.xmat[self.gold,2::3] >= -self.alignment_cos:
            return False
        np.subtract(d.xpos[self.gold],d.xpos[self.cup],out=self.cap_offset)
        mujoco.mju_mulMatTVec3(self.seat_error,d.xmat[self.cup],self.cap_offset)
        self.seat_error[2] -= self.seat_height
        # 25 mm cap inradius minus 23 mm shoulder radius. Yaw is unrestricted.
        return mujoco.mju_norm3(self.seat_error)<.002

    def _cap_stable(self,cap_load,on_port):
        # Same support and velocity tolerances as NativeMountAudit, now on the cap.
        return (not on_port and self.gold_weight>0 and abs(cap_load-self.gold_weight)<=.1*self.gold_weight
                and mujoco.mju_norm3(self.gold_linear)<.005 and mujoco.mju_norm3(self.gold_angular)<.02)

    def _bind_pen_rest(self,d):
        """Recover the authored 16-sided bore, excluding the bench-only proxy."""
        m = self.m
        self.collar = m.geom('vacuum_pen_front_collar').id
        self.wedges = {m.geom(f'pen_rest_wedge_{i}').id for i in range(16)}
        # Each sector has two inner corners at each height. Their midpoint
        # defines one boundary of the regular polygon in stand coordinates.
        faces,levels = [],[]
        rest_R = d.xmat[self.rest].reshape(3,3)
        for g in sorted(self.wedges):
            mesh = m.geom_dataid[g]
            if m.geom_bodyid[g]!=self.rest or mesh<0:
                raise ValueError('Missing bored pen rest geometry')
            a = m.mesh_vertadr[mesh]
            points = m.mesh_vert[a:a+m.mesh_vertnum[mesh]] @ d.geom_xmat[g].reshape(3,3).T + d.geom_xpos[g]
            local = (points-d.xpos[self.rest]) @ rest_R
            r = np.linalg.norm(local[:,:2],axis=1)
            inner = local[r<(r.min()+r.max())/2]
            if not len(inner):
                raise ValueError('Missing pen rest inner wall')
            low,high = inner.min(axis=0),inner.max(axis=0)
            faces.append((low[:2]+high[:2])/2)
            levels.append((low[2],high[2]))
        self.bore_bottom,self.bore_top = np.mean(levels,axis=0)
        faces = np.asarray(faces)
        radii = np.linalg.norm(faces,axis=1)
        lip_radius = max(np.linalg.norm(m.geom_pos[g,:2])+m.geom_size[g,0]
                         for g in np.flatnonzero(m.geom_bodyid==self.lip))
        self.bore_normals = faces / radii[:,None]
        self.bore_limits = radii-lip_radius
        self.pen_weight = float(-m.body_subtreemass[self.pen]*m.opt.gravity[2])
        velocity = d.joint('vacuum_pen_free').qvel
        self.pen_linear,self.pen_angular = velocity[:3],velocity[3:]
        self.lip_offset,self.lip_local = np.empty(3),np.empty(3)

    def _pen_parked(self,d,collar_load,released,suction,pressed):
        if (not released or suction or pressed or collar_load<=.8*self.pen_weight
                or np.linalg.norm(d.xpos[self.rest]-self.home[self.rest])>=.001
                or mujoco.mju_norm3(self.pen_linear)>=.005 or mujoco.mju_norm3(self.pen_angular)>=.02):
            return False
        # A collar on the rim is insufficient if the tip hangs outside the stand.
        np.subtract(d.xpos[self.lip],d.xpos[self.rest],out=self.lip_offset)
        mujoco.mju_mulMatTVec3(self.lip_local,d.xmat[self.rest],self.lip_offset)
        return (d.xmat[self.rest,8]>0 and d.xmat[self.pen,8]>0
                and self.bore_bottom<self.lip_local[2]<self.bore_top
                and np.all(self.bore_normals @ self.lip_local[:2] <= self.bore_limits))

    def observe_native(self,d,status):
        from itertools import chain
        m, history, lim = self.m, self.history, self.limits
        if (history.steps+1)%400==0:
            self.measurement.observe_native(d,self.setup)
            receipts = self.measurement.procedure.receipts
            if receipts and receipts[-1]['kind']=='sample':
                self.sample = receipts[-1]['finished_s']
        failure = None
        if (np.any(d.warning.number) or np.any(d.xfrc_applied) or np.any(d.qfrc_applied)
                or not np.isfinite(d.qpos).all() or not np.isfinite(d.qvel).all()
                or d.qpos[2]<lim['minimum_pelvis_height_m']
                or d.xmat[self.robot,8]<lim['minimum_upright_cosine']):
            failure = 'invalid_native_state'
        suction = status['adhesion_active']
        if status['invalid_surface'] or float(suction)!=d.ctrl[self.valve]:
            failure = 'invalid_pen_contact'
        g = d.contact.geom
        for i in np.flatnonzero(d.contact.dist < -self.guard.minimum_bound):
            if -d.contact.dist[i]>self._depth(*g[i]):
                failure = 'penetration'
                break
        held = dict.fromkeys(history.tail,False)
        load = dict.fromkeys(history.tail,0.)
        cap_load = 0.
        collar_load = 0.
        gold_on_port = False
        foreign = set()
        touched = set()
        source_loaded = False
        empty = True
        forces = {}
        active = np.flatnonzero(np.any(self.track[g],axis=1) & (d.contact.dist<=0.))
        sleeping = self._sleeping(d)
        for own,other,r,s,up,normal,dist,pos in chain(self._contacts(d,active),sleeping):
            if dist>0:
                continue
            if not np.isfinite(normal+up) or -dist>self._depth(own,other):
                failure = 'contact_bound'
            name = self.names[r]
            at_port = other in self.port
            if at_port:
                empty = False
                point = (pos-d.xpos[self.mount.port])@d.xmat[self.mount.port].reshape(3,3)
                if np.linalg.norm(point[:2]-self.mount.center_xy)<self.mount.radius-1e-9:
                    failure = 'measurement_aperture_contact'
            if s==self.robot:
                touched.add(name)
                body = m.geom_bodyid[other]
                forces[body] = forces.get(body,0.)+max(0.,normal)
                if forces[body]>lim['maximum_normal_force_n']:
                    failure = 'excessive_hand_load'
                if r==self.tool and body not in self.guard.allowed and normal>lim['maximum_unintended_hand_tool_load_n']:
                    failure = 'unintended_hand_tool_load'
                held[name] |= normal>.001
                if r==self.white:
                    failure = 'direct_witness_contact'
            elif r==self.white:
                if own in self.support.paint and not at_port:
                    failure = 'coating_contact'
                if s==self.pen and (m.geom_bodyid[other]!=self.lip or own!=self.copper):
                    failure = 'non_copper_pen_contact'
                if s==self.tool or s==self.pen:
                    touched.add(name)
                    held[name] |= (s==self.tool and normal>.001) or (s==self.pen and suction)
                elif at_port or other in self.glass:
                    source_loaded |= other==self.source_slide and up>.001
                    load[name] += up
                elif normal>.001:
                    failure = 'foreign_witness_support'
            elif r==self.gold and (s==self.cup or at_port):
                # Both are valid transfer supports. Only the cap counts for storage.
                load[name] += up
                if at_port:
                    gold_on_port = True
                elif own==self.holder and other in self.cap_rim:
                    cap_load += up
                elif normal>.001:
                    foreign.add(name)
            elif r==self.cup and own==self.cap_base and other==self.cap_bench:
                load[name] += up
            elif r==self.pen and s==self.rest:
                load[name] += up
                if own==self.collar and other in self.wedges:
                    collar_load += up
            elif r==self.tool and s==self.guard.tray:
                load[name] += up
            elif normal>.001:
                foreign.add(name)
            if r==self.gold:
                local = (pos-d.xpos[r])@d.xmat[r].reshape(3,3)
                if own==self.optical or (np.linalg.norm(local[:2])<.009 and local[2]>.03285):
                    failure = 'gold_face_contact'
        held['face_up'] |= suction
        supported = {k:v>.001 for k,v in load.items()}
        if self.sample is not None:
            self.support.update(d,d.time)
        def released(k):
            return k not in touched and k not in foreign
        cap_ok = released('cap') and supported['cap'] and self._cap_seated(d,load['cap'],cap_load)
        settled = dict(
            cap=cap_ok,
            gold=cap_ok and released('gold') and supported['gold'] and self._gold_seated(d)
                 and self._cap_stable(cap_load,gold_on_port),
            pen=self._pen_parked(d,min(collar_load,load['pen']),released('pen'),suction,status['button_pressed']),
            tweezers=released('tweezers') and load['tweezers']>.05 and
                np.linalg.norm(d.joint('tweezer_free').qvel[:3])<.005,
            face_up=bool(released('face_up') and empty and self._unloaded(d)))
        closed = abs(d.joint('nicolet_cover_hinge').qpos[0])<.01 and abs(d.joint('nicolet_door_slide').qpos[0])<.001
        if not closed and self.measurement.procedure.console.operator_status()['busy']:
            # An opening shorter than the 5ms instrument sample still interrupts
            # the current request. A later complete retry remains eligible.
            self.measurement.procedure._active['errors'].add('cover_open')
        if not self.accessed and closed and empty and not touched:
            if source_loaded and d.xmat[self.white,8]<-np.cos(.03):
                self.initial.add('face_up')
            for k in ('gold','cap','pen','tweezers'):
                if settled[k]:
                    self.initial.add(k)
        self.accessed.update(touched)
        distance,clear = self._exit_state(d)
        history.observe(float(d.time),sample=self.sample,held=held,supported=supported,settled=settled,
            cover=float(d.joint('nicolet_cover_hinge').qpos[0]),
            slide=float(d.joint('nicolet_door_slide').qpos[0]),distance=distance,
            clear=not touched and clear,empty=empty,failure=failure)

    def report(self,expected_steps):
        result = self.history.report(self.measurement.report(),expected_steps)
        result['bench_geom'] = self.bench[0] if self.bench else None
        if self.bench is None:
            result['failure'] = result['failure'] or 'missing_or_invalid_ftir_bench_worktop'
        status = self.measurement.procedure.console.operator_status()
        result['checks'].update(initial_supports=self.initial==set(self.names.values()),
                                console_complete=status['sample_completed'] and status['background_available'])
        result['passed'] = all(result['checks'].values())
        return result


class PhysicalChain:
    """Read the original recipes, then observe one independently integrated plant."""
    def __init__(self, root, reference, meta, m, d, motors):
        from vacuum_pen_interface import reference_robot_limits
        from sample_contact_checks import CachedToolContactGuard
        from tool_replay_contacts import ToolReplayContacts
        from retained_flip_outcome import RetainedFlipMonitor
        from ftir_process_adapter import Setup, NativeInstrumentAdapter
        from ftir_process import FTIRProcedureAudit
        from laboratory_actuation import ftir_motor_ids

        self.hashes = {}
        def read(path, expected=None):
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if expected is not None and digest != expected:
                raise ValueError(f'Input digest differs: {path}')
            self.hashes[str(path)] = digest
            return json.loads(raw)

        self.m, self.d, self.motors = m, d, motors
        self.p = root/'placement'
        s = self.p/'stage78'
        c = self.c = read(root/'contract.json', meta['contract_sha256'])
        self.pc = read(self.p/'contract.json')
        self.recipe = read(self.p/'recipe.json', self.pc['recipe_sha256'])
        imported = read(root/'laboratory_import.json', c['laboratory_import_sha256'])
        self.bg = read(s/'contract.json')
        self.recovery = read(s/'stage9a/contract.json')
        self.sample = read(s/'stage10/contract.json')
        self.close = read(s/'stage11_12/contract.json')
        self.ref = read(reference/'contract.json', self.bg['source_ref_contract_sha256'])
        self.rc = read(reference/'reference_contract.json', self.ref['source_reference_contract_sha256'])
        prep = read(s/'prepared_setup_review.json', self.bg['prepared_setup_review_sha256'])
        self.setup = Setup(**prep['setup'])
        self.console, self.adapter = FTIRProcedureAudit(), NativeInstrumentAdapter(m)
        if (c['model_sha256'] != meta['world_sha256'] or self.pc['source_contract_sha256'] != meta['contract_sha256']
                or self.pc['original_guard_contract'] != c or self.pc['physical_acceptance'] != c['physical_acceptance']
                or self.recipe != c['retained_specimen_contract']['observed_flip']
                or any(x['world_sha256'] != meta['world_sha256'] for x in
                       (self.pc, self.bg, self.recovery, self.sample, self.close))
                or m.neq or m.nplugin or not np.array_equal(motors, ftir_motor_ids(m))
                or not np.array_equal(d.qpos, c['initial_qpos']) or not np.array_equal(d.qvel, c['initial_qvel'])):
            raise ValueError('Chain inputs do not describe this initial plant')
        tree = reference_robot_limits(c)
        joints = m.actuator_trnid[motors, 0]
        limits = [tree.find(f"joint[@name='{m.joint(int(j)).name}']/limit") for j in joints]
        self.speed = np.array([float(x.get('velocity')) for x in limits])
        self.effort = np.array([float(x.get('effort')) for x in limits])
        self.qa, self.va, self.ranges = m.jnt_qposadr[joints], m.jnt_dofadr[joints], m.jnt_range[joints]
        self.lim = c['physical_acceptance']
        g = self.guard = CachedToolContactGuard(m,c,imported)
        self.reader = ToolReplayContacts(m,g.robot,g.tool,g.allowed,g.tray,g.floor,g.bench,self.lim,True)
        self.flip = RetainedFlipMonitor(m,d,g.tool,g.allowed,c['retained_specimen_contract'])
        self.robot = np.isin(m.geom_bodyid,list(g.robot))
        self.floors = {m.geom(n).id for n in g.floor}
        self.witness = m.geom_bodyid == g.coupon
        self.key_bodies = [m.body(f'nicolet_key_{i}').id for i in range(4)]
        self.contacts = self.contact_audit()
        self.home = d.body('pike_reference').xpos.copy()
        self.tool_z = float(d.body('tweezer').xpos[2])
        self.soles = np.array([m.site(n+'_sole').id for n in ('left','right')])
        self.starts = {(e['segment'],e['phase']):e['step'] for e in meta['phases']}
        self.begin = {s:min(e['step'] for e in meta['phases'] if e['segment']==s) for s in SEGMENTS}
        self.lift = self.starts['1-4','lift']
        self.carry = min(self.starts['1-4',n] for n in ('carry_raise','carry_preload') if ('1-4',n) in self.starts)
        self.route = self.starts['1-4','groot_loaded_transport']
        self.nav = {e['step']:e for e in meta.get('navigation',())}
        self.goals, self.waypoints = [], []
        self.keys = dict(meta.get('active_key',()))
        self.plans = dict(meta.get('planned_crouch_m',()))
        self.active_key, self.planned = -1, 0.
        self.captures = len(meta.get('captures',()))
        self.missing = [name for name in ('navigation','active_key','planned_crouch_m') if not meta.get(name)]
        self.opening = self.starts['1-4','retained_tool_opening']
        self.rim = self.starts['1-4','sample_rim_cycle']
        self.turn = self.starts['1-4','sample_observed_flip']
        self.start_z = self.ref['initial_qpos'][2]
        self.bilateral = self.held = self.lost = self.max_lost = self.preload = self.transit = 0
        self.drift = self.route_drift = self.travel = self.max_load = 0.
        self.raised = np.zeros(2)
        self.install = self.return_hold = self.cup_tail = self.mounted = 0
        self.departure = self.returning = self.exit_x = self.unload = self.restoring = None
        self.checks, self.measurements = {}, {}
        self.phase = self.segment = None
        self.tick = 0

    def command(self, step):
        """Evaluate events at the native input state used by the controller."""
        self.active_key = self.keys.get(step,self.active_key)
        self.planned = self.plans.get(step,self.planned)
        mark = self.nav.get(step)
        if mark is None:
            return
        from groot_carry_navigation import yaw, wrap
        d = self.d
        request = self.c['groot_transport_contract']['request']
        if mark['kind']=='sensor_based_groot_loaded_handoff':
            angle = yaw(d.sensor('imu_orientation').data)
            rot = np.array([[np.cos(angle),-np.sin(angle)],[np.sin(angle),np.cos(angle)]])
            for item in request['navigation_request']:
                goal = dict(xy_m=np.asarray(mark['origin'])+rot@item['goal_in_initial_heading_m'],
                            yaw_rad=wrap(angle+item['heading_offset_rad']),
                            speed_m_s=item.get('speed_m_s',.1),timeout_s=item.get('timeout_s',60.))
                if item.get('lateral_position_gain_per_s') is not None:
                    goal['lateral_position_gain_per_s'] = item['lateral_position_gain_per_s']
                self.goals.append(goal)
            self.checks['02_declared_route'] = (step==self.route and len(self.goals)==len(mark['route'])
                and all(g.keys()==r.keys() and all(np.allclose(g[k],r[k],rtol=0,atol=1e-6) for k in g)
                        for g,r in zip(self.goals,mark['route'])))
        else:
            index = mark['index']
            if index!=len(self.waypoints) or not 0<=index<len(self.goals):
                raise ValueError(f'Unexpected coarse waypoint {index} at {step}')
            goal = self.goals[index]
            self.waypoints.append(dict(step=step,error_m=float(np.linalg.norm(d.qpos[:2]-goal['xy_m'])),
                                       heading_rad=abs(wrap(yaw(d.qpos[3:7])-goal['yaw_rad']))))

    def contact_audit(self, parts=None, fingers=None):
        from continuous_contact_audit import ContinuousContactAudit
        m, c = self.m, self.bg
        bodies = lambda field: {m.body(n).id for n in c[field]}
        geoms = lambda field: {m.geom(n).id for n in c[field]}
        return ContinuousContactAudit(m,self.robot,m.body('pike_reference').id,
            m.body('pike_reference_cap').id,bodies('reference_finger_bodies'),self.floors,
            parts if parts is not None else geoms('opening_intended_parts'),
            fingers if fingers is not None else bodies('opening_finger_bodies'),
            geoms('closing_intended_parts'),bodies('closing_finger_bodies'))

    def before(self, segment, phase, step, device):
        from types import SimpleNamespace
        from ftir_mount_audit import NativeMountAudit
        from support_placement_audit import StagedWitnessGuard
        m,d = self.m,self.d
        if self.segment != segment:
            self.finish_segment()
            self.segment = segment
            contract = {'5-6':self.pc,'7-8':self.bg,'9a':self.recovery,
                        '10':self.sample,'11-12':self.close}.get(segment)
            if contract and (not np.array_equal(d.qpos,contract['initial_qpos'])
                             or not np.array_equal(d.qvel,contract['initial_qvel'])):
                raise ValueError(f'Original handoff state disagrees with replay at {segment}')
            transfer = self.sample['transfer_record']
            digest = {'7-8':self.bg['stage6_terminal_integration_sha256'],
                      '9a':self.recovery['boundary_integration_sha256'],
                      '9b':transfer['parent_integration_sha256'],
                      '10':transfer['terminal_integration_sha256'],
                      '11-12':self.close['boundary_integration_sha256']}.get(segment)
            if digest is not None and integration_digest(m,d)!=digest:
                raise ValueError(f'Original integration fingerprint disagrees with replay at {segment}')
            print(f'Native physical replay {segment} at step {step}',flush=True)
            if segment == '5-6':
                from support_placement_metrics import SupportPlacementMetrics
                self.metrics = SupportPlacementMetrics(m,d,self.guard,SimpleNamespace(motor_ids=self.motors),self.recipe)
            elif segment in ('7-8','9a'):
                self.staged = StagedWitnessGuard(m,dict(self.bg,apparatus_placement=dict(
                    self.bg['apparatus_placement'],path=str(self.p))))
                self.mount = NativeMountAudit(m)
            elif segment == '9b':
                self.begin_load(device)
            elif segment == '10':
                from ftir_process import FTIRProcedureAudit
                previous = self.console.background
                self.console = FTIRProcedureAudit()
                if previous is not None:
                    bg = {k:previous[k] for k in ('kind','sequence','configuration_id','started_s',
                        'finished_s','process_model','scientific_spectrum_generated')}
                    console = self.console.console
                    console.background, console.completed, console.phase = bg,[bg],'background_ready'
                    console._configuration = (self.setup.configuration_id,self.setup.powered,self.setup.software_ready)
                    self.console.background, self.console.receipts = previous,[previous]
            elif segment == '11-12':
                self.begin_closeout()
        self.phase,self.tick = phase,step
        if segment=='5-6':
            if phase=='wait_oriented_open':
                self.metrics.placement.set_events([dict(kind='oriented_tool_open_requested',time_s=float(d.time))])
            if phase=='parking_lift':
                from screen_public_tool_parking_goal import ParkingDepartureAudit
                self.departure = ParkingDepartureAudit(m,d,self.pc,self.metrics)
            if phase=='parking_walk':
                from screen_passive_tool_parking import CarrierReturnAudit
                lift = self.departure.report(d)
                station = self.metrics.report(self.metrics.steps*PERIOD)
                self.checks['05_supported_release'] = all(station['checks'].values())
                self.measurements['placement'] = station['placement']
                self.checks['06_retained_lift'] = lift['passed_retained_lift']
                self.returning = CarrierReturnAudit(m,d,self.pc,self.metrics,lift)
        if segment=='11-12' and phase=='exit_walk':
            self.exit_x = float(d.qpos[0])

    def tool(self, step):
        d,lim = self.d,self.lim
        row = self.reader.measure(d)
        f = row['forces']
        self.max_load = max(self.max_load,*f.values())
        problem = self.guard.first_violation(d,d.time-PERIOD)
        if (problem or row['violations'] or row['unexpected_load']>lim['maximum_unintended_hand_tool_load_n']
                or self.max_load>lim['maximum_normal_force_n']):
            raise ValueError(f'Invalid pickup or tool contact at step {step}: {problem or row}')
        loaded = f['thumb']>lim['minimum_thumb_load_n'] and min(f['index'],f['middle'])>lim['minimum_each_opposing_finger_load_n']
        height = d.body('tweezer').xpos[2]-self.tool_z
        free = loaded and row['support_force']<.01
        self.bilateral += int(loaded)
        self.held += int(free and height>=lim['minimum_actual_tool_lift_m'])
        if 0 < self.lift-step <= round(self.c['carry_contract']['minimum_native_loaded_before_lift_s']/PERIOD):
            self.preload += int(loaded)
        if step>=self.carry:
            site = d.site('right_wrist_reference')
            rel = site.xmat.reshape(3,3).T@(d.body('tweezer').xpos-site.xpos)
            if step==self.carry:
                self.origin = d.qpos[:2].copy()
                self.forward = d.body('pelvis').xmat.reshape(3,3)[:2,0].copy()
                self.forward /= np.linalg.norm(self.forward)
                self.baseline = d.site_xpos[self.soles,2].copy()
                self.initial_rel = rel.copy()
            held = free and (step>=self.route or height>=lim['minimum_actual_tool_lift_m'])
            self.lost = 0 if held else self.lost+1
            self.max_lost = max(self.max_lost,self.lost)
            self.drift = max(self.drift,float(np.linalg.norm(rel-self.initial_rel)))
            if held:
                self.travel = max(self.travel,float(-self.forward@(d.qpos[:2]-self.origin)))
                self.raised = np.maximum(self.raised,d.site_xpos[self.soles,2]-self.baseline)
            if step==self.route:
                self.route_rel = rel.copy()
            if self.route<=step<self.opening:
                self.route_drift = max(self.route_drift,float(np.linalg.norm(rel-self.route_rel)))
            if step>=self.route:
                self.transit += int(held)
        if step>=self.rim:
            if step==self.turn:
                self.flip.flip_start = float(d.time-PERIOD)
            problem = self.flip.update(d,float(d.time-PERIOD),self.rim*PERIOD)
            if problem:
                raise ValueError(problem)

    def placement(self,step):
        d = self.d
        if self.returning is None:
            problem = self.metrics.update(d,d.ctrl[self.motors])
            if self.departure is not None:
                self.departure.update(d,self.metrics)
                problem = problem or self.departure.failure
        else:
            problem = self.returning.update(d,d.ctrl[self.motors],
                release=self.phase=='parking_release' and step==self.tick)
        if problem:
            raise ValueError(problem)

    def begin_load(self,device):
        # Reuse the plant-only 9b observer without constructing an actor, reading
        # a production result or invoking its step() or handoff() methods.
        from types import SimpleNamespace
        from ftir_mount_audit import NativeMountAudit
        m,d = self.m,self.d
        self.mount = NativeMountAudit(m)
        self.mount_state = self.mount.observe(d)
        if self.mount_state.object_id is not None or d.ctrl[device.actuator] or abs(d.qpos[device.button_q])>.0005:
            raise ValueError('Expected empty port and inactive pen')
        pen,rest,robot = (m.body(n).id for n in ('vacuum_pen','pen_parking_rest','pelvis'))
        roots = m.body_rootid[m.geom_bodyid]
        self.load = SimpleNamespace(model=m,data=d,device=device,audit=self.mount,audit_stride=400,steps=0,
            va=self.va,qa=self.qa,speed_limits=self.speed,ranges=self.ranges,root_z=float(d.qpos[2]),
            pen=pen,rest=rest,robot=robot,key_geoms=np.isin(m.geom_bodyid,self.key_bodies),
            tip_ids={m.geom('dex3_right_geom_'+str(i)).id for i in (9,13,17)},
            barrel=m.geom('vacuum_pen_barrel').id,cap=m.geom('vacuum_pen_button_cap').id,
            index=m.body('left_hand_index_1_link').id,port_geoms={m.geom(n).id for n in self.mount.geoms},
            pen_start=d.xpos[pen].copy(),rest_start=d.xpos[rest].copy(),sample_start=d.xpos[device.specimen].copy(),
            grip_s=0.,parked_s=0.,press_s=0.,airborne_s=0.,suction_s=0.,pressed=False,qualified_hold=False,
            grasped=False,carried=False,vented=False,roots=roots,floors=self.floors,
            relevant=np.isin(roots,[pen,device.specimen,robot]))
        self.load_peak = {k:0. for k in ('grip_s','press_s','airborne_s','suction_s')}

    def begin_closeout(self):
        from verify_public_stage11_12 import WitnessUnloadAudit
        from screen_passive_tool_parking import CarrierTrayParkingAudit
        from tool_replay_contacts import ToolReplayContacts
        m,g = self.m,self.guard
        prior = np.asarray(self.c['initial_qpos'])
        shifts = []
        for side in 'ab':
            indices = [m.joint(f'{station}_{side}_materials_glass_slide_free').qposadr[0]
                       for station in ('staging','unload')]
            a,b = [prior[i:i+7] for i in indices]
            if abs(abs(a[3:]@b[3:])-1.)>1e-6:
                raise ValueError('Nonparallel unload slides')
            shifts.append(b[:3]-a[:3])
        recipe = self.close['unload_recipe']
        field = 'target_copper_paint_side_face_center_m'
        if (np.linalg.norm(shifts[0]-shifts[1])>1e-6 or np.linalg.norm(shifts[0])<.05
                or not np.array_equal(np.asarray(self.recipe[field])+shifts[0],recipe[field])
                or any(recipe[k]!=self.recipe[k] for k in ('support_normal_work','preplacement_clearance_m'))):
            raise ValueError('Unbound unload bridge')
        u = self.unload = WitnessUnloadAudit(m,recipe,self.mount.geoms)
        self.pen_contacts = self.contact_audit([u.barrel,u.cap],[u.index]+[int(m.geom_bodyid[i]) for i in u.tips])
        self.tray = CarrierTrayParkingAudit(m,self.pc)
        self.tool_contacts = self.contact_audit(self.tray.tool,g.allowed)
        self.restore_reader = ToolReplayContacts(m,g.robot,g.tool,g.allowed,g.tray,g.floor,set(),self.lim,True)
        unload_at = self.starts['11-12','unload']
        phases = {p['name']:p['begin_s'] for p in self.close['unload_phases']}
        events = {e['action']:e['time_s'] for e in self.close['face_up_motions']}
        self.retake = unload_at+round(phases['take_tweezers']/PERIOD)
        self.reopen = unload_at+round((phases['turn_face_up']+events['open_jaws'])/PERIOD)
        self.crouch = [unload_at+round((phases['turn_face_up']+events[key])/PERIOD)
                       for key in ('turn','clear_glass')]
        self.restore_lift = 0.
        self.ankle = np.zeros(m.ngeom,np.uint8)
        for name,bit in [('left',1),('right',2)]:
            for i in range(4):
                self.ankle[m.geom(f'{name}_ankle_roll_link_collision_{i}').id] = bit

    def unload_contacts(self,step):
        from support_placement_audit import SupportPlacementAudit
        d,u = self.d,self.unload
        if step==self.retake:
            first = u.report()
            if not first['specimen_unload_from_port_executed']:
                raise ValueError('No native vent onto glass and pen return before retaking tweezers')
            self.measurements['first_unload'] = first
            after = SupportPlacementAudit(self.m,self.guard.tool,self.close['unload_recipe'],back_down=True)
            after.supports,after.support_names = u.placement.supports,u.placement.support_names
            u.placement = after
            self.restoring = True
        if self.restoring:
            if step==self.reopen:
                u.placement.set_events([dict(kind='oriented_tool_open_requested',time_s=float(d.time-PERIOD))])
            self.tray.update(d)
            row = self.restore_reader.measure(d)
            if (self.tray.failure or row['violations'] or row['unexpected_load']>self.lim['maximum_unintended_hand_tool_load_n']
                    or max(row['forces'].values())>self.lim['maximum_normal_force_n']):
                raise ValueError(f'Invalid final tweezer contact at {step}')
            self.restore_lift = max(self.restore_lift,float(d.xpos[u.placement.coupon,2]-u.placement.center[2]))
        reader = self.tool_contacts if self.restoring else self.pen_contacts
        contacts = reader.observe(d,'open')
        # The unload observer measures individual finger and cap loads.
        contacts['peaks'].pop('cover_force')
        return contacts

    def instrument(self,step,status):
        d,s,ph = self.d,self.segment,self.phase
        local = step-self.begin[s]
        cover = float(d.joint('nicolet_cover_hinge').qpos[0])
        slide = float(d.joint('nicolet_door_slide').qpos[0])
        if s in ('7-8','9a'):
            self.staged.update(d)
        if s in ('10','11-12'):
            if status['invalid_surface'] or (ph!='unload' and (status['button_pressed'] or status['adhesion_active'])):
                raise ValueError('Unexpected device activity')
            g = d.contact.geom
            witness = np.any(self.witness[g],axis=1)
            if (np.any(witness & (d.contact.dist<-.00002)) or
                    np.any(witness & np.any(self.robot[g],axis=1) & (d.contact.dist<=0))):
                raise ValueError('Excessive specimen depth or direct robot contact')
        if ph=='unload':
            contacts = self.unload_contacts(step)
        else:
            mapped = {'reopen':'open','retrieve_reference':'reference','close_final':'close'}.get(ph,ph)
            key = self.active_key if ph=='station_keys' else -1
            if ph=='station_keys' and not self.keys:
                # Recover the touched key. Wrong or missing switch events are
                # checked against the physical instrument sequence below.
                keys = self.m.geom_bodyid[d.contact.geom]
                touched = [i for i,b in enumerate(self.key_bodies)
                           if np.any(np.any(keys==b,axis=1) & np.any(keys==self.contacts.key_finger,axis=1))]
                if len(touched)==1:
                    key = touched[0]
            contacts = self.contacts.observe(d,mapped,key)
        if (contacts['violations'] or contacts['optical_contact'] or contacts['peaks']['finger_force']>4.
                or contacts['peaks'].get('cover_force',0.)>4.):
            raise ValueError(f'Contact boundary at {step}: {contacts}')
        if s=='11-12' and (ph=='unload' or self.unload.last_time is not None):
            self.unload.observe(d,status,self.mount_state)
            if self.unload.failure:
                raise ValueError(self.unload.failure)
        if ph in ('handoff','reference','close_handoff','retrieval_handoff','retrieve_reference','unload') and cover>-.95:
            raise ValueError(f'Cover not held open in {ph}')
        if ph in ('walk_handoff','station_keys','return_walk','exit_handoff','exit_walk') and (abs(cover)>=.01 or abs(slide)>=.001):
            raise ValueError(f'Cover or sliding window open in {ph}')
        if ph in ('reference','retrieve_reference'):
            sched = self.rc['return_schedule']
            closing = self.rc['closing_duration_s']
            t = (step-self.tick)*PERIOD
            if ph=='retrieve_reference':
                t += np.floor((sched['reapproach_s']+closing-2.)*1000.)/1000.
            motion = t if t<=4. else 4.+(t-4.)*2./closing if t<4.+closing else t-(closing-2.)
            lifted = contacts['held'] and not contacts['supported']
            if ph=='reference':
                if 7.<motion<self.rc['settle_begin_s'] and lifted:
                    self.install += 1
            else:
                if sched['return_begin_s']+1.<motion<sched['cup_settle_s'] and lifted:
                    self.return_hold += 1
                if motion>sched['cup_retreat_s']+2.:
                    if not contacts['supported'] or contacts['held']:
                        raise ValueError('Reference not independently supported by cap')
                    self.cup_tail += 1
        offset = self.bg['inherited_command_steps'] if s=='7-8' else 0
        if (local-offset)%400:
            return
        mount = self.mount_state = self.mount.observe(d)
        if s in ('7-8','10'):
            self.console.update(self.adapter.observe(d,setup=self.setup,mount=mount))
        if s=='7-8':
            if ph=='reference' and self.rc['retreat_begin_s']+2.<motion<sched['reapproach_s']:
                self.mounted += 1
                if not mount.valid or mount.object_id!='pike_reference':
                    raise ValueError('Reference lost after installation')
            if ph in ('close_handoff','close','walk_handoff','station_keys'):
                if not mount.valid or mount.object_id!='pike_reference':
                    raise ValueError('Gold mount disturbed')
        if s=='9a' and ph!='retrieve_reference' and (mount.object_id!='pike_reference' or (local*PERIOD>=.3 and not mount.valid)):
            raise ValueError('Reference lost before retrieval')
        if s=='10' or (s=='11-12' and self.unload.last_time is None):
            if not mount.valid or mount.object_id!='optical_witness_white':
                raise ValueError('White witness lost from port')
        if s=='11-12' and self.unload.last_time is not None and ph!='unload' and mount.object_id is not None:
            raise ValueError('Port occupied after unloading')

    def after(self,step,status):
        d,s = self.d,self.segment
        if (np.any(d.warning.number) or np.any(d.qfrc_applied) or np.any(d.xfrc_applied)
                or not np.isfinite(d.qpos).all() or not np.isfinite(d.qvel).all()):
            raise ValueError(f'Numerical or applied-force failure at {step}')
        tool = s in ('1-4','5-6')
        excess = self.lim['maximum_source_joint_limit_excess_rad'] if tool else .01
        q = d.qpos[self.qa]
        if (np.any(q<self.ranges[:,0]-excess) or np.any(q>self.ranges[:,1]+excess)
                or np.any(abs(d.ctrl[self.motors])>self.effort+1e-8)
                or np.any(abs(d.qvel[self.va])>self.speed+.001)):
            raise ValueError(f'Robot joint or motor limit at {step}')
        if tool:
            if (d.qpos[2]<self.lim['minimum_pelvis_height_m']
                    or d.body('pelvis').xmat[8]<self.lim['minimum_upright_cosine']):
                raise ValueError(f'Unstable tool handling at {step}')
            if s=='1-4':
                self.tool(step)
            else:
                self.placement(step)
        elif s=='9b':
            from vacuum_pen_interface import LivePenTransfer
            h = self.load
            if status['invalid_surface'] or (status['adhesion_active'] and not (h.grasped and h.pressed)):
                raise ValueError('Invalid native suction sequence')
            h.steps += 1
            LivePenTransfer._observe(h,status)
            for k in self.load_peak:
                self.load_peak[k] = max(self.load_peak[k],getattr(h,k))
        else:
            if d.body('pelvis').xmat[8]<np.cos(.2):
                raise ValueError(f'Pelvis tilt at {step}')
            tracking = self.start_z-float(d.qpos[2])
            if s=='11-12' and (self.planned>0 if self.plans else self.crouch[0]<=step<self.crouch[1]):
                tracking = abs(tracking-self.planned) if self.plans else 0.
                feet = self.ankle[d.contact.geom]
                ground = self.contacts.floor[d.contact.geom]
                bits = feet[ground[:,::-1] & (d.contact.dist[:,None]<=0.)]
                if np.bitwise_or.reduce(bits,initial=0)!=3 or d.qpos[2]<self.lim['minimum_pelvis_height_m']:
                    raise ValueError('Planned crouch lost double support')
            if tracking>.05:
                raise ValueError(f'Pelvis drop at {step}')
            self.instrument(step,status)

    def finish_segment(self):
        s,d = self.segment,self.d
        checks,metrics = self.checks,self.measurements
        if s is None:
            return
        if s=='1-4':
            c,route,lim = self.c['carry_contract'],self.c['groot_transport_contract'],self.lim
            metrics['waypoints'] = self.waypoints
            checks['02_coarse_waypoints'] = bool(self.waypoints and len(self.waypoints)==len(self.goals)
                and max(e['error_m'] for e in self.waypoints)<=route['coarse_root_goal_tolerance_m']
                and self.waypoints[-1]['heading_rad']<route['maximum_final_heading_error_rad']
                and 0.<(self.waypoints[-1]['step']-self.route)*PERIOD<=route['request']['duration_s']+.002)
            checks['02_settled'] = (np.linalg.norm(d.qvel[:2])<route['final_horizontal_speed_limit_m_s']
                and abs(d.qvel[5])<route['final_yaw_rate_limit_rad_s'])
            checks['01_grasp_and_lift'] = (self.bilateral*PERIOD>=lim['minimum_three_finger_contact_s']
                and self.preload*PERIOD>=c['minimum_native_loaded_before_lift_s']-PERIOD
                and self.held*PERIOD>=lim['minimum_lift_hold_s'])
            held = self.transit/(self.begin['5-6']-self.route)
            checks['02_loaded_route'] = (self.travel>=c['minimum_actual_base_excursion_m']
                and min(self.raised)>=c['minimum_each_sole_lift_m']
                and self.max_lost*PERIOD<=c['maximum_contiguous_lost_load_s']
                and self.drift<=c['maximum_tool_wrist_position_drift_m']
                and self.route_drift<=route['maximum_tool_wrist_position_drift_m']
                and held>=route['minimum_held_fraction'])
            arrival = self.c['carrying_station_arrival_contract']
            target = arrival['request']
            feet = d.site_xpos[self.soles,:2].mean(0)
            R = d.body('pelvis').xmat.reshape(3,3)
            yaw = np.arctan2(R[1,0],R[0,0])-target['heading_rad']
            checks['02_precise_arrival'] = (np.linalg.norm(feet-target['foot_center_xy_m'])<arrival['foot_center_tolerance_m']
                and abs(np.arctan2(np.sin(yaw),np.cos(yaw)))<arrival['heading_tolerance_rad']
                and np.linalg.norm(d.qvel[:6])<arrival['final_base_velocity_norm_limit'])
            f = self.flip
            coupon = self.c['retained_specimen_contract']
            checks['03_sample_lift'] = (f.peak_lift>coupon['minimum_lift_m']
                and f.held_s>=coupon['minimum_unsupported_hold_s'] and not f.paint and not f.foreign)
            checks['04_flip_hover'] = (f.flip_seconds>0 and f.hover_dwell>=.5
                and min(f.bilateral_seconds,f.finger_seconds)>=.9*f.flip_seconds
                and not f.coating_contact and not f.failure)
            metrics['pickup'] = dict(loaded_s=self.bilateral*PERIOD,lift_s=self.held*PERIOD,
                prelift_s=self.preload*PERIOD,peak_n=self.max_load,loaded_travel_m=self.travel,
                max_lost_s=self.max_lost*PERIOD,held_fraction=held,route_drift_m=self.route_drift,
                tool_drift_m=self.drift,sole_lifts_m=self.raised.tolist(),sample_lift_m=f.peak_lift,
                unsupported_s=f.held_s,retained_hover_s=f.hover_dwell,hover_error_m=f.position_error)
        elif s=='5-6':
            report = self.returning.report(d)
            checks['06_return_to_tray'] = all(report['checks'].values())
            metrics['return'] = report
        elif s in ('7-8','10'):
            buttons = [e['label'] for e in self.console.console.events if e['kind']=='physical_button']
            r = self.console.receipts
            metrics[s] = dict(buttons=buttons,receipts=r)
            if s=='7-8':
                checks['07_reference_setup'] = self.mounted>0 and self.install*PERIOD>1.
                checks['08_background'] = (buttons==['BACKGROUND','ENTER'] and len(r)==1
                    and self.console.background is not None and r[0]['object_id']=='pike_reference')
                metrics[s].update(held_s=self.install*PERIOD,staged=self.staged.report())
            else:
                checks['10_sample'] = (buttons==['SAMPLE','ENTER'] and len(r)==2
                    and r[-1]['kind']=='sample' and r[-1]['object_id']=='optical_witness_white'
                    and r[-1]['physical_procedure_valid'] and r[-1].get('qualified_background_sequence')==0
                    and self.console.console.phase=='complete')
        elif s=='9a':
            error = float(np.linalg.norm(d.body('pike_reference').xpos-self.home))
            last = self.mount.observe(d) if self.mount.last_time<d.time else self.mount_state
            checks['09a_return_gold'] = (self.return_hold*PERIOD>1. and self.cup_tail and error<.002
                and last.object_id is None and not last.valid and d.joint('nicolet_cover_hinge').qpos[0]<=-.95)
            metrics[s] = dict(replacement_error_m=error,hold_s=self.return_hold*PERIOD,
                              supported_tail_s=self.cup_tail*PERIOD,staged=self.staged.report())
        elif s=='9b':
            h = self.load
            self.mount_state = h.mount
            checks['09b_transfer'] = (h.grasped and h.carried and h.vented and h.parked_s>=.99
                and h.steps%h.audit_stride==0 and h.mount.valid and h.mount.object_id=='optical_witness_white'
                and not h.device.valve.pressed and not h.device.valve.active)
            metrics[s] = dict(self.load_peak,parked_s=h.parked_s,events=list(h.device.events))
        elif s=='11-12':
            last = self.unload.report()
            tray = self.tray.report()
            checks['11_unload'] = (self.restoring and last['specimen_unload_from_port_executed']
                and last['support']['passed'] and tray['passed_parking_contacts']
                and self.restore_lift>self.c['retained_specimen_contract']['minimum_lift_m'])
            retreat = self.exit_x-float(d.qpos[0])
            goal = self.close['exit_route'][-1]['goal_xy_m']
            error = float(np.linalg.norm(d.site_xpos[self.soles,:2].mean(0)-goal))
            checks['12_close_exit'] = (abs(d.joint('nicolet_cover_hinge').qpos[0])<.01
                and abs(d.joint('nicolet_door_slide').qpos[0])<.001 and retreat>=.20 and error<.02)
            metrics[s] = dict(final_unload=last,tray=tray,restoration_lift_m=self.restore_lift,
                              retreat_m=retreat,exit_goal_error_m=error)

    def report(self):
        self.finish_segment()
        passed = all(self.checks.values())
        return dict(checks={k:bool(v) for k,v in self.checks.items()},metrics=self.measurements,
                    reference_demo=dict(passed=passed and not self.missing,
                                        failed_checks=[k for k,v in self.checks.items() if not v]),
                    input_sha256=self.hashes,measured_actions_passed=passed,
                    complete_demo_qualified=passed and not self.missing,
                    scope='One continuous execution with independent native replay',
                    independent_executions_required=2,missing_physical_inputs=self.missing,
                    policy_causality=dict(replayed=False,indexed_captures=self.captures))


def replay(path, output, *, evidence=None, reference=None, instrument_contract=None, setup=None, budget_s=None,
           model_cache=None, video_dir=None):
    from vacuum_pen_interface import NativeVacuumPen
    with zipfile.ZipFile(path) as archive, ExitStack() as rendering:
        meta = json.loads(archive.read('metadata.json'))
        if meta['mujoco'] != mujoco.__version__ or meta['dt'] != PERIOD:
            raise ValueError('Replay requires matching MuJoCo version and timestep')
        digest = meta['mjb_sha256']
        if not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError('Invalid compiled model digest')
        def load_model(mjb):
            if sha(mjb) != digest:
                raise ValueError('Compiled model mismatch')
            return mujoco.MjModel.from_binary_path(str(mjb))
        if meta.get('model_storage') == 'cache':
            directory = Path(model_cache) if model_cache is not None else Path(path).parent.parent/'native_models'
            m = load_model(directory / (digest + '.mjb'))
        else:
            with TemporaryDirectory(dir=output.parent) as tmp:
                m = load_model(Path(archive.extract('plant.mjb', tmp)))
        if m.nu != 44 or m.opt.timestep != PERIOD:
            raise ValueError('Invalid native plant')
        valve = m.actuator('vacuum_pen_suction').id
        motors = np.flatnonzero(np.arange(m.nu) != valve)
        d = mujoco.MjData(m)
        if meta['workers']:
            mujoco.mju_threadpool(d, meta['workers'])

        def array(name):
            with archive.open(name+'.npy') as f:
                return np.load(f, allow_pickle=False)

        # Exactly the producer's single initialization. Recompute all derived
        # fields instead of recreating a mid-run plant at each handoff.
        mujoco.mj_setState(m, d, array('before_forward'), SPEC)
        mujoco.mj_forward(m, d)
        if (integration_digest(m, d) != meta['initial']
                or not np.array_equal(state(m, d), array('initial_integration'))):
            raise ValueError('Initial integration state or sensor history differs')
        # --evidence alone judges the task, without reading controller labels.
        independent = 'episode_budget_steps' in meta
        if independent or budget_s is not None:
            from laboratory_actuation import ftir_motor_ids
            motors = ftir_motor_ids(m)
            if evidence:
                c = json.loads((evidence/'contract.json').read_bytes())
                if sha(evidence/'contract.json')!=meta['contract_sha256']:
                    raise ValueError('Episode contract mismatch')
                limit = episode_budget_steps(c,budget_s)
                if meta['steps']>limit or (independent and limit!=meta['episode_budget_steps']):
                    raise ValueError('Recorded episode exceeds or changes the common budget')
        if independent and (not meta['steps'] or meta['steps']%80):
            raise ValueError('Incomplete policy control period')
        task = None
        missing = 'missing_task_evidence'
        if evidence:
            try:
                task = TaskOutcome.from_evidence(evidence,meta,m,d,instrument_contract=instrument_contract,
                                                 setup=setup)
            except FileNotFoundError as exc:
                missing = 'missing_task_evidence: '+Path(exc.filename).name
        use_labels = reference is not None or (task is None and not independent)
        phases = {e['step']:e for e in meta['phases']} if use_labels else {}
        audit = None
        demo_error = None
        if reference is not None and task is not None:
            try:
                audit = PhysicalChain(evidence,reference,meta,m,d,motors)
            except (KeyError,ValueError,FileNotFoundError) as exc:
                demo_error = str(exc)
        segments = []
        device = NativeVacuumPen(m,contact_interface=True) if task or independent else None
        video = None
        if video_dir is not None:
            from render_reviewed_sample_cycle import native_video
            video, receipt = rendering.enter_context(native_video(video_dir,m,meta,path))
        rows = updates = step = 0
        for block in range(meta['blocks']):
            records = array(f'controls_{block}')
            if records.dtype != ROW or not np.isfinite(records['ctrl']).all():
                raise ValueError('Invalid native commands')
            end = int(array(f'controls_{block+1}')['step'][0]) if block+1 < meta['blocks'] else meta['steps']
            for i, row in enumerate(records):
                until = int(records['step'][i+1]) if i+1 < len(records) else end
                if int(row['step']) != step or not step < until <= meta['steps']:
                    raise ValueError(f'Invalid native step span at {step}')
                ctrl = row['ctrl']
                if independent and step%80 and not np.array_equal(d.ctrl[motors],ctrl[motors]):
                    raise ValueError('Motor command changed within a control period')
                entry = phases.get(step)
                if entry and (not segments or entry['segment'] != segments[-1]):
                    segments.append(entry['segment'])
                    if segments[-1] == '9b' and device is None:
                        device = NativeVacuumPen(m, contact_interface=True)
                if audit:
                    try:
                        if entry:
                            audit.before(entry['segment'],entry['phase'],step,device)
                        audit.command(step)
                    except (KeyError,ValueError) as exc:
                        demo_error, audit = str(exc), None
                d.ctrl[motors] = ctrl[motors]
                if device is None and ctrl[valve] != 0:
                    raise ValueError('Device activated before loading')
                while step < until:
                    if video is not None and step == video.next_step:
                        video.capture(step,state(m,d),SPEC)
                    status = None
                    if device is not None:
                        status = device.update(d)
                        updates += 1
                        if d.ctrl[valve] != ctrl[valve]:
                            raise ValueError(f'Native contact valve disagreement at {step}')
                    if entry:
                        if integration_digest(m, d) != entry['digest']:
                            raise ValueError(f'Phase disagreement at {step}: {entry["phase"]}')
                        entry = None
                    count = 1 if device is not None or audit else until-step
                    if video is not None and count > 1:
                        count = min(count,video.next_step-step)
                    mujoco.mj_step(m, d, nstep=count)
                    if task:
                        task.observe_native(d,status)
                    if audit:
                        try:
                            audit.after(step,status)
                        except (KeyError,ValueError) as exc:
                            demo_error, audit = str(exc), None
                    step += count
                rows += 1
        terminal = integration_digest(m, d)
        if ((not independent and task is None and tuple(segments) != SEGMENTS) or step != meta['steps'] or terminal != meta['terminal']
                or np.any(d.warning.number)):
            raise ValueError('Incomplete chain or terminal integration mismatch')
        result = dict(native_replay_exact=True, steps=step, control_rows=rows, device_updates=updates,
                      seconds=float(d.time), terminal=terminal, segments=segments, source_sha256=sha(path),
                      world_sha256=meta['world_sha256'], contract_sha256=meta['contract_sha256'])
        if task:
            physical = result['physical'] = dict(
                reference_demo=dict(evaluated=False,passed=False),complete_demo_qualified=False)
            if audit and tuple(segments)==SEGMENTS:
                try:
                    physical.update(audit.report())
                    physical['reference_demo']['evaluated'] = True
                except (KeyError,ValueError) as exc:
                    demo_error = str(exc)
            if reference is not None and not physical['reference_demo']['evaluated']:
                physical['reference_demo']['failure'] = demo_error or 'missing_reference_segments'
            physical['task_outcome'] = task.report(meta['steps'])
            physical['measurement_component'] = task.measurement.report()
        else:
            result['physical'] = dict(task_outcome=dict(passed=False,incomplete=True,
                failure=missing),reference_demo=dict(evaluated=False,passed=False))
        output.write_text(json.dumps(result, indent=2, default=lambda x:x.item())+'\n')
        if video is not None:
            receipt.update(source_sha256=result['source_sha256'], terminal=terminal)
            rendering.close()
        print(json.dumps(dict(native_replay_exact=True,steps=step,
                              checks=result.get('physical',{}).get('checks'))),flush=True)
        if evidence and task is None:
            raise SystemExit(1)
        if task and (not physical['task_outcome']['passed'] or
                     (reference is not None and not physical['complete_demo_qualified'])):
            raise SystemExit(1)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--model-cache',type=Path,help='Shared MJB directory (default: native_models beside episode directories)')
    parser.add_argument('--video-dir',type=Path,
                        help='New external directory for synchronized 24 fps replay and native-step mapping. '
                             'Requires Pillow and ffmpeg. Video labels are descriptive only.')
    parser.add_argument('--evidence',type=Path,help='Task outcome from the initial plant contract and instrument setup')
    parser.add_argument('--reference-dir',type=Path,help='Additionally score the reference demonstration using its gold-reference contracts')
    parser.add_argument('--instrument-contract',type=Path,help='Existing FTIR contact and configuration contract')
    parser.add_argument('--setup',type=Path,help='Prepared setup review bound to the instrument contract')
    parser.add_argument('--budget-s',type=float,help='Common episode limit if not supplied by the task contract')
    args = parser.parse_args()
    if (args.reference_dir or args.instrument_contract or args.setup or args.budget_s is not None) and not args.evidence:
        parser.error('Physical inputs require --evidence')
    replay(args.archive, args.output,evidence=args.evidence,reference=args.reference_dir,
           instrument_contract=args.instrument_contract,setup=args.setup,budget_s=args.budget_s,
           model_cache=args.model_cache,video_dir=args.video_dir)
