# -*- coding: utf-8 -*-
"""Animierte „Funkwellen“: von jeder gezeigten Station läuft ein Lichtpuls über den Großkreis
zu dir (wie in der ersten Version). Auf der flachen Karte als Linie, auf der Erdkugel als Bogen
über der Erde. Ein- und ausschaltbar mit dem Haken „Funkwellen“ über der Karte."""
import math
import time
import zlib

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt5.QtWidgets import QGraphicsItem

import dxm_cty

N = 72                    # Punkte je Bogen
PULS = 0.14               # Länge des Lichtpulses (Anteil der Strecke)
DAUER = 2.6               # Sekunden für einen Weg Station → du


def farbe(kat):
    # normal blau wie in der ersten Version; nur Besonderes bekommt eine eigene Farbe
    return {"dxe": QColor(255, 90, 90), "me": QColor(250, 204, 21), "call": QColor(244, 114, 182),
            "empf": QColor(34, 211, 238)}.get(kat, QColor(96, 165, 250))


def phase(call):
    """Jede Station startet versetzt, sonst laufen alle Pulse im Gleichschritt."""
    v = (zlib.crc32(call.encode()) % 1000) / 1000.0
    return (time.time() / DAUER + v) % 1.0


def puls_bereich(n, ph, richtung_zu_mir=True):
    """Indizes [i0, i1] des Pulses auf einer Liste mit n Punkten (Punkt 0 = du)."""
    mitte = (1.0 - ph) if richtung_zu_mir else ph
    i1 = int(round(mitte * (n - 1)))
    i0 = max(0, i1 - int(PULS * (n - 1)))
    return i0, max(i0 + 1, i1)


class WellenEbene(QGraphicsItem):
    """Flache Karte: alle Bögen in einem Element (schnell), mit den Weltkopien links und rechts."""

    def __init__(self, karte, W, kopien, xy):
        super().__init__()
        self.karte, self.W, self.kopien, self.xy = karte, W, kopien, xy
        self.setZValue(15)                       # über den Kacheln, unter den Schildern
        self.cache = {}                          # (call, grid, a) -> [Pfade]

    def boundingRect(self):
        return QRectF(-self.W, 0, 3 * self.W, self.W)

    def _pfade(self, s, a):
        b = self.karte.pos(s)
        key = (s["call"], s.get("empf", False), round(b[0], 2), round(b[1], 2), a)
        if key not in self.cache:
            if len(self.cache) > 3000:
                self.cache.clear()
            pkt = [self.xy(lat, lon) for lat, lon in dxm_cty.grosskreis(a, b, N - 1)]
            # über die Datumsgrenze: Längen durchgehend weiterzählen (die Kopien links/rechts ergänzen)
            fertig, plus = [pkt[0]], 0.0
            for q0, q in zip(pkt, pkt[1:]):
                if q.x() - q0.x() > self.W / 2:
                    plus -= self.W
                elif q0.x() - q.x() > self.W / 2:
                    plus += self.W
                fertig.append(QPointF(q.x() + plus, q.y()))
            self.cache[key] = fertig
        return self.cache[key]

    def paint(self, p, option, widget=None):
        k = self.karte
        a = dxm_cty.grid_to_ll(k.app.my_grid)
        if not a or not k.cbWellen.isChecked():
            return
        p.setRenderHint(QPainter.Antialiasing, True)
        sichtbar = option.exposedRect
        for s in k.sichtbar():
            if not k.pos(s):
                continue
            pkt = self._pfade(s, (round(a[0], 3), round(a[1], 3)))
            c = farbe(k.kategorie(s))
            ph = phase(s["call"])
            i0, i1 = puls_bereich(len(pkt), ph, not s.get("empf"))
            for off in self.kopien:
                pfad = QPainterPath(pkt[0] + QPointF(off, 0))
                for q in pkt[1:]:
                    pfad.lineTo(q + QPointF(off, 0))
                if not pfad.boundingRect().adjusted(-4, -4, 4, 4).intersects(sichtbar):
                    continue
                stift = QPen(QColor(c.red(), c.green(), c.blue(), 85), 1.2)
                stift.setCosmetic(True)
                p.setPen(stift)
                p.setBrush(Qt.NoBrush)
                p.drawPath(pfad)
                puls = QPainterPath(pkt[i0] + QPointF(off, 0))
                for q in pkt[i0 + 1:i1 + 1]:
                    puls.lineTo(q + QPointF(off, 0))
                glanz = QPen(QColor(c.red(), c.green(), c.blue(), 230), 2.6, Qt.SolidLine, Qt.RoundCap)
                glanz.setCosmetic(True)
                p.setPen(glanz)
                p.drawPath(puls)
                kopf = QPen(QColor(255, 255, 255, 220), 4.0, Qt.SolidLine, Qt.RoundCap)
                kopf.setCosmetic(True)
                p.setPen(kopf)
                p.drawPoint(pkt[i0 if not s.get("empf") else i1] + QPointF(off, 0))


def globus_boegen(globus, p):
    """Erdkugel: Bögen, die sich über die Erde wölben (je weiter, desto höher)."""
    k = globus.karte
    a = dxm_cty.grid_to_ll(k.app.my_grid)
    if not a or not k.cbWellen.isChecked():
        return
    R = globus._radius()
    cx, cy = globus.width() / 2, globus.height() / 2
    f0, l0 = math.radians(globus.lat0), globus.lon0
    p.setRenderHint(QPainter.Antialiasing, True)
    for s in k.sichtbar():
        b = k.pos(s)
        if not b:
            continue
        km, _ = dxm_cty.dist_az(a, b)
        hoch = 0.04 + 0.22 * min(1.0, km / 20000.0)      # Höhe des Bogens über der Erde
        pts = []
        ll = dxm_cty.grosskreis(a, b, N - 1)
        for i, (lat, lon) in enumerate(ll):
            h = 1.0 + hoch * math.sin(math.pi * i / (len(ll) - 1))
            f, l = math.radians(lat), math.radians(lon - l0)
            z = math.sin(f0) * math.sin(f) + math.cos(f0) * math.cos(f) * math.cos(l)
            x = R * h * math.cos(f) * math.sin(l)
            y = R * h * (math.cos(f0) * math.sin(f) - math.sin(f0) * math.cos(f) * math.cos(l))
            sichtbar = z > 0 or (x * x + y * y) > R * R        # vorne oder seitlich über dem Erdrand
            pts.append((QPointF(cx + x, cy - y), sichtbar))
        c = farbe(k.kategorie(s))
        i0, i1 = puls_bereich(len(pts), phase(s["call"]), not s.get("empf"))
        for von, bis, stift in ((0, len(pts) - 1, QPen(QColor(c.red(), c.green(), c.blue(), 95), 1.3)),
                                (i0, i1, QPen(QColor(c.red(), c.green(), c.blue(), 235), 2.8, Qt.SolidLine, Qt.RoundCap))):
            pfad, offen = QPainterPath(), False
            for q, ok in pts[von:bis + 1]:
                if not ok:
                    offen = False
                    continue
                pfad.lineTo(q) if offen else pfad.moveTo(q)
                offen = True
            p.setPen(stift)
            p.setBrush(Qt.NoBrush)
            p.drawPath(pfad)
        q, ok = pts[i0 if not s.get("empf") else i1]
        if ok:
            p.setPen(QPen(QColor(255, 255, 255, 220), 4.2, Qt.SolidLine, Qt.RoundCap))
            p.drawPoint(q)
