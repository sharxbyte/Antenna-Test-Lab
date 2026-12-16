# Research notes: rules, methods, data and suppliers

Checked 2026-12-16. Not legal or engineering advice. Rules change: check the section before relying on it.

## US rules

Source: Title 47 in bulk from [GovInfo](https://www.govinfo.gov/bulkdata/ECFR/title-47/ECFR-title47.xml). The tables in `data/bands/` and `data/rules/` were made from that text.

| Subject | Rule | In short |
|---|---|---|
| Amateur bands | 97.301 | By licence class and ITU region |
| Amateur power | 97.313 | 1.5 kW PEP, with lower limits on 30 m, 60 m, 630 m, 2200 m and others. The least power needed must be used |
| 60 m band | 97.303(h), 97.313(i) | 5351.5-5366.5 kHz at 9.15 W ERP, and four channels at 100 W ERP, 2.8 kHz wide. In force since 2026-02-13 |
| Amateur antennas | 97.15 | Local rules must reasonably accommodate amateur antennas. At most 60 m high on 2200 m and 630 m |
| Towers | 17.4, 17.7 | Notice to the FAA above 60.96 m (200 ft), or above a slope near an airport (100:1, 50:1, or 25:1 at heliports). Not for antennas of 6.1 m or less, unless they raise another antenna structure. An amendment to 17.4 was published 2026-11-17 (91 FR 74063): read it |
| RF exposure | 1.1310, 1.1307(b), 97.13(c) | Limits in `data/rules/rf_exposure_us.csv`. A source may be exempt by distance and ERP: `rf_exemption_us.csv`. An amendment to 97.13 is delayed indefinitely (91 FR 74068) |
| Home antennas | 1.4000 | Protects TV antennas, and satellite and fixed-wireless antennas to 1 m. It does not cover amateur, CB, AM or FM antennas |
| Unlicensed | 15.209, 15.219, 15.225, 15.239, 15.247, 15.249, 15.407 | Field strength or conducted power, with less power for antennas above 6 dBi |
| Personal radio | Part 95 | CB, FRS, GMRS, MURS. FRS antennas must be fixed to the radio |
| Broadcast | 73.21, 73.211, 73.603, 73.811 | AM, FM, TV and low-power FM |
| Point-to-point microwave | 101.115 | Directional antennas to a set standard |

Allocations: 47 CFR 2.106. Its table is missing from the bulk file (pictures), so use the FCC's PDF.

## Propagation and data

| Need | Source | State |
|---|---|---|
| Ground constants | [ITU-R P.527-6](https://www.itu.int/rec/R-REC-P.527/en) (09/2021) | In force |
| Ground wave | [ITU-R P.368-10](https://www.itu.int/rec/R-REC-P.368/en) (08/2022) | In force |
| Vegetation | [ITU-R P.833-10](https://www.itu.int/rec/R-REC-P.833/en) (09/2021) | In force |
| Building materials | [ITU-R P.2040-4](https://www.itu.int/rec/R-REC-P.2040-4-202509-I/en) (09/2025) | In force; its fits are already in `data/materials/` |
| Radio noise | [ITU-R P.372-18](https://www.itu.int/rec/R-REC-P.372-18-202609-I) (09/2026) | In force |
| Diffraction | [ITU-R P.526-16](https://www.itu.int/rec/R-REC-P.526-16-202511-I/en) (11/2025) | Listed; status not read |
| HF paths | [ITU-R P.533-14](https://www.itu.int/rec/R-REC-P.533/en) (08/2019) | In force |
| Hurricane categories | [NOAA National Hurricane Center](https://www.nhc.noaa.gov/aboutsshws.php) | 74, 96, 111, 130 and 157 mph, sustained |

Space weather from NOAA, public domain with conditions ([terms](https://www.weather.gov/disclaimer)), no account. Below `https://services.swpc.noaa.gov/`:
`json/f107_cm_flux.json`, `products/noaa-planetary-k-index-forecast.json`, `products/noaa-scales.json`, `json/solar-cycle/predicted-solar-cycle.json`, `json/goes/primary/xrays-6-hour.json`, `text/drap_global_frequencies.txt`, `text/3-day-forecast.txt`, `text/27-day-outlook.txt`.

## Software

| Software | Licence | Read where |
|---|---|---|
| PyNEC 2.4.1 (nec2++) | GPL-3.0-only; nec2++ source says GPL 2 or later | PyPI record; header of `nec_context.h` |
| openEMS v0.37.0 | GPL-3.0 or later; CSXCAD LGPL-3.0 or later | [openEMS documentation](https://docs.openems.de/intro.html) (search extract) |
| planegcs 0.9.6 | LGPL-2.1 or later | PyPI record |
| NTIA Irregular Terrain Model | Not under US copyright; free use worldwide with credit and a note of changes | [LICENSE.md](https://github.com/NTIA/itm) |
| ITURHFProp, VOACAP | Not found | [NTIA HF page](https://its.ntia.gov/software/high-frequency/) |

## Building antennas

| Reference | Use |
|---|---|
| [NBS Technical Note 688, Yagi Antenna Design](https://www.govinfo.gov/content/pkg/GOVPUB-C13-abad4b77cb9f7a5c73277d0d4b8b1f7d/pdf/GOVPUB-C13-abad4b77cb9f7a5c73277d0d4b8b1f7d.pdf) (Viezbicke, 1976) | Measured Yagi lengths and gains. US government, free. Read its tables from the page images: the text layer is poor |
| [DTIC ADA155204](https://apps.dtic.mil/sti/tr/pdf/ADA155204.pdf), [DTIC AD0684938](https://apps.dtic.mil/sti/pdfs/AD0684938.pdf) | Field-made and simple HF antennas (found by search, not opened) |
| [ARRL Antenna Book](https://www.arrl.org/antenna-book) | Standard work, copyrighted: cite, do not copy |
| Electrical code, NFPA 70 Article 810 | Antenna grounding and clearances. Only summaries of the 2011 to 2020 editions were found |
| ANSI/TIA-222, ASCE 7 | Tower and wind loads. Paid standards, not read |

Suppliers (Digi-Key, Mouser, McMaster-Carr): see `ROADMAP.md`, section 9.

## Conductors and cable

Read in search extracts on 2026-12-16, not yet on the page: marked "unverified" in the tables.

| Values | Source |
|---|---|
| Aluminium 6061-T6, stainless steel 304 | [Conductivity table, ETHER NDE](https://ethernde.com/download_file/view/56/291) |
| Same, cross-check | [AEEM-727 lecture notes](https://www.mikrocontroller.net/attachment/335395/AEEM-727_lecture_6th_part__eddy_current_inspection.pdf) |
| Brass C26000 | [Iowa State, Meas. Sci. Technol. 2005](https://home.engineering.iastate.edu/nbowler/pdf%20final%20versions/ACPD/MST2005.pdf) |
| Belden cables | [8259](https://www.belden.com/products/cable/coax-triax-cable/50-ohm-coax-cable/8259), [8267](https://catalog.belden.com/techdata/en/8267_techdata.pdf), [9258](https://www.mouser.com/datasheet/3/6/1/9258_techdata.pdf) |
