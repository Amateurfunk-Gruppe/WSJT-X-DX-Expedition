# -*- coding: utf-8 -*-
"""Karte: alle gearbeiteten DXCC-Gebiete aus dem Logbuch zeigen (gelb = gearbeitet, grün = bestätigt).

Umrisse: dxcc_flaechen.json (Natural Earth 1:50 Mio., gemeinfrei), je cty.dat-Präfix aufbereitet –
Alaska, Hawaii, Sardinien, Balearen, Schottland, Asiatisches Russland usw. sind eigene Flächen.
Kleine Inseln ohne Umriss bekommen einen Ring an ihrer Position aus der cty.dat.
"""
import json
import os

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PyQt5.QtWidgets import QGraphicsItem

import dxm_export

HIER = os.path.dirname(os.path.abspath(__file__))
GELB = QColor("#facc15")      # gearbeitet
GRUEN = QColor("#39ff14")     # bestätigt (LoTW, eQSL, QSL-Karte)

_FLAECHEN = None


def flaechen():
    """Präfix -> Liste von Ringen [lon, lat, lon, lat, …]"""
    global _FLAECHEN
    if _FLAECHEN is None:
        try:
            _FLAECHEN = json.load(open(os.path.join(HIER, "dxcc_flaechen.json"), encoding="utf-8"))
        except Exception:
            _FLAECHEN = {}
    return _FLAECHEN


def _ist_cb(r):
    try:
        mhz = float(r.get("FREQ", "") or 0)
    except ValueError:
        mhz = 0.0
    return 26.9 <= mhz <= 27.5 or r.get("BAND", "").lower() == "11m"


def _bestaetigt(r):
    return any(r.get(k, "").upper().startswith(("Y", "V")) for k in ("LOTW_QSL_RCVD", "QSL_RCVD", "EQSL_QSL_RCVD"))


def auswerten(cty, pfad, band=""):
    """Gearbeitete Gebiete aus dem ADIF-Log: Präfix -> {name, n, baender, bestaetigt, erst, e}"""
    recs, _ = dxm_export.lesen(pfad)
    aus = {}
    for r in recs:
        if _ist_cb(r):
            continue
        b = r.get("BAND", "").lower()
        if band and b != band.lower():
            continue
        lk = cty.lookup(r.get("CALL", ""))
        if not lk:
            continue
        key = cty.dxcc_key(lk["e"])
        e = next((x for x in cty.ents if x["p"] == key), lk["e"])
        d = aus.setdefault(key, {"name": cty.name(e, "de"), "n": 0, "baender": set(), "bestaetigt": False,
                                 "erst": "", "erst_call": "", "e": e})
        d["n"] += 1
        if b:
            d["baender"].add(b)
        d["bestaetigt"] = d["bestaetigt"] or _bestaetigt(r)
        datum = r.get("QSO_DATE", "")
        if datum and (not d["erst"] or datum < d["erst"]):
            d["erst"], d["erst_call"] = datum, r.get("CALL", "")
    return aus


def _bandsort(b):
    try:
        return -float(b.rstrip("cm").rstrip("m")) * (0.01 if b.endswith("cm") else 1)
    except ValueError:
        return 0


def tipp(d):
    baender = " ".join(sorted(d["baender"], key=_bandsort))
    erst = d["erst"]
    erst = "%s.%s.%s" % (erst[6:8], erst[4:6], erst[:4]) if len(erst) == 8 else erst
    return ("<b>%s</b><br>%s<br>%d QSO%s · %s<br>zuerst: %s mit %s"
            % (d["name"], "bestätigt" if d["bestaetigt"] else "gearbeitet, noch nicht bestätigt",
               d["n"], "" if d["n"] == 1 else "s", baender or "–", erst or "–", d["erst_call"] or "–"))


class GearbeitetEbene(QGraphicsItem):
    """Liegt über den Kacheln und unter Funkwellen und Stationen."""

    def __init__(self, karte, W, kopien, xy):
        super().__init__()
        self.karte, self.W, self.kopien, self.xy = karte, W, kopien, xy
        self.setZValue(4)
        self.setAcceptHoverEvents(True)
        self.daten = {}
        self.pfade = {}       # Präfix -> QPainterPath (Szene, ohne Versatz)
        self.punkte = {}      # Präfix -> QPointF für Gebiete ohne Umriss
        self.stil = "beides"
        self.gruen = True

    def boundingRect(self):
        return QRectF(-self.W, 0, 3 * self.W, self.W)

    def setzen(self, daten):
        self.prepareGeometryChange()
        self.daten = daten
        fl = flaechen()
        self.pfade, self.punkte = {}, {}
        for p, d in daten.items():
            ringe = fl.get(p)
            if not ringe:
                self.punkte[p] = self.xy(d["e"]["lat"], d["e"]["lon"])
                continue
            pfad = QPainterPath()
            for r in ringe:
                pfad.addPolygon(QPolygonF([self.xy(r[i + 1], r[i]) for i in range(0, len(r), 2)]))
                pfad.closeSubpath()
            self.pfade[p] = pfad
        self.update()

    def _farbe(self, d):
        return GRUEN if (self.gruen and d["bestaetigt"]) else GELB

    def paint(self, p, option, widget=None):
        if not self.daten:
            return
        skal = max(1e-6, p.worldTransform().m11())
        p.setRenderHint(QPainter.Antialiasing, True)
        sicht = option.exposedRect
        for off in self.kopien:
            if not sicht.intersects(QRectF(off, 0, self.W, self.W)):
                continue
            p.save()
            p.translate(off, 0)
            for key, pfad in self.pfade.items():
                f = self._farbe(self.daten[key])
                if self.stil == "beides":
                    fuell = QColor(f)
                    fuell.setAlpha(70)
                    p.setBrush(fuell)
                else:
                    p.setBrush(Qt.NoBrush)
                dunkel = QPen(QColor(0, 0, 0, 150), 3.6)      # dunkler Schatten: auf hellen und dunklen Karten lesbar
                dunkel.setCosmetic(True)
                dunkel.setJoinStyle(Qt.RoundJoin)
                p.setPen(dunkel)
                p.drawPath(pfad)
                stift = QPen(f, 1.8)
                stift.setCosmetic(True)
                stift.setJoinStyle(Qt.RoundJoin)
                p.setPen(stift)
                p.setBrush(Qt.NoBrush)
                p.drawPath(pfad)
            r = 6.5 / skal
            for key, pt in self.punkte.items():
                f = self._farbe(self.daten[key])
                for farbe, breite in ((QColor(0, 0, 0, 150), 4.0), (f, 2.2)):
                    s = QPen(farbe, breite)
                    s.setCosmetic(True)
                    p.setPen(s)
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(pt, r, r)
            p.restore()

    def finde(self, pos):
        x = pos.x()
        while x < 0:
            x += self.W
        while x >= self.W:
            x -= self.W
        q = QPointF(x, pos.y())
        for key, pfad in self.pfade.items():
            if pfad.boundingRect().contains(q) and pfad.contains(q):
                return key
        skal = 1.0
        v = self.scene().views() if self.scene() else []
        if v:
            skal = max(1e-6, v[0].transform().m11())
        for key, pt in self.punkte.items():
            if (pt - q).manhattanLength() < 12 / skal:
                return key
        return None

    def hoverMoveEvent(self, e):
        key = self.finde(e.pos())
        self.setToolTip(tipp(self.daten[key]) if key else "")
