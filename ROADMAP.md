# Roadmap

This file is the source of truth for what is planned. It lists unfinished work only: a feature is removed once it works and its tests pass, and what the program does today is in the [User Guide](docs/USER_GUIDE.md). Where a feature already works in part, its line says what works now. Where each unfinished feature will go in the window is in [UI.md](UI.md), and the equations are in [docs/PROGRAM_NOTES.md](docs/PROGRAM_NOTES.md).

The current priorities are:

1. Airflow accuracy, including the effect of open intake and exhaust passages ([section 9](#9-wind-tunnel)).
2. Radar accuracy and the virtual chamber ([section 4](#4-radar-calculation)).
3. Wind tunnel fine runs: PyFR next to the craft, its accuracy at round noses ([section 15](#15-outside-solvers-and-compute-backends)).
4. Ground types, rivers, local weather and rough wind on the range ([section 14](#14-range-ground-water-and-weather)).

Aircraft geometry stays static. Control surfaces, engine operation and thrust calculation are out of scope.

**Contents**

- [0. Requests for 0.1.7](#0-requests-for-017)
- [0a. Left from the requests for 0.1.6](#0a-left-from-the-requests-for-016)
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
- [16. Order of work for section 15](#16-order-of-work-for-section-15)

## 0. Requests for 0.1.7

- [ ] **Quick airflow: the fin's wake.** On models solved on their own faces, only trailing edges over 10% of the span shed a wake (`wind.OWN_TAIL`), so a fin whose rear edge is broken into short runs gives no side force. Use the Detailed method for sideslip until then.
- [ ] **Helper left running after the program closes.** A `--multiprocessing-fork` helper from 0.1.6.5 was still holding 2.4 GB after its window had gone. Likely source, not confirmed: the processes started in `tunnel.measure_apart` or `fine._tets_in_time`. Helpers must end when the program does, even if it is killed.

## 0a. Left from the requests for 0.1.6

From the user's test of v0.1.5 and their answers (2026-12-14). Each item gives what was asked, what the code does now, and the fix. Finished items are removed.

**Order of work** (user, 2026-12-14). Each step is finished and tested before the next begins:

1. **Bugs.** Results that are wrong or programs that break: the reversed air around bodies (done), faces the importer deleted wrongly (fixed and tested; the Enyaq still to re-import), the Reclaimer's diverged Detailed run and results shown after a failed solve (guard added and tested; the Enyaq's run still to repeat), the Cessna's wake drag (fixed: drag 11,992 → 0.143), the F-16's negative lift (diagnosed, below), Fine + Vortices (fixed and tested; the Reclaimer itself still to run), the freeze with two craft (fixed and tested), the freeze when scaling a model up (not reproduced; see its item), the chamber map that is not drawn (fixed and tested).
2. **Use of the computer.** Graphics card first and every core up to the limits, for importing, drawing, every calculation and everything else ("Use the whole computer, up to the limits"), with the Detailed timing table below as the before-figures; then "Faster runs". *Done 2026-12-14 except the processor-only radar and the heat map's edge sums (one thread each); "Faster runs" for the card is still open.*
3. **Import and simplification** problems still left after steps 1 and 2: simplify only when loading would pass 35 s and the loading bar (done), the Enyaq's slow load, real size of printed models. (Done 2026-12-14: Simplify never offers a result that is open, crossing, turned or off in volume by over 2%; the front is set by the user's rules, and asked when unsure.)
4. **Radar and airflow at full size** (Chamber at full size; Wind Tunnel at real size).
5. **Everything else** in this section and the sections below, airflow test set and the breakaway model first.
6. **Window and layout, last** (section 0.5), so that every change above is in place before the screens are laid out.

### 0.1 Tile sculpting and layers (Model tab)

- [ ] **Polycarbonate for fighter canopies.** *Done 2026-12-14: a window drawn on an aircraft starts as 5 mm of clear acrylic (`PMMA (acrylic)`), other shapes as soda-lime glass (`openings.default_stacks`).* Still to do: polycarbonate, once its radar values are read from the page images of the leads in `coverage.csv` (Riddle 2003; Zhang 2020), as the laminated canopy of fighters; the page for stretched acrylic's crack resistance (FAA AC 43.13-1B, plastics chapter) beside the default.


### 0.2 Wind Tunnel

- [ ] **Reclaimer results are impossible, and the air looks backwards.** *Found and fixed 2026-12-14 (Quick method): the air drawn round a body (`wind.QuickField`) had the panels' disturbance and the wake's both reversed. Forces and surface pressures were right; the drawn lines were not (36-44% of their steps ran upstream on blunt shapes, and the air rose behind a lifting wing). Now within 0.1% of the exact flow past a sphere, with downwash behind a wing; tests in `tests/test_fieldcl.py`; `test_quick_gaps` had pinned the old sign and was corrected. Still open below: the Detailed method's divergence on the Reclaimer.* Screens of 2026-12-14: Detailed method at Mach 0.23 gives lift 67 kN, then -1.3e21 kN with a lift coefficient of about 1e21, on a model 0.1 m across. Air lines start at the nose and fan out ahead of it, the animation runs backwards, and the high pressure sits on the tail. What was found: the original STL (`3d models to practice on/Aegis-Reclaimer-ZULTEK/Reclaimer-Body-(NoTag)-Zultek.stl`) is one closed shell with consistent winding, 5.9 million faces, 102 x 158 x 49 (mm). The tested mesh was the simplified one, which in the Model view has crumpled shards and slivers. Reading: the solver did not settle (diverged) on that skin. Lines traced through a field that has blown up go anywhere, including upstream, so the backwards look is very likely the same fault. Wrong wind direction is checked as well. Fix: (a) the solver stops when the forces or the field stop being finite or grow without bound, and reports "the airflow did not settle" in place of numbers; it never shows a result that failed; (b) before a run, check the skin (closed, no self-crossing faces, no slivers thinner than a cell) and say which faces are bad; (c) make Simplify keep the skin valid (done 2026-12-14: `Job.preview` eases the distance until the result is closed, uncrossed, unturned and within 2% of the volume, and Use this refuses one that is not); (d) a direction test: on a sphere and on testplane the highest pressure sits at the nose, and air lines run from nose to tail, in the Quick and Detailed methods and in the animation. Test: the Reclaimer, simplified to 200k faces, runs Quick and Normal with finite forces, the highest pressure forward, and the lines streaming aft.
- [ ] **First: realistic airflow on a test set of shapes** (user, 2026-12-14, the starting point for 0.1.6). Files are in `3d models to practice on/` (Creative Commons, used here only, never shared; the folder is in `.gitignore`). What the files hold (checked 2026-12-14): Apple.stl, 20 x 20 x 18.5 in unknown units, 2 pieces, not closed; cessna_172_aircraft.stl, mm at about 1:63 (span 175 = 11.0 m), closed, 3 pieces; f16.stl, 3,811 x 2,615 x 1,208 units (about 253 per metre, so not mm), loose unwelded triangles (274,685 pieces), must be welded and closed; Ford_F-150_Raptor_2021_Print-in-Place.stl, mm at about 1:40 (length 150.5 = 5.9 m), 5 pieces (wheels printed in place), not closed; skoda_enyaq_coupe body, metres at 1:24 (0.19 m = 4.65 m), closed, with tyres and wheels in separate files to place; testplane.stl, mm at full size (16.9 m), closed; Aegis-Reclaimer-ZULTEK body, mm, full detail (5.9 M faces, closed), full size 158 m (user). The cube is made in the program, and so is the sphere: a 1 inch (25.4 mm) ball bearing of high-carbon steel with a mirror polish (user), the usual reference shape for both radar and airflow. High-carbon bearing steel (such as AISI 52100) is not yet in the material tables: its values must be found with a source before it is used for radar; for the airflow only the mirror-polished finish matters. skoda-enyaq-coupe `enyaq with tires.stl` (re-exported by the user with the tyres attached): one closed shell, 1.46 M faces, 59.1 units long, scaled to the car's length. Every file is brought to full size, welded and closed with the program's own tools, and simplified to its working face count without breaking the surface; any tool that fails on one of them is fixed, not worked around. Each shape gets reference figures with a source and page: cube and sphere drag; a car body (Ahmed body, then published drag of the cars themselves); the light aircraft's lift slope and zero-lift drag; the fighter's low-speed lift and drag (NASA wind-tunnel reports). The Reclaimer has no published data, so only plain-sense checks. Leads given by the user (2026-12-14), each to be confirmed with its original source and page before use: Cessna 172 zero-lift drag about 0.030-0.034 (0.0319 often cited) on 16.2 m²; F-16 clean zero-lift drag about 0.0175 subsonic on 300 ft² (27.9 m²); apple about 0.36 at Re 6.7e4 stem or calyx first, 0.45-0.47 sideways (a SCIRP wind-tunnel paper); F-150 about 0.41-0.46, the Raptor about 0.56-0.60; Skoda Enyaq iV 0.257 (the Coupé may be lower, about 0.234: check which body the figure is for). Note: these are on the frontal area for cars and the apple, and on the wing area for aircraft; the test set must use the same reference area as each figure. Every shape, in the Quick and Detailed methods on the card, must give finite forces, the highest pressure at the front, air lines that run front to back, and figures within the tolerance of its reference. Results go in a table here and in PROGRAM_NOTES.
- [ ] **The Enyaq keeps 12 slivers.** *Done 2026-12-14: the Enyaq loads in 7.5 s (was 30 s), its surface closed: finding the front reads the whole mesh only when the model may have wings (4.2 s → 0.3 s), and slivers left by the splits have their middle node moved onto an end of their long edge where the surface stays closed (`model._collapse_left`): 111 → 12.* Still to do: the 12 isolated slivers that neither a split nor a collapse can remove without opening the surface (an edge flip with the face beyond, to try).
- [ ] **Sharpen trailing edges: a finder that keeps to wings.** *Done 2026-12-14 (`test_the_model_tab_lists_the_edges_and_sharpens_the_ticked_ones`): "Sharpen trailing edges…" under Shape in the Model tab shows the blunt edges found on the model and in a list, each with a tick, and sharpens the ticked ones as one undo step (`model.blunt_edges`, `model.sharpen_edges`). On the Cessna and F-16 the edges found were struts, fairings, pylons and fins, since their wings are sharp already.* Still to do: limit the finder to strips with wing surface ahead of them (at least 10 thicknesses of thin surface), so that only real trailing edges are offered.
- [ ] **Draw a wing section and fit the wing to it** (user, 2026-12-14; doable, the largest item here). The user draws the rib section in 2D (or picks a NACA code, as the Wind Tunnel's wing section already does), then traces the wing's outline on the model from above: leading edge and trailing edge as two lines from root to tip (taper and sweep follow from them), and optionally twist and dihedral. The program builds a new wing with that section stretched along the outline (chord, thickness to scale), removes the old wing's faces inside the traced outline, and joins the new wing to the fuselage with a boolean union (manifold3d, already used by Simplify), which heals the seam and keeps the surface closed. Steps: (1) section editor: points or a NACA code, smooth spline, closed with a sharp trailing edge; (2) outline tracing on the top view, mirrored for the other wing when the model is symmetric; (3) the wing built as a loft (`tests/aircraft.wing` already lofts a section along a straight span; extended to a traced outline); (4) the old wing cut away: the model minus a box around the traced outline, then the union with the new wing; (5) preview before Apply, one undo step. Test: on the Cessna, the refitted wing has the outline traced within 1% of the span, the surface stays closed, and the quick method's lift rises with angle.
- [ ] **Quick method: wakes from blunt trailing edges and from wings whose outline merges with the tail** (found 2026-12-14). *Update, later the same day: the Cessna was imported backwards (below), which is what made its wake fail; its trailing edges are sharp. Turned the right way it gives lift 1.48, 1.87 and 2.23 at 0, 4 and 8 degrees: a slope of 0.094 per degree, as a real wing of its aspect ratio, but high throughout because this print model's wing is set at 8.6-9.9 degrees to the fuselage (a real 172: about 1.5). A wake whose drag due to lift implies a span efficiency under 0.3 is no longer believed (struts close together had taken strengths near ±400: drag 1,640); Raymer's estimate is used instead (`wind.LEAST_EFFICIENCY`). The F-16 part stands as below. Earlier text:* *The Cessna 172 and F-16 files are print models: their trailing edges are blunt, and the quick method sheds a wake only from sharp wedges (`wind.own_surface`, faces folding by more than about 110 degrees). On the Cessna the skin carried 7.9 times the wake's lift; the drag due to lift is now taken from the wing's aspect ratio and Raymer's Oswald factor when the two disagree by more than half (drag 6.40 → 0.143, lift 0.469 at 4 degrees), but lift barely changes with angle (0.40 at 0, 0.37 at 4). On the F-16 seen from above, wing, tailplane and stores merge into one outline, so the grid's rows run from the wing's leading edge to the tailplane's trailing edge, and only the wing tips and tailplanes shed wakes: lift -0.04 at every angle. Its own surface did no better (-0.41 at 0 and 4 degrees). Tried: counting 90-degree backward corners as trailing edges (both corners of a blunt base, as some panel codes do). Worse on every model (Cessna -2.8, F-16 2.25 at 0 degrees), so not kept. The detailed method gives the F-16 0.277 and 0.055 at 4 degrees, which is plausible.* Fix: **question for the user** (see HANDOFF): marking trailing edges by hand in the Model tab, as panel programs (VSPAERO, FlightStream) let you, or the Wind Tunnel moving such models to the detailed method on its own. Test: Cessna and F-16 lift rising with angle at about 0.08 to 0.1 per degree, as in their published data (to source).
- [ ] **Quick method: air breaking away from blunt bodies** (user, 2026-12-14). *Now: the panel method keeps the air attached everywhere, so blunt bodies get almost no pressure drag. The only correction (`wind.extra_drag`, `BASE = -0.2`, `STEEP = 0.5`) gives every face turned more than 30° away from the wind a pressure of at most -0.2. That figure is an unsourced estimate, and it is set by the face's direction, not by where the air actually leaves the surface.* Fix, as an add-on to the panel solution (no new solver):
  1. **Where the air leaves.** (a) Sharp edges: where the surface turns away from the flow by more than a set angle across an edge, the air leaves there (the edges of a cube, the back of a truck, the tail of a car). (b) Smooth surfaces: march the boundary layer along the surface streamlines the panel method already gives (`main.flow`), with the formulas `section.py` already uses in 2D: Thwaites (laminar), Michel (transition), Head (turbulent, separated at shape factor 1.8). Roughness and the mirror finish enter through transition, as now.
  2. **Behind that line.** Faces facing the wind keep the panel method's pressure where the front is rounded (sphere and apple: median about 0.87 on the frontmost faces, close to measurements). On sharp-edged fronts it is not: the attached flow races round the edges, and on the cube face-on the median front pressure comes out -0.40 where measured windward faces average roughly +0.6 to +0.8 (figure to be sourced). So where the air leaves at a front edge, the pull of that edge is capped at the separated value, and the face keeps its pressure. Every face in the separated region gets the wake's pressure, not only the steep ones; the panel method's pressure recovery there (which cancels the front's push and leaves almost no drag) is removed. The wake's suction depends on how abruptly the body ends (user, 2026-12-14): a square back gives a large wake and strong suction, a rounded or tapered back (boat-tail) a smaller wake and less, from a sourced correlation of base pressure with the afterbody's taper and the share of the cross-section left open (Hoerner, Fluid-Dynamic Drag, base-drag chapter; Roshko's wake). Air that leaves at a front edge reattaches further back on a long enough side (a reattachment length from the same sources), so a long box has less drag than a thin plate of the same face. Values and pages recorded; the -0.2 estimate is removed. The wake's vortices are drawn behind the body.
  3. **Effect on lift and moment** comes from the same pressures, so a car's rear lift and an aircraft's stall come out of it too. A separated wing tip or root is shown on the model as separated flow (with the turbulence colours planned below).
  4. **Checks.** Sphere: separation near 80° from the front below the drag crisis and near 120° above it, drag about 0.47 then about 0.1-0.2 (Achenbach 1972). Square flat plate face-on: drag about 1.17, about +0.75 on its front and -0.4 on its back. Cube face-on: drag about 1.05 (Hoerner). A long box with a square front (reattachment) below the cube; the same box with a rounded back below that. Ahmed body at 25° slant: drag about 0.285 (Ahmed et al. 1984). Cars and the pickup within 15% of published figures. Aircraft at small angles unchanged within 2%. All figures to be taken from the page and recorded with it in PROGRAM_NOTES; the ones written here are from memory until then.
- [ ] **Use the whole computer, up to the limits** (user rule, 2026-12-14). The program itself uses every resource it has for drawing and for numbers: loading models, face work, Wind Tunnel, radar, range and heat map. The graphics card is first for Small Scale Range, Wind Tunnel and every other heavy calculation; the processor is used only when no card is found. Limits: keep 2 processor cores free, 10% of the memory free and 10% of the card's memory free; whenever any of them passes 85% in use, the program slows its own work down (fewer threads, smaller batches, pauses) until it is back under. Normal priority, outside solvers (PyFR) included. *Now: only outside solvers get a thread cap, and at below-normal priority (`limits.limited_env`, `child_flags`); in the program, BLAS and the Rust code use every thread uncapped, most geometry runs on one thread, and the Small Scale Range runs the radar with `gpu=False`.* *Done 2026-12-14 and tested (`tests/test_limits.py`, `test_solvers`, `test_ui_radar`, `test_wind`): `limits.py` holds the rule (normal priority for outside solvers too, 24 of 28 threads, 10% of memory and card memory kept free), sets the thread counts of BLAS, rayon and numexpr at start-up, and reads processor, memory and card-memory use from Windows; `limits.breathe` slows the Wind Tunnel, sweeps, simulation, chamber, report and heat map while any of them passes 85%. The Small Scale Range now runs on the card, its 73 angles in one call: F-16 scan 3.0 s → 1.0 s. The Detailed method without a card is compiled and threaded (figures under "Faster runs"). Measuring a model for the Wind Tunnel runs in its own process: with the full Reclaimer (982,002 faces) the window never blocked for more than 0.14 s (was 88 s). The heat map gives the card every spot in one launch (`Tracer.faces_many`, `bounces_many`; equal to one launch per spot in `test_many_receivers_in_one_launch_equal_one_launch_each`): Normal on the demo, 5.3 s → 2.1 s (it had called the card once per spot, 3,136 times, about 2 ms each). Importing: see "Simplify on import only when loading would be slow". The heat map's edge sums now share the processor's threads (`glow.Scene._echo`). Still to do: the radar without a card runs on one processor thread (scan 3.0 s, heat map 7.4 s).* Was: Fix: `limits.py` takes the new rule (normal priority, cores - 2, 85% throttle, 10% kept free) and a small monitor that reports processor, memory and card use while a job runs; thread pools sized from it for BLAS, rayon and numexpr at start-up; per-face, per-angle and per-model work spread over a pool; radar preview and scan, Wind Tunnel and heat map on the card. Loads measured during a Wind Tunnel run, a scan and a heat map, before and after, in this item. The development rules in AGENTS.md (tests at below-normal priority, one heavy job at a time) stay as they are for tests.
- [ ] **Changes do not throw results away** (user rule, 2026-12-14). *Now: every result is keyed on all the settings and the shape (`wind_tab.key`), so almost any change marks the run out of date and shows nothing until it is run again; the same holds in the Small Scale Range. Done 2026-12-14: views, colours, the speed list and the speed shown never needed a run; a change of the centre of gravity or the mass now keeps the airflow result too, since only the stability uses them.* Fix: sort every change by what it touches. Views, colours, centre of gravity, the speed list and the angle shown need no new run. Surface roughness or a rough tile texture changes only the air touching the skin: recompute friction and the boundary layer only. A small geometry change (Simplify, a local edit) is measured as the movement of the surface (`simplify.measure`); the old field is kept, the cells near the moved faces are solved again from it (warm start, as for angles now), and the whole is solved again only when that would not be faster. A major change of geometry, or a new front, needs a full run. The radar follows the same rule: a material or layer change recomputes the reflection of the faces it touches and keeps the geometry, shadows and bounce paths; a geometry change traces again only the faces that moved. Results show what they were last brought up to date for, never a blank. Test: change the colour, then the roughness, then simplify by 1%: no new full run; the times of the partial updates are recorded, and their forces are within 1% of a full run.
- [ ] **Cells close to the craft, few further out; the drawn air reaches beyond them** (user, 2026-12-14). Most cells hug the craft, as a body-fitted or adapted layer, and only a thin coarse region shows the air passing by. *Measured before: stretching the even grid (`flow.GRADE`) read worse than even cells on the swept wing, and moving the outer edge in costs lift (12 body lengths already cost 3-4% on a wing section).* So the outer edge carries the craft's own far-field disturbance (its circulation and its source, as in Thomas and Salas 1986, the item in section 9), which lets it come in close without that loss; fine cells are placed by distance from the skin and refined where the air changes fast (the "finer cells only where the air changes fast" item in section 9). The animation and the drawn lines go on past the solved region without solving it: outside the cells they follow the far-field formula the boundary uses, which joins the solved air smoothly at its edge. Done when: the same lift and drag within 1% as the present even grid on the test wings, with at least 3 times fewer cells and a shorter run, and lines that cross the edge of the solved region without a kink.
- [ ] **Faster runs.** *Now: the timed run took about 10 minutes (the tab estimates up to 21 minutes at Normal).* Fix: profile first (method, cells, angles, time on the card against time in Python), then the largest share. Candidates: coarse-to-fine start, stop when lift and drag settle, keep everything on the card between checks, solve only the angle on screen unless curves are asked for. Target: Normal under 2 minutes on the RX 7900 XTX. Times recorded here before and after.
  *Before-figures, 2026-12-14 (`tests/bench_airflow.py`, results in `3d models to practice on/Airflow test set results/`; RX 7900 XTX, 28 threads). Detailed at Quick fineness on the card: cube 25.7 s, 1-inch ball 26.5 s, apple 25.9 s, F-16 20.1 s, F-150 53.2 s, testplane 18.3 s, Enyaq (738,872 faces) 267 s plus 35 s to load. At Normal: ball 104.8 s, testplane 309.9 s (1.7 GB on the card). The processor used 1-4% (one thread) and the card 40-94% while it ran. Detailed at Quick fineness without the card (25 times fewer cells): the ball did not finish in 50 minutes, on one core, and was stopped. That is over 100 times slower than the card with fewer cells, so the processor path is the first target of section 0's step 2. Quick method: under 10 s for every shape but the Enyaq (208 s, 738,872 faces, one thread).*
  *After, 2026-12-14 (step 2): without the card, the Detailed method now runs the card's own kernel compiled for the processor on 24 threads (`native/src/euler.rs`, the same air as the card within 2e-4 in `test_the_processor_takes_the_same_steps_as_the_card`): 2.85e7 cell stages a second against the card's 3e9. At Quick fineness the ball took 52.1 s (was over 50 minutes) and testplane 43.6 s, with the processor 57-63% busy. Their figures differ from the card's (testplane lift 0.233 against 0.253) only because the processor run has 25 times fewer cells (`flow.SLOW`, kept: the processor run takes about twice the card's time).*
- [ ] **Shapes that are not deltas or planes: check against published bodies.** *Done 2026-12-14 (`test_a_body_without_wings_uses_its_area_seen_from_the_front`): a model without wings (`model.heading`: a vehicle, or no clear kind and not a lone wing) takes the area seen from the front as its reference, with a note (`wind.wingless`).* Still to do: measure the drag of a sphere, a cylinder and an ogive-cylinder body against published data, each figure with its source and page.

### 0.3 Test Range: terrain, ground types and effects

- [ ] **Rivers and lakes over the whole map from Natural Earth.** *Done 2026-12-14 (`test_the_whole_map_gets_land_cover_and_each_group_of_objects_its_own_box`): land cover from ESA WorldCover over the whole map (the range's grid, or the whole fetched map), read from the reduced levels of its files with range requests, a sample every 1.5 km at least; OpenStreetMap only in a box 25 km across round each group of objects, at most 8 boxes, 2 s apart (`landcover.whole_cover`).* Still to do: rivers and lakes for the whole map from Natural Earth 1:10 million (public domain, one download), its source, licence and page recorded in `data/terrain/sources.csv` first; and the OpenStreetMap licence there read from its page (marked "from memory, not opened").

### 0.4 Radar: colours, Small Scale Range and Radar Profile

- [ ] **Scaling a model to full size freezes the program.** *Profiled 2026-12-14 with the Reclaimer thinned to 12,232 faces at 158 mm, then sized to 158 m: the resize took 0.03 s, and opening the Wind Tunnel, Test Results and Radar Test tabs afterwards took 0.5, 0.04 and 0.1 s. The only long step left on the window's thread was the Wind Tunnel's measurement (above, now in the background), which on this model also failed with the panel-count error (also fixed). The user's answer: it froze whenever the Wind Tunnel was opened with the full Reclaimer, or with two models of many faces (the Eclipse seemed to load as well), at any scale. So it is the item above; the time not changing with scale is right. Checked with the full Reclaimer (982,002 faces): opening the Wind Tunnel still blocked the window for 13.7 s (11 s of it finding the air passages, `ducts.outside`), and measuring in a background thread still blocked it for up to 88 s at a time, since Python runs one thread at a time. Now models over 50,000 faces are measured in a helper process (`tunnel.measure_apart`, which finds the shape key, panels, centre of gravity and passages in one go); Calculate waits until it is done (tested: `test_a_large_model_is_measured_in_a_helper_process`). To check: open the Wind Tunnel with the full Reclaimer and time the longest block (target under 0.5 s).* The user scaled the simplified Reclaimer (about 7,000 faces) from 158 mm to 158,000 mm and the program froze on load. Face count did not change, so something sizes its work in absolute metres (candidates: remeshing to an absolute edge length, `split_long`, the range grid or ground footprint, the radar test's fit). Fix: find it with a profile of the load at 1x and 1000x, and make that step work in shares of the model's size. Test: loading the 7,000-face model at 158 m takes no longer than at 0.158 m (within 20%).




### 0.5 Window and layout (last)

- [ ] **Panels fill the space before scrolling.** Information and results panels grow, with their borders, into any space no other element uses; a panel scrolls only once the window is truly full. Dividers can be dragged, wherever possible, and remember their place (as now).
- [ ] **Tabs and toggles.** Tabs where information is separate (for example, inputs against results, or one study against another); toggles where things are compared side by side (plots and overlays can be shown or hidden together, not each on its own tab). Applied to the tabs the user named (Small Scale Range, Radar Profile, Wind Tunnel, terrain download) and then to every other tab.
- [ ] **Names in plain English, with the right technical terms.** Every label, button and heading is checked: distinct from its neighbours, plain enough for a layperson, using the engineering term where one exists (angle of attack, drag coefficient, dBsm, Reynolds number, polarisation), with a tooltip that explains it. A list of the old and new names is kept in this item while the work goes on.
- [ ] **Usable by both kinds of user.** Defaults and the order of controls lead a newcomer through a test; the full controls stay one click away for engineers and technicians. The User Guide is updated with the new layout and names.
**Done when:** each item's test passes and the user has checked the window.

### Future (not for 0.1.6)

- **Batch radar runs in the background.** Put models in a folder; the program writes a CSV listing the files (with columns for frequency, angles and scale to fill in), runs the radar calculation for each without drawing anything, and writes a report with one line per model per angle: angle, echo in dBsm and m², and the stealth level.

## 1. Shape editing and import

**Import**

- [ ] Wrap a mesh that has large missing areas. *Now: every hole gets a flat or a pointed lid, whatever its size, and the widest one is shown.*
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
- [ ] The chamber map with phase, so the fringes where the wave and the echo meet show, on more than one level, and with the power that passes into the model followed inside. *Now: Sharpen room colours adds the two as powers on the level plane through the model, marks the shadow, and the model can be coloured by the share each face absorbs (tested against the radar equation and a Salisbury screen).*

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
- [ ] Profile Quick and Fine runs, model and tile loading, viewport rendering, tile-stack preview and propagation, GPU use, and terrain responsiveness; optimize measured bottlenecks. Add a compiled backend (including Rust) where benchmarks show it is worthwhile. *Now: `native/` (Rust, on by default, numpy fallback, View menu switch) builds turned parts, clouds, airflow dashes and terrain brush strokes. Range animation frame 46 → 2 ms (batching; Rust and numpy equal); 2,000 brush strokes on 10,000 points 130 → 2 ms. Still to profile: Quick/Fine runs, tile-stack preview, GPU use. Model import (2.2 s for 0.7 M faces) is spent in trimesh.*

**Accuracy.** How our methods differ from other programs, with the tests behind each item, is in [PROGRAM_NOTES.md](docs/PROGRAM_NOTES.md#wind-tunnel-how-other-programs-differ). Largest effect first.

- [ ] Detailed method: correct the pressure at curved walls (Dadone and Grossman 1994). *Now: the wall acts as a flat mirror. On a NACA 0012 section this costs 4 to 9% of the lift, depending on cell size. It is the likely main reason unswept wings read low, but the fix has been tried in 2D only.*
- [ ] Detailed method: move the outer boundary further out, or give it the aircraft's own circulation (Thomas and Salas 1986). *Now: 12 body lengths away. It costs another 3 to 4% of the lift on the same section.*
- [ ] Lift lost to friction along the whole span, and in the detailed method. *Now: the quick method takes it from one section, at a quarter of the span. The detailed method leaves it out and says so: on a section that is 13 to 19% too much lift, hidden today by the two errors above.*
- [ ] Wing section: solve the air and its boundary layer together, with the wake included, as XFOIL does. *Now: they take turns, and the wake is left out. Lift is 5 to 11% high, and above 8 degrees the two often do not settle, so friction's effect on lift is dropped.*
- [ ] Detailed method: friction from a turbulence model (Spalart and Allmaras) with a wall formula, as in Berger and Aftosmis 2012. *Now: the quick method's formulas. Without it, stall and shock-induced separation are not shown. It is also the likely cure for the 65 degree delta wing, where the extra lift sits at the trailing edge.*
- [ ] Tunnel turbulence as an input that moves the point where smooth flow ends. *Now: one fixed formula (Michel), or a rough strip.*
- [ ] Finer cells only where the air changes fast. *Now: fine cells fill a whole box around the model.*
- [ ] Use the normal force printed in NASA TM-4645 (Appendix D, run 84) in place of the figures read from its graph. They agree within 0.003.
- [ ] Centre of gravity: engines, landing gear, systems, fuel and load. *Now: hollow wings and fins and a weighted fuselage, from Scholz lecture 10; you can move the centre.*
- [ ] Runs on the graphics card first, falling back to the processor only when no supported GPU path is available or when memory/backend limits require it; keep cell resolution high rather than dropping to a coarse grid by default. *Now: processor runs have 25 times fewer cells, which is too coarse for thin wings.*

**Surface airflow and vortices.** *Now: pressure, lift or forward force in colour, lift along the span, airflow lines (drawn on the graphics card), shock sheets, Mach lines and vortices, and arrows for the whole air force and lift.*

- [ ] **Turbulence** in colour: smooth, turbulent, or broken away from the surface, each with its own pattern. The wing-section boundary layer supplies this first, and the turbulence model replaces it later.

**Done when:**

- In 2D without friction, the NACA 0012 at 4 degrees is within 2% of the panel method's lift at Mach 0.3 and 0.6, gets closer as the cells get finer, and has less than 0.001 of false drag.
- The NACA 0012 with friction is within 3% of Ladson's lift up to 10 degrees, and stalls within 1 degree.
- The 65 degree delta wing is within 10% of the NASA figures. NASA's own uncertainty there is 0.012.
- The two methods agree within 5% at Mach 0.3 to 0.6 on every wing tested.
- The lift shown on the model adds up to the total lift.

## 10. Measurement and release

- [ ] Windows installer: try an install and uninstall on a clean PC. *Now: GitHub builds the setup on each `v*` tag ([release.yml](.github/workflows/release.yml)); it uninstalls the previous version first and installs per-user into the same folder. A clean second PC is still untried.*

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
| NASA almond, ogive, double ogive, cone-sphere | Woo 1993 measurements. *Almond done against the Austin RCS Benchmark Suite (set IIIA, 3.5 to 10.25 GHz): within 4 to 5 dB average in VV and 7 to 10 dB in HH; the tip-on travelling wave and the lobes from the tip are missing ([§4](#4-radar-calculation))* |
| Austin RCS Benchmark Suite: PRIME aircraft (closed and open ducts), camera boxes with ducts, plates | The suite's integral-equation references and measurements, with `tests/bench_austin.py`. The data stay outside the repository |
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
| Fine wind-tunnel solver next to the craft, on the graphics card (HIP or CUDA) in WSL | [PyFR](https://www.pyfr.org/) 3.1, pinned in `requirements-wsl.txt` | BSD-3-Clause |
| MPI for PyFR in WSL | `mpi4py` 4.1 with the `mpich` 5.0 wheel | BSD-3-Clause; MPICH licence |
| Volume meshes for PyFR | [gmsh](https://gmsh.info/) 4.15 (Python API, in `requirements.txt`) | GPL-2.0+ |
| Sound in elastic solids, reference | Not chosen | |

## 14. Range ground, water and weather

A rough simulation, far coarser than the wind tunnel: seconds, not minutes. Imported and hand-made features share one data layer, so nothing is held twice.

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

Heavy calculations run outside the window's drawing loop. Each writes its result to one compact file (NPZ containing explicit **volume** data—points, cells, velocity, pressure, density, Mach number, turbulence—and **surface** data—surface face/boundary tags, surface vertex/cell indices, wall pressure / Cp, wall shear / skin friction, and integrated forces), and the window draws lines, shocks, surface maps, and colours from that file.

**Rules**

- Always favor the graphics card first; use the processor only as a last resort (when no GPU backend is usable, a GPU build is unavailable for the target platform/device, or a fallback is explicitly triggered).
- Our own graphics-card code stays OpenCL: one code path for AMD and NVIDIA cards. CUDA/HIP/GPU support is allowed inside outside solvers when available.
- Every solver run follows the resource limits in `AGENTS.md` (`.claude/guardrails.py`): below-normal priority, at most min(logical cores − 4, physical cores − 2) threads, a free-memory check before starting, one heavy job at a time, and less than 90% of the card's memory.
- Enforce mesh size and memory guards before and during meshing/solving: cap target cell count per quality preset, estimate RAM/VRAM before launch, and warn or downscale if a mesh would exceed memory limits or risk desktop lockups.

**Fine solver: PyFR in WSL.** PyFR does not run on Windows (it needs `fcntl`), so it runs in a Python 3.12 venv inside WSL (Ubuntu 24.04), on the graphics card through HIP (AMD, ROCm for WSL) or CUDA (NVIDIA, CUDA for WSL), or on the processor (OpenMP) as a last resort. The program itself stays on Windows. The installer carries the pinned Linux wheels (`wsl_wheels/`, from `build.py wsl-wheels`), so setting up the venv needs no network. *Now: `wslpyfr.py` checks a distribution, sets up the venv and builds PyFR commands; `backend.py` picks the card, and `solvers.py` runs jobs within the limits above. A PyFR run on the RX 7900 XTX through HIP works.*

**Wind tunnel: the fine solver next to the craft**

*Now: one angle per run, each starting from the air of the nearest angle done; even cells in the OpenCL solver (grading was measured worse, see PROGRAM_NOTES); Fine runs mesh the layer touching the craft with gmsh and solve it with PyFR, its outer sides set from the OpenCL solution; the air and the skin are written to an NPZ file, from which the window draws shock sheets, Mach lines and vortices. Map weather is animated on the graphics card with weather-zone brushes, and the range uses multipath by ground type at each bounce.*

- [ ] Fine runs: pressure at a round nose on a faceted skin. *Now: cp about 1.7 at the nose of the 3 m test wing, where 1.06 is right (Mach 0.5); the lift is within 15% of theory. Order 2 in PyFR, which would cure it, diverges after a few steps on these meshes.*
- [ ] Fine runs on testplane: gmsh cannot mesh the layer (overlapping facets, or past the time limit, at its thin trailing edges), so the OpenCL result is shown with a note. Try a surface remesh before the volume mesh, or thickening trailing edges thinner than a cell.
- [ ] Measure time and accuracy on the NACA 0012, the 65° delta wing and testplane against today's detailed method. *Now: the 3 m test wing's Fine run takes about 70 s on an RX 7900 XTX, lift 9% under Helmbold's; testplane's Normal run takes 119 s (lift 0.30 at Mach 0.3, 4°).*

**Done when:**

- With no graphics card, the backend tests pass from recorded probe outputs, and the program falls back to the processor cleanly.
- A Fine run on testplane at one angle finishes in minutes on the RX 7900 XTX, with PyFR next to the craft and the OpenCL solver elsewhere, and passes section 9's checks.
- The weather animation keeps the range view at its normal frame rate on the RX 7900 XTX.

## 16. Order of work for section 15

1. **Fine solver accuracy:** meshing testplane's layer, a cure for the high nose pressure on faceted skins (smoothing the skin before meshing, or a stable order 2), then the timing and accuracy table for the NACA 0012, the 65° delta wing and testplane.
