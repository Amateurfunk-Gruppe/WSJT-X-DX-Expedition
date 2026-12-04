# -*- coding: utf-8 -*-
"""Reiter „Gesucht & Alarm“ neben der Karte – wie in der ersten Version (Browser):
gesuchte Rufzeichen mit Notiz und Platzhaltern, Länder-Alarm zum Anhaken, DX-Expeditionen,
Alarm und Töne. Alles wird sofort in den eigenen Einstellungen gespeichert (WS.ini bleibt unberührt)."""
import fnmatch
import re

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QIcon, QPixmap
from PyQt5.QtWidgets import (QCheckBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QPlainTextEdit, QPushButton, QSpinBox, QToolButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget, QHeaderView, QAbstractItemView, QGridLayout, QComboBox)

import dxm_cty

MUSTER_RE = re.compile(r"^[A-Z0-9/*?]+$")


def muster_passt(call, muster):
    """* = beliebige Zeichen, ? = genau ein Zeichen. Ohne * und ? auch mit /P, /M oder EA8/… gefunden."""
    call = (call or "").strip("<>").upper()
    muster = (muster or "").upper()
    if not call or not muster:
        return False
    teile = [call] + [t for t in call.split("/") if t]
    if "*" in muster or "?" in muster:
        return any(fnmatch.fnmatchcase(t, muster) for t in teile)
    return muster in teile


def gesucht_liste(m):
    """Liste [{p, note, on}] – ältere Einstellungen (nur Rufzeichen) werden übernommen."""
    if "GesuchtListe" not in m:
        m["GesuchtListe"] = [{"p": c, "note": "", "on": True} for c in m.get("GesuchtCalls", [])]
    return m["GesuchtListe"]


GRUPPE_QSS = ("QGroupBox{font-weight:bold; margin-top:14px; padding-top:6px}"
              "QGroupBox::title{subcontrol-origin:margin; left:8px; padding:0 4px}")
GRUEN = "QPushButton{background:#16a34a; color:#ffffff; font-weight:bold; border-radius:4px; padding:3px 10px}" \
        "QPushButton:hover{background:#22c55e}"
ORANGE = "QPushButton{background:#f59e0b; color:#111111; font-weight:bold; border-radius:4px; padding:3px 10px}" \
         "QPushButton:hover{background:#fbbf24}"


class MusterListe(QGroupBox):
    """Liste von Rufzeichen-Mustern mit Notiz, Haken (aktiv) und Löschen – für Gesucht und DX-Expeditionen."""

    def __init__(self, reiter, titel, schluessel, platzhalter, beispiel):
        super().__init__()
        self.reiter, self.titel, self.schluessel = reiter, titel, schluessel
        self.setStyleSheet(GRUPPE_QSS)
        v = QVBoxLayout(self)
        z = QHBoxLayout()
        self.pat = QLineEdit()
        self.pat.setPlaceholderText(platzhalter)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Notiz (optional)")
        plus = QPushButton("+")
        plus.setStyleSheet(GRUEN)
        plus.setToolTip("Hinzufügen")
        plus.clicked.connect(self.hinzu)
        self.pat.returnPressed.connect(self.hinzu)
        self.note.returnPressed.connect(self.hinzu)
        z.addWidget(self.pat, 2)
        z.addWidget(self.note, 3)
        z.addWidget(plus)
        v.addLayout(z)
        hinweis = QLabel("* = beliebige Zeichen, ? = genau ein Zeichen. Ein Rufzeichen ohne * wird auch mit /P, /M "
                         "oder EA8/… gefunden.")
        hinweis.setWordWrap(True)
        v.addWidget(hinweis)
        self.liste = QListWidget()
        self.liste.setSelectionMode(QAbstractItemView.NoSelection)
        v.addWidget(self.liste, 1)
        self.text_knopf = QToolButton()
        self.text_knopf.setText("▸ Liste als Text bearbeiten (eine Zeile pro Eintrag)")
        self.text_knopf.setCheckable(True)
        self.text_knopf.setAutoRaise(True)
        self.text_knopf.toggled.connect(self._text_zeigen)
        v.addWidget(self.text_knopf)
        self.text_box = QWidget()
        tv = QVBoxLayout(self.text_box)
        tv.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText(beispiel)
        self.text.setMinimumHeight(90)
        tv.addWidget(self.text)
        tz = QHBoxLayout()
        ueb = QPushButton("Übernehmen")
        ueb.setStyleSheet(GRUEN)
        ueb.clicked.connect(self._text_uebernehmen)
        tz.addWidget(ueb)
        tz.addWidget(QLabel("Format: Rufzeichen ; Notiz"))
        tz.addStretch(1)
        tv.addLayout(tz)
        self.text_box.hide()
        v.addWidget(self.text_box)

    # Einträge: {p, note, on}
    def eintraege(self):
        return self.reiter.liste_von(self.schluessel)

    def zeigen(self):
        e = self.eintraege()
        self.liste.clear()
        if not e:
            it = QListWidgetItem("Noch keine Rufzeichen hinterlegt")
            it.setTextAlignment(Qt.AlignCenter)
            it.setFlags(Qt.NoItemFlags)
            self.liste.addItem(it)
        for i, w in enumerate(e):
            it = QListWidgetItem()
            zeile = QWidget()
            h = QHBoxLayout(zeile)
            h.setContentsMargins(4, 1, 4, 1)
            cb = QCheckBox()
            cb.setChecked(w.get("on", True))
            cb.setToolTip("aktiv")
            cb.toggled.connect(lambda an, i=i: self._an(i, an))
            p = QLabel(w["p"])
            p.setStyleSheet("font-weight:bold")
            p.setMinimumWidth(80)
            n = QLabel(w.get("note", ""))
            n.setToolTip(w.get("note", ""))
            if w.get("auto"):
                n.setStyleSheet("color:#2563eb; font-style:italic")
                tipp = "Automatisch aus dem DX-Kalender – verschwindet nach dem Ende von selbst."
                if w.get("info"):
                    tipp += "\n" + w["info"]
                if w.get("url"):
                    tipp += "\n" + w["url"]
                n.setToolTip(tipp)
                p.setToolTip(tipp)
            x = QToolButton()
            x.setText("✕")
            x.setToolTip("Löschen")
            x.setAutoRaise(True)
            x.clicked.connect(lambda _=False, i=i: self._weg(i))
            h.addWidget(cb)
            h.addWidget(p)
            h.addWidget(n, 1)
            h.addWidget(x)
            it.setSizeHint(zeile.sizeHint())
            self.liste.addItem(it)
            self.liste.setItemWidget(it, zeile)
        aktiv = sum(1 for w in e if w.get("on", True))
        self.setTitle("%s (%d)" % (self.titel, aktiv))
        self.text.setPlainText("\n".join(w["p"] + (" ; " + w["note"] if w.get("note") else "") for w in e))

    def hinzu(self):
        p = self.pat.text().upper().replace(" ", "")
        if not p:
            return
        if not MUSTER_RE.match(p):
            self.reiter.app.status("„%s“ ist kein gültiges Rufzeichen-Muster (erlaubt: A–Z, 0–9, /, *, ?)." % p)
            return
        note = self.note.text().strip()
        if not note and "*" not in p and "?" not in p:
            lk = self.reiter.app.cty.lookup(p)
            note = self.reiter.app.cty.name(lk["e"], "de") if lk and self.schluessel == "DXExpeditionen" else ""
        e = self.eintraege()
        alt = next((w for w in e if w["p"] == p), None)
        if alt:
            alt["note"], alt["on"] = note or alt.get("note", ""), True
        else:
            e.append({"p": p, "note": note, "on": True})
        self.pat.clear()
        self.note.clear()
        self.pat.setFocus()
        self.reiter.geaendert()
        # gleich prüfen, ob so eine Station gerade zu hören ist
        da = [c for c in self.reiter.app.stationen.daten if muster_passt(c, p)]
        if da:
            self.reiter.app.status("%s ist gerade zu hören: %s" % (p, ", ".join(da[:5])))

    def _an(self, i, an):
        self.eintraege()[i]["on"] = an
        self.reiter.geaendert(neu_zeigen=False)
        aktiv = sum(1 for w in self.eintraege() if w.get("on", True))
        self.setTitle("%s (%d)" % (self.titel, aktiv))

    def _weg(self, i):
        w = self.eintraege()[i]
        if w.get("auto"):                       # Kalender-Eintrag: nicht beim nächsten Abgleich wiederholen
            m = self.reiter.app.E.m
            m["DXKalenderWeg"] = sorted(set(m.get("DXKalenderWeg", [])) | {w["p"]})
        del self.eintraege()[i]
        self.reiter.geaendert()

    def _text_zeigen(self, an):
        self.text_box.setVisible(an)
        self.text_knopf.setText(("▾" if an else "▸") + " Liste als Text bearbeiten (eine Zeile pro Eintrag)")

    def _text_uebernehmen(self):
        neu = []
        for zeile in self.text.toPlainText().splitlines():
            p, _, note = zeile.partition(";")
            p = p.strip().upper().replace(" ", "")
            if p and MUSTER_RE.match(p) and p not in [w["p"] for w in neu]:
                neu.append({"p": p, "note": note.strip(), "on": True})
        self.eintraege()[:] = neu
        self.reiter.geaendert()


class AlarmReiter(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        m = app.E.m
        gesucht_liste(m)
        for e in m.get("DXExpeditionen", []):                 # älteres Format {call, notiz}
            if "p" not in e:
                e["p"], e["note"], e["on"] = e.pop("call", ""), e.pop("notiz", ""), True
        self._icons = {}
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 4, 8, 8)
        h.setSpacing(10)

        # 1. Gesuchte Rufzeichen
        self.gesucht = MusterListe(self, "GESUCHTE RUFZEICHEN", "GesuchtListe", "z. B. VP8*",
                                   "3Y0K ; DXpedition Bouvet\nVP8* ; Falkland / Südgeorgien\nDL1ABC ; Freund")
        h.addWidget(self.gesucht, 1)

        # 2. Länder-Alarm
        g = QGroupBox()
        g.setStyleSheet(GRUPPE_QSS)
        self.land_box = g
        v = QVBoxLayout(g)
        self.suche = QLineEdit()
        self.suche.setPlaceholderText("Land oder Präfix suchen …")
        self.suche.setClearButtonEnabled(True)
        self.suche.textChanged.connect(self._laender_filtern)
        v.addWidget(self.suche)
        z = QHBoxLayout()
        self.nur_gewaehlt = QCheckBox("nur gewählte zeigen")
        self.nur_gewaehlt.setChecked(bool(m.get("LandNurGewaehlt", False)))
        self.nur_gewaehlt.toggled.connect(self._laender_filtern)
        loeschen = QPushButton("AUSWAHL LÖSCHEN")
        loeschen.setStyleSheet(ORANGE)
        loeschen.clicked.connect(self._auswahl_loeschen)
        z.addWidget(self.nur_gewaehlt)
        z.addStretch(1)
        z.addWidget(loeschen)
        v.addLayout(z)
        self.laender = QTreeWidget()
        self.laender.setColumnCount(2)
        self.laender.setHeaderHidden(True)
        self.laender.setRootIsDecorated(False)
        self.laender.setIndentation(0)
        self.laender.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.laender.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.laender.header().setStretchLastSection(False)
        self.laender.itemChanged.connect(self._land_gehakt)
        self.laender.setStyleSheet(
            "QTreeWidget::indicator{width:12px; height:12px; border:1px solid #8aa0c8; border-radius:2px; background:transparent}"
            "QTreeWidget::indicator:checked{background:#16a34a; border-color:#16a34a; image:none}")
        v.addWidget(self.laender, 1)
        self.cq_land = QCheckBox("Länder-Alarm nur, wenn die Station CQ ruft")
        self.cq_land.setChecked(bool(m.get("TonNurCQ", False)))
        self.cq_land.toggled.connect(lambda an: self._setze("TonNurCQ", an))
        v.addWidget(self.cq_land)
        h.addWidget(g, 1)

        # 3. DX-Expeditionen + Alarm & Töne
        rechts = QVBoxLayout()
        self.dxe = MusterListe(self, "DX-EXPEDITIONEN", "DXExpeditionen", "z. B. VK9XY",
                               "VK9XY ; Weihnachtsinsel\n3Y0* ; Bouvet")
        rechts.addWidget(self.dxe, 1)
        self._kalender_zeile(m)
        # eingeklappt (Vorgabe) – ein Klick auf die Überschrift klappt auf; die Liste darüber bekommt den Platz
        offen = bool(m.get("AlarmToeneOffen", False))
        self.toene_knopf = QToolButton()
        self.toene_knopf.setCheckable(True)
        self.toene_knopf.setChecked(offen)
        self.toene_knopf.setAutoRaise(True)
        self.toene_knopf.setStyleSheet("QToolButton{font-weight:bold; padding:4px 2px}")
        self.toene_knopf.setToolButtonStyle(Qt.ToolButtonTextOnly)
        g = QGroupBox()
        g.setStyleSheet(GRUPPE_QSS)
        g.setVisible(offen)

        def klappen(an):
            g.setVisible(an)
            self.toene_knopf.setText(("▾ " if an else "▸ ") + "ALARM, TÖNE UND SPRACHE")
            self._setze("AlarmToeneOffen", an)
        self.toene_knopf.toggled.connect(klappen)
        self.toene_knopf.setText(("▾ " if offen else "▸ ") + "ALARM, TÖNE UND SPRACHE")
        f = QGridLayout(g)
        import dxm_extra_einst as X
        reihen = (("TonCall", "Ton bei gesuchtem Rufzeichen", "Rufzeichen"),
                  ("TonLand", "Ton bei gesuchtem Land", "Land"),
                  ("TonMich", "Ton, wenn mich jemand ruft", "Gerufen"),
                  ("TonDXE", "Ton bei DX-Expedition", "DX-Exp."),
                  ("TonCQ", "Ton, wenn jemand CQ ruft", "CQ"))
        for r, (k, text, kurz) in enumerate(reihen):
            cb = QCheckBox(text)
            cb.setChecked(bool(m.get(k, k != "TonCQ")))
            if k == "TonCQ":
                cb.setToolTip("„CQ“ in Morse. Dieselbe Station höchstens alle 10 Minuten, je Periode ein Ton.\n"
                              "Während eines eigenen QSOs still (abschaltbar).")
                cq_zeile = QHBoxLayout()
                cq_zeile.setContentsMargins(18, 0, 0, 0)
                self.cq_filter = QComboBox()
                for wert, name in X.CQ_FILTER:
                    self.cq_filter.addItem(name, wert)
                self.cq_filter.setCurrentIndex(max(0, self.cq_filter.findData(m.get("TonCQFilter", "alle"))))
                self.cq_filter.currentIndexChanged.connect(lambda _i: self._setze("TonCQFilter", self.cq_filter.currentData()))
                self.cq_still = QCheckBox("nicht während eines eigenen QSOs")
                self.cq_still.setChecked(bool(m.get("TonCQNichtImQSO", True)))
                self.cq_still.toggled.connect(lambda an: self._setze("TonCQNichtImQSO", an))
                cq_zeile.addWidget(self.cq_filter)
                cq_zeile.addWidget(self.cq_still)
                cq_zeile.addStretch(1)
                cb.toggled.connect(self.cq_filter.setEnabled)
                cb.toggled.connect(self.cq_still.setEnabled)
                self.cq_filter.setEnabled(cb.isChecked())
                self.cq_still.setEnabled(cb.isChecked())
            cb.toggled.connect(lambda an, k=k: self._setze(k, an))
            test = QPushButton("Ton testen")
            test.setToolTip("Ton testen: " + kurz)
            test.clicked.connect(lambda _=False, k=k: X.ton_abspielen(X.ton_datei(k, self.app.E.m)))
            f.addWidget(cb, r, 0)
            f.addWidget(test, r, 1)
        r = len(reihen)
        f.addLayout(cq_zeile, r, 0, 1, 2)                 # Filter für den CQ-Ton
        r += 1
        self.spr = QCheckBox("Sprachausgabe: Rufzeichen und Land vorlesen")
        self.spr.setChecked(bool(m.get("SprAn", False)))
        self.spr.toggled.connect(lambda an: self._setze("SprAn", an))
        probe = QPushButton("Probe")
        probe.clicked.connect(self._probe)
        f.addWidget(self.spr, r, 0)
        f.addWidget(probe, r, 1)
        z = QHBoxLayout()
        z.addWidget(QLabel("Alarm je Station höchstens alle"))
        self.minuten = QSpinBox()
        self.minuten.setRange(1, 240)
        self.minuten.setSuffix(" Min.")
        self.minuten.setValue(int(m.get("AlarmMin", 2)))
        self.minuten.valueChanged.connect(lambda v: self._setze("AlarmMin", v))
        z.addWidget(self.minuten)
        z.addStretch(1)
        f.addLayout(z, r + 1, 0, 1, 2)
        hinweis = QLabel("Stimme, Tempo, eigene Töne: Einstellungen → DX Expedition")
        f.addWidget(hinweis, r + 2, 0, 1, 2)
        rechts.addWidget(self.toene_knopf, 0, Qt.AlignLeft)
        rechts.addWidget(g)
        h.addLayout(rechts, 1)

        self._laender_aufbauen()
        self.gesucht.zeigen()
        self.dxe.zeigen()

    # ---------- DX-Kalender ----------
    def _kalender_zeile(self, m):
        """Unter der Liste: DX-Kalender an/aus, Stand, Aktualisieren, ganzen Kalender zeigen, ICS hinzufügen."""
        v = self.dxe.layout()
        z = QHBoxLayout()
        self.kal_an = QCheckBox("Automatisch aus dem DX-Kalender (NG3K, IZ5CML)")
        self.kal_an.setToolTip("Laufende DX-Expeditionen kommen von selbst in diese Liste und gehen nach dem Ende\n"
                               "wieder heraus. Abgefragt wird höchstens alle 12 Stunden.\n"
                               "Von Hand eingetragene Rufzeichen bleiben immer stehen.")
        self.kal_an.setChecked(bool(m.get("DXKalender", True)))
        self.kal_an.toggled.connect(self._kalender_an)
        z.addWidget(self.kal_an)
        z.addStretch(1)
        neu = QPushButton("Aktualisieren")
        neu.setToolTip("Kalender jetzt neu laden")
        neu.clicked.connect(lambda: self.app.dxkalender.laden())
        zeig = QPushButton("Kalender …")
        zeig.setToolTip("Alle angekündigten DX-Expeditionen: laufend, bald, später")
        zeig.clicked.connect(self._kalender_fenster)
        z.addWidget(neu)
        z.addWidget(zeig)
        v.addLayout(z)
        self.kal_stand = QLabel("")
        self.kal_stand.setStyleSheet("color:#64748b")
        self.kal_stand.setWordWrap(True)
        v.addWidget(self.kal_stand)

    def _kalender_an(self, an):
        self._setze("DXKalender", an)
        k = getattr(self.app, "dxkalender", None)
        if k:
            k.liste_abgleichen()
            if an:
                k.pruefen()

    def kalender_status(self):
        k = getattr(self.app, "dxkalender", None)
        if k and hasattr(self, "kal_stand"):
            fehler = [x for x in k.meldungen if "nicht erreichbar" in x]
            self.kal_stand.setText(k.stand_text() + ("  ·  " + "; ".join(fehler) if fehler else ""))

    def _kalender_fenster(self):
        from dxm_dxkalender_fenster import KalenderFenster
        KalenderFenster(self.app, self).exec_()

    # ---------- Daten ----------
    def liste_von(self, schluessel):
        if schluessel == "GesuchtListe":
            return gesucht_liste(self.app.E.m)
        return self.app.E.m.setdefault(schluessel, [])

    def _setze(self, k, v):
        self.app.E.m[k] = v
        self.app.E.speichern()

    def geaendert(self, neu_zeigen=True):
        m = self.app.E.m
        m["GesuchtCalls"] = [w["p"] for w in gesucht_liste(m) if w.get("on", True)]   # für ältere Teile
        self.app.E.speichern()
        if neu_zeigen:
            self.gesucht.zeigen()
            self.dxe.zeigen()
        self.app._dxe_neu_zeichnen(listen=False)

    def neu_laden(self):
        """Nach Änderungen im Einstellungsfenster."""
        m = self.app.E.m
        for cb, k in ((self.cq_land, "TonNurCQ"), (self.spr, "SprAn")):
            cb.blockSignals(True)
            cb.setChecked(bool(m.get(k, False)))
            cb.blockSignals(False)
        self.gesucht.zeigen()
        self.dxe.zeigen()

    # ---------- Länder ----------
    def _flagge(self, e):
        code = self.app.cty.flag(e)
        if code not in self._icons:
            pm = QPixmap()
            data = dxm_cty.flag_bytes(code) if code else None
            if data:
                pm.loadFromData(data, "PNG")
            self._icons[code] = QIcon(pm.scaledToHeight(14, Qt.SmoothTransformation)) if not pm.isNull() else QIcon()
        return self._icons[code]

    def _gewaehlt(self):
        """Gewählte Länder als Haupt-Präfix (alte Einträge mit Landesnamen werden umgestellt)."""
        m = self.app.E.m
        alt = [w.upper() for w in m.get("GesuchtLaender", [])]
        neu = []
        for e in self._ents:
            if e["p"].upper() in alt or e["name"].upper() in alt or self.app.cty.name(e, "de").upper() in alt:
                neu.append(e["p"])
        return set(neu)

    def _laender_aufbauen(self):
        gesehen, self._ents = set(), []
        for e in self.app.cty.ents:
            if e["p"].startswith("*") or e["p"] in gesehen:
                continue
            gesehen.add(e["p"])
            self._ents.append(e)
        self.auswahl = self._gewaehlt()
        self.app.E.m["GesuchtLaender"] = sorted(self.auswahl)
        self.laender.blockSignals(True)
        self.laender.clear()
        for e in sorted(self._ents, key=lambda e: self.app.cty.name(e, "de").lower()):
            it = QTreeWidgetItem([self.app.cty.name(e, "de"), e["p"]])
            it.setIcon(0, self._flagge(e))
            it.setToolTip(0, e["name"])
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if e["p"] in self.auswahl else Qt.Unchecked)
            it.setData(0, Qt.UserRole, e)
            it.setForeground(1, QColor("#8aa0c8"))
            self.laender.addTopLevelItem(it)
        self.laender.blockSignals(False)
        self._laender_filtern()

    def _laender_filtern(self, *_):
        self.app.E.m["LandNurGewaehlt"] = self.nur_gewaehlt.isChecked()
        q = self.suche.text().strip().upper()
        nur = self.nur_gewaehlt.isChecked()
        # gewählte nach oben
        its = [self.laender.takeTopLevelItem(0) for _ in range(self.laender.topLevelItemCount())]
        its.sort(key=lambda it: (it.checkState(0) != Qt.Checked, it.text(0).lower()))
        self.laender.blockSignals(True)
        for it in its:
            self.laender.addTopLevelItem(it)
            e = it.data(0, Qt.UserRole)
            treffer = (not q or q in it.text(0).upper() or q in e["name"].upper() or e["p"].upper().startswith(q))
            it.setHidden(not treffer or (nur and it.checkState(0) != Qt.Checked))
        self.laender.blockSignals(False)
        self.land_box.setTitle("LÄNDER-ALARM (%d gewählt)" % len(self.auswahl))

    def _land_gehakt(self, it, spalte):
        p = it.data(0, Qt.UserRole)["p"]
        if it.checkState(0) == Qt.Checked:
            self.auswahl.add(p)
        else:
            self.auswahl.discard(p)
        self.app.E.m["GesuchtLaender"] = sorted(self.auswahl)
        self.land_box.setTitle("LÄNDER-ALARM (%d gewählt)" % len(self.auswahl))
        self.geaendert(neu_zeigen=False)

    def _auswahl_loeschen(self):
        self.auswahl.clear()
        self.app.E.m["GesuchtLaender"] = []
        self.laender.blockSignals(True)
        for i in range(self.laender.topLevelItemCount()):
            self.laender.topLevelItem(i).setCheckState(0, Qt.Unchecked)
        self.laender.blockSignals(False)
        self._laender_filtern()
        self.geaendert(neu_zeigen=False)

    def _probe(self):
        import dxm_sprache
        sp = getattr(self.app, "sprecher", None)
        if sp:
            self.app.sprache_einstellen()
            sp.sagen("Gesuchtes Land. Japan. " + dxm_sprache.rufzeichen_sprechen(
                "JA1XYZ", self.app.E.m.get("SprBuchstabieren", "buchstaben")))
