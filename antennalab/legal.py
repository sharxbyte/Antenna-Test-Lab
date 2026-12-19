"""What every user must know before relying on an answer. Shown at the first start, in About, in reports and by the installer.

A safety notice and a statement of the licence's own disclaimer (GPL-3.0, sections 15 and 16), not a further condition on it:
the GPL does not allow extra restrictions. Have a lawyer read it before selling the program.
"""
VERSION = 1                                  # raise it when the text changes: users are then asked again

SHORT = ("For reference only. Check every result yourself, and make sure your station is safe and legal where you are. "
         "No warranty; use at your own risk.")

POINTS = [
    ("Use it as a reference, not as proof.", "Results are calculations from simplified models and from tables that may be wrong, old or incomplete. Measure and check before you build, climb, connect or transmit."),
    ("You are responsible for safety.", "Antennas, masts, power lines, lightning, mains voltage and radio-frequency fields can injure or kill. Use qualified people for structural, electrical and medical questions."),
    ("People with implants need medical advice.", "The program's distances for pacemakers, other implants and metal in the body are its own cautious estimates. Only a doctor and the maker of the device can say what is safe."),
    ("You are responsible for the law.", "Licences, frequencies, power, exposure limits, building and zoning rules differ by country, state and town, and they change. The rules shown are for the United States, read in December 2026, and are not legal advice."),
    ("No warranty, no liability.", "The program is provided as is, without warranty of any kind, to the extent the law allows. Its authors and contributors are not liable for any injury, damage, loss, fine or claim that comes from using it or from being unable to use it."),
    ("Hold harmless.", "By relying on its results you accept these risks yourself, and you agree, as far as the law allows, not to hold the authors and contributors responsible for what comes of it."),
]


def html(title=True):
    return ("<h3>Read this first</h3>" if title else "") + "".join(f"<p><b>{a}</b> {b}</p>" for a, b in POINTS)


def text():
    return "\n\n".join(f"{a} {b}" for a, b in POINTS)
