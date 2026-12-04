# -*- coding: utf-8 -*-
"""Wasserfall wie WSJT-X widgets/plotter.cpp (vereinfacht): Frequenzskala oben, Rx-Markierung grün, Tx rot.
Klick setzt die Rx-Frequenz, Umschalt+Klick die Tx-Frequenz."""
import math
from PyQt5.QtCore import QPoint, QRect, Qt, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen
from PyQt5.QtWidgets import QFrame

try:
    import numpy as np
except ImportError:          # ohne numpy kein Wasserfall
    np = None


def palette():
    st = [(0, (0, 0, 40)), (60, (0, 0, 160)), (110, (0, 140, 255)), (160, (0, 255, 160)), (200, (255, 255, 0)), (255, (255, 60, 0))]
    out = []
    for v in range(256):
        k = 0
        while k < len(st) - 2 and v > st[k + 1][0]:
            k += 1
        (a, ca), (b, cb) = st[k], st[k + 1]
        t = min(1, max(0, (v - a) / (b - a)))
        out.append(QColor(*[int(ca[j] + (cb[j] - ca[j]) * t) for j in range(3)]).rgb())
    return out


class CPlotter(QFrame):
    rxClicked = pyqtSignal(int)
    txClicked = pyqtSignal(int)
    rufzeichenDoppelklick = pyqtSignal(str, int)     # Rufzeichen im Wasserfall doppelt angeklickt (wie WS)
    SCALE_H = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(120)
        self.fstart, self.bpp, self.N = 0, 4, 8192
        self.bis = None           # obere Grenze in Hz: Wasserfall füllt die Breite genau bis dorthin (statt Bins/Pixel)
        # Schalter wie WSJT-X WideGraph: Balken (Rx/Tx-Linien + 50-Hz-Rahmen an der Maus), Freq (Frequenz an der Maus),
        # Abflachen (Grundlinie über die Breite ausgleichen), Referenzspektrum abziehen
        self.balken, self.freq_zeigen, self.flach, self.ref_an = True, False, False, False
        self.ref = None           # Referenzspektrum (dB je FFT-Bin) oder None
        self._ref_summe, self._ref_n, self._ref_ziel = None, 0, 0
        self.ref_fertig = None    # Rückruf nach dem Messen
        self._maus_x = -1
        self._lang = None         # Leistung je Bin, gleitend über etwa 45 s gemittelt (für „Frei“: ruhige Stelle suchen)
        self.skala = None         # Frequenzskala: None = weiß (WSJT-X), sonst (oben, unten, Schrift, Striche, Linie unten)
        self.navg = 2
        self.rx, self.tx = 1500, 1500
        self.gain, self.zero = 0, 0
        # 2D-Spektrum unten (wie WSJT-X "Spec %"): 0 = Aktuell, 1 = Kumulativ, 2 = Lin. Mittel
        self.pct2d, self.art2d, self.gain2d, self.zero2d, self.smo = 30, 0, 0, 0, 1
        self.spek = None
        self.kum = None
        # Zeit jeder Wasserfall-Zeile (Zeile 0 = oben = neueste), Periodenlinien, Rufzeichen
        from collections import deque
        self.zeiten = deque()
        self.linien = []          # Zeitpunkte der Periodenlinien (ms)
        self.calls = []           # (t_ms, freq, call, kat, land, fahne)
        self._schilder = []       # (QRect, call, freq) – zuletzt gezeichnete Rufzeichen, zum Anklicken
        self.zeitstempel = 2      # 0 aus, 1 links, 2 rechts
        self.band = ""
        self.rufzeichen_an = True
        self.land_an = True       # Fahne und Land im Rufzeichen-Schild
        self.img = None
        self.lut = palette()
        self.buf = []
        self.win = None
        self.last_per = None
        self.setMouseTracking(True)

    # Hz je Bildpunkt wie in WSJT-X (WideGraph: fftBinWidth = 1500/2048 Hz) – oder passend „bis“ zur Breite
    def hz_per_px(self):
        if self.bis and self.bis > self.fstart + 100:
            return (self.bis - self.fstart) / float(max(1, self.width()))
        return self.bpp * 1500.0 / 2048.0

    def fmax(self):
        return self.fstart + self.width() * self.hz_per_px()

    def x_of(self, f):
        return int((f - self.fstart) / self.hz_per_px())

    def resizeEvent(self, e):
        w, h = max(1, self.width()), max(1, self.height() - self.SCALE_H)
        img = QImage(w, h, QImage.Format_RGB32)
        img.fill(QColor(0, 0, 40))
        if self.img is not None:
            p = QPainter(img)
            p.drawImage(0, 0, self.img)
            p.end()
        self.img = img
        super().resizeEvent(e)

    def samples(self, pcm, t_ms):
        if np is None or self.img is None:
            return
        self.buf.extend(pcm)
        if self.win is None:
            self.win = np.hanning(self.N).astype(np.float32)
        hop = 1200 * max(1, self.navg)      # eine Zeile je N Avg × 0,1 s
        while len(self.buf) >= self.N:
            x = np.asarray(self.buf[:self.N], dtype=np.float32) / 32768.0
            del self.buf[:hop]
            sp = np.abs(np.fft.rfft(x * self.win)) ** 2
            a = min(1.0, 0.1 * max(1, self.navg) / 45.0)
            self._lang = sp.copy() if self._lang is None or len(self._lang) != len(sp) else (1 - a) * self._lang + a * sp
            if self._ref_ziel:                 # Referenzspektrum messen: Leistung mitteln
                self._ref_summe = sp if self._ref_summe is None else self._ref_summe + sp
                self._ref_n += 1
                if self._ref_n >= self._ref_ziel:
                    self.ref = (10 * np.log10(self._ref_summe / self._ref_n + 1e-12)).astype(np.float32)
                    self._ref_summe, self._ref_n, self._ref_ziel = None, 0, 0
                    if self.ref_fertig:
                        self.ref_fertig(self.ref)
            db = 10 * np.log10(sp + 1e-12)
            if self.ref_an and self.ref is not None and len(self.ref) == len(db):
                db = db - self.ref
            self._zeile(db, t_ms)
        if len(self.buf) > self.N * 4:
            del self.buf[:-self.N]

    def _zeile(self, db, t_ms):
        w, h = self.img.width(), self.img.height()
        hz_bin = 12000 / self.N
        f = self.fstart + np.arange(w) * self.hz_per_px()
        k0 = np.clip((f / hz_bin).astype(int), 0, len(db) - 1)
        k1 = np.clip(((f + self.hz_per_px()) / hz_bin).astype(int), 0, len(db) - 1)
        vals = np.maximum(db[k0], db[k1])
        if self.flach and w >= 16:
            grund = self._grundlinie(vals)
        else:
            grund = float(np.median(db[int(200 / hz_bin):int(3000 / hz_bin)]))
        v = np.clip((vals - grund) * (7 + self.gain / 4) + 12 + self.zero, 0, 255).astype(int)
        rel = vals - grund
        if self.smo > 1:
            rel = np.convolve(rel, np.ones(self.smo) / self.smo, mode="same")
        self.spek = rel
        if self.kum is None or len(self.kum) != len(rel):
            self.kum = rel.copy()
        else:
            self.kum = 0.85 * self.kum + 0.15 * rel
        alt = self.img.copy(0, 0, w, h - 1)        # nicht auf sich selbst zeichnen
        p = QPainter(self.img)
        p.drawImage(0, 1, alt)
        p.end()
        for x in range(w):
            self.img.setPixel(x, 0, self.lut[v[x]])
        self.zeiten.appendleft(t_ms)
        while len(self.zeiten) > h:
            self.zeiten.pop()
        per = int(t_ms // 15000)
        if self.last_per is not None and per != self.last_per:
            self.linien.append(per * 15000)
            self.linien = self.linien[-40:]
            p = QPainter(self.img)
            p.setPen(QPen(QColor(255, 255, 255, 140)))
            p.drawLine(0, 0, w, 0)
            p.end()
        self.last_per = per
        self.update()

    def _grundlinie(self, vals):
        """Abflachen (wie WSJT-X flat4): untere Hüllkurve des Spektrums über die Breite – je Abschnitt von etwa
        150 Hz das 20-%-Quantil, dazwischen linear. Abgezogen wird der Wasserfall überall gleich hell."""
        w = len(vals)
        seg = max(8, int(150.0 / max(0.05, self.hz_per_px())))
        n = max(2, w // seg)
        teile = np.array_split(vals, n)
        werte = np.array([np.percentile(t, 20) for t in teile])
        mitten = np.array([i * seg + len(t) / 2.0 for i, t in enumerate(teile)])
        return np.interp(np.arange(w), mitten, werte)

    def ref_messen(self, sekunden=10):
        """Referenzspektrum über die nächsten Sekunden messen (Werkzeuge → Referenzspektrum messen)."""
        self._ref_summe, self._ref_n = None, 0
        self._ref_ziel = max(10, int(sekunden * 10 / max(1, self.navg)))

    def ref_kurve(self, w):
        """Referenzspektrum je Bildpunkt (für „Referenz“ im Spektrum unten)."""
        if self.ref is None or np is None:
            return None
        hz_bin = 12000 / self.N
        f = self.fstart + np.arange(w) * self.hz_per_px()
        k = np.clip((f / hz_bin).astype(int), 0, len(self.ref) - 1)
        r = self.ref[k]
        return r - float(np.median(self.ref[int(200 / hz_bin):int(3000 / hz_bin)]))

    def belegung_db(self, f_von, f_bis, schritt=5):
        """Mittlere Belegung (dB, relativ) je Frequenz von f_von bis f_bis in Hz-Schritten – None ohne Daten."""
        if self._lang is None or np is None:
            return None
        hz_bin = 12000 / self.N
        db = 10 * np.log10(self._lang + 1e-12)
        f = np.arange(f_von, f_bis + 1, schritt)
        k = np.clip((f / hz_bin).astype(int), 0, len(db) - 1)
        return f, db[k] - float(np.median(db[int(200 / hz_bin):int(3000 / hz_bin)]))

    def set_palette(self, lut):
        self.lut = lut
        self.update()

    # ---------- Rufzeichen und Zeitstempel ----------
    def leeren(self):
        if self.img is not None:
            self.img.fill(QColor(0, 0, 40))
        self.zeiten.clear()
        self.linien, self.calls = [], []
        self.update()

    def rufzeichen(self, call, df, t_ms, kat, land="", fahne=None):
        """fahne: QImage der Landesfahne (oder None), land: kurzer Ländername wie in der Bandaktivität."""
        self.calls = [c for c in self.calls if not (c[2] == call and c[0] == t_ms)] + [(t_ms, df, call, kat, land, fahne)]
        if self.zeiten:
            alt = self.zeiten[-1]
            self.calls = [c for c in self.calls if c[0] >= alt - 15000]
        self.update()

    def _zeile_fuer(self, t_ms):
        """Bildzeile (von oben) für einen Zeitpunkt, None wenn nicht mehr im Bild."""
        if not self.zeiten or t_ms < self.zeiten[-1]:
            return None
        for i, t in enumerate(self.zeiten):
            if t <= t_ms:
                return i
        return None

    def _rufzeichen_zeichnen(self, p, hw):
        farben = {"me": (QColor("#e11d2a"), QColor("#ffffff")), "dxe": (QColor("#b91c1c"), QColor("#ffffff")), "land": (QColor("#facc15"), QColor("#000000")),
                  "cq": (QColor("#4ade80"), QColor("#000000")), "other": (QColor("#cbd5e1"), QColor("#000000"))}
        fett = QFont("Segoe UI", 8, QFont.Bold)
        duenn = QFont("Segoe UI", 8)
        p.setFont(fett)
        fm = p.fontMetrics()
        from PyQt5.QtGui import QFontMetrics
        fm_land = QFontMetrics(duenn)
        h = fm.height() + 2
        fh = h - 4                       # Fahne: 4:3, zwei Punkte Rand oben und unten
        fb = int(round(fh * 4 / 3))
        # je Periode: Schilder unter die Linie, bei Überlappung eine Reihe tiefer (wie WS)
        self._schilder = []
        perioden = {}
        for c in self.calls:
            perioden.setdefault(c[0], []).append(c)
        for t, liste in perioden.items():
            y0 = self._zeile_fuer(t)
            if y0 is None:
                continue
            reihen = []
            for _, df, call, kat, land, fahne in sorted(liste, key=lambda c: c[1]):
                if not self.land_an:
                    land, fahne = "", None
                if fahne is not None and fahne.isNull():
                    fahne = None
                b_call = fm.horizontalAdvance(call)
                b = b_call + 8
                if fahne is not None:
                    b += fb + 4
                if land:
                    b += fm_land.horizontalAdvance(land) + 5
                x = self.x_of(df) - b // 2 + int(25 / self.hz_per_px())
                r = 0
                while r < len(reihen) and any(x < xe + 2 and x + b > xa - 2 for xa, xe in reihen[r]):
                    r += 1
                if r == len(reihen):
                    reihen.append([])
                reihen[r].append((x, x + b))
                y = self.SCALE_H + y0 + 2 + r * (h + 1)
                if y + h > self.SCALE_H + hw:
                    continue
                bg, fg = farben.get(kat, farben["other"])
                p.setPen(Qt.NoPen)
                p.setBrush(bg)
                p.drawRect(x, y, b, h)
                xx = x + 4
                if fahne is not None:
                    ziel = QRect(xx, y + 2, fb, fh)
                    p.drawImage(ziel, fahne)
                    p.setPen(QPen(QColor(0, 0, 0, 90), 1))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(ziel.adjusted(0, 0, -1, -1))
                    xx += fb + 4
                p.setPen(fg)
                p.setFont(fett)
                p.drawText(QRect(xx, y, b_call, h), Qt.AlignVCenter | Qt.AlignLeft, call)
                if land:
                    p.setFont(duenn)
                    p.drawText(QRect(xx + b_call + 5, y, x + b - (xx + b_call + 5), h), Qt.AlignVCenter | Qt.AlignLeft, land)
                    p.setFont(fett)
                self._schilder.append((QRect(x, y, b, h), call, int(df)))

    def _zeitstempel_zeichnen(self, p, hw):
        if not self.zeitstempel:
            return
        import time as _t
        p.setFont(QFont("Segoe UI", 8))
        fm = p.fontMetrics()
        for t in self.linien:
            y = self._zeile_fuer(t)
            if y is None:
                continue
            text = _t.strftime("%H:%M:%S", _t.gmtime(t / 1000)) + ("   " + self.band if self.band else "")
            b = fm.horizontalAdvance(text) + 8
            x = 6 if self.zeitstempel == 1 else self.width() - b - 6
            yy = self.SCALE_H + y + 14
            if yy > self.SCALE_H + hw:
                continue
            p.setPen(QColor(0, 0, 0, 200))
            p.drawText(x + 1, yy + 1, text)
            p.setPen(QColor(255, 255, 255))
            p.drawText(x, yy, text)

    def paintEvent(self, e):
        p = QPainter(self)
        w = self.width()
        if self.skala:
            from PyQt5.QtGui import QLinearGradient
            oben, unten, schrift, striche, linie = self.skala
            g = QLinearGradient(0, 0, 0, self.SCALE_H)
            g.setColorAt(0, QColor(oben))
            g.setColorAt(1, QColor(unten))
            p.fillRect(0, 0, w, self.SCALE_H, g)
            p.setPen(QColor(linie))
            p.drawLine(0, self.SCALE_H - 1, w, self.SCALE_H - 1)
            strich_farbe, schrift_farbe = QColor(striche), QColor(schrift)
        else:
            p.fillRect(0, 0, w, self.SCALE_H, QColor(255, 255, 255))
            strich_farbe = schrift_farbe = QColor(Qt.black)
        p.setPen(strich_farbe)
        p.setFont(QFont("Segoe UI", 8))
        step = 100
        f = (self.fstart // step) * step
        while f <= self.fmax():
            x = self.x_of(f)
            if x >= 0:
                big = f % 500 == 0
                p.setPen(strich_farbe)
                p.drawLine(x, self.SCALE_H - (10 if big else 5), x, self.SCALE_H)
                if big:
                    p.setPen(schrift_farbe)
                    if x + 30 > w:                   # letzte Zahl am rechten Rand nicht abschneiden
                        p.drawText(QRect(w - 62, 2, 60, 14), Qt.AlignRight | Qt.AlignVCenter, str(int(f)))
                    else:
                        p.drawText(QRect(x - 30, 2, 60, 14), Qt.AlignCenter, str(int(f)))
            f += step
        # Markierungen wie WSJT-X: grün = Rx (oben), rot = Tx
        bw = 50 / self.hz_per_px()
        for freq, col, y in ((self.rx, QColor(0, 200, 0), 17), (self.tx, QColor(255, 0, 0), 22)):
            x = self.x_of(freq)
            p.setPen(QPen(col, 2))
            p.drawLine(x, y, x + int(bw), y)
            p.drawLine(x, y, x, y + 6)
            p.drawLine(x + int(bw), y, x + int(bw), y + 6)
        H = self.height() - self.SCALE_H
        h2d = int(H * self.pct2d / 100)
        hw = H - h2d
        if self.img is not None:
            p.drawImage(0, self.SCALE_H, self.img, 0, 0, w, hw)
            p.save()
            p.setClipRect(0, self.SCALE_H, w, hw)
            self._zeitstempel_zeichnen(p, hw)
            if self.rufzeichen_an:
                self._rufzeichen_zeichnen(p, hw)
            p.restore()
        if h2d > 4:
            y0 = self.SCALE_H + hw
            p.fillRect(0, y0, w, h2d, QColor(0, 0, 0))
            daten = self.kum if self.art2d in (1, 2) else (self.ref_kurve(w) if self.art2d == 3 else self.spek)
            if daten is not None and np is not None:
                self._spektrum_zeichnen(p, daten, w, y0, h2d)
        # Balken wie WSJT-X: Rx grün, Tx rot durch den Wasserfall, dazu ein weißer 50-Hz-Rahmen an der Maus
        if self.balken:
            for freq, farbe in ((self.rx, QColor(0, 255, 0, 170)), (self.tx, QColor(255, 60, 60, 170))):
                p.setPen(QPen(farbe, 1))
                x = self.x_of(freq)
                p.drawLine(x, self.SCALE_H, x, self.height())
                p.drawLine(x + int(bw), self.SCALE_H, x + int(bw), self.height())
            if 0 <= self._maus_x < w and abs(self._maus_x - self.x_of(self.rx)) > 1:
                p.setPen(QPen(QColor(255, 255, 255, 190), 1))
                p.drawLine(self._maus_x, self.SCALE_H, self._maus_x, self.height())
                p.drawLine(self._maus_x + int(bw), self.SCALE_H, self._maus_x + int(bw), self.height())
        p.end()

    def _spektrum_zeichnen(self, p, daten, w, y0, h2d):
        """Spektrum unter dem Wasserfall: geglättete Linie mit Verlauf darunter und Spitzenwert-Linie."""
        from PyQt5.QtCore import QPointF
        from PyQt5.QtGui import QLinearGradient, QPainterPath
        n = min(w, len(daten))
        if n < 2:
            return
        d = np.asarray(daten[:n], dtype=float)
        if len(d) > 4:                                   # leichte Glättung nur fürs Bild (Spitzen bleiben erkennbar)
            d = np.convolve(d, np.array([0.15, 0.2, 0.3, 0.2, 0.15]), mode="same")
        skal = 1.5 + self.gain2d / 25.0
        boden = y0 + h2d - 1
        ys = np.clip(y0 + h2d * 0.8 - (d * skal * 2 + self.zero2d / 2), y0 + 1, boden)
        # Spitzenwerte langsam abklingen lassen
        if getattr(self, "_spitze", None) is None or len(self._spitze) != n:
            self._spitze = ys.copy()
        else:
            self._spitze = np.minimum(ys, self._spitze + max(0.4, h2d / 120.0))
        farbe = {0: QColor(57, 255, 20), 1: QColor(34, 211, 238), 2: QColor(250, 204, 21)}.get(self.art2d, QColor(57, 255, 20))
        p.save()
        p.setRenderHint(QPainter.Antialiasing, True)
        # feine Rasterlinien
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        for i in range(1, 4):
            y = int(y0 + h2d * i / 4)
            p.drawLine(0, y, w, y)
        linie = QPainterPath(QPointF(0, float(ys[0])))
        for x in range(1, n):
            linie.lineTo(QPointF(x, float(ys[x])))
        flaeche = QPainterPath(linie)
        flaeche.lineTo(QPointF(n - 1, boden))
        flaeche.lineTo(QPointF(0, boden))
        flaeche.closeSubpath()
        oben = float(ys.min())
        verlauf = QLinearGradient(0, oben, 0, boden)
        verlauf.setColorAt(0.0, QColor(farbe.red(), farbe.green(), farbe.blue(), 190))
        verlauf.setColorAt(0.5, QColor(farbe.red(), farbe.green(), farbe.blue(), 95))
        verlauf.setColorAt(1.0, QColor(farbe.red(), farbe.green(), farbe.blue(), 35))
        p.fillPath(flaeche, verlauf)
        spitze = QPainterPath(QPointF(0, float(self._spitze[0])))
        for x in range(1, n):
            spitze.lineTo(QPointF(x, float(self._spitze[x])))
        p.setPen(QPen(QColor(255, 255, 255, 110), 1, Qt.DotLine))
        p.drawPath(spitze)
        p.setPen(QPen(farbe, 1.4))
        p.drawPath(linie)
        p.restore()

    def schild_bei(self, pos):
        """Rufzeichen-Schild unter dem Mauszeiger: (call, freq) oder None."""
        for r, call, df in reversed(self._schilder):
            if r.contains(pos):
                return call, df
        return None

    def mouseDoubleClickEvent(self, e):
        treffer = self.schild_bei(e.pos()) if e.button() == Qt.LeftButton else None
        if treffer:
            self.rufzeichenDoppelklick.emit(treffer[0], treffer[1])
            return
        super().mouseDoubleClickEvent(e)

    def mousePressEvent(self, e):
        treffer = self.schild_bei(e.pos()) if e.button() == Qt.LeftButton and not e.modifiers() else None
        if treffer:                        # Klick auf ein Rufzeichen: Rx auf dessen Frequenz
            self.rxClicked.emit(int(treffer[1]))
            return
        f = int(self.fstart + e.x() * self.hz_per_px())
        if e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier) or e.button() == Qt.RightButton:
            self.txClicked.emit(f)
        else:
            self.rxClicked.emit(f)

    def mouseMoveEvent(self, e):
        if self.balken:
            self._maus_x = e.x()
            self.update()
        treffer = self.schild_bei(e.pos())
        if treffer:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip("%s · %d Hz\nKlick: Rx dorthin · Doppelklick: QSO beginnen" % treffer)
            return
        self.unsetCursor()
        f = int(self.fstart + e.x() * self.hz_per_px())
        if self.freq_zeigen:                   # „Freq“ wie WSJT-X: Frequenz läuft mit der Maus mit
            from PyQt5.QtWidgets import QToolTip
            self.setToolTip("")
            QToolTip.showText(e.globalPos(), "%d Hz" % f, self)
        else:
            self.setToolTip("%d Hz" % f)

    def leaveEvent(self, e):
        self._maus_x = -1
        self.update()
        super().leaveEvent(e)
