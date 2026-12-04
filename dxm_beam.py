# -*- coding: utf-8 -*-
"""Reiter „Beam“: Azimutalkarte (mittabstandstreu) um den eigenen Locator – jede gerade Linie vom
Mittelpunkt ist ein Großkreis, der Winkel am Rand die Beam-Richtung, der Abstand vom Mittelpunkt die
Entfernung. Dazu die Keule des Richtstrahlers (Elementzahl wählbar), die Richtung zur DX-Station,
Tag/Nacht, Präfixe und die gehörten Stationen aus der Karte (mit deren Filtern).

Bedienung: Klick oder Ziehen auf der Karte stellt die Beam-Richtung ein, Mausrad zoomt um den QTH,
Klick auf eine Station öffnet das Info-Fenster, Doppelklick übernimmt sie als DX-Station.

Mit Rotor (über PstRotator, dxm_rotor): die eingestellte Richtung ist das Ziel, der Rotor dreht dorthin;
die Keule zeigt die echte Richtung, die PstRotator jede Sekunde meldet."""
import json
import math
import os
import time

from PyQt5.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import (QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF,
                         QRadialGradient, QTransform)
from PyQt5.QtWidgets import (QAction, QCheckBox, QComboBox, QHBoxLayout, QInputDialog, QLabel, QMenu, QMessageBox,
                             QPushButton, QSizePolicy, QSpinBox, QToolButton, QToolTip, QVBoxLayout, QWidget)

import dxm_cty

HIER = os.path.dirname(os.path.abspath(__file__))
ERDE_HALB = 20015.1            # km vom QTH bis zum Gegenpunkt (halber Erdumfang)
RAHMEN = 24                    # Breite des rechteckigen Gradrahmens am Rand (beim Hineinzoomen)
RING = 26                      # Breite des Gradrings um den Globus (runde Karte)

# Öffnungswinkel (−3 dB, horizontal) typischer Yagis – Richtwerte, je nach Bauart etwas anders
ANTENNEN = [(2, 70), (3, 64), (4, 56), (5, 50), (6, 46), (7, 42), (8, 38)]


def winkel_abstand(a, b):
    """Kleinster Abstand zweier Richtungen in Grad (0 … 180)."""
    return abs((a - b + 180.0) % 360.0 - 180.0)


class Projektion:
    """Mittabstandstreue Azimutalprojektion um (lat0, lon0). Ergebnis normiert: Gegenpunkt = Radius 1,
    x nach Osten, y nach Norden (wie die Beam-Richtung: 0° oben, im Uhrzeigersinn)."""

    def __init__(self, lat0, lon0):
        self.lat0, self.lon0 = lat0, lon0
        self.f0 = math.radians(lat0)
        self.sf0, self.cf0 = math.sin(self.f0), math.cos(self.f0)

    def vor(self, lat, lon):
        f = math.radians(lat)
        dl = math.radians(lon - self.lon0)
        sf, cf = math.sin(f), math.cos(f)
        cosc = max(-1.0, min(1.0, self.sf0 * sf + self.cf0 * cf * math.cos(dl)))
        c = math.acos(cosc)
        if c < 1e-9:
            return 0.0, 0.0
        y_ = self.cf0 * sf - self.sf0 * cf * math.cos(dl)
        x_ = cf * math.sin(dl)
        n = math.hypot(x_, y_)
        if n < 1e-12:                       # genau der Gegenpunkt
            return 0.0, -1.0
        r = c / math.pi
        return r * x_ / n, r * y_ / n


def _land_ringe():
    """Länderumrisse (Natural Earth 1:110 Mio., gemeinfrei) als Ringe [(lon, lat), …]."""
    try:
        d = json.load(open(os.path.join(HIER, "world110.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    ringe = []
    for f in d.get("features", []):
        g = f["geometry"]
        polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for poly in polys:
            if poly:
                ringe.append(poly[0])
    return ringe


def _verdichten(ring, schritt=1.5):
    """Lange Kanten unterteilen – in der Azimutalkarte sind sie gekrümmt."""
    aus, vor = [], None
    for lon, lat in ring:
        if vor is not None:
            l0, b0 = vor
            dl = lon - l0
            if dl > 180:
                dl -= 360
            elif dl < -180:
                dl += 360
            db = lat - b0
            n = int(max(abs(dl), abs(db)) / schritt)
            for i in range(1, n):
                aus.append((l0 + dl * i / n, b0 + db * i / n))
        aus.append((lon, lat))
        vor = (lon, lat)
    return aus


class Azimut(QWidget):
    def __init__(self, reiter):
        super().__init__()
        self.reiter = reiter
        self.app = reiter.app
        self.setMouseTracking(True)
        self.setMinimumSize(200, 200)
        self.setFocusPolicy(Qt.StrongFocus)
        z = self.app.E.m.get("BeamZoom2")
        self.fuellen = not z                         # ab Werk: Karte füllt das Fenster (keine runde Kante)
        self.zoom = float(z or 1.0)
        self._proj_key = None
        self.proj = None
        self.land = QPainterPath()
        self._nacht = None
        self._nacht_key = None
        self.treffer = []                # (x, y, station, schild)
        self.hover = None
        self._druck = None               # (pos, station oder None)
        self.ueberschrift = False        # im eigenen Fenster: Beam-Richtung und Info oben links einblenden
        self._uhr = QTimer(self)         # neue Stationen, Tag/Nacht, DX-Feld – nur solange sichtbar
        self._uhr.setInterval(1500)
        self._uhr.timeout.connect(self._tick)

    def _tick(self):
        if self.reiter._info_station is None:
            self.reiter._info_standard()
        self.update()

    def showEvent(self, e):
        super().showEvent(e)
        self._uhr.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._uhr.stop()

    # ---------- Geometrie ----------
    def _heim(self):
        g = dxm_cty.grid_to_ll(self.app.my_grid or "")
        return g or (50.0, 10.0)

    def _projektion(self):
        h = self._heim()
        key = (round(h[0], 4), round(h[1], 4))
        if key != self._proj_key:
            self.proj = Projektion(*h)
            self._proj_key = key
            self._land_neu()
            self._nacht_key = None
        return self.proj

    def _land_neu(self):
        pfad = QPainterPath()
        for ring in _land_ringe():
            pkt = [QPointF(*self.proj.vor(lat, lon)) for lon, lat in _verdichten(ring)]
            if len(pkt) > 2:
                pfad.addPolygon(QPolygonF(pkt))
                pfad.closeSubpath()
        self.land = pfad

    def mitte_radius(self):
        R = max(40.0, min(self.width(), self.height()) / 2.0 - RAHMEN - 6)
        return QPointF(self.width() / 2.0, self.height() / 2.0), R

    def innen(self):
        """Kartenfläche innerhalb des rechteckigen Gradrahmens."""
        return QRectF(self.rect()).adjusted(RAHMEN, RAHMEN, -RAHMEN, -RAHMEN)

    def voll(self):
        """Hineingezoomt oder „Fenster füllen“: die Karte füllt das ganze Fenster, Grad am Fensterrand
        und (wenn eingeschaltet) der Gradring um den Standort darüber. Ganz heraus: runder Globus mit Ring."""
        return self.fuellen or self.zoom > 1.0001

    def reichweite(self, c, R):
        """Wie weit Strahlen, Keule und Ringe vom Mittelpunkt aus reichen müssen."""
        if not self.voll():
            return R
        i = self.innen()
        return max(math.hypot(x - c.x(), y - c.y()) for x in (i.left(), i.right()) for y in (i.top(), i.bottom()))

    def sichtbar_bei(self, q, c, R):
        if self.voll():
            return self.innen().contains(q)
        return (q.x() - c.x()) ** 2 + (q.y() - c.y()) ** 2 <= R * R

    def rand_punkt(self, c, az):
        """Wo der Strahl in Richtung az den Kartenrand trifft (Rechteck innen) und an welcher Seite."""
        i = self.innen()
        a = math.radians(az)
        sx, sy = math.sin(a), -math.cos(a)
        best = None
        for seite, grenze, achse, d in (("oben", i.top(), 1, sy), ("unten", i.bottom(), 1, sy),
                                        ("links", i.left(), 0, sx), ("rechts", i.right(), 0, sx)):
            if abs(d) < 1e-9:
                continue
            t = (grenze - (c.y() if achse else c.x())) / d
            if t <= 0:
                continue
            x, y = c.x() + sx * t, c.y() + sy * t
            if i.left() - 0.5 <= x <= i.right() + 0.5 and i.top() - 0.5 <= y <= i.bottom() + 0.5:
                if best is None or t < best[0]:
                    best = (t, QPointF(x, y), seite)
        return (best[1], best[2]) if best else (QPointF(c.x(), i.top()), "oben")

    def bild_punkt(self, x, y):
        """Normierte Koordinaten → Bildschirm."""
        c, R = self.mitte_radius()
        k = R * self.zoom
        return QPointF(c.x() + x * k, c.y() - y * k)

    def punkt(self, lat, lon):
        x, y = self._projektion().vor(lat, lon)
        return self.bild_punkt(x, y)

    def richtung_bei(self, pos):
        c, _R = self.mitte_radius()
        dx, dy = pos.x() - c.x(), c.y() - pos.y()
        if abs(dx) < 1e-6 and abs(dy) < 1e-6:
            return None
        return (math.degrees(math.atan2(dx, dy)) + 360.0) % 360.0

    def km_sichtbar(self):
        return ERDE_HALB / self.zoom

    # ---------- Zeichnen ----------
    def _farben(self):
        if self.app.E.m.get("Dunkel"):
            import dxm_farben as F
            return {"grund": QColor(F.d("fenster")), "meer": QColor(F.d("meer")), "land": QColor("#3a4150"),
                    "rand": QColor("#7a8494"), "netz": QColor(255, 255, 255, 34), "netz2": QColor(255, 255, 255, 70),
                    "text": QColor("#d9d9d9"), "ring": QColor("#1a1a1a"), "ring_text": QColor("#e6e6e6"),
                    "praefix": QColor(220, 220, 220, 150), "strich": QColor("#9a9a9a")}
        return {"grund": QColor("#f0f0f0"), "meer": QColor("#9fd3ee"), "land": QColor("#ffffff"),
                "rand": QColor("#5a5a5a"), "netz": QColor(0, 0, 0, 28), "netz2": QColor(0, 0, 0, 60),
                "text": QColor("#222222"), "ring": QColor("#ffffff"), "ring_text": QColor("#111111"),
                "praefix": QColor(40, 40, 40, 150), "strich": QColor("#444444")}

    def paintEvent(self, e):
        if self.fuellen:
            self.zoom = self.fuell_zoom()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        F = self._farben()
        p.fillRect(self.rect(), F["grund"])
        self._projektion()
        c, R = self.mitte_radius()
        kreis = QPainterPath()
        if self.voll():
            kreis.addRect(self.innen())
        else:
            kreis.addEllipse(c, R, R)
        p.save()
        p.setClipPath(kreis)
        p.setPen(Qt.NoPen)
        p.setBrush(F["meer"])
        p.drawEllipse(c, R * self.zoom, R * self.zoom)
        # Länder
        t = QTransform()
        t.translate(c.x(), c.y())
        t.scale(R * self.zoom, -R * self.zoom)
        stift = QPen(F["rand"], 0.7)
        stift.setCosmetic(True)
        p.setPen(stift)
        p.setBrush(F["land"])
        p.drawPath(t.map(self.land))
        self._netz(p, c, R, F)
        if self.reiter.cbNacht.isChecked():
            self._nacht_zeichnen(p, c, R)
        if self.reiter.cbPraefix.isChecked():
            self._praefixe(p, F)
        self._keule(p, c, R)
        self._stationen(p, c, R)
        self._dx(p, c, R, F)
        from dxm_karte import eigene_blase
        eigene_blase(p, c.x(), c.y(), self.app.my_call or "QTH")
        p.restore()
        texte = []
        if self.ueberschrift:
            texte.append(self._schrift_kasten(p, F, "%s %d°  ·  %s" % ("Rotor" if self.reiter.rotor_live() else "Beam",
                                                                         round(self.reiter.richtung()),
                                                                         self.reiter.cbAntenne.currentText()), oben=True, fett=True))
            if self.reiter.lbInfo.text():
                texte.append(self._schrift_kasten(p, F, self.reiter.lbInfo.text(), oben=False))
        if self.voll():
            if self.reiter.cbRing.isChecked():      # Gradring bleibt am Rand der Karte und wächst beim Zoomen mit
                p.save()
                p.setClipRect(self.innen())
                self._gradkreis(p, c, R * self.zoom, F, mit_marken=False)
                p.restore()
            self._gradrahmen(p, c, F, texte)        # Grad und Marken am Fensterrand
        else:
            self._gradkreis(p, c, R, F, texte)      # runde Karte: Grad rundherum direkt am Globus

    def _schrift_kasten(self, p, F, text, oben=True, fett=False):
        """Text oben bzw. unten links in der Kartenfläche, auf halbdurchsichtigem Grund."""
        p.setFont(QFont("Segoe UI", 10 if fett else 9, QFont.Bold if fett else QFont.Normal))
        fm = p.fontMetrics()
        i = self.innen()
        b = min(i.width() - 8, fm.horizontalAdvance(text) + 12)
        h = fm.height() + 4
        rect = QRectF(i.left() + 4, i.top() + 4 if oben else i.bottom() - h - 4, b, h)
        g = QColor(F["grund"])
        g.setAlpha(200)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(rect, 4, 4)
        p.setPen(F["text"])
        p.drawText(rect.adjusted(6, 0, -4, 0), Qt.AlignLeft | Qt.AlignVCenter, fm.elidedText(text, Qt.ElideRight, int(b - 10)))
        return rect

    def _gradrahmen(self, p, c, F, frei_halten=(), mit_marken=True):
        """Grad zusätzlich rechteckig am äußeren Rand: wo der Strahl vom QTH den Rahmen trifft (beim Hineinzoomen)."""
        i = self.innen()
        aussen = QPainterPath()
        aussen.addRect(QRectF(self.rect()))
        loch = QPainterPath()
        loch.addRect(i)
        p.setPen(Qt.NoPen)
        p.setBrush(F["ring"])
        p.drawPath(aussen.subtracted(loch))
        p.setPen(QPen(F["strich"], 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(i)
        nach_aussen = {"oben": (0, -1), "unten": (0, 1), "links": (-1, 0), "rechts": (1, 0)}
        for w in range(360):
            q, seite = self.rand_punkt(c, w)
            nx, ny = nach_aussen[seite]
            lang = 8 if w % 10 == 0 else (5 if w % 5 == 0 else 3)
            p.setPen(QPen(F["strich"], 1.2 if w % 10 == 0 else 0.8))
            p.drawLine(q, QPointF(q.x() + nx * lang, q.y() + ny * lang))
        # Beschriftung: erst alle 10°, dann 5°, wo Platz ist (an den langen Seiten liegen die Grad weit auseinander)
        p.setFont(QFont("Segoe UI", 8))
        fm = p.fontMetrics()
        belegt = []
        p.setPen(F["ring_text"])
        for schritt in (10, 5):
            for w in range(0, 360, schritt):
                if schritt == 5 and w % 10 == 0:
                    continue
                q, seite = self.rand_punkt(c, w)
                text = "%d°" % w
                b, h = fm.horizontalAdvance(text) + 4, fm.height()
                if seite == "oben":
                    rect = QRectF(q.x() - b / 2, 0, b, RAHMEN - 8)
                elif seite == "unten":
                    rect = QRectF(q.x() - b / 2, self.height() - RAHMEN + 8, b, RAHMEN - 8)
                elif seite == "links":
                    rect = QRectF(0, q.y() - h / 2, RAHMEN - 1, h)
                else:
                    rect = QRectF(self.width() - RAHMEN + 1, q.y() - h / 2, RAHMEN - 1, h)
                if seite in ("links", "rechts") and b > RAHMEN:          # „350°“ passt seitlich knapp: ohne Gradzeichen
                    text = "%d" % w
                if any(rect.adjusted(-3, -1, 3, 1).intersects(x) for x in belegt):
                    continue
                belegt.append(rect)
                p.drawText(rect, Qt.AlignCenter, text)
        marken = self._marken() if mit_marken else []
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        fm = p.fontMetrics()
        schilder = list(frei_halten)                # Überschrift und Info nicht überdecken
        for az, farbe, voll, text in marken:
            q, seite = self.rand_punkt(c, az)
            nx, ny = nach_aussen[seite]
            qx, qy = -ny, nx
            spitze = QPointF(q.x() - nx * 1, q.y() - ny * 1)
            basis = QPointF(q.x() + nx * 12, q.y() + ny * 12)
            dreieck = QPolygonF([spitze, QPointF(basis.x() + qx * 7, basis.y() + qy * 7),
                                 QPointF(basis.x() - qx * 7, basis.y() - qy * 7)])
            p.setPen(QPen(farbe if not voll else QColor(0, 0, 0, 160), 2.0 if not voll else 1))
            p.setBrush(farbe if voll else Qt.NoBrush)
            p.drawPolygon(dreieck)
            # Schild mit der Gradzahl gleich innen am Rand
            b, h = fm.horizontalAdvance(text) + 10, fm.height() + 2
            mx, my = q.x() - nx * (6 + h / 2), q.y() - ny * (6 + h / 2)
            if seite in ("links", "rechts"):
                mx = q.x() - nx * (6 + b / 2)
            rect = QRectF(mx - b / 2, my - h / 2, b, h)
            rect.moveLeft(max(i.left() + 2, min(rect.left(), i.right() - b - 2)))
            rect.moveTop(max(i.top() + 2, min(rect.top(), i.bottom() - h - 2)))
            for _ in range(6):                      # nicht übereinander: ein Stück weiter nach innen
                if not any(rect.intersects(x) for x in schilder):
                    break
                rect.translate(-nx * (h + 2) if seite in ("oben", "unten") else -nx * (b + 2), -ny * (h + 2))
            schilder.append(rect)
            self._schild_zeichnen(p, rect, farbe, voll, text)

    def _schild_zeichnen(self, p, rect, farbe, voll, text):
        p.setPen(QPen(farbe, 1.5) if not voll else QPen(QColor(0, 0, 0, 120), 1))
        p.setBrush(QColor(20, 20, 20, 210) if not voll else farbe)
        p.drawRoundedRect(rect, 4, 4)
        p.setPen(farbe if not voll else QColor("#111111"))
        p.drawText(rect, Qt.AlignCenter, text)

    def _gradkreis(self, p, c, R, F, frei_halten=(), mit_marken=True):
        """Gradring immer direkt am Rand der Karte (Gegenpunkt-Kreis, Radius R): rund am Globus, hineingezoomt
        wächst er mit der Karte nach außen. Marken (kurzer und langer Weg, Beam) nur bei der runden Karte."""
        innen_r, aussen_r = R, R + RING
        ring = QPainterPath()
        ring.addEllipse(c, aussen_r, aussen_r)
        loch = QPainterPath()
        loch.addEllipse(c, innen_r, innen_r)
        p.setPen(Qt.NoPen)
        p.setBrush(F["ring"])
        p.drawPath(ring.subtracted(loch))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(F["strich"], 1))
        p.drawEllipse(c, innen_r, innen_r)
        p.drawEllipse(c, aussen_r, aussen_r)
        for w in range(360):
            a = math.radians(w)
            sx, sy = math.sin(a), -math.cos(a)
            lang = 8 if w % 10 == 0 else (5 if w % 5 == 0 else 3)
            p.setPen(QPen(F["strich"], 1.2 if w % 10 == 0 else 0.8))
            p.drawLine(QPointF(c.x() + sx * innen_r, c.y() + sy * innen_r),
                       QPointF(c.x() + sx * (innen_r + lang), c.y() + sy * (innen_r + lang)))
        p.setFont(QFont("Segoe UI", 8))
        fm = p.fontMetrics()
        p.setPen(F["ring_text"])
        r_text = innen_r + 8 + (RING - 8) / 2.0
        schritt = 5 if 2 * math.pi * r_text / 72 >= fm.horizontalAdvance("355°") + 8 else 10
        for w in range(0, 360, schritt):
            a = math.radians(w)
            text = "%d°" % w
            b, h = fm.horizontalAdvance(text) + 2, fm.height()
            mx, my = c.x() + math.sin(a) * r_text, c.y() - math.cos(a) * r_text
            p.drawText(QRectF(mx - b / 2, my - h / 2, b, h), Qt.AlignCenter, text)
        if not mit_marken:
            return
        # Marken: Dreieck im Ring, Schild mit der Gradzahl innen am Kreis
        p.setFont(QFont("Segoe UI", 8, QFont.Bold))
        fm = p.fontMetrics()
        schilder = list(frei_halten)
        for az, farbe, voll, text in self._marken():
            a = math.radians(az)
            sx, sy = math.sin(a), -math.cos(a)
            qx, qy = -sy, sx
            spitze = QPointF(c.x() + sx * (innen_r - 1), c.y() + sy * (innen_r - 1))
            basis = QPointF(c.x() + sx * (innen_r + 12), c.y() + sy * (innen_r + 12))
            dreieck = QPolygonF([spitze, QPointF(basis.x() + qx * 7, basis.y() + qy * 7),
                                 QPointF(basis.x() - qx * 7, basis.y() - qy * 7)])
            p.setPen(QPen(farbe if not voll else QColor(0, 0, 0, 160), 2.0 if not voll else 1))
            p.setBrush(farbe if voll else Qt.NoBrush)
            p.drawPolygon(dreieck)
            b, h = fm.horizontalAdvance(text) + 10, fm.height() + 2
            abstand = 6 + abs(sx) * b / 2 + abs(sy) * h / 2
            rect = QRectF(0, 0, b, h)
            for _ in range(8):                      # nicht übereinander: ein Stück weiter nach innen
                rect.moveCenter(QPointF(c.x() + sx * (innen_r - abstand), c.y() + sy * (innen_r - abstand)))
                if not any(rect.intersects(x) for x in schilder):
                    break
                abstand += h + 2
            schilder.append(rect)
            self._schild_zeichnen(p, rect, farbe, voll, text)

    def _marken(self):
        """Beam (gold), DX kurzer Weg (rot) und langer Weg (rot, hohl), beim Zeigen auf eine Station deren
        kurzer und langer Weg (gelb), mit Rotor das Ziel – jeweils (Richtung, Farbe, gefüllt, Text)."""
        marken = []
        call, pos = self.dx_ziel()
        if pos:
            az = dxm_cty.dist_az(self._heim(), pos)[1]
            marken += [(az, QColor("#e11d48"), True, "SP %d°" % (round(az) % 360)),
                       ((az + 180) % 360, QColor("#e11d48"), False, "LP %d°" % (round(az + 180) % 360))]
        s = self.hover
        if s is not None and self.reiter.karte.pos(s):
            az = dxm_cty.dist_az(self._heim(), self.reiter.karte.pos(s))[1]
            marken += [(az, QColor("#ffe14d"), True, "SP %d°" % (round(az) % 360)),
                       ((az + 180) % 360, QColor("#ffe14d"), False, "LP %d°" % (round(az + 180) % 360))]
        import dxm_i18n
        if self.reiter.rotor_dreht():               # Rotor unterwegs: Ziel hohl in Gold
            marken.append((self.reiter.soll(), QColor("#ffb000"), False, dxm_i18n.tr("Ziel %d°" % self.reiter.soll())))
        marken.append((self.reiter.richtung(), QColor("#ffb000"), True,
                       dxm_i18n.tr(("Rotor %d°" if self.reiter.rotor_live() else "Beam %d°") % round(self.reiter.richtung()))))
        return marken

    def _netz(self, p, c, R, F):
        """Entfernungsringe und Richtungsstrahlen."""
        km = self.km_sichtbar()
        schritt = next((s for s in (250, 500, 1000, 2000, 2500, 5000) if km / s <= 5), 5000)
        p.setBrush(Qt.NoBrush)
        p.setFont(QFont("Segoe UI", 7))
        k = R * self.zoom / ERDE_HALB
        weit = self.reichweite(c, R)
        d = schritt
        while d < min(weit / k, ERDE_HALB) + 1:
            stift = QPen(F["netz2"] if d % (schritt * 2) == 0 else F["netz"], 1)
            p.setPen(stift)
            p.drawEllipse(c, d * k, d * k)
            p.setPen(F["text"])
            p.drawText(QPointF(c.x() + 4, c.y() - d * k - 3), "%d km" % d)
            d += schritt
        for w in range(0, 360, 10):
            p.setPen(QPen(F["netz2"] if w % 30 == 0 else F["netz"], 1))
            a = math.radians(w)
            p.drawLine(c, QPointF(c.x() + math.sin(a) * weit, c.y() - math.cos(a) * weit))

    def _nacht_zeichnen(self, p, c, R):
        import dxm_kacheln as K
        np = K.np
        if np is None:
            return
        key = (self.width(), self.height(), round(self.zoom, 3), self._proj_key, int(time.time() // 60),
               bool(self.app.E.m.get("Dunkel")))
        if key != self._nacht_key:
            schritt = 3
            w, h = self.width(), self.height()
            bw, bh = max(1, w // schritt), max(1, h // schritt)
            k = R * self.zoom
            X = (np.arange(bw) * schritt + schritt / 2.0 - c.x()) / k
            Y = (c.y() - (np.arange(bh) * schritt + schritt / 2.0)) / k
            X, Y = np.meshgrid(X, Y)
            r = np.sqrt(X * X + Y * Y)
            innen = r <= 1.0
            cc = np.clip(r, 0, 1) * math.pi
            az = np.arctan2(X, Y)
            f0 = math.radians(self.proj.lat0)
            lat = np.arcsin(np.clip(math.sin(f0) * np.cos(cc) + math.cos(f0) * np.sin(cc) * np.cos(az), -1, 1))
            lon = math.radians(self.proj.lon0) + np.arctan2(np.sin(az) * np.sin(cc) * math.cos(f0),
                                                            np.cos(cc) - math.sin(f0) * np.sin(lat))
            dec, h0 = K.sonne()
            hoehe = np.degrees(np.arcsin(np.clip(np.sin(lat) * math.sin(dec) +
                                                 np.cos(lat) * math.cos(dec) * np.cos(np.radians(h0) + lon), -1, 1)))
            a = np.clip((1.5 - hoehe) / 7.5, 0, 1)
            m = a * a * (3 - 2 * a)
            # Nacht: dunkles Blau; im dunklen Farbschema die Tagseite zusätzlich etwas aufhellen
            tag_licht = 30.0 if self.app.E.m.get("Dunkel") else 0.0
            a_n, a_t = m * 125.0, (1.0 - m) * tag_licht
            alpha = a_n + a_t
            teil = np.where(alpha > 0, a_t / np.maximum(alpha, 1e-6), 0.0)
            out = np.zeros((bh, bw, 4), dtype=np.uint8)
            out[..., 0] = (40 + (255 - 40) * teil).astype(np.uint8)        # BGRA
            out[..., 1] = (10 + (255 - 10) * teil).astype(np.uint8)
            out[..., 2] = (255 * teil).astype(np.uint8)
            out[..., 3] = (alpha * innen).astype(np.uint8)
            self._nacht = QImage(out.data, bw, bh, 4 * bw, QImage.Format_ARGB32).copy()
            self._nacht_key = key
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, self.width(), self.height()), self._nacht)

    def _praefixe(self, p, F):
        cty = getattr(self.app, "cty", None)
        if cty is None:
            return
        p.setFont(QFont("Segoe UI", 7))
        fm = p.fontMetrics()
        c, R = self.mitte_radius()
        belegt = []
        p.setPen(F["praefix"])
        for e in cty.ents:
            pre = e.get("p", "")
            if not pre or pre.startswith("*"):
                continue
            q = self.punkt(e["lat"], e["lon"])
            if not self.sichtbar_bei(q, c, R - 8):
                continue
            b = fm.horizontalAdvance(pre)
            rect = QRectF(q.x() - b / 2 - 1, q.y() - fm.height() / 2, b + 2, fm.height())
            if any(rect.intersects(x) for x in belegt):
                continue
            belegt.append(rect)
            p.drawText(rect, Qt.AlignCenter, pre)

    def _keule(self, p, c, R):
        """Hauptkeule des Beams: Fläche im Öffnungswinkel, Mittellinie bis zum Rand."""
        az = self.reiter.richtung()
        bw = self.reiter.oeffnung()
        R = self.reichweite(c, R)
        g = QRadialGradient(c, R)
        g.setColorAt(0.0, QColor(255, 190, 0, 150))
        g.setColorAt(1.0, QColor(255, 190, 0, 70))
        pfad = QPainterPath(c)
        pfad.arcTo(QRectF(c.x() - R, c.y() - R, 2 * R, 2 * R), 90.0 - az - bw / 2.0, bw)
        pfad.closeSubpath()
        p.setPen(QPen(QColor(255, 160, 0, 220), 1.4))
        p.setBrush(g)
        p.drawPath(pfad)
        a = math.radians(az)
        ende = QPointF(c.x() + math.sin(a) * R, c.y() - math.cos(a) * R)
        p.setPen(QPen(QColor(0, 0, 0, 120), 4.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c, ende)
        p.setPen(QPen(QColor("#ffb000"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c, ende)
        if self.reiter.rotor_dreht():               # wohin der Rotor gerade dreht
            z = math.radians(self.reiter.soll())
            p.setPen(QPen(QColor("#ffb000"), 1.6, Qt.DashLine, Qt.RoundCap))
            p.drawLine(c, QPointF(c.x() + math.sin(z) * R, c.y() - math.cos(z) * R))

    def _stationen(self, p, c, R):
        k = self.reiter.karte
        self.treffer = []
        heim = self._heim()
        beam, bw = self.reiter.richtung(), self.reiter.oeffnung()
        im_beam = 0
        self._schilder = [QRectF(c.x() - 30, c.y() + 6, 60, 22)]       # Platz für das eigene Schild freihalten
        s = self.hover
        if s and k.pos(s):
            q = self.punkt(*k.pos(s))
            p.setPen(QPen(QColor(0, 0, 0, 140), 3.0, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(c, q)
            p.setPen(QPen(QColor("#ffe14d"), 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(c, q)
        try:
            liste = list(k.sichtbar())
        except Exception:
            liste = []
        punkte = []
        for s in liste:
            pos = k.pos(s)
            if not pos:
                continue
            q = self.punkt(*pos)
            if not self.sichtbar_bei(q, c, R):
                continue
            _km, az = dxm_cty.dist_az(heim, pos)
            drin = winkel_abstand(az, beam) <= bw / 2.0 and not s.get("empf")
            im_beam += 1 if drin else 0
            punkte.append((q, s, drin))
        # Wichtiges zuerst beschriften (DX-Expedition, ruft mich, Gesuchtes, im Beam, CQ) – Schilder überlappen nicht
        def rang(t):
            q, s, drin = t
            kat = k.kategorie(s)
            return (0 if k.ist_dxe(s) else 1, 0 if kat in ("me", "call", "land") else 1, 0 if drin else 1, 0 if s.get("cq") else 1)
        punkte.sort(key=rang)
        for q, s, drin in reversed(punkte):                     # Punkte: Wichtiges zuletzt (obenauf)
            self._punkt(p, q, s, drin)
        p.setFont(QFont("Segoe UI", 7, QFont.Bold))
        for q, s, drin in punkte:                               # Schilder: Wichtiges zuerst
            schild = self._schild(p, q, s, drin)
            self.treffer.append((q.x(), q.y(), s, schild))
        self.reiter.im_beam(im_beam)

    def _punkt(self, p, q, s, drin):
        from dxm_karte import BAND_FARBE, KAT_FARBE
        k = self.reiter.karte
        kat = "dxe" if k.ist_dxe(s) else k.kategorie(s)
        r = 6 if kat in KAT_FARBE else (5 if s.get("cq") else 4)
        if drin:                                   # im Beam: goldener Ring
            p.setPen(QPen(QColor("#ffb000"), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(q, r + 5, r + 5)
        if s.get("cq") and not s.get("empf"):      # CQ: grüner Ring wie auf der Karte
            p.setPen(QPen(QColor("#16a34a"), 2.0))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(q, r + 2.5, r + 2.5)
        p.setPen(QPen(QColor(KAT_FARBE[kat]) if kat in KAT_FARBE else QColor(0, 0, 0, 170), 2.0 if kat in KAT_FARBE else 1.0))
        p.setBrush(QColor(BAND_FARBE.get(s.get("band"), "#9db4e6")))
        p.drawEllipse(q, r, r)

    def _schild(self, p, q, s, drin):
        """Rufzeichen neben dem Punkt – nur, wenn Platz ist (Zoomen zeigt mehr)."""
        from dxm_karte import KAT_FARBE
        k = self.reiter.karte
        kat = "dxe" if k.ist_dxe(s) else k.kategorie(s)
        fm = p.fontMetrics()
        text = s["call"]
        b, h = fm.horizontalAdvance(text) + 8, fm.height() + 2
        for dx, dy in ((8, -h - 1), (8, 1), (-b - 8, -h - 1), (-b - 8, 1)):
            rect = QRectF(q.x() + dx, q.y() + dy, b, h)
            if not any(rect.intersects(x) for x in self._schilder):
                break
        else:
            return None
        self._schilder.append(rect)
        if kat in KAT_FARBE:
            bg, fg = QColor(KAT_FARBE[kat]), QColor("#ffffff" if kat == "dxe" else "#111111")
        else:
            bg, fg = QColor(255, 255, 255, 225), QColor("#111111")
        # im Beam: dicker goldener Rand (die Füllfarbe bleibt die der Karte: Land, Gesucht, ruft mich …)
        p.setPen(QPen(QColor("#ffb000"), 2.2) if drin else QPen(QColor(0, 0, 0, 110), 1))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 4, 4)
        p.setPen(fg)
        p.drawText(rect, Qt.AlignCenter, text)
        return rect

    def dx_ziel(self):
        """Position der DX-Station: gehört (Karte), sonst Locator im Feld DX Grid, sonst das Land."""
        call = self.app.dxCallEntry.text().strip().upper()
        if not call:
            return None, None
        s = self.reiter.karte.stationen.get(call)
        pos = self.reiter.karte.pos(s) if s else None
        if not pos:
            pos = dxm_cty.grid_to_ll(self.app.dxGridEntry.text().strip())
        if not pos:
            lk = self.app.cty.lookup(call)
            if lk:
                pos = (lk["e"]["lat"], lk["e"]["lon"])
        return call, pos

    def _dx(self, p, c, R, F):
        call, pos = self.dx_ziel()
        if not pos:
            return
        km, az = dxm_cty.dist_az(self._heim(), pos)
        q = self.punkt(*pos)
        a = math.radians(az)
        rand = self.rand_punkt(c, az)[0] if self.voll() else QPointF(c.x() + math.sin(a) * R, c.y() - math.cos(a) * R)
        ziel = q if self.sichtbar_bei(q, c, R) else rand
        lp = self.rand_punkt(c, (az + 180) % 360)[0] if self.voll() else QPointF(c.x() - math.sin(a) * R, c.y() + math.cos(a) * R)
        p.setPen(QPen(QColor(225, 29, 72, 170), 1.4, Qt.DotLine, Qt.RoundCap))     # langer Weg
        p.drawLine(c, lp)
        stift = QPen(QColor("#e11d48"), 2.0, Qt.DashLine, Qt.RoundCap)
        p.setPen(QPen(QColor(255, 255, 255, 160), 4.0, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(c, ziel)
        p.setPen(stift)
        p.drawLine(c, ziel)
        if ziel is q:
            p.setPen(QPen(QColor("#ffffff"), 1.5))
            p.setBrush(QColor("#e11d48"))
            p.drawEllipse(q, 5, 5)

    # ---------- Maus ----------
    def _station_bei(self, pos):
        best = None
        for x, y, s, schild in self.treffer:
            d = (x - pos.x()) ** 2 + (y - pos.y()) ** 2
            if d <= 144 and (best is None or d < best[0]):
                best = (d, s)
        if best:
            return best[1]
        for x, y, s, schild in reversed(self.treffer):
            try:
                if schild is not None and schild.adjusted(-2, -2, 2, 2).contains(pos.x(), pos.y()):
                    return s
            except Exception:
                pass
        return None

    def _info_fenster(self):
        """Eigenes Info-Fenster (wie auf der Karte) – das der Karte liegt in einem anderen Reiter."""
        if getattr(self, "_pp", None) is None:
            from dxm_popup import StationPopup
            self._pp = StationPopup(self.reiter.karte, self)
        return self._pp

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        s = self._station_bei(e.pos())
        self._druck = (e.pos(), s)
        if s is None:                               # Klick auf Karte oder Rahmen: Beam-Richtung
            w = self.richtung_bei(e.pos())
            if w is not None:
                self.reiter.richtung_setzen(w)
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._druck and self._druck[1] is None and (e.buttons() & Qt.LeftButton):
            w = self.richtung_bei(e.pos())
            if w is not None:
                self.reiter.richtung_setzen(w)
            return
        s = self._station_bei(e.pos())
        if s is not self.hover:
            self.hover = s
            self.update()
        self.reiter.zeige_info(s)

    def mouseReleaseEvent(self, e):
        if self._druck:
            start, s = self._druck
            if s is not None and (e.pos() - start).manhattanLength() < 5:
                try:
                    self._info_fenster().zeigen(s["call"], e.pos(), s.get("empf", False))
                except Exception:
                    pass
        self._druck = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, e):
        s = self._station_bei(e.pos())
        if s:
            self.reiter.karte.dx_setzen(s["call"], s["grid"])
            self.update()

    def fuell_zoom(self):
        """Zoom, bei dem die Karte das ganze Rechteck bedeckt (die Ecken liegen höchstens am Gegenpunkt)."""
        c, R = self.mitte_radius()
        i = self.innen()
        return max(1.0, math.hypot(i.width() / 2.0, i.height() / 2.0) / R)

    def welt(self):
        self.fuellen = True
        self.update()

    def rund(self):
        """Ganze Welt als Globus mit Gradring."""
        self.fuellen = False
        self.zoom = 1.0
        self.reiter.zoom_gemerkt(self.zoom)
        self.update()

    def zoom_faktor(self, f):
        if self.fuellen:
            self.zoom = self.fuell_zoom()
        self.fuellen = False
        self.zoom = max(1.0, min(16.0, self.zoom * f))
        self.reiter.zoom_gemerkt(self.zoom)
        self.update()

    def wheelEvent(self, e):
        if self.fuellen:
            self.zoom = self.fuell_zoom()
        self.fuellen = False
        f = 1.25 if e.angleDelta().y() > 0 else 1 / 1.25
        self.zoom = max(1.0, min(16.0, self.zoom * f))
        self.reiter.zoom_gemerkt(self.zoom)
        self.update()

    def keyPressEvent(self, e):
        schritt = 10 if e.modifiers() & Qt.ShiftModifier else 1
        if e.key() in (Qt.Key_Left, Qt.Key_Down):
            self.reiter.richtung_setzen(self.reiter.richtung() - schritt)
        elif e.key() in (Qt.Key_Right, Qt.Key_Up):
            self.reiter.richtung_setzen(self.reiter.richtung() + schritt)
        else:
            super().keyPressEvent(e)

    def leaveEvent(self, e):
        if self.hover is not None:
            self.hover = None
            self.update()
        self.reiter.zeige_info(None)
        super().leaveEvent(e)

    def event(self, e):
        if e.type() == QEvent.ToolTip:
            s = self._station_bei(e.pos())
            if s:
                QToolTip.showText(e.globalPos(), self.reiter.karte.tooltip(s) + "\n" + self.reiter.richtung_text(s), self)
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)


class BeamAnsicht(QWidget):
    """Die Azimutalkarte für Reiter „Beam“, großes Fenster und Kartenart „Beam“ im Reiter „Karte“."""

    def __init__(self, reiter, ueberschrift=False):
        super().__init__()
        self.reiter = reiter
        self.azimutal = Azimut(reiter)
        self.azimutal.ueberschrift = ueberschrift
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.azimutal)

    def aktuell(self):
        return self.azimutal

    def update(self):
        self.azimutal.update()
        super().update()

    def zoom_faktor(self, f):
        self.azimutal.zoom_faktor(f)

    def welt(self):
        self.azimutal.welt()

    def rund(self):
        self.azimutal.rund()


class BeamReiter(QWidget):
    """Reiter „Beam“: Leiste mit Beam-Richtung und Antenne, darunter die Azimutalkarte."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.karte = app.karte
        m = app.E.m
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        leiste = QHBoxLayout()
        leiste.addWidget(QLabel("Beam:"))
        self.sbRichtung = QSpinBox()
        self.sbRichtung.setRange(0, 359)
        self.sbRichtung.setWrapping(True)
        self.sbRichtung.setSuffix("°")
        self.sbRichtung.setValue(int(m.get("BeamRichtung", 0) or 0) % 360)
        self.sbRichtung.setToolTip("Richtung, in die dein Beam zeigt (wie am Rotor-Steuergerät).\n"
                                   "Auch per Klick oder Ziehen auf der Karte, mit den Pfeiltasten (Umschalt: 10°).\n"
                                   "Mit Rotor (PstRotator): das Ziel – der Rotor dreht dorthin, die Keule zeigt die echte Richtung.\n"
                                   "Mausrad: zoomen um deinen Standort.")
        self.sbRichtung.valueChanged.connect(self._soll_geaendert)
        leiste.addWidget(self.sbRichtung)
        leiste.addWidget(QLabel("Antenne:"))
        self.cbAntenne = QComboBox()
        for n, w in ANTENNEN:
            self.cbAntenne.addItem("", w)
        elemente = [n for n, _ in ANTENNEN]
        el = int(m.get("BeamElemente", 4) or 4)
        self.cbAntenne.setCurrentIndex(elemente.index(el) if el in elemente else elemente.index(4))
        self.cbAntenne.setToolTip("Öffnungswinkel der Hauptkeule (−3 dB) – Richtwerte für eine Yagi mit so vielen Elementen.\n"
                                  "Den Wert aus dem Datenblatt trägst du unter Einstellungen → Rotor ein.")
        self._antennen_texte()
        self.cbAntenne.currentIndexChanged.connect(self._antennen_texte)
        self.cbAntenne.currentIndexChanged.connect(self._geaendert)
        leiste.addWidget(self.cbAntenne)
        self.btDX = QPushButton("Auf DX richten")
        self.btDX.setToolTip("Beam-Richtung auf die Station im Feld DX Call stellen (kurzer Weg)")
        self.btDX.clicked.connect(self._auf_dx)
        leiste.addWidget(self.btDX)
        self.btLP = QPushButton("Langer Weg")
        self.btLP.setToolTip("Beam-Richtung umdrehen (+180°), z. B. für den langen Weg")
        self.btLP.clicked.connect(lambda: self.richtung_setzen(self.soll() + 180))
        leiste.addWidget(self.btLP)
        self._rotor_leiste(leiste, m)
        self.cbNacht = QCheckBox("Tag/Nacht")
        self.cbNacht.setChecked(bool(m.get("BeamTagNacht", True)))
        self.cbPraefix = QCheckBox("Präfixe")
        self.cbPraefix.setChecked(bool(m.get("BeamPraefixe", True)))
        for cb in (self.cbNacht, self.cbPraefix):
            cb.toggled.connect(self._geaendert)
            leiste.addWidget(cb)
        self.btFenster = QPushButton("Großes Fenster")
        self.btFenster.setToolTip("Die Karte zusätzlich in einem eigenen, frei vergrößerbaren Fenster zeigen")
        self.btFenster.clicked.connect(self.fenster_zeigen)
        self.btRund = QPushButton("Rund")
        self.btRund.setToolTip("Ganze Welt als Globus mit Gradring.\n"
                               "Mit dem Mausrad hineinzoomen: die Karte breitet sich über das ganze Fenster aus.")
        self.btRund.clicked.connect(self._rund)
        leiste.addWidget(self.btRund)
        self.btWelt = QPushButton("Fenster füllen")
        self.btWelt.setToolTip("Die Karte füllt das ganze Fenster, die Grad stehen am Fensterrand.\n"
                               "Mit dem Mausrad ganz heraus wird sie wieder rund.")
        self.btWelt.clicked.connect(self._ganze_welt)
        leiste.addWidget(self.btWelt)
        self.cbRing = QCheckBox("Gradring")
        self.cbRing.setChecked(bool(m.get("BeamGradring", True)))
        self.cbRing.setToolTip("Gradring am Rand der Karte – beim Hineinzoomen wächst er mit der Karte nach außen.\n"
                               "Aus: hineingezoomt nur die Grad am Fensterrand.")
        self.cbRing.toggled.connect(self._geaendert)
        leiste.addWidget(self.cbRing)
        leiste.addWidget(self.btFenster)
        self.lbInfo = QLabel("")
        self.lbInfo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)   # langer Text darf abgeschnitten werden
        self.lbInfo.setMinimumWidth(60)
        leiste.addWidget(self.lbInfo, 1)
        lay.addLayout(leiste)
        self.ansicht = BeamAnsicht(self)
        lay.addWidget(self.ansicht, 1)
        self._speichern_uhr = QTimer(self)
        self._speichern_uhr.setSingleShot(True)
        self._speichern_uhr.setInterval(1500)
        self._speichern_uhr.timeout.connect(self._speichern)
        self._takt = QTimer(self)                     # neue Stationen, Tag/Nacht, DX-Feld
        self._takt.setInterval(1500)
        self._takt.timeout.connect(self._auffrischen)
        self._n_beam = 0
        self._info_station = None
        self.fenster = None
        self._rotor_anwenden()
        self._dx_uhr = QTimer(self)                 # DX-Feld erst auswerten, wenn Rufzeichen und Locator stehen
        self._dx_uhr.setSingleShot(True)
        self._dx_uhr.setInterval(1200)
        self._dx_uhr.timeout.connect(self._dx_auto)
        for feld in (getattr(app, "dxCallEntry", None), getattr(app, "dxGridEntry", None)):
            if feld is not None:
                feld.textChanged.connect(self._dx_neu)

    # ---------- Rotor über PstRotator ----------
    ROTOR_HILFE = ("So verbindest du den Rotor:\n\n"
                   "1. PstRotator starten und dein Steuergerät einrichten (z. B. Yaesu GS-232).\n"
                   "2. In PstRotator deinen Locator eintragen.\n"
                   "3. In PstRotator „Communication → UDP Control Port“: 12000 (Vorgabe).\n"
                   "4. In PstRotator „Setup → UDP Control“ einschalten.\n"
                   "5. Hier unter „Rotor“ „Mit PstRotator verbinden“ einschalten.\n\n"
                   "Danach dreht der Rotor auf die eingestellte Richtung (Klick auf die Karte, „Auf DX richten“,\n"
                   "„Langer Weg“), und die Keule zeigt jede Sekunde die echte Richtung. Dreht jemand am\n"
                   "Steuergerät, folgt die Anzeige. Die Antworten kommen auf UDP-Port 12001 an.")

    def _rotor_leiste(self, leiste, m):
        from dxm_rotor import PstRotator
        self.rotor = PstRotator(m.get("RotorHost") or "127.0.0.1", int(m.get("RotorPort") or 12000), self)
        self.rotor.azimut.connect(self._rotor_meldet)
        self.rotor.zustand.connect(self._rotor_zustand)
        self.btRotor = QToolButton()
        self.btRotor.setText("Rotor")
        self.btRotor.setPopupMode(QToolButton.InstantPopup)
        self.btRotor.setToolTip("Rotor über PstRotator steuern (UDP): verbinden, Adresse, Parken, Anleitung")
        menue = QMenu(self.btRotor)
        menue.setToolTipsVisible(True)
        self.aRotorAn = QAction("Mit PstRotator verbinden", self, checkable=True)
        self.aRotorAn.setToolTip("PstRotator jede Sekunde nach der Richtung fragen und den Rotor dorthin drehen,\n"
                                 "wohin du den Beam stellst. Braucht ein Steuergerät am PC (z. B. GS-232).")
        self.aRotorFolgt = QAction("Beam-Richtung dreht den Rotor", self, checkable=True)
        self.aRotorFolgt.setToolTip("Aus: der Rotor wird nur angezeigt, nicht gedreht")
        self.aRotorFolgt.setChecked(bool(m.get("RotorFolgt", True)))
        a_park = QAction("Parken", self)
        a_park.triggered.connect(lambda: self.rotor.laeuft() and self.rotor.parken())
        a_halt = QAction("Anhalten", self)
        a_halt.triggered.connect(self._rotor_anhalten)
        self.aRotorAdresse = QAction("", self)
        self.aRotorAdresse.triggered.connect(self._rotor_adresse)
        a_hilfe = QAction("So richtest du PstRotator ein …", self)
        a_hilfe.triggered.connect(lambda: QMessageBox.information(self, "Rotor über PstRotator", self.ROTOR_HILFE))
        for a in (self.aRotorAn, self.aRotorFolgt, None, a_park, a_halt, None, self.aRotorAdresse, a_hilfe):
            menue.addSeparator() if a is None else menue.addAction(a)
        self.btRotor.setMenu(menue)
        leiste.addWidget(self.btRotor)
        self.btStopp = QPushButton("Stopp")
        self.btStopp.setToolTip("Rotor sofort anhalten")
        self.btStopp.setStyleSheet("QPushButton{background-color:#d00000; color:#ffffff; font-weight:bold; padding:3px 8px}")
        self.btStopp.clicked.connect(self._rotor_anhalten)
        leiste.addWidget(self.btStopp)
        self.lbRotor = QLabel("")
        leiste.addWidget(self.lbRotor)
        self._dreh_uhr = QTimer(self)             # beim Ziehen über die Karte erst nach dem Loslassen drehen
        self._dreh_uhr.setSingleShot(True)
        self._dreh_uhr.setInterval(600)
        self._dreh_uhr.timeout.connect(self._rotor_drehen)
        self._sync = False
        self._adresse_text()
        self.aRotorFolgt.toggled.connect(lambda an: self._rotor_merken())
        self.aRotorAn.setChecked(bool(m.get("RotorAn", False)))
        self.aRotorAn.toggled.connect(self._rotor_umschalten)

    def _rotor_anwenden(self):
        """Beim Start: gespeicherten Zustand übernehmen (ohne zu speichern)."""
        an = self.aRotorAn.isChecked()
        if an:
            self.rotor.starten()
        self.btStopp.setVisible(an)
        self.lbRotor.setVisible(an)

    def _adresse_text(self):
        self.aRotorAdresse.setText("Adresse und Port … (%s:%d)" % (self.rotor.host, self.rotor.port))

    def _rotor_merken(self):
        m = self.app.E.m
        m["RotorAn"] = self.aRotorAn.isChecked()
        m["RotorFolgt"] = self.aRotorFolgt.isChecked()
        m["RotorHost"] = self.rotor.host
        m["RotorPort"] = self.rotor.port
        self.app.E.speichern()

    def _rotor_umschalten(self, an):
        if an:
            self.rotor.starten()
        else:
            self.rotor.stoppen()
        self.btStopp.setVisible(bool(an))
        self.lbRotor.setVisible(bool(an))
        self._rotor_merken()
        self._geaendert_ohne_speichern()

    def _rotor_adresse(self):
        text, ok = QInputDialog.getText(self, "PstRotator", "Adresse und UDP-Port von PstRotator (Antworten kommen an Port + 1):",
                                        text="%s:%d" % (self.rotor.host, self.rotor.port))
        if not ok or not text.strip():
            return
        host, _, port = text.strip().rpartition(":")
        if not host:
            host, port = port, "12000"
        try:
            port = int(port)
        except ValueError:
            return
        self.rotor.host, self.rotor.port = host.strip(), port
        self._adresse_text()
        self._rotor_merken()
        if self.aRotorAn.isChecked():
            self.rotor.starten()

    def _rotor_anhalten(self):
        self._dreh_uhr.stop()
        if self.rotor.laeuft():
            self.rotor.anhalten()

    def _rotor_drehen(self):
        if self.rotor.laeuft() and self.aRotorFolgt.isChecked():
            self.rotor.drehen(self.soll())
            self.app.status("Rotor dreht auf %d°." % self.soll(), 5000)

    def _rotor_meldet(self, az):
        # Steht der Rotor (auch nach Drehen von Hand am Steuergerät) woanders als das Ziel, übernimmt das Ziel seine Richtung
        zuletzt = max(self.rotor.befehl_t, getattr(self, "_soll_t", 0.0))      # letzter Befehl oder letzte Eingabe
        if self.rotor.steht() and time.time() - zuletzt > 8 and not self._dreh_uhr.isActive() \
                and winkel_abstand(az, self.soll()) > 2:
            self._sync = True
            self.sbRichtung.setValue(int(round(az)) % 360)
            self._sync = False
        self._rotor_zustand("")
        self._geaendert_ohne_speichern()

    def _rotor_zustand(self, text):
        if not self.aRotorAn.isChecked():
            return
        if self.rotor.antwortet():
            unterwegs = self.rotor_dreht()
            self.lbRotor.setText("Rotor %d°%s" % (round(self.rotor.ist) % 360, " → %d°" % self.soll() if unterwegs else ""))
            self.lbRotor.setStyleSheet("QLabel{color:#16a34a; font-weight:bold}")
            self.lbRotor.setToolTip("PstRotator meldet die Richtung jede Sekunde.")
        elif text:
            self.lbRotor.setText(text)
            self.lbRotor.setStyleSheet("QLabel{color:#d97706; font-weight:bold}")
            self.lbRotor.setToolTip("Läuft PstRotator, und ist dort „Setup → UDP Control“ eingeschaltet?\n"
                                    "Adresse und Port: Menü „Rotor“.")
            self._geaendert_ohne_speichern()

    def rotor_live(self):
        r = getattr(self, "rotor", None)
        return bool(r is not None and r.antwortet())

    def rotor_dreht(self):
        """Rotor meldet sich und steht (noch) nicht auf dem Ziel."""
        return self.rotor_live() and winkel_abstand(self.rotor.ist, self.soll()) > 2

    def _soll_geaendert(self, *_):
        self._geaendert()
        if not self._sync and getattr(self, "rotor", None) is not None and self.rotor.laeuft():
            self._soll_t = time.time()
            self._dreh_uhr.start()

    def _geaendert_ohne_speichern(self):
        for a in self.karten():
            a.update()
        if self._info_station is None:
            self._info_standard()

    # ---------- Werte ----------
    def soll(self):
        """Eingestellte Richtung (mit Rotor: das Ziel)."""
        return float(self.sbRichtung.value())

    def richtung(self):
        """Richtung der Keule: mit Rotor die gemeldete, sonst die eingestellte."""
        if self.rotor_live():
            return float(self.rotor.ist)
        return float(self.sbRichtung.value())

    def oeffnung(self):
        eigen = int(self.app.E.m.get("BeamKeule", 0) or 0)       # aus dem Datenblatt (Einstellungen → Rotor)
        return float(eigen or self.cbAntenne.currentData() or 56)

    def _antennen_texte(self, *_):
        eigen = int(self.app.E.m.get("BeamKeule", 0) or 0)
        for i, (n, w) in enumerate(ANTENNEN):
            if eigen and i == self.cbAntenne.currentIndex():
                self.cbAntenne.setItemText(i, "%d Elemente (Keule %d° laut Datenblatt)" % (n, eigen))
            else:
                self.cbAntenne.setItemText(i, "%d Elemente (Keule ≈ %d°)" % (n, w))

    def einstellungen_neu(self):
        """Nach „OK“ in den Einstellungen (Reiter „Rotor“): Verbindung, Bedienung und Antenne übernehmen."""
        m = self.app.E.m
        self.rotor.host, self.rotor.port = m.get("RotorHost") or "127.0.0.1", int(m.get("RotorPort") or 12000)
        self._adresse_text()
        for a, k, vorgabe in ((self.aRotorFolgt, "RotorFolgt", True), (self.aRotorAn, "RotorAn", False)):
            a.blockSignals(True)
            a.setChecked(bool(m.get(k, vorgabe)))
            a.blockSignals(False)
        an = self.aRotorAn.isChecked()
        if an:
            self.rotor.starten()                  # auch bei neuer Adresse neu verbinden
        else:
            self.rotor.stoppen()
        self.btStopp.setVisible(an)
        self.lbRotor.setVisible(an)
        elemente = [n for n, _ in ANTENNEN]
        el = int(m.get("BeamElemente", 4) or 4)
        self.cbAntenne.blockSignals(True)
        self.cbAntenne.setCurrentIndex(elemente.index(el) if el in elemente else elemente.index(4))
        self.cbAntenne.blockSignals(False)
        self._antennen_texte()
        self._geaendert_ohne_speichern()

    def _dx_neu(self, *_):
        """„Bei neuer DX-Station automatisch auf DX richten“ (Einstellungen → Rotor)."""
        if not self.app.dxCallEntry.text().strip():
            self._dx_zuletzt = None                 # Feld geleert: dieselbe Station später wieder anpeilen
        elif self.app.E.m.get("RotorAutoDX", False):
            self._dx_uhr.start()

    def _dx_auto(self):
        call, pos = self.ansicht.azimutal.dx_ziel()
        if not pos or call == getattr(self, "_dx_zuletzt", None):
            return
        self._dx_zuletzt = call
        self._auf_dx()

    def richtung_setzen(self, w):
        self.sbRichtung.setValue(int(round(w)) % 360)

    def richtung_text(self, s):
        pos = self.karte.pos(s)
        if not pos:
            return ""
        km, az = dxm_cty.dist_az(self.ansicht.azimutal._heim(), pos)
        lage = "im Beam" if winkel_abstand(az, self.richtung()) <= self.oeffnung() / 2 else "außerhalb der Keule"
        return "Beam %d° (langer Weg %d°) · %d km · %s" % (round(az) % 360, round(az + 180) % 360, round(km), lage)

    def im_beam(self, n):
        if n != self._n_beam:
            self._n_beam = n
            if self._info_station is None:
                QTimer.singleShot(0, self._info_standard)     # nicht mitten im Zeichnen

    def _info_standard(self):
        call, pos = self.ansicht.azimutal.dx_ziel()
        teile = ["%d Stationen im Beam" % self._n_beam if self._n_beam != 1 else "1 Station im Beam"]
        if pos:
            km, az = dxm_cty.dist_az(self.ansicht.azimutal._heim(), pos)
            ab = winkel_abstand(az, self.richtung())
            teile.append("DX %s: kurzer Weg %d°, langer Weg %d° · %d km%s" % (
                call, round(az) % 360, round(az + 180) % 360, round(km), "" if ab <= self.oeffnung() / 2 else " – außerhalb der Keule"))
        self._info_setzen("   ·   ".join(teile))

    def _info_setzen(self, text):
        if self.lbInfo.text() != text:              # nur bei Änderung (wird beim Zeichnen aufgerufen)
            self.lbInfo.setText(text)

    def zeige_info(self, s):
        self._info_station = s
        if s is None:
            self._info_standard()
        else:
            self._info_setzen("%s: %s" % (s["call"], self.richtung_text(s)))

    # ---------- Bedienung ----------
    def karten(self):
        """Alle sichtbaren Beam-Karten: Reiter, großes Fenster und Kartenart „Beam“ im Reiter „Karte“."""
        andere = [self.fenster.ansicht if self.fenster is not None else None, getattr(self.karte, "beam_ansicht", None)]
        return [self.ansicht] + [a for a in andere if a is not None and a.isVisible()]

    def _geaendert(self, *_):
        self._speichern_uhr.start()
        for a in self.karten():
            a.update()
        self._info_standard()

    def fenster_zeigen(self):
        if self.fenster is None:
            self.fenster = BeamFenster(self)
        self.fenster.show()
        self.fenster.raise_()
        self.fenster.activateWindow()
        if not self._takt.isActive():
            self._takt.start()

    def _speichern(self):
        m = self.app.E.m
        m["BeamRichtung"] = self.sbRichtung.value()
        m["BeamElemente"] = ANTENNEN[self.cbAntenne.currentIndex()][0]
        m["BeamTagNacht"] = self.cbNacht.isChecked()
        m["BeamPraefixe"] = self.cbPraefix.isChecked()
        a = self.ansicht.azimutal
        m["BeamZoom2"] = None if a.fuellen else round(a.zoom, 3)
        m["BeamGradring"] = self.cbRing.isChecked()
        self.app.E.speichern()

    def zoom_gemerkt(self, z):
        self._speichern_uhr.start()

    def _ganze_welt(self):
        for a in self.karten():
            a.welt()
        self._speichern_uhr.start()

    def _rund(self):
        for a in self.karten():
            a.rund()
        self._speichern_uhr.start()

    def _auf_dx(self):
        call, pos = self.ansicht.azimutal.dx_ziel()
        if not pos:
            self.app.status("Kein DX-Rufzeichen eingetragen.", 5000)
            return
        _km, az = dxm_cty.dist_az(self.ansicht.azimutal._heim(), pos)
        self.richtung_setzen(az)
        self.app.status("Beam auf %s: %d°" % (call, round(az) % 360), 6000)

    def _auffrischen(self):
        for a in self.karten():
            if a.isVisible():
                a.update()
        if self._info_station is None:
            self._info_standard()
        if not self.isVisible() and not (self.fenster is not None and self.fenster.isVisible()):
            self._takt.stop()

    def showEvent(self, e):
        super().showEvent(e)
        self._takt.start()
        self._info_standard()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not (self.fenster is not None and self.fenster.isVisible()):
            self._takt.stop()


class BeamFenster(QWidget):
    """Die Beam-Karte als eigenes Fenster (Größe und Lage werden gemerkt)."""

    def __init__(self, reiter):
        super().__init__(reiter.app, Qt.Window)        # schließt mit dem Hauptfenster
        self.reiter = reiter
        self.setWindowTitle("Beam – WSJT-X DX Expedition")
        ico = reiter.app.windowIcon()
        if not ico.isNull():
            self.setWindowIcon(ico)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        self.ansicht = BeamAnsicht(reiter, ueberschrift=True)
        lay.addWidget(self.ansicht)
        g = reiter.app.E.m.get("BeamFenster")
        if isinstance(g, list) and len(g) == 4:
            self.setGeometry(*g)
        else:
            self.resize(1400, 760)

    def closeEvent(self, e):
        r = self.geometry()
        self.reiter.app.E.m["BeamFenster"] = [r.x(), r.y(), r.width(), r.height()]
        self.reiter.app.E.speichern()
        super().closeEvent(e)
