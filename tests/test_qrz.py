"""QRZ.com lookup against a stand-in server and an in-memory password store: nothing here reaches QRZ or Windows' store.
The replies are made up in the shape antennalab/qrz.py describes (from pyhamtools); they are not copies of real QRZ replies."""
import io
import urllib.error
import urllib.parse

import keyring
import pytest
from keyring.backend import KeyringBackend

from antennalab import qrz

NS = 'xmlns="http://xmldata.qrz.com" version="1.33"'
KEY = f'<QRZDatabase {NS}><Session><Key>abc123</Key><Count>5</Count><SubExp>non-subscriber</SubExp></Session></QRZDatabase>'
BAD = f'<QRZDatabase {NS}><Session><Error>Username/password incorrect</Error></Session></QRZDatabase>'
OUT = f'<QRZDatabase {NS}><Session><Error>Session Timeout</Error></Session></QRZDatabase>'
GONE = f'<QRZDatabase {NS}><Session><Key>abc123</Key><Error>Not found: XX0XXX</Error></Session></QRZDatabase>'
REC = (f'<QRZDatabase {NS}><Callsign><call>W1AW</call><fname>Hiram Percy</fname><name>Maxim Station</name>'
       '<addr1>225 Main St</addr1><addr2>Newington</addr2><state>CT</state><country>United States</country>'
       '<lat>41.714775</lat><lon>-72.727260</lon><grid>FN31pr</grid><geoloc>user</geoloc><class>C</class>'
       '<email>someone@example.org</email><cqzone>5</cqzone><ituzone>8</ituzone><dxcc>291</dxcc></Callsign>'
       '<Session><Key>abc123</Key><Message>A subscription is needed for the full record</Message></Session></QRZDatabase>')


class Server:
    """Answers each request with the next reply, and keeps the requests' parameters."""

    def __init__(self, *replies):
        self.replies, self.asked, self.agents = list(replies), [], []

    def __call__(self, req, timeout):
        assert req.full_url.startswith("https://xmldata.qrz.com/xml/") and timeout > 0
        self.asked.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(req.full_url).query)))
        self.agents.append(req.get_header("User-agent"))
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return io.BytesIO(r.encode())


class Memory(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.kept = {}

    def set_password(self, service, username, password):
        self.kept[service, username] = password

    def get_password(self, service, username):
        return self.kept.get((service, username))

    def delete_password(self, service, username):
        from keyring.errors import PasswordDeleteError
        if (service, username) not in self.kept:
            raise PasswordDeleteError("none")
        del self.kept[service, username]


@pytest.fixture
def store():
    old = keyring.get_keyring()
    m = Memory()
    keyring.set_keyring(m)
    yield m
    keyring.set_keyring(old)


def test_reply_reader_drops_namespace_and_street():
    s, c = qrz.parse(REC)
    assert s["Key"] == "abc123" and c["call"] == "W1AW"
    r = qrz.record(c)
    assert r["lat"] == pytest.approx(41.714775) and r["lon"] == pytest.approx(-72.72726) and r["cqzone"] == 5
    assert "addr1" not in r and "email" not in r                          # street and e-mail are not kept
    assert "FN31pr" in qrz.who(r) and "Newington" in qrz.who(r)
    with pytest.raises(qrz.QrzError):
        qrz.parse("<html>Cloudflare</html>")
    with pytest.raises(qrz.QrzError):
        qrz.parse("not xml")


def test_login_and_lookup():
    srv = Server(KEY, REC)
    c = qrz.Client("N0CALL", "secret", srv)
    r = c.lookup("w1aw")
    assert r["grid"] == "FN31pr" and "subscription" in c.note()
    assert srv.asked[0] == dict(username="N0CALL", password="secret", agent=qrz.AGENT)
    assert srv.asked[1] == dict(s="abc123", callsign="w1aw")
    assert all(a == qrz.AGENT for a in srv.agents)
    srv.replies.append(REC)
    c.lookup("W1AW")                                                        # the key is used again: no second sign-in
    assert "username" not in srv.asked[2]


def test_session_runs_out_once():
    srv = Server(KEY, OUT, KEY, REC)
    assert qrz.Client("N0CALL", "secret", srv).lookup("W1AW")["call"] == "W1AW"
    assert "username" in srv.asked[2]                                       # signed in again, then looked up again
    srv = Server(KEY, OUT, KEY, OUT)
    with pytest.raises(qrz.QrzError, match="Session Timeout"):
        qrz.Client("N0CALL", "secret", srv).lookup("W1AW")


def test_refusals_say_what_qrz_said_and_never_the_password():
    with pytest.raises(qrz.LoginFailed, match="incorrect"):
        qrz.Client("N0CALL", "secret", Server(BAD)).lookup("W1AW")
    with pytest.raises(qrz.NotFound):
        qrz.Client("N0CALL", "secret", Server(KEY, GONE)).lookup("XX0XXX")
    with pytest.raises(qrz.QrzError) as e:
        qrz.Client("N0CALL", "secret", Server(urllib.error.URLError("no route"))).lookup("W1AW")
    assert "secret" not in str(e.value) and "no route" in str(e.value)
    with pytest.raises(qrz.QrzError) as e:
        qrz.Client("N0CALL", "secret", Server(urllib.error.HTTPError(qrz.URL + "?password=secret", 503, "Busy", {}, None))).lookup("W1AW")
    assert "secret" not in str(e.value)
    with pytest.raises(qrz.LoginFailed):
        qrz.Client("", "", Server())
    with pytest.raises(qrz.QrzError, match="not a callsign"):
        qrz.Client("N0CALL", "secret", Server()).lookup("W1AW; rm")


def test_password_store(store):
    qrz.keep_password("N0CALL", "secret")
    assert qrz.password("N0CALL") == "secret" and store.kept[qrz.SERVICE, "N0CALL"] == "secret"
    qrz.forget_password("N0CALL")
    qrz.forget_password("N0CALL")                                           # twice is fine
    assert qrz.password("N0CALL") is None and qrz.password("") is None


from tests.test_window import win  # noqa: E402,F401  (the same window fixture)


def test_settings_and_map_lookups(win, store, monkeypatch):
    from antennalab.check import spin
    from antennalab.ui import help as h
    app, w = win
    d = h.Settings(w, w.settings)
    d.user.setText("N0CALL")
    d.pw.setText("secret")
    d.keep.setChecked(False)                                                # typed for this run only
    d._ok()
    assert w.settings.value("qrz_user") == "N0CALL" and qrz.password("N0CALL") is None
    assert "secret" not in str(dict((k, w.settings.value(k)) for k in w.settings.allKeys()))
    assert h.qrz_client(w.settings)._password == "secret"
    d = h.Settings(w, w.settings)
    d.pw.setText("secret")
    d.keep.setChecked(True)
    d._ok()
    assert qrz.password("N0CALL") == "secret" and "N0CALL" not in h._qrz["typed"]

    srv = Server(KEY, REC)
    c = h.qrz_client(w.settings)
    c.open = srv
    w.tabs.set(3)
    spin(app, w)
    m = w.pages[3]
    w.p.site.lat, w.p.site.lon = 41.70, -72.72                              # no fetched map: the centre is typed
    st = w.p.station
    st["others"].append(dict(name="Station 2", x=0.0, y=0.0, height=10.0, design=0, power=5.0, loss=1.0, turn=0.0))
    m._lookup("w1aw", lambda r: m._other_found(st["others"][-1], r))
    spin(app, w)
    o = st["others"][-1]
    assert o["call"] == "W1AW" and o["qrz"]["grid"] == "FN31pr" and "addr1" not in o["qrz"]
    assert o["x"] == pytest.approx(-610, abs=20) and o["y"] == pytest.approx(1640, abs=20), (o, w.status.text())
    m._own_found(qrz.record(qrz.parse(REC)[1]))
    m._go_to(41.714775, -72.72726)
    assert w.p.site.lat == pytest.approx(41.714775) and st["x"] == 0.0
    m.refresh()
    assert len(srv.asked) == 2
