# -*- coding: utf-8 -*-
"""Englische Oberfläche.

Die WSJT-X-Oberfläche ist im Original englisch – im englischen Modus werden
die deutschen .qm-Dateien einfach nicht geladen. Unsere eigenen Texte sind
deutsch im Quelltext; sie werden hier zur Laufzeit übersetzt:

* Qt-Setter (setText, setToolTip, setWindowTitle, addTab, QMessageBox …)
  werden umwickelt und übersetzen deutsche Texte, die sie bekommen.
* Ein Ereignisfilter übersetzt beim Anzeigen jedes Widgets die Texte, die
  schon im Konstruktor übergeben wurden (QLabel("…"), QAction("…", …)).
* Texte mit %s/%d/{name} werden als Muster erkannt (z. B. „QSO mit DL1ABC
  geloggt.“ → „QSO with DL1ABC logged.“).
* HTML und mehrzeilige Texte werden stückweise übersetzt.

Das Wörterbuch steht in i18n/en.json (deutsch → englisch).
"""
import json
import os
import re

HIER = os.path.dirname(os.path.abspath(__file__))

_exakt = {}
_muster = []          # (literal, regex, englische Vorlage, namen)
_cache = {}
_an = False

_PH = re.compile(r"%[-+ #0]*\d*(?:\.\d+)?[sdfig]|\{([a-z_]*)\}")
_STUECK = re.compile(r"(<[^>]*>|\n|&nbsp;|\u2002|\t)")
_FEIN = re.compile(r"( · |·|: | – )")


def aktiv():
    return _an


def laden():
    global _exakt, _muster
    try:
        with open(os.path.join(HIER, "i18n", "en.json"), encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    _exakt = {}
    _muster = []
    for de, en in d.items():
        _exakt[de] = en
        s = de.strip()
        if s != de and s not in _exakt:
            _exakt[s] = en.strip()
        if _PH.search(de):
            teile = _PH.split(de)
            # nur Muster mit genug festem Text (sonst passt „%s (%s)“ auf alles)
            fest = re.sub(r"[^A-Za-zÄÖÜäöüß]", "", "".join(t or "" for t in _PH.sub("\x00", de).split("\x00")))
            if len(fest) < 4:
                continue
            rx, namen, pos = "", [], 0
            for m in _PH.finditer(de):
                rx += re.escape(de[pos:m.start()])
                tok = m.group(0)
                if m.group(1) is not None:
                    namen.append(m.group(1))
                    rx += "(.*?)"
                elif tok.endswith("d") or tok.endswith("i"):
                    namen.append(None)
                    rx += r"([-+]?\d+)"
                elif tok.endswith("f"):
                    namen.append(None)
                    rx += r"([-+]?[\d.,]+)"
                else:
                    namen.append(None)
                    rx += "(.*?)"
                pos = m.end()
            rx += re.escape(de[pos:])
            literal = max(_PH.sub("\x00", de).split("\x00"), key=len)
            _muster.append((literal, re.compile(rx, re.S), en, namen))
    _muster.sort(key=lambda x: -len(x[0]))


def _einsetzen(en, werte):
    i = iter(werte)
    return _PH.sub(lambda m: next(i, ""), en)


def _ganz(s):
    """Ganzen Text übersetzen (exakt oder Muster), sonst None."""
    if not s:
        return None
    r = _exakt.get(s)
    if r is not None:
        return r
    kern = s.strip()
    if kern != s:
        r = _exakt.get(kern)
        if r is not None:
            a = s[:len(s) - len(s.lstrip())]
            e = s[len(s.rstrip()):]
            return a + r + e
    if "&" in s and "&&" not in s:
        r = _exakt.get(s.replace("&", ""))
        if r is not None:
            return r
    if "&amp;" in s or "&quot;" in s or "&lt;" in s or "&gt;" in s or "&#" in s:
        import html as _h
        u = _h.unescape(s)
        if u != s:
            r = _ganz(u)
            if r is not None:
                return _h.escape(r, quote=False)
    for literal, rx, en, namen in _muster:
        if literal and literal not in s:
            continue
        m = rx.fullmatch(s)
        roh = m is not None
        if not roh:
            m = rx.fullmatch(kern)
        if m:
            werte = [tr(g) if g and not g.isdigit() else g for g in m.groups()]
            r = _einsetzen(en, werte)
            if kern != s and not roh:
                r = s[:len(s) - len(s.lstrip())] + r + s[len(s.rstrip()):]
            return r
    return None


def _stueckweise(s, trenner, tiefer):
    teile = trenner.split(s)
    if len(teile) < 2:
        return _stueckweise(s, _FEIN, False) if tiefer else s
    neu = []
    for t in teile:
        if t and not trenner.fullmatch(t):
            u = _ganz(t)
            if u is None:
                u = _stueckweise(t, _FEIN, False) if tiefer else t
            neu.append(u)
        else:
            neu.append(t)
    return "".join(neu)


def tr(s):
    """Deutschen Text ins Englische übersetzen (unbekannte Texte bleiben)."""
    if not _an or not isinstance(s, str) or not s:
        return s
    r = _cache.get(s)
    if r is not None:
        return r
    r = _ganz(s)
    if r is None:
        r = _stueckweise(s, _STUECK, True)
    if len(_cache) > 20000:
        _cache.clear()
    _cache[s] = r
    return r


# ---------------------------------------------------------------- Qt-Anbindung

def _wickeln(klasse, name, argnr=(0,), statisch=False):
    alt = getattr(klasse, name, None)
    if alt is None or getattr(alt, "_dxm_tr", False):
        return

    def neu(*args, **kw):
        args = list(args)
        versatz = 0 if statisch else 1
        for n in argnr:
            k = n + versatz
            if k < len(args):
                if isinstance(args[k], str):
                    args[k] = tr(args[k])
                elif isinstance(args[k], (list, tuple)) and args[k] and all(isinstance(x, str) for x in args[k]):
                    args[k] = [tr(x) for x in args[k]]
        return alt(*args, **kw)
    neu._dxm_tr = True
    try:
        setattr(klasse, name, staticmethod(neu) if statisch else neu)
    except Exception:
        pass


def _str_args(klasse, name):
    """Alle str-Argumente übersetzen (für Methoden mit vielen Überladungen)."""
    alt = getattr(klasse, name, None)
    if alt is None or getattr(alt, "_dxm_tr", False):
        return

    def neu(self, *args):
        return alt(self, *[tr(a) if isinstance(a, str) else a for a in args])
    neu._dxm_tr = True
    try:
        setattr(klasse, name, neu)
    except Exception:
        pass


def _widget_uebersetzen(w):
    from PyQt5 import QtWidgets as W
    try:
        if isinstance(w, (W.QLabel, W.QAbstractButton, W.QLineEdit)) and not isinstance(w, W.QLineEdit):
            t = w.text()
            u = tr(t)
            if u != t:
                w.setText(u)
        if isinstance(w, (W.QLineEdit, W.QPlainTextEdit, W.QTextEdit)):
            t = w.placeholderText()
            if t:
                w.setPlaceholderText(tr(t))
        if isinstance(w, W.QGroupBox):
            w.setTitle(tr(w.title()))
        if isinstance(w, W.QComboBox) and not w.isEditable():
            for i in range(w.count()):
                t = w.itemText(i)
                u = tr(t)
                if u != t:
                    w.setItemText(i, u)
        if isinstance(w, W.QTabBar):
            for i in range(w.count()):
                t = w.tabText(i)
                u = tr(t)
                if u != t:
                    w.setTabText(i, u)
                t = w.tabToolTip(i)
                if t:
                    w.setTabToolTip(i, tr(t))
        if isinstance(w, W.QTableWidget):
            for i in range(w.columnCount()):
                it = w.horizontalHeaderItem(i)
                if it is not None:
                    it.setText(tr(it.text()))
                    if it.toolTip():
                        it.setToolTip(tr(it.toolTip()))
        if isinstance(w, W.QTreeWidget):
            it = w.headerItem()
            for i in range(w.columnCount()):
                it.setText(i, tr(it.text(i)))
        if isinstance(w, W.QToolBox):
            for i in range(w.count()):
                w.setItemText(i, tr(w.itemText(i)))
        if isinstance(w, W.QMessageBox):
            w.setText(tr(w.text()))
            if w.informativeText():
                w.setInformativeText(tr(w.informativeText()))
        for a in w.actions():
            t = a.text()
            u = tr(t)
            if u != t:
                a.setText(u)
            if a.toolTip() and a.toolTip() != t:
                a.setToolTip(tr(a.toolTip()))
            if a.statusTip():
                a.setStatusTip(tr(a.statusTip()))
            m = a.menu()
            if m is not None:
                m.setTitle(tr(m.title()))
        t = w.toolTip()
        if t:
            u = tr(t)
            if u != t:
                w.setToolTip(u)
        if w.isWindow():
            t = w.windowTitle()
            u = tr(t)
            if u != t:
                w.setWindowTitle(u)
    except RuntimeError:
        pass


def installieren(app):
    """Englischen Modus einschalten (vor dem Erzeugen der Fenster aufrufen)."""
    global _an
    from PyQt5 import QtWidgets as W, QtGui as G, QtCore as C
    laden()
    _an = True

    _wickeln(W.QLabel, "setText")
    _wickeln(W.QAbstractButton, "setText")
    _wickeln(W.QLineEdit, "setPlaceholderText")
    _wickeln(W.QPlainTextEdit, "setPlaceholderText")
    _wickeln(W.QTextEdit, "setPlaceholderText")
    _wickeln(W.QWidget, "setToolTip")
    _wickeln(W.QWidget, "setWindowTitle")
    _wickeln(W.QWidget, "setStatusTip")
    _wickeln(W.QAction, "setText")
    _wickeln(W.QAction, "setToolTip")
    _wickeln(W.QAction, "setStatusTip")
    _wickeln(W.QMenu, "setTitle")
    _str_args(W.QMenu, "addMenu")
    _str_args(W.QMenu, "addAction")
    _str_args(W.QMenu, "addSection")
    _str_args(W.QToolBar, "addAction")
    _str_args(W.QMenuBar, "addMenu")
    _wickeln(W.QGroupBox, "setTitle")
    _wickeln(W.QStatusBar, "showMessage")
    _str_args(W.QTabWidget, "addTab")
    _str_args(W.QTabWidget, "insertTab")
    _wickeln(W.QTabWidget, "setTabText", (1,))
    _wickeln(W.QTabWidget, "setTabToolTip", (1,))
    _wickeln(W.QTabBar, "setTabText", (1,))
    _wickeln(W.QTabBar, "setTabToolTip", (1,))
    _str_args(W.QTabBar, "addTab")
    _str_args(W.QComboBox, "addItem")
    _wickeln(W.QComboBox, "addItems")
    _str_args(W.QComboBox, "insertItem")
    _wickeln(W.QComboBox, "setItemText", (1,))
    _wickeln(W.QTableWidget, "setHorizontalHeaderLabels")
    _wickeln(W.QTreeWidget, "setHeaderLabels")
    _wickeln(W.QTextEdit, "setHtml")
    _wickeln(W.QTextEdit, "setPlainText")
    _wickeln(W.QTextBrowser, "setHtml")
    _wickeln(W.QPlainTextEdit, "setPlainText")
    _wickeln(W.QMessageBox, "setText")
    _wickeln(W.QMessageBox, "setInformativeText")
    _wickeln(W.QMessageBox, "setWindowTitle")
    _str_args(W.QMessageBox, "addButton")
    for n in ("information", "warning", "critical", "question", "about"):
        _wickeln(W.QMessageBox, n, (1, 2), statisch=True)
    _wickeln(W.QInputDialog, "getText", (1, 2), statisch=True)
    _wickeln(W.QInputDialog, "getItem", (1, 2, 3), statisch=True)
    _wickeln(W.QInputDialog, "getInt", (1, 2), statisch=True)
    for n in ("getSaveFileName", "getOpenFileName", "getOpenFileNames"):
        _wickeln(W.QFileDialog, n, (1, 3), statisch=True)
    _wickeln(W.QFileDialog, "getExistingDirectory", (1,), statisch=True)
    _wickeln(W.QToolTip, "showText", (1,), statisch=True)
    _str_args(G.QPainter, "drawText")
    _wickeln(W.QTableWidgetItem, "setToolTip")
    _wickeln(W.QTreeWidgetItem, "setToolTip", (1,))

    class _Filter(C.QObject):
        def eventFilter(self, obj, ev):
            if ev.type() in (C.QEvent.Show, C.QEvent.Polish) and isinstance(obj, W.QWidget):
                _widget_uebersetzen(obj)
            return False

    app._dxm_tr_filter = _Filter(app)
    app.installEventFilter(app._dxm_tr_filter)


def wochentag(i):
    """Kurzer Wochentag (0 = Montag) in der eingestellten Sprache."""
    return (["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] if _an else
            ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"])[i]


def sprache_aus_datei(pfad):
    try:
        with open(pfad, encoding="utf-8") as f:
            d = json.load(f)
        # die eigenen Einstellungen stehen im Abschnitt „DXMonitor“ (E.m)
        return (d.get("DXMonitor") or {}).get("Sprache") or d.get("Sprache") or "de"
    except Exception:
        return "de"
