# -*- coding: utf-8 -*-
"""Nachbau von WSJT-X widgets/displaytext.cpp (Bandaktivität / Rx-Frequenz).
Zusatz WSJT-X DX Expedition: Fahne direkt vor dem Rufzeichen der sendenden Station."""
import re
from PyQt5.QtCore import Qt, pyqtSignal, QUrl, QEvent
from PyQt5.QtGui import (QColor, QFont, QPalette, QTextBlockFormat, QTextCharFormat, QTextCursor, QTextFormat,
                         QTextImageFormat, QTextDocument)
from PyQt5.QtWidgets import QAction, QTextBrowser, QToolTip

TOKENS = re.compile(r"""^(?:(?P<dual>[A-Z0-9/]+)\sRR73;\s)?
  (?:(?P<word1>(?:CQ|DE|QRZ)(?:\s?DX|\s(?:[A-Z]{1,4}|\d{3}))|[A-Z0-9/]+|\.{3})\s)
  (?:(?P<word2>[A-Z0-9/]+)(?:\s(?P<word3>[-+A-Z0-9]+)(?:\s(?P<word4>(?:OOO|(?!RR73)[A-R]{2}[0-9]{2}|5[0-9]{5}))(?:\s(?P<word5>[A-R]{2}[0-9]{2}[A-X]{2}))?)?)?)?""", re.X)
GRID_RE = re.compile(r"\A(?![Rr]{2}73)[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?\Z")

ABBR = [("Islands", "Is."), ("Island", "Is."), ("North ", "N. "), ("Northern ", "N. "), ("South ", "S. "), ("East ", "E. "),
        ("Eastern ", "E. "), ("West ", "W. "), ("Western ", "W. "), ("Central ", "C. "), (" and ", " & "), ("Republic", "Rep."),
        ("United States of America", "U.S.A."), ("United States", "U.S.A."), ("Fed. Rep. of ", ""), ("French ", "Fr."),
        ("Asiatic", "AS"), ("European", "EU"), ("African", "AF")]
WAE = [("Bear Is.", "Svalbard"), ("Shetland Is.", "Scotland"), ("AF Italy", "Italy"), ("Sicily", "Italy"),
       ("Vienna Intl Ctr", "Austria"), ("AF Turkey", "Turkey"), ("EU Turkey", "Turkey")]


# ---------------------------------------------------------------------------
# Lesbarkeit: Schrift immer mit genug Kontrast zum Hintergrund (WCAG 4,5 : 1),
# egal ob hell, dunkel (ICOM) oder eigene Farben aus WSJT-X/WS – ohne Umstellen in den Einstellungen.
# ---------------------------------------------------------------------------
def _hell(c):
    def k(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * k(c.red()) + 0.7152 * k(c.green()) + 0.0722 * k(c.blue())


def kontrast(a, b):
    la, lb = _hell(a), _hell(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def _rot(c):
    """Rote und rot-pinke Gründe (z. B. Rufzeichen an mich, neues Land)."""
    h, sat, v = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
    return h >= 0 and (h <= 0.06 or h >= 0.9) and sat >= 0.45 and v >= 0.35


def lesbar(fg, bg):
    """Eigene Schriftfarbe behalten, wenn sie lesbar ist. Sonst: auf Rot weiße Schrift (Wunsch DN9REH),
    auf allen anderen Farben Schwarz oder Weiß – je nachdem, was den besseren Kontrast hat."""
    if fg is not None and fg.isValid() and kontrast(fg, bg) >= 3.0:
        return fg
    schwarz, weiss = QColor("#000000"), QColor("#ffffff")
    if _rot(bg) and kontrast(weiss, bg) >= 2.5:
        return weiss
    return schwarz if kontrast(schwarz, bg) >= kontrast(weiss, bg) else weiss


def de_call_and_grid(msg):
    m = msg.replace("<", "").replace(">", "")
    p = m.find("; ")
    if p >= 0:
        m = m[p + 2:]
    mt = TOKENS.match(m)
    if not mt:
        return "", ""
    call, grid = mt.group("word2") or "", mt.group("word3") or ""
    if grid == "R":
        grid = mt.group("word4") or ""
    return call, grid


class DisplayText(QTextBrowser):
    selectCallsign = pyqtSignal(object)
    erased = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.app = None                  # Hauptfenster (Einstellungen, Log, Länder)
        self.char_font = QFont("Courier", 10)
        self.highlighted_calls = {}
        self.setOpenLinks(False)
        self.document().setMaximumBlockCount(5000)
        self.erase_action = QAction(self.tr("&Erase"), self)
        self.erase_action.triggered.connect(self.erase)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._ctx)
        # Maus 2 Sekunden auf einer Zeile: Info-Fenster zur Station (wie auf der Karte)
        from PyQt5.QtCore import QTimer
        self.viewport().setMouseTracking(True)
        self._info_uhr = QTimer(self)
        self._info_uhr.setSingleShot(True)
        self._info_uhr.setInterval(400)
        self._info_uhr.timeout.connect(self._info_zeigen)
        self._info_pos = None
        # Klick irgendwo anders im Programm (auch auf leere Flächen): Markierung weg
        from PyQt5.QtWidgets import QApplication
        if QApplication.instance() is not None:
            QApplication.instance().installEventFilter(self)

    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if e.buttons():
            return
        # erst wenn die Maus kurz still auf einer Zeile steht (Einstellungen → DX Expedition → Darstellung)
        if self._info_pos is None or (e.pos() - self._info_pos).manhattanLength() > 3:
            self._info_pos = e.pos()
            # Darüberfahren öffnet nichts mehr (Wunsch: nervt) – außer es ist ausdrücklich eingestellt
            ms = int(self.app.E.m.get("ZeilenHoverMs", -1)) if self.app else -1
            if ms == 0:
                self._info_zeigen()
            elif ms > 0:
                self._info_uhr.start(ms)

    def leaveEvent(self, e):
        self._info_uhr.stop()
        self._info_pos = None
        pp = getattr(self.app, "zeilenPopup", None) if self.app else None
        if pp is not None:
            pp.gesperrt = None                       # Maus war draußen: wieder erlaubt
        super().leaveEvent(e)

    def _info_zeigen(self):
        app = self.app
        if app is None or self._info_pos is None or not hasattr(app, "zeilenPopup") or not app.E.m.get("ZeilenInfo", True):
            return
        call = self.zeilen_call(self._info_pos)
        if not call or app.karte is None or app.karte.finde(call) is None:
            return
        pp = app.zeilenPopup
        if (pp.isVisible() and pp.call == call) or pp.gesperrt == call:
            return
        cur = self.cursorForPosition(self._info_pos)
        cur.select(cur.LineUnderCursor)
        QToolTip.hideText()                          # kein zweites (Hinweis-)Fenster daneben
        pp.zeigen(call, self.viewport().mapTo(app, self._info_pos), zeile=cur.selectedText())

    def zeilen_call(self, pos):
        """Rufzeichen des Absenders in der Zeile unter der Maus (oder '')."""
        cur = self.cursorForPosition(pos)
        cur.select(cur.LineUnderCursor)
        line = cur.selectedText().replace("\u2029", " ").replace("\ufffc\u2009", "").replace("\ufffc", "")
        line = re.sub(r"\s*\[[^\]]*\]", "", line.replace("\u2009", "").replace("\xa0", " "))
        m = re.match(r"^(\d{6})\s+(-?\d+)\s+(-?[\d.]+)\s+(\d+)\s+~\s+(.*)$", line.strip())
        if not m:
            return ""
        msg = " ".join(re.split(r"\s{2,}", m.group(5).strip())[0].split())
        call, _ = de_call_and_grid(msg)
        return call or ""

    def zeilen_partner(self, pos):
        """Bei Zeilen mit dem eigenen Rufzeichen: die Gegenstation (für „ins Logbuch eintragen“)."""
        my = getattr(self.app, "my_call", "") or ""
        if not my:
            return ""
        cur = self.cursorForPosition(pos)
        cur.select(cur.LineUnderCursor)
        line = cur.selectedText().replace("\u2029", " ").replace("\ufffc\u2009", "").replace("\ufffc", "")
        line = re.sub(r"\s*\[[^\]]*\]", "", line.replace("\u2009", "").replace("\xa0", " "))
        m = re.match(r"^(\d{6})\s+(-?\d+)\s+(-?[\d.]+)\s+(\d+)\s+~\s+(.*)$", line.strip())
        if not m:
            return ""
        w = re.split(r"\s{2,}", m.group(5).strip())[0].replace("<", "").replace(">", "").split()
        if len(w) >= 2 and w[0] == my:
            return w[1]
        if len(w) >= 2 and w[1] == my and w[0] != "CQ":
            return w[0]
        return ""

    def zeile_loeschen(self, block=None):
        """Eine einzelne Zeile entfernen (Rechtsklick „Diese Zeile löschen“ oder Entf auf der markierten Zeile)."""
        if block is None:
            alt = self.extraSelections()
            if not alt:
                return
            block = alt[0].cursor.block()
        if not block.isValid():
            return
        text = block.text()
        doc = self.document()
        cur = QTextCursor(doc)
        if block.blockNumber() > 0:
            cur.setPosition(block.position() - 1)                         # Zeilenumbruch davor mit weg
            cur.setPosition(block.position() + block.length() - 1, QTextCursor.KeepAnchor)
        else:
            cur.setPosition(block.position())
            ende = block.position() + block.length()
            cur.setPosition(min(ende, doc.characterCount() - 1), QTextCursor.KeepAnchor)
        cur.removeSelectedText()
        self.setExtraSelections([])
        pp = getattr(self.app, "zeilenPopup", None) if self.app else None
        if pp is not None and pp.isVisible():
            pp.schliessen()
        if self.app is not None and hasattr(self.app, "archiv_zeile_vergessen"):
            self.app.archiv_zeile_vergessen(text)

    def _ctx(self, pos):
        menu = self.createStandardContextMenu(pos)
        blk = self.cursorForPosition(pos).block()
        if blk.isValid() and blk.text().strip():
            erste = menu.actions()[0] if menu.actions() else None
            a = QAction("Diese Zeile löschen", menu)
            a.setShortcut("Del")
            a.triggered.connect(lambda _=False, b=blk: self.zeile_loeschen(b))
            menu.insertAction(erste, a)
            menu.insertSeparator(erste)
        call = self.zeilen_call(pos)
        partner = self.zeilen_partner(pos)
        if partner and hasattr(self.app, "qso_nachtragen"):
            menu.addSeparator()
            menu.addAction("QSO mit %s ins Logbuch eintragen …" % partner, lambda c=partner: self.app.qso_nachtragen(call=c))
        if call and hasattr(self.app, "dxe_hinzufuegen"):
            menu.addSeparator()
            if self.app.dx_expedition(call):
                menu.addAction("%s aus den DX-Expeditionen entfernen" % call, lambda c=call: self.app.dxe_entfernen(c))
            else:
                menu.addAction("%s als DX-Expedition eintragen" % call, lambda c=call: self.app.dxe_hinzufuegen(c))
        menu.addAction(self.erase_action)
        menu.exec_(self.mapToGlobal(pos))

    LEER = "flag:leer"                   # durchsichtiger Platzhalter in Fahnengröße (Zeilen ohne Land)

    def fahnen_spalte(self):
        return bool(self.app is not None and self.app.E.m.get("FahneSpalte", True))

    def loadResource(self, typ, url):
        """Fahnen („flag:de“) immer liefern – nach Löschen/Leeren sind die eingebetteten Bilder sonst weg."""
        t = url.toString()
        if t == self.LEER:
            from PyQt5.QtGui import QImage
            img = QImage(32, 24, QImage.Format_ARGB32)          # gleiches Format wie die Fahnen (4:3)
            img.fill(Qt.transparent)
            self.document().addResource(typ, url, img)
            return img
        if t.startswith("flag:") and self.app is not None and hasattr(self.app, "flag_bild"):
            img = self.app.flag_bild(t[5:])
            if img is not None and not img.isNull():
                self.document().addResource(typ, url, img)
                return img
        return super().loadResource(typ, url)

    def erase(self):
        self.setExtraSelections([])
        self.clear()
        self.erased.emit()

    def setContentFont(self, font):
        self.char_font = font
        self.selectAll()
        c = self.textCursor()
        c.beginEditBlock()
        f = c.charFormat()
        f.setFont(font)
        c.mergeCharFormat(f)
        c.clearSelection()
        c.movePosition(QTextCursor.End)
        c.movePosition(QTextCursor.Up)
        c.movePosition(QTextCursor.StartOfLine)
        c.endEditBlock()
        self.setTextCursor(c)
        self.ensureCursorVisible()

    def farben_pruefen(self):
        """Nach dem Umschalten hell/dunkel: vorhandene Zeilen mit eigener Schriftfarbe wieder lesbar machen."""
        base = self.viewport().palette().color(QPalette.Base)
        dunkel = bool(self.app and self.app.E.m.get("Dunkel"))
        doc = self.document()
        c = QTextCursor(doc)
        c.beginEditBlock()
        blk = doc.begin()
        while blk.isValid():
            if blk.blockFormat().boolProperty(self.TRENNER):          # Trennzeilen passend zum Stil
                tbg, tfg = self.trenner_farben(dunkel)
                c.setPosition(blk.position())
                bf = blk.blockFormat()
                bf.setBackground(tbg)
                c.setBlockFormat(bf)
                c.setPosition(blk.position())
                c.setPosition(blk.position() + max(0, blk.length() - 1), QTextCursor.KeepAnchor)
                nf = QTextCharFormat()
                if tfg is not None:
                    nf.setForeground(tfg)
                    nf.setProperty(self.ORIG_FG, QColor(tfg))
                else:
                    nf.setForeground(QColor("#000000"))
                    nf.setProperty(self.ORIG_FG, QColor("#000000"))
                c.mergeCharFormat(nf)
                blk = blk.next()
                continue
            bgb = blk.blockFormat().background()
            grund = bgb.color() if bgb.style() != Qt.NoBrush else base
            it = blk.begin()
            while not it.atEnd():
                fr = it.fragment()
                cf = fr.charFormat()
                if not cf.isImageFormat() and cf.hasProperty(QTextFormat.ForegroundBrush):
                    g = cf.background().color() if cf.background().style() != Qt.NoBrush else grund
                    orig = cf.property(self.ORIG_FG)
                    neu = lesbar(orig if isinstance(orig, QColor) else None, g)
                    if neu != cf.foreground().color():
                        c.setPosition(fr.position())
                        c.setPosition(fr.position() + fr.length(), QTextCursor.KeepAnchor)
                        nf = QTextCharFormat()
                        nf.setForeground(neu)
                        c.mergeCharFormat(nf)
                it += 1
            blk = blk.next()
        c.endEditBlock()

    def event(self, e):
        # Maus über der Fahne: Land anzeigen
        if e.type() == QEvent.ToolTip:
            pp = getattr(self.app, "zeilenPopup", None) if self.app else None
            if self.app and self.app.E.m.get("ZeilenInfo", True) or (pp is not None and pp.isVisible()):
                QToolTip.hideText()                  # das Info-Fenster zeigt das Land schon – kein zweites Fenster
                e.ignore()
                return True
            vp = self.viewport().mapFrom(self, e.pos())
            c = self.cursorForPosition(vp)
            for pos in (c.position(), c.position() + 1):
                cc = self.textCursor()
                cc.setPosition(max(0, pos))
                f = cc.charFormat()
                if f.isImageFormat() and f.toolTip():
                    r = self.cursorRect(cc)
                    if abs(r.center().x() - vp.x()) <= 14 and abs(r.center().y() - vp.y()) <= 12:
                        QToolTip.showText(e.globalPos(), f.toolTip(), self)
                        return True
            QToolTip.hideText()
            e.ignore()
            return True
        return super().event(e)

    def eventFilter(self, obj, e):
        from PyQt5.QtCore import QEvent
        if e.type() == QEvent.MouseButtonPress and self.extraSelections():
            try:
                if obj is not self.viewport() and not self.isAncestorOf(obj):
                    pp = getattr(self.app, "zeilenPopup", None) if self.app else None
                    if pp is None or not (obj is pp or pp.isAncestorOf(obj)):
                        self.setExtraSelections([])
            except (RuntimeError, TypeError):
                pass
        return False

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.extraSelections():
            self.zeile_loeschen()                    # Entf: markierte Zeile löschen
            return
        if e.key() == Qt.Key_Escape:                 # Esc: Markierung weg, Info-Fenster zu
            self.setExtraSelections([])
            pp = getattr(self.app, "zeilenPopup", None) if self.app else None
            if pp is not None and pp.isVisible():
                pp.weggeklickt()
            return
        super().keyPressEvent(e)

    def mousePressEvent(self, e):
        super().mousePressEvent(e)
        if e.button() == Qt.LeftButton:
            self._zeile_markieren(e.pos())
            # Klick auf eine Zeile: Info-Fenster mit „Übernehmen“; Klick auf die markierte Zeile: zu
            pp = getattr(self.app, "zeilenPopup", None) if self.app else None
            if pp is None:
                return
            if self.extraSelections():
                self._info_pos = e.pos()
                pp.gesperrt = None
                self._info_zeigen()
            elif pp.isVisible():
                pp.schliessen()

    def _zeile_markieren(self, pos):
        """Einfacher Klick: angeklickte Zeile über die ganze Breite farbig hervorheben."""
        from PyQt5.QtWidgets import QTextEdit
        cur = self.cursorForPosition(pos)
        # nochmal auf die markierte Zeile, unterhalb der letzten Zeile oder auf eine Trennlinie: Markierung weg
        alt = self.extraSelections()
        unter_ende = pos.y() > self.cursorRect(QTextCursor(self.document().lastBlock())).bottom()
        if unter_ende or cur.block().blockFormat().boolProperty(self.TRENNER) or \
                (alt and alt[0].cursor.block().blockNumber() == cur.block().blockNumber()):
            self.setExtraSelections([])
            self.setTextCursor(QTextCursor(self.document()))
            return
        sel = QTextEdit.ExtraSelection()
        sel.cursor = QTextCursor(cur.block())
        sel.cursor.clearSelection()
        fmt = QTextCharFormat()
        fmt.setBackground(QColor("#1e6fff"))
        fmt.setForeground(QColor("#ffffff"))
        fmt.setProperty(QTextFormat.FullWidthSelection, True)
        sel.format = fmt
        # ganze Zeile einfärben (Text), FullWidthSelection färbt den Rest der Breite
        voll = QTextEdit.ExtraSelection()
        voll.cursor = QTextCursor(cur.block())
        voll.cursor.movePosition(QTextCursor.EndOfBlock, QTextCursor.KeepAnchor)
        f2 = QTextCharFormat()
        f2.setBackground(QColor("#1e6fff"))
        f2.setForeground(QColor("#ffffff"))
        voll.format = f2
        self.setExtraSelections([sel, voll])

    def mouseDoubleClickEvent(self, e):
        """Doppelklick übernimmt nichts mehr (dafür gibt es „Übernehmen“ im Info-Fenster).
        Abschaltbar: Einstellungen → DX Expedition → Darstellung."""
        if self.app is not None and self.app.E.m.get("DoppelklickUebernehmen", False):
            self._klick_pos = e.pos()
            self.selectCallsign.emit(e.modifiers())
        e.accept()

    ORIG_FG = QTextFormat.UserProperty + 1      # ursprüngliche Schriftfarbe (für das Zurückschalten)
    TRENNER = QTextFormat.UserProperty + 2      # Block ist eine Trennzeile

    @staticmethod
    def trenner_farben(dunkel):
        if dunkel:
            import dxm_farben as F
            return QColor(F.d("trenner")), QColor(F.d("text"))
        return QColor("#d3d3d3"), None

    def insertLineSpacer(self, line):
        dunkel = bool(self.app and self.app.E.m.get("Dunkel"))
        bg, fg = self.trenner_farben(dunkel)
        self.insertText(line, bg, fg, trenner=True)

    # ---- Einfügen wie WSJT-X, plus Fahne vor dem Rufzeichen ----
    def insertText(self, text, bg=None, fg=None, call1="", call2="", flag=None, flag_call="", flag_tip="", trenner=False,
                   dxe_call="", flag_pos=-1, kursiv=False):
        """flag_pos >= 0: Fahne an dieser Stelle (Spalte „Fahnen in einer Reihe“) statt vor dem Rufzeichen;
        ohne Land kommt dort ein leerer Platzhalter gleicher Breite hin, damit alle Nachrichten bündig bleiben."""
        c = self.textCursor()
        c.movePosition(QTextCursor.End)
        bf = c.blockFormat()
        f = c.blockCharFormat()
        f.setFont(self.char_font)
        if dxe_call:
            f.setFontWeight(QFont.Bold)          # DX-Expedition: ganze Zeile fett
        if kursiv:
            f.setFontItalic(True)                # vermutliche Falschdekodierung
        bf.clearBackground()
        bf.clearProperty(self.TRENNER)
        if trenner:
            bf.setProperty(self.TRENNER, True)
        if bg is not None and bg.isValid():
            bf.setBackground(bg)
        f.clearForeground()
        f.clearProperty(self.ORIG_FG)
        if fg is not None and fg.isValid():
            f.setProperty(self.ORIG_FG, QColor(fg))
        grund = bg if (bg is not None and bg.isValid()) else self.viewport().palette().color(QPalette.Base)
        if (fg is not None and fg.isValid()) or (bg is not None and bg.isValid()):
            # eigene Schriftfarbe oder farbige Zeile: so wählen, dass sie lesbar ist
            f.setForeground(lesbar(fg if fg is not None and fg.isValid() else None, grund))
        if c.position():
            c.insertBlock(bf, f)
        else:
            c.setBlockFormat(bf)
            c.setBlockCharFormat(f)
        # Abschnitte: farbig markierte Rufzeichen (Highlight Callsign) und Fahne
        marks = []
        for call in (call1, call2):
            if call and call in self.highlighted_calls:
                i = text.find(call)
                if i >= 0:
                    marks.append((i, len(call), self.highlighted_calls[call]))
        if dxe_call:                             # Rufzeichen der DX-Expedition: goldenes Kästchen
            m = re.search(r"(?<![A-Z0-9/])<?" + re.escape(dxe_call) + r">?(?![A-Z0-9/])", text)
            if m:
                marks = [x for x in marks if x[0] != m.start()]
                marks.append((m.start(), m.end() - m.start(), (QColor("#facc15"), QColor("#111111"))))
        fpos = -1
        if flag_pos >= 0:
            fpos = min(flag_pos, len(text))
            if flag is None:
                flag, flag_tip = self.LEER, ""
        elif flag is not None and flag_call:
            m = re.search(r"(?<![A-Z0-9/])<?" + re.escape(flag_call) + r">?(?![A-Z0-9/])", text)
            if m:
                fpos = m.start()
        pos = 0
        events = sorted([(i, "mark", (n, col)) for i, n, col in marks] + ([(fpos, "flag", None)] if fpos >= 0 else []), key=lambda x: (x[0], x[1] != "flag"))
        for i, kind, data in events:
            if i < pos:
                continue
            c.insertText(text[pos:i], f)
            pos = i
            if kind == "flag":
                img = QTextImageFormat()
                img.setName(flag)
                img.setHeight(11)
                img.setVerticalAlignment(QTextCharFormat.AlignMiddle)
                if flag_tip:
                    img.setToolTip(flag_tip)
                c.insertImage(img)
                c.insertText(" ", f)
            else:
                n, (b, fgc) = data
                tf = QTextCharFormat(f)
                g2 = b if (b is not None and b.isValid()) else grund
                if b is not None and b.isValid():
                    tf.setBackground(b)
                if (fgc is not None and fgc.isValid()) or (b is not None and b.isValid()):
                    tf.setForeground(lesbar(fgc if fgc is not None and fgc.isValid() else
                                            (f.foreground().color() if f.hasProperty(QTextFormat.ForegroundBrush) else None), g2))
                if fgc is not None and fgc.isValid():
                    tf.setProperty(self.ORIG_FG, QColor(fgc))
                c.insertText(text[i:i + n], tf)
                pos = i + n
        c.insertText(text[pos:], f)
        c.movePosition(QTextCursor.StartOfLine)
        self.setTextCursor(c)
        self.ensureCursorVisible()

    def new_period(self):
        sb = self.verticalScrollBar()
        sb.setSliderPosition(sb.maximum())

    # ---- Anhang rechts wie WSJT-X ----
    def leftJustifyAppendage(self, message, appendage):
        if appendage:
            padding = 2 if message.find(" ") > 4 else 0
            space = 40 + self.app.cfg_int("AlignSteps", 0) + padding - len(message)
            if space > 0:
                message += " " * space
            message += " " + appendage
        return message

    def _land_kurz(self, e):
        """Ländername wie WSJT-X ihn anhängt (englisch, abgekürzt), z. B. Germany, U.S.A."""
        n = e["name"]
        for a, b in ABBR:
            n = n.replace(a, b)
        if not self.app.cfg_bool("IncludeWAEEntities"):
            for a, b in WAE:
                n = n.replace(a, b)
        return n

    def land_neben_call(self):
        return bool(self.app.E.m.get("LandNebenCall", True))

    def _land_einfuegen(self, line, call):
        """'… CQ DN9REH JN59' -> '… CQ DN9REH [Germany] JN59' (nur im Nachrichtenteil)."""
        if not call:
            return line, False
        lk = self.app.cty.lookup(call)
        if not lk:
            return line, False
        start = line.find("~  ")
        start = start + 3 if start >= 0 else 0
        m = re.compile(r"(?<![A-Z0-9/])<?" + re.escape(call) + r">?(?![A-Z0-9/])").search(line, start)
        if not m:
            return line, False
        return line[:m.end()] + " [" + self._land_kurz(lk["e"]) + "]" + line[m.end():], True

    def _country(self, e):
        app = self.app
        if app.cfg_bool("PrincipalPrefix"):
            return e["p"].replace("*", "")
        if app.lang == "de":
            return app.cty.name(e, "de")
        n = e["name"]
        for a, b in ABBR:
            n = n.replace(a, b)
        if not app.cfg_bool("IncludeWAEEntities"):
            for a, b in WAE:
                n = n.replace(a, b)
        return n

    def appendWorkedB4(self, message, call, grid, band, mode, extra, land_steht=False):
        app = self.app
        if len(call) < 3:
            return message, None, None
        lk = app.cty.lookup(call)
        wb = app.logbook.match(call, mode if app.cfg_bool("HighlightByMode", True) else "", grid, lk, None)
        wbb = app.logbook.match(call, mode if app.cfg_bool("HighlightByMode", True) else "", grid, lk, band)
        if not grid:
            wb["grid"] = wbb["grid"] = True
        types = []
        if not wb["country"]: types.append("DXCC")
        if not wbb["country"]: types.append("DXCCBand")
        if not wb["grid"]: types.append("Grid")
        if not wbb["grid"]: types.append("GridBand")
        if not wb["call"]: types.append("Call")
        if not wbb["call"]: types.append("CallBand")
        if not wb["cont"]: types.append("Continent")
        if not wbb["cont"]: types.append("ContinentBand")
        if not wb["cq"]: types.append("CQZone")
        if not wbb["cq"]: types.append("CQZoneBand")
        if not wb["itu"]: types.append("ITUZone")
        if not wbb["itu"]: types.append("ITUZoneBand")
        types.append("CQ")
        top, bg, fg = app.highlight(types)
        if top in ("Continent", "ContinentBand") and lk:
            extra += lk["cont"]
        elif top in ("CQZone", "CQZoneBand") and lk:
            extra += "CQ Zone %d" % lk["cq"]
        elif top in ("ITUZone", "ITUZoneBand") and lk:
            extra += "ITU Zone %d" % lk["itu"]
        elif lk and not land_steht:
            extra += self._country(lk["e"])
        app.alert_types.update(types)
        return self.leftJustifyAppendage(message, extra), bg, fg

    def displayDecodedText(self, line, d, band, mode="FT8"):
        """line = fertig formatierte Zeile 'hhmmss  snr   dt freq ~  msg'; d = Decode mit msg/df/snr."""
        app = self.app
        msg = d["msg"]
        bg = fg = None
        words = msg.split()
        is73 = any(w in ("73", "RR73") for w in words)
        s = " " + msg + " "
        cqcall = " CQ " in s or " CQDX " in s or " QRZ " in s or (is73 and app.cfg_bool("Highlight73", True))
        # DX-Expedition, die selbst sendet: immer zeigen (auch bei „CQ only“), fett, Rufzeichen golden
        dxe = app.dxe_sender(msg) if app.E.m.get("DXEFarbe", True) else ""
        if app.cq_only and not cqcall and not dxe:
            return
        dx_call, dx_grid = de_call_and_grid(msg)
        if not GRID_RE.match(dx_grid or ""):
            dx_grid = ""
        message = line
        land_steht = False
        if self.land_neben_call():
            message, land_steht = self._land_einfuegen(line, dx_call)
        extra = ""
        if d.get("ap"):
            extra += "a%d " % d["ap"]
        if d.get("low_confidence"):
            extra = "? " + extra
        if cqcall:
            if app.cfg_bool("DXCCEntity", True):
                message, b, f = self.appendWorkedB4(message, dx_call, dx_grid, band, mode, extra, land_steht)
                bg, fg = b, f
            else:
                message = self.leftJustifyAppendage(message, extra)
                _, bg, fg = app.highlight(["CQ"])
        else:
            if app.cfg_bool("AlwaysShowCountryNames") and not land_steht:
                lk = app.cty.lookup(dx_call) if dx_call else None
                extra += self._country(lk["e"]) if lk else ""
            message = self.leftJustifyAppendage(message, extra)
        my = app.my_call
        if my and re.search(r"[ <]" + re.escape(my) + r"[ >]", " " + msg + " "):
            if words and my in words[0]:
                _, bg, fg = app.highlight(["MyCall"])
                app.alert_types.add("MyCall")
            else:
                _, bg, fg = app.highlight(["Tx"])
        # „ruft mich“, aber ohne Land oder mit Locator weit neben dem Land: vermutlich Falschdekodierung
        # (der Decoder setzt bei schwachen Signalen das eigene Rufzeichen ein und rät den Rest) – lila, kursiv, ohne Alarm
        phantom = False
        if my and words and words[0] == my and dx_call and not dxe:
            import dxm_cty
            if dxm_cty.phantom_anrufer(app.cty, dx_call, dx_grid):
                phantom = True
                bg, fg = None, QColor("#a855f7")
                app.alert_types.discard("MyCall")
        # DX-Expedition: dunkelrot mit weißer Schrift (nur wenn die Expedition selbst sendet;
        # ruft sie DICH, bleibt die Farbe für „ruft mich“)
        if dxe and not (my and words and my in words[0]):
            bg, fg = QColor("#b91c1c"), QColor("#ffffff")
        # Entfernung / Richtung wie WSJT-X („Entfernung/Azimut in Nachrichten mit Locator anzeigen“)
        dist = app.distance_text(dx_call, dx_grid)
        if dist:
            if app.cfg_bool("AlignDistanceAzimuth"):
                a1, a2 = app.cfg_int("AlignSteps", 0), app.cfg_int("AlignSteps2", 0)
                if app.cfg_bool("DXCCEntity", True):
                    if len(message) < 59 + a1 + a2:
                        message = self.leftJustifyAppendage((message + " " * 40)[:59 + a1 + a2], "[" + dist + "]")
                    else:
                        message = self.leftJustifyAppendage(message, "[" + dist + "]")
                else:
                    message = self.leftJustifyAppendage(message, "[" + dist + "]")
            else:
                message = self.leftJustifyAppendage(message, "[" + dist + "]")
        if dxe:
            message = message.rstrip() + ("   ★ DX expedition" if app.lang != "de" else "   ★ DX-Expedition")
        if phantom:
            message = message.rstrip() + ("   ? probably a false decode" if app.lang != "de" else "   ? vermutlich falsch dekodiert")
        flag = app.flag_resource(dx_call) if dx_call else None
        tip = app.land_tooltip(dx_call) if flag else ""
        # Fahnen in einer Reihe: Fahne vor die Nachricht (feste Spalte nach Zeit, dB, DT, Frequenz und Modus)
        fpos = -1
        if self.fahnen_spalte():
            i = line.rfind(msg)
            fpos = i if i > 0 else -1
        self.insertText(message.rstrip(), bg, fg, "", dx_call, flag=flag, flag_call=dx_call, flag_tip=tip, dxe_call=dxe,
                        flag_pos=fpos, kursiv=phantom)

    def displayTransmittedText(self, text, mode, tx_freq, tr_period=15):
        import time
        t = time.strftime("%H%M%S", time.gmtime(int(time.time() // tr_period * tr_period)))
        line = "%s  Tx      %4d ~  %s" % (t, tx_freq, text)
        _, bg, fg = self.app.highlight(["Tx"])
        self.insertText(line, bg, fg, flag_pos=len(line) - len(text) if self.fahnen_spalte() else -1)
