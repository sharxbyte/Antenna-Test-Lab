# Roadmap

## 0. Left from the requests for 0.1.7.5

Built and tested (`rcsrange/battle.py`, `crash.py`, `simulate._battle/_finish/_strip_answers/fit`): the one time-ordered pass, responding jets that scramble, fly after the nearest enemy and strike or are killed, the crash and crash-site marker, targets in order, route fitting, scenario results, missiles carried, status colours and timeline markers. What is still open:

- [ ] **Missile figures** in `data/defence/*.csv` (the user fills these in). Until then `defence.systems()` and `battle.missile_for` use game defaults, listed as estimates in the run's warnings.
- [ ] **Ground defence shots are fixed before the pass.** Their launch and hit times come from `defence.engage` assuming every aircraft survives; the pass cancels a shot whose shooter was killed first, or that arrives at an aircraft already killed, but does not refund or reassign shots.
- [ ] **Look at it.** Map drawing (target numbers, jets, missiles in flight, crash path, crash-site label, fitted route), the Strike game controls and the new colours pass `main.py check` but have not been looked at in the window.
