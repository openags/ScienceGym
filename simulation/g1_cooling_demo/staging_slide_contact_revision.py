"""Bind and verify the declared 2-pair staging glass-slide compliance alignment.

The original source world is preserved byte-for-byte as
world_before_staging_compliance.xml so an independent evaluator can verify the
source world hash against the preceding flip run and regenerate the exact
2-pair XML diff. Only solref/solimp on staging_a_declared_copper_glass_support
and staging_b_declared_copper_glass_support are aligned to the slides' own
geom compliance (.002 1 / .99 .99 .0001, matching check_coupon_support_settling);
all geometry, mass, inertia, friction, motors, timestep, and physical bounds
(20 um penetration, coating protection, 10 um / 0.1 mrad settling) are unchanged.
"""
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

import mujoco
import numpy as np

from device_contact_scope import sha

PAIR_SPECS = (
    ('staging_a_declared_copper_glass_support', 'optical_copper_witness', 'staging_a_materials_glass_slide_contact'),
    ('staging_b_declared_copper_glass_support', 'optical_copper_witness', 'staging_b_materials_glass_slide_contact'),
)
EXPECTED_SOURCE_SOLREF = '.001 1'
EXPECTED_SOURCE_SOLIMP = '.9999 .9999 .00001'
TARGET_SOLREF = '.002 1'
TARGET_SOLIMP = '.99 .99 .0001'
UNCHANGED_MODEL_FIELDS = (
    'body_mass', 'body_inertia', 'body_ipos', 'body_iquat',
    'jnt_stiffness', 'dof_damping', 'geom_friction', 'geom_size',
    'geom_pos', 'geom_quat', 'actuator_ctrlrange',
)


def apply_variant(source_xml, target_xml):
    tree = ET.parse(source_xml)
    root = tree.getroot()
    contact = root.find('contact')
    if contact is None:
        raise ValueError('Expected existing <contact> element in world.xml')
    by_name = {node.get('name'): node for node in contact.findall('pair')}
    pairs = []
    for name, geom1, geom2 in PAIR_SPECS:
        node = by_name.get(name)
        if node is None:
            raise ValueError(f'Missing expected staging contact pair: {name}')
        if node.get('geom1') != geom1 or node.get('geom2') != geom2:
            raise ValueError(f'Unexpected geom binding on {name}: {node.attrib}')
        if node.get('solref') != EXPECTED_SOURCE_SOLREF or node.get('solimp') != EXPECTED_SOURCE_SOLIMP:
            raise ValueError(f'Unexpected source compliance on {name}: {node.attrib}')
        node.set('solref', TARGET_SOLREF)
        node.set('solimp', TARGET_SOLIMP)
        pairs.append(dict(node.attrib))
    tree.write(target_xml, encoding='unicode')
    return pairs


def _assert_invariants_unchanged(source_xml, target_xml):
    m0 = mujoco.MjModel.from_xml_path(str(source_xml))
    m1 = mujoco.MjModel.from_xml_path(str(target_xml))
    for field in UNCHANGED_MODEL_FIELDS:
        if not np.array_equal(getattr(m0, field), getattr(m1, field)):
            raise ValueError(f'Staging compliance alignment unexpectedly changed model field: {field}')


def bind(folder):
    folder = Path(folder)
    source = folder / 'world_before_staging_compliance.xml'
    if source.exists():
        raise ValueError('Refuse to replace existing world_before_staging_compliance.xml')
    world = folder / 'world.xml'
    source.write_bytes(world.read_bytes())
    pairs = apply_variant(source, world)
    _assert_invariants_unchanged(source, world)
    return dict(
        kind='staging_copper_glass_slide_compliance',
        source_file=source.name,
        source_world_sha256=sha(source),
        pairs=pairs,
        builder_sha256=sha(Path(__file__)),
        physical_bounds_changed=False,
        hardware_calibration_claimed=False,
        source_qualification_transferred=False,
    )


def verify(folder, contract, source_contract):
    folder = Path(folder)
    revision = contract.get('staging_slide_contact_revision')
    if revision is None:
        if contract['world_sha256'] != source_contract['world_sha256']:
            raise ValueError('World hash differs from source run without declared staging_slide_contact_revision')
        return
    if (revision.get('kind') != 'staging_copper_glass_slide_compliance'
            or revision.get('source_file') != 'world_before_staging_compliance.xml'
            or revision.get('physical_bounds_changed') is not False
            or revision.get('hardware_calibration_claimed') is not False
            or revision.get('source_qualification_transferred') is not False):
        raise ValueError('Invalid declared staging_slide_contact_revision metadata')
    source = folder / revision['source_file']
    if not source.exists():
        raise ValueError(f'Missing preserved source world: {source}')
    source_sha = sha(source)
    if source_sha != revision['source_world_sha256'] or source_sha != source_contract['world_sha256']:
        raise ValueError('Preserved source world hash does not match source run contract')
    builder_sha = sha(Path(__file__))
    if builder_sha != revision['builder_sha256']:
        raise ValueError('staging_slide_contact_revision.py hash mismatch')
    if contract.get('source_sha256', {}).get('staging_slide_contact_revision.py') != builder_sha:
        raise ValueError('Contract source_sha256 missing or mismatched for staging_slide_contact_revision.py')
    with tempfile.TemporaryDirectory() as temporary:
        expected = Path(temporary) / 'world.xml'
        pairs = apply_variant(source, expected)
        if pairs != revision['pairs'] or sha(expected) != contract['world_sha256']:
            raise ValueError('Run world.xml differs from exact declared 2-pair staging compliance alignment')
    _assert_invariants_unchanged(source, folder / 'world.xml')
