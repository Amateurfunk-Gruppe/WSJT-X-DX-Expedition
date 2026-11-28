# -*- coding: utf-8 -*-
"""Einträge aus der Log-Datei (wsjtx_log.adi) löschen – nur auf ausdrücklichen Wunsch,
vorher wird immer eine Sicherung angelegt. Die Zähler für LoTW/QRZ/… werden mitgeführt,
damit danach nichts doppelt oder gar nicht hochgeladen wird."""
import os
import re
import shutil
import time

import dxm_log

EOR = re.compile(r"<eor>", re.I)


def schluessel(rec):
    return (rec.get("CALL", "").upper(), rec.get("QSO_DATE", ""), (rec.get("TIME_ON", "") + "000000")[:6],
            rec.get("FREQ", ""))


def sicherung(pfad, ordner):
    os.makedirs(ordner, exist_ok=True)
    ziel = os.path.join(ordner, "%s_%s.adi" % (os.path.splitext(os.path.basename(pfad))[0],
                                               time.strftime("%Y%m%d_%H%M%S")))
    shutil.copy2(pfad, ziel)
    return ziel


def loeschen(pfad, weg, ordner_sicherung, offsets):
    """weg: Menge von schluessel(rec). offsets: dict name -> Byte-Position (wird angepasst zurückgegeben).
    Gibt (Anzahl gelöscht, Sicherungsdatei, neue offsets) zurück."""
    with open(pfad, "rb") as f:
        roh = f.read()
    text = roh.decode("utf-8", errors="replace")
    i = text.lower().find("<eoh>")
    start = i + 5 if i >= 0 else 0
    teile = []                                   # (Anfang, Ende) als Zeichenpositionen, inkl. <eor>
    pos = start
    for m in EOR.finditer(text, start):
        a = pos
        while a < m.start() and text[a] in " \t\r\n":        # Zeilenumbruch davor bleibt stehen
            a += 1
        teile.append((a, m.end()))
        pos = m.end()
    loesch = []
    for a, b in teile:
        recs = list(dxm_log.adif_records(text[a:b]))
        if recs and schluessel(recs[0]) in weg:
            loesch.append((a, b))
    if not loesch:
        return 0, "", offsets
    gesichert = sicherung(pfad, ordner_sicherung)
    # Zeilenumbruch nach <eor> mitnehmen
    spannen = []
    for a, b in loesch:
        while b < len(text) and text[b] in "\r\n":
            b += 1
        spannen.append((a, b))
    neu, letzte = [], 0
    for a, b in spannen:
        neu.append(text[letzte:a])
        letzte = b
    neu.append(text[letzte:])
    neu_text = "".join(neu)
    # Byte-Positionen umrechnen
    byte_spannen = [(len(text[:a].encode("utf-8")), len(text[:b].encode("utf-8"))) for a, b in spannen]
    neue_offsets = {}
    for name, o in offsets.items():
        if o is None:
            continue
        o = int(o)
        weniger = sum(min(b, o) - a for a, b in byte_spannen if a < o)
        neue_offsets[name] = max(0, o - weniger)
    tmp = pfad + ".dxm-neu"
    with open(tmp, "wb") as f:
        f.write(neu_text.encode("utf-8"))
    os.replace(tmp, pfad)
    return len(loesch), gesichert, neue_offsets
