# -*- coding: utf-8 -*-
"""Wasserfall-Fenster: Original widegraph.ui aus WSJT-X mit eigenem CPlotter."""
import base64
import os
from array import array

from PyQt5 import uic
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QCheckBox, QDialog, QPushButton, QVBoxLayout

HIER = os.path.dirname(os.path.abspath(__file__))


class WideGraph(QDialog):
    def __init__(self, app, eingebettet=False):
        super().__init__(None, Qt.Widget if eingebettet else Qt.Window)
        uic.loadUi(os.path.join(HIER, "ui", "widegraph.ui"), self)
        if eingebettet:
            self.setWindowFlags(Qt.Widget)
        self.app = app
        m = app.E.m
        # deutscher Text "Anpassen..." passt nicht in die 65 px aus der WSJT-X-Vorlage
        b = self.adjust_palette_push_button
        b.setMaximumWidth(16777215)
        b.setMinimumWidth(b.sizeHint().width())
        self.setWindowTitle(self.tr("Wide Graph") if self.tr("Wide Graph") != "Wide Graph" else "Wasserfall")
        p = self.widePlot
        self.bppSpinBox.setValue(int(m.get("WfBpp", m.get("WfBinsPerPixel", 4))))
        self.fStartSpinBox.setValue(int(m.get("WfStart", m.get("WfStartFreq", 0))))
        self.waterfallAvgSpinBox.setValue(int(m.get("WfWaterfallAvg", 2)))
        self.gainSlider.setValue(int(m.get("WfPlotGain", 0)))
        self.zeroSlider.setValue(int(m.get("WfPlotZero", 0)))
        p.navg, p.gain, p.zero = self.waterfallAvgSpinBox.value(), self.gainSlider.value(), self.zeroSlider.value()
        self.waterfallAvgSpinBox.valueChanged.connect(lambda v: (setattr(p, "navg", v), m.__setitem__("WfWaterfallAvg", v)))
        if self.paletteComboBox.count() == 0:
            self.paletteComboBox.addItems(["Default", "Blue", "Gray1", "Linrad", "Fldigi", "Green"])
        p.bpp, p.fstart = self.bppSpinBox.value(), self.fStartSpinBox.value()
        self.bppSpinBox.valueChanged.connect(self._bpp)
        self.fStartSpinBox.valueChanged.connect(self._start)
        self.gainSlider.valueChanged.connect(lambda v: (setattr(p, "gain", v), m.__setitem__("WfPlotGain", v)))
        self.zeroSlider.valueChanged.connect(lambda v: (setattr(p, "zero", v), m.__setitem__("WfPlotZero", v)))
        # Spektrum unten
        self.sbPercent2dPlot.setValue(int(m.get("WfPercent2D", self.sbPercent2dPlot.value() or 30)))
        self.smoSpinBox.setValue(int(m.get("WfSmooth", self.smoSpinBox.value() or 1)))
        p.pct2d, p.art2d = self.sbPercent2dPlot.value(), self.spec2dComboBox.currentIndex()
        p.gain2d, p.zero2d, p.smo = self.gain2dSlider.value(), self.zero2dSlider.value(), max(1, self.smoSpinBox.value())
        self.sbPercent2dPlot.valueChanged.connect(lambda v: (setattr(p, "pct2d", v), m.__setitem__("WfPercent2D", v), p.update()))
        self.spec2dComboBox.currentIndexChanged.connect(lambda i: (setattr(p, "art2d", i), p.update()))
        self.gain2dSlider.valueChanged.connect(lambda v: (setattr(p, "gain2d", v), p.update()))
        self.zero2dSlider.valueChanged.connect(lambda v: (setattr(p, "zero2d", v), p.update()))
        self.smoSpinBox.valueChanged.connect(lambda v: (setattr(p, "smo", max(1, v)), m.__setitem__("WfSmooth", v)))
        self.cbControls.toggled.connect(self.controls_widget.setVisible)
        self.cbControls.setChecked(m.get("WfControls", True))
        p.rxClicked.connect(lambda f: app.RxFreqSpinBox.setValue(f) or (not app.cbHoldTxFreq.isChecked() and app.TxFreqSpinBox.setValue(f)))
        p.txClicked.connect(lambda f: app.TxFreqSpinBox.setValue(f))
        p.rufzeichenDoppelklick.connect(lambda call, f: app.wasserfall_qso(call, f))   # wie WS: Doppelklick = QSO
        # Zeitstempel (Aus/Links/Rechts) wie WSJT-X, mit Band wie WS 3.2.1
        self.timestampComboBox.setCurrentIndex(int(m.get("WfZeit", 2)))
        p.zeitstempel = self.timestampComboBox.currentIndex()
        self.timestampComboBox.currentIndexChanged.connect(
            lambda i: (setattr(p, "zeitstempel", i), m.__setitem__("WfZeit", i), p.update()))
        # Rufzeichen im Wasserfall + Löschen (wie WS 3.2.1 „Show Callsigns“ / „Clear“)
        box = QVBoxLayout()
        self.cbRufzeichen = QCheckBox("Rufzeichen")
        self.cbRufzeichen.setToolTip("Dekodierte Rufzeichen im Wasserfall anzeigen.\n"
                                     "Grün = CQ, gelb = neues Land, rot = ruft dich, grau = sonstige")
        self.cbRufzeichen.setChecked(m.get("WfCalls", True))
        p.rufzeichen_an = self.cbRufzeichen.isChecked()
        self.cbRufzeichen.toggled.connect(lambda an: (setattr(p, "rufzeichen_an", an), m.__setitem__("WfCalls", an), p.update()))
        loeschen = QPushButton("Löschen")
        loeschen.setToolTip("Wasserfall und Rufzeichen leeren")
        loeschen.clicked.connect(p.leeren)
        box.addWidget(self.cbRufzeichen)
        box.addWidget(loeschen)
        self.gridLayout.addLayout(box, 0, self.gridLayout.columnCount(), max(1, self.gridLayout.rowCount()), 1)
        geo = m.get("WfFenster")
        if eingebettet:
            pass
        elif geo:
            from PyQt5.QtCore import QByteArray
            self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
        else:
            self.resize(int(m.get("WfPlotWidth", 918)) + 20, 300)

    def _bpp(self, v):
        self.widePlot.bpp = v
        self.app.E.m["WfBpp"] = v
        self.widePlot.update()

    def _start(self, v):
        self.widePlot.fstart = v
        self.app.E.m["WfStart"] = v
        self.widePlot.update()

    def info(self, dial):
        from PyQt5.QtCore import QLocale
        titel = "Wasserfall – %.3f MHz" % (dial / 1e6)
        if QLocale().decimalPoint() == ",":
            titel = titel.replace(".", ",")
        self.setWindowTitle(titel)
        if self.parentWidget() is not None:
            self.parentWidget().setWindowTitle(titel)
        from dxmonitor import band_of
        self.widePlot.band = band_of(int(dial))

    def rufzeichen(self, call, df, t_ms, kat):
        self.widePlot.rufzeichen(call, df, t_ms, kat)

    def marker(self, rx, tx):
        self.widePlot.rx, self.widePlot.tx = rx, tx
        self.widePlot.update()

    def audio(self, d):
        if not self.isVisible():
            return
        a = array("h")
        a.frombytes(base64.b64decode(d["pcm"]))
        self.widePlot.samples(a.tolist(), d.get("t", 0))

    def closeEvent(self, e):
        self.app.E.m["WfFenster"] = bytes(self.saveGeometry().toBase64()).decode()
        self.app.E.m["WfControls"] = self.cbControls.isChecked()
        super().closeEvent(e)
