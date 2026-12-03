"""Software interlock tests; synthetic observations grant no robot credit."""
from dataclasses import replace
import unittest

from ftir_process import FTIRProcedureAudit, InstrumentObservation, operator_observation


class ProcessTest(unittest.TestCase):
    def setUp(self):
        self.audit = FTIRProcedureAudit(acquisition_seconds=.1)
        self.device = self.audit.console
        self.o = InstrumentObservation(0., True, True, True, 'SAMPLE', 'configuration-1',
            True, 'gold_reference_01', 'gold_reference', True, (0.,)*4, (False,)*4)
        self.audit.update(self.o)

    def tick(self, **changes):
        self.o = replace(self.o, time_s=round(self.o.time_s+.005, 8), **changes)
        return self.audit.update(self.o)

    def press(self, key, frames=12, contact=True):
        q = [0.]*4; q[key] = .00028
        c = [False]*4; c[key] = contact
        for _ in range(frames):
            self.tick(key_travel_m=tuple(q), key_contact=tuple(c))
        self.tick(key_travel_m=(0.,)*4, key_contact=(False,)*4)

    def background(self):
        self.press(1); self.press(2)
        for _ in range(25):self.tick()
        self.assertEqual(self.device.phase, 'background_ready')

    def test_full_substitution_and_no_fake_spectrum(self):
        self.background()
        self.tick(cover_closed=False, mounted_id=None, mounted_kind=None, mount_valid=False)
        self.tick(mounted_id='optical_witness_white', mounted_kind='white_witness', mount_valid=True)
        self.tick(cover_closed=True)
        self.press(0); self.press(2)
        for _ in range(25):self.tick()
        self.assertEqual(self.device.phase, 'complete')
        self.assertEqual([r['kind'] for r in self.device.completed], ['background', 'sample'])
        self.assertEqual(self.audit.receipts[0]['object_id'], 'gold_reference_01')
        self.assertTrue(all(r['physical_procedure_valid'] for r in self.audit.receipts))
        self.assertEqual(self.audit.receipts[-1]['qualified_background_sequence'],0)
        self.assertTrue(all(not r['scientific_spectrum_generated'] for r in self.device.completed))

    def test_missing_background_rejected(self):
        self.tick(mounted_id='optical_witness_white', mounted_kind='white_witness')
        self.press(0);self.press(2)
        self.assertEqual(self.device.phase, 'idle')
        self.assertFalse(self.device.completed)

    def test_missing_setup_rejected(self):
        for field, value in [('powered',False),('software_ready',False),('configuration_id','')]:
            with self.subTest(field=field):
                self.setUp();self.tick(**{field:value});self.press(1);self.press(2)
                self.assertEqual(self.device.phase, 'idle')

    def test_physical_setup_errors_are_audit_failures_not_console_sensors(self):
        for field,value in [('accessory_connected',False),('cover_closed',False),
                            ('mount_valid',False),('selector','REFERENCE')]:
            with self.subTest(field=field):
                self.setUp();self.tick(**{field:value});self.background()
                self.assertFalse(self.audit.receipts[-1]['physical_procedure_valid'])

    def test_short_or_noncontact_press_rejected(self):
        self.press(1, frames=5)
        self.press(1, contact=False)
        self.assertEqual(self.device.phase, 'idle')

    def test_held_key_is_single_event(self):
        self.press(1, frames=100)
        self.assertEqual(sum(e['kind']=='physical_button' for e in self.device.events), 1)

    def test_enter_required(self):
        self.press(1)
        for _ in range(50):self.tick()
        self.assertEqual(self.device.phase, 'armed_background')
        self.assertFalse(self.device.completed)

    def test_mount_change_invalidates_audit_without_fake_material_sensor(self):
        self.press(1);self.tick(mounted_id='another_reference')
        self.press(2)
        for _ in range(25):self.tick()
        self.assertEqual(self.device.phase, 'background_ready')
        self.assertIn('mount_changed_before_enter',self.audit.receipts[-1]['audit_failures'])

    def test_opening_or_mount_change_invalidates_audit(self):
        for change in [dict(cover_closed=False),dict(mounted_id='replacement'),dict(mount_valid=False)]:
            self.setUp();self.press(1);self.press(2);self.tick(**change)
            for _ in range(25):self.tick()
            self.assertEqual(self.device.phase, 'background_ready')
            self.assertFalse(self.audit.receipts[-1]['physical_procedure_valid'])

    def test_configuration_invalidates_background(self):
        self.background();self.tick(configuration_id='configuration-2')
        self.assertIsNone(self.device.background)
        self.assertEqual(self.device.phase, 'idle')

    def test_stop_aborts_and_stays_faulted(self):
        self.press(1);self.press(2);self.press(3)
        self.assertEqual(self.device.phase, 'fault')
        self.press(1);self.press(2)
        self.assertFalse(self.device.completed)

    def test_nonmonotonic_time_rejected(self):
        with self.assertRaises(ValueError):self.audit.update(self.o)

    def test_observation_gap_cannot_complete_process(self):
        self.press(1);self.press(2)
        self.audit.update(replace(self.o,time_s=self.o.time_s+1))
        self.assertEqual(self.device.phase, 'fault')
        self.assertFalse(self.device.completed)

    def test_no_private_state_in_operator_feedback(self):
        self.assertEqual(set(self.device.operator_status()),
                         {'phase','busy','background_available','sample_completed','fault'})

    def test_observation_gap_cancels_armed_request(self):
        self.press(1)
        self.o=replace(self.o,time_s=self.o.time_s+1)
        self.audit.update(self.o)
        self.press(2)
        self.assertEqual(self.device.phase,'idle')
        self.assertFalse(self.device.completed)

    def test_private_observation_rejected_at_console_boundary(self):
        with self.assertRaises(TypeError):self.device.update(self.o)
        self.assertFalse(hasattr(operator_observation(self.o),'mounted_id'))

    def test_invalid_background_cannot_qualify_sample(self):
        self.tick(mounted_kind='white_witness');self.background()
        self.tick(mounted_id='sample_1');self.press(0);self.press(2)
        for _ in range(25):self.tick()
        self.assertEqual(self.device.phase,'complete')
        self.assertIn('background_not_physically_qualified',self.audit.receipts[-1]['audit_failures'])

    def test_operator_feedback_independent_of_hidden_mount(self):
        good=FTIRProcedureAudit(acquisition_seconds=.1)
        bad=FTIRProcedureAudit(acquisition_seconds=.1)
        source=self.o
        for i in range(120):
            key=1 if 2<=i<14 else 2 if 20<=i<32 else None
            travel=tuple(.00028 if k==key else 0. for k in range(4))
            packet=replace(source,time_s=i*.005,key_travel_m=travel,key_contact=tuple(k==key for k in range(4)))
            self.assertEqual(good.update(packet),bad.update(replace(packet,mount_valid=False,mounted_id=None,mounted_kind=None,cover_closed=False)))
        self.assertEqual(good.console.completed,bad.console.completed)
        self.assertTrue(good.receipts[-1]['physical_procedure_valid'])
        self.assertFalse(bad.receipts[-1]['physical_procedure_valid'])


if __name__ == '__main__':unittest.main()
