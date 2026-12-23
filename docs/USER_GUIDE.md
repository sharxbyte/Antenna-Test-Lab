# User guide

**File > Open the example** loads a 10 m Yagi, a lab with a concrete wall, and a station, so every tab has something to show.

At the first start the program shows what its results are and are not: read it and accept it to go on. **Help** holds it again, a **Directory** of useful radio sites, **Station settings** (your callsign, time zone and QRZ.com login, kept between sessions) and a joke chicken calculator that is clearly not engineering.

Lengths take units and formulas: `5 m`, `16 ft`, `102.5 in`, `8' 9"`, `105 inches`, `wavelength / 4`, `0.95 * len1`. A bare number takes the unit the box showed: typing `110` over `102.5 in` gives `110 in`. A value that cannot be used turns its box red, the status line at the bottom says why, and the old value stays. Ctrl+Z undoes any change. The buttons at the top right change units and colours. In every 3D picture: right drag turns, middle drag moves, the wheel zooms.

## Antenna design

Choose an antenna with **New**. It sizes itself for the frequency or band you pick. Change any size and the result follows.

- **Tuning**: choose what may change, then **Make it resonate** or **Lowest SWR**.
- **Elements on the boom** (Yagis and the log-periodic): every element stays centred on the boom unless you move it. Choose an element, then **Slide along the boom**, or give it an angle. The first angle asks how: **Turn the whole wire** turns it about its centre (**Turned**: its left end forward; **Tipped**: its left end up; left as seen looking the way the beam points). **Both halves alike** splits it into a short centre piece on the boom, which keeps the feed and the phasing line, and two halves. Each half has its own length from the centre (empty: the half length in Sizes), sweep (+ forward) and droop (+ down). **Join into one straight wire** or **Straighten** puts it back. A split element of stepped tubes is an estimate: split but straight, it reads up to 4 % off the whole element.
- **Edit every wire** turns a template into your own wires, feed points, coils, capacitors, traps and lines. The sizes stay on the left, and every table cell that is a plain sum of them is written as one (`-len1 / 2`, `x2`, `s1: r1; s2: r2; : r3`), so changing a size still moves the wires. Cells that are not (angles, fitted curves) are numbers. **Pieces** is how many segments the solver cuts a wire into; empty lets it choose. A stepped tube's last step has no length (`: radius`), so it takes up the rest when the wire is made longer. Steps starting with `>` belong to half of a split element: they run from its start, after how far that start is from the centre.
- **⋯** imports and exports NEC files and saves the pattern.
- **Ground**: free space, perfect ground, or real ground at a height.
- **Assistant**: say what the antenna is for, and any of frequency, power, range, room and height allowed. **Suggest** solves each style that suits and lists gain, SWR, size and the ideal height, and the best height within your limit. **Make this** adds it, sized and tuned. Choose a style first to have only its sizes worked out.
- **Two driven dipoles, phased (W8JK type)** under Beams: set the phase between them. 180° close-spaced is two-way end-fire; about 135° at an eighth of a wave is one way.
- The **Smith chart** under the SWR plots shows the feed point over the swept band; kept results are dashed. **Lobe scale** stretches the pattern's differences so the way it points stands out. The small purple arrow labelled "Strongest direction" floats above and in front of the antenna, apart from every wire, and points the strongest way.
- Antenna design holds what radiates and carries the signal: elements, feed lines, matching. What holds it belongs in CAD.

## CAD

**New sketch**, then draw with the tools above the drawing. Choose points and lines to see the rules that fit them: length, angle, parallel, equal and so on. Type a new value on the right to change a dimension. Green means nothing is left free to move.

- **Make a new antenna from it** turns every line into a wire. Set the feed point, and lines between wires, in Antenna design under **Edit every wire**.
- **Add a step** makes solids: extrude, revolve, tube, sweep, loft, hole, round, bevel, hollow, mirror, rows and rings. Save them as STEP or STL.
- Tools: line, rectangle, circle, arc, polygon (sides under the sketch), slot, spline (right click or Enter ends it) and point.
- **New sketch on a face**, then click a flat face of the solid in the 3D picture. **Hollow it out** opens the faces you click the same way.
- **Parts**: each step works on one part. Give each a material (with hardware-store finds such as EMT, PVC pipe, driveway markers, copper pipe, tape measure, foil tape; their sizes are nominal, measure yours), a coating, how it is held, and whether it carries the antenna. Wind Load uses them.
- The chosen antenna is drawn as a faint **ghost** in its own place, so mounts keep clear of it.

## Antenna Lab

Put one or more antennas in the room, **Draw a wall**, and choose what it is made of. **Add...** has rooms, boxes and cages.

- The electric field, magnetic field, power flow and the effect of waves meeting each have a switch and a solidness slider.
- Click to put a probe. It shows both fields, power flow, and the share of the US exposure limit.
- Each antenna has its own power and phase. Antennas on the same frequency add as waves; otherwise their powers add.
- Walls do not change the antenna's own tuning here. **Solve the cage wire by wire** does include that, for wire cages.
- Wall types include house parts: siding, stucco, brick veneer, floors, ceilings and roofs, and fences.
- **Field clouds**: **Work out the clouds** draws the field all round the first antenna in its reactive near, intermediate and far regions, as power flowing out, E, H, or the power taken in when receiving. The side panel gives each region's distance and strongest field in V/m and dBµV/m. **Lobe scale** stretches the shapes. **Save for the map** writes an .antresult file.

## Coverage Map

Type a place and **Fetch the land**, set the station, then **Work out the coverage**. Click the map to check one path: it shows the hills between, the power needed and the lowest height that works. Add places that must be reached, then **Find the best place**.

- **Grid locator**: type a Maidenhead locator to move there; your station's square and callsign show under **Your station**.
- **QRZ.com lookup**: put your QRZ username and password in Help → Station settings and press **Test the login**. The password is kept in Windows' credential store (Credential Manager), or only until the program closes if you untick that; it never goes in a project file. Then **Look up** your callsign under **Your station**, or another station's callsign under **Other stations**, to put it at the place QRZ holds for it. A full record (place and grid) needs a QRZ XML subscription; without one QRZ sends less and the program shows QRZ's message. Only the callsign, grid and place are kept in the project, not the street address.
- **Use a saved pattern** takes an .antresult from the lab, or a measured pattern as CSV, in place of the solved one. **Save the coverage** writes one.
- **Place another station**, then **Work out the links both ways**: every pair, each way, with heights, ground and patterns.
- **Draw** fences, rebar block, walls, power lines (red), towers, water towers and buildings, or **Look up structures** from OpenStreetMap. They cost signal along every path through them.
- **Fox hunt**: click where each bearing was taken and type it; the best crossing shows as "Fox?".
- Below 30 MHz, **Show the skip zone and NVIS** draws where sky waves come down now, and says whether your antenna sends enough straight up.
- **Show where diffraction decides** shades places reached only by bending over hills. **World view** shows the whole Earth with stations, rings and bearings as great circles.

Waves returned by the sky are not in the coverage colours. Below 30 MHz treat the map as a rough guide to the ground wave.

## Wind Load

Choose a wind, gusts, and ice and snow (or a winter preset). Parts drawn in CAD with a material are checked too. Colours show how close each tube is to bending for good. Set the tube thickness to what you will buy: it matters most.

## Station

Drag the parts, click one to change it, and use **Join to...** to wire it. The right side shows the power that reaches the antenna, fuse and supply currents, and tuner settings. The parts list opens a supplier's own search page; it reads no prices.

## Band conditions

**Fetch the sun's data now** gets today's values from NOAA. The table shows which HF bands are likely to be open, hour by hour. It is a rule of thumb, not a forecast. Hours are in the time zone of Help → Station settings.

## Report

**File > Report** asks for your own measurements of the real antenna and the answers of a self-audit worksheet, and how you send (mode, time spent sending, margins for people with metal in the body or powered implants). It writes a page to print: sizes and cut list, match, pattern, the exposure distances for each group, your measurements and the worksheet. The worksheet is your own record: it is not a certificate, and the FCC neither issues nor approves it.

## How far to trust it

| Part | Method | Good for |
|---|---|---|
| Antennas | Wires, method of moments (nec2++) | Wires and tubes. Not patches, dishes, or plastic close to the wire |
| Walls | Layered flat walls, one bounce, edges counted | Walls farther than about a wavelength from the antenna; nearer ones are marked |
| Map | Free space, ITU-R P.526 diffraction, ground reflection, rain, air | VHF and up |
| Wind | Drag coefficient 1.2 on round bars, steady wind | Planning, not an engineer's approval |
| Rules | US rules, read on 2026-12-16 and 2026-12-19 | Finding the rule. Read it before relying on it |
| Exposure for implants | The public limit with the program's own extra margin | A cautious start for a talk with a doctor and the device maker, never a clearance |
| Sky waves | One layer at 300 km, secant law | Whether a band is open and where the skip zone is, roughly |
