import copy
import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import planner
import solar_geometry

class PilotTests(unittest.TestCase):
    def setUp(self):self.plan=planner.compile_reference(planner.fixture())
    def event(self,oid):return next(e for e in self.plan['occurrences'] if e['operation_id']==oid)
    def rejects(self):
        with self.assertRaises(planner.PlanError):planner.verify_plan(self.plan)
    def test_complete_symbolic_campaign(self):
        result=planner.verify_plan(self.plan)
        self.assertEqual(result['physical_successes'],0)
        self.assertEqual(self.plan['counts']['operation_definitions_used'],64)
    def test_tray_is_not_a_stock_or_witness_holder(self):
        moves=[e for e in self.plan['occurrences'] if e['operation_id']=='MOVE']
        self.assertEqual({e['transfer_support'] for e in moves if e['payload_ids']==['white']},
                         {'stock_holder','cooler_tray'})
        witness=next(e for e in moves if e['payload_ids']==['W_white'] and e['origin']=='WS_FAB')
        self.assertEqual(witness['transfer_support'],'optical_holder')
        witness['transfer_support']='cooler_tray'
        self.rejects()
    def test_witness_stock_and_cut_specimens_use_distinct_supports(self):
        moves=[e for e in self.plan['occurrences'] if e['operation_id']=='MOVE' and e['payload_ids'][0].startswith('W_')]
        stock=[e for e in moves if e['origin']=='WS_STOCK']
        self.assertEqual((len(moves),len(stock)),(22,5))
        for e in moves:
            if e in stock:
                self.assertEqual(e['transfer_support'],'stock_holder')
                self.assertNotIn('witness_holder',e)
            else:
                self.assertEqual(e['witness_holder'],'HOLDER_'+e['payload_ids'][0])
        stock[0]['witness_holder']='HOLDER_W_white'
        self.rejects()
    def test_same_copper_lot_does_not_allow_sharing_a_sheet(self):
        boxes=self.event('WITNESS_PREP')['stock_boxes']
        self.assertEqual(sum(len(box['sheet_to_cut_part']) for box in boxes.values()),7)
        self.assertEqual(boxes['W_white']['stock_lot'],boxes['W_black']['stock_lot'])
        boxes['W_black']=boxes['W_white']
        self.rejects()
    def test_film_stock_cannot_lose_a_sheet_during_transport(self):
        move=next(e for e in self.plan['occurrences'] if e.get('stock_box',{}).get('root')=='STOCK_W_LDPE'
                  and e['operation_id']=='MOVE')
        move['stock_box']['sheet_to_cut_part'].pop('STOCK_W_LDPE__sheet_upper')
        self.rejects()
    def test_cut_upper_film_retains_its_own_parent(self):
        cut=next(e for e in self.plan['occurrences'] if e['operation_id']=='WITNESS_CUT'
                 and e['payload_ids']==['W_nanoporous_PE'])
        mapping=cut['stock_box']['sheet_to_cut_part']
        mapping['STOCK_W_nanoporous_PE__sheet_upper']=mapping['STOCK_W_nanoporous_PE__sheet_lower']
        self.rejects()
    def test_bare_copper_cannot_arrive_with_paint_layers(self):
        move=next(e for e in self.plan['occurrences'] if e['operation_id']=='MOVE'
                  and e['payload_ids']==['W_white'] and e['destination']=='WS_COATING')
        self.assertEqual(move.pop('bare_blank'),'HOLDER_W_white__blank')
        self.rejects()
    def test_film_holder_cannot_swap_at_storage(self):
        archive=next(e for e in self.plan['occurrences'] if e['operation_id']=='ARCHIVE' and e['payload_ids']==['W_LDPE'])
        archive['witness_holder']='HOLDER_W_nanoporous_PE'
        self.rejects()
    def test_angular_substitution_preserves_specimen(self):
        ref=self.event('ANGLE_REFERENCE')
        ref.update(payload_ids=['W_black'],witness_holder='HOLDER_W_black')
        self.rejects()
    def test_film_lot_must_match_both_sheets(self):
        self.event('WITNESS_PREP')['parent_material_lots']['W_LDPE']=['Targray_film_lot']
        self.rejects()
    def test_both_coolers_need_support_at_unmount(self):
        event=self.event('UNMOUNT')
        self.assertEqual(event['support_roles'],dict(white='cooler_tray',black='cooler_tray'))
        del event['support_roles']['black']
        self.rejects()
    def test_missing_coat_rejected(self):
        self.event('COAT_RUN')['coat_iterations'].pop();self.rejects()
    def test_ambient_support_survives_ordinary_sample_removal(self):
        events=self.plan['occurrences']
        actions=[e['ambient']['action'] for e in events if 'ambient' in e]
        self.assertEqual(actions.count('install'),1)
        self.assertEqual(actions.count('remove'),1)
        self.assertNotIn('ambient',self.event('UNMOUNT'))
        self.event('UNMOUNT')['ambient']=planner.ambient_action('remove')
        self.rejects()
    def test_stopped_ambient_stream_can_be_reinstalled_before_next_session(self):
        events=self.plan['occurrences']
        for op,action in [('STOP_SAFE','stop'),('UNMOUNT','remove')]:
            event=next(e for e in events if e['branch_id']=='TRACKED_STAGNATION' and e['operation_id']==op)
            event['ambient']=planner.ambient_action(action)
        setup=next(e for e in events if e['branch_id']=='PID_POWER' and e['operation_id']=='ENV_SETUP')
        setup['ambient']=planner.ambient_action('install')
        planner.verify_plan(self.plan)
        setup['ambient']=planner.ambient_action('inspect')
        self.rejects()
    def test_witness_paint_lot_matches_its_own_finish(self):
        lots=self.event('WITNESS_PREP')['parent_material_lots']
        lots['W_white'][1]='black_paint_lot'
        self.rejects()
    def test_emitter_preparation_cannot_replace_cutting_the_witness(self):
        self.plan['occurrences']=[e for e in self.plan['occurrences']
            if not (e['operation_id']=='WITNESS_CUT' and e['payload_ids']==['W_white'])]
        self.rejects()
    def test_cannot_reuse_an_emitter_layer_for_a_same_color_witness(self):
        runs={e['payload_ids'][0]:e for e in self.plan['occurrences'] if e['operation_id']=='COAT_RUN'}
        self.assertIsNone(runs['W_white']['coating']['support'])
        runs['W_white']['coat_iterations'][1]=runs['white']['coat_iterations'][1]
        self.rejects()
    def test_correct_color_support_cannot_excuse_the_wrong_can(self):
        op=self.event('COAT_RUN')
        op['coating']['can']='COLORMASTER_BLACK' if op['payload_ids']==['white'] else 'COLORMASTER_WHITE'
        self.rejects()
    def test_nozzle_press_cannot_replace_a_layer_application(self):
        self.event('COAT_RUN')['coat_iterations'][0]['apply_step']='press_only'
        self.rejects()
    def test_pe_staging_follows_the_tube_across_reassembly(self):
        setup=self.event('LAYOUT')
        self.assertEqual(self.event('EMITTER')['pe_slot'],setup['pe_slot'])
        self.assertNotIn('pe_slot',self.event('RESET'))
        self.assertNotIn('pe_slot',self.event('STOCK'))
        swapped=self.event('TC_ATTACH')
        other=next(e for e in self.plan['occurrences'] if e['operation_id']=='TC_ATTACH'
                   and e['payload_ids']!=swapped['payload_ids'])
        swapped['pe_slot']['locator']=other['pe_slot']['locator']
        self.rejects()
    def test_weather_channels_are_independent_and_unordered(self):
        logs=[e for e in self.plan['occurrences'] if e['operation_id']=='ENV_LOG']
        for event in logs:
            event['weather']['channels'].reverse()
        planner.verify_plan(self.plan)
        logs[-1]['ambient']['readout']='HOBO_U30_NRC__rj12_1'
        self.rejects()
        logs[-1]['ambient']['readout']=None
        logs[-1]['weather']['channels'].remove('dew_point')
        self.rejects()
    def test_weather_interval_applies_to_every_session(self):
        weather=self.event('ENV_LOG')['weather']
        weather['cadence_s']=5
        self.rejects()
    def test_bath_reference_cannot_substitute_for_outdoor_probe(self):
        self.event('ENV_LOG')['ambient']['probe']='REF_RTD'
        self.rejects()
    def test_shoulder_must_transfer_to_grip_at_stream_close(self):
        removal=next(e for e in self.plan['occurrences'] if e.get('ambient',{}).get('action')=='remove')
        removal['ambient']['supports'][-1]='AMBIENT_RTD__vented_tip'
        self.rejects()
        del removal['ambient']
        self.rejects()
    def test_black_lid_may_be_removed_first_and_mapping_needs_one_lid(self):
        self.event('LID_REMOVE')['lid_transfers'].reverse()
        removals=[e for e in self.plan['occurrences'] if e['operation_id']=='LID_REMOVE' and e['branch_id'].startswith('MAP_')]
        self.assertEqual(len(removals),3)
        for event in removals:
            self.assertNotIn('LID_REMOVE.03',event['required_step_ids'])
            self.assertEqual([m['device'] for m in event['lid_transfers']],['white'])
        planner.verify_plan(self.plan)
    def test_baseline_requires_covered_interval_and_distinct_lids(self):
        event=self.event('LID_BASELINE')
        event['duration_s']=299
        self.rejects()
        event['duration_s']=300
        moves=event['lid_transfers']
        moves[1]['lid']=moves[0]['lid']
        self.rejects()
    def test_lid_return_requires_matching_support_and_session(self):
        event=self.event('LID_REMOVE')
        event['lid_transfers'][1]['to_support']='COOLER_WHITE__lid_stand'
        self.rejects()
        event['lid_transfers'][1]['to_support']='COOLER_BLACK__lid_stand'
        event['session_id']='power'
        self.rejects()
    def test_other_sessions_cannot_supply_missing_uncovering(self):
        self.plan['occurrences'].remove(self.event('LID_REMOVE'))
        self.rejects()
    def test_fixed_baseline_inherits_figure_three_but_map_timing_is_inferred(self):
        starts={e['branch_id']:e for e in self.plan['occurrences'] if e['operation_id']=='LID_BASELINE'}
        starts['MAP_CLEAR_DAY']['duration_s']=180
        planner.verify_plan(self.plan)
        starts['FIXED_LDPE']['duration_s']=180
        self.rejects()
    def test_unprepared_optical_witness_rejected(self):
        self.plan['occurrences']=[e for e in self.plan['occurrences'] if not(e['operation_id']=='COAT_UNLOAD' and e['payload_ids']==['W_white'])];self.rejects()
    def test_missing_witness_parent_lot(self):
        self.event('WITNESS_PREP')['parent_material_lots'].pop('W_white');self.rejects()
    def test_nonempty_repeats(self):
        f=planner.fixture();f['optical_repeats']=0
        with self.assertRaises(planner.PlanError):planner.compile_reference(f)
    def test_missing_pid_target_rejected(self):
        f=planner.fixture();f['pid_targets_K_relative_ambient']=[]
        with self.assertRaises(planner.PlanError):planner.compile_reference(f)
    def test_pid_target_order(self):
        f=planner.fixture();f['pid_targets_K_relative_ambient']=[1,-1]
        with self.assertRaises(planner.PlanError):planner.compile_reference(f)
    def test_physical_claim_rejected(self):
        f=planner.fixture();f['qualified_for_execution']=True
        with self.assertRaises(planner.PlanError):planner.compile_reference(f)
    def test_stale_optical_reference(self):
        self.event('ANGLE_SCAN')['reference_configuration_id']='previous_accessory';self.rejects()
    def test_pike_substitution_uses_uncapped_gold_before_the_sample(self):
        events=[e for e in self.plan['occurrences'] if 'pike' in e]
        ref,mount,scan,unload=events[:4]
        self.assertEqual((ref['pike']['on_port'],ref['pike']['cap_removed']),(planner.PIKE_GOLD,planner.PIKE_CAP))
        self.assertEqual(ref['pike']['selector'],scan['pike']['selector'])
        self.assertEqual(mount['pike']['on_port'],unload['payload_ids'][0])
        ref['pike']['on_port']=planner.PIKE_CAP
        self.rejects()
    def test_pike_gold_cannot_be_loaded_over_mounted_sample(self):
        rows=self.plan['occurrences']
        ref,mount=[e for e in rows if 'pike' in e][:2]
        rows.insert(rows.index(mount)+1,dict(ref,id='EXTRA_GOLD'))
        self.rejects()
    def test_taylor_keeps_the_same_specimen_through_background_and_scan(self):
        self.plan=planner.compile_reference(dict(planner.fixture(),pike_method='Taylor'))
        self.assertTrue(planner.verify_plan(self.plan)['passed'])
        events=[e for e in self.plan['occurrences'] if 'pike' in e]
        mount,ref,scan=events[:3]
        self.assertEqual(mount['operation_id'],'OPT_MOUNT')
        self.assertEqual(ref['pike']['selector'],'REFERENCE')
        self.assertEqual(scan['pike']['selector'],'SAMPLE')
        ref['payload_ids']=['W_black']
        ref['pike']['on_port']='W_black'
        self.rejects()
    def test_taylor_background_cannot_precede_mount(self):
        self.plan=planner.compile_reference(dict(planner.fixture(),pike_method='Taylor'))
        rows=self.plan['occurrences']
        mount,ref=[e for e in rows if 'pike' in e][:2]
        i,j=rows.index(mount),rows.index(ref)
        rows[i],rows[j]=rows[j],rows[i]
        self.rejects()
    def test_no_optical_reference(self):
        self.plan['occurrences']=[e for e in self.plan['occurrences'] if e['operation_id']!='OPT_REFERENCE'];self.rejects()
    def test_missing_one_optical_condition(self):
        self.plan['occurrences'].remove(self.event('OPT_SCAN'));self.rejects()
    def test_missing_one_angular_condition(self):
        self.plan['occurrences'].remove(self.event('ANGLE_SCAN'));self.rejects()
    def test_mount_and_release_are_required(self):
        for oid in ('OPT_MOUNT','OPT_UNLOAD'):
            with self.subTest(oid=oid):
                plan=copy.deepcopy(self.plan)
                events=plan['occurrences']
                events.remove(next(e for e in events if e['operation_id']==oid))
                with self.assertRaises(planner.PlanError):planner.verify_plan(plan)
    def test_angular_scan_cannot_swap_prepared_witnesses(self):
        # Keep the same complete condition set and the same two instrument locations.
        white,black=[e for e in self.plan['occurrences'] if e['operation_id']=='ANGLE_SCAN'
                     and e['angle_deg']==12 and e['polarization']=='s']
        white['payload_ids'],black['payload_ids']=black['payload_ids'],white['payload_ids']
        self.rejects()
    def test_configuration_change_invalidates_only_the_affected_reference(self):
        rows=self.plan['occurrences']
        ref=next(e for e in rows if e['operation_id']=='OPT_REFERENCE' and e['station_id']=='WS_FTIR')
        other=copy.deepcopy(self.event('OPT_REFERENCE'))
        other['id']='OTHER_STATION'
        rows.insert(rows.index(ref)+1,other)
        self.assertTrue(planner.verify_plan(self.plan)['passed'])
        replacement=dict(ref,id='REPLACED',configuration_id='changed_port')
        rows.insert(rows.index(ref)+1,replacement)
        self.rejects()
        rows.insert(rows.index(replacement)+1,dict(ref,id='REQUALIFIED'))
        self.assertTrue(planner.verify_plan(self.plan)['passed'])
    def test_summary_has_both_emitters_and_both_polarizations_at_each_angle(self):
        summary=next(e for e in self.plan['occurrences'] if e['operation_id']=='OPT_SUMMARY'
                     and e['branch_id']=='OPT_ANGULAR')
        self.assertEqual(summary['emissivity_window_um'],[8,13])
        self.assertEqual(len(summary['angular_groups']),14)
        for name,value in [('emissivity_window_um',[2.5,25]),('average_polarizations',['p']),
                           ('angular_groups',summary['angular_groups'][:-1])]:
            with self.subTest(field=name):
                original=summary[name]
                summary[name]=value
                self.rejects()
                summary[name]=original
        rows=self.plan['occurrences']
        rows.remove(summary)
        self.rejects()
        rows.insert(rows.index(self.event('ANGLE_SCAN')),summary)
        self.rejects()
    def test_reversed_polarization_blocks_and_repeats(self):
        order=planner.fixture()
        order['optical_repeats']=2
        plan=planner.compile_reference(order)
        rows=plan['occurrences']
        i=next(i for i,e in enumerate(rows) if e['operation_id']=='ANGLE_MOUNT')
        j,k=[n for n in range(i+1,len(rows)) if rows[n]['operation_id']=='ANGLE_MOUNT'][:2]
        rows[i:k]=rows[j:k]+rows[i:j]
        self.assertTrue(planner.verify_plan(plan)['passed'])
    def test_missing_one_map_condition(self):
        self.plan['occurrences'].remove(self.event('MAP_LOG'));self.rejects()
    def test_missing_pid_plateau(self):
        self.plan['occurrences'].remove(self.event('PID_STEP'));self.rejects()
    def test_shared_pid_controller(self):
        self.event('PID_STEP')['independent_controller_ids']=['SMU_W','SMU_W'];self.rejects()
    def test_missing_restoration(self):
        self.plan['occurrences']=[e for e in self.plan['occurrences'] if e['operation_id']!='RESTORE_TRACKED'];self.rejects()
    def test_heater_left_on_map_assembly(self):
        self.plan['occurrences']=[e for e in self.plan['occurrences'] if e['operation_id']!='HEATER_REMOVE'];self.rejects()
    def test_missing_assembly_inspection(self):
        self.plan['occurrences']=[e for e in self.plan['occurrences'] if e['operation_id']!='ASSEMBLY_QC'];self.rejects()
    def test_duplicate_map_probe(self):
        e=self.event('MAP_LOG');e['sensor_ids'][-1]=e['sensor_ids'][0];self.rejects()
    def test_map_duration(self):
        self.event('MAP_LOG')['duration_s']=300;self.rejects()
    def test_pid_duration(self):
        self.event('PID_STEP')['duration_s']=120;self.rejects()
    def test_missing_transfer(self):
        e=self.event('MOVE');self.plan['occurrences'].remove(e);self.rejects()
    def test_wrong_transfer_origin(self):
        self.event('MOVE')['origin']='WS_OUTDOOR';self.rejects()
    def test_fabricated_attempt(self):
        self.event('STAG_LOG')['attempts']=[{'success':True}];self.rejects()
    def test_duplicate_occurrence_id(self):
        self.plan['occurrences'][1]['id']=self.plan['occurrences'][0]['id'];self.rejects()
    def test_one_film_layer(self):
        s=planner.initial_states()['white'];s['film_layers']=1
        with self.assertRaises(planner.PlanError):planner.validate_state(s)
    def test_unsupported_payload(self):
        s=planner.initial_states()['white'];s['supported']=False
        with self.assertRaises(planner.PlanError):planner.validate_state(s)
    def test_no_energized_transfer(self):
        states=planner.initial_states();states['white']['heater_output']=True
        with self.assertRaises(planner.PlanError):planner.transition(states,{'operation_id':'MOVE','payload_ids':['white'],'origin':'WS_STOCK','destination':'WS_ASSEMBLY'})
    def test_stale_qc(self):
        s=planner.initial_states()['white'];s.update(location='WS_OUTDOOR',film_layers=2,assembly_revision=3,qc_revision=2,probe_calibration='cal')
        with self.assertRaises(planner.PlanError):planner.validate_state(s,True)
    def test_actor_projection_strips_trusted_records(self):
        episode={'selected_branches':['PID_POWER'],'source_outcomes':{'T':-20},'reference_plan':self.plan,
                 'qualified_parameter_cards':{'card':{'target':0,'future_records':[1],'hidden_state':42}}}
        projected=planner.actor_projection(episode)
        self.assertEqual(projected,{'selected_branches':['PID_POWER'],'qualified_parameter_cards':{'card':{'target':0}}})
        projected['selected_branches'].append('X');self.assertEqual(episode['selected_branches'],['PID_POWER'])
    def test_physical_metric_units(self):
        m=planner.scientific_metrics(1,.1,.05,800,700,'sun_normal')
        self.assertAlmostEqual(m['heater_power_W_m2'],.1/(math.pi*.025**2))
        self.assertEqual(m['diffuse_W_m2'],100)
    def test_ghi_cannot_replace_gti(self):
        with self.assertRaises(planner.PlanError):planner.scientific_metrics(1,.1,.05,800,700,'horizontal')
    def test_zero_area_rejected(self):
        with self.assertRaises(planner.PlanError):planner.scientific_metrics(1,.1,0,800,700,'sun_normal')
    def test_valid_negative_diffuse_is_not_clipped(self):
        m=planner.scientific_metrics(1,.1,.05,690,700,'sun_normal');self.assertEqual(m['diffuse_W_m2'],-10)
    def test_nonfinite_measurement(self):
        with self.assertRaises(planner.PlanError):planner.scientific_metrics(float('nan'),.1,.05,800,700,'sun_normal')
    def test_solar_track_intersection(self):
        r=solar_geometry.track_points([{'time_id':'t','azimuth_deg':90,'elevation_deg':45}],.15)
        p=r['samples'][0]['position_m'];self.assertAlmostEqual(p[0],.15);self.assertAlmostEqual(p[1],0)
        self.assertTrue(r['samples'][0]['sampled_full_aperture_shade'])
    def test_low_sun_aperture_shading_fails(self):
        r=solar_geometry.track_points([{'time_id':'t','azimuth_deg':180,'elevation_deg':10}],.15)
        self.assertFalse(r['samples'][0]['sampled_full_aperture_shade'])
    def test_below_horizon_rejected(self):
        with self.assertRaises(ValueError):solar_geometry.track_points([{'time_id':'t','azimuth_deg':180,'elevation_deg':-1}],.15)

if __name__=='__main__':unittest.main()
