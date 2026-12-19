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
import subprocess
import sys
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


IST_MAC = sys.platform == "darwin"
IST_WINDOWS_TEST = sys.platform == "win32"


def foto(fenster, pfad):
    """Bildschirmfoto eines Fensters. Unter macOS ist das nur eine Zusatzinfo:
    True, sobald das Fenster sichtbar ist (das Foto braucht dort eine Freigabe)."""
    gw = fenster.get_window()
    if gw is None:
        return False
    if IST_MAC:
        _, x, y = gw.get_origin()
        subprocess.run(["screencapture", "-x", "-R",
                        f"{x},{y},{gw.get_width()},{gw.get_height()}", pfad],
                       capture_output=True, timeout=20)
        return fenster.get_visible()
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
        """ok: True, False oder None (nicht prüfbar, zählt nicht mit)."""
        if ok is not None:
            ergebnisse.append(ok)
        status = "NICHT PRÜFBAR" if ok is None else "OK    " if ok else "FEHLER"
        zeile = f"{status} {name}: {info}"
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

    melde("Version", True, f"Speecher {sp.VERSION}, System: {'Windows' if sp.IST_WINDOWS else 'macOS' if sp.IST_MAC else 'Linux'}")
    melde("whisper-cli vorhanden", os.path.isfile(sp.WHISPER_CLI), sp.WHISPER_CLI)
    melde("Testaufnahme vorhanden", os.path.isfile(sp.TESTAUFNAHME), sp.TESTAUFNAHME)

    if not sp.EIGENE_TASTE:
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

    def ebenen():
        """Auswahlliste und Farbwahl im eigenen Design öffnen, wählen und schließen."""
        app.einstellungen_zeigen()
        warte(1.0)
        e = app.einstellungen
        vorher = e.entwurf["sprache"]
        e.liste_zeigen(e.sprache)
        warte(0.3)
        zeilen = e.ebene["zeilen"]
        andere = next(i for i, (w, _t) in enumerate(e.sprache.eintraege) if w != vorher)
        zeilen[andere].clicked()
        warte(0.2)
        gewaehlt = e.entwurf["sprache"] == e.sprache.eintraege[andere][0] and e.ebene is None
        e.sprache.waehlen(vorher)
        e._eigene_farbe(e.eigene_knopf)
        warte(0.3)
        offen = e.ebene is not None
        e.ebene_schliessen()
        zu = e.ebene is None
        e._abbrechen()
        warte(0.3)
        return gewaehlt and offen and zu, ""
    pruefe("Auswahlliste und Farbwahl", ebenen)

    def stern():
        """Bitte um einen Stern: erscheint nach genug Diktaten, „Später“ schließt sie."""
        s = app.stern
        vorher = dict(s.daten)
        s._sichern = lambda: None  # den echten Zähler nicht anfassen
        s.daten.update(diktate=sp.STERN_NACH, ab=sp.STERN_NACH, spaeter=False, erledigt=False)
        s.anbieten()
        warte(0.5)
        offen = s.fenster is not None and s.fenster.get_visible()
        s.knopf_spaeter.clicked()
        warte(0.2)
        zu = s.fenster is None and s.daten["ab"] == 2 * sp.STERN_NACH
        del s._sichern
        s.daten = vorher
        return offen and zu, ""
    pruefe("Bitte um einen Stern", stern)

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

    if sp.IST_MAC:
        pruefe("Kein Symbol im Dock", lambda: (sp.pf.nur_in_menueleiste_aktiv(), ""))

    def tastentext():
        text = sp.kuerzel_text(app.konfig["tastenkuerzel"])
        return all(z.isascii() or z in "äöüÄÖÜß" for z in text), text
    pruefe("Tastenkombination als lesbarer Text", tastentext)

    # ------------------------------------------------ Mikrofone (nur Info)
    def mikros():
        liste = sp.mikrofone()
        return True, f"{len(liste)} Gerät(e) gefunden"
    pruefe("Mikrofone abfragen", mikros)

    # ------------------------------------------------ Tastenkombination
    tasten_senden = True
    if sp.IST_MAC and not sp.pf.einfuegen_erlaubt():
        tasten_senden = False
        grund = "macOS erlaubt diesem Prozess keine künstlichen Tastendrücke (Bedienungshilfen)"
        melde("Tastenkombination löst Aufnahme aus", None, grund)
        melde("Text mit Cmd+V einfügen", None, grund)
    if sp.EIGENE_TASTE and tasten_senden:
        pf = sp.pf

        def druecken(mods, vk):
            if sp.IST_MAC:
                flags = sum(f for m, f in ((pf.CONTROL_KEY, pf.FLAG_STRG),
                                           (pf.OPTION_KEY, pf.FLAG_ALT),
                                           (pf.SHIFT_KEY, pf.FLAG_UMSCHALT),
                                           (pf.CMD_KEY, pf.FLAG_BEFEHL)) if mods & m)
                pf.tasten_druecken(vk, flags)
            else:
                tasten = [t for m, t in ((pf.MOD_CONTROL, 0x11), (pf.MOD_ALT, 0x12),
                                          (pf.MOD_SHIFT, 0x10), (pf.MOD_WIN, 0x5B))
                          if mods & m] + [vk]
                pf.tasten_druecken(*tasten)

        def taste():
            angemeldet = sp.aktuelles_kuerzel()
            if not angemeldet:
                return False, "Tastenkombination wurde nicht angemeldet"
            zaehler = []
            alt = app.pille.umschalten
            app.pille.umschalten = lambda: zaehler.append(1)
            try:
                druecken(*sp.win_tasten(angemeldet))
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
    ziel = os.environ.get("SPEECHER_EINFUEGEZIEL")
    if sp.IST_MAC and tasten_senden and not ziel:
        melde("Text mit Cmd+V einfügen", None, "SPEECHER_EINFUEGEZIEL nicht gesetzt")
    elif sp.IST_MAC and tasten_senden:
        def einfuegen_mac():
            """Wie im echten Gebrauch: Text aus Speecher in ein anderes, natives
            Programm einfügen (tools/einfuegeziel.swift) und dort auslesen."""
            datei = os.path.join(tempfile.mkdtemp(), "inhalt.txt")
            helfer = subprocess.Popen([ziel, datei])
            try:
                warte(4.0)
                ablage = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                ablage.set_text("Speecher Test 123", -1)
                ablage.store()
                warte(0.5)
                in_ablage = subprocess.run(["pbpaste"], capture_output=True, text=True).stdout
                sp.pf.einfuegen()
                warte(2.0)
                subprocess.run(["screencapture", "-x", os.path.join(ordner, "einfuegen.png")],
                               capture_output=True, timeout=30)
                try:
                    with open(datei, encoding="utf-8") as f:
                        text = f.read()
                except OSError:
                    text = "(keine Datei)"
            finally:
                helfer.terminate()
            return text == "Speecher Test 123", \
                f"Feld enthält: {text!r}; Zwischenablage: {in_ablage!r}"
        pruefe("Text mit Cmd+V in ein anderes Programm einfügen", einfuegen_mac)

    if IST_WINDOWS_TEST and tasten_senden:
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
            sp.pf.einfuegen()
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
        if IST_MAC:
            r = subprocess.run(["screencapture", "-x", os.path.join(ordner, "bildschirm.png")],
                               capture_output=True, text=True, timeout=30)
            return None, f"screencapture Rückgabe {r.returncode} {r.stderr.strip()[:100]}"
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
    if sp.EIGENE_TASTE and sp._WIN_TASTE:
        sp._WIN_TASTE.stoppen()
    GLib.idle_add(Gtk.main_quit)
    return 0 if alle else 1
