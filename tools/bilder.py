"""Erzeugt die Bilder für die README (docs/bilder/).

Aufruf (Linux, mit leerer Testumgebung, damit keine persönlichen Daten
wie Mikrofonnamen in den Bildern landen):

    HOME=$(mktemp -d) GSETTINGS_BACKEND=memory xvfb-run -a -s "-screen 0 1600x1200x24" \
        python3 tools/bilder.py
"""

import math
import os
import sys
import time

WURZEL = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, WURZEL)

import cairo  # noqa: E402
import speecher as sp  # noqa: E402
from gi.repository import Gdk, Gtk  # noqa: E402

ZIEL = os.path.join(WURZEL, "docs", "bilder")
SKALA = 2  # doppelte Auflösung für scharfe Bilder

# keine echten Systemeinstellungen und keine echten Geräte anfassen
sp.setze_kuerzel = lambda *_: None
sp.setze_autostart = lambda *_: None
sp.mikrofone = lambda: []
sp.aktuelles_kuerzel = lambda: None


def warte(sekunden):
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(0.01)


def pille_flaeche(app, zustand, meldung="", sekunden=7, schritte=90, pegel=None):
    """Pille direkt mit Cairo zeichnen (durchsichtiger Hintergrund)."""
    p = app.pille
    p.zustand, p.meldung = zustand, meldung
    p.start_zeit = time.monotonic() - sekunden
    p.welle = [0.0] * sp.N_WELLE
    p.glatt, p.spitze = 0.0, 0.5
    for i in range(schritte):
        if pegel:
            p.roh_pegel = pegel(i)
            p.roh_baender = [0.25 + 0.6 * abs(math.sin(i * 0.31 + j * 0.9))
                             for j in range(len(sp.BAENDER_HZ))]
        p._animieren()
    f = p.faktor()
    b, h = int(p.bb() * f * SKALA) + 2, int(sp.HOEHE * f * SKALA) + 2
    fl = cairo.ImageSurface(cairo.FORMAT_ARGB32, b, h)
    cr = cairo.Context(fl)
    cr.scale(SKALA, SKALA)
    p.zeichnen(None, cr)
    fl.flush()
    return fl


def sprechen(i):
    return 0.25 + 0.55 * abs(math.sin(i * 0.23)) * (0.6 + 0.4 * math.sin(i * 0.07))


def speichern(fl, name):
    fl.write_to_png(os.path.join(ZIEL, name))
    print("geschrieben:", name)


def fenster_foto(fenster, name):
    gw = fenster.get_window()
    bild = Gdk.pixbuf_get_from_window(gw, 0, 0, gw.get_width(), gw.get_height())
    bild.savev(os.path.join(ZIEL, name), "png", [], [])
    print("geschrieben:", name)


def nebeneinander(flaechen, name, spalten=2, abstand=24):
    """Mehrere Pillen in einem Raster auf durchsichtigem Grund."""
    bw = max(f.get_width() for f in flaechen)
    bh = max(f.get_height() for f in flaechen)
    zeilen = math.ceil(len(flaechen) / spalten)
    gesamt = cairo.ImageSurface(cairo.FORMAT_ARGB32, spalten * bw + (spalten - 1) * abstand,
                                zeilen * bh + (zeilen - 1) * abstand)
    cr = cairo.Context(gesamt)
    for i, f in enumerate(flaechen):
        x = (i % spalten) * (bw + abstand) + (bw - f.get_width()) // 2
        y = (i // spalten) * (bh + abstand)
        cr.set_source_surface(f, x, y)
        cr.paint()
    speichern(gesamt, name)


def banner(app):
    """Titelbild: Verlauf, Name, drei Pillen."""
    b, h = 1280, 440
    fl = cairo.ImageSurface(cairo.FORMAT_ARGB32, b, h)
    cr = cairo.Context(fl)
    v = cairo.LinearGradient(0, 0, b, h)
    v.add_color_stop_rgb(0, 0.10, 0.09, 0.16)
    v.add_color_stop_rgb(0.55, 0.22, 0.10, 0.20)
    v.add_color_stop_rgb(1, 0.42, 0.14, 0.18)
    sp.abgerundet(cr, 0, 0, b, h, 28)
    cr.set_source(v)
    cr.fill()
    # weicher Lichtfleck
    g = cairo.RadialGradient(b * 0.78, h * 0.15, 10, b * 0.78, h * 0.15, 520)
    g.add_color_stop_rgba(0, 1.0, 0.42, 0.42, 0.28)
    g.add_color_stop_rgba(1, 1.0, 0.42, 0.42, 0.0)
    sp.abgerundet(cr, 0, 0, b, h, 28)
    cr.set_source(g)
    cr.fill()

    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    cr.set_font_size(72)
    cr.set_source_rgb(0.97, 0.97, 1.0)
    cr.move_to(64, 150)
    cr.show_text("Speecher")
    cr.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    cr.set_font_size(26)
    cr.set_source_rgba(0.97, 0.97, 1.0, 0.82)
    cr.move_to(66, 200)
    cr.show_text("Sprechen statt tippen – lokal, kostenlos, offline.")
    cr.set_font_size(20)
    cr.set_source_rgba(0.97, 0.97, 1.0, 0.6)
    cr.move_to(66, 236)
    cr.show_text("Linux  ·  Windows  ·  macOS  ·  whisper.cpp")

    app.konfig.update({"farbe": "#ff6b6b", "wellenform": "linien"})
    p1 = pille_flaeche(app, "aufnahme", pegel=sprechen)
    app.konfig.update({"farbe": "#48dbfb", "wellenform": "spiegel"})
    p2 = pille_flaeche(app, "aufnahme", sekunden=23, pegel=sprechen)
    app.konfig.update({"farbe": "#1dd1a1"})
    p3 = pille_flaeche(app, "fertig", meldung="Eingefügt")
    app.konfig.update({"farbe": "#ff6b6b", "wellenform": "linien"})
    for pf, x, y in ((p1, 640, 70), (p2, 730, 185), (p3, 660, 300)):
        cr.save()
        cr.translate(x, y)
        cr.scale(1.25 / SKALA, 1.25 / SKALA)
        cr.set_source_surface(pf, 0, 0)
        cr.paint()
        cr.restore()
    speichern(fl, "banner.png")


def main():
    os.makedirs(ZIEL, exist_ok=True)
    app = sp.App()
    k = app.konfig
    warte(0.3)

    # ---- Zustände der Pille (dunkel) ----
    speichern(pille_flaeche(app, "bereit"), "pille-bereit.png")
    speichern(pille_flaeche(app, "aufnahme", pegel=sprechen), "pille-aufnahme.png")
    speichern(pille_flaeche(app, "arbeitet"), "pille-arbeitet.png")
    speichern(pille_flaeche(app, "fertig", meldung="Eingefügt"), "pille-fertig.png")

    # ---- alle Wellenformen ----
    farben = ["#ff6b6b", "#ff9f43", "#feca57", "#1dd1a1", "#48dbfb", "#54a0ff", "#a78bfa", "#f368e0"]
    flaechen = []
    for (form, _name), farbe in zip(sp.WELLENFORMEN, farben):
        k.update({"wellenform": form, "farbe": farbe})
        flaechen.append(pille_flaeche(app, "aufnahme", pegel=sprechen))
    nebeneinander(flaechen, "wellenformen.png")

    # ---- Pillenformen und helles Design ----
    k.update({"wellenform": "linien", "farbe": "#ff6b6b"})
    flaechen = []
    for design in ("dunkel", "hell"):
        k["design"] = design
        sp._DESIGN_CACHE["einstellung"] = None
        for form, _name in sp.PILLENFORMEN:
            k["pillenform"] = form
            flaechen.append(pille_flaeche(app, "aufnahme", pegel=sprechen))
    nebeneinander(flaechen, "pillenformen.png", spalten=2)
    k.update({"design": "dunkel", "pillenform": "kapsel"})
    sp._DESIGN_CACHE["einstellung"] = None

    banner(app)

    # ---- Einstellungen ----
    for design in ("dunkel", "hell"):
        k["design"] = design
        sp._DESIGN_CACHE["einstellung"] = None
        app.einstellungen_zeigen()
        e = app.einstellungen
        e.fenster.move(40, 40)
        warte(1.5)
        fenster_foto(e.fenster, f"einstellungen-{design}.png")
        if design == "dunkel":
            adj = e.rollen.get_vadjustment()
            for name, ziel in (("aussehen", 0.30), ("modelle", 1.0)):
                adj.set_value((adj.get_upper() - adj.get_page_size()) * ziel)
                warte(0.8)
                fenster_foto(e.fenster, f"einstellungen-{name}.png")
        e._abbrechen()
        warte(0.4)


if __name__ == "__main__":
    main()
