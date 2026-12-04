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
        # Palette wie WSJT-X: alle Paletten aus WSJT-X, dazu die bisherige und eine eigene („Anpassen …“)
        import dxm_paletten
        self.paletteComboBox.blockSignals(True)
        self.paletteComboBox.clear()
        self.paletteComboBox.addItems(dxm_paletten.namen())
        self.paletteComboBox.setCurrentText(dxm_paletten.gueltig(m.get("WfPalette", dxm_paletten.STANDARD)))
        self.paletteComboBox.blockSignals(False)
        self.paletteComboBox.currentTextChanged.connect(self._palette)
        self.adjust_palette_push_button.clicked.connect(self._palette_anpassen)
        self.adjust_palette_push_button.setToolTip("Eigene Farben für den Wasserfall: fünf Stufen von schwach bis stark")
        p.set_palette(dxm_paletten.lut(self.paletteComboBox.currentText(), m.get("WfPaletteEigene")))
        p.bpp, p.fstart = self.bppSpinBox.value(), self.fStartSpinBox.value()
        self.bppSpinBox.valueChanged.connect(self._bpp)
        # „Bis“: Breite genau bis zur oberen Frequenz füllen (Vorgabe 3000 Hz – mehr lässt das SSB-Filter
        # des Funkgeräts ohnehin nicht durch). Aus: Bins/Pixel wie in WSJT-X.
        from PyQt5.QtWidgets import QHBoxLayout, QSpinBox
        self.cbBis = QCheckBox("Breite bis")
        self.cbBis.setToolTip("Wasserfall füllt die ganze Breite genau bis zu dieser Frequenz.\n"
                              "Aus: Breite nach Bins/Pixel wie in WSJT-X.")
        self.sbBis = QSpinBox()
        self.sbBis.setRange(1000, 6000)
        self.sbBis.setSingleStep(100)
        self.sbBis.setSuffix(" Hz")
        self.sbBis.setValue(int(m.get("WfBis", 3000) or 3000))
        self.sbBis.setToolTip(self.cbBis.toolTip())
        self.cbBis.setChecked(bool(m.get("WfBisAn", True)))
        bis_zeile = QHBoxLayout()
        bis_zeile.addWidget(self.cbBis)
        bis_zeile.addWidget(self.sbBis)
        self.cbBis.toggled.connect(self._bis)
        self.sbBis.valueChanged.connect(lambda _v: self._bis(self.cbBis.isChecked()))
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
        # Balken, Freq, Abflachen, Ref.-Spek. wie WSJT-X
        self.cbBars.setChecked(bool(m.get("WfBalken", True)))
        self.cbFreq.setChecked(bool(m.get("WfFreq", False)))
        self.cbFlatten.setChecked(bool(m.get("WfFlach", False)))
        p.balken, p.freq_zeigen, p.flach = self.cbBars.isChecked(), self.cbFreq.isChecked(), self.cbFlatten.isChecked()
        self.cbBars.setToolTip("Grüne Linien für den Rx-Bereich, rote für den Tx-Bereich durch den Wasserfall,\n"
                               "dazu ein weißer 50-Hz-Rahmen an der Maus – so sieht man, ob dort Platz ist")
        self.cbFreq.setToolTip("Frequenz unter der Maus laufend anzeigen")
        self.cbFlatten.setToolTip("Grundlinie über die ganze Breite ausgleichen: der Rand des Durchlassbereichs\n"
                                  "wird nicht dunkler, schwache Signale am Rand sind besser zu sehen")
        self.cbBars.toggled.connect(lambda an: (setattr(p, "balken", an), m.__setitem__("WfBalken", an), p.update()))
        self.cbFreq.toggled.connect(lambda an: (setattr(p, "freq_zeigen", an), m.__setitem__("WfFreq", an)))
        self.cbFlatten.toggled.connect(self._flach)
        self.cbRef.toggled.connect(self._ref)
        p.ref_fertig = self._ref_gemessen
        self._ref_laden()
        # Spektrum unten: „Q65_Sync“ und „Total power“ gibt es hier nicht
        while self.spec2dComboBox.count() > 4:
            self.spec2dComboBox.removeItem(4)
        # Split wie WSJT-X nur bei FST4 (untere Grenze fürs Dekodieren)
        self.fSplitSpinBox.setValue(int(m.get("WfSplit", 200) or 200))
        self.fSplitSpinBox.setToolTip("FST4: erst ab dieser Frequenz dekodieren")
        self.fSplitSpinBox.valueChanged.connect(self._split)
        self.modus(getattr(app, "mode", "FT8"))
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
        self.cbLand = QCheckBox("Fahne + Land")
        self.cbLand.setToolTip("Im Rufzeichen-Schild auch die Landesfahne und das Land zeigen")
        self.cbLand.setChecked(m.get("WfLand", True))
        p.land_an = self.cbLand.isChecked()
        self.cbLand.setEnabled(self.cbRufzeichen.isChecked())
        self.cbRufzeichen.toggled.connect(self.cbLand.setEnabled)
        self.cbLand.toggled.connect(lambda an: (setattr(p, "land_an", an), m.__setitem__("WfLand", an), p.update()))
        loeschen = QPushButton("Löschen")
        loeschen.setToolTip("Wasserfall und Rufzeichen leeren")
        loeschen.clicked.connect(p.leeren)
        box.addLayout(bis_zeile)
        ruf_zeile = QHBoxLayout()            # beide Häkchen in einer Reihe: der Wasserfall bleibt so hoch wie bisher
        ruf_zeile.setSpacing(8)
        ruf_zeile.addWidget(self.cbRufzeichen)
        ruf_zeile.addWidget(self.cbLand)
        box.addLayout(ruf_zeile)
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
        self._bis(self.cbBis.isChecked())
        self.farben(bool(m.get("Dunkel")))

    def _bpp(self, v):
        self.widePlot.bpp = v
        self.app.E.m["WfBpp"] = v
        self.widePlot.update()

    def farben(self, dunkel):
        """Frequenzskala: im dunklen Stil anthrazit mit heller Schrift, im hellen weiß wie WSJT-X."""
        import dxm_farben
        self.widePlot.skala = dxm_farben.d("skala") if dunkel else None
        self.widePlot.update()

    # ---------- Palette ----------
    def _palette(self, name):
        import dxm_paletten
        name = dxm_paletten.gueltig(name)
        self.app.E.m["WfPalette"] = name
        self.widePlot.set_palette(dxm_paletten.lut(name, self.app.E.m.get("WfPaletteEigene")))

    def _palette_anpassen(self):
        """Eigene Palette: fünf Farbstufen von schwach (links) bis stark (rechts), je ein Klick → Farbwahl."""
        import dxm_paletten
        from PyQt5.QtGui import QColor
        from PyQt5.QtWidgets import QColorDialog, QDialogButtonBox, QHBoxLayout, QLabel
        m = self.app.E.m
        stufen = [list(c) for c in (m.get("WfPaletteEigene") or dxm_paletten.EIGENE_VORGABE)]
        dlg = QDialog(self)
        dlg.setWindowTitle("Eigene Wasserfall-Palette")
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Fünf Farben von schwach (links) bis stark (rechts). Klick auf ein Feld: Farbe wählen."))
        zeile = QHBoxLayout()
        knoepfe = []

        def faerben(k, c):
            k.setStyleSheet("QPushButton{background:%s; min-width:56px; min-height:34px; border:1px solid #777}" % c.name())

        for i, c in enumerate(stufen):
            k = QPushButton("")
            faerben(k, QColor(*c))

            def waehlen(_=False, i=i, k=k):
                neu = QColorDialog.getColor(QColor(*stufen[i]), dlg, "Farbe %d" % (i + 1))
                if neu.isValid():
                    stufen[i] = [neu.red(), neu.green(), neu.blue()]
                    faerben(k, neu)
            k.clicked.connect(waehlen)
            knoepfe.append(k)
            zeile.addWidget(k)
        lay.addLayout(zeile)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        if dlg.exec_() == QDialog.Accepted:
            m["WfPaletteEigene"] = stufen
            if self.paletteComboBox.currentText() == dxm_paletten.EIGENE:
                self._palette(dxm_paletten.EIGENE)
            else:
                self.paletteComboBox.setCurrentText(dxm_paletten.EIGENE)

    # ---------- Abflachen und Referenzspektrum ----------
    def _flach(self, an):
        m = self.app.E.m
        m["WfFlach"] = bool(an)
        self.widePlot.flach = bool(an)
        if an and self.cbRef.isChecked():
            self.cbRef.setChecked(False)          # wie WSJT-X: entweder Abflachen oder Referenz

    def _ref(self, an):
        self.widePlot.ref_an = bool(an)
        if an and self.cbFlatten.isChecked():
            self.cbFlatten.setChecked(False)

    @staticmethod
    def _ref_datei():
        import dxm_dateien
        return os.path.join(dxm_dateien.DATEN, "referenzspektrum.npy")

    def _ref_laden(self):
        try:
            import numpy as np
            if os.path.isfile(self._ref_datei()):
                self.widePlot.ref = np.load(self._ref_datei())
        except Exception:
            self.widePlot.ref = None
        self._ref_knopf()

    def _ref_knopf(self):
        da = self.widePlot.ref is not None
        self.cbRef.setEnabled(da)
        self.cbRef.setToolTip("Gemessenes Referenzspektrum abziehen – gleicht die Durchlasskurve des Empfängers aus"
                              if da else "Erst messen: Werkzeuge → Referenzspektrum messen (10 s ohne Signale, z. B. ohne Antenne)")
        if not da and self.cbRef.isChecked():
            self.cbRef.setChecked(False)

    def ref_messen(self):
        self.widePlot.ref_messen(10)
        self.app.status("Referenzspektrum: 10 Sekunden messen – am besten ohne Signale (Antenne ab oder leere Frequenz).", 12000)

    def _ref_gemessen(self, ref):
        try:
            import numpy as np
            import dxm_dateien
            os.makedirs(dxm_dateien.DATEN, exist_ok=True)
            np.save(self._ref_datei(), ref)
        except Exception as e:
            self.app.status("Referenzspektrum nicht gespeichert: %s" % e)
        self._ref_knopf()
        self.app.status("Referenzspektrum gemessen – „Ref.-Spek.“ im Wasserfall zieht es jetzt ab.", 12000)

    def ref_loeschen(self):
        self.widePlot.ref = None
        try:
            os.remove(self._ref_datei())
        except OSError:
            pass
        self._ref_knopf()
        self.app.status("Referenzspektrum gelöscht.", 8000)

    # ---------- Split (nur FST4) ----------
    def modus(self, mode):
        fst4 = str(mode).startswith("FST4")
        self.fSplitSpinBox.setVisible(fst4)
        self.fSplitSpinBox.setEnabled(fst4)

    def _split(self, v):
        self.app.E.m["WfSplit"] = int(v)
        if hasattr(self.app, "empfang_einstellen"):
            self.app.empfang_einstellen()

    def _bis(self, an):
        m = self.app.E.m
        m["WfBisAn"], m["WfBis"] = bool(an), self.sbBis.value()
        self.widePlot.bis = self.sbBis.value() if an else None
        self.sbBis.setEnabled(an)
        self.bppSpinBox.setEnabled(not an)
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

    def rufzeichen(self, call, df, t_ms, kat, land="", fahne=None):
        self.widePlot.rufzeichen(call, df, t_ms, kat, land, fahne)

    def marker(self, rx, tx):
        self.widePlot.rx, self.widePlot.tx = rx, tx
        self.widePlot.update()

    def audio(self, d):
        # auch weiterrechnen, solange er nur wegen eines anderen Reiters ausgeblendet ist – sonst fehlt beim
        # Zurückkommen ein Stück
        if not self.isVisible() and not getattr(self.app, "_wf_reiter_weg", False):
            return
        a = array("h")
        a.frombytes(base64.b64decode(d["pcm"]))
        self.widePlot.samples(a.tolist(), d.get("t", 0))

    def closeEvent(self, e):
        self.app.E.m["WfFenster"] = bytes(self.saveGeometry().toBase64()).decode()
        self.app.E.m["WfControls"] = self.cbControls.isChecked()
        super().closeEvent(e)
