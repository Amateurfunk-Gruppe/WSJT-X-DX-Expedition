# -*- coding: utf-8 -*-
"""Farben des dunklen Stils: ICOM (wie die Fernsteuer-Software RS-BA1). Polar Blau gibt es nicht mehr.

Hell ist der Windows-Stil wie WSJT-X. Alle Stellen im Programm, die im Dunkelmodus eigene Farben setzen,
holen sie hier ab (d("schluessel")). Weitere dunkle Schemata kämen als Eintrag in DUNKEL dazu.

ICOM: Grund anthrazit #222222, Anzeigen schwarz mit weißer Schrift, Knöpfe schwarz glänzend mit grauem Rand,
Markierungen im ICOM-Blau (wie „USB“ und „SSB“ im RS-BA1), rote Warnfarbe."""

SCHEMATA = [("hell", "Hell (wie WSJT-X)"), ("icom", "Dunkel (ICOM, wie RS-BA1)")]

DUNKEL = {
    "icom": {
        "fenster": "#222222", "text": "#f2f2f2", "basis": "#000000", "nachrichten": "#222222", "basis2": "#141414", "knopf": "#2e2e2e",
        "rand": "#5c5c5c", "mitte": "#3a3a3a", "tief": "#000000", "markierung": "#2a64a8", "link": "#5fb3ff",
        "aus": "#8c8c8c", "haken_rand": "#8a8a8a", "haken_aus": "#5a5a5a", "hover": "#008beb",
        "reiter_mut": "#b4b4b4", "akzent": "#008beb", "akzent_text": "#ffffff", "regler_leer": "#3c3c3c",
        "wf_knopf": "#2e2e2e", "wf_knopf_hover": "#454545", "meer": "#0b111a", "titel": "#7fb6ef",
        "trenner": "#3a3a3a", "griff": "#222222", "griff_punkte": "#6c6c6c",
        # Frequenzskala über dem Wasserfall: anthrazit wie der Grund, helle Schrift (oben, unten, Schrift, Striche, Linie)
        "skala": ("#222222", "#222222", "#d9d9d9", "#8c8c8c", "#3a3a3a"), "land": "#2b2f36", "land_rand": "#5a6270", "smeter_haube": "#1a1a1a", "smeter_spitze": "#8c8c8c",
        # schwarz glänzend wie die Tasten im RS-BA1: oben grau, unten schwarz, grauer Rand
        "knopf_qss": "background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #545454, stop:0.48 #262626,"
                     " stop:0.52 #111111, stop:1 #000000); color: #f2f2f2; border: 1px solid #6c6c6c;"
                     " border-radius: 4px; padding: 3px;",
        "knopf_an_qss": "background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #4f86c6, stop:0.5 #2a64a8,"
                        " stop:1 #1d4f8c); border: 1px solid #8fb4e3; color: #ffffff;",
        "knopf_hover_qss": "background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #6a6a6a, stop:0.48 #333333,"
                           " stop:0.52 #1c1c1c, stop:1 #080808); border: 1px solid #9a9a9a;",
        "app_qss": """
QComboBox QAbstractItemView { background: #000000; color: #f2f2f2; selection-background-color: #2a64a8; }
QMenuBar { background: #2b2b2b; color: #f2f2f2; }
QMenuBar::item:selected { background: #2a64a8; }
QMenu { background: #1a1a1a; color: #f2f2f2; border: 1px solid #494949; }
QMenu::item:selected { background: #2a64a8; }
QStatusBar { background: #1a1a1a; }
QToolTip { background: #000000; color: #f2f2f2; border: 1px solid #6c6c6c; }
""",
    },
}

_variante = "icom"


def setzen(variante):
    global _variante
    _variante = variante if variante in DUNKEL else "icom"        # früher „polar“ → jetzt ICOM


def variante():
    return _variante


def d(schluessel):
    """Farbe des aktuellen dunklen Schemas."""
    return DUNKEL[_variante][schluessel]


def name(variante=None):
    v = variante or _variante
    return dict(SCHEMATA).get(v, v)
