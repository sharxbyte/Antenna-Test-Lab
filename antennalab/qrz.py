"""Callsign lookup at QRZ.com, through its XML data service.

The service: sign in with a QRZ username and password and get a session key, then look up callsigns with the key.
A full record (place, grid, licence class) needs a QRZ XML subscription; without one QRZ sends less and says so.

Source of the request and reply format, since QRZ's own pages (https://www.qrz.com/page/current_spec.html) refuse
automated reading: the open-source client pyhamtools, pyhamtools/lookuplib.py (dh1tw/pyhamtools on GitHub, read
2026-12-19), functions _get_qrz_session_key, _request_callsign_info_from_qrz and _lookup_qrz_callsign:
  - https://xmldata.qrz.com/xml/1.3.3/?username=..&password=..&agent=..   (sign in)
  - https://xmldata.qrz.com/xml/1.3.3/?s=<key>&callsign=..                (look up)
  - reply <QRZDatabase><Session><Key/> or <Error/></Session><Callsign>..</Callsign></QRZDatabase>
  - Error text "Not found" means no such callsign; "Session Timeout" or "Invalid session key" means sign in again.
Check this against the specification page once a person can open it in a browser (docs/RESEARCH_PAGES_TO_OPEN.md).

The password goes only to QRZ, over HTTPS, and is kept in Windows' credential store (keyring), never in a project
file, the program's settings or a log. The session key stays in memory.
"""
from __future__ import annotations

import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from . import __version__

URL = "https://xmldata.qrz.com/xml/1.3.3/"
AGENT = f"AntennaTestLab{__version__}"
SERVICE = "Antenna Test Lab: QRZ.com"          # the name the password is kept under in the credential store
TIMEOUT = 15                                    # seconds
CALL = re.compile(r"^[A-Za-z0-9/]{3,16}$")

# Fields of <Callsign> the program keeps, with how each is read (names as pyhamtools parses them).
TEXT = ("call", "fname", "name", "addr2", "state", "county", "country", "grid", "class", "geoloc", "efdate", "expdate", "TimeZone", "land")
NUMBER = ("lat", "lon")
WHOLE = ("dxcc", "cqzone", "ituzone")


class QrzError(Exception):
    """QRZ refused or could not be reached. The text is QRZ's own, or says what failed."""


class NotFound(QrzError):
    """QRZ has no such callsign."""


class LoginFailed(QrzError):
    """QRZ did not give a session key: wrong name or password, or no access."""


def _bare(tag):
    return tag.rsplit("}", 1)[-1]


def parse(text):
    """(session, callsign) from a reply: two dicts of the child elements' text, namespace dropped.
    callsign is None when the reply holds no <Callsign>."""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise QrzError(f"QRZ sent a reply that is not XML ({e})") from None
    if _bare(root.tag) != "QRZDatabase":
        raise QrzError(f"QRZ sent <{_bare(root.tag)}>, not <QRZDatabase>")
    parts = {}
    for child in root:
        parts[_bare(child.tag)] = {_bare(g.tag): (g.text or "").strip() for g in child}
    if "Session" not in parts:
        raise QrzError("QRZ's reply has no <Session>")
    return parts["Session"], parts.get("Callsign")


def record(raw):
    """The fields the program uses, typed: lat and lon in degrees, zones as whole numbers. Missing ones are left out.
    The street address and e-mail are not kept."""
    out = {}
    for k in TEXT:
        if raw.get(k):
            out[k] = raw[k]
    for k in NUMBER:
        try:
            out[k] = float(raw[k])
        except (KeyError, ValueError):
            pass
    for k in WHOLE:
        try:
            out[k] = int(raw[k])
        except (KeyError, ValueError):
            pass
    return out


def who(rec):
    """One line for the window: callsign, name, place and grid, from what QRZ sent."""
    name = " ".join(x for x in (rec.get("fname"), rec.get("name")) if x)
    place = ", ".join(x for x in (rec.get("addr2"), rec.get("state"), rec.get("country")) if x)
    bits = [rec.get("call", "?").upper(), name, place, f"grid {rec['grid']}" if rec.get("grid") else ""]
    if "lat" in rec and "lon" in rec:
        bits.append(f"{rec['lat']:.4f}°, {rec['lon']:.4f}°" + (f" (place from {rec['geoloc']})" if rec.get("geoloc") else ""))
    return ", ".join(b for b in bits if b)


class Client:
    """One QRZ account. opener is urllib's urlopen, or a stand-in for tests."""

    def __init__(self, username, password, opener=urllib.request.urlopen):
        if not username or not password:
            raise LoginFailed("Set your QRZ username and password in Help → Station settings")
        self.username, self._password, self.open = username, password, opener
        self.key, self.session = None, {}

    def _get(self, params):
        q = urllib.request.Request(URL + "?" + urllib.parse.urlencode(params), headers={"User-Agent": AGENT})
        try:
            with self.open(q, timeout=TIMEOUT) as r:
                return r.read().decode("utf-8", "replace")
        except OSError as e:                      # URLError and HTTPError are OSErrors; neither names the address
            raise QrzError(f"Could not reach QRZ.com: {getattr(e, 'reason', e)}") from None

    def login(self):
        """Sign in; returns the session dict (Key, and Message, SubExp, Count when QRZ sends them)."""
        s, _ = parse(self._get(dict(username=self.username, password=self._password, agent=AGENT)))
        if not s.get("Key"):
            raise LoginFailed(s.get("Error") or "QRZ gave no session key")
        self.key, self.session = s["Key"], s
        return s

    def lookup(self, call):
        """The record of a callsign, from record(). Signs in first if needed, and once more if the session ran out."""
        call = call.strip()
        if not CALL.match(call):
            raise QrzError(f"{call!r} is not a callsign")
        for again in (False, True):
            if self.key is None:
                self.login()
            s, c = parse(self._get(dict(s=self.key, callsign=call)))
            err = s.get("Error", "")
            if err and re.search("not found", err, re.I):
                raise NotFound(err)
            if err and re.search("session timeout|invalid session key", err, re.I) and not again:
                self.key = None
                continue
            if err:
                raise QrzError(err)
            if c is None:
                raise QrzError("QRZ's reply has no <Callsign>")
            self.session = s
            return record(c)
        raise QrzError("QRZ kept refusing the session key")

    def note(self):
        """QRZ's message about the account, such as a subscription needed for the full record, or ''."""
        return self.session.get("Message", "")


# ---------------------------------------------------------------- the password, in Windows' credential store
def keep_password(username, password):
    import keyring
    keyring.set_password(SERVICE, username, password)


def password(username):
    """The kept password, or None."""
    import keyring
    return keyring.get_password(SERVICE, username) if username else None


def forget_password(username):
    """Remove a kept password; nothing happens if there is none."""
    import keyring
    from keyring.errors import PasswordDeleteError
    try:
        keyring.delete_password(SERVICE, username)
    except PasswordDeleteError:
        pass
