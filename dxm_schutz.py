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
        return self.app.E.m.get("ALCWaechter", "auto")             # aus / hinweis / auto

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

    def ziel(self):
        """Ziel-ALC (0…1) – im Kasten Automatik mit +/− einstellbar."""
        try:
            return max(0.05, min(0.8, int(self.app.E.m.get("ALCZiel", 20) or 20) / 100.0))
        except (TypeError, ValueError):
            return 0.2

    def _alc_auswerten(self):
        art = self.alc_art()
        if art == "aus" or not self._alc:
            return
        beginn = self._alc[0][0] + 1.5                  # Einschwingen am Anfang nicht mitzählen
        werte = sorted(v for t, v in self._alc if t >= beginn)
        if len(werte) < 3:
            return
        mitte = werte[len(werte) // 2]
        self.letzte_alc = mitte
        app = self.app
        if hasattr(app, "_alc_anzeige"):
            app._alc_anzeige(mitte)
        ziel = self.ziel()
        try:
            from dxmonitor import log
        except Exception:
            log = print
        r = getattr(app, "outAttenuation", None)
        if art == "auto" and r is not None:
            if mitte > ziel:
                ueber = mitte - ziel
                schritt = 30 if ueber > 0.3 else (20 if ueber > 0.15 else 10)       # weit drüber: schneller zurück
                neu = min(r.maximum(), r.value() + schritt)
                if neu != r.value():
                    r.setValue(neu)
                    log("Auto-ALC: ALC %d %% (Ziel %d %%) – Pwr %d dB leiser, jetzt -%.1f dB"
                        % (round(mitte * 100), round(ziel * 100), schritt // 10, neu / 10.0))
                    app.status("Auto-ALC: ALC %d %% – Pwr %d dB leiser." % (round(mitte * 100), schritt // 10), 12000)
            elif mitte < ziel * 0.4 and r.value() > r.minimum():
                # deutlich unter dem Ziel: behutsam lauter (0,5 dB je Aussendung), nie über vollen Pegel
                neu = max(r.minimum(), r.value() - 5)
                r.setValue(neu)
                log("Auto-ALC: ALC %d %% (Ziel %d %%) – Pwr 0,5 dB lauter, jetzt -%.1f dB"
                    % (round(mitte * 100), round(ziel * 100), neu / 10.0))
            return
        if mitte > ziel:
            log("ALC-Wächter: ALC %d %% über dem Ziel %d %%" % (round(mitte * 100), round(ziel * 100)))
            app.status("ALC zu hoch (%d %%, Ziel %d %%) – den Pwr-Regler etwas zurücknehmen."
                       % (round(mitte * 100), round(ziel * 100)), 20000)
