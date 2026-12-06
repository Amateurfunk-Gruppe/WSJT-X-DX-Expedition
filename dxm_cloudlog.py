# -*- coding: utf-8 -*-
"""Cloudlog / Wavelog: jedes neue QSO gleich nach dem Loggen ins Online-Logbuch senden (wie WS).

Benutzt die API von Cloudlog (auch Wavelog, gleiche Schnittstelle):
  POST <URL>/index.php/api/qso       {"key", "station_profile_id", "type": "adif", "string": "<ADIF-Satz>"}
  GET  <URL>/index.php/api/station_info/<key>   → Stationsprofile (zum Prüfen und Auswählen)
Der API-Schlüssel wird wie der QRZ-Schlüssel mit Windows-DPAPI verschlüsselt gespeichert.
Einstellen: Datei → Log-Upload …, unten „Cloudlog / Wavelog“."""
import json
import threading
import urllib.error
import urllib.request

from PyQt5.QtCore import QObject, pyqtSignal

import dxm_qrz

AGENT = {"User-Agent": "WSJT-X-DX-Expedition", "Content-Type": "application/json", "Accept": "application/json"}


def _basis(url):
    url = (url or "").strip().rstrip("/")
    if url and not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    for ende in ("/index.php", "/index.php/api", "/api"):
        if url.lower().endswith(ende):
            url = url[:-len(ende)]
    return url


def _aufruf(url, daten=None, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(daten).encode("utf-8") if daten is not None else None,
                                 headers=AGENT, method="POST" if daten is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read().decode("utf-8", "replace")


def _adif(rec):
    return "".join("<%s:%d>%s" % (k.lower(), len(str(v)), v) for k, v in rec.items() if str(v) != "") + "<eor>"


class Cloudlog(QObject):
    meldung = pyqtSignal(str)
    geprueft = pyqtSignal(bool, str, list)        # ok, Text, [(id, Name), …]

    def __init__(self, E, log=print):
        super().__init__()
        self.E, self.log = E, log
        self.cfg = E.m.setdefault("Cloudlog", {})

    # ---------- Einstellungen ----------
    def an(self):
        return bool(self.cfg.get("An")) and bool(self.cfg.get("URL")) and bool(self.key())

    def key(self):
        return dxm_qrz.schluessel_lesen(self.cfg)

    def setzen(self, an, url, key, station):
        self.cfg["An"] = bool(an)
        self.cfg["URL"] = _basis(url)
        if key is not None:
            dxm_qrz.schluessel_speichern(self.cfg, key.strip())
        self.cfg["Station"] = str(station or "").strip()
        self.E.speichern()

    # ---------- Prüfen: Stationsprofile holen ----------
    def pruefen(self, url, key):
        def lauf():
            basis = _basis(url)
            for pfad in ("/index.php/api/station_info/", "/api/station_info/"):
                try:
                    code, text = _aufruf(basis + pfad + key.strip())
                    daten = json.loads(text)
                    if isinstance(daten, dict) and daten.get("status") == "failed":
                        self.geprueft.emit(False, daten.get("reason", "Schlüssel abgelehnt"), [])
                        return
                    liste = [(str(s.get("station_id", "")), "%s – %s" % (s.get("station_profile_name", ""),
                                                                         s.get("station_callsign", "")))
                             for s in (daten if isinstance(daten, list) else [])]
                    self.geprueft.emit(True, "Verbunden: %d Stationsprofil(e)" % len(liste), liste)
                    return
                except urllib.error.HTTPError as e:
                    letzter = "HTTP %s" % e.code
                    if e.code in (401, 403):
                        self.geprueft.emit(False, "Schlüssel abgelehnt (%s)" % letzter, [])
                        return
                except Exception as e:
                    letzter = str(e)
            self.geprueft.emit(False, "Keine Verbindung: %s" % letzter, [])
        threading.Thread(target=lauf, daemon=True).start()

    # ---------- Senden ----------
    def senden(self, rec, zwingen=False):
        if not (zwingen or self.an()):
            return
        import dxm_log
        if not dxm_log.amateurfunk(rec):                 # CB-Funk (11 m) gehört nicht ins Amateurfunk-Logbuch
            self.meldung.emit("Cloudlog: QSO mit %s ist CB-Funk (11 m) – nicht gesendet." % rec.get("CALL", ""))
            return
        daten = {"key": self.key(), "station_profile_id": self.cfg.get("Station") or "1", "type": "adif",
                 "string": _adif(rec)}
        basis = self.cfg.get("URL", "")
        call = rec.get("CALL", "")

        def lauf():
            letzter = ""
            for pfad in ("/index.php/api/qso", "/api/qso"):
                try:
                    code, text = _aufruf(basis + pfad, daten)
                    try:
                        antwort = json.loads(text)
                    except ValueError:
                        antwort = {}
                    if antwort.get("status") in ("created", "ok", "success") or code in (200, 201) and \
                            antwort.get("status") not in ("failed", "abort"):
                        self.log("Cloudlog: %s gesendet" % call)
                        self.meldung.emit("Cloudlog: QSO mit %s gesendet." % call)
                    else:
                        grund = antwort.get("reason") or antwort.get("messages") or text[:120]
                        self.log("Cloudlog: %s abgelehnt: %s" % (call, grund))
                        self.meldung.emit("Cloudlog: QSO mit %s abgelehnt – %s" % (call, grund))
                    return
                except urllib.error.HTTPError as e:
                    letzter = "HTTP %s" % e.code
                    if e.code != 404:
                        break
                except Exception as e:
                    letzter = str(e)
                    break
            self.log("Cloudlog: %s nicht gesendet: %s" % (call, letzter))
            self.meldung.emit("Cloudlog: QSO mit %s nicht gesendet – %s" % (call, letzter))
        threading.Thread(target=lauf, daemon=True).start()
