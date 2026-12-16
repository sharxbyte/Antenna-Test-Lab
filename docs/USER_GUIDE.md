# User guide

This program estimates how strongly a shape echoes radar or sonar, how layers on its surface change that, whether a radar or sonar on a test range would detect it, and whether the shape can fly.

- [A first run](#a-first-run)
- [Moving around](#moving-around)
- [Model tab](#model-tab)
- [Wind Tunnel tab](#wind-tunnel-tab)
- [Small Scale Range tab](#small-scale-range-tab)
- [Radar Profile tab](#radar-profile-tab)
- [Large Test Range tab](#large-test-range-tab)
- [Measured data](#measured-data)
- [How far to trust the results](#how-far-to-trust-the-results)
- [Saving and running without the window](#saving-and-running-without-the-window)
- [If something goes wrong](#if-something-goes-wrong)

## A first run

1. Start the program and choose **File > Open example**. A small aircraft shape flies past a radar.
2. In the **Large Test Range** tab, open **Simulate** and press **Run**.
3. Press **▶ Play**. The strip under the view shows when the radar detects the aircraft, and the list beside it gives the reason when it does not.
4. Open the **Radar Profile** tab and press **Calculate** to see the echo from every direction.

## Moving around

| To do this | Use |
|---|---|
| Turn the view | Drag with the right button |
| Move the view | Drag with the middle button |
| Zoom | Mouse wheel: up comes closer, down goes further away |
| Select | Click with the left button |
| Select several things in the Model tab | Drag an outline around them with the left button, then press Enter. In the other tabs, a left drag turns the view |
| See what can be done with the selection | Right-click without dragging, in the Model and Large Test Range tabs. This never changes the selection |
| Zoom to the selected thing | F |
| Switch tabs | Ctrl+1 to Ctrl+5, in the order shown |
| Undo, redo: what was done in the open tab | Ctrl+Z, Ctrl+Y |
| Cancel what you are placing | Esc |

Hold the pointer over a control to see what it does. The mouse controls are also written under every 3D view.

**Options > Keys, mouse and other settings…** changes any key, which mouse button turns the view, the wheel's direction, the speeds and other settings. The **Light / Dark** switch is at the top right. How echoes are calculated (edge waves, multiple bounces, the graphics card) is set in the tabs that use it, and is the same setting in all of them.

## Model tab

**Shape**

- **Import…** reads STEP, IGES, BREP, STL, OBJ, PLY, 3MF, glTF and OFF files. **Basic shape…** makes a simple one. A new model becomes the craft of every tab, and of the Large Test Range objects that flew the old one; **File > Import as another craft…** adds it beside the first instead, which the other tabs keep.
- Files larger than 5 MB are read in the background. One with more than 1.5 million faces is made lighter on the way in, and a message says by how much.
- On import the program guesses the front: a delta-winged craft points its nose forward, a craft with a tail has the tail at the back (and a propeller at the front), and a shape without wings is taken as a vehicle with its more tapered end forward. When it is not sure, it asks, with the guess shown by the arrow. The front you keep is the one the Wind Tunnel and the radar use. A model under 1 m long is asked for its real length or its print scale (such as 1:72), and every tab uses its real size.
- Set the **Front and size** after an import. The arrow in the view shows the front. Press the name of the side that should be the front, or choose some faces and press **The chosen faces point forward**. Then type the real length, width or height, and the whole model scales to it.
- **Symmetrical: edit both sides together** repeats each edit on the other side of the mirror plane. The view names the two sides, and a paler pink shows what will change on the other side. It is on for basic shapes. An imported model that is nearly symmetrical brings up a question with the choice of half to keep.
- **Find the middle** places the mirror plane where most of the surface matches its own mirror image. Faces that cross it are cut there, which changes neither the shape nor the volume. **Copy left half** and **Copy right half** make the other half match, and a message says how much the volume changed.

**Choosing parts of the model**

- Choose **Node**, **Edge**, **Face** or **Area**, then click on the model. What is chosen turns pink, and a light mark shows what a click would take.
- Ctrl+click adds or removes one. Shift+click takes the whole smooth area around it.
- Drag with the left button to choose everything you can see inside a rectangle. Beside **Drag**, choose **Oval** or **Lasso** for another outline.
- The outline stays until you are content with it. Pull a handle to resize it, or its inside to move it. Press Enter or **Confirm** to keep the selection, or Esc to go back to what was chosen before.
- Hold Ctrl or Shift while dragging to add to what is chosen. Turn on **Through** to take what is hidden behind as well.
- **Area up to** is the angle between faces at which an area ends. Make it smaller if areas come out too large.

**Groups**

- **Group** gives the chosen faces a name in the list, so that you can choose them again with one click. It does not say what they are and does not change the echo.
- Choose several groups with Ctrl+click and press **Group** to put them inside a new one. Groups can be nested as deep as you like.
- **Ungroup** moves what is inside up one level.
- **Merge faces** replaces the chosen faces with their average plane. The faces around them follow, so a closed mesh stays closed. A selection that bends too far is refused.
- **Draw dividing seam** splits the chosen faces into two sections along the shared edges nearest a line you draw, within the tolerance in pixels, and flattens each section onto its own plane. **Smooth path** evens out the drawn line first. **Round the seam** joins the two sections with a round fillet of the **Blend width** instead of a sharp crease; the faces are kept, so the curve is only as fine as the mesh near the seam. Turn symmetry off first.

**Fewer faces**

Downloaded models often have far more faces than they need, which makes every calculation slow.

- **Auto** finds the lightest mesh that keeps the area and volume within about 1%. It also closes holes, joins parts that overlap and removes loose bits, so that the mesh is watertight.
- **Simplify by threshold…** lets you set how far the surface may move. Facets that nearly match become one plane, and curved surfaces keep as many as they need. The view and the figures follow the slider.
- Choose some faces first to change only those. The button is then called **Merge similar facets…**.
- Both show a preview. Nothing changes until you press **Use this**.
- The figures say how far the surface moved. For radar, changes of more than 1/16 of a wave can alter the echo, and the program says when that is so.

**Sketch on the surface**

1. Choose **Circle**, **Rectangle**, **Polygon** or **Free curve**, then say what you are sketching: a window, an intake, an exhaust, an intake cover, or a plain patch.
2. Click its points on the model. A polygon or a curve can also be drawn with the left button held down; a drawn line adds to the points already there.
3. Drag a point to move it. Ctrl+Z takes back the last point, drag or line.
4. Press **Finish**. Undo after that opens the sketch again. The faces inside become a patch of their own, which is then chosen. Extrude it, give it layers, or say what it is.

The faces inside also become a group, together with those on the mirrored side.

**Leave out of the wind or the radar**

Choose faces or a group, such as a propeller or landing gear that would be stowed, and press **Wind**, **Radar** or **Both**. They stay in the model, drawn faintly, and keep their weight, but that calculation is done without them and the hole they leave is closed. **Put back** undoes it. The other tabs say when something is left out.

**What the faces are**

Choose faces or a whole group, then set **These faces are**, in the panel or with a right click. Everything you do not name is body.

- You can give a group one type and then change a group inside it, or single faces. The rest keeps its type.
- **Make it body** takes a type away. The faces get the layers of the body around them.
- An **intake cover** has the body's layers, and follows when those change, until you give it layers of its own.

- A window starts as 5 mm of window glass. Change it in the Layers tab.
- An intake echoes like an engine face, 15 dB less than flat metal. That figure is an assumption, and you can change it in the Layers tab.
- Control-surface marks from older projects remain static and do not move the model.

**Changing the shape**

- Basic shapes and imported CAD files are solids: they show and select their real faces, edges and corners. STL, OBJ and other mesh files show their triangles.
- The program asks before an edit that would turn a solid into a mesh.
- **Merge within** joins nodes in groups no wider than the distance you type. The surface stays whole and the right way out.
- **Join with** fuses another model into this one, and its inside is gone. **Put inside** keeps the other model as a separate part with its own layers, where it stands.
- Drag a selected node to bend the surface. **Reach** sets how much around it follows. One option bends without stretching, and locked nodes never move.
- To round one edge, choose **Edge**, click it, type a radius and press **Round edge**.
- On a solid the radius is exact. Round the edges first, then bend, because bending makes it a mesh.
- **Show the RCS while dragging** gives a rough figure during the drag and a full one when you let go.

**Windows, thrust ports and intakes**

Use these to cut an opening that the model does not have. If it is already part of the shape, mark its faces instead.

- Choose a place on the surface, then an outline: rectangle, circle, polygon or free curve. Type its size.
- A **window** gets its own layers. A thrust-port opening and an **intake** remain physical model geometry; no engine or thrust is calculated. An intake can be open or covered by a grid.
- With symmetry on, an opening is made on both sides and is one entry in the list.
- An open intake reflects strongly. The depth of its duct and the echo of the engine face are assumptions until you type your own. In the Wind Tunnel, air can pass through intakes and exhausts.

**Layers**

- Layers are listed from the body outward. **+ Add** puts a new one on the outside.
- The material list shows a picture of each material. Below it is what the material is, how it behaves toward radar, heat and water, and what it is commonly used for. The pictures are made by the program and only roughly right; no result uses them.
- **Details** sets the material and thickness. A thickness is measured straight up, or square to the surface for an even coat over relief.
- A new layer starts level: it fills the texture below it and has a flat top. The thickness you type is the least thickness, over the highest point below; the fill is thicker in the valleys. **Follow the texture below**, offered over a textured layer, lets that relief show through instead.
- Every change to a stack (material, thickness, pattern, sculpting) waits in a draft until **Apply stack to model**; **Discard changes** drops it. Ctrl+Z and Ctrl+Y step through the draft, one brush stroke or one change at a time. Leaving the stack with a draft open asks whether to apply it.
- **Sculpting** a tile: choose a round or square brush with a soft or hard edge, and draw freehand or as a **Straight line** between two points. One stroke, from press to release, changes a place once by the **Strength**, however often it passes. The brush wraps round the tile's edges, so the pattern meets itself. **Grid** draws 2 to 32 divisions; **Snap** puts the brush's centre, or a line's ends, on them. The tools stay as you set them. The preview above marks where the brush is, and shows heights to scale. Raising a place makes the layer thicker on average and leaves the rest where it was. **Flatten** levels to the height under the brush when pressed; **Flatten tile** levels everything, and **Fill to height** raises the whole tile to the height typed.
- **Tile** gives a layer a pattern: click a picture under **Preset patterns** (pyramids, honeycomb, ribs and others, an image, or a formula), or sculpt your own. To start from a published test instead, choose **Published pattern…** when adding a stack. Each one says where it was tested and whether it matches here.
- **Export…** saves the stack as a stealth skin preset, with its patterns, sculpting and your own materials. **New…** offers the skins saved in Documents\RCS Projects\Stealth Skins in every project, or one from any file.
- **Covering** puts the stack on the whole body, or on the faces you have selected, with any changes still waiting in its draft. Selecting faces does not change the stack on show; **Show that stack** opens the one they have now. Windows, intakes and exhausts keep their own.
- **Cut** shows the stack sliced open and marks places where a layer is too thin.
- **Plots…** shows the power reflected, passed through and absorbed.
- **Search for a design…** looks for the weakest echo within your limits on thickness, weight and materials. Treat the results as starting points.

**Cardboard drones and other see-through shells**

Cardboard does not absorb radar. It lets nearly all of it through, so most of the echo of such a drone comes from metal parts inside.

1. Make the body. When adding a stack, start from **Cardboard shell, see-through**, and put it on the surface. For another material, set **Body behind it** to **Nothing: thin sheet**.
2. The shell alone then gives the echo of the cardboard. Parts inside are optional. To include one, make it as a model of its own, place it where it belongs, select the body and use **Put inside**.

**Fast flight**, under the layers, says at what speeds a stack lasts.

1. Choose what the **Body's skin** is made of, and its thickness. Without it, only the layers themselves are checked.
2. Choose the **Surface finish**. Rough surfaces drag more and warm faster. **Own roughness** lists everyday surfaces, from mirror polish to pumice, with the size of their grains. The line below gives the same in industrial terms (Ra and N grade), with the pattern of the tile included.
3. Choose the **Glue**: a toughened epoxy (to 204 °C), a soft silicone (to 260 °C), **Best for the temperature**, or **Own** if you have a test of another one. The result is shown with each of the two, so you can compare them.
4. Read the result: the range of speeds that holds, what fails first, and which values are missing.

This is for long, steady flight at the height you type. A short dash may survive more, which the Large Test Range works out second by second. Cold air at height can crack or peel a coating too, so some stacks also have a lowest speed.

A material with missing data says so, and its figures are never filled in for you. **New material…** takes your own values.

The iron powder absorbers come in two versions, bound with epoxy and with silicone rubber. One of each pair was measured. The other is worked out from it, and its **Status** says estimated.

Under water, only materials rated waterproof are offered for the outer layer. Sonar refuses to run on an object whose outside is not waterproof, and names the stack to change.

## Wind Tunnel tab

Choose **Whole model** or **Wing section** at the top, set the air on the left, and press **Calculate**.

- Any closed shape can go in: an aircraft, a car, a box. The speed runs from still air to Mach 6.7, and the rules change with it. **Quick** takes seconds: up to Mach 0.7 it uses panels, and from Mach 5 modified Newtonian theory, which suits blunt shapes. Between those only **Detailed** is offered, which shows shock waves. Detailed works at any speed with wind, down to road and walking speeds. Its expected time and memory are shown before it starts, and **Stop** ends it.
- Above about Mach 3 the air at the nose gets hot enough to change its behaviour; the results say when, and how much that matters.
- **Air passes through intakes and exhausts**: on, air flows in and out of the model's passages at its speed, as with the engines running, so you can see how that changes the air over it. Off, they are closed over. No thrust is calculated, and a model without intakes needs nothing.
- **Several speeds (Mach)**: type other Mach numbers, with commas between them, to run them with the same settings in one go. **Speed shown** then switches between them at once, and **Colour the difference from** colours how the pressure changed from another speed.
- A shape without wings (a car, a ball, a body) gives its coefficients on the area seen from the front, as published figures for such shapes do; aircraft use the area of the wing seen from above.
- **Animate the airflow**, on by default, lets soft wisps drift along the paths of the air at its own speed.
- The quick method sheds its wake from sharp trailing edges. A print model's blunt trailing edge is not found: in the Model tab, choose the edges and press **Mark as trailing edge** (or **Not a trailing edge** for one that should never shed a wake).
- **Colour** on the model: **Pressure** (teal is suction, pink is pressure), **Lift** (how hard each part is pushed up, or down), or **Forward force and drag** (which parts hold the model back and which pull it forward). Friction is listed apart and is not in these colours.
- Under the results, **Lift along the span** plots the lift per metre across the model, and says when part of it pushes down.
- With the detailed method, **Shock waves** are drawn as grey sheets (dots when no airflow data was kept), **Mach number on the middle plane** draws lines of equal Mach number through the middle of the model, and **Vortices** shows where the air spins (the Q-criterion).
- **Friction of the surface** lists the friction of each stack, and how it falls as the skin warms, up to the temperature where the material stops being usable.
- **Radar echo of sharp edges** draws the edges thicker and green where they reflect more, so shape changes can be judged for both.
- **Keep for comparison** lists designs side by side by lift, drag and edge echo.
- **Surface: Smooth facets for the airflow** rounds off the flat facets of a mesh made for printing, for the airflow only; the model and its radar echo stay as they are. Edges sharper than **Keep edges sharper than** (30° unless changed), and pointed tips, stay sharp. The results say how far the surface moved and how much smoother it got, and warn when the mesh is too coarse to smooth safely. Nodes are moved, not added, so refine a very coarse mesh in the Model tab first.
- **Stability** shows the centre of gravity: by default an estimate, or the one you type. The estimate treats wings and fins as hollow (skin and ribs) and gives the fuselage the weight spread of a metal aircraft, centred at 43.5% of its length. Engines, landing gear, fuel and load are left out. **Use the estimate** goes back to it. **Calculate stability** gives lift, drag and pitching moment at the chosen angle, and whether the model is stable about that centre. Mass and thrust are not used.

- **Detailed** at **Fine** detail can also run a finer solver, PyFR, on the air touching the model, with the detailed result around it. It runs inside WSL (Windows Subsystem for Linux) on the graphics card. The row under the detail setting says whether it is ready; if not, **Set up the fine solver** installs it (WSL must already be installed, with Ubuntu 24.04). Without it, the detailed result is shown and the notes say so. A fine run takes minutes, one angle at a time.
- A lift curve with the detailed method is three runs: the chosen angle, and 4° to each side. Untick **Curves against angle of attack** to run the chosen angle only. Fine uses 8 million cells for a slim aircraft; on a measured wing, more made the result no better. A model with a large front, such as a car or a wide ship, gets up to four times as many on the graphics card. Closed-in gaps up to 20% of the craft's length are taken as still air that the wind passes over. A row of closely spaced pillars or ribs, on the side of the craft or between two hulls, acts as a flat wall, or as a wavy one when the spacing is wider. The space between a wing and the tail is always open. A note says how much of the surface lies in such gaps.
- **Export airflow data…** saves the detailed run's air (density, speed, pressure and Mach on the grid, and pressure and forces on the surface) as a NumPy `.npz` file for other programs.

Models stay static in the wind tunnel. The results are airflow, lift, drag, pressure and shock waves; engine and thrust calculations are not used.

**Wing section** takes a cut through the model, a NACA number or a file of points. It also shows how the radius of the leading edge changes both lift and echo.

Left out: engine power, fuel, and air inside the ducts.

## Small Scale Range tab

Choose a model and what to test: the whole model with its layers, its bare geometry, or one material tile standing face on to the radar at 0°. Each model is fitted to the 1 m test volume when it is chosen, and the panel says by what scale; **Model scale** changes it.

The controls are on the left, the chamber in the middle and the results underneath. Drag the dividers to resize them: the sizes are remembered. The radar is the dish on a box against the far wall, labelled with its frequency and polarization. The key under the view shows the radar colours as one gradient, from the weakest echo to the strongest: the model's faces and the room are each compared with their own strongest point. Grey is the model's shadow.

- The radar starts as a long-range air surveillance radar (ARSR-4 class, L-band, circular polarisation). **Radar type** picks another published one; circular radars cancel most of the echo of single bounces, such as rain or a ball, and keep that of corners.
- **Echo at this angle** runs by itself after each change. It colours each face by its echo, in dB below the strongest face, and lights the floor, walls and level plane with the model's reflection. It is the quick view.
- **Echo from all sides** is the full view. It works out the echo toward every direction and draws it as a 3D RCS pattern, a rounded body round the model: the further out and hotter a lobe, the stronger the echo that way. Each lobe is drawn wider than the real echo, which can be a fraction of a degree, so that it can be seen; its height is right. Turn the view to look from any side, and point at a lobe to read its direction and echo. **See-through** shows the model inside. It also plots the echo round the turntable, with the part from sharp edges and the diffuse part. **Show** switches between the pattern and the quick view; the pattern stays when you change only the angle, the room or the scale.
- The pattern is shared with the **Radar Profile** tab: whichever tab works it out, the other shows it, with the same model, frequency and polarisation, and neither calculates it again. A test of one tile or of the bare geometry stays in this tab.
- **Export pattern…** saves it as a `.rcsecho` file with its model and layers. **Import pattern…**, in either tab or in the Large Test Range, in any project, shows it again without calculating, and adds the model if the project does not have it.
- **Spin the model** works out the echo every 10° once, then turns the model round and round with its colours and the reflection in the room following it, at no further cost. Any change of setting stops it.
- **Sharpen room colours** works the reflection out finer than the preview does: on the level through the model, the floor and the walls, how strong the model's echo is across the room at this angle, on the radar colours (black weakest, then dark blue, blue, green, yellow, orange, red, brown, purple, white strongest), over the top 40 dB. The wave and the echo are added as powers, so the fringes where they meet are not drawn, and the walls absorb everything.
- **Stealth** places the model's echo at full size on a scale of published echoes: reported stealth aircraft, the −30 dBsm limit, and typical echoes from insects to cargo aircraft. An echo at or under −30 dBsm counts as effective stealth. The line below says how much nearer a radar must come than for a 1 m² target, and compares the model with a metal ball of the same size. The chamber shows the model at its test scale, so the scale's figure is calculated separately for the model at full size.
- **Colour the model by: Power absorbed by the layers** colours each lit face by the share of the wave its layers take in, after a preview. The note below gives the shares reflected, absorbed and passed into the model. Bounces between faces, and what passes into the model, are not followed.

## Radar Profile tab

Choose the model, the radar or sonar, the directions and the height angle, then press **Calculate**. **Seen by** lists the radars and sonars on your range, every published type, and a radar set by hand (frequency and polarisation).

- The echo is in dBsm: decibels compared with one square metre. 10 dB less is a tenth of the echo, and 20 dB less is a hundredth.
- **Where the mitigation comes from** shares the reduction between the layers, and between each layer's material and its pattern.
- **Keep for comparison** holds a design on the plot while you try another.
- **Other views of the echo** shows it against frequency, with separate emitter and receiver, as a map of all directions, or as colours on the model.
- **All directions, with a limit** shows the echo around the model from the side, from above and in 3D, as a rounded body: the further out and hotter a lobe, the stronger. The Small Scale Range shares this result, so it is calculated once for both, and **Export pattern…** and **Import pattern…** carry it between projects. A pattern from there has 2,500 directions; press **Calculate 3D profile** for a finer one. **See-through** shows the model inside it. Directions above the limit are marked and listed. Choose one to see which faces and edges cause it.
- In the 3D graph, **Front**, **Back**, **Left**, **Right**, **Top** and **Bottom** look straight along that axis; the radar's direction is a line out of the model. Turn off **3D pattern** to see only its cut across your line of sight, as a coloured line round the model that follows the view: the classic polar plot. Hovering over the pattern gives bearing, elevation, the echo in dBsm and m², and how far a radar sees it compared with a 1 m² target.
- **Fast flight** lists the speeds each stack lasts at, at sea level and at 11 km.
- **Absorbed power and heating** shows where power is lost in the layers, and how warm they get over time. This needs density, heat conductivity and heat capacity for every layer.
- **Show infrared on the model** shows what the warmed surface gives off.

A result is marked as out of date when the project changes after it was calculated.

## Large Test Range tab

**Site** describes the place.

- Choose land, sea, or both. Shape the ground with the brushes, import a map, or fetch one by latitude and longitude.
- **Water** takes one temperature and salinity, or a list of depths. Turn on **Follow bent sound paths and echoes** to let sound bend and return from the surface and seabed. The loss at each seabed echo is a figure you choose.
- **Weather** adds losses from air, humidity, rain, fog and cloud to radar. Below 1 GHz rain is ignored. Fog and cloud also shorten the range of weapons that must see the aircraft: heat seekers, cameras and lasers.
- **Radar reflection** adds the paths that bounce off the ground or sea, which can strengthen or cancel the echo: every slope between radar and aircraft that mirrors one toward the other, each with the ground type drawn or fetched there. Bumpy ground reflects less.
- **Where** holds the range's latitude and longitude. A fetched map, or one that says where it lies, sets it; otherwise type it.
- **Ground types**: pick a type (grass, crops, shrub, forest, rock, sand, snow and ice, town, wetland, water) and **Draw an area**: drag round it on the ground. **Draw a river**: click along its course and press **Finish the river**; its bed is the depth you set below the lowest ground on the way. **Fetch ground types and water** takes land cover from ESA WorldCover and rivers, lakes, woods and buildings from OpenStreetMap; over the whole map, and OpenStreetMap detail in a box 25 km across round each group of objects; it sends the map-square names and those boxes, only when pressed. What you draw stays on top of what is fetched, and Undo removes it. Each type sets the radar bounce, the wind's roughness and, for forest and town, a cover 10 m high that hides what is behind it (outside a 30 m clearing round each sensor). Trees and rocks are drawn in.
- **Draw a weather zone** marks an area of the map with its own **Rain in the zone** and **Sky covered in the zone**: drag round it on the ground. Zones change only the moving weather drawn on the map, which the wind carries across them; radar and weapon losses use the weather settings above. **Remove last zone** takes the newest away.
- **Get the weather here** fills the weather and the wind for now, a forecast hour or a past date from Open-Meteo, sending the range's latitude and longitude only when pressed.
- **Wind** is the wind at 10 m and the direction it comes from. **Show over the ground** draws arrows of the wind 10 m up, or the air temperature, as a colour layer. **Quick** follows the log law over each ground type and Taylor and Lee's hill rule; **Detailed** changes that wind as little as possible so no air is made or lost. Both are rough: seconds, not the wind tunnel.

**Objects** holds everything on the range.

- Add an object, radar, sonar, receiver or defence, then click on the grid to place it.
- An object can continue at a set heading and speed, or follow **Waypoints**: press **+ Waypoint** and click on the grid. It can also spin.
- Each waypoint has its own **Leg to it**: a **Line** or a **Spline**, and what its height means: **Above sea level**, **Above the start**, or **Above the ground**, a clearance held over hills and sea. Choose the object to see its waypoints and the round handles of its spline legs on the map; drag them to move a waypoint or bend a leg. **Smooth handles** puts a leg's handles back where the route runs on smoothly. After the last waypoint the object goes on along the route's last direction. The model stays as it is: it turns to follow the route but does not bank or pitch.
- **Mission** gives an object the height and speed of a documented flight, such as reconnaissance, bombing or a cruise missile. The most advanced aircraft comes first, and others are under **Flown like**. Guessed figures are named. The aircraft is taken to send nothing and to keep its bomb bays closed.
- On land a radar (a dish) or receiver (an aerial) stands on a level square base, 4 m across, whose top is the highest ground under it, so it stands level on a slope. Its height is measured from the top of the base. At sea a radar sits on a small boat and a receiver on a buoy, and the height is measured from the water.
- A radar or sonar starts from a published type. The line under **Type** says what its range figure means. Some figures are the furthest distance on the display, not a distance at which anything was detected.
- A receiver has its own noise level and polarization, so it can sit apart from the radar it listens to.
- A **defence** is a missile system, turret, flak gun or laser. Its marker shows which: a missile launcher, a gun turret, or a long-barrelled flak gun. Any radar on the range alerts it. Choose its class and system, or type a range. Where only a guess of the range exists, 150% is added to it.
- A radar or receiver also has a weapon that answers it, under **Answered by**.
- **Sensitivity** is either the published range, or typed power, gain and noise.

**Simulate** runs the whole path with **Run**, or calculates it as the aircraft flies with **Fly step by step**: only the present moment is worked out, the clock waits for it, and each finished step is kept. Changing the path ahead keeps the part already flown; changing the model, its layers or a sensor clears it. Both give the same echoes and detections.

The **timeline** has a handle to drag. Behind it are the kept results, one strip per radar or receiver and object; ahead, hatched, is what is not calculated yet. Markers above the strips show entering and leaving each ring (triangles), detected (filled circle), lost (empty circle) and spikes (diamond): a glint that lifts the signal over the detection level while the median over 5 degrees of aspect angle stays below it. Hold the pointer on a marker for its name and sensor; click it to jump there. The part of the path already flown is coloured by the chosen strip's signal (orange above the detection level, blue below); hold the pointer on it to read the echo toward each sensor and the time. Turn the wheel over the timeline to zoom in or out around the pointer, down to three steps; Shift+wheel or the bar under it moves along, and **Whole mission** shows all of it again. While playing, the part shown follows the handle. Shift+drag on the timeline marks a section from A to B, which **Loop** plays over and over; **A** and **B** put an end at the handle, and Shift+click removes the mark. The plot of received signal and the 3D view share the same timeline.

**Slow down for the action** plays the 3 seconds before and after every shot, hit, interception and escape at the speed beside it (1 × is real time); a red line under the ruler shows where. With **Zoom to it** the camera flies to each action and back: an isometric view turned so that the approach runs across the screen, with both the incoming item and its target in the picture. Actions at the same time are shown one after another in order of occurrence: time goes back for the next one, and goes on from the furthest moment shown after the last. Move the view yourself to take over until the next action. A mission then takes longer to play than its **Run time**.

 **Assumptions and warnings** lists everything that was assumed. The grid grows to hold the whole path and every ring.

**Range rings** stand around radars, receivers and defences. The dashed blue ring is the furthest a radar can detect anything. The solid ring is where a weapon can answer an aircraft at its present height and in this weather. After a run its colour and word show the state:

| Colour | Word | Meaning |
|---|---|---|
| Blue | Clear | The aircraft has not come within detection range |
| Yellow | In range | It is within detection range, but was not detected within reach of the weapon |
| Red | Detected | It was detected within reach of the weapon, and a shot can still meet it |
| Red | Hit | The shot has met it |
| Green | Passed | It has left, and was never detected within reach |
| Green | Escaped | It was detected within reach, but left before any shot could meet it |

A weapon fires only after the aircraft is detected while within its reach. The shot leaves after the system's published reaction time and flies straight to where the aircraft will be, at the missile's top speed or the shell's muzzle velocity. Both are the fastest case, so a real aircraft would have longer. Where a speed or reaction time is not published it is taken as instant, and **Assumptions and warnings** names the system. Shoulder-launched and hand-aimed weapons are marked as aimed by hand; their times run from hearing the alarm, through picking up and readying the weapon, to finding the aircraft and firing.

Each weapon has its ready shots (missiles, or one-second gun bursts), shared by every aircraft, and a time between shots. A shot that arrives destroys the aircraft unless a kill figure is published (only the Pantsir-S1's: its 57E6 missile is believed to destroy its target 70 to 90% of the time, and the program uses 90%, the harder case for the aircraft), in which case it keeps firing until the aircraft is 99% sure to be destroyed or the shots run out. Type your own number under **Ready shots**. Figures that are educated guesses are shown as such, and named in **Assumptions and warnings**.

**Air strip.** **+ Air strip** places a runway with a control tower and interceptor jets. Choose the kind of jet and how many there are. When its closest radar detects an aircraft, a jet takes off after its scramble time (5 minutes at first), flies out at top speed (after 241 km at its cruise speed) and fires its missile from its range; that always destroys the aircraft. A jet that cannot get there before the run ends, or before the aircraft leaves its reach, does not count, so give it a mission of 15 minutes or more. A radar's own missiles are usually quicker. Some figures are educated guesses, and are named in **Assumptions and warnings**.

A defence or air strip is alerted only by its closest radar, and only while it stands within that radar's range. Its settings say which radar that is, or that it is too far away to be active.

**Mission time and run time.** The mission time is the simulated time, second for second as the aircraft flies. It is as long as the mission: to the last waypoint, or on a constant course until the aircraft has left every radar's range. Choose **Typed** to set it yourself. The run time is how long playing it takes. Type it beside **Play**, or press **Slower** and **Faster**: nothing is calculated again.

**What is calculated.** The echo, and the answers to it, are worked out only while the aircraft is within a radar's or sonar's range. Elsewhere the strip shows a dotted line, **Out of range**.

**Radar cross section.** Runs read the echo from the 3D RCS pattern that the Small Scale Range or Radar Profile has worked out, or that you import here, when it is for the same model, layers, frequency and polarisation. The list in **Simulate** says which radars have one. **Work out in Radar Profile** opens that tab set to the radar and object that lack one. Without a pattern the run calculates the echo itself. Three things are always calculated here, because a pattern does not hold them: echoes to a separate receiver, the heat map's reflections on the ground, and a coated aircraft hot enough to change its echo. Between a pattern's directions the echo is blended, so choose a finer setting in Radar Profile for narrow spikes. Very close to the radar a pattern reads too strong, and a warning says from what distance.

**Animations.** During playback, radars turn with their beams, defences turn to what they have detected, shots fly from the launcher to the meeting point, and a burst shows where the aircraft was hit. Lasers show their beam. Receivers send out rings, green while they hear the aircraft, and sonars ping. Rain (snow below 0 °C), fog and cloud are drawn where the camera looks, from the Site weather and its zones; on a computer with a graphics card the wind carries the rain and cloud along, faster than real so it can be seen. Without one they stand still. Outside Simulate the sensors keep turning and the weather keeps moving; **View > Animate sensors, defences and weather** turns that off.

**Heat map** in Simulate colours the ground, the sea, the seabed or a level slice by the reflected signal a receiver would get there, over the whole map, with closer spots round the radars and objects. It is worked out and shown only for the time an aircraft is detected. It follows the timeline, or shows the strongest level over that time. With more than one radar, **Every radar, added together** sums their reflected signals. The emitter's own light on the ground is left out. Fog covers the whole map; rain and cloud are drawn round where the camera looks, thinner as the view widens.

Fast flight warms an object. The path turns red where a layer melts, softens, bends for good, cracks, peels or loses its glue, and a mark there gives the time of flight, temperature and speed. The echo follows the warm, grown model. To leave all this out, turn off **Heat and growth in fast flight** in **Simulate**.

Radar does not reach below the sea surface, and sonar does not reach above it.

## Measured data

| To do this | Use |
|---|---|
| Turn a measured sample into a material | **Model > Layers > Details > Import…** with a Touchstone file holding S11 and S21, and the sample's thickness |
| Use a table of values | The same button, with a CSV of GHz, ε′, ε″ |
| Compare a measured echo with the calculated one | **Radar Profile > Load measurement…** with a Touchstone file, or a CSV of angle or frequency and level in dB |

The thickness of a sample must be right. An error there goes straight into ε and μ.

## How far to trust the results

The methods suit objects larger than a few wavelengths. A radar at 10 GHz has a wavelength of 3 cm.

| Case | Agreement found |
|---|---|
| Bare metal ball | Within 0.5 dB of the exact answer |
| Metal ball with an absorbing coat | Within 0.5 dB |
| Metal ball with a 3 mm coat that absorbs little | Up to 5 dB off at single frequencies, because waves that travel around the surface are left out |
| Hard or soft ball in water | Within 0.5 dB |

The wind tunnel was compared with measurements too:

| Case | Agreement found |
|---|---|
| NACA 0012 wing section | Lift up to 11% high, drag within 3%, stall 2 to 3 degrees early |
| Swept wing at Mach 0.84 | Both shock waves in place, pressure coefficient within about 0.1 |
| Sharp delta wing | Lift 8 to 24% high, mostly near the trailing edge |
| Detailed method on a wing section without friction | Lift 9 to 24% low, closest with the finest cells |
| Wedge at Mach 2 | Within 0.3 degrees and 0.1% of the exact shock |

These are not included yet:

- Waves that travel along a surface.
- The delay in a see-through shell, its far walls, and bounces between the shell and the parts inside.
- Echoes from the ground, sea or seabed that could hide an object.
- Ringing inside hollow or solid objects under water.
- Differences along and across the grain of wood or carbon fibre.
- Stall and air breaking away behind shock waves in the detailed airflow method.
- Lift lost to friction, in the detailed airflow method.
- Air pulling at the layers. Only uneven growth, heat and the glue are checked. The aircraft itself is taken to hold.
- Bank in a turn on the test range. An object stays level, so its echo there is not that of a banked aircraft.

The test range is virtual: no physical samples are made or measured. Results are checked against published ones, and the checks still to do are in the roadmap. [ROADMAP.md](../ROADMAP.md) has the full list.

## Saving and running without the window

**File > Save** writes one `.rcsproj` file with the range, models, layers and results. Saved projects also run from the command line:

```
python main.py simulate project.rcsproj --out results.csv
python main.py report project.rcsproj --out report.html
```

## If something goes wrong

| What you see | What to do |
|---|---|
| "The mesh is too coarse" | Press **Finer mesh** in the Model tab, or import a smoother model |
| "under two wavelengths across" | Use a higher frequency. The estimate is unreliable for small objects |
| Layers have no effect on sonar | Type in the density and sound speed of each material. Only one tile rubber has them in the tables |
| A calculation is slow | Turn off **Multiple bounces** in the tab, or lower the number of steps. Keep the graphics card turned on if it is listed there |
| You are not sure the program is working | Run `python main.py check`, which tries every part and names any that fail |
