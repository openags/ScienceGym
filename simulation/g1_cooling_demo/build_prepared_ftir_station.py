"""Add declared, preconnected external services to the existing full laboratory.

The computer and service hardware are unbranded inferred representations, not
manufacturer CAD. Fixed routed leads have external collision capsules; their
electronics, wire strands and unused connector pins have no dynamics. Preparing
these initial conditions earns no robot installation or software-operation credit.
"""
import argparse
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

import mujoco
import numpy as np
from scipy.interpolate import PchipInterpolator

from device_contact_scope import sha

HERE = Path(__file__).resolve().parent
SOURCE_BYTES = Path(__file__).read_bytes()
NICOLET_MANUAL = 'https://www.nist.gov/system/files/documents/2022/04/05/Nexus%20670%20Thermo%20Nicolet%20FTIR%20_User_Manual.pdf'
PIKE_MANUAL = 'https://www.piketech.com/files/user-manuals/MidIntegratIRwDTGSManual.pdf'


def text_vector(value):
    return ' '.join(format(float(v), '.12g') for v in value)


def geom(parent, name, kind, size, pos=None, rgba=(.06,.065,.07,1), collision=True, **attributes):
    fields = dict(name=name, type=kind, size=text_vector(size), rgba=text_vector(rgba),
                  contype='1' if collision else '0', conaffinity='1' if collision else '0',
                  group='0', friction='.5 .005 .0001', solref='.002 1', solimp='.99 .999 .0001')
    if pos is not None:
        fields['pos'] = text_vector(pos)
    return ET.SubElement(parent, 'geom', **fields, **attributes)


def cable(world, name, points, radius, connectors, routes):
    body = ET.SubElement(world, 'body', name=name)
    points = np.array(points, dtype=float)
    distance = np.r_[0., np.cumsum(np.linalg.norm(np.diff(points, axis=0), axis=1))]
    # Coordinate-wise monotone interpolation avoids overshoot into the apparatus.
    curve = PchipInterpolator(distance, points, axis=0)
    samples = curve(np.linspace(0., distance[-1], max(8, int(np.ceil(distance[-1]/.025)))))
    for index, (start, end) in enumerate(zip(samples[:-1], samples[1:])):
        geom(body, name+f'_segment_{index:03d}', 'capsule', [radius], fromto=text_vector(np.r_[start,end]))
    routes.append(dict(id=name, radius_m=radius, centerline_m=samples.tolist(),
                       endpoints=connectors, fixed_preconnected=True, flexible_cable_dynamics=False,
                       installation_credited_to_robot=False, routing_and_connector_envelopes_inferred=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scene', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args(); scene, out = args.scene.resolve(), args.output.resolve()
    binding = json.loads((scene/'binding.json').read_text())
    assert sha(scene/'world.xml') == binding['world_sha256'] and not binding['collision_plugins']
    original = mujoco.MjModel.from_xml_path(str(scene/'world.xml'))
    tree = ET.parse(scene/'world.xml'); root = tree.getroot(); world = root.find('worldbody')
    routes = []
    # An ordinary control laptop, facing the operator aisle (-world X).
    pc = ET.SubElement(world, 'body', name='ftir_control_pc', pos='6.64 -6.2 .8500000233',
                       quat='.707106781187 0 0 -.707106781187')
    geom(pc, 'ftir_pc_chassis', 'box', [.17,.12,.009], [0,0,.013], rgba=(.25,.27,.29,1))
    for x in [-.145,.145]:
        for y in [-.095,.095]:
            geom(pc, f'ftir_pc_foot_{x}_{y}', 'cylinder', [.007,.002], [x,y,.002], collision=False)
    geom(pc, 'ftir_pc_keyboard_bed', 'box', [.151,.06,.0007], [0,.027,.0227], collision=False)
    for row in range(5):
        for col in range(14):
            geom(pc, f'ftir_pc_key_{row}_{col}', 'box', [.0088,.008,.0008],
                 [-.139+col*.0214,-.018+row*.021,.0242], rgba=(.12,.13,.14,1), collision=False)
    geom(pc, 'ftir_pc_touchpad', 'box', [.047,.025,.0003], [0,-.078,.0223], rgba=(.19,.20,.21,1), collision=False)
    for x in [-.13,.13]:
        geom(pc, f'ftir_pc_hinge_{x}', 'capsule', [.006], fromto=text_vector([x-.014,.109,.024,x+.014,.109,.024]))
    screen = ET.SubElement(pc, 'body', name='ftir_pc_display', pos='0 .109 .024', euler='-.20 0 0')
    geom(screen, 'ftir_pc_screen_shell', 'box', [.17,.004,.106], [0,0,.106], rgba=(.19,.21,.23,1))
    geom(screen, 'ftir_pc_screen_glass', 'box', [.158,.0003,.094], [0,-.0044,.106], rgba=(.025,.060,.095,1), collision=False)
    # A blank application panel deliberately contains no invented spectrum or receipt.
    geom(screen, 'ftir_pc_status_header', 'box', [.153,.0003,.006], [0,-.0048,.191], rgba=(.07,.20,.29,1), collision=False)
    geom(screen, 'ftir_pc_status_sidebar', 'box', [.034,.0003,.080], [-.119,-.0048,.101], rgba=(.035,.085,.12,1), collision=False)
    for i in range(4):
        geom(screen, f'ftir_pc_status_row_{i}', 'box', [.028,.0003,.002], [-.119,-.0052,.163-i*.025], rgba=(.35,.45,.49,1), collision=False)
    # Generic external supply geometry is inferred: the manual specifies an external supply.
    power = ET.SubElement(world, 'body', name='ftir_external_power', pos='7.04 -5.96 .8500000233')
    geom(power, 'ftir_power_supply_case', 'box', [.067,.105,.033], [0,0,.033], rgba=(.045,.048,.05,1))
    geom(power, 'ftir_power_supply_switch', 'box', [.009,.002,.007], [0,-.107,.04], rgba=(.16,.17,.17,1))
    geom(power, 'ftir_power_supply_indicator', 'sphere', [.002], [.025,-.108,.04], rgba=(.05,.45,.12,1), collision=False)
    strip = ET.SubElement(world, 'body', name='ftir_bench_power_strip', pos='7.12 -6.53 .8500000233')
    geom(strip, 'ftir_power_strip_case', 'box', [.035,.15,.019], [0,0,.019], rgba=(.70,.70,.67,1))
    for i, y in enumerate([-.09,0.,.09]):
        geom(strip, f'ftir_power_strip_socket_{i}', 'box', [.025,.032,.0005], [0,y,.0385], rgba=(.50,.50,.48,1), collision=False)
        for x in [-.009,.009]:
            geom(strip, f'ftir_power_strip_slot_{i}_{x}', 'box', [.0015,.005,.0005], [x,y,.0395], collision=False)
    for name, y in [('spectrometer',-.09),('pc',0.)]:
        geom(strip, 'ftir_'+name+'_mains_plug', 'box', [.022,.027,.017], [0,y,.055], rgba=(.055,.06,.065,1))
    adapter = ET.SubElement(world, 'body', name='ftir_pc_adapter', pos='6.96 -6.37 .8500000233')
    geom(adapter, 'ftir_pc_adapter_case', 'box', [.042,.055,.015], [0,0,.015])
    outlet = ET.SubElement(world, 'body', name='ftir_service_wall_outlet', pos='7.9900004578 -6.85 .45')
    geom(outlet, 'ftir_wall_outlet_face', 'box', [.01,.043,.043], rgba=(.78,.78,.73,1))
    geom(outlet, 'ftir_wall_plug', 'box', [.022,.023,.026], [-.032,0,0])
    # Exposed plug bodies end at the reconstructed socket faces, not through their backs.
    service = ET.SubElement(world, 'body', name='ftir_service_connectors')
    geom(service, 'ftir_power_bench_plug', 'box', [.014,.011,.009], [6.79575,-5.755,.945])
    geom(service, 'ftir_usb_bench_plug', 'box', [.014,.007,.006], [6.79575,-5.693,.945])
    geom(service, 'ftir_usb_pc_plug', 'box', [.007,.012,.004], [6.69,-6.382,.863])
    geom(service, 'ftir_power_pc_plug', 'cylinder', [.003,.009], [6.72,-6.379,.863], quat='.707106781187 .707106781187 0 0')
    geom(service, 'ftir_pike_detector_plug', 'box', [.007,.018,.004], [6.36825,-5.454,1.079])
    geom(service, 'ftir_nicolet_detector_plug', 'box', [.006,.019,.007], [6.407250008,-5.534,1.030])
    cable(world,'ftir_detector_lead',[[6.36825,-5.454,1.083],[6.36825,-5.477,1.089],
        [6.385,-5.514,1.077],[6.389,-5.534,1.048],[6.401250008,-5.534,1.030]],.002,
        ['PIKE detector connector','Nicolet Detector/Motors connector'],routes)
    cable(world,'ftir_usb_lead',[[6.80975,-5.693,.945],[6.87,-5.693,.93],[6.94,-5.72,.875],
        [6.87,-6.12,.858],[6.80,-6.34,.858],[6.72,-6.416,.865],[6.69,-6.394,.863]],.0025,
        ['Nicolet rear USB','control PC USB (direct connection)'],routes)
    cable(world,'ftir_power_dc_lead',[[6.80975,-5.755,.945],[6.87,-5.78,.93],
        [6.94,-5.83,.885],[7.04,-5.855,.883]],.0035,
        ['Nicolet rear power connector','external power supply output'],routes)
    cable(world,'ftir_power_ac_lead',[[7.075,-6.065,.883],[7.055,-6.20,.859],
        [7.055,-6.65,.859],[7.06,-6.69,.93],[7.12,-6.62,.922]],.004,
        ['external power supply input','bench power strip socket 0'],routes)
    cable(world,'ftir_pc_ac_lead',[[6.96,-6.425,.865],[6.99,-6.49,.857],
        [7.015,-6.53,.92],[7.08,-6.53,.94],[7.12,-6.53,.922]],.003,
        ['PC power adapter input','bench power strip socket 1'],routes)
    cable(world,'ftir_pc_dc_lead',[[6.96,-6.315,.865],[6.90,-6.30,.876],[6.82,-6.40,.878],
        [6.75,-6.418,.878],[6.72,-6.388,.863]],.002,
        ['PC power adapter output','control PC power input'],routes)
    cable(world,'ftir_wall_mains_lead',[[7.12,-6.68,.869],[7.30,-6.75,.869],[7.33,-6.78,.869],[7.34,-6.80,.78],
        [7.70,-6.85,.41],[7.91,-6.85,.41],[7.936,-6.85,.45]],.004,
        ['bench power strip inlet','wall mains outlet'],routes)
    out.mkdir(parents=True, exist_ok=False)
    (out/Path(__file__).name).write_bytes(SOURCE_BYTES)
    tree.write(out/'world.xml', encoding='unicode')
    shutil.copyfile(scene/'initial_state.json',out/'initial_state.json')
    candidate = mujoco.MjModel.from_xml_path(str(out/'world.xml'))
    # Added fixed bodies must not alter any existing dynamics or contact recipe.
    fields = ['body_pos','body_quat','body_mass','body_inertia','body_ipos','body_iquat',
              'geom_type','geom_bodyid','geom_dataid','geom_pos','geom_quat','geom_size','geom_rgba',
              'geom_contype','geom_conaffinity','geom_solref','geom_solimp','geom_friction',
              'jnt_type','jnt_range','jnt_axis','jnt_pos','actuator_trnid','actuator_ctrlrange','actuator_gear',
              'mesh_vert','mesh_face','pair_geom1','pair_geom2','pair_solref','pair_solimp','pair_friction']
    invariant = {name:np.array_equal(getattr(original,name),getattr(candidate,name)[:len(getattr(original,name))]) for name in fields}
    assert all(invariant.values()),[name for name,value in invariant.items() if not value]
    assert (original.nq,original.nv,original.nu,original.neq)==(candidate.nq,candidate.nv,candidate.nu,candidate.neq)
    assert candidate.nplugin==0
    prepared = dict(schema_version='sciencegym.prepared_ftir.v1',
        scope=__doc__, world_sha256=sha(out/'world.xml'), initial_state_sha256=sha(out/'initial_state.json'),
        declared_preparation=dict(instrument_power='on_after_preconnection_and_warmup',
            control_software='FTIRProcess simulation service; no licensed OMNIC binary executed',
            experiment_configuration='MIR_DLaTGS_IntegratIR_substitution_v1', selector='SAMPLE',
            accessory_alignment='authored_installed_initial_condition',
            witness_fabrication='preexisting_white_coated_copper_witness', purge='not_fitted_optional_for_this_manipulation_demo'),
        sources=[dict(url=NICOLET_MANUAL,locator='printed pp. 5, 20-21, 52-56, 91-95',
                      supports='OMNIC preparation, physical collection buttons, direct USB, external supply, interior detector connection'),
                 dict(url=PIKE_MANUAL,locator='printed pp. 3-5',
                      supports='preinstalled detector cable with power off; flat specimen; substitution with SAMPLE selection; optional purge')],
        cable_routes=routes, initial_connections_are_declared_not_robot_executed=True,
        manufacturer_CAD=False, electrical_simulation=False, software_UI_replica=False,
        installation_mechanically_qualified=False, readiness_checked=False,
        inference='All new PC, power supply, connector and cable dimensions are authored external approximations; no pin-level compatibility claim.',
        original_physical_model_invariants=invariant, added_bodies=candidate.nbody-original.nbody,
        added_geoms=candidate.ngeom-original.ngeom,
        added_collision_geoms=int(np.count_nonzero(candidate.geom_contype[original.ngeom:])),
        added_dynamic_degrees_of_freedom=0, original_successes_transferred=False)
    (out/'prepared_station.json').write_text(json.dumps(prepared,indent=2)+'\n')
    binding.update(source_scene_world_sha256=binding['world_sha256'],world_sha256=sha(out/'world.xml'),
        initial_state_sha256=sha(out/'initial_state.json'),prepared_station_sha256=sha(out/'prepared_station.json'),
        prepared_station_source_sha256=sha(out/Path(__file__).name), prepared_station_readiness_qualified=False)
    (out/'binding.json').write_text(json.dumps(binding,indent=2)+'\n')
    print(json.dumps(dict(output=str(out),added_geoms=prepared['added_geoms'],
        added_collision_geoms=prepared['added_collision_geoms'],original_model_preserved=True)),flush=True)


if __name__=='__main__':
    main()
