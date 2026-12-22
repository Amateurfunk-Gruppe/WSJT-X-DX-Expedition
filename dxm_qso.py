# -*- coding: utf-8 -*-
"""Senden, CAT und QSO-Ablauf für das Hauptfenster (Mixin), nach WSJT-X mainwindow.cpp:
- Sendetakt (guiUpdate): Tx in der gewählten Periode (Tx gerade/1.), auch bei spätem Start.
- Auto-Seq (processMessage): Rapport -> R-Rapport -> RR73/RRR -> 73.
- Antwort auf eigenes CQ nach „CQ: None/First/Max Dist/Max dB/Min dB“ (WS).
- Doppelklick: Station übernehmen, Periode umdrehen, passenden Tx-Schritt wählen, QuickCall.
- Wächter (TxWatchdog), Tx aus nach 73 (73TxDisable), automatisch loggen (AutoLog) bzw. Log-Fenster.
"""
import os
import re
import time

import dxm_zeit
from datetime import datetime, timezone

from PyQt5.QtCore import QTimer, Qt
from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QMainWindow, QMessageBox

import dxm_cty
import dxm_kontest
from widgets.displaytext import ZEIT

PERIODE = 15.0
def adif_mode(m):
    """ADIF 3.1: FT4, Q65, FST4, FST4W sind Untermodi von MFSK (so loggt auch WSJT-X)."""
    if m in ("FT4", "FT2", "Q65", "FST4", "FST4W"):
        return "MFSK", m
    return m, ""


TX_DAUER = 79 * 1920 / 12000.0          # 12,64 s
RPT_RE = re.compile(r"^[+-]\d\d$")
RRPT_RE = re.compile(r"^R[+-]\d\d$")
GRID4_RE = re.compile(r"^[A-R]{2}\d\d$")


FREITEXT_ZEICHEN = set(" 0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ+-./?")


def gruss_bereinigen(text):
    """FT8-Freitext: Großbuchstaben, erlaubte Zeichen, höchstens 13 Zeichen."""
    t = "".join(c for c in str(text or "").upper() if c in FREITEXT_ZEICHEN)
    return " ".join(t.split())[:13]


_RUF_RE = re.compile(r"^<?[A-Z0-9/]*[0-9][A-Z0-9/]*>?$")


def _ist_ruf(w):
    w = w.strip()
    return 3 <= len(w.strip("<>")) <= 11 and bool(_RUF_RE.match(w)) and any(c.isalpha() for c in w)


def ist_standard(msg):
    """Grob wie pack77 in WSJT-X: Ist das eine Standardnachricht (Rufzeichen + Locator/Rapport …)? Sonst ist es
    FT8-Freitext und darf höchstens 13 Zeichen haben."""
    t = " ".join((msg or "").upper().split())
    if not t or ";" in t:
        return True                             # Doppel-Nachricht „A RR73; B <C> -08“
    w = t.split()
    ende = lambda x: (GRID4_RE.match(x) or RPT_RE.match(x) or RRPT_RE.match(x) or x in ("RRR", "RR73", "73"))
    if w[0] in ("CQ", "QRZ", "DE"):
        r = w[1:]
        if r and (r[0].isdigit() and len(r[0]) == 3 or (r[0].isalpha() and len(r[0]) <= 4 and not _ist_ruf(r[0]))):
            r = r[1:]                           # CQ DX / CQ POTA / CQ 145
        return 1 <= len(r) <= 2 and _ist_ruf(r[0]) and (len(r) == 1 or bool(GRID4_RE.match(r[1])))
    if len(w) == 2:
        return _ist_ruf(w[0]) and _ist_ruf(w[1])
    if len(w) == 3:
        return _ist_ruf(w[0]) and _ist_ruf(w[1]) and bool(ende(w[2]))
    if len(w) == 4 and w[2] == "R":
        return _ist_ruf(w[0]) and _ist_ruf(w[1]) and bool(GRID4_RE.match(w[3]))
    return len(w) >= 4 and _ist_ruf(w[0]) and _ist_ruf(w[1])     # Contest-Nachrichten u. Ä.


def freitext_kuerzen(msg):
    """Freitext auf 13 Zeichen kürzen – an Wortgrenzen statt mitten im Wort („RK4FF MERRY“ statt „RK4FF MERRY X“)."""
    t = " ".join((msg or "").split())
    if ist_standard(t) or len(t) <= 13:
        return t
    raus = ""
    for x in t.split():
        neu = (raus + " " + x).strip()
        if len(neu) > 13:
            break
        raus = neu
    return raus or t[:13]


def gruss_einpassen(call, gruss):
    """Rufzeichen + Gruß in 13 Zeichen: ganz, ohne Leerzeichen, dann vorne Wörter weg („MERRY“),
    dann hinten Wörter weg. Passt nichts: leer (dann normales 73)."""
    w = gruss.split()
    if not call or not w:
        return ""
    versuche = []
    for i in range(len(w)):                     # vorne weglassen: MERRY XMAS 73 → XMAS 73 → 73
        rest = w[i:]
        versuche += [" ".join(rest), "".join(rest)]
    for j in range(len(w) - 1, 0, -1):          # hinten weglassen: XMAS 73 → XMAS
        rest = w[:j]
        versuche += [" ".join(rest), "".join(rest)]
    for g in versuche:
        if g.isdigit():
            continue                            # nur „73“ übrig: dann lieber das normale „CALL DN9REH 73“
        t = "%s %s" % (call, g)
        if len(t) <= 13:
            return t
    return ""


def _woerter(msg):
    return msg.replace("<", "").replace(">", "").split()


# Rufzeichen wie WSJT-X (MainWindow::stdCall, Radio::base_callsign)
STD_CALL_RE = re.compile(r"^\s*([A-Z]{0,2}|[A-Z][0-9]|[0-9][A-Z])([0-9][A-Z]{0,3})(/R|/P)?\s*$", re.I)


def std_call(call):
    """Standard-Rufzeichen, das FT8/FT4 voll in eine Nachricht mit Locator/Rapport packen kann
    (höchstens /P oder /R). Alles andere (HC1MD/2, PJ4/K1ABC, Sonderrufzeichen) geht nur als <Hash>."""
    return bool(STD_CALL_RE.match(call or ""))


def basis_call(call):
    """Grundrufzeichen ohne Präfix/Suffix: HC1MD/2 → HC1MD, PJ4/K1ABC → K1ABC, DL1ABC/P → DL1ABC."""
    c = (call or "").strip().upper().replace("<", "").replace(">", "")
    i = c.find("/")
    if i >= 0:
        c = c[i + 1:] if len(c) - i - 1 >= i else c[:i]      # der längere Teil (Radio.cpp)
    return c


def sammel_aufloesen(msg, my):
    """DXpedition-/MSHV-Sammelnachricht „A RR73; B <C> -08“ (C sendet an zwei Stationen gleichzeitig) in den
    Teil für mich umschreiben – wie WSJT-X: „MY C RR73“ bzw. „MY C -08“. Sonst die Nachricht unverändert."""
    if ";" not in msg:
        return msg
    teil1, _, teil2 = msg.partition(";")
    w1, w2 = _woerter(teil1), _woerter(teil2)
    if len(w2) < 2:
        return msg
    absender = w2[1]
    meins = {my, basis_call(my)}
    if w2[0] in meins and len(w2) >= 3:
        return "%s %s %s" % (my, absender, w2[2])
    if len(w1) >= 2 and w1[0] in meins:
        return "%s %s %s" % (my, absender, w1[1])
    return msg


class SendeSteuerung:
    # ---------- Einrichten ----------
    def _senden_einrichten(self):
        import dxm_cat
        import dxm_senden
        from dxmonitor import log
        self.cat = dxm_cat.Cat(self.E.c, log)
        self.cat.frequenz.connect(self._cat_frequenz)
        self.cat.status.connect(self._cat_status)
        self.sender = dxm_senden.Sender(self.E.c, self.cat, log)
        self.sender.daempfung_db = self.outAttenuation.value() / 10.0
        self.sender.beginn.connect(self._tx_beginn)
        self.sender.gewechselt.connect(self._tx_gewechselt)
        self.sender.ende.connect(self._tx_ende)
        # Pegelanzeige links: beim Senden ALC des Funkgeräts (wenn CAT sie liefert), danach wieder Eingangspegel
        self.cat.messwerte.connect(self._alc_pegel)
        self.sender.ende.connect(lambda *_: self.signal_meter_widget.alc_aus())
        self.sender.fehler.connect(lambda t: (self.status("Senden: " + t, 15000), self._tx_fehler_anzeige(t)))
        self._smeter_einrichten()
        self._von_cat = False
        self.ntx = 6
        self._tx_per = None
        self._tx_msg = ""
        self._wd_start = time.time()
        self._wd_aus = False
        self.qso = None
        self._anrufer = []                 # Antworten auf mein CQ in der letzten Periode
        self._geloggt = set()
        self._gesendet = []                     # (Zeit, Nachricht, Dial, Tx-Frequenz) – für „QSO nachtragen“
        # Knöpfe
        gruen = ("QPushButton {background-color: #16a34a; color: #ffffff; font-weight: bold; border: 1px solid #0f6b31;"
                 " border-radius: 4px; padding: 3px 8px;} QPushButton:hover {background-color: #22c55e;}"
                 " QPushButton:pressed {background-color: #0f7a35;}")
        for i in range(1, 7):
            getattr(self, "txb%d" % i).setStyleSheet(gruen)          # Knöpfe „Tx 1“ … „Tx 6“ grün
            getattr(self, "txb%d" % i).clicked.connect(lambda _=False, n=i: self._jetzt(n))
            getattr(self, "txrb%d" % i).toggled.connect(lambda an, n=i: an and self._naechste(n))
            getattr(self, "txrb%d" % i).clicked.connect(lambda _=False, n=i: self._von_hand(n))
            feld = getattr(self, "tx%d" % i)
            if hasattr(feld, "editTextChanged"):            # Tx5 ist eine Auswahlliste mit Eingabefeld
                feld.editTextChanged.connect(lambda _t="", c=feld: c.lineEdit() and self._freitext_pruefen(c.lineEdit()))
            elif hasattr(feld, "textChanged"):
                feld.textChanged.connect(lambda _t="", f=feld: self._freitext_pruefen(f))
        self.autoButton.setCheckable(True)
        self.autoButton.toggled.connect(self._auto_umgeschaltet)
        self.tuneButton.setCheckable(True)
        self.tuneButton.toggled.connect(self._abstimmen)
        self.stopTxButton.clicked.connect(self.tx_anhalten)
        self.logQSOButton.setEnabled(True)
        self.logQSOButton.clicked.connect(lambda: self.qso_loggen(frage=True))
        self.readFreq.clicked.connect(lambda: (self.cat.neu_verbinden(), self.status("CAT: verbinde neu …")))
        self.readFreq.setToolTip("CAT-Verbindung zum Funkgerät (grün = verbunden, rot = Fehler). Klick = neu verbinden.")
        self.outAttenuation.valueChanged.connect(lambda v: setattr(self.sender, "daempfung_db", v / 10.0))
        for w in (self.TxFreqSpinBox, self.txFirstCheckBox, self.cbAutoSeq):
            if w is not None:
                (w.valueChanged if hasattr(w, "valueChanged") else w.toggled).connect(lambda *_: self._benutzer())
        self.txrb6.setChecked(True)
        self._cq_pause_einrichten()
        self._hound_einrichten()
        self._kontest_einrichten()
        if not self.E.m.get("ALCWaechterV2"):
            self.E.m["ALCWaechter"] = "auto"            # Wunsch: ALC wird automatisch geregelt
            self.E.m["ALCWaechterV2"] = True
        import dxm_schutz
        self.schutz = dxm_schutz.SendeSchutz(self)
        self.cat.messwerte.connect(self.schutz.alc)
        self.cat.messwerte.connect(self.schutz.swr)        # SWR-Wächter (auch beim Abstimmen)
        self.cat.messwerte.connect(self._swr_messung)      # SWR in der Statusleiste
        from PyQt5.QtWidgets import QLabel
        self.sendeAnteil = QLabel("")
        self.sendeAnteil.setToolTip("Sende-Anteil der letzten 10 Minuten. Grenze und Verhalten:\n"
                                    "Einstellungen → DX Expedition → „Funkgerät schonen“.")
        try:
            QMainWindow.statusBar(self).addPermanentWidget(self.sendeAnteil)
        except Exception:
            pass
        self._anteil_t = 0
        self.tx_timer = QTimer(self)
        self.tx_timer.timeout.connect(self._tx_takt)
        self.tx_timer.start(100)
        if self.cat.aktiv():
            self.cat.neu_verbinden()
        else:
            self._cat_status(False, "Kein Funkgerät eingestellt (Einstellungen → Funkgerät)")

    # ---------- Contest (Einstellungen → Advanced → „Special operating activity“, siehe dxm_kontest) ----------
    def _kontest_einrichten(self):
        """Feld „Tx#“ (laufende Nummer) und rotes Etikett mit der Contest-Art – beide aus WSJT-X übernommen."""
        if not self.E.m.get("KontestUebernahmeGeprueft"):
            # Bis 1.3.130 hat das Programm „Special operating activity“ nicht beachtet. Ein Häkchen dort stammt also aus
            # der Übernahme der WS-/WSJT-X-Einstellungen und wurde hier nie bewusst gesetzt: einmal ausschalten,
            # sonst liefe jedes QSO plötzlich im Contest-Format.
            if str(self.E.c.get("SpecialOpActivity", "")).strip().lower() in ("true", "1"):
                self.E.c["SpecialOpActivity"] = "false"
                try:
                    from dxmonitor import log
                    log("Contest-Modus: Häkchen „Special operating activity“ aus der WS-Übernahme ausgeschaltet")
                except Exception:
                    pass
            self.E.m["KontestUebernahmeGeprueft"] = True
            self.E.speichern()
        sb = getattr(self, "sbSerialNumber", None)
        if sb is not None:
            sb.setRange(1, 7999)
            try:
                sb.setValue(max(1, min(7999, int(self.E.m.get("KontestNummer", 1) or 1))))
            except (TypeError, ValueError):
                sb.setValue(1)
            sb.setToolTip("Laufende Nummer für das nächste Contest-QSO (FT Roundup mit Austausch „DX“).\n"
                          "Zählt nach jedem geloggten QSO um 1 weiter. Vor einem neuen Contest auf 1 stellen.")
            sb.valueChanged.connect(self._kontest_nummer_geaendert)
        lab = getattr(self, "labDXped", None)
        if lab is not None:
            lab.setStyleSheet("QLabel {background-color: #dc2626; color: #ffffff; font-weight: bold; padding: 1px 4px;}")
            lab.setToolTip("Contest-Modus ist an: Locator bzw. RST + Nummer statt dB-Rapport.\n"
                           "Ein- und ausschalten: Einstellungen → Advanced → „Special operating activity“.")
        self._kontest_hinweis_t = {}
        self.kontest_anzeige()

    def kontest(self):
        """Aktive Contest-Art (dxm_kontest.NA_VHF, RTTY, WW_DIGI, ARRL_DIGI) oder 0."""
        return dxm_kontest.art(self.E.c, getattr(self, "mode", "FT8"))

    def kontest_austausch(self):
        """Eigener Austausch hinter dem RST (FT Roundup): laufende Nummer oder eingestellter Staat/Provinz."""
        sb = getattr(self, "sbSerialNumber", None)
        return dxm_kontest.eigener_austausch(self.E.c, sb.value() if sb is not None else 1)

    def kontest_anzeige(self):
        """Etikett mit der Contest-Art zeigen, „Tx#“ nur bei FT Roundup mit laufender Nummer (wie WSJT-X)."""
        ka = self.kontest()
        lab = getattr(self, "labDXped", None)
        if lab is not None and not self.hound_an():
            lab.setText(dxm_kontest.NAME.get(ka, ""))
            lab.setVisible(bool(ka))
        sb = getattr(self, "sbSerialNumber", None)
        if sb is not None:
            sb.setVisible(ka == dxm_kontest.RTTY and dxm_kontest.mit_nummer(self.E.c))

    def _kontest_nummer_geaendert(self, v):
        self.E.m["KontestNummer"] = int(v)
        self.genStdMsgs(schritt=False)

    def _kontest_merken(self, ka, kx):
        """Empfangenen Austausch fürs Logbuch merken (Locator bzw. RST + Nummer/Staat)."""
        if not self.qso:
            return
        typ, _r, werte = kx
        if typ == "gitter":
            if not self.qso.get("grid"):
                self.qso["grid"] = werte["gitter"]
            if not self.dxGridEntry.text().strip():
                self.dxGridEntry.setText(werte["gitter"])
        if not dxm_kontest.ist_austausch(ka, kx):
            return
        if typ == "gitter":
            self.qso["x_rcvd"] = werte["gitter"]
        else:
            self.qso["rst_rcvd"] = werte["rst"]
            self.qso["x_rcvd"] = werte["x"]

    def _kontest_hinweis(self, his, kx):
        """Contest-Nachricht an mich, aber der Contest-Modus ist aus: einmal in 10 Min. darauf hinweisen."""
        if not kx or not (kx[0] == "ru" or kx[1]):
            return                              # nur Locator: sieht aus wie ein normaler Anruf
        jetzt = time.time()
        if jetzt - self._kontest_hinweis_t.get(his, 0) < 600:
            return
        self._kontest_hinweis_t[his] = jetzt
        self.status("%s sendet Contest-Nachrichten. Contest-Modus: Einstellungen → Advanced → "
                    "„Special operating activity“." % his, 20000)
        try:
            from dxmonitor import log
            log("Contest-Nachricht von %s, Contest-Modus ist aus" % his)
        except Exception:
            pass

    # ---------- Hound (FT8 DXpedition-Betrieb, Fox/Hound wie WSJT-X) ----------
    def _hound_einrichten(self):
        """Knopf „H“: Hound-Betrieb. Regeln wie im WSJT-X „FT8 DXpedition Mode User Guide“:
        – Hound ruft die Fox auf 1000–4000 Hz (unter 1000 Hz nimmt die Fox keine Anrufe),
        – Hound sendet in der 2. Periode (Tx gerade/1. aus), die Fox in der 1.,
        – ruft die Fox mit Rapport (auch in Sammelnachrichten „A RR73; B <FOX> -08“), geht „R-xx“ auf der
          Frequenz zurück, auf der die Fox gerufen hat,
        – RR73 der Fox: QSO fertig, ins Logbuch, Tx aus, Tx-Frequenz wieder auf die Anruf-Frequenz."""
        b = self.houndButton
        b.setEnabled(True)
        b.setCheckable(True)
        b.setToolTip("Hound-Betrieb für DX-Expeditionen im Fox/Hound-Verfahren (nur FT8).\n"
                     "Rufzeichen der Fox übernehmen, Tx-Frequenz über 1000 Hz, „Enable Tx“ – den Rest macht das Programm.\n"
                     "SuperFox-Signale kann das Programm noch nicht dekodieren.")
        b.setStyleSheet("QPushButton:checked {color:#000000; background-color:#ff9900; border:1px solid #000000;"
                        " border-radius:5px; padding:3px; font-weight:bold;}")
        b.setChecked(bool(self.E.m.get("Hound", False)) and getattr(self, "mode", "FT8") == "FT8")
        b.toggled.connect(self._hound_umgeschaltet)
        self._hound_ruf_f = None
        if b.isChecked():
            self._hound_umgeschaltet(True)

    def hound_an(self):
        b = getattr(self, "houndButton", None)
        return bool(b is not None and b.isChecked())

    def _hound_umgeschaltet(self, an):
        self.E.m["Hound"] = bool(an)
        try:
            from dxmonitor import log
            log("Hound-Betrieb %s" % ("an" if an else "aus"))
        except Exception:
            pass
        if an:
            if getattr(self, "mode", "FT8") != "FT8" and hasattr(self, "modus_setzen"):
                self.modus_setzen("FT8")
            self.txFirstCheckBox.setChecked(False)          # Hound sendet immer in der 2. Periode
            self.txFirstCheckBox.setEnabled(False)
            self.cbHoldTxFreq.setChecked(True)
            self._hound_frequenz()
            self._naechste(1 if self.dxCallEntry.text().strip() else 6)
            self.status("Hound-Betrieb: Fox übernehmen, Tx über 1000 Hz, Enable Tx. Gesendet wird in der 2. Periode.", 15000)
        else:
            self.txFirstCheckBox.setEnabled(True)
            if self._hound_ruf_f:
                self.TxFreqSpinBox.setValue(self._hound_ruf_f)
            self._hound_ruf_f = None
        try:
            self.mode_label.setText("FT8 H" if an else getattr(self, "mode", "FT8"))
        except Exception:
            pass

    def _hound_frequenz(self):
        """Anruf nur oberhalb von 1000 Hz – sonst zufällig 1000…2500 Hz wählen (wie WSJT-X)."""
        if self.TxFreqSpinBox.value() < 1000:
            import random
            self.TxFreqSpinBox.setValue(random.randrange(1000, 2500, 10))

    def _auto_hound(self, d):
        """Auto-Seq im Hound-Betrieb – liest auch Sammelnachrichten der Fox („A RR73; B <FOX> -08“)."""
        my = self.my_call
        dx = self.dxCallEntry.text().strip().upper()
        for teil in d["msg"].split(";"):
            w = _woerter(teil)
            if len(w) < 2 or w[0] != my:
                continue
            if len(w) == 2 and w[1] in ("RR73", "RRR", "73"):
                self._hound_fertig(d)                       # Sammelnachricht: „DN9REH RR73“
                return
            # „<...>“: der Decoder kennt den Hash der Fox noch nicht – in der Sammelnachricht an MICH ist es die Fox
            if len(w) >= 3 and (not dx or w[1] == dx or w[1] == "..."):
                rest = w[2]
                if RPT_RE.match(rest) or RRPT_RE.match(rest):
                    if not dx:
                        if w[1] == "...":
                            continue
                        self.dxCallEntry.setText(w[1])
                    self._qso_beginnen()
                    self.qso["rst_rcvd"] = rest.lstrip("R") if RRPT_RE.match(rest) else rest
                    # dieses Signal IST die Fox – ihr SNR gilt für unseren Rapport
                    self.__dict__.setdefault("_snr_von", {})[self.dxCallEntry.text().strip().upper()] = \
                        (d["ts"] / 1000.0, int(d["snr"]))
                    self.rapport_setzen(d["snr"])
                    self.genStdMsgs(schritt=False)
                    if self.ntx != 3 or not self._hound_ruf_f:
                        self._hound_ruf_f = self._hound_ruf_f or self.TxFreqSpinBox.value()
                    self.TxFreqSpinBox.setValue(int(d["df"]))      # R-xx dort, wo die Fox gerufen hat
                    self._wd_start = time.time()
                    self._naechste(3)
                    return
                if rest in ("RR73", "RRR", "73"):
                    self._hound_fertig(d)
                    return

    def _hound_fertig(self, d):
        dx = self.dxCallEntry.text().strip().upper()
        if not dx:
            return
        if self.qso is None or self.qso.get("call") != dx:
            self._qso_beginnen()
        if self.qso and dx not in self._geloggt:
            self.qso_loggen(frage=False)
        if self._hound_ruf_f:
            self.TxFreqSpinBox.setValue(self._hound_ruf_f)
        self._hound_ruf_f = None
        self.autoButton.setChecked(False)
        self._naechste(1)
        self.status("Hound: %s hat bestätigt (RR73) – QSO im Logbuch." % dx, 15000)

    # ---------- CQ-Pause: Funkgerät schonen ----------
    def _cq_pause_einrichten(self):
        """Rechte Spalte unter „Tx-Freq. halten“: Kasten „Automatik“ mit Auto-Seq, Antwort auf CQ und CQ-Pause.
        CQ-Pause: nach jedem CQ so viele eigene Perioden nur hören – das Funkgerät kühlt ab. Antwortet
        jemand, geht es in der nächsten eigenen Periode sofort weiter."""
        from PyQt5.QtWidgets import QComboBox, QFormLayout, QGroupBox, QLabel, QVBoxLayout
        self._cq_wart = 0
        self.cqPause = QComboBox()
        for n, text in ((0, "keine"), (1, "1 Periode"), (2, "2 Perioden"), (3, "3 Perioden"), (5, "5 Perioden")):
            self.cqPause.addItem(text, n)
        self.cqPause.setCurrentIndex(max(0, self.cqPause.findData(int(self.E.m.get("CQPause", 0) or 0))))
        self.cqPause.setToolTip("Nach jedem CQ so viele eigene Sendeperioden nur hören, nicht senden –\n"
                                "das Funkgerät wird weniger warm. Ruft dich jemand, wird sofort geantwortet.\n"
                                "Gilt nur für CQ (Tx6), nicht im laufenden QSO.")
        self.cqPause.currentIndexChanged.connect(
            lambda _: (self.E.m.__setitem__("CQPause", self.cqPause.currentData()), setattr(self, "_cq_wart", 0),
                       self._cq_pause_anzeige()))
        # „Antwort auf CQ“: gleiche Reihenfolge wie WSJT-X (gespeichert wird die Nummer), Text ohne „CQ:“
        alt = self.respondComboBox.currentIndex()
        self.respondComboBox.blockSignals(True)
        for i, t in enumerate(("keine", "erster Anrufer", "größte Entfernung", "stärkstes Signal", "schwächstes Signal")):
            if i < self.respondComboBox.count():
                self.respondComboBox.setItemText(i, t)
        self.respondComboBox.setCurrentIndex(alt)
        self.respondComboBox.blockSignals(False)
        self.respondComboBox.setToolTip("Wer auf dein CQ antwortet, wird automatisch gearbeitet – bei mehreren:\n"
                                        "der erste, der am weitesten entfernte, der stärkste oder der schwächste.")
        self.cqPauseInfo = QLabel("")
        self.cqPauseInfo.setToolTip("Sendepause nach dem CQ: so viele eigene Perioden wird noch gehört")
        self.cqPauseInfo.setStyleSheet("QLabel{color:#d97706; font-weight:bold}")
        self.cqPauseInfo.hide()
        box = QGroupBox("Automatik")
        self.automatikBox = box
        f = QFormLayout(box)
        f.setContentsMargins(10, 8, 10, 8)
        f.setVerticalSpacing(7)
        f.setHorizontalSpacing(8)
        f.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.cbAutoSeq.setText("Auto-Seq")
        self.cbAutoSeq.setToolTip("Auto-Seq: das Programm liest, was ankommt, und schickt selbst die passende nächste Nachricht")
        f.addRow(self.cbAutoSeq)
        f.addRow("Antwort auf CQ:", self.respondComboBox)
        f.addRow("CQ-Pause:", self.cqPause)
        self.cqAnzahl = QComboBox()
        for n, text in ((0, "ohne Stopp"), (1, "1 Periode"), (2, "2 Perioden"), (3, "3 Perioden"), (4, "4 Perioden"),
                        (5, "5 Perioden")):
            self.cqAnzahl.addItem(text, n)
        n = min(5, int(self.E.m.get("CQAnzahl", 0) or 0))      # früher ging auch 6
        self.cqAnzahl.setCurrentIndex(max(0, self.cqAnzahl.findData(n)))
        self.E.m["CQAnzahl"] = self.cqAnzahl.currentData()
        self.cqAnzahl.setToolTip("So viele Perioden wird CQ gerufen. Antwortet niemand, geht Tx danach aus und im Fenster\n"
                                 "Rx-Frequenz steht ein Balken „CQ beendet“. Antwortet jemand, wird das QSO\n"
                                 "gefahren und danach wieder neu gezählt; ebenso nach jedem „Tx aktivieren“.\n"
                                 "„ohne Stopp“: CQ läuft, bis du Tx ausschaltest oder der Tx-Wächter stoppt.")
        self.cqAnzahl.currentIndexChanged.connect(
            lambda _: (self.E.m.__setitem__("CQAnzahl", self.cqAnzahl.currentData()), setattr(self, "_cq_mal", 0)))
        f.addRow("CQ-Rufe:", self.cqAnzahl)
        # Sperre für CQ DX aus dem eigenen Kontinent – derselbe Schalter wie in Einstellungen → DX Expedition
        from PyQt5.QtWidgets import QCheckBox as _CBX
        self.cbCqDx = _CBX("Sperre: eigener Kontinent")
        self.cbCqDx.setChecked(bool(self.E.m.get("CqDxSperre", True)))
        self.cbCqDx.setToolTip("„CQ DX“ heißt: nur Stationen von anderen Kontinenten sollen antworten.\n"
                               "Eingeschaltet: Ruft eine Station aus deinem Kontinent CQ DX, übernimmt ein Doppelklick\n"
                               "sie nicht (Hinweis in der Statusleiste), und Wait & Pounce ruft sie nicht an.\n"
                               "Ruft eine Station von einem anderen Kontinent CQ DX, darfst du antworten.")
        self.cbCqDx.toggled.connect(lambda an: self.E.m.__setitem__("CqDxSperre", bool(an)))
        f.addRow("CQ DX:", self.cbCqDx)
        # Gruß statt 73 (z. B. zu Weihnachten): Freitext, in FT8 höchstens 13 Zeichen
        from PyQt5.QtWidgets import QCheckBox as _CB, QHBoxLayout as _HB
        from PyQt5.QtGui import QRegExpValidator
        from PyQt5.QtCore import QRegExp
        self.cbGruss = _CB()
        self.cbGruss.setChecked(bool(self.E.m.get("GrussAn", False)))
        self.leGruss = QLineEdit(self._gruss_wort())
        self.leGruss.setMaxLength(13)
        self.leGruss.setMinimumWidth(self.leGruss.fontMetrics().horizontalAdvance("MERRY XMAS 73") + 14)
        self.labGrussZahl = QLabel("")                  # Zeichen der ganzen Nachricht, z. B. 13/13
        self.leGruss.setValidator(QRegExpValidator(QRegExp(r"[A-Za-z0-9 +\-./?]*"), self.leGruss))
        self.labGruss = QLabel("")                      # Rufzeichen der Gegenstation steht vorne
        tipp = ("Haken gesetzt: Am Ende des QSO geht statt „RK4FF DN9REH 73“ das Rufzeichen der Gegenstation mit\n"
                "diesem Gruß raus (Tx5).\n"
                "Rufst du: nach seinem RR73. Rufst du CQ: nach seinem 73 einmal zusätzlich.\n"
                "Danach wie nach einem 73: Tx aus bzw. zurück auf CQ. Das QSO ist da schon geloggt.\n"
                "FT8-Freitext hat höchstens 13 Zeichen – die Zahl daneben zählt die ganze Nachricht mit.\n"
                "Passt es nicht, kürzt das Programm: erst ohne Leerzeichen, dann vorne Wörter weg\n"
                "(„RK4FF MERRY XMAS 73“ → „RK4FF XMAS 73“), dann hinten („UA4FEN XMAS73“ → „UA4FEN XMAS“).\n"
                "Nur A–Z, 0–9, Leerzeichen und + - . / ?  Hinweis: Dein eigenes Rufzeichen ist in dieser\n"
                "letzten Nachricht nicht enthalten.")
        for w_ in (self.cbGruss, self.leGruss, self.labGruss):
            w_.setToolTip(tipp)

        def gruss_ruf(*_):
            import dxm_i18n
            dx = self.dxCallEntry.text().strip().upper()
            self.labGruss.setText(dx if dx else dxm_i18n.tr("Rufz."))
            self.labGruss.setStyleSheet("" if dx else "QLabel{color:#94a3b8}")
            wort = self._gruss_wort()
            beispiel = dx or "RK4FF"
            ganz = "%s %s" % (beispiel, wort)
            raus = gruss_einpassen(beispiel, wort)
            n = len(ganz)
            self.labGrussZahl.setText("%d/13" % n)
            self.labGrussZahl.setStyleSheet("QLabel{color:%s; font-weight:bold}" % ("#16a34a" if n <= 13 else "#ea580c"))
            self.labGrussZahl.setToolTip(dxm_i18n.tr("Gesendet wird: %s") % (raus or dxm_i18n.tr("normales 73 (Gruß passt nicht)"))
                                         + ("" if dx else "\n" + dxm_i18n.tr("(Beispiel mit RK4FF – noch keine Gegenstation)")))
        self.dxCallEntry.textChanged.connect(gruss_ruf)
        gruss_ruf()

        def gruss_geaendert(*_):
            t = self.leGruss.text()
            if t != t.upper():
                pos = self.leGruss.cursorPosition()
                self.leGruss.setText(t.upper())
                self.leGruss.setCursorPosition(pos)
            self.E.m["GrussAn"] = self.cbGruss.isChecked()
            self.E.m["GrussText"] = gruss_bereinigen(self.leGruss.text())
            gruss_ruf()                         # Zähler erst nach dem Speichern: sonst zählt er den alten Text
            if self.dxCallEntry.text().strip():
                self.genStdMsgs(schritt=False)  # Tx5 gleich mit dem Gruß bzw. wieder mit 73
        self.cbGruss.toggled.connect(gruss_geaendert)
        self.leGruss.textChanged.connect(gruss_geaendert)
        reihe = _HB()
        reihe.setContentsMargins(0, 0, 0, 0)
        reihe.addWidget(self.cbGruss)
        reihe.addWidget(self.labGruss)
        reihe.addWidget(self.leGruss, 1)
        reihe.addWidget(self.labGrussZahl)
        f.addRow("Gruß statt 73:", reihe)
        # Auto-ALC: Haken an/aus und Ziel mit + / −
        from PyQt5.QtWidgets import QAbstractSpinBox, QCheckBox, QHBoxLayout, QSpinBox
        self.cbAutoALC = QCheckBox("an")
        self.cbAutoALC.setChecked(self.E.m.get("ALCWaechter", "auto") == "auto")
        self.cbAutoALC.setToolTip("Auto-ALC (braucht CAT mit ALC-Anzeige, z. B. IC-7300):\n"
                                  "nach jeder Aussendung wird der Pwr-Regler nachgestellt –\n"
                                  "über dem Ziel leiser (1–3 dB), deutlich darunter behutsam lauter (0,5 dB).\n"
                                  "Aus: nur ein Hinweis, wenn die ALC über dem Ziel liegt.")
        self.sbALCZiel = QSpinBox()
        self.sbALCZiel.setRange(5, 60)
        self.sbALCZiel.setSingleStep(5)
        self.sbALCZiel.setPrefix("Ziel ")
        self.sbALCZiel.setSuffix(" %")
        self.sbALCZiel.setButtonSymbols(QAbstractSpinBox.NoButtons)
        self.sbALCZiel.setAlignment(Qt.AlignCenter)
        self.sbALCZiel.setMinimumWidth(self.sbALCZiel.fontMetrics().horizontalAdvance("Ziel 60 %") + 18)
        self.sbALCZiel.setValue(int(self.E.m.get("ALCZiel", 20) or 20))
        self.sbALCZiel.setToolTip("Höchster ALC-Ausschlag beim Senden (Anteil der Skala). Für FT8: möglichst wenig,\n"
                                  "Richtwert 10–20 %. Mit + / − einstellen. Die grüne ALC-Zone im S-Meter zeigt das Ziel.")
        self.labALC = None                     # Anzeige „letzte Aussendung“ entfällt (ALC steht im S-Meter)
        zeile = QHBoxLayout()
        zeile.setContentsMargins(0, 0, 0, 0)
        from PyQt5.QtWidgets import QPushButton
        minus, plus = QPushButton("−"), QPushButton("+")
        for k, d in ((minus, -1), (plus, 1)):
            k.setFixedWidth(28)
            k.setStyleSheet("QPushButton{font-weight:bold; font-size:11pt; padding:0px}")
            k.setAutoRepeat(True)
            k.clicked.connect(lambda _=False, d=d: self.sbALCZiel.stepBy(d))
        minus.setToolTip("Ziel-ALC kleiner (5 %-Schritte)")
        plus.setToolTip("Ziel-ALC größer (5 %-Schritte)")
        zeile.addWidget(self.cbAutoALC)
        zeile.addSpacing(6)
        zeile.addWidget(minus)
        zeile.addWidget(self.sbALCZiel, 1)
        zeile.addWidget(plus)
        f.addRow("Auto-ALC:", zeile)
        self.cbAutoALC.toggled.connect(self._auto_alc_geaendert)
        self.sbALCZiel.valueChanged.connect(self._auto_alc_geaendert)
        if getattr(self, "smeter", None):
            self.smeter.alc_zone = self.sbALCZiel.value() / 100.0
        f.addRow("", self.cqPauseInfo)
        self.respondComboBox.setMinimumWidth(0)
        self.respondComboBox.setMaximumWidth(16777215)
        # in die rechte Spalte direkt unter „Tx-Freq. halten“
        from PyQt5.QtWidgets import QBoxLayout, QHBoxLayout
        for bl in self.findChildren(QBoxLayout):
            i = bl.indexOf(self.cbHoldTxFreq)
            if i >= 0:
                bl.insertWidget(i + 1, box)
                # „nur CQ“ (Filter der Bandaktivität) rechts neben „Tx-Freq. halten“
                cq = getattr(self, "cbCQonly", None)
                if cq is not None:
                    for alt in self.findChildren(QBoxLayout):
                        if alt.indexOf(cq) >= 0:
                            alt.removeWidget(cq)
                    bl.removeWidget(self.cbHoldTxFreq)
                    reihe = QHBoxLayout()
                    reihe.setContentsMargins(0, 0, 0, 0)
                    reihe.setSpacing(16)
                    reihe.addWidget(self.cbHoldTxFreq)
                    reihe.addWidget(cq)
                    reihe.addStretch(1)
                    bl.insertLayout(i, reihe)
                break
        self._automatik_stil(bool(self.E.m.get("Dunkel")))

    def _auto_alc_geaendert(self, *_):
        self.E.m["ALCWaechter"] = "auto" if self.cbAutoALC.isChecked() else "hinweis"
        self.E.m["ALCZiel"] = self.sbALCZiel.value()
        if getattr(self, "smeter", None):
            self.smeter.alc_zone = self.sbALCZiel.value() / 100.0
            self.smeter.update()
        if getattr(self, "cat", None):
            self.cat.meter_an = True

    def _alc_anzeige(self, wert):
        if getattr(self, "labALC", None):
            ziel = self.sbALCZiel.value()
            v = round(wert * 100)
            farbe = "#dc2626" if v > ziel else "#16a34a"
            self.labALC.setText("letzte Aussendung: %d %%" % v)
            self.labALC.setStyleSheet("QLabel{color:%s; font-weight:bold}" % farbe)

    def _automatik_stil(self, dunkel):
        box = getattr(self, "automatikBox", None)
        if box is None:
            return
        import dxm_farben as F
        rand, titel = (F.d("rand"), F.d("titel")) if dunkel else ("#b8c2d0", "#1d4ed8")
        box.setStyleSheet("QGroupBox{border:1px solid %s; border-radius:6px; margin-top:9px; padding-top:4px;}"
                          "QGroupBox::title{subcontrol-origin:margin; left:10px; padding:0 4px; color:%s; font-weight:bold;}"
                          % (rand, titel))

    def _cq_pause_anzeige(self):
        if not getattr(self, "cqPauseInfo", None):
            return
        n = getattr(self, "_cq_wart", 0)
        zeigen = bool(n and self.ntx == 6 and self.autoButton.isChecked())
        self.cqPauseInfo.setText(("Sendepause: noch %d" % n) if zeigen else "")
        self.cqPauseInfo.setVisible(zeigen)

    # ---------- CAT ----------
    def _cat_frequenz(self, hz):
        self._von_cat = True
        try:
            self.setze_dial(hz)
        finally:
            self._von_cat = False

    def _smeter_einrichten(self):
        """S-Meter vom Funkgerät: als schwebendes Fenster (Vorgabe) oder unter DX Call."""
        from PyQt5.QtCore import Qt
        from PyQt5.QtWidgets import QAction, QGridLayout, QVBoxLayout, QWidget
        from dxm_smeter import SMeter

        class Fenster(QWidget):
            def __init__(self, app):
                # ohne Rahmen und Titelleiste: nur das Instrument, Ecken durchsichtig
                super().__init__(app, Qt.Tool | Qt.FramelessWindowHint)
                self.app = app
                self.setWindowTitle("S-Meter")
                self.setAttribute(Qt.WA_TranslucentBackground)
                QVBoxLayout(self).setContentsMargins(0, 0, 0, 0)

            def closeEvent(self, e):                     # ✕: nur ausblenden, über Ansicht → S-Meter wieder holen
                self.app._smeter_geo_merken()
                if not getattr(self.app, "_smeter_intern", False):
                    self.app.E.m["SMeterSichtbar"] = False
                    self.app.smeterAktion.setChecked(False)
                e.accept()

        self.smeter = SMeter(None, self.E.m.get("SMeterThema", "warm"))
        self.smeter.nacht = bool(self.E.m.get("Dunkel", False))       # „hell“ wird im Dunkelmodus blau
        self.smeter.geklickt.connect(lambda: self.E.m.__setitem__("SMeterThema", self.smeter.thema))
        self.smeter.menue.connect(self._smeter_menue)
        self.smeter.schliessen.connect(lambda: self.smeterAktion.setChecked(False))
        self.smeter.docken.connect(self._smeter_docken)
        if not self.E.m.get("SMeterUntenV1"):            # einmalig: neue Vorgabe „unten angedockt“
            self.E.m["SMeterUntenV1"] = True
            if self.E.m.get("SMeterPlatz", "unten") == "fenster":
                self.E.m["SMeterPlatz"] = "unten"
        self.smeterFenster = Fenster(self)
        self._smeter_gitter = None
        for gl in self.labUTC.parentWidget().findChildren(QGridLayout):
            i = gl.indexOf(self.labUTC)
            if i >= 0:
                self._smeter_gitter = (gl,) + gl.getItemPosition(i)
                break
        self.smeterAktion = QAction("S-Meter (Funkgerät)", self, checkable=True)
        self.smeterAktion.setChecked(bool(self.E.m.get("SMeterSichtbar", True)))
        self.smeterAktion.toggled.connect(self._smeter_umschalten)
        try:
            self.menuView.addAction(self.smeterAktion)
        except Exception:
            pass
        self.cat.messwerte.connect(self._smeter_werte)
        self.sender.beginn.connect(lambda _m: self.smeter.senden(True))
        self.sender.ende.connect(lambda *_: self.smeter.senden(False))
        self.cat.meter_an = (self.E.m.get("SMeterPlatz", "unten") != "aus"
                             or self.E.m.get("ALCWaechter", "auto") != "aus")

    def _smeter_menue(self, pos):
        from PyQt5.QtWidgets import QMenu
        m = QMenu(self)
        m.addAction("Beleuchtung warm / hell", self._smeter_thema_wechseln)
        platz = self.E.m.get("SMeterPlatz", "unten")
        for code, text in (("unten", "Unten andocken (unter „Automatik“)"), ("fenster", "Abdocken: schwebendes Fenster"),
                           ("dx", "Unter DX Call anzeigen")):
            if code != platz:
                m.addAction(text, lambda c=code: self._smeter_platz(c))
        m.addSeparator()
        m.addAction("S-Meter ausschalten (Ansicht → S-Meter holt es zurück)", lambda: self.smeterAktion.setChecked(False))
        m.exec_(pos)

    def _smeter_thema_wechseln(self):
        self.smeter.thema = "hell" if self.smeter.thema == "warm" else "warm"
        self.E.m["SMeterThema"] = self.smeter.thema
        self.smeter.update()

    def _smeter_docken(self):
        """Knopf im S-Meter: angedockt ↔ schwebend."""
        self._smeter_platz("unten" if self.E.m.get("SMeterPlatz", "unten") == "fenster" else "fenster")

    def _smeter_loesen(self):
        """S-Meter aus allen Layouts nehmen, bevor es woanders hinkommt (sonst steckt es in zweien)."""
        from PyQt5.QtWidgets import QLayout
        if self._smeter_gitter:
            self._smeter_gitter[0].removeWidget(self.smeter)
        dock = self._smeter_dock_layout()
        if dock is not None:
            dock.removeWidget(self.smeter)
        lay = self.smeterFenster.layout()
        lay.removeWidget(self.smeter)

    def _smeter_dock_layout(self):
        """Spalten-Layout, in dem der Kasten „Automatik“ steckt."""
        box = getattr(self, "automatikBox", None)
        if box is None:
            return None
        from PyQt5.QtWidgets import QBoxLayout
        for bl in self.findChildren(QBoxLayout):
            if bl.indexOf(box) >= 0:
                return bl
        return None

    def _smeter_platz(self, platz):
        self.E.m["SMeterPlatz"] = platz
        self.smeter_zeigen()

    def _smeter_werte(self, w):
        # Empfangswerte, die nach Sendebeginn noch eintreffen, nicht über die Sendeanzeige schreiben
        if bool(w.get("tx")) != self.smeter.tx_aktiv:
            return
        self.smeter.setzen(w)

    def _smeter_umschalten(self, an):
        self.E.m["SMeterSichtbar"] = bool(an)
        if an and self.E.m.get("SMeterPlatz", "unten") == "aus":
            self.E.m["SMeterPlatz"] = "unten"
        self.smeter_zeigen()

    def _smeter_startplatz(self):
        """Erster Platz für das abgedockte S-Meter: neben dem Hauptfenster, wenn dort Platz ist – sonst oben
        rechts über der Bandaktivität, nie über den Bedienelementen (Automatik, Tx-Nachrichten)."""
        from PyQt5.QtCore import QPoint
        from PyQt5.QtWidgets import QApplication
        g = self.frameGeometry()
        b, h = self.smeterFenster.width(), self.smeterFenster.height()
        bs = QApplication.screenAt(g.center()) or QApplication.primaryScreen()
        frei = bs.availableGeometry() if bs else None
        if frei is not None:
            if frei.right() - g.right() >= b:
                return QPoint(g.right() + 1, max(frei.top(), g.top() + 90))
            if g.left() - frei.left() >= b:
                return QPoint(g.left() - b - 1, max(frei.top(), g.top() + 90))
        oben = self.geometry().top() + 90
        tabs = getattr(self, "mainTabs", None)
        if tabs is not None:
            oben = tabs.mapToGlobal(QPoint(0, 0)).y() + 60
        return QPoint(self.geometry().right() - b - 40, oben)

    def _smeter_auf_bildschirm(self):
        """Liegt das abgedockte S-Meter (wenigstens zum Teil) auf einem Bildschirm? Sonst neu platzieren."""
        from PyQt5.QtWidgets import QApplication
        r = self.smeterFenster.frameGeometry()
        for s in QApplication.screens():
            if s.availableGeometry().intersected(r).width() >= 80 and s.availableGeometry().intersected(r).height() >= 40:
                return True
        return False

    def _smeter_geo_merken(self):
        if self.smeterFenster.isVisible():
            self.E.m["SMeterGeo"] = bytes(self.smeterFenster.saveGeometry().toBase64()).decode()

    def smeter_zeigen(self):
        if not getattr(self, "smeter", None):
            return
        import dxm_cat
        platz = self.E.m.get("SMeterPlatz", "unten")              # unten / fenster / dx / aus
        if platz == "unten" and self._smeter_dock_layout() is None:
            platz = "fenster"                                        # Kasten „Automatik“ (noch) nicht da
        self.cat.meter_an = platz != "aus" or self.E.m.get("ALCWaechter", "auto") != "aus"
        kann = self.cat.verbunden and bool(self.cat.kann & dxm_cat.RIG_LEVEL_STRENGTH)
        sichtbar = kann and platz != "aus" and bool(self.E.m.get("SMeterSichtbar", True))
        tabs = getattr(self, "mainTabs", None)
        if tabs is not None and tabs.currentIndex() != 0:
            sichtbar = False                     # nur beim ersten Reiter (Betrieb), sonst ausblenden
        self.smeterAktion.setEnabled(kann)
        self._smeter_intern = True
        try:
            self.smeter.schwebend = sichtbar and platz == "fenster"
            self.smeter.setToolTip(self.smeter._tipp_schwebend if self.smeter.schwebend else self.smeter._tipp)
            if sichtbar and platz == "fenster":
                if self.smeter.parent() is not self.smeterFenster:
                    self._smeter_loesen()
                    self.smeterFenster.layout().addWidget(self.smeter)
                    self.smeter.setMinimumSize(260, 128)
                    self.smeter.setMaximumSize(16777215, 16777215)
                self.smeter.show()
                if not self.smeterFenster.isVisible():
                    if not self.E.m.get("SMeterGeoV2"):          # einmalig: alte Lage vergessen (lag oft über „Automatik“)
                        self.E.m["SMeterGeoV2"] = True
                        self.E.m.pop("SMeterGeo", None)
                    geo = self.E.m.get("SMeterGeo")
                    if geo:
                        from PyQt5.QtCore import QByteArray
                        self.smeterFenster.restoreGeometry(QByteArray.fromBase64(geo.encode()))
                    if not geo or not self._smeter_auf_bildschirm():
                        self.smeterFenster.resize(440, 190)
                        self.smeterFenster.move(self._smeter_startplatz())
                    self.smeterFenster.show()
                self.labUTC.show()
            elif sichtbar and platz == "unten":
                self._smeter_geo_merken()
                self.smeterFenster.hide()
                dock = self._smeter_dock_layout()
                i = dock.indexOf(self.automatikBox)
                if dock.indexOf(self.smeter) != i + 1:
                    self._smeter_loesen()
                    self.smeter.setMinimumSize(200, 150)
                    self.smeter.setMaximumSize(16777215, 190)
                    dock.insertWidget(dock.indexOf(self.automatikBox) + 1, self.smeter)
                self.smeter.show()
                self.labUTC.show()
            elif sichtbar and platz == "dx" and self._smeter_gitter:
                self._smeter_geo_merken()
                self.smeterFenster.hide()
                gl, r, c, rs, cs = self._smeter_gitter
                if gl.indexOf(self.smeter) < 0:
                    self._smeter_loesen()
                    self.smeter.setMinimumSize(260, 128)
                    self.smeter.setMaximumSize(16777215, 16777215)
                    gl.addWidget(self.smeter, r, c, rs, cs)
                self.smeter.show()
                self.labUTC.hide()
            else:
                self._smeter_geo_merken()
                self.smeterFenster.hide()
                self.smeter.hide()
                self.labUTC.show()
        finally:
            self._smeter_intern = False

    def _cat_status(self, ok, text):
        self.smeter_zeigen()
        self.readFreq.setText("")
        self.readFreq.setStyleSheet("QPushButton{background-color:%s; border-radius:3px}" % ("#00ff00" if ok else "#ff0000"))
        self.readFreq.setToolTip(text + "\nKlick = neu verbinden")
        if not ok:
            self.status("CAT: " + text, 10000)

    def cat_dial(self, hz):
        """Von setze_dial aufgerufen: Frequenz ans Funkgerät geben (nicht, wenn sie vom Gerät kam)."""
        if getattr(self, "cat", None) and not self._von_cat and self.cat.verbunden:
            self.cat.setze_frequenz(hz)

    # ---------- Nachrichten ----------
    def _nachricht(self, n):
        w = getattr(self, "tx%d" % n)
        t = w.currentText() if hasattr(w, "currentText") else w.text()
        return freitext_kuerzen(t.strip().upper())   # Freitext > 13 Zeichen: an Wortgrenzen kürzen

    def _naechste(self, n):
        if n != getattr(self, "ntx", None):
            import sys as _s
            try:
                wer = _s._getframe(1).f_code.co_name
            except Exception:
                wer = "?"
            try:
                from dxmonitor import log
                log("Auto-Seq: nächste Nachricht Tx%d (%s), DX %s" % (n, wer, self.dxCallEntry.text().strip()))
            except Exception:
                pass
        if n == 1 and getattr(self, "ntx", None) != 1:
            self._rufe = ("", 0)                # neuer Anlauf: Anrufe neu zählen
        if n != 6:
            self._cq_mal = 0                    # QSO läuft: CQ danach neu zählen
        self.ntx = n
        if n in (1, 6) and self.qso:
            for k in ("rpt_raus", "rpt_mal", "rpt_art"):
                self.qso.pop(k, None)           # neuer Anlauf: Rapport darf wieder dem SNR folgen
        if getattr(self, "empfang", None):      # QSO-Stand für die AP-Dekodierung (wie WSJT-X)
            self.empfang.setzen({"fortschritt": self.qso_fortschritt()})
        getattr(self, "txrb%d" % n).setChecked(True)

    def _freitext_pruefen(self, feld):
        """Tx-Feld: Freitext über 13 Zeichen rot umranden und zeigen, was wirklich gesendet wird.
        (Zustand als Qt-Eigenschaft am Feld – Python-Attribute gehen bei neu erzeugten Hüllen verloren.)"""
        import dxm_i18n
        t = " ".join(feld.text().upper().split())
        zu_lang = bool(t) and not ist_standard(t) and len(t) > 13
        war = bool(feld.property("dxmZuLang"))
        if zu_lang:
            if not war:
                feld.setProperty("dxmStilVorher", feld.styleSheet() or "")
                feld.setStyleSheet((feld.styleSheet() or "") + "QLineEdit{border:2px solid #ef4444;}")
            feld.setToolTip(dxm_i18n.tr("Freitext hat %d Zeichen, FT8 sendet höchstens 13. Gesendet wird: %s")
                            % (len(t), freitext_kuerzen(t)))
        elif war:
            feld.setStyleSheet(feld.property("dxmStilVorher") or "")
            feld.setToolTip("")
        feld.setProperty("dxmZuLang", zu_lang)

    def _von_hand(self, n):
        """Punkt in der Spalte „Nächste“ angeklickt (oder Strg+Zahl): im Log kenntlich machen."""
        dx = self.dxCallEntry.text().strip().upper()
        try:
            from dxmonitor import log
            log("Tx%d von Hand gewählt (Spalte „Nächste“), DX %s" % (n, dx))
        except Exception:
            pass
        q = self.qso or {}
        if n == 2 and dx and q.get("call") == dx and q.get("rst_rcvd"):
            self.status("%s hat dir schon den Rapport %s geschickt. Als Nächstes ist Tx3 üblich (R + dein Rapport)."
                        % (dx, q["rst_rcvd"]), 15000)

    def _jetzt(self, n):
        """Knopf „Tx n“: diese Nachricht ab sofort (wie WSJT-X on_txbN_clicked)."""
        self._benutzer()
        if n == 6 and self.hound_an():
            self.houndButton.setChecked(False)          # CQ rufen = kein Hound-Betrieb
            self.status("Hound aus – du rufst CQ.", 8000)
        self._naechste(n)
        if n in (1, 2):
            self._qso_beginnen()
        if self.sender.laeuft() and not self.tuneButton.isChecked():
            self._tx_neu = True          # laufende Aussendung abbrechen und neu starten
            self.sender.anhalten()
        if not self.autoButton.isChecked():
            self.autoButton.setChecked(True)

    def _benutzer(self):
        self._wd_start = time.time()
        if self._wd_aus:
            self._wd_aus = False
            self._wd_anzeige()

    WD_TIPP = ("Tx-Wächter: Das Senden stoppt nach der eingestellten Zeit ohne Bedienung.\n"
               "Die Zeit läuft herunter, solange Tx an ist. Jede Bedienung und jede Antwort im QSO\n"
               "setzen sie wieder auf voll. Einstellen unter Einstellungen → General → Tx watchdog.")

    def _wd_anzeige(self):
        """Restzeit des Tx-Wächters: bei Tx an läuft sie sekundengenau herunter, sonst die volle Zeit."""
        wd = int(float(self.cfg("TxWatchdog", 6) or 0))
        stil = ""
        if not wd:
            text = ""
        elif self._wd_aus:
            text = " WD: Tx gestoppt "
            stil = "QLabel{background-color:#ff0000; color:#ffffff; font-weight:bold}"
        elif self.autoButton.isChecked():
            rest = int(max(0.0, wd * 60 - (time.time() - self._wd_start)) + 0.999)
            text = " WD:%d:%02d " % (rest // 60, rest % 60)
            if rest <= 60:
                stil = "QLabel{background-color:#ff9900; color:#000000}"     # letzte Minute
        else:
            text = " WD:%dm " % wd
        lab = self.watchdog_label
        if lab.text() != text:
            lab.setText(text)
        if getattr(self, "_wd_stil", None) != stil:
            self._wd_stil = stil
            lab.setStyleSheet(stil)
        if not lab.toolTip():
            lab.setToolTip(self.WD_TIPP)

    # ---------- Tx aktivieren / anhalten / abstimmen ----------
    def _gruss_wort(self):
        """Der Gruß aus dem Feld (ohne Rufzeichen); ab Werk und statt der früheren Vorgaben „XMAS 73“."""
        t = gruss_bereinigen(self.E.m.get("GrussText", "MERRY XMAS 73"))
        return t or "MERRY XMAS 73"

    def gruss_text(self):
        """Ganze Nachricht: Rufzeichen der Gegenstation + Gruß, auf 13 Zeichen eingepasst („RK4FF XMAS 73“)."""
        dx = self.dxCallEntry.text().strip().upper()
        return gruss_bereinigen(gruss_einpassen(dx, self._gruss_wort()))

    def gruss_an(self):
        """„Gruß statt 73“ eingeschaltet und Text vorhanden (nur in FT8/FT4 sinnvoll)."""
        return (bool(self.E.m.get("GrussAn", False)) and bool(self.gruss_text())
                and getattr(self, "mode", "FT8") in ("FT8", "FT4", "FT2"))

    def _dx_besetzt_pruefen(self, d):
        """Ich rufe mit Tx1, und die gerufene Station funkt mit jemand anderem (Locator, Rapport oder RRR an ihn):
        sofort aufhören – auch eine schon laufende Aussendung. Beendet sie gerade ein QSO (RR73/73), wird
        weitergerufen, denn gleich ist sie frei. Wait & Pounce ruft sie dann wieder an, sobald sie frei ist."""
        if (self.ntx != 1 or not self.autoButton.isChecked() or self.hound_an() or d.get("low_confidence")
                or not self.E.m.get("StopBesetzt", True)):
            return
        dx = self.dxCallEntry.text().strip().upper()
        my = self.my_call
        msg = d.get("msg", "")
        if not dx or not my:
            return
        alle = _woerter(msg.replace(";", " "))
        if my in alle or basis_call(my) in alle:
            return                              # an mich (auch in einer Sammelnachricht): das macht Auto-Seq
        w = _woerter(msg.rpartition(";")[2])    # bei „A RR73; B <DX> -05“ zählt der zweite Teil
        if len(w) < 3 or w[0] in ("CQ", "QRZ", "DE") or basis_call(w[1]) != basis_call(dx):
            return
        if w[2] in ("RR73", "73"):
            return                              # er beendet gerade ein QSO – gleich ist er frei
        partner = w[0]
        try:
            from dxmonitor import log
            log("Auto-Seq: %s funkt mit %s (%s) – Senden sofort gestoppt" % (dx, partner, msg))
        except Exception:
            pass
        self.tx_anhalten()
        self._rufe = ("", 0)
        self._balken("⏹ %s: %s %s %s" % (self.tr_("Gestoppt"), dx, self.tr_("funkt mit"), partner), "#c2410c")
        jagd = getattr(self, "jagd", None)
        if jagd is not None and basis_call(getattr(jagd, "ziel", "") or "") == basis_call(dx):
            self.status("%s funkt mit %s – Senden gestoppt. Wait & Pounce ruft ihn wieder, sobald er frei ist."
                        % (dx, partner), 20000)
        else:
            self.status("%s funkt mit %s – Senden gestoppt. Tipp: Wait & Pounce ruft ihn, sobald er frei ist."
                        % (dx, partner), 20000)

    def tr_(self, text):
        import dxm_i18n
        return dxm_i18n.tr(text)

    def _balken(self, text, farbe):
        """Hinweisbalken im Fenster Rx-Frequenz (wie „✔ Logbuch …“): Text · Band · Uhrzeit UTC."""
        from PyQt5.QtGui import QColor
        try:
            from dxmonitor import band_of
            band = band_of(int(self.dial or 0))
        except Exception:
            band = ""
        try:
            zeile = "  %s · %s · %s UTC" % (text, band, time.strftime("%H:%M", time.gmtime(dxm_zeit.jetzt())))
            self.decodedTextBrowser2.insertText(zeile, QColor(farbe), QColor("#ffffff"))
            self.decodedTextBrowser2.ensureCursorVisible()
        except Exception as e:
            self.status("Meldung: %s" % e)

    def _pause_hinweis(self, per, plen, t, grund):
        """Eigene Periode ausgesetzt: einmal je Periode ein grauer Balken im Fenster Rx-Frequenz (bei den Tx-Zeilen).
        Erst wenn die Dekodierung der vorigen Periode da ist – ruft mich jemand, wird in dieser Periode noch
        geantwortet, dann ist es keine Pause."""
        if getattr(self, "_pause_balken_per", None) == per:
            return
        fertig = abs(float(getattr(self, "_dekodiert_t0", -1.0) or -1.0) - (per - 1) * plen) < 0.5
        if not fertig and t < 4.0 * plen / 15.0:
            return
        self._pause_balken_per = per
        import dxm_i18n
        from PyQt5.QtGui import QColor
        try:
            uhr = time.strftime(ZEIT, time.gmtime(per * plen))
            balken = "  ⏸ %s – %s · %s UTC" % (dxm_i18n.tr(grund), dxm_i18n.tr("Bandbeobachtung"), uhr)
            self.decodedTextBrowser2.insertText(balken, QColor("#475569"), QColor("#ffffff"))
            self.decodedTextBrowser2.ensureCursorVisible()
        except Exception as e:
            self.status("Meldung: %s" % e)

    def _aufgegeben_melden(self, call, grund, text):
        """QSO aufgegeben: Balken im Fenster Rx-Frequenz wie „✔ Logbuch …“, aber rot – und die Statuszeile."""
        import dxm_i18n
        from PyQt5.QtGui import QColor
        self.status(text, 20000)
        try:
            from dxmonitor import band_of
            band = band_of(int(self.dial or 0))
        except Exception:
            band = ""
        try:
            jetzt = time.gmtime(dxm_zeit.jetzt())
            balken = "  ✖ %s: %s · %s · %s · %s UTC" % (dxm_i18n.tr("Abgebrochen"), call, band, dxm_i18n.tr(grund),
                                                     time.strftime("%H:%M", jetzt))
            self.decodedTextBrowser2.insertText(balken, QColor("#dc2626"), QColor("#ffffff"))
            self.decodedTextBrowser2.ensureCursorVisible()
        except Exception as e:
            self.status("Meldung: %s" % e)

    def _auto_umgeschaltet(self, an):
        self._benutzer()
        if an:
            self._rufe = ("", 0)                # Tx wieder an: Anrufe und CQ neu zählen
            self._cq_mal = 0
            self.autoButton.setStyleSheet("QPushButton:checked {color:#000000; background-color:#ff0000; border-style:outset;"
                                          " border-width:1px; border-radius:5px; border-color:black; min-width:5em; padding:3px;}")

    def tx_anhalten(self):
        """„Tx anhalten“: sofort aufhören, Tx aus (WSJT-X on_stopTxButton_clicked)."""
        self._benutzer()
        self.autoButton.setChecked(False)
        self.tuneButton.setChecked(False)
        self._tx_neu = False
        self.sender.anhalten()

    def _abstimmen(self, an):
        self._benutzer()
        if an:
            if self.sender.laeuft():
                self.sender.anhalten()
                QTimer.singleShot(300, lambda: self.tuneButton.isChecked() and self._abstimmen(True))
                return
            dauer = float(self.cfg("TuneWatchdogTime", 90) or 90) if self.cfg_bool("TuneWatchdog", True) else 3600
            self.sender.abstimmen(self._split_vorbereiten(), dauer)
            self.tuneButton.setStyleSheet("QPushButton:checked{background-color:#ff0000; color:#ffffff}")
        else:
            self.sender.anhalten()

    # ---------- Takt (alle 100 ms, wie guiUpdate) ----------
    def _warum(self, text):
        """Tx ist an, es wird aber gerade nicht gesendet: den Grund sichtbar machen."""
        try:
            from dxmonitor import log
            if text != getattr(self, "_warum_alt", None):
                log("Kein Senden: " + text)
        except Exception:
            pass
        self._warum_alt = text
        if getattr(self, "cqPauseInfo", None):
            self.cqPauseInfo.setText(text)
            self.cqPauseInfo.setVisible(True)
        self.status(text, 14000)

    def _anteil_anzeige(self):
        if not getattr(self, "schutz", None):
            return
        a, g = self.schutz.anteil(), self.schutz.grenze()
        farbe = "#dc2626" if g and a >= g else ("#d97706" if g and a >= g * 0.8 else "#16a34a")
        self.sendeAnteil.setText(" Tx 10 Min: %d %% " % a)
        self.sendeAnteil.setStyleSheet("QLabel{color:#ffffff; background:%s; border-radius:3px; padding:0 4px}" % farbe)

    def _tx_takt(self):
        if time.time() - getattr(self, "_anteil_t", 0) > 1.0:
            self._anteil_t = time.time()
            self._anteil_anzeige()
        self._wd_anzeige()                      # Restzeit des Tx-Wächters (ändert nur, wenn sich etwas ändert)
        if self.tuneButton.isChecked():
            return
        jetzt = dxm_zeit.jetzt()
        plen = float(getattr(self, "TRperiod", PERIODE) or PERIODE)
        per = int(jetzt // plen)
        t = jetzt - per * plen
        gerade = per % 2 == 0
        mein_slot = gerade if self.txFirstCheckBox.isChecked() else not gerade
        if getattr(self, "mode", "FT8") in ("WSPR", "FST4W"):
            # Bake wie WSJT-X „Tx Pct“ 20 %: etwa jede 5. Periode senden, sonst hören
            import random
            if getattr(self, "_bake_per", None) != per:
                self._bake_per = per
                self._bake_jetzt = random.random() < float(self.E.m.get("WSPRTxPct", 20) or 20) / 100.0
            mein_slot = self._bake_jetzt
            if self.ntx != 6:
                self._naechste(6)
        wd = int(float(self.cfg("TxWatchdog", 6) or 0))
        if self.autoButton.isChecked() and wd and jetzt - self._wd_start > wd * 60:
            self.autoButton.setChecked(False)
            self._wd_aus = True
            self._wd_anzeige()
            self.status("Wächter: Senden nach %d Min. ohne Eingabe gestoppt." % wd, 0)
            return
        if self.sender.laeuft():
            self._tx_tauschen(per, t, plen)
            return
        if not self.autoButton.isChecked():
            return
        # spätester Sendebeginn: wie bisher 6 s bei FT8, sonst anteilig zur Periode
        if not mein_slot or self._tx_per == per or t > (TX_DAUER if plen == 15 else plen * TX_DAUER / 15.0):
            return
        jagd = getattr(self, "jagd", None)
        # Warteliste: nach dem QSO der Nächste, als hätte er auf mein CQ geantwortet
        if self.ntx == 6 and not self._anrufer and jagd is not None and self.autoButton.isChecked():
            d = jagd.naechster()
            if d:
                self._anrufer = [d]
        # Antworten auf mein CQ aus der vorigen Periode auswerten (WS: CQ First/Max Dist/…)
        if self._anrufer:
            self._cq_antwort_waehlen()
        # Warteliste: statt RR73 die Doppel-Nachricht „A RR73; B <ICH> -08“ – A fertig, B hat seinen Rapport
        weiter_msg = None
        if self.ntx == 4 and jagd is not None and self._nachricht(4).endswith(" RR73") and not self.kontest():
            from dxm_jagd import dual_moeglich
            a_call = self.dxCallEntry.text().strip().upper()
            if dual_moeglich(a_call):
                d = jagd.naechster(nur_dual=True)
                if d:
                    weiter_msg = self._uebergabe(a_call, d)
        if self.ntx in (2, 3):
            self._rapport_auffrischen(jetzt)
        # RR73 schon zweimal gesendet und kein 73 gekommen: QSO ist im Log – fertig, nicht endlos weiter
        if self.ntx == 4 and getattr(self, "_rr73_mal", 0) >= 2 and self._nachricht(4).endswith("RR73"):
            self._rr73_mal = 0
            try:
                from dxmonitor import log
                log("Auto-Seq: RR73 zweimal ohne Antwort – QSO beendet")
            except Exception:
                pass
            self._naechste(6)
            if self.cfg_bool("73TxDisable", True):
                self.autoButton.setChecked(False)
                return
        # Keine Antwort: nach so vielen Anrufen (Tx1) bzw. Rapporten (Tx2/Tx3) aufhören statt endlos weiter.
        # Entschieden wird erst, wenn die Dekodierung der vorigen Periode da ist – seine Antwort kommt oft 1–3 s spät.
        grenze = int(self.E.m.get("RapportVersuche", 3) or 0)
        if grenze and self.ntx in (1, 2, 3):
            dx = self.dxCallEntry.text().strip().upper()
            q = self.qso or {}
            if self.ntx == 1:
                rufe = getattr(self, "_rufe", ("", 0))
                pounce = jagd is not None and getattr(jagd, "ruft_seit", None)     # Wait & Pounce: eigene Regeln
                mal = rufe[1] if (rufe[0] == dx and not self.hound_an() and not pounce) else 0
            else:
                mal = q.get("rpt_mal", 0) if q.get("call") == dx else 0
            if dx and mal >= grenze:
                fertig = abs(float(getattr(self, "_dekodiert_t0", -1.0) or -1.0) - (per - 1) * plen) < 0.5
                if not fertig and t < 4.0 * plen / 15.0:
                    return                      # noch auf die Dekodierung der vorigen Periode warten
                try:
                    from dxmonitor import log
                except Exception:
                    log = None
                if self.ntx == 1:
                    if log:
                        log("Auto-Seq: %s hat auf %d Anrufe nicht geantwortet – Tx aus" % (dx, mal))
                    self._rufe = ("", 0)
                    self.autoButton.setChecked(False)
                    self._aufgegeben_melden(dx, "%d Rufe ohne Antwort" % mal,
                                            "%s hat auf %d Anrufe nicht geantwortet – Tx aus." % (dx, mal))
                    return
                if log:
                    log("Auto-Seq: %s hat meinen Rapport %d-mal nicht bestätigt – QSO aufgegeben" % (dx, mal))
                self._aufgegeben_melden(dx, "Rapport %d-mal nicht bestätigt" % mal,
                                        "%s hat deinen Rapport %d-mal nicht bestätigt – QSO aufgegeben." % (dx, mal))
                self.__dict__.setdefault("_aufgegeben", {})[basis_call(dx)] = time.time()
                self._naechste(6)
                if self.cfg_bool("73TxDisable", True):
                    self.autoButton.setChecked(False)
                    return
        # „CQ-Rufe“: nach so vielen CQ ohne Antwort aufhören – erst, wenn die Dekodierung der vorigen Periode da
        # ist (die Antwort auf das letzte CQ kommt genau dann)
        cq_max = int(self.E.m.get("CQAnzahl", 0) or 0)
        if (cq_max and self.ntx == 6 and getattr(self, "_cq_mal", 0) >= cq_max and not self._anrufer
                and getattr(self, "mode", "FT8") not in ("WSPR", "FST4W")):
            fertig = abs(float(getattr(self, "_dekodiert_t0", -1.0) or -1.0) - (per - 1) * plen) < 0.5
            if not fertig and t < 4.0 * plen / 15.0:
                return
            n, self._cq_mal = self._cq_mal, 0
            try:
                from dxmonitor import log
                log("Auto-Seq: %d CQ ohne Antwort – Tx aus" % n)
            except Exception:
                pass
            self.autoButton.setChecked(False)
            self._balken("⏹ %s: %s" % (self.tr_("CQ beendet"), self.tr_("%d CQ ohne Antwort" % n)), "#1d4ed8")
            self.status("%d CQ ohne Antwort – Tx aus (Automatik: „CQ-Rufe“)." % n, 20000)
            return
        if self.hound_an():
            if not self.dxCallEntry.text().strip():
                self._warum("Hound: erst die Fox übernehmen (DX Call fehlt)")
                return
            if self.ntx == 6:
                # Hound ruft kein CQ – aber auch nicht ungefragt jemand anderen
                self._warum("Hound (Knopf H) ist an – CQ geht nur ohne Hound. H ausschalten oder Tx 1 wählen.")
                return
            if self.ntx == 1:
                self._hound_frequenz()
        # Funkgerät schonen: Sende-Anteil über der Grenze → beim CQ-Rufen aussetzen (im QSO nie)
        # Wichtig: die Pause „verbraucht“ die Periode NICHT (_tx_per bleibt) – kommt die Dekodierung eines
        # Anrufers erst ein paar Zehntelsekunden nach Periodenbeginn, wird in DIESER Periode noch geantwortet.
        if self.ntx == 6 and getattr(self, "mode", "FT8") not in ("WSPR", "FST4W") and \
                getattr(self, "schutz", None) and self.schutz.bremsen():
            self._warum("Pause: Sende-Anteil %d %%" % self.schutz.anteil())
            import dxm_i18n
            self._pause_hinweis(per, plen, t, "%s %d %%" % (dxm_i18n.tr("Sende-Anteil"), self.schutz.anteil()))
            return
        # CQ-Pause: nach einem CQ einige eigene Perioden nur hören (Funkgerät schonen)
        if self.ntx == 6 and getattr(self, "mode", "FT8") not in ("WSPR", "FST4W"):
            if getattr(self, "_cq_wart", 0) > 0 and getattr(self, "_pause_per", None) != per:
                self._pause_per = per                             # diese eigene Periode ist eine Pausenperiode
                self._cq_wart -= 1
                self._cq_pause_anzeige()
                n = int(self.cqPause.currentData() or 0) if getattr(self, "cqPause", None) is not None else 0
                self._pause_grund = ("CQ-Pause %d/%d" % (n - self._cq_wart, n)) if n > 1 else "CQ-Pause"
            if getattr(self, "_pause_per", None) == per:
                self._pause_hinweis(per, plen, t, getattr(self, "_pause_grund", "CQ-Pause"))
                return
        # Sperre für CQ DX: ruft die Gegenstation gerade CQ DX aus meinem Kontinent, nicht anrufen – egal,
        # wie sie ins Feld DX Call kam (Doppelklick, Karte, von Hand). Tx aus, Hinweis im Fenster Rx-Frequenz.
        if self.ntx in (1, 2) and not weiter_msg:
            dx = self.dxCallEntry.text().strip().upper()
            sperre = self.cq_dx_ruft_gerade(dx) if dx else ""
            if sperre:
                self.autoButton.setChecked(False)
                try:
                    from dxmonitor import log
                    log("CQ-DX-Sperre: %s – Tx aus" % sperre)
                except Exception:
                    pass
                self.cq_dx_hinweis(dx, sperre, abgebrochen=True)
                return
        msg = weiter_msg or self._nachricht(self.ntx)
        if not msg:
            return
        if self.ntx == 6 and getattr(self, "cqPause", None) is not None:
            self._cq_wart = int(self.cqPause.currentData() or 0)
        else:
            self._cq_wart = 0
        self._cq_pause_anzeige()
        self._tx_per = per
        self._tx_msg = msg
        self._tx_ntx = self.ntx
        try:
            from dxmonitor import log
            log("Tx%d: %s (Rapport-Feld %d, Auto %s)" % (self.ntx, msg, self.rptSpinBox.value(), self.rapport_auto()))
        except Exception:
            pass
        self.sender.senden(msg, float(self._split_vorbereiten()), per * plen,
                           getattr(self, "mode", "FT8"), plen, getattr(self, "submode", 0))

    def _uebergabe(self, a_call, d):
        """Doppel-Nachricht wie DXpeditionen: QSO mit a_call ist mit diesem RR73 fertig (ins Logbuch),
        der Wartende aus d bekommt im selben Durchgang seinen Rapport und ist ab jetzt die Gegenstation."""
        from dxm_jagd import dual_rapport
        w = _woerter(d["msg"])
        b, rest = w[1], (w[2] if len(w) > 2 else "")
        rpt = dual_rapport(d["snr"])
        msg = "%s RR73; %s <%s> %+03d" % (a_call, b, self.my_call, rpt)
        if self.qso and self.qso.get("call") == a_call and a_call not in self._geloggt:
            self.qso_loggen(frage=False)         # ohne Rückfrage: der Durchgang muss pünktlich raus
        self._rr73_mal = 0
        self.dxCallEntry.setText(b)
        self.dxGridEntry.setText(rest if GRID4_RE.match(rest) else "")
        self.rapport_setzen(rpt)
        self.RxFreqSpinBox.setValue(int(d["df"]))
        self.genStdMsgs()
        self.rapport_setzen(rpt)
        self.genStdMsgs(schritt=False)
        self.qso = None
        self._qso_beginnen()
        self.qso["rst_sent"] = "%+03d" % rpt
        if RPT_RE.match(rest):
            self.qso["rst_rcvd"] = rest
        self._naechste(2)
        try:
            from dxmonitor import log
            log("Warteliste: %s fertig, weiter mit %s (%s)" % (a_call, b, d["msg"]))
        except Exception:
            pass
        self.status("Warteliste: RR73 an %s und gleich Rapport an %s." % (a_call, b), 10000)
        return msg

    def _rapport_auffrischen(self, jetzt):
        """Vor Tx2/Tx3: Rapport = SNR, mit dem die Gegenstation ZULETZT gehört wurde (höchstens 2 Min. alt).
        Ruft sie mehrmals, geht so immer der aktuelle Wert raus – nicht der erste."""
        dx = self.dxCallEntry.text().strip().upper()
        if not self.rapport_auto():
            if self.qso and self.qso.get("call") == dx:
                self.qso["rst_sent"] = self.report()
            return
        if self.qso and self.qso.get("call") == dx and self.qso.get("rpt_raus"):
            return                              # schon gesendet: bei Wiederholungen derselbe Rapport (wie WSJT-X)
        t_snr = getattr(self, "_snr_von", {}).get(dx)
        if not dx or not t_snr or jetzt - t_snr[0] > 120:
            return
        snr = max(-30, min(49, t_snr[1]))
        if snr != self.rptSpinBox.value():
            n = self.ntx
            self.rptSpinBox.blockSignals(True)
            self.rptSpinBox.setValue(snr)
            self.rptSpinBox.blockSignals(False)
            self.genStdMsgs(schritt=False)
            self._naechste(n)
        if self.qso and self.qso.get("call") == dx:
            self.qso["rst_sent"] = self.report()

    # WSJT-X tauscht die Nachricht, wenn die Dekodierung erst nach Beginn des eigenen Durchgangs kommt
    # (m_restart). Bis 2 s nach Periodenbeginn (FT8) – dann fehlen erst die ersten Symbole, und die
    # gehören zur Costas-Folge, die in jeder Nachricht gleich ist. Später bliebe ein Mischsignal.
    TAUSCH_BIS = 2.0

    # ---------- Freie Stelle für die Sendefrequenz ----------
    def freie_stelle(self):
        """Knopf „Frei“ neben Tx: die ruhigste 50-Hz-Lücke suchen und Tx dorthin setzen (Hold Tx Freq an).

        Ohne Split 1500–2400 Hz (Oberwellen des NF-Tons fallen dann aus dem Sendefilter), mit Split
        (Fake It/Rig) 300–2700 Hz. Hound: nicht unter 1000 Hz. Bewertet werden die über etwa 45 s gemittelte
        Leistung aus dem Wasserfall und die Stationen, die in den letzten zwei Minuten dekodiert wurden."""
        lo, hi = (300, 2700) if self._split_xit_moeglich() else (1500, 2400)
        if self.hound_an():
            lo = max(lo, 1000)
        breite = 50
        jetzt = time.time()
        belegt = []
        for d in getattr(self, "_archiv", [])[-400:]:
            if jetzt - d.get("ts", 0) / 1000.0 < 120 and abs(int(d.get("dial") or self.dial) - int(self.dial or 0)) < 1000:
                belegt.append(int(d.get("df", 0)))
        kandidaten = list(range(lo, hi - breite + 1, 5))
        werte = {f: 0.0 for f in kandidaten}
        pl = getattr(getattr(self, "wide", None), "widePlot", None)
        bel = pl.belegung_db(lo - 30, hi + 30) if pl is not None else None
        if bel is not None:
            import numpy as np
            fs, db = bel
            lin = 10 ** (db / 10.0)
            for f in kandidaten:
                m = (fs >= f - 15) & (fs <= f + breite + 15)          # eigenes Signal plus etwas Abstand
                werte[f] += 10 * np.log10(float(lin[m].mean()) + 1e-12)
        for f in kandidaten:
            werte[f] += 8.0 * sum(1 for df in belegt if df < f + breite + 25 and df + breite > f - 25)
        if not kandidaten:
            return
        tx = self.TxFreqSpinBox.value()
        bester = min(kandidaten, key=lambda f: (round(werte[f], 1), abs(f - tx)))
        self.TxFreqSpinBox.setValue(int(bester))
        self.cbHoldTxFreq.setChecked(True)
        # Rx geht mit (wie „Tx → Rx“), solange kein QSO läuft – im QSO bleibt Rx auf der Gegenstation,
        # im Hound-Betrieb auf der Fox
        im_qso = getattr(self, "ntx", 6) in (1, 2, 3, 4, 5) and bool(self.dxCallEntry.text().strip())
        rx_mit = not im_qso and not self.hound_an()
        if rx_mit:
            self.RxFreqSpinBox.setValue(int(bester))
        quelle = "Wasserfall und Decodes" if bel is not None else "Decodes (Wasserfall ist zu)"
        self.status("Freie Stelle: %s %d Hz (Hold Tx Freq an) – gesucht %d–%d Hz nach %s." %
                    ("Tx + Rx" if rx_mit else "Tx", bester, lo, hi, quelle), 12000)
        try:
            from dxmonitor import log
            log("Freie Stelle: Tx %d Hz (%d–%d Hz, %d Stationen der letzten 2 Min.)" % (bester, lo, hi, len(belegt)))
        except Exception:
            pass

    def _split_xit_moeglich(self):
        cat = getattr(self, "cat", None)
        return bool(cat is not None and cat.verbunden and cat.split_art() in ("split_mode_rig", "split_mode_emulate"))

    # ---------- Split wie WSJT-X (MainWindow::setXIT) ----------
    def _split_xit(self):
        """Bei Split (Rig oder Fake It) liegt der NF-Ton immer zwischen 1500 und 1999 Hz: XIT = (Tx/500)*500 − 1500.
        Die Oberwellen fallen so aus dem Sendefilter. Ohne CAT oder bei WSPR/JT4: kein Split."""
        cat = getattr(self, "cat", None)
        if cat is None or not cat.verbunden or cat.split_art() not in ("split_mode_rig", "split_mode_emulate"):
            return 0
        if getattr(self, "mode", "FT8") in ("WSPR", "FST4W", "JT4"):
            return 0
        n = int(self.TxFreqSpinBox.value())
        return (n // 500) * 500 - 1500

    def _split_vorbereiten(self):
        """Vor jeder Aussendung: Sendefrequenz ans Funkgerät, zurück kommt der NF-Ton für die Soundkarte."""
        xit = self._split_xit()
        if getattr(self, "cat", None) is not None:
            self.cat.tx_frequenz(int(self.dial) + xit if xit and self.dial else 0)
        return self.TxFreqSpinBox.value() - xit

    def _alc_pegel(self, w):
        if not w.get("tx") or w.get("alc") is None or not self.sender.laeuft():      # auch beim Abstimmen
            return
        ziel = self.schutz.ziel() if getattr(self, "schutz", None) else 0.2
        self.signal_meter_widget.setAlc(w["alc"], ziel)

    def _tx_tauschen(self, per, t, plen):
        if self.tuneButton.isChecked() or getattr(self, "_tx_per", None) != per or not self.autoButton.isChecked():
            return
        if getattr(self, "_tx_ntx", None) in (None, self.ntx) or getattr(self, "_tausch_per", None) == per:
            return
        if t > self.TAUSCH_BIS * plen / 15.0 or getattr(self, "mode", "FT8") in ("WSPR", "FST4W"):
            return
        msg = self._nachricht(self.ntx)
        if not msg or msg == getattr(self, "_tx_msg", ""):
            return
        self._tausch_per = per
        if self.sender.wechseln(msg, float(self.TxFreqSpinBox.value() - self._split_xit()), (self.TAUSCH_BIS + 0.4) * plen / 15.0):
            self._tx_msg = msg
            self._tx_ntx = self.ntx
            try:
                from dxmonitor import log
                log("Tx%d: Dekodierung kam %.1f s nach Periodenbeginn – Nachricht getauscht: %s" % (self.ntx, t, msg))
            except Exception:
                pass

    def _tx_gewechselt(self, gesendet):
        """Nachricht im laufenden Durchgang getauscht: Tx-Zeile wie WSJT-X neu schreiben, Gesendetes ersetzen."""
        self._tx_msg_gesendet = gesendet
        self._rapport_gesendet(gesendet)
        if self._gesendet:
            t, _, dial, f = self._gesendet[-1]
            self._gesendet[-1] = (t, gesendet, dial, f)
        zeile = "%s  Tx      %4d ~  %s" % (time.strftime(ZEIT, time.gmtime()), self.TxFreqSpinBox.value(), gesendet)
        _, bg, fg = self.highlight({"Tx"})
        self.decodedTextBrowser2.insertText(zeile, bg, fg)
        self.tx_status_label.setText(" Tx: %s " % gesendet)

    def _rapport_gesendet(self, gesendet):
        """Wie WSJT-X (m_rptSent): der Rapport fürs Logbuch ist der, der tatsächlich gesendet wurde."""
        if not self.qso:
            return
        dx = basis_call(self.qso.get("call", ""))
        teil = gesendet.partition(";")[2] if ";" in gesendet else gesendet
        w = _woerter(teil)
        kx = dxm_kontest.zerlegen(w[2:]) if len(w) >= 3 and basis_call(w[0]) == dx and self.kontest() else None
        if kx:
            # Contest: gesendeten Austausch merken (Locator bzw. RST + Nummer)
            if kx[0] == "ru":
                self.qso["rst_sent"] = kx[2]["rst"]
                self.qso["x_sent"] = kx[2]["x"]
                self.qso["rpt_raus"] = True
            else:
                self.qso["x_sent"] = kx[2]["gitter"]
        elif len(w) >= 3 and basis_call(w[0]) == dx and (RPT_RE.match(w[2]) or RRPT_RE.match(w[2])):
            self.qso["rst_sent"] = w[2].lstrip("R")
            self.qso["rpt_raus"] = True         # ab jetzt bleibt der Rapport für dieses QSO gleich

    # ---------- SWR in der Statusleiste ----------
    SWR_TIPP = ("SWR vom Funkgerät (über CAT), gemessen beim Senden und beim Abstimmen (Tune).\n"
                "Beim Senden läuft der Wert mit, danach bleibt der Wert der letzten Aussendung stehen.\n"
                "Bis 1,5 gut, ab 1,5 orange, ab 2,0 rot. Über der Grenze des SWR-Wächters wird das Senden gestoppt.")

    def _swr_start(self):
        self._swr_t0 = time.time()
        self._swr_werte = []

    def _swr_messung(self, w):
        """Messwerte vom Funkgerät; die erste Sekunde zählt nicht (die PA schwingt ein)."""
        t0 = getattr(self, "_swr_t0", None)
        if t0 is None or not w.get("tx") or w.get("swr") is None or time.time() - t0 < 1.0:
            return
        try:
            v = float(w["swr"])
        except (TypeError, ValueError):
            return
        if not 1.0 <= v < 100:
            return
        self._swr_werte.append(v)
        self._swr_zeigen(v)

    def _swr_ende(self):
        werte = getattr(self, "_swr_werte", None) or []
        self._swr_t0 = None
        self._swr_werte = []
        if not werte:
            return
        werte.sort()
        mitte, hoch = werte[len(werte) // 2], werte[-1]
        self._swr_zeigen(mitte, hoch, time.strftime("%H:%M", time.gmtime()))

    def _swr_zahl(self, v):
        t = "%.1f" % v
        return t if self.lang == "en" else t.replace(".", ",")

    def _swr_zeigen(self, v, hoch=None, uhr=None):
        lab = getattr(self, "swr_label", None)
        if lab is None:
            return
        g = self.schutz.swr_grenze() if getattr(self, "schutz", None) else 2.5
        rot = 2.0 if g <= 0 else min(2.0, g)
        wert = max(v, hoch or 0) if hoch is not None and hoch >= rot else v
        if wert >= rot:
            lab.setStyleSheet("QLabel{color:#ffffff; background-color:#d00000; font-weight:bold}")
        elif wert >= 1.5:
            lab.setStyleSheet("QLabel{color:#000000; background-color:#ff9900}")
        else:
            lab.setStyleSheet("")
        if hoch is not None and hoch >= rot and hoch > v:
            lab.setText(" SWR %s · max %s " % (self._swr_zahl(v), self._swr_zahl(hoch)))   # Spitze nicht verstecken
        else:
            lab.setText(" SWR %s " % self._swr_zahl(v))
        import dxm_i18n                       # Sätze einzeln übersetzen (der Satz mit Zahlen ist ein Muster)
        if uhr is None:
            kopf = "SWR jetzt beim Senden."
        else:
            kopf = "SWR beim letzten Senden (%s UTC): %s, höchster Wert %s." % (uhr, self._swr_zahl(v), self._swr_zahl(hoch))
        lab.setToolTip(dxm_i18n.tr(kopf) + "\n\n" + dxm_i18n.tr(self.SWR_TIPP))

    def _tx_beginn(self, gesendet):
        self._tx_msg_gesendet = gesendet
        self._rapport_gesendet(gesendet)
        if getattr(self, "schutz", None):
            self.schutz.swr_start()
        self._swr_start()
        if getattr(self, "schutz", None) and not self.tuneButton.isChecked():
            self.schutz.tx_start()
        if not self.tuneButton.isChecked():
            self._gesendet.append((dxm_zeit.jetzt(), gesendet, self.dial, self.TxFreqSpinBox.value()))
            self._gesendet = self._gesendet[-2000:]
        if self.tuneButton.isChecked():
            text = "Tx: TUNE"
        else:
            text = "Tx: " + gesendet
            zeile = "%s  Tx      %4d ~  %s" % (time.strftime(ZEIT, time.gmtime()), self.TxFreqSpinBox.value(), gesendet)
            _, bg, fg = self.highlight({"Tx"})
            self.decodedTextBrowser2.insertText(zeile, bg, fg)
        self.tx_status_label.setText(" %s " % text)
        self.tx_status_label.setStyleSheet("QLabel{color: #000000; background-color: #ffff33}")

    def _tx_ende(self, gesendet, abgebrochen):
        if getattr(self, "schutz", None):
            self.schutz.tx_ende()
            self.schutz.swr_ende()
        self._swr_ende()
        self.tx_status_label.setText(" " + self.tr("Receiving") + " ")
        self.tx_status_label.setStyleSheet("QLabel{color: #000000; background-color: #00ff00}")
        if self.tuneButton.isChecked():
            self.tuneButton.setChecked(False)
            return
        if getattr(self, "_tx_neu", False):
            self._tx_neu = False
            self._tx_per = None                 # gleich mit der neuen Nachricht weiter
            return
        if abgebrochen:
            return
        w = _woerter(gesendet)
        letzte = w[-1] if w else ""
        if letzte == "RR73" and len(w) >= 2 and w[0] != "CQ":
            self._rr73_mal = getattr(self, "_rr73_mal", 0) + 1
        # CQ (Tx6): hintereinander gesendete CQ zählen (Automatik „CQ-Rufe“)
        if w and w[0] == "CQ":
            self._cq_mal = getattr(self, "_cq_mal", 0) + 1
        # Anruf (Tx1): hintereinander gesendete Anrufe an dieselbe Station zählen
        if (getattr(self, "_tx_ntx", None) == 1 and len(w) >= 2 and w[0] != "CQ" and letzte not in ("RR73", "RRR", "73")
                and not RPT_RE.match(letzte) and not RRPT_RE.match(letzte)):
            dx = self.dxCallEntry.text().strip().upper()
            alt = getattr(self, "_rufe", ("", 0))
            self._rufe = (dx, alt[1] + 1 if alt[0] == dx else 1)
        # Rapport (Tx2) bzw. R+Rapport (Tx3) an die Gegenstation: gleiche Nachricht hintereinander zählen
        kontest_tx = bool(self.kontest()) and getattr(self, "_tx_ntx", None) in (2, 3) and letzte not in ("RR73", "RRR", "73")
        if (len(w) >= 3 and ";" not in gesendet and self.qso and (RPT_RE.match(letzte) or RRPT_RE.match(letzte) or kontest_tx)
                and basis_call(w[0]) == basis_call(self.qso.get("call", ""))):
            art = (self._tx_ntx if kontest_tx else 3) if (kontest_tx or RRPT_RE.match(letzte)) else 2
            self.qso["rpt_mal"] = self.qso.get("rpt_mal", 0) + 1 if self.qso.get("rpt_art") == art else 1
            self.qso["rpt_art"] = art
        # nach 73 bzw. RR73: loggen (AutoLog / PromptToLog) und Tx aus (73TxDisable)
        gruss = getattr(self, "_tx_ntx", None) == 5 and self.gruss_an() and bool(w) and w[0] != "CQ"
        if (letzte in ("73", "RR73") and len(w) >= 2 and w[0] != "CQ") or gruss:
            if not self.qso and len(w) >= 2 and basis_call(w[0]) == basis_call(self.dxCallEntry.text()):
                self._qso_beginnen()
            if self.qso and self.qso["call"] not in self._geloggt:
                if self.E.m.get("Log73", True) and not (self.qso.get("rst_rcvd") or self.qso.get("x_rcvd")):
                    # 73 gesendet, aber von ihm kam nie ein Rapport: kein vollständiges QSO, nicht von selbst loggen
                    try:
                        from dxmonitor import log
                        log("QSO mit %s nicht automatisch geloggt: kein Rapport empfangen" % self.qso["call"])
                    except Exception:
                        pass
                    self.status("QSO mit %s nicht ins Logbuch: von ihm kam kein Rapport. Wenn es doch gültig war: "
                                "„QSO loggen“." % self.qso["call"], 20000)
                else:
                    frage = False if self.E.m.get("Log73", True) else (self.cfg_bool("PromptToLog") and not self.cfg_bool("AutoLog"))
                    self.qso_loggen(frage=frage)
            if (letzte == "73" or gruss) and self.cfg_bool("73TxDisable", True):
                self.autoButton.setChecked(False)
                self._naechste(6)
            elif gruss:
                self._naechste(6)               # Gruß nur einmal, dann wieder CQ

    def _tx_fehler_anzeige(self, text):
        self.tx_status_label.setText(" Tx-Fehler ")
        self.tx_status_label.setStyleSheet("QLabel{color:#ffffff; background-color:#ff0000}")
        self.tx_status_label.setToolTip(text)

    # ---------- QSO-Daten ----------
    def _qso_beginnen(self):
        call = self.dxCallEntry.text().strip().upper()
        if not call:
            return
        if not self.qso or self.qso["call"] != call:
            jetzt = datetime.now(timezone.utc)
            self._rr73_mal = 0
            self.qso = {"call": call, "grid": self.dxGridEntry.text().strip().upper(), "on": jetzt,
                        "rst_sent": self.report(), "rst_rcvd": "", "dial": self.dial, "tx": self.TxFreqSpinBox.value(),
                        "kontest": self.kontest()}
            self._geloggt.discard(call)

    # ---------- Auto-Seq ----------
    def auto_seq(self, d):
        """Für jede neue Dekodierung aufrufen (wie processMessage bei Auto-Seq)."""
        my = self.my_call
        if not my:
            return
        jagd = getattr(self, "jagd", None)
        if jagd is not None:
            jagd.decode(d)                      # Wait & Pounce: gesuchte Station frei → anrufen
        if self.hound_an() and getattr(self, "mode", "FT8") == "FT8":
            if self.cbAutoSeq.isChecked() or my in d["msg"]:
                self._auto_hound(d)
            return
        self._dx_besetzt_pruefen(d)
        roh = d["msg"]
        if roh.startswith("TU; "):
            roh = roh[4:]                       # FT Roundup „TU; A B R 579 MA“: das TU gilt dem vorigen QSO
        # Sammelnachricht „A RR73; DN9REH <DX> -06“ bzw. „DN9REH RR73; B <DX> -04“: den Teil für mich nehmen
        msg_fuer_mich = sammel_aufloesen(roh, my)
        w = _woerter(msg_fuer_mich)
        if len(w) < 2 or w[0] not in (my, basis_call(my)):
            return
        his = w[1]
        rest = w[2] if len(w) > 2 else ""
        dx = self.dxCallEntry.text().strip().upper()
        # wie WSJT-X über das Grundrufzeichen vergleichen: HC1MD/2 im DX-Feld passt zu <HC1MD/2> und HC1MD
        if dx and his != dx and basis_call(his) == basis_call(dx):
            his = dx
        # Contest: Locator bzw. RST + Nummer statt Rapport (dxm_kontest)
        ka = self.kontest()
        kx = dxm_kontest.zerlegen(w[2:])
        if not ka:
            self._kontest_hinweis(his, kx)
            kx = None
        if his == dx and kx:
            if self.qso is None or self.qso["call"] != his:
                self._qso_beginnen()
            self._kontest_merken(ka, kx)        # empfangenen Austausch immer merken (auch ohne Auto-Seq)
        # empfangenen Rapport immer merken (auch ohne Auto-Seq), fürs Logbuch
        if his == dx and (RPT_RE.match(rest) or RRPT_RE.match(rest)):
            if self.qso is None or self.qso["call"] != his:
                self._qso_beginnen()
            if self.qso:
                self.qso["rst_rcvd"] = rest[1:] if RRPT_RE.match(rest) else rest
        # Gegenstation wünscht 73 (RR73 oder 73): sofort ins Logbuch – auch ohne Auto-Seq
        if his == dx and rest in ("RR73", "73") and self.E.m.get("Log73", True):
            if self.qso is None or self.qso["call"] != his:
                self._qso_beginnen()
            if self.qso and his not in self._geloggt:
                self.qso_loggen(frage=False)
        auto = self.cbAutoSeq.isChecked()
        if not auto:
            return
        if self.ntx == 6 and time.time() - getattr(self, "_aufgegeben", {}).get(basis_call(his), 0) < 600:
            return                              # gerade aufgegeben: 10 Min. nicht von selbst neu anfangen
        if his != dx:
            # jemand antwortet auf mein CQ
            anruf = rest == "" or GRID4_RE.match(rest) or RPT_RE.match(rest) or (kx is not None and not kx[1])
            if self.ntx == 6 and anruf and self.autoButton.isChecked():
                if dxm_cty.phantom_anrufer(self.cty, his, rest if GRID4_RE.match(rest) else ""):
                    try:                         # nicht auf eine Falschdekodierung antworten
                        from dxmonitor import log
                        log("Anruf von %s nicht beantwortet: vermutlich Falschdekodierung (%s)" % (his, d["msg"]))
                    except Exception:
                        pass
                    return
                self._anrufer.append(dict(d, msg=msg_fuer_mich))
                self._cq_sofort_umschalten()
            elif self.ntx in (2, 3, 4, 5) and (rest == "" or GRID4_RE.match(rest) or RPT_RE.match(rest)) \
                    and jagd is not None:
                jagd.wartend(his, dict(d, msg=msg_fuer_mich))      # ruft mich, während ich im QSO bin
            return
        self._wd_start = time.time() if self.autoButton.isChecked() else self._wd_start
        if self.qso is None or self.qso["call"] != his:
            self._qso_beginnen()
        if kx:
            n = dxm_kontest.naechster_schritt(ka, kx, self.ntx)
            if n is not None:
                if n == 4:
                    self._rr73_mal = 0          # er hat meinen Austausch – RR73 (auch, wenn er es wiederholt)
                if n in (2, 3) and not self.qso.get("rpt_raus"):
                    self.rapport_setzen(d["snr"])       # RST aus dem SNR, mit dem ich ihn gerade höre
                    self.genStdMsgs(schritt=False)
                self._naechste(n)
            return
        if rest in ("RR73", "RRR"):
            self.qso["rst_rcvd"] = self.qso.get("rst_rcvd", "")
            self._naechste(5)
        elif rest == "73":
            if self.qso and his not in self._geloggt and self.ntx in (3, 4, 5) and self.qso.get("rst_rcvd"):
                self.qso_loggen(frage=self.cfg_bool("PromptToLog") and not self.cfg_bool("AutoLog"))
            if self.ntx in (2, 3):
                # Gegenstation beendet gleich mit 73 (statt RR73): einmal 73 zurück, dann fertig
                self._naechste(5)
            if self.ntx == 4 and self.gruss_an():
                # QSO fertig: noch einmal den Gruß (Tx5), danach wie nach einem 73
                self._rr73_mal = 0
                self._naechste(5)
            elif self.ntx == 4:
                # QSO fertig: zurück auf CQ; Tx aus nur, wenn „Tx nach 73 abschalten“ eingestellt ist
                self._rr73_mal = 0
                self._naechste(6)
                if self.cfg_bool("73TxDisable", True):
                    self.autoButton.setChecked(False)
        elif RRPT_RE.match(rest) and self.ntx == 1:
            # „R-13“, obwohl ich noch mit Tx1 rufe und noch keinen Rapport gesendet habe: das kann er so
            # nicht schicken – meist eine unsichere Dekodierung von „-13“. Tx3 (R + mein Rapport) passt in
            # beiden Fällen, RR73 wäre ohne meinen Rapport kein gültiges QSO.
            self.qso["rst_rcvd"] = rest[1:]
            try:
                from dxmonitor import log
                log("Auto-Seq: %s von %s, aber noch kein Rapport gesendet – als Rapport %s gewertet"
                    % (rest, his, rest[1:]))
            except Exception:
                pass
            self.rapport_setzen(d["snr"])
            self.genStdMsgs(schritt=False)
            self._naechste(3)
        elif RRPT_RE.match(rest):
            self.qso["rst_rcvd"] = rest[1:]
            self._rr73_mal = 0                  # er hat mein RR73 nicht gehört / neuer Anlauf
            self._naechste(4)
        elif RPT_RE.match(rest):
            self.qso["rst_rcvd"] = rest
            # Wie WSJT-X: unser Rapport („R-xx“) ist das SNR, mit dem wir ihn gerade hören –
            # nicht der Wert, der noch im Feld „Rapport“ stand (oft -15).
            # Wiederholt er seinen Rapport, nachdem meiner schon raus ist, bleibt meiner gleich.
            if not self.qso.get("rpt_raus"):
                self.rapport_setzen(d["snr"])
                self.genStdMsgs(schritt=False)
            self._naechste(3)
        elif (rest == "" or GRID4_RE.match(rest)) and self.ntx in (1, 6):
            self.rapport_setzen(d["snr"])
            self.genStdMsgs()
            self._naechste(2)

    def _cq_sofort_umschalten(self):
        """Anruf auf mein CQ, aber die Dekodierung kam erst, als mein nächstes CQ schon lief:
        CQ abbrechen und in DERSELBEN Periode antworten (wie WSJT-X) – sonst 15 s Lücke,
        in die gern ein anderer reinfunkt. Nur in den ersten Sekunden, damit die Antwort noch dekodierbar ist."""
        if not self.E.m.get("SofortAntworten", True) or self.respondComboBox.currentIndex() == 0:
            return
        if not self.sender.laeuft() or not str(getattr(self, "_tx_msg", "")).startswith("CQ "):
            return
        plen = float(getattr(self, "TRperiod", PERIODE) or PERIODE)
        jetzt = dxm_zeit.jetzt()
        per = int(jetzt // plen)
        if self._tx_per != per or jetzt - per * plen > 4.0 * plen / 15.0:
            return
        self._cq_wart = 0
        self._pause_per = None
        self._tx_neu = True                     # _tx_ende gibt die Periode wieder frei
        self.sender.anhalten()
        try:
            from dxmonitor import log
            log("Anruf während CQ dekodiert – CQ abgebrochen, Antwort in derselben Periode")
        except Exception:
            pass

    def _cq_antwort_waehlen(self):
        wahl = self.respondComboBox.currentIndex()      # 0 None, 1 First, 2 Max Dist, 3 Max dB, 4 Min dB
        liste, self._anrufer = self._anrufer, []
        try:
            from dxmonitor import log
            log("CQ-Antwort: %d Anrufer %s, Auswahl %d, Tx%d" % (len(liste), [d["msg"] for d in liste], wahl, self.ntx))
        except Exception:
            pass
        if wahl == 0 or not liste or self.ntx != 6:
            return
        d = self._anrufer_waehlen(liste)
        w = _woerter(d["msg"])
        rest = w[2] if len(w) > 2 else ""
        self.dxCallEntry.setText(w[1])
        self.dxGridEntry.setText(rest if GRID4_RE.match(rest) and rest != "RR73" else "")
        self.rapport_setzen(d["snr"])
        self.RxFreqSpinBox.setValue(int(d["df"]))
        self.genStdMsgs()
        self.qso = None
        self._qso_beginnen()
        ka = self.kontest()
        kx = dxm_kontest.zerlegen(w[2:]) if ka else None
        if kx:
            # Contest: auf den Locator gleich R + Locator (Gitter-Conteste) bzw. RST + Nummer (FT Roundup)
            self._kontest_merken(ka, kx)
            self._naechste(dxm_kontest.naechster_schritt(ka, kx, 6) or 2)
        elif RPT_RE.match(rest):
            self.qso["rst_rcvd"] = rest
            self._naechste(3)
        else:
            self._naechste(2)

    def _anrufer_waehlen(self, liste):
        """Aus mehreren Anrufern einen wählen wie „Antwort auf CQ“ (WS): erster, weitester, stärkster, schwächster."""
        wahl = self.respondComboBox.currentIndex()
        a = dxm_cty.grid_to_ll(self.my_grid)

        def entfernung(d):
            w = _woerter(d["msg"])
            g = w[2] if len(w) > 2 and GRID4_RE.match(w[2]) else ""
            p = dxm_cty.grid_to_ll(g) if g else None
            if not p:
                lk = self.cty.lookup(w[1])
                p = (lk["e"]["lat"], lk["e"]["lon"]) if lk else None
            return dxm_cty.dist_az(a, p)[0] if a and p else 0

        if wahl == 2:
            d = max(liste, key=entfernung)
        elif wahl == 3:
            d = max(liste, key=lambda d: d["snr"])
        elif wahl == 4:
            d = min(liste, key=lambda d: d["snr"])
        else:
            d = liste[0]
        return d

    # ---------- CQ DX ----------
    def cq_dx_gesperrt(self, msg):
        """„CQ DX“ heißt: nur Stationen anderer Kontinente sollen antworten. Ruft eine Station aus meinem
        eigenen Kontinent CQ DX, wird sie nicht angerufen – weder per Doppelklick noch von Wait & Pounce
        (Einstellungen → DX Expedition, abschaltbar). Rückgabe: Hinweistext, oder "" wenn nicht gesperrt."""
        if not self.E.m.get("CqDxSperre", True):
            return ""
        w = _woerter(msg or "")
        if len(w) < 3 or w[0] != "CQ" or w[1] != "DX" or not self.my_call:
            return ""
        try:
            ich, er = self.cty.lookup(self.my_call), self.cty.lookup(w[2])
        except Exception:
            return ""
        if not ich or not er or not ich.get("cont") or ich.get("cont") != er.get("cont"):
            return ""
        kont = {"EU": "Europa", "AF": "Afrika", "AS": "Asien", "NA": "Nordamerika", "SA": "Südamerika",
                "OC": "Ozeanien", "AN": "Antarktis"}.get(ich["cont"], ich["cont"])
        return "%s ruft CQ DX – Stationen aus %s rufen ihn nicht an (Sperre: Kasten Automatik → CQ DX)." % (w[2], kont)

    def cq_dx_ruft_gerade(self, call):
        """Ist die letzte Nachricht dieser Station (höchstens 10 Minuten alt) ein gesperrtes CQ DX? → Hinweistext."""
        x = getattr(self, "_zuletzt_von", {}).get((call or "").strip().upper())
        if not x or time.time() - x[0] > 600:
            return ""
        return self.cq_dx_gesperrt(x[1])

    def cq_dx_hinweis(self, call, text, abgebrochen=False, automatisch=False):
        """Sperre hat gegriffen: Statuszeile und roter Balken im Fenster Rx-Frequenz. Bei Wait & Pounce
        (automatisch) je Station höchstens alle 2 Minuten ein Balken, damit das Fenster nicht vollläuft."""
        self.status(text, 20000)
        if automatisch:
            merk = self.__dict__.setdefault("_cq_dx_balken", {})
            if time.time() - merk.get(call, 0) < 120:
                return
            merk[call] = time.time()
        grund = self.tr_("ruft CQ DX – eigener Kontinent gesperrt (Automatik → CQ DX)")
        if abgebrochen:
            self._balken("✖ %s: %s %s" % (self.tr_("Abgebrochen"), call, grund), "#dc2626")
        else:
            self._balken("⛔ %s %s" % (call, grund), "#dc2626")

    # ---------- Doppelklick (QuickCall) ----------
    def nach_doppelklick(self, zeile, msg):
        """Nach dem Übernehmen der Station: Periode umdrehen und Tx-Schritt wie WSJT-X wählen."""
        self._benutzer()
        m = re.match(r"^(\d\d):?(\d\d):?(\d\d)", zeile.strip())
        if m:
            sek = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            seine_gerade = int(sek // float(getattr(self, "TRperiod", PERIODE) or PERIODE)) % 2 == 0
            self.txFirstCheckBox.setChecked(False if self.hound_an() else not seine_gerade)
        w = _woerter(sammel_aufloesen(msg[4:] if msg.startswith("TU; ") else msg, self.my_call))
        n = 1
        ka = self.kontest()
        kx = None
        if ka and len(w) >= 3 and w[0] in (self.my_call, basis_call(self.my_call)):
            kx = dxm_kontest.zerlegen(w[2:])
        if kx:
            n = dxm_kontest.naechster_schritt(ka, kx, 1) or 1     # Contest: Austausch statt Rapport
        elif len(w) >= 3 and w[0] in (self.my_call, basis_call(self.my_call)):
            r = w[2]
            if RRPT_RE.match(r):
                n = 4
            elif RPT_RE.match(r):
                n = 3
            elif r in ("RRR", "RR73"):
                n = 5
            elif GRID4_RE.match(r):
                n = 2
        self.qso = None
        self._qso_beginnen()
        self._rufe = ("", 0)
        if kx:
            self._kontest_merken(ka, kx)
        elif n >= 3 and len(w) >= 3:
            self.qso["rst_rcvd"] = w[2].lstrip("R") if w[2] not in ("RRR", "RR73") else ""
        self._naechste(n)
        if self.cfg_bool("QuickCall"):
            self.autoButton.setChecked(True)

    # ---------- Loggen ----------
    def qso_loggen(self, frage=False):
        q = self.qso or {}
        call = (q.get("call") or self.dxCallEntry.text()).strip().upper()
        if not call:
            self.status("Kein DX-Rufzeichen zum Loggen.")
            return
        jetzt = datetime.now(timezone.utc)
        on = q.get("on") or jetzt
        dial = q.get("dial") or self.dial
        tx = q.get("tx") or self.TxFreqSpinBox.value()
        f_mhz = (dial if self.cfg_bool("LogDialFrequency") else dial + tx) / 1e6
        from dxmonitor import band_of
        rec = {"CALL": call, "GRIDSQUARE": q.get("grid") or self.dxGridEntry.text().strip().upper(), "MODE": adif_mode(getattr(self, "mode", "FT8"))[0], "SUBMODE": adif_mode(getattr(self, "mode", "FT8"))[1],
               "RST_SENT": q.get("rst_sent") or self.report(), "RST_RCVD": q.get("rst_rcvd", ""),
               "QSO_DATE": on.strftime("%Y%m%d"), "TIME_ON": on.strftime("%H%M%S"),
               "QSO_DATE_OFF": jetzt.strftime("%Y%m%d"), "TIME_OFF": jetzt.strftime("%H%M%S"),
               "BAND": band_of(int(dial)).lower(), "FREQ": "%.6f" % f_mhz,
               "STATION_CALLSIGN": self.my_call, "MY_GRIDSQUARE": self.my_grid,
               "TX_PWR": self.cfg("TxPower", ""), "COMMENT": "", "NAME": ""}
        ka = q.get("kontest", self.kontest()) if q.get("call") == call else self.kontest()
        nummer_x = None
        if ka:
            # Contest: Austausch ins Logbuch (STX/SRX bzw. STX_STRING/SRX_STRING, CONTEST_ID) wie WSJT-X
            if ka == dxm_kontest.RTTY:
                x_s = q.get("x_sent") or self.kontest_austausch()
                rs = q.get("rst_sent", "")
                rec["RST_SENT"] = rs if dxm_kontest.RST_RE.match(rs) else dxm_kontest.rst(self.rptSpinBox.value())
                rr = q.get("rst_rcvd", "")
                rec["RST_RCVD"] = rr if dxm_kontest.RST_RE.match(rr) else ""
                if x_s.isdigit():
                    nummer_x = x_s
            else:
                x_s = self.my_grid[:4]
            rec.update(dxm_kontest.adif_felder(ka, x_s, q.get("x_rcvd", "")))
        if frage:
            dlg = LogDialog(self, rec)
            if dlg.exec_() != QDialog.Accepted:
                return
            rec = dlg.werte()
        if self.schon_im_log(rec):
            self._geloggt.add(call)
            self.status("%s steht heute auf %s schon im Logbuch – nicht doppelt eingetragen." % (call, rec.get("BAND", "")), 10000)
            self._log_zeile(rec, doppelt=True)
            self._kontest_weiterzaehlen(nummer_x)
            return
        if self._adif_schreiben(rec):
            self._geloggt.add(call)
            self.status("QSO mit %s geloggt." % call, 8000)
            self._log_zeile(rec)
            self._kontest_weiterzaehlen(nummer_x)

    def _kontest_weiterzaehlen(self, nummer_x):
        """Laufende Nummer nach dem QSO um 1 weiter – nur, wenn dieses QSO die aktuelle Nummer bekommen hat
        (wie WSJT-X acceptQSO). Die gesendete Nummer ist damit vergeben, auch wenn das QSO schon im Log stand."""
        sb = getattr(self, "sbSerialNumber", None)
        if sb is None or not nummer_x or int(nummer_x) != sb.value():
            return
        sb.setValue(min(7999, sb.value() + 1))

    # ---------- QSO aus dem Empfangenen zusammensetzen (zum Nachtragen ins Logbuch) ----------
    def qso_rekonstruieren(self, call, bis=None):
        """Aus Bandaktivität (auch nach Neustart) und Gesendetem: Rapporte, Locator, Beginn/Ende, Band."""
        from dxmonitor import band_of
        my = self.my_call
        call = call.upper()
        ereignisse = []                                     # (Zeit, Richtung, Wort, Dial, Freq)
        cb = basis_call(call)
        for d in getattr(self, "_archiv", []):
            w = _woerter(sammel_aufloesen(d.get("msg", ""), my))
            if len(w) >= 2 and w[0] == my and basis_call(w[1]) == cb:            # er an mich
                ereignisse.append((d["ts"] / 1000.0, "rx", w[2] if len(w) > 2 else "", d.get("dial") or self.dial, d.get("df", 0)))
            elif len(w) >= 2 and basis_call(w[0]) == cb and w[1] == my:          # ich an ihn (eigenes Signal mitgehört)
                ereignisse.append((d["ts"] / 1000.0, "tx", w[2] if len(w) > 2 else "", d.get("dial") or self.dial, d.get("df", 0)))
        for t, msg, dial, f in self._gesendet:
            if ";" in msg:                                      # eigene Doppel-Nachricht „A RR73; B <ICH> -08“
                t1, _, t2 = msg.partition(";")
                w1, w2 = _woerter(t1), _woerter(t2)
                if len(w1) >= 2 and basis_call(w1[0]) == cb:
                    ereignisse.append((t, "tx", w1[1], dial, f))
                elif len(w2) >= 3 and basis_call(w2[0]) == cb:
                    ereignisse.append((t, "tx", w2[2], dial, f))
                continue
            w = _woerter(msg)
            if len(w) >= 2 and basis_call(w[0]) == cb and w[1] == my:
                ereignisse.append((t, "tx", w[2] if len(w) > 2 else "", dial, f))
        if bis:
            ereignisse = [e for e in ereignisse if e[0] <= bis + 60]
        if not ereignisse:
            return None
        ereignisse.sort()
        # nur das letzte zusammenhängende QSO (Lücke > 15 Minuten trennt)
        block = [ereignisse[-1]]
        for e in reversed(ereignisse[:-1]):
            if block[0][0] - e[0] > 900:
                break
            block.insert(0, e)
        rec = {"CALL": call, "MODE": adif_mode(getattr(self, "mode", "FT8"))[0], "SUBMODE": adif_mode(getattr(self, "mode", "FT8"))[1], "RST_SENT": "", "RST_RCVD": "", "GRIDSQUARE": ""}
        tx_f = None
        for t, wer, wort, dial, f in block:
            if wer == "rx":
                if RRPT_RE.match(wort):
                    rec["RST_RCVD"] = wort[1:]
                elif RPT_RE.match(wort):
                    rec["RST_RCVD"] = wort
                elif GRID4_RE.match(wort) and wort != "RR73":
                    rec["GRIDSQUARE"] = wort
            else:
                tx_f = (dial, f)
                if RRPT_RE.match(wort):
                    rec["RST_SENT"] = wort[1:]
                elif RPT_RE.match(wort):
                    rec["RST_SENT"] = wort
        anfang, ende = time.gmtime(block[0][0]), time.gmtime(block[-1][0])
        dial = block[-1][3]
        f_mhz = ((tx_f[0] + tx_f[1]) if tx_f else (dial + block[-1][4])) / 1e6
        if self.cfg_bool("LogDialFrequency"):
            f_mhz = dial / 1e6
        rec.update({"QSO_DATE": time.strftime("%Y%m%d", anfang), "TIME_ON": time.strftime("%H%M%S", anfang),
                    "QSO_DATE_OFF": time.strftime("%Y%m%d", ende), "TIME_OFF": time.strftime("%H%M%S", ende),
                    "BAND": band_of(int(dial)).lower(), "FREQ": "%.6f" % f_mhz,
                    "STATION_CALLSIGN": my, "MY_GRIDSQUARE": self.my_grid, "TX_PWR": self.cfg("TxPower", ""),
                    "NAME": "", "COMMENT": ""})
        if not rec["GRIDSQUARE"] and self.dxCallEntry.text().strip().upper() == call:
            rec["GRIDSQUARE"] = self.dxGridEntry.text().strip().upper()
        rec["_vollstaendig"] = bool(rec["RST_SENT"] and rec["RST_RCVD"])
        # als QSO zählt es erst, wenn 73 bzw. RR73 gesendet oder empfangen wurde
        rec["_73"] = any(e[2] in ("RR73", "73") for e in block)
        rec["_ende"] = block[-1][0]
        return rec

    def offene_qsos(self, stunden=24):
        """QSO-Partner der letzten Stunden, mit denen 73/RR73 gewechselt wurde und die noch nicht im Log stehen."""
        my = self.my_call
        grenze = time.time() - stunden * 3600
        partner = []
        for d in getattr(self, "_archiv", []):
            w = _woerter(sammel_aufloesen(d.get("msg", ""), my))
            if d["ts"] / 1000.0 >= grenze and len(w) >= 3 and w[0] == my and w[1] not in partner \
                    and (RPT_RE.match(w[2]) or RRPT_RE.match(w[2]) or w[2] in ("RR73", "RRR", "73")):
                partner.append(w[1])
        im_log = set()
        lb = getattr(self, "logbuch", None)
        if lb is not None:
            if not lb.geladen:
                lb.laden()
            im_log = {(q["call"], q["datum"]) for q in lb.qsos}
        ergebnis = []
        for c in partner:
            rec = self.qso_rekonstruieren(c)
            if rec and rec["_73"] and (c, rec["QSO_DATE"]) not in im_log and c not in self._geloggt:
                ergebnis.append(rec)
        ergebnis.sort(key=lambda r: r["_ende"], reverse=True)
        return ergebnis

    def qso_nachtragen(self, call=None, rec=None):
        """Logbuch-Fenster öffnen (vorausgefüllt) und das QSO eintragen."""
        if rec is None and call:
            rec = self.qso_rekonstruieren(call)
        if rec is None:
            from dxmonitor import band_of
            jetzt = time.gmtime()
            rec = {"CALL": (call or "").upper(), "GRIDSQUARE": "", "MODE": adif_mode(getattr(self, "mode", "FT8"))[0], "SUBMODE": adif_mode(getattr(self, "mode", "FT8"))[1], "RST_SENT": "", "RST_RCVD": "",
                   "QSO_DATE": time.strftime("%Y%m%d", jetzt), "TIME_ON": time.strftime("%H%M%S", jetzt),
                   "TIME_OFF": time.strftime("%H%M%S", jetzt), "BAND": band_of(int(self.dial)).lower(),
                   "FREQ": "%.6f" % ((self.dial + self.TxFreqSpinBox.value()) / 1e6),
                   "STATION_CALLSIGN": self.my_call, "MY_GRIDSQUARE": self.my_grid,
                   "TX_PWR": self.cfg("TxPower", ""), "NAME": "", "COMMENT": ""}
        rec = {k: v for k, v in rec.items() if not k.startswith("_")}
        dlg = LogDialog(self, rec)
        dlg.setWindowTitle("QSO ins Logbuch eintragen")
        if dlg.exec_() != QDialog.Accepted:
            return False
        rec = dlg.werte()
        if not rec.get("CALL"):
            return False
        rec["CALL"] = rec["CALL"].upper()
        if self.schon_im_log(rec):
            from PyQt5.QtWidgets import QMessageBox
            if QMessageBox.question(self, "Schon im Logbuch",
                                    "%s steht am %s auf %s schon im Logbuch.\n\nTrotzdem ein zweites Mal eintragen?"
                                    % (rec["CALL"], rec.get("QSO_DATE", ""), rec.get("BAND", "")),
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return False
        if self._adif_schreiben(rec):
            self._geloggt.add(rec["CALL"])
            self.status("QSO mit %s ins Logbuch eingetragen." % rec["CALL"], 8000)
            self._log_zeile(rec)
            return True
        return False

    def schon_im_log(self, rec):
        """Gleiches Rufzeichen am gleichen Tag auf dem gleichen Band schon im Log?"""
        lb = getattr(self, "logbuch", None)
        if lb is None:
            return False
        if not lb.geladen:
            lb.laden()
        call, datum, band = rec.get("CALL", "").upper(), rec.get("QSO_DATE", ""), rec.get("BAND", "").lower()
        return any(q["call"] == call and q["datum"] == datum and (not band or not q["band"] or q["band"] == band)
                   for q in lb.qsos)

    def _log_zeile(self, rec, doppelt=False):
        """Im rechten Fenster (Rx-Frequenz) eine grüne Zeile: das QSO steht im Logbuch."""
        try:
            from PyQt5.QtGui import QColor
            if doppelt:
                text = "  ✔ %s steht heute auf %s schon im Logbuch – nicht doppelt eingetragen" % (rec["CALL"], rec.get("BAND", ""))
                self.decodedTextBrowser2.insertText(text, QColor("#15803d"), QColor("#ffffff"))
                self.decodedTextBrowser2.ensureCursorVisible()
                return
            x = dxm_kontest.austausch(rec, self.my_grid)       # Contest: Austausch statt Rapport zeigen
            gesendet, empfangen = x if x else (rec.get("RST_SENT", ""), rec.get("RST_RCVD", ""))
            text = "  ✔ Logbuch: %s · %s · gesendet %s / empfangen %s · %s:%s UTC" % (
                rec["CALL"], rec.get("BAND", ""), gesendet or "–", empfangen or "–",
                rec.get("TIME_OFF", "")[:2], rec.get("TIME_OFF", "")[2:4])
            self.decodedTextBrowser2.insertText(text, QColor("#16a34a"), QColor("#ffffff"))
            self.decodedTextBrowser2.ensureCursorVisible()
        except Exception as e:
            self.status("Logzeile: %s" % e)

    def _adif_schreiben(self, rec):
        pfad = getattr(self, "log_pfad", "") or ""
        if not pfad:
            QMessageBox.warning(self, "Loggen", "Kein Log-Pfad bekannt (wsjtx_log.adi).")
            return False
        neu = not os.path.isfile(pfad)
        felder = "".join("<%s:%d>%s " % (k.lower(), len(str(v)), v) for k, v in rec.items() if str(v) != "")
        try:
            os.makedirs(os.path.dirname(pfad), exist_ok=True)
            with open(pfad, "a", encoding="utf-8", newline="\n") as f:
                if neu:
                    f.write("WSJT-X ADIF Export<eoh>\n")
                f.write(felder + "<eor>\n")
        except OSError as e:
            QMessageBox.warning(self, "Loggen", "Konnte nicht ins Log schreiben: %s" % e)
            return False
        self.logbook.add(rec["CALL"], rec.get("GRIDSQUARE", ""), rec.get("BAND", ""), rec.get("SUBMODE") or rec.get("MODE") or "FT8")
        self._letztes_qso = dict(rec)
        try:
            self._gearbeitet_neu_zeigen()                  # Menü Filter: die Station gleich aus Stationen und Karte nehmen
        except Exception:
            pass
        if getattr(self, "cloudlog", None):               # Cloudlog / Wavelog (Datei → Log-Upload)
            self.cloudlog.senden(rec)
        if getattr(self, "udp", None):                    # QSO Logged + Logged ADIF an Logbuchprogramme (UDP)
            try:
                self.udp.qso_geloggt(rec)
            except Exception as e:
                from dxmonitor import log
                log("UDP: QSO nicht gemeldet (%s)" % e)
        return True


class LogDialog(QDialog):
    """Kleines „QSO loggen“-Fenster (wie WSJT-X LogQSO)."""
    FELDER = [("CALL", "Rufzeichen"), ("GRIDSQUARE", "Locator"), ("QSO_DATE", "Datum (UTC)"), ("TIME_ON", "Beginn (UTC)"),
              ("TIME_OFF", "Ende (UTC)"), ("BAND", "Band"), ("FREQ", "Frequenz (MHz)"), ("MODE", "Betriebsart"),
              ("RST_SENT", "Rapport gesendet"), ("RST_RCVD", "Rapport empfangen"), ("TX_PWR", "Leistung"),
              ("NAME", "Name"), ("COMMENT", "Kommentar")]
    # nur bei Contest-QSOs (dxm_kontest.adif_felder)
    KONTEST = [("STX", "Nummer gesendet"), ("SRX", "Nummer empfangen"), ("STX_STRING", "Austausch gesendet"),
               ("SRX_STRING", "Austausch empfangen"), ("CONTEST_ID", "Contest")]

    def __init__(self, parent, rec):
        super().__init__(parent)
        self.setWindowTitle("QSO loggen")
        self.rec = dict(rec)
        lay = QFormLayout(self)
        self.felder = {}
        for k, text in self.FELDER + [x for x in self.KONTEST if x[0] in rec]:
            e = QLineEdit(str(rec.get(k, "")))
            self.felder[k] = e
            lay.addRow(text + ":", e)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Loggen")
        bb.button(QDialogButtonBox.Cancel).setText("Abbrechen")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addRow(bb)

    def werte(self):
        for k, e in self.felder.items():
            self.rec[k] = e.text().strip()
        self.rec["QSO_DATE_OFF"] = self.rec.get("QSO_DATE_OFF") or self.rec["QSO_DATE"]
        return self.rec
