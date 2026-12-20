import copy
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import jsonschema

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import planner
from validate_manipulation import artifact_path, asset_directory, checked_scene_parts, validate_contract, validate_terminal_connection


class ScenePaths(unittest.TestCase):
    def test_explicit_missing_root_does_not_reuse_checkout_or_default(self):
        root=HERE/'tests'/'missing_build'
        with patch.dict(os.environ, SCIENCEGYM_ASSET_BUILD_ROOT=str(root)):
            path=artifact_path('../../assets/cooling_scene_assets_v2/parts.json')
            self.assertEqual(path,root/'cooling_scene_assets_v2'/'parts.json')
            with self.assertRaises(FileNotFoundError) as error:
                checked_scene_parts()
            self.assertEqual(Path(error.exception.filename),path)


class ManipulationTests(unittest.TestCase):
    def setUp(self):
        self.ops=planner.read('operations')['operations']
        self.interfaces=planner.read('interaction_contracts')
        self.bindings=planner.read('asset_bindings')
        self.terminals=planner.read('daq_terminal_contract')
        self.sensors=planner.read('sensor_installation')
        self.parts=json.loads((asset_directory()/'parts.json').read_bytes())['parts']
        self.coverage=planner.read('manipulation_coverage')
    def validate(self):
        return validate_contract(self.ops,self.interfaces,self.bindings,self.terminals,self.sensors,self.parts,self.coverage)
    def rejects(self):
        with self.assertRaises(ValueError):self.validate()
    def test_complete_contract(self):
        result=self.validate()
        self.assertGreater(result['manipulation_steps'],0)
        self.assertGreater(result['interfaces_without_geometry'],0)
    def test_general_inventory_cannot_claim_witness_stock(self):
        stock=next(b for b in self.bindings['bindings'] if b['operation_id']=='STOCK')
        stock['part_selection'].append('STOCK_W_white__sheet')
        self.rejects()
    def test_film_parking_slot_is_specimen_specific(self):
        optical=next(i for i in self.interfaces['interfaces'] if i['id']=='optical_sample')
        holders=optical['holders']
        holders['HOLDER_W_LDPE']['slot']=holders['HOLDER_W_nanoporous_PE']['slot']
        self.rejects()
    def test_angle_mount_does_not_get_a_sphere_port(self):
        mount=next(b for b in self.bindings['bindings'] if b['operation_id']=='ANGLE_MOUNT')
        mount['part_selection'].append('THERMO_NICOLET_6700__IntegratIR_18mm_sample_port')
        self.rejects()
    def test_move_has_no_unconditional_cooler_dock(self):
        move=next(b for b in self.bindings['bindings'] if b['operation_id']=='MOVE')
        self.assertEqual(move['cooler_tray']['steps'],['MOVE.02','MOVE.04'])
        move['part_selection'].append('CARRIER_DOCK__seat_left')
        self.rejects()
    def test_dock_without_second_hook_is_incomplete(self):
        carrier=next(i for i in self.interfaces['interfaces'] if i['id']=='carrier')
        dock=next(v for v in carrier['asset_variants'] if v['root_id']=='CARRIER_DOCK')
        dock['part_ids'].remove('CARRIER_DOCK__hook_right')
        self.rejects()
    def test_actuation_cannot_replace_deposition_evidence(self):
        paint=next(i for i in self.interfaces['interfaces'] if i['id']=='coating')['paint']
        paint['press_proves_deposition']=True
        self.rejects()
    def test_heater_pair_cannot_share_a_single_emitter(self):
        mount=next(i for i in self.interfaces['interfaces'] if i['id']=='heater')['attachment']
        mount['pairs']['black']['emitter']=mount['pairs']['white']['emitter']
        self.rejects()
    def test_weather_socket_cannot_supply_missing_probe_wiring(self):
        logger=next(i for i in self.interfaces['interfaces'] if i['id']=='weather_mount')['logger']
        logger['sensor_to_port_map']={'AMB_RTD':'HOBO_U30_NRC__rj12_1'}
        self.rejects()
    def test_mechanical_dial_is_not_a_polarization_calibration(self):
        ring=next(i for i in self.interfaces['interfaces'] if i['id']=='angle_controls')['polarizer']
        ring['incidence_plane_calibration']={'s':0,'p':90}
        self.rejects()
    def test_unassigned_terminal_cannot_borrow_adjacent_entry(self):
        first, second = self.terminals['terminals'][:2]
        first['wire_entry_part_id'] = second['wire_entry_part_id']
        self.rejects()
    def test_kelvin_pairs_allow_either_end_first_but_not_crossed_sense(self):
        meter=next(i for i in self.interfaces['interfaces'] if i['id']=='rtd_meter')
        ends=meter['four_wire']['ends']
        ends.reverse()
        self.validate()
        ends[0][1],ends[1][1]=ends[1][1],ends[0][1]
        self.rejects()
    def test_missing_sense_plug_cannot_be_hidden_by_pruning_both_bindings(self):
        meter=next(i for i in self.interfaces['interfaces'] if i['id']=='rtd_meter')
        plug='KEITHLEY_2000__sense_lo_plug'
        meter['asset_variants'][0]['part_ids'].remove(plug)
        for op in self.bindings['bindings']:
            if 'rtd_meter' in op['interface_ids']:
                op['part_selection'].remove(plug)
        self.rejects()
    def test_manual_action_requires_support_and_observation(self):
        s=next(s for o in self.ops for s in o['reference_steps'] if 'interaction' in s)
        s['interaction'].pop('support_transition');self.rejects()
    def test_schema_rejects_missing_interaction(self):
        d=planner.read('operations')
        s=next(s for o in d['operations'] for s in o['reference_steps'] if 'interaction' in s)
        s.pop('interaction')
        with self.assertRaises(jsonschema.ValidationError):jsonschema.validate(d,planner.read('operations.schema'))
    def test_wrong_interface_rejected(self):
        s=next(s for o in self.ops for s in o['reference_steps'] if 'interaction' in s)
        s['interaction']['interface_id']='unregistered_gripper';self.rejects()
    def test_duplicate_operation_binding_rejected(self):
        self.bindings['bindings'].append(copy.deepcopy(self.bindings['bindings'][0]));self.rejects()
    def test_suffix_is_not_exact_part_binding(self):
        b=next(b for b in self.bindings['bindings'] if b['part_selection'])
        b['part_selection'][0]=b['part_selection'][0].split('__')[-1];self.rejects()
    def test_exploded_pose_not_executable_variant(self):
        i=next(i for i in self.interfaces['interfaces'] if i['asset_variants'])
        i['asset_variants'][0]['root_id']='COOLER_EXPLODED';self.rejects()
    def test_missing_wire_entry_rejected(self):
        pid=self.terminals['terminals'][2]['wire_entry_part_id']
        self.parts=[p for p in self.parts if p['id']!=pid];self.rejects()
    def test_reversed_channel_four_pin_order(self):
        c=self.terminals['channels'][4];c['positive_pin'],c['negative_pin']=c['negative_pin'],c['positive_pin'];self.rejects()
    def test_map_probe_cannot_be_assigned_to_unrelated_part(self):
        self.sensors['sensors'][1]['target_part_id']='COOLER_THERMAL_MAP__PE_support';self.rejects()
    def test_map_coordinate_differs_from_model(self):
        self.sensors['sensors'][1]['position_in_asset_root_m'][0]+=.01;self.rejects()
    def test_duplicate_probe_identity_rejected(self):
        self.sensors['sensors'][1]['probe_role']=self.sensors['sensors'][0]['probe_role'];self.rejects()
    def connection(self):
        return dict(channel=4,positive_pin=44,negative_pin=43,probe_wire_AWG=36,terminal_wire_AWG=24,
            transition_id='synthetic_adapter',transition_qualification_id='synthetic_qualification',calibrated_connection_path_id='synthetic_calibration')
    def test_terminal_connection_contract(self):
        self.assertTrue(validate_terminal_connection(self.connection(),self.terminals))
    def test_direct_36awg_clamp_rejected(self):
        c=self.connection();c['terminal_wire_AWG']=36
        with self.assertRaises(ValueError):validate_terminal_connection(c,self.terminals)
    def test_unqualified_fine_wire_transition_rejected(self):
        c=self.connection();c.pop('transition_qualification_id')
        with self.assertRaises(ValueError):validate_terminal_connection(c,self.terminals)
    def test_wrong_pin_polarity_card_rejected(self):
        c=self.connection();c['positive_pin']=43
        with self.assertRaises(ValueError):validate_terminal_connection(c,self.terminals)
    def test_angle_reference_cannot_precede_angle_configuration(self):
        plan=planner.compile_reference(planner.fixture())
        e=next(e for e in plan['occurrences'] if e['operation_id']=='ANGLE_REFERENCE');e['angle_deg']=80
        with self.assertRaises(planner.PlanError):planner.verify_plan(plan)
    def test_missing_manual_step_cannot_pass_symbolic_plan(self):
        plan=planner.compile_reference(planner.fixture())
        e=next(e for e in plan['occurrences'] if e['operation_id']=='CAL_MOUNT');e['required_step_ids'].pop()
        with self.assertRaises(planner.PlanError):planner.verify_plan(plan)
    def test_missing_calibration_block_producer_rejected(self):
        plan=planner.compile_reference(planner.fixture())
        plan['occurrences']=[e for e in plan['occurrences'] if e['operation_id']!='CAL_BLOCK_PREP']
        with self.assertRaises(planner.PlanError):planner.verify_plan(plan)
    def test_reference_artifacts_removed_from_actor_nested_inputs(self):
        d=planner.actor_projection({'current_observations':{'interaction_contracts':self.interfaces,'sensor_installation':self.sensors,'observed_temperature':20}})
        self.assertEqual(d,{'current_observations':{'observed_temperature':20}})


if __name__=='__main__':unittest.main()
