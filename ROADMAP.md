# Roadmap

Antenna Test Lab: design an antenna, test it in a virtual lab, see where it radiates, put it on a real map to find its range, and check that it survives the wind. For anyone who works with wireless transmission: broadcast, two-way radio, Wi-Fi and cellular, LoRa and other sensors, microwave links, satellite, radio amateurs, students and makers.

Unfinished work only. Remove an item once it works and is tested. Work through the sections in order: each one relies on those before it.

## Goals

| Part of the old program | Becomes |
|---|---|
| Radar Profile tab (echo in every direction) | **Antenna Pattern**: gain in every direction, beamwidth, front-to-back, polarisation, SWR |
| Small Scale Range tab | **Antenna Lab**: the antenna, with walls the user draws and gives materials, to test penetration and shielding |
| Large Test Range tab | **Coverage Map**: range, required power, antenna height and best placement over real terrain |
| Wind Tunnel tab | **Wind Load**: standard wind speeds up to hurricane force on the antenna, mast and guys |
| Model tab | **Antenna design**: parametric sketches, dimensions and extrusions, wires, tubes, dishes, masts, buildings and vehicles |
| (new) | **Fields**: electric and magnetic parts shown apart, power in and out, and interference |
| (new) | **Station**: wiring, power, tuning and the parts list |
| (new) | **Band conditions**: what the sun and the ionosphere allow, by time of day |
| Radar absorber library | Antenna, insulation, building, blocking and shielding materials |

Removed: aircraft wording and flight, defence, offence, every weapon system, the strike game, stealth, radar cross section as a result, and Mach speeds.

### Assumed, unless the user says otherwise

- **Sonar and underwater sound go too.** They are not radio. Water stays as a ground type, because it matters for propagation.
- **Frequencies from 3 kHz to 300 GHz**, the whole radio spectrum in common use. Each method states the part it is good for.
- **US rules first** (FCC). Rules are data tables, so other countries are added as rows.
- **Wind slider 0 to 200 mph (0 to 89 m/s).** Category 5 starts at 157 mph; the rest is room for gusts.
- **Ground-level coverage comes before HF skywave.** Skywave and the sun are section 13.

## 1. Make it its own program

Do this before any build or install: the copied installer still has the old program's ID and would replace the installed Open RCS and Aerodynamics SimLab.

- [ ] **New identity.** New `AppId`, name, folder, exe name and links in `installer.iss`; `OUT`, `OWN`, output names and `VERSION` (start at 0.1.0) in `build.py`; program name in `main.py`; `user_dir()` in `const.py` and `QSettings` in `ui/window.py`, so the two programs do not share settings or autosaves; the release workflow. Done when both programs are installed side by side and neither changes the other.
- [ ] **New project file type** (`.antproj`). Old `.rcsproj` files open for their terrain, models and materials only, with a message that names what was left out.
- [ ] **Rename the package** `rcsrange` to `antennalab`, and `rcsrange_native` with it, in one commit with no other changes. Later merges from `upstream` get harder after this, so first merge anything still wanted.
- [ ] **Unpack and rewrite the notes.** `docs/` holds only `docs.7z`, but `CLAUDE.md` points to the files inside it. Unpack them, keep what still applies (propagation, terrain, weather, layers, airflow) and drop the rest.
- [ ] **README, `CLAUDE.md`, sample project and icon** describe the antenna program. Replace the README's radar screenshots and video once there is something to show.

## 2. Remove what does not belong

**Rule (user, 2026-12-16): every function, module, data table, window control, command and dependency that is not part of antenna testing or broadcast, or being retuned for it, is removed.** When in doubt, remove it: it stays in the git history and in the RCS program. Nothing is kept hidden, switched off or "for later".

Remove from the outside in (window, then calculation, then data), so the program still starts after every step. Where a row says "move first", do that before deleting.

### Every module

| Decision | Modules |
|---|---|
| **Keep**: general tools | `cad`, `const`, `landcover`, `limits`, `loadtime`, `model`, `native`, `procs`, `simplify`, `skin`, `solvers`, `terrain`, `threemf`, `weather`, `backend`; `ui/` `choosing`, `keys`, `plots`, `shape_tools`, `theme`, `view3d`, `widgets`, `window` |
| **Retune**: antennas and materials | `design` (tuning search), `grid` (mesh and cages), `gpu` and `rcs` (dishes only), `looks`, `materials`, `parts`, `pattern`, `sparam`, `sphere`, `stack`, `sweep`; `ui/` `model_tab`, `dialogs`, `studies`, `report_tab` |
| **Retune**: lab and map | `air`, `chamber`, `glow`, `ground`, `physics`, `project`, `report`, `route` (drive tests), `simulate`; `ui/` `radar_tab`, `range_tab`, `glow_panel`, `markers`, `effects` (weather only) |
| **Retune**: wind | `rangewind`, `sky`, `tunnel`, `wind`, `flow`, `fieldcl`; `ui/wind_tab` |
| **Retune**: upkeep | `check`, `main.py`, `build.py` |
| **New** | `antennas`, `nec`, `fields`, `links`, `windload`, `sketch`, `station`, `sun`, with a new window |
| **Remove** | `airview`, `battle`, `crash`, `defence`, `ducts`, `fine`, `flight`, `heat`, `hot`, `ocean`, `openings`, `presets`, `section`, `stealth`, `surfaces`, `thrust`, `tile`, `wslpyfr`; `ui/` `director`, `openings_panel` |

### Steps

- [ ] **Strike game and defence.** `battle`, `crash`, `defence`, `ui/director`, `data/defence/`, `tests/test_battle.py`, the Strike game controls in `ui/range_tab.py`, the item fields `side`, `targets` and `weapon` in `project.py`, shots and bursts in `ui/effects.py`, and the launcher, gun, plane and airstrip markers. Move first: `defence.horizon`, and the parts of `_sees`, `farthest` and `ring` that work out sight lines, weather loss and reach, which section 9 needs.
- [ ] **Aircraft and high-speed flight.** `flight`, `thrust`, `ducts`, `surfaces`, `hot`, `airview`, `section`, `fine` and `wslpyfr`, with `requirements-wsl.txt`, the `wsl-wheels` step in `build.py`, `data/aircraft/`, `adhesives.csv` and their controls in the Model and Wind Tunnel tabs. Move first: `flight.mass_parts` and `volume_centre` (weight and balance of a mast), and roughness data if the drag formulas use it. `wind.py` imports `section`; cut that link first.
- [ ] **Intakes, exhausts, thrust ports and aircraft windows.** `openings` and `ui/openings_panel`. Move first: `body_of`, `painted`, `through`, `scaled` and `turned`, which the rest of the program calls. Holes in an enclosure are made with the CAD tools, and gaps in walls with the wall tool of section 7.
- [ ] **Stealth and absorber design.** `stealth`, `presets`, `tile` with its tile editor, `data/textures/`, `stealth_use.csv`, `cardboard_flutes.csv`, and the reflection-hiding goals in `design.py` and `report.py`. `rcs.py` imports `presets` and `tile`; cut those links first.
- [ ] **Heat and infrared.** `heat`, `sweep.infrared`, the infrared formulas in `physics.py`, `wood_panel_emissivity.csv`, and the infrared view in `ui/studies.py`.
- [ ] **Sonar.** `ocean`, `stack.sound_response`, the sound functions in `physics.py` and `sweep.py`, `data/seawater/`, `sound.csv`, sonar presets, boats, buoys and sonar markers. Keep `air.sea_permittivity`: radio reflects off the sea.
- [ ] **Radar.** Radar types in `data/sensors/presets.csv`, detection chance and `radar_snr` in `physics.py`, echo results in every tab, and who-detects-whom in `simulate.py`. `simulate.py` is nearly all of this: replace it with the link calculation of section 9 instead of editing it down. `rcs.py`, `gpu.py` and `sphere.py` keep only what dishes and patterns use once section 4 works.
- [ ] **Window controls.** Go through every tab, dialog, menu, tooltip, key setting and option. Each one is retuned or removed with its code; none is left greyed out or without effect.
- [ ] **Leftovers.** Functions nobody calls, data tables nobody reads, packages nobody imports (`requirements*.txt` and their files in `third-party-licenses/`), unused Rust and OpenCL code, old citations, sample projects, and the parts of `check.py` that try removed features.
- [ ] **Words.** No radar target, stealth, echo, aircraft, jet, mission, strike, missile, weapon, defence, enemy or sonar in the window, reports, help, data tables or sample projects. Allowed: citation titles, and "aircraft" in antenna-height rules and the aeronautical band.
- [ ] **Done when** no removed module is named anywhere in the code, `main.py check` passes, a search finds none of the words above outside the allowed places, and every remaining module and control can be matched to a section of this roadmap.

## 3. Frequency, power and bands

- [ ] **One radio setting for the whole program.** Frequency, mode, transmitter power, feed line and antenna are set once per station and read by every tab.
- [ ] **Frequency entry** in kHz, MHz or GHz, with wavelength beside it. Now GHz only, with a floor of 1 MHz (`ui/radar_tab.py`).
- [ ] **Band picker** from `data/bands/`, by service. Choosing a band sets the centre frequency; the band edges are marked on every frequency plot. A US table already covers amateur, AM, FM and TV broadcast, CB, MURS, FRS, GMRS, unlicensed, cellular, PCS and 3.5 GHz, each row with its rule.
- [ ] **Services still missing from the table**: marine (Part 80), aviation (87), land mobile (90), point-to-point microwave (101), AWS and 600/700 MHz (27), millimetre wave (30), satellite (25), 6 GHz Wi-Fi (15.407), GPS and other receive-only bands, amateur modes by segment (97.305), then other countries. The EU 863-870 MHz limits were found only second-hand: read ERC Recommendation 70-03.
- [ ] **Rules are advice, with their date.** Show the rule, its section and when the table was made. The program does not say that a station is legal.
- [ ] **Power** in W, dBm or dBW, from milliwatts to the legal limit and above. Shown through the chain: transmitter, feed-line loss, loss from mismatch, antenna gain, then ERP and EIRP. A warning when a band's limit is passed.
- [ ] **Feed lines** `data/feedlines/`: loss against frequency, impedance, velocity factor and power rating for common coax, ladder line and hardline, from the makers' data sheets. Loss includes the extra from SWR.
- [ ] **Receivers**: noise figure, bandwidth and required signal-to-noise by mode (SSB, CW, FM, FT8, digital voice, LoRa), S-meter reading, and outside noise by area type and frequency (ITU-R P.372).

## 4. Antenna engine

The radar engine (`rcs.py`) is physical optics: right for surfaces many wavelengths across, wrong for wires. A 20 m dipole is half a wavelength long, so a new solver is needed. This is the largest piece of work, and sections 5 to 11 depend on it.

- [ ] **Wire solver: nec2++** through [PyNEC](https://pypi.org/project/PyNEC/) 2.4.1: method of moments for wires, with ground. GPL-3.0, the same licence as this program, with a Windows package for Python 3.11 and later. Check that it survives the Nuitka build.
- [ ] **Results**: impedance, SWR against frequency, resonance, bandwidth, current along each wire, efficiency, gain in every direction, polarisation and near field.
- [ ] **Full-wave solver for what wires cannot show** (patches, dielectrics, walls close to the antenna, enclosures): openEMS, [GPL-3.0 or later](https://docs.openems.de/intro.html), with Windows builds. It runs through `solvers.py`. There is no ready package on PyPI; release v0.37.0 is a Windows zip. Check that it holds a Python 3.12 package.
- [ ] **Dishes and large reflectors.** Keep physical optics from `rcs.py`, `gpu.py` and `sphere.py` for these, fed by the antenna's pattern in place of a distant radar.
- [ ] **Ground under the antenna**: perfect, average, poor, sea water, or the ground type at its place on the map. Ground constants by frequency from ITU-R P.527; the present ITU-R P.2040 fits are not meant for HF. Radials and ground rods.
- [ ] **Antenna templates** that size themselves for the chosen frequency: dipole, inverted V, end-fed half wave, off-centre fed, fan dipole, trapped dipole, vertical with radials, J-pole, ground plane, collinear, Yagi, Moxon, hex beam, cubical quad, delta loop, small transmitting loop, log-periodic, helix, patch, horn, dish, phased array.
- [ ] **Wire editor** in the Model tab: wires, tubes, feed points, loads, traps, baluns and insulation, in feet, inches or metres. Import and export NEC files (`.nec`), and import measured or published patterns and Touchstone files (`sparam.py` already reads these).
- [ ] **Matching**: L, pi and T networks, stubs, gamma and hairpin match, baluns and transformers, with a Smith chart.
- [ ] **Antenna tuning search.** Change lengths, spacing and height to best meet chosen goals (gain, SWR over a band, front-to-back, size). Reuse the search in `design.py`.
- [ ] **Checks against known answers**: thin half-wave dipole in free space (about 73 ohm at resonance, 2.15 dBi), quarter-wave vertical over perfect ground (about 36 ohm, 5.15 dBi), and a Yagi from NBS Technical Note 688. These tests are critical.

## 5. Antenna design tab: import and parametric CAD

The present Model tab edits triangles and OpenCascade solids (`cad.py`: basic shapes, prism, loft, join, cut, rounded edges, mirror), but remembers no sketch, dimension or history. It becomes the place where antennas are designed.

- [ ] **Parameters.** Named values with units and formulas (`boom = 0.4 * wavelength`), usable in every dimension. Frequency and wavelength are always there, so a design rescales to another band. Formulas are parsed, never run as code.
- [ ] **Sketches** on a plane or flat face: line, arc, circle, rectangle, polygon, slot, spline, construction lines, trim and offset.
- [ ] **Constraints and dimensions**: coincident, horizontal, vertical, parallel, perpendicular, equal, tangent, symmetric, fixed; length, angle, radius and diameter. Shows what is still free and what conflicts. Solver: [planegcs](https://pypi.org/project/planegcs/), FreeCAD's own, LGPL-2.1 or later, with a Windows package for Python 3.12.
- [ ] **Features** with a history that can be edited, reordered, switched off and rebuilt: extrude, cut, revolve, sweep along a path (bent tube and wire), loft, shell, hole, fillet, chamfer, mirror, linear and circular pattern.
- [ ] **Antenna parts in the same history**: wires and tubes by centreline and diameter, feed points, loads, insulators, ground plane, dielectric slab, boom and mast.
- [ ] **From solid to solver.** Round tubes become wires with their own radius for the wire solver; sheets and dielectrics go to the full-wave solver. Anything that cannot be converted is named, not dropped silently.
- [ ] **Import**: STEP, IGES, STL, OBJ, 3MF (present), DXF, and NEC files. After import: pick units, mark which parts are conductor, insulation or support, and pick the feed. Remove the aircraft steps (which way is the nose, wings, propellers, wheels).
- [ ] **Export**: STEP, STL, DXF, NEC, a dimensioned drawing (PDF or SVG) with a cut list, and Gerber for printed antennas.

## 6. Materials

- [ ] **Antenna conductors**: copper, copper-clad steel, aluminium 6061 and 6063, stainless steel, galvanised steel, brass, bronze, silver plate, solder and braid. Skin-effect loss by frequency. `conductors.csv` starts at 1 MHz and must reach 3 kHz.
- [ ] **Insulation and supports**: PVC, polyethylene, PTFE, nylon, acetal, fibreglass, ceramic, glass, acrylic, 3D-printed plastics (PLA, PETG, ABS, ASA), rope, wood, conformal coating, heat shrink and radome materials.
- [ ] **Building and blocking materials**: drywall, plywood, brick, concrete, reinforced concrete, stucco on mesh, plain and low-E glass, metal roofing and siding, foil-faced insulation, tile, earth, water, and leaves and trees (ITU-R P.833).
- [ ] **Data at lower frequencies.** Most present values are at 10 GHz, and the ITU-R P.2040 concrete and brick fits start at 1 GHz. HF, VHF and UHF values are needed. Where no source exists, mark the value missing, or estimated with its method; never stretch a fit silently.
- [ ] **Shielding: cages, mesh and foil.**
  - Foil and sheet: thickness against skin depth, with seams and gaps.
  - Wire mesh and screen: wire size, spacing, material, and whether the crossings are bonded. Presets for chicken wire, hardware cloth, window screen, copper mesh and welded rebar.
  - Perforated sheet: hole size and spacing. `grid.py` solves this for perfect metal.
  - Whole cage: door gaps, cable entries, grounding, and resonances of the box.
  - Results as shielding in dB against frequency. Low-frequency magnetic fields near the antenna are shielded far less than distant waves, so the two are shown apart.
- [ ] **Retire the radar absorbers** to one "Absorbers and ferrites" group: useful for chokes and chamber walls. Add common ferrite mixes (31, 43, 52, 61) from the maker's data.
- [ ] **Strength, weight, weather and corrosion** for conductors and supports, for section 10. `thermal.csv` already holds stiffness and strength for some metals.
- [ ] **Rewrite `descriptions.csv`, `coverage.csv`, `looks.py` and `data/INDEX.md`** for antenna use.

## 7. Antenna Lab (from the Small Scale Range)

- [ ] **The antenna is the source.** Replace the distant emitter and turntable echo in `chamber.py` and `ui/radar_tab.py` with the antenna in the room, and probes or a second antenna to receive.
- [ ] **Draw walls.** Click to draw a wall on the floor plan; set height, thickness and layers; drag, turn, copy and delete. Doors, windows and gaps. Wall, corner, room and full enclosure presets, placed in front of or around the antenna. Layers come from the same material library as the Model tab (`stack.py`).
- [ ] **Faraday cage tool**: put a box or cylinder of mesh, foil or sheet round the antenna, or round the receiver.
- [ ] **Penetration result** for each wall: passed, reflected and absorbed, in dB and in percent, against frequency and angle; and the signal at each probe with and without the walls.
- [ ] **Field picture** across the room, on any level, with phase, so standing waves and leaks through gaps show. The present map adds powers without phase.
- [ ] **Two methods, labelled.** Quick: rays through layered walls, for walls in the far field and large against the wavelength. Detailed: openEMS, for walls close to the antenna. On HF most rooms are smaller than a wavelength, so the quick method is refused there with the reason, not shown as if right.
- [ ] **Effect on the antenna itself**: change in SWR, resonance and pattern caused by walls, mast, roof or nearby metal.
- [ ] **Check** one wall against the exact layered answer (`stack.flat_response`), and a closed metal box against a leak-free result. These tests are critical.

## 8. Electric and magnetic fields, power and interference

Used by the Antenna Lab, and by the Coverage Map where it applies.

- [ ] **E and H kept apart** as complex vectors (size, direction and phase) from the solver to the screen. Far away they are tied by 377 ohm; close to an antenna they are not, so both are calculated, never one from the other.
- [ ] **Each field has its own switch and opacity**: electric (V/m), magnetic (A/m), power flow (W/m2), and wave impedance E/H. As colour on a plane, arrows, or surfaces of equal strength, with its own scale and colours.
- [ ] **Animation through the cycle**, so standing and travelling waves can be told apart, and a still picture at any phase.
- [ ] **Probes**: E, H, their angle and phase, power density, voltage in a chosen receiving antenna, and share of the exposure limit.
- [ ] **Power controls, input and output**: transmitter power, duty cycle, feed-line loss, mismatch, amplifier and attenuator for each source; received power after the receiving antenna, its feed line and preamplifier. The power budget adds up: input = radiated + lost in each part.
- [ ] **Several sources**, each with its own power, phase, delay, frequency and on/off switch.
- [ ] **Interference, constructive and destructive.** Sources locked to one frequency add as waves: show where they reinforce and where they cancel, in dB against one source alone. Sources on different or unlocked frequencies add as powers. The program says which rule it used.
- [ ] **Interference between stations**: wanted to unwanted signal, adjacent channel, harmonics and intermodulation products that fall in a chosen receiver's band.
- [ ] **Checks**: E/H reaches 377 ohm far from a dipole; a short dipole's near field against the exact formula; two equal sources give +6 dB in phase and a null out of phase; input power equals radiated plus lost. These tests are critical.

## 9. Coverage Map (from the Large Test Range)

Kept as they are: terrain, land cover, water and weather import, ground types, drawing on the map, 3D view and saved results.

- [ ] **Stations in place of sensors and targets**: base, repeater, mobile, handheld, beacon and gateway, each with radio, feed line, antenna, height above ground and heading.
- [ ] **Link between two stations**: received power, S-units, signal-to-noise and margin by mode, with the terrain profile, the curve of the earth, the Fresnel zone and what blocks it. Both directions, because the stations differ. Build on `physics.ridge_loss`, `air.multipath` and `air.path_loss`, which hold the losses one way.
- [ ] **Terrain model.** Offer the Irregular Terrain Model ([NTIA](https://github.com/NTIA/itm), [20 MHz to 20 GHz](https://its.ntia.gov/software/itm)) beside our own. Its licence allows use and changes, with credit to NTIA and a note of what was changed. Below 20 MHz use ground wave (ITU-R P.368).
- [ ] **Coverage picture** over the ground, rebuilt from `glow.py`: signal level, margin, best station, and overlap between stations. Antenna pattern and heading are included. Compute on the graphics card.
- [ ] **Directionality on the map**: the pattern drawn at the station at true heading, and a rotator control that updates the coverage.
- [ ] **Losses on the way**: trees, buildings, rain, gases and the station's own walls from section 7.
- [ ] **Answers to the usual questions**, each with its margin and assumptions:
  - How far does this reach, in each direction?
  - What power is needed to reach that place?
  - How high must the antenna be?
  - Which antenna and heading serve these places best?
- [ ] **Placement search.** Within an area, height limit, power limit and feed-line length, find the best places for one or more antennas, by area covered or by a list of places to reach. Show the best few with their trade-offs, not one answer. Longer feed line costs signal, so it counts.
- [ ] **Drive test**: signal along a route, and import of a measured track (CSV, GPX) to compare with the calculation.
- [ ] **Import and export**: grid squares (Maidenhead), coordinates, KML, GeoTIFF and repeater lists in CSV.
- [ ] **Checks**: free-space loss, a single ridge, flat earth with two rays, and the Irregular Terrain Model's own published test cases. These tests are critical.

## 10. Wind Load (from the Wind Tunnel)

- [ ] **Wind speed in mph, km/h, knots or m/s**, 0 to 200 mph, with the Beaufort scale and hurricane categories 1 to 5 as presets. No Mach number anywhere. Steady wind and gusts, from any direction, with a sweep all the way round.
- [ ] **Low speed only.** Take the hypersonic, shock and lift methods out of `wind.py`, `flow.py` and `tunnel.py`. Keep the airflow picture and streamlines. (The high-speed modules themselves go in section 2.)
- [ ] **Drag by element for tubes, wires and lattice masts.** The present methods have no friction in the air and expect smooth, wing-like bodies, so they give wrong forces on round tubes, where the wind breaks away. Use measured drag coefficients by shape and Reynolds number, with the shelter of one member behind another. Keep the flow solver for dishes, radomes and enclosures, and state its error against measured plates and cylinders.
- [ ] **Wind by height and place**: `rangewind.py` already gives speed over terrain. Take the wind at the station from the Coverage Map or enter it by hand. Design wind speeds and gust factors from ANSI/TIA-222 and ASCE 7, as far as sources allow.
- [ ] **Ice**: thickness on every element, adding weight and area.
- [ ] **Results**: force, turning torque on the rotator, bending at the mast base, guy tension, sag of wires, the weakest member and the wind speed at which it fails or bends for good.
- [ ] **Vibration**: wind speeds at which elements hum (vortex shedding) against their own natural frequency.
- [ ] **Radio effect of wind**: pattern and SWR of the bent antenna, and lost signal from a dish pushed off its aim.
- [ ] **State the limits**: an estimate for planning, not a substitute for an engineer's approval of a tower. Shown with the results and in the report.
- [ ] **Checks**: drag of a cylinder and a flat plate against published measurements, and bending of a simple tube against the exact formula. These tests are critical.

## 11. Pattern view, safety and reports

- [ ] **3D pattern** round the antenna, from `pattern.py` and `sphere.py`: gain in dBi or dBd, total or by polarisation, with the model inside it.
- [ ] **Cuts** by azimuth and elevation on the usual polar charts: gain, beamwidth, front-to-back, side lobes and take-off angle, compared between antennas, heights and frequencies.
- [ ] **RF exposure check**: safe distances by band, power, mode and duty cycle for controlled and uncontrolled areas, against [47 CFR 1.1310](https://www.ecfr.gov/current/title-47/chapter-I/subchapter-A/part-1/subpart-I/section-1.1310). The limits and the exemption formula are in `data/rules/`. Draw the distances in the lab and on the map.
- [ ] **Structure and height rules**: a notice when a height or a nearby airport may need FAA or FCC registration, with the rule named.
- [ ] **Report** from `report.py`: antenna, dimensions and parts list with cut lengths, SWR, pattern, coverage, wind limits, exposure, and every assumption. Command line kept: `simulate` and `report`.

## 12. Wiring, power, tuning and parts

- [ ] **Station wiring diagram**: power source, fuse, switch, radio, amplifier, tuner, meter, balun, arrestor, feed line, antenna and ground, joined by wires and coax. Simple blocks with ratings, not a circuit simulator.
- [ ] **Power sources**: mains supply, battery (lead-acid, AGM, LiFePO4, Li-ion), solar panel with controller, vehicle, USB and PoE. Run time from duty cycle, battery size and solar input.
- [ ] **Wire and fuse sizes**: voltage drop, heating, and fuse against wire size. Connector and coax voltage and power ratings against the SWR in use.
- [ ] **Tuning, hardware**: values for L, pi and T networks, stubs, loading coils (turns, diameter, wire), traps, capacitors with voltage rating, and baluns by core and turns. Nearest standard values, and the SWR that results from them.
- [ ] **Tuning, software**: band presets and tables for automatic tuners, rotators and SDRs. Reading a NanoVNA or other analyser to compare measured with calculated SWR. Anything that would make a radio transmit asks first.
- [ ] **Grounding and lightning**: bonding, arrestor and ground rod on the diagram. Sizes from the electrical code (NEC Article 810) once a current edition has been read; until then the figures are marked unverified.
- [ ] **Parts list** from the design: wire and tube cut lengths, insulators, hardware, connectors, coax and electronics, with quantity, spares and weight. Export CSV, and the layouts suppliers accept for upload.
- [ ] **Suppliers.** Parts lists work without any supplier account. Each user enters their own keys, kept in Windows' credential store, never in a project file or in this repository. No scraping of shops' pages.

  | Supplier | What is offered | Consequence |
  |---|---|---|
  | [Digi-Key](https://developer.digikey.com/documentation) | Product search and prices by API, OAuth sign-in, daily limits | Each user registers their own application. The [agreement](https://developer.digikey.com/api-user-agreement) asks for credit to Digi-Key, and approval before data is shown on other websites |
  | [Mouser](https://www.mouser.com/api-search/) | Search API by keyword and part number: 50 results a call, 30 calls a minute, 1,000 a day | Each user requests a key. Terms page could not be opened: read it before coding |
  | [McMaster-Carr](https://www.mcmaster.com/help/api/) | API for approved customers only, with a client certificate; no search; each product must be subscribed to | No general catalogue link is possible. Offer part-number fields, a link to the product page, and import of STEP files the user downloads. API support only for a user who has been approved |

## 13. The sun, the ionosphere and band openings

Which HF bands work depends on the sun: more sunspots raise the highest usable frequency, flares black out the lower HF bands in daylight, and magnetic storms spoil paths near the poles.

- [ ] **Band conditions now**: for each band, by day and by night, with the reason in plain words. From NOAA's Space Weather Prediction Center: solar flux (F10.7), planetary K index, X-ray flux, and the R, S and G storm scales. The feeds need no account (checked 2026-12-16; addresses in `docs/RESEARCH.md`). Fetched only when asked, kept with their time, and marked when old.
- [ ] **Time windows**: when each band opens and closes for a path or an area, over the day, the month and the year, with sunrise, sunset and the grey line.
- [ ] **Solar cycle**: choose a date years ahead; use NOAA's predicted sunspot numbers with their range.
- [ ] **Blackouts**: NOAA's D-region absorption map (D-RAP) on the world map, and loss on a path crossing it.
- [ ] **Method for paths.** ITU-R P.533-14 (in force) or VOACAP. The licence of ITURHFProp and of VOACAP is still unconfirmed: use neither's code before it is. Writing our own from the published recommendation is the fallback.
- [ ] **Where and when a band is open** for this antenna, with its own take-off angles. World map, and near-vertical paths (NVIS) for regional contacts.
- [ ] **Other effects of weather and sun**: tropospheric ducting on VHF and UHF, sporadic E, meteor scatter and moonbounce, as notes first; sun noise in a dish pointed near the sun.
- [ ] **Critical tests**: sunrise and sunset, and the solar angle, against published almanac values; readers of the NOAA feeds against saved copies.

## 14. Carried over

- [ ] **Progress readout for long calculations.** Overall percentage, step percentage, the step's name, work done and left, and time left from the rate so far. One structured progress message for every long job (`window.start`, `Job.progressed`).
- [ ] **Memory growth and priority in long runs.** A long detailed run grew by about 1.4 GB a minute and ran at RealTime priority. Find both causes before `sphere.py`, `gpu.py` and `limits.py` are reused.
- [ ] **User guide** rewritten once sections 4 to 11 work, with one worked example: design a 2 m Yagi, test it behind a wall, place it on the map and check it in a storm.
