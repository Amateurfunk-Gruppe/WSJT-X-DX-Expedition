# -*- coding: utf-8 -*-
"""WSJT-X DX Expedition starten (Doppelklick). Ohne Konsolenfenster."""
import os
import sys
import traceback

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HIER)


def meldung(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, "WSJT-X DX Expedition", 0x40)
    except Exception:
        print(text)


try:
    import PyQt5  # noqa: F401
except ImportError:
    meldung("Für WSJT-X DX Expedition fehlt noch die Qt-Bibliothek.\n\nBitte einmal „Installieren.bat“ im Ordner doppelklicken und danach WSJT-X DX Expedition neu starten.")
    sys.exit(1)

try:
    import dxmonitor
    sys.exit(dxmonitor.main())
except SystemExit:
    raise
except Exception:
    t = traceback.format_exc()
    try:
        dxmonitor.log("Startfehler: " + t)
    except Exception:
        pass
    meldung("WSJT-X DX Expedition konnte nicht starten:\n\n" + t[-1500:])
