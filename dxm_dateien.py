# -*- coding: utf-8 -*-
"""Einstellungen → Reiter „Dateien“: CTY.DAT und CALL3.TXT herunterladen (wie WSJT-X, Configuration.cpp).

* CTY.DAT von country-files.com (große Fassung „bigcty“ mit vielen Einzelrufzeichen, wie WSJT-X).
  Gespeichert im eigenen Datenordner (%LOCALAPPDATA%\\WSJT-X DX Expedition), nicht im Programmordner –
  so überschreibt ein Programm-Update sie nicht. Beim Start wird die neuere von beiden benutzt.
  Länder und Fahnen gelten sofort, ohne Neustart.
* CALL3.TXT (terrestrisch oder EME) von der WSJT-X-Improved-Seite, wie WSJT-X 3.x.
  Wird von jt9 für JT65/JT4/Q65 gelesen (Deep Search). Die vorige Datei bleibt als CALL3_backup.TXT erhalten."""
import os
import re
import shutil
import threading
import urllib.request

from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QMessageBox

HIER = os.path.dirname(os.path.abspath(__file__))
DATEN = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share"), "WSJT-X DX Expedition")
CTY_URL = "https://www.country-files.com/bigcty/cty.dat"
CALL3_URL = "https://wsjt-x-improved.sourceforge.io/CALL3.TXT"
CALL3_EME_URL = "https://wsjt-x-improved.sourceforge.io/CALL3_EME.TXT"
AGENT = {"User-Agent": "WSJT-X-DX-Expedition"}
CALL3 = os.path.join(DATEN, "CALL3.TXT")


def cty_version_von(pfad):
    """„20261114“ aus der Zeile =VER20261114 einer cty.dat (leer, wenn keine)."""
    try:
        with open(pfad, encoding="latin-1") as f:
            m = re.search(r"=VER(\d{8})", f.read())
        return m.group(1) if m else ""
    except OSError:
        return ""


def cty_pfad():
    """Die neuere cty.dat: heruntergeladene im Datenordner oder die mitgelieferte im Programmordner."""
    mit = os.path.join(HIER, "cty.dat")
    eigen = os.path.join(DATEN, "cty.dat")
    if os.path.isfile(eigen) and cty_version_von(eigen) >= cty_version_von(mit):
        return eigen
    return mit


def version_text(v):
    return "%s.%s.%s" % (v[6:8], v[4:6], v[0:4]) if len(v) == 8 else "unbekannt"


def call3_version():
    """Text hinter „// Version:“ in CALL3.TXT, wie WSJT-X ihn zeigt."""
    try:
        with open(CALL3, encoding="latin-1") as f:
            for z in f:
                if "// Version:" in z:
                    return z.split("// Version:", 1)[1].strip()[:30]
                if not z.startswith("//"):
                    break
    except OSError:
        return ""
    return "unbekannt" if os.path.isfile(CALL3) else ""


def call3_fuer_jt9(ordner):
    """CALL3.TXT in den Arbeitsordner von jt9 legen (jt9 liest sie dort für die Deep Search)."""
    if not os.path.isfile(CALL3):
        return
    ziel = os.path.join(ordner, "CALL3.TXT")
    try:
        if not os.path.isfile(ziel) or os.path.getmtime(ziel) < os.path.getmtime(CALL3):
            shutil.copy2(CALL3, ziel)
    except OSError:
        pass


def _laden(url, ziel, pruefen):
    """Herunterladen nach ziel.neu, prüfen, dann ersetzen. Gibt einen Fehlertext zurück ('' = gut)."""
    os.makedirs(os.path.dirname(ziel), exist_ok=True)
    neu = ziel + ".neu"
    try:
        req = urllib.request.Request(url, headers=AGENT)
        with urllib.request.urlopen(req, timeout=60) as r, open(neu, "wb") as f:
            shutil.copyfileobj(r, f)
        fehler = pruefen(neu)
        if fehler:
            os.remove(neu)
            return fehler
        os.replace(neu, ziel)
        return ""
    except Exception as e:
        try:
            os.remove(neu)
        except OSError:
            pass
        return str(e)


def _cty_pruefen(pfad):
    import dxm_cty
    try:
        c = dxm_cty.Cty(pfad)
    except Exception as e:
        return "Datei ist keine gültige cty.dat (%s)" % e
    if len(c.prefix) < 300 or not c.version:
        return "Datei ist keine gültige cty.dat (zu wenige Einträge oder keine Version)"
    return ""


def _call3_pruefen(pfad):
    try:
        with open(pfad, encoding="latin-1") as f:
            text = f.read(200000)
    except OSError as e:
        return str(e)
    if "<html" in text[:2000].lower() or text.count("\n") < 100:
        return "Datei ist keine gültige CALL3.TXT"
    return ""


class DateienDownload(QObject):
    fertig = pyqtSignal(str, str)            # was ("cty"/"call3"), Fehlertext ("" = gut)

    def __init__(self, dlg, app):
        super().__init__(dlg)
        self.dlg, self.app = dlg, app
        self.fertig.connect(self._fertig)
        d = dlg
        d.CTY_download_button.clicked.connect(self.cty_laden)
        d.CALL3_download_button.clicked.connect(lambda: self.call3_laden(False))
        d.CALL3_EME_download_button.clicked.connect(lambda: self.call3_laden(True))
        d.CTY_download_button.setToolTip("Neueste cty.dat von country-files.com laden (große Fassung, wie WSJT-X).\n"
                                         "Länder, Fahnen und Karte nutzen sie sofort.")
        d.CALL3_download_button.setToolTip("Neueste CALL3.TXT (terrestrisch) laden – für JT65/JT4/Q65 Deep Search.")
        d.CALL3_EME_download_button.setToolTip("Neueste CALL3.TXT für EME laden – ersetzt die terrestrische.")
        self.anzeigen()

    def anzeigen(self):
        cty = getattr(self.app, "cty", None)
        v = getattr(cty, "version", "") if cty else ""
        quelle = getattr(self.app, "cty_pfad", "")
        wo = " · heruntergeladen" if quelle and os.path.dirname(os.path.abspath(quelle)) == os.path.abspath(DATEN) else ""
        self.dlg.CTY_file_label.setText("CTY-Dateiversion: %s%s" % (version_text(v) if v else "unbekannt", wo))
        c3 = call3_version()
        self.dlg.CALL3_file_label.setText("CALL3-Dateiversion: %s" % (c3 or "nicht vorhanden"))

    def cty_laden(self):
        self.dlg.CTY_download_button.setEnabled(False)
        self.dlg.CTY_file_label.setText("CTY-Dateiversion: wird geladen …")
        ziel = os.path.join(DATEN, "cty.dat")
        threading.Thread(target=lambda: self.fertig.emit("cty", _laden(CTY_URL, ziel, _cty_pruefen)), daemon=True).start()

    def call3_laden(self, eme):
        for b in (self.dlg.CALL3_download_button, self.dlg.CALL3_EME_download_button):
            b.setEnabled(False)
        self.dlg.CALL3_file_label.setText("CALL3-Dateiversion: wird geladen …")

        def arbeit():
            if os.path.isfile(CALL3):
                try:
                    shutil.copy2(CALL3, os.path.join(DATEN, "CALL3_backup.TXT"))
                except OSError:
                    pass
            self.fertig.emit("call3", _laden(CALL3_EME_URL if eme else CALL3_URL, CALL3, _call3_pruefen))
        threading.Thread(target=arbeit, daemon=True).start()

    def _fertig(self, was, fehler):
        if was == "cty":
            self.dlg.CTY_download_button.setEnabled(True)
            if not fehler:
                try:
                    self.app.cty_neu_laden()
                except Exception as e:
                    fehler = "geladen, aber nicht übernommen: %s" % e
            if fehler:
                QMessageBox.warning(self.dlg, "CTY.DAT", "CTY.DAT konnte nicht geladen werden:\n" + fehler)
            else:
                self.app.status("CTY.DAT aktualisiert: Version %s" % version_text(self.app.cty.version))
        else:
            for b in (self.dlg.CALL3_download_button, self.dlg.CALL3_EME_download_button):
                b.setEnabled(True)
            if fehler:
                QMessageBox.warning(self.dlg, "CALL3.TXT", "CALL3.TXT konnte nicht geladen werden:\n" + fehler)
            else:
                self.app.status("CALL3.TXT aktualisiert: %s" % (call3_version() or "geladen"))
        self.anzeigen()
