# Program notes

Working notes on how the program should function. One fact per line where possible, so grep returns complete answers. Unfinished work is in [ROADMAP.md](../ROADMAP.md).

- VIRTUAL ONLY, decided December 2026: there will be no physical test samples. Everything is checked against published results, exact solutions and other programs.

## What the program does
- INPUT: a shape (mesh, CAD solid or drawn polygon), a layer stack per face, emitters, sensors, and the object's motion.
- OUTPUT: received signal per emitter and sensor pair, RCS or target strength, absorbed power per layer, temperature, infrared emission.
- MODES: radar in air, or sonar in seawater. The emitter's type decides; one range may hold both. Same geometry and stacks, different wave solver and material data.
- WINDOW: four tabs (Test Range, Model, Wind Tunnel, Report). How to use them: USER_GUIDE.md. Controls not built yet are in UI.md.
- AIR AND WATER: radar never reaches below the sea surface and sonar never above it. No signal crosses.
- FLOW: stack response table -> surface currents (PO) -> edge waves (PTD) -> bounces (SBR) -> received signal -> heat.

## Conventions
- UNITS: SI everywhere internally. Convert only for import, export and display.
- TIME CONVENTION: e^{+jwt}. Permittivity eps = eps' - j eps''. Permeability mu = mu' - j mu''. Loss is positive eps''.
- OPTICS DATA: often uses e^{-iwt} and n + ik. Convert to n - jk on import.
- LOSS TANGENT: tan d = eps''/eps'.
- FIELD AMPLITUDES: peak, not RMS. Power formulas use a factor of 1/2.
- POSITIONS: world in double precision; object geometry relative to its own centre. Single precision is off by 8 mm at 100 km.
- POLARIZATION: TE = electric field perpendicular to the plane of incidence. TM = parallel.
- STACK ORDER: interfaces numbered from the base outward. z_0 is the base surface.

## Equations: radar
- WAVELENGTH: lambda = c/f. 10 GHz = 3 cm.
- FREE-SPACE IMPEDANCE: eta0 = 376.73 ohm.
- CONDUCTIVITY TO LOSS: eps'' = sigma/(w eps0) = 17.98 sigma/f_GHz.
- LAYER (TE): q = sqrt(eps mu - sin^2 th); Z = mu/q; phase = k0 q t. Choose the root with Im(q) <= 0.
- LAYER (TM): same q; Z = q/eps.
- LAYER MATRIX: [[cos d, j Z sin d],[j sin d / Z, cos d]], impedances normalized to eta0. Multiply from the outer layer inward.
- OUTER MEDIUM: Z0 = 1/cos th (TE), cos th (TM).
- REFLECTION: R = (Zin - Z0)/(Zin + Z0). Metal backing: start from Z = 0.
- MATRIX WARNING: this form overflows for thick, lossy layers. Use a scattering-matrix form there.
- CONDUCTIVE SHEET (graphene, resistive film): surface conductivity sigma_s; add as a shunt admittance eta0 sigma_s, not as a thick layer.
- ENERGY CHECK: R + T + A = 1.
- RCS, FLAT PLATE at normal incidence: 4 pi A^2 / lambda^2.
- RCS, LARGE CONDUCTING SPHERE: pi a^2.
- dBsm = 10 log10(RCS in m^2).
- RADAR EQUATION: Pr = Pt Gt Gr lambda^2 RCS / ((4 pi)^3 Rt^2 Rr^2 L).
- FAR FIELD: distance > 2 D^2 / lambda. 1 m object at 10 GHz: 67 m.
- HORIZON: d_km = 4.12 (sqrt(h1_m) + sqrt(h2_m)), with normal refraction (4/3 Earth radius).
- DOPPLER: fd = -(1/lambda) d(Rt + Rr)/dt, from the exact velocities. A spinning body adds a spread of +-2 w r/lambda, r = its farthest point from the axis.
- AIR LOSS: ITU-R P.676-13 Annex 1 line by line, through a standard atmosphere. Vapour falls with a 2 km scale height.
- RAIN LOSS: ITU-R P.838-3, k R^alpha. Uniform below a typed height. Ignored below 1 GHz.
- GROUND BOUNCE (air.multipath): in the vertical plane through both ends, with the Earth's bulge added to the terrain profile, every stretch that mirrors one end toward the other, both legs clear, is a bounce; bounces closer together than half a first Fresnel zone count once. Each: Fresnel reflection of the ground type there x exp(-2 (k s sin g)^2), s the small-scale roughness and the terrain's spread about a straight slope within its first Fresnel zone added in quadrature, x spreading on a curved earth, added to the direct path with its own phase. Ground across the path is taken as level. On level ground it equals the earlier single bounce within 0.5 dB (tests/test_multipath.py). Sea: ITU-R P.527-6.
- ROZANOV LIMIT: metal-backed absorber, |integral of ln|R| d(lambda)| <= 2 pi^2 x sum(mu_static x thickness).

## Equations: heat and infrared
- ABSORBED POWER DENSITY: p = 1/2 w eps0 eps'' |E|^2 + 1/2 w mu0 mu'' |H|^2.
- KIRCHHOFF: emissivity = absorptivity at the same wavelength, direction and polarization only.
- STEFAN-BOLTZMANN: M = e x 5.670e-8 x T^4.
- MISCONCEPTION TO AVOID: absorbed radar is not converted straight to infrared. It heats the material, which emits according to temperature and emissivity.
- DEPTH: each layer is cut into slices and the loss in each is summed, at any angle and polarization.
- CONDUCTION: one dimension, through the stack. Solved by its natural modes, so any time is exact without stepping. Nothing flows into the body behind (worst case). Surface loss 10 W/m^2 K unless changed.
- STILL AIR LAYER: conduction only, no convection or radiation across the gap.
- SCALE: 1 W/m^2 absorbed warms a surface about 0.1 K at a combined loss of 10 W/m^2 K.

## Fast flight: friction, heat, growth and failure
Code in hot.py, and wind.skin. Tests in tests/test_hot.py.
- NO SLIDING COEFFICIENT: the friction of air does not depend on the material, as the friction of one solid on another does. It depends on roughness, skin temperature, speed and air. So materials have no friction column; stacks have a finish.
- FRICTION: smooth, .455 / log10(Re*)^2.58 (Prandtl and Schlichting). Rough, (1.89 + 1.62 log10(L/ks))^-2.5. Each is divided by T*/Te, and the larger governs. Local: (2 log10 Re* - .65)^-2.3 and (2.87 + 1.58 log10(x/ks))^-2.5.
- REFERENCE TEMPERATURE (Eckert): T* = .5 (Tw + Te) + .22 (Tr - Te), with Sutherland viscosity at T*. For a wall that takes no heat this gives .746 of the slow-air friction at Mach 2, against .744 from 1 / (1 + .144 M^2)^.65, the formula used before.
- ROUGHNESS: ks is the size of sand grains that slow the air as much. ks = 5.33 x RMS height, or 6.45 x average height Ra (Afzal, in Jaffer, arXiv 1810.05743, section 3.2). Finishes: data/aircraft/finishes.csv. Smooth paint is assumed until a finish is chosen, and the window says "assumed".
- ROUGHNESS OF A PATTERN (Flack, Schultz and Barros 2020, Fig. 8): ks = 2.48 krms (1 + Sk)^2.24 where the heights lean to peaks (Sk > 0), 2.11 krms where they are even, 2.73 krms (2 + Sk)^-.45 where they lean to pits. krms and Sk are the RMS and skew of the outermost surface. Measured on random surfaces with Sk from -0.7 to 0.7, so it is an estimate for regular patterns. Coating and pattern add as the root of the sum of squares (our choice).
- EVERYDAY SCALE: data/aircraft/roughness_scale.csv gives examples from mirror polish to pumice. The N grade is ISO 1302: N1 is Ra 0.025 um and each grade doubles it, with Ra = ks / 6.45.
- RECOVERY: Tr = Te (1 + r .2 M^2), r = .71^(1/3), rising to 1 where a face points into the wind: r + (1 - r) cos^2.
- HEAT FLOW: h = cf/2 x Pr^(-2/3) x rho V cp (Reynolds and Colburn), at the distance behind the nose, at least 1% of the length. Free-air speed and density everywhere. Turbulent from the nose.
- RADIATION: emissivity x sigma x (T^4 - Tair^4), only where emissivity is known. The sky is taken to be as warm as the air, which is the hotter case.
- TWO PLACES PER STACK: the hottest (nearest 5% to the nose, 95% most squarely into the wind) is checked for failure. The average place sets the echo.
- SOAKING IN: one dimension, five slices per layer, implicit steps, properties at each layer's temperature. Starts as warm as the air at the first moment. No heat leaves at the back. Where density, conductivity or heat capacity is missing the wall takes its final temperature at once: the worst case, and said so.
- GROWTH: expansion is the mean from room temperature. Layers are bonded, so all share one growth in the plane: e0 = sum(E' t a dT) / sum(E' t), E' = E / (1 - v). Stress = E' (e0 - a dT). Models are free of stress at 20 C, so cold air at height also loads a coating. Poisson's ratio is .3 where it is missing.
- FAILURES: past the highest working temperature, softens, melts; stress over yield (bent for good); pull over breaking strength; stretch over stretch at break, for rubbers without a strength and stiffness; and peeling when the stored energy, sum(stress^2 t / E'), passes what the glue holds. The body's own skin is never reported. All stored energy counts, so peeling is called early rather than late.
- GLUE: chosen for each stack: best for the temperature, Supreme 10HT epoxy, DOWSIL 93-076 silicone, or a typed energy. Best is the first in data/materials/adhesives.csv that bears the coldest and hottest temperature of the flight, or the hottest one. The epoxy comes first, up to 204 C, because it has the lower peel figure, so peeling is called early. Swapping the two rows makes silicone the default.
- GLUE FAILURES: too hot, too cold (below its rating), or peeled by the stored energy. The Model tab and Report show the result with each glue side by side. The glue line is left out of the echo.
- STEADY OR ALONG A PATH: the Model tab and Report use one temperature for the whole wall, for long flight at one height, up to Mach 4. The Test Range follows the path, so a short dash can survive a speed that long flight cannot.
- NEVER CALLED SAFE: with any value missing, the verdict says it could not be fully checked. Values are held beyond the end of their table, with a note once the wall is 50 C past it.
- WARM ECHO: layers thicken by 1 + a dT + 2v/(1 - v) (a dT - e0). Tiles and the body grow by the share e0. Conductivity and permittivity change where the table has a ratio. Up to 12 temperatures per flight, closer than an eighth of a wavelength of growth. Left out below 15 C of change. A metal body is still a perfect conductor.
- SIZE OF THE EFFECT: a flat metal plate echoes with the fourth power of its growth, so 1% of growth is .17 dB. Thin tuned absorbers and narrow lobes shift more.

## Equations: sonar
- WAVELENGTH: lambda = c/f. 50 kHz = 3 cm at 1500 m/s.
- IMPEDANCE: Z = density x sound speed.
- SOUND SPEED (Mackenzie 1981): c = 1448.96 + 4.591T - 5.304e-2 T^2 + 2.374e-4 T^3 + 1.340(S-35) + 1.630e-2 D + 1.675e-7 D^2 - 1.025e-2 T(S-35) - 7.139e-13 T D^3.
- MACKENZIE RANGE: T 2-30 C, S 25-40, D 0-8000 m. Check: T=25, S=35, D=1000 gives 1550.744 m/s.
- ABSORPTION (Ainslie and McColm 1998), dB/km, f in kHz, z in km: f1 = 0.78 sqrt(S/35) e^(T/26); f2 = 42 e^(T/17); a = 0.106 f1 f^2/(f1^2+f^2) e^((pH-8)/0.56) + 0.52(1+T/43)(S/35) f2 f^2/(f2^2+f^2) e^(-z/6) + 0.00049 f^2 e^(-(T/27+z/17)).
- ABSORPTION (Francois and Garrison 1982): more accurate and longer. Results are tabulated in data/seawater/reference_values.csv.
- EQUATION STATUS: coefficients were entered from memory, not read from the papers. Mackenzie reproduces the check value. The two absorption formulas agree within about 10% at 0.5-500 kHz. Confirm against the papers before release.
- PRESSURE: about 10 MPa at 1000 m.
- SOLID LAYERS: materials with a typed shear speed use stress and velocity matrices with both wave types. Checked against the Lamb-wave formula for a plate. Without a shear speed a layer is a fluid.
- BENT PATHS: 1,200 rays within 75 degrees of level, turned by the sound-speed gradient, up to 6 paths kept. Surface echo = -1. Seabed echo loses a typed number of dB.
- SOUND TRAVEL TIME: the receiver and object are placed where they are when the sound arrives.
- SEA NOISE: Coates' fit to the Wenz curves (turbulence, shipping, wind, heat), less the beam's directivity.
- BUBBLE RESONANCE: rises with the square root of pressure, so about 10x from the surface to 1000 m.
- SOLIDS: carry shear waves as well as compression waves. The radar layer matrix is not enough.
- RADAR IN SEAWATER: reaches about 12 mm at 1 GHz and 2 mm at 10 GHz (rough estimate). Not a supported mode.

## Textured, conforming stacks
- RULE: z_i(x,y) = z_(i-1)(x,y) + t_i + h_i(x,y). The underside of layer i is the top of layer i-1.
- CARRY-THROUGH: 1 = relief below shows through, like paint. 0 = layer levels off, like poured resin.
- FLAT FILL: z_i = max(z_(i-1)) + t_i + h_i. The typed thickness is the least thickness, over the highest point below; the fill is thickest in the valleys. Over random relief the highest point is taken as 3 RMS heights above the mean (stated in the warnings).
- VALID ONLY IF: local thickness z_i - z_(i-1) > 0 everywhere.
- EFFECTS DO NOT ADD: waves from different interfaces interfere. Compare complete runs with and without a feature. Absorbed power does add across layers.
- METHOD BY FEATURE SIZE (against the wavelength inside the material): much smaller = effective medium; similar and periodic = RCWA or Chandezon; random and shallow = layered rough-surface model; much larger = local flat stack; otherwise full-wave.
- KEY PAPER: Li, Granet, Plumey and Chandezon 1996, doi 10.1088/0963-9659/5/2/002.

## Tiles
- DEFAULT TILE: half the shortest wavelength in the test range. No standard was found for tile size.
- LARGEST TILE: the longest wavelength in the test range.
- WHY HALF: a pattern of period p reflects straight back where sin th = m lambda/(2p). Impossible for p < lambda/2.
- EDGES: relief fades to flat within one tile of a sharp edge or seam. Area between uses a mix of textured and flat reflection.

- SHARED TILE: patterns of different lengths get the shortest tile that holds whole repeats of each, or a message that none is practical.
- EVEN COAT: thickness measured square to the surface, by offsetting the relief below it.
- RANDOM ROUGH SURFACE: shallow relief with a Gaussian correlation. Power leaving the mirror direction is spread by the Kirchhoff series and added without phase.

## Shape editing
- SOLIDS: the CAD shape (OCP, OpenCascade) is the model. Triangles are remade from it for drawing and calculation, and are not saved. Built-in shapes are solids too.
- SOLIDS STAY SOLID through moving flat faces, rounding, extruding, deleting faces, joining, scaling and mirroring. Anything else turns them into a mesh, after a question.
- SYMMETRY: one mirror plane per model. Drawn shapes start with it on (y = 0). Edits are repeated on the other side.
- FINDING THE MIDDLE: for the three axes and the principal directions, try rows of nodes near the centre of area, the midpoints between two such rows, the middle of the outline, and the centre of area. Score each by how far the 80% of reflected points that fit best lie from the surface, so one long wing or mast does not count. Without a row of nodes there, refine the place by a search. Where no plane fits within 0.5%, a plane on a row of nodes (a spine) wins over a slanted one that fits up to 3 times better. Our method.
- CUT AT THE MIDDLE: faces that cross the mirror plane are cut along it before a half is copied. Both pieces stay, so the volume stays.
- SYMMETRY TEST ON IMPORT: compare the outlines of the two halves about that plane. Uneven share = largest gap / half the size across the plane. 5% or less: ask. The 5% is the user's; this way of measuring it is ours.
- MIRRORING: cut at the plane, keep the chosen half, reflect it, join. A CAD solid stays a solid.
- ROUNDING, CAD: exact fillets. ROUNDING, MESH: a prism with a circular side is cut away along each edge; corners take the shape a ball leaves.
- BEND WITHOUT STRETCHING: as-rigid-as-possible (Sorkine and Alexa 2007). Locked nodes and nodes outside the reach are fixed.
- FEWER FACES (simplify.py): every mesh is first made into closed surfaces. Faces are paired across each edge. Where more than two meet, the pair with the body between them belongs together, by angle. Each hole gets a lid, which is taken off again unless holes are to be closed. Manifold's `simplify` then removes nodes while surfaces stay within the threshold.
- NEARLY FLAT AREAS: groups grow from the largest faces, within an angle (5 degrees to start) and half the threshold of their average plane. Nodes move the shortest way onto all the planes they belong to, then the mesh is simplified again by half the threshold. A face that would turn over keeps its nodes.
- AUTO: closes holes, joins overlapping parts, removes what is sealed inside (unless the model has several stacks in use) and parts under 0.2% of the size. Then it takes the largest threshold, up to 0.3% of the size, that changes area and volume by no more than 0.5% before averaging, and moves 99% of the surface by no more than 1.5 times the threshold. These limits are ours.
- FIGURES SHOWN: 12,000 points spread over each surface, and the distance of each to the other surface. The farthest and the 99% figure are both shown, because a thin part that vanishes sets the farthest one alone.
- CHECK, PRACTICE MODELS (December 2026): four downloaded aircraft of 0.7 to 13.8 million faces came out closed with 23,000 to 79,000 faces, volume within 0.1%, in 7 to 18 seconds each.
- ECHO AND THRESHOLD: a surface moved by 1/16 wave shifts the phase by 45 degrees there and back. Above that the program warns.
- HUGE FILES: above 1.5 million faces an import is simplified by 0.001% of its size or more until it is below that. The message gives the figure.
- MERGE WITHIN: nearest groups join first, and no group grows wider than the distance. A group is put back where it would turn a face over or open a closed mesh. Before December 2026 chains of close nodes fell together into one, which turned fine meshes inside out.
- 3MF: own reader (threemf.py), read in blocks, because one practice file holds 1.4 GB of text. Follows components, placements, the unit and parts in other files of the package. Colours, supports, beams and slices are left out. Specification: https://github.com/3MFConsortium/spec_core and https://github.com/3MFConsortium/spec_production
- AREAS FOR CHOOSING: end at 30 degrees. Where that runs 60% or more of a mesh together, 15 and then 8 degrees are tried. Layers and edge waves always use 30.
- EVEN MESH: split long edges, join short ones, flip to Delaunay. Sharp edges, seams and locked nodes stay.

## Bounces
- CORRECTED December 2026: before this, one ray that met a face almost edge-on could supply most of the echo. The faceted aircraft at 9.4 GHz read +15.1 dBsm and is -10.9 dBsm. Bounce results saved before then are wrong for any shape that is not convex. Recalculate them.
- GRAPHICS CARD: OpenCL, single precision, positions relative to the body. Agrees with the processor within 2%. Uses 12 times the rays.
- PATTERNED FACES: rays follow the mirror reflection and the side lobes of a repeating pattern. Side lobes run on the processor only. Swapping emitter and receiver gives the same echo (tested).

## Samples and search
- EPS AND MU FROM S11, S21: Nicolson-Ross-Weir, free space or waveguide. The number of whole wavelengths in the sample is the one whose group delay matches the measured delay. Unreliable where the sample is a whole number of half wavelengths thick.
- DESIGN SEARCH: tries every allowed order of layers, then differential evolution on thickness and sheet resistance. Random start with a fixed seed. Flat layers only.

## Mitigation report
- TOTAL: mean RCS of the same shape in bare metal, in dBsm, minus mean RCS with layers. Mean is taken in m^2, then converted.
- SHARES: Shapley value over two features per layer, material and geometry. Shares add up to the total.
- MATERIAL OFF: layer becomes air of equal thickness. GEOMETRY OFF: texture becomes flat.
- BODY SHAPE: reported separately, as the change between the first and current shape, both in bare metal.
- dB/m^2: not a correct unit for RCS. Use dBsm.

## Detection
- CALIBRATED SENSITIVITY: where power and noise are unknown, assume the published range is where a reference target is just detected. Reference RCS is an assumption (default 1 m^2) and is shown.
- RADAR: margin_dB = 40 log10(Rmax/R) + 10 log10(RCS/RCSref) - extra losses. R = sqrt(Rt Rr).
- SONAR: margin_dB = 40 log10(Rmax/R) + 2 a (Rmax - R) + TS - TSref.

## Terrain
- HEIGHTS: metres above sea level, sea surface at 0. One height map for land and seabed.
- STORAGE: flat ground and brush strokes as settings; imported maps as compressed heights.
- RIDGES: Deygout's method, at most three edges. v = h sqrt(2(d1+d2)/(lambda d1 d2)).
- GOOGLE EARTH: not allowed by its terms. See data/terrain/sources.csv.
- GROUND TYPES (ground.py): one layer, in order: imported WorldCover grid, imported OpenStreetMap areas, hand-drawn areas, rivers (strokes ["river", points, width, bed, source] in Site.strokes, cut flat at the bed across the width with banks a quarter of the width wide), sea. Later lies on top. Each type has a roughness length (WMO-No. 8 p. I.5-13), a radar ground (ITU material, or fresh water by ITU-R P.527 with salinity 0) and a cover height (forest and town 10 m = 10 z0, Counehan 1971). Cover adds to the line-of-sight profile for radar, light and defences, except within 30 m of the sensor (its clearing). WorldCover classes: 10 and 95 forest, 20 shrub, 30 and 100 grass, 40 crops, 50 town, 60 rock, 70 snow and ice, 80 water, 90 wetland. OSM: rivers 30 m, canals 15 m, streams 5 m wide unless tagged (assumptions); buildings become town.
- RANGE WIND (rangewind.py): log law with the 10 m wind taken over open terrain (z0 = 0.03 m), meeting the local log law at an assumed blending height of 60 m. Speed-up dS = B h/L (B = 2 ridges and valleys, 1.6 hills, 0.8 escarpments; Taylor and Lee 1984 eq. 10), decaying as exp(-A dz/L) (A = 3, 4, 2.5; eq. 14), h/L capped at 0.5 and dS at 1.2. h and L are found along the upwind line within 5 km: above the lowest ground upwind for a crest, below the highest for a lee or valley (an extension of the guidelines). Ridge or hill by the crosswind half-width (3 L or more is a ridge); escarpment when the ground stays above h/2 for 3 L downwind. Detailed: u = u0 + grad(phi), div u = 0 on a block grid (open sides and top, closed ground), one conjugate-gradient solve; the ridge test keeps dS within 20% of the rule. Air temperature: 6.5 K/km from the site's temperature 2 m over the range's centre.
- WEATHER (weather.py): Open-Meteo, wind in m/s; rain is the previous hour's total taken as a rate; fog is set from visibility under 1 km (the definition of fog); past weather has no visibility, so fog is kept. Cloud cover is used only when a kind of cloud is already chosen.
- SENSOR BASES: radar, receivers and defences on land stand on a level square base 4 m across (terrain.BASE, a convention, not a survey figure). Its top is the highest ground under the footprint (9 by 9 samples); its height above sea is the reference for the sensor's height. On water a radar is drawn on a boat and a receiver on a buoy, measured from the sea surface. The drawn base widens with the on-screen marker so the marker never overhangs it.

## Waterproofing (sonar mode)
- RULE: the outermost layer must be rated waterproof, on every exposed face, edge and hole.
- DECIDED December 2026: sonar refuses to run otherwise. This covers the simulation, heat map, report, sweeps and full sphere (`need_waterproof` in project.py). "Not rated" counts as not waterproof. Parts sealed inside a closed shell do not count, nor do stacks with a typed echo. An object that stays above the water is not checked.
- ASSUMPTION: materials under the coating stay completely dry. Leaks are not modelled.
- PRESSURE STILL APPLIES: a coating does not protect foam, balsa or cardboard from being crushed.
- NYLON: absorbs some water, so it needs a coating.
- RATINGS: data/materials/coverage.csv, columns water_rating and outer_layer_in_sonar.

## Range limits
- RULE: published figure for a real system, plus 10%. Values in data/sensors/presets.csv.
- ACHIEVED RANGE: smallest of the preset limit, the horizon, and where the echo falls below noise.
- SCOPE: ground, ship and airborne radar. No satellites.
- 10% MORE RANGE: needs 1.1^4 = 1.46x the power.

## Windows, ports and intakes
- STORAGE: a model keeps its shape before any opening (bare) and a list of openings. The cut shape is made again from both after each change, so an opening can be edited or removed later.
- OUTLINE: drawn on a plane that touches the surface, then carried onto the surface along its own axis, so it may cross several faces.
- INTAKE RULE (changed December 2026): an intake may be covered or uncovered. Never refuse to calculate an uncovered one.
- UNCOVERED INTAKE: open metal duct with an engine face at its end. Bounces are followed inside. Default depth 4 x width is an assumption, not sourced.
- ENGINE FACE: flat plate 4 pi A^2 / lambda^2, less 15 dB. The 15 dB is from one X-band measurement (8.9 GHz) seen only as a search extract. Adjustable.
- GROUPS AND MARKS: every face has two tags, its innermost group and its mark (control surface or intake cover). Edits pass them on as they pass on the stack, and no tool joins faces across a border between them. Groups mean nothing to a calculation.
- ONE FLAT FACE: the plane through the area-weighted centre of a patch, along the sum of its area vectors. Refused when that sum is under 20% of the area. The patch's nodes are dropped onto it. Flat neighbours whose rim moved are filled again, and small neighbours that would turn over are taken in.
- MARKED FACES: the kind of a face (window, intake, exhaust) is kept by its stack, so it survives every edit. Intake covers are marks over the stack the faces have, so they follow the body. A marked intake echoes like the engine face above, with no duct.
- STATIC PARTS: old control-surface marks remain saved but are ignored by airflow, radar and range simulations.
- CHECK, UNCOVERED: a round intake of 60 cm radius is within 6 dB of the published engine figures from 2 to 10 GHz (data/aircraft/intake_echoes.csv).
- CHECK, BOX RECESS: compared with the waveguide modes of the recess, worked out separately. Rays read up to about 3 dB high, because they leave out how waves spread at the mouth.
- DUCT LIMITS: ray methods lose accuracy in ducts deeper than about 3 widths with changing cross-section (van der Heul 2006). The program warns beyond that.
- F-117 GRID: 1.5 cm spacing is the user's figure and the default. A secondary source gives openings of 1.9 x 3.8 cm spaced 1.5 cm, so opening and spacing are separate settings. Cut-off: 10 GHz for 1.5 cm, 7.9 for 1.9 cm, 3.9 for 3.8 cm. Above it only absorption in the grid helps.
- GRID OF METAL BARS: mode matching between plane waves outside and waveguide modes in the cell. Matches Marcuvitz's formula for thin strips in the long-wave limit. No bars gives the open duct, and no openings gives the solid surface.
- GRID OF RESISTIVE BARS: lowest mode between resistive walls, slice by slice through the depth, so resistance may change from front to back.
- GRID, DEEP CELLS: a square cell of side a passes waves only above f = c/(2a). 15 mm gives 10 GHz. Below that the wave fades with depth as exp(-2 pi d sqrt((1/(2a))^2 - (f/c)^2)).
- BEHIND A GRID: the share of radar that gets through continues into the same duct as an uncovered intake, and passes the grid again on the way out.

## Cardboard and published patterns
- CORRUGATED BOARD: liners plus wavy paper, solved as a pattern. Flute height = typed thickness - liners (2 for single, 3 for double). Double uses a C and a B flute, sharing the height in the ratio 3.6 : 2.5.
- PAPER: 0.24 mm, worked out so that a C-flute board has the measured density, 139 of 696 kg/m3. Flat board (eps 1.93, tan 0.056) is taken as the paper.
- CHECK: calculated boards fall inside the measured permittivity range of 1.17 to 1.24.
- CARDBOARD ESTIMATE (no study found, see REFERENCES.md): calculated here from paper and flute shape, straight on, average of both polarizations. Paper is held at its 3 GHz value above 3 GHz, which is an assumption, so these are estimates. Cardboard lets nearly all radar through: it neither reflects nor absorbs much.

| Board | Echo of the board alone at 3, 10, 35 GHz | Echo lost with metal behind it at 3, 10, 35 GHz |
|---|---|---|
| Flat, 1 mm | -31, -20, -12 dB | under 0.1, under 0.1, 0.3 dB |
| C flute, 4.1 mm | -33, -26, -16 dB | under 0.1, 0.1, 0.2 dB |
| Double (C and B), 6.8 mm | -29, -24, -19 dB | under 0.1, 0.3, 0.6 dB |

- SEE-THROUGH SHELLS (`past_covers` in rcs.py): a cardboard drone is not an absorber. Radar passes the board and echoes from the motor, battery, wiring and payload. A stack counts as see-through when nothing is behind it (base Air), it has a layer, and none is a perfect conductor. Parts that share no node with a see-through face are the contents.
- SEE-THROUGH, METHOD: total = whole model + t1 t2 (contents without the shell - contents that the shell leaves in view). t is the field left after the sheets between the contents and the emitter or receiver, by angle, averaged over the side of the contents that faces it. Sheets behind each other multiply.
- SEE-THROUGH, LEFT OUT: delay in the sheets, their far walls, bounces between shell and contents, and metal painted onto part of the shell itself. A window cut as an opening keeps its own "behind" setting. Sonar does not use this.
- INSIDE A SHELL: parts wholly inside a closed part meet no wind, so the wind tunnel and the heat of fast flight leave them out.
- PATTERN PRESETS: data/textures/presets.csv holds the figures, rcsrange/presets.py makes the stacks. A stack remembers its preset, so the program says when it was changed, scaled, or used outside the tested range.
- PRESET AGREEMENT: the chamber pyramids meet their 40 dB rating. The iron-filled pyramids and honeycombs do NOT match their paper (-36, -8 and -10 dB at best against -50, -13 and -37), because the paper gives no material values and a similar rubber is used.
- SEALED HOLES: cylinders inside rubber with their own resonance, Leroy et al. 2009. Other holes sealed on all sides are not modelled.
- METAL RELIEF: solved as a strong conductor, about 0.1 of the reflected wave off in tests, and more near a quarter wavelength of depth. A sheet over relief is off by up to about 0.15.

## Echo graphs and heat map
- FULL SPHERE: emitter and receiver together. Coarse directions first, then finer near strong echoes. Says when lobes are narrower than the step.
- 3D SURFACE: sphere.lobes draws each echo as a round lobe, sphere.LOBE = 14 degrees from tip to foot for a full-strength one, on an even mesh; where lobes meet, the higher one counts. Heights are the calculated levels; widths are for the eye only. Radius = level in dB above a floor. Colour carries the same value. Depth peeling mixes the near and far sides.
- ONE RESULT FOR EVERY TAB (pattern.py): results["study_all"] holds the last pattern with a key of what it depends on: shape, stacks, openings, the materials in them, frequency, sonar and water, polarisation, edges and bounces. Names, the site and the other objects are not in it. The Small Scale Range and Radar Profile both read and fill it. Fineness is not in the key: a coarser pattern is shown with a note. A .rcsecho file is a small project of one model and its pattern; on import the key is worked out anew from the file's model.
- PATTERNS IN RANGE RUNS: simulate._pair reads a monostatic, unheated echo from pattern.find (same key, so same model, stacks, frequency, polarisation, edges and bounces). pattern.toward blends the three corners of the triangle in dB. results["patterns"] keeps the 8 before the last one, for other radars and models. Checked on the example aircraft (10 m, 9.41 GHz): equal to rcs.scatter within 0.006 dB at its own directions; along a fly-past the median differed by 1.8 dB (2,500 directions), 1.0 dB (10,000) and 0.1 dB (40,000). Nearer than 2 D^2 / wavelength the pattern does not hold: straight overhead at 700 m it gave 9 dB more on average than the near-field calculation, all from one flat-belly step.
- SIDE AND TOP GRAPHS: cuts at azimuth 0/180 and elevation 0, taken from their own fine sweep, not from the sphere.
- LIMIT, RADAR: -30 dBsm. No official figures exist. Public estimates: F-22 -40, F-35 -30, F-117 -25 to -30, B-2 -20 to -40, mostly nose-on and with no frequency stated.
- LIMIT, SONAR: 15 dB, from a tiled 1:15 BeTSSi model at 5 kHz (-8.1 dB) plus 20 log10(15) = 23.5 dB. That is 333 Hz at full size.
- LIMIT AND SIZE: a level in dB is for one size of object. Compare a small test model only after scaling: full size = model + 20 log10(scale), at frequency / scale.
- LOW ECHOES: at -30 to -40 dBsm the parts left out (creeping waves, coated edges, gaps) can be larger than the echo.
- HEAT MAP: each spot has a receiver as good as the emitter's own, pointed at the object. Uses the two-direction echo, air loss, hills and, for sound, bent paths. Equal to receivers in the simulation (tested). The emitter's own light on the ground is left out.

## Radar test chamber
- FILES: rcsrange/chamber.py (field map and absorbed power), rcsrange/ui/radar_tab.py.
- FIELD MAP: level plane through the model's centre, emitter on +x at 0.46 of the width. Incident density spreads as 1/d^2 from the emitter; the echo as sigma_bistatic / (4 pi r^2) (radar equation, Knott, Shaeffer and Tuley, section 2.2), with sigma from rcs.scatter every 3 degrees of azimuth and interpolated. Added as powers without phase. Points where the model blocks the line from the emitter (ray test on the turned, centred mesh) count the echo only, because the forward lobe of physical optics cancels the wave there. Walls are perfect absorbers. Points nearer than half the model's size to its centre are left blank. Tested: a 0.5 m metal plate gives 4 pi A^2/lambda^2 face on, 0.75 of that 60 degrees aside when turned 30 degrees, and the density falls as 1/r^2.
- FITTING: every model new to the tab, including the first one it picks by itself, is scaled so its largest side is the 1 m test volume (radar_tab.fit_scale). A scale saved with the project for that model is kept. The panel says the scale and the real largest side.
- FULL SIZE (stealth.full_size): a model shrunk by k and lit at f has the echo of the full-size model at f x k, times k^2, because for a perfect conductor the scattered field depends only on size / wavelength, and echo area grows with size squared (no source page recorded; checked by the test below). Layers are not scaled with the model, so with layers this rule does not hold. The stealth scale therefore does not convert: preview and scan also run the unscaled model at the same frequency, and the scale shows that. Tested: a 0.4 m metal ball shrunk by 2.5 at 3 GHz, divided by 2.5^2, matches the full ball at 7.5 GHz within 0.1 dB, and both read pi r^2 within 1 dB.
- STEALTH SCALE (stealth.py, plots.StealthScale): levels from data/aircraft/echo_thresholds.csv. Reported stealth aircraft (-40 to -30 dBsm, press estimates) as a band; the default limit, -30 dBsm, as a dashed line; typical echoes for a centimetre wave radar from the Wikipedia list (insect to cargo aircraft). Effective stealth means a full-size echo at or under the default limit. Range against the echo, as a share of the range against 1 m^2, is sigma^(1/4) from the radar equation (-30 dBsm: 18%; -40 dBsm: 10%). The same-size metal ball is pi (L/2)^2, L the model's largest side.
- ABSORBED: per lit face, power = area x cos(incidence); the emitter's field is split into TE and TM on that face (the share of E square to the plane of incidence is TE) and stack.flat_response gives R, A and T at that angle. Faces one by one, as in physical optics; no bounces between faces, no field followed through the layers. Tested: metal reflects everything; a Salisbury screen at 10 GHz absorbs everything face on.

## Wind tunnel
Airflow only, over any closed shape. No engine power, fuel or thrust calculations. Models and control-surface marks stay static. Air can pass through intakes and exhausts (PASSAGES below). Face-deletion operations cap the removed region flush to its existing boundary and inherit adjacent face stacks.
- SMOOTHED SURFACE (optional): tunnel.smoothed applies Taubin lambda|mu smoothing (Taubin 1995; lambda 0.5, mu -0.53) to a copy of the skin for the airflow only. Edges where faces meet at more than the crease angle (30 degrees, as model.CREASE) are real edges: their nodes move only along the edge where it runs within 60 degrees of straight, and stay put where edges meet, bend or end. Nodes whose angle deficit exceeds the crease (pointed tips) stay put. Faces and their order are kept, so stacks still match face by face. Nodes are only moved, so a coarse mesh stays coarse. The run notes the largest move, the kink between facets before and after, and the volume change, and warns when nodes move more than 1% of the length or the facets get rougher. Taubin's filter grows a closed surface slightly (about 1% on a faceted ball after 10 passes).
- FILES: section.py (wing sections), wind.py (quick), flow.py (detailed), tunnel.py (complete runs for the window). flight.py keeps the centre of gravity, the force table and the static margin for the Stability panel; its trim, powered, gliding, hover and envelope code is parked, as is most of thrust.py (see PARKED CODE).
- BODY AXES: x to the nose, y to the left, z up. Nose-up moment and left side force are positive.
- CHOICE, BY SPEED (0 to Mach 6.7, wind.TOP): quick panels to Mach 0.7; detailed only from 0.7 to 5 (transonic and supersonic, shocks); from Mach 5 (wind.HYPER) quick is modified Newtonian, Cp = Cp_max sin^2 of the angle the air meets each face, Cp_max the pitot pressure behind a normal shock (Lees 1955; Anderson, Hypersonic and High-Temperature Gas Dynamics, 3.2), no pressure on faces the air does not meet. Detailed covers Mach 0.01 to 6.7; below 0.01 (3.4 m/s at sea level) dynamic pressure nears the rounding of 32-bit numbers, so it solves at 0.01, where the air is equally incompressible and the coefficients are the same. With no wind there is nothing to solve. Tested: the 10 degree wedge matches the exact oblique-shock pressure within 2% at Mach 2, 5 and 6.7.
- HOT AIR (wind.gas_notes): all methods use a perfect gas with gamma 1.4. The run notes when the nose's total temperature passes 800 K (vibration, gamma falls), 2,000 K (oxygen splits) and 4,000 K (nitrogen splits; perfect-gas results unreliable), after Anderson, chapter 9.
- PASSAGES (ducts.py): intakes, exhausts and thrust ports are closed by lids drawn on the airflow surface. Wind Tunnel runs: air enters and leaves at the aircraft's speed and free-stream pressure, losing nothing (the user's rule); the airflow methods blow it through the lids (a source term in the panel method; a wall speed in the detailed method's mirror cells), with the exit speed set so mass is kept when the areas differ. Stability: a lossless duct, flow limited by exits, intakes choked below Mach 1, or capture above it. The force of the inside air, -(p - p_free + mass flow x speed / lid) x lid x n on each lid, is added and listed as "Air through intakes and exhausts", the pressure square to the lid and the momentum along the opening's axis. Exhausts point backward (the user's rule: only rearward exhaust is tested; powered flight may come later): the air leaves along the opening's axis, and the detailed method's wall cells give it the matching speed along the lid as well as through it. Leaving at the wind's speed, it fills the blunt base behind a nacelle instead of a wake, so drag falls to friction and the air settles; it neither entrains nor speeds the outside air (that needs a faster, powered jet). Stability only: no thrust.
- UNSTEADY AIR: when the detailed method's lift or drag still moves by more than 1% over its last 8 checks (blunt bodies such as cars shed vortices; jets across the stream flap), the result is the mean of the surface over the last 16 checks (800 steps), and the note gives the swing. Tested on a 4.5 x 1.8 x 1.4 m box at Mach 0.01 to 0.3: the nose's pressure coefficient is 0.98 to 1.0 at every speed.
- WHY MACH 0.7: the simple correction 1/sqrt(1 - M^2) fails once air over the body reaches the speed of sound. Thick shapes get there earlier, so the quick method warns when its own result shows it.
- AIR: US Standard Atmosphere 1976, with a typed temperature offset.
- WING SECTION: vortex panels (Kuethe and Chow), boundary layer by Thwaites, Michel and Head, drag by Squire and Young, separation by Kirchhoff's flat-plate rule. Separation at a shape factor of 1.8, the low end of the usual 1.8 to 2.4.
- QUICK: potential panels with a trailing wake (Hess and Smith 1967; Katz and Plotkin 2001) on matched rows above and below, so a thin wing gets no false lift. Lift due to vortices over sharp edges swept more than 45 degrees: suction analogy (Polhamus 1966, 1971).
- QUICK, DRAG: from lift (wake), friction (flat-plate formula with finish and skin temperature, see "Fast flight"), and blunt areas (least certain), shown apart.
- QUICK, LIFT LOST TO FRICTION: the section at a quarter of the span is calculated with and without its boundary layer, 2 degrees above no lift. That share of lift is kept, eased for short wings by (1 + 2/A) / (1 + 2k/A). About 4% on a wing of aspect ratio 6 at Re 6 million. Not used for wings that fly on vortices, or where no section can be cut; the result says which.
- DETAILED: compressible finite volumes without friction on a stretched Cartesian grid, with the body immersed in the cells (Mittal and Iaccarino 2005). HLLC fluxes (Toro 1994), second order with a limiter, explicit local time steps. Starts on two coarser grids.
- DETAILED, FRICTION: added afterwards from the quick method's formula. Stall and shock-induced separation are not shown.
- DETAILED, SYMMETRY: half the model when there is no sideslip and the model is symmetrical.
- DETAILED, SIZE: 72 bytes per cell. Quick 2.5 million, Normal 4 million and Fine 8 million cells (flow.CELLS). 10 times fewer on the processor (flow.SLOW). Even cells need that many: the ONERA M6 wing at Mach 0.84 gave lift 0.247, 0.242, 0.258 and 0.260 at 0.3, 0.8, 1.5 and 2.5 million cells against 0.27 measured. 2.5 million take about 7 s on a Radeon RX 7900 XTX. More than 8 million brought nothing (2026-12-14): lift .272, .276, .271 and .277 at 4, 6, 8 and 12 million, mean pressure error above the wing .115, .089, .078 and .097, in 15, 22, 34 and 65 s. Until 0.1.6 Normal was 12 and Fine 40 million.
- DETAILED, CELLS BY FRONT-FACING AREA (user, 2026-12-15; flow.cells_for): on the graphics card the count grows with the area seen from ahead over the length squared, from flow.SLIM = 0.03 up, to MOST_MORE = 4 times at most and within the card's memory. Measured shares: F-16 .027, testplane .039, Cessna 172 .042, Reclaimer .104, Enyaq .118, cube 1. The grid scales with the model, so the size in metres itself does not matter.
- DETAILED, STREAMLINES (2026-12-15): a drawing step is 1/110 of the length, often two or three cells. Near a wall it could land inside the body, and the stream ended there although its air still moved at 16 to 105% of the wind: all 8 that stuck on the Reclaimer, F-16 and Cessna did so less than a cell from the skin, and no cell was frozen. Such a step is now taken in four parts along the skin, without its motion into the wall (flow.Field.slide). Of those 8, one is left, in air at 2% of the wind. The Reclaimer at 13.9 million cells and 2,500 steps a level: 84 s, no cell spiralled (checked every 50 steps), 75 of 76 streams pass, the last one ends in a corner. Lift .081 and drag .131 there, swinging by .013 and .007, so not final figures.
- DETAILED, STUCK CELLS (2026-12-15, user's idea): every 50 steps each cell's air is checked for values that cannot occur (`flow.wrong`, `ends`; below Mach 1 the limits are density 0.05 to 3 and pressure 0.02 to 5 times the wind's). The run no longer stops at such a cell. First its air is reset and its walls are stood square, as in a step-shaped grid; if it spirals again, the cell is closed, that is, counted as part of the body, and the run says how many (`flow._rescue`). At most 12 rescues and 0.2% of the cells next to the body, else the run ends with its message as before. Closing first was tried: on a ball it gave a drag of 0.16 where there is none; squaring the walls first left the drag unchanged.
- SHARING WORK OUT (2026-12-15, user's idea): `limits.share_out` runs many like calculations on threads and watches the processor, memory and card memory while it does. It adds a thread while all three are under 75% and the last one added made the work faster, and drops one above 85%. Used for radar looks (`rcs.scatter`) and the 3D pattern (`sphere.Echo`), each thread with its own queue on the card and the same model in card memory (`gpu.Tracer.twin`). Reclaimer, 2.15 million faces, 36 looks: 33.1 s before, 3.7 s now, largest difference 0.0075 dB; most of that is the faces lit directly, now summed on the card. Detailed airflow is one calculation that already fills the card's queue, so there the work between steps was spread over the cores instead (`flow._spread`, `_weights`) and grids are kept for other angles: 4 million cells, 1,000 steps a level, 23 s before, 15 s now, same lift and drag.
- LARGE MODELS AND THE WINDOW (2026-12-15): manifold3d, which merges faces, lets no other thread of its process run while it works (a clock in the same process got 5 of 900 ticks), so the window froze however many cores were free. Files over 5 MB are therefore read in a helper process (`model.import_apart`), and Simplify and Auto on models from 100,000 faces work in one that stays until the preview is used or left (`simplify.Far`, `procs.Helper`). Reading the Reclaimer (5.9 million faces): 119 s before, 98 s now, with the window free throughout. Thinning starts each try from a solid already made lighter by at most a quarter of the distance, and aims at 70 to 100% of the faces allowed; the surface moves by up to 0.024 mm on 158 mm. Starting from the last lighter solid took 69 s, but only the small rest of the distance then counts, and a ball was thinned to 11,300 faces of 20,000 allowed.
- QUICK, FINS IN SIDESLIP (2026-12-15), for models solved on their own faces: (1) a fin's trailing edge broken into short pieces, or blunt, is joined into one line along panel edges (`wind.fin_tails`), since pieces shed no wake and both rims of a blunt edge shed two that cancel at huge strengths. (2) The fin's side force is taken from that wake, by Kutta-Joukowski, at a quarter of the fin's chord (no longer than the fin is high); the skin's pressures show almost none of it. (3) On a model whose sides mirror each other, the side force, roll and yaw found at no sideslip are noise and are taken off (`Quick._sideways`). Cessna 172 at 5 degrees, Mach 0.2, in body axes: side force .010 with 3,600 panels and .018 with 7,000, Detailed .024; yawing moment -.002 and -.013, Detailed -.016. So Quick is low, and Detailed stays the better choice for sideslip. Roll has not been compared. The F-16 goes through the grid, where none of this applies.
- DETAILED, CLOSED GAPS (user, 2026-12-15: treat them as spheres of air that the flow passes by, like a golf ball's dimples; do not fill them in, treat them as closed). The model is never changed: the cells in a closed gap are left out of the calculation (flow._close, Box.closed), and faces inside take the pressure of the nearest face outside and no friction (flow._mouths). Closed are: (1) air with walls on four sides or more, one of them fore or aft, across gaps up to flow.GAP = 20% of the body's length (user, 2026-12-15: 18 to 20; it was 4%), and rows of gaps, see the next line; (2) air sealed inside the body, at any size; (3) at any size of cell, cells with 4 walls or more or with walls on opposite sides. Rules 1 and 2 leave alone the air between tail fins, under wings, in tubes open at both ends and in nozzles that blow. Shares closed on the Reclaimer were measured with the old 4% and are not quoted any more. No drag is taken off for it: a golf ball gains because its dimples make the air turbulent early, and the air round a full-size craft already is.
- DETAILED, ROWS OF PILLARS (user, 2026-12-15: treat them as a row of undulations or a flat wall by their spacing, not as single pillars). Two or more gaps in line along the body, each up to 20% of its length, with parts of at most flow.PILLAR = 10% between them (our choice), count as a row (flow._rows), on the body's side or between two hulls. What the wind sees depends on a gap's length along the body over its depth (flow._open_part): up to 1.5 a flat wall (our choice), from there a smooth dip that deepens until it reaches the floor at 8, and beyond 8 open air that is solved. The same holds for single holes of rule 1. The 8 is where the stream stops bridging a cavity: open flow turns transitional at a length over depth of about 6 to 8 (NASA, https://ntrs.nasa.gov/citations/19940019991, abstract, read through a search summary). A gap open on both sides is as deep as half its thickness.
- DETAILED, WING AND TAIL (user, 2026-12-15): never joined. A gap open above and below stays open when the parts beside it are longer along the body than they are thick, as wings and tails are, or when a single hole is longer than it is thick. Checked on grids alone, without a solve: on the F-16 the closed air is 2.8% of the body's volume (1.8% with the old 4%), on testplane 2.1% (0.7%). The Cessna's hollow cabin, open through its skin, now counts as closed; its wing struts and the open triangle beside them are the same with both limits.
- DETAILED, WALLS IN CREVICES: a slanted wall whose mirror image is the cell's own air stands square to the cell instead, because it let a little air through, which built up with no way out. With this and the closed gaps the Reclaimer at 8 million cells (Mach .23, 4 degrees, from still air) ran 4,000 steps without a bad cell (2026-12-15); before, it failed at step 1,750. Squaring every cell with three walls is wrong: smooth swept edges have them too, and a wing's lift fell from .26 to -.05.
- DETAILED, CELL SIZES: even cells in the box round the model, growing outside it toward the tunnel walls. Grading inside the box as well (flow._graded, flow.GRADE, finest at the nose, tail and tips) was measured and left off: on the swept test wing at 1.5 million cells, lift came to 0.223 graded 2.5 and 2.0, 0.243 graded 1.6 and 1.4, and 0.254 even, against 0.279 from the quick method and 0.273 from 4 million even cells, because the middle of the box holds the leading edge of the middle of the span. So the presets stay at their even-cell sizes (DETAILED, SIZE).
- DETAILED, ONE ANGLE AT A TIME: a lift curve is three runs: the chosen angle first, then 4 degrees to each side (tunnel.curve_angles). Each starts from the finished air of the nearest angle already done (flow.solve(warm=...)), turned through the change of angle so that it agrees with the new far field at once. Not turned, it took 50 checks where a cold start took 21 (swept wing, 300,000 cells), as the new direction had to come in from the walls; turned, it took the same 21, the least the solver allows before it stops (more than 20 checks on the finest cells). At the Quick preset of 2.5 million cells it takes 65 checks against 63 cold: only the coarsest cells start from the old air, and the finer ones take most of the time either way.
- DETAILED, AIRFLOW FILE (flow.save_npz, load_npz): the main angle's air is saved under the user folder, airflow/<model>_M<Mach>_a<alpha>_b<beta>_detail.npz, and the Wind Tunnel tab copies it on "Export airflow data...". Version 1 holds the grid lines x, y, z, density, velocity (3, z, y, x), pressure coefficient, Mach, the inside mask, the surface (points, faces, Cp, flow, area, normal) and the forces (force, moment, lift, drag, pitch, alpha, beta). load_npz refuses any other version.
- DETAILED, STEPS: up to twice as many below Mach 0.6 and three times as many on the coarse grids, because lift builds up slowly there.
- WALL DIRECTION AT EDGES: a grid line that meets a sharp edge exactly uses the mean of both faces, and a line that only skims a surface is not blocked. Without these two rules an unswept wing had false lift of 0.02 at 0 degrees.
- QUICK, OPEN SPACE BETWEEN PARTS: when the matched rows would add more than 3% to the volume (wind.FILLED), or the model is in pieces, the panels are put on the model's own surface instead (wind.own_surface): manifold3d simplifies it, with the coarsest tolerance that keeps the volume within 10% and the panel count after splitting under 1.5 times the target, and wind.split_long then halves edges longer than 1.5 equal-triangle sides until the panels are even (a face with two long edges becomes three triangles; nothing cascades). The target is twice the preset's panels, at most 8,000 (wind.OWN_MOST, about 2 GB of matrix): single-wing lift came to 0.27 with 1,200 panels, 0.42 with 3,464 and 0.44 with more, against 0.315 from the grid. Trailing edges are folds sharper than about 70 degrees whose wedge points back, at any sweep. Each wake faces the face above its edge, so wakes behind upright fins work too. Less exact on thin wings than the matched rows. WAKE ACROSS THE BODY (wind.wake_strips): where a run of thin trailing edges (a wedge of 30 degrees or less) stops at a body and another starts on its far side, a bridging strip joins them, with half of each root's jump; the bridge must cross the body (every point inside or within two panels of the skin), so wing tips are never joined. Without it each root shed a vortex of the whole wing's strength along the belly of testplane.stl: the skin there read cp down to -70, the lift from pressure was half the lift the wake carried, and drag from lift came to an efficiency of 0.11. The bridge runs just under the lowest skin behind the roots, not through the body: along the skin, or crossing it where the belly rises, it made cp reach -376. In the far wake it is level with the roots. Testplane at Mach 0.2 and 4 degrees now gives lift 0.24 and drag from lift 0.012 (efficiency 0.58; 0.78 from the wake alone). DRAG FROM LIFT FOLLOWS THE LIFT FROM THE SKIN: the wake's drag is scaled by the square of the skin's lift over the wake's lift (Kutta-Joukowski), and a note says when they differ by more than 10% (81% on testplane). Clean wings agree within 2%.
- QUICK, AIR AROUND THE MODEL (wind.QuickField): each panel's source and doublet act at three points on the face (the three-point rule, wind.QUAD; one point at the middle failed the inside check), softened over a quarter of its area, and each wake strip as a ring of vortex lines (Biot-Savart, core 2% of the chord). It matches finite differences of the exact panel potential within 2% (tests/test_quick_gaps.py). tunnel.field_lines traces lines through it from ahead of the model to 0.8 lengths behind it. The sum over the panels runs on the graphics card (fieldcl.py, OpenCL, 64-bit where the card has it, numpy otherwise): on testplane the lines took 39 s with numpy and 0.7 s on an RX 7900 XTX, the two agreeing to 1e-14.
- CENTRE OF GRAVITY (flight.estimated_cg): a rough build-up of the empty structure. Each face's thickness is the shortest of five rays cast inward (straight in, and tilted 35 degrees four ways). A face thicker than 6% of the larger of length and span is fuselage. Wings take 49 kg per m2 of exposed planform and tails 27 (half of each per face, for two skins), and upright thin faces count as fins. The fuselage takes 24 kg per m2 wetted: Raymer 1989 as given by Scholz, Aircraft Design lecture 10, Table 10.2 p. 10-8 (transport column). The fuselage's mass sits at 0.435 of its length behind its nose, the middle of 0.42 to 0.45 for jets with engines under the wings (Scholz Fig. 10.8 p. 10-19, Marckwardt 1998 from Torenbeek 1988). Engines, landing gear, systems, fuel and load are left out. The uniform-density volume centre (flight.volume_centre) is no longer the default.
- NOSE ON IMPORT (model.pointed_end): a model that lies level (height under 0.6 of its other sides), is its own mirror image across one level axis, and has one end of the other level axis less than half as wide as the opposite end is turned so that the narrow end is the nose (+x).
- NOT LATTICE BOLTZMANN: FluidX3D is limited to about Mach 0.3 and its license is non-commercial.
- STALL: 0.9 x the section's stall at a quarter of the span, corrected for aspect ratio. Sharp, swept edges: 25 degrees, the limit of the comparison below.
- EDGE ECHO: each straight sharp edge by the same edge waves as the echo calculation, at its strongest within the chosen angle of the nose.
- ROUNDED LEADING EDGE: the larger of the sharp edge's echo and that of a cylinder, 2 pi r / lambda per metre squared. Least certain where the radius is near a sixth of the wavelength.

### Wind tunnel: comparison with measurements
| Case | Result | Source |
|---|---|---|
| NACA 0012, Re 6 million, Mach 0.15, rough surface | Lift up to 11% high to 10 degrees. Drag .0079 against .0081 at 0 degrees. Stall at about 14 degrees and 1.45 against 16 to 17 and 1.6 | Ladson, NASA TM 4074 |
| 65 degree delta, Mach 0.4, 4 to 25 degrees | Normal force reads high in both methods, most of all at the trailing edge (see below). Quick: by 8 to 24%, never more than 0.085. Detailed, 12 million cells: .163, .472 and 1.097 against .136, .423 and .941 at 4.2, 10.35 and 20.45 degrees, so 12 to 20% high. 30 million cells give .490 at 10.35 | NASA TM-4645 |
| ONERA M6, Mach 0.84, 3.06 degrees, 12 million cells | Lift .277. Mean error in pressure coefficient .08 to .10 above and .02 to .07 below. Both shock waves appear. 49 seconds | AGARD AR-138 |
| Wedge of 10 degrees, Mach 2 | Pressure .2523 against .2524, shock within 0.3 degrees | NACA 1135 equations |
| Quick against detailed, swept wing, 4 degrees | Lift within 4% at Mach 0.3 and 1% at 0.6 | |
| Quick against detailed, unswept wing, 4 degrees | Detailed 10% lower at Mach 0.3 and 6% lower at 0.6 | |
| Choked flow | Within 0.1% | NASA Glenn's worked figure |

### Wind tunnel: how other programs differ
Compared in December 2026. "Tested" means our own code was run for this table. The fixes are in ROADMAP.md, section 9.

| Subject | Ours | Others | Effect |
|---|---|---|---|
| Wall in the detailed method | Flat mirror image of the air | Pressure corrected for the curve of the wall (Dadone and Grossman 1994), or cells cut to the surface (Cart3D; Berger and Aftosmis 2012) | Tested: 4 to 9% of the lift of a section, depending on cell size |
| Outer boundary | 12 body lengths, still air beyond | About 500 chords, or a vortex added at the boundary (NASA turbulence modelling resource; Thomas and Salas 1986) | Tested: 3 to 4% of the lift of a section |
| Friction and lift | Quick: lift reduced by the share one section loses. Detailed: changes drag only | Solved with the flow (CFL3D, FUN3D, SU2, OpenFOAM), or added along strips | Tested on a section: 13 to 19% too much lift without it |
| Wing section | Boundary layer and pressure take turns. No wake. Thwaites, Michel and Head | XFOIL and mfoil solve both at once, with the wake and a lag equation for turbulence (Drela 1989; Fidkowski 2022) | Tested: lift 5 to 11% high to 10 degrees |
| Start of turbulence | Michel's formula, or a rough strip | Growth of waves up to a limit that depends on the tunnel's turbulence (XFOIL, mfoil) | Drag and stall. Not tested |
| Stall | Kirchhoff's rule, and 0.9 x the section's stall for a wing | Turbulence model | Stall 2 to 3 degrees early on a section |
| Vortex lift | Suction analogy, as in other quick programs | The same, or the vortex calculated directly | Reported to read high above about 20 degrees in other programs too (seen as a search extract) |
| Flaps in the quick method | Surface turned, full ideal effect | AVL users type a gain below 1, from measured curves (Olson 2015) | Flaps too strong at large angles. Not tested |
| Tunnel walls and model support | Left out: free air | Left out too, or modelled. Measurements are corrected, or kept raw | Part of any difference from a measurement |

What good agreement looks like: seven programs gave the NACA 0012 at Mach 0.15 within 1% in lift and 4% in drag of each other with the same turbulence model (NASA turbulence modelling resource).

**Detailed method on a NACA 0012 section, 4 degrees, no friction.** The reference is the panel method of section.py with the Karman-Tsien correction: lift .5133 at Mach 0.3, .6614 at Mach 0.6. Drag should be zero.

| Mach | Wall | Boundary, chords | Smallest cell, chords | Lift error | False drag |
|---|---|---|---|---|---|
| 0.3 | Flat mirror, as now | 12 | .0235 | -19.1% | .0081 |
| 0.3 | Flat mirror, as now | 12 | .0069 | -12.4% | .0022 |
| 0.3 | Flat mirror, as now | 12 | .0029 | -9.4% | .0000 |
| 0.3 | Flat mirror, as now | 60 | .0069 | -8.6% | .0017 |
| 0.3 | Corrected for curve | 12 | .0235 | -10.8% | .0084 |
| 0.3 | Corrected for curve | 12 | .0069 | -3.6% | .0037 |
| 0.3 | Corrected for curve | 12 | .0029 | -5.8% | .0014 |
| 0.3 | Corrected for curve | 60 | .0069 | -1.1% | .0030 |
| 0.6 | Flat mirror, as now | 12 | .0235 | -23.9% | .0081 |
| 0.6 | Flat mirror, as now | 12 | .0069 | -12.8% | .0022 |
| 0.6 | Flat mirror, as now | 12 | .0029 | -10.0% | .0017 |

- CURVED WALL, HOW TESTED: image pressure less rho V^2 x depth x 2 / radius, density by constant entropy, speed by constant total energy. A trial copy of the code, not in the program. 2D only, so the gain on a whole wing is not known yet.
- CURVED WALL, STILL OPEN: the finest cells with the fix were worse than the middle ones (-5.8% against -3.6%), and the fix raises false drag. The wall needs more work than this one change.
- SHARP EDGES: the curve correction has no meaning at a corner, so leave it off there.
- STEPS: lift was still rising after 7,500 steps at the middle cell size, and settled by 15,000 to 20,000. Normal runs allow 3,000 to 6,000 on the finest cells, after starts on coarser ones.
- AGREEMENT IS NOT ACCURACY: the detailed method loses lift to its wall and boundary, and the quick one had no lift loss from friction when they were compared. Part of their agreement comes from errors that differ.

**65 degree delta wing, Mach 0.4: where the extra force is.** NASA's printed pressures (TM-4645, Appendix D, run 84), added up over the wing, give .393 at 10.3 degrees against .420 from the force gauge. The measurement therefore does not read low. Our detailed method gave .464 with 4 million cells.

| Distance from the nose, root chords | .2 | .4 | .6 | .8 | .95 |
|---|---|---|---|---|---|
| NASA, lower less upper pressure | .648 | .598 | .504 | .382 | .063 |
| Detailed method, the same | .676 | .630 | .549 | .433 | .168 |

- DELTA WING, LIKELY CAUSE: the excess grows from 4% at the front to 13% at .8, and is largest next to the trailing edge, where the real wing carries almost nothing. Friction and the model's support, both left out, act there. Not proven.

## Defences, missions and weather
- RESPONSE RANGE: data/defence/systems.csv, published figures. The first system of each class is the default, the most advanced in service with a published figure. A radar is answered by the S-400 until another is chosen, a new defence is a Mistral 3.
- WHY THE S-400, NOT THE S-500: the S-500 reaches further on paper (500 km, against ballistic missiles), but few are in service. It can be chosen.
- GUESSED RANGES: the guess plus 150% of it, so 2.5 times the guess. defence.WINDOW = 1.5.
- ENGAGEMENT (defence.intercept, simulate._answers): a weapon may fire once the aircraft is detected (any radar or receiver row DETECTED) at a step where it is within the weapon's reach (and, without its own radar, in clear sight). The shot may leave from that moment plus the reaction time, and meets the aircraft at the first step within reach where t - d/v - reaction >= first detection; the crossing is interpolated between steps. Launch time = hit - d/v. No intercept: the aircraft is safe ("Escaped").
- AMMUNITION AND KILLS (defence.engage): every weapon's ready shots (missiles, or 1 s gun bursts) are shared by all aircraft. All weapons' next possible shots are compared and the earliest launch goes first; the weapon then waits between_s. A shot that arrives destroys the aircraft with the system's published kill chance (1 when none is published; hit rates are not used). Fire at an aircraft stops once its chance of being destroyed reaches 99% (defence.SURE), so a sure kill takes one shot. The path is still flown after a kill so later detections can be read. A typed "Ready shots" on the item overrides the system's figure.
- AIR STRIP (data/defence/interceptors.csv, defence.Jet): hit time = detection + scramble time + flight. The jet flies straight at its dash speed for up to defence.DASH, then at its cruise speed, and its missile covers the last part at its own top speed. An intercept always destroys the aircraft (user, 2026-12-15). Scramble: 300 s, the user's figure. Jets of one strip are counted, not reused.
- LEFT OUT FACES (parts.leave_out, parts.without): marked by their stack's part, so undo and saving come with it. The calculation uses a copy without them, with each hole closed by a flat fill, or a fan to its middle where that fails. Weight and balance keep them.
- EDUCATED GUESSES: systems.csv locations starting "Estimate:" give the method. Hand-aimed weapons: 5 s from the alarm to the weapon in hand, then raising, powering and cooling (2 to 3 s), finding and locking (2 to 3 s), and 1 s to fire. Mistral 3: 5 s to the weapon plus its published 5 s. Crewed towed guns: 10 s (radar fire director) or 15 s (older director data). Automatic turrets and lasers: 4 s, from Goalkeeper's 5.5 s detection-to-kill less the shell's flight. Long- and medium-range missile systems with no figure: 4 s, the lowest published here.
- SHOT SPEED: missile top speed, or gun muzzle velocity (data/defence/systems.csv speed_m_s); lasers at the speed of light, with no dwell time. Straight flight at that speed is the fastest case, since missiles accelerate and shells slow down. Missing speed or reaction time: taken as zero, with a warning naming the system; manual weapons (class shoulder, or optical guidance) are said to be aimed by hand.
- ANIMATIONS (ui/effects.py): drawn only, never fed back into results. Shots follow the same straight line as defence.intercept, so the burst is at the calculated hit. Weather is drawn around the camera focus (box half-size 0.8 x view distance, 100 m to 60 km); raindrops cross their column in 1.2 s and snow in 6 s, chosen to be seen, not real speeds. Outside the Simulate tab an idle clock at 15 frames a second turns sensors and moves the weather.
- ALERT (defence.alerted_by): a defence is alerted only by its closest radar, also through a receiver that hears that radar, and only while it stands within that radar's detection range (user, 2026-12-15). A radar's or receiver's own weapon needs that radar's or receiver's own detection.
- AREA OF EFFECT: simulate._pair works out the echo only where both legs are within the emitter's limit; other steps are FAR, with no figures. Nothing could be detected there, so detections do not change.
- MISSION TIME (Project.mission_time, fit_time): sim["auto"] makes the duration the time to the last waypoint, or until a constant course has left every emitter's range for good (looked up every 5 s, 10 hours at most). A step-by-step run keeps its length. Playback speed (RangeTab.rate) is kept in the view state, outside the fingerprint.
- HEAT MAP: its moments are spread over the steps at which an aircraft is detected, and it is blank at other times. Without a detection it is not calculated.
- REACH AT A HEIGHT: distance along a slant, cut off above the system's ceiling. Weapons without their own radar also need a clear line over the terrain. The ring on the ground is sqrt(R^2 - rise^2), no further than the horizon sqrt(2 x 4/3 Re) (sqrt h1 + sqrt h2).
- RINGS: the outer one, dashed and always blue, is the furthest a radar can detect. The inner one, solid, is where its weapon can answer an aircraft at the present height, and carries the colour. If they are equal the inner one is drawn 1.5% smaller.
- RING STATES: Clear (blue) has not come within detection range. In range (yellow) is within it, but not detected within reach. Detected (red) was detected within reach and a shot can meet it, until Hit (red) when it does. Escaped (green) was detected within reach, but no shot could meet it. Passed (green) has left without being detected within reach. A receiver's outer ring is the longest of the radars it listens to. With several aircraft the most serious state is shown.
- FOG AND CLOUD, RADAR: ITU-R P.840-9, eqs. 2 to 10. Fog: 0.05 g/m3 at 300 m of sight and 0.5 at 50 m (p. 2), and a power law between. The path's share inside the layer counts. Ice cloud is left out, because ice hardly absorbs. Cloud water is spread evenly over the covered share of the sky.
- FOG AND CLOUD, LIGHT: Kruse's rule, 3.912 / sight x (wavelength / 0.55 um)^-q, with Kim's q for fog. Clear air is 23 km of sight and thins with height over 1.2 km. Cloud: 1.5 x water / drop size. Cover under 62.5% (five eighths, a ceiling in aviation) is taken to leave gaps.
- WEAPONS THAT NEED TO SEE: a heat seeker, camera or laser keeps its published range in clear air. In other weather its range is where the light lost, plus the spreading 2 ln R, equals that at the published range in clear air.
- MISSIONS: data/aircraft/missions.csv, height and cruise speed. The first of each kind is the most advanced. Heights below 1000 m are measured from the ground. Guessed figures are named as guesses in the window.

## Scope decisions (December 2026)
- NO-CONTACT MODE: the aircraft sends no radio or radar, and its bays stay closed. Passive receivers hear only echoes.
- THE AIRCRAFT ITSELF HOLDS: only its surface is tested. The body's skin sets how far everything grows, and is never reported as failing.
- AFTER A FAILURE: the echo of a damaged model is left out. The run goes on with a whole model.
- STATIC GEOMETRY: control-surface marks in older projects are retained as data but do not move the model or alter radar/airflow results.
- PARKED CODE: code for engine thrust, powered, gliding and hover flight, trim, flight envelopes and moving control surfaces is commented out, not deleted, with a `# PARKED:` line saying why (grep for it). Its tests are parked the same way. Restore both together.
- KINEMATIC FLIGHT: Test Range motion is a steady course, speed and climb, or a route (route.py) of line or cubic-Bezier spline legs. Handles left unset follow Catmull-Rom tangents, so the route runs on smoothly. Each leg holds its height above sea level, above the route's start, or as a clearance over the ground or sea surface (sampled every 25 m). The route is compiled with the terrain into a timed track, made again when the route or the ground changes and before each run; routes without legs keep the straight legs of older projects. After the end it goes on along the last tangent at the last speed, level unless the last leg climbs in sea or start mode. It does not calculate banking, aircraft stability, control surfaces, engine operation or thrust.
- OPENINGS: intake/exhaust features remain physical model geometry for radar; in the airflow they are lids that air passes through (PASSAGES). Holes created by face removal are closed flush using their existing boundary and inherit nearby surface layers.

## Test Range path behavior: design decisions
- SEGMENTS: a route is connected line and spline segments, with speed and vertical-mode settings on each segment.
- ALTITUDE: fixed relative altitude, terrain-following clearance, or fixed altitude above sea level.
- CONTINUATION: without a route, use the configured heading, altitude and velocity. At a route end, continue along its terminal spline tangent, or straight from a line.
- STEP-BY-STEP RUN: simulate.Stepper calculates only the samples the clock has reached, by calling simulate._pair with a mask of samples, so its echoes and detections equal a full run's (tests/test_steps.py). Heat soaked along the path is worked out once for the whole planned path. Each finished step keeps position, heading, the echo toward every sensor and every sensor's state. A changed path ahead keeps the flown part (replan); a change to anything else (simulate.scene: everything but the objects' paths, the length and the number of steps) clears the run. Defence answers cover the calculated steps only.
- TIMELINE MARKERS: entering and leaving each ring (horizontal distance, as the rings are drawn: a radar's detection limit and a weapon's reach), detected and lost (state changes of each strip), and spikes. Each kind has its own shape.
- SPIKE: a glint that causes a detection. The signal is over the detection level while its median over a sliding window of 5 degrees of aspect angle stays below it, following how RCS measurements are summarised by sliding-window statistics over aspect. Aspect angle is the turn swept so far by the direction to the sensors (the bisector for a receiver apart from the emitter) in body axes.
- GRID: grows to hold every ring, every item and the whole of every path over the run's length.
- RANGE CLASSES: no single military standard exists. RUSI 2019 sorts radar-guided missile systems into short (to about 15 km), medium (to about 75 km) and long (to 400 km). Example: S-300, radar range 300 km and missile range 5 to 150 km.

## Outside solvers (ROADMAP §15, §16)
- BACKEND (backend.py): probe() only collects what the system reports: OpenCL devices, nvidia-smi (CSV query), rocm-smi, hipInfo (on PATH, or under HIP_PATH or ROCM_PATH, or /opt/rocm/bin), and on Linux /dev/kfd and /dev/dri. detect() chooses without running anything: the card with the most memory that a solver build can use (Cuda or Rocm), else Cpu. ROCm on Linux needs /dev/kfd. A tool that is found but fails is reported in the reasons, never hidden. Our own kernels stay OpenCL whatever it says. Recorded and hand-built probes are in tests/fixtures/backend (README there says which).
- LIMITS (limits.py): the program's copy of the rules in .claude/guardrails.py, which the installer does not carry. Threads capped at min(logical - 4, physical - 2). Below-normal priority, no console and a separate process group for each solver. No start that would take memory past 88%, or the card past 90% of its own memory. One heavy job at a time through the same lock file in the temp folder, so test runs and solver runs never overlap. A solver's children inherit the right to go ahead through GUARDRAIL_LOCK_HELD.
- RUNNERS (solvers.py): Native (default), Wsl (wsl.exe --cd /mnt/<drive>/..., Linux builds), Container (docker or podman, case folder mounted at /work; --gpus all for Cuda, /dev/kfd and /dev/dri for Rocm). A Job checks the limits, waits its turn, writes the solver's output to solver.log, turns lines into progress through the solver's own parser, and on Stop kills the whole process tree (taskkill /T on Windows).

- PICTURES FROM THE AIRFLOW FILE (airview.py): Mach contours on the middle plane (VTK slice and contour, lines inside the model dropped); shock surfaces where Lovely and Haimes' shock function (AIAA 99-3285), f = u . grad p / (a |grad p|), falls through 1 along the flow with the pressure rising by 2% of the free pressure or more across a cell (a smeared normal shock is found within a cell of its place, tests/test_airview.py); vortices where Q = (|rotation|^2 - |strain|^2) / 2 (Hunt, Wray and Moin 1988) is above 4 (wind speed / model size)^2, two cells away from the model, whose wall cells give false shear.
- LIFT AND DRAG BY PART: -cp n per unit area projected on the wind axes' lift and drag directions; lift along the span sums it over 40 strips across y. Pressure only: friction acts along the skin and is listed apart.
- PROCESSES (procs.py; user, 2026-12-15): every process is started through procs, which lists it until it ends. Closing the window kills the list with everything those processes started. Our own helpers also wait on the main process's handle in a thread and end themselves when it is gone. Outside programs are in a Windows job object that Windows empties when the program ends, even if it is killed. A solver inside WSL runs under solvers.GUARD, a small script that ends the solver's process group when the program's end of its input closes.
- ACTION PLAYBACK (ui/director.py, simulate.actions; user, 2026-12-15): each weapon and aircraft pair has its own slow part, from 3 s before to 3 s after its actions. Overlapping parts are played in order of occurrence, each from its own start. The view looks down at 35.26 degrees (the isometric angle). Of eight directions round the line from the incoming item to its target, it takes the one that shows most of that line, unless the ground hides either end, and prefers the one nearest the view before.
- FINE SOLVER (fine.py, wslpyfr.py): PyFR 3.1 (BSD-3) in a Python venv inside WSL (Ubuntu 24.04, ~/.local/share/rcsrange/pyfr-venv), on the card through HIP (AMD, ROCm) or CUDA, or OpenMP on the processor as a last resort. wslpyfr.status() checks it by sending one script to bash over standard input (Windows quoting broke it on the command line); "Set up the fine solver" in the Wind Tunnel tab installs it. Only the air next to the model is solved: gmsh 4.15 meshes tetrahedra from the skin out to a box a quarter of the model's size away (cells 1/60 of the size at the skin, 1/8 at the box, coarsened until about 600,000 or fewer). The skin is the model's own closed surface (the detailed method's faces are halved one at a time and leave open seams, which the thinning tore into 2,941 pieces on testplane.stl), welded, cut so no face is longer than a wall cell (wind.split_long, which keeps it closed: the test wing's faces run the whole span, and uncut, or cut to two cells, its lift came to 0.49 against 0.249; the uncut skin is tried last, where gmsh fails on every cut one) and thinned (simplify.thin, the surface moving by 0.3% of a cell, else 1%, else 2%, with the volume kept within 1%): rows of tiny faces at a trailing edge otherwise became needle triangles and cells 600 times thinner than the rest, and PyFR's step follows the smallest cell. The flat tip of a wing still narrows to nothing at the trailing edge, so some thin cells stay there (on the test wing the smallest is 200 times thinner than the median). The next tolerance is tried only when gmsh fails; each attempt runs in a child process with a time limit, as gmsh looped for ever on one thinned skin. Round edges get 8 cells round a full turn (gmsh's size from curvature), down to a tenth of the cell at the skin: a wing's nose several times smaller than the cell was a row of corners, and the air rang at them (cp 1.75 on the nose's upper side where 1.06 is the most possible). Each box side holds the OpenCL state there as quadratics in the side's two coordinates, fitted to 9 x 9 points and given to PyFR as expressions (char-riem-inv); one average per side lost the lean of the air round a lifting wing. The skin is a slip wall, and the air is Euler, solved to a steady state by eight backward-Euler steps of half the box's size each, each converged by up to 2,000 pseudo-time iterations (RK45, local-pi controller, pseudo step from the smallest cell, growing at most 10 times: 30 went to NaN, and 200 iterations left the lift three times too high). Units: density and speed 1, free pressure 1/(gamma M^2). Force from PyFR's fluidforce plugin; skin pressure from `pyfr export boundary` to VTU, mapped to the nearest point. The tunnel uses it for Detailed runs at Fine detail; the result says "Detailed + PyFR", and when WSL is not ready it says the OpenCL result is shown. msh 2.2 is written, as PyFR 3.1 misreads empty 4.1 node blocks. gmsh runs on one thread: with several, each run gave a different mesh, and the test wing's lift ranged 0.21 to 0.26; on one it is 0.226 every time (22,528 cells, about 70 s). Where gmsh cannot mesh any version of the skin, the OpenCL result stands and the note lists each attempt: testplane.stl gives overlapping facets or runs past the time limit, at its thin trailing edges.

- MAP WEATHER (sky.py): rain drops (700 at most) and cloud puffs (40) round where the camera looks, moved each frame by an OpenCL kernel: carried by the wind of rangewind.quick at 10 m (a 24 x 24 grid, sampled between its points), drops falling to the ground and starting again at the top, anything carried off one side of the square coming back on the other. Weather zones (Site.weather_zones, drawn like ground-type areas) set the rain and the share of sky covered where they lie; a particle shows where its zone has enough (the same counts as ui.effects). The air moves at least fast enough to cross half the square in 120 s, so that it can be seen to move. Without an OpenCL card the weather stands still. For the eye only: radar and weapon losses use the site's weather settings. tests/test_sky.py checks the kernel against the same step in numpy, and that a frame takes under 5 ms.

## Radar validation: Austin RCS Benchmark Suite
Reference data and meshes from the Austin suite (UTAustinCEMGroup/AustinCEMBenchmarks, Kolundzija et al.; licence kept with the files) are kept outside the repository in `3d models to practice on/Austin RCS benchmarks/`; tests/bench_austin.py compares them (error = mean |ours - reference| in dB after clipping both at the reference's peak minus 80 dB; VV = theta-theta, HH = phi-phi). Measured 2026-12:

| Case | Mean error | Note |
|---|---|---|
| NASA almond, 7 and 9.92 GHz | VV 4.1-5.4 dB, HH 6.8-10.3 dB | nose-on HH -58 against -34 dBsm: the tip's travelling wave is missing (PO/PTD) |
| PRIME closed / open | 4.9-6.4 / 4.6-6.6 dB | peaks within 0.5-4 dB; meshes needed outward winding |
| Cobra box | 4.9-7.7 dB | peaks within 0.5 dB |
| Cylinder box (454,616 faces thinned to 2,316, 0.004 mm) | 3.9-6.0 dB | peaks within 0.1 dB |
| Plate standing (problem IIIA) | VV 0.8-2.2 dB, HH 3.2-5.5 dB | |
| Plate lying flat, near grazing (IIA), 5.12 GHz | HH 8.4, VV 7.3 dB | grazing edge and surface waves |

The 10 MHz rows are outside physical optics; the program warns there. Lobes far from the peaks carry most of the error, as expected of PO/PTD. The PIERS 2009 Boeing 777 model (9.4 GHz) has no mesh and is a source only.

## Compiled drawing (Rust)

`native/` is a Rust module (PyO3 0.30, rust-numpy, rayon; stable ABI for Python 3.12+) behind `rcsrange/native.py`. It builds turned parts (markers, balls), cloud puffs in one batch (`lathes`), points along airflow lines (`along`), and terrain heights under brush strokes (`strokes`, points in parallel, strokes in order at each point). It is on by default; **View > Compiled drawing (Rust)** turns it off (QSettings `native`), and when the module is not installed numpy runs instead. Both paths give the same meshes and heights (tests/test_native.py). Strokes affect line-of-sight results, so equality there is required, not optional.

Measured 2026-12-13 on the demo range with rain and cloud: animation frame 46.5 ms before, 1.9 ms with Rust, 2.0 ms with numpy (the gain came from batching clouds); 2,000 strokes on 10,000 points 130 ms with numpy, 2 ms with Rust. Kept per the user even where Rust is not faster.

build.py builds the wheel with maturin, installs it, includes `rcsrange_native` in the Nuitka build and copies every crate's license text (from `cargo metadata`) to `third-party-licenses/rust/`.

LICENCE TEXTS IN THE BUILD: everything the program carries is under a licence that asks for its text to go with it (MIT, BSD, Apache, zlib, LGPL, PSF), so the build checks all of it before compiling, not after. `build.collect_licences` (2 s) takes the distributions from requirements.txt and their own requirements, less those left out of the compile; texts come from each wheel, else from `third-party-licenses/` of the repository, where every file is listed in SOURCES.csv with its source and SHA-256 (tests/test_licences.py checks both). `check_vendored` needs a rule in `build.VENDORED` for every DLL a carried wheel keeps in `<package>.libs`, and `audit_bundle`, after the compile, needs every top-level file of the program to be ours, Python's, Qt's or a carried package's. The only files with no text are Microsoft's C++ runtime (Visual Studio "Distributable Code") and SQLite (public domain). After a package upgrade, a new library shows up as a failure in tests/test_licences.py; add its text to `third-party-licenses/` with a SOURCES.csv row.

## Testing
- HIDDEN RUNS: quiet.py runs a command on a separate Windows desktop. Its windows cannot appear or take the keyboard and mouse. Use it for pytest, main.py check and built programs.

## Validity limits
- PO and PTD: need features larger than about a wavelength.
- PTD coefficients: perfect conductors only. Coated and textured edges are approximate. Any emitter and receiver directions.
- SPHERE CHECK (tests/test_spheres.py, ka 25 to 67): metal, lossy and absorbing-coat spheres within 0.5 dB of Mie. Hard and soft spheres in water within 0.5 dB, absorbing fluid sphere within 1 dB of Anderson.
- CLEAR COATS: a 3 mm coat (eps 3 - 0.3j) on a 0.2 m metal ball swings from -4.8 to +2.0 dB around the program's value between 3 and 9 GHz. The cause is a wave guided around the ball, which the program leaves out. It warns when a coat is over 0.02 wavelengths thick and reflects over half the power.
- ROUNDED EDGES: sharp-edge PTD fails as the radius approaches a wavelength.
- DENSE BEM: 40,000 unknowns = about 26 GB, about 115 square wavelengths of surface.

## Decisions
- LANGUAGE: Python 3.12, with compiled or GPU kernels for slow loops.
- GPU: AMD RX 7900 XTX, so OpenCL. NVIDIA Warp and OptiX need CUDA on the GPU.
- LIBRARIES in use: PySide6, VTK (directly, not PyVista), trimesh, Manifold, embreex, tifffile, imagecodecs, OCP (CAD), PyOpenCL, SciPy. Reference solvers: tmm in use; Bempp-cl and openEMS planned.
- LICENSE: GPL-3.0.
- OPEN RCS: write our own; use it only to compare simple shapes. No license file as of December 2026, so no code reuse.
- OPEN RCS DEFECT: reflCoeffMultiLayers (free-standing) takes phase from the real part of eps and mu, so absorption inside layers is missing. Found by reading the code at commit b41dad3; not tested by running it.
- LOWOBSERVABLES.JL: MIT licensed PO + PTD in Julia, conductors only. Useful to study for edge waves. https://github.com/el-oso/LowObservables.jl

