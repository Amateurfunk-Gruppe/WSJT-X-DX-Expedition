# -*- coding: utf-8 -*-
"""Reiter „Stationen“ (wie in der ersten Version): Tabelle aller gehörten Stationen mit Fahne,
Land, Kontinent, SNR, Band, Zeit, Locator, Entfernung und Nachricht. SNR-Filter, Suche,
Merkliste (☆) und – als Beta, abschaltbar – False Decodes (lila)."""
import time

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QBrush, QColor, QFont, QIcon, QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import dxm_cty
from widgets.displaytext import de_call_and_grid, GRID_RE, lesbar, ZEIT

SNR_STUFEN = [("all", "Alle", None, None, "alle Signale"), ("strong", "Stark", -10, None, "ab −10 dB"),
              ("mid", "Mittel", -17, -11, "−11 bis −17 dB"), ("weak", "Schwach", -21, -18, "−18 bis −21 dB"),
              ("deep", "Deep", None, -22, "−22 dB und tiefer")]
SPALTEN = ["", "Rufzeichen", "Land", "Kont.", "SNR", "Band", "Mode", "Zeit UTC", "Locator", "km", "Nachricht", "☆"]
KAT_FARBE = {"dxe": "#b91c1c", "me": "#38bdf8", "land": "#f59e0b", "call": "#ec4899", "merk": "#ec4899"}


class ZahlItem(QTableWidgetItem):
    """Sortiert nach Zahl statt nach Text."""
    def __lt__(self, other):
        try:
            return float(self.data(Qt.UserRole)) < float(other.data(Qt.UserRole))
        except (TypeError, ValueError):
            return super().__lt__(other)


class Stationen(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        self.daten = {}             # call -> dict
        self.merk = set(m.get("Merkliste", []))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        leiste = QHBoxLayout()
        leiste.addWidget(QLabel("SNR:"))
        self.snr_gruppe = QButtonGroup(self)
        self.snr_gruppe.setExclusive(True)
        stufe = m.get("StationenSNR", "all")
        for key, name, _, _, tip in SNR_STUFEN:
            b = QPushButton(name)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setProperty("stufe", key)
            b.setChecked(key == stufe)
            self.snr_gruppe.addButton(b)
            leiste.addWidget(b)
        self.snr_gruppe.buttonClicked.connect(lambda b: (m.__setitem__("StationenSNR", b.property("stufe")), self.neu_zeigen()))
        self.cbBand = QCheckBox("nur akt. Band")
        self.cbBand.setChecked(m.get("StationenBand", True))
        self.cbCQ = QCheckBox("nur CQ")
        self.cbCQ.setChecked(m.get("StationenCQ", False))
        self.cbMerk = QCheckBox("nur ☆")
        self.cbMerk.setToolTip("Nur Stationen aus der Merkliste zeigen")
        self.cbFalsch = QCheckBox("False Decodes (Beta)")
        self.cbFalsch.setToolTip("Decodes zeigen, die WSJT-X als wahrscheinlich falsch verwirft (lila, kursiv).\n"
                                 "Meist Phantome, manchmal echte, sehr schwache Signale. Sie lösen nichts aus.")
        self.cbFalsch.setChecked(m.get("FalseDecodes", False))
        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Suche: Rufzeichen, Land, Locator …")
        self.suche.setClearButtonEnabled(True)
        self.suche.setMaximumWidth(260)
        for w in (self.cbBand, self.cbCQ, self.cbMerk, self.cbFalsch):
            w.toggled.connect(self._optionen)
            leiste.addWidget(w)
        self.suche.textChanged.connect(lambda _: self.neu_zeigen())
        leiste.addWidget(self.suche)
        leiste.addStretch(1)
        self.info = QLabel("")
        leiste.addWidget(self.info)
        leeren = QPushButton("Leeren")
        leeren.setToolTip("Tabelle leeren (die Merkliste bleibt)")
        leeren.clicked.connect(self.leeren)
        leiste.addWidget(leeren)
        lay.addLayout(leiste)
        self.t = QTableWidget(0, len(SPALTEN))
        self.t.setHorizontalHeaderLabels(SPALTEN)
        self.t.verticalHeader().setVisible(False)
        self.t.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t.setSelectionMode(QAbstractItemView.SingleSelection)
        self.t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.t.setSortingEnabled(True)
        self.t.setIconSize(QPixmap(24, 18).size())
        self.t.setFont(QFont("Segoe UI", 9))
        h = self.t.horizontalHeader()
        for i in range(len(SPALTEN)):
            h.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(10, QHeaderView.Stretch)
        self.t.sortItems(7, Qt.DescendingOrder)
        self.t.cellDoubleClicked.connect(self._doppelklick)
        self.t.cellClicked.connect(self._klick)
        self.t.setToolTip("Doppelklick: Station übernehmen (wie in Bandaktivität). Klick auf ☆: Merkliste.")
        lay.addWidget(self.t, 1)
        self._icons = {}

    # ---------- Daten ----------
    def _optionen(self, *_):
        m = self.app.E.m
        m["StationenBand"], m["StationenCQ"], m["FalseDecodes"] = (self.cbBand.isChecked(), self.cbCQ.isChecked(),
                                                                   self.cbFalsch.isChecked())
        self.neu_zeigen()

    def neu(self, d, band, falsch=False):
        call, grid = de_call_and_grid(d["msg"])
        if not call or "." in call or call == self.app.my_call:
            return
        grid = grid if GRID_RE.match(grid or "") else ""
        alt = self.daten.get(call)
        if falsch and alt and not alt.get("falsch"):
            return                              # echte Dekodierung nicht durch Phantom überschreiben
        lk = self.app.cty.lookup(call)
        w0 = d["msg"].replace("<", " ").replace(">", " ").split()
        ruft_mich = bool(self.app.my_call and w0 and w0[0] == self.app.my_call)
        if not lk or (ruft_mich and dxm_cty.phantom_anrufer(self.app.cty, call, grid)):
            falsch = True                        # ohne Land / Phantom-Anrufer: wie ein False Decode (lila, nur wenn eingeschaltet)
            if alt and not alt.get("falsch"):
                return
        if grid and lk and self.app.E.m.get("LocatorPruefen", True) and dxm_cty.locator_falsch(self.app.cty, call, grid):
            grid = ""                            # Locator passt nicht zum Land → Entfernung zur Landesmitte
        km = ""
        a = dxm_cty.grid_to_ll(self.app.my_grid)
        p = dxm_cty.grid_to_ll(grid or (alt or {}).get("grid", "")) or ((lk["e"]["lat"], lk["e"]["lon"]) if lk else None)
        if a and p:
            km = int(round(dxm_cty.dist_az(a, p)[0]))
        self.daten[call] = {"call": call, "grid": grid or (alt or {}).get("grid", ""), "snr": int(d["snr"]),
                            "df": int(d["df"]), "band": band, "mode": d.get("mode", "FT8"), "t": d["ts"] / 1000.0,
                            "msg": d["msg"], "lk": lk, "km": km, "falsch": falsch,
                            "cq": d["msg"].startswith(("CQ ", "QRZ ")), "dt": d.get("dt", 0)}
        if self.isVisible():
            self._spaeter()

    def _spaeter(self):
        """Viele Dekodierungen auf einmal: die Tabelle nur einmal neu aufbauen."""
        if not hasattr(self, "_takt"):
            from PyQt5.QtCore import QTimer
            self._takt = QTimer(self)
            self._takt.setSingleShot(True)
            self._takt.timeout.connect(self.neu_zeigen)
        if not self._takt.isActive():
            self._takt.start(400)

    def leeren(self):
        self.daten.clear()
        self.neu_zeigen()

    def _passt(self, s):
        stufe = self.app.E.m.get("StationenSNR", "all")
        _, _, lo, hi, _ = next(x for x in SNR_STUFEN if x[0] == stufe)
        if lo is not None and s["snr"] < lo or hi is not None and s["snr"] > hi:
            return False
        if s["falsch"] and not self.cbFalsch.isChecked():
            return False
        if self.cbBand.isChecked() and s["band"] != self._band():
            return False
        if self.cbCQ.isChecked() and not s["cq"]:
            return False
        if self.cbMerk.isChecked() and s["call"] not in self.merk:
            return False
        m = self.app.E.m
        if s["call"] in m.get("Ignorieren", []):
            return False
        if self.app.gearbeitet_verstecken(s["call"], s["band"], s.get("mode", ""), s.get("msg", "")):
            return False                         # Menü Filter: auf diesem Band schon gearbeitet
        dmin, dmax = int(m.get("DistMin", 0) or 0), int(m.get("DistMax", 0) or 0)
        if (dmin or dmax) and s["km"] == "":
            return False
        if dmin and s["km"] < dmin or dmax and s["km"] > dmax:
            return False
        kont = m.get("Kontinent", "")
        if kont and (not s["lk"] or s["lk"]["cont"] != kont):
            return False
        q = self.suche.text().strip().upper()
        if q:
            land = self.app.cty.name(s["lk"]["e"], self.app.lang).upper() if s["lk"] else ""
            if q not in s["call"] and q not in land and q not in (s["grid"] or ""):
                return False
        return True

    def _band(self):
        from dxmonitor import band_of
        return band_of(self.app.dial)

    def _flagge(self, s):
        code = self.app.cty.flag(s["lk"]["e"]) if s["lk"] else ""
        if code not in self._icons:
            pm = QPixmap()
            data = dxm_cty.flag_bytes(code) if code else None
            if data:
                pm.loadFromData(data, "PNG")
            self._icons[code] = QIcon(pm.scaledToHeight(16, Qt.SmoothTransformation)) if not pm.isNull() else QIcon()
        return self._icons[code]

    def kategorie(self, s):
        if s["call"] in self.merk:
            return "merk"
        if self.app.karte:
            return self.app.karte.kategorie(s)
        return "cq" if s["cq"] else "other"

    def neu_zeigen(self):
        # Spaltenbreiten beim Füllen NICHT laufend anpassen: mit „ResizeToContents“ rechnet Qt nach
        # jeder Zelle alle Zeilen neu durch – bei einigen hundert Stationen hing das Fenster sekundenlang.
        h = self.t.horizontalHeader()
        for i in range(len(SPALTEN)):
            if i != 10:
                h.setSectionResizeMode(i, QHeaderView.Interactive)
        self.t.setUpdatesEnabled(False)
        self.t.setSortingEnabled(False)
        zeilen = [s for s in self.daten.values() if self._passt(s)]
        self.t.setRowCount(len(zeilen))
        dunkel = bool(self.app.E.m.get("Dunkel"))
        import dxm_farben as F
        grund = QColor(F.d("nachrichten")) if dunkel else QColor("#ffffff")
        for r, s in enumerate(zeilen):
            land = self.app.cty.name(s["lk"]["e"], self.app.lang) if s["lk"] else ""
            kont = s["lk"]["cont"] if s["lk"] else ""
            werte = ["", s["call"], land, kont, "%+d" % s["snr"], s["band"], s["mode"],
                     time.strftime("%H:%M:%S", time.gmtime(s["t"])), s["grid"], str(s["km"]), s["msg"],
                     "★" if s["call"] in self.merk else "☆"]
            sort = [land, s["call"], land, kont, s["snr"], s["band"], s["mode"], s["t"], s["grid"],
                    s["km"] if s["km"] != "" else -1, s["msg"], 1 if s["call"] in self.merk else 0]
            kat = self.kategorie(s)
            bg = QColor(KAT_FARBE[kat]) if kat in KAT_FARBE else None
            for c, (w, so) in enumerate(zip(werte, sort)):
                it = ZahlItem(w) if c in (4, 7, 9, 11) else QTableWidgetItem(w)
                it.setData(Qt.UserRole, so)
                if c == 0:
                    it.setIcon(self._flagge(s))
                    it.setToolTip(self.app.land_tooltip(s["call"]))
                if c == 1:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if s["falsch"]:
                    f = it.font()
                    f.setItalic(True)
                    it.setFont(f)
                    it.setForeground(QBrush(lesbar(QColor("#a855f7"), grund)))
                    it.setToolTip("FALSE DECODE – wahrscheinlich falsch, Beta")
                elif bg is not None:
                    it.setBackground(QBrush(bg))
                    it.setForeground(QBrush(lesbar(None, bg)))
                if c in (4, 9):
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                if c == 11:
                    it.setTextAlignment(Qt.AlignCenter)
                    it.setToolTip("Klick: in die Merkliste / aus der Merkliste")
                self.t.setItem(r, c, it)
        self.t.setSortingEnabled(True)
        for i in range(len(SPALTEN)):
            if i != 10:
                self.t.resizeColumnToContents(i)
        self.t.setUpdatesEnabled(True)
        echt = sum(1 for s in self.daten.values() if not s["falsch"])
        weg = sum(1 for s in self.daten.values() if not s["falsch"]
                  and self.app.gearbeitet_verstecken(s["call"], s["band"], s.get("mode", ""), s.get("msg", "")))
        self.info.setText("%d von %d Stationen" % (len(zeilen), echt) + (" (%d gearbeitete ausgeblendet)" % weg if weg else ""))

    def showEvent(self, e):
        super().showEvent(e)
        self.neu_zeigen()

    # ---------- Bedienung ----------
    def _call_in_zeile(self, row):
        it = self.t.item(row, 1)
        return it.text() if it else ""

    def _klick(self, row, col):
        if col != 11:
            return
        call = self._call_in_zeile(row)
        if call in self.merk:
            self.merk.discard(call)
        else:
            self.merk.add(call)
        self.app.E.m["Merkliste"] = sorted(self.merk)
        self.app.E.speichern()
        self.neu_zeigen()

    def _doppelklick(self, row, col):
        if col == 11:
            return
        s = self.daten.get(self._call_in_zeile(row))
        if not s:
            return
        a = self.app
        sperre = a.cq_dx_gesperrt(s.get("msg", ""))
        if sperre:
            a.cq_dx_hinweis(s["call"], sperre)
            return
        a.dxCallEntry.setText(s["call"])
        a.dxGridEntry.setText(s["grid"])
        a.rapport_setzen(s["snr"])
        a.RxFreqSpinBox.setValue(s["df"])
        if not a.cbHoldTxFreq.isChecked():
            a.TxFreqSpinBox.setValue(s["df"])
        a.genStdMsgs()
        zeile = "%s %3d %4.1f %4d ~  %s" % (time.strftime(ZEIT, time.gmtime(s["t"])), s["snr"], s["dt"], s["df"], s["msg"])
        a.nach_doppelklick(zeile, s["msg"])
        a.status("%s übernommen." % s["call"])
