"""Bind declared FTIR initial conditions to inspected scene evidence.

This is a simulation preflight, not an electrical or licensed-OMNIC test.
Physical specimen installation remains the independent mount audit's job.
"""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

import mujoco

from device_contact_scope import sha
from ftir_mount_audit import NativeMountAudit
from ftir_process import FTIRProcedureAudit
from ftir_process_adapter import NativeInstrumentAdapter, Setup

HERE=Path(__file__).resolve().parent
MODULES=[Path(__file__).name,'ftir_process.py','ftir_process_adapter.py','ftir_mount_audit.py']
SOURCE_BYTES={name:(HERE/name).read_bytes() for name in MODULES}
CONFIGURATION='MIR_DLaTGS_IntegratIR_substitution_v1'


def load_setup(scene,preflight):
    """Load only a completed, model-bound preflight; no permissive default."""
    scene,preflight=Path(scene),Path(preflight)
    record=json.loads((preflight/'review.json').read_text())
    if not record.get('passed_prepared_initial_conditions') or not all(record['checks'].values()):
        raise ValueError('Prepared FTIR initial conditions did not pass inspection')
    for name in ['world.xml','initial_state.json','prepared_station.json']:
        if sha(scene/name)!=record['scene_sha256'][name]:raise ValueError('Prepared scene changed: '+name)
    for name,digest in record['source_sha256'].items():
        if sha(preflight/name)!=digest:raise ValueError('Prepared software snapshot changed: '+name)
    for name in ['ftir_process.py','ftir_process_adapter.py','ftir_mount_audit.py']:
        if sha(HERE/name)!=record['source_sha256'][name]:raise ValueError('Runtime process implementation changed: '+name)
    for name,digest in record['evidence_sha256'].items():
        if sha(preflight/name)!=digest:raise ValueError('Preparation evidence changed: '+name)
    setup=Setup(**record['setup'])
    if setup!=Setup(True,True,True,'SAMPLE',CONFIGURATION):
        raise ValueError('Preparation does not match the frozen substitution setup')
    return setup


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['scene','geometry_review','standing_review','output']:p.add_argument(name,type=Path)
    a=p.parse_args();scene,out=a.scene.resolve(),a.output.resolve()
    binding=json.loads((scene/'binding.json').read_text())
    prep=json.loads((scene/'prepared_station.json').read_text())
    geometry=json.loads(a.geometry_review.read_text());standing=json.loads(a.standing_review.read_text())
    assert binding['prepared_station_sha256']==sha(scene/'prepared_station.json')
    assert binding['world_sha256']==prep['world_sha256']==sha(scene/'world.xml')
    assert geometry['world_sha256']==standing['world_sha256']==binding['world_sha256']
    assert geometry['prepared_station_sha256']==binding['prepared_station_sha256']
    assert prep['initial_state_sha256']==standing['initial_state_sha256']==sha(scene/'initial_state.json')
    m=mujoco.MjModel.from_xml_path(str(scene/'world.xml'));d=mujoco.MjData(m)
    state=json.loads((scene/'initial_state.json').read_text());d.qpos[:]=state['qpos'];d.qvel[:]=state['qvel']
    mujoco.mj_forward(m,d)
    declared=prep['declared_preparation']
    required_routes={'ftir_detector_lead','ftir_usb_lead','ftir_power_dc_lead','ftir_power_ac_lead',
                     'ftir_pc_ac_lead','ftir_pc_dc_lead','ftir_wall_mains_lead'}
    required_bodies=['ftir_control_pc','ftir_external_power','ftir_bench_power_strip',
        'ftir_pc_adapter','ftir_service_wall_outlet','installed_pike_panel_source_frame',
        'optical_witness_white','pike_reference','pike_reference_cap','ftir_glass_slide','materials_glass_slide']
    checks=dict(geometry_and_service_connections=bool(geometry['passed_prepared_geometry']),
        cable_crossings_checked=geometry.get('static_cable_crossings_checked',False) and not geometry.get('cable_crossing_violations',[False]),
        external_plug_envelopes_meet=bool(geometry.get('external_connector_envelope_connections')) and
            all(x['passed'] for x in geometry.get('external_connector_envelope_connections',[])),
        closed_loop_initial_support=bool(standing['passed_combined_start_diagnostic']),
        required_objects_present=all(mujoco.mj_name2id(m,mujoco.mjtObj.mjOBJ_BODY,name)>=0 for name in required_bodies),
        complete_external_service_graph={route['id'] for route in prep['cable_routes']}==required_routes,
        static_services_declared=all(route['fixed_preconnected'] and not route['installation_credited_to_robot'] for route in prep['cable_routes']),
        powered_initial_condition=declared['instrument_power']=='on_after_preconnection_and_warmup',
        simulation_software_declared=declared['control_software']=='FTIRProcess simulation service; no licensed OMNIC binary executed',
        substitution_configuration=declared['experiment_configuration']==CONFIGURATION and declared['selector']=='SAMPLE',
        initial_cover_closed=abs(float(d.joint('nicolet_cover_hinge').qpos[0]))<.01 and abs(float(d.joint('nicolet_door_slide').qpos[0]))<.001,
        no_hidden_dynamics=m.nplugin==0 and m.neq==0 and prep['added_dynamic_degrees_of_freedom']==0)
    setup=Setup(powered=True,software_ready=True,accessory_connected=True,selector='SAMPLE',configuration_id=CONFIGURATION)
    adapter=NativeInstrumentAdapter(m,NativeMountAudit(m));audit=FTIRProcedureAudit()
    observation=adapter.observe(d,setup=setup);status=audit.update(observation)
    checks['no_precredited_acquisition']=not audit.receipts and not audit.console.completed and status['phase']=='idle'
    checks['initial_reference_not_mounted']=not observation.mount_valid and observation.mounted_id is None
    out.mkdir(parents=True,exist_ok=False)
    for name,contents in SOURCE_BYTES.items():(out/name).write_bytes(contents)
    (out/'geometry_review.json').write_bytes(a.geometry_review.read_bytes())
    (out/'standing_review.json').write_bytes(a.standing_review.read_bytes())
    report=dict(scope=__doc__,passed_prepared_initial_conditions=all(checks.values()),checks=checks,
        scene_sha256={name:sha(scene/name) for name in ['world.xml','initial_state.json','prepared_station.json']},
        source_sha256={name:sha(out/name) for name in MODULES},
        evidence_sha256={name:sha(out/name) for name in ['geometry_review.json','standing_review.json']},
        setup=asdict(setup),operator_status=status,
        scientific_configuration_calibrated=False,real_OMNIC_executed=False,
        connector_pinout_qualified=False,electrical_safety_certified=False,
        initial_conditions_author_supplied=True,preparation_executed_by_robot=False,
        initial_placement_inspection_uses_private_evaluator=True,
        qualified_complete_experiment=False)
    (out/'review.json').write_text(json.dumps(report,indent=2)+'\n')
    if report['passed_prepared_initial_conditions']:assert load_setup(scene,out)==setup
    print(json.dumps(dict(passed=report['passed_prepared_initial_conditions'],checks=checks)),flush=True)
    raise SystemExit(0 if report['passed_prepared_initial_conditions'] else 1)


if __name__=='__main__':main()
