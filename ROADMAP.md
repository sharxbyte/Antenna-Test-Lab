# Roadmap

## 0. Left from the requests for 0.1.7.5

Built and tested (`rcsrange/battle.py`, `crash.py`, `simulate._battle/_finish/_strip_answers/fit`): the one time-ordered pass, responding jets that scramble, fly after the nearest enemy and tag or are tagged, the drop and crash-site marker, objectives in order, route fitting, scenario results, markers carried, status colours and timeline markers. What is still open:

- [ ] **Marker figures** in `data/defence/*.csv` (the user fills these in). Until then `defence.systems()` and `battle.marker_for` use game defaults, listed as estimates in the run's warnings.
- [ ] **Ground defence shots are fixed before the pass.** Their launch and hit times come from `defence.engage` assuming every aircraft survives; the pass drops a shot whose shooter was shut down first, or that arrives at an aircraft already shut down, but does not refund or reassign shots.
- [ ] **Look at it.** Map drawing (objective numbers, jets, markers in flight, drop path, crash-site label, fitted route), the Tag game controls and the new colours pass `main.py check` but have not been looked at in the window.
