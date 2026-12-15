# Data notes

What the saved tables contain, how far each was checked, and known problems. All files are UTF-8 CSV with a header row. An empty cell means unknown, never zero.

## Files
- data/INDEX.md: list of every table and its columns.
- data/materials/radar_permittivity.csv: 105 values. 47 measured at 0.71-10 GHz from NIST TN 1536; the rest are glass, concrete, ceramics, PVB, cardboard, radome laminates, resins, honeycomb, silicon carbide fibre and carbon nanotubes, from makers and papers.
- data/materials/films.csv: films far thinner than a wave, by resistance per square.
- data/materials/conductors.csv: pure metals, aerospace alloys and carbon fibre laminate, as conductivity. heat_k is at the same temperature.
- data/materials/magnetic_absorbers.csv: permittivity and permeability of black iron oxide and carbonyl iron, each in epoxy and in silicone rubber. eps = eps_real - j eps_imag, the same for mu. Rows marked estimated are the versions in the other binder, see BINDER SWAP.
- data/materials/cardboard_flutes.csv: flute sizes, used to work out corrugated board.
- data/materials/stealth_use.csv: materials known or suspected on stealth aircraft, and how sure each is. Not read by the program.
- data/materials/sound.csv: density, stiffness and loss of one tile rubber. The speeds of both wave types are worked out from them.
- data/materials/adhesives.csv: glues with their temperatures and peeling energy, best balance first.
- data/defence/systems.csv: 35 air-defence systems with range, ceiling and guidance. Almost all from Wikipedia. Two ranges are guesses. Flak guns: the range is the published effective range against aircraft; for the 8.8 cm guns, which publish only ceilings, it is the maximum ceiling (the furthest a shell bursts). Ceilings not published (S-500 against aircraft, David's Sling, SeaRAM, Type 1130, Pantsir guns, Goalkeeper, Phalanx, Gepard, S-60, Bofors L/70, ZU-23-2, the lasers) are left empty: the slant range still limits height. A Pantsir gun ceiling of 3 km appears on Wikipedia past the part read, so it is not yet checked. Speeds (speed_m_s, with speed_location) and reaction times (reaction_s, with reaction_location) were read from the same pages in December 2026. Where a page gives a span, the low end of a reaction time and the low end of a speed are used, and a variant's figure is used only where the location names that variant (HQ-9 for HQ-9B, PAC-2 GEM+ for GEM, Aster for SAMP/T NG, Igla for Igla-S, Starstreak HVM for Starstreak II, RIM-116 for Block 2, air-to-air IRIS-T for SLM, 57E6-E for Pantsir-S1). Not published on the page: speeds for S-500, NASAMS 3, Pantsir-SM and KS-19; reaction times for all but S-500, Pantsir-S1, Tor-M2 and Mistral 3. Buk-M3 (1,550 m/s) and the Pantsir 30 mm gun (960 m/s) appeared only in a summary of the page, not in the text read, and are left empty until checked. S-400's "9 to 10 s" response time is from a summary too. Goalkeeper's 5.5 s is detection to kill, not to firing, so it is not used. Ready shots (ready_shots), time between shots (between_s) and kill chance (kill) were added the same month: missiles ready on one launcher or team; for guns, rounds carried divided into 1 s bursts at the published rate (Gepard and Oerlikon use their published burst). Only kill figures, never hit rates, go in the kill column. Every figure not on a page is an "Estimate:" with its method, as the user allowed for timings (2026-12-12): all reaction times but S-500, Pantsir-S1 and Tor-M2, and the speeds above that were missing.
- data/defence/interceptors.csv: 7 fighters for the air strip. F-35A from Lockheed Martin's product card and the US Air Force fact sheet, the others and the missiles from Wikipedia, read partly through summaries; each figure names its place. Guesses start "Estimate:" (F-22 and Typhoon radius, Typhoon and Gripen top speed, several cruise speeds and missile counts). Scramble time is the user's 5 minutes: NATO asks for under 15, and a Smithsonian article reports under 8 and at times 5.
- data/aircraft/missions.csv: height and speed of 25 flights in seven kinds of mission.
- data/aircraft/roughness_scale.csv: 11 everyday surfaces by grain size.
- data/air/clouds.csv: five kinds of cloud. Only the water content is published; heights, cover and drop sizes are typical values, assumed.
- data/aircraft/echo_thresholds.csv: source of the default limits in the Radar Profile tab, and of the stealth scale in the Small Scale Range tab. Rows marked "typical" come from the Wikipedia list of typical values for a centimetre wave radar; the page cites references [8] and [9] for it, not read, and gives the values in m², converted here to dBsm.
- data/textures/presets.csv: source of the pattern presets. The ready column says what is missing before one can be used.
- data/aircraft/speeds.csv, intake_echoes.csv: where the speed presets and the engine face figure come from. Read by tests, not by the program.
- data/aircraft/wind_checks/: measurements that the airflow tests compare with. Not read by the program. See below.
- data/terrain/sources.csv: where terrain may be taken from, and license terms.
- data/materials/itu_p2040_4_fits.csv: all 38 rows of ITU-R P.2040-4 Table 3 (printed pp. 25-26). eps' = a f^b; sigma = c f^d in S/m; f in GHz.
- data/materials/wood_panel_emissivity.csv: 11 panels from the USDA Wood Handbook, Table 18-2.
- data/materials/coverage.csv: every material, with data status and water rating.
- data/sensors/presets.csv: 20 radar and sonar types. limit_range_m is the published range x 1.1, rounded down. target_m2 is the target size the range was published for; empty means none was given, and 1 m^2 is assumed. polarization: as published (linear vertical, linear horizontal, circular); empty means not yet found. The ARSR-4's circular is from radartutorial.eu karte028 (03.atc), paragraph 2, with the purpose (fewer echoes from weather) in FAA AIM 4-5-1.
- data/air/oxygen_lines.csv, water_vapour_lines.csv: ITU-R P.676-13 Tables 1 and 2. rain_coefficients.csv: ITU-R P.838-3 Tables 1 to 4.
- data/seawater/reference_values.csv: calculated, not measured. For testing code.
- data/sources/citations.csv: every DOI in docs/SOURCES.md, with topic.

## Status words in radar_permittivity.csv
- measured: one reported measurement.
- datasheet: typical value published by a maker. Not guaranteed for a given batch.
- fitted: read from a straight-line fit to measurements.
- read from figure: taken from a plotted curve, so less exact than a printed number.

## Confidence words in data/aircraft/speeds.csv
- secondary: encyclopedia or specification site. press: news report quoting a pilot or an investigation. weak: blog, forum or unsourced figure. missing: not found.
- Official US Air Force pages block scripted reading, so none were opened. Check there before quoting these figures.

## Status words in coverage.csv
- entered: a value is in the tables.
- proxy: a similar material's value is in the tables.
- lead: a source is identified, but its values have not been read.
- missing: nothing found yet.

## Airflow measurements in data/aircraft/wind_checks
- naca0012_ladson.csv: Ladson, NASA TM 4074 (1988), Mach 0.15, Reynolds number 6 million, with grit to trip the boundary layer. Taken from the file CLCD_Ladson_expdata.dat of NASA's turbulence modelling resource. Their section gives lift of -0.013 at 0 degrees.
- onera_m6_pressure.csv, onera_m6_section.csv: Schmitt and Charpin, AGARD AR-138 (1979), test 2308. Mach 0.8395, 3.06 degrees, Reynolds number 11.72 million. Taken from NASA Glenn's WIND validation page. Half span 1.1963 m, root chord 0.8059 m, taper 0.562, leading edge swept 30 degrees.
- delta65_normal_force.csv: read by eye from the page image of Figure 7(a), run 84, NASA TM-4645 vol. 1. Expect about 0.01 of reading error.
- delta65, PRINTED VALUES: Appendix D of the same report prints normal force for every angle (run 84, PDF pages 112 to 140). Checked as extracted text in December 2026: the eye readings are within 0.003. The report gives an uncertainty of 0.012 at Mach 0.4.
- delta65, MODEL: held by a sting at the back, boundary layer left free, angle corrected by 0.13 degrees, no run upside down. Normal force at 0 degrees is about -0.02 at Mach 0.6 to 0.9, though the wing is symmetrical.

## How it was checked
- NIST TN 1536 and ITU tables: read from page images, because extracted text scrambled the columns (it gave oak the wrong row).
- SCHOTT, Ferrotec, CoorsTek and Wallace tables: read from page images. Text extraction had shifted the Ferrotec columns.
- PVB: read from the text of US 11,999,134 B2.
- Wood Handbook emissivity: read from extracted text. Compare with the page before relying on it.
- Metals, cardboard, Toray and Hexcel tables: read from page images.
- Alloys: read from the web version of the paper's tables.
- Black iron oxide: curves read from Figs. 6 and 7 and fitted with the paper's own formula. Typical misfit 0.003-0.005 in eps and 0.002 in mu.
- Carbonyl iron: read from the line coordinates inside the PDF figure, not by eye.
- citations.csv: DOI, author, title and year matched in the Crossref registry. The papers themselves were mostly not read.
- presets.csv: the confidence column says whether the source was opened or only seen as a search extract.

## Known problems
- THERMAL.CSV, EXPANSION: the mean from room temperature (20 to 26 C) to the temperature in the row, not the slope there.
- THERMAL.CSV, RATIOS: conductivity and permittivity are stored against their own value at room temperature, because the sources differ by up to 5% from the main tables.
- THERMAL.CSV, CHECKED: the main tables were read from page images. The alumina permittivity comes from an abstract.
- THERMAL.CSV, SIMILAR MATERIALS: expansion and stiffness of both aluminiums are those of 6061-T6, expansion of titanium A-110AT is that of Ti-6Al-4V and its density that of pure titanium, E-glass laminates use G-10, and the carbonyl iron rubbers use an ARC silicone absorber of unknown iron content.
- ALUMINIUM 7039: density, melting, yield and strength are from Wikipedia, temper not stated. Replace when a handbook can be opened.
- CERAMIC AND GLASS STRENGTH: bending strength. Glass is the design stress for 0.8% breakage (19 MPa), not the mean (41 MPa). Pull strength of ceramics is lower than bending strength, so cracks may start sooner than shown.
- THERMAL.CSV, WOODS: USDA Wood Handbook FPL-GTR-282, chapters 4 and 5. Strength, conductivity and heat capacity tables read from page images. At about 12% water.
- THERMAL.CSV, STONE, BRICK, CONCRETE: partly from Wikipedia and Engineering Toolbox, marked secondary source. They are typical of a wide class, and real stone varies by a factor of two or more.
- DEFENCE RANGES: makers' and press claims, not measurements. They are for large, high targets. PAC-2 GEM at 160 km is marked as an estimate on Wikipedia, and is used as published.
- ADHESIVES: both peel figures are force per width at room temperature, which also counts the work of stretching the glue, so they are too kind. Supreme 10HT: up to 30 lbf/in = 5254 N/m, 4 K to 400 F (204 C), from an article sponsored by its maker, who gives "up to" figures. It is toughened but still hard (Shore D 80), not rubbery. DOWSIL 93-076: 12 kN/m, data sheet p. 2. Earlier versions used FM 209-1M (fracture test, 1515 J/m2, to 121 C).
- BINDER SWAP: no measurement of carbonyl iron in epoxy or black iron oxide in silicone was used. Estimate: Lichtenecker's logarithmic law, which Semenenko 2021 found to fit carbonyl iron mixtures. At the same powder share v by volume, eps_new = eps_old (binder_new / binder_old)^(1 - v). The powder's own value cancels, and mu stays because neither binder is magnetic.
- BINDER SWAP, VALUES: silicone 2.6 - 0.05j (Gama 2010, p. 60 text and Fig. 2, 0% curve; the loss wanders between 0 and 0.18, so 0.05 is a rough middle). Epoxy 3.0, tan 0.017 (Toray BT250E-1, p. 5). Stycast 2850FT, the filled epoxy of the Ghigna samples, 5.22 - 0.10j at 30 GHz (Wollack, Steelcast, caption of Fig. 3), held at all frequencies. Densities in g/cm3: iron 7.8 and silicone 1.28 (Gama p. 59), Stycast 2.2 (Steelcast Table 1), magnetite 5.17 (handbook value, not looked up).
- BINDER SWAP, SHARES: iron 14.1, 19.8 and 27.7% by volume for the 50, 60 and 70% rubbers; oxide 10.3 and 20.3% for the 27 and 60% epoxies.
- BINDER SWAP, HEAT: the epoxy versions take the 204 C limit of Supreme 10HT, and the silicone versions the ARC sheet's strength and 190 C. Radar values of Supreme 10HT itself were not found, so the echo is that of a plain epoxy.
- PUMICE: grain size is a guess from the size of its bubbles.
- FINISHES.CSV: read through a search result of the Missile DATCOM manual, with two rows scrambled. The order and values fit what is remembered of Raymer's table.
- OAK: source says only "oak", not white oak.
- HICKORY: no radar or infrared value found.
- PLYWOOD: ITU fit gives a constant 0.33 S/m, so loss is very high at low frequencies. NIST gives loss tangent 0.108 at 0.71 GHz. Treat both with caution.
- RED BRICK: NIST 10.78 at 9.56 GHz against ITU 3.91. Very different samples; do not average.
- MOISTURE: raises wood loss tangent about 4 to 6 times at about 10% water. Always record moisture.
- WOOD GRAIN: NIST values do not state grain direction. Real wood differs along and across the grain.
- EMISSIVITY OF WOOD PANELS: one broadband number from fire testing, not a spectrum.
- POLYSTYRENE: the value is for Rexolite, a cross-linked grade, not ordinary or expanded polystyrene.
- PVB: permittivity 2.60 at 10 GHz only. Loss is not stated, so laminated glass results understate loss.
- WINDOW GLASS LOSS: Wallace gives loss tangent 0.018-0.022 at 4-40 GHz; the ITU fit gives 0.022 at 10 GHz. Permittivity differs: 6.9 against 6.31.
- BLACK IRON OXIDE FIT: eps = einf + (edc - einf)/(1 + j f/fe); mu = 1 + (mudc - 1)/(1 + j f/fr - (f/f0)^2), f in GHz. 27%: 6.329, 7.574, 125.0, 1.214, 17.349, 17.902. 60%: 13.887, 17.804, 173.66, 1.348, 10.773, 11.046.
- BLACK IRON OXIDE BELOW 7 GHz: not measured. Values are held, with a warning far outside the range.
- BLACK IRON OXIDE: measured figures are for powder in epoxy or paraffin, at a stated share of powder. Do not use them for solid magnetite, or for another share.
- METALS: pure and annealed. Gold is good to about 1%. Plating, films and work-hardened metal conduct worse.
- INCONEL AND AL 7039: 280 K is the last temperature in the table, not 300 K. Heat treatment changes both.
- CARBON FIBRE: conductivity at 10 GHz, read by eye (4,000-5,000 S/m along, about 1,150 across). The authors call it limited by their analyser and say the real figure may be higher. It is a quasi-isotropic laminate, so the two directions are treated as separate materials.
- CARDBOARD: middle of the measured range, 0.5-3 GHz. The paper gives a range, not a curve. Nothing found at 10 GHz. Moisture not stated.
- HONEYCOMB: middle of four directions at 9.375 GHz, 1.05-1.11 and 1.11-1.19. No loss given, so treated as lossless with a warning.
- RADOME LAMINATES: the maker gives bands, not frequencies. Entered at 6, 10, 19 and 33 GHz.
- CARBON NANOTUBES: the paper's bare epoxy shows mu near 1.2, which must be a measurement offset. mu is taken as 1.
- SILICON CARBIDE FIBRE: a preprint, at 10 GHz. Three fibres differ six-fold in loss.
- STEALTH ECHOES: public estimates that repeat each other, mostly nose-on and with no frequency. No official figure exists.
- PATTERN PRESETS: only the rows marked measured were tested, with the materials named in the row. A similar material will behave differently.
- INTAKE ECHOES: one simulation study, at single frequencies. They swing by 10 dB or more between frequencies.
- GOLD: two materials. "Gold, solid" is a slab from its conductivity. "Gold window film" is a sheet with a resistance per square, in data/materials/films.csv. Never use one for the other: a 5.6 nm slab of solid gold would be 4 ohms per square, and the measured film is 70.
- GOLD WINDOW FILM: laboratory films on glass, not a canopy. The same 6 nm of gold gave 16 to 70 ohms per square, depending on how cold the glass was. The default is the one made at room temperature. Measured at zero frequency. A thesis abstract (UBC 1965, https://circle.ubc.ca/handle/2429/37541) says films of 10 to 1,000 ohms read nearly the same at 9.7 GHz.
- ALUMINA: loss varies over 100 times between grades. Always record purity.
- CERAMICS AT 1 MHz (CoorsTek): do not use at radar frequencies.
- SILICON CARBIDE, SOLID: conductive. Makers leave permittivity blank.
- GLASS: ITU fit is for building glass. Kitamura 2007 covers pure silica in the infrared. Different materials.
- POLYPROPYLENE: not listed in the abstract of Riddle 2003. Try Lamb 1996.
- METAL in the ITU table: a generic 1e7 S/m, not a specific metal.
- ACOUSTIC DATA: entered for one tile rubber only.
- LOW-FREQUENCY SONAR RANGE: no published detection range. 55 km is a placeholder from the convergence-zone distance.
- WEATHER RADAR RANGE (RDR-4000): 320 nautical miles is for storms. An object on the range will seem easier to detect than it is.
- AIRPORT RADAR RANGE (ASR-11): the FAA gives 60 nautical miles without a target size.
- FROM MEMORY: still-air heat values (Incropera Table A.4), and the Coates noise formula. Check before release.
- MARINE RADAR RANGE: 96 nautical miles is a display scale, not a detection range.
- CONVERGENCE ZONE: about 50 km is a typical figure for deep water. It varies with location and season.

## Adding data
1. Add the row with source, location in the source, conditions and status.
2. Update coverage.csv for that material.
3. Add any new paper to docs/SOURCES.md and citations.csv.
4. Note any conflict with existing values under Known problems.
