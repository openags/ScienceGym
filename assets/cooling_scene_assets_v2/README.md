# Cooling pilot geometry v2

The current Blender build contains 1274 named parts across 38 assemblies.
It includes the paired coolers, exploded stack, fixed reflector with 50 µm
films, white-emitter temperature map and laboratory equipment. Coordinates
are in metres. The layout separates variants for inspection.

## Build the current scene

Run from the repository root with Blender 5.3.

```sh
blender -b --factory-startup --python-exit-code 1 -P assets/cooling_scene_assets_v2/build_scene.py
blender -b --factory-startup --python-exit-code 1 -P assets/cooling_scene_assets_v2/render_views.py -- usb_tc terminal_detail thermal_map keithley_2000 polarizer baseline_lids ambient_mount ambient_probe hobo_u30 hobo_ports heater_edges pe_storage coating commercial_devices calibration carrier rail_section witnesses film_holder stock stock_layers integratir integratir_open
```

The default output is `ScienceGym_hub/asset_builds/cooling_scene_assets_v2/`
beside the repository. To change the parent folder, set
`SCIENCEGYM_ASSET_BUILD_ROOT` before building and validating the v3 task.
The first command writes `parts.json`, `geometry/cooling_pilot.blend`,
`geometry/cooling_pilot.glb`, `geometry/interaction_checks.json` and the local
MuJoCo models `geometry/keithley2000_rtd.xml`, `geometry/harrick_pwg_u1r.xml`,
`geometry/baseline_lids.xml`, `geometry/ambient_probe.xml`, `geometry/hobo_u30.xml`,
`geometry/khr_heaters.xml`, `geometry/pe_storage.xml`, `geometry/coating_station.xml`,
`geometry/calibration_bath.xml`, `geometry/carrier.xml`,
`geometry/witness_blanks.xml`, `geometry/witness_holders.xml`,
`geometry/stock_holders.xml` and `geometry/integratir_aluminum.xml`.
The second renders selected PNGs under `evidence/`. Append `-- --render`
to the first command to render all views.

The checked-in [634-part inventory](parts.json), native scene, GLB, earlier
images and manifest document the older assembly. Use the external build for
the v3 terminal and sensor bindings. See the [base dimensions](dimensions.json)
and [equipment sources](equipment_research.json) for the original reconstruction.

## Inspect the interfaces

![Open PIKE sample port with the aluminium witness in its transport holder](../../docs/instruments/cooling-integratir-open.png)

The [PIKE IntegratIR manual, pp. 1, 3–5](https://www.piketech.com/files/user-manuals/MidIntegratIRwDTGSManual.pdf)
describes placing flat samples horizontally on the 18 mm opening. In this
reconstruction, an external fixture opens the transport holder, grips the
edge of a 25 × 0.5 mm bare aluminium disc, places it polished face down,
releases it and returns it to the holder. The rim profile, staging location
and thin jaws are estimates. The holder stays off the port.

![Aluminium witness seated on the PIKE top port; static inspection view](../../docs/instruments/cooling-integratir.png)

```sh
python assets/cooling_scene_assets_v2/integratir_aluminum.py --exercise-port
```

In the local dry test the rim supported 6.496 mN after release. The nearest
rim contact was 9.103 mm from the disc centre. See
`evidence/integratir_aluminum.json` for the contact history. The same rim
could touch a painted annulus, and framed films would sit 0.5 mm above
the seating plane. Coatings, films, optical performance and robot access
remain unverified.

![Five labeled boxes for seven uncut witness sheets](../../docs/instruments/cooling-stock.png)

Five stock boxes hold seven 40 mm square sheets before witness cutting.
This selected size leaves 7.5 mm on each side of a centered 25 mm cut.
Two unpainted copper sheets from one lot have separate destinations.
The aluminium sheet occupies a third box. Each film box has two independent
perimeter frames with a 4.15 mm clear gap. The exploded view separates
the frames and rails for inspection.

![Exploded view of two separately framed sheets and their supports](../../docs/instruments/cooling-stock-layers.png)

```sh
python assets/cooling_scene_assets_v2/stock_holders.py --exercise-stock
```

The contact fixture supports each box across its 14 mm lifting ears,
raises it 17 mm, moves it 92 mm and withdraws at the destination.
`evidence/stock_holders.json` records lot identity, layer positions and
support loads. The boxes start loaded with fixed retainers. This exercise
excludes opening, cutting, gripping loose film and robot navigation.

![Five independently labeled optical witness carriers](../../docs/instruments/cooling-witnesses.png)

The witness rack has a labeled slot for each of five separate specimens.
The v3 optical card selects 25 mm disks and an 18 mm protected field.
Each 36 mm holder supports the outer margin around a 20 mm opening.
The white and black identities start as uncoated 0.5 mm copper blanks.
The finished model adds three estimated 20 µm coats inside a 2.5 mm
masked margin. The polished aluminium witness uses an assumed 0.5 mm stock.

The film witnesses carry two 16 µm nanoporous PE sheets or two roughly
50 µm LDPE sheets, following the materials described in the paper and
supplementary information. The rigid perimeter frames and the use of
6.4 mm spacing for both witness pairs are reconstruction choices.

![Reconstructed perimeter frame and retaining slides for the paired film witness](../../docs/instruments/cooling-film-holder.png)

```sh
python assets/cooling_scene_assets_v2/witness_holders.py --exercise-witnesses
```

The dry exercise opens and releases the slides, lifts the holders by
their ears and returns them to the rack. `evidence/witness_blanks.json`
and `evidence/witness_holders.json` describe separate preparation states.
These tests do not qualify raw stock, spraying, film handling, specimen
exchange at the instrument or compatibility with a measurement port.

![Reconstructed carrier and dock with two aluminium rail test specimens](../../docs/instruments/cooling-carrier.png)

The reconstructed cooler carrier follows the v3 dock envelope of
380 × 380 × 25 mm. Four preset corner stops locate the base rails.
Keeper tabs enter their side slots. A fork engages the two transverse
handles from below. Two spring catches secure the carrier on three seats.
The FTIR tool tray is separate.

![Section through a rail test specimen and its preset retaining tab](../../docs/instruments/cooling-carrier-section.png)

```sh
python assets/cooling_scene_assets_v2/carrier.py --exercise-carrier
```

The two rail specimens measure 340 mm long with 292 mm² of aluminium
per cross section. At an assumed 2,700 kg/m³ the pair weighs 0.536 kg and
the carrier 3.114 kg. The test applies a 10% overload to the closed catches,
then unlocks, lifts and reseats the carrier in the same dock.
`evidence/carrier.json` records support loads, latch overlap and rail motion.
It does not test adjustment, a complete cooler or travel between stations.

![Calibration bath with raised Keithley and USB-TC instrument stands](../../docs/instruments/cooling-calibration-workstation.png)

The selected calibration block is an 80 mm copper cube with a 6.6 × 78 mm
blind RTD bore and eight 1 × 65 mm blind thermocouple bores on a 22 mm
radius. At 8,960 kg/m³ the drilled stock weighs 4.56 kg. Two rails on four
legs support it 80 mm above the floor. The rack and its fixed feet are
reconstruction fixtures with no manufacturer load rating.

![Inspection view of the drilled copper block, probe stop and support rack, with bath walls hidden](../../docs/instruments/cooling-calibration.png)

The [Omega P-M drawing and ordering table, C-83](https://assets.omega.com/pdf/test-and-measurement-equipment/temperature/sensors/rtds/P-Ultra_RTD.pdf)
give the basis for a 6.35 mm sheath with a selected 76.2 mm length to the
thread shoulder. The [supplier listing](https://sea.omega.com/ph/pptst/p-ultra_rtd.html)
also describes P-M-A-1/4-3-1/2-PS-12 as 150 mm. Actual length remains
unconfirmed. An 11.2 mm annular stop sets 65 mm insertion, leaving 13 mm
to the bore floor. The smooth fitting, grip, mass and inertia are estimates.

The nominal final water level is 165 mm from the floor after installation,
5 mm above the block and 6.2 mm below the fitting. Two 500 mm stands put
the lowest instrument terminal edge 50.64 mm above that waterline.
This clearance applies to the selected level and instrument sockets only.

```sh
python assets/cooling_scene_assets_v2/calibration_bath.py --exercise-bath
```

The dry fixture grips the RTD hex, lifts clear of the stop, reinserts and
releases. `evidence/calibration_bath.json` records contact and seating.
The test excludes heavy block placement, TC insertion, cable routing,
liquid displacement, thermal calibration and structural certification.

![Selected ColorMaster cans with removable loose caps and copper-backed coating supports](../../docs/instruments/cooling-coating.png)

Supplementary Note 2 identifies Krylon ColorMaster flat white and black
for three coats on the 50 × 0.5 mm copper disks. The [Krylon catalogue,
pp. 12 and 57](https://images.orgill.com/weblarge/10023/Krylon_3942_Catalog.pdf#page=12)
lists 51502 and 51602 with EZ Touch conical tips. These 12 oz cans are
candidate products. The can dimensions, masses, nozzle spring and 2.2 mm
travel are estimates. The two labeled stands are reconstruction fixtures.
Each supports the copper backside and leaves the optical face clear.

```sh
python assets/cooling_scene_assets_v2/coating_station.py --exercise-coating
```

Opposed pads lift the already loosened caps. Separate probes press and
release the exposed nozzles before the pads reseat the caps.
`evidence/coating.json` records contact loads, motion and copper support.
The exercise excludes latch release, spraying, coating quality and disk transfer.

![A PE support tube on the labeled staging rack beside a vacant locating post](../../docs/instruments/cooling-pe-storage.png)

The temporary stand keeps the white and black assemblies' PE support
tubes separate during underside work. Supplementary Note 2 gives the
76 mm bore and 102 mm outside diameter. The 57 mm tube height, 30 µm
Mylar wrap and 15 mm locating posts are reconstruction choices.
The main assembly has both tubes installed. The inspection rendering
shows one tube parked so that the other locating post remains visible.

```sh
python assets/cooling_scene_assets_v2/pe_storage.py --exercise-slots
```

The separate fixture starts with both tubes on the stand. Opposed pads
grip the wrapped exterior, lift clear of each post and reseat the tubes.
`evidence/pe_storage.json` records post clearance, support loads and release.
The rigid contact model cannot assess Mylar wear or delamination.

![Two unmounted KHR heaters with exposed handling edges and radial leads](../../docs/instruments/cooling-heater-edges.png)

The two Omega KHR-2/2-P heaters are unpowered stock. The
[catalogue example](https://www.acomee.com.mx/catalogos/catalogoso/OMEGA-ENGINEERING%20CONTROLCAT.pdf#page=76)
names this part with pressure-sensitive adhesive, but the table omits
the corresponding power rating. The reconstruction uses 50.8 mm nominal
diameter, the 0.254 mm thickness ceiling outside the lead exit, and two
304.8 mm radial leads. The [Omega instructions](https://assets.omega.com/manuals/M1249.pdf#page=3)
require full contact and prohibit trimming. Centring the sheet over the
50 mm copper disc leaves **0.4 mm radial overhang and 63.33 mm² unsupported**.
Both `heater_checks` report `fit=false`.

```sh
python assets/cooling_scene_assets_v2/khr_heaters.py --exercise-edges
```

The fixture lifts each sheet by two exposed edges and returns it to its
stand. `evidence/heater_edges.json` records grip loads and release.
Sheet rigidity, stand dimensions, wire gauge, bend joints and masses are
mechanical approximations. The test covers handling only. Attachment,
four-wire termination and thermal performance remain unresolved.

![HOBO U30-NRC reconstruction with a hinged door and two latches](../../docs/instruments/cooling-hobo-u30.png)

Supplementary Note 7 names the HOBO U30 series. The five-port U30-NRC is
a reconstruction choice. The [Onset manual](https://www.hobodataloggers.com/content/files/resources-documents/11866-M-U30-NRC-Manual.pdf)
on pages 1–3, 5 and 9 gives the 180.6 × 118.1 × 188.7 mm envelope, hinged
door, two right-hand latches, bottom cable entries and RJ-12 sockets.
The inspection view shows the cable channels removed for routing.
Latch geometry, spring resistance and keyed opening dimensions are estimates.
The [open-door view](../../docs/instruments/cooling-hobo-ports.png) shows the
five sockets and bottom cable paths.

```sh
python assets/cooling_scene_assets_v2/hobo_u30.py --exercise-cover
```

The contact fixture pulls on the secured door, releases both catches,
opens and closes the door, then repeats the pull after relatching.
`evidence/hobo_cover.json` records the responses. The open rendering is
an inspection pose. Geometry checks cover five socket recesses and two
cable paths. Plug retention, sensor identities, power, sealing and data
acquisition remain unverified.

![Ambient air probe inside a ventilated radiation shield](../../docs/instruments/cooling-ambient-mount.png)

[Bhatia et al.](https://www.nature.com/articles/s41467-018-07293-9),
Supplementary Note 4, specifies an Omega P-L-A-1/4-6-1/4-T-6 inside a
ventilated shield about five feet above ground. The [Omega drawing, C-85](https://assets.omega.com/pdf/test-and-measurement-equipment/temperature/sensors/rtds/P-Ultra_RTD.pdf#page=3)
shows the perforated sheath. The model uses its nominal 6.35 mm diameter
and 152.4 mm length, with the vented region centred at 1.524 m.
Bottom entry and shield geometry are estimates from Supplementary Figure 3.
The independent U-shaped fork is a reconstruction fixture under the hex
shoulder. The 1/4 NPT fitting remains unthreaded in this setup.
The [probe and support detail](../../docs/instruments/cooling-ambient-probe.png)
hides the shield to show the sensing openings and removable fork.

```sh
python assets/cooling_scene_assets_v2/ambient_probe.py --exercise-probe
```

Force-limited pads grip the free probe tail and slide the fork aside.
They withdraw and reinstall the probe, return the fork and release both.
`evidence/ambient_probe.json` records the sensing height, support loads
and unintended contacts. The mast is stationary. Cable forces, airflow,
radiative performance and temperature readings are outside the test.

![Paired cooling apparatus with removable aluminium lids parked on independent stands](../../docs/instruments/cooling-baseline-lids.png)

[Bhatia et al., Figure 3](https://www.nature.com/articles/s41467-018-07293-9#Fig3)
describes aluminium covers removed five minutes after acquisition starts.
The inspection view shows them parked. In the mechanical model both rest
on the aperture plates, above the two PE films. An 80 mm disc overlaps the
50 mm opening by 15 mm per side. The [4 mm aluminium stock](https://www.metals4u.co.uk/materials/aluminium/aluminium-sheet/9069-p)
gives an estimated mass of 54.29 g at 2700 kg/m³. Dimensions, independent
stands and edge grips are reconstruction choices. Set
`SCIENCEGYM_LID_DIAMETER_MM` and `SCIENCEGYM_LID_THICKNESS_MM` consistently
for alternative builds. The task binds the default dimensions.

```sh
python assets/cooling_scene_assets_v2/baseline_lids.py --exercise-removal
```

Two force-limited fixtures carry the free lids to separate stands.
`evidence/lid_removal.json` records support loads, peak penetration,
unintended contacts and release drift. This 2.7 s component test omits
the five-minute baseline, robot policy and thermal response.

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
