# Nachbau von WSJT-X widgets/signalmeter.cpp + meterwidget.cpp (Edson Pereira PY2SDR)
# Zusatz: beim Senden zeigt dieselbe Anzeige die ALC des Funkgeräts (CAT), 0–100 %, mit der Ziel-ALC als Strich.
import time
from collections import deque
from PyQt5.QtCore import QPoint, QRect, QSize, Qt
from PyQt5.QtGui import QColor, QFontMetrics, QPainter, QPolygon
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

MAXDB = 90


class Scale(QWidget):
    tick_length, text_indent, line_spacing, range_, scale = 4, 2, 0, MAXDB // 10, 10
    alc = False                # beim Senden: 0 … 100 %, oben „ALC“, dann 80, 60 … statt 80, 60 … dB

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.MinimumExpanding)

    def sizeHint(self):
        return self.minimumSizeHint()

    def minimumSizeHint(self):
        fm = QFontMetrics(self.font())
        breit = max(fm.boundingRect("00+").width(), fm.boundingRect("ALC").width())     # „ALC“ beim Senden
        return QSize(self.tick_length + self.text_indent + breit, (fm.height() + self.line_spacing) * self.range_)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        t = self.contentsRect()
        fm = QFontMetrics(p.font())
        off = fm.ascent() // 2
        p.drawLine(t.left(), t.top() + off, t.left(), t.bottom() - off - fm.descent())
        bereich = 10 if self.alc else self.range_
        for i in range(bereich + 1):
            p.save()
            p.translate(t.left(), t.top() + off + i * (t.height() - fm.ascent() - fm.descent()) // bereich)
            p.drawLine(0, 0, self.tick_length, 0)
            if self.alc and i % 2 == 0 and i < bereich:
                # oben „ALC“ statt 100 – zeigt, was gerade angezeigt wird, und bleibt so schmal wie vorher
                p.drawText(self.tick_length + self.text_indent, off, "ALC" if i == 0 else str((bereich - i) * 10))
            elif not self.alc and i % 2 == 1:
                p.drawText(self.tick_length + self.text_indent, off, str((self.range_ - i) * self.scale))
            p.restore()


class MeterWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.m_signal = 0
        self.m_noisePeak = 0
        self.m_sigPeak = 0
        self.q = deque([0] * 10, maxlen=10)
        self.alc = None            # beim Senden: (ALC 0…1, Spitze 0…1, Ziel 0…1)

    def setValue(self, value):
        self.m_signal = value
        self.q.append(value)
        self.m_noisePeak = max(self.q)
        self.update()

    def set_sigPeak(self, v):
        self.m_sigPeak = v

    def sizeHint(self):
        return QSize(10, 100)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.alc is not None:
            return self._alc_zeichnen()
        s = max(0, min(MAXDB, self.m_signal))
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        t = self.contentsRect()
        r = QRect(QPoint(t.left(), int(t.top() + t.height() - s / MAXDB * t.height())), QPoint(t.right(), t.bottom()))
        p.setBrush(QColor(85, 170, 85))
        if self.m_sigPeak > 85:
            p.setBrush(Qt.red)
        elif self.m_noisePeak < 15:
            p.setBrush(QColor(232, 81, 0))
        p.drawRect(r)
        if self.m_noisePeak:
            peak = int(t.top() + t.height() - self.m_noisePeak / MAXDB * t.height())
            p.setBrush(Qt.black)
            p.translate(t.left(), peak)
            p.drawPolygon(QPolygon([QPoint(0, -4), QPoint(0, 4), QPoint(t.width(), 0)]))


    def _alc_zeichnen(self):
        """ALC-Balken: grün bis zum Ziel, darüber orange, ab doppeltem Ziel rot; Ziel als weißer Strich."""
        wert, spitze, ziel = self.alc
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        t = self.contentsRect()

        def y(a):
            return int(t.top() + t.height() - max(0.0, min(1.0, a)) * t.height())
        if wert >= min(1.0, 2 * ziel):
            p.setBrush(QColor(220, 38, 38))
        elif wert > ziel:
            p.setBrush(QColor(245, 158, 11))
        else:
            p.setBrush(QColor(34, 197, 94))
        p.drawRect(QRect(QPoint(t.left(), y(wert)), QPoint(t.right(), t.bottom())))
        # Ziel-ALC als Strich quer, Spitze als kleines Dreieck
        p.setBrush(QColor(255, 255, 255))
        p.drawRect(QRect(t.left() - 1, y(ziel) - 1, t.width() + 2, 2))
        if spitze > 0:
            p.setBrush(QColor(255, 255, 255))
            p.translate(t.left(), y(spitze))
            p.drawPolygon(QPolygon([QPoint(0, -4), QPoint(0, 4), QPoint(t.width(), 0)]))


class SignalMeter(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout()
        outer.setSpacing(0)
        inner = QHBoxLayout()
        inner.setContentsMargins(0, 0, 0, 0)
        inner.setSpacing(0)
        self.m_meter = MeterWidget()
        self.m_meter.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Minimum)
        inner.addWidget(self.m_meter)
        self.m_scale = Scale()
        inner.addWidget(self.m_scale)
        self.m_reading = QLabel(self)
        outer.addLayout(inner)
        outer.addWidget(self.m_reading)
        self.setLayout(outer)

    def setAlc(self, alc, ziel=0.2):
        """Beim Senden: ALC (0…1) vom Funkgerät anzeigen statt des Eingangspegels."""
        try:
            alc = max(0.0, min(1.0, float(alc)))
        except (TypeError, ValueError):
            return
        jetzt = time.time()
        if self.m_meter.alc is None:
            self._alc_spitzen = deque(maxlen=12)
            self.m_scale.alc = True
            self.m_scale.update()
            self.setToolTip("Beim Senden: ALC des Funkgeräts (CAT). Weißer Strich = Ziel-ALC (Kasten Automatik).\n"
                            "Grün bis zum Ziel, orange darüber, rot ab dem Doppelten.")
        self._alc_zeit = jetzt
        self._alc_spitzen.append(alc)
        fm = QFontMetrics(self.m_scale.font())
        self.m_meter.setContentsMargins(0, fm.ascent() // 2, 0, fm.ascent() // 2 + fm.descent())
        self.m_meter.alc = (alc, max(self._alc_spitzen), max(0.02, min(1.0, ziel)))
        self.m_meter.update()
        self.m_reading.setText("%d %%" % int(round(alc * 100)))

    def alc_aus(self):
        """Nach dem Senden wieder Eingangspegel."""
        if self.m_meter.alc is None:
            return
        self.m_meter.alc = None
        self.m_scale.alc = False
        self.m_scale.update()
        self.m_meter.update()
        self.setToolTip("")
        self.m_reading.setText("")

    def setValue(self, value, valueMax=0):
        if self.m_meter.alc is not None:
            if time.time() - getattr(self, "_alc_zeit", 0) < 2.0:
                return                      # beim Senden bleibt die ALC stehen
            self.alc_aus()                  # keine ALC mehr gekommen: zurück zum Pegel
        value = max(0, value)
        fm = QFontMetrics(self.m_scale.font())
        self.m_meter.setContentsMargins(0, fm.ascent() // 2, 0, fm.ascent() // 2 + fm.descent())
        self.m_meter.setValue(int(value))
        self.m_meter.set_sigPeak(valueMax)
        self.m_reading.setText("%d dB" % int(value + 0.5))
