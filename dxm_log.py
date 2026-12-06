# -*- coding: utf-8 -*-
"""Gearbeitet-Status aus dem ADIF-Log (wie WSJT-X logbook/WorkedBefore.cpp)."""
import os
import re

FIELD = re.compile(r"<(\w+):(\d+)(?::\w)?>", re.I)


def adif_records(text):
    i = text.lower().find("<eoh>")
    if i >= 0:
        text = text[i + 5:]
    for rec in re.split(r"<eor>", text, flags=re.I):
        d, pos = {}, 0
        for m in FIELD.finditer(rec):
            n = int(m.group(2))
            d[m.group(1).upper()] = rec[m.end():m.end() + n]
        if d.get("CALL"):
            yield d


# 11-m-Band (CB-Funk): zwischen 12 m (bis 24,99 MHz) und 10 m (ab 28 MHz) liegt kein Amateurfunkband.
CB_VON, CB_BIS = 25.0, 28.0


def kern_rufzeichen(call):
    """Rufzeichen ohne Vorsatz und Zusatz: EA8/DN9REH/P -> DN9REH."""
    teile = [t for t in (call or "").upper().strip().split("/") if t]
    return max(teile, key=len) if teile else ""


def amateurfunk(rec, mein_call=""):
    """Gehört das QSO zu den Amateurfunk-Diensten (LoTW, DCL, eQSL, Club Log, QRZ.com, Cloudlog)?
    Nein bei CB-Funk (11-m-Band) und wenn das eigene Rufzeichen im QSO ein anderes ist als mein_call
    (z. B. das CB-Rufzeichen). Ohne eigenes Rufzeichen im QSO zählt es als eigenes."""
    if (rec.get("BAND") or "").strip().lower() == "11m":
        return False
    try:
        f = float(rec.get("FREQ") or 0)
        if CB_VON <= f < CB_BIS:
            return False
    except ValueError:
        pass
    mein = kern_rufzeichen(mein_call)
    eigen = rec.get("STATION_CALLSIGN") or rec.get("OPERATOR") or ""
    if mein and eigen and kern_rufzeichen(eigen) != mein:
        return False
    return True


class LogBook:
    def __init__(self, cty):
        self.cty = cty
        self.items = []      # (call, grid4, band, mode, dxcc, cont, cq, itu)
        self.pfad = ""

    def laden(self, pfad):
        self.items, self.pfad = [], pfad
        if not pfad or not os.path.isfile(pfad):
            return 0
        with open(pfad, encoding="utf-8", errors="replace") as f:
            for r in adif_records(f.read()):
                # FT4, Q65, FST4 stehen als MODE=MFSK mit SUBMODE im Log
                self.add(r.get("CALL", ""), r.get("GRIDSQUARE", ""), r.get("BAND", ""), r.get("SUBMODE") or r.get("MODE", ""))
        return len(self.items)

    def gearbeitet(self, call, band, mode=""):
        """Rufzeichen auf diesem Band (und, wenn angegeben, in dieser Betriebsart) schon im Log?
        Schneller als match(), weil die Bandaktivität, Stationen und Karte das für jede Zeile fragen."""
        if not call or not band:
            return False
        schl = (id(self.items), len(self.items))
        if getattr(self, "_satz_schl", None) != schl:
            satz = set()
            for x in self.items:
                satz.add((x[0], x[2], x[3]))
                satz.add((x[0], x[2], ""))
            self._satz, self._satz_schl = satz, schl
        return (call.upper(), band.lower(), (mode or "").upper()) in self._satz

    def add(self, call, grid, band, mode):
        call = call.upper().strip()
        lk = self.cty.lookup(call)
        e = lk["e"] if lk else None
        self.items.append((call, grid[:4].upper(), band.lower(), mode.upper(), self.cty.dxcc_key(e) if e else "",
                           lk["cont"] if lk else "", lk["cq"] if lk else 0, lk["itu"] if lk else 0))

    def match(self, call, mode, grid, lk, band):
        mode = (mode or "").upper()
        band = (band or "").lower()
        its = [x for x in self.items if (not mode or x[3] == mode) and (not band or x[2] == band)]
        res = {"call": any(x[0] == call for x in its), "grid": any(x[1] == grid[:4].upper() for x in its) if grid else True}
        if lk:
            key = self.cty.dxcc_key(lk["e"])
            res.update(country=any(x[4] == key for x in its), cont=any(x[5] == lk["cont"] for x in its),
                       cq=any(x[6] == lk["cq"] for x in its), itu=any(x[7] == lk["itu"] for x in its))
        else:
            res.update(country=True, cont=True, cq=True, itu=True)
        return res
