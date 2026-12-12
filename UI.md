# User interface: unfinished parts

Only controls and views that do not exist yet. Each belongs to an unfinished feature in [ROADMAP.md](ROADMAP.md). When one is built, remove it from here.

## Rules for new controls

1. **One home per feature.** A setting can be changed in one place only. Other tabs may show its value.
2. **Tools that cannot be used together are not shown together.**
3. **Only what applies is shown.** Sonar settings appear only when the range has water.
4. **Nothing is guessed silently.** Missing data, assumptions and approximate methods are labelled where they are used.
5. **No placeholders.** A control appears only once it works.
6. **Colour is never the only clue.** Every state also has a pattern or a word.

## Test Range tab

| Place | To add |
|---|---|
| Site | Type of seabed and ground, for their echoes |
| Site | Ground-type lasso: draw a shape, pick grass, forest, rock, sand, town, water ...; trees and rocks drawn in (ROADMAP §15) |
| Site | River tool: draw a path, set width and depth below its lowest point (ROADMAP §15) |
| Site | "Get the weather here" button, with now, forecast hour or past date; says the coordinates are sent out (ROADMAP §15) |
| Site | Wind speed and direction, and a wind and air-temperature layer drawn over the ground (ROADMAP §15) |
| Objects, object | Spinning parts, such as rotor blades |
| Objects, object | Connected line and spline paths with editable handles, per-segment speed/altitude modes, and tangent continuation |
| Objects, object | Default heading, altitude and velocity when no path is drawn |
| 3D view | Sensor models on their bases, buoys and boats |
| 3D view | Flown path coloured by echo, with the values under the pointer |
| Simulate | Time-of-flight timeline with a handle and markers. It replaces the present slider and strips |

## Model tab

| Place | To add |
|---|---|
| Layers, Details | Moisture and grain direction |
| Layers, Details | Share of powder in an absorber, within the measured range |
| Manipulate, covered intake | Coating on the grid bars |

## Radar Test tab

| Place | To add |
|---|---|
| Radar Test | Chamber map with phase, on more than one level, and the power that passes into the model followed inside |

## Wind Tunnel tab

| Place | To add |
|---|---|
| Air | Turbulence of the tunnel |
| Shown on the model | One choice for the colours: pressure, lift, forward force and drag, or turbulence |
| Shown on the model | Vortices, in the detailed method |
| Shown on the model | Curve of lift along the span |
