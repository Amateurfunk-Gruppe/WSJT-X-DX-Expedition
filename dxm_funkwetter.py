# -*- coding: utf-8 -*-
"""Funkwetter unten links auf der Karte: das Bild „Solar-Terrestrial Data“ von N0NBH (hamqsl.com).

Ein- und ausschalten mit dem Häkchen „Funkwetter“ in der Leiste über der Karte (bei schmalem Fenster im
Menü „Anzeige“). Das Bild wird alle 30 Minuten neu geholt (N0NBH erneuert es etwa stündlich) und im
Datenordner gespeichert – nach einem Neustart oder ohne Internet steht das letzte Bild da.
Klick auf das Bild öffnet hamqsl.com/solar.html, wie es N0NBH für eingebundene Bilder vorsieht.
"""
import os
import threading
import time
import urllib.request

from PyQt5.QtCore import QEvent, QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt5.QtGui import QDesktopServices, QPixmap
from PyQt5.QtWidgets import QLabel

URL_BILD = "https://www.hamqsl.com/solar100sc.php"
URL_SEITE = "https://www.hamqsl.com/solar.html"
TAKT = 30 * 60                       # Sekunden zwischen zwei Abrufen
ORDNER = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~/.local/share"), "WSJT-X DX Expedition")
DATEI = os.path.join(ORDNER, "Funkwetter.gif")


def _t(text):
    try:
        import dxm_i18n
        return dxm_i18n.tr(text)
    except Exception:
        return text


def holen(url=URL_BILD):
    try:
        from version import VERSION
    except Exception:
        VERSION = ""
    kopf = {"User-Agent": "WSJT-X-DX-Expedition/%s" % VERSION, "Accept": "image/*"}
    with urllib.request.urlopen(urllib.request.Request(url, headers=kopf), timeout=25) as r:
        return r.read(2_000_000)


class _Bote(QObject):
    fertig = pyqtSignal(bytes, str)          # Bilddaten, Fehlertext


class Funkwetter(QLabel):
    """Bild über der Kartenansicht (Kind des QGraphicsView), unten links über der Legende „Gearbeitet“."""

    def __init__(self, karte, an=True):
        super().__init__(karte.view)
        self.karte = karte
        self.an = bool(an)
        self.stand = 0.0                     # Zeit des angezeigten Bildes
        self.naechster = 0.0                 # frühester nächster Abruf
        self._laeuft = False
        self._fehler = ""
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("QLabel{background:transparent; border:1px solid rgba(0,0,0,140)}")
        self._bote = _Bote()
        self._bote.fertig.connect(self._angekommen)
        self._uhr = QTimer(self)
        self._uhr.timeout.connect(self.holen_wenn_alt)
        self._uhr.start(60 * 1000)
        karte.view.viewport().installEventFilter(self)      # Kartenfläche ändert die Größe → neu platzieren
        self._aus_datei()
        self.setzen(self.an)

    # ----- Bild -----
    def _aus_datei(self):
        try:
            if os.path.exists(DATEI):
                pm = QPixmap(DATEI)
                if not pm.isNull():
                    self.setPixmap(pm)
                    self.adjustSize()
                    self.stand = os.path.getmtime(DATEI)
                    self.naechster = self.stand + TAKT
        except OSError:
            pass
        self._tipp()

    def holen_wenn_alt(self):
        if self.an and not self._laeuft and time.time() >= self.naechster:
            self.holen()

    def holen(self):
        if self._laeuft:
            return
        self._laeuft = True

        def arbeit():
            try:
                daten, fehler = holen(), ""
            except Exception as e:
                daten, fehler = b"", str(e)
            self._bote.fertig.emit(daten, fehler)
        threading.Thread(target=arbeit, daemon=True, name="funkwetter").start()

    def _angekommen(self, daten, fehler):
        self._laeuft = False
        pm = QPixmap()
        if daten and pm.loadFromData(daten) and not pm.isNull():
            self.setPixmap(pm)
            self.adjustSize()
            self.stand = time.time()
            self.naechster = self.stand + TAKT
            self._fehler = ""
            try:
                os.makedirs(ORDNER, exist_ok=True)
                with open(DATEI, "wb") as h:
                    h.write(daten)
            except OSError:
                pass
        else:
            self._fehler = fehler or _t("kein Bild erhalten")
            self.naechster = time.time() + 5 * 60                      # nach 5 Minuten neu versuchen
            try:
                from dxmonitor import log
                log("Funkwetter: %s" % self._fehler)
            except Exception:
                pass
        self._tipp()
        self.platz()

    def _tipp(self):
        zeilen = [_t("Funkwetter von N0NBH (hamqsl.com)")]
        if self.stand:
            zeilen.append(_t("geholt: %s") % time.strftime("%d.%m.%Y %H:%M", time.localtime(self.stand)))
        if self._fehler:
            zeilen.append(_t("letzter Abruf fehlgeschlagen: %s") % self._fehler)
        zeilen.append(_t("Klick: hamqsl.com öffnen · Ausschalten: Häkchen „Funkwetter“ über der Karte"))
        self.setToolTip("\n".join(zeilen))

    # ----- Anzeige -----
    def setzen(self, an):
        self.an = bool(an)
        if self.an:
            self.holen_wenn_alt()
        self.platz()

    def platz(self):
        v = self.karte.view
        if not self.an or self.pixmap() is None or self.pixmap().isNull():
            self.hide()
            return
        vp = v.viewport()
        unten = 4
        g = getattr(self.karte, "gearb_ebene", None)
        if g is not None and g.isVisible() and getattr(g, "daten", None):
            unten = 4 + self.fontMetrics().height() + 14       # über der Legende „Gearbeitet …“
        self.move(4, max(0, vp.height() - self.height() - unten))
        self.show()
        self.raise_()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Resize:
            QTimer.singleShot(0, self.platz)
        return False

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            QDesktopServices.openUrl(QUrl(URL_SEITE))
