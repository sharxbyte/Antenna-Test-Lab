# Reference works

Use this page only when `data/` and the other notes do not have the answer. Papers are listed by topic in [citations.csv](../data/sources/citations.csv) and [SOURCES.md](SOURCES.md).

## Where to look, by question

| Question | Go to |
|---|---|
| Permittivity of plastics, ceramics, building materials | NIST TN 1536, TN 1520; Riddle 2003; Lamb 1996 |
| Older permittivity tables, many materials | von Hippel, Tables of Dielectric Materials (DTIC ADA288986, AD0746686) |
| Wood permittivity by species, density, moisture, grain | Torgovnikov 1993; James 1975 (USDA FPL 245); Sahin and Ay 2004; Peyskens 1984 |
| Paper and cardboard permittivity | Yang 2007; Linge 2024 (open access) |
| Glass and concrete permittivity | Wallace 2020; ITU-R P.2040-4; SCHOTT (borosilicate) |
| Ceramic permittivity at 10 GHz | Ferrotec fine ceramics table; von Hippel |
| Terrain and seabed maps, with licenses | data/terrain/sources.csv |
| Radar over ridges | Deygout 1966, 1991; ITU-R P.526 |
| Foam permittivity | Plonus 1965; Chambers thesis (AFIT); mixing formulas |
| Metal resistivity | data/materials/conductors.csv. Then Matula 1979 (copper, gold, palladium, silver), Desai 1984 (aluminium, manganese). The second Desai paper covers hafnium, molybdenum, tantalum, tungsten and zinc, not iron |
| Aerospace alloys, electrical and heat | Hust, Weitzel and Powell 1971 |
| Materials on stealth aircraft | data/materials/stealth_use.csv |
| Tested absorber patterns | data/textures/presets.csv |
| Public echo estimates of stealth aircraft and submarines | data/aircraft/echo_thresholds.csv |
| Radome laminates, resins, syntactic films | Toray selector guide, pp. 4-5 (more products than were entered) |
| Honeycomb core | Hexcel HRH-10 data sheet, p. 5 |
| Corrugated board sizes | data/materials/cardboard_flutes.csv |
| Metals in the infrared | Ordal 1983, 1985; Rakic 1998; refractiveindex.info |
| Plastics in the infrared | Zhang 2020, with free data on Mendeley |
| Emissivity tables | Touloukian, TPRC vols. 7, 8, 9 |
| Magnetic absorbers | Gama and Rezende 2010; Wang and Afsar 2004; Naito and Suetake 1971 |
| Gold in the infrared | Ordal 1983, 1985 |
| Black iron oxide (magnetite) | Ghigna 2020, free on arXiv (powder in epoxy, 7-170 GHz); Schlegel and Wachter 1980 (infrared) |
| Intake grids and metal mesh | Whitbourn and Compton 1985; Ulrich 1967; Munk 2000 |
| Air through a grid | Roach 1987 |
| Aircraft speeds | data/aircraft/speeds.csv |
| Echo of open intakes | data/aircraft/intake_echoes.csv; Chung and Tuan 2021; Anastassiu 2003 (review); Wong 2006 (measured) |
| Airflow near and above the speed of sound | Toro 1994; Jameson 1981; Aftosmis 1998; Spalart and Allmaras 1992 |
| Airflow over shapes | Katz and Plotkin 2001; Hess and Smith 1967 |
| How our airflow differs from other programs | PROGRAM_NOTES.md, "how other programs differ" |
| Curved walls and outer boundaries in airflow | Dadone and Grossman 1994; Thomas and Salas 1986 |
| Friction on cells that do not follow the surface | Berger and Aftosmis 2012 |
| Flaps and control surfaces | Olson 2015 (curves of flap effect, Fig. 3); NACA report 661 (measured plain flap) |
| Sharing work between jets and control surfaces | Durham 1993; Scalera 1999; Cook and Gregory 2021 |
| Smooth paths through points | Yuksel 2011 |
| Detection and response ranges of air defence | data/defence/systems.csv; RUSI 2019; CSIS Missile Threat |
| Heights and speeds flown on missions | data/aircraft/missions.csv |
| Fog and cloud | ITU-R P.840-9 (radar); data/air/clouds.csv |
| Roughness of surfaces and patterns | data/aircraft/roughness_scale.csv; Flack 2020 |
| Glues | data/materials/adhesives.csv |
| Strength and heat of wood | USDA Wood Handbook, chapters 4 and 5 |
| Wing sections | data/aircraft/wind_checks; Drela 1989 (XFOIL); NACA report 824 (measured data) |
| Sharp swept wings | Polhamus 1971; NASA TM-4645 (measured pressures) |
| Intakes | Seddon and Goldsmith 1999; NASA Glenn on choked flow |
| Ejector thrust | Alperin and Wu 1983, two parts; Bevilaqua 1974 |
| Hover and ground effect | Margason and Kuhn 1988; Kuhn et al. 1991, two reports |
| Graphene | Hanson 2008 (arXiv); Balci 2015 and Batrakov 2014 (open access) |
| Edge waves, how to implement | Ufimtsev 2014; Michaeli 1984, 1986; Johansen 1996 |
| Physical optics on triangles | Gordon 1975; Ludwig 1968; Chatzigeorgiadis thesis (free) |
| RCS methods and absorbers, textbook | Knott, Shaeffer and Tuley |
| Measured RCS for validation | Woo 1993; Baldauf 1991 |
| Stacked textures | Li et al. 1996; Chandezon 1982; Tabatabaeenejad 2006 |
| Radar range, refraction, gases, rain | Blake 1969; ITU-R P.525, P.676, P.838, P.453 |
| Sound speed and absorption in seawater | Mackenzie 1981; Francois and Garrison 1982; NPL technical guides |
| Acoustic properties of solids, plastics, rubbers | Selfridge 1985; Mott 2002 |
| Sonar echoes from simple shapes | Anderson 1950; Faran 1951; Jech 2015 |
| Sonar propagation | Jensen 2011; Porter and Bucker 1987; Urick, Principles of Underwater Sound |

## Free to read
- NIST TN 1536: https://nvlpubs.nist.gov/nistpubs/Legacy/TN/nbstechnicalnote1536.pdf (wood p. 142, building materials p. 143, plastics p. 71)
- NIST TN 1520: https://nvlpubs.nist.gov/nistpubs/Legacy/TN/nbstechnicalnote1520.pdf
- ITU-R P.2040-4: https://www.itu.int/rec/R-REC-P.2040-4-202509-I/en (Table 3, pp. 25-26)
- USDA Wood Handbook: https://research.fs.usda.gov/treesearch/62200 (104 MB; electrical properties pp. 4-17 to 4-19, emissivity p. 18-12)
- Ufimtsev 1962, translation: https://apps.dtic.mil/sti/pdfs/AD0733203.pdf
- Chatzigeorgiadis thesis: https://calhoun.nps.edu/entities/publication/d27555d2-094e-4b7e-b150-682ce35111f1
- MIT Radiation Laboratory Series: https://archive.org/details/mit-rad-lab-series-version-3 (rights not confirmed)
- Polymer infrared data: https://data.mendeley.com/datasets/8yp4jf6vn3/1
- Optical constants index: https://refractiveindex.info/
- Sound in seawater, NPL: https://resource.npl.co.uk/acoustics/techguides/soundseawater/
- BeTSSi and target strength, FOI: https://arxiv.org/abs/1604.02257
- Sonar basics, DOSITS: https://dosits.org/

- SR Hawk ground-surveillance radar, data sheet: https://www.srcinc.com/pdf/radars-and-sensors-srhawk-ground-surveillance-radar.pdf (ranges by target size, p. 2)
- ASR-11 airport radar, FAA: https://www.faa.gov/air_traffic/technology/asr-11/
- ASR-9 and moving-target detection, Lincoln Laboratory Journal: https://archive.ll.mit.edu/publications/journal/pdf/vol02_no3/2.3.3.advancesprimaryradar.pdf (requirements in Table 1; bird echoes; small aircraft taken as 1 m^2)
- IntuVue RDR-4000 weather radar, Honeywell white paper: https://aerospace.honeywell.com/content/dam/aerobt/en/documents/landing-pages/white-papers/C61-1471-000-000-IntuVue-wp.pdf
- Wallace 2020: https://sites.lafayette.edu/wallacjw/files/2020/11/wallace2020_material_char_report-1.pdf (Table IV, p. 19)
- Copernicus DEM license: https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Data/DEM/resources/license/License-COPDEM-30.pdf

## Free to read: airflow and thrust
Found by search in December 2026. Titles checked in NASA's registry. Only the parts named here were read.
- NACA 0012 measurements by Ladson (NASA TM 4074): https://tmbwg.github.io/turbmodels/, files at https://github.com/TMBWG/turbmodels (NACA0012_validation). The older address, turbmodels.larc.nasa.gov, failed its certificate check
- NACA report 824, Summary of Airfoil Data: https://ntrs.nasa.gov/citations/19930090976
- 65 degree delta wing pressures, NASA TM-4645 vol. 1: https://ntrs.nasa.gov/citations/19960025648 (Mach 0.4 to 0.9; pressures, normal force and pitching moment, no drag)
- VSTOL powered lift, NASA TM-100048: https://ntrs.nasa.gov/citations/19880008197
- Single-jet hover lift loss, NASA TM-102261: https://ntrs.nasa.gov/citations/19920024062
- Two-jet hover, NASA TM-102268: https://ntrs.nasa.gov/citations/19920024374
- Tandem-jet hover, NASA TM-102817: https://ntrs.nasa.gov/citations/19910014795
- Choked flow, NASA Glenn: https://www.grc.nasa.gov/WWW/k-12/airplane/mflchk.html
- Turbofan thrust, NASA Glenn: https://www.grc.nasa.gov/WWW/K-12/airplane/turbfan.html
- Magnetite powder in epoxy: https://arxiv.org/abs/2001.02336
- Magnetite in epoxy at X-band, Scientific Reports 2021: https://www.nature.com/articles/s41598-021-82590-w.pdf

## Free to read: added with the stealth and high-speed research (December 2026)
- Matula 1979: https://srd.nist.gov/jpcrdreprint/1.555614.pdf (tables pp. 1161, 1209)
- Desai 1984, aluminium: https://srd.nist.gov/jpcrdreprint/1.555725.pdf (Table 1, p. 1133)
- Aerospace alloys, Hust 1971: https://pmc.ncbi.nlm.nih.gov/articles/PMC6715987/ (Tables 6 to 9)
- Carbonyl iron, Gama and Rezende 2010: http://www.jatm.com.br/ojs/index.php/jatm/article/download/43/219 (Figs. 2 and 3 also hold 0, 30, 35, 40, 45, 55 and 65% iron)
- Carbon fibre, Galehdar 2011: https://www.jpier.org/ac_api/download.php?id=11031512
- Cardboard, Linge 2024: https://doi.org/10.3390/electronics13132499 (Table 2, p. 7)
- Flute sizes, Snap-on CS19: https://www.snapon.com/Snap-on-Files/Suppliers/Packaging-and-Labeling-Guidelines/StandardforCorrugatedBoxConstruction.pdf
- Take-up of fluting, FEFCO: https://www.fefco.org/lca/dscription-of-production-system/corrugated-board-production
- Toray radome guide: https://www.toraytac.com/media/2f1ed017-889b-45e9-aadb-9d107078fe88/HNcupw/TAC/Documents/Selector%20Guides/Toray_Radome-Antenna-Systems_Advanced-Composite-Materials_Selector-Guide.pdf
- Hexcel HRH-10: https://www.hexcel.com/wp-content/uploads/2025/12/HexWeb_HRH10_DataSheet_eu1.pdf
- Carbon nanotubes in epoxy: https://www.scirp.org/pdf/OJCM_2013041216500860.pdf
- Silicon carbide fibre composites: https://assets-eu.researchsquare.com/files/rs-27933/v1/1f40f6c9-b1f0-4e38-afbc-2d642b0a8032.pdf
- Carbon-based absorbers, review: https://pmc.ncbi.nlm.nih.gov/articles/PMC10646258/ (not read in full)
- S-shaped inlet echo, Chung and Tuan 2021: https://doi.org/10.2528/pierb21060803
- Pyramid and wedge absorbers, DeWitt and Burnside 1986: https://ntrs.nasa.gov/citations/19870018440 (238 scanned pages, permittivity pp. 45-53)
- 3D-printed iron-filled pyramids, Zheng and Wang 2022: https://www.mdpi.com/2073-4360/14/22/4960
- Submarine echo tests, with tile data, Tyagi 2026 preprint: https://arxiv.org/abs/2611.25977 (Tables 3, 5 and 8)
- Millimetre-wave pyramids with height 3 times the base: https://arxiv.org/abs/2607.14198 (not read)
- ONERA M6 wing, NASA: https://www.grc.nasa.gov/www/wind/valid/m6wing/m6wing.html (Mach 0.70 to 0.92; data from AGARD AR-138)
- FluidX3D, lattice Boltzmann on graphics cards: https://github.com/ProjectPhysX/FluidX3D (Mach 0.3 at most; non-commercial license)
- Canopy film patents: US 7,618,580; US 9,085,349; US 9,309,589; US 10,780,972. Absorber in laminates: US 7,834,799

## Free to read: airflow accuracy, flight control and ranges (December 2026)
- NACA 0012, how to run it and what seven programs give: https://tmbwg.github.io/turbmodels/naca0012_val.html and https://tmbwg.github.io/turbmodels/naca0012_val_sa.html (boundary 500 chords away; programs within 1% in lift and 4% in drag)
- McCroskey 1987, how far NACA 0012 measurements can be trusted, NASA TM-100019: https://ntrs.nasa.gov/citations/19880002254 (text layer is poor; read the page images)
- Dadone and Grossman, curved walls: abstract at https://ntrs.nasa.gov/citations/19930061031. The paper itself was not read
- Berger and Aftosmis 2012, friction on cut cells: https://ntrs.nasa.gov/citations/20120006658
- Fidkowski 2022, mfoil, an open rewrite of XFOIL: https://websites.umich.edu/~kfid/codes/mfoil/mfoil.pdf
- Olson 2015, quick estimates with flaps: https://ntrs.nasa.gov/citations/20150006019
- NACA report 661, NACA 23012 with plain and split flaps: https://ntrs.nasa.gov/citations/19930091736 (title checked, values not read)
- Scalera 1999, sharing control on the F-15 ACTIVE, thesis: https://vtechworks.lib.vt.edu/items/343bf926-8207-45bd-ad8a-b2c3a4493224 (abstract read)
- Cook and Gregory 2021, control of aircraft that take off vertically: https://ntrs.nasa.gov/citations/20210000418 (introduction read)
- Hunt, Wray and Moin 1988, finding vortices: report CTR-S88, p. 193. Seen as a citation only
- RUSI 2019, Modern Russian and Chinese Integrated Air Defence Systems: https://static.rusi.org/20191118_iads_bronk_web_final.pdf (short about 15 km, medium about 75 km, long up to 400 km)
- S-300: radar range 300 km and missile range 5 to 150 km at https://www.rferl.org/a/s-300/32185086.html; missile ranges by type at https://missilethreat.csis.org/defsys/s-300/
- Passive receivers: VERA-NG 400 to 450 km and Kolchuga 450 to 600 km, limited by the horizon. Makers' claims, seen as search extracts. Both find aircraft by the aircraft's own signals, not by echoes

## Free to read: heat and strength of materials, friction (December 2026)
- Inconel 718: Special Metals bulletin SMC-045. Hastelloy X: Haynes International brochure. Both give values by temperature
- NIST cryogenic material fits (aluminium, titanium, G-10, nylon, PVC, copper, PTFE), up to 300 K: https://trc.nist.gov/cryogenics/materials/materialproperties.htm
- Resistivity of aluminium by temperature, Desai 1984: https://srd.nist.gov/JPCRD/jpcrd260.pdf. Copper and gold, Matula 1979: https://srd.nist.gov/JPCRD/jpcrd155.pdf
- Densities of the elements, NIST: https://physics.nist.gov/PhysRefData/XrayMassCoef/tab1.html
- Titanium 5Al-2.5Sn, NASA TN D-4444: https://ntrs.nasa.gov/citations/19680013415
- Hot alumina at radar frequencies, NASA Glenn: https://ntrs.nasa.gov/citations/20070010441 (abstract read)
- Friction of smooth and rough plates, Jaffer: https://arxiv.org/abs/1810.05743
- Roughness at Mach 1.6 to 2.9, Czarnecki 1958, NACA TN 4299: https://ntrs.nasa.gov/citations/19930085196. Turbulent friction formulas against measurements, NASA TN D-5089: https://ntrs.nasa.gov/citations/19690019766
- Paint and metal finishes: Missile DATCOM manual, AFRL-RB-WP-TR-2009-3015, copy at https://www.scribd.com/document/47016651/MissileDATCOM-Rel-08 (seen through a search result)

## Free to read: weather, glue, wood and roughness (December 2026)
- Fog and cloud, ITU-R P.840-9: https://www.itu.int/dms_pubrec/itu-r/rec/p/R-REC-P.840-9-202308-I!!PDF-E.pdf (eqs. 2 to 10, fog on p. 2)
- Water in clouds: https://en.wikipedia.org/wiki/Liquid_water_content
- Fog and cloud shorten the range of laser weapons, CRS report R46925: https://sgp.fas.org/crs/weapons/R46925.pdf
- Roughness with peaks and pits, Flack 2020, accepted copy: https://oist.repo.nii.ac.jp/record/1571/files/Flack%20Schultz%20Barros%20FTaC%20Accepted.pdf
- Roughness of everyday surfaces: https://en.wikipedia.org/wiki/Friction_loss and https://www.engineeringtoolbox.com/surface-roughness-ventilation-ducts-d_209.html. Sandpaper grain sizes: https://www.fine-tools.com/G10019.html
- Epoxy film FM 209-1M, NASA TP-20210017738: https://ntrs.nasa.gov/api/citations/20210017738/downloads/NASA_TP_20210017738_Corrected.pdf (Table 3, p. 21)
- Epoxy Supreme 10HT, sponsored article by Master Bond: https://spectrum.ieee.org/high-strength-nasa-low-outgassing-approved-epoxy
- Carbonyl iron mixtures and the logarithmic law, Semenenko 2021: https://ore.exeter.ac.uk/repository/handle/10871/127849
- Stycast 2850FT, bare and with steel powder, Wollack and others: https://lhea.gsfc.nasa.gov/archive/arcade/pubs/arc2_steelcast_2008.pdf (Table 1, caption of Fig. 3)
- Cardboard drones: https://www.tomshardware.com/tech-industry/japan-is-deploying-ultra-cheap-cardboard-drones-built-for-swarm-warfare-and-expendable-combat-missions-usd2-000-expendable-combat-drones-cost-less-than-some-gaming-pcs (AirKamuy 150), https://corvouas.com.au/wp-content/uploads/CORVO-PPDS-web-version-23082023-compressed.pdf and https://en.wikipedia.org/wiki/Sypaq_Corvo_Precision_Payload_Delivery_System (Corvo)
- Radar echo of small drones by material, Semkin 2020: https://research.aalto.fi/files/42188619/Semkin_Analyzing_Radar_IEEEAccess.pdf (26 to 40 GHz, plastic and foam harder to see than carbon fibre)
- Silicone DOWSIL 93-076: https://www.farnell.com/datasheets/2936570.pdf (p. 2)
- Wood Handbook, chapter 4: https://research.fs.usda.gov/download/treesearch/62243.pdf, chapter 5: https://research.fs.usda.gov/download/treesearch/62244.pdf
- Stiffness of common solids: https://www.engineeringtoolbox.com/young-modulus-d_417.html

## Free to read: range ground, wind and weather (December 2026)
- Hill speed-up, Taylor and Lee 1984, "Simple guidelines for estimating wind speed variations due to small scale topographic features", Climatological Bulletin 18(2), 3-32: https://www.cmosarchives.ca/CB/cb1802.pdf (scan with a text layer; eq. 10 on article p. 8: dS_max = 2h/L ridges and valleys, 0.8h/L escarpments, 1.6h/L axisymmetric hills, for h/L up to about 0.5, dS above 1.2 unlikely; L defined on p. 6 as the upwind distance from the top to where the height is h/2; eq. 14 on p. 20: dS(dz) = dS(0) exp(-A dz/L), A = 3 for 2D, 4 for 3D, 2.5 for escarpments)
- Roughness lengths by terrain, WMO-No. 8 p. I.5-13 (Davenport classes revised by Wieringa), as quoted in https://en.wikipedia.org/wiki/Roughness_length (WMO page itself not opened); z0 about a tenth of obstacle height, Counehan 1971, Atmospheric Environment 5(8) 637-642, doi 10.1016/0004-6981(71)90120-X
- Open-Meteo forecast and historical APIs: https://open-meteo.com/en/docs and https://open-meteo.com/en/docs/historical-weather-api; terms https://open-meteo.com/en/terms (free under 10,000 calls a day, non-commercial, CC BY 4.0)
- ESA WorldCover 2021 v200 tiles: https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_N36W123_Map.tif (3 by 3 degrees, named by the south-west corner)

## Access notes
- Refused automatic downloads in December 2026: DTIC, Toray data sheets, Curbell, and copies of MIL-HDBK-5. NIST Monograph 177 timed out, and so did the whole Wood Handbook, whose single chapters work. 3M's AF 163-2 data sheet and rexolite.com also failed. Open them in a browser.
- masterbond.com, 3M data sheets, specialchem and the BBC visual stories (bbc.co.uk/news/resources): refused automatic reading. Open in a browser.
- af.mil, nationalmuseum.af.mil, migflug.com, globalsecurity.org: block scripted reading with error 403.
- corning.com: blocks scripted downloads.
- DTIC (apps.dtic.mil): blocks scripted downloads with error 403. Open in a browser.
- Crossref (api.crossref.org/works/DOI): free check that a DOI matches its paper. Use it for every new citation.
- IEEE, Springer, Wiley, AIP, JASA: mostly paywalled. Try arXiv, NTRS, DTIC or the author's page.
- Open RCS paper: paywalled. The code is at https://github.com/comp-ime-eb-br/open-rcs
- Mitzner 1974 (AD0918861): cover limits distribution to US government agencies. Use Shore and Yaghjian 1988 or Knott 1985 instead.

## Already searched without success (December 2026)
- A measured radar echo of a cardboard or foam-board drone. Articles say cardboard is nearly transparent, and cite no study.
- Radar values of Supreme 10HT or DOWSIL 93-076.
- One military standard for response range against detection range. Figures are given for each system.
- A 2026 study of corrugated cardboard as a radar absorber or reflector. Closest: a review of carbon-filled absorbing coatings, not cardboard (https://www.frontiersin.org/journals/materials/articles/10.3389/fmats.2026.1997216/full), and a 60 GHz paper that only mentions cardboard boxes (https://arxiv.org/html/2605.31267v1). Our own estimate is in PROGRAM_NOTES.md.
- Grain size or roughness of pumice. ISO 6344 grain sizes on Wikipedia.
- Heat and strength of Rexolite, tiles, PVB, silicon carbide fibre composites, nanotube epoxy, black iron oxide in epoxy, and tile rubber.
- Expansion and stiffness of IM7/977-3 laminate, yield of aluminium 7039 in a primary source.
- Plain-flap measurements on a NACA 0012. NACA report 661 covers the 23012, and TN 3797 the 0006.
- Why the 65 degree delta wing of TM-4645 shows a small force at 0 degrees. Next: the final report of the Second Vortex Flow Experiment (VFE-2).
- Hickory permittivity at microwave frequencies. Next: full text of James 1975 and Torgovnikov 1993.
- Loss tangent of PVB interlayer. Next: the University of Michigan thesis on windshields at 1-35 GHz, https://deepblue.lib.umich.edu/handle/2027.42/194383
- Permittivity of silicon carbide and boron carbide armour ceramics. NIST TN 1520 Table 3 lists ceramics but gives no permittivity.
- A standard size for a repeating absorber or anechoic tile. Only test-panel sizes turned up: at least 6 wavelengths on a side in US 5,039,949 (https://patents.google.com/patent/US5039949A/en). IEEE 1128 is inactive and was not read.
- Balsa permittivity from a primary source. RF Cafe lists 1.22 at 3 GHz with no source, so it was not used.
- Papier-mache, any property.
- Infrared emissivity spectra for paper, cardboard or solid wood.
- Published detection ranges for low-frequency active sonar.
- Antenna gains for ARSR-4 or FPS-117.
- Sizes of Alberich sonar tiles. Yang et al. 2024 has them and is open, but https://doi.org/10.24425/aoa.2024.148777 checks for a browser. Ivansson 2006 is paywalled. One review gives early German tiles with holes of 2-5 mm, seen only as a search extract.
- Official radar echoes of stealth aircraft.
- Depth and airflow loss of the F-117 intake grid. One secondary source gives opening and spacing: https://baike.baidu.com/en/item/F-117A%20Attack%20Aircraft/1436737. Press: https://www.airandspaceforces.com/article/the-f-117-and-the-future-of-stealth
- Resistance per square of gold or indium tin oxide canopy films. Patents name the films only. Laboratory gold films on glass were found and entered (data/materials/films.csv). A paper on sputtered gold from 5 to 90 nm, Siegel et al. 2011 (https://doi.org/10.1186/1556-276X-6-96), gives resistance against sputtering time in its Figure 3 only. Films on plastic in display papers run from 208 to over 500 ohms per square.
- Microwave permittivity of double-wall corrugated board, and of any cardboard near 10 GHz.
- Loss of aramid honeycomb, plain or carbon-coated.
- Approach speeds of the B-21, J-20 and Su-57, and an official one for the F-117.
- Silicon carbide powder in epoxy at 10 GHz.
- One table with compression speed, shear speed and density together, to fill the sound data. Evident (Olympus) lists compression speeds only: https://ims.evidentscientific.com/en/learn/ndt-tutorials/thickness-gauge/appendices-velocities. It blocks scripted downloads.
- Ground clutter by terrain: Billingsley and Larrabee 1991 not found open. Lead: Billingsley 2002, MIT LL TR-958, https://apps.dtic.mil/sti/pdfs/ADA410042.pdf (not yet opened). TR-786 (1993) found only as a citation.
- Seabed backscatter by sediment: Chotiros 2006 paywalled. Lead: APL-UW TR 9407 (1994), section 4, https://apps.dtic.mil/sti/pdfs/ADB199453.pdf (not yet opened).
- NEXRAD details: NOAA's PDF failed to download. Reported 650-750 kW peak, 8.54 m dish; not confirmed.
