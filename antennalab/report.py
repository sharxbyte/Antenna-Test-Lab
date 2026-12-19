"""The printable report of one antenna: sizes and cut lengths, match, pattern, exposure study, the user's own measurements
and a self-audit worksheet.

The worksheet is a record the station keeps for itself. It is not a certificate, and the FCC neither issues nor approves
it: 47 CFR 1.1307(b) asks the licensee to make sure the station complies, and this helps keep that record.
"""
from __future__ import annotations

import datetime as dt
import html

from . import __version__, legal, nec, params, safety

# the user's own checks of the real antenna, typed in the window: (key, label, hint)
MEASURED = [
    ("m_date", "Date measured", ""),
    ("m_meter", "Analyser or meter, and its last calibration", "such as NanoVNA-H4, calibrated at the feed point today"),
    ("m_feed", "Feed line as installed", "type and length"),
    ("m_height", "Height as installed", ""),
    ("m_freq", "Frequency of lowest SWR, measured", ""),
    ("m_swr", "SWR measured at the design frequency", ""),
    ("m_field", "Field strength readings", "distance, direction, height, reading, meter"),
    ("m_notes", "Other notes", ""),
]
AUDIT = [
    ("a_where", "Station address or location", ""),
    ("a_who", "Evaluated by", ""),
    ("a_method", "How it was evaluated", "calculation with this program, measurement, or both"),
    ("a_public", "Every place the public can reach is beyond the public distance", "yes / no / what was done"),
    ("a_work", "Where the controlled limit is used, how access is controlled", "fence, signs, people trained"),
    ("a_implant", "People with implants or metal in the body who may come near have been told to ask their doctor", "yes / no / not applicable"),
    ("a_review", "Next review, or what change would need a new one", "more power, new antenna, new band"),
    ("a_sign", "Signature and date", ""),
]
NOT_CERT = ("This worksheet is a self-audit record for your own files. It is not a certificate, it is not issued, reviewed or "
            "approved by the FCC or any other authority, and filling it in does not show that a station complies. "
            "The licensee is responsible for compliance (47 CFR 1.1307(b)).")


def _e(x):
    return html.escape(str(x))


def _len(m, unit):
    return params.show(m, unit)


def _is_length(formula):
    """The same rule the design tab uses: a size written with a unit or with wavelength is a length."""
    return any(u in formula for u in ("wavelength", "in", "mm", "cm", " m", "ft"))


def build(design, checks, unit="m", callsign="", setup=None, progress=None, stop=None):
    """Solve the antenna, run the exposure study and return the report as one HTML page."""
    r = nec.of(design)
    q = nec.facts(r)
    m = design.model()
    grounded = design.ground != "free"
    s = setup or safety.Setup()
    ex = safety.study(r, design.power, grounded, s, progress=progress, stop=stop)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    H = [f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{_e(design.name)}: report</title>",
         "<style>body{font:14px/1.45 system-ui,sans-serif;max-width:900px;margin:2em auto;color:#111}"
         "table{border-collapse:collapse;width:100%;margin:.5em 0 1.2em}td,th{border:1px solid #999;padding:4px 8px;text-align:left;vertical-align:top}"
         "th{background:#eee}.warn{border:2px solid #b00;padding:8px 12px;background:#fff4f4}.blank{height:2.2em}"
         "h2{border-bottom:2px solid #333;margin-top:1.8em}@media print{h2{page-break-after:avoid}.page{page-break-before:always}}</style></head><body>",
         f"<h1>{_e(design.name)}</h1><p>Antenna Test Lab {__version__}, {now}" + (f", station {_e(callsign)}" if callsign else "") + "</p>",
         f"<p class='warn'><b>Reference only.</b> {_e(legal.SHORT)}</p>"]
    H.append("<h2>Antenna</h2><table>")
    for k, v in (("Style", design.kind), ("Frequency", f"{design.freq / 1e6:.6g} MHz"), ("Power", f"{design.power:g} W"),
                 ("Ground", design.ground + (f", {design.earth}" if design.ground == "real" else "")),
                 ("Feed point", f"{r.z[0].real:.1f} {'+' if r.z[0].imag >= 0 else '−'} j{abs(r.z[0].imag):.1f} Ω"), (f"SWR against {design.z0:g} Ω", f"{r.swr:.2f}"),
                 ("Gain", f"{q['gain']:.2f} dBi, {q['elevation']:.0f}° above the horizon, bearing {q['phi']:.0f}°"), ("Front to back", f"{q['front_back']:.1f} dB"),
                 ("Efficiency", "not worked out" if r.efficiency is None else f"{r.efficiency:.0%}")):
        H.append(f"<tr><th>{_e(k)}</th><td>{_e(v)}</td></tr>")
    H.append("</table><h3>Sizes</h3><table><tr><th>Name</th><th>Value</th><th>As written</th></tr>")
    vals = design.values()
    for k, v in design.params.items():
        x = vals.get(k)
        H.append(f"<tr><td>{_e(k)}</td><td>{_e(_len(x, unit) if _is_length(v) and isinstance(x, (int, float)) else f'{x:.6g}' if isinstance(x, (int, float)) else x)}</td><td>{_e(v)}</td></tr>")
    H.append("</table><h3>Cut list</h3><table><tr><th>Part</th><th>Length</th><th>Radius</th><th>Material</th></tr>")
    for w in m.wires:
        H.append(f"<tr><td>{_e(w.name)}</td><td>{_e(_len(w.length(), unit))}</td><td>{_e(_len(w.r, unit))}</td><td>{_e(w.material)}</td></tr>")
    H.append("</table><p>Cut lengths are the modelled lengths. Add what each joint, clamp and bend takes, and trim to the measured SWR.</p>")

    H.append("<h2 class='page'>Exposure study</h2>")
    H.append(f"<p class='warn'><b>Implants and metal in the body.</b> {_e(safety.WARNING)}</p>")
    g = ex["groups"]
    if not g:
        H.append("<p>" + "<br>".join(_e(n) for n in ex["notes"]) + "</p>")
    else:
        H.append("<table><tr><th>Who</th><th>Keep at least this far from every part of the antenna</th><th>On the ground, from the foot of the mast</th><th>Basis</th></tr>")
        for key, name, why in safety.GROUPS:
            x = g.get(key)
            if not x:
                continue
            H.append(f"<tr><td><b>{_e(name)}</b></td><td>{_e(_len(x['keep'], unit))}</td><td>{_e(_len(x['floor'], unit) if x['floor'] else 'nowhere above the limit')}</td><td>{_e(why)}</td></tr>")
        H.append("</table><p>Margins: metal in the body, " + f"{s.metal:g}"+ " times below the public limit in power; powered implants, " + f"{s.device:g}"
                 + " times below it, at full power, and never closer than the distance device makers print for radios of this power.</p><ul>"
                 + "".join(f"<li>{_e(n)}</li>" for n in ex["notes"]) + "</ul>")

    H.append("<h2 class='page'>Measured on the real antenna</h2><p>Typed by the user; the program has not checked these.</p><table>")
    for k, n, hint in MEASURED:
        v = checks.get(k, "")
        H.append(f"<tr><th style='width:38%'>{_e(n)}</th><td class='blank'>{_e(v) if v else '<span style=color:#888>' + _e(hint) + '</span>'}</td></tr>")
    H.append("</table>")
    H.append(f"<h2 class='page'>RF exposure self-audit worksheet</h2><p class='warn'>{_e(NOT_CERT)}</p><table>")
    for k, n, hint in AUDIT:
        v = checks.get(k, "")
        H.append(f"<tr><th style='width:38%'>{_e(n)}</th><td class='blank'>{_e(v) if v else '<span style=color:#888>' + _e(hint) + '</span>'}</td></tr>")
    H.append("</table>")
    H.append("<h2 class='page'>Read this first</h2>" + legal.html(False) + "</body></html>")
    return "".join(H)
