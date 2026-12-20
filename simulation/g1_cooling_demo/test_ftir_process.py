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

    def measurement(self, *, repeat=False, reference='pike_reference', witness='optical_witness_white',
                    configuration='configuration-1', contact=True, invalid_background=False,
                    truncate=False):
        from native_chain_replay import MeasurementComponent
        component=MeasurementComponent('configuration-1')
        self.audit=component.procedure
        self.device=self.audit.console
        self.o=replace(self.o,mounted_id=reference,configuration_id=configuration)
        self.audit.update(self.o)
        for n in range(1+int(repeat)):
            self.press(1); self.press(2)
            for i in range(2400):
                self.tick(mount_valid=not (invalid_background and n==int(repeat) and i==1200))
        self.tick(cover_closed=False,mounted_id=None,mounted_kind=None,mount_valid=False)
        self.tick(cover_closed=True,mounted_id=witness,mounted_kind='white_witness',mount_valid=True)
        if repeat:
            self.press(0)  # Safe re-arm before ENTER.
        self.press(0,contact=contact); self.press(2)
        for _ in range(1200 if truncate else 2400):
            self.tick()
        return component.report()

    def test_measurement_accepts_repeated_reference_and_rearmed_request(self):
        for repeat in (False,True):
            with self.subTest(repeat=repeat):
                self.setUp()
                result=self.measurement(repeat=repeat)
                self.assertTrue(result['passed'])
                self.assertEqual(result['sample']['qualified_background_sequence'],int(repeat))
                self.assertFalse(result['includes_cleanup'] or result['scientific_spectrum_generated'])

    def test_measurement_rejects_wrong_or_missing_evidence(self):
        for changes in (dict(witness='another_white'),dict(reference='another_gold'),
                        dict(configuration='wrong_setup'),dict(repeat=True,invalid_background=True),
                        dict(contact=False),dict(truncate=True)):
            with self.subTest(changes=changes):
                self.setUp()
                self.assertFalse(self.measurement(**changes)['passed'])


    def outcome(self, measurement, *, delay=0, defect=None, early_exit=False, gold_at=None):
        """Synthetic contact history at the console clock. No robot credit."""
        from native_chain_replay import OutcomeHistory
        h=OutcomeHistory(0.,.005)
        end=measurement['sample']['finished_s']
        tail=329 if gold_at is not None else 240
        total=round(end/.005)+delay+tail
        for i in range(1,total+1):
            if defect=='gap' and i==42:
                continue
            t=.005*i
            n=i-(total-tail)
            unloaded=n>=10 and defect!='still_mounted'
            held=dict.fromkeys(h.tail,False)
            supported=dict.fromkeys(h.tail,True)
            settled=dict.fromkeys(h.tail,True)
            if gold_at is not None:
                held['gold']=n<gold_at or defect=='gold_held'
                settled['gold']=n>=gold_at and not (defect=='gold_disturbed' and n==240)
            settled['face_up']=unloaded and n>=21 and defect!='paint_down'
            if 10<=n<21:
                held['face_up']=True
                supported['face_up']=False
            if defect=='holding' and n>50:
                held['tweezers']=True
            if defect=='drop' and 11<=n<17:
                held['pen']=n<16
                supported['pen']=False
            distance=.15+.25*min(1,max(0,n-(25 if early_exit else 120))/75)
            if defect=='no_exit' or (defect=='returned' and n>220):
                distance=.15
            reopened=defect=='reopened' and n>220
            h.observe(t,sample=end if t>=end else None,held=held,supported=supported,settled=settled,
                cover=-1. if 0<n<110 or defect=='open' or reopened else 0.,slide=0.,
                distance=distance,clear=not any(held.values()) and not (defect=='touch' and n>220),
                empty=unloaded,
                failure=defect if i==60 and defect in ('coating_contact','penetration') else None)
        return h.report(measurement,total)

    def test_task_outcome_accepts_variable_timing_and_retry(self):
        for repeat,delay in ((False,0),(True,650)):
            self.setUp()
            result=self.outcome(self.measurement(repeat=repeat),delay=delay)
            self.assertTrue(result['passed'],result)

    def test_withdrawal_uses_terminal_clearance_independent_of_closure_time(self):
        receipt=self.measurement()
        for early in (False,True):
            result=self.outcome(receipt,early_exit=early)
            self.assertTrue(result['passed'],result)
            self.assertEqual(result['required_bench_clearance_m'],.35)
            self.assertAlmostEqual(result['bench_clearance_m'],.40)
        for defect in ('returned','touch','reopened'):
            with self.subTest(defect=defect):
                result=self.outcome(receipt,early_exit=True,defect=defect)
                self.assertFalse(result['passed'])
                self.assertFalse(result['checks']['reopened_and_closed' if defect=='reopened' else 'withdrawn'])

    def test_task_outcome_requires_identity_and_independent_release(self):
        self.assertFalse(self.outcome(self.measurement(witness='other'))['passed'])
        self.setUp()
        receipt=self.measurement()
        for defect in ('still_mounted','paint_down','holding','drop','open','no_exit',
                       'gap','coating_contact','penetration'):
            with self.subTest(defect=defect):
                result=self.outcome(receipt,defect=defect)
                self.assertFalse(result['passed'],result)
                self.assertEqual(result['incomplete'],defect=='gap')

    def test_reference_return_can_precede_or_follow_closure(self):
        receipt=self.measurement()
        # Closure is at tick 110. Returning at 130 yields exactly 200 stable ticks.
        for tick in (30,130):
            result=self.outcome(receipt,gold_at=tick)
            self.assertTrue(result['passed'],result)
            self.assertGreaterEqual(result['stable_support_s']['gold'],1.)
        for tick,defect in ((131,None),(329,None),(30,'gold_held'),(30,'gold_disturbed')):
            with self.subTest(tick=tick,defect=defect):
                result=self.outcome(receipt,gold_at=tick,defect=defect)
                self.assertFalse(result['passed'] or result['checks']['reference_in_cap'])


class ContactRoleTest(unittest.TestCase):
    def _unload_fixture(self):
        import mujoco as mj
        import numpy as np
        from native_chain_replay import TaskOutcome
        from support_placement_audit import SupportPlacementAudit

        vertices=' '.join(str(x) for a in np.arange(64)*np.pi/32 for z in (-.0005,.0005)
                          for x in (.0125*np.cos(a),.0125*np.sin(a),z))
        slides=''.join(f'<body name="{s}" pos="0 {y} .0005"><freejoint/>'
                      f'<geom type="box" name="unload_{s}" size=".0375 .0125 .0005" mass=".005"/></body>'
                      for s,y in zip('ab',(-.02425,.02425)))
        m=mj.MjModel.from_xml_string(f'''<mujoco>
            <option timestep=".0002"><flag sleep="enable"/></option>
            <default><geom solref=".002 1" solimp=".99 .99 .0001"/></default>
            <asset><mesh name="coupon" vertex="{vertices}"/></asset>
            <worldbody>
                <geom name="table" type="box" pos="0 0 -.01" size=".1 .1 .01"/>
                <geom name="hand" type="box" pos=".3 0 -.01" size=".1 .1 .01"/>
                {slides}
                <geom name="staging_a_materials_glass_slide_contact" size=".01" pos="0 1 0"/>
                <geom name="staging_b_materials_glass_slide_contact" size=".01" pos="0 2 0"/>
                <body name="optical_witness_white" pos="-.025 0 .0015" quat="0 1 0 0">
                    <freejoint name="optical_witness_white_free"/>
                    <geom name="optical_copper_witness" type="mesh" mesh="coupon" mass=".004"/>
                </body>
            </worldbody></mujoco>''')
        d=mj.MjData(m)
        obs=TaskOutcome.__new__(TaskOutcome)
        obs.m,obs.white,obs.copper=m,m.body('optical_witness_white').id,m.geom('optical_copper_witness').id
        obs.bench=('table',)
        obs.cap_bench=m.geom('table').id
        obs.alignment_cos=np.cos(.03)
        obs.force=np.zeros(6)
        audit=obs.support=SupportPlacementAudit(m,(),dict(support_normal_work=[0,0,1],
            target_copper_paint_side_face_center_m=[-.025,0,.001],preplacement_clearance_m=0.),back_down=True)
        audit.supports={m.geom(f'unload_{s}').id for s in 'ab'}
        audit.support_names={g:m.geom(g).name for g in audit.supports}
        obs._bind_unload_bridge()
        return m,d,obs,audit

    def test_sleeping_unload_reuses_the_actual_support_probe(self):
        import mujoco as mj
        import numpy as np
        m,d,obs,audit=self._unload_fixture()
        d.qpos[14]=0.
        mj.mj_step(m,d,nstep=2000)
        self.assertGreaterEqual(d.tree_asleep[m.body_treeid[obs.white]],0)
        self.assertEqual(d.ncon,0)
        asleep=d.tree_asleep.copy()
        state=d.qpos.copy()
        audit.update(d,d.time)
        self.assertEqual(audit.sleep_recomputations,1)
        self.assertTrue(obs._unloaded(d),audit.latest)
        np.testing.assert_array_equal(asleep,d.tree_asleep)
        np.testing.assert_array_equal(state,d.qpos)

    def test_unloaded_uses_both_actual_glass_faces_not_a_target_point(self):
        import mujoco as mj
        m,d,obs,audit=self._unload_fixture()
        for i,case in enumerate(('edge','middle','one','overhang','off_gap','hand','floating','moving')):
            with self.subTest(case=case):
                mj.mj_resetData(m,d)
                d.qpos[[2,9]]-=2e-7
                d.qpos[16]-=4e-7
                d.qpos[14]=dict(edge=-.025,overhang=.026).get(case,0.)
                if case=='one':d.qpos[15]=.0009
                if case=='off_gap':d.qpos[1],d.qpos[8]=-.012,.013
                if case=='hand':d.qpos[[0,7,14]]+=.3
                if case=='floating':d.qpos[16]+=.002
                if case=='moving':d.qvel[12]=.006
                mj.mj_forward(m,d)
                audit.update(d,i*m.opt.timestep)
                if case in ('middle','overhang','hand'):
                    self.assertFalse(audit.latest['checks']['face_at_declared_support'])
                    self.assertTrue(audit.latest['checks']['two_glass_supports_loaded'])
                self.assertEqual(obs._unloaded(d),case in ('edge','middle'),audit.latest)

    def test_return_to_bored_pen_rest(self):
        import mujoco as mj
        import numpy as np
        from types import SimpleNamespace
        from native_chain_replay import OutcomeHistory,TaskOutcome

        # Same annular sectors as the apparatus. The collar rests at +5 mm;
        # the tip hangs in the bore. A separate table and finger can also bear load.
        vertices=' '.join(str(x) for angle in (0,np.pi/8) for r in (.006,.025)
                          for z in (-.035,.005) for x in (r*np.cos(angle),r*np.sin(angle),z))
        sectors=''.join(f'<geom name="pen_rest_wedge_{i}" type="mesh" mesh="sector" euler="0 0 {22.5*i}"/>'
                        for i in range(16))
        m=mj.MjModel.from_xml_string(f'''<mujoco>
            <default><geom solref=".002 1" solimp=".99 .99 .0001"/></default>
            <asset><mesh name="sector" vertex="{vertices}"/></asset>
            <worldbody>
                <body name="pen_parking_rest">{sectors}</body>
                <body name="vacuum_pen"><freejoint name="vacuum_pen_free"/>
                    <geom type="cylinder" name="vacuum_pen_front_collar" pos="0 0 .009" size=".0075 .004"/>
                    <geom type="cylinder" pos="0 0 .0805" size=".0073 .0675"/>
                    <body name="vacuum_pen_lip" pos="0 0 -.030"><geom pos="0 0 .00325" size=".00325"/></body>
                </body>
                <geom name="table" type="box" pos=".1 0 -.035" size=".03 .03 .005"/>
                <body name="pelvis" pos="0 0 .8"><freejoint/><geom name="finger" size=".004"/></body>
                <body pos="1 0 0"><joint name="nicolet_cover_hinge"/>
                    <joint name="nicolet_door_slide" type="slide"/><geom size=".01"/></body>
            </worldbody>
            <actuator><motor joint="nicolet_cover_hinge"/></actuator>
        </mujoco>''')
        d=mj.MjData(m)
        mj.mj_forward(m,d)
        obs=TaskOutcome.__new__(TaskOutcome)
        obs.m,obs.home=m,d.xpos.copy()
        obs.pen,obs.rest,obs.lip,obs.robot=[m.body(n).id for n in
            ('vacuum_pen','pen_parking_rest','vacuum_pen_lip','pelvis')]
        obs.root=m.body_rootid[m.geom_bodyid]
        obs.track=obs.root==obs.pen
        obs.names={obs.pen:'pen'}
        obs.valve=0
        obs.white=obs.gold=obs.tool=obs.cup=-1
        obs.bench=obs.sample=None
        obs.guard=SimpleNamespace(minimum_bound=.00002)
        obs.limits=dict(minimum_pelvis_height_m=-1,minimum_upright_cosine=.9,maximum_normal_force_n=4.)
        obs.port,obs.accessed,obs.initial=set(),set(),set()
        obs.intended,obs.key=set(),set()
        obs.support=SimpleNamespace(latest=None)
        obs.force=np.empty(6)
        obs.device=np.zeros(m.ngeom,dtype=bool)
        obs._bind_pen_rest(d)
        for case in ('centered','shifted_yaw','outside_bore','table','finger','moving','spinning','pressed','suction'):
            with self.subTest(case=case):
                mj.mj_resetData(m,d)
                pen=d.joint('vacuum_pen_free')
                pen.qpos[2]=-.000001
                if case=='shifted_yaw':
                    pen.qpos[0]=.0022
                    pen.qpos[3:]=[.5,0,0,np.sqrt(.75)]
                if case=='outside_bore':pen.qpos[0]=.029
                if case=='table':pen.qpos[0]=.1
                if case=='finger':
                    d.qpos[7:10]=[0,0,-.033988]
                    d.qvel[8]=.05  # push upward instead of a free-falling finger
                if case=='moving':pen.qvel[0]=.006
                if case=='spinning':pen.qvel[5]=.03
                d.ctrl[0]=float(case=='suction')
                mj.mj_forward(m,d)
                obs.history=OutcomeHistory(0.,m.opt.timestep)
                d.time=m.opt.timestep
                obs.observe_native(d,dict(adhesion_active=case=='suction',invalid_surface=False,
                                          button_pressed=case=='pressed'))
                self.assertGreater(d.ncon,0)
                if case in ('table','finger'):
                    reactions=[up for _,g,_,_,up,*_ in obs._contacts(d,range(d.ncon))
                               if g==m.geom(case).id]
                    self.assertGreater(sum(reactions),.001)
                if case in ('centered','shifted_yaw'):
                    self.assertIsNone(obs.history.failure)
                self.assertEqual(obs.history.tail['pen'],int(case in ('centered','shifted_yaw')))

    def test_gold_requires_seated_cap_on_worktop(self):
        import mujoco as mj
        import numpy as np
        from types import SimpleNamespace
        from native_chain_replay import OutcomeHistory,TaskOutcome

        def prism(angles,radii,levels):
            return ' '.join(str(v) for a in angles for r in radii for z in levels
                            for v in (r*np.cos(a),r*np.sin(a),z))
        rim=prism((0,np.pi/16),(.025/np.cos(np.pi/32),.028),(.003,.024))
        holder=prism(np.arange(32)*np.pi/16,(.027,),(0,.027))
        walls=''.join(f'<geom name="pike_reference_cap_surface_wall_{i}" type="mesh" mesh="rim" '
                      f'euler="0 0 {11.25*i}"/>' for i in range(32))
        m=mj.MjModel.from_xml_string(f'''<mujoco>
            <default><geom solref=".002 1" solimp=".99 .99 .0001"/></default>
            <asset><mesh name="rim" vertex="{rim}"/><mesh name="holder" vertex="{holder}"/></asset>
            <worldbody>
                <geom name="worktop" type="box" pos="0 0 -.01" size=".3 .2 .01"/>
                <body name="pelvis" pos=".45 0 -.01"><geom name="hand" type="box" size=".05 .05 .01"/></body>
                <body name="cap"><freejoint name="pike_reference_cap_free"/>
                    <inertial mass=".025" pos="0 0 .0085" diaginertia="8e-6 8e-6 14e-6"/>
                    <geom type="cylinder" name="pike_reference_cap_surface_floor" pos="0 0 .0015"
                          size=".028 .0015"/>{walls}</body>
                <body name="gold" pos="0 0 .051" quat="0 1 0 0"><freejoint name="pike_reference_free"/>
                    <inertial mass=".094" pos="0 0 .016" diaginertia="23e-6 23e-6 30e-6"/>
                    <geom name="pike_reference_holder" type="mesh" mesh="holder"/>
                    <geom type="cylinder" pos="0 0 .03" size=".023 .003"/></body>
                <body pos="1 0 0"><joint name="nicolet_cover_hinge"/>
                    <joint name="nicolet_door_slide" type="slide"/><geom size=".01"/></body>
            </worldbody>
            <actuator><motor joint="nicolet_cover_hinge"/></actuator></mujoco>''')
        d=mj.MjData(m)
        mj.mj_forward(m,d)
        obs=TaskOutcome.__new__(TaskOutcome)
        obs.m=m
        obs.gold,obs.cup,obs.robot=[m.body(n).id for n in ('gold','cap','pelvis')]
        obs.names={obs.gold:'gold',obs.cup:'cap'}
        obs.root=m.body_rootid[m.geom_bodyid]
        obs.track=np.isin(obs.root,list(obs.names))
        obs.valve=0
        obs.white=obs.pen=obs.tool=obs.optical=-1
        obs.pen_weight=1.
        obs.sample=None
        obs.guard=SimpleNamespace(minimum_bound=.00002,bench={'worktop'},bound=lambda pair:.00002)
        obs.limits=dict(minimum_pelvis_height_m=-1,minimum_upright_cosine=.9,maximum_normal_force_n=4.)
        obs.port,obs.accessed,obs.initial=set(),set(),set()
        obs.intended,obs.key=set(),set()
        obs.support=SimpleNamespace(latest=None)
        obs.force=np.empty(6)
        obs.device=np.zeros(m.ngeom,dtype=bool)
        obs.bench=obs._worktop_bounds(d)
        v=d.joint('pike_reference_free').qvel
        obs.gold_linear,obs.gold_angular=v[:3],v[3:]
        obs.gold_weight=.094*9.81
        obs._bind_cap(d)
        self.assertAlmostEqual(obs.seat_height,.051,places=6)
        for case in ('center','translated','hand','off_table','offset','cap_tilt','gold_tilt'):
            with self.subTest(case=case):
                mj.mj_resetData(m,d)
                cap=d.joint('pike_reference_cap_free').qpos
                gold=d.joint('pike_reference_free').qpos
                gold[0]=cap[0]={'translated':.13,'hand':.45,'off_table':-.4}.get(case,0.)
                if case=='translated':gold[1]=.001
                if case=='offset':gold[0]=.0022
                if case=='cap_tilt':cap[3:]=[np.cos(.02),np.sin(.02),0,0]
                if case=='gold_tilt':gold[3:]=[-np.sin(.02),np.cos(.02),0,0]
                cap[2]-=2e-7
                gold[2]-=4e-7
                mj.mj_forward(m,d)
                obs.history=OutcomeHistory(0.,m.opt.timestep)
                d.time=m.opt.timestep
                obs.observe_native(d,dict(adhesion_active=False,invalid_surface=False,button_pressed=False))
                if case in ('center','translated'):
                    self.assertIsNone(obs.history.failure)
                    self.assertEqual(obs.history.tail['cap'],1)
                if case=='hand':
                    self.assertGreater(sum(up for _,g,_,_,up,*_ in obs._contacts(d,range(d.ncon))
                                           if g==m.geom('hand').id),.1)
                self.assertEqual(obs.history.tail['gold'],int(case in ('center','translated')))

    def test_gold_needs_actual_cap_load_and_low_speed(self):
        import numpy as np
        from native_chain_replay import TaskOutcome
        obs=TaskOutcome.__new__(TaskOutcome)
        obs.gold_weight=1.
        obs.gold_linear=np.zeros(3)
        obs.gold_angular=np.zeros(3)
        self.assertTrue(obs._cap_stable(1.,False))
        for load,port in ((0.,True),(1.,True),(0.,False),(.89,False),(1.11,False)):
            self.assertFalse(obs._cap_stable(load,port))
        for velocity,limit in ((obs.gold_linear,.005),(obs.gold_angular,.02)):
            velocity[1]=limit
            self.assertFalse(obs._cap_stable(1.,False))
            velocity[1]=0.

    def test_worktop_clearance_and_terminal_contact(self):
        import mujoco as mj
        import numpy as np
        from types import SimpleNamespace
        from native_chain_replay import OutcomeHistory, TaskOutcome
        m=mj.MjModel.from_xml_string('''<mujoco><asset>
            <mesh name="top" vertex="-.5 -.25 0  .5 -.25 0  .5 .25 0  -.5 .25 0
                                     -.5 -.25 .05  .5 -.25 .05  .5 .25 .05  -.5 .25 .05"/>
            </asset><worldbody>
            <body pos="2 3 0" euler="0 0 90"><geom name="bench" type="mesh" mesh="top"/></body>
            <geom name="instrument" type="box" size=".25 .5 .1" pos="2 3 .15"/>
            <body name="pelvis"><freejoint/><geom pos=".4 0 0" size=".005"/></body>
            </worldbody></mujoco>''')
        d=mj.MjData(m)
        mj.mj_forward(m,d)
        obs=TaskOutcome.__new__(TaskOutcome)
        obs.m,obs.root,obs.robot=m,m.body_rootid[m.geom_bodyid],m.body('pelvis').id
        obs.device=np.arange(m.ngeom)==m.geom('instrument').id
        obs.guard=SimpleNamespace(bench={'bench'})
        obs.bench=obs._worktop_bounds(d)
        for xyz,clear in (((1.35,3,.5),True),((2,3.9,.5),True),
                          ((1.35,3,.025),False),((1.35,3,.15),False)):
            d.qpos[:3]=xyz
            mj.mj_forward(m,d)
            distance,free=obs._exit_state(d)
            self.assertAlmostEqual(distance,.40,places=6)
            self.assertEqual(free,clear)
        obs.guard.bench={'missing'}
        obs.bench=obs._worktop_bounds(d)
        distance,free=obs._exit_state(d)
        self.assertIsNone(distance)
        obs.history=OutcomeHistory(0.,.005)
        obs.names=dict(enumerate(obs.history.tail))
        obs.initial=set(obs.names.values())
        console=SimpleNamespace(operator_status=lambda:dict(sample_completed=False,background_available=False))
        obs.measurement=SimpleNamespace(report=lambda:dict(sample=None,passed=False),
                                        procedure=SimpleNamespace(console=console))
        for t in (.005,.010):
            obs.history.observe(t,sample=None,held=dict.fromkeys(obs.history.tail,False),
                supported=dict.fromkeys(obs.history.tail,True),settled=dict.fromkeys(obs.history.tail,True),
                cover=0.,slide=0.,distance=distance,clear=free,empty=True,failure=None)
        result=obs.report(2)
        self.assertTrue(result['incomplete'] and result['checks']['continuous_native_history'])
        self.assertFalse(result['passed'] or result['checks']['withdrawn'])
        self.assertIsNone(result['bench_geom'])
        self.assertIsNone(result['bench_clearance_m'])
        self.assertEqual(result['failure'],'missing_or_invalid_ftir_bench_worktop')

    def test_bilateral_pad_contacts(self):
        import mujoco as mj
        import numpy as np
        from native_chain_replay import TaskOutcome
        from tool_contact_guard import ToolContactGuard

        # Separate each surface along X and each fingertip along Y. Translate
        # the free robot to make one real 100 um compression at a time.
        digits = ('index_1','middle_1','thumb_2','index_0')
        fingers = [f'{side}_hand_{digit}_link' for side in ('right','left') for digit in digits]
        hands = ''.join(f'<body name="{n}" pos="0 {i*.05} 0"><geom size=".005"/></body>'
                        for i,n in enumerate(fingers))
        targets = {'vacuum_pen':['vacuum_pen_button_cap','vacuum_pen_barrel','lip'],
                   'pike_reference':['pike_reference_holder','pike_reference_optical_face'],
                   'optical_witness_white':['optical_paint_coat','optical_copper_witness'],
                   'cover':['open_pad','close_pad','flank'],'tweezer':['heel'],'carrier_tray':['tray'],
                   **{f'nicolet_key_{i}':[f'key_{i}'] for i in range(4)}}
        surfaces = [name for names in targets.values() for name in names]
        fixtures = ''
        for body,names in targets.items():
            fixtures += f'<body name="{body}">'
            for n in names:
                fixtures += f'<geom name="{n}" size=".005" pos="{surfaces.index(n)*.05} 0 0"/>'
            fixtures += '</body>'
        m = mj.MjModel.from_xml_string(f'<mujoco><worldbody><body name="pelvis"><freejoint/>'
                                       f'{hands}</body>{fixtures}</worldbody></mujoco>')
        d = mj.MjData(m)
        obs = TaskOutcome.__new__(TaskOutcome)
        obs.m,obs.root = m,m.body_rootid[m.geom_bodyid]
        obs.pen,obs.gold = m.body('vacuum_pen').id,m.body('pike_reference').id
        obs.guard = ToolContactGuard(m,dict(allowed_tool_contact_bodies=fingers[:3],
            retained_specimen_contract={'present':True},physical_acceptance=dict(
                maximum_hand_tool_penetration_m=.00025,maximum_passive_support_penetration_m=.00025,
                maximum_sole_penetration_m=.001,maximum_other_penetration_m=.00002)),{'parts':[]})
        obs._bind_contact_roles(dict(opening_intended_parts=['open_pad'],opening_finger_bodies=fingers[:2],
            closing_intended_parts=['close_pad'],closing_finger_bodies=fingers[:1],
            reference_finger_bodies=fingers[:3]))
        for i,finger in enumerate(fingers):
            for j,surface in enumerate(surfaces):
                with self.subTest(finger=finger,surface=surface):
                    d.qpos[:3] = [j*.05,-i*.05,.0099]
                    mj.mj_forward(m,d)
                    self.assertEqual(d.ncon,1)
                    contact = d.contact[0]
                    self.assertAlmostEqual(-contact.dist,.0001)
                    force = np.empty(6)
                    mj.mj_contactForce(m,d,0,force)
                    self.assertGreater(force[0],0.)
                    allowed = {'index_1':{'key_0','key_1','key_2','key_3','vacuum_pen_button_cap',
                                          'open_pad','close_pad'},'middle_1':{'open_pad'}}
                    digit = digits[i%4]
                    ok = surface in allowed.get(digit,()) or (digit!='index_0' and
                         surface in ('vacuum_pen_barrel','pike_reference_holder','heel'))
                    for pair in (contact.geom,contact.geom[::-1]):
                        self.assertEqual(obs._depth(*pair),.00025 if ok else .00002)


class PolicyRecordingTest(unittest.TestCase):
    @staticmethod
    def model_xml():
        # Only the 43:1 interface is exercised. No reference, FTIR or task receipt.
        links = ''.join(f'<body pos="{i} 0 0"><joint name="j{i}"/><geom type="sphere" size=".01"/></body>'
                        for i in range(43))
        # The cup occupies slot zero. Only the first and last robot motors
        # have limits, so a direct ctrl[:43] lookup would use the wrong rows.
        motors = ('<motor joint="j0" ctrllimited="true" ctrlrange="-.00002 .00001"/>'
                  + ''.join(f'<motor joint="j{i}"/>' for i in range(1,42))
                  + '<motor joint="j42" ctrllimited="true" ctrlrange="-.00001 .00002"/>')
        lips = ''.join(f'<geom name="lip{i}" type="sphere" pos="{i*.002} 0 0" size=".0005"/>'
                      for i in range(8))
        return f"""<mujoco>
          <option timestep=".0000125"/>
          <asset><mesh name="copper" vertex="-.01 -.01 0  .01 -.01 0  0 .01 0  0 0 .001"/></asset>
          <worldbody>
            <body name="pelvis">{links}</body>
            <body name="optical_witness_white" pos="0 1 0">
              <geom name="optical_copper_witness" type="mesh" mesh="copper"/>
              <geom name="paint" type="sphere" size=".001"/>
            </body>
            <body name="vacuum_pen_lip" pos="0 2 0">{lips}</body>
            <body pos="0 3 0"><joint name="vacuum_pen_button_slide" type="slide" axis="1 0 0"/>
              <geom type="sphere" size=".005"/></body>
          </worldbody>
          <actuator><adhesion name="vacuum_pen_suction" body="vacuum_pen_lip" gain=".08" ctrlrange="0 1"/>
          {motors}</actuator>
        </mujoco>"""

    def recorder(self, root):
        import json
        import mujoco
        from native_chain_replay import NativeChain, sha, state
        world = root/'world.xml'
        world.write_text(self.model_xml())
        m = mujoco.MjModel.from_xml_path(str(world))
        d = mujoco.MjData(m)
        before = state(m,d)
        mujoco.mj_forward(m,d)
        (root/'contract.json').write_text(json.dumps(dict(model_sha256=sha(world),
            initial_qpos=d.qpos.tolist(),initial_qvel=d.qvel.tolist(),episode_budget_s=.002)))
        return NativeChain(root,m,d,0,before)

    def test_shared_model_cache_replays_identical_plant_and_rejects_corruption(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        import numpy as np
        from native_chain_replay import replay, sha
        with TemporaryDirectory() as tmp:
            cache = Path(tmp)/'native_models'
            for i in range(2):
                root = Path(tmp)/str(i)
                root.mkdir()
                recorder = self.recorder(root)
                recorder.policy_step(np.full(43, i*.00001))
                recorder.finish(model_cache=cache)
                archive, output = root/'native_chain.zip', root/'result.json'
                with ZipFile(archive) as z:
                    self.assertNotIn('plant.mjb', z.namelist())
                    meta = json.loads(z.read('metadata.json'))
                    self.assertEqual(meta['model_storage'], 'cache')
                    self.assertNotIn(str(cache), meta.values())
                model = cache/(meta['mjb_sha256']+'.mjb')
                self.assertEqual(list(cache.iterdir()), [model])
                self.assertEqual(sha(model), meta['mjb_sha256'])
                if i == 0:
                    first = model.stat()
                else:
                    self.assertEqual(model.stat().st_ino, first.st_ino)
                    self.assertEqual(model.stat().st_mtime_ns, first.st_mtime_ns)
                replay(archive,output,model_cache=cache if i else None)
                self.assertTrue(json.loads(output.read_text())['native_replay_exact'])
            with self.assertRaises(FileNotFoundError):
                replay(archive,output,model_cache=root)
            model.write_bytes(b'corrupt')
            with self.assertRaisesRegex(ValueError,'Compiled model mismatch'):
                replay(archive,output)

    def test_unlabelled_recording_replays_but_cannot_score_without_instrument_evidence(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from zipfile import ZipFile
        import numpy as np
        from native_chain_replay import replay, state
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            recorder = self.recorder(root)
            m, d = recorder.model, recorder.data
            with self.assertRaises(ValueError):
                recorder.policy_step(np.ones(44))
            for sign in (-1,1):
                command = np.full(43,.00001)
                command[[0,-1]] = [-.00002,.00002] if sign<0 else [.00001,-.00001]
                snapshot = state(m,d).copy()
                steps = recorder.steps
                for i in (0,-1):
                    bad = command.copy()
                    bad[i] = np.nextafter(bad[i], np.copysign(np.inf,bad[i]))
                    with self.assertRaisesRegex(ValueError,'motor control range'):
                        recorder.policy_step(bad)
                    self.assertEqual(recorder.steps,steps)
                    np.testing.assert_array_equal(state(m,d),snapshot)
                recorder.policy_step(command)
                np.testing.assert_array_equal(d.ctrl[1:],command)
                self.assertEqual(d.ctrl[0],0.)
            with self.assertRaises(TimeoutError):
                recorder.policy_step(np.zeros(43))
            recorder.finish()
            archive,output = root/'native_chain.zip',root/'result.json'
            with ZipFile(archive) as z:
                self.assertIn('plant.mjb',z.namelist())
                meta = json.loads(z.read('metadata.json'))
                self.assertEqual(meta['phases'],[])
                self.assertEqual(meta['episode_budget_steps'],160)
            with self.assertRaises(ValueError):
                replay(archive,output,evidence=root,budget_s=.003)
            with self.assertRaises(SystemExit) as rejected:
                replay(archive,output,evidence=root)
            self.assertEqual(rejected.exception.code,1)
            result = json.loads(output.read_text())
            self.assertTrue(result['native_replay_exact'])
            self.assertEqual(result['steps'],160)
            self.assertEqual(result['device_updates'],160)
            self.assertEqual(result['segments'],[])
            self.assertTrue(result['physical']['task_outcome']['incomplete'])
            self.assertFalse(result['physical']['task_outcome']['passed'])
            self.assertFalse(result['physical']['reference_demo']['passed'])


if __name__ == '__main__':unittest.main()
