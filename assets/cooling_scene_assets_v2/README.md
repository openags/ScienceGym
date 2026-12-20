# Cooling pilot geometry v2

The current Blender build contains 848 named parts across 13 assemblies.
It includes the paired coolers, exploded stack, fixed reflector with 50 µm
films, white-emitter temperature map and laboratory equipment. Coordinates
are in metres. The layout separates variants for inspection.

## Build the current scene

Run from the repository root with Blender 5.3.

```sh
blender -b --factory-startup --python-exit-code 1 -P assets/cooling_scene_assets_v2/build_scene.py
blender -b --factory-startup --python-exit-code 1 -P assets/cooling_scene_assets_v2/render_views.py -- usb_tc terminal_detail thermal_map keithley_2000 polarizer
```

The default output is `ScienceGym_hub/asset_builds/cooling_scene_assets_v2/`
beside the repository. To change the parent folder, set
`SCIENCEGYM_ASSET_BUILD_ROOT` before building and validating the v3 task.
The first command writes `parts.json`, `geometry/cooling_pilot.blend`,
`geometry/cooling_pilot.glb`, `geometry/interaction_checks.json` and the local
MuJoCo models `geometry/keithley2000_rtd.xml` and `geometry/harrick_pwg_u1r.xml`.
The second renders selected PNGs under `evidence/`. Append `-- --render`
to the first command to render all views.

The checked-in [634-part inventory](parts.json), native scene, GLB, earlier
images and manifest document the older assembly. Use the external build for
the v3 terminal and sensor bindings. See the [base dimensions](dimensions.json)
and [equipment sources](equipment_research.json) for the original reconstruction.

## Inspect the interfaces

![Harrick PWG-U1R with an exposed rotation ring and fixed index](../../docs/instruments/cooling-pwg-u1r.png)

The [Harrick PWG-U1R](https://harricksci.com/wire-grid-polarizer/) is a
standalone reconstruction option. Its [data sheet](https://harricksci.com/content/Data_Sheet_Wire_Grid_Polarizer.pdf)
specifies a 22 mm aperture, 360° holder and 5000–285 cm⁻¹ range. Plate
dimensions, ring geometry, graduations and mechanical resistance are
estimates. The optical element is visual only. The paper's polarizer
identity and joint fit with the Nicolet 6700 and angular accessories
remain unverified.

```sh
python assets/cooling_scene_assets_v2/manual_polarizer.py --exercise-ring
```

Two force-limited contacts rotate the ring on a stationary slide and
release it. `evidence/polarizer_turn.json` records rotation, contact forces,
penetration and free drift. The sensor `mechanical_angle_rad` measures +Y
rotation. A clockwise quarter-turn moves the zero mark to the right and
puts 270° under the fixed pointer. Assigning s or p requires an independent
optical reference to the incidence plane.

![Keithley 2000 with separate SENSE and INPUT ports and four removable plugs](../../docs/instruments/cooling-keithley-2000.png)

The four-wire RTD configuration uses the front SENSE and INPUT pairs in
[Keithley 2000 manual](https://download.tek.com/manual/2000-900_J-Aug2010_User.pdf)
Figures 2-1 and 2-6. The [data sheet](https://download.tek.com/datasheet/2000-DMM-Data-Sheet-1KW612970.pdf)
gives a 213 × 370 × 89 mm rack envelope. The 19 mm pitch, 4.1 mm bore,
22 mm depth and plug mechanics are estimates. The inspection scene shows
the plugs loose. The separate MuJoCo model starts with four free plugs
seated by radial spring contacts. Each socket site faces an insertion path
along +Y. Matching `_grasp` and `_tip` sites move with each plug.
Cable routing, selector actuation and electrical measurements are outside
the model.

Run the local INPUT HI contact fixture with Python, NumPy and MuJoCo 3.16.
This command also builds the standalone XML without Blender.

```sh
python assets/cooling_scene_assets_v2/keithley2000.py --exercise-input-hi
```

Two opposing pads withdraw and reinsert only INPUT HI. The three other
plugs stay seated. `evidence/rtd_input_hi.json` records minimum insertion
depths, peak normal loads, signed contact distances, warnings and the last
0.35 s of retention after pad release. This tests the connector mechanics
with a fixture. It does not exercise a robot policy.

![USB-TC with horizontal wire entries, two numbered banks and recessed screw heads](../../docs/instruments/cooling-usb-tc.png)

The [USB-TC manual](https://files.digilent.com/manuals/USB-TC.pdf), Figure 2
and Table 14, gives the 52 pin assignments. Each bank has a cold-junction
sensor gap after its tenth terminal. The [series photograph](https://res.cloudinary.com/iwh/image/upload/q_auto%2Cg_center/assets/1/26/Digilent_MCC_USB-TC_Datasheet.pdf)
guides the entry and driver directions. Pitch, shell profile, bores and slot
dimensions are estimates. The native geometry check compares rays through
each wire entry and the USB socket with rays at their rims. It measures
screw recesses relative to both shoulders. The 36 AWG probe wire requires
a qualified transition to the specified 16–30 AWG terminal range.

![White-emitter cross section with seven inferred probe locations](../../docs/instruments/cooling-thermal-map.png)

The [paper supplement](https://media.springernature.com/original/springer-static/esm/art%3A10.1038%2Fs41467-018-07293-9/MediaObjects/41467_2018_7293_MOESM1_ESM.pdf),
Figure 5 and Note 5, describes six additional thermocouples for the white-emitter
mapping experiment. The three central red markers indicate the copper
backside and two insulation depths. The four to the right indicate the
inner and outer PE walls, the inside of the aluminum shield and the upper
aperture plate. Their exact locations are inferred. The cutaway affects
only the inspection image. Probe recesses, lead routing and attachment
still require qualification.

Other source references include the
[2425 dimensions](https://download.tek.com/document/2425RevC_DocSpec.pdf)
and [A25 dimensions, p2-2](https://documents.thermofisher.com/TFS-Assets/LED/manuals/D00167~.pdf).
The 2400-series manufacturer CAD archive was inspected and contains no 2425;
its 2400 and 2410 STEP files were not relabeled or imported.

The GLB excludes studio lights, camera and presentation floor. Curves and
lettering are converted to meshes with their original part IDs.
`compact_glb.py` deduplicates identical binary data without quantizing geometry.
Visual materials are not measured optical or thermal models.

Optical accessory fit,
remaining weather/solar sensors, heater fit, exact port placement and robot-level
interaction bindings remain open. The 2425 panel uses a manufacturer-described
family layout. The A25 controller variant
is inferred. Nicolet dimensions and its selected DTGS detector variant are also
inferred; source photos support the recognizable layout, not every dimension.
The track curve is illustrative until bound to site/date geometry. The source's
107 mm spacer bore and 102 mm PE support diameter leave an unspecified cover
load path.
Mass, friction, joints, contacts, reachability and film mechanics are unvalidated.

All included geometry and procedural materials are newly authored under the
repository's license. No vendor CAD, product photographs or manuals are included.
Manufacturer/model names are identification, not endorsement.
