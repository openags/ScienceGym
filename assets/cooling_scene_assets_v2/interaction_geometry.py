"""Static interaction topology shared with the Bhatia task authoring tools.

MCC USB-TC Rev 10A Figure 2 and Table 14 identify terminals, not the
machined dimensions. SI Figure 5 and Note 5 show one white-emitter
temperature map. Coordinates below are inferred from the cross section.
"""
import os
from pathlib import Path

SOURCE = Path(__file__).resolve().parent
BUILD = Path(os.environ.get('SCIENCEGYM_ASSET_BUILD_ROOT',
                           SOURCE.parents[2] / 'ScienceGym_hub' / 'asset_builds')).resolve() / SOURCE.name
if BUILD == SOURCE:
    raise ValueError('Choose an external SCIENCEGYM_ASSET_BUILD_ROOT for generated artifacts')

PIN_SIGNALS = dict(enumerate((
    'RSVD NC C0H C0L NC RSVD C1H C1L GND RSVD '
    'RSVD NC C2H C2L NC RSVD C3H C3L GND RSVD +5V GND DIO0 DIO1 DIO2 DIO3 '
    'RSVD GND C7L C7H RSVD NC C6L C6H NC RSVD '
    'RSVD GND C5L C5H RSVD NC C4L C4H NC RSVD +5V GND DIO7 DIO6 DIO5 DIO4'
).split(), 1))
TC_CHANNEL_PINS = [(3,4), (7,8), (13,14), (17,18), (44,43), (40,39), (34,33), (30,29)]

# Probe, target, position above insulation bottom [m], region, placement basis.
SENSOR_LAYOUT = [
    ('TC_W', 'emitter_copper', (0, 0, 0.05),
     'backside near centre', 'source-related contact; exact patch inferred'),
    ('TC_MAP_1', 'foam_2', (0, 0, 0.045),
     'inside upper insulation near axis', 'depth inferred from SI Figure5; prepare a retained probe recess'),
    ('TC_MAP_2', 'foam_1', (0, 0, 0.025),
     'insulation centre near layer boundary', 'inferred layer-interface placement; do not assume external surface contact'),
    ('TC_MAP_3', 'PE_support', (0.038, 0, 0.03),
     'inner PE wall', 'approximate SI surface association; azimuth inferred'),
    ('TC_MAP_4', 'PE_support', (0.051, 0, 0.03),
     'outer PE wall', 'approximate SI surface association; Mylar contact order must be qualified'),
    ('TC_MAP_5', 'radiation_shield', (0.07, 0, 0.032),
     'inner aluminum shield wall', 'approximate SI surface association; height inferred'),
    ('TC_MAP_6', 'aperture_plate', (0.052, 0, 0.0634),
     'underside of upper aluminum aperture plate', 'approximate SI surface association; height/datum inherited from selected stack'),
]
