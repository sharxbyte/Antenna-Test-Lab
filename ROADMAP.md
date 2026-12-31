# Roadmap

Unfinished work only. Remove an item once it works and is tested.

Everything in the program serves antenna testing or broadcast, for anyone who works with wireless transmission. Assumed unless the user says otherwise: US rules first, 3 kHz to 300 GHz, no sonar.

## 0. Left from the user's list of 2026-12-19

Built in 0.0.2: band units, the arrow, Smith chart, Help (directory, disclaimer, station settings, novelty), time zone, Maidenhead and callsign, the design assistant, the W8JK-type pair, lobe scales, field clouds, report with exposure study, implant margins, measurements and self-audit worksheet, CAD parts with materials, coatings and hardware-store presets, the ghost antenna, ice and snow with CAD parts in Wind Load, results shared by Lab and Map, several stations, structures and OpenStreetMap lookup, fox hunt, NVIS and skip rings, diffraction layer, world view, RC and amateur-satellite bands, `docs/LIVE_INPUT.md`, `docs/LICENCES.md`. Judgment calls are in `docs/DECISIONS.md`.

- [ ] **QRZ lookup, try with a real account**: built and tested against a stand-in server (`antennalab/qrz.py`, `tests/test_qrz.py`). A ham with a QRZ XML subscription enters their login in Help → Station settings, presses **Test the login**, then looks up a callsign on the Coverage Map. Confirm: sign-in works, the record fills in grid and place, a non-subscriber gets QRZ's message, and a wrong password shows QRZ's error. The request format came from pyhamtools because QRZ's specification page refused automated reads: check it against that page (`docs/RESEARCH_PAGES_TO_OPEN.md`), especially the version in the address (1.3.3).
- [ ] **Exposure duty factors** (`safety.DUTY`) were written from memory: check them in FCC OET Bulletin 65 Supplement B (the FCC page refused automated reads: `docs/RESEARCH_PAGES_TO_OPEN.md`).
- [ ] **Array names**: check "W8JK flat-top" (Kraus) and the HB9CV / ZL-special phasing against a printed source before trusting the template's words.
- [ ] **Hardware-store sizes** (`data/materials/hardware_store.csv`) are nominal trade sizes from memory: check ANSI C80.3 (EMT), ASTM D1785 (PVC) and ASTM B88 (copper) tables.
- [ ] **More bands**: 2.4 GHz radio control and drones under 47 CFR 15.247; GPS, weather-satellite and other satellite downlinks.
- [ ] **Live measurements**, in the order of `docs/LIVE_INPUT.md`: measured `.s1p` on the Smith chart, field readings CSV, NanoVNA over USB, SDR patterns.
- [ ] Building outlines drawn as areas on the map (only straight fences, lines and single structures can be drawn now; areas come from OpenStreetMap).
- [ ] Have a lawyer read `legal.py` before the program is sold.
- [ ] Later: interference from inside a house: plumbing, appliances, routers, baby monitors, Wi-Fi and smart devices, microwave ovens, exercise machines, speakers.

## 1. Values to verify

- [ ] `conductors.csv`: aluminium 6061-T6, stainless steel 304 and brass were read in search extracts. Check them on the page.
- [ ] `coax.csv`: the Belden cables were fitted to three points from search extracts. Read the data sheets. Add ladder line, hardline, and voltage and power ratings.
- [ ] The Moxon size formula, and the effective heights used with the Bullington method, were written from memory. Check them against their sources.
- [ ] Concrete, brick and plaster below 1 GHz: the ITU-R P.2040 value at 1 GHz is used, and the program says so. Find HF and VHF measurements.
- [ ] Pages that could not be opened: `docs/RESEARCH_PAGES_TO_OPEN.md`.
- [ ] Zinc in `conductors.csv` (5.90e-8 ohm m, CRC handbook, entered from memory): check the page. Find the zinc thickness of EMT (ANSI C80.3) and model the steel under it where the coat is thinner than the skin depth.
- [ ] `EMT conduit, galvanised steel` in `structural.csv` copies the galvanised pipe row: find EMT's own strength.
- [ ] Coils: self-capacitance and self-resonance from a sourced formula (Medhurst, or Knight's fit to it); ferrite chokes from the maker's complex permeability once the mixes are in (section 4).
- [ ] Sizes follow the band: decide with the user whether coils and capacitors on the wires should scale too (L and C with the size keep the same resonance).

## 2. Antenna engine

- [ ] **Full-wave solver** for patches, plastics, walls close to the antenna, and enclosures: openEMS (GPL-3.0 or later). Release v0.37.0 is a Windows zip; check that it holds a Python 3.12 package.
- [ ] **Dishes and large reflectors**, by physical optics. The old program's code is in the git history before 0.0.1.
- [ ] **More templates**: fan and trapped dipole, collinear, hex beam, patch, horn, dish, larger arrays.
- [ ] Radials in or on real ground, and ground rods (insulated wire is in the solver). Over real ground, a base-fed vertical uses the currents of perfect ground.
- [ ] **Search over several sizes and goals at once** (gain, SWR over a band, front-to-back). Now one size at a time.
- [ ] **More matching**: pi and T networks, stubs, gamma and hairpin match, drawn on the Smith chart.
- [ ] **Import** measured patterns and Touchstone files.
- [ ] Check a Yagi from NBS Technical Note 688.

## 3. CAD

- [ ] Trim and offset in the sketch; a button for the engine's fillet and mirror of sketch lines.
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

- [ ] Several stations at once: best station, overlap and interference on the map (links both ways are done).
- [ ] Irregular Terrain Model ([NTIA](https://github.com/NTIA/itm)), with its published test cases. Below 20 MHz, ground wave by ITU-R P.368.
- [ ] Trees and buildings count by height only: add loss through them.
- [ ] Feed line length in the placement search. The station's own walls from the lab.
- [ ] Drive test along a route, and import of a measured track (CSV, GPX).
- [ ] Grid square lines on the map, KML, GeoTIFF and repeater lists (the locator is done).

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
- [ ] Report: add coverage and wind (sizes, cut list, SWR, pattern facts and the exposure study are in it).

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
