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
                self.add(r.get("CALL", ""), r.get("GRIDSQUARE", ""), r.get("BAND", ""), r.get("MODE", ""))
        return len(self.items)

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
