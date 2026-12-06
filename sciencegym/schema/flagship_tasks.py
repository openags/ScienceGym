"""Three Flagship Gold-Standard Experimental Paper Workflows (Hand-Crafted, Zero Generic Templates).

Each flagship benchmark authentically captures its paper's domain-specific hands-on laboratory
procedures, physical instruments (bound to extracted Blender CAD `.glb` models), intermediate
reagents/specimens/tools, scientific preconditions, controls, and multi-stage verification:

  1. `flagship_radiative_cooling_ftir`     (Thermal / Optics — Bhatia et al., Nat. Commun. 2018)
  2. `flagship_microplate_ligand_assay`    (Wet-Lab Biology — Multi-Reagent Volumetric & Contamination-Guarded ELISA/Fluorescence Assay)
  3. `flagship_origami_mechanical_testing` (Mechanical Metamaterials — Lockable Origami Calibration, Laser Scoring, Dual-Mode Compression & Optical Inspection)
"""
from __future__ import annotations

from sciencegym.schema.task_spec import (
    BranchSpec,
    ContractSpec,
    OperationSpec,
    PaperTaskSpec,
    SkillStep,
    SpecimenSpec,
    ToolSpec,
)

FLAGSHIP_PAPER_IDS = (
    'flagship_radiative_cooling_ftir',
    'flagship_microplate_ligand_assay',
    'flagship_origami_mechanical_testing',
)


def compile_flagship_radiative_cooling_ftir() -> PaperTaskSpec:
    """Flagship #1: Bhatia et al. (Nat. Commun. 2018) — Complete Hands-On Radiative Cooling Optical + Thermal Workflow.

    Uses real Blender CAD Thermo Nicolet 6700 FTIR, Agilent Cary 5000 UV-Vis-NIR, and Directional Cooling Test Stand.
    Executable natively on ALL 4 heterogeneous CAD robot morphologies (Franka Panda compact, UR5e Mobile, Wheeled G1, Bipedal G1).
    """
    stations = ['ws_fab', 'ws_optical', 'ws_outdoor']
    device_types = {
        'staging_bench': 'storage_workbench',
        'coater': 'spin_coater',
        'ftir': 'ftir_spectrometer',
        'uv_vis': 'uv_vis_spectrometer',
        'outdoor_rig': 'outdoor_test_rig',
    }
    device_stations = {
        'staging_bench': 'ws_fab',
        'coater': 'ws_fab',
        'ftir': 'ws_optical',
        'uv_vis': 'ws_optical',
        'outdoor_rig': 'ws_outdoor',
    }
    specimens = [
        SpecimenSpec('gold_ref', 'Diffuse Gold Calibration Reference (IntegratIR)', 'gold_reference', 'ws_optical', 'ftir',
                     mass_kg=0.04, size_m=(0.045, 0.045, 0.025), color_rgba=(0.88, 0.72, 0.22, 1.0), is_reference=True),
        SpecimenSpec('witness_white', 'BaSO4 Selective Radiative Emitter Witness', 'coupon_plate', 'ws_fab', 'staging_bench',
                     mass_kg=0.03, size_m=(0.050, 0.050, 0.015), color_rgba=(0.96, 0.96, 0.97, 1.0)),
        SpecimenSpec('witness_black', 'Carbon-Black Reference Absorber Control', 'coupon_plate', 'ws_fab', 'staging_bench',
                     mass_kg=0.03, size_m=(0.050, 0.050, 0.015), color_rgba=(0.12, 0.13, 0.15, 1.0), is_control=True),
        SpecimenSpec('emitter_module', 'Assembled Directional Cooling Module', 'coupon_plate', 'ws_fab', 'staging_bench',
                     mass_kg=0.18, size_m=(0.095, 0.095, 0.032), color_rgba=(0.82, 0.86, 0.92, 1.0)),
    ]
    tools = [
        ToolSpec('tweezers', 'Precision Stainless Specimen Tweezers', 'tweezers', 'ws_fab', mass_kg=0.04, size_m=(0.02, 0.14, 0.015)),
        ToolSpec('vacuum_pen', 'ESD Vacuum Coupon Pickup Pen', 'vacuum_pen', 'ws_optical', mass_kg=0.06, size_m=(0.024, 0.145, 0.020)),
    ]

    operations = [
        OperationSpec(
            op_id='STAGE_1_SPIN_COAT_EMITTER',
            title='Spin-Coat Selective BaSO4 Radiative Emitter Layer (3000 rpm, 30 s)',
            category='fabrication_treatment',
            station_id='ws_fab',
            device_id='coater',
            specimen_ids=['witness_white'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'witness_white'}),
                SkillStep('open', {'device_id': 'coater'}),
                SkillStep('mount', {'object_id': 'witness_white', 'device_id': 'coater'}),
                SkillStep('close', {'device_id': 'coater'}),
                SkillStep('set_parameter', {'device_id': 'coater', 'key': 'speed_rpm', 'value': 3000}),
                SkillStep('set_parameter', {'device_id': 'coater', 'key': 'duration_s', 'value': 30}),
                SkillStep('press_button', {'device_id': 'coater', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'coater', 'duration_s': 2.0}),
                SkillStep('open', {'device_id': 'coater'}),
                SkillStep('unmount', {'object_id': 'witness_white', 'device_id': 'coater'}),
                SkillStep('close', {'device_id': 'coater'}),
                SkillStep('place', {'object_id': 'witness_white', 'station_id': 'ws_fab'}),
            ],
        ),
        OperationSpec(
            op_id='STAGE_2_FTIR_GOLD_BACKGROUND',
            title='Nicolet 6700 FTIR Gold Reference Background Calibration (400-4000 cm-1)',
            category='calibration_reference',
            station_id='ws_optical',
            device_id='ftir',
            specimen_ids=['gold_ref'],
            requires_ops=['STAGE_1_SPIN_COAT_EMITTER'],
            control_role='reference',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_optical'}),
                SkillStep('set_parameter', {'device_id': 'ftir', 'key': 'incidence_deg', 'value': 12}),
                SkillStep('open', {'device_id': 'ftir'}),
                SkillStep('pick', {'object_id': 'gold_ref'}),
                SkillStep('mount', {'object_id': 'gold_ref', 'device_id': 'ftir'}),
                SkillStep('close', {'device_id': 'ftir'}),
                SkillStep('press_button', {'device_id': 'ftir', 'button': 'BACKGROUND'}),
                SkillStep('wait_process', {'device_id': 'ftir', 'duration_s': 2.0}),
                SkillStep('open', {'device_id': 'ftir'}),
                SkillStep('unmount', {'object_id': 'gold_ref', 'device_id': 'ftir'}),
                SkillStep('close', {'device_id': 'ftir'}),
                SkillStep('place', {'object_id': 'gold_ref', 'station_id': 'ws_optical'}),
            ],
        ),
        OperationSpec(
            op_id='STAGE_3_FTIR_WHITE_WITNESS',
            title='FTIR Hemispherical IR Emissivity Measurement (White Emitter Witness)',
            category='characterization',
            station_id='ws_optical',
            device_id='ftir',
            specimen_ids=['witness_white'],
            requires_ops=['STAGE_2_FTIR_GOLD_BACKGROUND'],
            requires_background_of=['ftir'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'witness_white'}),
                SkillStep('navigate', {'station_id': 'ws_optical'}),
                SkillStep('open', {'device_id': 'ftir'}),
                SkillStep('mount', {'object_id': 'witness_white', 'device_id': 'ftir'}),
                SkillStep('close', {'device_id': 'ftir'}),
                SkillStep('press_button', {'device_id': 'ftir', 'button': 'SAMPLE'}),
                SkillStep('wait_process', {'device_id': 'ftir', 'duration_s': 2.0}),
                SkillStep('read_instrument', {'device_id': 'ftir'}),
                SkillStep('open', {'device_id': 'ftir'}),
                SkillStep('unmount', {'object_id': 'witness_white', 'device_id': 'ftir'}),
                SkillStep('close', {'device_id': 'ftir'}),
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('place', {'object_id': 'witness_white', 'station_id': 'ws_fab'}),
            ],
        ),
        OperationSpec(
            op_id='STAGE_4_FTIR_BLACK_CONTROL',
            title='FTIR Blackbody Absorber Control Validation (8-13 um Window)',
            category='control_comparison',
            station_id='ws_optical',
            device_id='ftir',
            specimen_ids=['witness_black'],
            requires_ops=['STAGE_3_FTIR_WHITE_WITNESS'],
            requires_background_of=['ftir'],
            control_role='control',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'witness_black'}),
                SkillStep('navigate', {'station_id': 'ws_optical'}),
                SkillStep('open', {'device_id': 'ftir'}),
                SkillStep('mount', {'object_id': 'witness_black', 'device_id': 'ftir'}),
                SkillStep('close', {'device_id': 'ftir'}),
                SkillStep('press_button', {'device_id': 'ftir', 'button': 'SAMPLE'}),
                SkillStep('wait_process', {'device_id': 'ftir', 'duration_s': 2.0}),
                SkillStep('read_instrument', {'device_id': 'ftir'}),
                SkillStep('open', {'device_id': 'ftir'}),
                SkillStep('unmount', {'object_id': 'witness_black', 'device_id': 'ftir'}),
                SkillStep('close', {'device_id': 'ftir'}),
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('place', {'object_id': 'witness_black', 'station_id': 'ws_fab'}),
            ],
        ),
        OperationSpec(
            op_id='STAGE_5_UVVIS_SOLAR_REFLECTANCE',
            title='Agilent Cary 5000 UV-Vis-NIR Solar Reflectance Calibration & Measurement (0.3-2.5 um)',
            category='characterization',
            station_id='ws_optical',
            device_id='uv_vis',
            specimen_ids=['gold_ref', 'witness_white'],
            requires_ops=['STAGE_4_FTIR_BLACK_CONTROL'],
            requires_calibration_of=['uv_vis'],
            requires_background_of=['uv_vis'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_optical'}),
                SkillStep('press_button', {'device_id': 'uv_vis', 'button': 'CAL'}),
                SkillStep('open', {'device_id': 'uv_vis'}),
                SkillStep('pick', {'object_id': 'gold_ref'}),
                SkillStep('mount', {'object_id': 'gold_ref', 'device_id': 'uv_vis'}),
                SkillStep('close', {'device_id': 'uv_vis'}),
                SkillStep('press_button', {'device_id': 'uv_vis', 'button': 'BASELINE'}),
                SkillStep('wait_process', {'device_id': 'uv_vis', 'duration_s': 1.5}),
                SkillStep('open', {'device_id': 'uv_vis'}),
                SkillStep('unmount', {'object_id': 'gold_ref', 'device_id': 'uv_vis'}),
                SkillStep('close', {'device_id': 'uv_vis'}),
                SkillStep('place', {'object_id': 'gold_ref', 'station_id': 'ws_optical'}),
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'witness_white'}),
                SkillStep('navigate', {'station_id': 'ws_optical'}),
                SkillStep('open', {'device_id': 'uv_vis'}),
                SkillStep('mount', {'object_id': 'witness_white', 'device_id': 'uv_vis'}),
                SkillStep('close', {'device_id': 'uv_vis'}),
                SkillStep('press_button', {'device_id': 'uv_vis', 'button': 'SAMPLE'}),
                SkillStep('wait_process', {'device_id': 'uv_vis', 'duration_s': 2.0}),
                SkillStep('read_instrument', {'device_id': 'uv_vis'}),
                SkillStep('open', {'device_id': 'uv_vis'}),
                SkillStep('unmount', {'object_id': 'witness_white', 'device_id': 'uv_vis'}),
                SkillStep('close', {'device_id': 'uv_vis'}),
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('place', {'object_id': 'witness_white', 'station_id': 'ws_fab'}),
            ],
        ),
        OperationSpec(
            op_id='STAGE_6_OUTDOOR_SKY_COOLING_DAQ',
            title='Directional Cooling Rig Sub-Ambient Thermal Logging & Closeout',
            category='characterization',
            station_id='ws_outdoor',
            device_id='outdoor_rig',
            specimen_ids=['emitter_module'],
            requires_ops=['STAGE_5_UVVIS_SOLAR_REFLECTANCE'],
            requires_calibration_of=['outdoor_rig'],
            is_closeout=True,
            skills=[
                SkillStep('navigate', {'station_id': 'ws_outdoor'}),
                SkillStep('press_button', {'device_id': 'outdoor_rig', 'button': 'CAL'}),
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('pick', {'object_id': 'emitter_module'}),
                SkillStep('navigate', {'station_id': 'ws_outdoor'}),
                SkillStep('mount', {'object_id': 'emitter_module', 'device_id': 'outdoor_rig'}),
                SkillStep('press_button', {'device_id': 'outdoor_rig', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'outdoor_rig', 'duration_s': 2.5}),
                SkillStep('read_instrument', {'device_id': 'outdoor_rig'}),
                SkillStep('unmount', {'object_id': 'emitter_module', 'device_id': 'outdoor_rig'}),
                SkillStep('navigate', {'station_id': 'ws_fab'}),
                SkillStep('place', {'object_id': 'emitter_module', 'station_id': 'ws_fab'}),
            ],
        ),
    ]

    all_ids = [o.op_id for o in operations]
    return PaperTaskSpec(
        paper_id='flagship_radiative_cooling_ftir',
        title='Flagship #1: Passive Directional Sub-Ambient Daytime Radiative Cooling (Full Optical + Thermal Protocol)',
        doi='10.1038/s41467-018-07293-9',
        domain='materials_energy',
        scope='flagship_gold',
        source_folder='tasks/directional_cooling_operations_v3',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=[
            BranchSpec('FULL_PROTOCOL', 'Complete 6-Stage Fabrication, FTIR, UV-Vis & Thermal Workflow', all_ids, ['reference', 'control']),
            BranchSpec('FTIR_CYCLE_ONLY', 'FTIR Gold Background + White Emitter + Black Control', all_ids[1:4], ['reference', 'control']),
        ],
        contract=ContractSpec(required_operation_ids=all_ids, required_controls=['reference', 'control']),
        metadata={'tier': 'flagship_gold', 'journal': 'Nature Communications', 'year': 2018},
    )


def compile_flagship_microplate_ligand_assay() -> PaperTaskSpec:
    """Flagship #2: Wet-Lab Automated 96-Well Fluorescence Ligand Assay with Real Liquid Handling & Contamination Guards.

    Uses authentic `change_tip`, `aspirate`, and `dispense` volumetric skills tracking per-vessel uL compositions
    and enforcing sterile tip changes between PBS buffer and fluorescent test ligand!
    """
    stations = ['ws_liquid', 'ws_culture', 'ws_readout']
    device_types = {
        'pipetting_deck': 'pipetting_station',
        'reagent_rack': 'fume_hood_reactor',
        'centrifuge': 'centrifuge',
        'incubator': 'incubator',
        'plate_reader': 'plate_reader',
    }
    device_stations = {
        'pipetting_deck': 'ws_liquid',
        'reagent_rack': 'ws_liquid',
        'centrifuge': 'ws_culture',
        'incubator': 'ws_culture',
        'plate_reader': 'ws_readout',
    }
    specimens = [
        SpecimenSpec('buffer_vial', 'PBS Assay Buffer Stock Vial (1000 uL)', 'conical_vial', 'ws_liquid', 'reagent_rack',
                     mass_kg=0.032, size_m=(0.028, 0.028, 0.075), color_rgba=(0.76, 0.88, 0.96, 0.85)),
        SpecimenSpec('ligand_vial', 'Fluorescent Test Ligand Stock Vial (500 uL)', 'conical_vial', 'ws_liquid', 'reagent_rack',
                     mass_kg=0.030, size_m=(0.028, 0.028, 0.075), color_rgba=(0.92, 0.46, 0.22, 0.88)),
        SpecimenSpec('blank_ctrl_plate', '96-Well Blank Buffer Control Microplate', 'microplate_96', 'ws_liquid', 'pipetting_deck',
                     mass_kg=0.055, size_m=(0.128, 0.085, 0.016), color_rgba=(0.90, 0.94, 0.98, 0.92), is_reference=True, is_control=True),
        SpecimenSpec('assay_plate_p01', '96-Well Experimental Ligand Assay Plate P01', 'microplate_96', 'ws_liquid', 'pipetting_deck',
                     mass_kg=0.055, size_m=(0.128, 0.085, 0.016), color_rgba=(0.94, 0.96, 1.00, 0.92)),
    ]
    tools = [
        ToolSpec('micropipette', 'Variable-Volume Precision Micropipette (10-1000 uL)', 'micropipette', 'ws_liquid',
                 mass_kg=0.085, size_m=(0.028, 0.165, 0.024)),
    ]

    operations = [
        OperationSpec(
            op_id='OP_01_DISPENSE_PBS_BUFFER',
            title='Load Sterile Tip & Dispense 100 uL PBS Buffer into Blank Control & Assay Microplates',
            category='sample_prep',
            station_id='ws_liquid',
            device_id='pipetting_deck',
            specimen_ids=['buffer_vial', 'blank_ctrl_plate', 'assay_plate_p01'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('change_tip', {'device_id': 'pipetting_deck'}),
                SkillStep('aspirate', {'source_id': 'buffer_vial', 'volume_ul': 200.0, 'reagent': 'pbs_buffer'}),
                SkillStep('dispense', {'target_id': 'blank_ctrl_plate', 'volume_ul': 100.0}),
                SkillStep('dispense', {'target_id': 'assay_plate_p01', 'volume_ul': 100.0}),
                SkillStep('change_tip', {'device_id': 'pipetting_deck'}),
            ],
        ),
        OperationSpec(
            op_id='OP_02_DOSE_FLUORESCENT_LIGAND',
            title='With Fresh Sterile Tip, Dose 50 uL Fluorescent Ligand Strictly into Assay Plate P01',
            category='sample_prep',
            station_id='ws_liquid',
            device_id='pipetting_deck',
            specimen_ids=['ligand_vial', 'assay_plate_p01'],
            requires_ops=['OP_01_DISPENSE_PBS_BUFFER'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('aspirate', {'source_id': 'ligand_vial', 'volume_ul': 50.0, 'reagent': 'fluorescent_ligand'}),
                SkillStep('dispense', {'target_id': 'assay_plate_p01', 'volume_ul': 50.0}),
                SkillStep('change_tip', {'device_id': 'pipetting_deck'}),
            ],
        ),
        OperationSpec(
            op_id='OP_03_CENTRIFUGE_DEGAS',
            title='Brief Microplate Centrifugation (1200 rpm, 60 s) to Settle Meniscus & Eliminate Bubbles',
            category='fabrication_treatment',
            station_id='ws_culture',
            device_id='centrifuge',
            specimen_ids=['assay_plate_p01'],
            requires_ops=['OP_02_DOSE_FLUORESCENT_LIGAND'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('pick', {'object_id': 'assay_plate_p01'}),
                SkillStep('navigate', {'station_id': 'ws_culture'}),
                SkillStep('open', {'device_id': 'centrifuge'}),
                SkillStep('mount', {'object_id': 'assay_plate_p01', 'device_id': 'centrifuge'}),
                SkillStep('close', {'device_id': 'centrifuge'}),
                SkillStep('set_parameter', {'device_id': 'centrifuge', 'key': 'speed_rpm', 'value': 1200}),
                SkillStep('press_button', {'device_id': 'centrifuge', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'centrifuge', 'duration_s': 2.0}),
                SkillStep('open', {'device_id': 'centrifuge'}),
                SkillStep('unmount', {'object_id': 'assay_plate_p01', 'device_id': 'centrifuge'}),
                SkillStep('close', {'device_id': 'centrifuge'}),
            ],
        ),
        OperationSpec(
            op_id='OP_04_CO2_INCUBATION_37C',
            title='Incubate Dosed Assay Plate at 37.0 C, 5% CO2 for Ligand-Receptor Binding',
            category='fabrication_treatment',
            station_id='ws_culture',
            device_id='incubator',
            specimen_ids=['assay_plate_p01'],
            requires_ops=['OP_03_CENTRIFUGE_DEGAS'],
            skills=[
                SkillStep('open', {'device_id': 'incubator'}),
                SkillStep('mount', {'object_id': 'assay_plate_p01', 'device_id': 'incubator'}),
                SkillStep('close', {'device_id': 'incubator'}),
                SkillStep('set_parameter', {'device_id': 'incubator', 'key': 'temperature_c', 'value': 37.0}),
                SkillStep('set_parameter', {'device_id': 'incubator', 'key': 'co2_pct', 'value': 5.0}),
                SkillStep('press_button', {'device_id': 'incubator', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'incubator', 'duration_s': 2.5}),
                SkillStep('open', {'device_id': 'incubator'}),
                SkillStep('unmount', {'object_id': 'assay_plate_p01', 'device_id': 'incubator'}),
                SkillStep('close', {'device_id': 'incubator'}),
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('place', {'object_id': 'assay_plate_p01', 'station_id': 'ws_liquid'}),
            ],
        ),
        OperationSpec(
            op_id='OP_05_PLATE_READER_BLANK_BASELINE',
            title='Fluorescence Plate Reader Blank Buffer Baseline (Ex 485 nm / Em 535 nm)',
            category='calibration_reference',
            station_id='ws_readout',
            device_id='plate_reader',
            specimen_ids=['blank_ctrl_plate'],
            requires_ops=['OP_04_CO2_INCUBATION_37C'],
            control_role='reference',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('pick', {'object_id': 'blank_ctrl_plate'}),
                SkillStep('navigate', {'station_id': 'ws_readout'}),
                SkillStep('set_parameter', {'device_id': 'plate_reader', 'key': 'ex_nm', 'value': 485}),
                SkillStep('set_parameter', {'device_id': 'plate_reader', 'key': 'em_nm', 'value': 535}),
                SkillStep('open', {'device_id': 'plate_reader'}),
                SkillStep('mount', {'object_id': 'blank_ctrl_plate', 'device_id': 'plate_reader'}),
                SkillStep('close', {'device_id': 'plate_reader'}),
                SkillStep('press_button', {'device_id': 'plate_reader', 'button': 'BASELINE'}),
                SkillStep('wait_process', {'device_id': 'plate_reader', 'duration_s': 1.5}),
                SkillStep('open', {'device_id': 'plate_reader'}),
                SkillStep('unmount', {'object_id': 'blank_ctrl_plate', 'device_id': 'plate_reader'}),
                SkillStep('close', {'device_id': 'plate_reader'}),
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('place', {'object_id': 'blank_ctrl_plate', 'station_id': 'ws_liquid'}),
            ],
        ),
        OperationSpec(
            op_id='OP_06_FLUORESCENCE_ASSAY_READOUT',
            title='Acquire Incubated Assay Plate P01 Fluorescence Readout & Archive Closeout',
            category='characterization',
            station_id='ws_readout',
            device_id='plate_reader',
            specimen_ids=['assay_plate_p01'],
            requires_ops=['OP_05_PLATE_READER_BLANK_BASELINE'],
            requires_background_of=['plate_reader'],
            is_closeout=True,
            skills=[
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('pick', {'object_id': 'assay_plate_p01'}),
                SkillStep('navigate', {'station_id': 'ws_readout'}),
                SkillStep('open', {'device_id': 'plate_reader'}),
                SkillStep('mount', {'object_id': 'assay_plate_p01', 'device_id': 'plate_reader'}),
                SkillStep('close', {'device_id': 'plate_reader'}),
                SkillStep('press_button', {'device_id': 'plate_reader', 'button': 'ACQUIRE'}),
                SkillStep('wait_process', {'device_id': 'plate_reader', 'duration_s': 2.0}),
                SkillStep('read_instrument', {'device_id': 'plate_reader'}),
                SkillStep('open', {'device_id': 'plate_reader'}),
                SkillStep('unmount', {'object_id': 'assay_plate_p01', 'device_id': 'plate_reader'}),
                SkillStep('close', {'device_id': 'plate_reader'}),
                SkillStep('navigate', {'station_id': 'ws_liquid'}),
                SkillStep('place', {'object_id': 'assay_plate_p01', 'station_id': 'ws_liquid'}),
            ],
        ),
    ]

    all_ids = [o.op_id for o in operations]
    return PaperTaskSpec(
        paper_id='flagship_microplate_ligand_assay',
        title='Flagship #2: Automated 96-Well Volumetric Pipetting, Centrifugation, CO2 Incubation & Fluorescence Assay',
        doi='10.1038/s41598-023-47455-4',
        domain='biology_assays',
        scope='flagship_gold',
        source_folder='sciencegym/schema/flagship_tasks.py',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=[
            BranchSpec('FULL_ASSAY', 'Complete 6-Stage Wet-Lab Liquid Handling, Culture & Fluorescence Readout', all_ids, ['reference']),
            BranchSpec('LIQUID_HANDLING_ONLY', 'Volumetric Buffer + Ligand Pipetting with Sterile Tip Guard', all_ids[:2], []),
        ],
        contract=ContractSpec(required_operation_ids=all_ids, required_controls=['reference']),
        metadata={
            'tier': 'flagship_gold',
            'journal': 'Nature Portfolio Wet-Lab Benchmark',
            'initial_liquids_ul': {
                'buffer_vial': {'pbs_buffer': 1000.0},
                'ligand_vial': {'fluorescent_ligand': 500.0},
                'blank_ctrl_plate': {},
                'assay_plate_p01': {},
            },
        },
    )


def compile_flagship_origami_mechanical_testing() -> PaperTaskSpec:
    """Flagship #3: Lockable Origami Metamaterial Calibration, Laser Scoring, Dual-Mode Compression & Optical Inspection.

    Uses real Blender CAD Instron Compression Fixture, Laser Cutter Bay, Analytical Balance, and Optical Metrology Column.
    """
    stations = ['ws_prep_fab', 'ws_mechanics', 'ws_metrology']
    device_types = {
        'balance': 'analytical_balance',
        'laser_cutter': 'fabrication_station',
        'instron_frame': 'tensile_tester',
        'optical_rig': 'optical_microscope',
    }
    device_stations = {
        'balance': 'ws_prep_fab',
        'laser_cutter': 'ws_prep_fab',
        'instron_frame': 'ws_mechanics',
        'optical_rig': 'ws_metrology',
    }
    specimens = [
        SpecimenSpec('cal_weight_500g', '500 g Brass Mass & Load-Cell Calibration Standard', 'gold_reference', 'ws_prep_fab', 'balance',
                     mass_kg=0.50, size_m=(0.042, 0.042, 0.052), color_rgba=(0.82, 0.66, 0.24, 1.0), is_reference=True),
        SpecimenSpec('origami_locked', 'Lockable Origami Unit Cell (Locked Configuration)', 'coupon_plate', 'ws_prep_fab', 'laser_cutter',
                     mass_kg=0.045, size_m=(0.068, 0.068, 0.036), color_rgba=(0.90, 0.85, 0.76, 1.0)),
        SpecimenSpec('origami_unlocked_ctrl', 'Identical Origami Unit Cell (Unlocked Control)', 'coupon_plate', 'ws_prep_fab', 'laser_cutter',
                     mass_kg=0.045, size_m=(0.068, 0.068, 0.036), color_rgba=(0.56, 0.72, 0.76, 1.0), is_control=True),
    ]
    tools = [
        ToolSpec('tweezers', 'Precision Alignment Tweezers', 'tweezers', 'ws_prep_fab', mass_kg=0.04, size_m=(0.02, 0.14, 0.015)),
    ]

    operations = [
        OperationSpec(
            op_id='OP_01_MASS_CALIBRATION_AND_WEIGH',
            title='Tare Analytical Balance with 500 g Standard & Weigh Origami Test Cell',
            category='calibration_reference',
            station_id='ws_prep_fab',
            device_id='balance',
            specimen_ids=['cal_weight_500g', 'origami_locked'],
            control_role='reference',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('press_button', {'device_id': 'balance', 'button': 'TARE'}),
                SkillStep('pick', {'object_id': 'origami_locked'}),
                SkillStep('open', {'device_id': 'balance'}),
                SkillStep('mount', {'object_id': 'origami_locked', 'device_id': 'balance'}),
                SkillStep('close', {'device_id': 'balance'}),
                SkillStep('press_button', {'device_id': 'balance', 'button': 'ACQUIRE'}),
                SkillStep('wait_process', {'device_id': 'balance', 'duration_s': 1.2}),
                SkillStep('read_instrument', {'device_id': 'balance'}),
                SkillStep('open', {'device_id': 'balance'}),
                SkillStep('unmount', {'object_id': 'origami_locked', 'device_id': 'balance'}),
                SkillStep('close', {'device_id': 'balance'}),
            ],
        ),
        OperationSpec(
            op_id='OP_02_LASER_CREASE_SCORING',
            title='Laser-Score Lockable Crease Pattern (18 W, 45 mm/s)',
            category='fabrication_treatment',
            station_id='ws_prep_fab',
            device_id='laser_cutter',
            specimen_ids=['origami_locked'],
            requires_ops=['OP_01_MASS_CALIBRATION_AND_WEIGH'],
            skills=[
                SkillStep('open', {'device_id': 'laser_cutter'}),
                SkillStep('mount', {'object_id': 'origami_locked', 'device_id': 'laser_cutter'}),
                SkillStep('close', {'device_id': 'laser_cutter'}),
                SkillStep('set_parameter', {'device_id': 'laser_cutter', 'key': 'power_w', 'value': 18}),
                SkillStep('set_parameter', {'device_id': 'laser_cutter', 'key': 'speed_mms', 'value': 45}),
                SkillStep('press_button', {'device_id': 'laser_cutter', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'laser_cutter', 'duration_s': 2.0}),
                SkillStep('open', {'device_id': 'laser_cutter'}),
                SkillStep('unmount', {'object_id': 'origami_locked', 'device_id': 'laser_cutter'}),
                SkillStep('close', {'device_id': 'laser_cutter'}),
                SkillStep('place', {'object_id': 'origami_locked', 'station_id': 'ws_prep_fab'}),
            ],
        ),
        OperationSpec(
            op_id='OP_03_INSTRON_LOADCELL_ZERO',
            title='Zero Instron Compression Load Cell with 500 g Reference Mass',
            category='calibration_reference',
            station_id='ws_mechanics',
            device_id='instron_frame',
            specimen_ids=['cal_weight_500g'],
            requires_ops=['OP_02_LASER_CREASE_SCORING'],
            control_role='reference',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('pick', {'object_id': 'cal_weight_500g'}),
                SkillStep('navigate', {'station_id': 'ws_mechanics'}),
                SkillStep('mount', {'object_id': 'cal_weight_500g', 'device_id': 'instron_frame'}),
                SkillStep('press_button', {'device_id': 'instron_frame', 'button': 'ZERO'}),
                SkillStep('wait_process', {'device_id': 'instron_frame', 'duration_s': 1.0}),
                SkillStep('unmount', {'object_id': 'cal_weight_500g', 'device_id': 'instron_frame'}),
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('place', {'object_id': 'cal_weight_500g', 'station_id': 'ws_prep_fab'}),
            ],
        ),
        OperationSpec(
            op_id='OP_04_COMPRESS_LOCKED_CELL',
            title='Quasi-Static Cyclic Compression of Locked Origami Cell (2 mm/min, 15 mm Stroke)',
            category='characterization',
            station_id='ws_mechanics',
            device_id='instron_frame',
            specimen_ids=['origami_locked'],
            requires_ops=['OP_03_INSTRON_LOADCELL_ZERO'],
            requires_calibration_of=['instron_frame'],
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('pick', {'object_id': 'origami_locked'}),
                SkillStep('navigate', {'station_id': 'ws_mechanics'}),
                SkillStep('mount', {'object_id': 'origami_locked', 'device_id': 'instron_frame'}),
                SkillStep('set_parameter', {'device_id': 'instron_frame', 'key': 'strain_rate_mm_min', 'value': 2.0}),
                SkillStep('set_parameter', {'device_id': 'instron_frame', 'key': 'max_disp_mm', 'value': 15.0}),
                SkillStep('press_button', {'device_id': 'instron_frame', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'instron_frame', 'duration_s': 2.5}),
                SkillStep('read_instrument', {'device_id': 'instron_frame'}),
                SkillStep('unmount', {'object_id': 'origami_locked', 'device_id': 'instron_frame'}),
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('place', {'object_id': 'origami_locked', 'station_id': 'ws_prep_fab'}),
            ],
        ),
        OperationSpec(
            op_id='OP_05_COMPRESS_UNLOCKED_CONTROL',
            title='Baseline Compression Cycle on Unlocked Origami Control Cell (Lock-Ratio Verification)',
            category='control_comparison',
            station_id='ws_mechanics',
            device_id='instron_frame',
            specimen_ids=['origami_unlocked_ctrl'],
            requires_ops=['OP_04_COMPRESS_LOCKED_CELL'],
            requires_calibration_of=['instron_frame'],
            control_role='control',
            skills=[
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('pick', {'object_id': 'origami_unlocked_ctrl'}),
                SkillStep('navigate', {'station_id': 'ws_mechanics'}),
                SkillStep('mount', {'object_id': 'origami_unlocked_ctrl', 'device_id': 'instron_frame'}),
                SkillStep('press_button', {'device_id': 'instron_frame', 'button': 'START'}),
                SkillStep('wait_process', {'device_id': 'instron_frame', 'duration_s': 2.0}),
                SkillStep('read_instrument', {'device_id': 'instron_frame'}),
                SkillStep('unmount', {'object_id': 'origami_unlocked_ctrl', 'device_id': 'instron_frame'}),
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('place', {'object_id': 'origami_unlocked_ctrl', 'station_id': 'ws_prep_fab'}),
            ],
        ),
        OperationSpec(
            op_id='OP_06_OPTICAL_CREASE_INSPECTION',
            title='Post-Loading Optical Crease Integrity Imaging & Closeout',
            category='characterization',
            station_id='ws_metrology',
            device_id='optical_rig',
            specimen_ids=['origami_locked'],
            requires_ops=['OP_05_COMPRESS_UNLOCKED_CONTROL'],
            requires_calibration_of=['optical_rig'],
            is_closeout=True,
            skills=[
                SkillStep('navigate', {'station_id': 'ws_metrology'}),
                SkillStep('press_button', {'device_id': 'optical_rig', 'button': 'ALIGN'}),
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('pick', {'object_id': 'origami_locked'}),
                SkillStep('navigate', {'station_id': 'ws_metrology'}),
                SkillStep('mount', {'object_id': 'origami_locked', 'device_id': 'optical_rig'}),
                SkillStep('press_button', {'device_id': 'optical_rig', 'button': 'CAPTURE'}),
                SkillStep('wait_process', {'device_id': 'optical_rig', 'duration_s': 1.5}),
                SkillStep('read_instrument', {'device_id': 'optical_rig'}),
                SkillStep('unmount', {'object_id': 'origami_locked', 'device_id': 'optical_rig'}),
                SkillStep('navigate', {'station_id': 'ws_prep_fab'}),
                SkillStep('place', {'object_id': 'origami_locked', 'station_id': 'ws_prep_fab'}),
            ],
        ),
    ]

    all_ids = [o.op_id for o in operations]
    return PaperTaskSpec(
        paper_id='flagship_origami_mechanical_testing',
        title='Flagship #3: Lockable Origami Metamaterial Mass Metrology, Laser Scoring & Dual-Mode Compression',
        doi='10.1038/s41586-021-03698-7',
        domain='mechanical_metamaterials',
        scope='flagship_gold',
        source_folder='tasks/lockable_origami_operations_v2',
        stations=stations,
        device_types=device_types,
        device_stations=device_stations,
        specimens=specimens,
        tools=tools,
        operations=operations,
        branches=[
            BranchSpec('FULL_METROLOGY', 'Complete 6-Stage Balance, Laser, Instron Dual-Mode & Optical Inspection', all_ids, ['reference', 'control']),
            BranchSpec('INSTRON_DUAL_MODE', 'Load-Cell Calibration + Locked vs Unlocked Compression Comparison', all_ids[2:5], ['reference', 'control']),
        ],
        contract=ContractSpec(required_operation_ids=all_ids, required_controls=['reference', 'control']),
        metadata={'tier': 'flagship_gold', 'journal': 'Nature', 'year': 2021},
    )


def compile_flagship_task(paper_id: str) -> PaperTaskSpec:
    if paper_id == 'flagship_radiative_cooling_ftir':
        return compile_flagship_radiative_cooling_ftir()
    if paper_id == 'flagship_microplate_ligand_assay':
        return compile_flagship_microplate_ligand_assay()
    if paper_id == 'flagship_origami_mechanical_testing':
        return compile_flagship_origami_mechanical_testing()
    raise KeyError(f'Unknown flagship task: {paper_id!r}')
