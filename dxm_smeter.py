# -*- coding: utf-8 -*-
"""S-Meter wie bei ÄTHERWACHT: Zeigerinstrument, von unten warm beleuchtet.

Die Werte kommen über CAT (Hamlib) direkt vom Funkgerät – beim IC-7300 das echte,
geeichte S-Meter („STRENGTH“ in dB über/unter S9). Beim Senden zeigt das Instrument
die ALC (mit Hinweis, ob sie im grünen Bereich ist), dazu Leistung und SWR.

Rote Nadel = aktueller Wert, blasse Nadel = Spitzenwert (hält 2 Sekunden).
Klick auf das Instrument: zwischen warm (Bernstein) und hell (reinweiß) wechseln.
"""
import math
import time

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PyQt5.QtWidgets import QSizePolicy, QWidget

try:
    from dxm_i18n import tr as _tr          # „S-meter“ bei englischer Oberfläche
except Exception:
    def _tr(s):
        return s

S9_ANTEIL = 0.60          # S9 sitzt bei 60 % des Bogens, darüber +10 … +60 dB
WINKEL_A, WINKEL_B = 132.0, 48.0      # Bogen von links (132°) nach rechts (48°)

THEMEN = {
    "warm": {"name": "warm (Bernstein)", "rand": "#2a1a08", "hell": "#fff1c4", "mitte": "#f4b860", "dunkel": "#b5651d",
             "tinte": "#1b1206", "rot": "#b3261e", "haube": "#120c06", "text": "#ffe8b0", "spitze": "#ffffff6e"},
    # hell: reinweiß wie der Programmhintergrund, ohne Verlauf und ohne Rand
    "hell": {"name": "hell (weiß)", "rand": "#ffffff", "hell": "#ffffff", "mitte": "#ffffff", "dunkel": "#ffffff",
             "tinte": "#111827", "rot": "#c81e1e", "haube": "#dde1e7", "text": "auto", "spitze": "#94a3b8"},
    # „hell“ im Dunkelmodus: dasselbe Blau wie der Programmhintergrund, helle Schrift
    "nacht": {"name": "hell (Dunkelmodus: schwarz)", "rand": "#0a1640", "hell": "#0a1640", "mitte": "#0a1640", "dunkel": "#0a1640",
              "tinte": "#e8eefc", "rot": "#f87171", "haube": "#1d3473", "text": "auto", "spitze": "#7c8db5",
              "gruen": "#4ade80"},
}


def s_text(db):
    """dB über S9 → „S7“ bzw. „S9+20“."""
    if db is None:
        return "–"
    if db >= 0:
        return "S9" if db < 5 else "S9+%d" % int(round(db / 10.0) * 10)
    s = 9 + int(math.floor(db / 6.0 + 0.5))
    return "S%d" % max(0, s)


def anteil(db):
    """dB über S9 → Stellung 0 … 1 auf dem Bogen."""
    if db is None:
        return 0.0
    if db <= 0:
        return max(0.0, (db + 54.0) / 54.0) * S9_ANTEIL
    return S9_ANTEIL + min(60.0, db) / 60.0 * (1.0 - S9_ANTEIL)


class SMeter(QWidget):
    geklickt = pyqtSignal()
    menue = pyqtSignal(object)          # Rechtsklick: globale Position
    schliessen = pyqtSignal()           # ✕ oben rechts: S-Meter ausschalten
    docken = pyqtSignal()               # Knopf links neben ✕: an- bzw. abdocken

    def __init__(self, parent=None, thema="warm"):
        super().__init__(parent)
        self.thema = thema if thema in THEMEN else "warm"
        self.setMinimumSize(260, 128)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setCursor(Qt.PointingHandCursor)
        self._tipp = ("S-Meter vom Funkgerät (CAT). Beim Senden: ALC, Leistung und SWR.\n"
                      "Klick: Beleuchtung wechseln (warm / hell). Rechtsklick: Menü.\n"
                      "Oben rechts: Knopf zum An-/Abdocken und ✕ zum Ausschalten (wieder holen: Ansicht → S-Meter).")
        self._tipp_schwebend = ("S-Meter (abgedockt): mit gedrückter Maustaste verschieben, an der Ecke unten rechts\n"
                                "die Größe ziehen. Kurzer Klick: Beleuchtung wechseln. Rechtsklick: Menü.\n"
                                "Oben rechts: Knopf zum Andocken (unter „Automatik“) und ✕ zum Ausschalten.")
        self.setToolTip(self._tipp)
        self.db = None            # Empfang: dB über S9
        self.tx = None            # Senden: dict alc/swr/po
        self.ziel = 0.0
        self.stand = 0.0
        self.spitze = 0.0
        self.spitze_t = 0.0
        self.letzt = 0.0
        self.tx_aktiv = False
        self.alc_zone = 0.30            # grüne ALC-Zone = Ziel der Auto-ALC
        self.schwebend = False          # im rahmenlosen Fenster: ziehen = verschieben, Ecke = Größe
        self._druck = None
        self.setMouseTracking(True)
        self.takt = QTimer(self)
        self.takt.timeout.connect(self._schritt)
        self.takt.start(40)

    def sizeHint(self):
        from PyQt5.QtCore import QSize
        return QSize(420, 150)

    # ---------- Werte ----------
    def setzen(self, w):
        self.letzt = time.time()
        if w.get("tx"):
            self.tx = w
            alc = w.get("alc")
            self.ziel = max(0.0, min(1.0, alc)) if alc is not None else 0.0
        else:
            self.tx = None
            self.db = w.get("s")
            self.ziel = anteil(self.db)

    def senden(self, an):
        """Vom eigenen Sender: Aussendung beginnt/endet – Anzeige sofort umschalten, auch ohne Werte vom Gerät."""
        self.letzt = time.time()
        self.tx_aktiv = bool(an)
        if an:
            self.tx = self.tx or {"tx": True}
            self.ziel = 0.0
        else:
            self.tx = None
            self.ziel = anteil(self.db)
        self.update()

    def _schritt(self):
        if self.letzt and time.time() - self.letzt > 3:          # nichts mehr vom Gerät
            self.ziel, self.db, self.tx = 0.0, None, None
        d = self.ziel - self.stand
        self.stand += d * (0.55 if d > 0 else 0.18)               # schnell hoch, langsam zurück
        if self.stand >= self.spitze or time.time() - self.spitze_t > 2.0:
            if self.stand >= self.spitze:
                self.spitze, self.spitze_t = self.stand, time.time()
            else:
                self.spitze = max(self.stand, self.spitze - 0.02)
        if abs(d) > 0.001 or self.spitze > self.stand + 0.001:
            self.update()

    ECKE = 18
    ZU = 22                             # Kantenlänge des ✕-Felds oben rechts

    def _zu_rect(self):
        return QRectF(self.width() - self.ZU - 5, 5, self.ZU, self.ZU)

    def _auf_zu(self, pos):
        return self._zu_rect().contains(QPointF(pos))

    def _dock_rect(self):
        return self._zu_rect().translated(-self.ZU - 4, 0)

    def _knopf_bei(self, pos):
        if self._zu_rect().contains(QPointF(pos)):
            return "zu"
        if self._dock_rect().contains(QPointF(pos)):
            return "dock"
        return None

    TIPPS = {"zu": "S-Meter ausschalten (wieder holen: Ansicht → S-Meter)"}

    def _in_ecke(self, pos):
        return self.schwebend and pos.x() > self.width() - self.ECKE and pos.y() > self.height() - self.ECKE

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self._druck = (e.globalPos(), self.window().geometry(), self._in_ecke(e.pos()), False)

    def mouseMoveEvent(self, e):
        if self._druck is None:
            ueber = self._knopf_bei(e.pos())
            if self._in_ecke(e.pos()):
                self.setCursor(Qt.SizeFDiagCursor)
            elif self.schwebend and not ueber:
                self.setCursor(Qt.SizeAllCursor)        # abgedockt: mit der Maus verschieben
            else:
                self.setCursor(Qt.PointingHandCursor)
            if ueber != getattr(self, "_hover", None):
                self._hover = ueber
                tipp = {"zu": self.TIPPS["zu"],
                        "dock": "Wieder unten andocken" if self.schwebend else "Abdocken: als eigenes, frei verschiebbares Fenster"}
                self.setToolTip(tipp.get(ueber, self._tipp_schwebend if self.schwebend else self._tipp))
                self.update()
            return
        start, geo, ecke, bewegt = self._druck
        d = e.globalPos() - start
        if not bewegt and d.manhattanLength() < 5:
            return
        self._druck = (start, geo, ecke, True)
        if not self.schwebend:
            return
        w = self.window()
        if ecke:
            breite = max(220, geo.width() + d.x())
            w.resize(breite, max(100, int(breite * 0.43) if e.modifiers() & Qt.ShiftModifier else geo.height() + d.y()))
        else:
            w.move(geo.topLeft() + d)

    def mouseReleaseEvent(self, e):
        druck, self._druck = self._druck, None
        knopf = self._knopf_bei(e.pos()) if druck and not druck[3] and e.button() == Qt.LeftButton else None
        if knopf:
            self._hover = None
            (self.schliessen if knopf == "zu" else self.docken).emit()
            self.update()
            return
        if druck and not druck[3] and e.button() == Qt.LeftButton:
            self.thema = "hell" if self.thema == "warm" else "warm"
            self.geklickt.emit()
            self.update()

    def leaveEvent(self, e):
        if getattr(self, "_hover", None):
            self._hover = None
            self.setToolTip(self._tipp)
            self.update()

    def contextMenuEvent(self, e):
        self.menue.emit(e.globalPos())

    def _programm_farben(self, T):
        """„hell“: Fläche und Haube in den Farben des Programms (Fensterfarbe / Knopffarbe aus der
        aktuellen Palette) – hell wie dunkel passt das S-Meter dann genau zum Rest."""
        from PyQt5.QtGui import QPalette
        from PyQt5.QtWidgets import QApplication
        app = QApplication.instance()
        if app is None:
            return T
        pal = app.palette()
        fenster = pal.color(QPalette.Window)
        dunkel = fenster.lightness() < 128
        T = dict(T)
        f = fenster.name()
        T["hell"] = T["mitte"] = T["dunkel"] = T["rand"] = f
        T["haube"] = f                  # keine Haube mehr – nur die Zahlen (Schriftfarbe nach der Fläche)
        T["ohne_haube"] = True
        T["text"] = "auto"
        return T

    @staticmethod
    def _schrift(T):
        """Schriftfarbe auf der Haube: fest aus dem Thema oder – bei "auto" – nach Helligkeit der Haube
        (relative Leuchtdichte nach WCAG), damit sie auf Grau wie auf Schwarz gut lesbar ist."""
        if T.get("text", "auto") != "auto":
            return QColor(T["text"])
        c = QColor(T["haube"])

        def lin(v):
            v /= 255.0
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        L = 0.2126 * lin(c.red()) + 0.7152 * lin(c.green()) + 0.0722 * lin(c.blue())
        return QColor("#0f172a") if L > 0.18 else QColor("#f1f5f9")

    @staticmethod
    def _farbe(text):
        """#rrggbb oder #rrggbbaa (Alpha hinten) → QColor."""
        if len(text) == 9:
            c = QColor(text[:7])
            c.setAlpha(int(text[7:], 16))
            return c
        return QColor(text)

    # ---------- Zeichnen ----------
    def paintEvent(self, _):
        if self.thema == "hell" and getattr(self, "nacht", False):
            import dxm_farben as F                  # Dunkelmodus: Grund wie das Programm (ICOM)
            T = dict(THEMEN["nacht"], rand=F.d("basis"), hell=F.d("basis"), mitte=F.d("basis"), dunkel=F.d("basis"),
                     tinte=F.d("text"), haube=F.d("smeter_haube"), spitze=F.d("smeter_spitze"))
        else:
            T = THEMEN[self.thema]
        if self.thema == "hell":
            T = self._programm_farben(T)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        W, H = self.width(), self.height()
        r = QRectF(1, 1, W - 2, H - 2)
        rahmen = QPainterPath()
        rahmen.addRoundedRect(r, 9, 9)
        p.fillPath(rahmen, QColor(T["rand"]))
        rb = 1.5 if T["hell"] == T["dunkel"] else 4      # einfarbiges Instrument: nur feiner Rand
        innen = r.adjusted(rb, rb, -rb, -rb)
        g = QRadialGradient(QPointF(innen.center().x(), innen.bottom() + innen.height() * 0.15), innen.width() * 0.62)
        g.setColorAt(0.0, QColor(T["hell"]))
        g.setColorAt(0.45, QColor(T["mitte"]))
        g.setColorAt(1.0, QColor(T["dunkel"]))
        flaeche = QPainterPath()
        flaeche.addRoundedRect(innen, 7, 7)
        p.fillPath(flaeche, QBrush(g))
        p.setClipPath(flaeche)

        # Bogen: Drehpunkt unter dem Instrument
        cx = innen.center().x()
        rad = min(innen.width() * 0.62, innen.height() * 1.55)
        cy = innen.top() + 10 + rad
        tx = self.tx is not None

        def punkt(a, rr):
            w = math.radians(WINKEL_A + (WINKEL_B - WINKEL_A) * a)
            return QPointF(cx + rr * math.cos(w), cy - rr * math.sin(w))

        def bogen(a0, a1, rr, farbe, breite):
            pfad = QPainterPath()
            n = 40
            for i in range(n + 1):
                q = punkt(a0 + (a1 - a0) * i / n, rr)
                pfad.moveTo(q) if i == 0 else pfad.lineTo(q)
            p.setPen(QPen(QColor(farbe), breite, Qt.SolidLine, Qt.FlatCap))
            p.drawPath(pfad)

        r1 = rad * 0.88
        f = QFont("Segoe UI", max(8, int(H / 13)))
        f.setBold(True)
        p.setFont(f)
        if not tx:
            bogen(0.0, S9_ANTEIL, r1, T["tinte"], 2.2)
            bogen(S9_ANTEIL, 1.0, r1, T["rot"], 4.0)
            bogen(S9_ANTEIL, 1.0, r1 - 5, T["rot"], 1.4)
            for s in range(0, 10):
                a = s / 9.0 * S9_ANTEIL
                lang = s % 2 == 1
                p.setPen(QPen(QColor(T["tinte"]), 2.0 if lang else 1.2))
                p.drawLine(punkt(a, r1), punkt(a, r1 + (10 if lang else 6)))
                if lang:
                    self._text(p, punkt(a, r1 + 20), str(s), T["tinte"])
            for z in (10, 20, 30, 40, 50, 60):
                a = anteil(z)
                p.setPen(QPen(QColor(T["rot"]), 2.0 if z % 20 == 0 else 1.2))
                p.drawLine(punkt(a, r1), punkt(a, r1 + (10 if z % 20 == 0 else 6)))
                if z % 20 == 0:
                    self._text(p, punkt(a, r1 + 21), "+%d" % z, T["rot"])
            p.setPen(QColor(T["tinte"]))
            fs = QFont("Segoe UI", max(7, int(H / 22)))       # klein, damit es nicht in die Skala ragt
            fs.setBold(True)
            p.setFont(fs)
            p.drawText(QRectF(innen.left() + 7, innen.top() + 3, 160, 18), Qt.AlignLeft | Qt.AlignVCenter, _tr("S-Meter"))
            p.setFont(f)
            # innere dB-Skala
            f2 = QFont("Segoe UI", max(7, int(H / 17)))
            p.setFont(f2)
            r2 = rad * 0.765
            bogen(0.0, 1.0, r2, T["tinte"], 1.0)
            for db in (-36, -24, -12, 0, 20, 40):
                a = anteil(db)
                p.setPen(QPen(QColor(T["tinte"]), 1.0))
                p.drawLine(punkt(a, r2), punkt(a, r2 - 5))
                self._text(p, punkt(a, r2 - 13), ("%+d" % db) if db else "0", T["tinte"], f2)
        else:
            # Senden: ALC-Skala, grüner Bereich wie am IC-7300 (für FT8: möglichst wenig ALC)
            bogen(0.0, 1.0, r1, T["tinte"], 2.2)
            bogen(0.0, self.alc_zone, r1 - 4, T.get("gruen", "#15803d"), 5.0)
            for i in range(0, 11):
                a = i / 10.0
                lang = i % 5 == 0
                p.setPen(QPen(QColor(T["tinte"]), 2.0 if lang else 1.1))
                p.drawLine(punkt(a, r1), punkt(a, r1 + (10 if lang else 6)))
            p.setPen(QColor(T["tinte"]))
            p.drawText(QRectF(innen.left() + 8, innen.top() + 4, 60, 24), Qt.AlignLeft | Qt.AlignVCenter, "ALC")
            # Beschriftung oben links unter „ALC“ – frei von Bogen und Nadel
            fz = QFont("Segoe UI", max(7, int(H / 19)))
            fz.setBold(True)
            p.setFont(fz)
            p.setPen(QColor(T.get("gruen", "#15803d")))
            p.drawText(QRectF(innen.left() + 8, innen.top() + 26, 160, 18), Qt.AlignLeft | Qt.AlignVCenter,
                       "Ziel: bis %d %%" % round(self.alc_zone * 100))

        # Haube unten (Nadelabdeckung) mit den Werten
        hh = innen.height() * 0.30
        haube = QPainterPath()
        haube.addEllipse(QPointF(cx, innen.bottom() + hh * 0.35), innen.width() * 0.48, hh * 1.15)
        if not T.get("ohne_haube"):
            p.fillPath(haube, QColor(T["haube"]))

        # Nadeln: Spitzenwert blass, aktueller Wert rot
        for wert, farbe, breite in ((self.spitze, self._farbe(T.get("spitze", "#ffffff6e")), 2.0), (self.stand, QColor(T["rot"]), 2.4)):
            p.setPen(QPen(farbe, breite, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(punkt(wert, rad * (0.70 if T.get("ohne_haube") else 0.30)), punkt(wert, r1 + 6))
        if not T.get("ohne_haube"):
            p.fillPath(haube, QColor(T["haube"]))

        # Werte auf der Haube
        f3 = QFont("Consolas", max(8, int(H / 12)))
        f3.setBold(True)
        p.setFont(f3)
        p.setPen(self._schrift(T))
        if tx:
            t = self.tx
            teile = []
            if t.get("alc") is not None:
                teile.append("ALC %d %%" % round(t["alc"] * 100))
            if t.get("po") is not None:
                teile.append("%.0f W" % t["po"])
            elif t.get("po_rel") is not None:
                teile.append("Po %d %%" % round(t["po_rel"] * 100))
            if t.get("swr") is not None:
                teile.append("SWR %.1f" % t["swr"])
            zeile = "  ".join(teile) or "Senden"
        elif self.db is None:
            zeile = "kein Signal vom Gerät"
        else:
            zeile = "%s   %+d dB" % (s_text(self.db), self.db)
        # Text passend machen: beim Senden (längere Zeile) kleiner, nie breiter als die Haube oben
        groesse = max(7, int(H / (15 if tx else 12)))
        while groesse > 7:
            f3.setPointSize(groesse)
            p.setFont(f3)
            if p.fontMetrics().horizontalAdvance(zeile) <= innen.width() * (0.55 if tx else 0.6):
                break
            groesse -= 1
        hoch = hh * (1.15 if T.get("ohne_haube") else 0.75)     # ohne Haube: Zahlen etwas höher
        p.drawText(QRectF(innen.left(), innen.bottom() - hoch, innen.width(), hh * 0.7), Qt.AlignCenter, zeile)
        p.setClipping(False)
        # ✕ oben rechts: S-Meter ausschalten
        zr = self._zu_rect()
        hover = getattr(self, "_hover", None) == "zu"
        if hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(T["rot"]))
            p.drawRoundedRect(zr, 4, 4)
        p.setPen(QPen(QColor("#ffffff" if hover else T["tinte"]), 1.8))
        k = zr.adjusted(6.5, 6.5, -6.5, -6.5)
        p.drawLine(k.topLeft(), k.bottomRight())
        p.drawLine(k.topRight(), k.bottomLeft())
        # An-/Abdocken: Kästchen mit Pfeil hinaus (abdocken) bzw. hinein (andocken)
        dr = self._dock_rect()
        dh = getattr(self, "_hover", None) == "dock"
        if dh:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2563eb"))
            p.drawRoundedRect(dr, 4, 4)
        farbe = QColor("#ffffff" if dh else T["tinte"])
        p.setPen(QPen(farbe, 1.5))
        p.setBrush(Qt.NoBrush)
        q = dr.adjusted(5, 8, -9, -5)                        # Kästchen unten links
        p.drawRect(q)
        a, b = QPointF(q.center().x(), q.center().y()), QPointF(dr.right() - 5, dr.top() + 5)
        if self.schwebend:
            a, b = b, a                                      # Pfeil zeigt hinein = andocken
        p.drawLine(a, b)
        wi = math.atan2(b.y() - a.y(), b.x() - a.x())
        for d in (0.45, -0.45):
            p.drawLine(b, QPointF(b.x() - 5 * math.cos(wi + d), b.y() - 5 * math.sin(wi + d)))
        if self.schwebend:                                   # Griff zum Größerziehen
            p.setPen(QPen(QColor(T["spitze"][:7]) if T["hell"] == T["dunkel"] else self._schrift(T), 1.2))
            for i in (5, 9, 13):
                p.drawLine(QPointF(W - 4, H - 4 - i), QPointF(W - 4 - i, H - 4))
        p.end()

    def _text(self, p, q, text, farbe, font=None):
        if font:
            p.setFont(font)
        p.setPen(QColor(farbe))
        fm = p.fontMetrics()
        b = fm.horizontalAdvance(text)
        p.drawText(QRectF(q.x() - b / 2 - 2, q.y() - fm.height() / 2, b + 4, fm.height()), Qt.AlignCenter, text)
