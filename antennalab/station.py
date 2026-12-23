"""The station round the antenna: feed line, matching, power supply, wiring and the parts list."""
from __future__ import annotations

import csv
import urllib.parse
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

from .const import C0, data_dir
from .nec import swr

FT = .3048


# ------------------------------------------------------------ feed lines

@lru_cache(maxsize=1)
def cables():
    """{name: dict(z0, vf (None when not known), a, b, source, status)}; loss in dB per 100 ft = a sqrt(MHz) + b MHz."""
    with open(data_dir() / "feedlines/coax.csv", encoding="utf-8-sig", newline="") as f:
        return {r["cable"]: dict(z0=float(r["z0_ohm"]), vf=float(r["velocity"]) if r["velocity"] else None, a=float(r["a"]), b=float(r["b"]), source=r["source"], status=r["status"])
                for r in csv.DictReader(f)}


def matched_loss(cable, f, length):
    """dB in a matched line of `length` metres."""
    c, m = cables()[cable], f / 1e6
    return float((c["a"] * np.sqrt(m) + c["b"] * m) * length / (100 * FT))


def line_loss(cable, f, length, z):
    """dict(matched, total, swr_load, swr_in, z_in): a line feeding an antenna of impedance z."""
    c = cables()[cable]
    L = matched_loss(cable, f, length)
    g = (z - c["z0"]) / (z + c["z0"])
    a, p2 = 10 ** (L / 10), min(abs(g) ** 2, .999999)
    total = 10 * np.log10((a * a - p2) / (a * (1 - p2)))
    gi = g / a * np.exp(-2j * 2 * np.pi * f / (C0 * (c["vf"] or .66)) * length)
    return dict(matched=L, total=float(total), swr_load=float(swr(z, c["z0"])), swr_in=float((1 + abs(gi)) / (1 - abs(gi))), z_in=complex(c["z0"] * (1 + gi) / (1 - gi)))


# ------------------------------------------------------------ matching

def part(x, f):
    """A reactance as a part: ("coil", henry) or ("capacitor", farad)."""
    w = 2 * np.pi * f
    return ("coil", x / w) if x > 0 else ("capacitor", -1 / (w * x))


def l_networks(z, z0, f):
    """Every L network of one series and one shunt part that turns the antenna's z into z0. Each is dict(shunt_at, series, shunt,
    text, q): series and shunt are reactances in ohm."""
    R, X, out = z.real, z.imag, []
    if R <= 0:
        raise ValueError("This impedance has no resistance to match")
    if abs(z - z0) / z0 < .02:
        return out
    if R < z0:                                                                  # series part at the antenna, shunt at the line
        q = np.sqrt(z0 / R - 1)
        for s in (1, -1):
            out.append(dict(shunt_at="line", series=float(s * q * R - X), shunt=float(-s * z0 / q), q=float(q)))
    B = -X / (R * R + X * X)
    G = R / (R * R + X * X)
    if G < 1 / z0:                                                              # shunt at the antenna, series part at the line
        q = np.sqrt(1 / (z0 * G) - 1)
        for s in (1, -1):
            b = s * q * G - B
            if abs(b) > 1e-12:
                out.append(dict(shunt_at="antenna", series=float(s * q * z0), shunt=float(-1 / b), q=float(q)))
    for n in out:
        n["parts"] = {}
        for k in ("series", "shunt"):
            if abs(n[k]) < 1e-9:
                continue
            kind, v = part(n[k], f)
            n["parts"][k] = kind, float(v)
        n["text"] = " and ".join(f"{k} {p} {quantity(p, v)}" for k, (p, v) in n["parts"].items()) + f", shunt at the {n['shunt_at']}"
    return out


def through(net, z, f, at):
    """Impedance seen through an L network designed at frequency f, at another frequency `at`."""
    def x(k):
        if k not in net["parts"]:
            return None
        kind, v = net["parts"][k]
        w = 2 * np.pi * at
        return 1j * w * v if kind == "coil" else 1 / (1j * w * v)
    s, p = x("series"), x("shunt")
    s = 0 if s is None else s

    def par(a):
        return a if p is None else a * p / (a + p)
    return par(z + s) if net["shunt_at"] == "line" else par(z) + s


def stresses(net, z, f, power):
    """Peak volts and RMS amps the parts of a network must stand, at `power` watts into it."""
    z0 = through(net, z, f, f).real
    i_line = np.sqrt(power / z0)
    i_ant = np.sqrt(power / z.real)
    if net["shunt_at"] == "line":
        s, v = i_ant, abs(i_line * z0)
    else:
        s, v = i_line, abs(i_ant * z)
    return dict(series_amps=float(s), series_volts=float(s * abs(net["series"]) * np.sqrt(2)), shunt_volts=float(v * np.sqrt(2)), shunt_amps=float(v / abs(net["shunt"])))


def quantity(kind, v):
    if kind == "coil":
        return f"{v * 1e6:.3g} µH" if v > 1e-7 else f"{v * 1e9:.3g} nH"
    return f"{v * 1e12:.4g} pF" if v < 1e-8 else f"{v * 1e9:.3g} nF"


def coil(henry, diameter, wire):
    """(turns, length in m) of a one-layer air coil, wound with wires a wire's width apart. Wheeler's formula, good to about 1%
    when the coil is longer than 0.4 of its diameter."""
    r, uh = diameter / 2 / .0254, henry * 1e6
    p = 2 * wire / .0254
    n = 1.0
    for _ in range(200):                                                        # L = r^2 n^2 / (9 r + 10 l), l = n p
        n = np.sqrt(uh * (9 * r + 10 * n * p)) / r
    return float(n), float(n * p * .0254)


def transformer(z, z0):
    """(impedance ratio rounded to a common one, SWR left after it) for a wideband transformer."""
    best = min((1, 2, 2.25, 4, 6, 9, 16, 49, 64), key=lambda n: swr(z / n, z0))
    return best, float(swr(z / best, z0))


# ------------------------------------------------------------ direct current

# ohm per km at 20 C: copper of 1.724e-8 ohm m (IACS) over the area each gauge is defined to have
def wire_ohms(awg):
    d = .127e-3 * 92 ** ((36 - awg) / 39)
    return 1.7241e-8 / (np.pi * d * d / 4)


def supply(volts, amps, length, awg):
    """Drop in a two-wire lead of `length` metres: dict(volts, percent, watts)."""
    r = 2 * length * wire_ohms(awg)
    return dict(drop=float(r * amps), percent=float(100 * r * amps / volts), heat=float(r * amps ** 2), arrives=float(volts - r * amps))


def gauge(volts, amps, length, most=.03):
    """The thinnest common wire (AWG) that loses no more than `most` of the voltage, or None."""
    return next((g for g in (22, 20, 18, 16, 14, 12, 10, 8, 6, 4, 2) if supply(volts, amps, length, g)["drop"] <= most * volts), None)


FUSES = [.5, 1, 2, 3, 5, 7.5, 10, 15, 20, 25, 30, 40, 50, 60, 80, 100]


def fuse(amps):
    return next((x for x in FUSES if x >= 1.25 * amps), None)


# ------------------------------------------------------------ the wiring diagram

KINDS = {
    "battery": ("Battery", dict(volts=12.8, ah=20.0), "dc"),
    "supply": ("Mains power supply", dict(volts=13.8, amps=25.0), "dc"),
    "fuse": ("Fuse", dict(amps=25.0), "dc"),
    "switch": ("Switch", dict(), "dc"),
    "radio": ("Transmitter or radio", dict(watts=100.0, idle_amps=1.0, efficiency=.45, duty=.3), "both"),
    "amp": ("Power amplifier", dict(gain_db=10.0, efficiency=.5, idle_amps=.5), "both"),
    "meter": ("SWR and power meter", dict(loss_db=.1), "rf"),
    "filter": ("Filter", dict(loss_db=.5), "rf"),
    "attenuator": ("Attenuator", dict(loss_db=3.0), "rf"),
    "tuner": ("Antenna tuner", dict(loss_db=.3, most_swr=10.0), "rf"),
    "coax": ("Feed line", dict(cable="LMR-400", metres=15.0), "rf"),
    "arrester": ("Lightning arrester", dict(loss_db=.1), "rf"),
    "balun": ("Balun or transformer", dict(ratio=1.0, loss_db=.2), "rf"),
    "antenna": ("Antenna", dict(), "rf"),
    "ground": ("Ground rod", dict(), "earth"),
}


@dataclass
class Block:
    kind: str
    x: float = 0.0
    y: float = 0.0
    values: dict = field(default_factory=dict)
    name: str = ""

    def get(self, k):
        return self.values.get(k, KINDS[self.kind][1].get(k))


@dataclass
class Wiring:
    """Blocks and the wires between them: (from, to, kind, metres, AWG); kind is "rf", "dc" or "earth"."""
    blocks: list = field(default_factory=list)
    links: list = field(default_factory=list)

    @staticmethod
    def standard():
        w = Wiring([Block(k, x, y) for k, x, y in (("supply", 0, 130), ("fuse", 170, 130), ("radio", 170, 0), ("meter", 340, 0), ("coax", 510, 0), ("arrester", 680, 0),
                                                   ("balun", 850, 0), ("antenna", 1020, 0), ("ground", 680, 130))])
        w.links = [[0, 1, "dc", 1.0, 10], [1, 2, "dc", 1.5, 10], [2, 3, "rf", 0, 0], [3, 4, "rf", 0, 0], [4, 5, "rf", 0, 0], [5, 6, "rf", 0, 0], [6, 7, "rf", 0, 0], [5, 8, "earth", 2.0, 6]]
        return w

    def to_dict(self):
        return dict(blocks=[dict(b.__dict__) for b in self.blocks], links=[list(x) for x in self.links])

    @staticmethod
    def from_dict(d):
        return Wiring([Block(**b) for b in d["blocks"]], [list(x) for x in d["links"]])

    def remove(self, i):
        self.blocks.pop(i)
        self.links = [[a - (a > i), b - (b > i), *r] for a, b, *r in self.links if i not in (a, b)]

    def join(self, a, b):
        """Wire two blocks together with the kind of wire they share. Returns the kind."""
        if a == b or any({a, b} == {x[0], x[1]} for x in self.links):
            raise ValueError("These two are joined already" if a != b else "Choose two different blocks")
        ka, kb = KINDS[self.blocks[a].kind][2], KINDS[self.blocks[b].kind][2]
        if "earth" in (ka, kb):
            kind = "earth"
        elif ka == "both" and kb == "both":
            kind = "rf"
        elif {ka, kb} == {"dc", "rf"}:
            raise ValueError("A power lead cannot be joined to a radio-frequency part")
        else:
            kind = "dc" if "dc" in (ka, kb) else "rf"
        self.links.append([a, b, kind, 1.5 if kind != "rf" else 0.0, 12 if kind == "dc" else 6 if kind == "earth" else 0])
        return kind

    def chain(self):
        """Numbers of the blocks from the radio to the antenna along the radio-frequency wires, or None where they are not joined."""
        start = next((i for i, b in enumerate(self.blocks) if b.kind == "radio"), None)
        if start is None:
            return None
        paths = [[start]]
        while paths:
            p = paths.pop(0)
            if self.blocks[p[-1]].kind == "antenna":
                return p
            for a, b, k, *_ in self.links:
                if k == "rf":
                    for u, v in ((a, b), (b, a)):
                        if u == p[-1] and v not in p:
                            paths.append(p + [v])
        return None


def run(w, f, z, gain=0.0, duty=None):
    """Follow the power from the radio to the antenna, and the current from the source to the radio. z: the antenna's impedance."""
    out = dict(steps=[], problems=[], notes=[])
    path = w.chain()
    if path is None:
        out["problems"].append("The radio is not joined to the antenna")
        return out
    B = [w.blocks[i] for i in path]
    if "coax" not in [b.kind for b in B]:
        out["notes"].append("There is no feed line between the radio and the antenna")
    # impedances, from the antenna back
    zs, loss = [None] * len(B), [0.0] * len(B)
    q = complex(z)
    for i in range(len(B) - 1, -1, -1):
        b = B[i]
        if b.kind == "balun":
            q = q / max(b.get("ratio"), 1e-6)
            loss[i] = b.get("loss_db")
        elif b.kind == "coax":
            r = line_loss(b.get("cable"), f, b.get("metres"), q)
            loss[i], q = r["total"], r["z_in"]
            if cables()[b.get("cable")]["vf"] is None:
                out["notes"].append(f"{b.get('cable')}: the velocity factor is not in the table, so 0.66 is assumed")
            out["line"] = r
        elif b.kind == "tuner":
            s = float(swr(q, 50))
            if s > b.get("most_swr"):
                out["problems"].append(f"The tuner sees an SWR of {s:.1f}, more than the {b.get('most_swr'):g} it can match")
            else:
                out["tuner"] = l_networks(q, 50.0, f)
                q = 50 + 0j
            loss[i] = b.get("loss_db")
        elif b.kind not in ("radio", "amp", "antenna"):
            loss[i] = b.get("loss_db") or 0.0
        zs[i] = q
    p = B[0].get("watts")
    s0 = float(swr(zs[1] if len(zs) > 1 else z, 50))
    out["swr_radio"] = s0
    amps_needed = []
    for i, b in enumerate(B):
        if b.kind == "radio":
            amps_needed.append((path[i], p, p / max(b.get("efficiency"), .01), b.get("idle_amps"), duty if duty is not None else b.get("duty")))
        elif b.kind == "amp":
            p0, p = p, p * 10 ** (b.get("gain_db") / 10)
            amps_needed.append((path[i], p, (p - p0) / max(b.get("efficiency"), .01), b.get("idle_amps"), duty if duty is not None else B[0].get("duty")))
        else:
            p = p * 10 ** (-loss[i] / 10)
        out["steps"].append(dict(block=path[i], name=b.name or KINDS[b.kind][0], loss=float(loss[i]), watts=float(p), swr=float(swr(zs[i], 50))))
    out["antenna_watts"] = float(p)
    out["eirp"] = float(p * 10 ** (gain / 10))
    out["erp"] = out["eirp"] / 10 ** .215
    if s0 > 2:
        out["notes"].append(f"The radio sees an SWR of {s0:.1f}. Many radios lower their power above 2: add a tuner, or match the antenna")
    _direct(w, amps_needed, out)
    if not any(x[2] == "earth" for x in w.links):
        out["notes"].append("Nothing is joined to a ground rod. An outdoor antenna needs its mast and feed line grounded")
    return out


def _direct(w, needs, out):
    rows = []
    for block, _, draw, idle, duty in needs:
        seen, todo, src = {block: []}, [block], None
        while todo:
            i = todo.pop(0)
            if w.blocks[i].kind in ("battery", "supply"):
                src = i
                break
            for n, (a, b, k, *_) in enumerate(w.links):
                if k == "dc":
                    for u, v in ((a, b), (b, a)):
                        if u == i and v not in seen:
                            seen[v] = seen[i] + [n]
                            todo.append(v)
        name = w.blocks[block].name or KINDS[w.blocks[block].kind][0]
        if src is None:
            out["problems"].append(f"{name} is not joined to a power source")
            continue
        V = w.blocks[src].get("volts")
        I = draw / V + idle
        drop = sum(supply(V, I, w.links[n][3], int(w.links[n][4]))["drop"] for n in seen[src])
        rows.append(dict(block=block, name=name, source=src, volts=V, peak=float(I), mean=float(draw / V * duty + idle), drop=float(drop), fuse=fuse(I),
                         fused=any(w.blocks[i].kind == "fuse" for n in seen[src] for i in w.links[n][:2])))
        for n in seen[src]:
            for i in w.links[n][:2]:
                if w.blocks[i].kind == "fuse" and w.blocks[i].get("amps") < I:
                    out["problems"].append(f"The {w.blocks[i].get('amps'):g} A fuse is smaller than the {I:.1f} A that {name} draws")
        if drop > .05 * V:
            out["problems"].append(f"The leads to {name} lose {drop:.2f} V ({drop / V:.0%}): use thicker or shorter wire")
        if not rows[-1]["fused"]:
            out["problems"].append(f"There is no fuse between the power source and {name}")
    out["dc"] = rows
    for i, b in enumerate(w.blocks):
        mine = [r for r in rows if r["source"] == i]
        if not mine:
            continue
        peak, mean = sum(r["peak"] for r in mine), sum(r["mean"] for r in mine)
        if b.kind == "supply" and peak > b.get("amps"):
            out["problems"].append(f"The power supply gives {b.get('amps'):g} A, and {peak:.1f} A is needed while sending")
        if b.kind == "battery":
            out["hours"] = float(b.get("ah") * .8 / max(mean, 1e-9))
            out["notes"].append("Battery time is worked out for 80% of its capacity, at the radio's share of sending time")


# ------------------------------------------------------------ parts

SUPPLIERS = {"McMaster-Carr": "https://www.mcmaster.com/products/{q}/", "Digi-Key": "https://www.digikey.com/en/products/result?keywords={q}",
             "Mouser": "https://www.mouser.com/c/?q={q}"}


def search_link(supplier, text):
    """The supplier's own search page, to open in a browser."""
    q = urllib.parse.quote(text.lower().replace(" ", "-") if supplier == "McMaster-Carr" else text)
    return SUPPLIERS[supplier].format(q=q)


def parts(design, wiring=None, spare=.05, unit="m", wall=.058 * .0254):
    """Everything to buy: [dict(item, size, number, length, note, search, supplier)]. Lengths include `spare`."""
    from .params import show
    m, rows = design.model(), {}

    def put(item, size, length=None, note="", search="", supplier="McMaster-Carr", n=1):
        k = (item, size, note)
        r = rows.setdefault(k, dict(item=item, size=size, number=0, length=0.0 if length is not None else None, note=note, search=search, supplier=supplier))
        r["number"] += n
        if length is not None:
            r["length"] += length * n * (1 + spare)
    for w in m.wires:
        alu = "lumin" in w.material
        steps = [(L, r, 1) for L, r in w.taper] if w.one_side else [(L * 2 if i == 0 else L, r, 1 if i == 0 else 2) for i, (L, r) in enumerate(w.taper)]
        for L, r, n in (steps if w.taper else [(w.length(), w.r, 1)]):
            rod = 2 * r < .004
            size = f"{show(2 * r, unit)} across"
            if rod:
                put(f"{w.material} wire", size, L * n, "Total length", f"{w.material.split(' ')[0]} wire {2 * r * 1000:.2g} mm", n=1)
            else:
                name = ("aluminum 6061 round tube " if alu else w.material.lower() + " round tube ") + f"{2 * r / .0254:.4g} in OD"
                put(f"{w.material} tube", size, L, f"Pieces of {show(L, unit)}" + (f", wall {show(wall, unit)} assumed" if alu else ""), name, n=n)
    for a, b, r in m.boom:
        put("Boom tube", f"{show(2 * r, unit)} across", float(np.linalg.norm(np.subtract(b, a))), "", f"aluminum 6061 round tube {2 * r / .0254:.4g} in OD")
        put("Element to boom clamp or plate", f"for a {show(2 * r, unit)} boom", None, "One for each element", "tube clamp", n=len(m.wires))
    for x in m.lines:
        put("Phasing line", f"{x.z0:.4g} ohm", x.length or float(np.linalg.norm(np.subtract(m.wires[x.a].a, m.wires[x.b].a))), "Crossed once" if x.crossed else "", "copper wire bare")
    for x in m.loads:
        for k, v in (("coil", x.l), ("capacitor", x.c)):
            if v:
                put(f"Loading {k}", quantity(k, v), None, "Check its voltage and current rating", f"{'inductor' if k == 'coil' else 'rf capacitor high voltage'} {quantity(k, v)}", "Digi-Key")
    put("Feed point insulator or box", "", None, "", "weatherproof enclosure")
    if wiring:
        for b in wiring.blocks:
            t, v = KINDS[b.kind][0], b.values
            if b.kind == "coax":
                put(f"Feed line {b.get('cable')}", "", b.get("metres"), "", f"{b.get('cable')} coaxial cable", "Digi-Key")
                put("Coax plug", f"for {b.get('cable')}", None, "PL-259, N or as your radio needs", f"coax connector for {b.get('cable')}", "Mouser", 2)
            elif b.kind == "fuse":
                put("Fuse and holder", f"{b.get('amps'):g} A", None, "", f"blade fuse {b.get('amps'):g}A holder", "Digi-Key")
            elif b.kind != "antenna":
                d = {**KINDS[b.kind][1], **v}
                put(b.name or t, ", ".join(f"{x:g} {n}" for n, x in (("V", d.get("volts")), ("Ah", d.get("ah")), ("A", d.get("amps")), ("W", d.get("watts"))) if x), None, "",
                    {"ground": "copper ground rod", "supply": f"power supply {d.get('volts', 13.8):g}V {d.get('amps', 20):g}A", "battery": "LiFePO4 battery 12.8V"}.get(b.kind, t.lower()),
                    "McMaster-Carr" if b.kind == "ground" else "Digi-Key")
        for a, b, k, L, g in wiring.links:
            if k in ("dc", "earth") and L:
                put("Power lead, two wires" if k == "dc" else "Ground wire", f"{int(g)} AWG copper", L, "Total length", f"{int(g)} AWG stranded copper wire")
    return list(rows.values())


def save_parts(rows, path, unit="m"):
    """A parts list as CSV, with a search link for each supplier."""
    from .params import show
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Item", "Size", "Number", "Total length", "Note", *[f"Search {s}" for s in SUPPLIERS]])
        for r in rows:
            w.writerow([r["item"], r["size"], r["number"], show(r["length"], unit) if r["length"] else "", r["note"], *[search_link(s, r["search"]) for s in SUPPLIERS]])
