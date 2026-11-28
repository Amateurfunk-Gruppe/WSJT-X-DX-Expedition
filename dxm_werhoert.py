# -*- coding: utf-8 -*-
"""„Wer hört mich“: Empfangsmeldungen deines Rufzeichens von PSK Reporter abholen
(wie die Karte auf pskreporter.info). PSK Reporter bittet, höchstens alle 5 Minuten zu fragen."""
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from PyQt5.QtCore import QObject, QTimer, pyqtSignal

ADRESSE = "https://retrieve.pskreporter.info/query"
ABSTAND = 5 * 60            # Sekunden zwischen zwei Abfragen (Bitte von PSK Reporter)


def auswerten(xml_text, mein_call):
    """XML von PSK Reporter → Liste von Meldungen (je Empfänger nur die neueste)."""
    wurzel = ET.fromstring(xml_text)
    neu = {}
    for r in wurzel.iter("receptionReport"):
        a = r.attrib
        if a.get("senderCallsign", "").upper() != mein_call.upper():
            continue
        rx = a.get("receiverCallsign", "").upper()
        if not rx:
            continue
        try:
            t = int(a.get("flowStartSeconds", "0"))
            f = int(a.get("frequency", "0") or 0)
            snr = int(a.get("sNR")) if a.get("sNR") not in (None, "") else None
        except ValueError:
            continue
        alt = neu.get(rx)
        m = {"call": rx, "grid": a.get("receiverLocator", "")[:6], "t": t, "freq": f, "snr": snr,
             "mode": a.get("mode", ""), "n": (alt["n"] + 1) if alt else 1, "erst": min(t, alt["erst"]) if alt else t}
        if alt is None or t >= alt["t"]:
            neu[rx] = m
        else:
            alt["n"], alt["erst"] = m["n"], m["erst"]
    return list(neu.values())


class WerHoert(QObject):
    daten = pyqtSignal(list, str)        # Meldungen, Fehlertext ("" = ok)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.letzte = 0.0
        self.laeuft = False
        self.t = QTimer(self)
        self.t.timeout.connect(self.abfragen)

    def an(self, ein):
        if ein:
            self.t.start(60 * 1000)          # jede Minute prüfen, ob 5 Minuten um sind
            self.abfragen()
        else:
            self.t.stop()

    def abfragen(self, sofort=False):
        call = (self.app.my_call or "").strip().upper()
        if not call:
            self.daten.emit([], "Kein eigenes Rufzeichen eingestellt")
            return
        if self.laeuft or (not sofort and time.time() - self.letzte < ABSTAND):
            return
        self.laeuft = True
        self.letzte = time.time()
        threading.Thread(target=self._holen, args=(call,), daemon=True).start()

    def _holen(self, call):
        try:
            q = urllib.parse.urlencode({"senderCallsign": call, "flowStartSeconds": -24 * 3600, "rronly": 1,
                                        "noactive": 1, "appcontact": call})
            req = urllib.request.Request(ADRESSE + "?" + q, headers={"User-Agent": "WSJT-X-DX-Expedition"})
            with urllib.request.urlopen(req, timeout=45) as r:
                text = r.read().decode("utf-8", "replace")
            self.daten.emit(auswerten(text, call), "")
        except Exception as e:
            self.daten.emit([], "PSK Reporter: %s" % e)
        finally:
            self.laeuft = False
