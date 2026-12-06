# -*- coding: utf-8 -*-
"""Log-Upload zu den Diensten, die für Diplome zählen.

LoTW (ARRL): automatisch über das kostenlose ARRL-Programm TQSL (offizieller Weg für Logprogramme).
DCL (DARC), eQSL, Club Log, QRZ.com: WSJT-X DX Expedition legt eine ADIF-Datei mit den noch nicht
hochgeladenen QSOs bereit und öffnet die Seite im Browser; das Hochladen machst du dort selbst.
Für jeden Dienst wird getrennt gemerkt, bis zu welchem QSO schon hochgeladen wurde.
"""
import os
import subprocess
import threading
import time

from PyQt5.QtCore import QObject, Qt, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout,
                             QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout)

import dxm_export as X

DIENSTE = [
    ("lotw", "LoTW (ARRL)", "https://lotw.arrl.org/",
     "Für DXCC, WAS, WAZ. Automatisch über das kostenlose ARRL-Programm TQSL."),
    ("dcl", "DCL (DARC)", "https://dcl.darc.de/",
     "Für DARC-Diplome wie DLD, WAE, WAC. Im DCL unter ADIF-Import hochladen."),
    ("eqsl", "eQSL", "https://www.eqsl.cc/qslcard/EnterADIF.cfm",
     "eQSL-Karten und eQSL-Diplome. Öffnet gleich die Seite „Upload ADIF Log“."),
    ("clublog", "Club Log", "https://clublog.org/",
     "DXCC-Übersicht und QSL-Anfragen (OQRS). Dort unter Upload hochladen."),
    ("qrz", "QRZ.com", "https://logbook.qrz.com/",
     "QRZ-Logbuch: Settings → ADIF Import. Mit Abo automatisch: „API-Schlüssel …“."),
]
NAME = {k: n for k, n, _, _ in DIENSTE}

# Rückgabewerte von TQSL (laut ARRL)
TQSL_CODES = {
    0: "erfolgreich hochgeladen",
    1: "abgebrochen",
    2: "von LoTW abgelehnt",
    3: "unerwartete Antwort vom LoTW-Server",
    4: "TQSL-Fehler",
    5: "TQSL-Bibliotheksfehler",
    6: "Datei konnte nicht geöffnet werden",
    7: "Ausgabedatei konnte nicht geschrieben werden",
    8: "nichts Neues: alle QSOs waren schon bei LoTW",
    9: "hochgeladen, einige QSOs waren schon bei LoTW",
    10: "TQSL hat den Aufruf abgelehnt",
    11: "keine Verbindung zu LoTW",
}


def _tqsl_zeilen(roh):
    """Ausgabe von TQSL in Zeilen – ohne die Versionszeile und die Schlusszeile „Final Status“."""
    if not roh:
        return []
    for enc in ("utf-8", "cp1252"):
        try:
            t = roh.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        t = roh.decode("utf-8", "replace")
    aus = []
    for z in t.splitlines():
        z = z.strip()
        if not z or z.startswith("TQSL Version") or z.lower().startswith(("final status", "endstatus")):
            continue
        aus.append(z)
    return aus


def _tqsl_fehlertext(code, text, zeilen, ort):
    """Fehlertext für das Fenster: die eigentliche Meldung von TQSL statt nur „Final Status“."""
    zeile = zeilen[-1][:200] if zeilen else ""
    if code == 10 and ort:
        # Mit -x beendet sich TQSL mit Code 10, wenn es den Standort (-l) nicht gibt.
        hinweis = ("Standort „%s“ gibt es in TQSL nicht. In TQSL unter „Standort“ → „Hinzufügen eines Standortes“ "
                   "genau mit diesem Namen anlegen (oder hier den Namen eintragen, den der Standort in TQSL hat)." % ort)
        if not zeile or "standort" in zeile.lower() or "location" in zeile.lower():
            return hinweis
        return "%s – %s (Gibt es in TQSL den Standort „%s“?)" % (text, zeile, ort)
    return text + (" – " + zeile if zeile else "")


def tqsl_suchen():
    for p in (r"C:\Program Files (x86)\TrustedQSL\tqsl.exe", r"C:\Program Files\TrustedQSL\tqsl.exe",
              "/usr/bin/tqsl", "/usr/local/bin/tqsl", "/Applications/TrustedQSL/tqsl.app/Contents/MacOS/tqsl"):
        if os.path.isfile(p):
            return p
    return ""


class Upload(QObject):
    geaendert = pyqtSignal()
    lotw_fertig = pyqtSignal(int, str)

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.vorgemerkt = {}

    @property
    def pfad(self):
        return getattr(self.app, "log_pfad", "") or ""

    def cfg(self, key):
        if key == "qrz":                       # gleicher Zähler wie im QRZ.com-Fenster
            return self.app.E.m.setdefault("QRZ", {})
        return self.app.E.m.setdefault("Upload", {}).setdefault(key, {})

    def aktiv(self):
        return self.app.E.m.setdefault("UploadAktiv", ["lotw", "dcl", "eqsl", "clublog", "qrz"])

    def _amateurfunk(self, recs):
        """Nur Amateurfunk-QSOs: CB-Funk (11 m) und QSOs mit einem anderen eigenen Rufzeichen
        (z. B. dem CB-Rufzeichen) gehen zu keinem Dienst. Im Log bleiben sie unverändert."""
        import dxm_log
        mein = getattr(self.app, "my_call", "") or ""
        return [r for r in recs if dxm_log.amateurfunk(r, mein)]

    def offen(self, key):
        recs, _ = X.lesen(self.pfad, int(self.cfg(key).get("ExportOffset", 0)))
        return len(self._amateurfunk(recs))

    def offen_max(self):
        werte = [(self.offen(k), k) for k in self.aktiv()]
        return max(werte) if werte else (0, "")

    def datei(self, key):
        """Schreibt die offenen QSOs für einen Dienst. Zähler erst mit erledigt() weiter."""
        recs, groesse = X.lesen(self.pfad, int(self.cfg(key).get("ExportOffset", 0)))
        from dxm_qrz import eigenes_rufzeichen
        recs = [eigenes_rufzeichen(r, alle=(key == "qrz")) for r in self._amateurfunk(recs)]
        if key == "lotw":
            ordner = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "WSJT-X DX Expedition", "Upload")
        else:
            ordner = os.path.join(os.path.expanduser("~"), "Desktop")
            if not os.path.isdir(ordner):
                ordner = os.path.expanduser("~")
        os.makedirs(ordner, exist_ok=True)
        ziel = os.path.join(ordner, "Upload_%s.adi" % NAME[key].split()[0].replace(".", ""))
        X.schreibe_adi(recs, ziel, "WSJT-X DX Expedition ADIF Export für %s" % NAME[key])
        self.vorgemerkt[key] = groesse
        return ziel, len(recs)

    def erledigt(self, key):
        if key in self.vorgemerkt:
            self.cfg(key)["ExportOffset"] = self.vorgemerkt.pop(key)
            self.app.E.speichern()
            self.geaendert.emit()

    # ---------- LoTW über TQSL ----------
    def lotw_senden(self):
        c = self.cfg("lotw")
        tqsl = c.get("TQSL") or tqsl_suchen()
        if not tqsl or not os.path.isfile(tqsl):
            self.lotw_fertig.emit(-1, "TQSL nicht gefunden.")
            return
        ziel, n = self.datei("lotw")
        if not n:
            self.lotw_fertig.emit(-2, "Keine neuen QSOs für LoTW.")
            return
        befehl = [tqsl, "-d", "-u", "-a", "compliant", "-x"]
        if c.get("Ort"):
            befehl += ["-l", c["Ort"]]
        befehl.append(ziel)

        def lauf():
            try:
                flags = 0x08000000 if os.name == "nt" else 0      # kein schwarzes Fenster
                r = subprocess.run(befehl, capture_output=True, timeout=600, creationflags=flags)
                code = r.returncode
                text = TQSL_CODES.get(code, "TQSL meldet Code %d" % code)
                if code not in (0, 8, 9):
                    text = _tqsl_fehlertext(code, text, _tqsl_zeilen(r.stderr) + _tqsl_zeilen(r.stdout), c.get("Ort", ""))
            except Exception as e:
                code, text = 4, "TQSL konnte nicht gestartet werden (%s)" % e
            try:
                self.lotw_fertig.emit(code, "%d QSOs: %s" % (n, text) if code in (0, 9) else text)
            except RuntimeError:
                pass

        threading.Thread(target=lauf, daemon=True).start()


class UploadDialog(QDialog):
    def __init__(self, app, up):
        super().__init__(app)
        self.app, self.up = app, up
        self.setWindowTitle("Log-Upload")
        lay = QVBoxLayout(self)
        kopf = QLabel("Hier lädst du deine QSOs zu den Diensten hoch, die für Diplome zählen. "
                      "Für jeden Dienst wird getrennt gemerkt, was schon oben ist.")
        kopf.setWordWrap(True)
        lay.addWidget(kopf)
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        for i, t in enumerate(("Benutzen", "Dienst", "Neu", "", "", "")):
            if t:
                lab = QLabel("<b>%s</b>" % t)
                g.addWidget(lab, 0, i)
        self.zeilen = {}
        aktiv = up.aktiv()
        for r, (key, name, url, info) in enumerate(DIENSTE, 1):
            cb = QCheckBox()
            cb.setChecked(key in aktiv)
            cb.toggled.connect(lambda an, k=key: self._aktiv(k, an))
            n = QLabel()
            n.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            hoch = QPushButton("Senden" if key == "lotw" else "Hochladen …")
            hoch.clicked.connect(lambda _=False, k=key: self._hoch(k))
            fertig = QPushButton("Erledigt")
            fertig.setToolTip("Klicken, wenn du die Datei beim Dienst hochgeladen hast")
            fertig.setEnabled(False)
            fertig.clicked.connect(lambda _=False, k=key: self._erledigt(k))
            hinweis = QLabel(info)
            hinweis.setWordWrap(True)
            hinweis.setStyleSheet("color: gray")
            hoch.setMinimumWidth(hoch.sizeHint().width() + 16)
            fertig.setMinimumWidth(fertig.sizeHint().width() + 16)
            g.addWidget(cb, r * 2 - 1, 0, Qt.AlignCenter)
            nl = QLabel("<b>%s</b>" % name)
            nl.setMinimumWidth(nl.sizeHint().width() + 8)
            g.addWidget(nl, r * 2 - 1, 1)
            g.addWidget(n, r * 2 - 1, 2)
            g.addWidget(hoch, r * 2 - 1, 3)
            g.addWidget(fertig, r * 2 - 1, 4)
            g.addWidget(hinweis, r * 2, 1, 1, 5)
            if key == "lotw":
                fertig.hide()
            if key == "qrz":
                sk = QPushButton("API-Schlüssel …")
                sk.setToolTip("QRZ.com-API-Schlüssel eintragen und prüfen (braucht ein QRZ-Abo ab Stufe XML).\n"
                              "Mit Schlüssel gehen neue QSOs auf Wunsch automatisch zu QRZ.com.")
                sk.setMinimumWidth(sk.sizeHint().width() + 16)
                sk.clicked.connect(lambda _=False: (self.app.qrz_dialog(), self.auffrischen()
                                                    if hasattr(self, "auffrischen") else None))
                g.addWidget(sk, r * 2 - 1, 5)
            self.zeilen[key] = (n, hoch, fertig)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)
        # LoTW-Einstellungen
        linie = QFrame()
        linie.setFrameShape(QFrame.HLine)
        linie.setFrameShadow(QFrame.Sunken)
        lay.addWidget(linie)
        c = up.cfg("lotw")
        z1 = QHBoxLayout()
        z1.addWidget(QLabel("TQSL:"))
        self.tqsl = QLineEdit(c.get("TQSL") or tqsl_suchen())
        self.tqsl.setPlaceholderText("nicht gefunden – kostenlos bei lotw.arrl.org (TQSL)")
        such = QPushButton("…")
        such.setFixedWidth(30)
        such.clicked.connect(self._tqsl_waehlen)
        z1.addWidget(self.tqsl, 1)
        z1.addWidget(such)
        z1.addWidget(QLabel("Standort in TQSL:"))
        self.ort = QLineEdit(c.get("Ort", ""))
        self.ort.setPlaceholderText("z. B. Ebelsbach (leer = den einzigen Standort nehmen)")
        z1.addWidget(self.ort, 1)
        lay.addLayout(z1)
        tq = QLabel("Für LoTW brauchst du einmalig ein LoTW-Konto mit Rufzeichen-Zertifikat und TQSL mit einem "
                    "„Station Location“ (Standort). TQSL meldet selbst, wenn QSOs schon bei LoTW sind.")
        tq.setWordWrap(True)
        tq.setStyleSheet("color: gray")
        lay.addWidget(tq)
        # LoTW automatisch: senden und Bestätigungen holen
        self.lotw_auto = QCheckBox("LoTW automatisch: neue QSOs von selbst senden (höchstens alle 10 Min.)")
        self.lotw_auto.setChecked(bool(c.get("Auto", False)))
        self.lotw_auto.toggled.connect(lambda an: (c.__setitem__("Auto", an), self.app.E.speichern()))
        lay.addWidget(self.lotw_auto)
        z2 = QHBoxLayout()
        self.lotw_holen = QCheckBox("Bestätigungen holen (alle 6 Std.), LoTW-Kennwort:")
        self.lotw_holen.setChecked(bool(c.get("Holen", False)))
        self.lotw_holen.toggled.connect(lambda an: (c.__setitem__("Holen", an), self.app.E.speichern()))
        self.lotw_pw = QLineEdit()
        self.lotw_pw.setEchoMode(QLineEdit.Password)
        self.lotw_pw.setPlaceholderText("gespeichert" if c.get("PW") else "aus der ARRL-Mail")
        self.lotw_pw.setMinimumWidth(170)
        self.lotw_pw.setToolTip("Das Kennwort für lotw.arrl.org (kommt mit der Mail der ARRL).\n"
                                "Wird verschlüsselt gespeichert – nur dein Windows-Konto kann es lesen.")
        self.lotw_pw.editingFinished.connect(self._lotw_pw_speichern)
        jetzt = QPushButton("Jetzt holen")
        jetzt.clicked.connect(self._lotw_holen_jetzt)
        z2.addWidget(self.lotw_holen)
        z2.addWidget(self.lotw_pw, 1)
        z2.addWidget(jetzt)
        lay.addLayout(z2)
        self.lotw_stand = QLabel("")
        self.lotw_stand.setStyleSheet("color: gray")
        self.lotw_stand.setWordWrap(True)
        lay.addWidget(self.lotw_stand)
        auto = getattr(self.app, "lotw_auto", None)
        if auto is not None:
            self.lotw_stand.setText(auto.text())
            auto.geholt.connect(self._lotw_geholt)
        self._cloudlog_bereich(lay)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        lay.addWidget(self.status)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.button(QDialogButtonBox.Close).setText("Schließen")
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        up.lotw_fertig.connect(self._lotw_fertig)
        self.zaehlen()
        self.setMinimumWidth(760)

    # ---------- Cloudlog / Wavelog ----------
    def _cloudlog_bereich(self, lay):
        cl = getattr(self.app, "cloudlog", None)
        if cl is None:
            return
        from PyQt5.QtWidgets import QComboBox
        linie = QFrame()
        linie.setFrameShape(QFrame.HLine)
        linie.setFrameShadow(QFrame.Sunken)
        lay.addWidget(linie)
        kopf = QLabel("<b>Cloudlog / Wavelog</b> – jedes neue QSO gleich nach dem Loggen ins Online-Logbuch senden")
        lay.addWidget(kopf)
        z = QHBoxLayout()
        self.cl_an = QCheckBox("automatisch senden")
        self.cl_an.setChecked(bool(cl.cfg.get("An")))
        z.addWidget(self.cl_an)
        z.addWidget(QLabel("Adresse:"))
        self.cl_url = QLineEdit(cl.cfg.get("URL", ""))
        self.cl_url.setPlaceholderText("z. B. https://log.example.de oder http://192.168.1.20/cloudlog")
        z.addWidget(self.cl_url, 2)
        z.addWidget(QLabel("API-Schlüssel:"))
        self.cl_key = QLineEdit()
        self.cl_key.setEchoMode(QLineEdit.Password)
        self.cl_key.setPlaceholderText("gespeichert" if cl.key() else "aus Cloudlog: Admin → API")
        self.cl_key.setToolTip("Schlüssel mit Schreibrecht (rw). Wird verschlüsselt gespeichert –\n"
                               "nur dein Windows-Konto kann ihn lesen.")
        z.addWidget(self.cl_key, 1)
        lay.addLayout(z)
        z2 = QHBoxLayout()
        z2.addWidget(QLabel("Stationsprofil:"))
        self.cl_station = QComboBox()
        self.cl_station.setEditable(True)
        self.cl_station.setMinimumWidth(260)
        if cl.cfg.get("Station"):
            self.cl_station.addItem(cl.cfg["Station"], cl.cfg["Station"])
        z2.addWidget(self.cl_station, 1)
        pruef = QPushButton("Verbindung prüfen")
        pruef.clicked.connect(self._cloudlog_pruefen)
        z2.addWidget(pruef)
        test = QPushButton("Letztes QSO senden")
        test.setToolTip("Das zuletzt geloggte QSO jetzt an Cloudlog senden (zum Ausprobieren)")
        test.clicked.connect(self._cloudlog_test)
        z2.addWidget(test)
        lay.addLayout(z2)
        self.cl_stand = QLabel("")
        self.cl_stand.setStyleSheet("color: gray")
        self.cl_stand.setWordWrap(True)
        lay.addWidget(self.cl_stand)
        cl.geprueft.connect(self._cloudlog_geprueft)
        cl.meldung.connect(self.cl_stand.setText)
        for w in (self.cl_url, self.cl_key):
            w.editingFinished.connect(self._cloudlog_speichern)
        self.cl_an.toggled.connect(lambda _: self._cloudlog_speichern())
        self.cl_station.currentIndexChanged.connect(lambda _: self._cloudlog_speichern())
        self.cl_station.lineEdit().editingFinished.connect(self._cloudlog_speichern)

    def _cloudlog_station(self):
        d = self.cl_station.currentData()
        t = self.cl_station.currentText().strip()
        return str(d) if d and t == self.cl_station.itemText(self.cl_station.currentIndex()) else t.split(" ")[0]

    def _cloudlog_speichern(self):
        cl = self.app.cloudlog
        key = self.cl_key.text().strip()
        cl.setzen(self.cl_an.isChecked(), self.cl_url.text(), key if key else None, self._cloudlog_station())
        if key:
            self.cl_key.clear()
            self.cl_key.setPlaceholderText("gespeichert")

    def _cloudlog_pruefen(self):
        self._cloudlog_speichern()
        cl = self.app.cloudlog
        if not cl.cfg.get("URL") or not cl.key():
            self.cl_stand.setText("Bitte Adresse und API-Schlüssel eintragen.")
            return
        self.cl_stand.setText("Prüfe …")
        cl.pruefen(cl.cfg["URL"], cl.key())

    def _cloudlog_geprueft(self, ok, text, liste):
        self.cl_stand.setText(("✓ " if ok else "✗ ") + text)
        if ok and liste:
            alt = self.app.cloudlog.cfg.get("Station", "")
            self.cl_station.blockSignals(True)
            self.cl_station.clear()
            for sid, name in liste:
                self.cl_station.addItem("%s  (%s)" % (sid, name), sid)
            i = self.cl_station.findData(alt)
            self.cl_station.setCurrentIndex(i if i >= 0 else 0)
            self.cl_station.blockSignals(False)
            self._cloudlog_speichern()

    def _cloudlog_test(self):
        self._cloudlog_speichern()
        rec = getattr(self.app, "_letztes_qso", None)
        if not rec:
            self.cl_stand.setText("Noch kein QSO in dieser Sitzung geloggt.")
            return
        self.cl_stand.setText("Sende %s …" % rec.get("CALL", ""))
        self.app.cloudlog.senden(rec, zwingen=True)

    def zaehlen(self):
        for key, (n, hoch, fertig) in self.zeilen.items():
            k = self.up.offen(key)
            n.setText(str(k))
            hoch.setEnabled(k > 0)

    def _aktiv(self, key, an):
        a = self.up.aktiv()
        if an and key not in a:
            a.append(key)
        if not an and key in a:
            a.remove(key)
        self.app.E.speichern()
        self.up.geaendert.emit()

    def _lotw_speichern(self):
        c = self.up.cfg("lotw")
        c["TQSL"], c["Ort"] = self.tqsl.text().strip(), self.ort.text().strip()
        self.app.E.speichern()

    def _lotw_pw_speichern(self):
        t = self.lotw_pw.text()
        if t:
            import dxm_lotw
            self.up.cfg("lotw")["PW"] = dxm_lotw.kennwort_verpacken(t)
            self.lotw_pw.clear()
            self.lotw_pw.setPlaceholderText("gespeichert")
            self.app.E.speichern()

    def _lotw_holen_jetzt(self):
        self._lotw_pw_speichern()
        auto = getattr(self.app, "lotw_auto", None)
        if auto is None:
            return
        self.status.setStyleSheet("")
        self.status.setText("Hole Bestätigungen von LoTW …")
        auto.holen(sofort=True)

    def _lotw_geholt(self, erg, fehler):
        try:
            if fehler:
                self._zeige(False, "LoTW-Bestätigungen: " + fehler)
            else:
                self._zeige(True, "LoTW-Bestätigungen: %d neu, zusammen %d bestätigte QSOs." % erg)
            self.lotw_stand.setText(self.app.lotw_auto.text())
        except RuntimeError:
            pass

    def _tqsl_waehlen(self):
        p, _ = QFileDialog.getOpenFileName(self, "TQSL auswählen", self.tqsl.text() or r"C:\Program Files (x86)",
                                           "TQSL (tqsl.exe tqsl)")
        if p:
            self.tqsl.setText(p)
            self._lotw_speichern()

    def _zeige(self, ok, text):
        self.status.setStyleSheet("color: #008000" if ok else "color: #c00000")
        self.status.setText(text)

    def _hoch(self, key):
        if key == "lotw":
            self._lotw_speichern()
            if not (self.tqsl.text() and os.path.isfile(self.tqsl.text())):
                self._zeige(False, "TQSL wurde nicht gefunden. Es ist kostenlos bei der ARRL (lotw.arrl.org). "
                                   "Nach der Installation hier mit „…“ tqsl.exe auswählen.")
                return
            self.zeilen["lotw"][1].setEnabled(False)
            self.status.setStyleSheet("")
            self.status.setText("TQSL signiert und sendet an LoTW …")
            self.up.lotw_senden()
            return
        ziel, n = self.up.datei(key)
        QApplication.clipboard().setText(ziel)
        QDesktopServices.openUrl(QUrl(dict((k, u) for k, _, u, _ in DIENSTE)[key]))
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", ziel])
        self.zeilen[key][2].setEnabled(True)
        self._zeige(True, "%d %s in %s.\n%s ist im Browser geöffnet: Datei dort hochladen (Pfad liegt in der "
                          "Zwischenablage, Strg+V), danach hier auf „Erledigt“ klicken."
                    % (n, "QSO" if n == 1 else "QSOs", ziel, NAME[key]))

    def _erledigt(self, key):
        self.up.erledigt(key)
        self.zeilen[key][2].setEnabled(False)
        self._zeige(True, "%s: erledigt." % NAME[key])
        self.zaehlen()

    def _lotw_fertig(self, code, text):
        if code in (0, 8, 9):
            self.up.erledigt("lotw")
            self._zeige(True, "LoTW: " + text)
        else:
            self.up.vorgemerkt.pop("lotw", None)
            self._zeige(False, "LoTW: " + text)
        self.zaehlen()

    def done(self, r):
        self._lotw_speichern()
        self._lotw_pw_speichern()
        for sig, f in ((self.up.lotw_fertig, self._lotw_fertig),
                       (getattr(getattr(self.app, "lotw_auto", None), "geholt", None), self._lotw_geholt)):
            try:
                if sig is not None:
                    sig.disconnect(f)
            except TypeError:
                pass
        super().done(r)
