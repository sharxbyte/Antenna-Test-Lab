# User interface: unfinished parts

Only controls and views that do not exist yet. Each belongs to an unfinished feature in [ROADMAP.md](ROADMAP.md). When one is built, remove it from here.

## Rules for new controls

1. **One home per feature.** A setting can be changed in one place only. Other tabs may show its value.
2. **Tools that cannot be used together are not shown together.**
3. **Only what applies is shown.** Sonar settings appear only when the range has water.
4. **Nothing is guessed silently.** Missing data, assumptions and approximate methods are labelled where they are used.
5. **No placeholders.** A control appears only once it works.
6. **Colour is never the only clue.** Every state also has a pattern or a word.
7. **Panels grow before they scroll.** A panel limited in size grows into empty space instead of scrolling or being cut off; a panel with nothing in it takes no room. Dividers can be dragged wherever possible, and remember their place.

## Test Range tab

| Place | To add |
|---|---|
| Site | Type of seabed and ground, for their echoes |
| Objects, object | Spinning parts, such as rotor blades |
| Objects, object | Default heading, altitude and velocity when no path is drawn |
| Objects, aircraft | Targets to strike, in order: pick on the map or from a list, reorder, remove; numbered on the map |
| Objects, aircraft | Side (the user's or the defenders'), air-to-air missile and number carried |
| Objects, aircraft | Legs changed or added to reach the targets, shown apart from the drawn route |
| Simulate, map | Falling aircraft and a named marker at each crash site |
| Simulate | Mission result for each aircraft and for the group: success, draw or not a success; outcome of each aircraft and each target; a separate colour, symbol and wording for every state |
| Simulate, timeline | Markers for shot fired, hit, crashed, escaped and target struck |

## Model tab

| Place | To add |
|---|---|
| Layers, Details | Moisture and grain direction |
| Layers, Details | Share of powder in an absorber, within the measured range |
| Manipulate, covered intake | Coating on the grid bars |

## Small Scale Range tab

| Place | To add |
|---|---|
| Small Scale Range | Chamber map with phase, on more than one level, and the power that passes into the model followed inside |

## Wind Tunnel tab

| Place | To add |
|---|---|
| Air | Turbulence of the tunnel |
| Shown on the model | One choice for the colours: pressure, lift, forward force and drag, or turbulence |
| Shown on the model | Vortices, in the detailed method |
| Shown on the model | Curve of lift along the span |
