# -*- coding: utf-8 -*-
"""Reiter „Contests“: Contest-Kalender aus ICS-Dateien und ICS-Adressen.

- ICS-Datei laden (Knopf oder Datei auf den Reiter ziehen): der Inhalt wird ins Programm übernommen,
  die Datei selbst wird danach nicht mehr gebraucht.
- ICS-Adresse eintragen (https:// oder webcal://): wird beim Start und danach alle 12 Stunden neu geholt.
- Vorschlag: WA7BNM Contest Calendar (öffentlicher Google-Kalender, laufender und nächster Monat).
  Jede Installation lädt die Termine selbst – mitgeliefert wird nichts.
- Wiederkehrende Termine (RRULE, EXDATE, geänderte Einzeltermine) und Zeitzonen wie in Kalenderprogrammen.
- Laufende Conteste grün, FT8/FT4 blau; Doppelklick öffnet die Regeln.
- WW Digi, ARRL Digi und FT/RTTY Roundup: Contest-Modus mit einem Klick (siehe dxm_kontest).

Gespeichert wird in %LOCALAPPDATA%\\WSJT-X DX Expedition\\Contest-Kalender.json (Quellen) und im Ordner
„Contest-Kalender“ daneben (je Quelle der zuletzt geladene ICS-Text)."""
import calendar
import datetime
import hashlib
import html
import json
import os
import re
import threading
import time
import urllib.request

from PyQt5.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QFont
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView,
                             QInputDialog, QLabel, QLineEdit, QMenu, QPushButton, QSplitter, QTableWidget,
                             QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

import dxm_i18n
import dxm_kontest


def _t(text):
    """Für Texte, die nicht über einen Qt-Setter laufen (Tabellenzellen, Vorlagen mit %s)."""
    return dxm_i18n.tr(text)


def _wtag(i):
    return (["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] if dxm_i18n.aktiv() else WTAG_KURZ)[i]

ORDNER = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share"), "WSJT-X DX Expedition")
DATEI = os.path.join(ORDNER, "Contest-Kalender.json")
ICS_ORDNER = os.path.join(ORDNER, "Contest-Kalender")
ABSTAND = 12 * 3600                 # ICS-Adressen höchstens alle 12 Stunden neu holen
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WSJT-X-DX-Expedition/1.3"

VORSCHLAEGE = [
    ("WA7BNM Contest Calendar (Google-Kalender, laufender und nächster Monat)", "WA7BNM",
     "https://calendar.google.com/calendar/ical/9o3or51jjdsantmsqoadmm949k%40group.calendar.google.com/public/basic.ics"),
]
ZEITRAUM = [(8, "8 Tage"), (35, "5 Wochen"), (92, "3 Monate"), (366, "12 Monate")]
SPALTEN = ["Wann", "Beginn", "Ende", "Contest", "Betriebsart", "Quelle"]

WTAG = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
WTAG_KURZ = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
FT_RE = re.compile(r"\bFT[48]\b|\bFT\s*(?:8\s*)?ROUND\s*UP\b|\bWW\s*DIGI|\bARRL\s*(?:INT\w*\s*)?DIGI|\bFT\s*CHALLENGE"
                   r"|\bFT8\s*ACTIVITY", re.I)
DIGI_RE = re.compile(r"\bRTTY\b|\bPSK\d*\b|\bDIGI|\bDIGITAL\b|\bMFSK|\bJT65\b|\bJT9\b|\bQ65\b|\bMSK144\b|\bFELD\s*HELL\b|\bHELL\b"
                     r"|\bSSTV\b|\bOLIVIA\b|\bDATA\b", re.I)
MODI_RE = re.compile(r"\b(FT8|FT4|RTTY|PSK\d*|CW|SSB|FM|AM|SSTV|MFSK|JT65|Q65|MSK144|DIGITAL|DIGI)\b", re.I)


# ---------------------------------------------------------------- ICS lesen (ohne Oberfläche, testbar)
def _zeilen(text):
    """Gefaltete Zeilen zusammensetzen (RFC 5545: Fortsetzung beginnt mit Leerzeichen oder Tab)."""
    aus = []
    for z in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if z[:1] in (" ", "\t") and aus:
            aus[-1] += z[1:]
        elif z.strip():
            aus.append(z)
    return aus


def _wert(v):
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _param(teile):
    p = {}
    for t in teile:
        k, _, v = t.partition("=")
        p[k.strip().upper()] = v.strip().strip('"')
    return p


def _zeitzone(tzid):
    """Funktion: Wanduhr-Zeit (datetime ohne Zone) in dieser Zeitzone → Sekunden UTC."""
    t = (tzid or "").strip().strip('"')
    utc = lambda d: float(calendar.timegm(d.timetuple()))
    if not t or t.upper() in ("UTC", "GMT", "Z", "UCT", "ZULU", "ETC/UTC", "ETC/GMT", "ETC/UCT", "ETC/ZULU",
                              "ETC/GMT+0", "ETC/GMT-0", "GMT STANDARD TIME", "COORDINATED UNIVERSAL TIME"):
        return utc
    m = re.match(r"^ETC/GMT([+-])(\d{1,2})$", t.upper())
    if m:                                         # Etc/GMT+5 = UTC−5 (Vorzeichen andersherum)
        ab = int(m.group(2)) * 3600 * (1 if m.group(1) == "+" else -1)
        return lambda d: utc(d) + ab
    try:
        from zoneinfo import ZoneInfo
        z = ZoneInfo(t)
        return lambda d: d.replace(tzinfo=z).timestamp()
    except Exception:
        pass
    return lambda d: float(time.mktime(d.timetuple()[:8] + (-1,)))      # unbekannt: Ortszeit des PCs


def _zeitpunkt(v, p):
    """DTSTART/DTEND → (Wanduhr-datetime, Umrechnung → UTC, ganztägig?) oder None."""
    v = (v or "").strip()
    m = re.match(r"^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z)?)?$", v)
    if not m:
        return None
    try:
        d = datetime.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                              int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0))
    except ValueError:
        return None
    ganz = p.get("VALUE", "").upper() == "DATE" or m.group(4) is None
    if ganz or m.group(7):
        return d, _zeitzone("UTC"), ganz
    # ohne Z und ohne TZID („floating“): bei Contest-Kalendern ist das UTC gemeint
    return d, _zeitzone(p.get("TZID", "UTC")), False


def _dauer(v):
    """DURATION (P1D, PT2H30M, P1DT12H, P2W) → Sekunden."""
    m = re.match(r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$", (v or "").strip().upper())
    if not m:
        return None
    s = (int(m.group(2) or 0) * 7 * 86400 + int(m.group(3) or 0) * 86400 + int(m.group(4) or 0) * 3600
         + int(m.group(5) or 0) * 60 + int(m.group(6) or 0))
    return -s if m.group(1) == "-" else s


def _regel(text):
    r = {}
    for t in (text or "").split(";"):
        k, _, v = t.partition("=")
        if k:
            r[k.strip().upper()] = v.strip().upper()
    return r


def _letzter(tag):
    return calendar.monthrange(tag.year, tag.month)[1]


def _nter_wochentag(tag, n, wd):
    """Ist tag der n-te (n<0: von hinten) Wochentag wd in seinem Monat? n=None: jeder."""
    if tag.weekday() != wd:
        return False
    if n is None:
        return True
    if n > 0:
        return (tag.day - 1) // 7 == n - 1
    return (_letzter(tag) - tag.day) // 7 == -n - 1


def _tag_passt(tag, start, r):
    """Gehört der Kalendertag zur Wiederholungsregel r (Beginn am Tag start)?"""
    if tag < start:
        return False
    iv = max(1, int(r.get("INTERVAL", "1") or 1))
    freq = r.get("FREQ", "")
    monate = [int(x) for x in r.get("BYMONTH", "").split(",") if x.strip().lstrip("-").isdigit()]
    if monate and tag.month not in monate:
        return False
    tage = []
    for x in r.get("BYDAY", "").split(","):
        m = re.match(r"^([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)$", x.strip())
        if m:
            tage.append((int(m.group(1)) if m.group(1) else None, WTAG[m.group(2)]))
    mtage = [int(x) for x in r.get("BYMONTHDAY", "").split(",") if x.strip().lstrip("-").isdigit()]

    def tag_im_monat():
        if tage:
            return any(_nter_wochentag(tag, n, wd) for n, wd in tage)
        if mtage:
            return any(tag.day == (d if d > 0 else _letzter(tag) + d + 1) for d in mtage)
        return tag.day == start.day

    if freq == "DAILY":
        return (tag - start).days % iv == 0 and (not tage or tag.weekday() in [wd for _n, wd in tage])
    if freq == "WEEKLY":
        woche0 = start - datetime.timedelta(days=start.weekday())
        if ((tag - woche0).days // 7) % iv:
            return False
        return tag.weekday() in ([wd for _n, wd in tage] or [start.weekday()])
    if freq == "MONTHLY":
        if ((tag.year - start.year) * 12 + tag.month - start.month) % iv:
            return False
        return tag_im_monat()
    if freq == "YEARLY":
        if (tag.year - start.year) % iv:
            return False
        if not monate and tag.month != start.month:
            return False
        return tag_im_monat()
    return False


def _ereignisse(text):
    """VEVENT-Blöcke → Liste von {Name: [(Wert, Parameter), …]}."""
    aus, ev, tiefe = [], None, 0
    for z in _zeilen(text):
        zu = z.upper()
        if zu == "BEGIN:VEVENT":
            ev, tiefe = {}, 0
            continue
        if ev is None:
            continue
        if zu.startswith("BEGIN:"):
            tiefe += 1                              # VALARM o. ä. überspringen
            continue
        if zu == "END:VEVENT":
            aus.append(ev)
            ev = None
            continue
        if zu.startswith("END:"):
            tiefe = max(0, tiefe - 1)
            continue
        if tiefe:
            continue
        k, _, v = z.partition(":")
        name, *teile = k.split(";")
        ev.setdefault(name.strip().upper(), []).append((v, _param(teile)))
    return aus


def _erstes(ev, name):
    x = ev.get(name)
    return x[0] if x else ("", {})


def termine(text, quelle="ICS", von=None, bis=None):
    """ICS-Text → Liste der Termine, die in [von, bis] (Sekunden UTC) liegen oder hineinreichen.
    Termin: {"name", "beginn", "ende", "ganztags", "info", "url", "quelle"} (Zeiten in Sekunden UTC)."""
    jetzt = time.time()
    von = jetzt - 2 * 86400 if von is None else von
    bis = jetzt + 400 * 86400 if bis is None else bis
    roh = _ereignisse(text)
    # geänderte Einzeltermine (RECURRENCE-ID) ersetzen den Termin der Serie an diesem Tag
    ersetzt = {}
    for ev in roh:
        rid = _erstes(ev, "RECURRENCE-ID")
        if rid[0]:
            z = _zeitpunkt(*rid)
            if z:
                ersetzt.setdefault(_erstes(ev, "UID")[0], set()).add(round(z[1](z[0])))
    aus = []
    for ev in roh:
        if _erstes(ev, "STATUS")[0].strip().upper() == "CANCELLED":
            continue
        name = _wert(_erstes(ev, "SUMMARY")[0]).strip()
        z = _zeitpunkt(*_erstes(ev, "DTSTART"))
        if not name or not z:
            continue
        start, umr, ganz = z
        e = _zeitpunkt(*_erstes(ev, "DTEND"))
        if e:
            dauer = e[1](e[0]) - umr(start)
        else:
            dauer = _dauer(_erstes(ev, "DURATION")[0])
            if dauer is None:
                dauer = 86400 if ganz else 0
        dauer = max(0, dauer)
        info = _wert(_erstes(ev, "DESCRIPTION")[0]).strip()
        url = _erstes(ev, "URL")[0].strip()
        if not url:
            m = re.search(r"https?://[^\s<>\"']+", info + " " + _wert(_erstes(ev, "LOCATION")[0]))
            url = m.group(0).rstrip(".,;)") if m else ""
        basis = {"name": name, "ganztags": ganz, "info": info, "url": url, "quelle": quelle}
        rrule = _regel(_erstes(ev, "RRULE")[0])
        if not rrule.get("FREQ"):
            b = umr(start)
            if b + dauer >= von and b <= bis:
                aus.append(dict(basis, beginn=b, ende=b + dauer))
            continue
        # Serie: Tag für Tag prüfen (Wanduhr der eigenen Zeitzone – Sommerzeit stimmt dann von selbst)
        uid = _erstes(ev, "UID")[0]
        weg = set(ersetzt.get(uid, set()))
        for wert, p in ev.get("EXDATE", []):
            for teil in wert.split(","):
                x = _zeitpunkt(teil, p)
                if x:
                    weg.add(round(x[1](x[0])))
        bis_regel = None
        if rrule.get("UNTIL"):
            x = _zeitpunkt(rrule["UNTIL"], {})
            if x:
                bis_regel = x[1](x[0]) + (86399 if x[2] else 0)
        anzahl = int(rrule["COUNT"]) if rrule.get("COUNT", "").isdigit() else None
        tag0 = start.date()
        utc = datetime.timezone.utc
        erster = datetime.datetime.fromtimestamp(max(von - dauer - 86400, umr(start)), utc).date() if anzahl is None else tag0
        letzter = datetime.datetime.fromtimestamp(bis, utc).date() + datetime.timedelta(days=1)
        if (letzter - erster).days > 4000:
            erster = letzter - datetime.timedelta(days=4000)
        tag, n = erster, 0
        while tag <= letzter:
            if _tag_passt(tag, tag0, rrule):
                b = umr(datetime.datetime.combine(tag, start.time()))
                if bis_regel is not None and b > bis_regel:
                    break
                n += 1
                if anzahl is not None and n > anzahl:
                    break
                if round(b) not in weg and b + dauer >= von and b <= bis:
                    aus.append(dict(basis, beginn=b, ende=b + dauer))
            tag += datetime.timedelta(days=1)
    return aus


def betriebsart(t):
    """Betriebsarten aus Name und Beschreibung (WA7BNM schreibt „Mode: …“). → (Text, Klasse "ft"/"digi"/"")"""
    text = t["name"] + "\n" + t.get("info", "")
    m = re.search(r"^\s*Modes?\s*:\s*(.+)$", t.get("info", ""), re.M | re.I)
    if m:
        modi = m.group(1).strip()
    else:
        gefunden = []
        for x in MODI_RE.findall(text):
            x = x.upper().replace("DIGI", "Digital").replace("DigitalTAL", "Digital")
            if x not in gefunden:
                gefunden.append(x)
        modi = ", ".join(gefunden)
    if FT_RE.search(text):
        return modi or "FT8/FT4", "ft"
    if DIGI_RE.search(text) or re.search(r"\bdigi", modi, re.I):
        return modi or "Digital", "digi"
    return modi, ""


def kontest_art(name):
    """Contest-Modus zum Contest-Namen (dxm_kontest) oder 0."""
    n = name.upper()
    if re.search(r"\bWW\s*DIGI", n):
        return dxm_kontest.WW_DIGI
    if re.search(r"\bARRL\b.*\bDIGI", n):
        return dxm_kontest.ARRL_DIGI
    if re.search(r"\b(FT8?|RTTY)\s*ROUND\s*UP\b", n):
        return dxm_kontest.RTTY
    return 0


def zusammenfassen(listen):
    """Termine aus mehreren Quellen: gleicher Contest zur gleichen Zeit nur einmal (Quellen zusammen)."""
    alle = {}
    for t in (x for liste in listen for x in liste):
        k = (re.sub(r"[^a-z0-9]", "", t["name"].lower()), int(t["beginn"] // 60))
        if k in alle:
            if t["quelle"] not in alle[k]["quelle"].split(", "):
                alle[k]["quelle"] += ", " + t["quelle"]
            if not alle[k]["url"] and t["url"]:
                alle[k]["url"] = t["url"]
        else:
            alle[k] = dict(t)
    return sorted(alle.values(), key=lambda t: (t["beginn"], t["name"].lower()))


def ist_ics(text):
    return "BEGIN:VCALENDAR" in (text or "")[:4000].upper() or "BEGIN:VEVENT" in (text or "").upper()


# ---------------------------------------------------------------- Holen im Hintergrund
class Holer(QObject):
    fertig = pyqtSignal(str, object, str)          # Quellen-Id, ICS-Text oder None, Fehler

    def holen(self, qid, url):
        def lauf():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/calendar, */*"})
                with urllib.request.urlopen(req, timeout=25) as r:
                    text = r.read(8 * 1024 * 1024).decode("utf-8", "replace")
                if not ist_ics(text):
                    raise ValueError("keine ICS-Daten")
                self.fertig.emit(qid, text, "")
            except Exception as e:
                self.fertig.emit(qid, None, str(e)[:160])
        threading.Thread(target=lauf, daemon=True).start()


# ---------------------------------------------------------------- Reiter
class ContestReiter(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        self.quellen = self._quellen_laden()
        self.termine = []
        self._angezeigt = []
        self.setAcceptDrops(True)                       # ICS-Datei einfach auf den Reiter ziehen
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        self.jetzt = QLabel("")
        self.jetzt.setWordWrap(True)
        self.jetzt.setTextFormat(Qt.RichText)
        self.jetzt.setStyleSheet("QLabel{padding:4px 6px; border-radius:4px; font-weight:bold}")
        lay.addWidget(self.jetzt)

        # --- Filter ---
        f = QHBoxLayout()
        f.addWidget(QLabel("Zeitraum:"))
        self.zeitraum = QComboBox()
        for tage, text in ZEITRAUM:
            self.zeitraum.addItem(text, tage)
        self.zeitraum.setCurrentIndex(max(0, self.zeitraum.findData(int(m.get("KalZeitraum", 35) or 35))))
        f.addWidget(self.zeitraum)
        f.addWidget(QLabel("Betriebsart:"))
        self.art = QComboBox()
        for text, k in (("alle", "alle"), ("Digital", "digi"), ("FT8 / FT4", "ft")):
            self.art.addItem(text, k)
        self.art.setCurrentIndex(max(0, self.art.findData(m.get("KalArt", "alle"))))
        f.addWidget(self.art)
        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Suchen …")
        self.suche.setClearButtonEnabled(True)
        self.suche.setMaximumWidth(220)
        f.addWidget(self.suche)
        self.ortszeit = QCheckBox("Ortszeit")
        self.ortszeit.setChecked(bool(m.get("KalOrtszeit", False)))
        self.ortszeit.setToolTip("Zeiten in deiner Ortszeit (MEZ/MESZ) statt in UTC.\nConteste werden immer in UTC ausgeschrieben.")
        f.addWidget(self.ortszeit)
        f.addStretch(1)
        b = QPushButton("ICS-Datei laden …")
        b.setToolTip("Eine oder mehrere .ics-Dateien vom PC übernehmen.\nDateien kann man auch einfach auf diesen Reiter ziehen.")
        b.clicked.connect(self._datei_laden)
        f.addWidget(b)
        b = QPushButton("ICS-Adresse …")
        b.setToolTip("Adresse eines Online-Kalenders (https://… .ics oder webcal://…) – wird alle 12 Stunden neu geholt")
        b.clicked.connect(self._adresse)
        f.addWidget(b)
        self.btVorschlag = QPushButton("Vorschläge")
        self.btVorschlag.setToolTip("Bekannte Contest-Kalender zum Eintragen")
        menue = QMenu(self.btVorschlag)
        for text, name, url in VORSCHLAEGE:
            menue.addAction(text, lambda n=name, u=url: self._url_hinzu(n, u))
        self.btVorschlag.setMenu(menue)
        f.addWidget(self.btVorschlag)
        self.btKalender = QPushButton("Kalender")
        self.btKalender.setToolTip("Eingetragene Kalender ein- und ausschalten oder entfernen")
        self.kal_menue = QMenu(self.btKalender)
        self.kal_menue.aboutToShow.connect(self._kalender_menue)
        self.btKalender.setMenu(self.kal_menue)
        f.addWidget(self.btKalender)
        b = QPushButton("Aktualisieren")
        b.setToolTip("ICS-Adressen jetzt neu holen")
        b.clicked.connect(lambda: self._holen_alle(zwingen=True))
        f.addWidget(b)
        lay.addLayout(f)
        for w in (self.zeitraum, self.art):
            w.currentIndexChanged.connect(self._filter_geaendert)
        self.suche.textChanged.connect(self._filter_geaendert)
        self.ortszeit.toggled.connect(self._filter_geaendert)

        # --- Liste links, Einzelheiten und Quellen rechts ---
        sp = QSplitter(Qt.Horizontal)
        self.t = QTableWidget(0, len(SPALTEN))
        self.t.setHorizontalHeaderLabels(SPALTEN)
        self.t.verticalHeader().setVisible(False)
        self.t.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t.setSelectionMode(QAbstractItemView.SingleSelection)
        self.t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.t.setShowGrid(False)
        self.t.setWordWrap(False)
        kopf = self.t.horizontalHeader()
        for i in range(len(SPALTEN)):
            kopf.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        kopf.setSectionResizeMode(SPALTEN.index("Contest"), QHeaderView.Stretch)
        kopf.setSectionResizeMode(SPALTEN.index("Betriebsart"), QHeaderView.Interactive)
        self.t.setColumnWidth(SPALTEN.index("Betriebsart"), 150)
        kopf.setMinimumSectionSize(40)
        self.t.setToolTip("Doppelklick: Regeln des Contests im Browser öffnen")
        self.t.itemSelectionChanged.connect(self._auswahl)
        self.t.cellDoubleClicked.connect(lambda *_: self._regeln())
        sp.addWidget(self.t)

        rechts = QWidget()
        rl = QVBoxLayout(rechts)
        rl.setContentsMargins(0, 0, 0, 0)
        self.details = QTextBrowser()
        self.details.setOpenExternalLinks(True)
        self.details.setMinimumWidth(280)
        rl.addWidget(self.details, 1)
        kn = QHBoxLayout()
        self.btRegeln = QPushButton("Regeln öffnen")
        self.btRegeln.clicked.connect(self._regeln)
        kn.addWidget(self.btRegeln)
        self.btModus = QPushButton("")
        self.btModus.clicked.connect(self._modus)
        kn.addWidget(self.btModus)
        rl.addLayout(kn)
        sp.addWidget(rechts)
        sp.setStretchFactor(0, 3)
        sp.setStretchFactor(1, 1)
        lay.addWidget(sp, 1)

        self.stand = QLabel("")
        self.stand.setStyleSheet("QLabel{color:#64748b}")
        lay.addWidget(self.stand)

        self.holer = Holer()
        self.holer.fertig.connect(self._geholt)
        self._liste_fuellen()
        self._neu_lesen()
        self._auswahl()
        self._uhr = QTimer(self)
        self._uhr.setInterval(60000)                # „läuft / in 3 Std.“ jede Minute auffrischen
        self._uhr.timeout.connect(self._minute)
        self._uhr.start()
        QTimer.singleShot(4000, self._holen_alle)

    # ---------- Quellen ----------
    def _quellen_laden(self):
        try:
            with open(DATEI, encoding="utf-8") as f:
                q = json.load(f).get("quellen", [])
            return [x for x in q if isinstance(x, dict) and x.get("id")]
        except (OSError, ValueError):
            return []

    def _speichern(self):
        try:
            os.makedirs(ORDNER, exist_ok=True)
            with open(DATEI + ".neu", "w", encoding="utf-8") as f:
                json.dump({"quellen": self.quellen}, f, ensure_ascii=False, indent=1)
            os.replace(DATEI + ".neu", DATEI)
        except OSError as e:
            self.app.status("Contest-Kalender: konnte nicht speichern (%s)" % e, 10000)

    def _ics_pfad(self, qid):
        return os.path.join(ICS_ORDNER, qid + ".ics")

    def _ics_text(self, qid):
        try:
            with open(self._ics_pfad(qid), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def _ics_ablegen(self, qid, text):
        os.makedirs(ICS_ORDNER, exist_ok=True)
        with open(self._ics_pfad(qid) + ".neu", "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(self._ics_pfad(qid) + ".neu", self._ics_pfad(qid))

    def _quelle_text(self, q):
        if q.get("fehler"):
            return _t("%s – Fehler: %s") % (q.get("name", "?"), q["fehler"])
        if q.get("stand"):
            return _t("%s – %d Termine, Stand %s") % (q.get("name", "?"), q.get("anzahl", 0),
                                                     time.strftime("%d.%m. %H:%M", time.localtime(q["stand"])))
        return _t("%s – wird geladen …") % q.get("name", "?")

    def _liste_fuellen(self):
        """Knopf „Kalender“ zeigt, wie viele Kalender eingetragen sind (die Liste selbst steht in seinem Menü)."""
        n = len(self.quellen)
        self.btKalender.setText(_t("Kalender (%d)") % n if n else _t("Kalender"))
        self.btKalender.setEnabled(bool(n))

    def _kalender_menue(self):
        m = self.kal_menue
        m.clear()
        for q in self.quellen:
            a = m.addAction(self._quelle_text(q))
            a.setCheckable(True)
            a.setChecked(q.get("an", True))
            a.setToolTip(q.get("url") or q.get("datei") or "")
            a.toggled.connect(lambda an, qid=q["id"]: self._quelle_umgeschaltet(qid, an))
        if self.quellen:
            m.addSeparator()
            weg = m.addMenu("Entfernen")
            for q in self.quellen:
                weg.addAction(q.get("name", "?"), lambda qid=q["id"]: self._entfernen(qid))

    def _quelle_umgeschaltet(self, qid, an):
        for q in self.quellen:
            if q["id"] == qid:
                q["an"] = bool(an)
        self._speichern()
        self._neu_lesen()

    def _entfernen(self, qid):
        self.quellen = [q for q in self.quellen if q["id"] != qid]
        try:
            os.remove(self._ics_pfad(qid))
        except OSError:
            pass
        self._speichern()
        self._liste_fuellen()
        self._neu_lesen()

    def _neue_id(self, text):
        return hashlib.sha1(("%s|%f" % (text, time.time())).encode("utf-8")).hexdigest()[:12]

    def _datei_laden(self):
        dateien, _ = QFileDialog.getOpenFileNames(self, "ICS-Datei laden", self.app.E.m.get("KalOrdner", os.path.expanduser("~")),
                                                  "Kalender (*.ics *.ical *.ifb *.icalendar);;Alle Dateien (*)")
        if dateien:
            self.app.E.m["KalOrdner"] = os.path.dirname(dateien[0])
            self.dateien_uebernehmen(dateien)

    def dateien_uebernehmen(self, dateien):
        ok, fehler = 0, []
        for pfad in dateien:
            try:
                with open(pfad, "rb") as f:
                    text = f.read(16 * 1024 * 1024).decode("utf-8-sig", "replace")
            except OSError as e:
                fehler.append("%s (%s)" % (os.path.basename(pfad), e))
                continue
            if not ist_ics(text):
                fehler.append("%s (keine ICS-Datei)" % os.path.basename(pfad))
                continue
            name = os.path.splitext(os.path.basename(pfad))[0]
            alt = next((q for q in self.quellen if q.get("datei") == os.path.basename(pfad)), None)
            q = alt or {"id": self._neue_id(pfad), "name": name, "datei": os.path.basename(pfad), "an": True}
            try:
                self._ics_ablegen(q["id"], text)
            except OSError as e:
                fehler.append("%s (%s)" % (name, e))
                continue
            q.update({"stand": time.time(), "fehler": "", "anzahl": len(termine(text, name)), "an": True})
            if alt is None:
                self.quellen.append(q)
            ok += 1
        self._speichern()
        self._liste_fuellen()
        self._neu_lesen()
        if fehler:
            self.app.status("Contest-Kalender: nicht übernommen: %s" % "; ".join(fehler), 15000)
        elif ok:
            self.app.status("Contest-Kalender: %d Datei(en) übernommen." % ok, 8000)

    def _adresse(self):
        url, ok = QInputDialog.getText(self, "ICS-Adresse", "Adresse eines ICS-Kalenders (https://… .ics oder webcal://…):")
        url = (url or "").strip()
        if not ok or not url:
            return
        if url.lower().startswith("webcal://"):
            url = "https://" + url[9:]
        if not url.lower().startswith(("http://", "https://")):
            self.app.status("Bitte eine Adresse mit https:// oder webcal:// eingeben.", 8000)
            return
        name = re.sub(r"^www\.", "", urllib.request.urlparse(url).netloc) or "ICS"
        self._url_hinzu(name, url)

    def _url_hinzu(self, name, url):
        if any(q.get("url") == url for q in self.quellen):
            self.app.status("Dieser Kalender ist schon eingetragen.", 6000)
            return
        q = {"id": self._neue_id(url), "name": name, "url": url, "an": True, "versuch": time.time()}
        self.quellen.append(q)
        self._speichern()
        self._liste_fuellen()
        self.holer.holen(q["id"], url)

    def _holen_alle(self, zwingen=False):
        """ICS-Adressen holen, wenn der Stand älter als 12 Stunden ist (nach einem Fehler frühestens nach 30 Min. wieder)."""
        jetzt = time.time()
        for q in self.quellen:
            if not q.get("url") or not q.get("an", True):
                continue
            if zwingen or (jetzt - float(q.get("stand") or 0) > ABSTAND and jetzt - float(q.get("versuch") or 0) > 1800):
                q["versuch"] = jetzt
                self.holer.holen(q["id"], q["url"])

    def _geholt(self, qid, text, fehler):
        q = next((x for x in self.quellen if x["id"] == qid), None)
        if q is None:
            return
        if text is None:
            q["fehler"] = fehler or "nicht erreichbar"
            try:
                from dxmonitor import log
                log("Contest-Kalender %s: %s" % (q.get("name"), q["fehler"]))
            except Exception:
                pass
        else:
            try:
                self._ics_ablegen(qid, text)
                q.update({"stand": time.time(), "fehler": "", "anzahl": len(termine(text, q.get("name", "")))})
            except OSError as e:
                q["fehler"] = str(e)
        self._speichern()
        self._liste_fuellen()
        self._neu_lesen()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        dateien = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if dateien:
            self.dateien_uebernehmen(dateien)
            e.acceptProposedAction()

    # ---------- Termine ----------
    def _neu_lesen(self):
        listen = []
        for q in self.quellen:
            if q.get("an", True):
                text = self._ics_text(q["id"])
                if text:
                    try:
                        listen.append(termine(text, q.get("name", "ICS")))
                    except Exception as e:
                        q["fehler"] = "nicht lesbar (%s)" % e
        self.termine = zusammenfassen(listen)
        for t in self.termine:
            t["modi"], t["klasse"] = betriebsart(t)
        self._zeigen()

    def _filter_geaendert(self, *_):
        m = self.app.E.m
        m["KalZeitraum"] = int(self.zeitraum.currentData() or 35)
        m["KalArt"] = self.art.currentData()
        m["KalOrtszeit"] = self.ortszeit.isChecked()
        self._zeigen()

    def _minute(self):
        self._zeigen(nur_wenn_sichtbar=True)
        self._holen_alle()

    def _zeit(self, s, mit_tag=True):
        if self.ortszeit.isChecked():
            z = time.localtime(s)
            zone = ("MESZ" if z.tm_isdst > 0 else "MEZ") if time.timezone == -3600 else _t("Ortszeit")
            if dxm_i18n.aktiv() and time.timezone == -3600:
                zone = "CEST" if z.tm_isdst > 0 else "CET"
        else:
            z = time.gmtime(s)
            zone = "UTC"
        tag = "%s %s" % (_wtag(z.tm_wday), time.strftime("%d.%m.", z)) if mit_tag else ""
        return ("%s %s" % (tag, time.strftime("%H:%M", z))).strip(), zone

    def _wann(self, t, jetzt):
        if t["beginn"] <= jetzt < t["ende"]:
            rest = t["ende"] - jetzt
            return (_t("läuft, noch %d:%02d h") % (rest // 3600, rest % 3600 // 60)) if rest < 86400 else \
                (_t("läuft, noch %d Tage") % round(rest / 86400.0)), "laeuft"
        if t["ende"] <= jetzt:
            return _t("vorbei"), "vorbei"
        bis = t["beginn"] - jetzt
        if bis < 3600:
            return _t("in %d Min.") % max(1, bis // 60), "bald"
        if bis < 86400:
            return _t("in %d:%02d h") % (bis // 3600, bis % 3600 // 60), "bald"
        tage = int(round(bis / 86400.0))
        return (_t("morgen") if tage <= 1 else _t("in %d Tagen") % tage), ""

    def _passt(self, t, jetzt):
        if t["ende"] < jetzt - 3600:                # eine Stunde nach dem Ende verschwindet er
            return False
        if t["beginn"] > jetzt + int(self.zeitraum.currentData() or 35) * 86400:
            return False
        art = self.art.currentData()
        if art == "ft" and t["klasse"] != "ft":
            return False
        if art == "digi" and not t["klasse"]:
            return False
        s = self.suche.text().strip().lower()
        if s and s not in (t["name"] + " " + t.get("modi", "") + " " + t.get("info", "")).lower():
            return False
        return True

    def _zeigen(self, nur_wenn_sichtbar=False):
        if nur_wenn_sichtbar and not self.isVisible():
            self._kopf()
            return
        jetzt = time.time()
        gewaehlt = self._gewaehlt()
        liste = [t for t in self.termine if self._passt(t, jetzt)]
        self._angezeigt = liste
        self.t.setUpdatesEnabled(False)
        self.t.setRowCount(len(liste))
        fett = QFont()
        fett.setBold(True)
        from PyQt5.QtGui import QBrush, QColor
        zeile_neu = -1
        for r, t in enumerate(liste):
            wann, zustand = self._wann(t, jetzt)
            b, zone = self._zeit(t["beginn"])
            if t["ganztags"]:
                b = b.rsplit(" ", 1)[0]
                e = time.strftime("%d.%m.", time.gmtime(t["ende"] - 1))
            else:
                e, _z = self._zeit(t["ende"], mit_tag=time.gmtime(t["ende"])[:3] != time.gmtime(t["beginn"])[:3]
                                   if not self.ortszeit.isChecked() else
                                   time.localtime(t["ende"])[:3] != time.localtime(t["beginn"])[:3])
                b, e = "%s %s" % (b, zone), "%s %s" % (e, zone)
            werte = [wann, b, e, t["name"], t.get("modi", ""), t["quelle"]]
            for c, w in enumerate(werte):
                it = QTableWidgetItem(w)
                it.setToolTip(t["name"] if c == 3 else (t.get("modi", "") if c == 4 else w))
                if zustand == "laeuft":
                    it.setBackground(QBrush(QColor("#16a34a")))
                    it.setForeground(QBrush(QColor("#ffffff")))
                    it.setFont(fett)
                elif c == 0 and zustand == "bald":
                    it.setBackground(QBrush(QColor("#eab308")))
                    it.setForeground(QBrush(QColor("#111111")))
                elif c == 4 and t["klasse"] == "ft":
                    it.setBackground(QBrush(QColor("#2563eb")))
                    it.setForeground(QBrush(QColor("#ffffff")))
                elif c == 4 and t["klasse"] == "digi":
                    it.setBackground(QBrush(QColor("#64748b")))
                    it.setForeground(QBrush(QColor("#ffffff")))
                if c == 3 and t["klasse"] == "ft":
                    it.setFont(fett)
                self.t.setItem(r, c, it)
            if gewaehlt is not None and (t["name"], t["beginn"]) == gewaehlt:
                zeile_neu = r
        self.t.setUpdatesEnabled(True)
        if zeile_neu >= 0:
            self.t.blockSignals(True)
            self.t.selectRow(zeile_neu)
            self.t.blockSignals(False)
        self._kopf()
        if not self.quellen:
            self.stand.setText("Noch kein Kalender geladen: oben „ICS-Datei laden …“, „ICS-Adresse …“ oder „Vorschläge“. "
                               "ICS-Dateien kann man auch auf diesen Reiter ziehen.")
        else:
            kal = " · ".join(self._quelle_text(q) for q in self.quellen if q.get("an", True)) or _t("alle Kalender ausgeschaltet")
            self.stand.setText(_t("%d Conteste · Zeiten in %s · %s") % (
                len(liste), _t("Ortszeit") if self.ortszeit.isChecked() else "UTC", kal))

    def _kopf(self):
        """Oberste Zeile: was gerade läuft, sonst der nächste Contest (bei „FT8 / FT4“ nur diese)."""
        jetzt = time.time()
        art = self.art.currentData()
        auswahl = [t for t in self.termine if art != "ft" or t["klasse"] == "ft"]
        laufend = [t for t in auswahl if t["beginn"] <= jetzt < t["ende"]]
        if laufend:
            teile = []
            for t in laufend[:4]:
                e, zone = self._zeit(t["ende"], mit_tag=t["ende"] - jetzt > 86400)
                teile.append(_t("%s (bis %s %s)") % (html.escape(t["name"]), e, zone))
            mehr = _t(" und %d weitere") % (len(laufend) - 4) if len(laufend) > 4 else ""
            self.jetzt.setText(_t("Jetzt läuft: %s") % (" · ".join(teile) + mehr))
            self.jetzt.setStyleSheet("QLabel{padding:4px 6px; border-radius:4px; font-weight:bold; "
                                     "background:#16a34a; color:#ffffff}")
            return
        naechster = next((t for t in auswahl if t["beginn"] > jetzt), None)
        if naechster:
            b, zone = self._zeit(naechster["beginn"])
            wann, _z = self._wann(naechster, jetzt)
            self.jetzt.setText(_t("Gerade läuft kein Contest. Nächster: %s – %s %s (%s)") % (
                html.escape(naechster["name"]), b, zone, wann))
        else:
            self.jetzt.setText(_t("Keine Conteste im Kalender.") if self.quellen else _t("Contest-Kalender: noch kein Kalender geladen."))
        self.jetzt.setStyleSheet("QLabel{padding:4px 6px; border-radius:4px; font-weight:bold; "
                                 "background:#334155; color:#ffffff}")

    def _gewaehlt(self):
        r = self.t.currentRow()
        if 0 <= r < len(self._angezeigt) and self.t.selectionModel().hasSelection():
            t = self._angezeigt[r]
            return t["name"], t["beginn"]
        return None

    def _termin(self):
        r = self.t.currentRow()
        if 0 <= r < len(self._angezeigt) and self.t.selectionModel().hasSelection():
            return self._angezeigt[r]
        return None

    def _auswahl(self):
        t = self._termin()
        self.btRegeln.setEnabled(bool(t and t.get("url")))
        if not t:
            self.details.setHtml("<p>Einen Contest in der Liste anklicken – hier stehen dann Zeiten, Beschreibung und "
                                 "der Link zu den Regeln.</p>")
            self._modus_knopf(None)
            return
        jetzt = time.time()
        b_utc = time.strftime("%d.%m.%Y %H:%M", time.gmtime(t["beginn"]))
        e_utc = time.strftime("%d.%m.%Y %H:%M", time.gmtime(t["ende"]))
        b_loc = time.strftime("%d.%m. %H:%M", time.localtime(t["beginn"]))
        e_loc = time.strftime("%d.%m. %H:%M", time.localtime(t["ende"]))
        wann, _z = self._wann(t, jetzt)
        info = html.escape(t.get("info", "")).replace("\n", "<br>")
        info = re.sub(r"(https?://[^\s<>&]+)", r'<a href="\1">\1</a>', info)
        teile = ["<h3>%s</h3>" % html.escape(t["name"]),
                 "<p><b>%s</b><br>%s – %s UTC<br>%s – %s %s</p>" % (html.escape(wann), b_utc, e_utc, b_loc, e_loc, _t("Ortszeit"))]
        if t.get("modi") and not re.search(r"^\s*Modes?\s*:", t.get("info", ""), re.M | re.I):
            teile.append("<p>%s %s</p>" % (_t("Betriebsart:"), html.escape(t["modi"])))
        if info:
            teile.append("<p>%s</p>" % info)
        if t.get("url"):
            teile.append('<p><a href="%s">%s</a></p>' % (html.escape(t["url"]), html.escape(t["url"])))
        teile.append('<p style="color:#64748b">%s %s</p>' % (_t("Quelle:"), html.escape(t["quelle"])))
        self.details.setHtml("".join(teile))
        self._modus_knopf(t)

    def _modus_knopf(self, t):
        ka = kontest_art(t["name"]) if t else 0
        aktiv = self.app.kontest() if hasattr(self.app, "kontest") else 0
        self._modus_ziel = ka
        if ka:
            self.btModus.setVisible(True)
            if aktiv == ka:
                self.btModus.setText("Contest-Modus ausschalten")
            else:
                self.btModus.setText(_t("Contest-Modus „%s“ einschalten") % dxm_kontest.NAME[ka])
            self.btModus.setToolTip("Schaltet Einstellungen → Advanced → „Special operating activity“ passend zu diesem Contest.")
        elif aktiv:
            self.btModus.setVisible(True)
            self.btModus.setText("Contest-Modus ausschalten")
            self.btModus.setToolTip(_t("Contest-Modus „%s“ ist an.") % dxm_kontest.NAME.get(aktiv, ""))
        else:
            self.btModus.setVisible(False)

    def _modus(self):
        c = self.app.E.c
        ka = getattr(self, "_modus_ziel", 0)
        if self.app.kontest() and (not ka or self.app.kontest() == ka):
            c["SpecialOpActivity"] = "false"
            text = "Contest-Modus ausgeschaltet."
        elif ka:
            c["SpecialOpActivity"] = "true"
            c["SelectedActivity"] = str(ka)
            if ka == dxm_kontest.RTTY and not str(c.get("RTTY_Exchange", "") or "").strip():
                c["RTTY_Exchange"] = "DX"
            text = "Contest-Modus „%s“ eingeschaltet." % dxm_kontest.NAME[ka]
        else:
            return
        self.app.E.speichern()
        self.app.kontest_anzeige()
        self.app.genStdMsgs(schritt=False)
        if not self.app.kontest() and c.get("SpecialOpActivity") == "true":
            text = "Contest-Modus „%s“ eingeschaltet – er gilt nur in FT8, FT4 und FT2." % dxm_kontest.NAME[ka]
        self.app.status(text, 10000)
        self._auswahl()

    def _regeln(self):
        t = self._termin()
        if t and t.get("url"):
            QDesktopServices.openUrl(QUrl(t["url"]))
