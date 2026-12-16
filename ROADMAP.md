# Roadmap

Unfinished work only. Remove an item once it works and is tested.

Everything in the program serves antenna testing or broadcast, for anyone who works with wireless transmission. Assumed unless the user says otherwise: US rules first, 3 kHz to 300 GHz, no sonar.

## 1. Values to verify

- [ ] `conductors.csv`: aluminium 6061-T6, stainless steel 304 and brass were read in search extracts. Check them on the page.
- [ ] `coax.csv`: the Belden cables were fitted to three points from search extracts. Read the data sheets. Add ladder line, hardline, and voltage and power ratings.
- [ ] The Moxon size formula, and the effective heights used with the Bullington method, were written from memory. Check them against their sources.
- [ ] Concrete, brick and plaster below 1 GHz: the ITU-R P.2040 value at 1 GHz is used, and the program says so. Find HF and VHF measurements.
- [ ] Pages that could not be opened: `docs/RESEARCH_PAGES_TO_OPEN.md`.

## 2. Antenna engine

- [ ] **Full-wave solver** for patches, plastics, walls close to the antenna, and enclosures: openEMS (GPL-3.0 or later). Release v0.37.0 is a Windows zip; check that it holds a Python 3.12 package.
- [ ] **Dishes and large reflectors**, by physical optics. The old program's code is in the git history before 0.0.1.
- [ ] **More templates**: fan and trapped dipole, collinear, hex beam, patch, horn, dish, larger arrays.
- [ ] **Insulated wire**, radials in or on real ground, and ground rods. Over real ground, a base-fed vertical uses the currents of perfect ground.
- [ ] **Search over several sizes and goals at once** (gain, SWR over a band, front-to-back). Now one size at a time.
- [ ] **More matching**: pi and T networks, stubs, gamma and hairpin match, with a Smith chart.
- [ ] **Import** measured patterns and Touchstone files.
- [ ] Check a Yagi from NBS Technical Note 688.

## 3. CAD

- [ ] Sketch on a face; spline, slot and polygon; trim, offset and mirror.
- [ ] Features: sweep along a path, loft, shell, chamfer.
- [ ] **From solid to solver**: round tubes of an imported part become wires, and anything that cannot be converted is named.
- [ ] Stepped tubes, feed points and lines set in the CAD tab itself.
- [ ] DXF import and export, a dimensioned drawing with a cut list, and Gerber for printed antennas.

## 4. Materials

- [ ] Copper-clad steel, galvanised steel, bronze, silver plate and braid.
- [ ] 3D-printed plastics, rope, heat shrink and radome materials.
- [ ] Low-E glass, metal siding, foil-faced insulation, leaves and trees (ITU-R P.833).
- [ ] Ferrite mixes (31, 43, 52, 61) from the maker's data, for chokes.
- [ ] Perforated sheet, and seams, door gaps and cable entries of a cage.

## 5. Antenna Lab

- [ ] Effect of walls, mast and roof on the antenna's own tuning. Now only for a wire cage, solved wire by wire.
- [ ] More than one bounce, and a closed metal box against a leak-free result.
- [ ] Surfaces of equal strength; delay for each source.
- [ ] Receiving antenna: voltage, feed line and preamplifier.
- [ ] Interference between stations: adjacent channel, harmonics and intermodulation products in a receiver's band.

## 6. Coverage Map

- [ ] Several stations at once: best station, overlap and interference. Both directions of a link.
- [ ] Irregular Terrain Model ([NTIA](https://github.com/NTIA/itm)), with its published test cases. Below 20 MHz, ground wave by ITU-R P.368.
- [ ] Trees and buildings count by height only: add loss through them.
- [ ] Feed line length in the placement search. The station's own walls from the lab.
- [ ] Drive test along a route, and import of a measured track (CSV, GPX).
- [ ] Grid squares, KML, GeoTIFF and repeater lists.

## 7. Wind Load

- [ ] Guys and their tension, lattice masts, sag and pull of wires.
- [ ] Wind by height and place; design speeds from ANSI/TIA-222 and ASCE 7 as far as sources allow.
- [ ] Drag by Reynolds number, shelter of one tube behind another, flat plates, dishes and radomes.
- [ ] Airflow picture round the antenna. The old flow solver is in the git history before 0.0.1.
- [ ] Pattern and SWR of the bent antenna.

## 8. Rules, safety and reports

- [ ] Services missing from the table: marine, aviation, land mobile, microwave links, AWS and 600/700 MHz, millimetre wave, satellite, 6 GHz Wi-Fi, GPS; then other countries.
- [ ] Duty cycle and mode in the exposure check, and the distances drawn in the lab and on the map.
- [ ] Notice when a height or a nearby airport may need FAA or FCC registration.
- [ ] Report: sizes, parts with cut lengths, SWR, pattern, coverage, wind, exposure and every assumption.

## 9. Station and parts

- [ ] Solar input, vehicle, USB and PoE supplies. Connector and cable ratings against the SWR in use.
- [ ] Nearest standard part values and the SWR they give; traps; baluns by core and turns.
- [ ] Read a NanoVNA and compare with the calculation. Anything that would make a radio transmit asks first.
- [ ] Grounding sizes from a current electrical code (NFPA 70 Article 810).
- [ ] **Supplier catalogues.** Each user enters their own keys, kept in Windows' credential store. No scraping.

  | Supplier | What is offered | Consequence |
  |---|---|---|
  | [Digi-Key](https://developer.digikey.com/documentation) | Product search and prices by API | Each user registers an application. The [agreement](https://developer.digikey.com/api-user-agreement) asks for credit |
  | [Mouser](https://www.mouser.com/api-search/) | Search API | Each user requests a key. Read the terms first |
  | [McMaster-Carr](https://www.mcmaster.com/help/api/) | API for approved customers only, no search | Search links only, unless a user has been approved |

## 10. Sun and sky

- [ ] **Paths by the sky**: ITU-R P.533-14 or VOACAP, once a licence for the code is confirmed, with this antenna's own take-off angles. Now a rule of thumb at one place.
- [ ] Months and years ahead from NOAA's predicted sunspot numbers.
- [ ] D-region absorption map (D-RAP) on the world map.
- [ ] Notes on ducting, sporadic E, meteor scatter and moonbounce.

## 11. Window

- [ ] Progress in percent, with time left, for long jobs.
- [ ] Compute coverage and fields on the graphics card (OpenCL) if they become slow.
