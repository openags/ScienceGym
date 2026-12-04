"""Bind a declared terminal contact candidate before a fresh continuous run.

The original world is retained so an independent evaluator can regenerate
the exact two-pair change. No earlier trial qualification is transferred.
"""
import importlib.util
from pathlib import Path
import tempfile

from device_contact_scope import sha
from probe_tip_contact_response import contact_variant


def bind(folder, time_constant):
    folder = Path(folder)
    source = folder / 'world_before_sample_response.xml'
    if source.exists():
        raise ValueError('Refuse to replace an existing contact revision source')
    source.write_bytes((folder / 'world.xml').read_bytes())
    pairs = contact_variant(source, folder / 'world.xml', time_constant)
    return dict(kind='terminal_copper_response', time_constant_s=time_constant,
        source_file=source.name, source_world_sha256=sha(source), pairs=pairs,
        builder_sha256=sha(Path(__file__).with_name('probe_tip_contact_response.py')),
        physical_bounds_changed=False, hardware_calibration_claimed=False,
        source_qualification_transferred=False)


def verify(folder, contract):
    folder = Path(folder)
    revision = contract.get('sample_tip_contact_revision')
    if revision is None:
        return
    if (revision['kind'] != 'terminal_copper_response'
            or revision['source_file'] != 'world_before_sample_response.xml'
            or revision['physical_bounds_changed'] is not False
            or revision['source_qualification_transferred'] is not False
            or revision['hardware_calibration_claimed'] is not False):
        raise ValueError('Invalid declared terminal-contact revision')
    source = folder / revision['source_file']
    builder = folder / 'source_snapshot/probe_tip_contact_response.py'
    if sha(source) != revision['source_world_sha256'] or sha(builder) != revision['builder_sha256']:
        raise ValueError('Terminal-contact source bytes changed')
    spec = importlib.util.spec_from_file_location('recorded_tip_contact_builder', builder)
    module = importlib.util.module_from_spec(spec)
    exec(compile(builder.read_bytes(), str(builder), 'exec'), module.__dict__)
    with tempfile.TemporaryDirectory() as temporary:
        expected = Path(temporary) / 'world.xml'
        pairs = module.contact_variant(source, expected, revision['time_constant_s'])
        if pairs != revision['pairs'] or sha(expected) != contract['model_sha256']:
            raise ValueError('World differs from its exact declared two-pair revision')
