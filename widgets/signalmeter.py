# Nachbau von WSJT-X widgets/signalmeter.cpp + meterwidget.cpp (Edson Pereira PY2SDR)
from collections import deque
from PyQt5.QtCore import QPoint, QRect, QSize, Qt
from PyQt5.QtGui import QColor, QFontMetrics, QPainter, QPolygon
from PyQt5.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

MAXDB = 90


class Scale(QWidget):
    tick_length, text_indent, line_spacing, range_, scale = 4, 2, 0, MAXDB // 10, 10

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.MinimumExpanding)

    def sizeHint(self):
        return self.minimumSizeHint()

    def minimumSizeHint(self):
        fm = QFontMetrics(self.font())
        return QSize(self.tick_length + self.text_indent + fm.boundingRect("00+").width(), (fm.height() + self.line_spacing) * self.range_)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        t = self.contentsRect()
        fm = QFontMetrics(p.font())
        off = fm.ascent() // 2
        p.drawLine(t.left(), t.top() + off, t.left(), t.bottom() - off - fm.descent())
        for i in range(self.range_ + 1):
            p.save()
            p.translate(t.left(), t.top() + off + i * (t.height() - fm.ascent() - fm.descent()) // self.range_)
            p.drawLine(0, 0, self.tick_length, 0)
            if i % 2 == 1:
                p.drawText(self.tick_length + self.text_indent, off, str((self.range_ - i) * self.scale))
            p.restore()


class MeterWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.m_signal = 0
        self.m_noisePeak = 0
        self.m_sigPeak = 0
        self.q = deque([0] * 10, maxlen=10)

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

    def setValue(self, value, valueMax=0):
        value = max(0, value)
        fm = QFontMetrics(self.m_scale.font())
        self.m_meter.setContentsMargins(0, fm.ascent() // 2, 0, fm.ascent() // 2 + fm.descent())
        self.m_meter.setValue(int(value))
        self.m_meter.set_sigPeak(valueMax)
        self.m_reading.setText("%d dB" % int(value + 0.5))
