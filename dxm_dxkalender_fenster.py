# -*- coding: utf-8 -*-
"""Fenster „DX-Kalender“: alle angekündigten DX-Expeditionen aus NG3K, IZ5CML und eigenen ICS-Quellen."""
import datetime

from PyQt5.QtCore import QUrl, Qt
from PyQt5.QtGui import QColor, QDesktopServices
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout)

import dxm_dxkalender as K

FARBE = {"läuft": "#16a34a", "bald": "#d97706", "später": "#64748b", "vorbei": "#94a3b8"}


class _Datum(QTableWidgetItem):
    def __lt__(self, other):
        return (self.data(Qt.UserRole) or "") < (other.data(Qt.UserRole) or "")


def _d(iso):
    return iso[8:10] + "." + iso[5:7] + "." + iso[:4] if iso else ""


class KalenderFenster(QDialog):
    def __init__(self, app, eltern=None):
        super().__init__(eltern)
        self.app = app
        self.k = app.dxkalender
        self.setWindowTitle("DX-Kalender – angekündigte DX-Expeditionen")
        self.resize(1100, 620)
        v = QVBoxLayout(self)
        z = QHBoxLayout()
        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Suchen: Rufzeichen, Land, Info …")
        self.suche.setClearButtonEnabled(True)
        self.suche.textChanged.connect(self.fuellen)
        self.filter = QComboBox()
        for code, text in (("aktuell", "laufend und kommend"), ("laeuft", "nur laufend"),
                           ("bald", "laufend und nächste 14 Tage"), ("alle", "alle, auch vorbei")):
            self.filter.addItem(text, code)
        self.filter.currentIndexChanged.connect(self.fuellen)
        z.addWidget(self.suche, 1)
        z.addWidget(self.filter)
        neu = QPushButton("Jetzt aktualisieren")
        neu.clicked.connect(self.k.laden)
        z.addWidget(neu)
        v.addLayout(z)
        self.tab = QTableWidget(0, 8)
        self.tab.setHorizontalHeaderLabels(["Status", "Rufzeichen", "Land", "von", "bis", "QSL", "Info", "Quelle"])
        self.tab.verticalHeader().hide()
        self.tab.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tab.setSelectionBehavior(QTableWidget.SelectRows)
        self.tab.setSortingEnabled(True)
        hh = self.tab.horizontalHeader()
        for i in range(8):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.Stretch)
        self.tab.setWordWrap(False)
        self.tab.cellDoubleClicked.connect(self._oeffnen)
        self.tab.setToolTip("Doppelklick: Webseite der Expedition öffnen")
        v.addWidget(self.tab, 1)
        self.stand = QLabel("")
        self.stand.setStyleSheet("color:#64748b")
        v.addWidget(self.stand)

        # Quellen
        q = QHBoxLayout()
        q.addWidget(QLabel("Quellen:"))
        self.quellen = QListWidget()
        self.quellen.setMaximumHeight(86)
        self.quellen.itemChanged.connect(self._quelle_gehakt)
        q.addWidget(self.quellen, 1)
        kn = QVBoxLayout()
        b1 = QPushButton("ICS-Adresse hinzufügen …")
        b1.clicked.connect(self._adresse)
        b2 = QPushButton("ICS-Datei vom PC …")
        b2.clicked.connect(self._datei)
        b3 = QPushButton("Quelle entfernen")
        b3.clicked.connect(self._entfernen)
        for b in (b1, b2, b3):
            kn.addWidget(b)
        q.addLayout(kn)
        v.addLayout(q)
        hinweis = QLabel("Laufende Expeditionen kommen automatisch in die Liste „DX-Expeditionen“ (Gesucht & Alarm) "
                         "und gehen nach dem Ende wieder heraus. Abfrage höchstens alle 12 Stunden.")
        hinweis.setWordWrap(True)
        hinweis.setStyleSheet("color:#64748b")
        v.addWidget(hinweis)
        self.k.fertig.connect(lambda *_: self.fuellen())
        self._quellen_zeigen()
        self.fuellen()

    def fuellen(self, *_):
        f = self.filter.currentData()
        such = self.suche.text().strip().lower()
        heute = datetime.date.today().isoformat()
        zeilen = []
        for e in self.k.eintraege:
            st = K.status(e, heute)
            if f == "aktuell" and st == "vorbei" or f == "laeuft" and st != "läuft" \
                    or f == "bald" and st not in ("läuft", "bald"):
                continue
            if such and such not in " ".join((e["call"], e["land"], e["info"], e["qsl"])).lower():
                continue
            zeilen.append((st, e))
        self.tab.setSortingEnabled(False)
        self.tab.setRowCount(len(zeilen))
        for r, (st, e) in enumerate(zeilen):
            lk = self.app.cty.lookup(e["call"])
            land = (self.app.cty.name(lk["e"], "de") if lk else "") or e["land"]
            werte = [st, e["call"], land + (" (%s)" % e["iota"] if e["iota"] else ""), e["von"], e["bis"],
                     e["qsl"], e["info"], ", ".join(e["quelle"])]
            for c, w in enumerate(werte):
                it = _Datum(_d(w)) if c in (3, 4) else QTableWidgetItem(w)
                if c in (3, 4):
                    it.setData(Qt.UserRole, w)
                if c == 0:
                    it.setForeground(QColor(FARBE.get(st, "#64748b")))
                    f0 = it.font()
                    f0.setBold(True)
                    it.setFont(f0)
                if c == 1:
                    f1 = it.font()
                    f1.setBold(True)
                    it.setFont(f1)
                    it.setData(Qt.UserRole + 1, e["url"])
                if c == 6:
                    it.setToolTip(w)
                self.tab.setItem(r, c, it)
        self.tab.setSortingEnabled(True)
        if not getattr(self, "_sortiert", False):
            self.tab.sortItems(3, Qt.AscendingOrder)     # zuerst nach Beginn
            self._sortiert = True
        self.stand.setText(self.k.stand_text() + ("  ·  " + "; ".join(self.k.meldungen) if self.k.meldungen else ""))

    def _oeffnen(self, r, _c):
        it = self.tab.item(r, 1)
        url = it.data(Qt.UserRole + 1) if it else ""
        if not url and it:
            url = "https://www.qrz.com/db/" + it.text()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    # ---- Quellen ----
    def _quellen_zeigen(self):
        self.quellen.blockSignals(True)
        self.quellen.clear()
        for q in self.k.quellen():
            it = QListWidgetItem("%s  –  %s" % (q.get("name") or "ICS", q.get("url") or q.get("datei", "")))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if q.get("on", True) else Qt.Unchecked)
            self.quellen.addItem(it)
        self.quellen.blockSignals(False)

    def _quelle_gehakt(self, it):
        i = self.quellen.row(it)
        self.k.quellen()[i]["on"] = it.checkState() == Qt.Checked
        self.app.E.speichern()

    def _adresse(self):
        url, ok = QInputDialog.getText(self, "ICS-Adresse", "Adresse eines ICS-Kalenders (https://… .ics):")
        url = (url or "").strip()
        if ok and url.lower().startswith(("http://", "https://", "webcal://")):
            url = "https://" + url[9:] if url.lower().startswith("webcal://") else url
            name = url.split("/")[2] if url.count("/") >= 2 else "ICS"
            self.k.quellen().append({"name": name, "url": url, "art": "ics", "on": True})
            self.app.E.speichern()
            self._quellen_zeigen()
            self.k.laden()

    def _datei(self):
        pfad, _ = QFileDialog.getOpenFileName(self, "ICS-Datei wählen", "", "Kalender (*.ics);;Alle Dateien (*)")
        if pfad:
            import os
            self.k.quellen().append({"name": os.path.basename(pfad), "datei": pfad, "art": "ics", "on": True})
            self.app.E.speichern()
            self._quellen_zeigen()
            self.k.laden()

    def _entfernen(self):
        i = self.quellen.currentRow()
        if i >= 0:
            del self.k.quellen()[i]
            self.app.E.speichern()
            self._quellen_zeigen()
            self.k.laden()
