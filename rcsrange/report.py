"""Mitigation report: how much the layers help, and which part of which layer does the work."""
from __future__ import annotations

import html
from dataclasses import replace
from itertools import combinations
from math import factorial

import numpy as np

from . import limits
from . import hot
from .const import C0
from .heat import missing, warm
from .materials import PEC, emissivity, library
from .physics import SEAWATER_DENSITY, band_emission, temperature_rise
from .project import Project, need_waterproof
from .rcs import Body, dbsm, direction, scatter
from .simulate import Cancelled
from .stack import Stack, flat_response

SECTORS = {"All round": (0, 360), "Nose, 60° wide": (-30, 30), "Left side, 60° wide": (60, 120),
           "Tail, 60° wide": (150, 210), "Right side, 60° wide": (240, 300)}
MAX_EXACT = 6


def looks(sector, n=120):
    a, b = SECTORS[sector]
    return np.linspace(a, b, n, endpoint=(b - a) < 360)


def shapley(players, value, exact=MAX_EXACT, samples=24, seed=1):
    """Shares of value(all) - value(none). Returns {player: (share, standard error)}."""
    memo = {}

    def v(s):
        s = frozenset(s)
        if s not in memo:
            memo[s] = value(s)
        return memo[s]
    n = len(players)
    if n == 0:
        return {}
    if n <= exact:
        out = {}
        for p in players:
            rest = [q for q in players if q != p]
            out[p] = (sum(factorial(k) * factorial(n - k - 1) / factorial(n) * (v(set(c) | {p}) - v(c))
                          for k in range(n) for c in combinations(rest, k)), 0.0)
        return out
    rng, gains = np.random.default_rng(seed), {p: [] for p in players}
    for i in range(samples // 2):
        order = list(rng.permutation(n))
        for o in (order, order[::-1]):              # a permutation and its reverse steady the average
            s = set()
            for j in o:
                before = v(s)
                s = s | {players[j]}
                gains[players[j]].append(v(s) - before)
    return {p: (float(np.mean(g)), float(np.std(g, ddof=1) / np.sqrt(len(g)))) for p, g in gains.items()}


def make(p: Project, model_id, freq, sonar=False, pol="V", sector="All round", elevation=0.0, density=None,
         progress=None, stop=None, n=120):
    """Full report as plain values and arrays."""
    m = p.model(model_id)
    if m is None:
        raise ValueError("Choose a model first")
    if sonar:
        need_waterproof(p, m)
    body, az = Body.of(m), looks(sector, n)
    d = direction(az, elevation)
    c = p.sound_speed() if sonar else C0
    water = (SEAWATER_DENSITY, c) if sonar else None
    used = [int(i) for i in np.unique(m.face_stack)]
    players = []
    for i in used:
        s = m.stacks[i]
        if s.base != PEC:
            players.append((i, -1, "body"))
        for j, l in enumerate(s.layers):
            players.append((i, j, "material"))
            if l.textured() and not sonar or l.textured():
                players.append((i, j, "geometry"))
    layers = [(i, j) for i in used for j in range(len(m.stacks[i].layers))]
    runs = (2 ** len(players) if len(players) <= MAX_EXACT else 24 * len(players)) + len(layers) + 2
    state = dict(k=0)

    def calc(stacks, b=body, full=False):
        if stop and stop():
            raise Cancelled
        limits.breathe(stop)                       # slower while the computer is past 85% busy
        r = scatter(b, freq, d, pol=pol, water=water, mats=p.mats(), edges=p.calc["edges"],
                    bounces=p.calc["bounces"], stacks=stacks, max_rays=40_000, gpu=p.use_gpu())
        state["k"] += 1
        if progress:
            progress(min(.99, state["k"] / runs))
        return r if full else r.sigma

    def stacks_for(on):
        out = list(m.stacks)
        for i in used:
            s = m.stacks[i]
            v = s.variant({(j, w): (i, j, w) in on for j in range(len(s.layers)) for w in ("material", "geometry")})
            out[i] = v if (i, -1, "body") in on else replace(v, base=PEC)
        return out

    def mitigation(on):                            # dB below the bare body, up to a constant
        return -float(dbsm(calc(stacks_for(on)).mean()))
    res = calc(m.stacks, full=True)
    bare = calc(stacks_for(frozenset()))
    share = shapley(players, mitigation)
    total = float(dbsm(bare.mean()) - dbsm(res.sigma.mean()))
    rows = []
    for i, j in layers:
        s, l = m.stacks[i], m.stacks[i].layers[j]
        mat, e1 = share.get((i, j, "material"), (0.0, 0.0))
        geo, e2 = share.get((i, j, "geometry"), (0.0, 0.0))
        less = list(m.stacks)
        less[i] = replace(s, layers=s.layers[:j] + s.layers[j + 1:])
        gone = float(dbsm(res.sigma.mean()) - dbsm(calc(less).mean()))
        rows.append(dict(stack=s.name, layer=j + 1, name=l.label(), db=mat + geo, material_db=mat, geometry_db=geo,
                         error=float(np.hypot(e1, e2)), removed_db=gone))
    for i in used:
        if (i, -1, "body") in share:
            mat, e1 = share[(i, -1, "body")]
            rows.append(dict(stack=m.stacks[i].name, layer=0, name=f"Body: {m.stacks[i].base}", db=mat, material_db=mat,
                             geometry_db=0.0, error=e1, removed_db=None))
    for r in rows:
        big = abs(r["material_db"]) + abs(r["geometry_db"])
        r["percent"] = 100 * r["db"] / total if abs(total) > .05 else None
        r["material_percent"] = 100 * abs(r["material_db"]) / big if big > 1e-9 else None
    reshape = None
    if m.first[0] is not m.V and (m.first[0].shape != m.V.shape or not np.allclose(m.first[0], m.V)):
        first = replace(m, V=m.first[0], F=m.first[1], locked=None, face_stack=None, face_dir=None, stacks=[Stack()])
        plain = [Stack()] * len(m.stacks)
        reshape = float(dbsm(calc([Stack()], Body.of(first)).mean()) - dbsm(calc(plain).mean()))
    heat = [] if sonar else _heat(p, m, used, freq, density)
    fast = [] if sonar else _fast(p, m, used)
    warn = list(res.warnings)
    warn.append(f"Angles are {az[1] - az[0]:.2g}° apart, so a narrow peak between two of them can be missed")
    if sonar:
        warn.append(f"Sonar: water density is taken as {SEAWATER_DENSITY:.0f} kg/m³")
    if len(players) > MAX_EXACT:
        warn.append("There are too many features to try every combination, so the shares are estimates with the error shown")
    if progress:
        progress(1.0)
    return dict(model=m.name, model_id=m.id, freq=freq, sonar=sonar, pol=pol, sector=sector, elevation=elevation, az=az,
                sigma=res.sigma, bare=bare, mean=float(res.sigma.mean()), peak=float(res.sigma.max()),
                bare_mean=float(bare.mean()), total_db=total, rows=rows, reshape_db=reshape, heat=heat, fast=fast,
                density=density, methods=res.methods, warnings=sorted(set(warn)))


BANDS = {"3–5 µm": (3.0, 5.0), "8–14 µm": (8.0, 14.0)}


def surface_emissivity(stack, mats=None):
    """(emissivity, source) of the outermost material, typed or from a table. None when it is not known."""
    top = next((l for l in reversed(stack.layers) if not l.sheet_ohm), None)
    name = top.material if top else stack.base
    m = (mats or library()).get(name)
    if m is not None and m.emissivity:
        return m.emissivity, m.source
    return emissivity(name)


def _fast(p, m, used):
    """What long, fast flight does to each stack, at sea level and at 11 km."""
    out, at = [], hot.places(m)
    for i in (i for i in used if i in at):
        for h in (0.0, 11000.0):
            x = hot.limits(m, i, p.mats(), h, 0.0, at[i][0])
            text, ok = hot.verdict(x)
            s = m.stacks[i]
            each = [] if not s.layers or s.bond or s.special() else [dict(glue=g.name, verdict=hot.verdict(y)[0]) for g, y in hot.with_each_glue(m, i, p.mats(), h, 0.0, at[i][0])]
            held = None if not s.layers or s.special() else "own" if s.bond else s.glue or "best for the temperature"
            out.append(dict(stack=s.name, height=h, glue=held, glues=each, verdict=text, ok=ok, failures=[f.text() for f in x.first],
                            missing="; ".join(f"{a}: {', '.join(b)}" for a, b in x.lacking.items()), notes=list(dict.fromkeys(x.notes))))
    return out


def _heat(p, m, used, freq, density):
    """Absorbed share of each layer at normal incidence, with relief taken as level."""
    out = []
    for i in used:
        s = m.stacks[i]
        o = flat_response(s, freq, 0.0, p.mats())
        a = o["absorbed"].mean(1)
        for j, l in enumerate(s.layers):
            out.append(dict(stack=s.name, name=l.label(), absorbed=float(a[j])))
        if s.layers:
            S = density or 1.0
            rise = temperature_rise(S * float(a.sum()))
            e = surface_emissivity(s, p.mats())
            row = dict(stack=s.name, name="All layers", absorbed=float(a.sum()), rise=rise, per=S, missing=missing(s, p.mats()))
            if not row["missing"] and s.thickness() > 0:
                w = warm(s, freq, S, mats=p.mats())
                row.update(rise=float(w.steady[-1]), time=w.t, depth=w.z, through=w.rise, steady=w.steady, layer_of=w.layer, settle=w.settle)
            if e:
                warm_to = 293.15 + row["rise"]
                row["infrared"] = {k: band_emission(warm_to, *b, emissivity=e[0]) - band_emission(293.15, *b, emissivity=e[0]) for k, b in BANDS.items()}
                row["emissivity"], row["infrared_source"] = e
            out.append(row)
    return out


# ---------------------------------------------------------------- export

def fmt_level(x, sonar):
    """RCS, or target strength for sonar."""
    return f"{dbsm(x / (4 * np.pi)):+.1f} dB" if sonar else f"{dbsm(x):+.1f} dBsm"


def to_csv(r, path):
    import csv
    lv = (lambda x: dbsm(x / (4 * np.pi))) if r["sonar"] else dbsm
    unit = "target_strength_db" if r["sonar"] else "rcs_dbsm"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", r["model"]])
        w.writerow(["frequency_hz", r["freq"]])
        w.writerow(["sector", r["sector"], "elevation_deg", r["elevation"], "polarization", r["pol"]])
        w.writerow(["total_mitigation_db", round(r["total_db"], 3)])
        w.writerow([])
        w.writerow(["stack", "layer", "name", "share_db", "share_percent", "material_db", "geometry_db", "error_db", "if_removed_db"])
        for x in r["rows"]:
            w.writerow([x["stack"], x["layer"], x["name"]] + ["" if x[k] is None else round(x[k], 3) for k in
                       ("db", "percent", "material_db", "geometry_db", "error", "removed_db")])
        w.writerow([])
        if r["heat"]:
            w.writerow(["stack", "layer", "absorbed_percent", "warming_k", "arriving_w_m2", "time_to_95_percent_s"] + [f"extra_infrared_{k}_w_m2" for k in BANDS])
            for x in r["heat"]:
                ir = x.get("infrared") or {}
                w.writerow([x["stack"], x["name"], round(100 * x["absorbed"], 3)] + [f"{x[k]:.5g}" if k in x else "" for k in ("rise", "per", "settle")]
                           + [f"{ir[k]:.5g}" if k in ir else "" for k in BANDS])
            w.writerow([])
        if r.get("fast"):
            w.writerow(["stack", "height_m", "speeds", "first_failures", "missing_values"])
            for x in r["fast"]:
                w.writerow([x["stack"], x["height"], x["verdict"], " | ".join(x["failures"]), x["missing"]])
                for g in x.get("glues") or []:
                    w.writerow([f"{x['stack']}, held by {g['glue']}", x["height"], g["verdict"], "", ""])
            w.writerow([])
        w.writerow(["azimuth_deg", unit + "_treated", unit + "_bare", "m2_treated", "m2_bare"])
        for a, s, b in zip(r["az"], r["sigma"], r["bare"]):
            w.writerow([round(float(a), 3), round(float(lv(s)), 3), round(float(lv(b)), 3), f"{s:.6g}", f"{b:.6g}"])


def _svg(r):
    W, H, L = 760, 300, 46
    lv = (lambda x: dbsm(x / (4 * np.pi))) if r["sonar"] else dbsm
    a, ys = r["az"], [lv(r["bare"]), lv(r["sigma"])]
    top = np.ceil(max(y.max() for y in ys) / 10) * 10
    lo = max(top - 80, np.floor(min(y.min() for y in ys) / 10) * 10)
    X = lambda v: L + (v - a[0]) / (a[-1] - a[0]) * (W - L - 8)
    Y = lambda v: 8 + (top - np.maximum(v, lo)) / (top - lo) * (H - 34)
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Level against azimuth">']
    for g in np.arange(lo, top + 1, 10):
        s.append(f'<line x1="{L}" x2="{W - 8}" y1="{Y(g):.1f}" y2="{Y(g):.1f}" stroke="#dde3e8"/>'
                 f'<text x="{L - 6}" y="{Y(g) + 4:.1f}" text-anchor="end">{g:.0f}</text>')
    for g in np.linspace(a[0], a[-1], 7):
        s.append(f'<text x="{X(g):.1f}" y="{H - 6}" text-anchor="middle">{g:.0f}°</text>')
    for y, c, dash in zip(ys, ("#6a7580", "#0b66c3"), ("5 4", "0")):
        s.append(f'<polyline fill="none" stroke="{c}" stroke-width="2" stroke-dasharray="{dash}" points="'
                 + " ".join(f"{X(u):.1f},{Y(v):.1f}" for u, v in zip(a, y)) + '"/>')
    return "".join(s) + "</svg>"


def to_html(r, path):
    e = html.escape
    pc = lambda x: "" if x is None else f"{x:.0f}%"
    freq = f"{r['freq'] / 1e9:.4g} GHz" if not r["sonar"] else f"{r['freq'] / 1e3:.4g} kHz"
    rows = "".join(f"<tr><td>{e(x['stack'])}</td><td>{x['layer'] or ''} {e(x['name'])}</td><td>{x['db']:+.1f}"
                   + (f" ± {x['error']:.1f}" if x["error"] else "") + f"</td><td>{pc(x['percent'])}</td>"
                   f"<td>{x['material_db']:+.1f}</td><td>{x['geometry_db']:+.1f}</td>"
                   f"<td>{'' if x['removed_db'] is None else format(x['removed_db'], '+.1f')}</td></tr>" for x in r["rows"])
    reshape = "" if r["reshape_db"] is None else (
        f"<p>Reshaping the body changed the bare-metal echo by {-r['reshape_db']:+.1f} dB. This is separate from the layers.</p>")
    heat = "".join(f"<tr><td>{e(x['stack'])}</td><td>{e(x['name'])}</td><td>{100 * x['absorbed']:.1f}%</td>"
                   f"<td>{format(x['rise'], '.3g') + ' K at ' + format(x['per'], '.3g') + ' W/m²' if 'rise' in x else ''}"
                   + (f", 95% after {x['settle']:.3g} s" if "settle" in x else "") + "</td>"
                   + "".join(f"<td>{('%+.3g W/m²' % x['infrared'][k]) if 'infrared' in x else ('Emissivity missing' if 'rise' in x else '')}</td>" for k in BANDS) + "</tr>"
                   for x in r["heat"])
    fast_rows = []
    for x in r.get("fast") or []:
        details = [x["verdict"], *x["failures"]]
        details.extend(
            f"With {g['glue']}: {g['verdict'][0].lower() + g['verdict'][1:]}"
            for g in x.get("glues") or []
        )
        fast_rows.append(
            f"<tr><td>{e(x['stack'])}</td><td>{x['height']:.0f} m</td>"
            f"<td>{e('. '.join(details))}</td><td>{e(x['missing'])}</td></tr>"
        )
    fast = "".join(fast_rows)
    less = 100 * (1 - r["mean"] / r["bare_mean"]) if r["bare_mean"] else 0
    area = "" if r["sonar"] else f"<br>{r['mean']:.3g} m²"
    doc = f"""<!DOCTYPE html><html lang="en"><meta charset="utf-8"><title>Mitigation report: {e(r['model'])}</title>
<style>body{{font:15px/1.5 "Segoe UI",sans-serif;max-width:800px;margin:2rem auto;padding:0 1rem;color:#1b2229}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}th,td{{text-align:left;padding:.35rem .6rem;border-bottom:1px solid #dde3e8}}
svg{{width:100%;font-size:11px;fill:#55616d}}.k{{display:flex;gap:2.5rem;flex-wrap:wrap}}.k b{{display:block;font-size:1.5rem}}</style>
<h1>{e(r['model'])}</h1>
<p>{freq}, {'sonar' if r['sonar'] else 'polarization ' + r['pol']}, {e(r['sector'])}, elevation {r['elevation']:g}°</p>
<div class="k"><div>Average<b>{fmt_level(r['mean'], r['sonar'])}</b>{area}</div><div>Largest<b>{fmt_level(r['peak'], r['sonar'])}</b></div>
<div>Without layers<b>{fmt_level(r['bare_mean'], r['sonar'])}</b></div><div>Total mitigation<b>{r['total_db']:.1f} dB</b>{less:.1f}% less echo</div></div>
<h2>Level against azimuth</h2><p>Solid line: with layers. Dashed line: without layers.</p>{_svg(r)}
<h2>Where the mitigation comes from</h2>
<table><tr><th>Stack</th><th>Layer</th><th>Share, dB</th><th>Share</th><th>Material, dB</th><th>Geometry, dB</th><th>If removed, dB</th></tr>{rows}</table>
<p>Shares add up to the total. The “if removed” figures do not, because layers affect each other. A negative share makes the echo stronger.</p>{reshape}
{'<h2>Absorbed power and heating</h2><table><tr><th>Stack</th><th>Layer</th><th>Absorbed, straight on</th><th>Steady warming</th><th>Extra infrared, 3–5 µm</th><th>Extra infrared, 8–14 µm</th></tr>' + heat + '</table>' if heat else ''}
{'<h2>Fast flight</h2><table><tr><th>Stack</th><th>Height</th><th>Speeds it lasts at</th><th>Missing values</th></tr>' + fast + '</table>' if fast else ''}
<h2>Methods and warnings</h2><ul>{''.join(f'<li>{e(x)}</li>' for x in r['methods'] + r['warnings'])}</ul></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
