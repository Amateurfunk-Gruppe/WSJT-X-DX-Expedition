# -*- coding: utf-8 -*-
"""Reiter „Logbuch“: alle QSOs aus deinem Log (wsjtx_log.adi von WS – nur gelesen, nie verändert).
Suche, Filter nach Band/Mode/Jahr, Statistik (QSOs, DXCC, Bänder), Fahne und Land,
Doppelklick = Rufzeichen übernehmen, rechte Maustaste = QRZ.com / auf der Karte zeigen."""
import os
import time

from PyQt5.QtCore import Qt, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QIcon, QPixmap
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                             QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import dxm_cty

SPALTEN = ["Datum", "UTC", "Rufzeichen", "Land", "Band", "Frequenz", "Mode", "Gesendet", "Empfangen",
           "Locator", "km", "Name", "Kommentar", "LoTW", ""]
SP_WEG = len(SPALTEN) - 1               # letzte Spalte: ✕ zum Löschen einzelner QSOs
BAND_ORDNUNG = ["2190m", "630m", "160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m",
                "4m", "2m", "70cm", "23cm"]


class Zahl(QTableWidgetItem):
    """Zahlen richtig sortieren."""
    def __lt__(self, o):
        try:
            return float(self.data(Qt.UserRole)) < float(o.data(Qt.UserRole))
        except (TypeError, ValueError):
            return super().__lt__(o)


class Logbuch(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.qsos = []
        self.geladen = False
        self._icons = {}
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        z = QHBoxLayout()
        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Suchen: Rufzeichen, Land, Locator, Name …")
        self.suche.setClearButtonEnabled(True)
        self.suche.textChanged.connect(self.zeigen)
        self.band = QComboBox()
        self.mode = QComboBox()
        self.jahr = QComboBox()
        for c in (self.band, self.mode, self.jahr):
            c.currentIndexChanged.connect(self.zeigen)
        from PyQt5.QtWidgets import QCheckBox
        self.ohne_cb = QCheckBox("CB-Funk (11 m) ausblenden")
        self.ohne_cb.setToolTip("Einträge auf 26,9–27,5 MHz (CB-Funk) nicht zeigen und nicht mitzählen")
        self.ohne_cb.setChecked(bool(self.app.E.m.get("LogOhneCB", True)))
        self.ohne_cb.toggled.connect(lambda an: (self.app.E.m.__setitem__("LogOhneCB", an), self.zeigen()))
        self.cb_weg = QPushButton("CB-QSOs löschen …")
        self.cb_weg.setToolTip("Alle CB-Funk-QSOs (11 m) und QSOs mit einem anderen eigenen Rufzeichen (z. B. dem\n"
                               "CB-Rufzeichen) aus dem Log löschen. Vorher wird eine Sicherung angelegt.")
        self.cb_weg.clicked.connect(self.cb_loeschen)
        self.cb_weg.hide()
        self.weg = QPushButton("Löschen …")
        self.weg.setToolTip("Markierte QSOs aus dem Log löschen (vorher wird eine Sicherung angelegt)")
        self.weg.clicked.connect(self.loeschen)
        self.plus = QPushButton("＋ QSO eintragen")
        self.plus.setStyleSheet("QPushButton{background:#16a34a; color:#ffffff; font-weight:bold; border-radius:4px; padding:3px 12px}"
                                "QPushButton:hover{background:#22c55e}")
        self.plus.setToolTip("Ein QSO von Hand ins Logbuch eintragen.\n"
                             "Oben in der Liste: QSOs der letzten 24 Stunden, bei denen 73 oder RR73 gesendet oder empfangen wurde\n"
                             "und die noch fehlen – "
                             "Rufzeichen, Rapporte, Locator, Zeit und Band sind dann schon ausgefüllt.")
        self.plus.clicked.connect(self._plus_menue)
        neu = QPushButton("Neu laden")
        neu.clicked.connect(lambda: self.laden(True))
        exp = QPushButton("Exportieren …")
        exp.clicked.connect(self.app.log_export)
        up = QPushButton("Hochladen …")
        up.clicked.connect(self.app.log_upload)
        druck = QPushButton("Drucken …")
        druck.setToolTip("Das Logbuch so drucken, wie es gerade angezeigt wird (Suche, Filter, Sortierung).\n"
                         "Erst kommt eine Vorschau. Pfeil: auch als PDF-Datei speichern.")
        dm = QMenu(druck)
        dm.addAction("Drucken mit Vorschau …", self.drucken)
        dm.addAction("Als PDF speichern …", lambda: self.drucken(pdf=True))
        druck.setMenu(dm)
        z.addWidget(self.suche, 3)
        for t, c in (("Band:", self.band), ("Mode:", self.mode), ("Jahr:", self.jahr)):
            z.addWidget(QLabel(t))
            z.addWidget(c)
        z.addWidget(self.ohne_cb)
        z.addWidget(self.cb_weg)
        z.addStretch(1)
        for b in (self.plus, self.weg, neu, exp, up, druck):
            z.addWidget(b)
        v.addLayout(z)
        self.stat = QLabel()
        self.stat.setTextFormat(Qt.RichText)
        v.addWidget(self.stat)
        self.tab = QTableWidget(0, len(SPALTEN))
        self.tab.setHorizontalHeaderLabels(SPALTEN)
        self.tab.verticalHeader().hide()
        self.tab.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tab.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tab.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tab.setAlternatingRowColors(True)
        self.tab.setSortingEnabled(True)
        self.tab.setWordWrap(False)
        k = self.tab.horizontalHeader()
        k.setSectionResizeMode(QHeaderView.Interactive)
        k.setStretchLastSection(False)
        k.setSectionResizeMode(12, QHeaderView.Stretch)         # Kommentar füllt den Rest
        k.setSectionResizeMode(SP_WEG, QHeaderView.Fixed)
        self.tab.setColumnWidth(SP_WEG, 34)
        self.tab.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tab.customContextMenuRequested.connect(self._menu)
        self.tab.cellDoubleClicked.connect(self._doppelklick)
        v.addWidget(self.tab, 1)
        self.pfad_label = QLabel()
        self.pfad_label.setStyleSheet("color:#8a94a6")
        v.addWidget(self.pfad_label)

    # ---------- Daten ----------
    def showEvent(self, e):
        super().showEvent(e)
        if not self.geladen:
            self.laden()

    def laden(self, neu=False):
        import dxm_export
        pfad = getattr(self.app, "log_pfad", "") or ""
        recs, _ = dxm_export.lesen(pfad)
        self.qsos = [self._aufbereiten(r) for r in recs if r.get("CALL")]
        self.geladen = True
        self.cb_weg.setVisible(bool(self._nicht_amateurfunk()))
        self._filter_fuellen()
        self.zeigen()
        if pfad:
            st = time.strftime("%d.%m.%Y %H:%M", time.localtime(os.path.getmtime(pfad))) if os.path.isfile(pfad) else "–"
            self.pfad_label.setText("Log: %s  (Stand %s – wird nur gelesen)" % (pfad, st))
        else:
            self.pfad_label.setText("Kein Log gefunden (Einstellungen → Log in WS).")

    def neues_qso(self, rec):
        """Vom Log-Beobachter: ein QSO kam dazu (auch aus WS)."""
        if not self.geladen or not rec.get("CALL"):
            return
        self.qsos.append(self._aufbereiten(rec))
        self._filter_fuellen()
        if self.qsos[-1]["cb"]:
            self.cb_weg.show()
        self.zeigen()

    def _aufbereiten(self, r):
        call = r.get("CALL", "").upper()
        lk = self.app.cty.lookup(call)
        d, t = r.get("QSO_DATE", ""), (r.get("TIME_ON", "") + "000000")[:6]
        grid = r.get("GRIDSQUARE", "")
        km = None
        a = dxm_cty.grid_to_ll(self.app.my_grid)
        p = dxm_cty.grid_to_ll(grid) if grid else ((lk["e"]["lat"], lk["e"]["lon"]) if lk else None)
        if a and p:
            km = dxm_cty.dist_az(a, p)[0]
        try:
            mhz = float(r.get("FREQ", "") or 0)
        except ValueError:
            mhz = 0.0
        band = r.get("BAND", "").lower()
        if not band and 26.9 <= mhz <= 27.5:
            band = "11m"
        return {"r": r, "call": call, "lk": lk, "datum": d, "zeit": t, "band": band, "cb": 26.9 <= mhz <= 27.5 or band == "11m",
                "mode": r.get("SUBMODE") or r.get("MODE", ""), "mhz": mhz, "grid": grid, "km": km,
                "land": self.app.cty.name(lk["e"], "de") if lk else (r.get("COUNTRY", "")),
                "dxcc": self.app.cty.dxcc_key(lk["e"]) if lk else "",
                "lotw": r.get("LOTW_QSL_RCVD", "") or ("gesendet" if r.get("LOTW_QSL_SENT", "") == "Y" else "")}

    def _filter_fuellen(self):
        for box, werte, alle in ((self.band, sorted({q["band"] for q in self.qsos if q["band"]},
                                                     key=lambda b: BAND_ORDNUNG.index(b) if b in BAND_ORDNUNG else 99), "alle Bänder"),
                                 (self.mode, sorted({q["mode"] for q in self.qsos if q["mode"]}), "alle"),
                                 (self.jahr, sorted({q["datum"][:4] for q in self.qsos if q["datum"]}, reverse=True), "alle")):
            alt = box.currentData()
            box.blockSignals(True)
            box.clear()
            box.addItem(alle, "")
            for w in werte:
                box.addItem(w, w)
            i = box.findData(alt)
            box.setCurrentIndex(i if i >= 0 else 0)
            box.blockSignals(False)

    def _flagge(self, lk):
        code = self.app.cty.flag(lk["e"]) if lk else ""
        if code not in self._icons:
            pm = QPixmap()
            data = dxm_cty.flag_bytes(code) if code else None
            if data:
                pm.loadFromData(data, "PNG")
            self._icons[code] = QIcon(pm.scaledToHeight(13, Qt.SmoothTransformation)) if not pm.isNull() else QIcon()
        return self._icons[code]

    # ---------- Anzeige ----------
    def zeigen(self, *_):
        q = self.suche.text().strip().upper()
        b, m, j = self.band.currentData(), self.mode.currentData(), self.jahr.currentData()
        ohne_cb = self.ohne_cb.isChecked()
        liste = [x for x in self.qsos
                 if not (ohne_cb and x["cb"]) and (not b or x["band"] == b) and (not m or x["mode"] == m) and (not j or x["datum"].startswith(j))
                 and (not q or q in x["call"] or q in x["land"].upper() or q in x["grid"].upper()
                      or q in x["r"].get("NAME", "").upper() or q in x["r"].get("COMMENT", "").upper())]
        liste.sort(key=lambda x: x["datum"] + x["zeit"], reverse=True)
        zaehl = {}
        for x in self.qsos:
            k = (x["call"], x["datum"], x["band"])
            zaehl[k] = zaehl.get(k, 0) + 1
        self.tab.setSortingEnabled(False)
        self.tab.setRowCount(len(liste))
        for i, x in enumerate(liste):
            r = x["r"]
            d = x["datum"]
            werte = ["%s.%s.%s" % (d[6:8], d[4:6], d[:4]) if len(d) == 8 else d,
                     "%s:%s" % (x["zeit"][:2], x["zeit"][2:4]), x["call"], x["land"], x["band"],
                     ("%.6f" % x["mhz"]).replace(".", ",") if x["mhz"] else "", x["mode"],
                     r.get("RST_SENT", ""), r.get("RST_RCVD", ""), x["grid"],
                     format(int(round(x["km"])), ",").replace(",", ".") if x["km"] is not None else "",
                     r.get("NAME", ""), r.get("COMMENT", ""), x["lotw"]]
            for s, w in enumerate(werte):
                it = Zahl(w) if s in (0, 5, 10) else QTableWidgetItem(w)
                if s == 0:
                    it.setData(Qt.UserRole, int(d + x["zeit"]) if (d + x["zeit"]).isdigit() else 0)
                    import dxm_logdatei
                    it.setData(Qt.UserRole + 1, dxm_logdatei.schluessel(r))
                elif s == 5:
                    it.setData(Qt.UserRole, x["mhz"])
                elif s == 10:
                    it.setData(Qt.UserRole, x["km"] if x["km"] is not None else -1)
                if s == 2:
                    it.setIcon(self._flagge(x["lk"]))
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                if s == 13 and w == "Y":
                    it.setText("bestätigt")
                    it.setForeground(QColor("#16a34a"))
                if s in (4, 5, 7, 8, 10):
                    it.setTextAlignment(Qt.AlignCenter if s != 5 and s != 10 else Qt.AlignRight | Qt.AlignVCenter)
                if s == 2 and zaehl.get((x["call"], x["datum"], x["band"]), 0) > 1:
                    it.setBackground(QColor("#f59e0b"))
                    it.setForeground(QColor("#111111"))
                    it.setToolTip("Doppelt: %s steht am gleichen Tag auf %s mehrmals im Log" % (x["call"], x["band"]))
                self.tab.setItem(i, s, it)
            weg = QPushButton("✕")
            weg.setToolTip("Dieses QSO löschen")
            weg.setFixedWidth(28)
            weg.setStyleSheet("QPushButton{color:#dc2626; font-weight:bold; border:none; background:transparent}"
                              "QPushButton:hover{color:#ffffff; background:#dc2626; border-radius:3px}")
            weg.clicked.connect(lambda _=False, k=self.tab.item(i, 0).data(Qt.UserRole + 1): self.loeschen(einzeln=k))
            self.tab.setCellWidget(i, SP_WEG, weg)
        self.tab.setSortingEnabled(True)
        if not getattr(self, "_sortiert", False):
            self.tab.sortByColumn(0, Qt.DescendingOrder)        # neueste oben
            self._sortiert = True
        if not getattr(self, "_breiten", False) and liste:
            self.tab.resizeColumnsToContents()
            self._breiten = True
        # Statistik
        dxcc = {x["dxcc"] for x in liste if x["dxcc"]}
        baender = {x["band"] for x in liste if x["band"]}
        calls = {x["call"] for x in liste}
        weit = max((x for x in liste if x["km"] is not None), key=lambda x: x["km"], default=None)
        lotw = sum(1 for x in liste if x["r"].get("LOTW_QSL_RCVD", "") == "Y")
        self.stat.setText(
            "<b>%d</b> QSOs &nbsp;·&nbsp; <b>%d</b> Rufzeichen &nbsp;·&nbsp; <b>%d</b> DXCC-Gebiete &nbsp;·&nbsp; "
            "<b>%d</b> Bänder &nbsp;·&nbsp; LoTW bestätigt: <b>%d</b>%s%s"
            % (len(liste), len(calls), len(dxcc), len(baender), lotw,
               (" &nbsp;·&nbsp; weitestes: <b>%s</b> (%s km)" % (weit["call"], format(int(weit["km"]), ",").replace(",", ".")))
               if weit else "",
               " &nbsp;<span style='color:#8a94a6'>(von %d im Log)</span>" % len(self.qsos) if len(liste) != len(self.qsos) else ""))

    # ---------- Drucken ----------
    def _druck_html(self):
        import html as H
        spalten = [s for s in range(SP_WEG) if not self.tab.isColumnHidden(s)]
        # Name und Kommentar nur, wenn etwas drinsteht
        leer = {s for s in (11, 12) if not any((self.tab.item(i, s) and self.tab.item(i, s).text())
                                                 for i in range(self.tab.rowCount()))}
        spalten = [s for s in spalten if s not in leer]
        filt = []
        if self.suche.text().strip():
            filt.append("Suche „%s“" % self.suche.text().strip())
        for t, c in (("Band", self.band), ("Mode", self.mode), ("Jahr", self.jahr)):
            if c.currentData():
                filt.append("%s %s" % (t, c.currentText()))
        if self.ohne_cb.isChecked():
            filt.append("ohne CB-Funk")
        ich = getattr(self.app, "my_call", "") or ""
        grid = getattr(self.app, "my_grid", "") or ""
        stat = self.stat.text()
        k = ["<html><body style='font-family:Segoe UI, Arial; font-size:8pt'>",
             "<table width='100%%' cellspacing='0' cellpadding='0'><tr>"
             "<td><span style='font-size:15pt; font-weight:bold'>Logbuch %s</span>"
             "<span style='font-size:10pt; color:#555'>&nbsp;&nbsp;Locator %s</span></td>"
             "<td align='right' style='color:#555'>gedruckt am %s<br>WSJT-X DX Expedition</td></tr></table>"
             % (H.escape(ich), H.escape(grid), time.strftime("%d.%m.%Y %H:%M")),
             "<p style='margin:4px 0 2px 0'>%s</p>" % stat,
             "<p style='margin:0 0 6px 0; color:#555'>%s</p>" % H.escape(" · ".join(filt) if filt else "alle Einträge"),
             "<table width='100%' cellspacing='0' cellpadding='3' border='0' style='border-collapse:collapse'>",
             "<thead><tr>" + "".join("<th align='left' style='background:#16a34a; color:#ffffff; font-weight:bold'>%s</th>"
                                       % H.escape(SPALTEN[s]) for s in spalten) + "</tr></thead><tbody>"]
        for i in range(self.tab.rowCount()):
            bg = "#ffffff" if i % 2 == 0 else "#eef2f0"
            zellen = []
            for s in spalten:
                it = self.tab.item(i, s)
                t = H.escape(it.text()) if it else ""
                if s == 2:
                    t = "<b>%s</b>" % t
                if s == 13 and t in ("N", "R", "I"):
                    t = ""
                if s == 13 and t == "bestätigt":
                    t = "<span style='color:#15803d'>bestätigt</span>"
                ausr = " align='right'" if s in (5, 10) else (" align='center'" if s in (4, 7, 8) else "")
                zellen.append("<td%s style='background:%s; border-bottom:1px solid #d6dbe3'>%s</td>" % (ausr, bg, t))
            k.append("<tr>%s</tr>" % "".join(zellen))
        k.append("</tbody></table></body></html>")
        return "".join(k)

    def drucken(self, pdf=False):
        from PyQt5.QtGui import QPageLayout, QPageSize, QTextDocument
        from PyQt5.QtCore import QMarginsF
        from PyQt5.QtPrintSupport import QPrinter, QPrintPreviewDialog
        from PyQt5.QtWidgets import QFileDialog, QMessageBox
        if not self.tab.rowCount():
            QMessageBox.information(self, "Logbuch drucken", "Es werden gerade keine QSOs angezeigt – nichts zu drucken.")
            return
        drucker = QPrinter(QPrinter.HighResolution)
        drucker.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Landscape,
                                          QMarginsF(12, 12, 12, 12), QPageLayout.Millimeter))
        drucker.setDocName("Logbuch %s" % (getattr(self.app, "my_call", "") or ""))
        html = self._druck_html()

        def malen(p):
            doc = QTextDocument()
            doc.setHtml(html)
            doc.print_(p)          # Seitenzahlen unten setzt Qt selbst
        if pdf:
            desktop = os.path.join(os.path.expanduser("~"), "Desktop")
            vorschlag = os.path.join(desktop if os.path.isdir(desktop) else os.path.expanduser("~"),
                                     "Logbuch_%s_%s.pdf" % ((getattr(self.app, "my_call", "") or "").replace("/", "-"),
                                                            time.strftime("%Y-%m-%d")))
            ziel, _ = QFileDialog.getSaveFileName(self, "Logbuch als PDF speichern", vorschlag, "PDF-Datei (*.pdf)")
            if not ziel:
                return
            drucker.setOutputFormat(QPrinter.PdfFormat)
            drucker.setOutputFileName(ziel)
            malen(drucker)
            self.app.status("Logbuch als PDF gespeichert: %s" % ziel, 8000)
            return
        dlg = QPrintPreviewDialog(drucker, self)
        dlg.setWindowTitle("Logbuch drucken – Vorschau")
        dlg.resize(1200, 850)
        dlg.paintRequested.connect(malen)
        dlg.exec_()

    # ---------- Bedienung ----------
    def _zeile_call(self, zeile):
        it = self.tab.item(zeile, 2)
        return it.text() if it else ""

    def _doppelklick(self, zeile, _):
        call = self._zeile_call(zeile)
        x = next((q for q in self.qsos if q["call"] == call), None)
        if call and hasattr(self.app, "karte"):
            self.app.karte.dx_setzen(call, x["grid"] if x else "")

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete:
            self.loeschen()
        else:
            super().keyPressEvent(e)

    def loeschen(self, einzeln=None):
        from PyQt5.QtWidgets import QMessageBox
        if einzeln is not None:
            zeilen = [z for z in range(self.tab.rowCount())
                      if self.tab.item(z, 0) and self.tab.item(z, 0).data(Qt.UserRole + 1) == einzeln]
        else:
            zeilen = sorted({i.row() for i in self.tab.selectedIndexes()})
        if not zeilen:
            QMessageBox.information(self, "Logbuch", "Bitte zuerst die QSOs markieren, die gelöscht werden sollen "
                                                     "(Strg- oder Umschalt-Taste für mehrere).")
            return
        keys, namen = [], []
        for z in zeilen:
            it = self.tab.item(z, 0)
            if it is None:
                continue
            keys.append(it.data(Qt.UserRole + 1))
            namen.append("%s  %s %s  %s" % (self.tab.item(z, 2).text(), it.text(), self.tab.item(z, 1).text(),
                                            self.tab.item(z, 4).text()))
        liste = "\n".join(namen[:12]) + ("\n… und %d weitere" % (len(namen) - 12) if len(namen) > 12 else "")
        if QMessageBox.question(self, "QSOs löschen",
                                "Diese %d QSO(s) endgültig aus deinem Log löschen?\n\n%s\n\n"
                                "Die Log-Datei wird geändert (auch für WS). Vorher wird eine Sicherung angelegt."
                                % (len(keys), liste), QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            n, gesichert = self.app.log_loeschen(keys)
        except Exception as ex:
            QMessageBox.warning(self, "Logbuch", "Löschen hat nicht geklappt:\n\n%s" % ex)
            return
        self.laden()
        if n:
            QMessageBox.information(self, "Logbuch", "%d QSO(s) gelöscht.\n\nSicherung der vorigen Log-Datei:\n%s" % (n, gesichert))

    def _nicht_amateurfunk(self):
        """CB-Funk (11 m) und QSOs mit einem anderen eigenen Rufzeichen als dem Amateurfunk-Rufzeichen."""
        import dxm_log
        mein = getattr(self.app, "my_call", "") or ""
        return [x for x in self.qsos if x["cb"] or not dxm_log.amateurfunk(x["r"], mein)]

    def cb_loeschen(self):
        from PyQt5.QtWidgets import QMessageBox
        import dxm_logdatei
        weg = sorted(self._nicht_amateurfunk(), key=lambda x: x["datum"] + x["zeit"])
        if not weg:
            QMessageBox.information(self, "Logbuch", "Im Log sind keine CB-QSOs.")
            self.cb_weg.hide()
            return
        eigene = sorted({(x["r"].get("STATION_CALLSIGN") or x["r"].get("OPERATOR") or "").upper() for x in weg} - {""})
        namen = []
        for x in weg:
            d = x["datum"]
            namen.append("%s  %s  %-10s %s %s" % ("%s.%s.%s" % (d[6:8], d[4:6], d[:4]) if len(d) == 8 else d,
                                                  "%s:%s" % (x["zeit"][:2], x["zeit"][2:4]), x["call"],
                                                  x["band"] or (("%.3f MHz" % x["mhz"]) if x["mhz"] else ""), x["mode"]))
        liste = "\n".join(namen[:12]) + ("\n… und %d weitere" % (len(namen) - 12) if len(namen) > 12 else "")
        mein = getattr(self.app, "my_call", "") or ""
        if QMessageBox.question(
                self, "CB-QSOs löschen",
                "Diese %d QSO(s) endgültig aus deinem Log löschen?\n\n"
                "Es sind CB-Funk-QSOs (11 m)%s.%s\n\n%s\n\n"
                "Die Log-Datei wird geändert (auch für WS). Vorher wird eine Sicherung angelegt."
                % (len(weg),
                   " bzw. QSOs mit dem eigenen Rufzeichen %s" % ", ".join(eigene) if eigene else "",
                   " Deine QSOs als %s bleiben." % mein if mein else "", liste),
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            n, gesichert = self.app.log_loeschen([dxm_logdatei.schluessel(x["r"]) for x in weg])
        except Exception as ex:
            QMessageBox.warning(self, "Logbuch", "Löschen hat nicht geklappt:\n\n%s" % ex)
            return
        self.laden()
        if n:
            QMessageBox.information(self, "Logbuch", "%d CB-QSO(s) gelöscht.\n\nSicherung der vorigen Log-Datei:\n%s"
                                    % (n, gesichert))

    def _plus_menue(self):
        m = QMenu(self)
        offen = self.app.offene_qsos()
        if offen:
            t = m.addAction("Noch nicht im Logbuch (letzte 24 Std., mit 73 / RR73):")
            t.setEnabled(False)
            for rec in offen[:15]:
                txt = "%s   %s:%s UTC   %s   gesendet %s / empfangen %s%s" % (
                    rec["CALL"], rec["TIME_OFF"][:2], rec["TIME_OFF"][2:4], rec["BAND"],
                    rec["RST_SENT"] or "–", rec["RST_RCVD"] or "–", "" if rec["_vollstaendig"] else "   (unvollständig)")
                m.addAction(txt, lambda r=rec: self.app.qso_nachtragen(rec=r))
            m.addSeparator()
        dx = self.app.dxCallEntry.text().strip().upper()
        if dx:
            m.addAction("QSO mit %s (DX Call) eintragen …" % dx, lambda: self.app.qso_nachtragen(call=dx))
        m.addAction("Leeres QSO eintragen …", lambda: self.app.qso_nachtragen(rec=None, call=""))
        m.exec_(self.plus.mapToGlobal(self.plus.rect().bottomLeft()))

    def _menu(self, pos):
        zeile = self.tab.rowAt(pos.y())
        if zeile < 0:
            return
        call = self._zeile_call(zeile)
        m = QMenu(self)
        m.addAction("%s übernehmen (DX Call)" % call, lambda: self._doppelklick(zeile, 0))
        m.addAction("%s auf QRZ.com" % call,
                    lambda: QDesktopServices.openUrl(QUrl("https://www.qrz.com/db/" + call.split("/")[0])))
        m.addAction("Alle QSOs mit %s zeigen" % call, lambda: self.suche.setText(call))
        m.addSeparator()
        n = len({i.row() for i in self.tab.selectedIndexes()}) or 1
        m.addAction("%d markierte(s) QSO löschen …" % n if n > 1 else "Dieses QSO löschen …", self.loeschen)
        m.exec_(self.tab.viewport().mapToGlobal(pos))
