# -*- coding: utf-8 -*-
"""Reiter „QRZ“: das öffentliche QRZ.com-Logbuch eines Rufzeichens ansehen.

Liest dieselbe Seite, die QRZ.com zum Einbinden in eigene Webseiten anbietet
(https://logbook.qrz.com/lbstat/<RUFZEICHEN>/ – die letzten QSOs und die Gesamtzahlen),
und zeigt sie als Tabelle im Stil des Programms: Fahnen und deutsche Ländernamen aus der cty.dat,
bestätigte QSOs mit Stern. Doppelklick auf eine Zeile zeigt das Logbuch dieser Station.
Kein Abo und keine Anmeldung nötig; es wird nur abgerufen, wenn der Reiter offen ist oder man es anstößt."""
import html
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from PyQt5.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QDesktopServices, QFont, QIcon, QPixmap, QRegularExpressionValidator
from PyQt5.QtCore import QRegularExpression
from PyQt5.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

import dxm_cty
import dxm_i18n

ADRESSE = "https://logbook.qrz.com/lbstat/%s/"
QRZ_SEITE = "https://www.qrz.com/db/%s"
SPALTEN = ["★", "Rufzeichen", "Datum", "Band", "Mode", "Locator", "Land", "Name"]
NEU_NACH = 10 * 60              # eigenes Logbuch beim Öffnen des Reiters höchstens alle 10 Minuten neu holen


def _t(text):
    return dxm_i18n.tr(text)


def ua():
    try:
        from version import VERSION
    except Exception:
        VERSION = "1"
    return "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WSJT-X-DX-Expedition/%s" % VERSION


# ---------------------------------------------------------------- Seite lesen (ohne Oberfläche, testbar)
class _Leser(HTMLParser):
    """Tabelle id="lsum": je Zeile Stern (bestätigt), Rufzeichen, Datum, Band, Mode, Locator, Fahne, Land, Name."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_tab = False
        self.tiefe = 0
        self.zeilen = []
        self.zeile = None
        self.zelle = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            if self.in_tab:
                self.tiefe += 1
            elif a.get("id") == "lsum":
                self.in_tab, self.tiefe = True, 0
            return
        if not self.in_tab:
            return
        if tag == "tr":
            self.zeile = []
        elif tag == "td" and self.zeile is not None:
            self.zelle = {"text": "", "bilder": []}
        elif tag == "img" and self.zelle is not None:
            self.zelle["bilder"].append((a.get("src") or "", a.get("title") or ""))

    def handle_endtag(self, tag):
        if tag == "table" and self.in_tab:
            if self.tiefe:
                self.tiefe -= 1
            else:
                self.in_tab = False
            return
        if not self.in_tab:
            return
        if tag == "td" and self.zelle is not None and self.zeile is not None:
            self.zeile.append(self.zelle)
            self.zelle = None
        elif tag == "tr" and self.zeile is not None:
            if self.zeile:
                self.zeilen.append(self.zeile)
            self.zeile = None

    def handle_data(self, data):
        if self.zelle is not None:
            self.zelle["text"] += data


def _sauber(s):
    return re.sub(r"\s+", " ", (s or "").replace("\xa0", " ")).strip()


def lesen(text):
    """HTML der lbstat-Seite → {"qsos": [...], "gesamt": n|None, "bestaetigt": n|None, "kein_logbuch": bool}.
    QSO: {"call", "datum", "band", "mode", "grid", "land", "iso", "name", "bestaetigt"}."""
    p = _Leser()
    p.feed(text or "")
    qsos = []
    for z in p.zeilen:
        if len(z) < 9:
            continue
        iso = ""
        for src, _titel in z[6]["bilder"]:
            m = re.search(r"/flags[^/]*/(?:[^/]+/)*([A-Za-z]{2})\.png", src)
            if m:
                iso = m.group(1).lower()
        qsos.append({"bestaetigt": any("star" in src for src, _x in z[0]["bilder"]),
                     "call": _sauber(z[1]["text"]).upper(), "datum": _sauber(z[2]["text"]), "band": _sauber(z[3]["text"]),
                     "mode": _sauber(z[4]["text"]), "grid": _sauber(z[5]["text"]), "iso": iso,
                     "land": _sauber(z[7]["text"]), "name": _sauber(z[8]["text"])})
    roh = _sauber(re.sub(r"<[^>]+>", " ", html.unescape(re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", text or ""))))
    zahl = lambda m: int(m.group(1).replace(",", "").replace(".", "")) if m else None
    return {"qsos": qsos,
            "gesamt": zahl(re.search(r"Book Totals:\s*([\d.,]+)\s*QSOs", roh, re.I)),
            "bestaetigt": zahl(re.search(r"([\d.,]+)\s*confirmed", roh, re.I)),
            "kein_logbuch": "does not participate in the qrz logbook" in roh.lower()}


class Holer(QObject):
    fertig = pyqtSignal(str, object, str)          # Rufzeichen, Ergebnis oder None, Fehler

    def holen(self, call):
        def lauf():
            try:
                req = urllib.request.Request(ADRESSE % urllib.parse.quote(call),
                                             headers={"User-Agent": ua(), "Accept": "text/html,*/*"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    zs = r.headers.get_content_charset() or "utf-8"
                    text = r.read(2 * 1024 * 1024).decode(zs, "replace")
                self.fertig.emit(call, lesen(text), "")
            except urllib.error.HTTPError as e:
                self.fertig.emit(call, None, "HTTP %d" % e.code)
            except Exception as e:
                self.fertig.emit(call, None, str(e)[:160])
        threading.Thread(target=lauf, daemon=True).start()


# ---------------------------------------------------------------- Reiter
class QrzReiter(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.call = ""
        self.daten = None
        self.stand = 0.0
        self.verlauf = []
        self._icons = {}
        self._laeuft = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)

        k = QHBoxLayout()
        k.addWidget(QLabel("Rufzeichen:"))
        self.eingabe = QLineEdit()
        self.eingabe.setMaximumWidth(140)
        self.eingabe.setPlaceholderText("z. B. DL1ABC")
        self.eingabe.setValidator(QRegularExpressionValidator(QRegularExpression(r"^[A-Za-z0-9/]{0,15}$"), self.eingabe))
        self.eingabe.returnPressed.connect(lambda: self.zeigen(self.eingabe.text()))
        k.addWidget(self.eingabe)
        b = QPushButton("Anzeigen")
        b.clicked.connect(lambda: self.zeigen(self.eingabe.text()))
        k.addWidget(b)
        self.btZurueck = QPushButton("◀ Zurück")
        self.btZurueck.setToolTip("Zum vorher gezeigten Logbuch")
        self.btZurueck.clicked.connect(self._zurueck)
        k.addWidget(self.btZurueck)
        b = QPushButton("Mein Logbuch")
        b.setToolTip("Das eigene QRZ.com-Logbuch zeigen")
        b.clicked.connect(lambda: self.zeigen(self.app.my_call))
        k.addWidget(b)
        b = QPushButton("DX Call")
        b.setToolTip("Das QRZ.com-Logbuch der Station im Feld „DX Call“ zeigen")
        b.clicked.connect(self._dx_call)
        k.addWidget(b)
        k.addStretch(1)
        b = QPushButton("Aktualisieren")
        b.clicked.connect(lambda: self.zeigen(self.call or self.app.my_call, merken=False))
        k.addWidget(b)
        b = QPushButton("QRZ-Seite öffnen")
        b.setToolTip("Die QRZ.com-Seite dieses Rufzeichens im Browser öffnen")
        b.clicked.connect(lambda: self._oeffnen(QRZ_SEITE % (self.call or self.app.my_call)))
        k.addWidget(b)
        lay.addLayout(k)

        self.titel = QLabel("")
        self.titel.setTextFormat(Qt.RichText)
        self.titel.setOpenExternalLinks(True)
        self.titel.setStyleSheet("QLabel{font-weight:bold; padding:4px 2px}")
        lay.addWidget(self.titel)

        self.t = QTableWidget(0, len(SPALTEN))
        self.t.setHorizontalHeaderLabels(SPALTEN)
        self.t.verticalHeader().setVisible(False)
        self.t.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.t.setSelectionMode(QAbstractItemView.SingleSelection)
        self.t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.t.setShowGrid(False)
        self.t.setWordWrap(False)
        self.t.setAlternatingRowColors(True)
        kopf = self.t.horizontalHeader()
        for i in range(len(SPALTEN)):
            kopf.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        kopf.setSectionResizeMode(SPALTEN.index("Name"), QHeaderView.Stretch)
        self.t.setToolTip("Doppelklick: Logbuch dieser Station zeigen · rechte Maustaste: mehr")
        self.t.cellDoubleClicked.connect(lambda r, c: self._zeile_call(r) and self.zeigen(self._zeile_call(r)))
        self.t.setContextMenuPolicy(Qt.CustomContextMenu)
        self.t.customContextMenuRequested.connect(self._menue)
        lay.addWidget(self.t, 1)

        self.fuss = QLabel("")
        self.fuss.setWordWrap(True)
        lay.addWidget(self.fuss)

        self.holer = Holer()
        self.holer.fertig.connect(self._geholt)
        self._knoepfe()
        self._anzeigen()

    # ---------- Bedienung ----------
    def showEvent(self, e):
        super().showEvent(e)
        # beim Öffnen des Reiters: eigenes Logbuch laden (bzw. das gezeigte auffrischen, wenn es älter ist)
        if not self.call:
            QTimer.singleShot(0, lambda: self.zeigen(self.app.my_call, merken=False))
        elif time.time() - self.stand > NEU_NACH and not self._laeuft:
            QTimer.singleShot(0, lambda: self.zeigen(self.call, merken=False))

    def zeigen(self, call, merken=True):
        call = re.sub(r"[^A-Z0-9/]", "", (call or "").upper())
        if not call:
            self.app.status(_t("Bitte ein Rufzeichen eingeben."), 6000)
            return
        if merken and self.call and call != self.call:
            self.verlauf.append(self.call)
            self.verlauf = self.verlauf[-20:]
        if call != self.call:
            self.daten = None
        self.call = call
        self.eingabe.setText(call)
        self._laeuft = True
        self.fuss.setText(_t("Lade das QRZ.com-Logbuch von %s …") % call)
        self._knoepfe()
        self._anzeigen()
        self.holer.holen(call)

    def _zurueck(self):
        if self.verlauf:
            self.zeigen(self.verlauf.pop(), merken=False)

    def _dx_call(self):
        dx = self.app.dxCallEntry.text().strip().upper()
        if dx:
            self.zeigen(dx)
        else:
            self.app.status(_t("Im Feld „DX Call“ steht kein Rufzeichen."), 6000)

    def _knoepfe(self):
        self.btZurueck.setEnabled(bool(self.verlauf))

    def _zeile_call(self, r):
        it = self.t.item(r, SPALTEN.index("Rufzeichen"))
        return it.text() if it else ""

    def _menue(self, pos):
        r = self.t.rowAt(pos.y())
        call = self._zeile_call(r) if r >= 0 else ""
        if not call:
            return
        m = QMenu(self)
        m.addAction(_t("Logbuch von %s zeigen") % call, lambda: self.zeigen(call))
        m.addAction(_t("QRZ-Seite von %s öffnen") % call, lambda: self._oeffnen(QRZ_SEITE % call))
        m.exec_(self.t.viewport().mapToGlobal(pos))

    def _oeffnen(self, url):
        QDesktopServices.openUrl(QUrl(url))

    def _geholt(self, call, daten, fehler):
        if call != self.call:
            return                                  # inzwischen ein anderes Rufzeichen gewählt
        self._laeuft = False
        if daten is None:
            self.fuss.setText(_t("QRZ.com nicht erreichbar (%s). Mit „QRZ-Seite öffnen“ geht es im Browser.") % fehler)
            try:
                from dxmonitor import log
                log("QRZ-Logbuch %s: %s" % (call, fehler))
            except Exception:
                pass
            return
        self.daten = daten
        self.stand = time.time()
        self._anzeigen()

    # ---------- Anzeige ----------
    def _flagge(self, code):
        if code not in self._icons:
            pm = QPixmap()
            data = dxm_cty.flag_bytes(code) if code else None
            if data:
                pm.loadFromData(data, "PNG")
            self._icons[code] = QIcon(pm.scaledToHeight(13, Qt.SmoothTransformation)) if not pm.isNull() else QIcon()
        return self._icons[code]

    def _land(self, q):
        """Land und Fahne aus der eigenen cty.dat (deutsch), sonst wie bei QRZ.com."""
        cty = getattr(self.app, "cty", None)
        lk = cty.lookup(q["call"]) if cty else None
        if lk:
            sprache = "en" if dxm_i18n.aktiv() else "de"
            try:
                return cty.name(lk["e"], sprache) or q["land"], cty.flag(lk["e"]) or q["iso"]
            except Exception:
                pass
        return q["land"], q["iso"]

    def _anzeigen(self):
        call = self.call
        link = '<a href="%s">%s</a>' % (QRZ_SEITE % call, html.escape(call)) if call else ""
        self.titel.setText(_t("Letzte QSOs von %s im QRZ.com-Logbuch") % link if call else _t("QRZ.com-Logbuch"))
        d = self.daten
        qsos = d["qsos"] if d else []
        self.t.setRowCount(len(qsos))
        fett = QFont()
        fett.setBold(True)
        for r, q in enumerate(qsos):
            land, code = self._land(q)
            werte = ["★" if q["bestaetigt"] else "", q["call"], q["datum"], q["band"], q["mode"], q["grid"], land, q["name"]]
            for c, w in enumerate(werte):
                it = QTableWidgetItem(w)
                if c == 0:
                    it.setTextAlignment(Qt.AlignCenter)
                    if q["bestaetigt"]:
                        it.setForeground(QBrush(QColor("#eab308")))
                        it.setToolTip(_t("bestätigt"))
                elif c == 1:
                    it.setFont(fett)
                elif c in (3, 4):
                    it.setTextAlignment(Qt.AlignCenter)
                elif c == 6:
                    it.setIcon(self._flagge(code))
                self.t.setItem(r, c, it)
        if self._laeuft:
            return
        if not call:
            self.fuss.setText(_t("Rufzeichen eingeben und „Anzeigen“ drücken – oder „Mein Logbuch“."))
        elif d is None:
            self.fuss.setText("")
        elif d["kein_logbuch"]:
            self.fuss.setText(_t("%s hat kein öffentliches Logbuch bei QRZ.com.") % call)
        elif not qsos:
            self.fuss.setText(_t("Keine QSOs gefunden – die Seite von QRZ.com sah anders aus als erwartet. "
                                 "Mit „QRZ-Seite öffnen“ geht es im Browser."))
        else:
            teile = []
            if d["gesamt"] is not None:
                teile.append(_t("Logbuch gesamt: %d QSOs") % d["gesamt"])
            if d["bestaetigt"] is not None:
                teile.append(_t("%d bestätigt") % d["bestaetigt"])
            teile.append(_t("Stand %s") % time.strftime("%H:%M", time.localtime(self.stand)))
            teile.append(_t("Quelle: QRZ.com (öffentliche Logbuch-Übersicht, die letzten %d QSOs)") % len(qsos))
            self.fuss.setText(" · ".join(teile))
