"""Selbsttest für den automatischen Build (GitHub Actions).

Aufruf:  speecher --selbsttest <ordner>

Startet die App wirklich, prüft die wichtigsten Teile und legt im Ordner ab:
  selbsttest.txt   Ergebnis jeder Prüfung (OK / FEHLER)
  *.png            Bildschirmfotos von Pille und Einstellungen
Rückgabewert 0 nur, wenn alle Prüfungen bestanden sind.

Für die Spracherkennung muss SPEECHER_TESTMODELL auf ein Whisper-Modell zeigen
(im Build: ggml-tiny.bin). Ohne die Variable wird diese Prüfung übersprungen.
"""

import os
import shutil
import tempfile
import time
import urllib.request

from gi.repository import Gdk, GLib, Gtk


def warte(sekunden):
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        while Gtk.events_pending():
            Gtk.main_iteration_do(False)
        time.sleep(0.02)


def foto(fenster, pfad):
    gw = fenster.get_window()
    if gw is None:
        return False
    w, h = gw.get_width(), gw.get_height()
    # Ausschnitt aus dem ganzen Bildschirm: unter Windows liefern durchsichtige
    # Fenster direkt abfotografiert nur eine weiße Fläche
    _, x, y = gw.get_origin()
    bild = Gdk.pixbuf_get_from_window(Gdk.get_default_root_window(), x, y, w, h)
    if bild is None:
        return False
    bild.savev(pfad, "png", [], [])
    return True


def selbsttest(sp, ordner):
    os.makedirs(ordner, exist_ok=True)
    ergebnisse = []
    log = open(os.path.join(ordner, "selbsttest.txt"), "w", encoding="utf-8")

    def melde(name, ok, info=""):
        ergebnisse.append(ok)
        zeile = f"{'OK    ' if ok else 'FEHLER'} {name}: {info}"
        log.write(zeile + "\n")
        log.flush()
        try:
            print(zeile, flush=True)
        except (OSError, ValueError, AttributeError):
            pass

    def pruefe(name, funktion):
        try:
            ok, info = funktion()
        except Exception as e:  # noqa: BLE001
            ok, info = False, f"{type(e).__name__}: {e}"
        melde(name, ok, info)
        return ok

    melde("Version", True, f"Speecher {sp.VERSION}, System: {'Windows' if sp.IST_WINDOWS else 'Linux'}")
    melde("whisper-cli vorhanden", os.path.isfile(sp.WHISPER_CLI), sp.WHISPER_CLI)
    melde("Testaufnahme vorhanden", os.path.isfile(sp.TESTAUFNAHME), sp.TESTAUFNAHME)

    if not sp.IST_WINDOWS:
        # Unter Linux nicht die echten Tastenkürzel und den Autostart des Benutzers ändern
        sp.setze_kuerzel = lambda *_: None
        sp.setze_autostart = lambda *_: None
    app = sp.App()
    warte(0.5)

    # ------------------------------------------------ Pille
    def pille():
        app.pille.zeigen()
        warte(1.5)
        sichtbar = app.pille.sichtbar()
        return sichtbar and foto(app.pille.fenster, os.path.join(ordner, "pille.png")), \
            f"sichtbar={sichtbar}"
    pruefe("Pille anzeigen", pille)

    def pille_aufnahme():
        p = app.pille
        p.zustand = "aufnahme"
        p.start_zeit = time.monotonic() - 7
        for i in range(60):
            p.roh_pegel = 0.35 + 0.3 * abs(((i * 7) % 20) - 10) / 10
            p.roh_baender = [0.2 + 0.1 * ((i + j) % 5) for j in range(len(sp.BAENDER_HZ))]
            warte(0.03)
        ok = foto(p.fenster, os.path.join(ordner, "pille-aufnahme.png"))
        p.zustand = "bereit"
        warte(0.2)
        return ok, ""
    pruefe("Pille während Aufnahme zeichnen", pille_aufnahme)

    # ------------------------------------------------ Einstellungen
    def einstellungen():
        app.einstellungen_zeigen()
        warte(1.0)
        e = app.einstellungen
        if e is not None:
            e.fenster.move(60, 20)
        warte(1.5)
        ok = e is not None and foto(e.fenster, os.path.join(ordner, "einstellungen.png"))
        if e is not None:
            e._abbrechen()
        warte(0.3)
        return ok, ""
    pruefe("Einstellungen öffnen", einstellungen)

    # ------------------------------------------------ Symbol in der Taskleiste
    def leiste():
        app.pille.zustand = "aufnahme"
        app.tray_aktualisieren()
        app.pille.zustand = "arbeitet"
        app.tray_aktualisieren()
        app.pille.zustand = "bereit"
        app.tray_aktualisieren()
        eingebettet = app.tray.is_embedded() if hasattr(app.tray, "is_embedded") else None
        return True, f"eingebettet={eingebettet}"
    pruefe("Symbol in der Taskleiste setzen", leiste)

    # ------------------------------------------------ Mikrofone (nur Info)
    def mikros():
        liste = sp.mikrofone()
        return True, f"{len(liste)} Gerät(e) gefunden"
    pruefe("Mikrofone abfragen", mikros)

    # ------------------------------------------------ Tastenkombination
    if sp.IST_WINDOWS:
        win = sp.win

        def taste():
            angemeldet = sp.aktuelles_kuerzel()
            if not angemeldet:
                return False, "Tastenkombination wurde nicht angemeldet"
            zaehler = []
            alt = app.pille.umschalten
            app.pille.umschalten = lambda: zaehler.append(1)
            try:
                mods, vk = sp.win_tasten(angemeldet)
                tasten = [t for m, t in ((win.MOD_CONTROL, 0x11), (win.MOD_ALT, 0x12),
                                          (win.MOD_SHIFT, 0x10), (win.MOD_WIN, 0x5B))
                          if mods & m] + [vk]
                win.tasten_druecken(*tasten)
                warte(1.5)
            finally:
                app.pille.umschalten = alt
            return len(zaehler) == 1, f"{angemeldet}: {len(zaehler)}× ausgelöst"
        pruefe("Tastenkombination löst Aufnahme aus", taste)

    # ------------------------------------------------ Spracherkennung
    modell = os.environ.get("SPEECHER_TESTMODELL")
    if modell:
        def erkennen(wav):
            erg = sp.whisper_aufruf(modell, wav, "en", timeout=600)
            text = erg.stdout.strip().replace("\n", " ")
            return erg.returncode == 0 and "country" in text.lower(), text[:120] or erg.stderr[-300:]

        pruefe("Spracherkennung (jfk.wav)", lambda: erkennen(sp.TESTAUFNAHME))

        def umlaute():
            tmp = tempfile.mkdtemp()
            ordner_u = os.path.join(tmp, "Prüfung äöü")
            os.makedirs(ordner_u)
            wav = os.path.join(ordner_u, "Aufnahme ß.wav")
            shutil.copy(sp.TESTAUFNAHME, wav)
            try:
                return erkennen(wav)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        pruefe("Spracherkennung mit Umlauten im Pfad", umlaute)
    else:
        melde("Spracherkennung", True, "übersprungen (SPEECHER_TESTMODELL nicht gesetzt)")

    # ------------------------------------------------ Download (HTTPS)
    def https():
        url = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-tiny.bin"
        with urllib.request.urlopen(url, timeout=30, context=sp.ssl_kontext()) as r:
            return len(r.read(4096)) == 4096, f"HTTP {r.status}"
    pruefe("Modell-Download über HTTPS", https)

    # ------------------------------------------------ Einfügen
    if sp.IST_WINDOWS:
        def einfuegen():
            fenster = Gtk.Window(title="Speecher Einfügetest")
            feld = Gtk.Entry()
            fenster.add(feld)
            fenster.set_default_size(420, 60)
            fenster.show_all()
            fenster.present()
            warte(1.0)
            feld.grab_focus()
            ablage = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
            ablage.set_text("Speecher Test 123", -1)
            ablage.store()
            warte(0.5)
            sp.win.einfuegen()
            warte(1.0)
            text = feld.get_text()
            foto(fenster, os.path.join(ordner, "einfuegen.png"))
            fenster.destroy()
            return text == "Speecher Test 123", f"Feld enthält: {text!r}"
        pruefe("Text mit Strg+V einfügen", einfuegen)

    # ------------------------------------------------ Gesamtbild
    def bildschirm():
        app.pille.zeigen()
        warte(0.8)
        wurzel = Gdk.get_default_root_window()
        bild = Gdk.pixbuf_get_from_window(wurzel, 0, 0, wurzel.get_width(), wurzel.get_height())
        if bild is None:
            return False, "kein Bild"
        bild.savev(os.path.join(ordner, "bildschirm.png"), "png", [], [])
        return True, f"{wurzel.get_width()}×{wurzel.get_height()}"
    pruefe("Bildschirmfoto", bildschirm)

    alle = all(ergebnisse)
    melde("GESAMT", alle, f"{sum(ergebnisse)}/{len(ergebnisse)} bestanden")
    log.close()
    if sp.IST_WINDOWS and sp._WIN_TASTE:
        sp._WIN_TASTE.stoppen()
    GLib.idle_add(Gtk.main_quit)
    return 0 if alle else 1
