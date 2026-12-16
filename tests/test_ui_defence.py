"""Defences, missions, weather and range rings in the window."""
from dataclasses import replace

from rcsrange import defence
from rcsrange.model import new_shape
from rcsrange.project import Project
from rcsrange.stack import Layer, Stack
from rcsrange.ui.widgets import Choice
from tests.test_hot import box
from tests.test_ui import app, spin, wait, win  # noqa: F401
from tests.test_ui_hot import words
from tests.test_ui_range import choose, field, has


def scene(win):                                                      # noqa: F811
    p = Project()
    p.models.append(replace(new_shape(1, "Box"), id=p.new_id()))
    o = p.add_item("object", model=p.models[0].id)
    o.pos = [-40_000.0, 1000.0, 100.0]
    r = p.add_item("radar")
    d = p.add_item("defence", 500.0, 500.0)
    p.sim = dict(duration=60.0, samples=6)
    win.replace_project(p)
    win.show_tab(0)
    win.range_tab.tabs.set(1)
    return o, r, d


def test_mission_sets_height_and_speed(win):                         # noqa: F811
    o, _, _ = scene(win)
    t = win.range_tab
    t.select(o.id)
    spin(.1)
    choose(field(t.obj_panel, "Kind", Choice), "Bombing from high up")
    spin(.1)
    q = win.p.item(o.id)
    assert q.mission == "B-21" and q.pos[2] == 15240 and q.path["kind"] == "constant" and q.path["speed"] == 236
    assert "are guesses" in words(t.obj_panel) and "no-contact mode" in words(t.obj_panel)
    choose(field(t.obj_panel, "Flown like", Choice), "B-2")
    spin(.1)
    assert win.p.item(o.id).pos[2] == 12192 and "Both are published" in words(t.obj_panel)
    win.undo()
    win.undo()
    assert win.p.item(o.id).mission is None and win.p.item(o.id).pos[2] == 100


def test_defence_fields_and_rings(win):                              # noqa: F811
    o, r, d = scene(win)
    t = win.range_tab
    t.select(d.id)
    spin(.1)
    P = t.obj_panel
    assert has(P, "Class") and not has(P, "Frequency") and not has(P, "Pointing") and "Published range" in words(P)
    v = t.view
    assert f"ringnear{d.id}" in v.actors and f"ringfar{d.id}" not in v.actors and f"ringfar{r.id}" in v.actors and f"ringnear{r.id}" in v.actors
    choose(field(P, "Class", Choice), "laser")
    spin(.1)
    assert win.p.item(d.id).system == defence.first("laser")
    choose(field(P, "Range from", Choice), True)
    spin(.1)
    field(P, "Range").setValue(2.0)
    spin(.1)
    assert win.p.item(d.id).reach == 2000
    win.p.item(o.id).pos[2] = 9000.0
    t.draw()
    assert f"ringnear{d.id}" not in v.actors                          # too high for a 2 km reach
    guess = next(s for s in defence.systems().values() if s.guess)
    win.p.item(d.id).system, win.p.item(d.id).reach = guess.name, None
    t.build()
    assert "150% is added" in words(P)
    t.select(r.id)
    spin(.1)
    choose(field(P, "System", Choice), None)
    spin(.1)
    assert win.p.item(r.id).system is None and not has(P, "Range from") and f"ringnear{r.id}" not in v.actors


def test_rings_show_their_state_after_a_run(win):                    # noqa: F811
    o, r, d = scene(win)
    t = win.range_tab
    o = win.p.item(o.id)
    o.pos, o.path = [-40_000.0, 1000.0, 3000.0], dict(kind="constant", speed=1500.0, course=90.0, climb=0.0, points=[])
    win.p.item(r.id).sens["ref"] = 1e-6
    win.p.item(r.id).aim = "track"
    t.tabs.set(2)
    assert t.ring_states() == {}
    t.run()
    wait(win)
    t.set_time(30.0)
    s = t.ring_states()
    assert defence.STATES[s[r.id]] == "Hit" and d.id in s                # detected, and the shot has arrived by 30 s
    assert t.view.actors[f"label{r.id}"].GetInput().endswith(": Hit")
    assert "Answered by" in t.readout.text() and "Dashed ring" in words(t.sim_panel)
    win.p.site.weather["fog"] = 50.0
    assert t.ring_states() == {}                                     # out of date


def test_weather_controls(win):                                      # noqa: F811
    scene(win)
    t = win.range_tab
    win.p.site.weather = dict(temp=15.0, humidity=58.0, rain=0.0, rain_top=3000.0)       # as saved by older versions
    t.tabs.set(0)
    P = t.site_panel
    assert not has(P, "Fog reaches up to")
    choose(field(P, "Fog", Choice), 300.0)
    spin(.1)
    assert win.p.site.weather["fog"] == 300 and has(P, "Fog reaches up to") and not has(P, "One can see")
    choose(field(P, "Fog", Choice), "own")
    spin(.1)
    field(P, "One can see").setValue(800)
    spin(.1)
    choose(field(P, "Clouds", Choice), "Fair-weather heaps (cumulus)")
    spin(.1)
    w = win.p.site.weather
    assert w["fog"] == 800 and w["cloud_base"] == 1000 and w["cloud_cover"] == 40 and "through the gaps" in words(P)


def test_sonar_gets_no_rings(win):                                   # noqa: F811
    p = Project()
    p.site.kind = "sea"
    s = p.add_item("sonar")
    win.replace_project(p)
    win.show_tab(0)
    win.range_tab.tabs.set(1)
    win.range_tab.select(s.id)
    spin(.1)
    assert not [k for k in win.range_tab.view.actors if k.startswith("ring")] and "Answered by" not in words(win.range_tab.obj_panel)


def test_roughness_in_everyday_words(win):                           # noqa: F811
    p = Project()
    p.models.append(replace(box(Stack("Coat", layers=[Layer("PTFE", 2e-3)], tile=.01)), id=p.new_id()))
    win.replace_project(p)
    win.show_tab(1)
    t = win.model_tab
    t.tabs.set(1)
    spin(.1)
    P = t.layer_panel
    assert "like smooth paint" in words(P) and "grade N" in words(P)
    choose(field(P, "Surface finish", Choice), "own")
    spin(.1)
    choose(field(P, "Feels like", Choice), "Red brick")
    spin(.1)
    assert 4e-4 < t.s.rough < 6e-4 and "like red brick" in words(P)
    t.put_stack(replace(t.s, rough=None, layers=[replace(t.s.layers[0], pattern="ribs", depth=1e-3)]), "x")
    t.build()
    assert "With its pattern" in words(P)


def test_shots_bursts_turning_markers_and_weather_are_drawn(win):     # noqa: F811
    o, r, d = scene(win)
    t = win.range_tab
    o = win.p.item(o.id)
    o.pos, o.path = [-40_000.0, 1000.0, 3000.0], dict(kind="constant", speed=1500.0, course=90.0, climb=0.0, points=[])
    win.p.item(r.id).sens["ref"] = 1e-6
    win.p.item(r.id).aim = "track"
    win.p.sim["samples"] = 601
    t.tabs.set(2)
    t.run()
    wait(win)
    a = next(a for a in t.result()["answers"] if a["item"] == r.id)
    assert a["hit"] is not None and a["reached"] <= a["launch"] < a["hit"]
    t.set_time((a["launch"] + a["hit"]) / 2)
    assert any(k.startswith("fxshot") for k in t.view.actors) and not any(k.startswith("fxburst") for k in t.view.actors)
    t.set_time(a["hit"] + .2)
    assert any(k.startswith("fxburst") for k in t.view.actors) and defence.STATES[t.ring_states()[r.id]] == "Hit"
    assert "met at" in t.readout.text()
    win.p.site.weather.update(rain=5.0, fog=300.0, cloud="Fair-weather heaps (cumulus)", cloud_base=1000.0, cloud_top=2000.0)
    t.draw()
    assert {"wxrain", "wxfog0", "wxcloud"} <= set(t.view.actors)
    t.tabs.set(1)                                                    # outside Simulate the idle clock turns the radar
    win.p.item(r.id).aim = "rotate"
    assert t.idle.isActive()
    before = t.facing(win.p.item(r.id))
    t.idle_tick()
    assert t.facing(win.p.item(r.id)) != before
    t.toggle_animation()
    assert not t.idle.isActive() and not t.anim


def test_ready_shots_can_be_typed_and_the_weapon_explains_its_timing(win):   # noqa: F811
    o, r, d = scene(win)
    t = win.range_tab
    t.select(d.id)
    spin(.1)
    P = t.obj_panel
    text = words(P)
    assert "Reacts in" in text and "shots ready" in text and "Aimed by hand" in text          # a new defence is a minstral III
    choose(field(P, "Ready shots from", Choice), True)
    spin(.1)
    assert win.p.item(d.id).rounds == defence.systems()[d.system].ready


def test_air_strip_in_the_window(win):                                # noqa: F811
    from rcsrange.ui.widgets import Number
    o, r, d = scene(win)
    t = win.range_tab
    win.p.items.remove(d)
    win.p.item(r.id).system = None
    win.p.item(o.id).pos = [4_000.0, 3_000.0, 600.0]
    t.start_add("airstrip")
    t.place_new([2_000.0, -1_000.0, 0.0])
    spin(.1)
    a = win.p.item(t.sel)
    assert a.name == "Air strip 1" and "no jet gets there" in words(t.obj_panel)
    field(t.obj_panel, "F-22 Raptor", Number).setValue(2)
    spin(.1)
    a = win.p.item(a.id)
    assert a.planes == {"F-35A Lightning II": 3, "F-22 Raptor": 2}
    win.p.sim = dict(duration=900.0, samples=31)
    t.tabs.set(2)
    t.run()
    wait(win)
    x = next(x for x in win.p.results["sim"]["data"]["answers"] if x["item"] == a.id)
    t.set_time((x["launch"] + x["hit"]) / 2)                          # a jet on its way
    spin(.2)
    assert any(k.startswith("fxshot") for k in t.view.actors) and "took off at" in t.readout.text()
