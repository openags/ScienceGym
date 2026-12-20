import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import selected_reconstruction
import episode_inputs

class SelectedInputs(unittest.TestCase):
    def setUp(self):self.profile=selected_reconstruction.build()
    def test_complete_selection_is_not_evidence(self):
        values=episode_inputs.validate(self.profile)
        self.assertEqual(len(values),14)
        self.assertEqual(values['allocation_card']['specimen_ids'],['white','black'])
        self.assertFalse(self.profile['whole_paper_physics_validated'])
    def test_full_optical_card_is_order_independent(self):
        optics=self.profile['cards']['optical_card']
        for key in ('angles','polarizations'):
            optics[key]['value'].reverse()
        self.assertEqual(episode_inputs.validate(self.profile)['optical_card']['polarizations'],['p','s'])
    def test_partial_band_nominal_accessory_and_dial_are_not_complete_measurements(self):
        for key,value in [('spectral_windows',{'UVVIS_nm':[300,2500],'FTIR_um':[2.5,20]}),
                          ('angles',[12.5,30,40,50,60,70,80]),('angles',[12,30]),
                          ('polarizations',[0,90]),('polarizations',['s'])]:
            profile=copy.deepcopy(self.profile)
            profile['cards']['optical_card'][key]['value']=value
            with self.subTest(field=key,value=value),self.assertRaises(episode_inputs.InputError):
                episode_inputs.validate(profile)
    def test_missing_value_and_false_provenance_rejected(self):
        for mutation in ['missing','provenance','qualification']:
            p=copy.deepcopy(self.profile);row=p['cards']['scene_card']['robot_limits']
            if mutation=='missing':row['value']=None
            elif mutation=='provenance':row['origin']='source';row['source_locator']=None
            else:p['whole_paper_physics_validated']=True
            with self.subTest(mutation=mutation),self.assertRaises(episode_inputs.InputError):episode_inputs.validate(p)
    def test_port_alias_and_commercial_resizing_rejected(self):
        for mutation in ['channels','bore','heater']:
            p=copy.deepcopy(self.profile)
            if mutation=='channels':p['cards']['calibration_card']['probe_to_channel_map']['value']['TC_B']=0
            else:p['cards']['fabrication_card']['actual_dimensions']['value'][{'bore':'RTD_bore_mm','heater':'heater_diameter_mm'}[mutation]]=6 if mutation=='bore' else 50
            with self.subTest(mutation=mutation),self.assertRaises(episode_inputs.InputError):episode_inputs.validate(p)
    def test_one_pass_cannot_replace_three_coats(self):
        self.profile['cards']['fabrication_card']['coating_cure']['value']['coat_count']=1
        with self.assertRaises(episode_inputs.InputError):
            episode_inputs.validate(self.profile)
    def test_unresolved_heater_cannot_be_marked_installed(self):
        mount=self.profile['cards']['heater_card']['mount_receipt']['value']
        self.assertIsNone(mount['receipt'])
        mount['fit']=True
        with self.assertRaises(episode_inputs.InputError):
            episode_inputs.validate(self.profile)
    def test_loaded_bath_requires_submerged_block_and_dry_shoulder(self):
        for depth in (.143,.178):
            p=copy.deepcopy(self.profile)
            p['cards']['calibration_card']['bath_fluid_and_fill_range']['value']['selected_nominal_depth_m']=depth
            with self.subTest(depth=depth),self.assertRaises(episode_inputs.InputError):
                episode_inputs.validate(p)

    def test_cut_profile_needs_more_than_the_optical_field(self):
        mount=self.profile['cards']['optical_card']['sample_mount']['value']
        mount['stock_protected_diameter_m']=mount['protected_diameter_m']
        with self.assertRaises(episode_inputs.InputError):episode_inputs.validate(self.profile)
    def test_protective_cap_is_not_the_reference(self):
        self.profile['cards']['optical_card']['reference']['value']['FTIR']='gold reference cap'
        with self.assertRaises(episode_inputs.InputError):episode_inputs.validate(self.profile)
    def test_optical_carrier_is_not_an_instrument_adapter(self):
        mount=self.profile['cards']['optical_card']['sample_mount']['value']
        mount['port_diameter_m']['angular_accessories']=.018
        with self.assertRaises(episode_inputs.InputError):episode_inputs.validate(self.profile)
    def test_witness_sheets_cannot_be_merged(self):
        mount=self.profile['cards']['optical_card']['sample_mount']['value']
        mount['specimens']['W_nanoporous_PE'].update(layers=1,sheet_m=.000032)
        with self.assertRaises(episode_inputs.InputError):episode_inputs.validate(self.profile)
    def test_bore_is_not_insertion_depth(self):
        for key,value in [('RTD_insert_m',.078),('RTD_sheath_m',.17),('block_m',[.04]*3)]:
            p=copy.deepcopy(self.profile)
            p['cards']['calibration_card']['copper_block_hole_drawing']['value'][key]=value
            with self.subTest(key=key),self.assertRaises(episode_inputs.InputError):
                episode_inputs.validate(p)

    def test_bath_underfill_and_ambiguous_datum_rejected(self):
        for mutation in ['old_underfill','wrong_datum','nominal_outside_range']:
            p=copy.deepcopy(self.profile);bath=p['cards']['calibration_card']['bath_fluid_and_fill_range']['value']
            if mutation=='old_underfill':bath['fill_depth_m']=[.10,.13]
            elif mutation=='wrong_datum':bath['fill_reference']='reservoir rim'
            else:bath['selected_nominal_depth_m']=.19
            with self.subTest(mutation=mutation),self.assertRaises(episode_inputs.InputError):episode_inputs.validate(p)
