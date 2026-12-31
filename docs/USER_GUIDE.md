# User guide

At start the program asks what to open, and loads nothing until you choose: **Last session** (what was open when it closed, map and all), **New project** (pick the first antenna and its band), **Open existing project**, or **Demo** (a 10 m Yagi, a 2 m ground plane, a lab with a concrete wall and a station, so every tab has something to show; also **File > Open the demo**).

**One antenna for every tab.** The antenna chosen in Antenna design is the one the CAD ghost, the Lab's first antenna, the Map's own station, Wind Load and Station use. Choosing another in any of those tabs chooses it everywhere. Antennas added in the Lab and other stations on the Map keep their own choice.

At the first start the program shows what its results are and are not: read it and accept it to go on. **Help** holds it again, a **Directory** of useful radio sites, **Station settings** (your callsign, time zone and QRZ.com login, kept between sessions) and a joke chicken calculator that is clearly not engineering.

Lengths take units and formulas: `5 m`, `16 ft`, `102.5 in`, `8' 9"`, `105 inches`, `wavelength / 4`, `0.95 * len1`. A bare number takes the unit the box showed: typing `110` over `102.5 in` gives `110 in`. A value that cannot be used turns its box red, the status line at the bottom says why, and the old value stays. Ctrl+Z undoes any change. The buttons at the top right change units and colours. In every 3D picture: right drag turns, middle drag moves, the wheel zooms.

## Antenna design

Choose an antenna with **New**. It sizes itself for the frequency or band you pick. Change any size and the result follows.

- **Tuning**: choose what may change, then **Make it resonate** or **Lowest SWR**.
- **Elements on the boom** (Yagis and the log-periodic): every element stays centred on the boom unless you move it. Choose an element, then **Slide along the boom**, or give it an angle. The first angle asks how: **Turn the whole wire** turns it about its centre (**Turned**: its left end forward; **Tipped**: its left end up; left as seen looking the way the beam points). **Both halves alike** splits it into a short centre piece on the boom, which keeps the feed and the phasing line, and two halves. Each half has its own length from the centre (empty: the half length in Sizes), sweep (+ forward) and droop (+ down). **Join into one straight wire** or **Straighten** puts it back. A split element of stepped tubes is an estimate: split but straight, it reads up to 4 % off the whole element.
- **Edit every wire** turns a template into your own wires, feed points, coils, capacitors, traps and lines. The sizes stay on the left, and every table cell that is a plain sum of them is written as one (`-len1 / 2`, `x2`, `s1: r1; s2: r2; : r3`), so changing a size still moves the wires. Cells that are not (angles, fitted curves) are numbers. **Pieces** is how many segments the solver cuts a wire into; empty lets it choose. A stepped tube's last step has no length (`: radius`), so it takes up the rest when the wire is made longer. Steps starting with `>` belong to half of a split element: they run from its start, after how far that start is from the centre.
- **Sizes follow the band** (on unless you switch it off): choosing another band or frequency scales the lengths written in inches, feet or metres by the wavelength, so a 10 m beam becomes a 20 m one of the same shape. Radii and tube thickness stay. Sizes written in wavelengths always follow. Then **Make it resonate** fine-tunes it.
- **Element lengths as one half**: type the length of one half, from the centre out, in any unit; the other half mirrors it. The size stays the whole length in formulas.
- **Wires in the picture**: click a wire to choose it (its table row is chosen too); click elsewhere to let go. With own wires, give a **Place along it** (or click there) and **Split here** for a connection point other wires can start from, **New wire from here**, **Insulator here** (a small series capacitance, as a gap or an egg insulator is), **Coil, capacitor or resistor here**, **Feed here**, or **Delete this wire**. A template's wire offers **Edit every wire** first.
- **Metal and insulation**: one metal for every wire (Zinc stands for galvanised steel such as EMT conduit), insulation by material from the list (polystyrene, PTFE, PVC, nylon...) and its thickness, and **Hardware-store tube for the radius** (EMT trade sizes, copper pipe), which sets the radius and the metal. In the wire table, **Insulation** and **Its thickness** give one wire its own sleeve. Drag the table's column edges to resize them; the widths are kept.
- **⋯** imports and exports NEC files, saves the pattern, exports a **PDF drawing** (top, side and front views with lengths and spacings, the sizes, a cut list with how many of each piece, and the projected performance: feed point, SWR, gain, front to back, SWR against frequency and the pattern cuts), exports the **CAD model** (STEP or STL with every tube a solid, or DXF centre lines, in millimetres), and opens **Design a coil or balun**.
- **Coils and baluns** (also in CAD): an air-wound coil (Wheeler's formula), a coax choke, or a choke or transformer on a ferrite ring (inductance from the core's AL, which you type from its sheet: the program has no ferrite data yet). It shows inductance, reactance at the antenna's frequency and the wire needed; saves the coil as STEP or STL; adds it to the CAD tab as a part; or puts it on a wire as a coil. The turns' own capacitance is not counted: measure the wound part.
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

Type a place and **Fetch the land**, set the station, then **Work out the coverage**. The map is saved in the project and in the last session. **Save the map** writes it, with its place and structures, as an .antmap file that **Open a file** reads into any project; **Keep for new projects** makes every new project start on it. Click the map to check one path: it shows the hills between, the power needed and the lowest height that works. Add places that must be reached, then **Find the best place**.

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
