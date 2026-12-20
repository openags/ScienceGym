# Rebuild the instrument gallery

Each row links a Blender builder and its source references. The models represent instrument exteriors and robot-facing interfaces. Local geometry such as hinge positions and clearances may be estimated from photographs. The gallery does not establish dynamic performance for every instrument.

Run one builder from the repository root with Blender 5.3 on your command path.

```sh
blender --background --factory-startup --python-exit-code 1 --python assets/ika_rct_hotplate_v1/build_asset.py
```

By default, the builder writes to `ScienceGym_hub/asset_builds` beside the repository. Set `SCIENCEGYM_ASSET_BUILD_ROOT` to an absolute directory to change that location. Look under the instrument folder for `geometry/` and `evidence/`. The Agilent 5900 and Bruker ESR5000 builders place their mesh contracts directly under `lab_meshes_extracted/` in the build root.

Six builders also export MuJoCo operation models under their `lab_meshes_extracted/` directories. External contact drives the moving parts and supports placed objects. Equipment research files distinguish manufacturer dimensions from estimated travel, spring, friction and counterbalance parameters.

| Operation model | Mechanical interfaces |
| --- | --- |
| IKA RCT basic | Two independently rotating, pressable knobs with spring return |
| Eppendorf 5425 R | Passive safety lid and opposed tube holders; rotor lid removed |
| METTLER TOLEDO XPR205 | Three sliding chamber windows and a load-bearing SmartGrid pan |
| BINDER VD 23 | Hinged door, rotary handle and load-bearing shelf; unlocked configuration |
| Laurell WS-650 | Passive lid and sample chuck; front-loading access without suction |
| Harrick PDC-32G-2 | Graspable hinged door and removable Pyrex sample tray |

These interfaces have contact-driven component checks. Complete robot operation, powered processes, locks and metrology require further implementation.

| Instrument | Blender script | Sources and dimensions |
| --- | --- | --- |
| IKA RCT basic Safety Control | [Builder](../assets/ika_rct_hotplate_v1/build_asset.py) | [Equipment research](../assets/ika_rct_hotplate_v1/equipment_research.json) |
| Eppendorf Centrifuge 5425 R | [Builder](../assets/eppendorf5425r_centrifuge_v1/build_asset.py) | [Equipment research](../assets/eppendorf5425r_centrifuge_v1/equipment_research.json) |
| Keithley 2450 SourceMeter SMU | [Builder](../assets/keithley_2450_smu_v1/build_asset.py) | [Equipment research](../assets/keithley_2450_smu_v1/equipment_research.json) |
| Formlabs Form 4 | [Builder](../assets/formlabs_form4_fab_v1/build_asset.py) | [Equipment research](../assets/formlabs_form4_fab_v1/equipment_research.json) |
| Mettler Toledo XPR205 | [Builder](../assets/xpr205_balance_v1/build_asset.py) | [Equipment research](../assets/xpr205_balance_v1/equipment_research.json) |
| Opentrons OT-2 | [Builder](../assets/opentrons_ot2_pipettor_v1/build_asset.py) | [Equipment research](../assets/opentrons_ot2_pipettor_v1/equipment_research.json) |
| BioTek Synergy H1 | [Builder](../assets/synergy_h1_platereader_v1/build_asset.py) | [Equipment research](../assets/synergy_h1_platereader_v1/equipment_research.json) |
| Agilent 5900 ICP-OES with SPS 4 autosampler | [Builder](../assets/agilent_5900_icpoes_v1/build_asset.py) | [Equipment research](../assets/agilent_5900_icpoes_v1/equipment_research.json) |
| Bruker Magnettech ESR5000 | [Builder](../assets/bruker_esr5000_epr_v1/build_asset.py) | [Equipment research](../assets/bruker_esr5000_epr_v1/equipment_research.json) |
| Magritek Spinsolve 80 Carbon | [Builder](../assets/spinsolve80_nmr_v1/build_asset.py) | [Equipment research](../assets/spinsolve80_nmr_v1/equipment_research.json) |
| Renishaw inVia Qontor | [Builder](../assets/renishaw_invia_raman_v1/build_asset.py) | [Equipment research](../assets/renishaw_invia_raman_v1/equipment_research.json) |
| Agilent Cary 5000 UV-Vis-NIR Spectrophotometer | [Builder](../assets/cary5000_uvvis_v1/build_asset.py) | [Equipment research](../assets/cary5000_uvvis_v1/equipment_research.json) |
| Rigaku MiniFlex600 (sixth generation) | [Builder](../assets/miniflex600_xrd_v1/build_asset.py) | [Equipment research](../assets/miniflex600_xrd_v1/equipment_research.json) |
| Thermo Scientific K-Alpha | [Builder](../assets/thermo_k_alpha_xps_v1/build_thermo_k_alpha_xps.py) | [Equipment research](../assets/thermo_k_alpha_xps_v1/equipment_research.json) |
| Thermo Scientific Phenom ProX G6 Desktop SEM | [Builder](../assets/thermo_phenom_prox_sem_v1/build_asset.py) | [Equipment research](../assets/thermo_phenom_prox_sem_v1/equipment_research.json) |
| Thermo Scientific Talos F200X G2 | [Builder](../assets/fei_talos_f200x_tem_v1/build_asset.py) | [Equipment research](../assets/fei_talos_f200x_tem_v1/equipment_research.json) |
| ZEISS LSM 900 on Axio Observer 7 | [Builder](../assets/zeiss_lsm900_confocal_v1/build_asset.py) | [Equipment research](../assets/zeiss_lsm900_confocal_v1/equipment_research.json) |
| J.A. Woollam M-2000XI medium auto-angle base | [Builder](../assets/woollam_m2000_ellipsometer_v1/build_asset.py) | [Equipment research](../assets/woollam_m2000_ellipsometer_v1/equipment_research.json) |
| DataPhysics OCA 35 with E-MD/6 | [Builder](../assets/dataphysics_oca35_goniometer_v1/build_asset.py) | [Equipment research](../assets/dataphysics_oca35_goniometer_v1/equipment_research.json) |
| Bruker DektakXT enclosed, automated XY stage | [Builder](../assets/bruker_dektakxt_profilometer_v1/build_asset.py) | [Equipment research](../assets/bruker_dektakxt_profilometer_v1/equipment_research.json) |
| Malvern Panalytical Zetasizer Ultra | [Builder](../assets/malvern_zetasizer_ultra_v1/build_asset.py) | [Equipment research](../assets/malvern_zetasizer_ultra_v1/equipment_research.json) |
| Agilent 1260 Infinity II LC | [Builder](../assets/agilent_1260_hplc_v1/build_asset.py) | [Equipment research](../assets/agilent_1260_hplc_v1/equipment_research.json) |
| Agilent 6470B Triple Quadrupole LC/MS with AJS | [Builder](../assets/agilent_6470_lcms_v1/build_asset.py) | [Equipment research](../assets/agilent_6470_lcms_v1/equipment_research.json) |
| Agilent 7900 ICP-MS G8403A | [Builder](../assets/agilent_7900_icpms_v1/build_asset.py) | [Equipment research](../assets/agilent_7900_icpms_v1/equipment_research.json) |
| Agilent 8890 GC and 5977C MSD, optional G4513A | [Builder](../assets/agilent_8890_5977c_gcms_v1/build_asset.py) | [Equipment research](../assets/agilent_8890_5977c_gcms_v1/equipment_research.json) |
| TA Instruments Discovery DSC 2500 | [Builder](../assets/ta_discovery_dsc2500_v1/build_asset.py) | [Equipment research](../assets/ta_discovery_dsc2500_v1/equipment_research.json) |
| TA Instruments Discovery TGA 5500 | [Builder](../assets/ta_discovery_tga5500_v1/build_asset.py) | [Equipment research](../assets/ta_discovery_tga5500_v1/equipment_research.json) |
| Micromeritics ASAP 2020 Plus Physisorption | [Builder](../assets/micromeritics_asap2020_bet_v1/build_asset.py) | [Equipment research](../assets/micromeritics_asap2020_bet_v1/equipment_research.json) |
| Laurell WS-650Mz-23NPPB | [Builder](../assets/laurell_ws650_spincoater_v1/build_asset.py) | [Equipment research](../assets/laurell_ws650_spincoater_v1/equipment_research.json) |
| MTI MSK-AFA-III top heater | [Builder](../assets/mti_afa3_blade_coater_v1/build_asset.py) | [Equipment research](../assets/mti_afa3_blade_coater_v1/equipment_research.json) |
| Quorum Q150T ES Plus | [Builder](../assets/quorum_q150t_sputter_evaporator_v1/build_asset.py) | [Equipment research](../assets/quorum_q150t_sputter_evaporator_v1/equipment_research.json) |
| Angstrom Engineering Nexdep Series | [Builder](../assets/angstrom_thermal_evaporator_v1/build_asset.py) | [Equipment research](../assets/angstrom_thermal_evaporator_v1/equipment_research.json) |
| Veeco Savannah G2 S200 | [Builder](../assets/veeco_savannah_ald_v1/build_asset.py) | [Equipment research](../assets/veeco_savannah_ald_v1/equipment_research.json) |
| Harrick Plasma PDC-32G-2 (230 V) | [Builder](../assets/harrick_pdc32g_plasma_v1/build_asset.py) | [Equipment research](../assets/harrick_pdc32g_plasma_v1/equipment_research.json) |
| Ossila L2002A3 | [Builder](../assets/ossila_uvo_cleaner_v1/build_asset.py) | [Equipment research](../assets/ossila_uvo_cleaner_v1/equipment_research.json) |
| Memmert UF55 | [Builder](../assets/memmert_uf55_drying_oven_v1/build_asset.py) | [Equipment research](../assets/memmert_uf55_drying_oven_v1/equipment_research.json) |
| Binder VD 23 | [Builder](../assets/binder_vd23_oven_v1/build_asset.py) | [Equipment research](../assets/binder_vd23_oven_v1/equipment_research.json) |
| Thermo Scientific Lindberg/Blue M Mini-Mite TF55035A-1 | [Builder](../assets/lindberg_tubefurnace_v1/build_asset.py) | [Equipment research](../assets/lindberg_tubefurnace_v1/equipment_research.json) |
| Montana Instruments Cryostation s50 (4106-5000-00) | [Builder](../assets/montana_cryostation_s50_v1/build_asset.py) | [Equipment research](../assets/montana_cryostation_s50_v1/equipment_research.json) |
| Thermo Scientific HERACELL 150i | [Builder](../assets/heracell150i_incubator_v1/build_asset.py) | [Equipment research](../assets/heracell150i_incubator_v1/equipment_research.json) |
| Branson CPX2800H Ultrasonic Cleaner | [Builder](../assets/branson_cpx2800h_cleaning_bath_v1/build_asset.py) | [Equipment research](../assets/branson_cpx2800h_cleaning_bath_v1/equipment_research.json) |
| BÜCHI Rotavapor R-300 V with B-305 | [Builder](../assets/buchi_rotavapor_r300_v1/build_asset.py) | [Equipment research](../assets/buchi_rotavapor_r300_v1/equipment_research.json) |
| MBRAUN UNIlab pro sp 1250 | [Builder](../assets/mbraun_unilab_glovebox_v1/build_asset.py) | [Equipment research](../assets/mbraun_unilab_glovebox_v1/equipment_research.json) |
| Labconco Protector XStream 110410000 | [Builder](../assets/labconco_xstream_fumehood_v1/build_asset.py) | [Equipment research](../assets/labconco_xstream_fumehood_v1/equipment_research.json) |
| METTLER TOLEDO SevenCompact S220 | [Builder](../assets/mettler_s220_ph_meter_v1/build_asset.py) | [Equipment research](../assets/mettler_s220_ph_meter_v1/equipment_research.json) |
| DELO DELOLUX 20 A1 | [Builder](../assets/delolux20_uv_curing_v1/build_asset.py) | [Equipment research](../assets/delolux20_uv_curing_v1/equipment_research.json) |
| Trotec SpeedMarker 300 fiber 8037 | [Builder](../assets/benchtop_fiber_laser_scriber_v1/build_asset.py) | [Equipment research](../assets/benchtop_fiber_laser_scriber_v1/equipment_research.json) |
| Enli Technology QE-R | [Builder](../assets/enlitech_qer_eqe_v1/build_asset.py) | [Equipment research](../assets/enlitech_qer_eqe_v1/equipment_research.json) |
| Newport Oriel Sol3A 94023A | [Builder](../assets/oriel_sol3a_solar_simulator_v1/build_asset.py) | [Equipment research](../assets/oriel_sol3a_solar_simulator_v1/equipment_research.json) |
