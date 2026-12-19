# Pages the assistant could not open (2026-12-16)

Each was tried once. Please open them in a browser and save them where shown.

| Page | Failed with | Needed for | Save as |
|---|---|---|---|
| https://www.fcc.gov/sites/default/files/fcctable.pdf | 403 | Frequency allocations, 3 kHz to 275 GHz | `sources/fcctable.pdf` |
| https://www.fcc.gov/general/oet-bulletins-line | 403 | OET Bulletin 65 and Supplement B: how exposure is evaluated | `sources/oet65.pdf`, `sources/oet65b.pdf` |
| https://www.marines.mil/Portals/1/MCRP%203-40.3C%20With%20Erratum%20z.pdf | 403 | Antenna Handbook: field-built antennas | `sources/mcrp_3-40.3C.pdf` |
| https://www.mouser.com/apiterms/ | timed out | What the Mouser API may be used for | `sources/mouser_api_terms.pdf` |
| https://docs.openems.de/python/install.html | 404 | Windows installation of openEMS for Python | not needed if the release zip explains it |

The eCFR service also refused (503) the larger parts of Title 47; the GovInfo bulk file replaced them.

## QRZ.com XML specification (2026-12-19)

| Page | Failed with | Needed for | Save as |
|---|---|---|---|
| https://www.qrz.com/page/current_spec.html | 403 | Check `antennalab/qrz.py` (address version 1.3.3, parameters, Session fields, error texts) against QRZ's own specification; it was written from the pyhamtools client instead | `docs/sources/qrz_xml_spec.html` (keep local if QRZ's terms say so) |
| https://www.qrz.com/XML/current_spec.html | 403 | Same, older address | as above |

## Directory links (2026-12-19)

Checked once each with an automated request. These refused it; they are in `data/help/directory.csv` and only need a look in a browser to confirm the link still goes to the right page.

| Page | Failed with | Needed for | Save as |
|---|---|---|---|
| https://wireless2.fcc.gov/UlsApp/UlsSearch/searchLicense.jsp | 403 | Directory entry: FCC ULS licence search | nothing to save; fix the link in `directory.csv` if it moved |
| https://www.fcc.gov/general/radio-frequency-safety-0 | 403 | Directory entry: FCC RF safety | as above |
| https://www.wsprnet.org/ | 403 | Directory entry: WSPRnet | as above |
| https://web.archive.org/web/2007/http://www.cebik.com/ | 403 | Directory entry: W4RNL articles at the Internet Archive | as above |
| https://www.w8ji.com/ | 403 | Directory entry: W8JI | as above |
| https://rx.kiwisdr.com/ | timed out | KiwiSDR public receiver map: left out of the directory until it answers | add a row to `directory.csv` if it works |

