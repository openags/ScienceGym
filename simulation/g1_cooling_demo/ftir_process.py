"""Plant-side FTIR operation service; no optics, spectra or hidden robot actions.

The console receives only power, software, configuration and switch observations.
FTIRProcedureAudit separately checks private mounting and laboratory conditions.
The console cannot identify materials or report a correct physical installation.
Process completion grants no manipulation credit.
"""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class InstrumentObservation:
    time_s: float
    powered: bool
    software_ready: bool
    accessory_connected: bool
    selector: str
    configuration_id: str
    cover_closed: bool
    mounted_id: str | None
    mounted_kind: str | None
    mount_valid: bool
    key_travel_m: tuple[float, float, float, float]
    key_contact: tuple[bool, bool, bool, bool]


@dataclass(frozen=True)
class OperatorObservation:
    time_s: float
    powered: bool
    software_ready: bool
    configuration_id: str
    key_travel_m: tuple[float, float, float, float]
    key_contact: tuple[bool, bool, bool, bool]


def operator_observation(o):
    """Explicit allowlist; no mount identity, validity, pose or cover oracle."""
    if not isinstance(o, InstrumentObservation):raise TypeError('Expected private plant observation')
    return OperatorObservation(o.time_s,o.powered,o.software_ready,o.configuration_id,
                               o.key_travel_m,o.key_contact)


class FTIRProcess:
    """Button-driven substitution workflow with explicit process assumptions."""
    labels = ('SAMPLE', 'BACKGROUND', 'ENTER', 'STOP')

    def __init__(self, acquisition_seconds=12., press_m=.00024,
                 release_m=.00005, dwell_s=.05, maximum_observation_gap_s=.01):
        values = (acquisition_seconds, press_m, release_m, dwell_s, maximum_observation_gap_s)
        if not all(math.isfinite(x) and x > 0 for x in values) or release_m >= press_m:
            raise ValueError('Invalid device timing or switch thresholds')
        self.duration, self.press, self.release, self.dwell, self.max_gap = values
        self.phase = 'idle'
        self.background = None
        self.completed = []
        self.events = []
        self._last_time = None
        self._configuration = None
        self._key_since = [None]*4
        self._latched = [False]*4
        self._armed = None
        self._active = None

    def _event(self, o, kind, **fields):
        self.events.append(dict(time_s=o.time_s, kind=kind, **fields))

    def _ready(self, o):
        return o.powered and o.software_ready and bool(o.configuration_id)

    @staticmethod
    def _signature(o):
        return o.configuration_id

    def _fault(self, o, reason):
        self._event(o, 'fault', reason=reason)
        self.phase = 'fault'
        self._active = self._armed = None
        self.background = None

    def update(self, o):
        if not isinstance(o, OperatorObservation):
            raise TypeError('Expected allowlisted OperatorObservation, never private plant state')
        if not math.isfinite(o.time_s) or o.time_s < 0 or (self._last_time is not None and o.time_s <= self._last_time):
            raise ValueError('Instrument time must increase monotonically')
        if len(o.key_travel_m) != 4 or len(o.key_contact) != 4 or not all(math.isfinite(v) for v in o.key_travel_m):
            raise ValueError('Four finite switch readings are required')
        gap = self._last_time is not None and o.time_s-self._last_time > self.max_gap+1e-12
        self._last_time = o.time_s
        if gap:
            self._key_since = [None]*4
            if self._active is not None:
                self._fault(o, 'instrument_observation_gap')
            elif self.phase != 'fault':
                self._armed = None
                self.background = None
                self.phase = 'idle'
                self._event(o, 'request_cancelled', reason='instrument_observation_gap')
        configuration = (o.configuration_id, o.powered, o.software_ready)
        if self._configuration is not None and configuration != self._configuration:
            self.background = None
            if self._active is not None:
                self._fault(o, 'configuration_changed_during_acquisition')
            elif self.phase != 'fault':
                self._armed = None
                self.phase = 'idle'
                self._event(o, 'background_invalidated', reason='configuration_changed')
        self._configuration = configuration
        if self._active and (not self._ready(o) or self._signature(o) != self._active['signature']):
            self._fault(o, 'console_readiness_changed_during_acquisition')
        if self._armed and (not self._ready(o) or self._signature(o) != self._armed['signature']):
            self._armed = None
            self.phase = 'background_ready' if self.background else 'idle'
            self._event(o, 'request_cancelled', reason='conditions_changed_before_enter')

        pressed = []
        for key, (travel, contact) in enumerate(zip(o.key_travel_m, o.key_contact)):
            if travel <= self.release:
                self._latched[key] = False
            if contact and travel >= self.press:
                if self._key_since[key] is None:
                    self._key_since[key] = o.time_s
                if not self._latched[key] and o.time_s-self._key_since[key]+1e-12 >= self.dwell:
                    self._latched[key] = True
                    pressed.append(key)
            else:
                self._key_since[key] = None
        if 3 in pressed:
            self._fault(o, 'operator_stop')
        elif len(pressed) > 1:
            self._event(o, 'rejected', reason='simultaneous_buttons')
        elif pressed:
            self._button(o, pressed[0])

        if self._active and o.time_s+1e-12 >= self._active['deadline']:
            active = self._active
            receipt = dict(kind=active['kind'], sequence=len(self.completed),
                configuration_id=o.configuration_id, started_s=active['started'], finished_s=o.time_s,
                process_model='declared_wait_only', scientific_spectrum_generated=False)
            if active['kind'] == 'sample':
                receipt['background_receipt'] = self.background.copy()
                self.phase = 'complete'
            else:
                self.background = receipt.copy()
                self.phase = 'background_ready'
            self.completed.append(receipt)
            self._event(o, 'process_finished', receipt=receipt)
            self._active = None
        return self.operator_status()

    def _button(self, o, key):
        self._event(o, 'physical_button', label=self.labels[key])
        if self.phase == 'fault' or self._active:
            self._event(o, 'rejected', reason='fault_or_busy', label=self.labels[key])
            return
        if not self._ready(o):
            self._event(o, 'rejected', reason='instrument_not_ready', label=self.labels[key])
            return
        if key == 2:
            if self._armed is None:
                self._event(o, 'rejected', reason='enter_without_request')
                return
            self._active = dict(**self._armed, started=o.time_s, deadline=o.time_s+self.duration)
            self.phase = 'acquiring_'+self._armed['kind']
            self._armed = None
            self._event(o, 'process_started', process=self._active['kind'])
            return
        kind = 'background' if key == 1 else 'sample'
        if kind == 'sample' and not self.background:
            self._event(o, 'rejected', reason='missing_background', label=self.labels[key])
            return
        if kind == 'background':
            self.background = None
        self._armed = dict(kind=kind, signature=self._signature(o))
        self.phase = 'armed_'+kind
        self._event(o, 'request_armed', process=kind)

    def operator_status(self):
        """Display-level feedback only; no object poses or evaluator predicates."""
        return dict(phase=self.phase, busy=self._active is not None,
                    background_available=self.background is not None,
                    sample_completed=self.phase == 'complete', fault=self.phase == 'fault')


class FTIRProcedureAudit:
    """Evaluator-only physical procedure checks; never alter console feedback.

    Accessory selection, cover closure and material identity are task conditions,
    not claimed Nicolet sensors. An acknowledged acquisition can fail this audit.
    The caller must keep `receipts` out of the actor observation stream.
    """
    def __init__(self, **console_options):
        self.console=FTIRProcess(**console_options)
        self.receipts=[]
        self.background=None
        self._armed=None
        self._active=None

    @staticmethod
    def _signature(o):return o.configuration_id,o.mounted_id,o.mounted_kind

    @staticmethod
    def _errors(o, kind):
        reasons=[]
        if not o.accessory_connected:reasons.append('accessory_not_connected')
        if o.selector!='SAMPLE':reasons.append('wrong_accessory_selector')
        if not o.cover_closed:reasons.append('cover_open')
        if not o.mount_valid or not o.mounted_id:reasons.append('mount_not_established')
        if o.mounted_kind!=('gold_reference' if kind=='background' else 'white_witness'):
            reasons.append('wrong_material')
        return reasons

    def update(self, o):
        public=operator_observation(o)
        if self._active:
            self._active['errors'].update(self._errors(o,self._active['kind']))
            if self._signature(o)!=self._active['signature']:
                self._active['errors'].add('mount_changed_during_acquisition')
        start=len(self.console.events)
        status=self.console.update(public)
        for e in self.console.events[start:]:
            kind=e['kind']
            if kind=='request_armed':
                self._armed=dict(signature=self._signature(o),errors=set(self._errors(o,e['process'])))
                if e['process']=='background':self.background=None
            elif kind=='process_started':
                errors=set(self._errors(o,e['process']))
                if self._armed:
                    errors.update(self._armed['errors'])
                    if self._armed['signature']!=self._signature(o):errors.add('mount_changed_before_enter')
                else:errors.add('missing_audited_request')
                self._active=dict(kind=e['process'],signature=self._signature(o),object_id=o.mounted_id,errors=errors)
                self._armed=None
            elif kind=='process_finished':
                receipt=dict(e['receipt'],object_id=self._active['object_id'])
                errors=self._active['errors']
                if receipt['kind']=='sample':
                    source=receipt['background_receipt']
                    if self.background is None or self.background['sequence']!=source['sequence']:
                        errors.add('background_not_physically_qualified')
                    else:receipt['qualified_background_sequence']=self.background['sequence']
                receipt.update(physical_procedure_valid=not errors,audit_failures=sorted(errors))
                self.receipts.append(receipt)
                if receipt['kind']=='background':self.background=receipt if not errors else None
                self._active=None
            elif kind in {'fault','background_invalidated','request_cancelled'}:
                self._armed=None
                if kind=='fault':self._active=None
                if kind!='request_cancelled' or e.get('reason')=='instrument_observation_gap':self.background=None
        return status
