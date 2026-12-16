# User guide

**File > Open the example** loads a 10 m Yagi, a lab with a concrete wall, and a station, so every tab has something to show.

Lengths take units and formulas: `5 m`, `16 ft`, `102.5 in`, `wavelength / 4`, `0.95 * half1`. Ctrl+Z undoes any change. The buttons at the top right change units and colours. In every 3D picture: right drag turns, middle drag moves, the wheel zooms.

## Antenna design

Choose an antenna with **New**. It sizes itself for the frequency or band you pick. Change any size and the result follows.

- **Tuning**: choose what may change, then **Make it resonate** or **Lowest SWR**.
- **Edit every wire** turns a template into your own wires, feed points, coils, capacitors, traps and lines.
- **⋯** imports and exports NEC files and saves the pattern.
- **Ground**: free space, perfect ground, or real ground at a height.

## CAD

**New sketch**, then draw with the tools above the drawing. Choose points and lines to see the rules that fit them: length, angle, parallel, equal and so on. Type a new value on the right to change a dimension. Green means nothing is left free to move.

- **Make a new antenna from it** turns every line into a wire. Set the feed point, and lines between wires, in Antenna design under **Edit every wire**.
- **Add a step** makes solids: extrude, revolve, tube, hole, round, rows and rings. Save them as STEP or STL.

## Antenna Lab

Put one or more antennas in the room, **Draw a wall**, and choose what it is made of. **Add...** has rooms, boxes and cages.

- The electric field, magnetic field, power flow and the effect of waves meeting each have a switch and a solidness slider.
- Click to put a probe. It shows both fields, power flow, and the share of the US exposure limit.
- Each antenna has its own power and phase. Antennas on the same frequency add as waves; otherwise their powers add.
- Walls do not change the antenna's own tuning here. **Solve the cage wire by wire** does include that, for wire cages.

## Coverage Map

Type a place and **Fetch the land**, set the station, then **Work out the coverage**. Click the map to check one path: it shows the hills between, the power needed and the lowest height that works. Add places that must be reached, then **Find the best place**.

Waves returned by the sky are not included. Below 30 MHz treat the map as a rough guide to the ground wave.

## Wind Load

Choose a wind, gusts and ice. Colours show how close each tube is to bending for good. Set the tube thickness to what you will buy: it matters most.

## Station

Drag the parts, click one to change it, and use **Join to...** to wire it. The right side shows the power that reaches the antenna, fuse and supply currents, and tuner settings. The parts list opens a supplier's own search page; it reads no prices.

## Band conditions

**Fetch the sun's data now** gets today's values from NOAA. The table shows which HF bands are likely to be open, hour by hour. It is a rule of thumb, not a forecast.

## How far to trust it

| Part | Method | Good for |
|---|---|---|
| Antennas | Wires, method of moments (nec2++) | Wires and tubes. Not patches, dishes, or plastic close to the wire |
| Walls | Layered flat walls, one bounce, edges counted | Walls farther than about a wavelength from the antenna; nearer ones are marked |
| Map | Free space, ITU-R P.526 diffraction, ground reflection, rain, air | VHF and up |
| Wind | Drag coefficient 1.2 on round bars, steady wind | Planning, not an engineer's approval |
| Rules | US rules, read on 2026-12-16 | Finding the rule. Read it before relying on it |
