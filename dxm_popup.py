# -*- coding: utf-8 -*-
"""Info-Fenster auf der Karte: Klick auf eine Station öffnet es, ✕ schließt es.
Es gibt immer nur eines – ein neuer Klick ersetzt den Inhalt."""
import math
import time

from PyQt5.QtCore import QPoint, Qt, QTimer, QUrl
from PyQt5.QtGui import QColor, QDesktopServices, QFont
from PyQt5.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QPushButton, QToolButton,
                             QVBoxLayout, QWidget)

import dxm_cty
from widgets.displaytext import ZEIT
import dxm_kacheln as K

RICHTUNG = ["N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
ERDUMFANG = 40030.0


RICHTUNG_EN = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def richtung(az):
    import dxm_i18n
    return (RICHTUNG_EN if dxm_i18n.aktiv() else RICHTUNG)[int((az % 360) / 22.5 + 0.5) % 16]


def sonne_hoehe(lat, lon, sp=None):
    dec, h0 = sp or K.sonne()
    f = math.radians(lat)
    return math.degrees(math.asin(math.sin(f) * math.sin(dec) + math.cos(f) * math.cos(dec) * math.cos(math.radians(h0 + lon))))


def tag_text(h):
    if h > 0:
        return "<b style='color:#d97706'>Tag</b> (Sonne %d° hoch)" % round(h)
    if h > -6:
        return "<b style='color:#7c3aed'>Dämmerung</b> (Sonne %d° unter dem Horizont)" % round(-h)
    return "<b style='color:#1e3a8a'>Nacht</b> (Sonne %d° unter dem Horizont)" % round(-h)


def snr_stufe(snr):
    if snr >= -10:
        return "Stark"
    if snr >= -17:
        return "Mittel"
    if snr >= -21:
        return "Schwach"
    return "Deep"


class StationPopup(QFrame):
    def __init__(self, karte, eltern=None):
        super().__init__(eltern or karte)
        self.karte = karte
        self.andere = []
        self.gesperrt = None                         # weitere Info-Fenster: es darf immer nur eines offen sein
        self.call = None
        self.empf = False
        self.zeile = ""
        self.fest = None                             # vom Benutzer verschobene Position
        self._zieh = None
        self.setObjectName("dxPopup")
        self.setStyleSheet(
            "#dxPopup{background:#f8fafc; border:1px solid #c7d0dd; border-radius:10px}"
            "#dxPopup QLabel{color:#1f2937; background:transparent}"
            "#dxPopup QToolButton{color:#475569; border:none; font-size:15px; font-weight:bold; padding:0 4px}"
            "#dxPopup QToolButton:hover{color:#ffffff; background:#dc2626; border-radius:4px}"
            "#dxPopup QPushButton{background:#e2e8f0; color:#1f2937; border:1px solid #cbd5e1; border-radius:4px; padding:3px 9px}"
            "#dxPopup QPushButton:hover{background:#cbd5e1}")
        schatten = QGraphicsDropShadowEffect(self)
        schatten.setBlurRadius(18)
        schatten.setOffset(0, 3)
        schatten.setColor(QColor(0, 0, 0, 120))
        self.setGraphicsEffect(schatten)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 8, 10)
        v.setSpacing(6)
        kopf = QHBoxLayout()
        self.fahne = QLabel()
        self.titel = QLabel()
        self.titel.setFont(QFont("Segoe UI", 11))
        zu = QToolButton()
        zu.setText("✕")
        zu.setToolTip("Schließen")
        zu.clicked.connect(self.weggeklickt)
        kopf.addWidget(self.fahne)
        kopf.addWidget(self.titel, 1)
        kopf.addWidget(zu, 0, Qt.AlignTop)
        v.addLayout(kopf)
        trenn = QFrame()
        trenn.setFrameShape(QFrame.HLine)
        trenn.setStyleSheet("color:#d5dce6")
        v.addWidget(trenn)
        self.text = QLabel()
        self.text.setTextFormat(Qt.RichText)
        self.text.setFont(QFont("Segoe UI", 9))
        v.addWidget(self.text)
        knoepfe = QHBoxLayout()
        self.b_qrz = QPushButton("QRZ.com")
        self.b_qrz.clicked.connect(lambda: self.call and QDesktopServices.openUrl(QUrl("https://www.qrz.com/db/" + self.call.split("/")[0])))
        self.b_dx = QPushButton("Übernehmen")
        self.b_dx.setToolTip("Rufzeichen und Locator unten in DX Call / DX Grid eintragen")
        self.b_dx.clicked.connect(self._uebernehmen)
        self.b_merk = QPushButton("☆ Merken")
        self.b_merk.clicked.connect(self._merken)
        for b in (self.b_qrz, self.b_dx, self.b_merk):
            knoepfe.addWidget(b)
        knoepfe.addStretch(1)
        v.addLayout(knoepfe)
        self.uhr = QTimer(self)
        self.uhr.timeout.connect(self._fuellen)
        self.setCursor(Qt.OpenHandCursor)
        for b in (self.b_qrz, self.b_dx, self.b_merk, zu):
            b.setCursor(Qt.PointingHandCursor)
        # Die Texte (QLabel) nehmen den Mausklick sonst selbst an – dann ließe sich das Fenster nicht ziehen.
        from PyQt5.QtWidgets import QAbstractButton
        for kind in self.findChildren(QWidget):
            if not isinstance(kind, QAbstractButton):
                if isinstance(kind, QLabel):
                    kind.setTextInteractionFlags(Qt.NoTextInteraction)
                kind.installEventFilter(self)
        self.setToolTip("")
        self.hide()

    # ---------- öffentlich ----------
    def zeigen(self, call, pos, empf=False, zeile=""):
        """pos: Punkt im Kartenfenster (Karte-Widget), neben dem das Fenster erscheinen soll.
        empf=True: eine Station, die DICH gehört hat (PSK Reporter)."""
        if self.karte.finde(call, empf) is None:
            return
        self.call, self.empf, self.zeile = call, empf, zeile
        self._fuellen()
        self.adjustSize()
        for a in self.andere:
            a.schliessen()
        r = self.parentWidget().rect()
        if self.fest is not None:                    # einmal verschoben: bleibt an dieser Stelle
            x = max(0, min(self.fest.x(), r.width() - self.width()))
            y = max(0, min(self.fest.y(), r.height() - self.height()))
            self.move(QPoint(int(x), int(y)))
            self.show()
            self.raise_()
            self.uhr.start(15000)
            return
        x, y = pos.x() + 16, pos.y() - 30
        if x + self.width() > r.width() - 6:
            x = pos.x() - self.width() - 16
        x = max(6, x)
        y = max(40, min(y, r.height() - self.height() - 6))
        self.move(QPoint(int(x), int(y)))
        self.show()
        self.raise_()
        self.uhr.start(15000)

    # ---------- verschieben: irgendwo auf das Fenster (nicht auf einen Knopf) klicken und ziehen ----------
    def eventFilter(self, obj, e):
        from PyQt5.QtCore import QEvent
        t = e.type()
        if t == QEvent.MouseButtonPress:
            self.mousePressEvent(e)
            return True
        if t == QEvent.MouseMove and self._zieh is not None:
            self.mouseMoveEvent(e)
            return True
        if t == QEvent.MouseButtonRelease and self._zieh is not None:
            self.mouseReleaseEvent(e)
            return True
        if t == QEvent.MouseButtonDblClick:
            self.mouseDoubleClickEvent(e)
            return True
        return False

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._zieh = e.globalPos() - self.pos()
            self.setCursor(Qt.ClosedHandCursor)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._zieh is not None and e.buttons() & Qt.LeftButton:
            r = self.parentWidget().rect()
            p = e.globalPos() - self._zieh
            p.setX(max(0, min(p.x(), r.width() - self.width())))
            p.setY(max(0, min(p.y(), r.height() - self.height())))
            self.move(p)
            self.fest = p
            e.accept()
            return
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self._zieh is not None:
            self._zieh = None
            self.setCursor(Qt.OpenHandCursor)
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        """Doppelklick auf das Fenster: wieder automatisch neben die Maus setzen."""
        self.fest = None
        e.accept()

    def weggeklickt(self):
        """Mit ✕ geschlossen: diese Station nicht gleich wieder aufmachen (Liste: erst wenn die Maus raus war)."""
        self.gesperrt = self.call
        self.schliessen()

    def schliessen(self):
        self.hide()
        self.uhr.stop()
        self.call = None

    # ---------- intern ----------
    def _uebernehmen(self):
        """Wie früher der Doppelklick: Rufzeichen, Locator, Rapport, Frequenz, Periode und Tx-Schritt."""
        s = self.karte.finde(self.call, self.empf)
        if not s:
            return
        app = self.karte.app
        if self.empf or s.get("df") is None or not s.get("msg"):
            self.karte.dx_setzen(s["call"], s["grid"])
            return
        import time as _t
        zeile = self.zeile or "%s %3d %4.1f %4d ~  %s" % (_t.strftime(ZEIT, _t.gmtime(s["t"])), s["snr"],
                                                         s.get("dt") or 0.0, s["df"], s["msg"])
        app.zeile_uebernehmen(zeile)
        if app.dxCallEntry.text() != s["call"]:          # Zeile gehörte zu einer anderen Station: nur Rufzeichen
            self.karte.dx_setzen(s["call"], s["grid"])
        app.status("%s übernommen." % s["call"], 4000)

    def _merken(self):
        st = self.karte.app.stationen
        if self.call in st.merk:
            st.merk.discard(self.call)
        else:
            st.merk.add(self.call)
        self.karte.app.E.m["Merkliste"] = sorted(st.merk)
        self.karte.app.E.speichern()
        st.neu_zeigen()
        self._fuellen()

    def _fuellen(self):
        s = self.karte.finde(self.call, self.empf) if self.call else None
        if not s:
            self.schliessen()
            return
        app = self.karte.app
        lk = s["lk"]
        e = lk["e"] if lk else None
        land = app.cty.name(e, "de") if e else ""
        pm = self.karte.flagge(s)
        if pm is not None:
            self.fahne.setPixmap(pm.scaledToHeight(16, Qt.SmoothTransformation))
            self.fahne.show()
        else:
            self.fahne.hide()
        self.titel.setText("<b>%s</b> · %s" % (s["call"], land) if land else "<b>%s</b>" % s["call"])
        jetzt = time.time()
        vor = int((jetzt - s["t"]) // 60)
        vor_txt = "gerade eben" if vor < 1 else ("vor 1 Min." if vor == 1 else "vor %d Min." % vor)
        z = []

        def zeile(k, v):
            z.append("<tr><td style='color:#64748b; padding-right:14px'>%s</td><td>%s</td></tr>" % (k, v))
        import dxm_i18n
        tage = [dxm_i18n.wochentag(i) for i in range(7)]
        g = time.gmtime(s["t"])
        if s.get("empf"):
            zeile("Hat dich gehört", "<b style='color:#0e7490'>%s</b> (PSK Reporter)" % ("%+d dB" % s["snr"]))
            if s.get("swl"):
                zeile("Empfänger", "Hörer/SDR ohne Rufzeichen – Land nach dem Locator")
            zeile("Zuletzt", "%s, %s UTC (%s)" % (tage[g.tm_wday], time.strftime("%d.%m.%Y %H:%M", g), vor_txt))
            zeile("Meldungen", "%d× seit %s UTC" % (s.get("n", 1), time.strftime("%H:%M", time.gmtime(s.get("erst", s["t"])))))
        else:
            zeile("Empfangen", "%s, %s UTC (%s)" % (tage[g.tm_wday], time.strftime("%d.%m.%Y %H:%M:%S", g), vor_txt))
            zeile("Gehört", "%d× seit %s UTC" % (s.get("n", 1), time.strftime("%H:%M", time.gmtime(s.get("erst", s["t"])))))
        if s.get("grid_falsch"):
            land = app.cty.name(s["lk"]["e"], "de") if s.get("lk") else ""
            zeile("Locator", "<span style='color:#b45309'><b>%s</b> passt nicht zu %s</span> "
                  "<span style='color:#94a3b8'>· gezeigt: Landesmitte</span>"
                  % (s["grid_falsch"], land))
        else:
            zeile("Locator", s["grid"] or "<span style='color:#94a3b8'>– (Landesmitte)</span>")
        from dxm_karte import BAND_FARBE, HELLE_BAENDER
        bf = BAND_FARBE.get(s["band"], "#64748b")
        bt = "#10200a" if bf in HELLE_BAENDER else "#ffffff"
        mhz = (s.get("dial", app.dial) + s["df"]) / 1e6
        zeile("Frequenz", ("%.6f MHz" % mhz).replace(".", ",") +
              " &nbsp;<span style='background:%s; color:%s; font-weight:bold'>&nbsp;%s&nbsp;</span> %s"
              % (bf, bt, s["band"], s.get("mode", "FT8")))
        if not s.get("empf"):
            sig = "SNR %+d dB (%s)" % (s["snr"], snr_stufe(s["snr"]))
            if s.get("dt") is not None:
                sig += " · DT %s s" % ("%+.1f" % s["dt"]).replace(".", ",")
            zeile("Signal", sig)
        a = dxm_cty.grid_to_ll(app.my_grid)
        p = self.karte.pos(s)
        if a and p:
            km, az = dxm_cty.dist_az(a, p)
            lp = (az + 180) % 360
            zeile("Entfernung", "%s km &nbsp;<span style='color:#64748b'>(langer Weg %s km)</span>"
                  % (format(int(round(km)), ",").replace(",", "."), format(int(round(ERDUMFANG - km)), ",").replace(",", ".")))
            zeile("Antenne", "<b style='color:#0e7490'>%d° %s</b> · langer Weg <b>%d° %s</b>" % (round(az), richtung(az), round(lp), richtung(lp)))
        if lk:
            zeile("Gebiet", "%s · CQ-Zone %s · ITU-Zone %s" % (lk.get("cont", e["cont"]), lk.get("cq", e["cq"]), lk.get("itu", e["itu"])))
        sp = K.sonne()
        if p:
            zeile("Bei der Station", tag_text(sonne_hoehe(p[0], p[1], sp)))
        if a:
            zeile("Bei dir", tag_text(sonne_hoehe(a[0], a[1], sp)))
        if app.dx_expedition(s["call"]):
            e2 = app.dx_expedition(s["call"])
            zeile("DX-Expedition", "<b style='color:#b91c1c'>ja</b> %s" % (e2.get("note") or ""))
        self.text.setText("<table cellspacing='0' cellpadding='1'>%s</table>"
                          "<div style='margin-top:6px; font-family:Consolas,monospace'>%s</div>"
                          % ("".join(z), s["msg"].replace("<", "&lt;").replace(">", "&gt;")))
        self.b_merk.setText("★ Gemerkt" if s["call"] in app.stationen.merk else "☆ Merken")
        self.b_dx.setVisible(not s.get("empf"))
