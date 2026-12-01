# -*- coding: utf-8 -*-
"""DX-Kalender: angekündigte DX-Expeditionen automatisch laden und aktuell halten.

Quellen (abschaltbar, eigene ergänzbar):
  - NG3K „Announced DX Operations“ (ADXO) – https://www.ng3k.com/misc/adxo.html
  - IZ5CML / Hamradioweb DXpedition Planner – ICS-Kalender https://iz5cml.it/icalendar.ics
  - beliebige weitere ICS-Adressen und ICS-Dateien vom PC

Abgefragt wird höchstens alle 12 Stunden (die Seiten werden von Hand gepflegt, öfter bringt nichts).
Das Ergebnis liegt in %LOCALAPPDATA%\\WSJT-X DX Expedition\\DX-Kalender.json und ist beim
nächsten Start sofort da, auch ohne Internet.

Laufende Expeditionen (heute zwischen Beginn und Ende, je ein Tag Spielraum) kommen automatisch
in die Liste „DX-Expeditionen“ (Reiter Gesucht & Alarm) – mit Markierung, Ton und Hervorhebung
wie von Hand eingetragene. Vorbei = automatisch wieder heraus. Von Hand eingetragene bleiben.
"""
import datetime
import html
import json
import os
import re
import threading
import time
import urllib.request

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

ORDNER = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share"), "WSJT-X DX Expedition")
CACHE = os.path.join(ORDNER, "DX-Kalender.json")
ABSTAND = 12 * 3600                  # höchstens alle 12 Stunden abfragen
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WSJT-X-DX-Expedition/1.3"

QUELLEN = [
    {"name": "NG3K", "url": "https://www.ng3k.com/misc/adxo.html", "art": "ng3k", "on": True},
    {"name": "IZ5CML", "url": "https://www.iz5cml.it/icalendar.ics", "art": "ics", "on": True},
]

CALL_RE = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9]{1,4}(?:/[A-Z0-9]{1,8})*$|^(?=.*\d)[A-Z0-9]{1,8}(?:/[A-Z0-9]{1,8})+$")
MONATE = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}


def _ist_call(t):
    t = (t or "").upper().strip()
    return bool(t) and len(t) <= 16 and bool(re.match(r"^[A-Z0-9/]+$", t)) and bool(re.search(r"\d", t)) \
        and bool(re.search(r"[A-Z]", t))


# ---------------------------------------------------------------- ICS
def _ics_datum(wert, ende=False, nur_datum=False):
    """20261204 oder 20261204T120000Z → 'JJJJ-MM-TT'. Ganztägiges DTEND ist „bis ausschließlich“ → −1 Tag."""
    m = re.match(r"(\d{4})(\d{2})(\d{2})", wert or "")
    if not m:
        return ""
    d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if ende and nur_datum:
        d -= datetime.timedelta(days=1)
    return d.isoformat()


def ics_lesen(text, quelle="ICS"):
    """ICS-Text → Liste von Einträgen. Contests und Einträge ohne Rufzeichen werden übersprungen."""
    zeilen = []
    for z in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if z[:1] in (" ", "\t") and zeilen:                 # gefaltete Zeile (RFC 5545)
            zeilen[-1] += z[1:]
        else:
            zeilen.append(z)
    aus, ev, tiefe = [], None, 0
    for z in zeilen:
        if z == "BEGIN:VEVENT":
            ev, tiefe = {}, 0
            continue
        if ev is None:
            continue
        if z.startswith("BEGIN:"):
            tiefe += 1                                      # VALARM o. ä. überspringen
            continue
        if z.startswith("END:") and z != "END:VEVENT":
            tiefe -= 1
            continue
        if z == "END:VEVENT":
            e = _ics_eintrag(ev, quelle)
            if e:
                aus.append(e)
            ev = None
            continue
        if tiefe:
            continue
        k, _, v = z.partition(":")
        name, *param = k.split(";")
        ev[name.upper()] = (v, [p.upper() for p in param])
    return aus


def _ics_text(v):
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def _ics_eintrag(ev, quelle):
    summ = _ics_text(ev.get("SUMMARY", ("", []))[0]).strip()
    kat = ev.get("CATEGORIES", ("", []))[0].lower()
    if "contest" in kat or summ.lower().endswith("contest"):
        return None
    worte = [w for w in re.split(r"\s+", summ.replace(",", " ")) if w]
    call = next((w.upper() for w in worte if _ist_call(w)), "")
    if not call:
        return None
    v, pv = ev.get("DTSTART", ("", []))
    b, pb = ev.get("DTEND", ("", []))
    von = _ics_datum(v)
    bis = _ics_datum(b, ende=True, nur_datum="VALUE=DATE" in pb or len(b) == 8) or von
    iota = next((w.upper() for w in worte if re.match(r"^(AF|AN|AS|EU|NA|OC|SA)-?\d{3}$", w.upper())), "")
    beschr = _ics_text(ev.get("DESCRIPTION", ("", []))[0])
    beschr = "\n".join(l for l in beschr.splitlines() if l.strip() and "Creato con" not in l
                        and not re.match(r"^\s*(DXpedition|Contest|Sito web|Web ?site)\s*:", l, re.I))
    return {"call": call, "von": von, "bis": bis, "land": "", "qsl": "", "iota": iota,
            "info": beschr.replace("\n", " · ").strip(), "url": ev.get("URL", ("", []))[0].strip(), "quelle": [quelle]}


# ---------------------------------------------------------------- NG3K ADXO
def _ohne_tags(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", s or "")).replace("\xa0", " ").strip()


def _ng3k_datum(s):
    m = re.match(r"(\d{4})\s+([A-Za-z]{3})(\d{1,2})", (s or "").strip())
    if not m or m.group(2).title() not in MONATE:
        return ""
    try:
        return datetime.date(int(m.group(1)), MONATE[m.group(2).title()], int(m.group(3))).isoformat()
    except ValueError:
        return ""


def ng3k_lesen(text):
    aus = []
    for zeile in re.findall(r'<tr[^>]*class="adxoitem"[^>]*>(.*?)</tr>', text, re.S | re.I):
        zellen = re.findall(r"<td[^>]*>(.*?)</td>", zeile, re.S | re.I)
        if len(zellen) < 7:
            continue
        von, bis = _ng3k_datum(_ohne_tags(zellen[0])), _ng3k_datum(_ohne_tags(zellen[1]))
        land = _ohne_tags(zellen[2])
        info = re.sub(r"\s+", " ", _ohne_tags(zellen[6]))
        callzelle = zellen[3]
        m = re.search(r'<span class="call">(.*?)</span>', callzelle, re.S | re.I)
        call = _ohne_tags(m.group(1) if m else callzelle).split()[0].upper() if _ohne_tags(m.group(1) if m else callzelle) else ""
        # „VP2V“ / „PJ7“ in der Spalte, das volle Rufzeichen steht im Text („as VP2V/WE9G“) oder im Spots-Link
        voll = re.search(r"\bas\s+([A-Z0-9]+/[A-Z0-9/]+)", info)
        spots = re.search(r"[?&](?:amp;)?c=([A-Z0-9/]+)", callzelle)
        if voll:
            call = voll.group(1)
        elif spots and "/" in spots.group(1):
            call = spots.group(1)
        if not _ist_call(call) or not von:
            continue
        url = re.search(r'<span class="call">\s*<a href="([^"]+)"', callzelle, re.I)
        iota = re.search(r"\b(AF|AN|AS|EU|NA|OC|SA)-\d{3}\b", info)
        aus.append({"call": call, "von": von, "bis": bis or von, "land": land, "qsl": _ohne_tags(zellen[4]),
                    "iota": iota.group(0) if iota else "", "info": info, "url": url.group(1) if url else "",
                    "quelle": ["NG3K"]})
    return aus


# ---------------------------------------------------------------- zusammenführen
def zusammen(listen):
    """Mehrere Quellen: ein Eintrag je Rufzeichen und Zeitraum (überlappende Zeiträume werden vereint)."""
    aus = []
    for liste in listen:
        for e in liste:
            gleich = next((a for a in aus if a["call"] == e["call"] and a["von"] <= (e["bis"] or e["von"])
                           and e["von"] <= (a["bis"] or a["von"])), None)
            if gleich is None:
                aus.append(dict(e, quelle=list(e["quelle"])))
                continue
            gleich["von"] = min(gleich["von"], e["von"])
            gleich["bis"] = max(gleich["bis"], e["bis"])
            for k in ("land", "qsl", "iota", "url"):
                gleich[k] = gleich[k] or e[k]
            if e["info"] and e["info"] not in gleich["info"]:
                gleich["info"] = (gleich["info"] + " · " + e["info"]).strip(" ·")
            gleich["quelle"] = sorted(set(gleich["quelle"] + e["quelle"]))
    aus.sort(key=lambda e: (e["von"], e["call"]))
    return aus


def status(e, heute=None):
    """'läuft', 'bald' (≤ 14 Tage), 'später' oder 'vorbei'."""
    heute = heute or datetime.date.today().isoformat()
    if e["bis"] and e["bis"] < heute:
        return "vorbei"
    if e["von"] <= heute:
        return "läuft"
    bald = (datetime.date.fromisoformat(heute) + datetime.timedelta(days=14)).isoformat()
    return "bald" if e["von"] <= bald else "später"


def aktiv(e, heute=None, spiel=1):
    """Heute aktiv? Je `spiel` Tage vor Beginn und nach Ende mitgerechnet (Zeitzonen, Verlängerungen)."""
    d = datetime.date.fromisoformat(heute) if heute else datetime.date.today()
    try:
        von = datetime.date.fromisoformat(e["von"]) - datetime.timedelta(days=spiel)
        bis = datetime.date.fromisoformat(e["bis"] or e["von"]) + datetime.timedelta(days=spiel)
    except ValueError:
        return False
    return von <= d <= bis


# ---------------------------------------------------------------- Laden im Hintergrund
def _holen(url):
    """Seite laden. Manche Server (IZ5CML) antworten auf ungewohnte Kopfzeilen mit 406 –
    dann ein zweiter Versuch wie ein gewöhnlicher Browser, notfalls mit/ohne „www.“."""
    versuche = [
        {"User-Agent": UA, "Accept": "*/*"},
        {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120.0 Safari/537.36",
         "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
         "Accept-Language": "de-DE,de;q=0.9,en;q=0.8"},
    ]
    andere = url.replace("://www.", "://") if "://www." in url else url.replace("://", "://www.", 1)
    fehler = None
    for u in (url, andere):
        for kopf in versuche:
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=kopf), timeout=30) as r:
                    roh = r.read(3_000_000)
                break
            except Exception as ex:
                fehler = ex
        else:
            continue
        break
    else:
        raise fehler
    for kod in ("utf-8", "latin-1"):
        try:
            return roh.decode(kod)
        except UnicodeDecodeError:
            continue
    return roh.decode("utf-8", "replace")


def quelle_lesen(q):
    """Eine Quelle (Adresse oder Datei) lesen → Liste. Fehler werfen eine Ausnahme."""
    ort = q.get("url") or q.get("datei", "")
    if q.get("datei"):
        with open(q["datei"], encoding="utf-8", errors="replace") as f:
            text = f.read()
    else:
        text = _holen(ort)
    art = q.get("art") or ("ng3k" if "ng3k.com" in ort.lower() else "ics")
    if art == "ng3k":
        return ng3k_lesen(text)
    if "BEGIN:VCALENDAR" not in text[:2000].upper():
        raise ValueError("keine ICS-Datei")
    return ics_lesen(text, q.get("name") or os.path.basename(ort) or "ICS")


class DXKalender(QObject):
    fertig = pyqtSignal(object, object)        # (Einträge, Meldungen)

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.eintraege, self.stand, self.meldungen = [], 0, []
        self._laeuft = False
        try:
            with open(CACHE, encoding="utf-8") as f:
                d = json.load(f)
            self.eintraege, self.stand, self.meldungen = d.get("eintraege", []), d.get("stand", 0), d.get("meldungen", [])
        except Exception:
            pass
        self.fertig.connect(self._uebernehmen)
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self.pruefen)
        self.uhr.start(30 * 60 * 1000)
        QTimer.singleShot(8000, self.pruefen)       # kurz nach dem Start, wenn der Stand älter als 12 h ist
        QTimer.singleShot(1500, self.liste_abgleichen)

    def an(self):
        return bool(self.app.E.m.get("DXKalender", True))

    def quellen(self):
        m = self.app.E.m
        if "DXKalenderQuellen" not in m:
            m["DXKalenderQuellen"] = [dict(q) for q in QUELLEN]
        for q in m["DXKalenderQuellen"]:                 # alte Adresse ohne www (406) umstellen
            if q.get("url") == "https://iz5cml.it/icalendar.ics":
                q["url"] = "https://www.iz5cml.it/icalendar.ics"
        return m["DXKalenderQuellen"]

    def pruefen(self):
        if self.an() and time.time() - self.stand >= ABSTAND:
            self.laden()

    def laden(self):
        """Alle eingeschalteten Quellen im Hintergrund lesen."""
        if self._laeuft:
            return
        self._laeuft = True
        qs = [dict(q) for q in self.quellen() if q.get("on", True)]

        def arbeit():
            listen, meld = [], []
            for q in qs:
                try:
                    l = quelle_lesen(q)
                    listen.append(l)
                    meld.append("%s: %d Einträge" % (q.get("name") or q.get("url") or q.get("datei"), len(l)))
                except Exception as ex:
                    meld.append("%s: nicht erreichbar (%s)" % (q.get("name") or q.get("url") or q.get("datei"), ex))
            self.fertig.emit(zusammen(listen) if listen else None, meld)
        threading.Thread(target=arbeit, daemon=True).start()

    def _uebernehmen(self, eintraege, meld):
        self._laeuft = False
        self.meldungen = meld
        if eintraege is not None:
            self.eintraege, self.stand = eintraege, time.time()
            try:
                os.makedirs(ORDNER, exist_ok=True)
                with open(CACHE, "w", encoding="utf-8") as f:
                    json.dump({"stand": self.stand, "eintraege": self.eintraege, "meldungen": meld}, f, ensure_ascii=False)
            except Exception:
                pass
        try:
            from dxmonitor import log
            log("DX-Kalender: " + "; ".join(meld))
        except Exception:
            pass
        self.liste_abgleichen()

    # ---- Liste „DX-Expeditionen“ aktuell halten ----
    def liste_abgleichen(self):
        """Laufende Expeditionen als „auto“-Einträge in die Liste; vorbei = wieder heraus.
        Von Hand eingetragene bleiben unberührt; ein abgehakter Kalender-Eintrag bleibt abgehakt."""
        m = self.app.E.m
        liste = m.setdefault("DXExpeditionen", [])
        aus = set(m.get("DXKalenderAus", []))
        for w in liste:                                   # abgehakte Kalender-Einträge merken
            if w.get("auto") and not w.get("on", True):
                aus.add(w["p"])
            elif w.get("auto"):
                aus.discard(w["p"])
        hand = [w for w in liste if not w.get("auto")]
        weg = set(m.get("DXKalenderWeg", []))
        from dxm_alarm import muster_passt
        neu = []
        if self.an():
            for e in self.eintraege:
                if not aktiv(e) or e["call"] in weg or any(muster_passt(e["call"], w["p"]) for w in hand) \
                        or any(w["p"] == e["call"] for w in neu):
                    continue
                lk = self.app.cty.lookup(e["call"])
                land = (self.app.cty.name(lk["e"], "de") if lk else "") or e["land"]     # deutscher Name bevorzugt
                bis = e["bis"][8:10] + "." + e["bis"][5:7] + "." if e["bis"] else ""
                neu.append({"p": e["call"], "note": "%s · bis %s · Kalender" % (land, bis) if land else "bis %s · Kalender" % bis,
                            "on": e["call"] not in aus, "auto": True, "info": e["info"], "url": e["url"]})
        aenderung = [(w["p"], w.get("on", True), w["note"]) for w in liste if w.get("auto")] != \
                    [(w["p"], w["on"], w["note"]) for w in neu]
        m["DXKalenderAus"] = sorted(aus)
        if aenderung:
            liste[:] = hand + neu
            try:
                self.app.E.speichern()
            except Exception:
                pass
            try:
                self.app._dxe_neu_zeichnen()
            except Exception:
                pass
        try:
            self.app.alarm.kalender_status()
        except Exception:
            pass

    def stand_text(self):
        if not self.stand:
            return "noch nicht geladen"
        z = time.strftime("%d.%m. %H:%M", time.localtime(self.stand))
        lauf = sum(1 for e in self.eintraege if status(e) == "läuft")
        komm = sum(1 for e in self.eintraege if status(e) in ("bald", "später"))
        return "Stand %s · %d laufen gerade, %d angekündigt" % (z, lauf, komm)
