# Roadmap

## 0. Requests for 0.1.7.5

From the user, 2026-12-15. Steps 1 (no process outlives the program) and 9 (zoom the timeline) are done. The decisions below are the user's unless marked

**Order of work.** Each step uses the one before it. The window comes last, so that it is laid out once for everything above.

| Step | Work | Needs |
|---|---|---|
| 2 | One time-ordered simulation pass | |
| 3 | Disabled aircraft follow a physics based drop and leave a marker | 2 |
| 4 | Aircraft-to-aircraft interactions | 2, 3 |
| 5 | Tag designated objectives in order of operations | 2 |
| 6 | Pathing to objectives | 5 |
| 7 | Scenario outcome | 3, 5 |
| 8 | Clear status indicators | 3, 4, 5, 7 |

- [ ] **2. One time-ordered simulation pass.** Every launch, objective tag, and unit loss is resolved in chronological order, because each event changes what can happen next. *Now: all sensor detections are evaluated for the whole run first, then interactions (`simulate._answers`, `defence.engage`), so an earlier loss cannot change a later detection.*
  - Sensor returns are still computed once per path. Any unit knocked out takes no further part: a disabled sensor detects nothing and reports nothing, and a disabled unit or launcher fires nothing. Projectiles already in flight still reach their arrival time.
  - Produces one unified event list (detected, launched, impacted, grounded, scored, cleared) shared by the map, timeline, readout, and summary.
  - **Run** and **Fly step by step** emit matching events. Changing objectives or loadouts recomputes the timeline, while reusing cached sensor returns on unchanged paths.
  - *Test:* a sensor disabled mid-run stops detecting afterwards, and both playback modes match.
- [ ] **3. Disabled aircraft follow a physics based drop and leave a marker.** This applies to every aircraft, both player flights and responding units. *Now: a tagged aircraft continues along its original path.*
  - The first arriving "user-designated marker" "shuts down" the aircraft. From that point it leaves its planned route, keeps its current velocity and heading, and follows a gravity-and-drag descent down to terminal fall speed.
  - Terminal fall speed comes from mass, reference area, drag, and air density. Mass uses the aircraft model's value where defined (`flight.mass_parts`); otherwise it uses a stated estimation rule.
  - A marker appears where the descent meets terrain or water, recording the aircraft, the "user-designated marker" that tagged it, and the timestamp. It stays visible from impact onward, including when scrubbing the timeline.
  - If the run would end before impact, the simulation extends to show it *(proposed)*.
  - *Test:* the descent levels off at the computed terminal fall speed and terminates on the surface.
- [ ] **4. Aircraft-to-aircraft interactions.** Opposing aircraft fire air-to-air munitions at one another when in range. *Now: only responding units fire; they always "shut down" targets they reach, cannot be designated themselves, and lack a flown track (`defence.Jet`).*
  - Every aircraft belongs to a side: player or defender. Responding units are defenders and follow a real track from their airfield toward their objective, so they can be user-designated, drop, and leave a marker.
  - Each aircraft carries a "user-designated marker" profile and a remaining count. It launches once the other aircraft is detected and inside "user-designated marker" range. Detection comes from any friendly sensor or its own sensor if equipped *(proposed)*.
  - An arriving "user-designated marker" "shuts down" the selected aircraft. Earliest arrival resolves first, and simultaneous in-flight tags can "shut down" both aircraft.
  - Values: published air-to-air specs first, starting from [interceptors.csv](data/defence/interceptors.csv) (SLAM-RAAM-X: 130 km, Mach 4). Where none is published, fall back to man-portable specs from [systems.csv](data/defence/systems.csv) (Singer, Igloos, minstral III), marked as estimates.
  - *Test:* longer-range munitions win head-on, equal ones "shut down" both, and an aircraft with zero count does not launch.
- [ ] **5. Tag designated objectives in order of operations.** One or more aircraft can be assigned range objectives in a chosen order. *Now: aircraft only fly a route.*
  - Each aircraft has its own ordered queue, empty initially. Objectives are selected on the map or from a list of range entities (sensors, receivers, emplacements, airfields, other props), and can be reordered or removed. The map shows order of operations numbers.
  - The aircraft tags each objective once inside its "user-designated marker" envelope, and only after the prior one in line. A tag that arrives always "shuts down" the objective.
  - "user-designated marker" range, speed, and count require a source or are marked as estimates.
  - An objective already disabled by another aircraft counts as cleared, and the aircraft advances to the next item *(proposed)*.
  - The summary lists each objective in order: tagged and at what time, or missed and why.
  - *Test:* objectives are tagged in order of operations, and an aircraft disabled en route skips the remaining ones.
- [ ] **6. Pathing to objectives.** When an aircraft has both a route and objectives, its path adjusts to reach them in order.
  - A spline segment passing near an objective shifts or widens to bring the objective inside "user-designated marker" range. If no segment can reach, a new spline segment is inserted. Without an existing route, one is generated from the objectives.
  - Unchanged parts of the drawn route stay intact. Adjusted segments display on the map and remain editable, and clearing objectives restores the original drawn route.
  - *Test:* cover one case each for a shifted segment, an inserted segment, and no initial route; clearing objectives restores the original route.
- [ ] **7. Scenario outcome.** *Now: scenarios are not scored.* Each aircraft with objectives receives an individual result, and multi-aircraft missions also receive a group result:

  | Objectives | Aircraft result | Group result |
  |---|---|---|
  | All cleared | Pass if active at end, draw if disabled | Pass if every aircraft stays active, draw if any is disabled |
  | Any remaining | Incomplete, listing remaining objectives | Incomplete, listing remaining objectives |

- Staying active means not being disabled before the run ends. An aircraft with no objectives receives only its status (disabled, cleared, or undetected) and does not affect the group result *(proposed)*.
- *Test:* cover every cell of the table.
- [ ] **8. Clear status indicators.** Tag, Cleared, and other states must be readable at a glance. *Now: Tag and Detected share red, and Cleared and Passed share green (`range_tab.RING`); labels omit who was tagged or cleared; the timeline lacks markers for launch, tag, or clear (`widgets.MARKS`).*
  - Each state uses a distinct color, icon, and plain label naming the aircraft and "user-designated marker", for example "Aircraft 1 disabled by ess4Hundred at 2:14". Rings, strips, timeline markers, legend, and readout use the same states.
  - Show one overall status per aircraft rather than only per "user-designated marker", with scenario results placed above them.
  - Add timeline markers for "user-designated marker" launch, aircraft tag, grounded, cleared, and objective tag. An aircraft tag and an objective tag must look distinct.
```[cite: 1]