# Data index

Every data table in this project. The program reads them, but does not show them as tables. It shows only the values, source and status for the material or sensor you have selected.

An empty cell means unknown, never zero. Known problems are in [DATA_NOTES.md](../docs/DATA_NOTES.md).

## Bands and rules (United States)

Made from the text of Title 47; see [RESEARCH.md](../docs/RESEARCH.md).

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [amateur_us.csv](bands/amateur_us.csv) | Amateur bands by licence class, ITU Region 2 | 68 | license_class, band, f_low_hz, f_high_hz, section |
| [amateur_us_power.csv](bands/amateur_us_power.csv) | Amateur power limits | 15 | band, limit, unit, measured_at, section |
| [amateur_us_60m_channels.csv](bands/amateur_us_60m_channels.csv) | The four 60 m channels | 4 | center_hz, max_erp_w, max_bandwidth_hz |
| [services_us.csv](bands/services_us.csv) | Broadcast, personal, unlicensed and cellular services | 36 | service, part, f_low_hz, f_high_hz, limit_summary, source |
| [rf_exposure_us.csv](rules/rf_exposure_us.csv) | Exposure limits; value = coefficient x f(MHz) to the given power | 10 | exposure, f_low_mhz, e_v_m_coeff, h_a_m_coeff, s_mw_cm2_coeff |
| [rf_exemption_us.csv](rules/rf_exemption_us.csv) | Exemption by distance and ERP; ERP = coefficient x R2 x f(MHz) to the given power | 5 | f_low_mhz, erp_w_coeff_times_r2, power_of_f |

## Materials

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [radar_permittivity.csv](materials/radar_permittivity.csv) | Permittivity and loss at single frequencies | 107 | material, condition, frequency_ghz, eps_real, loss_tangent, source, status |
| [films.csv](materials/films.csv) | Resistance per square of window films | 3 | material, ohm_per_square, thickness_nm, made, source, location, status |
| [conductors.csv](materials/conductors.csv) | Conductivity of metals, aerospace alloys and carbon fibre | 9 | material, condition, conductivity_s_m, heat_k_w_mk, source, status |
| [magnetic_absorbers.csv](materials/magnetic_absorbers.csv) | Permittivity and permeability of absorbers in epoxy and in silicone, by frequency | 190 | material, condition, frequency_ghz, eps_real, eps_imag, mu_real, mu_imag, status |
| [thermal.csv](materials/thermal.csv) | Expansion, stiffness, strength, heat and temperature limits, by temperature | 554 | material, property, temperature_c, value, source, location, status |
| [adhesives.csv](materials/adhesives.csv) | Glues for the layers, best balance first | 2 | adhesive, from_c, to_c, energy_j_m2, source, location |
| [cardboard_flutes.csv](materials/cardboard_flutes.csv) | Flute sizes of corrugated board | 5 | flute, height_mm, pitch_mm, take_up_min |
| [sound.csv](materials/sound.csv) | Density, stiffness and loss for sound | 1 | material, density_kg_m3, youngs_modulus_mpa, loss_factor, poissons_ratio |
| [stealth_use.csv](materials/stealth_use.csv) | Materials known or suspected on stealth aircraft | 16 | material, where, confidence, values_in_tables |
| [itu_p2040_4_fits.csv](materials/itu_p2040_4_fits.csv) | Permittivity and conductivity as formulas in frequency | 38 | material, a, b, c, d, f_min_ghz, f_max_ghz |
| [wood_panel_emissivity.csv](materials/wood_panel_emissivity.csv) | Infrared emissivity of wood panels | 11 | material, thickness_mm, emissivity, source |
| [descriptions.csv](materials/descriptions.csv) | What each material is, how it behaves and its common uses in plain words, and how its picture is drawn. General knowledge, no measured values | 74 | match, picture, colour, second, what, feel, uses |
| [coverage.csv](materials/coverage.csv) | What is known or missing for each material, and its water rating | 55 | material, radar_data, infrared_data, acoustic_data, water_rating |

## Defences

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [systems.csv](defence/systems.csv) | Missiles, turrets, flak guns and lasers, most advanced of each class first | 35 | system, country, class, range_m, ceiling_m, guidance, status, source_url |
| [interceptors.csv](defence/interceptors.csv) | Jets of the air strip with their missiles and scramble times | 7 | plane, radius_m, dash_mach, cruise_mach, missile, missile_range_m, missiles, scramble_s, source_url |

## Sensors, water and terrain

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [presets.csv](sensors/presets.csv) | Radar and sonar types, with range limits | 20 | preset, mode, f_min_khz, f_max_khz, limit_range_m, target_m2, source_url, polarization |
| [reference_values.csv](seawater/reference_values.csv) | Calculated sound speed and absorption, for testing | see file | temperature_c, salinity, depth_m, frequency_khz |
| [sources.csv](terrain/sources.csv) | Where terrain, land cover and map features may be taken from, and on what terms | 6 | source, covers, spacing, license, required_credit |
| [ground_types.csv](terrain/ground_types.csv) | Ground types of the range: roughness length for wind, radar ground, cover height that blocks sight, WorldCover class | 10 | type, z0_m, z0_source, radar_ground, cover_m, cover_method, worldcover |
| [sources.csv](weather/sources.csv) | Where local weather is fetched from, and on what terms | 2 | source, covers, license, required_credit |

## Aircraft

The program reads the echo limits, the finishes, the roughness scale and the missions. The other tables are sources of default figures, and measurements for the tests.

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [speeds.csv](aircraft/speeds.csv) | Approach, cruise, combat and top speeds of stealth aircraft | 19 | aircraft, phase, speed_min, speed_max, unit, confidence |
| [finishes.csv](aircraft/finishes.csv) | Roughness of painted and bare surfaces, as sand grains | 5 | finish, sand_grain_in, source, status |
| [roughness_scale.csv](aircraft/roughness_scale.csv) | Everyday surfaces by size of their grains, fine to coarse | 11 | example, grain_low_um, grain_high_um, status |
| [missions.csv](aircraft/missions.csv) | Height and speed of flights, by kind of mission | 25 | mission, aircraft, country, height_m, speed_m_s, height_status, speed_status |
| [intake_echoes.csv](aircraft/intake_echoes.csv) | Published echoes of open intakes and engine faces | 13 | case, frequency_ghz, view, echo_dbsm, change_db |
| [echo_thresholds.csv](aircraft/echo_thresholds.csv) | Public echo estimates for stealth aircraft and submarines, typical echoes of other targets, and the default limits | 21 | target, kind, view, level_db, level_high_db, unit, confidence |
| [naca0012_ladson.csv](aircraft/wind_checks/naca0012_ladson.csv) | Measured lift and drag of a NACA 0012 section | 53 | grit, alpha_deg, cl, cd |
| [delta65_normal_force.csv](aircraft/wind_checks/delta65_normal_force.csv) | Measured normal force of a 65 degree delta wing | 8 | mach, alpha_deg, cn |
| [onera_m6_pressure.csv](aircraft/wind_checks/onera_m6_pressure.csv) | Measured pressures on the ONERA M6 wing | 271 | span_share, side, chord_share, cp |
| [onera_m6_section.csv](aircraft/wind_checks/onera_m6_section.csv) | Section of the ONERA M6 wing | 72 | x, z_upper |

## Patterns

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [presets.csv](textures/presets.csv) | Published absorber patterns for radar and sonar | 10 | preset, kind, shape, period_mm, height_mm, result, evidence, ready |

## Air

| Table | What it holds | Rows | Main columns |
|---|---|---|---|
| [oxygen_lines.csv](air/oxygen_lines.csv) | Oxygen absorption lines, ITU-R P.676-13 | 44 | f0_ghz, a1 to a6 |
| [water_vapour_lines.csv](air/water_vapour_lines.csv) | Water vapour absorption lines, ITU-R P.676-13 | 35 | f0_ghz, b1 to b6 |
| [rain_coefficients.csv](air/rain_coefficients.csv) | Coefficients of the rain-loss formulas, ITU-R P.838-3 | 18 | coefficient, j, a, b, c, m, c_line |
| [clouds.csv](air/clouds.csv) | Kinds of cloud: heights, water, cover and drop size | 5 | cloud, base_m, top_m, water_g_m3, cover_pct, drops_um |

## Sources

| Table | What it holds | Main columns |
|---|---|---|
| [citations.csv](sources/citations.csv) | Papers, by topic | doi, authors_first_four, year, title_first_130_chars, topic |

## Find a material

| Group | Where |
|---|---|
| Plastics | radar_permittivity: PTFE, Rexolite, nylon, acrylic, PVC |
| Wood | radar_permittivity: ten species, dry and moist. itu_p2040_4_fits: wood, plywood, chipboard |
| Glass | radar_permittivity: window, borosilicate, PVB interlayer. itu_p2040_4_fits: glass |
| Concrete, brick and stone | radar_permittivity: slab, concrete brick, red brick, marble, granite. itu_p2040_4_fits: concrete, brick, marble |
| Ceramics | radar_permittivity: alumina in five grades, silicon nitride, aluminium nitride, zirconia, porcelain, mullite, tile |
| Ground | itu_p2040_4_fits: very dry, medium dry and wet ground |
| Window films | films: gold, by resistance per square |
| Metals | conductors: solid gold, copper, aluminium, titanium and nickel alloys. itu_p2040_4_fits: one generic metal |
| Radar absorbers | magnetic_absorbers: black iron oxide and carbonyl iron, each in epoxy and silicone. radar_permittivity: silicon carbide fibre, carbon nanotubes |
| Composites and radomes | conductors: carbon fibre. radar_permittivity: glass and quartz laminates, resins, aramid honeycomb |
| Cardboard | radar_permittivity: flat and corrugated |
