# Roadmap

Everything listed here is unfinished. Finished features are removed, so what the program does today is in [README.md](README.md). Where each unfinished feature will go in the window is in [UI.md](UI.md), and the equations are in [docs/PROGRAM_NOTES.md](docs/PROGRAM_NOTES.md).

Where part of a feature exists, the line says what works now. The current priorities are:

1. Airflow accuracy, including the effect of open intake and exhaust passages ([section 10](#10-wind-tunnel)).
2. Radar accuracy and the virtual chamber ([section 4](#4-radar-calculation)).
3. Kinematic line/spline paths and step-by-step range simulation ([section 6](#6-flight-path-and-timeline)).
4. Sensor models ([section 5](#5-radar-range-and-sensors)).
5. Ground types, rivers, local weather and rough wind on the range ([section 15](#15-range-ground-water-and-weather)).

Aircraft geometry stays static. Control surfaces, engine operation and thrust calculation are out of scope.

**Remaining 0.1.2 focus:** wind-tunnel profiling and turbulence, marked **0.1.2** below. The other 0.1.2 requests are finished and listed in [README.md](README.md).

**Next version: 0.1.4.** The window rework requested on 2026-12-13 is finished and listed in [README.md](README.md); the 0.1.2 wind-tunnel items carry over.

**Contents**

- [1. Shape editing and import](#1-shape-editing-and-import)
- [2. Windows, thrust ports and intakes](#2-windows-thrust-ports-and-intakes)
- [3. Layers and textures](#3-layers-and-textures)
- [4. Radar calculation](#4-radar-calculation)
- [5. Radar range and sensors](#5-radar-range-and-sensors)
- [6. Flight path and timeline](#6-flight-path-and-timeline)
- [7. Sonar](#7-sonar)
- [8. Heat and infrared](#8-heat-and-infrared)
- [9. Metamaterials and design search](#9-metamaterials-and-design-search)
- [10. Wind tunnel](#10-wind-tunnel)
- [11. Measurement and release](#11-measurement-and-release)
- [12. Missing material data](#12-missing-material-data)
- [13. Checks not yet done](#13-checks-not-yet-done)
- [14. Libraries for this work](#14-libraries-for-this-work)
- [15. Range ground, water and weather](#15-range-ground-water-and-weather)

## 1. Shape editing and import

**Import**

- [ ] Wrap a mesh that has large missing areas. *Now: every hole gets a flat or a pointed lid, whatever its size, and the widest one is shown.*
- [ ] Name an aircraft's front after an import. *Now: the +x side is the front until you choose another.*
- [ ] Colours and materials of 3MF files. *Now: only the shape and its size are read.*
- [ ] Choose the edge-wave method from radius ÷ wavelength. Sharp-edge theory stops being valid as the radius approaches a wavelength. *Now: a warning when a curve's radius is below a wavelength.*

## 2. Windows, thrust ports and intakes

- [ ] Coatings on the bars of an intake grid. *Now: bars are bare metal, or resistive with a resistance that changes through the depth.*
- [ ] See-through shells: the delay in the sheets, the echo of their far walls, and bounces between shell and contents. *Now: parts inside a cardboard or similar shell echo, less the loss on both ways.*
- [ ] A measured echo of a cardboard or foam drone to compare with. *None was found.*
- [ ] Follow radar that passes through a window into the body. *Now: what lies behind is metal, an absorber, or open with no echo from inside, with a note.*

**Done when:** an open box-shaped recess matches a published result. *Now: it matches an independent calculation from waveguide modes to within about 3 dB, and reads high.*

## 3. Layers and textures

- [ ] Presets that are still missing, with the reason for each in [presets.csv](data/textures/presets.csv):
  - Cut-off pyramids of iron alloy in PLA: no material values
  - Chamber wedges: no spacing
  - Plain rubber tile for scale models: no loss figure
  - Alberich tile: no hole sizes. Holes sealed inside a layer can already be calculated
- [ ] Bring the iron-filled pyramid and honeycomb presets to within 5 dB of their published results. *Now: they use a similar iron-filled rubber, because the paper gives no values for its own material, and the program says so.*
- [ ] Relief on metal closer than about 0.1 of the reflected wave
- [ ] Side lobes of a pattern in multiple bounces on the graphics card. *Now: the processor does it, which is slower.*

**Done when:** a two-layer textured tile matches openEMS within an agreed tolerance, and each preset comes within 5 dB of its published result over its tested range.

## 4. Radar calculation

**Virtual radar test chamber**

- [ ] Live turntable previews for the whole model, geometry only, and an isolated material tile. *Now: Radar Test previews one angle after each change and scans the turntable on request, in a 20 m chamber with the model fitted to a centred 1 m test volume. The tile stands upright, face on to the radar at 0°. Results that go stale during a calculation are discarded.*
- [ ] The chamber map with phase, so the fringes where the wave and the echo meet show, on more than one level, and with the power that passes into the model followed inside. *Now: Map the chamber adds the two as powers on the level plane through the model, marks the shadow, and the model can be coloured by the share each face absorbs (tested against the radar equation and a Salisbury screen).*

- [ ] Johansen's correction for finite-length strips on flat faces
- [ ] Coated edges, using impedance-wedge coefficients. *Now: approximated and labelled.*
- [ ] Creeping waves and surface travelling waves. *Now: left out. The largest error found was 5 dB, at single frequencies on a ball with a 3 mm low-loss coat. Coats that absorb, and bare metal, are within 0.5 dB.*

## 5. Radar range and sensors

- [ ] Spinning parts of an object, such as rotor blades. *Now: whole objects spin, with their Doppler spread.*
- [ ] Replace the educated guesses in [systems.csv](data/defence/systems.csv) (locations starting "Estimate:") with published figures: most reaction times, the times between shots, a team's spare missiles, gun burst lengths, and the speeds of S-500, NASAMS 3, Pantsir-SM, KS-19, Buk-M3 and the Pantsir gun. Check the Buk-M3 speed and kill figure (90 to 95%) and the Patriot launcher load on the page text, since they were seen only in a summary.
- [ ] Kill figures for more systems. Only Pantsir-S1 has one (57E6, 70 to 90%); figures that count hits, not kills, are not used. *Now: every other shot that arrives destroys the aircraft.*
- [ ] Shots that slow down (shells) or speed up (missiles), and the time a laser needs to burn through. *Now: straight flight at the top speed, and lasers act at once.*
- [ ] Ground echo by terrain type, which can hide a target. Needs measured data: Billingsley and Larrabee 1991 for land. Open alternatives to try: Billingsley 2002, MIT Lincoln Laboratory TR-958, low-angle X-band ground clutter amplitude statistics ([DTIC ADA410042](https://apps.dtic.mil/sti/pdfs/ADA410042.pdf)), from the same measurement programme. The PDFs in `sources/` do not have these tables (one is on shorelines, one on weather radar, one a 2026 review of ground surveillance radars)

**Sensor models.** *Now: one simple marker for each kind, with no base. Defences have one marker for all classes.*

| Sensor | On land | On water |
|---|---|---|
| Radar (active) | Dish | Dish on a small boat |
| Receiver (passive) | Antenna | Antenna on a buoy |

- [ ] The four models above. The kind of site under the sensor picks the land or water version. Sonar keeps its marker.
- [ ] A square base for land sensors. Its sides rise from the ground, whatever its slope, until the top is a full level square, and the dish or antenna stands on that. The sensor's height is measured from the top of the base.

**Done when:** a base stands level on a 30 degree slope.

## 6. Flight path and timeline

For aircraft and radar. Sonar is left out.

**Path**

- [ ] A grid that grows to hold the whole path and every ring. *Now: it covers the longest range limit and the starting positions, so a long path can leave it.*

**Step-by-step run**

- [ ] Calculate only the present moment as the aircraft flies, and keep each finished step. *Now: the whole path is calculated before playback.*
- [ ] Keep, for each step: position, heading, the echo toward every sensor, and the state of every sensor
- [ ] Draw the flown part of the path coloured by echo. Holding the pointer over a point shows the echo there toward each sensor, and the time.
- [ ] Changing the path ahead keeps the part already flown. Changing the model, its layers or a sensor clears it.

**Timeline**

- [ ] Time of flight on a timeline with a handle to drag. Behind the aircraft it shows the kept results. Ahead it shows the planned position, marked "not calculated yet". *Now: a slider and detection strips over a finished run.*
- [ ] Markers for: entering and leaving each ring, detected and lost, and spikes in the echo. Each has its own shape, a name and the sensor concerned, and jumps to that moment when clicked.
- [ ] What counts as a spike, as radar cross-section measurements are summarised: the median over a sliding window of aspect angle (5 degrees). A spike is a peak that lifts the signal over the detection threshold while that median stays below it, that is, a glint that causes a detection

**Done when:** a step-by-step run gives the same echoes and detections as a full run. Line and spline routes with three height modes, draggable handles and the way on after the end are finished and tested (tests/test_route.py).

## 7. Sonar

**Target**
- [ ] Textured layers: include scattering between neighbouring points. *Now: each point is treated as flat, which suits gentle relief only.*
- [ ] Edge waves for real materials. *Now: exact for ideally hard and soft surfaces, approximate otherwise, with a warning.*
- [ ] Internal resonances of shells and solid objects

**Depth**
- [ ] Use pressure-dependent properties where data exists

**Water**
- [ ] Seabed echo by type. Needs measured data: Chotiros 2006. Open alternative: the seabed scattering model by sediment type in the APL-UW High-Frequency Ocean Environmental Acoustic Models Handbook, TR 9407 (1994), section 4 ([DTIC ADB199453](https://apps.dtic.mil/sti/pdfs/ADB199453.pdf)); background in Jackson, models for scattering from the sea bed ([IOA](https://www.ioa.org.uk/system/files/publications/DR%20JACKSON%20MODELS%20FOR%20SCATTERING%20FROM%20THE%20SEA%20BED.pdf)). *Now: the loss at each seabed bounce is a typed value.*

**Done when:** elastic spheres match Faran 1951, and results agree with published BeTSSi benchmark cases. Hard, soft and absorbing fluid spheres already match the exact solutions.

## 8. Heat and infrared

- [ ] Heat spreading sideways along the model. *Now: heat moves through the stack only.*

**Fast flight.** *Now: friction by surface finish and skin temperature, heat soaking in along the path, growth of skin and layers, seven kinds of failure with time, speed and temperature, and the echo of the warm, grown model.*

- [ ] Peak heat at a sharp nose or leading edge. *Now: the temperature there is right for long flight, but the rate of warming comes from a flat plate at the nearest distance calculated, 1% of the length.*
- [ ] Smooth (laminar) air near the nose, which warms the skin less. *Now: turbulent from the nose on, the hotter case.*
- [ ] Air that speeds up and slows down over the body, from the airflow result. *Now: the speed and pressure of the free air are used everywhere.*
- [ ] Each part of the body growing with its own temperature, and bending where one side is warmer. *Now: the whole model grows evenly, by its average.*
- [ ] Suction of the air on the layers, which can pull them off. *Now: only the stress from uneven growth is checked. The aircraft's own structure is taken to hold.*
- [ ] Slow stretching (creep) and weakening over many flights
- [ ] Check of the friction formulas against measurements above Mach 1 (NASA TN D-5089, NACA TN 4299). *Now: compared with one formula only.*

**Done when:** the skin temperature along a flight matches a published flight or wind-tunnel measurement within 10%.

## 9. Metamaterials and design search

- [ ] Layers that differ by direction (4×4 matrix), for wood grain and carbon fibre
- [ ] Calculate a metamaterial from its metal pattern. *Now: its ε and μ come from imported S-parameters or typed values.*

**Done when:** the Landy absorber's published peak near 11.5 GHz is reproduced.

## 10. Wind tunnel

Air only, with no sonar, from a stationary condition to Mach 2.3. Aircraft geometry stays static. Engine power, fuel and thrust are out of scope.

**0.1.2 performance and visualization**

- [ ] **0.1.2:** Add turbulence to the wind-tunnel animation when the solver provides a defensible turbulence field. *Now: the solver does not provide one.*
- [ ] **0.1.2:** Profile Quick and Fine runs, model and tile loading, viewport rendering, tile-stack preview and propagation, GPU use, and terrain responsiveness; optimize measured bottlenecks. Add a compiled backend (including Rust) where benchmarks show it is worthwhile (user approved, 2026-12-12). *Now: `native/` (Rust, on by default, numpy fallback, View menu switch) builds turned parts, clouds, airflow dashes and terrain brush strokes. Range animation frame 46 → 2 ms (batching; Rust and numpy equal); 2,000 brush strokes on 10,000 points 130 → 2 ms. Still to profile: Quick/Fine runs, tile-stack preview, GPU use. Model import (2.2 s for 0.7 M faces) is spent in trimesh.*

**Accuracy.** How our methods differ from other programs, with the tests behind each item, is in [PROGRAM_NOTES.md](docs/PROGRAM_NOTES.md#wind-tunnel-how-other-programs-differ). Largest effect first.

- [ ] Detailed method: correct the pressure at curved walls (Dadone and Grossman 1994). *Now: the wall acts as a flat mirror. On a NACA 0012 section this costs 4 to 9% of the lift, depending on cell size. It is the likely main reason unswept wings read low, but the fix has been tried in 2D only.*
- [ ] Detailed method: move the outer boundary further out, or give it the aircraft's own circulation (Thomas and Salas 1986). *Now: 12 body lengths away. It costs another 3 to 4% of the lift on the same section.*
- [ ] Lift lost to friction along the whole span, and in the detailed method. *Now: the quick method takes it from one section, at a quarter of the span. The detailed method leaves it out and says so: on a section that is 13 to 19% too much lift, hidden today by the two errors above.*
- [ ] Wing section: solve the air and its boundary layer together, with the wake included, as XFOIL does. *Now: they take turns, and the wake is left out. Lift is 5 to 11% high, and above 8 degrees the two often do not settle, so friction's effect on lift is dropped.*
- [ ] Detailed method: friction from a turbulence model (Spalart and Allmaras) with a wall formula, as in Berger and Aftosmis 2012. *Now: the quick method's formulas. Without it, stall and shock-induced separation are not shown. It is also the likely cure for the 65 degree delta wing, where the extra lift sits at the trailing edge.*
- [ ] Tunnel turbulence as an input that moves the point where smooth flow ends. *Now: one fixed formula (Michel), or a rough strip.*
- [ ] Finer cells only where the air changes fast. *Now: fine cells fill a whole box around the model.*
- [ ] Use the normal force printed in NASA TM-4645 (Appendix D, run 84) in place of the figures read from its graph. They agree within 0.003.
- [ ] Upright fins in the quick method. *Now: partly left out, with a note. The detailed method includes them.*
- [ ] Runs on the processor with as many cells as on the graphics card. *Now: 25 times fewer, which is too coarse for thin wings.*

**Surface airflow and vortices.** *Now: pressure in colour, airflow lines, and arrows for the whole air force and lift.*

- [ ] **Lift** in colour: the upward force on each part of the surface, with a curve of lift along the span. Parts that push down are marked.
- [ ] **Forward force and drag** in colour: which parts of the surface pull the model forward and which hold it back
- [ ] **Turbulence** in colour: smooth, turbulent, or broken away from the surface, each with its own pattern. The wing-section boundary layer supplies this first, and the turbulence model replaces it later.
- [ ] **Vortices** in the air around the model, found with the Q-criterion (Hunt, Wray and Moin 1988). Detailed method only

**Done when:**

- In 2D without friction, the NACA 0012 at 4 degrees is within 2% of the panel method's lift at Mach 0.3 and 0.6, gets closer as the cells get finer, and has less than 0.001 of false drag.
- The NACA 0012 with friction is within 3% of Ladson's lift up to 10 degrees, and stalls within 1 degree.
- The 65 degree delta wing is within 10% of the NASA figures. NASA's own uncertainty there is 0.012.
- The two methods agree within 5% at Mach 0.3 to 0.6 on every wing tested.
- The lift shown on the model adds up to the total lift.

## 11. Measurement and release

- [ ] Windows installer: try an install and uninstall on a clean PC. *Now: GitHub builds the setup on each `v*` tag ([release.yml](.github/workflows/release.yml)); it uninstalls the previous version first and installs per-user into the same folder. 0.1.4 to be installed over a fresh machine state here; a clean second PC is still untried.*

## 12. Missing material data

Never fill a gap with a guess. Sources to try are in [coverage.csv](data/materials/coverage.csv), [docs/REFERENCES.md](docs/REFERENCES.md) and [docs/SOURCES.md](docs/SOURCES.md).

**Radar**

| Status | Materials |
|---|---|
| Nothing found yet | Papier-mâché, hickory, polyurethane, solid silicon carbide and boron carbide, reinforced concrete, indium tin oxide window film, and the resistance of gold film on a real canopy |
| Needs conductivity | Steel, stainless steel, brass and galvanized steel by alloy, with permeability for steel. Graphite by grade |
| Source known, values not entered | Paper, balsa, iron, graphene, polycarbonate, polypropylene, HDPE, expanded polystyrene, polyester resin, 3D-printed plastics, rubbers, ferrites |
| Similar material used instead | Birch plywood, white oak, tempered glass |
| Incomplete | Laminated-glass film (PVB) and aramid honeycomb: no loss figure. Porcelain and mullite: 1 MHz only. Cardboard: 0.5 to 3 GHz only, and held at its 3 GHz value above that, with a warning. Carbon fibre and silicon carbide fibre: near 10 GHz only |

- [ ] Any share of powder in an absorber, between the shares measured. *Now: black iron oxide at 27 and 60%, and carbonyl iron at 50, 60 and 70%, as separate materials.*
- [ ] Measured values for carbonyl iron in epoxy and black iron oxide in silicone. *Now: estimated from the version in the other binder.*
- [ ] Silicone versions of the carbon nanotube epoxy and of the glass and quartz laminates. *Now: epoxy or cyanate only. The nanotubes form a conducting network that the estimate for powders does not cover.*
- [ ] Absorbers known or suspected on stealth aircraft that still have no values: ferrites, carbon-coated honeycomb, silver-filled polyurethane, and the F-117 sheets. The list, with how sure each one is, is in [stealth_use.csv](data/materials/stealth_use.csv)
- [ ] Moisture as an input for wood, paper and cardboard. *Now: dry and moist samples are separate materials.*

**Heat and strength.** What each material lacks is shown in the window, and a stack with a gap is never called safe.

| Material | Missing |
|---|---|
| Rexolite, floor, wall and roof tiles, plywood, chipboard, plasterboard, PVB, silicon carbide fibre, nanotube epoxy, carbon foam, black iron oxide in epoxy, tile rubber | Everything |
| Pine and mahogany | Everything. *The other woods have values* |
| Materials named "(ITU)", except concrete | Everything. Each stands for a whole class, so use the named brick, marble or wood instead |
| Cardboard | Expansion, strength, highest temperature. Corrugated: everything |
| Granite, marble, red brick | Highest temperature |
| Carbon fibre IM7/977-3 | Expansion, stiffness, strength, heat. *Now: temperature limits only* |
| Carbonyl iron and black iron oxide in silicone | Expansion, stiffness, heat. *Now: strength and limit of a similar sheet* |
| Carbonyl iron in epoxy | Expansion, stiffness, strength, heat. *Now: the temperature limit of the bare epoxy* |
| E-glass, quartz and cyanate laminates, their resins, aramid honeycomb | Strength and stiffness. Expansion and heat for all but E-glass |
| Nylon, PVC, porcelain, solid gold | One of density, heat capacity and conductivity, so heat soaking in cannot be followed |
| Alumina 96%, zirconia, LE101 ceramic | Highest temperature |
| Titanium A-110AT | Strength above 21 °C |
| Most other metals, plastics, ceramics, glass, wood and stone | Stiffness and strength above room temperature |

- [ ] Data sheets found but not opened: Toray BT250E-1 and EX-1522 (the site refused the download), DTIC AD0813758 (7039)
- [ ] A glue for skins hotter than 260 °C, and the peeling energy of glues when hot or cold. *Now: two glues, each with one figure from a test at room temperature.*
- [ ] The glue as a thin layer of its own in the echo. *Now: left out, because neither maker gives radar values.*
- [ ] A measurement of the roughness of pumice. *Now: a guess.*
- [ ] Permittivity and loss when hot. *Now: alumina only, to 400 °C. Every other layer keeps its cold values.*
- [ ] Check [finishes.csv](data/aircraft/finishes.csv) against the page of the Missile DATCOM manual. *Now: read through a search result.*

**Infrared**
- [ ] Emissivity for anything other than wood panels and window glass. Without it the skin is taken to lose no heat by glowing, the hotter case

**Sound**
- [ ] Density, compression and shear wave speeds, and absorption. Only one tile rubber has any, so other layers have no effect on sonar until values are typed in. Try Selfridge 1985 first. The tables found online list compression speed without shear speed or density
- [ ] Change with temperature and pressure, above all for rubbers, plastics and foams
- [ ] Pressure at which each material crushes. The program warns once a value is typed in
- [ ] Check the water ratings against product data. They are starting assumptions, and sonar refuses to run on an outer layer that is not rated waterproof

## 13. Checks not yet done

| Check | Compare with |
|---|---|
| Flat plate at wide angles | Full-wave solution in Bempp-cl |
| Wedge | Sommerfeld and Macdonald exact solutions |
| Corner reflectors | Baldauf 1991 measurements. *Now: peak formulas only* |
| NASA almond, ogive, double ogive, cone-sphere | Woo 1993 measurements |
| Simple shapes | Open RCS and POFACETS, same inputs |
| Textured tiles | openEMS |
| Landy absorber | Landy 2008 |
| Elastic spheres in water | Faran 1951, Foote 1982 |
| Submarine-shaped target | BeTSSi benchmark |
| Coated and textured surfaces | Published measurements |
| Seawater equations | The original papers. Coefficients were entered from memory |
| Intake grids | Whitbourn and Compton 1985 |
| Box-shaped recess | A published cavity measurement |
| Uncovered intakes with an S shape, and off the nose | Chung and Tuan 2021; Wong 2006 |
| Cambered and thick wing sections | NACA report 824 |
| Detailed method without friction, in 3D after the wall fix | The quick method, and a published Euler solution |
| Lift, drag and stall of a section | XFOIL, same inputs |
| Skin temperature in fast flight | A published flight or wind-tunnel measurement |
| Friction above Mach 1, smooth and rough | NASA TN D-5089, NACA TN 4299 |
| Delta wing above Mach 0.4 | NASA TM-4645 |
| Compiled program | A PC other than the development one |

## 14. Libraries for this work

| Job | Library | License |
|---|---|---|
| Full-wave surface reference, also for sound in fluids | [Bempp-cl](https://github.com/bempp/bempp-cl) | MIT |
| Solid shapes, sketches and outlines | [OCP](https://github.com/CadQuery/OCP), already in use | Apache-2.0 |
| Wing-section reference | [XFOIL](https://web.mit.edu/drela/Public/web/xfoil/) | GPL |
| Full-wave volume reference | [openEMS](https://github.com/thliebig/openEMS) | GPL-3.0 |
| Sound in elastic solids, reference | Not chosen | |

## 15. Range ground, water and weather

Requested 2026-12-12. A rough simulation, far coarser than the wind tunnel: seconds, not minutes. Imported and hand-made features share one data layer, so nothing is held twice.

**What exists now.** `terrain.Site` holds heights (`map`, a `HeightMap`, plus brush `strokes`), one ground type for the whole range (`ground`, from `air.GROUNDS`, used for radar bounces), and one `weather` dict (`air.CLEAR` keys: temp, humidity, rain, fog, cloud ...). Defences that are not active radar already need a clear line over the terrain (`simulate._answers`, `ridge_loss`), and lasers, optical and infrared weapons already lose range in haze, fog, cloud and rain (`defence._sees`, `air.light_loss`). `HeightMap` does not keep the latitude and longitude it came from: `terrain.fetch_map(lat, lon, ...)` and the GeoTIFF reader know them but drop them. Brush strokes: `Site.stroke`, drawn in `range_tab.py`. Path drawing to reuse: `route.py` (splines) and the waypoint tools in `range_tab.py`.

**Order of work.** Each step is usable on its own.

1. [ ] Ground-type layer: a grid over the range (same extent as the height map, or the drawn grid when there is none) holding one ground type per cell. Types: grass, crops, shrub, forest, rock, sand, snow and ice, town, wetland, water. Each type gives: roughness length z0 (for wind), radar ground material (an `air.GROUNDS` entry or a new ITU one), and whether it blocks sight and how high (forest, town). *Now: one ground type for the whole range.* Save it in the project file with the heights.
2. [ ] Lasso tool in the Site panel: draw a closed shape, pick a ground type, and fill the cells inside. Undo, like brush strokes. Forest and rock areas get scattered low-poly trees and rocks (built in code, as `ui/markers.py`), a few hundred at most, drawn as one mesh.
3. [ ] Trees and town block lines of sight up to their height: add the cover height to the profile used by `ridge_loss` for defences, lasers and radar.
4. [ ] River: draw a path (line or spline, as routes), set a width and a depth below the lowest ground point along the path. The channel is cut into the heights (a new stroke kind, so it can be undone) and marked water in the ground-type layer. No flow. Water cools the air above it by day (see step 6).
5. [ ] Keep the latitude, longitude and extent on `HeightMap` when a map is fetched or a GeoTIFF read, and save them. Needed for steps 6 and 8.
6. [ ] Local weather from coordinates: a button ("Get the weather here"), never automatic, because it sends the site's latitude and longitude to an outside service. Fills `Site.weather` and a new wind speed and direction. Choice of now, a forecast hour, or a past date. The project is non-commercial, so Open-Meteo's free terms apply.
7. [ ] Rough wind and air temperature over the terrain, from one wind speed and direction at 10 m and the air temperature: wind speeds up over ridge tops and slows in their lee, grows with height by the log law over each cell's z0, and temperature falls with height at the standard lapse rate. Shown as arrows and a colour layer on the ground. Two methods (user decision, 2026-12-12): **quick**, a hill speed-up rule (Jackson and Hunt; Taylor and Lee), and **detailed**, a mass-consistent fit as WindNinja does (adjust the quick field as little as possible so that no air is created or lost; one sparse Poisson solve on a terrain-following grid), offered if it runs in seconds on the range grid. Check WindNinja's license before reading its code.
   *Possible future:* air warmed or cooled by each ground type (water and forest cooler by day, rock, sand and town warmer). Skipped for now (user, 2026-12-12); no source found yet.
8. [ ] Ground types and water from map imports: when a location is fetched, also fetch land cover (ESA WorldCover) and rivers, lakes, woods and buildings (OpenStreetMap), and fill the ground-type layer. Hand edits are kept on top as their own strokes, so a later import does not erase them. Rivers from OpenStreetMap become river strokes with a depth to set.
9. [ ] Lasers and optical weapons: shimmer of the air (turbulence strength Cn², from ground heating, wind and time of day; strongest over hot ground on calm sunny days, weakest at night and over water) and water-vapour absorption by humidity, shortening their reach. Uses steps 1, 6 and 7. *Now: haze, fog, cloud and rain only.*

**Data and sources.** Check each license page and record it in `data/terrain/sources.csv` (or a new `data/weather/sources.csv`) before use; the facts below are from memory and not yet checked.

| Need | Source | Notes to check |
|---|---|---|
| Weather by coordinates | Open-Meteo, `https://api.open-meteo.com/v1/forecast` (now and forecast) and `https://archive-api.open-meteo.com/v1/archive` (past), parameters `latitude`, `longitude`, `current` / `hourly` = `temperature_2m, relative_humidity_2m, wind_speed_10m, wind_direction_10m, cloud_cover, visibility, precipitation` | No key. Free for non-commercial use with a daily call limit; data under CC BY 4.0 with credit. Confirm the terms and the field names |
| Land cover, world, 10 m | ESA WorldCover 2021 v200, cloud-optimised GeoTIFFs of 3° by 3°, e.g. `https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N36W123_Map.tif` | CC BY 4.0. Classes: 10 tree cover, 20 shrub, 30 grass, 40 crops, 50 built-up, 60 bare or sparse, 70 snow and ice, 80 water, 90 wetland, 95 mangroves, 100 moss and lichen. Confirm the URL pattern and the credit text |
| Rivers, lakes, woods, buildings | OpenStreetMap through the Overpass API, `https://overpass-api.de/api/interpreter`; tags `waterway=river/stream/canal`, `natural=water`, `landuse=forest`, `natural=wood`, `building=*` | ODbL; credit "© OpenStreetMap contributors". Keep queries small: public servers limit use |
| Roughness length z0 per ground type | Wieringa (1993), "Representativeness of wind observations at airports", Bull. Amer. Meteor. Soc.; also the WMO Guide to Instruments (WMO-No. 8), roughness classification table | Values per type, with the table number |
| Wind over hills | Jackson and Hunt (1975), Q. J. Roy. Meteor. Soc. 101; Taylor and Lee (1984), simple guidelines for hill speed-up, Boundary-Layer Meteorology 29; WindNinja (US Forest Service, mass-consistent solver; check its license before reading code) | Speed-up factor from hill height and half-length |
| Air temperature by height | ICAO standard atmosphere, already in the program (`wind.atmosphere`) | |
| Warming or cooling over each ground type (possible future, skipped for now) | To find: surface energy balance or measured air-temperature contrasts (urban heat island, lake and forest cooling) | Never invent: mark estimates with their method |
| Optical turbulence Cn² near the ground | Sadot and Kopeika (1992), "Forecasting optical turbulence strength on the basis of macroscale meteorology and aerosols", Optical Engineering 31(2); Hufnagel-Valley profile for height | Inputs: temperature, humidity, wind, sun |
| Laser absorption by water vapour | HITRAN line data, or published absorption at 1.06 µm and the lasers' real wavelengths | The lasers' wavelengths are not all published |
| River depths | None worldwide; the user sets the depth | |

**Done when:** a fetched location arrives with ground types, rivers and woods; a lasso and a river can be drawn and undone; weather can be fetched for the site; wind arrows speed up over a ridge by the published hill rule within 20%; and a laser defence's reach shrinks on a hot calm afternoon compared with night, by the published Cn² model.
