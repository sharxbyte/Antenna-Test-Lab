Fifth alpha, for testing: crash fixes, one antenna for every tab, a start screen, drawings and CAD models to build from, wires chosen in the picture, coils and baluns, and EMT conduit.

**Fixed**
- The program could close by itself when a box or drop-down rebuilt the panel it sat in: choosing 60 m in Antenna design (most often with a map loaded), choosing an imported antenna in the Antenna Lab while it was switched on, and changing the mast's length in Wind Load. All three had the same cause, now fixed.
- Choosing another band now changes the element lengths. Sizes typed in inches, feet or metres are scaled with the wavelength (**Sizes follow the band**, on unless switched off); radii and tube thickness stay. **Make it resonate** fine-tunes the result.
- The Antenna Lab no longer keeps every antenna it has ever solved in memory: it keeps the last eight.

**New**
- **Start screen**: Last session, New project (choose the first antenna and band), Open existing project, or Demo. Nothing is loaded without asking.
- **The map stays**: the last session opens with its map. **Save the map** writes it to a file any project can open, and **Keep for new projects** starts every new project on it.
- **One antenna for every tab**: choosing an antenna in any tab chooses it everywhere (Antenna design, CAD ghost, the Lab's first antenna, the Map's station, Wind Load, Station).
- **Element lengths as one half**: type one half, from the centre, in inches or any unit; the other half mirrors it.
- **Wires in the picture**: click a wire to choose it, then split it for a connection point, start a new wire from it, or put an insulator, coil, capacitor, resistor or feed on it at the place you choose.
- **Metal and insulation**: one metal for every wire, insulation by material from the list (polystyrene, PTFE, PVC...) and its thickness, or a sleeve on one wire in the table. Coils, capacitors and resistors show for templates too.
- **EMT conduit**: trade sizes set the radius, and its galvanised (zinc) surface is used by the solver; EMT is also a material in Wind Load and CAD.
- **Export**: a PDF drawing (views with lengths and spacings, sizes, cut list, projected performance) and the CAD model (STEP, STL or DXF), from **⋯** in Antenna design.
- **Coils and baluns**: an air coil, a coax choke, or a ferrite-ring choke or transformer, with inductance and reactance; save as STEP or STL, add to the CAD tab, or put on a wire.
- Table columns can be resized and keep their widths.

**Please try**: the bands that crashed before; a 10 m beam moved to 20 m; a coil or choke you have wound, against its measured value.

**Still to check**: zinc's conductivity and EMT's strength were entered from memory and are marked so; the exposure duty factors, hardware-store sizes and phased-array names too (see ROADMAP.md). Ferrite chokes need the core's AL from its maker's sheet.

Results are estimates for planning. They do not show that a station is legal or that a mast is safe. Rules are those of the United States. Reports of wrong answers are very welcome.

Windows may warn that the installer is from an unknown publisher: it is not signed.
