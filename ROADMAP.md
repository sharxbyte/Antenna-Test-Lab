# Roadmap

Everything listed here is unfinished. Finished features are removed, so what the program does today is in the [User Guide](docs/USER_GUIDE.md). Where a feature already works in part, its line says what works now. Where each unfinished feature will go in the window is in [UI.md](UI.md), and the equations are in [docs/PROGRAM_NOTES.md](docs/PROGRAM_NOTES.md).

Where part of a feature exists, the line says what works now. The current priorities are:

1. Airflow accuracy, including the effect of open intake and exhaust passages ([section 9](#9-wind-tunnel)).
2. Radar accuracy and the virtual chamber ([section 4](#4-radar-calculation)).
3. Outside solvers: SU2 for the wind tunnel ([section 15](#15-outside-solvers-and-compute-backends)).
4. Ground types, rivers, local weather and rough wind on the range ([section 14](#14-range-ground-water-and-weather)).

Aircraft geometry stays static. Control surfaces, engine operation and thrust calculation are out of scope.

**Next version: 0.1.5.** Everything unfinished below, including the wind-tunnel profiling and turbulence items carried over from 0.1.2 and 0.1.4, is planned for 0.1.5 (decided 2026-12-14). What is finished is described in the [User Guide](docs/USER_GUIDE.md).

**Contents**

- [1. Shape editing and import](#1-shape-editing-and-import)
- [2. Windows, thrust ports and intakes](#2-windows-thrust-ports-and-intakes)
- [3. Layers and textures](#3-layers-and-textures)
- [4. Radar calculation](#4-radar-calculation)
- [5. Radar range and sensors](#5-radar-range-and-sensors)
- [6. Sonar](#6-sonar)
- [7. Heat and infrared](#7-heat-and-infrared)
- [8. Metamaterials and design search](#8-metamaterials-and-design-search)
- [9. Wind tunnel](#9-wind-tunnel)
- [10. Measurement and release](#10-measurement-and-release)
- [11. Missing material data](#11-missing-material-data)
- [12. Checks not yet done](#12-checks-not-yet-done)
- [13. Libraries for this work](#13-libraries-for-this-work)
- [14. Range ground, water and weather](#14-range-ground-water-and-weather)
- [15. Outside solvers and compute backends](#15-outside-solvers-and-compute-backends)
- [16. Section 15 implementation milestones](#16-section-15-implementation-milestones)

## 1. Shape editing and import

**Import**

- [ ] Wrap a mesh that has large missing areas. *Now: every hole gets a flat or a pointed lid, whatever its size, and the widest one is shown.*
- [ ] Name an aircraft's front after an import. *Now: a level, mirror-symmetric, roughly delta-shaped model is turned nose-first on import, with a note (user, 2026-12-14; built, test queued). Other models keep +x as the front until you choose another.*
- [ ] Colours and materials of 3MF files. *Now: only the shape and its size are read.*
- [ ] Distinguish rounded profiles (smooth) from faceted profiles (flat) on imported meshes—including raw STL / 3D-printable triangle meshes that lack CAD topology or smooth normals—by using dihedral/crease-angle thresholds to detect sharp edges/facets while smoothing low-angle curved regions, with a user override/tolerance setting.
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
- [ ] Kill figures for more systems. Only Pantsir-S1 has one (57E6, 70 to 90%; the program uses the high end, 90%, in systems.csv); figures that count hits, not kills, are not used. *Now: every other shot that arrives destroys the aircraft.*
- [ ] Shots that slow down (shells) or speed up (missiles), and the time a laser needs to burn through. *Now: straight flight at the top speed, and lasers act at once.*
- [ ] Ground echo by terrain type, which can hide a target. Needs measured data: Billingsley and Larrabee 1991 for land. Open alternatives to try: Billingsley 2002, MIT Lincoln Laboratory TR-958, low-angle X-band ground clutter amplitude statistics ([DTIC ADA410042](https://apps.dtic.mil/sti/pdfs/ADA410042.pdf)), from the same measurement programme. The PDFs in `sources/` do not have these tables (one is on shorelines, one on weather radar, one a 2026 review of ground surveillance radars)

## 6. Sonar

**Target**
- [ ] Textured layers: include scattering between neighbouring points. *Now: each point is treated as flat, which suits gentle relief only.*
- [ ] Edge waves for real materials. *Now: exact for ideally hard and soft surfaces, approximate otherwise, with a warning.*
- [ ] Internal resonances of shells and solid objects

**Depth**
- [ ] Use pressure-dependent properties where data exists

**Water**
- [ ] Seabed echo by type. Needs measured data: Chotiros 2006. Open alternative: the seabed scattering model by sediment type in the APL-UW High-Frequency Ocean Environmental Acoustic Models Handbook, TR 9407 (1994), section 4 ([DTIC ADB199453](https://apps.dtic.mil/sti/pdfs/ADB199453.pdf)); background in Jackson, models for scattering from the sea bed ([IOA](https://www.ioa.org.uk/system/files/publications/DR%20JACKSON%20MODELS%20FOR%20SCATTERING%20FROM%20THE%20SEA%20BED.pdf)). *Now: the loss at each seabed bounce is a typed value.*

**Done when:** elastic spheres match Faran 1951, and results agree with published BeTSSi benchmark cases. Hard, soft and absorbing fluid spheres already match the exact solutions.

## 7. Heat and infrared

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

## 8. Metamaterials and design search

- [ ] Layers that differ by direction (4×4 matrix), for wood grain and carbon fibre
- [ ] Calculate a metamaterial from its metal pattern. *Now: its ε and μ come from imported S-parameters or typed values.*

**Done when:** the Landy absorber's published peak near 11.5 GHz is reproduced.

## 9. Wind tunnel

Air only, with no sonar, from a stationary condition to Mach 2.3. Aircraft geometry stays static. Engine power, fuel and thrust are out of scope.

**Performance and visualization**

- [ ] Add turbulence to the wind-tunnel animation when the solver provides a defensible turbulence field. *Now: the solver does not provide one.*
- [ ] Profile Quick and Fine runs, model and tile loading, viewport rendering, tile-stack preview and propagation, GPU use, and terrain responsiveness; optimize measured bottlenecks. Add a compiled backend (including Rust) where benchmarks show it is worthwhile (user approved, 2026-12-12). *Now: `native/` (Rust, on by default, numpy fallback, View menu switch) builds turned parts, clouds, airflow dashes and terrain brush strokes. Range animation frame 46 → 2 ms (batching; Rust and numpy equal); 2,000 brush strokes on 10,000 points 130 → 2 ms. Still to profile: Quick/Fine runs, tile-stack preview, GPU use. Model import (2.2 s for 0.7 M faces) is spent in trimesh.*

**Accuracy.** How our methods differ from other programs, with the tests behind each item, is in [PROGRAM_NOTES.md](docs/PROGRAM_NOTES.md#wind-tunnel-how-other-programs-differ). Largest effect first.

- [ ] Detailed method: correct the pressure at curved walls (Dadone and Grossman 1994). *Now: the wall acts as a flat mirror. On a NACA 0012 section this costs 4 to 9% of the lift, depending on cell size. It is the likely main reason unswept wings read low, but the fix has been tried in 2D only.*
- [ ] Detailed method: move the outer boundary further out, or give it the aircraft's own circulation (Thomas and Salas 1986). *Now: 12 body lengths away. It costs another 3 to 4% of the lift on the same section.*
- [ ] Lift lost to friction along the whole span, and in the detailed method. *Now: the quick method takes it from one section, at a quarter of the span. The detailed method leaves it out and says so: on a section that is 13 to 19% too much lift, hidden today by the two errors above.*
- [ ] Wing section: solve the air and its boundary layer together, with the wake included, as XFOIL does. *Now: they take turns, and the wake is left out. Lift is 5 to 11% high, and above 8 degrees the two often do not settle, so friction's effect on lift is dropped.*
- [ ] Detailed method: friction from a turbulence model (Spalart and Allmaras) with a wall formula, as in Berger and Aftosmis 2012. *Now: the quick method's formulas. Without it, stall and shock-induced separation are not shown. It is also the likely cure for the 65 degree delta wing, where the extra lift sits at the trailing edge.*
- [ ] Tunnel turbulence as an input that moves the point where smooth flow ends. *Now: one fixed formula (Michel), or a rough strip.*
- [ ] Finer cells only where the air changes fast. *Now: fine cells fill a whole box around the model.*
- [ ] Use the normal force printed in NASA TM-4645 (Appendix D, run 84) in place of the figures read from its graph. They agree within 0.003.
- [ ] Upright fins and open space between parts in the quick method (user, 2026-12-14). *Now: built, test queued. When filling in would add more than 3% to the volume, the quick method panels the model's own surface and finds trailing edges at any sweep. On testplane the drag from lift is still too high and needs checking.*
- [ ] Centre of gravity estimated from the model's parts (user, 2026-12-14). Wings and fins are hollow, skin and ribs: Raymer's mass per m² of exposed area, wing 49 and tails 27 kg/m². The fuselage takes 24 kg/m² of wetted area, centred at 0.42 to 0.45 of its length. Both from Scholz, lecture 10, Table 10.2 p. 10-8 and Fig. 10.8 p. 10-19. Parts are told apart by their thickness. *Now: built, tests queued. It replaces the uniform-density volume centre. Engines, landing gear, systems, fuel and load are left out; you can move the centre.*
- [ ] Runs on the graphics card first, falling back to the processor only when no supported GPU path is available or when memory/backend limits require it; keep cell resolution high rather than dropping to a coarse grid by default. *Now: processor runs have 25 times fewer cells, which is too coarse for thin wings.*

**Surface airflow and vortices.** *Now: pressure in colour, airflow lines, and arrows for the whole air force and lift.*

- [ ] Quick method: lines of the air that start ahead of the model and run on behind it, from the panel solution (user, 2026-12-14). *Now: built, test queued. It matches the exact panel potential within 2%. The run time on testplane is not measured yet.*
- [ ] Centre of gravity drawn with its label above the model, a line down through the centre and a faint plane across the span (user, 2026-12-14). *Now: built, test queued.*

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

## 10. Measurement and release

- [ ] Windows installer: try an install and uninstall on a clean PC. *Now: GitHub builds the setup on each `v*` tag ([release.yml](.github/workflows/release.yml)); it uninstalls the previous version first and installs per-user into the same folder. 0.1.4 to be installed over a fresh machine state here; a clean second PC is still untried.*

## 11. Missing material data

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

## 12. Checks not yet done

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

## 13. Libraries for this work

| Job | Library | License |
|---|---|---|
| Full-wave surface reference, also for sound in fluids | [Bempp-cl](https://github.com/bempp/bempp-cl) | MIT |
| Solid shapes, sketches and outlines | [OCP](https://github.com/CadQuery/OCP), already in use | Apache-2.0 |
| Wing-section reference | [XFOIL](https://web.mit.edu/drela/Public/web/xfoil/) | GPL |
| Full-wave volume reference | [openEMS](https://github.com/thliebig/openEMS) | GPL-3.0 |
| Compressible & viscous wind-tunnel CFD solver | [SU2](https://github.com/su2code/SU2) | LGPL-2.1 |
| Unstructured volume meshing for SU2 | [gmsh](https://gmsh.info/) (via Python API) | GPL-2.0+ |
| Sound in elastic solids, reference | Not chosen | |

## 14. Range ground, water and weather

Requested 2026-12-14. A rough simulation, far coarser than the wind tunnel: seconds, not minutes. Imported and hand-made features share one data layer, so nothing is held twice.

**What exists now.** Ground types (`ground.py`, `data/terrain/ground_types.csv`, roughness from WMO-No. 8 p. I.5-13): an imported WorldCover grid, imported OpenStreetMap areas, areas drawn with the lasso and rivers cut into the heights, each on top of the one before. Trees and town block sight up to 10 m (estimated as ten times their roughness length) outside a 30 m clearing round each sensor. Radar bounces use each place's ground. Map latitude and longitude are kept and saved, or typed. "Get the weather here" fills the weather and the wind from Open-Meteo. The wind at 10 m and the air temperature are drawn over the ground, by the hill rule of Taylor and Lee (1984, eqs. 10 and 14) or by that wind made mass-consistent (`rangewind.py`). Lasers, optical and infrared weapons lose range in haze, fog, cloud and rain (`defence._sees`, `air.light_loss`).

- [ ] Lasers and optical weapons: shimmer of the air (turbulence strength Cn², from ground heating, wind and time of day; strongest over hot ground on calm sunny days, weakest at night and over water) and water-vapour absorption by humidity, shortening their reach. Uses steps 1, 6 and 7. *Now: haze, fog, cloud and rain only.* *Blocked: the Sadot and Kopeika (1992) coefficients conflict between copies and the hour-weight table is missing; see [docs/PAGES_TO_OPEN.md](docs/PAGES_TO_OPEN.md).*

**Data and sources still to find.** The sources used so far, with their licences and pages, are in `data/terrain/sources.csv`, `data/weather/sources.csv` and [docs/REFERENCES.md](docs/REFERENCES.md).

| Need | Source | Notes to check |
|---|---|---|
| Optical turbulence Cn² near the ground | Sadot and Kopeika (1992), Optical Engineering 31(2), doi 10.1117/12.56059; Hufnagel-Valley profile for height | Coefficients and hour weights from the paper itself (see docs/PAGES_TO_OPEN.md) |
| Laser absorption by water vapour | HITRAN line data, or published absorption at 1.06 µm and the lasers' real wavelengths | The lasers' wavelengths are not all published |
| Warming or cooling over each ground type (possible future, skipped for now) | To find: surface energy balance or measured air-temperature contrasts (urban heat island, lake and forest cooling) | Never invent: mark estimates with their method |

**Done when:** a laser defence's reach shrinks on a hot calm afternoon compared with night, by the published Cn² model.

## 15. Outside solvers and compute backends

Decided with the user on 2026-12-14. Heavy calculations run outside the window's drawing loop. Each writes its result to one compact file (NPZ containing explicit **volume** data—points, cells, velocity, pressure, density, Mach number, turbulence—and **surface** data—surface face/boundary tags, surface vertex/cell indices, wall pressure / Cp, wall shear / skin friction, and integrated forces), and the window draws lines, shocks, surface maps, and colours from that file.

**Rules**

- Always favor the graphics card first; use the processor only as a last resort (when no GPU backend is usable, a GPU build is unavailable for the target platform/device, or a fallback is explicitly triggered).
- Our own graphics-card code stays OpenCL: one code path for AMD and NVIDIA cards. CUDA/HIP/GPU support is allowed inside outside solvers when available.
- Every solver run follows the resource limits in `AGENTS.md` (`.claude/guardrails.py`): below-normal priority, at most min(logical cores − 4, physical cores − 2) threads, a free-memory check before starting, one heavy job at a time, and less than 90% of the card's memory.
- Enforce mesh size and memory guards before and during meshing/solving: cap target cell count per quality preset, estimate RAM/VRAM before launch, and warn or downscale if a mesh would exceed memory limits or risk desktop lockups.

**Compute backends**

- [ ] A detector that reports `Cuda`, `Rocm` or `Cpu` without assuming a maker. It probes the OpenCL platforms, `nvidia-smi`, and `rocm-smi` or `hipInfo`; on Linux it also checks `/dev/kfd` and `/dev/dri`. It prefers GPU builds first, falling back to CPU only as a last resort. Tests use recorded probe outputs, so they pass on a computer with no graphics card. *Now: `gpu.device()` picks the OpenCL card with the most compute units.*
- [ ] One interface for outside solvers (prepare the case, run, follow progress, stop, read results), with three runners: a native process (the default), WSL2 and a container (optional). *Now: none.*

**Wind tunnel: SU2 replaces the detailed method**

- [ ] Default to downloading the most recent GPU-enabled SU2 build from `su2code/SU2` on GitHub on first use (with automatic fallback to a compatible CPU/MPI build only if no GPU-enabled build is available for the detected platform/backend). The program asks first, checks its hash, keeps it in the user's application data and shows its licence (LGPL-2.1). Not bundled in the installer.
- [ ] Mesh the air around the model with gmsh (`pip`, GPL-2.0 or later, in `requirements.txt`): tetrahedra, finer near the surface and in the wake, with the far field at least 20 body lengths away, respecting smooth vs. faceted surface regions (including STL/3D-printable inputs) and enforcing max cell-count and RAM/VRAM guards.
- [ ] Write the SU2 case and run it: Euler for shocks, and Spalart–Allmaras for friction and stall. Export both volume fields and surface boundary/wall quantities + force history into the NPZ interchange file.
- [ ] Draw from that file: lines of the air ahead of, past and behind the model, shock surfaces, surface pressure/forces/boundary state, and contours.
- [ ] Angle sweeps: each angle starts from the solution of the angle before it.
- [ ] Measure time and accuracy against the current detailed method on the NACA 0012, the 65° delta wing and testplane. *Now: the detailed method takes up to 21 minutes for 5 angles at 12 million cells on an RX 7900 XTX.*
- [ ] Then remove the detailed method from the Wind Tunnel. The "Detailed method" accuracy items in section 9 close, or move to SU2's settings. *Until SU2 passes section 9's checks, both stay.*

**Range: simple weather for the eye**

The large map's critical features are the radar heatmap, flight paths with detection, and ground editing or coordinate import. The Wind Tunnel is the only place airflow is calculated in detail; weather on the map is drawn for the eye and no flight result depends on it (user, 2026-12-14).

- [ ] A basic weather animation over the large map on our OpenCL code: clouds and rain carried along by the wind, from grid inputs (Open-Meteo on a grid; weather radar where an open source exists). No airflow is solved over the terrain. Brush areas for weather zones, beside the existing brushes for height, water and ground type.
- [ ] It runs without stopping the window, and turns off on computers without a graphics card.

**Radar: chamber and range**

The scaled test in the anechoic room is the program's high-detail simulation. The large map uses the range's own, lighter radar calculation.

*Now: the chamber is a 20 m cube by default (1 to 100 m), with one emitter and the model on a turntable. On the range, rain, fog and cloud loss, ground bounce by ground type, line of sight with ground cover, and detection already work.*

- [ ] Optional OpenCL kernels for scatter over the range, wherever profiling shows the processor is the bottleneck.
- [ ] Multipath over the range from the ground type at each bounce, beyond the one flat-earth bounce used now.

**Done when:**

- With no graphics card, the backend tests pass from recorded probe outputs, and the program falls back to the processor cleanly.
- SU2 downloads, installs and runs from the Wind Tunnel with no other step, and passes section 9's checks.
- The weather animation keeps the range view at its normal frame rate on the RX 7900 XTX.

## 16. Section 15 implementation milestones

Implement Section 15 in three isolated milestones so each layer is verified before building on top of it:

1. **Milestone 1 — Backend Detector & Guardrailed Solver Runner:** Build the `Cuda` / `Rocm` / `Cpu` backend detector (with recorded-probe unit tests that pass with no GPU) and the unified outside-solver interface (`native` default, `WSL2`, and `container` runners) enforcing `.claude/guardrails.py` (`BelowNormal` priority, thread cap, free-RAM check, single active heavy job, and less than 90% GPU/VRAM usage).
2. **Milestone 2 — Bounded `gmsh` Mesher, SU2 Downloader/Runner & NPZ Pipeline:** Implement hash-verified SU2 download/installation (preferring the latest GPU-enabled `su2code/SU2` release with CPU/MPI fallback), `gmsh` meshing with smooth-vs.-faceted STL handling and cell-count/memory guards, SU2 Euler + Spalart–Allmaras execution with angle warm-starts, and NPZ export containing both volume and surface data for lines, shocks, and surface rendering, verified first on the NACA 0012 baseline before running full sweeps and retiring the old detailed solver.
3. **Milestone 3 — OpenCL Range Weather & Radar Profiling:** Add the OpenCL large-map weather animation (with weather zone brushes, non-blocking execution, and clean disable when no GPU is present) along with optional OpenCL scatter kernels and multi-bounce ground-type multipath on the range where profiling shows a CPU bottleneck.