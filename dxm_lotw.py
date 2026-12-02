# -*- coding: utf-8 -*-
"""LoTW automatisch: neue QSOs von selbst über TQSL hochladen und Bestätigungen (QSLs) von LoTW holen.

Hochladen: wie der Knopf „Senden“ im Fenster Log-Upload (TQSL signiert, offizieller Weg), nur von selbst –
  kurz nach jedem neuen QSO (gesammelt, höchstens alle 10 Minuten). Schlägt es fehl (z. B. noch kein
  Rufzeichen-Zertifikat), wird es erst nach 2 Stunden wieder versucht und einmal gemeldet.
Bestätigungen: LoTW-Bericht lotwreport.adi mit Rufzeichen und LoTW-Kennwort (das von der ARRL-Mail),
  höchstens alle 6 Stunden, nur seit der letzten Abfrage. Die Bestätigungen kommen in eine eigene Datei
  (%LOCALAPPDATA%\\WSJT-X DX Expedition\\LoTW-Bestaetigungen.json) – die Log-Datei selbst bleibt
  unverändert. Beim Lesen des Logs wird LOTW_QSL_RCVD=Y ergänzt: Logbuch-Spalte „LoTW“, Statistik
  und die grünen Länder auf der Karte („Gearbeitet“) zeigen die Bestätigungen.
Das Kennwort wird unter Windows mit DPAPI verschlüsselt gespeichert (nur dein Windows-Konto kann es lesen).
"""
import base64
import datetime
import json
import os
import threading
import time
import urllib.parse
import urllib.request

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

ORDNER = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share"), "WSJT-X DX Expedition")
DATEI = os.path.join(ORDNER, "LoTW-Bestaetigungen.json")
BERICHT = "https://lotw.arrl.org/lotwuser/lotwreport.adi"
UA = "WSJT-X-DX-Expedition"

HOCH_ABSTAND = 10 * 60          # höchstens alle 10 Minuten hochladen
HOCH_FEHLER_PAUSE = 2 * 3600    # nach einem Fehler 2 Stunden Ruhe
HOLEN_ABSTAND = 6 * 3600        # Bestätigungen höchstens alle 6 Stunden


# ---------------------------------------------------------------- Kennwort sicher ablegen
def _dpapi(daten, schuetzen):
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    rein = BLOB(len(daten), ctypes.cast(ctypes.create_string_buffer(daten, len(daten)), ctypes.POINTER(ctypes.c_char)))
    raus = BLOB()
    f = ctypes.windll.crypt32.CryptProtectData if schuetzen else ctypes.windll.crypt32.CryptUnprotectData
    if not f(ctypes.byref(rein), None, None, None, None, 0x01, ctypes.byref(raus)):
        raise OSError("DPAPI")
    try:
        return ctypes.string_at(raus.pbData, raus.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(raus.pbData)


def kennwort_verpacken(klartext):
    if not klartext:
        return ""
    b = klartext.encode("utf-8")
    if os.name == "nt":
        try:
            return "dpapi:" + base64.b64encode(_dpapi(b, True)).decode("ascii")
        except Exception:
            pass
    return "b64:" + base64.b64encode(b).decode("ascii")


def kennwort_auspacken(wert):
    try:
        if wert.startswith("dpapi:"):
            return _dpapi(base64.b64decode(wert[6:]), False).decode("utf-8")
        if wert.startswith("b64:"):
            return base64.b64decode(wert[4:]).decode("utf-8")
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------- Bestätigungen
def _schluessel(call, band, mode, datum):
    return "%s|%s|%s|%s" % ((call or "").upper(), (band or "").lower(), (mode or "").upper(), datum or "")


def _minuten(zeit):
    z = (zeit or "") + "0000"
    try:
        return int(z[:2]) * 60 + int(z[2:4])
    except ValueError:
        return None


_cache = {"mtime": None, "index": {}}


def _laden():
    try:
        with open(DATEI, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"seit": "", "qsl": []}


def _index():
    try:
        mt = os.path.getmtime(DATEI)
    except OSError:
        return {}
    if _cache["mtime"] != mt:
        idx = {}
        for q in _laden().get("qsl", []):
            idx.setdefault(_schluessel(q["call"], q["band"], q["mode"], q["datum"]), []).append(q)
        _cache.update(mtime=mt, index=idx)
    return _cache["index"]


def ergaenzen(recs):
    """Log-Datensätze um die LoTW-Bestätigung ergänzen (nur im Speicher, die Datei bleibt unverändert)."""
    idx = _index()
    if not idx:
        return recs
    for r in recs:
        if (r.get("LOTW_QSL_RCVD") or "").upper() == "Y":
            continue
        mode = r.get("SUBMODE") or r.get("MODE", "")
        for q in idx.get(_schluessel(r.get("CALL"), r.get("BAND"), mode, r.get("QSO_DATE")), []) + \
                idx.get(_schluessel(r.get("CALL"), r.get("BAND"), r.get("MODE", ""), r.get("QSO_DATE")), []):
            a, b = _minuten(r.get("TIME_ON")), _minuten(q.get("zeit"))
            if a is None or b is None or abs(a - b) <= 30:
                r["LOTW_QSL_RCVD"] = "Y"
                if q.get("qsl_datum"):
                    r["LOTW_QSLRDATE"] = q["qsl_datum"]
                break
    return recs


def bericht_holen(call, kennwort, seit=""):
    """Bestätigte QSOs seit `seit` (JJJJ-MM-TT) von LoTW. Gibt (Liste, neues_seit) zurück."""
    import dxm_log
    par = {"login": call, "password": kennwort, "qso_query": "1", "qso_qsl": "yes", "qso_owncall": call,
           "qso_qsldetail": "yes", "qso_qslsince": seit or "1990-01-01"}
    daten = urllib.parse.urlencode(par)
    # zuerst per POST (Kennwort nicht in der Adresse); kennt der Server das nicht, wie dokumentiert per GET
    text = ""
    for req in (urllib.request.Request(BERICHT, data=daten.encode("ascii"), headers={"User-Agent": UA}),
                urllib.request.Request(BERICHT + "?" + daten, headers={"User-Agent": UA})):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                text = r.read(20_000_000).decode("utf-8", "replace")
        except Exception:
            text = ""
            continue
        if "<eoh>" in text.lower() or "password" in text.lower() or "incorrect" in text.lower():
            break
    if "<eoh>" not in text.lower():
        tl = text.lower()
        if "password" in tl or "incorrect" in tl or "login" in tl:
            raise ValueError("LoTW: Rufzeichen oder Kennwort falsch")
        raise ValueError("LoTW: unerwartete Antwort")
    kopf = text[:text.lower().find("<eoh>")]
    neu_seit = ""
    import re
    m = re.search(r"<APP_LoTW_LASTQSL:\d+>([0-9-]{10})", kopf, re.I)
    if m:
        neu_seit = m.group(1)
    aus = []
    for rec in dxm_log.adif_records(text[text.lower().find("<eoh>") + 5:]):
        if (rec.get("QSL_RCVD") or "").upper() != "Y":
            continue
        aus.append({"call": rec.get("CALL", "").upper(), "band": rec.get("BAND", "").lower(),
                    "mode": (rec.get("SUBMODE") or rec.get("MODE", "")).upper(), "datum": rec.get("QSO_DATE", ""),
                    "zeit": rec.get("TIME_ON", ""), "qsl_datum": rec.get("QSLRDATE", "")})
    return aus, neu_seit


def speichern_neu(liste, neu_seit):
    d = _laden()
    da = {(q["call"], q["band"], q["mode"], q["datum"], q["zeit"]) for q in d.get("qsl", [])}
    neu = [q for q in liste if (q["call"], q["band"], q["mode"], q["datum"], q["zeit"]) not in da]
    d["qsl"] = d.get("qsl", []) + neu
    if neu_seit:
        d["seit"] = neu_seit
    d["stand"] = time.time()
    os.makedirs(ORDNER, exist_ok=True)
    with open(DATEI, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)
    return len(neu), len(d["qsl"])


def anzahl():
    return len(_laden().get("qsl", []))


# ---------------------------------------------------------------- im Hintergrund
class LotwAuto(QObject):
    gemeldet = pyqtSignal(str)
    geholt = pyqtSignal(object, object)              # (Ergebnis-Text, Fehler oder None)

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.up = app.upload
        self._hoch_zuletzt = 0.0
        self._hoch_pause_bis = 0.0
        self._fehler_gemeldet = False
        self._holt = False
        self.up.lotw_fertig.connect(self._hoch_fertig)
        self.geholt.connect(self._geholt)
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self.pruefen)
        self.uhr.start(60 * 1000)
        QTimer.singleShot(20 * 1000, self.pruefen)

    def cfg(self):
        return self.up.cfg("lotw")

    def text(self):
        c = self.cfg()
        teile = []
        if c.get("LetzterUpload"):
            teile.append("zuletzt gesendet %s" % c["LetzterUpload"])
        if c.get("LetzteBestaetigung"):
            teile.append("Bestätigungen geholt %s (%d bestätigt)" % (c["LetzteBestaetigung"], anzahl()))
        if c.get("LetzterFehler"):
            teile.append("letzter Fehler: %s" % c["LetzterFehler"])
        return " · ".join(teile)

    def pruefen(self):
        c = self.cfg()
        jetzt = time.time()
        if c.get("Auto") and "lotw" in self.up.aktiv() and jetzt >= self._hoch_pause_bis \
                and jetzt - self._hoch_zuletzt >= HOCH_ABSTAND and self.up.offen("lotw") > 0 \
                and "lotw" not in self.up.vorgemerkt:
            self._hoch_zuletzt = jetzt
            self._auto_laeuft = True
            self.up.lotw_senden()
        if c.get("Holen") and c.get("PW") and jetzt - float(c.get("HolenZeit", 0)) >= HOLEN_ABSTAND:
            self.holen()

    def _hoch_fertig(self, code, text):
        if not getattr(self, "_auto_laeuft", False):
            return                                     # Klick im Fenster: das Fenster kümmert sich
        self._auto_laeuft = False
        c = self.cfg()
        if code in (0, 8, 9):
            self.up.erledigt("lotw")
            c["LetzterUpload"] = time.strftime("%d.%m. %H:%M")
            c.pop("LetzterFehler", None)
            self._fehler_gemeldet = False
            self.app.status("LoTW: " + text, 8000)
        elif code == -2:
            pass
        else:
            self.up.vorgemerkt.pop("lotw", None)
            self._hoch_pause_bis = time.time() + HOCH_FEHLER_PAUSE
            c["LetzterFehler"] = text
            if not self._fehler_gemeldet:
                self._fehler_gemeldet = True
                self.app.status("LoTW automatisch: %s – neuer Versuch in 2 Stunden." % text, 15000)
        try:
            self.app.E.speichern()
        except Exception:
            pass

    def holen(self, sofort=False):
        if self._holt:
            return
        c = self.cfg()
        pw = kennwort_auspacken(c.get("PW", ""))
        call = (getattr(self.app, "my_call", "") or "").upper()
        if not pw or not call:
            self.geholt.emit(None, "Rufzeichen oder LoTW-Kennwort fehlt")
            return
        self._holt = True
        c["HolenZeit"] = time.time()
        seit = _laden().get("seit", "")

        def lauf():
            try:
                liste, neu_seit = bericht_holen(call, pw, seit)
                neu, alle = speichern_neu(liste, neu_seit)
                self.geholt.emit((neu, alle), None)
            except Exception as ex:
                self.geholt.emit(None, str(ex))
        threading.Thread(target=lauf, daemon=True).start()

    def _geholt(self, erg, fehler):
        self._holt = False
        c = self.cfg()
        if fehler:
            c["LetzterFehler"] = fehler
            self.app.status("LoTW-Bestätigungen: " + fehler, 12000)
        else:
            neu, alle = erg
            c["LetzteBestaetigung"] = time.strftime("%d.%m. %H:%M")
            c.pop("LetzterFehler", None)
            if neu:
                self.app.status("LoTW: %d neue Bestätigung%s – zusammen %d." % (neu, "" if neu == 1 else "en", alle), 12000)
                for f in (lambda: self.app.logbuch.laden(), lambda: self.app.karte.gearbeitet_neu(True)):
                    try:
                        f()
                    except Exception:
                        pass
        try:
            self.app.E.speichern()
        except Exception:
            pass
