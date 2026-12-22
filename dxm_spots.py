# -*- coding: utf-8 -*-
"""Reiter „Spots“: DX-Cluster, POTA- und SOTA-Aktivierungen, dazu Sonnendaten und Bandbedingungen.

Quellen (alle ohne Anmeldung, im Hintergrund geholt):
  DX-Cluster   DX Summit (dxsummit.fi)            alle 60 s
  DX-Cluster   IZ3MEZ-8 (web.cluster.iz3mez.it, JSON-Feed der letzten 50 Spots; Takt 60 s wie dort empfohlen)
  POTA         api.pota.app (Parks on the Air)     alle 90 s
  SOTA         api2.sota.org.uk (Summits on the Air) alle 120 s
  Sonne        hamqsl.com (N0NBH)                  alle 30 min

Doppelklick auf einen Spot: Rufzeichen (und Locator) als DX-Station; bei FT8/FT4 geht das Funkgerät auf
die Standardfrequenz des Bandes, und Rx steht auf der gemeldeten Tonhöhe, wenn sie im Durchlass liegt."""
import json
import re
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from calendar import timegm

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFont, QIcon
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import dxm_cty

URL = {
    "cluster": "https://www.dxsummit.fi/api/v1/spots?limit=200",
    "iz3mez": "https://web.cluster.iz3mez.it/spots.json",
    "pota": "https://api.pota.app/spot/activator",
    "sota": "https://api2.sota.org.uk/api/spots/50/all",
    "sonne": "https://www.hamqsl.com/solarxml.php",
}
TAKT = {"cluster": 60, "iz3mez": 60, "pota": 90, "sota": 120, "sonne": 1800}
NAME = {"cluster": "DX Summit", "iz3mez": "IZ3MEZ", "pota": "POTA", "sota": "SOTA", "sonne": "Sonne"}
CLUSTER = ("cluster", "iz3mez")              # DX-Cluster-Quellen: gleicher Spot doppelt → nur der neueste
MODI_RE = re.compile(r"\b(FT8|FT4|CW|SSB|USB|LSB|RTTY|PSK31|PSK63|PSK|JS8|FM|AM|MSK144|Q65|JT65|JT9|FST4|SSTV|OLIVIA|VARAC|FREEDV)\b",
                     re.I)
DIGI = {"FT8", "FT4", "RTTY", "PSK", "PSK31", "PSK63", "JS8", "MSK144", "Q65", "JT65", "JT9", "FST4", "OLIVIA", "VARAC", "DATA"}
BEDINGUNG = {"Good": ("gut", "#16a34a", "#ffffff"), "Fair": ("mittel", "#eab308", "#111111"),
             "Poor": ("schlecht", "#dc2626", "#ffffff")}
BAND_GRUPPEN = ["80m-40m", "30m-20m", "17m-15m", "12m-10m"]


# ---------------------------------------------------------------- Lesen (ohne Oberfläche, testbar)
def _zeit(text):
    """„2026-12-04T07:55:52“ oder „2026-12-04 07:55:52“ (UTC) → Sekunden seit 1970."""
    try:
        return float(timegm(time.strptime(str(text)[:19].replace(" ", "T"), "%Y-%m-%dT%H:%M:%S")))
    except Exception:
        return time.time()


def _zahl(x):
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return None


def cluster_lesen(text):
    aus = []
    for s in json.loads(text):
        khz = _zahl(s.get("frequency"))
        call = (s.get("dx_call") or "").strip().upper()
        if not khz or not call:
            continue
        aus.append({"quelle": "cluster", "call": call, "khz": khz, "info": (s.get("info") or "").strip(),
                    "spotter": (s.get("de_call") or "").strip().upper(), "t": _zeit(s.get("time")),
                    "lat": _zahl(s.get("dx_latitude")), "lon": _zahl(s.get("dx_longitude")), "ref": "", "grid": "",
                    "mode": ""})
    return aus


def iz3mez_lesen(text):
    """IZ3MEZ-8: Liste mit spotted, frequency (kHz), spotter, spotter_comment, spot_datetime (UTC), spotted_lat/lon."""
    aus = []
    for s in json.loads(text):
        khz = _zahl(s.get("frequency"))
        call = (s.get("spotted") or "").strip().upper()
        if not khz or not call:
            continue
        aus.append({"quelle": "iz3mez", "call": call, "khz": khz, "info": (s.get("spotter_comment") or "").strip(),
                    "spotter": (s.get("spotter") or "").strip().upper(), "t": _zeit(s.get("spot_datetime")),
                    "lat": _zahl(s.get("spotted_lat")), "lon": _zahl(s.get("spotted_lon")), "ref": "", "grid": "",
                    "mode": ""})
    return aus


def pota_lesen(text):
    aus = []
    for s in json.loads(text):
        khz = _zahl(s.get("frequency"))
        call = (s.get("activator") or "").strip().upper()
        if not khz or not call or s.get("invalid"):
            continue
        ort = ", ".join(x for x in (s.get("name") or "", s.get("locationDesc") or "") if x)
        info = (s.get("reference") or "") + (" " + ort if ort else "")
        if s.get("comments"):
            info += " · " + s["comments"].strip()
        aus.append({"quelle": "pota", "call": call, "khz": khz, "mode": (s.get("mode") or "").upper(),
                    "info": info, "spotter": (s.get("spotter") or "").strip().upper(), "t": _zeit(s.get("spotTime")),
                    "lat": _zahl(s.get("latitude")), "lon": _zahl(s.get("longitude")), "ref": s.get("reference") or "",
                    "grid": (s.get("grid6") or s.get("grid4") or "").strip()})
    return aus


def sota_lesen(text):
    aus = []
    for s in json.loads(text):
        f = _zahl(s.get("frequency"))
        call = (s.get("activatorCallsign") or "").strip().upper()
        if not f or not call:
            continue
        khz = f * 1000.0 if f < 1000 else f                 # SOTA meldet MHz
        ref = "%s/%s" % (s.get("associationCode") or "", s.get("summitCode") or "") if s.get("summitCode") else ""
        info = ref + (" " + s["summitDetails"] if s.get("summitDetails") else "")
        if s.get("comments"):
            info += " · " + s["comments"].strip()
        aus.append({"quelle": "sota", "call": call, "khz": khz, "mode": (s.get("mode") or "").upper(), "info": info.strip(),
                    "spotter": (s.get("callsign") or "").strip().upper(), "t": _zeit(s.get("timeStamp")),
                    "lat": None, "lon": None, "ref": ref, "grid": ""})
    return aus


def sonne_lesen(text):
    """N0NBH solarxml: Werte und Bandbedingungen {(gruppe, 'day'|'night'): 'Good'|'Fair'|'Poor'}."""
    wurzel = ET.fromstring(text.strip().encode("utf-8") if isinstance(text, str) else text)
    d = wurzel.find("solardata")
    if d is None:
        d = wurzel
    werte = {}
    for k in ("updated", "solarflux", "aindex", "kindex", "xray", "sunspots", "solarwind", "geomagfield",
              "signalnoise", "aurora", "muf"):
        x = d.find(k)
        werte[k] = (x.text or "").strip() if x is not None and x.text else ""
    baender = {}
    cc = d.find("calculatedconditions")
    if cc is not None:
        for b in cc.findall("band"):
            baender[(b.get("name"), b.get("time"))] = (b.text or "").strip()
    werte["baender"] = baender
    return werte


def modus_raten(spot, band):
    """Betriebsart: aus dem Spot (POTA/SOTA), aus dem Kommentar oder aus der Frequenz (FT8/FT4-Standard ± 3 kHz)."""
    if spot.get("mode"):
        m = spot["mode"].upper()
        return "SSB" if m in ("USB", "LSB") else m
    m = MODI_RE.search(spot.get("info") or "")
    if m:
        w = m.group(1).upper()
        return "SSB" if w in ("USB", "LSB") else w
    try:
        import dxm_modi
        for mode in ("FT8", "FT4"):
            f = dxm_modi.frequenz(mode, band)
            if f and abs(spot["khz"] * 1000 - f) <= 3000:
                return mode
    except Exception:
        pass
    return ""


def _holen(url):
    try:
        from version import VERSION
    except Exception:
        VERSION = ""
    kopf = {"User-Agent": "WSJT-X-DX-Expedition/%s" % VERSION, "Accept": "*/*"}
    with urllib.request.urlopen(urllib.request.Request(url, headers=kopf), timeout=25) as r:
        roh = r.read(4_000_000)
    return roh.decode("utf-8", "replace")


def _t(text):
    """Übersetzen (Englisch, wenn eingestellt) – für Texte, die nicht über setText laufen."""
    try:
        import dxm_i18n
        return dxm_i18n.tr(text)
    except Exception:
        return text


LESER = {"cluster": cluster_lesen, "iz3mez": iz3mez_lesen, "pota": pota_lesen, "sota": sota_lesen, "sonne": sonne_lesen}


class SpotDienst(QObject):
    """Holt die Quellen im Hintergrund, jede in ihrem Takt (nur die eingeschalteten)."""
    geladen = pyqtSignal(str, object, str)        # quelle, Daten (oder None), Fehlertext

    def __init__(self, app, parent=None):
        super().__init__(parent)
        self.app = app
        self.zuletzt = {}                         # quelle → Zeit des letzten Versuchs
        self.stand = {}                           # quelle → Zeit des letzten Erfolgs
        self.fehler = {}
        self._laeuft = set()
        self._uhr = QTimer(self)
        self._uhr.setInterval(5000)
        self._uhr.timeout.connect(self._takt)
        self.geladen.connect(self._fertig)

    def starten(self):
        self._uhr.start()
        QTimer.singleShot(3000, self._takt)        # kurz nach dem Programmstart

    def an(self, quelle):
        m = self.app.E.m
        return bool(m.get({"cluster": "SpotsCluster", "iz3mez": "SpotsIZ3MEZ", "pota": "SpotsPOTA", "sota": "SpotsSOTA",
                           "sonne": "SonneAn"}[quelle], True))

    def jetzt_laden(self, quelle):
        self.zuletzt[quelle] = 0
        self._takt()

    def _takt(self):
        jetzt = time.time()
        for q in URL:
            if not self.an(q) or q in self._laeuft or jetzt - self.zuletzt.get(q, 0) < TAKT[q]:
                continue
            self.zuletzt[q] = jetzt
            self._laeuft.add(q)
            threading.Thread(target=self._arbeit, args=(q,), daemon=True, name="spots-" + q).start()

    def _arbeit(self, q):
        try:
            daten = LESER[q](_holen(URL[q]))
            self.geladen.emit(q, daten, "")
        except Exception as ex:
            self.geladen.emit(q, None, str(ex)[:120])

    def _fertig(self, q, daten, fehler):
        self._laeuft.discard(q)
        if daten is not None:
            self.stand[q] = time.time()
            self.fehler.pop(q, None)
        else:
            self.fehler[q] = fehler
            try:
                from dxmonitor import log
                log("Spots %s: nicht erreichbar (%s)" % (NAME[q], fehler))
            except Exception:
                pass


# ---------------------------------------------------------------- Reiter
SPALTEN = ["UTC", "Quelle", "Rufzeichen", "kHz", "Band", "Mode", "Land", "Info", "Spotter", "km", "Richtung"]


class SpotsReiter(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        self.spots = {}                            # (quelle, call, band) → spot
        self.sonne = None
        self._gemeldet = {}                        # call → Zeit des letzten Spot-Alarms
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        # --- Sonne und Bandbedingungen ---
        self.sonnen_box = QGroupBox("Sonne und Bandbedingungen (N0NBH, hamqsl.com)")
        sb = QHBoxLayout(self.sonnen_box)
        self.sonnen_text = QLabel("Sonnendaten werden geladen …")
        self.sonnen_text.setWordWrap(True)
        self.sonnen_text.setTextFormat(Qt.RichText)
        sb.addWidget(self.sonnen_text, 1)
        g = QGridLayout()
        g.setHorizontalSpacing(4)
        g.setVerticalSpacing(3)
        self.zellen = {}
        g.addWidget(QLabel(""), 0, 0)
        for i, gr in enumerate(BAND_GRUPPEN):
            k = QLabel(gr.replace("m-", "–").replace("m", " m"))
            k.setAlignment(Qt.AlignCenter)
            k.setStyleSheet("QLabel{font-weight:bold}")
            g.addWidget(k, 0, i + 1)
        for r, (zeit, text) in enumerate((("day", "Tag"), ("night", "Nacht"))):
            g.addWidget(QLabel(text), r + 1, 0)
            for i, gr in enumerate(BAND_GRUPPEN):
                z = QLabel("–")
                z.setAlignment(Qt.AlignCenter)
                z.setMinimumWidth(78)
                z.setStyleSheet("QLabel{border-radius:3px; padding:2px 6px; background:#9ca3af; color:#111111}")
                g.addWidget(z, r + 1, i + 1)
                self.zellen[(gr, zeit)] = z
        sb.addLayout(g)
        lay.addWidget(self.sonnen_box)

        # --- Filter ---
        f = QHBoxLayout()
        self.cbQuelle = {}
        for q, schluessel, tipp in (("cluster", "SpotsCluster", "DX-Cluster über DX Summit (dxsummit.fi), alle 60 s"),
                                    ("iz3mez", "SpotsIZ3MEZ", "DX-Cluster IZ3MEZ-8 (web.cluster.iz3mez.it), die letzten 50 Spots alle 60 s"),
                                    ("pota", "SpotsPOTA", "Parks on the Air: laufende Aktivierungen (api.pota.app), alle 90 s"),
                                    ("sota", "SpotsSOTA", "Summits on the Air: laufende Aktivierungen (sota.org.uk), alle 120 s")):
            cb = QCheckBox(NAME[q])
            cb.setChecked(bool(m.get(schluessel, True)))
            cb.setToolTip(tipp)
            cb.toggled.connect(lambda an, q=q, k=schluessel: self._quelle_umschalten(q, k, an))
            self.cbQuelle[q] = cb
            f.addWidget(cb)
        f.addSpacing(12)
        f.addWidget(QLabel("Band:"))
        self.band = QComboBox()
        self.band.addItem("alle Bänder", "alle")
        self.band.addItem("aktuelles Band", "aktuell")
        for b in ("160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m", "2m"):
            self.band.addItem(b, b)
        self.band.setCurrentIndex(max(0, self.band.findData(m.get("SpotsBand", "alle"))))
        f.addWidget(self.band)
        f.addWidget(QLabel("Mode:"))
        self.mode = QComboBox()
        for text, k in (("alle", "alle"), ("FT8", "FT8"), ("FT4", "FT4"), ("FT8 + FT4", "FT8FT4"),
                        ("Digital", "digi"), ("CW", "CW"), ("SSB", "SSB")):
            self.mode.addItem(text, k)
        self.mode.setCurrentIndex(max(0, self.mode.findData(m.get("SpotsMode", "alle"))))
        f.addWidget(self.mode)
        f.addWidget(QLabel("Alter:"))
        self.alter = QComboBox()
        for minuten in (10, 15, 30, 60):
            self.alter.addItem("%d Min." % minuten, minuten)
        self.alter.setCurrentIndex(max(0, self.alter.findData(int(m.get("SpotsAlter", 30) or 30))))
        f.addWidget(self.alter)
        self.nur_neu = QCheckBox("nur Gesuchte und neue Länder")
        self.nur_neu.setChecked(bool(m.get("SpotsNurNeu", False)))
        self.nur_neu.setToolTip("Nur DX-Expeditionen, gesuchte Rufzeichen und Länder, die noch nicht im Logbuch stehen")
        f.addWidget(self.nur_neu)
        self.alarm = QCheckBox("Alarm")
        self.alarm.setChecked(bool(m.get("SpotsAlarmAn", False)))      # ab Werk aus
        self.alarm.setToolTip("Kurzer Morse-Ton (kein Sprachhinweis) und Hinweis in der Statusleiste, wenn eine\n"
                              "DX-Expedition oder ein gesuchtes Rufzeichen in FT8/FT4 gespottet wird – nur auf Bändern,\n"
                              "auf denen du die Station noch nicht gearbeitet hast. Je Station und Band höchstens einmal\n"
                              "pro Stunde, insgesamt höchstens alle 3 Minuten ein Ton.")
        f.addWidget(self.alarm)
        f.addStretch(1)
        for w in (self.band, self.mode, self.alter):
            w.currentIndexChanged.connect(self._filter_geaendert)
        for w in (self.nur_neu, self.alarm):
            w.toggled.connect(self._filter_geaendert)
        lay.addLayout(f)

        # --- Tabelle ---
        self.t = QTableWidget(0, len(SPALTEN))
        self.t.setHorizontalHeaderLabels([_t(x) for x in SPALTEN])
        self.t.verticalHeader().setVisible(False)
        self.t.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t.setSelectionMode(QAbstractItemView.SingleSelection)
        self.t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.t.setAlternatingRowColors(False)
        self.t.setShowGrid(False)
        self.t.setWordWrap(False)
        kopf = self.t.horizontalHeader()
        for i in range(len(SPALTEN)):
            kopf.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        kopf.setSectionResizeMode(SPALTEN.index("Info"), QHeaderView.Stretch)
        self.t.setToolTip("Doppelklick: Station übernehmen – bei FT8/FT4 geht das Funkgerät auf die Frequenz")
        self.t.cellDoubleClicked.connect(self._doppelklick)
        lay.addWidget(self.t, 1)
        self.stand = QLabel("")
        self.stand.setStyleSheet("QLabel{color:#64748b}")
        lay.addWidget(self.stand)

        self.dienst = SpotDienst(app, self)
        self.dienst.geladen.connect(self._geladen)
        self._aufraeumen = QTimer(self)
        self._aufraeumen.setInterval(30000)
        self._aufraeumen.timeout.connect(self._zeigen)
        self._aufraeumen.start()
        self.dienst.starten()

    # ---------- Daten ----------
    def _geladen(self, q, daten, fehler):
        if daten is None:
            self._stand_zeigen()
            return
        if q == "sonne":
            self.sonne = daten
            self._sonne_zeigen()
            return
        from dxmonitor import band_of
        neu = []
        for k in [k for k in self.spots if k[0] == q]:          # POTA/SOTA: was nicht mehr gemeldet wird, ist vorbei
            if q in ("pota", "sota"):
                del self.spots[k]
        for s in daten:
            s["band"] = band_of(int(s["khz"] * 1000))
            s["mode"] = modus_raten(s, s["band"])
            k = (q, s["call"], s["band"])
            alt = self.spots.get(k)
            if alt is None or s["t"] >= alt["t"]:
                if alt is None or alt.get("khz") != s["khz"]:
                    neu.append(s)
                self.spots[k] = s
        self._alarm_pruefen(neu)
        self._zeigen()

    def _alter_s(self):
        return 60 * int(self.alter.currentData() or 30)

    def aktivierung(self, call):
        """„POTA DE-0123“ / „SOTA DM/BW-001“, wenn die Station gerade als Aktivierung gemeldet ist (für die Bandaktivität)."""
        call = (call or "").strip("<>").upper()
        if not call:
            return ""
        grenze = time.time() - 3600
        for q in ("pota", "sota"):
            for (qq, c, _b), s in self.spots.items():
                if qq == q and s["t"] >= grenze and (c == call or c.split("/")[0] == call.split("/")[0]):
                    return "%s %s" % (NAME[q], s.get("ref") or "")
        return ""

    # ---------- Anzeige ----------
    def _passt(self, s, band_jetzt, mit_band=True):
        if not self.cbQuelle[s["quelle"]].isChecked():
            return False
        if time.time() - s["t"] > self._alter_s():
            return False
        b = self.band.currentData()
        if mit_band and b == "aktuell" and s["band"] != band_jetzt:
            return False
        if mit_band and b not in ("alle", "aktuell") and s["band"] != b:
            return False
        mo = self.mode.currentData()
        sm = s.get("mode") or ""
        if mo == "FT8FT4" and sm not in ("FT8", "FT4"):
            return False
        if mo == "digi" and sm not in DIGI:
            return False
        if mo in ("FT8", "FT4", "CW", "SSB") and sm != mo:
            return False
        return True

    def _log_saetze(self):
        """Gearbeitete Länder (gesamt, je Band) und Rufzeichen je Band – einmal je Durchgang statt je Zeile."""
        items = self.app.logbook.items
        schl = (id(items), len(items))
        if getattr(self, "_log_schl", None) != schl:
            self._log_schl = schl
            self._laender = {x[4] for x in items if x[4]}
            self._laender_band = {(x[4], x[2]) for x in items if x[4]}
            self._calls_band = {(x[0], x[2]) for x in items}
        return self._laender, self._laender_band, self._calls_band

    def _kategorie(self, s):
        app = self.app
        if app.dx_expedition(s["call"]):
            return "dxe"
        if app.call_gesucht(s["call"]):
            return "gesucht"
        laender, laender_band, calls_band = self._log_saetze()
        lk = app.cty.lookup(s["call"])
        if lk:
            key = app.cty.dxcc_key(lk["e"])
            if key not in laender:
                return "neu"
            if (key, s["band"].lower()) not in laender_band:
                return "neu_band"
        if (s["call"], s["band"].lower()) in calls_band:
            return "gearbeitet"
        return ""

    FARBEN = {"dxe": ("#b91c1c", "#ffffff"), "gesucht": ("#f59e0b", "#111111"), "neu": ("#fde047", "#111111"),
              "neu_band": ("#fef3c7", "#111111")}

    def _zeigen(self):
        from dxmonitor import band_of
        jetzt = time.time()
        for k in [k for k, s in self.spots.items() if jetzt - s["t"] > 3600]:
            del self.spots[k]
        band_jetzt = band_of(int(self.app.dial or 0))
        liste = [s for s in self.spots.values() if self._passt(s, band_jetzt)]
        neueste = {}                               # derselbe Spot von DX Summit und IZ3MEZ: nur einmal (der neueste)
        for s in liste:
            if s["quelle"] in CLUSTER:
                k = (s["call"], s["band"])
                if k not in neueste or s["t"] > neueste[k]["t"]:
                    neueste[k] = s
        liste = [s for s in liste if s["quelle"] not in CLUSTER or neueste.get((s["call"], s["band"])) is s]
        if self.nur_neu.isChecked():
            liste = [s for s in liste if self._kategorie(s) in ("dxe", "gesucht", "neu", "neu_band")]
        liste.sort(key=lambda s: -s["t"])
        liste = liste[:400]
        heim = dxm_cty.grid_to_ll(self.app.my_grid or "") or (50.0, 10.0)
        self.t.setUpdatesEnabled(False)
        self.t.setSortingEnabled(False)
        self.t.setRowCount(len(liste))
        fett = QFont()
        fett.setBold(True)
        for r, s in enumerate(liste):
            lk = self.app.cty.lookup(s["call"])
            land = self.app.cty.name(lk["e"], "de" if self.app.lang == "de" else "en") if lk else ""
            pos = None
            if s.get("lat") is not None and s.get("lon") is not None and s["quelle"] != "cluster":   # DX Summit: nur Landesmitte
                pos = (s["lat"], s["lon"])
            elif s.get("grid"):
                pos = dxm_cty.grid_to_ll(s["grid"])
            if pos is None and lk:
                pos = (lk["e"]["lat"], lk["e"]["lon"])
            km = az = None
            if pos:
                km, az = dxm_cty.dist_az(heim, pos)
            werte = [time.strftime("%H:%M", time.gmtime(s["t"])), NAME[s["quelle"]], s["call"],
                     ("%.1f" % s["khz"]).rstrip("0").rstrip("."), s["band"], s.get("mode") or "", land, s.get("info") or "",
                     s.get("spotter") or "", "%d" % round(km) if km is not None else "",
                     "%d°" % (round(az) % 360) if az is not None else ""]
            kat = self._kategorie(s)
            bg, fg = self.FARBEN.get(kat, (None, None))
            for c, w in enumerate(werte):
                it = QTableWidgetItem(w)
                it.setData(Qt.UserRole, s)
                if c in (SPALTEN.index("kHz"), SPALTEN.index("km"), SPALTEN.index("Richtung")):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == SPALTEN.index("Rufzeichen"):
                    it.setFont(fett)
                if c == SPALTEN.index("Land") and lk:
                    code = self.app.cty.flag(lk["e"])
                    if code and getattr(self.app, "karte", None):
                        try:
                            it.setIcon(QIcon(self.app.karte._flag(code)))
                        except Exception:
                            pass
                if bg:
                    it.setBackground(QBrush(QColor(bg)))
                    it.setForeground(QBrush(QColor(fg)))
                elif kat == "gearbeitet":
                    it.setForeground(QBrush(QColor("#8c8c8c")))
                if c == SPALTEN.index("Info") and w:
                    it.setToolTip(w)
                self.t.setItem(r, c, it)
        self.t.setUpdatesEnabled(True)
        self._stand_zeigen()

    def _stand_zeigen(self):
        teile = []
        for q in ("cluster", "iz3mez", "pota", "sota", "sonne"):
            if q != "sonne" and not self.cbQuelle[q].isChecked():
                continue
            if q in self.dienst.fehler:
                teile.append("%s: %s" % (_t(NAME[q]), _t("nicht erreichbar")))
            elif q in self.dienst.stand:
                teile.append("%s %s UTC" % (_t(NAME[q]), time.strftime("%H:%M", time.gmtime(self.dienst.stand[q]))))
            else:
                teile.append("%s: %s" % (_t(NAME[q]), _t("lädt …")))
        self.stand.setText("%d Spots   ·   %s %s   ·   %s" % (self.t.rowCount(), _t("Stand:"), "  ·  ".join(teile),
                                                            _t("Doppelklick übernimmt die Station")))
        if self.dienst.fehler:
            self.stand.setToolTip("\n".join("%s: %s" % (NAME[q], f) for q, f in self.dienst.fehler.items()))
        else:
            self.stand.setToolTip("")

    def _sonne_zeigen(self):
        w = self.sonne or {}
        k = w.get("kindex", "")
        try:
            kz = int(float(k))
        except ValueError:
            kz = None
        farbe = "#dc2626" if kz is not None and kz >= 5 else ("#d97706" if kz is not None and kz >= 4 else "")
        def wert(titel, v, einheit=""):
            return "<b>%s</b> %s%s" % (_t(titel), v or "–", einheit)
        teile = [wert("SFI", w.get("solarflux")), wert("Sonnenflecken", w.get("sunspots")), wert("A", w.get("aindex")),
                 ("<b>K</b> <span style='color:%s; font-weight:bold'>%s</span>" % (farbe, k or "–")) if farbe else wert("K", k),
                 wert("Röntgen", w.get("xray")), wert("Sonnenwind", w.get("solarwind"), " km/s"),
                 wert("Erdmagnetfeld", w.get("geomagfield")), wert("Rauschen", w.get("signalnoise"))]
        self.sonnen_text.setText("&nbsp;&nbsp;·&nbsp;&nbsp;".join(teile) +
                                 "<br><span style='color:#64748b'>%s %s</span>" % (_t("Stand:"), w.get("updated") or "–"))
        for (gr, zeit), z in self.zellen.items():
            v = (w.get("baender") or {}).get((gr, zeit), "")
            text, bg, fg = BEDINGUNG.get(v, (v or "–", "#9ca3af", "#111111"))
            z.setText(_t(text))
            z.setStyleSheet("QLabel{border-radius:3px; padding:2px 6px; background:%s; color:%s; font-weight:bold}" % (bg, fg))
        if hasattr(self.app, "sonne_statuszeile"):
            self.app.sonne_statuszeile(w)

    def sonnen_tipp(self):
        """Tooltip für die Statusleiste: Werte und Bandbedingungen als Tabelle."""
        w = self.sonne or {}
        zeilen = ["SFI %s · %s %s · A %s · K %s" % (w.get("solarflux") or "–", _t("Sonnenflecken"), w.get("sunspots") or "–",
                                                  w.get("aindex") or "–", w.get("kindex") or "–"), ""]
        for gr in BAND_GRUPPEN:
            tag = _t(BEDINGUNG.get((w.get("baender") or {}).get((gr, "day"), ""), ("–",))[0])
            nacht = _t(BEDINGUNG.get((w.get("baender") or {}).get((gr, "night"), ""), ("–",))[0])
            zeilen.append("%-8s %s: %-8s %s: %s" % (gr, _t("Tag"), tag, _t("Nacht"), nacht))
        zeilen += ["", "%s %s (N0NBH)" % (_t("Stand:"), w.get("updated") or "–"), _t("Klick: Reiter „Spots“")]
        return "\n".join(zeilen)

    # ---------- Alarm ----------
    def _alarm_pruefen(self, neu):
        """Spot-Alarm: nur FT8/FT4, nur DX-Expeditionen und Gesuchte, die auf dem Band noch fehlen.
        Je Station und Band einmal pro Stunde, ein Ton je Durchgang, Töne mindestens 3 Minuten auseinander.
        Bewusst ein Morse-Ton und keine Sprache: die Ansage „DX-Expedition“ bleibt für Stationen, die du selbst hörst."""
        if not self.alarm.isChecked():
            return
        jetzt = time.time()
        treffer = []
        _l, _lb, calls_band = self._log_saetze()
        for s in neu:
            if jetzt - s["t"] > 900 or s.get("mode") not in ("FT8", "FT4") or not self.cbQuelle[s["quelle"]].isChecked():
                continue
            if self._kategorie(s) not in ("dxe", "gesucht") or (s["call"], s["band"].lower()) in calls_band:
                continue
            k = (s["call"], s["band"])
            if jetzt - self._gemeldet.get(k, 0) < 3600:
                continue
            self._gemeldet[k] = jetzt
            treffer.append(s)
        if not treffer:
            return
        teile = ["%s %s %s" % (s["call"], s["band"], s["mode"]) for s in treffer[:4]]
        text = "Spot: " + ", ".join(teile) + (" …" if len(treffer) > 4 else "") + " – Reiter „Spots“"
        self.app.status(text, 20000)
        try:
            from dxmonitor import log
            log(text)
        except Exception:
            pass
        if jetzt - getattr(self, "_ton_t", 0) < 180:
            return
        self._ton_t = jetzt
        try:
            import os
            import dxm_extra_einst as X
            pfad = os.path.join(X.HIER, "sounds", "Spot.wav")
            if not os.path.isfile(pfad):
                X.dxe_ton_erzeugen(pfad, "... .--.", 900.0)      # „SP“ in Morse, höher als der DX-Ton
            X.ton_abspielen(pfad)
        except Exception:
            pass

    # ---------- Bedienung ----------
    def _quelle_umschalten(self, q, schluessel, an):
        self.app.E.m[schluessel] = bool(an)
        self.app.E.speichern()
        if an:
            self.dienst.jetzt_laden(q)
        self._zeigen()

    def _filter_geaendert(self, *_):
        m = self.app.E.m
        m["SpotsBand"], m["SpotsMode"] = self.band.currentData(), self.mode.currentData()
        m["SpotsAlter"], m["SpotsNurNeu"] = self.alter.currentData(), self.nur_neu.isChecked()
        m["SpotsAlarmAn"] = self.alarm.isChecked()
        self.app.E.speichern()
        self._zeigen()

    def _doppelklick(self, r, _c):
        it = self.t.item(r, 0)
        s = it.data(Qt.UserRole) if it else None
        if not s:
            return
        app = self.app
        app.dxCallEntry.setText(s["call"])
        grid = s.get("grid", "")[:4] if s.get("grid") else ""
        app.dxGridEntry.setText(grid)
        mode = s.get("mode") or ""
        if mode in ("FT8", "FT4"):
            import dxm_modi
            if getattr(app, "mode", "FT8") != mode and hasattr(app, "modus_setzen"):
                app.modus_setzen(mode)
            dial = None
            try:
                import dxm_frequenzen                  # z. B. Fox/Hound-Frequenz 28.091 statt 28.074
                dial = dxm_frequenzen.passend(mode, int(round(s["khz"] * 1000)), s["band"])
            except Exception:
                pass
            dial = dial or dxm_modi.frequenz(mode, s["band"])
            if dial:
                if int(app.dial or 0) != dial:
                    app.setze_dial(dial)
                ton = int(round(s["khz"] * 1000 - dial))
                if 200 <= ton <= 3000:
                    app.RxFreqSpinBox.setValue(ton)
                app.status("Spot übernommen: %s – %s auf %s, Rx %s" % (s["call"], mode, s["band"],
                                                                        "%d Hz" % ton if 200 <= ton <= 3000 else "unverändert"), 8000)
        else:
            app.status("Spot übernommen: %s (%s – das Funkgerät bleibt, wo es ist)" % (s["call"], mode or "Betriebsart unbekannt"), 8000)
        app.genStdMsgs()
        if getattr(app, "karte", None):
            app.karte.markiere(s["call"])
