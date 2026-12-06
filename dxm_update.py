# -*- coding: utf-8 -*-
"""Update von GitHub (wie beim Amateurfunk-Trainer).

Beim Start (einige Sekunden später, im Hintergrund) wird bei GitHub
nachgesehen, welche Version dort liegt (version.py im Repository
Amateurfunk-Gruppe/WSJT-X-DX-Expedition). Ist sie NEUER als die eigene,
kommt ein Fenster mit den Änderungen und dem Knopf
„Jetzt aktualisieren und neu starten“.

Grenzen, bewusst gesetzt:
* Angeboten wird nur, wenn die Version dort höher ist. Ist der eigene Ordner
  gleich oder neuer (Dietmar bekommt neue Dateien oft vor dem Hochladen),
  passiert nichts – es wird nie etwas zurückgedreht.
* Geholt wird erst nach dem Klick, und zwar von einem festen Commit, damit
  kein halber Stand aus zwei Hochladevorgängen entsteht.
* Jede Datei wird vor dem Schreiben nachgerechnet (Git-Fingerabdruck). Passt
  er nicht, wird nichts ersetzt.
* Ersetzte Dateien kommen vorher in den Ordner „_update_sicherung\\<Version>“.
* Eigene Daten (Einstellungen, Logbuch, WS.ini) liegen nicht im Repository
  und werden nie angefasst.
* GitHub erlaubt ohne Anmeldung 60 Abfragen pro Stunde – das Programm braucht
  pro Prüfung zwei.
"""
import hashlib
import json
import os
import re
import shutil
import ssl
import sys
import threading
import time
import urllib.request

from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QPushButton,
                             QTextBrowser, QVBoxLayout)

HIER = os.path.dirname(os.path.abspath(__file__))
KONTO = "Amateurfunk-Gruppe"
REPO = "WSJT-X-DX-Expedition"
API = "https://api.github.com/repos/%s/%s" % (KONTO, REPO)
RAW = "https://raw.githubusercontent.com/%s/%s" % (KONTO, REPO)
AGENT = {"User-Agent": "WSJT-X-DX-Expedition-Updater"}


def _holen(url, roh=False, zeit=15):
    kopf = dict(AGENT)
    if not roh:
        kopf["Accept"] = "application/vnd.github+json"
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=kopf), timeout=zeit)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise RuntimeError("GitHub bremst gerade (zu viele Anfragen). Später noch einmal.")
        raise RuntimeError("GitHub antwortet mit Fehler %d" % e.code)
    except (urllib.error.URLError, OSError, ssl.SSLError):
        raise RuntimeError("Keine Verbindung zu GitHub (kein Internet?)")
    daten = r.read(60 * 1024 * 1024)
    return daten if roh else json.loads(daten.decode("utf-8"))


def blob_sha(daten):
    """Fingerabdruck wie Git: SHA-1 über „blob <Länge>\\0<Inhalt>“."""
    return hashlib.sha1(b"blob %d\0" % len(daten) + daten).hexdigest()


def version_zahl(v):
    return tuple(int(x) for x in re.findall(r"\d+", v or "0"))


def version_aus_text(text):
    m = re.search(r'VERSION\s*=\s*"([\d.]+)"', text)
    return m.group(1) if m else None


def aenderungen(text, ab):
    """Abschnitte aus Versionen.txt, die neuer als Version „ab“ sind."""
    teile, aktuell = [], None
    for z in text.splitlines():
        m = re.match(r"^v(\d[\d.]*)\s+\((.*)\)\s*$", z.strip())
        if m:
            if version_zahl(m.group(1)) <= version_zahl(ab):
                break
            aktuell = [m.group(1), m.group(2), []]
            teile.append(aktuell)
        elif aktuell is not None and z.strip():
            if z.strip().startswith("- "):
                aktuell[2].append(z.strip()[2:])
            elif aktuell[2]:
                aktuell[2][-1] += " " + z.strip()
    return teile


def _eigene_version():
    try:
        with open(os.path.join(HIER, "version.py"), encoding="utf-8") as f:
            return version_aus_text(f.read()) or "0"
    except OSError:
        return "0"


def pruefen():
    """Fragt GitHub. Ergebnis: dict mit version, commit, dateien (Pfad → sha), aenderungen – oder None."""
    hier = _eigene_version()
    c = _holen(API + "/commits/HEAD", zeit=10)
    commit = c["sha"]
    text = _holen("%s/%s/version.py" % (RAW, commit), roh=True).decode("utf-8", "replace")
    dort = version_aus_text(text)
    if not dort or version_zahl(dort) <= version_zahl(hier):
        return {"neuer": False, "version": dort, "hier": hier}
    baum = _holen("%s/git/trees/%s?recursive=1" % (API, commit))
    dateien = {e["path"]: e["sha"] for e in baum.get("tree", []) if e.get("type") == "blob"}
    try:
        vt = _holen("%s/%s/Versionen.txt" % (RAW, commit), roh=True).decode("utf-8", "replace")
        aend = aenderungen(vt, hier)
    except Exception:
        aend = []
    return {"neuer": True, "version": dort, "hier": hier, "commit": commit, "dateien": dateien, "aenderungen": aend}


def _sicher(pfad):
    """Nur Pfade innerhalb des Programmordners, keine Rücksprünge."""
    if pfad.startswith(("/", "\\")) or ".." in pfad.replace("\\", "/").split("/") or ":" in pfad:
        return None
    ziel = os.path.normpath(os.path.join(HIER, pfad))
    return ziel if ziel.startswith(os.path.normpath(HIER) + os.sep) else None


def anwenden(info, fortschritt=None):
    """Holt alle geänderten Dateien, prüft sie und ersetzt sie. Gibt die Liste der ersetzten Pfade zurück."""
    holen = []
    for pfad, sha in sorted(info["dateien"].items()):
        ziel = _sicher(pfad)
        if not ziel or pfad == ".gitignore":
            continue
        try:
            with open(ziel, "rb") as f:
                if blob_sha(f.read()) == sha:
                    continue
        except OSError:
            pass
        holen.append((pfad, sha, ziel))
    # erst alles herunterladen und prüfen, dann schreiben – nie ein halber Stand
    geladen = []
    for i, (pfad, sha, ziel) in enumerate(holen):
        if fortschritt:
            fortschritt(i, len(holen), pfad)
        url = "%s/%s/%s" % (RAW, info["commit"], urllib.request.quote(pfad))
        daten = _holen(url, roh=True, zeit=60)
        if blob_sha(daten) != sha:
            raise RuntimeError("Datei %s kam beschädigt an – es wurde nichts ersetzt." % pfad)
        geladen.append((pfad, ziel, daten))
    sicherung = os.path.join(HIER, "_update_sicherung", "v" + info["hier"])
    erledigt = []                       # (ziel, gesicherte Kopie oder None) – für das Zurücksetzen
    try:
        for pfad, ziel, daten in geladen:
            s = None
            if os.path.exists(ziel):
                s = os.path.join(sicherung, pfad)
                os.makedirs(os.path.dirname(s), exist_ok=True)
                shutil.copy2(ziel, s)
            os.makedirs(os.path.dirname(ziel), exist_ok=True)
            tmp = ziel + ".neu"
            with open(tmp, "wb") as f:
                f.write(daten)
            _ersetzen(tmp, ziel)
            erledigt.append((ziel, s))
    except Exception as e:
        # nie einen halben Stand zurücklassen: schon ersetzte Dateien wiederherstellen
        for ziel, s in reversed(erledigt):
            try:
                if s:
                    shutil.copy2(s, ziel + ".neu")
                    _ersetzen(ziel + ".neu", ziel)
                else:
                    os.remove(ziel)
            except Exception:
                pass
        for _, ziel, _ in geladen:
            try:
                os.remove(ziel + ".neu")
            except OSError:
                pass
        raise RuntimeError("%s\n\nEs wurde nichts geändert – das Programm ist auf dem bisherigen Stand." % e)
    if fortschritt:
        fortschritt(len(holen), len(holen), "")
    return [p for p, _, _ in geladen]


def _ersetzen(tmp, ziel):
    """Datei ersetzen – auch wenn sie unter Windows gerade benutzt wird.
    Ein laufendes Programm (z. B. der Decoder, der jede Periode kurz startet) lässt sich nicht
    überschreiben, wohl aber umbenennen: Die alte Datei wird dann zu „….alt“ und beim nächsten
    Programmstart gelöscht. Hält ein Virenscanner die Datei kurz fest, wird einige Sekunden lang
    erneut versucht."""
    letzter, beiseite = None, None
    for versuch in range(20):
        try:
            os.replace(tmp, ziel)
            return
        except PermissionError as e:
            letzter = e
            if os.path.exists(ziel):
                alt = ziel + ".alt"
                try:
                    if os.path.exists(alt):
                        os.remove(alt)
                except OSError:
                    alt = "%s.alt%d" % (ziel, versuch)
                try:
                    os.replace(ziel, alt)
                    beiseite = alt
                    continue                  # Platz ist frei – gleich noch einmal
                except OSError:
                    pass
            time.sleep(0.5)
    if beiseite and not os.path.exists(ziel):     # alte Datei wieder an ihren Platz
        try:
            os.replace(beiseite, ziel)
        except OSError:
            pass
    raise letzter


def reste_entfernen():
    """Beim Start: alte, beim Update beiseitegelegte Dateien (….alt) löschen, sobald sie frei sind."""
    for wurzel, ordner, dateien in os.walk(HIER):
        ordner[:] = [o for o in ordner if o not in (".git", "_update_sicherung", "__pycache__")]
        for d in dateien:
            if re.search(r"\.alt\d*$", d) or d.endswith(".neu"):
                try:
                    os.remove(os.path.join(wurzel, d))
                except OSError:
                    pass


def neu_starten(fenster):
    """Programm schließen (Einstellungen werden gespeichert) und neu starten.

    Der neue Start kommt 2 Sekunden später über einen kleinen Hilfsprozess – so ist das alte
    Programm sicher beendet (Soundkarte, CAT-Schnittstelle und Einstellungsdatei frei)."""
    import subprocess
    from PyQt5.QtWidgets import QApplication
    arg = [sys.executable] + [os.path.abspath(sys.argv[0])] + sys.argv[1:]
    helfer = [sys.executable, "-c",
              "import time, subprocess, sys; time.sleep(2); subprocess.Popen(sys.argv[1:])"] + arg
    flags = 0x00000008 | 0x00000200 if os.name == "nt" else 0     # DETACHED_PROCESS | NEW_PROCESS_GROUP
    fenster.close()
    QApplication.processEvents()
    try:
        subprocess.Popen(helfer, cwd=HIER, creationflags=flags, close_fds=True)
    except Exception as e:
        _log()("Neustart nicht möglich: %s" % e)
    QApplication.quit()


class _Bote(QObject):
    fertig = pyqtSignal(object, str)
    schritt = pyqtSignal(int, int, str)
    angewendet = pyqtSignal(object, str)


class UpdateFenster(QDialog):
    def __init__(self, app, info):
        super().__init__(app)
        self.app, self.info = app, info
        self.setWindowTitle("Update verfügbar")
        self.setMinimumSize(620, 460)
        v = QVBoxLayout(self)
        kopf = QLabel("<span style='font-size:13pt'><b>Neues Update: v%s</b></span><br>"
                      "Deine Version: v%s" % (info["version"], info["hier"]))
        v.addWidget(kopf)
        t = QTextBrowser()
        teile = []
        for nr, stand, punkte in info.get("aenderungen") or []:
            teile.append("<p style='margin:8px 0 2px 0'><b style='color:#16a34a'>v%s</b> &nbsp;"
                         "<span style='color:#64748b'>%s</span></p><ul style='margin-top:0'>%s</ul>"
                         % (nr, stand, "".join("<li>%s</li>" % _esc(p) for p in punkte)))
        t.setHtml("".join(teile) or "<p>Keine Beschreibung der Änderungen gefunden.</p>")
        v.addWidget(t, 1)
        hinweis = QLabel("Einstellungen, Logbuch und WS.ini bleiben unverändert. Die bisherigen "
                         "Programmdateien werden vorher in „_update_sicherung“ gesichert.")
        hinweis.setWordWrap(True)
        hinweis.setStyleSheet("color:#64748b")
        v.addWidget(hinweis)
        self.balken = QProgressBar()
        self.balken.hide()
        v.addWidget(self.balken)
        self.status = QLabel("")
        v.addWidget(self.status)
        h = QHBoxLayout()
        h.addStretch(1)
        self.spaeter = QPushButton("Später")
        self.los = QPushButton("Jetzt aktualisieren und neu starten")
        self.los.setDefault(True)
        self.los.setStyleSheet("QPushButton{background:#16a34a; color:white; font-weight:bold; padding:6px 14px}")
        h.addWidget(self.spaeter)
        h.addWidget(self.los)
        v.addLayout(h)
        self.spaeter.clicked.connect(self.reject)
        self.los.clicked.connect(self._los)
        self.bote = _Bote()
        self.bote.schritt.connect(self._schritt)
        self.bote.angewendet.connect(self._fertig)

    def _los(self):
        self.los.setEnabled(False)
        self.spaeter.setEnabled(False)
        self.balken.show()
        self.status.setText("Wird heruntergeladen …")

        def arbeit():
            try:
                r = anwenden(self.info, lambda i, n, p: self.bote.schritt.emit(i, n, p))
                self.bote.angewendet.emit(r, "")
            except Exception as e:
                self.bote.angewendet.emit(None, str(e))
        threading.Thread(target=arbeit, daemon=True).start()

    def _schritt(self, i, n, pfad):
        self.balken.setMaximum(max(1, n))
        self.balken.setValue(i)
        if pfad:
            self.status.setText(pfad)

    def _fertig(self, liste, fehler):
        log = _log()
        if fehler:
            log("Update: " + fehler)
            QMessageBox.warning(self, "Update", "Das Update hat nicht geklappt:\n\n%s" % fehler)
            self.los.setEnabled(True)
            self.spaeter.setEnabled(True)
            self.balken.hide()
            self.status.setText("")
            return
        log("Update auf v%s: %d Dateien ersetzt" % (self.info["version"], len(liste)))
        self.accept()
        neu_starten(self.app)


def _log():
    m = sys.modules.get("dxmonitor") or sys.modules.get("__main__")
    return getattr(m, "log", None) or print


def _esc(s):
    import html
    return html.escape(s, quote=False)


class Updater(QObject):
    """Hängt am Hauptfenster: prüft beim Start (wenn eingeschaltet) und auf Wunsch."""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.bote = _Bote()
        self.bote.fertig.connect(self._ergebnis)
        self._von_hand = False
        self._laeuft = False
        threading.Thread(target=reste_entfernen, daemon=True).start()
        if app.E.m.get("UpdateBeimStart", True):
            QTimer.singleShot(8000, lambda: self.pruefen(False))

    def pruefen(self, von_hand=True):
        if self._laeuft:
            return
        self._laeuft = True
        self._von_hand = von_hand

        def arbeit():
            try:
                self.bote.fertig.emit(pruefen(), "")
            except Exception as e:
                self.bote.fertig.emit(None, str(e))
        threading.Thread(target=arbeit, daemon=True).start()

    def _ergebnis(self, info, fehler):
        self._laeuft = False
        log = _log()
        if fehler:
            log("Update-Prüfung: " + fehler)
            if self._von_hand:
                QMessageBox.warning(self.app, "Update", fehler)
            return
        if not info.get("neuer"):
            if self._von_hand:
                QMessageBox.information(self.app, "Update",
                                        "Du hast die aktuelle Version (v%s)." % info.get("hier"))
            return
        log("Update verfügbar: v%s (hier v%s)" % (info["version"], info["hier"]))
        UpdateFenster(self.app, info).exec_()
