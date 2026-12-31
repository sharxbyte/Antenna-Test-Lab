# Data index

Every data table of the program. An empty cell means unknown, never zero. A status of "unverified" means the value was read in a search extract or data sheet summary and not yet checked against the page.

## Bands and rules (United States)

Made from the text of Title 47; see [RESEARCH.md](../docs/RESEARCH.md).

| Table | What it holds | Rows |
|---|---|---|
| [amateur_us.csv](bands/amateur_us.csv) | Amateur bands by licence class, ITU Region 2 | 68 |
| [amateur_us_power.csv](bands/amateur_us_power.csv) | Amateur power limits | 15 |
| [amateur_us_60m_channels.csv](bands/amateur_us_60m_channels.csv) | The four 60 m channels | 4 |
| [services_us.csv](bands/services_us.csv) | Broadcast, personal, unlicensed, cellular, radio control and amateur-satellite services | 47 |
| [rf_exposure_us.csv](rules/rf_exposure_us.csv) | Exposure limits; value = coefficient x f(MHz) to the given power | 10 |
| [rf_exemption_us.csv](rules/rf_exemption_us.csv) | Exemption by distance and ERP | 5 |

## Materials and cable

| Table | What it holds | Rows |
|---|---|---|
| [permittivity.csv](materials/permittivity.csv) | Permittivity and loss at single frequencies: plastics, wood, glass, stone, ceramics, laminates | 100 |
| [itu_p2040_4_fits.csv](materials/itu_p2040_4_fits.csv) | Building materials and ground, as formulas in frequency (ITU-R P.2040-4) | 38 |
| [conductors.csv](materials/conductors.csv) | Conductivity of metals, with the range of use; zinc stands for the surface of EMT conduit | 7 |
| [shields.csv](materials/shields.csv) | Foils and meshes: wire size and spacing. Nominal trade sizes | 7 |
| [thermal.csv](materials/thermal.csv) | Expansion, stiffness, strength and heat, by temperature | 396 |
| [coverage.csv](materials/coverage.csv) | How each material stands up to water | 56 |
| [coax.csv](feedlines/coax.csv) | Coaxial cables: impedance, velocity and loss (a and b in loss = a sqrt(f) + b f) | 25 |
| [hardware_store.csv](materials/hardware_store.csv) | Hardware-store finds (EMT, PVC, driveway markers, copper pipe, tape measure, foil tape): which material each is and its nominal trade size, estimated | 11 |
| [structural.csv](materials/structural.csv) | Masts, booms, insulators and hardware-store finds (EMT conduit included): density, strength, stiffness, radio material | 30 |

## Terrain, weather and air

| Table | What it holds | Rows |
|---|---|---|
| [ground_types.csv](terrain/ground_types.csv) | Ground types: radio ground, height of trees and buildings | 10 |
| [sources.csv](terrain/sources.csv) | Where terrain and land cover come from, and on what terms | 6 |
| [sources.csv](weather/sources.csv) | Where weather comes from, and on what terms | 2 |
| [oxygen_lines.csv](air/oxygen_lines.csv) | Oxygen absorption lines, ITU-R P.676-13 | 44 |
| [water_vapour_lines.csv](air/water_vapour_lines.csv) | Water vapour absorption lines, ITU-R P.676-13 | 35 |
| [rain_coefficients.csv](air/rain_coefficients.csv) | Rain loss, ITU-R P.838-3 | 18 |
| [clouds.csv](air/clouds.csv) | Kinds of cloud | 5 |

## Sources

| Table | What it holds | Rows |
|---|---|---|
| [citations.csv](sources/citations.csv) | Papers, by topic | 87 |

## World

| Table | What it holds | Rows |
|---|---|---|
| [coastline_110m.csv](world/coastline_110m.csv) | Coastlines at 1:110 million for the low-resolution globe: Natural Earth `ne_110m_coastline` (public domain, naturalearthdata.com), read 2026-12-19 from github.com/nvkelso/natural-earth-vector, rounded to 0.01° | 5,128 points in 134 lines |

## Help

| Table | What it holds | Rows |
|---|---|---|
| [directory.csv](help/directory.csv) | Radio sites for Help → Directory: name, link, archive copy, description, credits, when checked | 27 |
