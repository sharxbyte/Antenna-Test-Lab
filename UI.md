# User interface: unfinished parts

Only controls and views that do not exist yet. Each belongs to an unfinished feature in [ROADMAP.md](ROADMAP.md). When one is built, remove it from here.

## Rules for new controls

1. **One home per feature.** A setting can be changed in one place only. Other tabs may show its value.
2. **Tools that cannot be used together are not shown together.**
3. **Only what applies is shown.** Rotator settings appear only when the antenna can turn.
4. **Nothing is guessed silently.** Missing data, assumptions and approximate methods are labelled where they are used.
5. **No placeholders.** A control appears only once it works.
6. **Colour is never the only clue.** Every state also has a pattern or a word.
7. **Panels grow before they scroll.** A panel limited in size grows into empty space instead of scrolling or being cut off; a panel with nothing in it takes no room. Dividers can be dragged wherever possible, and remember their place.
8. **Units are the user's choice.** Feet or metres, mph or m/s, W or dBm, set once for the whole program.

## All tabs

| Place | To add |
|---|---|
| Top bar | Station, band, frequency and power in use |

## Antenna design (from the Model tab)

| Place | To add |
|---|---|
| Parameters | Named values and formulas |
| Sketch | Drawing, constraints and dimensions |
| History | Features to edit, reorder, switch off and rebuild |
| Import | Units, which parts conduct, and the feed |
| New | Antenna templates, sized for the chosen frequency |
| Wires | Wire and tube editor: ends, diameter, material, insulation |
| Wires | Feed points, loads, traps and baluns |
| Matching | Matching network and Smith chart |
| Layers, Details | Mesh, foil and perforated sheet: wire or hole size, spacing, bonding |

## Antenna Pattern (from the Radar Profile tab)

| Place | To add |
|---|---|
| View | 3D gain, and azimuth and elevation cuts |
| Plots | SWR, impedance and gain against frequency, with band edges |
| Compare | Several antennas, heights or frequencies together |

## Antenna Lab (from the Small Scale Range tab)

| Place | To add |
|---|---|
| Walls | Draw, move, turn, copy and delete walls; height, thickness and layers |
| Walls | Doors, windows, gaps, and room and enclosure presets |
| Shielding | Cage round the antenna or the receiver |
| Probes | Signal with and without the walls |
| Fields | Electric, magnetic and power flow: a switch, an opacity and a scale for each |
| Fields | Phase, animation, level and method |
| Sources | Power, phase, delay, frequency and on/off for each source |
| Interference | Where waves reinforce and cancel |

## Coverage Map (from the Large Test Range tab)

| Place | To add |
|---|---|
| Objects | Stations, with radio, feed line, antenna, height and heading |
| Link | Terrain profile, Fresnel zone and margin both ways |
| Coverage | Signal, margin, best station and overlap |
| Find | Required power, required height and best placement |

## Wind Load (from the Wind Tunnel tab)

| Place | To add |
|---|---|
| Wind | Speed in the chosen unit, Beaufort and hurricane presets, gusts, direction and ice |
| Results | Force, rotator torque, mast bending, guy tension and wind speed at failure |
| Shown on the model | Load on each member, and the bent shape |

## Station (new)

| Place | To add |
|---|---|
| Wiring | Blocks and connections, with ratings and warnings |
| Tuning | Matching parts, coils, traps and standard values |
| Parts | Parts list, export and supplier lookup |

## Band conditions (new)

| Place | To add |
|---|---|
| Now | Solar flux, K index, storm scales and what they mean for each band |
| Windows | When each band opens and closes, by hour, month and year |
