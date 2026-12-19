# Live measurements: what it would take

How measured signals could come into the program and be compared with what it calculates. Nothing here is built yet; this is the plan and its limits.

## Never put a transmitter into a computer

A computer's sound card, USB port or SDR input survives a few milliwatts at most; many SDR receivers are damaged above about +10 dBm (10 mW) at the antenna socket, and some well below. A 5 W hand-held is +37 dBm, a 100 W radio +50 dBm: 1,000 to 100,000 times too much. Even a receiver near a transmitting antenna can be overloaded.

To measure your own transmitter, the power must first go into a **dummy load** or an antenna, and only a small, known sample may go to the measuring gear, through **directional couplers and attenuators rated for the full power**. Check the ratings of every part, and keep the attenuation in place before the transmitter is keyed. The program will ask before anything it controls makes a radio transmit (ROADMAP.md, section 9).

## What hardware does what

| Measurement | Gear | Typical interface | Notes |
|---|---|---|---|
| SWR and impedance against frequency | Vector network analyser (NanoVNA, LiteVNA, or a lab VNA) | Touchstone file (`.s1p`), or USB serial | Measure at the feed point, or calibrate at the end of the line. The program already reads `.s1p` (`touchstone.py`). Most direct comparison with the Smith chart |
| Field strength at a place (walking round the antenna) | Calibrated field strength meter, or an SDR with a known antenna factor | CSV of place, height and reading | The antenna factor and cable loss of the receiving antenna must be known to turn a reading into V/m |
| Relative pattern on a range | SDR receiver (RTL-SDR, Airspy, SDRplay, HackRF in receive) with a fixed receiving antenna; the antenna under test turned | IQ or power samples by angle | Only relative dB unless calibrated. Needs a rotator angle at each sample |
| Power and SWR in the line | Directional wattmeter or coupler with a power sensor | Readings by hand, or USB | Thermal sensors give true average power; diode sensors need care with modulation |
| Exposure check | Broadband isotropic field probe (E and H) with a current calibration | Readings by hand | The meter's own uncertainty, often ±2 dB or more, must be added to the margin. Near the antenna, measure E and H separately (they are not in step) |

Every instrument's calibration date and uncertainty belong in the report's "Measured on the real antenna" table.

## Limits to state with every comparison

- **Calibration:** an uncalibrated SDR gives relative dB only. Gain changes with frequency, temperature and its own gain setting.
- **Isolation:** a receiver near the transmitter hears it through its case and cables, not only through its antenna. Shielded cables, ferrite chokes and distance are needed.
- **Reflections:** walls, the ground, people and cars change field readings by many dB; the lab's model includes only the walls drawn.
- **Near field:** within the reactive near field (shown in the lab's clouds) a probe disturbs what it measures.

## How data would come in (the pipeline)

1. **Read:** `.s1p` from a VNA (done); CSV of field readings with columns place x, y, z (m), frequency (Hz), reading, unit (V/m, dBµV/m, dBm), instrument; CSV pattern (elevation, azimuth, gain) (done, `results.pattern_csv`).
2. **Convert to one unit:** dBm into V/m with the antenna factor and cable loss the user gives; relative patterns normalised to their peak.
3. **Match in space and frequency:** each reading is compared with the calculation at the same place, height and frequency (interpolated from the lab's or the map's grid).
4. **Show the difference:** measured minus calculated in dB, on the Smith chart, the pattern cuts and the map, with the instrument's uncertainty band, and a list of the biggest disagreements.
5. **Keep it:** readings go into the project and the report, as typed or as read, never changed by the program.

## Order of work

1. Smith chart and SWR overlay of a measured `.s1p` in Antenna design.
2. Field readings CSV on the map and in the lab, with the difference coloured.
3. Live NanoVNA over USB serial (its command set is documented by its makers; check the licence of any library used).
4. SDR pattern measurement with a rotator, through SoapySDR (Boost licence) only after the safety prompts above are built.
