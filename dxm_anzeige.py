# -*- coding: utf-8 -*-
"""Aussehen der großen Frequenzanzeige und der Uhr (Datum/UTC) im Hauptfenster.

Vorgabe „Automatisch“: helles Fenster → Hell, dunkles Fenster (Polar Blau) → Blau. Dazu vier feste Stile, umschaltbar mit der rechten Maustaste auf der Anzeige oder unter
Einstellungen → DX Expedition → Darstellung. Schrift bleibt Arial fett (wie im ÄTHERWACHT-Display)."""

STILE = [
    ("auto", "Automatisch (helles Fenster: Hell · dunkles Fenster: Blau)"),
    ("funkgeraet", "Funkgerät (weiß auf Blau)"),
    ("hell", "Hell (dunkle Schrift, passt zum Fenster)"),
    ("roehre", "Leuchtanzeige (türkis auf Schwarz)"),
    ("klassisch", "Klassisch (gelb auf Schwarz)"),
]
VORGABE = "auto"

# je Stil: Hintergrund oben/unten, Schrift, Rand, Uhr-Schrift, außerhalb des Bandes: Hintergrund oben/unten, Schrift, Rand
_FARBEN = {
    "funkgeraet": ("#1a4677", "#0b2342", "#ffffff", "#3d72aa", "#dbeafe",
                   "#8b1d1d", "#4c0d0d", "#ffffff", "#c0392b"),
    "hell":       ("#ffffff", "#e6edf5", "#0f2747", "#b7c6d9", "#1e3a5f",
                   "#fde8e8", "#f9caca", "#9b1c1c", "#e08a8a"),
    "roehre":     ("#0e1b1a", "#050b0b", "#5ef2d6", "#1f4440", "#5ef2d6",
                   "#2a0b0b", "#140404", "#ff7b7b", "#6b2020"),
    "klassisch":  ("#000000", "#000000", "#ffff00", "#000000", "#ffff00",
                   "#ff0000", "#ff0000", "#ffff00", "#ff0000"),
}

_SCHRIFT = "font-family:Arial, Helvetica, sans-serif; font-weight:bold;"


def gueltig(stil):
    return stil if stil in _FARBEN or stil == "auto" else VORGABE


def _farben(stil, dunkel):
    """„auto“: im hellen Fenster Hell, im dunklen Polar-Blau-Fenster Blau (Funkgerät)."""
    stil = gueltig(stil)
    if stil == "auto":
        stil = "funkgeraet" if dunkel else "hell"
    return _FARBEN[stil]


def _verlauf(oben, unten):
    if oben == unten:
        return oben
    return "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 %s, stop:1 %s)" % (oben, unten)


def freq_qss(stil, px, dunkel=False):
    """Stylesheet der Frequenzanzeige (QLabel labDialFreq) – außerhalb des Bandes rot (Eigenschaft oob)."""
    o, u, fg, rand, _, oo, ou, ofg, orand = _farben(stil, dunkel)
    return ("QLabel{%s font-size:%dpx; color:%s; background:%s; border:1px solid %s; border-radius:8px; padding:2px 10px}"
            "QLabel[oob=\"true\"]{color:%s; background:%s; border:1px solid %s}"
            % (_SCHRIFT, px, fg, _verlauf(o, u), rand, ofg, _verlauf(oo, ou), orand))


def uhr_qss(stil, dunkel=False):
    """Stylesheet für Datum und Uhrzeit (QLabel labUTC)."""
    o, u, _, rand, uhr = _farben(stil, dunkel)[:5]
    return ("QLabel{%s font-size:30px; color:%s; background:%s; border:1px solid %s; border-radius:8px; padding:4px 10px}"
            % (_SCHRIFT, uhr, _verlauf(o, u), rand))
