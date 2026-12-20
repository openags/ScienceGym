# Rebuild the instrument gallery

Each row links a Blender builder and its source references. The models represent instrument exteriors and robot-facing interfaces. Local geometry such as hinge positions and clearances may be estimated from photographs. The gallery does not establish dynamic performance for every instrument.

Run one builder from the repository root with Blender 5.3 on your command path.

```sh
blender --background --factory-startup --python-exit-code 1 --python assets/ika_rct_hotplate_v1/build_asset.py
```

By default, the builder writes to `ScienceGym_hub/asset_builds` beside the repository. Set `SCIENCEGYM_ASSET_BUILD_ROOT` to an absolute directory to change that location. Look under the instrument folder for `geometry/` and `evidence/`. The Agilent 5900 builder writes its contact model to `agilent_5900_icpoes_v1/lab_meshes_extracted/icp_oes/icp_oes.xml` under the build root.

The batch command uses the published builder list below:

```sh
python scripts/build_instrument_assets.py --list
python scripts/build_instrument_assets.py --all
```

Pass instrument directory names instead of `--all` to select individual builds. Use `--blender PATH` if Blender is not on the command path, and `--output-root PATH` to choose external storage. Build logs and temporary caches stay under that output root. `--dry-run` prints the selected commands without running Blender.

## Inspect an instrument

Use Python 3.11 or later and install the viewer dependencies from the repository root.

```sh
python -m pip install -r scripts/requirements-instruments.txt
```

Open a built manipulation model with MuJoCo's interactive viewer:

```sh
python scripts/view_instrument.py --list
python scripts/view_instrument.py analytical_balance
```

Use `--build-root PATH` to select another external asset directory. Double-click a movable part, then hold Ctrl and drag to apply a perturbation; Space pauses or resumes and F1 opens help. The [MuJoCo viewer controls](https://mujoco.readthedocs.io/en/stable/programming/samples.html#simulate) also expose contact forces and joint positions. Viewer snapshots and model dumps stay in the asset's external `viewer/` directory.

For a scene containing G1, set `SCIENCEGYM_ROBOT_ASSETS` to the local Menagerie checkout and add `--with-g1`. This loads the robot geometry and actuators; it does not run a task policy. Export a scene without opening a window using:

```sh
python scripts/view_instrument.py dls_zetasizer --with-g1 \
  --export ../ScienceGym_hub/asset_builds/viewer/g1_zetasizer.xml
```

Exported XML references the original mesh files by absolute path. Keep the instrument build and robot assets available at those paths.

Render a PNG directly with MuJoCo and Pillow. On headless Linux, select EGL with `MUJOCO_GL=egl` before running:

```sh
python scripts/view_instrument.py glovebox --with-g1 \
  --render ../ScienceGym_hub/asset_builds/viewer/glovebox.png
```

![G1 with dual Dex3 beside the floor-mounted UNIlab model, rendered in MuJoCo](instruments/glovebox-g1.png)

### Inspect a sample port or door

Set an instrument hinge in radians or a slide in metres with `--joint NAME=VALUE`. Repeat the option for different joints. The viewer prints instrument joint names at startup. The `instrument__` prefix is optional. Free bodies such as the Cary reference disk stay at their initial poses.

```sh
python scripts/view_instrument.py uv_vis_spectrometer --joint lid_slide=0.344 \
  --lookat 0.18 -0.207 0.264 --distance 0.23 --azimuth 96 --elevation -61 \
  --render ../ScienceGym_hub/asset_builds/viewer/cary_reference.png
python scripts/view_instrument.py vacuum_oven --joint door_angle=1.5708 --joint lever_angle=1.2 \
  --lookat 0.09 -0.25 0.40 --distance 1.25 --azimuth 66 --elevation -14 \
  --render ../ScienceGym_hub/asset_builds/viewer/binder_open.png
```

`--lookat X Y Z` sets the target in world metres. `--distance` is positive in metres. Both angles use degrees, with elevation from −90 to 90. These examples use the standalone bench height. Adding G1 changes the instrument's world position.

Omit `--render` to orbit and zoom around a static pose. On macOS use `mjpython` for this window. Joint and camera options disable physics integration for inspection and cannot be used with `--export`. A posed view does not verify clearance, grasping or motion. Omit all pose and camera options for the regular simulation controls.

## Load contact-driven instruments in MuJoCo

All 49 builders export MuJoCo manipulation models alongside `articulation.json`. The scene loader reads `operation_model.mjcf` relative to that file and namespaces joints, sites and sensors by device ID. Instruments without this field use the existing scene loader. Equipment research files distinguish manufacturer dimensions from estimated travel, spring, friction and counterbalance parameters.

| Operation model | Mechanical interfaces |
| --- | --- |
| IKA RCT basic | Two independently rotating, pressable knobs with spring return |
| Eppendorf 5425 R | Passive safety lid and opposed tube holders; rotor lid removed |
| METTLER TOLEDO XPR205 | Three sliding chamber windows and a load-bearing SmartGrid pan |
| BINDER VD 23 | Hinged door, rotary handle, five spring-return RD4 keys and a removable expansion rack. Push its tab to release the lateral contacts; pull to clamp against the chamber walls. Estimated transmission and forces; door unlatched. |
| Laurell WS-650 | Passive lid and sample chuck; front-loading access without suction |
| Harrick PDC-32G-2 | Graspable hinged door and removable Pyrex sample tray |
| Branson CPX2800H | Loose cover and suspended insert with two grips and a sample support in a dry tank |
| Agilent Cary 5000 with internal DRA-2500 | Chamber cover, spring clamp, 16 mm reflectance port and sample ledge, with a removable 44.45 mm flat PTFE reference disk; estimated backing and contact mechanics |
| Memmert UF55 | Independent rotary handle, right-hinged door and load-bearing shelf; unlocked configuration |
| Ossila L2002A3 | Pull-out sample drawer with a 150 mm tray; loading coordinate at full opening |
| MTI MSK-AFA-III | Hinged top cover, fixed sample platen, guide pusher and removable blade; dry configuration |
| METTLER TOLEDO SevenCompact S220 | Vertically adjustable uPlace holder, removable InLab electrode and hollow fixed beaker |
| Malvern Zetasizer Ultra | Push-button lid release, passive spring lid and latch, cuvette seat and removable cell |
| BioTek Synergy H1 | Fixed ejected plate nest, A1 landmark and downward-open access flap |
| Labconco Protector XStream 110410000 | Vertical sash, separate lift and lowering surfaces, and an accessible worktop; equivalent counterbalance |
| Magritek Spinsolve 80 Carbon | Vertical entry and load-bearing ring for a removable 5 mm tube-and-holder assembly |
| Thermo Scientific HERACELL 150i | Independent outer and inner glass doors, both unlocked, and three sample shelves |
| Quorum Q150T ES Plus | Rear-hinged cover, separate free specimen table and hollow glass cylinder; unlocked loading configuration |
| Thermo Scientific Mini-Mite TF55035A-1 | Split furnace hood, hollow process tube, end supports and removable sample boat; cold, unlatched configuration |
| Formlabs Form 4 | Rear-hinged cover, removable build platform and dry resin tank; carriage parked and latches released |
| J.A. Woollam M-2000XI | Sample chuck with a front finger recess and vacuum-switch contact face; fixed 65° configuration, vacuum off |
| Bruker DektakXT | Hinged enclosure with a horizontal handle and sample chuck in the forward unloading position; measurement head raised |
| DataPhysics OCA 35 | Open 100 × 100 mm sample table and six needle obstacles; motorized stages parked, optional vacuum table absent |
| Renishaw inVia Qontor | Curved enclosure guard, release-button contact and sample stage beneath the objective; mechanically unlocked, motorized stages fixed |
| Thermo Scientific Phenom ProX G6 | Vertical shutter, removable cup-shaped carrier and two support rails; manual loading configuration |
| Rigaku MiniFlex600, sixth generation | Hinged door, removable recessed glass holder and single-sample dock; unlocked, no ASC-8 changer |
| Bruker Magnettech ESR5000 with E8000140 | Optional front standard-tube holder with an end stop and removable 3 mm tube; standard top entry retained |
| BÜCHI Rotavapor R-300 V with B-305 | Removable receiving flask and spring-loaded double-fork clamp; evaporating flask fixed, raised dry configuration |
| MBRAUN UNIlab pro sp 1250 | Floor-mounted cabinet, two upward-turning transfer-chamber doors and bidirectional sample tray; compression screws released |
| Veeco Savannah S200 | Manual top lid and recessed 200 mm wafer seat; service doors fixed, cold configuration |
| TA Instruments Discovery DSC 2500 | Removable 54-position tray, sample pan and reference pan; automatic mechanisms parked |
| TA Instruments Discovery TGA 5500 | Removable transparent cover and hanging pan, with 25 tray positions; furnace and balance arm parked |
| Angstrom Engineering Nexdep Series | Hinged front door and a preassembled laboratory adapter supporting a free 50 mm inert coupon. After an external pad withdrew, the annular rim carried the coupon's 0.04815 N weight for 0.5 s. Adapter dimensions are estimated; fastener operation and coupon exchange are not implemented. The chamber is cold and vented with catches released. |
| Agilent 5900 ICP-OES with SPS 4 | Removable leftmost 60-position rack and one free 16 mm tube. The feet fit recesses in the location mat. The probe stays parked over the rinse station and the spectrometer stays closed. |
| Agilent 1260 Infinity II LC with G7129A Vialsampler | Independent front doors, two freely removable 66-position G7129-60010 drawers and one empty 2 mL vial. The sampler stays idle. |
| ZEISS LSM 900 on Axio Observer 7 (`confocal_microscope`) | Rearward-tilting illumination carrier and a free 76 × 26 mm slide. Mechanical stage 432016-9902-000 and mounting frame K 451341-0000-000 are already installed. The slide retainers stay parked. |
| Opentrons OT-2 (`pipetting_station`) | Lift-up window, 11 deck slots with spring contacts and a removable Corning 3596 plate. The gantry is parked at the rear right. |
| Keithley 2450 (`sourcemeter_smu`) | Nine front-panel keys, terminal-selection key and a navigation wheel with independent press and turn joints. POWER stays fixed in OFF; firmware and electrical switching are absent. |
| Micromeritics ASAP 2020 Plus (`bet_surface_analyzer`) | Thread-coupled nut, captive ferrule and native deformable O-ring, with a free glass tube, empty Dewar and loose cover. The tube initially rests on the deck; the nut is already threaded onto the analysis port. |
| Trotec SpeedMarker 300 fiber 8037 (`laser_scriber`) | Passive lifting hood with a handle, fixed T-slotted table and removable workpiece. The operator supports the hood; the marking head remains parked. |
| Thermo Scientific K-Alpha (`xps_spectrometer`) | The automatic lid stays open on the vented load lock. The empty sample tray and its stage move together as one free body. Three pins locate the assembly with A facing the analysis chamber. |
| Newport Oriel Sol3A 94023A (`solar_simulator`) | Fixed head above a common working plane. The KG3 reference cell, loose 14 mm spacer and 2 mm coupon are three free bodies. |
| DELO DELOLUX 20 A1 (`uv_curing_lamp`) | Stationary lamp over a laboratory support. The loose carrier, module substrate and cover glass move independently. |
| Agilent 8890 GC and 5977C MSD with G4513A (`gc_ms`) | Capped vial in the stationary 16-sample turret. The model separates sample wells from the three auxiliary positions. |
| Agilent 7900 ICP-MS (`icp_ms`) | An empty cup moves freely on the open side tray. The fixed pump and exposed uptake line limit access. |
| Montana Instruments Cryostation s50 (`cryostat_stage`) | Separate lid, window housing, radiation shield cap, shield and dry coupon. The chamber is vented and screws are already out. |
| Enli Technology QE-R (`ipce_eqe_system`) | Front door, recessed pull and free glass coupon on a multifunction platform. Both contact heads stay parked. |
| Thermo Scientific Talos F200X G2 (`tem_microscope`) | Floor-mounted enclosure with a hinged acoustic door and an open horizontal entry bore. |
| Agilent 6470B LC/MS (`lc_ms`) | The unlatched AJS spray chamber swings away from its mount for service. The LC sample inlet is upstream. |

Run the following from the repository root with NumPy, MuJoCo (tested with 3.16.0) and a local MuJoCo Menagerie checkout containing the G1 hand model. Adjust the Menagerie path to your installation. Leave `SCIENCEGYM_LAB_ASSETS` unset when using isolated builds, since matching installed contracts take precedence.

```sh
export SCIENCEGYM_ASSET_BUILD_ROOT="$(pwd)/../ScienceGym_hub/asset_builds"
export SCIENCEGYM_ROBOT_ASSETS="$(pwd)/../robot_models_menagerie"
for asset in xpr205_balance_v1 ika_rct_hotplate_v1; do
  blender --background --factory-startup --python-exit-code 1 --python "assets/$asset/build_asset.py"
done
python -m sciencegym.pipeline.cli_helper_v2 catalog_guide_v2
python - <<'PY'
from sciencegym.assets.articulated_contract import load_articulated_instrument
from sciencegym.backends.mujoco_backend import MuJoCoBackend
from sciencegym.embodiments.catalog import create_embodiment
from sciencegym.schema.lab_scene import BenchIR, DeviceIR, LabSceneIR

scene = LabSceneIR("two_instruments", benches=[BenchIR("bench", (0, .6, .775), (1.5, .9, .05))])
for kind, x in [("analytical_balance", -.36), ("hotplate_stirrer", .36)]:
    art = load_articulated_instrument(kind)
    size = tuple(art["real_dimensions_m"])
    scene.devices.append(DeviceIR(kind, kind, "bench", (x, .6, .8 + size[2]/2),
                                  size, (.55, .6, .65, 1), bool(art.get("door_mechanism")),
                                  port_local_offset_m=art.get("sample_port_local_m")))
backend = MuJoCoBackend()
backend.load_scene(scene, create_embodiment("legged_humanoid"))
print([backend.m.sensor(i).name for i in range(backend.m.nsensor)])
PY
```

The catalog lists `passive_joints` and `interaction_sites` for built instruments. For an existing paper task, use `build_lab_scene_ir(spec, bench_layout="standard", real_scale=True)` to preserve the authored dimensions. Passive lids require external contact. The assisted opening command returns `passive_joint_requires_contact`.

Floor-standing assets declare `support_surface="floor"` and their local bottom coordinate. The standard real-scale compiler places them beside the station's workbench, preserving a separate sample-staging surface. UNIlab uses this configuration; compact and scaled bench layouts do not support it.

The Cary operation model selects the internal DRA-2500 accessory. Its loading coordinate overrides the static cuvette configuration when loaded. The manufacturer manual specifies the reflectance port, spring clamp and sample ledge; cover travel and clamp mechanics are estimates. The UF55 model represents an unlocked door without a latch or compressed seal.

**Measured scope.** A seven-instrument scene compiled with a Unitree G1 and dual Dex3 hands, yielding 59 joints, 43 robot actuators and 12 sensors. In a separate two-instrument check, external pushers moved the XPR205 top window 60.25 mm and depressed the IKA heat knob 0.384 mm over 3,500 steps at 0.2 ms. The example above loads the scene and lists sensors. These component checks do not establish autonomous G1 operation or instrument metrology.

The S220, Zetasizer and H1 also loaded together with G1 and both Dex3 hands: 47 joints, 43 robot actuators and three instrument sensors. Their loading sites match the declared sample ports. In component tests, an external pusher raised the S220 holder 75 mm, and the removable electrode returned to a seat carrying 0.343 N. The Zetasizer fixture opened the lid to 98°, inserted and seated a cell for 4.1 s, closed the latch, reopened the lid and gripped the cell clear of the port. Its spring and latch mechanics are uncalibrated equivalents. The H1 model holds its carrier at the ejected endpoint: a 55 g plate rested on four ledges carrying 0.540 N in total. EJECT-driven travel and Gen5 acquisition are not implemented.

The Labconco, Spinsolve and HERACELL models also loaded together with G1: 46 joints, 43 robot actuators and three sensors. A force-limited fixture raised the Labconco sash 452.75 mm and closed it, with handle-contact peaks of 12.02 N upward and 12.18 N downward. The Spinsolve holder supported its 12.5 g tube assembly for 1.75 s after the jaws released it. Separate probes opened the HERACELL outer and glass doors to 109.39° and 87.74°, and its middle shelf supported a 90 g specimen. These measurements use estimated mechanics and external fixtures. Airflow, NMR acquisition and incubation processes are outside the mechanical models.

The open Quorum chamber accepted a 10 g specimen; the table supported 0.0981 N after the fixture withdrew. In the Mini-Mite test, a torque-limited fixture opened the hood to 97.42° and closed it, while a fork removed and returned the sample boat through the tube mouth. The hood remained under fixture control. Unlocking, hands-free hood retention, vacuum deposition and heating were not tested.

The Form 4 platform slides off its mounting arm with the latch released. A force-limited fixture pulled it out 230.29 mm, returned it and released it; the arm then carried 8.04 N. The model includes a separate empty resin tank and accessible grips. Cover retention, latch operation, robot grasping and printing are not established by this test.

External fixtures loaded the Woollam, DektakXT and OCA 35 sample tables. After release, their support loads were 0.448 N, 0.0981 N and 0.04415 N, respectively. The Woollam lower finger withdrew through the front recess. The DektakXT cover opened to 83.19° under a 10.93 N peak handle force and remained held by the fixture. These models provide loading contacts; powered scanning, vacuum retention and optical or stylus measurements are not implemented.

The inVia fixture opened the guard and placed a slide under the objective; the stage carried 0.07449 N after finger withdrawal. The Phenom carrier and MiniFlex glass holder were inserted, released and enclosed, with final support loads of 1.5696 N and 0.063765 N. The ESR5000 test used the E8000140 front accessory: its removable tube cleared the holder by 17.25 mm and was returned to a 0.02438 N support load. These fixture tests do not implement safety interlocks, powered sample exchange or instrument acquisition. Phenom G6 rail dimensions rely on photographs; no G6 mechanical manual was available.

The Rotavapor receiving flask and fork clamp were removed and refitted by external fixtures; final flask support was 2.362 N. The UNIlab fixture held the outer door open and moved its tray 317 mm before returning a 50 g specimen. Its model omits the gas spring and required a 78.33 N peak door force. The Savannah lid opened to 93.81° and returned; its wafer seat carried 0.53955 N after release. The DSC fixture moved a 50 mg pan from position 00 to 02 while the reference pan remained in its original seat. These are cold mechanical tests; G1 manipulation, vacuum or gas processes and calorimetry remain separate work.

The TGA fixture lifted and withdrew the cover, removed an empty pan, returned it to its original slot and replaced the cover. The slot supported 1.962 mN after release, with no contact against the punch or other obstacles. The test did not use robot-held tweezers or operate the balance and furnace.

The SPS 4 loading test lowered the rack onto the mat, then lowered the tube through both guide plates into row 1, column 3. After external forces were removed, the mat supported 2.659 N and the tube seat supported 0.0589 N. Locator dimensions and guide clearances are estimates. Powered sampling and G1 grasping were outside this test.

The [G7129A manual, pp. 63–66](https://www.agilent.com/cs/library/usermanuals/public/G7129ABUser.pdf) shows drawer exchange by pulling out, lifting the front and lifting the drawer clear. The rear enters first on refitting. A force-limited test opened only the left door and extended P1 by 67.6 mm. After release into P1-A1 and push-back, the vial remained seated, with 0.63 mm of drawer travel and 0.79° of door opening remaining. Full drawer removal, latching and robot grasping were untested.

The [ZEISS system diagram, p. 21](https://asset-downloads.zeiss.com/catalogs/download/mic/3a8e2b42-6dc6-45f5-9dbe-ae81a7f245b8/EN_product-info_Axio-Observer_Bio.pdf#page=21) identifies the stage and frame. In the loading test, a contact fixture held the carrier tilted back by about 31°. A separate external force lifted the slide 90 mm and returned it to the frame. Each side supported 0.0242 N after release. Frame insertion, slide clamping, G1 grasping and image acquisition were outside the test.

The OT-2 test used limited external forces to hold the window open and move the [Corning 96-well plate](https://labware.opentrons.com/corning_96_wellplate_360ul_flat) from slot 1 through the front opening, then back into slot 2. After release, the deck supported 0.3924 N. The right and front contacts deflected 0.21 and 0.27 mm respectively, seating the plate against the left and rear edges. Spring mechanics are estimates. The test covered manual loading only, without G1 grasping or pipetting.

## Select matching labware in a task

The Zetasizer and Spinsolve builders also export named labware variants. Select one in a specimen record's `scientific_properties`; retain its parent `kind` for device compatibility and volume checks.

| Parent kind | `labware_variant` | Exterior envelope | Empty mass |
| --- | --- | --- | --- |
| `optical_cuvette` | `malvern_dts0012` | 12 × 12 × 45 mm | 2.18 g |
| `nmr_tube` | `magritek_spinsolve_tube_holder` | 24 × 24 × 225 mm, including holder | 12.5 g |

For example, set these fields on an optical-cuvette specimen:

```json
{
  "kind": "optical_cuvette",
  "mass_kg": 0.00218,
  "scientific_properties": {"labware_variant": "malvern_dts0012"}
}
```

`build_lab_scene_ir` carries the selection into `DynamicObjectIR.labware_variant`. The MuJoCo compiler uses the exported geometry, centre of mass and inertia without resizing the part or adding the generic tube stabilizer. Build the corresponding instrument first and set `SCIENCEGYM_ASSET_BUILD_ROOT` as above. Tasks that omit the variant keep their existing labware.

These are dry mechanical assemblies with fixed empty masses. The parent capacity checks remain 3,500 µL for the cuvette and 800 µL for the NMR tube; liquid flow and added liquid mass are not modelled. In a 2,500-step G1 scene check, the cell seat and tube-holder ring supported 0.02139 N and 0.12263 N, respectively, with no activated grasp weld. This was a seating check, not a robot insertion trial.

The Keithley input model separates moving keycaps from the housing and printed legends. Force-limited probes depressed the ten keys by 0.294 mm and the navigation wheel by 0.141 mm, then released them. Rim contact rotated the wheel 0.146 rad. Travel, spring rates and terminal-key return are estimates. Neither power-switch latching nor electrical measurements are implemented.

The ASAP cold connector uses MuJoCo 3.16 volumetric elasticity with a 1.4 microsecond discrete integration step. The scene loader preserves its thread constraint and solver settings; scenes without a deformable seal keep their existing integrator. In the isolated connector, a 31 g glass tube moved down 9.46 micrometres during 100 ms without external support. Reversing the nut allowed the tube to withdraw 21.05 mm and clear the nut. These short tests establish load transfer and release, with measurable creep. They do not establish long-term retention or a gas-tight seal. The assembled instrument starts with unloaded hardware and passed a 10 ms gravity-settling check; G1 pickup and insertion remain untested.

![ASAP cold-loading model rendered in MuJoCo: uninserted glass tube on the right deck, empty Dewar and loose cover below the analysis port](instruments/asap-loading.png)

The connector tests run directly under Python after installing the instrument dependencies:

```sh
python assets/micromeritics_asap2020_bet_v1/build_asset.py --connector-hold-ms 100
python assets/micromeritics_asap2020_bet_v1/build_asset.py --connector-hold-ms 10 --withdraw
```

The SpeedMarker test used an independent contact fixture to lift the hood to 43.71 degrees, withdraw a 68 g workpiece beyond the front edge, return it to the table and close the hood. The fixture torque was limited to 22 Nm and each specimen finger to 2 N. Maximum contact penetration was 60.18 micrometres, with no unintended contacts or solver warnings. The hood inertia and travel are estimates; gas springs, powered marking, interlocks and autonomous G1 operation are not covered.

The K-Alpha test applied external forces and torques at the tray assembly's centre of mass. The peak force was 2.524 N. The tray lifted 35.15 mm, moved 170.17 mm toward the operator and returned to contact all three locating pins. The seat carried 2.207 N after release. The cabinet dimensions, pin positions and tray mass are estimates. The model loaded alongside G1 with both Dex3 hands. Robot handling, sample clipping, automatic lid motion, pumping and transfer remain untested.

The [Sol3A manual](https://www.newport.com/medias/sys_master/software/software/h5a/h26/9342467440670/m940x3A.pdf) specifies a 300 mm working distance for the 94023A. The [reference cell manual](https://www.newport.com/medias/sys_master/software/software/he1/h84/9795564470302/M91150V-REV-A.pdf) places the reference and specimen in the same plane. The exact simulator and reference models are reconstruction choices. The support and spacer are laboratory fixtures with estimated dimensions.

In the first exchange, applying force at the centre of the spacer let it tilt and left the coupon 41.1 mm off centre. With a limited levelling torque, the fixture moved the reference aside and carried the coupon 108 mm on the spacer. The coupon received no external guidance. It slipped at most 5.32 micrometres and rested 300.002 mm below the aperture after release. The scene loaded with G1 and both Dex3 hands. The test covered mechanical placement only. Robot grasping, electrical measurements and irradiance calibration remain untested.

The [DELO data sheet](https://www.delo-adhesives.com/fileadmin/user_upload/Downloads/LED_Curing_Lamps_DELOLUX_20_202-en.pdf) gives a 100 × 100 mm exit for the DELOLUX 20 A1. The perovskite task specifies a 65 × 70 mm substrate and a 60 × 65 mm cover. The variant, support and loose carrier are reconstruction choices. The nominal 2 mm separation comes from the manufacturer's intensity reference distance.

A guided pusher moved the carrier 124.82 mm. Both glass pieces moved by friction alone. After withdrawal the cover rested 2.005 mm below the lamp and 2.315 mm off the carrier centre. Its centre differed from the substrate centre by 0.016 mm. The test omitted adhesive, irradiation and curing.

The [Agilent 7693A manual](https://www.agilent.com/Library/usermanuals/Public/G4513-90010.pdf) defines the capped vial dimensions in Figure 44 and the standalone turret positions in Figure 53 and Table 12. The model uses an estimated 3 g empty vial and estimated well geometry. An external force and torque at the cap lifted the vial from position 10 and placed it in position 11. The vial cleared the rim by 11.0 mm during transfer. The well supported 29.44 mN after release. The turret stayed parked throughout. Both instruments loaded alongside G1 with two Dex3 hands. These tests did not exercise robot grasping, injector motion or chemical analysis.

The [7900 site drawing](https://www.agilent.com/cs/library/sitepreparationchecklists/G8400-90020_SitePrepChecklist7900EN.pdf) and [Agilent brochure](https://www.prodkhym.com/pdf/5991-3719EN_7900_ICP-MS_Bro_LR.pdf) show the chassis and side tray. The model uses an estimated tray size and a generic 38 mm diameter cup. An external fixture moved it over the front lip and back to a different point on the tray. The cup cleared the lip by 20.0 mm and rested on the tray with 0.0996 N of support after release. The fixture left the uptake line untouched. No liquid was transferred.

The [Cryostation HC-4 manual](https://assets.website-files.com/6118466f5c775b56d53d49e9/632dd3e429ac0b67b9d53b9d_4100-DOC002_1.1%20%28User%20Manual%20-%20Cryostation%20s-series%20-%20HC-4%20Configuration%29.pdf) specifies the removal order on page 37. In the room-temperature test, bounded external forces and torques lifted the lid, window housing, inner cap and shield in sequence and held them clear. A dry coupon moved off its estimated flat mount and back. After reassembly and release the platform supported 0.0154 N. The test bypassed screw removal, storage of the window housing on its flattened corner and thermal attachment. Both models loaded with G1 and two Dex3 hands. Neither test used a robot grasp.

The [Enli QE-R layout](https://enlitechnology.com/product/qe-r/) places the test device to the right of the reference. We chose a multifunction platform and estimated its dimensions and the door pivot. An external driver opened the door to 96.81°. Opposed jaws moved a 45 × 45 × 2 mm coupon 390 mm forward and returned it to the platform. The door ended 0.15° from closed. The test covered access and placement, leaving probe adjustment, clamping, latching and electrical or optical measurements untested.

The [Talos F200X operating manual](https://www.mcgill.ca/femr/files/femr/talos_f200x_stem_-_basic_operating_manual_v1.3_1.pdf) describes the acoustic door and distinct stages of holder insertion. With an estimated hinge and bore, a force at the frame opened the door to 87.55°. A 14 mm diameter gauge on a test fixture entered 66.70 mm without contact and withdrew before the door closed. This checks straight clearance only. Holder indexing, sealing, evacuation and imaging were outside the test.

The [Agilent maintenance guide, Figure 20](https://sites.cos.unt.edu/~verbeck/LIMS/Manuals/6460_Maintenance.pdf#page=62) shows an open 6400-series AJS chamber. The 6470B hinge geometry and inertia are estimates. A tangential force of up to 1.34 N moved the disconnected chamber through 92.36°. It settled 0.014° from closed after release. Latch operation, sealing, injection and chemical analysis were outside the test. All three tests used external fixtures. Loading these models with G1 does not establish autonomous handling.

## Builders and sources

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
