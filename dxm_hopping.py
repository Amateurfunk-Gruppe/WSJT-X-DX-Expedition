# -*- coding: utf-8 -*-
"""Band-Hopping wie in WS: automatisch reihum über ausgewählte Bänder wechseln (alle 1, 2, 5 … Minuten).

* Gewechselt wird genau zur vollen Minute (Periodenbeginn), wie WSJT-X/WS beim WSPR-Hopping.
* Nie während einer Aussendung, beim Abstimmen, mit „Enable Tx“ oder in einem laufenden QSO.
* Zusatz: auf dem Band bleiben, solange dort in den letzten 2 Minuten eine DX-Expedition oder ein
  gesuchtes Rufzeichen gehört wurde (abschaltbar).
* Menü Werkzeuge → „Band-Hopping“ (an/aus) und „Band-Hopping einstellen …“; unten in der Statuszeile
  steht der nächste Wechsel. Rechtsklick dort: sofort zum nächsten Band."""
import time

from PyQt5.QtCore import QObject, QTimer, Qt
from PyQt5.QtWidgets import (QAction, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QGroupBox, QLabel,
                             QVBoxLayout)

import dxm_zeit

BAENDER = ["160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m"]
KNOPF = {"160m": "pb160", "80m": "pb80", "60m": "pb60", "40m": "pb40", "30m": "pb30", "20m": "pb20", "17m": "pb17",
         "15m": "pb15", "12m": "pb12", "10m": "pb10", "6m": "pb6"}
MINUTEN = (1, 2, 5, 10, 15, 30, 60)


class BandHopping(QObject):
    def __init__(self, app, label):
        super().__init__(app)
        self.app, self.label = app, label
        m = app.E.m
        m.setdefault("HopBaender", ["40m", "30m", "20m", "17m", "15m", "12m", "10m"])
        m.setdefault("HopMinuten", 2)
        m.setdefault("HopBleiben", True)
        self._letzter = None
        self.aktion = QAction("Band-Hopping", app, checkable=True)
        self.aktion.setChecked(bool(m.get("HopAn", False)))
        self.aktion.setToolTip("Automatisch reihum über die gewählten Bänder wechseln (wie WS)")
        self.aktion.toggled.connect(self.umschalten)
        self.einst = QAction("Band-Hopping einstellen …", app)
        self.einst.triggered.connect(self.dialog)
        menue = getattr(app, "menuTools", None)
        if menue is not None:
            menue.addSeparator()
            menue.addAction(self.aktion)
            menue.addAction(self.einst)
        label.setCursor(Qt.PointingHandCursor)
        label.setToolTip("Band-Hopping – Klick: einstellen · Rechtsklick: gleich zum nächsten Band")
        label.mousePressEvent = self._label_klick
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self._takt)
        self.uhr.start(250)
        self._anzeigen()

    # ---------- Einstellungen ----------
    def an(self):
        return self.aktion.isChecked()

    def baender(self):
        return [b for b in BAENDER if b in (self.app.E.m.get("HopBaender") or [])]

    def minuten(self):
        try:
            return max(1, int(self.app.E.m.get("HopMinuten", 2)))
        except (TypeError, ValueError):
            return 2

    def umschalten(self, an):
        self.app.E.m["HopAn"] = bool(an)
        self.app.E.speichern()
        self._letzter = None
        self.app.status("Band-Hopping %s." % ("an" if an else "aus"))
        self._anzeigen()

    # ---------- Ablauf ----------
    def _band(self):
        from dxmonitor import band_of
        return band_of(self.app.dial)

    def naechstes(self):
        liste = self.baender()
        if not liste:
            return None
        b = self._band()
        if b in liste:
            return liste[(liste.index(b) + 1) % len(liste)]
        return liste[0]

    def warum_nicht(self):
        """Grund, jetzt nicht zu wechseln – oder '' wenn gewechselt werden darf."""
        a = self.app
        if getattr(a, "sender", None) is not None and a.sender.laeuft():
            return "es wird gesendet"
        if getattr(a, "tuneButton", None) is not None and a.tuneButton.isChecked():
            return "Abstimmen läuft"
        if getattr(a, "autoButton", None) is not None and a.autoButton.isChecked():
            return "Enable Tx ist an"
        if getattr(a, "qso", None):
            return "QSO läuft"
        if a.E.m.get("HopBleiben", True):
            gehoert = self._gesucht_gehoert()
            if gehoert:
                return "%s gehört" % gehoert
        return ""

    def _gesucht_gehoert(self):
        """DX-Expedition oder gesuchtes Rufzeichen in den letzten 2 Minuten auf diesem Band."""
        karte = getattr(self.app, "karte", None)
        if karte is None:
            return ""
        grenze = time.time() - 120
        band = self._band()
        for call, s in list(karte.stationen.items()):
            if s.get("t", 0) >= grenze and s.get("band") == band:
                if self.app.dx_expedition(call) or self.app.call_gesucht(call):
                    return call
        return ""

    def wechseln(self, ziel=None):
        ziel = ziel or self.naechstes()
        if not ziel or ziel == self._band():
            return
        knopf = getattr(self.app, KNOPF.get(ziel, ""), None)
        try:
            from dxmonitor import log
            log("Band-Hopping: %s → %s" % (self._band(), ziel))
        except Exception:
            pass
        if knopf is not None:
            knopf.click()                       # genau wie ein Klick auf den Bandknopf
        self._anzeigen()

    def _takt(self):
        if not self.an():
            return
        jetzt = dxm_zeit.jetzt()
        periode = self.minuten() * 60
        schluessel = int(jetzt // periode)
        if jetzt - schluessel * periode < 1.0 and self._letzter != schluessel:
            self._letzter = schluessel
            grund = self.warum_nicht()
            if grund:
                try:
                    from dxmonitor import log
                    log("Band-Hopping: bleibe auf %s (%s)" % (self._band(), grund))
                except Exception:
                    pass
            else:
                self.wechseln()
        self._anzeigen()

    def _anzeigen(self):
        if not self.an():
            self.label.hide()
            return
        ziel = self.naechstes()
        if not ziel:
            self.label.setText(" Hopping: keine Bänder gewählt ")
        else:
            periode = self.minuten() * 60
            rest = int(periode - dxm_zeit.jetzt() % periode)
            grund = self.warum_nicht()
            self.label.setText(" Hopping → %s in %d:%02d%s " % (ziel, rest // 60, rest % 60, " (wartet: %s)" % grund if grund else ""))
        self.label.show()

    def _label_klick(self, e):
        if e.button() == Qt.RightButton:
            grund = self.warum_nicht()
            if grund:
                self.app.status("Band-Hopping: jetzt nicht – %s." % grund)
            else:
                self.wechseln()
        else:
            self.dialog()

    # ---------- Dialog ----------
    def dialog(self):
        m = self.app.E.m
        d = QDialog(self.app)
        d.setWindowTitle("Band-Hopping")
        lay = QVBoxLayout(d)
        lay.addWidget(QLabel("Das Programm wechselt reihum über die gewählten Bänder – jeweils zur vollen Minute,\n"
                             "nie beim Senden, Abstimmen, mit „Enable Tx“ oder in einem laufenden QSO."))
        g = QGroupBox("Bänder")
        gl = QGridLayout(g)
        boxen = {}
        for i, b in enumerate(BAENDER):
            cb = QCheckBox(b)
            cb.setChecked(b in (m.get("HopBaender") or []))
            boxen[b] = cb
            gl.addWidget(cb, i // 6, i % 6)
        lay.addWidget(g)
        z = QComboBox()
        for mi in MINUTEN:
            z.addItem("jede Minute" if mi == 1 else "alle %d Minuten" % mi, mi)
        z.setCurrentIndex(max(0, z.findData(self.minuten())))
        lay.addWidget(QLabel("Wechsel:"))
        lay.addWidget(z)
        bleiben = QCheckBox("Auf dem Band bleiben, solange dort eine DX-Expedition oder ein gesuchtes Rufzeichen\n"
                            "gehört wird (letzte 2 Minuten)")
        bleiben.setChecked(bool(m.get("HopBleiben", True)))
        lay.addWidget(bleiben)
        an = QCheckBox("Band-Hopping einschalten")
        an.setChecked(self.an())
        lay.addWidget(an)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        lay.addWidget(bb)
        if d.exec_() != QDialog.Accepted:
            return
        m["HopBaender"] = [b for b in BAENDER if boxen[b].isChecked()]
        m["HopMinuten"] = z.currentData()
        m["HopBleiben"] = bleiben.isChecked()
        self.app.E.speichern()
        self.aktion.setChecked(an.isChecked())
        self._letzter = None
        self._anzeigen()
