# -*- coding: utf-8 -*-
"""Erdkugel für den Reiter „Karte“: NASA-Satellitenbild, Tag/Nacht mit Stadtlichtern,
Stationen mit Fahnen. Mit der Maus drehen, mit dem Mausrad zoomen, Doppelklick wählt die Station."""
import math
import time

from PyQt5.QtCore import QEvent, QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt5.QtWidgets import QToolTip, QWidget

import dxm_cty
import dxm_kacheln as K

np = K.np
TZ = 3                 # Zoomstufe der Kacheln für die Kugel (8 × 8 Kacheln = 2048 × 2048 Bildpunkte)
TN = 2 ** TZ
TS = 256 * TN


def _np_bild(im):
    im = im.convertToFormat(QImage.Format_RGB32)
    ptr = im.constBits()
    ptr.setsize(im.height() * im.bytesPerLine())
    a = np.frombuffer(ptr, dtype=np.uint8).reshape(im.height(), im.bytesPerLine() // 4, 4)
    return a[:, :im.width(), :3].copy()       # BGR


class Globus(QWidget):
    def __init__(self, karte):
        super().__init__()
        self.karte = karte
        self.setMouseTracking(True)
        self.setMinimumSize(200, 200)
        g = dxm_cty.grid_to_ll(karte.app.my_grid) or (50.0, 10.0)
        self.lat0, self.lon0 = max(-60.0, min(60.0, g[0] - 5)), g[1]
        self.zoom = 1.0
        self.tag = None          # Textur Tag (BGR), Web-Mercator 2048²
        self.licht = None        # Helligkeit Stadtlichter 2048²
        self.fehlt = True
        self.bild = None
        self.bild_key = None
        self.ziehen = None
        self.treffer = []        # (x, y, station)
        self._neu = QTimer(self)
        self._neu.setSingleShot(True)
        self._neu.timeout.connect(self.textur_neu)

    # ---------- Textur aus den Kacheln ----------
    def kachel_da(self, key):
        teile = key.split("/")
        if len(teile) == 4 and teile[1] == str(TZ) and teile[0] in ("BlueMarble", "CityLights"):
            self._neu.start(400)

    def textur_neu(self):
        if np is None or not self.isVisible() and self.tag is not None:
            return
        sp = self.karte.speicher
        tag = QImage(TS, TS, QImage.Format_RGB32)
        tag.fill(QColor("#0b2a6b"))
        p = QPainter(tag)
        # eingebaute Karte als Grundlage, falls Kacheln fehlen
        f = TS / 1440.0
        p.scale(f, f)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3d6b3a"))
        p.drawPath(self.karte.land_pfad)
        p.resetTransform()
        licht = QImage(TS, TS, QImage.Format_RGB32)
        licht.fill(Qt.black)
        pl = QPainter(licht)
        fehlt = False
        for x in range(TN):
            for y in range(TN):
                ziel = QRectF(x * 256, y * 256, 256, 256)
                im = sp.bild("BlueMarble", TZ, x, y)
                if im is not None:
                    p.drawImage(ziel, im)
                else:
                    fehlt = True
                li = sp.bild("CityLights", TZ, x, y)
                if li is not None:
                    pl.drawImage(ziel, li)
        p.end()
        pl.end()
        self.tag = _np_bild(tag).astype(np.float32)
        lb = _np_bild(licht)
        self.licht = lb.max(axis=2).astype(np.float32)
        self.fehlt = fehlt
        self.bild_key = None
        self.update()

    # ---------- Projektion ----------
    def _radius(self):
        return min(self.width(), self.height()) * 0.45 * self.zoom

    def projizieren(self, lat, lon):
        """Bildschirmpunkt oder None, wenn auf der Rückseite."""
        R = self._radius()
        cx, cy = self.width() / 2, self.height() / 2
        f, l = math.radians(lat), math.radians(lon - self.lon0)
        f0 = math.radians(self.lat0)
        cosc = math.sin(f0) * math.sin(f) + math.cos(f0) * math.cos(f) * math.cos(l)
        if cosc < 0:
            return None
        x = R * math.cos(f) * math.sin(l)
        y = R * (math.cos(f0) * math.sin(f) - math.sin(f0) * math.cos(f) * math.cos(l))
        return QPointF(cx + x, cy - y)

    def _rechnen(self, schritt):
        w, h = self.width(), self.height()
        R = self._radius()
        cx, cy = w / 2.0, h / 2.0
        bw, bh = max(1, w // schritt), max(1, h // schritt)
        px = (np.arange(bw) * schritt + schritt / 2.0 - cx) / R
        py = (cy - (np.arange(bh) * schritt + schritt / 2.0)) / R
        X, Y = np.meshgrid(px, py)
        rr = X * X + Y * Y
        innen = rr <= 1.0
        Z = np.sqrt(np.clip(1.0 - rr, 0, 1))
        f0 = math.radians(self.lat0)
        lat = np.arcsin(np.clip(Z * math.sin(f0) + Y * math.cos(f0), -1, 1))
        lon = math.radians(self.lon0) + np.arctan2(X, Z * math.cos(f0) - Y * math.sin(f0))
        lond = (np.degrees(lon) + 180.0) % 360.0
        u = np.clip((lond / 360.0 * TS).astype(np.int32), 0, TS - 1)
        latc = np.clip(lat, -math.radians(K_MAXLAT), math.radians(K_MAXLAT))
        s = np.sin(latc)
        v = np.clip(((0.5 - np.log((1 + s) / (1 - s)) / (4 * math.pi)) * TS).astype(np.int32), 0, TS - 1)
        farbe = self.tag[v, u]                     # BGR
        # Tag/Nacht wie in der Karte, Stadtlichter auf der Nachtseite
        if self.karte.cbGray.isChecked():
            dec, h0 = K.sonne()
            alt = np.degrees(np.arcsin(np.sin(lat) * math.sin(dec) +
                                       np.cos(lat) * math.cos(dec) * np.cos(np.radians(h0) + lon)))
            a = np.clip((1.5 - alt) / 7.5, 0, 1)
            m = a * a * (3 - 2 * a)
            farbe = farbe * (1 - 0.84 * m)[..., None]
            lum = self.licht[v, u]
            la = (np.clip((lum - 18) * 1.6, 0, 255) / 255.0 * m)[..., None]
            warm = np.array([170, 236, 255], dtype=np.float32)
            farbe = farbe * (1 - la) + warm * la
        # leichte Rundung zum Rand hin
        farbe = farbe * (0.72 + 0.28 * Z)[..., None]
        out = np.zeros((bh, bw, 4), dtype=np.uint8)
        out[..., :3] = np.clip(farbe, 0, 255).astype(np.uint8)
        out[..., 3] = 255
        out[~innen] = (0, 0, 0, 0)
        im = QImage(out.data, bw, bh, 4 * bw, QImage.Format_ARGB32)
        return im.copy()

    # ---------- Zeichnen ----------
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(2, 4, 14))
        if np is None:
            p.setPen(Qt.white)
            p.drawText(self.rect(), Qt.AlignCenter, "Für die Erdkugel wird numpy gebraucht (Installieren.bat).")
            return
        if self.tag is None:
            self.textur_neu()
        R = self._radius()
        cx, cy = self.width() / 2, self.height() / 2
        # Atmosphäre
        g = QRadialGradient(QPointF(cx, cy), R * 1.08)
        g.setColorAt(0.90, QColor(80, 150, 255, 90))
        g.setColorAt(1.0, QColor(80, 150, 255, 0))
        p.setBrush(g)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), R * 1.08, R * 1.08)
        schritt = 2 if self.ziehen else 1
        key = (self.width(), self.height(), round(self.lat0, 3), round(self.lon0, 3), round(self.zoom, 3), schritt,
               self.karte.cbGray.isChecked(), int(time.time() // 60), id(self.tag))
        if key != self.bild_key:
            self.bild = self._rechnen(schritt)
            self.bild_key = key
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, self.width(), self.height()), self.bild)
        self._stationen(p)
        if self.fehlt:
            p.setPen(QColor(200, 210, 240))
            p.setFont(QFont("Segoe UI", 8))
            p.drawText(QRectF(8, self.height() - 20, self.width() - 16, 16), Qt.AlignLeft,
                       "NASA-Bilder werden geladen … (ohne Internet: Karte → Herunterladen)")
        p.setPen(QColor(220, 220, 220))
        p.setFont(QFont("Segoe UI", 7))
        p.drawText(QRectF(0, self.height() - 16, self.width() - 6, 14), Qt.AlignRight,
                   "Bilder: NASA GIBS (Blue Marble, VIIRS City Lights)")

    def _stationen(self, p):
        from dxm_karte import blase, eigene_blase
        self.treffer = []
        k = self.karte
        s = getattr(self, "hover", None)
        a = dxm_cty.grid_to_ll(k.app.my_grid)
        if s and a and k.pos(s):
            from PyQt5.QtGui import QPainterPath, QPen
            pfad, offen = QPainterPath(), False
            for lat, lon in dxm_cty.grosskreis(a, k.pos(s)):
                q = self.projizieren(lat, lon)
                if q is None:                       # Rückseite der Kugel: Linie unterbrechen
                    offen = False
                    continue
                pfad.lineTo(q) if offen else pfad.moveTo(q)
                offen = True
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 140), 3.2, Qt.SolidLine, Qt.RoundCap))
            p.drawPath(pfad)
            p.setPen(QPen(QColor("#ffe14d"), 1.4, Qt.SolidLine, Qt.RoundCap))
            p.drawPath(pfad)
        import dxm_wellen
        dxm_wellen.globus_boegen(self, p)
        for s in sorted(k.sichtbar(), key=lambda s: (k.ist_dxe(s), k.kategorie(s) in ("me", "land", "call"))):
            q = self.projizieren(*k.pos(s))
            if q is None:
                continue
            schild = blase(p, q.x(), q.y(), s, k)
            self.treffer.append((q.x(), q.y(), s, schild))
        g = dxm_cty.grid_to_ll(k.app.my_grid)
        if g:
            q = self.projizieren(*g)
            if q is not None:
                eigene_blase(p, q.x(), q.y(), k.app.my_call or "QTH")

    # ---------- Maus ----------
    def nach_hause(self):
        g = dxm_cty.grid_to_ll(self.karte.app.my_grid) or (50.0, 10.0)
        self.lat0, self.lon0, self.zoom = max(-60.0, min(60.0, g[0] - 5)), g[1], 1.0
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.ziehen = (e.pos(), self.lat0, self.lon0)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if not self.ziehen:
            s = self._station_bei(e.pos())
            if s is not getattr(self, "hover", None):
                self.hover = s
                self.update()
            return
        if self.ziehen:
            start, lat0, lon0 = self.ziehen
            R = max(1.0, self._radius())
            d = e.pos() - start
            self.lon0 = (lon0 - math.degrees(d.x() / R) + 180) % 360 - 180
            self.lat0 = max(-89.0, min(89.0, lat0 + math.degrees(d.y() / R)))
            self.update()

    def mouseReleaseEvent(self, e):
        if self.ziehen and (e.pos() - self.ziehen[0]).manhattanLength() < 5:
            s = self._station_bei(e.pos())
            if s:
                self.karte.popup.zeigen(s["call"], self.mapTo(self.karte, e.pos()), s.get("empf", False))
        if self.ziehen:
            self.ziehen = None
            self.unsetCursor()
            self.update()

    def wheelEvent(self, e):
        f = 1.2 if e.angleDelta().y() > 0 else 1 / 1.2
        self.zoom = max(0.6, min(8.0, self.zoom * f))
        self.update()

    def _station_bei(self, pos):
        """Station unter der Maus: am Punkt (großzügig) oder am Schild mit dem Rufzeichen."""
        best = None
        for x, y, s, schild in self.treffer:
            d = (x - pos.x()) ** 2 + (y - pos.y()) ** 2
            if d <= 144 and (best is None or d < best[0]):
                best = (d, s)
        if best:
            return best[1]
        for x, y, s, schild in reversed(self.treffer):          # oben gezeichnete Schilder zuerst
            try:
                if schild is not None and schild.adjusted(-2, -2, 2, 2).contains(pos.x(), pos.y()):
                    return s
            except Exception:
                pass
        return None

    def mouseDoubleClickEvent(self, e):
        s = self._station_bei(e.pos())
        if s:
            self.karte.dx_setzen(s["call"], s["grid"])

    def leaveEvent(self, e):
        if getattr(self, "hover", None) is not None:
            self.hover = None
            self.update()
        super().leaveEvent(e)

    def event(self, e):
        if e.type() == QEvent.ToolTip:
            s = self._station_bei(e.pos())
            if s:
                QToolTip.showText(e.globalPos(), self.karte.tooltip(s), self)
            else:
                QToolTip.hideText()
                e.ignore()
            return True
        return super().event(e)


K_MAXLAT = 85.0511
