# Pages to open by hand

Pages the program's work needs that could not be read automatically (paywall, identity check, or a value that conflicts between sources). Open each one, find what is listed, and save it where it says.

| Page | What is needed from it | Save to | Why it failed |
|---|---|---|---|
| Sadot and Kopeika 1992, "Forecasting optical turbulence strength on the basis of macroscale meteorology and aerosols", Optical Engineering 31(2), doi [10.1117/12.56059](https://doi.org/10.1117/12.56059) | The full macro-meteorological Cn² equation with every coefficient (in particular the wind-speed cubed term: Jellen et al. 2021 print −8.5×10⁻¹⁵, which makes Cn² negative at 5 m/s; −8.5×10⁻¹⁷ would not), the table of temporal hour weights W, its validity (day only?, height 2 m?) and the page of each | `sources/` (PDF), then the values with page numbers into a new `data/weather/optical_turbulence.csv` | Paywalled at SPIE. Secondary copy read: Jellen, Oakley, Nelson, Burkhardt, Brownell 2021, Applied Optics, doi 10.1364/AO.416680, eq. (11) on p. 4 (USNA accepted manuscript) |
| Laser absorption by water vapour at the defence lasers' wavelengths (1.06 µm and others): HITRAN line data ([hitran.org](https://hitran.org), free account) or a published table of absorption against humidity | Absorption coefficient against water-vapour density at each laser wavelength in `data/defence/systems.csv`, with table and page | `data/weather/laser_absorption.csv` | Needs an account, and the lasers' wavelengths are not all published |
