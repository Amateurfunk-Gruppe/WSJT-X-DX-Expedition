# -*- coding: utf-8 -*-
"""Warteliste und Wait & Pounce (Menü Werkzeuge).

Warteliste – wenn mehrere rufen:
* Wer dich während eines QSOs ruft (mit Locator, ohne oder mit Rapport), kommt auf die Warteliste.
  Wer länger als 90 s nicht mehr ruft, fliegt wieder heraus.
* Ist das RR73 an den jetzigen Partner fällig, geht stattdessen die Doppel-Nachricht der DXpeditionen raus:
  „PY2DPM RR73; PU2SWX <DN9REH> -08“. Der jetzige Partner bekommt sein RR73 (QSO ins Logbuch), der Nächste
  gleich seinen Rapport. WSJT-X versteht das auf beiden Seiten (Decoder/decodedtext.cpp, „dual reply“).
* Geht nur mit normalen Rufzeichen ohne „/“ auf beiden Seiten; sonst normales RR73 und danach der Nächste
  wie eine Antwort auf CQ.
* Nur, wenn „Antwort auf CQ“ nicht auf „keine“ steht – also wenn du selbst CQ rufst.

Wait & Pounce (Vorbild: Programm von F5UKW):
* DX-Rufzeichen eintragen, Werkzeuge → „Wait & Pounce“ scharf schalten. Ruft die Station CQ oder beendet sie
  ein QSO (RR73/73), übernimmt das Programm sie wie mit Doppelklick und ruft sie in der richtigen Periode an.
* Antwortet sie nicht, hört das Programm nach der eingestellten Zeit auf und wartet auf das nächste CQ –
  höchstens so viele Anläufe wie eingestellt. Steht das QSO im Logbuch, ist Wait & Pounce fertig.
* Der Tx-Wächter gilt weiter: jeder Anlauf zählt als eigener Sendebeginn.
"""
import time

from PyQt5.QtCore import QObject, QTimer, Qt
from PyQt5.QtWidgets import QAction, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel

import dxm_cty
import dxm_zeit
from widgets.displaytext import ZEIT

WARTEN_S = 90                  # so lange bleibt ein Anrufer auf der Liste, ohne nochmal zu rufen
POUNCE_MINUTEN = (1, 2, 3, 5, 10)
POUNCE_VERSUCHE = (1, 2, 3, 5, 10)


def dual_moeglich(call):
    """Rufzeichen, das in die Doppel-Nachricht passt: normales Rufzeichen ohne /P, /R oder Präfix."""
    from dxm_qso import std_call
    return bool(call) and "/" not in call and std_call(call)


def dual_rapport(snr):
    """Rapport, wie ihn die Doppel-Nachricht überträgt: -30 … +30 in Zweierschritten (packjt77)."""
    r = max(-30, min(30, int(snr)))
    return (r + 30) // 2 * 2 - 30


class Jagd(QObject):
    def __init__(self, app, label):
        super().__init__(app)
        self.app, self.label = app, label
        m = app.E.m
        m.setdefault("Warteliste", True)
        m.setdefault("PounceMinuten", 3)
        m.setdefault("PounceVersuche", 3)
        self.liste = {}                 # Rufzeichen -> Dekodierung (mit msg „DN9REH CALL …“)
        self.ziel = ""                  # Wait & Pounce: gesuchte Station
        self.ruft_seit = None           # Beginn des laufenden Anlaufs
        self.versuche = 0
        self.akt_liste = QAction("Warteliste: Wartende nach RR73 gleich übernehmen", app, checkable=True)
        self.akt_liste.setChecked(bool(m.get("Warteliste", True)))
        self.akt_liste.setToolTip("Rufen dich mehrere, geht mit dem RR73 an den jetzigen Partner gleich der Rapport\n"
                                  "an den Nächsten raus: „PY2DPM RR73; PU2SWX <DN9REH> -08“ (wie DXpeditionen).\n"
                                  "Nur wenn „Antwort auf CQ“ nicht auf „keine“ steht.")
        self.akt_liste.toggled.connect(self._liste_umschalten)
        self.akt_pounce = QAction("Wait && Pounce: DX-Rufzeichen anrufen, sobald es frei ist", app, checkable=True)
        self.akt_pounce.setToolTip("Rufzeichen ins Feld „DX Call“, dann einschalten. Ruft die Station CQ oder beendet sie\n"
                                   "ein QSO, ruft das Programm sie an – wie ein Doppelklick mit „Enable Tx“.")
        self.akt_pounce.toggled.connect(self._pounce_umschalten)
        self.akt_einst = QAction("Wait && Pounce einstellen …", app)
        self.akt_einst.triggered.connect(self.dialog)
        menue = getattr(app, "menuTools", None)
        if menue is not None:
            menue.addSeparator()
            menue.addAction(self.akt_liste)
            menue.addAction(self.akt_pounce)
            menue.addAction(self.akt_einst)
        label.setCursor(Qt.PointingHandCursor)
        label.setToolTip("Klick: Wait & Pounce aus · Rechtsklick: Warteliste leeren")
        label.mousePressEvent = self._label_klick
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self._takt)
        self.uhr.start(500)
        self._anzeigen()

    # ---------- Warteliste ----------
    def liste_an(self):
        a = self.app
        return self.akt_liste.isChecked() and a.respondComboBox.currentIndex() != 0 and not a.hound_an()

    def _liste_umschalten(self, an):
        self.app.E.m["Warteliste"] = bool(an)
        self.app.E.speichern()
        if not an:
            self.liste.clear()
        self._anzeigen()

    def wartend(self, call, d):
        """auto_seq: call ruft mich, während ich im QSO bin."""
        if not self.liste_an() or not call or call == "...":
            return
        if dxm_cty.phantom_anrufer(self.app.cty, call, ""):
            return
        self.liste[call] = dict(d, t_liste=time.time())
        self._anzeigen()

    def _aufraeumen(self):
        jetzt = time.time()
        dx = self.app.dxCallEntry.text().strip().upper()
        for c in list(self.liste):
            if jetzt - self.liste[c]["t_liste"] > WARTEN_S or c == dx or c in self.app._geloggt:
                del self.liste[c]

    def naechster(self, nur_dual=False):
        """Den nächsten Wartenden nehmen (Auswahl wie „Antwort auf CQ“) und von der Liste streichen."""
        if not self.liste_an():
            return None
        self._aufraeumen()
        kand = [d for c, d in self.liste.items() if not nur_dual or dual_moeglich(c)]
        if not kand:
            return None
        d = self.app._anrufer_waehlen(sorted(kand, key=lambda d: d["t_liste"]))
        from dxm_qso import _woerter
        self.liste.pop(_woerter(d["msg"])[1], None)
        self._anzeigen()
        return d

    # ---------- Wait & Pounce ----------
    def _pounce_umschalten(self, an):
        a = self.app
        if an:
            ziel = a.dxCallEntry.text().strip().upper()
            if not ziel:
                self.akt_pounce.blockSignals(True)
                self.akt_pounce.setChecked(False)
                self.akt_pounce.blockSignals(False)
                a.status("Wait & Pounce: erst das gesuchte Rufzeichen ins Feld „DX Call“ eintragen.", 10000)
                return
            self.ziel, self.versuche, self.ruft_seit = ziel, 0, None
            a._benutzer()
            a.status("Wait & Pounce: warte auf %s – ruft er CQ oder beendet er ein QSO, rufe ich ihn an." % ziel, 15000)
        else:
            if self.ruft_seit and a.autoButton.isChecked() and a.dxCallEntry.text().strip().upper() == self.ziel:
                a.autoButton.setChecked(False)
            self.ziel, self.ruft_seit = "", None
        self._anzeigen()

    def _pounce_aus(self, text):
        self.akt_pounce.blockSignals(True)
        self.akt_pounce.setChecked(False)
        self.akt_pounce.blockSignals(False)
        self.ziel, self.ruft_seit = "", None
        self.app.status(text, 20000)
        try:
            from dxmonitor import log
            log(text)
        except Exception:
            pass
        self._anzeigen()

    def decode(self, d):
        """Jede neue Dekodierung (vor Auto-Seq): ist die gesuchte Station frei, sie anrufen."""
        if not self.ziel or self.ruft_seit:
            return
        a = self.app
        from dxm_qso import _woerter, basis_call
        msg = d.get("msg", "")
        if ";" in msg:                          # Doppel-Nachricht: er ist schon im nächsten QSO
            return
        w = _woerter(msg)
        if len(w) < 2 or w[0] in (a.my_call, basis_call(a.my_call)):
            return                              # an mich: das erledigt Auto-Seq
        frei = False
        if w[0] == "CQ":
            rest = w[1:]
            if len(rest) >= 2 and not any(ch.isdigit() for ch in rest[0]) and len(rest[0]) <= 4:
                rest = rest[1:]                 # „CQ DX …“, „CQ NA …“
            frei = bool(rest) and basis_call(rest[0]) == basis_call(self.ziel)
        elif len(w) >= 3 and basis_call(w[1]) == basis_call(self.ziel) and w[2] in ("RR73", "73"):
            frei = True                         # er beendet gerade ein QSO
        if not frei:
            return
        sperre = a.cq_dx_gesperrt(msg)
        if sperre:
            a.cq_dx_hinweis(basis_call(self.ziel), "Wait & Pounce wartet: " + sperre, automatisch=True)
            return
        if getattr(a, "_wd_aus", False):
            self._pounce_aus("Wait & Pounce aus: Der Tx-Wächter hat das Senden gestoppt.")
            return
        if a.sender.laeuft() or (a.qso and a.qso.get("call") != self.ziel and a.ntx in (2, 3, 4)):
            return                              # gerade selbst in einem anderen QSO
        zeile = "%s %3d %4.1f %4d %s  %s" % (time.strftime(ZEIT, time.gmtime(d["ts"] / 1000.0)), int(d.get("snr", 0)),
                                            float(d.get("dt") or 0.0), int(d.get("df", 0)),
                                            (d.get("mode_zeichen") or "~")[:2], msg)
        a.zeile_uebernehmen(zeile)
        if basis_call(a.dxCallEntry.text()) != basis_call(self.ziel):
            return
        self.versuche += 1
        self.ruft_seit = time.time()
        a._wd_start = time.time()               # Tx-Wächter zählt ab diesem Anlauf
        a.autoButton.setChecked(True)
        text = "Wait & Pounce: %s ist frei (%s) – rufe ihn an (Anlauf %d)." % (self.ziel, msg, self.versuche)
        a.status(text, 15000)
        try:
            from dxmonitor import log
            log(text)
        except Exception:
            pass
        self._anzeigen()

    def _takt(self):
        a = self.app
        if self.liste:
            vorher = len(self.liste)
            self._aufraeumen()
            if len(self.liste) != vorher:
                self._anzeigen()
        if not self.ziel:
            return
        if self.ziel in a._geloggt:
            self._pounce_aus("Wait & Pounce: QSO mit %s im Logbuch – fertig." % self.ziel)
            return
        if not self.ruft_seit:
            self._anzeigen()
            return
        if not a.autoButton.isChecked():
            self.ruft_seit = None               # von Hand oder vom Wächter gestoppt: wieder warten
            self._anzeigen()
            return
        if a.ntx != 1:                          # er hat geantwortet: normales Auto-Seq, bis das QSO im Log ist
            self._anzeigen()
            return
        try:
            grenze = max(1, int(a.E.m.get("PounceMinuten", 3))) * 60
            versuche = max(1, int(a.E.m.get("PounceVersuche", 3)))
        except (TypeError, ValueError):
            grenze, versuche = 180, 3
        if time.time() - self.ruft_seit > grenze and not a.sender.laeuft():
            a.autoButton.setChecked(False)
            self.ruft_seit = None
            if self.versuche >= versuche:
                self._pounce_aus("Wait & Pounce aus: %s hat in %d Anläufen nicht geantwortet." % (self.ziel, self.versuche))
                return
            a.status("Wait & Pounce: %s antwortet nicht – ich warte auf sein nächstes CQ." % self.ziel, 15000)
        self._anzeigen()

    # ---------- Anzeige und Einstellungen ----------
    def _anzeigen(self):
        try:
            from dxm_i18n import tr
        except Exception:
            tr = str
        teile = []
        if self.ziel:
            if self.ruft_seit:
                s = int(time.time() - self.ruft_seit)
                teile.append(tr("Pounce: rufe %s %d:%02d" % (self.ziel, s // 60, s % 60)))
            else:
                teile.append(tr("Pounce: warte auf %s" % self.ziel))
        if self.liste:
            teile.append(tr("wartet: %s" % ", ".join(sorted(self.liste, key=lambda c: self.liste[c]["t_liste"])[:4])))
        self.label.setText(" " + " · ".join(teile) + " " if teile else "")
        self.label.setVisible(bool(teile))
        self.label.setStyleSheet("QLabel{background-color:#ff9900; color:#000000; font-weight:bold}"
                                 if self.ziel else "QLabel{background-color:#dbeafe; color:#000000}")

    def _label_klick(self, e):
        if e.button() == Qt.RightButton:
            self.liste.clear()
            self._anzeigen()
        elif self.ziel:
            self.akt_pounce.setChecked(False)

    def dialog(self):
        a = self.app
        dlg = QDialog(a)
        dlg.setWindowTitle("Wait & Pounce")
        f = QFormLayout(dlg)
        info = QLabel("Ruft die gesuchte Station CQ oder beendet sie ein QSO, wird sie angerufen.\n"
                      "Antwortet sie nicht, wartet das Programm auf ihr nächstes CQ.")
        info.setWordWrap(True)
        f.addRow(info)
        minuten = QComboBox()
        for n in POUNCE_MINUTEN:
            minuten.addItem("%d Min." % n, n)
        minuten.setCurrentIndex(max(0, minuten.findData(int(a.E.m.get("PounceMinuten", 3) or 3))))
        versuche = QComboBox()
        for n in POUNCE_VERSUCHE:
            versuche.addItem(str(n), n)
        versuche.setCurrentIndex(max(0, versuche.findData(int(a.E.m.get("PounceVersuche", 3) or 3))))
        f.addRow("Ein Anlauf höchstens:", minuten)
        f.addRow("Anläufe höchstens:", versuche)
        knoepfe = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        knoepfe.accepted.connect(dlg.accept)
        knoepfe.rejected.connect(dlg.reject)
        f.addRow(knoepfe)
        if dlg.exec_() == QDialog.Accepted:
            a.E.m["PounceMinuten"] = minuten.currentData()
            a.E.m["PounceVersuche"] = versuche.currentData()
            a.E.speichern()
