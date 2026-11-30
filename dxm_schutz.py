# -*- coding: utf-8 -*-
"""Funkgerät schonen: Sende-Anteil und ALC-Wächter.

Sende-Anteil: wie viel der letzten 10 Minuten gesendet wurde. Liegt er über der eingestellten Grenze,
wird beim CQ-Rufen von selbst eine Pause eingelegt (im laufenden QSO nie – das QSO geht immer zu Ende).

ALC-Wächter: Das S-Meter liest beim Senden die ALC über CAT mit. Liegt sie im Mittel einer Aussendung
über der ALC-Zone, kommt ein Hinweis – oder (einstellbar) der Pwr-Regler wird um 1 dB zurückgenommen,
Aussendung für Aussendung, bis die ALC ruhig ist. Hochgedreht wird nie von selbst.
"""
import time

FENSTER = 600.0            # 10 Minuten
ALC_GRENZE = 0.30          # Anteil der ALC-Skala (grüne Zone im S-Meter)


class SendeSchutz:
    def __init__(self, app):
        self.app = app
        self.laeufe = []               # (Beginn, Ende) der Aussendungen
        self._start = None
        self._alc = []                 # (Zeit, Wert) während der laufenden Aussendung

    # ---------- Einstellungen ----------
    def grenze(self):
        try:
            return int(self.app.E.m.get("SendeGrenze", 50) or 0)
        except (TypeError, ValueError):
            return 50

    def alc_art(self):
        return self.app.E.m.get("ALCWaechter", "hinweis")          # aus / hinweis / auto

    # ---------- Sende-Anteil ----------
    def tx_start(self):
        self._start = time.time()
        self._alc = []

    def tx_ende(self):
        if self._start is None:
            return
        jetzt = time.time()
        self.laeufe.append((self._start, jetzt))
        self._start = None
        self.laeufe = [(a, e) for a, e in self.laeufe if e > jetzt - FENSTER]
        self._alc_auswerten()

    def anteil(self):
        """Gesendete Zeit der letzten 10 Minuten in Prozent (laufende Aussendung mitgezählt)."""
        jetzt = time.time()
        if self._start is not None and jetzt - self._start > 180:
            self._start = None                 # Ende einer Aussendung nie gemeldet: nicht ewig weiterzählen
        grenze = jetzt - FENSTER
        summe = sum(max(0.0, e - max(a, grenze)) for a, e in self.laeufe if e > grenze)
        if self._start is not None:
            summe += jetzt - max(self._start, grenze)
        return min(100, int(round(summe / FENSTER * 100)))

    def bremsen(self):
        g = self.grenze()
        return bool(g) and self.anteil() >= g

    # ---------- ALC ----------
    def alc(self, werte):
        if self._start is None or werte.get("alc") is None:
            return
        self._alc.append((time.time(), float(werte["alc"])))

    def _alc_auswerten(self):
        art = self.alc_art()
        if art == "aus" or not self._alc:
            return
        beginn = self._alc[0][0] + 1.5                  # Einschwingen am Anfang nicht mitzählen
        werte = sorted(v for t, v in self._alc if t >= beginn)
        if len(werte) < 3:
            return
        mitte = werte[len(werte) // 2]
        if mitte <= ALC_GRENZE:
            return
        app = self.app
        try:
            from dxmonitor import log
        except Exception:
            log = print
        if art == "auto" and hasattr(app, "outAttenuation"):
            r = app.outAttenuation
            neu = min(r.maximum(), r.value() + 10)        # 1 dB leiser
            if neu != r.value():
                r.setValue(neu)
                log("ALC-Wächter: ALC %d %% – Pwr um 1 dB zurückgenommen (jetzt -%.1f dB)" % (round(mitte * 100), neu / 10.0))
                app.status("ALC %d %% – Pwr automatisch um 1 dB zurückgenommen." % round(mitte * 100), 15000)
                return
        log("ALC-Wächter: ALC %d %% über der Zone" % round(mitte * 100))
        app.status("ALC zu hoch (%d %%) – den Pwr-Regler etwas zurücknehmen, bis die ALC kaum noch ausschlägt."
                   % round(mitte * 100), 20000)
