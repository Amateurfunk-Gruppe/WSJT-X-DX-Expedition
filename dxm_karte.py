# -*- coding: utf-8 -*-
"""Reiter „Karte“: Weltkarte (NASA, OpenStreetMap, eingebaut) und Beam-Karte mit Stationen,
Fahnen und Tag/Nacht-Grenze (Zusatz zu WSJT-X)."""
import json
import re
import math
import os
import time

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGraphicsEllipseItem,
                             QGraphicsItem, QGraphicsPathItem, QGraphicsPixmapItem, QGraphicsScene,
                             QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                             QPushButton, QRadioButton, QStackedWidget, QStyleOptionGraphicsItem, QVBoxLayout, QWidget,
                             QToolButton, QMenu, QActionGroup)

import dxm_cty
import dxm_kacheln as K

W = 1440.0                 # Breite (und Höhe) der ganzen Welt in Szenen-Einheiten (Web-Mercator)
KOPIEN = (-W, 0.0, W)      # die Welt links und rechts wiederholt: kein Rand, endlos verschiebbar
MAXLAT = 85.0511


BAND_FARBE = {"160m": "#a855f7", "80m": "#6366f1", "60m": "#0ea5e9", "40m": "#3b82f6", "30m": "#14b8a6", "20m": "#22c55e",
              "17m": "#84cc16", "15m": "#eab308", "12m": "#f97316", "10m": "#ef4444", "6m": "#e11d48", "4m": "#d946ef",
              "2m": "#f472b6", "70cm": "#94a3b8", "23cm": "#64748b"}
HELLE_BAENDER = ("#eab308", "#84cc16", "#22c55e", "#14b8a6", "#0ea5e9", "#94a3b8", "#f472b6")
KAT_FARBE = {"empf": "#22d3ee", "dxe": "#b91c1c", "me": "#38bdf8", "land": "#f59e0b", "call": "#ec4899"}
# DX-Expedition auf der Karte: Gold auf Schwarz – hebt sich von jeder Bandfarbe ab (auch vom Rot für 10 m)
DXE_GOLD, DXE_TEXT, DXE_SCHILD, DXE_ROT = "#facc15", "#fde047", "#111827", "#dc2626"
DXE_PULS = 1.6             # Sekunden je Puls des goldenen Rings


ALTER_MINUTEN = (5, 10, 15, 30, 60, 180, 360, 720, 1440)


def alter_name(mi, lang=False):
    """lang=True: ausgeschrieben (Einstellungen), sonst kurz (Leiste über der Karte)."""
    if mi < 60:
        return ("%d Minuten" if lang else "%d Min.") % mi
    h = mi // 60
    if lang:
        return "1 Stunde" if h == 1 else "%d Stunden" % h
    return "%d Std." % h


def alter_text(t):
    mi = max(0, int((time.time() - t) // 60))
    if mi < 1:
        return "jetzt"
    if mi < 60:
        return "%d Min." % mi
    if mi < 600 and mi % 60:
        return ("%.1f Std." % (mi / 60.0)).replace(".", ",", 1).replace(",0 Std.", " Std.")
    return "%d Std." % (mi // 60)


def stern(x, y, aussen, innen, zacken=5):
    pts = []
    for i in range(zacken * 2):
        r = aussen if i % 2 == 0 else innen
        w = -math.pi / 2 + i * math.pi / zacken
        pts.append(QPointF(x + r * math.cos(w), y + r * math.sin(w)))
    return QPolygonF(pts)


def dxe_blase(p, x, y, s, karte, kat, band):
    """DX-Expedition: goldener Stern mit pulsierendem Ring, dunkles Schild mit goldenem Rand und „DX“ vorne.
    Immer voll sichtbar mit Schild – auch im QSO (eine Expedition arbeitet fast immer jemanden)."""
    import html
    p.setRenderHint(QPainter.Antialiasing)
    p.setOpacity(1.0)
    gold = QColor(DXE_GOLD)
    if karte.app.E.m.get("DXEPuls", True):
        t = time.time()
        for versatz in (0.0, 0.5):                       # zwei Ringe, versetzt: ein ruhiges Pulsieren
            ph = (t / DXE_PULS + versatz) % 1.0
            c = QColor(gold)
            c.setAlpha(int(235 * (1.0 - ph)))
            p.setPen(QPen(c, 3))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QPointF(x, y), 12 + 19 * ph, 12 + 19 * ph)
    else:
        p.setPen(QPen(gold, 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(x, y), 17, 17)
    cq = bool(s.get("cq"))
    if cq:                                               # CQ: grüner Ring wie bei allen
        p.setPen(QPen(QColor("#16a34a"), 3))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(x, y), 15, 15)
    p.setPen(QPen(QColor("#7c2d12"), 1.5))
    p.setBrush(gold)
    p.drawPolygon(stern(x, y, 13, 5.5))
    p.setPen(QPen(QColor(0, 0, 0, 160), 1))
    p.setBrush(QColor(band))                             # Bandfarbe in der Mitte des Sterns
    p.drawEllipse(QPointF(x, y), 3, 3)
    # Schild: DX · CQ · Fahne · Rufzeichen ↔ Gegenstation · Land · Alter
    partner = qso_partner(s)
    teile = [s["call"] + ("  ↔ " + partner if partner else "")]
    lk = s.get("lk")
    if lk:
        teile.append(karte.app.cty.name(lk["e"], karte.app.lang))
    if karte.cbZeiten.isChecked():
        teile.append(alter_text(s["t"]))
    text = " · ".join(t for t in teile if t)
    f = QFont("Segoe UI", 9, QFont.Bold)
    p.setFont(f)
    fm = p.fontMetrics()
    pm = karte.flagge(s)
    abz = []                                             # Kästchen vorne: (Text, Hintergrund)
    abz.append(("DX", QColor(DXE_ROT)))
    if cq:
        abz.append(("CQ", QColor("#16a34a")))
    kasten_b = [fm.horizontalAdvance(a) + 8 for a, _ in abz]
    breite = fm.horizontalAdvance(text) + 12 + sum(b + 3 for b in kasten_b) + (pm.width() + 4 if pm else 0)
    hoehe = fm.height() + 6
    rect = QRectF(x + 17, y - hoehe - 3, breite, hoehe)
    rand = QColor(KAT_FARBE["me"]) if kat == "me" else gold
    bg = QColor(DXE_SCHILD)
    bg.setAlpha(240)
    p.setPen(QPen(rand, 2))
    p.setBrush(bg)
    p.drawRoundedRect(rect, 5, 5)
    tx = rect.left() + 5
    for (a, farbe), b in zip(abz, kasten_b):
        k = QRectF(tx, rect.top() + 3, b, rect.height() - 6)
        p.setPen(Qt.NoPen)
        p.setBrush(farbe)
        p.drawRoundedRect(k, 3, 3)
        p.setPen(QColor("#ffffff"))
        p.drawText(k, Qt.AlignCenter, a)
        tx += b + 3
    if pm:
        p.drawPixmap(int(tx), int(rect.center().y() - pm.height() / 2), pm)
        tx += pm.width() + 4
    p.setPen(QColor(DXE_TEXT))
    p.drawText(QRectF(tx, rect.top(), rect.right() - tx, rect.height()), Qt.AlignVCenter | Qt.AlignLeft, text)
    return rect


def blase(p, x, y, s, karte, hover_rects=None, dxe=None):
    """Punkt und Schild einer Station zeichnen (Bildschirm-Koordinaten). Gibt das Schild-Rechteck zurück."""
    kat = karte.kategorie(s)
    band = BAND_FARBE.get(s["band"], "#9db4e6")
    if dxe is None:
        dxe = karte.ist_dxe(s)
    if dxe:
        return dxe_blase(p, x, y, s, karte, kat, band)
    treffer = kat in KAT_FARBE
    p.setRenderHint(QPainter.Antialiasing)
    # CQ oder im QSO? Wer gerade mit jemandem funkt, wird blass gezeichnet – nicht dazwischenrufen.
    cq = bool(s.get("cq")) and not s.get("empf")
    partner = qso_partner(s)
    beschaeftigt = bool(partner) and kat != "me" and not s.get("empf")
    p.setOpacity(0.5 if beschaeftigt else 1.0)
    r = 8 if treffer else (6 if cq else (4 if beschaeftigt else 5))
    if cq:                                       # CQ: grüner Ring – diese Station ruft, frei zum Anrufen
        p.setPen(QPen(QColor("#16a34a"), 3))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(x, y), r + 4, r + 4)
    p.setPen(QPen(QColor(KAT_FARBE[kat]) if treffer else QColor(0, 0, 0, 170), 3 if treffer else 1.2))
    p.setBrush(QColor(band))
    p.drawEllipse(QPointF(x, y), r, r)
    zeit = karte.cbZeiten.isChecked()
    namen = karte.cbNamen.isChecked()
    if beschaeftigt:
        # im QSO: nur ein kleiner blasser Punkt, kein Schild – sonst überdecken sich die Schilder.
        # Rufzeichen und Gegenstation zeigt der Hinweis bzw. das Info-Fenster.
        p.setOpacity(1.0)
        return None
    if not (namen or zeit or treffer):
        return None
    teile = []
    if namen or treffer:
        teile.append(s["call"])
        if beschaeftigt:
            teile.append("↔ " + partner)
    if s.get("empf") and s.get("snr") is not None:
        teile.append("%+d dB" % s["snr"])
    if zeit:
        teile.append(alter_text(s["t"]))
    text = " · ".join(teile)
    if cq:
        teile.insert(0, "CQ")
        text = " · ".join(teile)
    bg = QColor(KAT_FARBE[kat]) if treffer else QColor(band)
    fg = QColor("#ffffff") if kat == "dxe" else QColor("#111111") if treffer else (QColor("#10200a") if band in HELLE_BAENDER else QColor("#ffffff"))
    f = QFont("Segoe UI", 8, QFont.Bold)
    p.setFont(f)
    fm = p.fontMetrics()
    pm = karte.flagge(s) if namen else None
    breite = fm.horizontalAdvance(text) + 10 + (pm.width() + 4 if pm else 0)
    hoehe = fm.height() + 4
    rect = QRectF(x + r + 3, y - hoehe - 2, breite, hoehe)
    p.setPen(QPen(QColor(0, 0, 0, 120), 1))
    p.setBrush(bg)
    p.drawRoundedRect(rect, 5, 5)
    tx = rect.left() + 5
    if pm:
        p.drawPixmap(int(tx), int(rect.center().y() - pm.height() / 2), pm)
        tx += pm.width() + 4
    if cq:                                       # „CQ“ als grünes Kästchen vorne im Schild
        cqb = fm.horizontalAdvance("CQ") + 8
        teil = text[len("CQ · "):]
        kasten = QRectF(tx - 2, rect.top() + 2, cqb, rect.height() - 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#16a34a"))
        p.drawRoundedRect(kasten, 3, 3)
        p.setPen(QColor("#ffffff"))
        p.drawText(kasten, Qt.AlignCenter, "CQ")
        tx += cqb + 3
        text = teil
    p.setPen(fg)
    p.drawText(QRectF(tx, rect.top(), rect.right() - tx, rect.height()), Qt.AlignVCenter | Qt.AlignLeft, text)
    p.setOpacity(1.0)
    return rect


def qso_partner(s):
    """Gegenstation, wenn die letzte Nachricht an jemanden ging („DK8NE R9FFH JO32“ → DK8NE), sonst ''.
    Nach 73/RR73 ist das QSO vorbei – dann nicht mehr beschäftigt."""
    w = (s.get("msg") or "").split()
    if not w or w[0] in ("CQ", "QRZ", "DE") or s.get("cq"):
        return ""
    if any(x in ("73", "RR73") for x in w):
        return ""
    ziel = w[0].strip("<>")
    return "" if ziel in ("...", "", s.get("call")) else ziel


def eigene_blase(p, x, y, text):
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(0, 0, 0, 180), 1.5))
    p.setBrush(QColor("#ffffff"))
    p.drawEllipse(QPointF(x, y), 6, 6)
    p.setFont(QFont("Segoe UI", 8, QFont.Bold))
    fm = p.fontMetrics()
    rect = QRectF(x - (fm.horizontalAdvance(text) + 10) / 2, y + 9, fm.horizontalAdvance(text) + 10, fm.height() + 4)
    p.setPen(QPen(QColor(0, 0, 0, 120), 1))
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawRoundedRect(rect, 5, 5)
    p.setPen(QColor("#111111"))
    p.drawText(rect, Qt.AlignCenter, text)


class StationItem(QGraphicsItem):
    """Station auf der Weltkarte: Punkt + Schild, bleibt beim Zoomen gleich groß."""

    def __init__(self, karte, s):
        super().__init__()
        self.karte, self.s = karte, s
        self.dxe = karte.ist_dxe(s)
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        self.setZValue(29 if self.dxe else 25 if karte.kategorie(s) in KAT_FARBE else (15 if qso_partner(s) else 20))
        self.setData(0, s["call"])
        self.setData(1, s["grid"])
        self.setToolTip(karte.tooltip(s))
        self.setAcceptHoverEvents(True)

    def boundingRect(self):
        if self.dxe:                     # Stern, pulsierender Ring (bis 31 px) und breiteres Schild
            return QRectF(-36, -48, 520, 86)
        return QRectF(-16, -40, 330, 58)

    def shape(self):
        pfad = QPainterPath()
        pfad.addEllipse(QPointF(0, 0), 14 if self.dxe else 9, 14 if self.dxe else 9)
        if getattr(self, "_schild", None) is not None:
            pfad.addRect(self._schild)
        return pfad

    def paint(self, p, option, widget=None):
        self._schild = blase(p, 0, 0, self.s, self.karte, dxe=self.dxe)

    def hoverEnterEvent(self, e):
        self.karte.linie_zeigen(self.s)
        super().hoverEnterEvent(e)

    def hoverLeaveEvent(self, e):
        self.karte.linie_weg()
        super().hoverLeaveEvent(e)


class EigenItem(QGraphicsItem):
    def __init__(self, text):
        super().__init__()
        self.text = text
        self.setFlag(QGraphicsItem.ItemIgnoresTransformations)
        self.setZValue(30)

    def boundingRect(self):
        return QRectF(-90, -8, 180, 34)

    def paint(self, p, option, widget=None):
        eigene_blase(p, 0, 0, self.text)


def xy(lat, lon):
    lat = max(-MAXLAT, min(MAXLAT, lat))
    s = math.sin(math.radians(lat))
    return QPointF((lon + 180) / 360 * W, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * W)


# ---------------------------------------------------------------------------
# Kachel-Ebene: Hintergrundbild, Nachtschatten, Stadtlichter
# ---------------------------------------------------------------------------
class KachelEbene(QGraphicsItem):
    def __init__(self, karte):
        super().__init__()
        self.karte = karte
        self.setFlag(QGraphicsItem.ItemUsesExtendedStyleOption)
        self.setZValue(3)
        self.nacht = {}      # (z,x,y) -> (maske, QImage)
        self.licht = {}      # (z,x,y) -> QImage
        self.sp = K.sonne()
        self.stand = time.time()

    def boundingRect(self):
        return QRectF(-W, 0, 3 * W, W)

    def neue_zeit(self):
        self.sp = K.sonne()
        self.stand = time.time()
        self.nacht.clear()
        self.licht.clear()
        self.update()

    def _breite_bei(self, lon, hoehe):
        """Breitengrad (Grad), an dem die Sonne bei Länge `lon` genau `hoehe` Grad hoch steht."""
        dec, h0 = self.sp
        A = math.sin(dec)
        B = math.cos(dec) * math.cos(math.radians(h0 + lon))
        R = math.hypot(A, B) or 1e-9
        x = max(-1.0, min(1.0, math.sin(math.radians(hoehe)) / R))
        phi = math.atan2(B, A)
        beste = None
        for c in (math.asin(x) - phi, math.pi - math.asin(x) - phi):
            c = (c + math.pi) % (2 * math.pi) - math.pi
            if abs(c) <= math.pi / 2 + 1e-9 and (beste is None or abs(c) < abs(beste)):
                beste = c
        if beste is None:
            beste = math.copysign(math.pi / 2, -phi)
        return max(-85.0, min(85.0, math.degrees(beste)))

    def _graulinie(self, p, off, T, band=False):
        """Tag-Nacht-Grenze gut sichtbar: Dämmerungsband (Sonne 6° über bis 6° unter dem Horizont)
        als goldener Schleier und die Grenze selbst als gelbe Linie mit dunklem Rand."""
        k = (self.sp, "gl")
        if getattr(self, "_gl_cache", (None,))[0] != k:
            lons = list(range(-180, 181))
            self._gl_cache = (k, [(self._breite_bei(l, 0), self._breite_bei(l, 6), self._breite_bei(l, -6)) for l in lons], lons)
        _, werte, lons = self._gl_cache
        p.setRenderHint(QPainter.Antialiasing, True)
        if band:
            oben = [T.map(xy(w[1], l) + QPointF(off, 0)) for w, l in zip(werte, lons)]
            unten = [T.map(xy(w[2], l) + QPointF(off, 0)) for w, l in zip(werte, lons)]
            flaeche = QPainterPath()
            flaeche.moveTo(oben[0])
            for q in oben[1:]:
                flaeche.lineTo(q)
            for q in reversed(unten):
                flaeche.lineTo(q)
            flaeche.closeSubpath()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 196, 70, 52))
            p.drawPath(flaeche)
        pfad = QPainterPath()
        for i, (w, l) in enumerate(zip(werte, lons)):
            q = T.map(xy(w[0], l) + QPointF(off, 0))     # Painter steht auf Geräte-Koordinaten
            pfad.moveTo(q) if i == 0 else pfad.lineTo(q)
        for farbe, breite in ((QColor(0, 0, 0, 150), 3.4), (QColor(255, 200, 60, 230), 1.6)):
            pen = QPen(farbe, breite)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(pfad)

    def _maske(self, z, x, y):
        k = (z, x, y)
        if k not in self.nacht:
            m = K.nacht_maske(z, x, y, self.sp)
            dunkel = bool(self.karte.app.E.m.get("Dunkel"))
            sat = self.karte.stil in ("night", "nasa")
            rgb, alpha = ((0, 2, 10), 0.84) if sat else (((0, 3, 14), 0.74) if dunkel else ((30, 38, 62), 0.66))
            self.nacht[k] = (m, K.maske_bild(m, rgb, alpha))
            if len(self.nacht) > 400:
                self.nacht.clear()
        return self.nacht[k]

    def paint(self, p, option, widget=None):
        for off in KOPIEN:
            r = option.exposedRect.intersected(QRectF(off, 0, W, W))
            if not r.isEmpty():
                self._malen(p, r.translated(-off, 0), off)

    def _malen(self, p, r, off):
        karte = self.karte
        ebene = karte.ebene()
        skal = p.worldTransform().m11()
        zmax = K.EBENEN[ebene][1] if ebene else 8
        z = max(0, min(zmax, int(math.ceil(math.log2(max(1e-6, W * skal / 256.0)) - 0.25))))
        n = 2 ** z
        ts = W / n
        x0, x1 = int(r.left() // ts), min(n - 1, int(r.right() // ts))
        y0, y1 = int(r.top() // ts), min(n - 1, int(r.bottom() // ts))
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.setRenderHint(QPainter.Antialiasing, False)     # sonst weiche Kachelränder = sichtbare Nähte
        speicher = karte.speicher
        T = p.worldTransform()
        p.save()
        p.resetTransform()

        def geraet(x, y):
            a = T.map(QPointF(off + x * ts, y * ts))
            b = T.map(QPointF(off + (x + 1) * ts, (y + 1) * ts))
            return QRectF(round(a.x()), round(a.y()), round(b.x()) - round(a.x()), round(b.y()) - round(a.y()))
        # 1. Hintergrund (fehlt eine Kachel, bleibt die eingebaute Karte darunter sichtbar)
        if ebene:
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    ziel = geraet(x, y).adjusted(0, 0, 1, 1)      # 1 Bildpunkt Überlappung gegen Nähte
                    im = speicher.bild(ebene, z, x, y)
                    if im is not None:
                        p.drawImage(ziel, im)
                        continue
                    for dz in range(1, z + 1):      # gröbere Kachel vergrößert zeigen, bis die feine da ist
                        f = 2 ** dz
                        im = speicher.bild(ebene, z - dz, x // f, y // f, laden=False)
                        if im is not None:
                            sw = 256.0 / f
                            p.drawImage(ziel, im, QRectF((x % f) * sw, (y % f) * sw, sw, sw))
                            break
        # Satellit: immer Tagbild ohne Nachtseite – die Graulinie nur als Linie
        if karte.stil == "nasa":
            if karte.cbGray.isChecked():
                self._graulinie(p, off, T, band=True)
            p.restore()
            return
        # 2. Nachtseite und 3. Stadtlichter
        if not karte.cbGray.isChecked() or K.np is None:
            p.restore()
            return
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                m, bild = self._maske(z, x, y)
                if not m[1:-1, 1:-1].any():
                    continue
                ziel = geraet(x, y)
                n = m.shape[0] - 2
                p.drawImage(ziel, bild, QRectF(1, 1, n, n))
                if karte.stil not in ("night", "nasa"):
                    continue
                k = (z, x, y)
                li = self.licht.get(k)
                if li is None:
                    lz = min(z, 8)
                    f = 2 ** (z - lz)
                    q = speicher.bild("CityLights", lz, x // f, y // f)
                    if q is None:
                        continue
                    sw = 256.0 / f
                    li = K.lichter_bild(q, m, (x % f) * sw, (y % f) * sw, sw)
                    self.licht[k] = li
                    if len(self.licht) > 300:
                        self.licht.clear()
                p.drawImage(ziel, li)
        if karte.stil in ("night", "nasa"):                  # NASA: Grenze deutlich zeigen, wie bei OpenStreetMap
            self._graulinie(p, off, T, band=True)
        p.restore()


# ---------------------------------------------------------------------------
# Ansicht mit Zoom, Verschieben, Doppelklick, Quellenangabe
# ---------------------------------------------------------------------------
class Ansicht(QGraphicsView):
    def __init__(self, karte):
        super().__init__(karte.scene)
        self.karte = karte
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def min_zoom(self):
        """Weiter heraus nicht: die Welt füllt mindestens die ganze Fensterbreite – links und rechts erscheint
        keine zweite Weltkarte."""
        return max(0.05, self.viewport().width() / float(W), self.viewport().height() / float(W))

    def zoom_auf(self, f):
        """Um f zoomen, aber nie weiter heraus als min_zoom (dann genau bis zur Grenze)."""
        jetzt = self.transform().m11()
        neu = max(self.min_zoom(), min(160.0, jetzt * f))
        if abs(neu - jetzt) > 1e-9:
            self.scale(neu / jetzt, neu / jetzt)
            return True
        return False

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.transform().m11() < self.min_zoom() - 1e-9:      # Fenster breiter geworden
            self.zoom_auf(1.0)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        if getattr(self, "_springt", False):
            return
        m = self.mapToScene(self.viewport().rect().center())
        if m.x() < 0 or m.x() > W:                   # über den Rand gewandert: unsichtbar um eine Weltbreite zurück
            self._springt = True
            self.centerOn(QPointF(m.x() % W, m.y()))
            self._springt = False

    def wheelEvent(self, e):
        f = 1.25 if e.angleDelta().y() > 0 else 0.8
        if self.zoom_auf(f):
            self.karte._gezoomt = True

    def mousePressEvent(self, e):
        self._druck = e.pos()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        d = getattr(self, "_druck", None)
        if e.button() == Qt.LeftButton and d is not None and (e.pos() - d).manhattanLength() < 5:
            it = self.itemAt(e.pos())
            while it is not None and not isinstance(it, StationItem):
                it = it.parentItem()
            if it is not None:
                self.karte.popup.zeigen(it.s["call"], self.mapTo(self.karte, e.pos()), it.s.get("empf", False))

    def mouseDoubleClickEvent(self, e):
        it = self.itemAt(e.pos())
        while it is not None and it.data(0) is None:
            it = it.parentItem()
        if it is not None and it.data(0):
            self.karte.dx_setzen(it.data(0), it.data(1) or "")
            return
        super().mouseDoubleClickEvent(e)

    def drawForeground(self, p, rect):
        g = getattr(self.karte, "gearb_ebene", None)
        if g is not None and g.isVisible() and g.daten:
            from dxm_gearbeitet import GELB, GRUEN
            p.save()
            p.resetTransform()
            p.setFont(QFont("Segoe UI", 8))
            fm = p.fontMetrics()
            nur, best, band = getattr(g, "legende", (0, 0, ""))
            vorn = "Gearbeitet%s: " % (" auf " + band if band else "")
            if g.gruen:
                teile = [(GELB, "%d nur gearbeitet" % nur), (GRUEN, "%d bestätigt" % best)]
            else:
                teile = [(GELB, "%d Länder" % nur)]
            teile[0] = (teile[0][0], vorn + teile[0][1])
            import dxm_i18n
            teile = [(f, dxm_i18n.tr(t)) for f, t in teile]          # Breite mit dem angezeigten Text messen
            b = sum(fm.horizontalAdvance(t) + 26 for _, t in teile) + 6
            r = QRectF(4, self.viewport().height() - fm.height() - 10, b, fm.height() + 6)
            p.fillRect(r, QColor(0, 0, 0, 170))
            x = r.left() + 6
            for farbe, t in teile:
                p.setPen(QPen(farbe, 2.2))
                p.setBrush(QColor(farbe.red(), farbe.green(), farbe.blue(), 70))
                p.drawRect(QRectF(x, r.top() + 4, 13, r.height() - 8))
                p.setPen(QColor("#ffffff"))
                p.drawText(QRectF(x + 18, r.top(), fm.horizontalAdvance(t) + 4, r.height()), Qt.AlignVCenter, t)
                x += fm.horizontalAdvance(t) + 26
            p.restore()
        import dxm_i18n
        text = dxm_i18n.tr(K.QUELLE.get(self.karte.stil, ""))
        if not text:
            return
        p.save()
        p.resetTransform()
        p.setFont(QFont("Segoe UI", 7))
        fm = p.fontMetrics()
        b = fm.horizontalAdvance(text) + 10
        v = self.viewport().rect()
        r = QRectF(v.width() - b - 2, v.height() - fm.height() - 4, b, fm.height() + 2)
        p.fillRect(r, QColor(255, 255, 255, 170))
        p.setPen(QColor(40, 40, 40))
        p.drawText(r, Qt.AlignCenter, text)
        p.restore()


# ---------------------------------------------------------------------------
# Herunterladen der NASA-Karten für die Nutzung ohne Internet
# ---------------------------------------------------------------------------
class DownloadDialog(QDialog):
    STUFEN = [(4, "Übersicht (Zoomstufe 0–4)"), (5, "Länder (Zoomstufe 0–5)"), (6, "Regionen (Zoomstufe 0–6)")]
    KB = {"BlueMarble": 22, "CityLights": 7}      # grobe Größe je Kachel in KB

    def __init__(self, karte):
        super().__init__(karte)
        self.karte = karte
        self.setWindowTitle("Karte herunterladen")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Die NASA-Karten werden auf deinem PC gespeichert und funktionieren danach\n"
                             "auch ohne Internet. Schon vorhandene Teile werden übersprungen.\n"
                             "OpenStreetMap erlaubt das Herunterladen ganzer Karten nicht; dort wird nur\n"
                             "gespeichert, was du dir angesehen hast."))
        self.ebenen = ["BlueMarble", "CityLights"]
        self.knoepfe = []
        for i, (z, text) in enumerate(self.STUFEN):
            n = K.kacheln_bis(z)
            mb = n * sum(self.KB[e] for e in self.ebenen) / 1024
            rb = QRadioButton("%s – %d Bilder je Ebene, ca. %d MB" % (text, n, round(mb)))
            rb.setChecked(i == 1)
            self.knoepfe.append((z, rb))
            lay.addWidget(rb)
        lay.addWidget(QLabel("Geladen werden Satellit (Blue Marble) und Stadtlichter für „Tag & Nacht“."))
        self.stand = QLabel("")
        self.stand.setStyleSheet("QLabel{color:#64748b}")
        lay.addWidget(self.stand)
        for _, rb in self.knoepfe:
            rb.toggled.connect(self._stand_zeigen)
        self.balken = QProgressBar()
        self.balken.hide()
        lay.addWidget(self.balken)
        self.status = QLabel("")
        lay.addWidget(self.status)
        self.bb = QDialogButtonBox()
        self.start = self.bb.addButton("Herunterladen", QDialogButtonBox.AcceptRole)
        self.zeigen = self.bb.addButton("„Tag & Nacht“ anzeigen", QDialogButtonBox.ActionRole)
        self.zeigen.setToolTip("Die Karte auf „Tag & Nacht (NASA)“ umstellen")
        self.zeigen.hide()
        self.zu = self.bb.addButton("Schließen", QDialogButtonBox.RejectRole)
        self.start.clicked.connect(self._start)
        self.zeigen.clicked.connect(self._nasa_zeigen)
        self.zu.clicked.connect(self.reject)
        lay.addWidget(self.bb)
        karte.speicher.fortschritt.connect(self._fortschritt)
        if karte.speicher.dl_aktiv:
            self._laeuft()
        self._stand_zeigen()

    def _stand_zeigen(self, *_):
        z = self._zmax()
        n = self.karte.speicher.vorhanden(self.ebenen, z)
        gesamt = K.kacheln_bis(z) * len(self.ebenen)
        if n >= gesamt:
            self.stand.setText("Diese Stufe ist schon komplett auf dem PC gespeichert.")
        elif n:
            self.stand.setText("Schon gespeichert: %d von %d Bildern." % (n, gesamt))
        else:
            self.stand.setText("Noch nichts gespeichert.")

    def _nasa_zeigen(self):
        a = self.karte.auswahl
        a.setCurrentIndex(max(0, a.findData("night")))
        self.zeigen.hide()

    def _zmax(self):
        return next(z for z, rb in self.knoepfe if rb.isChecked())

    def _laeuft(self):
        self.start.setText("Abbrechen")
        self.balken.show()
        for _, rb in self.knoepfe:
            rb.setEnabled(False)

    def _start(self):
        sp = self.karte.speicher
        if sp.dl_aktiv:
            sp.abbrechen()
            self.status.setText("Wird abgebrochen …")
            return
        z = self._zmax()
        self.balken.setMaximum(K.kacheln_bis(z) * len(self.ebenen))
        self.balken.setValue(0)
        self._laeuft()
        self.status.setText("Lade …")
        sp.herunterladen(self.ebenen, z)

    def _fortschritt(self, fertig, gesamt, fehl):
        self.balken.setMaximum(gesamt)
        if fertig < 0 or fertig >= gesamt:
            self.start.setText("Herunterladen")
            for _, rb in self.knoepfe:
                rb.setEnabled(True)
            if fertig < 0:
                self.status.setText("Abgebrochen. Was schon geladen ist, bleibt gespeichert.")
            elif fehl:
                self.status.setText("Fertig, %d Teile konnten nicht geladen werden (später nochmal versuchen)." % fehl)
            else:
                self.status.setText("Fertig. Die Karte funktioniert jetzt auch ohne Internet.")
            self.balken.setValue(gesamt if fertig >= 0 else self.balken.value())
            self._stand_zeigen()
            if fertig >= 0 and self.karte.stil not in ("night", "nasa"):
                self.status.setText(self.status.text() + "\nZu sehen ist sie unter Karte: „Tag & Nacht“ oder „Satellit“.")
                self.zeigen.show()
            self.karte.ebene_neu()
            return
        self.balken.setValue(fertig)
        self.status.setText("%d von %d geladen%s" % (fertig, gesamt, ", %d Fehler" % fehl if fehl else ""))

    def done(self, r):
        try:
            self.karte.speicher.fortschritt.disconnect(self._fortschritt)
        except TypeError:
            pass
        super().done(r)


# ---------------------------------------------------------------------------
# Reiter „Karte“
# ---------------------------------------------------------------------------
class Karte(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        self.scene = QGraphicsScene(-W, 0, 3 * W, W)
        self.view = Ansicht(self)
        self.speicher = K.Kachelspeicher(app.my_call)
        self.speicher.geladen.connect(self._kachel_da)
        self.stationen = {}       # call -> dict
        self.items = {}
        self._dxe_calls = set()   # gezeichnete DX-Expeditionen (für den pulsierenden Ring)
        self.flag_pm = {}
        self.land_items = []
        gueltig = [s[0] for s in K.STILE] + ["beam"]
        # ab Werk die eingebaute Karte (geht ohne Internet); die frühere Erdkugel gibt es nicht mehr
        if m.get("KarteStil") == "azimutal":
            m["KarteStil"] = "beam"                  # hieß in 1.3.71–1.3.75 „Azimutal (Beam)“
        self.stil = m.get("KarteStil") if m.get("KarteStil") in gueltig else "builtin"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        leiste = QHBoxLayout()
        leiste.setContentsMargins(4, 2, 4, 0)
        self.auswahl = QComboBox()
        for key, name, _, _ in K.STILE[:3]:
            self.auswahl.addItem(name, key)
        self.auswahl.addItem("Beam (Richtung und Keule)", "beam")
        self.auswahl.addItem(K.STILE[3][1], "builtin")
        self.auswahl.setCurrentIndex(max(0, self.auswahl.findData(self.stil)))
        self.auswahl.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        self.cbGray = QCheckBox("Graulinie")
        self.cbGray.setChecked(m.get("KarteGrau", True))
        self.cbNamen = QCheckBox("Rufzeichen")
        self.cbNamen.setChecked(m.get("KarteNamen", True))
        self.cbZeiten = QCheckBox("Zeiten")
        self.cbZeiten.setToolTip("Am Schild zeigen, wann die Station zuletzt gehört wurde (jetzt, 3 Min. …)")
        self.cbZeiten.setChecked(m.get("KarteZeiten", True))
        self.cbWer = QCheckBox("PSK Reporter")
        self.cbWer.setToolTip("Zeigt von PSK Reporter, wo dein Rufzeichen gehört wurde (hellblau, mit SNR).\n"
                              "Abfrage höchstens alle 5 Minuten, wie es PSK Reporter wünscht.")
        self.cbWer.setChecked(bool(m.get("WerHoert", False)))
        self.cbNurHoerer = QCheckBox("nur wer mich hört")
        self.cbNurHoerer.setToolTip("Nur die Stationen zeigen, die dich laut PSK Reporter gehört haben (hellblau, mit SNR) –\n"
                                    "wie die Karte auf pskreporter.info. Alle anderen Stationen sind dann ausgeblendet.\n"
                                    "Schaltet „PSK Reporter“ mit ein; „nur CQ“ geht dabei aus.")
        self.cbNurHoerer.setChecked(bool(m.get("KarteNurHoerer", False)) and self.cbWer.isChecked())
        self.empfaenger = {}
        self.empf_items = []
        self.cbWellen = QCheckBox("Funkwellen")
        self.cbWellen.setToolTip("Animierte Funkwellen: von jeder Station läuft ein Lichtpuls über den Großkreis zu dir")
        self.cbWellen.setChecked(bool(m.get("Funkwellen", False)))
        self.cbFunkwetter = QCheckBox("Funkwetter")
        self.cbFunkwetter.setToolTip("Unten links auf der Karte das Funkwetter von N0NBH (hamqsl.com):\n"
                                     "Sonnenflux, Sonnenflecken, A- und K-Index, Bandbedingungen Tag/Nacht.\n"
                                     "Wird alle 30 Minuten neu geholt.")
        self.cbFunkwetter.setChecked(bool(m.get("KarteFunkwetter", True)))
        self.pskNeu = QPushButton("Aktualisieren")
        self.pskNeu.setToolTip("PSK Reporter jetzt abfragen.\nPSK Reporter bittet, höchstens alle 5 Minuten zu fragen –\n"
                               "bis dahin zeigt der Knopf die Wartezeit.")
        self.pskNeu.clicked.connect(self._psk_jetzt)
        self.pskNeu.setFixedWidth(self.pskNeu.fontMetrics().horizontalAdvance("Aktualisieren (4:59)") + 24)
        self._gearbeitet_knopf(m)
        self.cbNurCQ = QCheckBox("nur CQ")
        self.cbNurCQ.setToolTip("Nur Stationen zeigen, die gerade CQ rufen (grüner Ring, „CQ“ im Schild).\n"
                                "Ein CQ verschwindet nach 3 Minuten und sobald die Station mit jemandem in Kontakt ist.\n"
                                "Sichtbar bleiben außerdem DX-Expeditionen und wer dich gerade ruft.\n"
                                "PSK-Reporter-Empfänger und Stationen nach fertigem QSO sind dann ausgeblendet.\n"
                                "Ohne Haken: Stationen im QSO sind blass und zeigen „↔ Gegenstation“.")
        self.cbNurCQ.setChecked(bool(m.get("KarteNurCQ", False)))
        self.cbNurBand = QCheckBox("nur akt. Band")
        self.cbNurBand.setToolTip("Nur Stationen auf dem aktuellen Band zeigen")
        self.cbNurBand.setChecked(m.get("KarteBand", True))
        self.alter = QComboBox()
        for mi in ALTER_MINUTEN:
            self.alter.addItem(alter_name(mi), mi)
        self.alter.setCurrentIndex(max(0, self.alter.findData(int(m.get("KarteAlter", 15)))))
        self.dl = QPushButton("Herunterladen")
        self.dl.setToolTip("NASA-Karten für „Tag & Nacht“ und „Satellit“ auf dem PC speichern,\n"
                           "damit sie auch ohne Internet funktionieren")
        self.dl.clicked.connect(lambda: DownloadDialog(self).exec_())
        self.bild = QPushButton("Als Bild")
        self.bild.setToolTip("Die Karte, so wie sie gerade zu sehen ist, als PNG-Bild speichern")
        self.bild.clicked.connect(self.bild_speichern)
        self.alle = QPushButton("Alle zeigen")
        self.alle.setToolTip("So zoomen, dass alle gezeigten Stationen und dein Standort zu sehen sind")
        self.alle.clicked.connect(self.alle_zeigen)
        self.welt = QPushButton("Welt")
        self.welt.clicked.connect(self.ganze_welt)
        self.reset = QPushButton("Reset")
        self.reset.setToolTip("Karte zurücksetzen: alle gehörten Stationen von der Karte nehmen,\n"
                              "Info-Fenster und Linien schließen, Ansicht auf die Welt stellen")
        self.reset.setStyleSheet("QPushButton{background:#dc2626; color:#ffffff; font-weight:bold}"
                                 "QPushButton:hover{background:#ef4444}")
        self.reset.clicked.connect(self.zuruecksetzen)
        self.info = QLabel("")
        self.alter.setToolTip("Stationen zeigen, die in dieser Zeit gehört wurden")
        # EINE Zeile: Selten Gebrauchtes steckt in den Menüs „Anzeige ▾“ und „⋯“
        from PyQt5.QtWidgets import QWidgetAction

        def menue_knopf(text, tipp):
            k = QToolButton()
            k.setText(text)
            k.setToolTip(tipp)
            k.setPopupMode(QToolButton.InstantPopup)
            k.setMenu(QMenu(k))
            return k
        self.anzeige = menue_knopf("Anzeige", "Was auf der Karte gezeigt wird: Rufzeichen, Zeiten, Graulinie, Band, Funkwellen")
        # Menü mit Häkchen, die mit den Kästchen in der Leiste gekoppelt sind (für schmale Fenster)
        for cb in (self.cbNamen, self.cbZeiten, self.cbGray, self.cbNurBand, self.cbWellen, self.cbFunkwetter):
            act = self.anzeige.menu().addAction(cb.text())
            act.setCheckable(True)
            act.setChecked(cb.isChecked())
            act.toggled.connect(cb.setChecked)
            cb.toggled.connect(lambda an, a=act: a.setChecked(an) if a.isChecked() != an else None)
        self.mehr = menue_knopf("⋯", "Karte als Bild speichern, Karten für die Nutzung ohne Internet herunterladen")
        self.mehr.menu().addAction("Als Bild speichern …", self.bild_speichern)
        self.mehr.menu().addAction("Karten herunterladen (ohne Internet) …", lambda: DownloadDialog(self).exec_())
        # Karte groß: in ein eigenes Fenster (maximierbar, F11 = Vollbild) und wieder zurück
        self.gross = QPushButton("⛶")
        self.gross.setCheckable(True)
        self.gross.setToolTip("Karte im eigenen, großen Fenster (maximieren, F11 = Vollbild).\n"
                              "Nochmal klicken oder Fenster schließen: zurück in den Reiter.")
        self.gross.toggled.connect(lambda an: self.app.karte_fenster(an))
        self.pskNeu.setFixedWidth(self.pskNeu.fontMetrics().horizontalAdvance("↻ 4:59") + 22)
        self.pskNeu.setToolTip("PSK Reporter jetzt abfragen.\nPSK Reporter bittet, höchstens alle 5 Minuten zu fragen –\n"
                               "bis dahin zeigt der Knopf die Wartezeit.")
        self.cbWer.setText("PSK Reporter")
        self.alle.setText("Alle zeigen")
        self.auswahl.setToolTip("Kartenart")
        self.alter.setToolTip("Stationen zeigen, die in dieser Zeit gehört wurden")
        self.dl.setText("Karten laden")
        from PyQt5.QtWidgets import QSizePolicy, QFrame

        def trenner():
            t = QFrame()
            t.setFrameShape(QFrame.VLine)
            t.setStyleSheet("QFrame{color:#94a3b8}")
            t.setFixedWidth(9)
            return t

        def text(t):
            l = QLabel(t)
            l.setStyleSheet("QLabel{color:#64748b; padding-left:2px}")
            return l
        # Leiste mit Platz: alles direkt sichtbar, in Gruppen. Ist das Fenster zu schmal, wandern die
        # Anzeige-Häkchen und „Als Bild / Karten laden“ wieder in die Menüs „Anzeige ▾“ und „⋯“.
        self._lab_karte, self._lab_alter = text("Karte:"), text("Alter:")
        self._breit = [self._lab_karte, self.cbNurBand, self._lab_alter, self.cbNamen, self.cbZeiten, self.cbGray,
                       self.cbWellen, self.cbFunkwetter, self.bild, self.dl]
        self._schmal = [self.anzeige, self.mehr]
        self._trenner = [trenner() for _ in range(4)]
        reihe = [self._lab_karte, self.auswahl, self._trenner[0],
                 self.cbNurCQ, self.cbNurBand, self._lab_alter, self.alter, self._trenner[1],
                 self.cbNamen, self.cbZeiten, self.cbGray, self.cbWellen, self.cbFunkwetter, self.anzeige, self._trenner[2],
                 self.cbWer, self.cbNurHoerer, self.pskNeu, self._trenner[3], self.gearb, None,
                 self.alle, self.welt, self.bild, self.dl, self.mehr, self.reset, self.gross]
        for w in reihe:
            if w is None:
                leiste.addStretch(1)
                continue
            w.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            if isinstance(w, QPushButton) and w is not self.pskNeu:
                w.setFixedWidth(w.fontMetrics().horizontalAdvance(w.text()) + 26)
            leiste.addWidget(w)
        self.gearb.setMinimumWidth(self.gearb.fontMetrics().horizontalAdvance("Gearbeitet 888") + 34)
        self._leiste = leiste
        self._kompakt = None
        lay.addLayout(leiste)
        # Anzahl Stationen oben rechts auf der Karte statt in der Leiste
        self.info.setParent(self.view)
        self.info.setStyleSheet("QLabel{background:rgba(255,255,255,200); color:#111; border-radius:4px; padding:1px 6px}")
        self.info.setAttribute(Qt.WA_TransparentForMouseEvents)
        # Funkwetter (N0NBH) unten links auf der Karte, mit Häkchen „Funkwetter“ ein und aus
        import dxm_funkwetter
        self.funkwetter = dxm_funkwetter.Funkwetter(self, self.cbFunkwetter.isChecked())
        self.cbFunkwetter.toggled.connect(self._funkwetter_umschalten)
        QTimer.singleShot(0, self._leiste_anpassen)
        self.stapel = QStackedWidget()
        self.stapel.addWidget(self.view)
        lay.addWidget(self.stapel, 1)
        # Leiste oben links: gehörte DX-Expeditionen, Klick auf das Rufzeichen springt hin
        self.dxe_leiste = QLabel(self.stapel)
        self.dxe_leiste.setTextFormat(Qt.RichText)
        self.dxe_leiste.setStyleSheet("QLabel{background:rgba(17,24,39,235); color:#fde047; border:2px solid #facc15;"
                                      "border-radius:6px; padding:3px 8px; font-weight:bold}")
        self.dxe_leiste.setToolTip("Klick auf das Rufzeichen: Karte dorthin und Info-Fenster öffnen")
        self.dxe_leiste.setCursor(Qt.PointingHandCursor)
        self.dxe_leiste.linkActivated.connect(self._dxe_anspringen)
        self.dxe_leiste.hide()
        self.zplus = QPushButton("+", self.view)
        self.zminus = QPushButton("−", self.view)
        for i, (b, f) in enumerate(((self.zplus, 1.25), (self.zminus, 0.8))):
            b.setFixedSize(26, 26)
            b.setFont(QFont("Segoe UI", 12, QFont.Bold))
            b.setStyleSheet("QPushButton{background:#ffffff;color:#222;border:1px solid #888;border-radius:3px}"
                            "QPushButton:hover{background:#f0f0f0}")
            b.move(10, 10 + i * 27)
            b.clicked.connect(lambda _=False, f=f: self.zoom_schritt(f))
        for cb in (self.cbGray, self.cbNamen, self.cbNurBand, self.cbZeiten, self.cbNurCQ):
            cb.toggled.connect(self._optionen)
        self.alter.currentIndexChanged.connect(self._optionen)
        from dxm_werhoert import WerHoert
        self.wer = WerHoert(self.app)
        self.wer.daten.connect(self._wer_daten)
        self.cbWer.toggled.connect(self._wer_umschalten)
        self.cbNurHoerer.toggled.connect(self._nur_hoerer_umschalten)
        self.cbNurCQ.toggled.connect(lambda an: an and self.cbNurHoerer.setChecked(False))
        self._psk_uhr = QTimer(self)
        self._psk_uhr.timeout.connect(self._psk_knopf)
        self._psk_uhr.start(1000)
        self._psk_knopf()
        if self.cbWer.isChecked():
            QTimer.singleShot(3000, lambda: self.wer.an(True))
        self.auswahl.currentIndexChanged.connect(self._stil_gewaehlt)
        from dxm_popup import StationPopup
        self.popup = StationPopup(self)
        self._land()
        self.kacheln = KachelEbene(self)
        self.scene.addItem(self.kacheln)
        from dxm_wellen import WellenEbene
        self.wellen = WellenEbene(self, W, KOPIEN, xy)
        self.scene.addItem(self.wellen)
        self.wellen_uhr = QTimer(self)
        self.wellen_uhr.timeout.connect(self._wellen_takt)
        self.cbWellen.toggled.connect(self._wellen_umschalten)
        self._wellen_umschalten(self.cbWellen.isChecked())
        self.dxe_uhr = QTimer(self)                 # pulsierender Ring um DX-Expeditionen (10 Bilder je Sekunde)
        self.dxe_uhr.timeout.connect(self._dxe_takt)
        self.dxe_uhr.start(100)
        from dxm_gearbeitet import GearbeitetEbene
        self.gearb_ebene = GearbeitetEbene(self, W, KOPIEN, xy)
        self.scene.addItem(self.gearb_ebene)
        self._gearb_stand = None
        self.ich = None
        self._ich()
        self._stil_anwenden()
        QTimer.singleShot(500, lambda: self.gearbeitet_neu(True))
        self.t = QTimer(self)
        self.t.timeout.connect(self._minute)
        self.t.start(60000)
        QTimer.singleShot(50, self.ganze_welt)

    # ---------- Kartenart ----------
    def ebene(self):
        return {"night": "BlueMarble", "nasa": "BlueMarble", "osm": "OSM"}.get(self.stil)

    def _stil_gewaehlt(self, *_):
        self.stil = self.auswahl.currentData()
        self.app.E.m["KarteStil"] = self.stil
        if self.stil == "night" and not self.cbGray.isChecked():
            self.cbGray.setChecked(True)          # Tag & Nacht braucht die Graulinie
        self._stil_anwenden()

    def _stil_anwenden(self):
        if hasattr(self, "popup"):
            self.popup.schliessen()
        if self.stil == "beam":
            a = self._beam_widget()
            if a is None:                        # beim Start gibt es den Reiter „Beam“ noch nicht
                self.stapel.setCurrentIndex(0)
                QTimer.singleShot(0, self._stil_anwenden)
            else:
                self.stapel.setCurrentWidget(a)
        else:
            self.stapel.setCurrentIndex(0)
        self.ebene_neu()

    def _beam_widget(self):
        """Kartenart „Beam“: dieselbe Karte wie im Reiter „Beam“ (Beam-Richtung per Klick)."""
        if getattr(self, "beam_ansicht", None) is None:
            reiter = getattr(self.app, "beam", None)
            if reiter is None:
                return None
            from dxm_beam import BeamAnsicht
            self.beam_ansicht = BeamAnsicht(reiter, ueberschrift=True)
            self.stapel.addWidget(self.beam_ansicht)
        return self.beam_ansicht

    def ebene_neu(self):
        self.kacheln.nacht.clear()
        self.kacheln.licht.clear()
        self.kacheln.update()
        self.view.viewport().update()

    def _kachel_da(self, key):
        if key.startswith("CityLights"):
            self.kacheln.licht.clear()
        self.kacheln.update()

    def _minute(self):
        self.kacheln.neue_zeit()
        self.aktualisieren()

    def bild_speichern(self):
        bild = self.beam_ansicht.grab() if self.stil == "beam" and getattr(self, "beam_ansicht", None) is not None else self.view.grab()
        desktop = os.path.join(os.path.expanduser("~"), "Desktop")
        vorschlag = os.path.join(desktop if os.path.isdir(desktop) else os.path.expanduser("~"),
                                 "DX-Karte_%s.png" % time.strftime("%Y-%m-%d_%H%M"))
        ziel, _ = QFileDialog.getSaveFileName(self, "Karte als Bild speichern", vorschlag, "PNG-Bild (*.png)")
        if ziel:
            if bild.save(ziel, "PNG"):
                self.app.status("Karte gespeichert: %s" % ziel)
            else:
                QMessageBox.warning(self, "Karte", "Das Bild konnte nicht gespeichert werden.")

    def neu_zeichnen(self):
        for it in self.land_items:
            self.scene.removeItem(it)
        self.land_items = []
        self._land()
        self.ebene_neu()
        self.aktualisieren()

    # ---------- eingebaute Karte (liegt immer unter den Kacheln) ----------
    def _land(self):
        dark = bool(self.app.E.m.get("Dunkel"))
        import dxm_farben as F
        self.scene.setBackgroundBrush(QColor(F.d("meer") if dark else "#a9c8ea"))
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "world110.json")
        path = QPainterPath()
        try:
            d = json.load(open(p, encoding="utf-8"))
            for f in d["features"]:
                g = f["geometry"]
                polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
                for poly in polys:
                    for ring in poly[:1]:
                        # Länder über die Datumsgrenze (Russland, Fidschi, Antarktis): Länge durchgehend
                        # weiterzählen statt von +180 auf -180 zu springen – sonst entstehen Querstreifen
                        pkt, vor, plus = [], None, 0.0
                        for lon, lat in ring:
                            if vor is not None and abs(lon - vor) > 180:
                                plus += -360.0 if lon > vor else 360.0
                            vor = lon
                            q = xy(lat, 0)
                            pkt.append(QPointF((lon + plus + 180) / 360 * W, q.y()))
                        path.addPolygon(QPolygonF(pkt))
                        path.closeSubpath()
        except Exception:
            pass
        self.land_pfad = path
        self.land_items = []
        pen = QPen(QColor(255, 255, 255, 40) if dark else QColor(0, 0, 0, 30), 0)
        for off in KOPIEN:
            meer = self.scene.addRect(QRectF(off, 0, W, W), QPen(Qt.NoPen), QColor(F.d("meer") if dark else "#a9c8ea"))
            meer.setZValue(0)
            land = QGraphicsPathItem(path)
            land.setBrush(QColor(F.d("land") if dark else "#f4f1e8"))
            land.setPen(QPen(QColor(F.d("land_rand") if dark else "#9a9a8a"), 0))
            land.setZValue(1)
            land.setPos(off, 0)
            self.scene.addItem(land)
            self.land_items += [meer, land]
            for lon in range(-180, 181, 30):
                x = xy(0, lon).x() + off
                it = self.scene.addLine(x, 0, x, W, pen)
                it.setZValue(2)
                self.land_items.append(it)
            for lat in range(-60, 61, 30):
                y = xy(lat, 0).y()
                it = self.scene.addLine(off, y, off + W, y, pen)
                it.setZValue(2)
                self.land_items.append(it)

    def _ich(self):
        g = dxm_cty.grid_to_ll(self.app.my_grid)
        if not g:
            return
        for it in self.ich or []:
            self.scene.removeItem(it)
        self.ich = []
        for off in KOPIEN:
            it = EigenItem(self.app.my_call or "QTH")
            it.setPos(xy(*g) + QPointF(off, 0))
            it.setToolTip("%s  %s" % (self.app.my_call, self.app.my_grid))
            self.scene.addItem(it)
            self.ich.append(it)

    def _hell_schrift(self):
        return self.stil in ("night", "nasa") or bool(self.app.E.m.get("Dunkel"))

    def _optionen(self, *_):
        m = self.app.E.m
        m["KarteGrau"], m["KarteNamen"], m["KarteBand"] = self.cbGray.isChecked(), self.cbNamen.isChecked(), self.cbNurBand.isChecked()
        m["KarteNurCQ"] = self.cbNurCQ.isChecked()
        m["KarteZeiten"] = self.cbZeiten.isChecked()
        m["KarteAlter"] = self.alter.currentData()
        self.kacheln.update()
        self.aktualisieren()

    def zuruecksetzen(self):
        """Reset: Stationen weg (auch nach einem Neustart), Popup/Linie zu, Welt-Ansicht."""
        self.stationen = {}
        self.empfaenger = {}
        self.popup.schliessen()
        self.linie_weg()
        self.app.E.m["KarteReset"] = time.time()            # Älteres nach Neustart nicht wieder auf die Karte
        self.app.E.speichern()
        self.aktualisieren()
        self.ganze_welt()
        self.app.status("Karte zurückgesetzt", 4000)

    def ganze_welt(self):
        if self.stil == "beam" and getattr(self, "beam_ansicht", None) is not None:
            self.beam_ansicht.welt()
            return
        self.view.resetTransform()
        vb = max(1, self.view.viewport().width())
        vh = max(1, self.view.viewport().height())
        f = vb / W
        oben, unten = xy(78, 0).y(), xy(-58, 0).y()
        f = max(f, 0.0) if (unten - oben) * f > vh else vh / (unten - oben)   # ganze Breite, sonst ganze Höhe
        self.view.scale(f, f)
        self.view.centerOn(QPointF(W / 2, xy(28, 0).y()))
        self._gezoomt = False

    def _info_platz(self):
        vp = self.view.viewport()
        self.info.move(max(0, vp.width() - self.info.width() - 8), 8)
        self.info.raise_()
        self._dxe_leiste_platz()
        if getattr(self, "funkwetter", None) is not None:
            self.funkwetter.platz()

    def _funkwetter_umschalten(self, an):
        self.app.E.m["KarteFunkwetter"] = bool(an)
        self.funkwetter.setzen(an)

    # ---------- DX-Expeditionen: Leiste oben links und pulsierender Ring ----------
    def _dxe_leiste_neu(self):
        import html
        if not hasattr(self, "dxe_leiste"):
            return
        liste = sorted((s for s in self.sichtbar() if self.ist_dxe(s)), key=lambda s: -s["t"])
        if not liste:
            self.dxe_leiste.hide()
            return
        en = self.app.lang != "de"
        teile = []
        for s in liste[:4]:
            land = self.app.cty.name(s["lk"]["e"], self.app.lang) if s["lk"] else ""
            rest = " · ".join(x for x in (land, s["band"], alter_text(s["t"])) if x)
            teile.append("<a href='%s' style='color:#fde047; text-decoration:none'>%s</a>"
                         "<span style='color:#e5e7eb; font-weight:normal'> %s</span>"
                         % (html.escape(s["call"], True), html.escape(s["call"]), html.escape(rest)))
        mehr = "<span style='color:#e5e7eb'> &nbsp;+%d</span>" % (len(liste) - 4) if len(liste) > 4 else ""
        kopf = "★ DX expedition:" if en else "★ DX-Expedition:"
        self.dxe_leiste.setText("<span style='color:#facc15'>%s</span>&nbsp; " % kopf
                                + " &nbsp;<span style='color:#6b7280'>|</span>&nbsp; ".join(teile) + mehr)
        self.dxe_leiste.adjustSize()
        self._dxe_leiste_platz()
        self.dxe_leiste.show()
        self.dxe_leiste.raise_()

    def _dxe_leiste_platz(self):
        if not hasattr(self, "dxe_leiste"):
            return
        x = 44                                    # neben den Knöpfen + und −
        y = 8
        if self.info.isVisible() and x + self.dxe_leiste.width() > self.info.x() - 8:
            y = 8 + self.info.height() + 6        # Fenster schmal: unter die Zeile mit der Anzahl
        self.dxe_leiste.move(x, y)

    def _dxe_anspringen(self, call):
        s = self.stationen.get(call)
        pos = self.pos(s) if s else None
        if not pos:
            return
        if self.stil == "beam":
            return
        mitte = self.view.mapToScene(self.view.viewport().rect().center()).x()
        ziel = min((xy(*pos) + QPointF(off, 0) for off in KOPIEN), key=lambda q: abs(q.x() - mitte))
        self.view.centerOn(ziel)
        self._gezoomt = True
        punkt = self.view.viewport().mapTo(self, self.view.mapFromScene(ziel))
        self.popup.zeigen(call, punkt, False)

    def _dxe_takt(self):
        if not self._dxe_calls or not self.isVisible() or not self.app.E.m.get("DXEPuls", True):
            return
        for c in self._dxe_calls:
            for it in self.items.get(c, []):
                it.update()

    def _leiste_anpassen(self):
        """Breites Fenster: alle Häkchen und Knöpfe direkt in der Leiste. Schmal: in die Menüs."""
        if not hasattr(self, "_breit"):
            return
        def b(w):
            return min(w.sizeHint().width(), w.maximumWidth()) + 6
        noetig = sum(b(w) for w in self._breit) + 40
        rest = sum(b(w) for w in (self.auswahl, self.cbNurCQ, self.alter, self.cbWer, self.cbNurHoerer, self.pskNeu,
                                                       self.gearb, self.alle, self.welt, self.reset, self.gross)) + 4 * 15 + 20
        kompakt = self.width() < noetig + rest
        if kompakt == self._kompakt:
            return
        self._kompakt = kompakt
        for w in self._breit:
            w.setVisible(not kompakt)
        for w in self._schmal:
            w.setVisible(kompakt)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._leiste_anpassen)
        QTimer.singleShot(0, self._info_platz)
        if not getattr(self, "_gezoomt", False):
            QTimer.singleShot(0, self.ganze_welt)

    def zoom_schritt(self, f):
        if self.stil == "beam" and getattr(self, "beam_ansicht", None) is not None:
            self.beam_ansicht.zoom_faktor(f)
            return
        self.view.setTransformationAnchor(QGraphicsView.AnchorViewCenter)
        if self.view.zoom_auf(f):
            self._gezoomt = True
        self.view.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)

    def alle_zeigen(self):
        pkte = [self.pos(s) for s in self.sichtbar()]
        g = dxm_cty.grid_to_ll(self.app.my_grid)
        if g:
            pkte.append(g)
        if not pkte:
            self.ganze_welt()
            return
        if self.stil == "beam":
            self.ganze_welt()
            return
        pts = [xy(*p) for p in pkte]
        r = QRectF(min(p.x() for p in pts), min(p.y() for p in pts), 0, 0)
        r.setRight(max(p.x() for p in pts))
        r.setBottom(max(p.y() for p in pts))
        rand = max(r.width(), r.height(), 40) * 0.15
        r.adjust(-rand, -rand * 2, rand * 3, rand)        # rechts Platz für die Schilder
        self.view.resetTransform()
        self.view.fitInView(r, Qt.KeepAspectRatio)
        self.view.zoom_auf(1.0)                     # nie so weit heraus, dass sich die Welt wiederholt
        self._gezoomt = True

    def ist_dxe(self, s):
        """Station ist eine eingetragene DX-Expedition (Liste in „Gesucht & Alarm“) und Hervorhebung ist an."""
        if s.get("empf") or not self.app.E.m.get("DXEFarbe", True):
            return False
        return bool(self.app.dx_expedition(s["call"]))

    def kategorie(self, s):
        if s.get("empf"):
            return "empf"
        my = self.app.my_call
        if s.get("rief_mich") and time.time() - s["rief_mich"] <= float(self.app.E.m.get("AnruferMinuten", 60) or 0) * 60:
            return "me"
        if my and my in s["msg"].replace("<", " ").replace(">", " ").split():
            return "me"
        if self.app.E.m.get("DXEFarbe", True) and self.app.dx_expedition(s["call"]):
            return "dxe"
        dx = self.app.dxCallEntry.text().strip().upper()
        if dx and s["call"] == dx or self.app.call_gesucht(s["call"]):
            return "call"
        if self.app.land_gesucht(s["call"]):
            return "land"
        if s["lk"]:
            wb = self.app.logbook.match(s["call"], "", "", s["lk"], None)
            if not wb.get("country", True):
                return "land"
        return "cq" if s["cq"] else "other"

    def dx_setzen(self, call, grid):
        self.app.dxCallEntry.setText(call)
        self.app.dxGridEntry.setText(grid)
        self.app.genStdMsgs()

    # ---------- Stationen ----------
    def _flag(self, code):
        if code not in self.flag_pm:
            pm = QPixmap()
            data = dxm_cty.flag_bytes(code)
            if data:
                pm.loadFromData(data, "PNG")
            self.flag_pm[code] = pm.scaledToHeight(12, Qt.SmoothTransformation) if not pm.isNull() else None
        return self.flag_pm[code]

    def station(self, d, band):
        from widgets.displaytext import de_call_and_grid, GRID_RE
        w = d["msg"].replace("<", " ").replace(">", " ").split()
        if len(w) >= 3 and w[0] not in ("CQ", "QRZ", "DE") and (re.match(r"^R?[+-]\d\d$", w[2]) or w[2] in ("RRR", "RR73", "73")):
            ziel = self.stationen.get(w[0])     # Rapport/RR73/73 an diese Station: sie ist mit jemandem in Kontakt
            if ziel is not None:
                ziel["besetzt"] = max(ziel.get("besetzt", 0), d["ts"] / 1000)
        call, grid = de_call_and_grid(d["msg"])
        if not call or call == self.app.my_call or "." in call:
            return
        grid = grid if GRID_RE.match(grid or "") else ""
        alt = self.stationen.get(call, {})
        lk = self.app.cty.lookup(call)
        grid_falsch = alt.get("grid_falsch", "")
        w0 = d["msg"].replace("<", " ").replace(">", " ").split()
        if self.app.my_call and w0 and w0[0] == self.app.my_call and dxm_cty.phantom_anrufer(self.app.cty, call, grid):
            return                               # „ruft mich“ mit Locator weit neben dem Land: Falschdekodierung
        if grid and lk and self.app.E.m.get("LocatorPruefen", True) and dxm_cty.locator_falsch(self.app.cty, call, grid):
            grid_falsch, grid = grid, ""         # z. B. JS0WLL mit HL00 (Atlantik): nicht dorthin setzen, sondern Landesmitte
        if not lk:
            # Rufzeichen gehört zu keinem Land (z. B. „2L1NPF“ mit LA04 am Südpol): fast immer eine
            # Falschdekodierung – oft mit dem eigenen Rufzeichen vorne, weil der Decoder es vorgibt. Nicht zeigen.
            return
        t = d["ts"] / 1000
        my = self.app.my_call
        rief = t if my and my in d["msg"].replace("<", " ").replace(">", " ").split() else alt.get("rief_mich", 0)
        neu_periode = t - alt.get("t", 0) > 5          # „gehört“ einmal je Durchgang zählen
        self.stationen[call] = {"call": call, "grid": grid or alt.get("grid", ""), "snr": d["snr"], "df": d["df"], "band": band,
                                "t": t, "msg": d["msg"], "lk": lk, "cq": d["msg"].startswith(("CQ ", "QRZ ")),
                                "dt": d.get("dt"), "mode": d.get("mode", "FT8"), "dial": d.get("dial") or self.app.dial,
                                "erst": alt.get("erst", t), "n": alt.get("n", 0) + (1 if neu_periode else 0), "rief_mich": rief,
                                "grid_falsch": "" if grid else grid_falsch}
        if self.app.mainTabs.currentIndex() == 1:
            self._zeichnen(call)
            if call in self._dxe_calls or self.dxe_leiste.isVisible():
                self._dxe_leiste_neu()

    def markiere(self, call):
        pass

    def pos(self, s):
        g = dxm_cty.grid_to_ll(s["grid"])
        if g:
            return g
        e = s["lk"]["e"] if s["lk"] else None
        return (e["lat"], e["lon"]) if e else None

    def _zu_alt(self, s):
        """Älter als „Alter“? Wer MICH gerufen hat, bleibt mindestens 60 Minuten (Einstellung AnruferMinuten)
        auf der Karte – auch bei „letzte 3/15 Min.“ –, damit kein Anrufer übersehen wird."""
        jetzt = time.time()
        if jetzt - s["t"] <= self.alter.currentData() * 60:
            return False
        halten = float(self.app.E.m.get("AnruferMinuten", 60) or 0) * 60
        return not (s.get("rief_mich") and jetzt - s["rief_mich"] <= halten)

    def sichtbar(self):
        """Stationen, die gerade gezeigt werden (für Karte und Azimutalkarte)."""
        band = self._band()
        if self.cbNurHoerer.isChecked() and self.cbWer.isChecked():      # „nur wer mich hört“
            return [s for s in self._empf_sichtbar() if s["call"] not in self.app.E.m.get("Ignorieren", [])]
        return [s for s in list(self.stationen.values()) + self._empf_sichtbar()
                if (s.get("empf") or not self._zu_alt(s)) and (not self.cbNurBand.isChecked() or s["band"] == band) and self.pos(s)
                and s["call"] not in self.app.E.m.get("Ignorieren", []) and self._cq_filter(s) and not self._gearbeitet_weg(s)]

    def _gearbeitet_weg(self, s):
        """Menü Filter: auf diesem Band schon gearbeitet → nicht zeigen. Wer mich gerufen hat, bleibt."""
        if s.get("empf") or s.get("rief_mich") and time.time() - s["rief_mich"] <= float(self.app.E.m.get("AnruferMinuten", 60) or 0) * 60:
            return False
        return self.app.gearbeitet_verstecken(s["call"], s["band"], s.get("mode", ""), s.get("msg", ""))

    CQ_HALTEN = 180                     # s: „nur CQ“ – so lange gilt ein CQ als aktiv

    def _cq_filter(self, s):
        """„nur CQ“: nur aktive CQ – letzte Aussendung CQ/QRZ, höchstens 3 Minuten alt und seitdem kein Rapport,
        RR73 oder 73 an diese Station (dann ist sie mit jemandem in Kontakt). Außerdem bleiben DX-Expeditionen und wer dich
        GERADE ruft (letzte Nachricht an dich, innerhalb von „Alter“, kein 73/RR73). PSK-Reporter-Empfänger und
        frühere Anrufer (QSO schon fertig) sind dann ausgeblendet."""
        if not self.cbNurCQ.isChecked():
            return True
        if s.get("empf"):
            return False
        if self.ist_dxe(s):
            return True
        if s.get("cq"):
            # nur aktive CQ: höchstens 3 Minuten alt und seitdem mit niemandem in Kontakt
            return (time.time() - s["t"] <= min(self.CQ_HALTEN, self.alter.currentData() * 60)
                    and s.get("besetzt", 0) <= s["t"])
        my = self.app.my_call
        w = (s.get("msg") or "").replace("<", " ").replace(">", " ").split()
        return bool(my and my in w and w[-1] not in ("73", "RR73", "RRR")
                    and time.time() - s["t"] <= self.alter.currentData() * 60)

    def tooltip(self, s):
        land = self.app.cty.name(s["lk"]["e"], self.app.lang) if s["lk"] else ""
        zustand = "ruft CQ" if s.get("cq") else ("im QSO mit " + qso_partner(s) if qso_partner(s) else "")
        return "%s%s%s\nKlick: Infos" % (s["call"], "  ·  " + land if land else "", "\n" + zustand if zustand else "")

    def flagge(self, s):
        code = self.app.cty.flag(s["lk"]["e"]) if s["lk"] else ""
        return self._flag(code) if code else None

    # ---------- Großkreis-Linie zur Station (beim Überfahren mit der Maus) ----------
    def linie_zeigen(self, s):
        from PyQt5.QtWidgets import QGraphicsPathItem
        self.linie_weg()
        a, b = dxm_cty.grid_to_ll(self.app.my_grid), self.pos(s)
        if not a or not b:
            return
        pfad = QPainterPath()
        vorher = None
        for lat, lon in dxm_cty.grosskreis(a, b):
            q = xy(lat, lon)
            if vorher is None or abs(q.x() - vorher.x()) > W / 2:      # Datumsgrenze: neu ansetzen
                pfad.moveTo(q)
            else:
                pfad.lineTo(q)
            vorher = q
        self.linien = []
        for farbe, breite, z in ((QColor(0, 0, 0, 140), 3.2, 21), (QColor("#ffe14d"), 1.4, 22)):
            pen = QPen(farbe, breite)
            pen.setCosmetic(True)                     # bleibt beim Zoomen dünn
            pen.setCapStyle(Qt.RoundCap)
            for off in KOPIEN:
                it = QGraphicsPathItem(pfad)
                it.setPen(pen)
                it.setZValue(z)
                it.setPos(off, 0)
                it.setAcceptHoverEvents(False)
                self.scene.addItem(it)
                self.linien.append(it)

    def linie_weg(self):
        for it in getattr(self, "linien", []):
            if it.scene() is not None:
                self.scene.removeItem(it)
        self.linien = []

    def _zeichnen(self, call):
        s = self.stationen[call]
        for alt in self.items.pop(call, []):
            self.scene.removeItem(alt)
        self._dxe_calls.discard(call)
        if self.cbNurBand.isChecked() and s["band"] != self._band():
            return
        if not self._cq_filter(s):
            return
        if call in self.app.E.m.get("Ignorieren", []):
            return
        if self._zu_alt(s) or self._gearbeitet_weg(s):
            return
        p = self.pos(s)
        if not p:
            return
        self.items[call] = []
        for off in KOPIEN:
            punkt = StationItem(self, s)
            punkt.setPos(xy(*p) + QPointF(off, 0))
            self.scene.addItem(punkt)
            self.items[call].append(punkt)
        if self.items[call] and self.items[call][0].dxe:
            self._dxe_calls.add(call)

    def _band(self):
        from dxmonitor import band_of
        return band_of(self.app.dial)

    # ---------- Funkwellen ----------
    def _wellen_umschalten(self, an):
        self.app.E.m["Funkwellen"] = an
        if an:
            self.wellen_uhr.start(60)            # gut 16 Bilder je Sekunde
        else:
            self.wellen_uhr.stop()
        self.wellen.update()

    def _wellen_takt(self):
        if not self.isVisible():                 # Reiter nicht offen: nichts zeichnen, spart Rechenzeit
            return
        self.wellen.update()

    # ---------- Wer hört mich (PSK Reporter) ----------
    def _wer_umschalten(self, an):
        self.app.E.m["WerHoert"] = an
        self.wer.an(an)
        if not an:
            self.empfaenger = {}
            self.cbNurHoerer.setChecked(False)   # ohne PSK Reporter gibt es niemanden, der mich hört
        self.aktualisieren()

    def _nur_hoerer_umschalten(self, an):
        """„nur wer mich hört“: Karte wie auf pskreporter.info – nur die Empfänger meiner Aussendungen."""
        self.app.E.m["KarteNurHoerer"] = bool(an)
        if an:
            if self.cbNurCQ.isChecked():
                self.cbNurCQ.setChecked(False)
            if not self.cbWer.isChecked():
                self.cbWer.setChecked(True)       # schaltet ein und fragt gleich ab
        self.aktualisieren()

    def _psk_jetzt(self):
        if not self.cbWer.isChecked():
            self.cbWer.setChecked(True)          # schaltet ein und fragt gleich ab
            return
        self.wer.abfragen(sofort=True)
        self._psk_knopf()

    def _psk_knopf(self):
        from dxm_werhoert import ABSTAND
        rest = int(ABSTAND - (time.time() - self.wer.letzte)) if self.wer.letzte else 0
        if self.wer.laeuft:
            self.pskNeu.setText("↻ …")
            self.pskNeu.setEnabled(False)
        elif rest > 0:
            self.pskNeu.setText("↻ %d:%02d" % (rest // 60, rest % 60))
            self.pskNeu.setEnabled(False)
        else:
            self.pskNeu.setText("↻ jetzt")
            self.pskNeu.setEnabled(True)

    def _wer_daten(self, liste, fehler):
        if fehler:
            self.app.status(fehler)
            return
        from dxmonitor import band_of
        self.empfaenger = {}
        from dxm_cty import ist_rufzeichen, land_am_locator
        for m in liste:
            swl = not ist_rufzeichen(m["call"])
            if swl and not self.app.E.m.get("PSKHoerer", False):
                continue                       # Hörer/SDR ohne Rufzeichen ausblenden (Einstellung)
            # Hörer/SDR ohne Rufzeichen (z. B. „WESSEX“): Land nach dem Locator, nicht nach dem Namen
            lk = land_am_locator(self.app.cty, m["grid"]) if swl else self.app.cty.lookup(m["call"])
            if not m["grid"] and (swl or not lk):
                continue
            band = band_of(m["freq"]) if m["freq"] else ""
            self.empfaenger[m["call"]] = {
                "call": m["call"], "grid": m["grid"], "snr": m["snr"] if m["snr"] is not None else 0, "df": 0,
                "band": band, "t": m["t"], "lk": lk, "cq": False, "empf": True, "mode": m["mode"] or "FT8",
                "dial": m["freq"], "n": m["n"], "erst": m["erst"], "dt": None, "swl": swl,
                "msg": "hört %s mit %s" % (self.app.my_call, "%+d dB" % m["snr"] if m["snr"] is not None else "?")}
        self.wer_stand = time.time()
        self.aktualisieren()
        self.app.status("PSK Reporter: %d Stationen haben dich gehört (24 Std.), auf der Karte: %d (%s)"
                        % (len(self.empfaenger), len(self._empf_sichtbar()), self._psk_fenster()))

    def _empf_sichtbar(self):
        if not self.cbWer.isChecked():
            return []
        # Zeitfenster ab jetzt („wie Alter“ oder eigene Minuten aus den Einstellungen)
        grenze = self._psk_grenze()
        band = self._band()
        return [s for s in self.empfaenger.values()
                if s["t"] >= grenze and (not self.cbNurBand.isChecked() or s["band"] == band) and self.pos(s)]

    def _psk_minuten(self):
        """0 = wie „Alter“ der Karte (Standard), sonst eigene Minuten aus den Einstellungen."""
        m = self.app.E.m
        if not m.get("PSKMinutenV2"):
            m["PSKMinutenV2"] = True
            m["PSKMinuten"] = 0
        return int(m.get("PSKMinuten", 0) or 0)

    def _psk_grenze(self):
        """Zeitfenster ab jetzt: eigene Minuten aus den Einstellungen oder wie „Alter“ der Karte."""
        mi = self._psk_minuten() or self.alter.currentData()
        return time.time() - mi * 60

    def _psk_fenster(self):
        return "letzte " + alter_name(self._psk_minuten() or self.alter.currentData())

    def _psk_info(self, hoeren):
        teile = []
        if self.cbWer.isChecked():
            stand = getattr(self, "wer_stand", 0)
            teile.append("PSK Reporter: %d hören dich (%s%s)" % (len(hoeren), self._psk_fenster(),
                         ", Stand " + time.strftime("%H:%M", time.localtime(stand)) if stand else ""))
        psk = getattr(self.app, "psk", None)
        if psk is not None:
            z = psk.zustand()
            if not z["aktiv"]:
                teile.append("eigene Spots: aus")
            elif z["fehler"]:
                teile.append("eigene Spots: Fehler")
            else:
                teile.append("eigene Spots: %d gesendet%s" % (z["gesendet"], ", zuletzt " + time.strftime(
                    "%H:%M", time.localtime(z["letzte"] / 1000)) if z["letzte"] else ""))
        return "".join(" · " + t for t in teile)

    def finde(self, call, empf=False):
        return (self.empfaenger if empf else self.stationen).get(call)

    # ---------- gearbeitete Länder ----------
    def _gearbeitet_knopf(self, m):
        self.gearb = QToolButton()
        self.gearb.setText("Gearbeitet")
        self.gearb.setCheckable(True)
        self.gearb.setChecked(bool(m.get("KarteGearbeitet", False)))
        self.gearb.setPopupMode(QToolButton.MenuButtonPopup)
        self.gearb.setToolTip("Alle Länder (DXCC-Gebiete) aus deinem Logbuch auf der Karte zeigen:\n"
                              "gelb = gearbeitet, grün = bestätigt (LoTW, eQSL oder QSL-Karte).\n"
                              "Maus auf ein Land: wie oft, auf welchen Bändern, erstes QSO.\n"
                              "Pfeil rechts: Darstellung und Band wählen.")
        self.gearb.setStyleSheet("QToolButton{padding:2px 6px} QToolButton:checked{background:#16a34a; color:#ffffff; "
                                 "font-weight:bold; border:1px solid #15803d; border-radius:3px}")
        menu = QMenu(self.gearb)

        def gruppe(titel, schluessel, wahl, vorgabe):
            menu.addSection(titel)
            g = QActionGroup(menu)
            for wert, name in wahl:
                a = menu.addAction(name)
                a.setCheckable(True)
                a.setChecked(m.get(schluessel, vorgabe) == wert)
                a.triggered.connect(lambda _, w=wert: (self.app.E.m.__setitem__(schluessel, w), self.gearbeitet_neu(True)))
                g.addAction(a)
        gruppe("Darstellung", "GearbeitetStil", (("rand", "nur Umrandung"), ("beides", "Umrandung und Fläche")), "beides")
        gruppe("Band", "GearbeitetBand", (("alle", "alle Bänder"), ("akt", "nur aktuelles Band")), "alle")
        menu.addSection("Farben")
        a = menu.addAction("bestätigte grün, nur gearbeitete gelb")
        a.setCheckable(True)
        a.setChecked(bool(m.get("GearbeitetGruen", True)))
        a.toggled.connect(lambda an: (self.app.E.m.__setitem__("GearbeitetGruen", an), self.gearbeitet_neu(True)))
        self.gearb.setMenu(menu)
        self.gearb.toggled.connect(self._gearbeitet_umschalten)

    def _gearbeitet_umschalten(self, an):
        self.app.E.m["KarteGearbeitet"] = an
        self.app.E.speichern()
        self.gearbeitet_neu(True)

    def gearbeitet_neu(self, zwingen=False):
        """Liest das Logbuch nur neu, wenn sich Datei, Band oder Einstellung geändert hat."""
        if not hasattr(self, "gearb_ebene"):
            return
        m = self.app.E.m
        an = self.gearb.isChecked()
        self.gearb_ebene.setVisible(an)
        if getattr(self, "funkwetter", None) is not None:
            self.funkwetter.platz()               # über der Legende „Gearbeitet“ bzw. ganz unten
        if not an:
            self.gearb.setText("Gearbeitet")
            self.view.viewport().update()
            return
        pfad = getattr(self.app, "log_pfad", "")
        try:
            st = os.stat(pfad)
            datei = (st.st_mtime, st.st_size)
        except OSError:
            datei = None
        band = self._band() if m.get("GearbeitetBand", "alle") == "akt" else ""
        stand = (pfad, datei, band, m.get("GearbeitetStil", "beides"), bool(m.get("GearbeitetGruen", True)))
        if not zwingen and stand == self._gearb_stand:
            return
        self._gearb_stand = stand
        from dxm_gearbeitet import auswerten
        try:
            daten = auswerten(self.app.cty, pfad, band)
        except Exception:
            daten = {}
        e = self.gearb_ebene
        e.stil = stand[3]
        e.gruen = stand[4]
        e.setzen(daten)
        best = sum(1 for d in daten.values() if d["bestaetigt"])
        self.gearb.setText("Gearbeitet %d" % len(daten))
        e.legende = (len(daten) - best if e.gruen else len(daten), best, band)
        self.view.viewport().update()
        if getattr(self, "funkwetter", None) is not None:
            self.funkwetter.platz()

    def aktualisieren(self):
        grenze = time.time() - max(ALTER_MINUTEN) * 60          # höchstens 24 Stunden aufheben
        for c in [c for c, s in self.stationen.items() if s["t"] < grenze]:
            del self.stationen[c]
        for c in list(self.items):
            for it in self.items.pop(c):
                self.scene.removeItem(it)
        self._dxe_calls = set()
        for c in self.stationen:
            self._zeichnen(c)
        n = len(self.items)
        for it in self.empf_items:
            self.scene.removeItem(it)
        self.empf_items = []
        hoeren = self._empf_sichtbar()
        for e in hoeren:
            for off in KOPIEN:
                punkt = StationItem(self, e)
                punkt.setPos(xy(*self.pos(e)) + QPointF(off, 0))
                self.scene.addItem(punkt)
                self.empf_items.append(punkt)
        self.gearbeitet_neu()
        self.info.setText("%d Stationen" % n + self._psk_info(hoeren))
        self.info.adjustSize()
        self._info_platz()
        self._dxe_leiste_neu()
        self._ich()
        self.kacheln.update()
