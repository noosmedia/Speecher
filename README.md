<p align="center">
  <img src="docs/bilder/banner.png" alt="Speecher" width="860">
</p>

<p align="center">
  <b>Sprechen statt tippen.</b> Tastenkombination drücken, sprechen, nochmal drücken –<br>
  der Text steht dort, wo dein Cursor ist. Lokal auf deinem Rechner, ohne Cloud, ohne Konto.
</p>

<p align="center">
  <a href="https://github.com/noosmedia/Speecher/releases/latest"><b>Herunterladen</b></a> ·
  <a href="#installation">Installation</a> ·
  <a href="#so-funktionierts">So funktioniert's</a> ·
  <a href="#english">English</a>
</p>

---

## Was ist Speecher?

Speecher ist ein kleines Diktier-Werkzeug für **Linux**, **Windows** und **macOS**. Eine schwebende
„Pille“ zeigt beim Sprechen eine animierte Welle. Die Spracherkennung macht
[whisper.cpp](https://github.com/ggml-org/whisper.cpp) mit den Whisper-Modellen von OpenAI –
komplett auf deinem eigenen Rechner. Deine Aufnahmen verlassen den Rechner nicht.

- **Überall diktieren:** E-Mail, Chat, Textverarbeitung, Browser – der Text wird dort eingefügt, wo der Cursor steht.
- **Eine Tastenkombination** startet und stoppt die Aufnahme (frei wählbar).
- **Animierte Pille** mit 8 Wellenformen, eigener Farbe, 4 Formen, Größe, Breite und Deckkraft.
- **Helles und dunkles Design**, oder automatisch wie das System.
- **Symbol in der Taskleiste / Menüleiste** – während der Aufnahme rot, während der Umwandlung orange.
- **Modelle wählen:** von klein und schnell bis groß und genau, mit Beschreibung und eingebautem Tempotest.
- **Verlauf:** Alles Diktierte wird zusätzlich in einer Textdatei gesammelt.
- **Updates:** Speecher fragt beim Start, einmal am Tag und beim Öffnen der Einstellungen bei
  GitHub nach, ob es eine neue Version gibt. AppImage, `.deb` und Windows-Installation
  aktualisieren sich auf Knopfdruck, bei der portablen Windows-Version und auf dem Mac wird
  die neue Version in den Download-Ordner geladen. Daten aus der App werden dabei nicht gesendet.
- **Kostenlos und quelloffen** (MIT-Lizenz).

## Bilder

<p align="center">
  <img src="docs/bilder/wellenformen.png" alt="Acht Wellenformen" width="760"><br>
  <sub>Acht Wellenformen, jede Farbe wählbar</sub>
</p>

<p align="center">
  <img src="docs/bilder/pillenformen.png" alt="Pillenformen hell und dunkel" width="760"><br>
  <sub>Vier Formen der Pille, dunkel und hell</sub>
</p>

<table>
  <tr>
    <td><img src="docs/bilder/einstellungen-dunkel.png" alt="Einstellungen" width="400"></td>
    <td><img src="docs/bilder/einstellungen-aussehen.png" alt="Aussehen" width="400"></td>
  </tr>
  <tr>
    <td><img src="docs/bilder/einstellungen-modelle.png" alt="Sprachmodelle" width="400"></td>
    <td><img src="docs/bilder/einstellungen-hell.png" alt="Helles Design" width="400"></td>
  </tr>
</table>

## Installation

Alle Dateien gibt es unter **[Releases](https://github.com/noosmedia/Speecher/releases/latest)**.

### Windows (64 Bit)

| Datei | Wofür |
|---|---|
| `Speecher-…-windows-x64-setup.exe` | Installation (ohne Administratorrechte), mit Startmenü-Eintrag |
| `Speecher-…-windows-x64-portable.zip` | Ohne Installation: entpacken und `Speecher.exe` starten |

Speecher ist nicht digital signiert. Windows SmartScreen kann deshalb beim ersten Start
warnen – dann auf **„Weitere Informationen“ → „Trotzdem ausführen“** klicken.

Vorgabe für die Tastenkombination unter Windows: **Strg + Alt + Leertaste**.

### macOS (Apple-Prozessor M1 und neuer)

| Datei | Wofür |
|---|---|
| `Speecher-…-macos-arm64.dmg` | Öffnen und Speecher in den Ordner „Programme“ ziehen |

Speecher ist nicht bei Apple beglaubigt (das kostet ein kostenpflichtiges Entwicklerkonto).
macOS blockiert deshalb den ersten Start. So geht es trotzdem:

1. Speecher einmal öffnen – macOS meldet, dass die App nicht geöffnet werden kann.
2. **Systemeinstellungen → Datenschutz & Sicherheit**, ganz unten bei Speecher auf **„Trotzdem öffnen“** klicken.

Beim ersten Diktieren fragt macOS nach dem **Mikrofon** – erlauben. Damit Speecher den Text
selbst einfügen kann, braucht es die Freigabe unter **Datenschutz & Sicherheit → Bedienungshilfen**
(Speecher öffnet die Seite beim ersten Mal von selbst). Ohne diese Freigabe landet der Text in der
Zwischenablage und lässt sich mit Cmd+V einfügen.

Vorgabe für die Tastenkombination unter macOS: **Ctrl + Option + D**.
Speecher erscheint oben in der Menüleiste, nicht im Dock.
Macs mit Intel-Prozessor werden zurzeit nicht unterstützt.

### Linux

| Datei | Wofür |
|---|---|
| `speecher_…_amd64.deb` | Linux Mint, Ubuntu, Debian: `sudo apt install ./speecher_…_amd64.deb` |
| `Speecher-…-x86_64.AppImage` | Ohne Installation: ausführbar machen und starten |

Gebaut und getestet für **Linux Mint mit Cinnamon (X11)**. Was unter Linux gebraucht wird:
Python 3 mit GTK 3 (PyGObject), PulseAudio oder PipeWire (`parec`), `xdotool`.
Das `.deb` installiert diese Pakete mit.

Die Tastenkombination trägt Speecher unter **Cinnamon** selbst ein. Auf anderen
Oberflächen (GNOME, KDE, Xfce …) die Kombination bitte in den Systemeinstellungen
selbst anlegen, mit dem Befehl:

```
speecher --umschalten
```

(beim AppImage: Pfad zur AppImage-Datei, dahinter `--umschalten`)

Das automatische Einfügen nutzt `xdotool` und ist für X11 gebaut. Unter Wayland ist es
nicht getestet.

## So funktioniert's

1. Speecher starten. Beim ersten Start öffnen sich die Einstellungen:
   dort ein **Sprachmodell herunterladen** (Empfehlung zum Start: *Small*).
2. In ein Textfeld klicken.
3. **Tastenkombination drücken** und sprechen. Die Pille zeigt die Welle und die Zeit.
4. **Nochmal drücken.** Der Text wird erkannt und eingefügt.

Die Pille lässt sich mit der Maus verschieben und mit dem Kreuz schließen.
Ein Klick auf das Symbol in der Taskleiste zeigt sie wieder an, ein Rechtsklick
öffnet das Menü (Aufnahme, Einstellungen, Verlauf, Beenden).

### Sprachmodelle

| Modell | Größe | Wofür |
|---|---|---|
| Base | 148 MB | ältere PCs, kurze Notizen |
| Small | 488 MB | Alltag – guter Mittelweg |
| Large v3 Turbo (komprimiert) | 574 MB | fast so genau wie Large, wenig Speicher |
| Medium | 1,5 GB | längere Texte, Fachbegriffe |
| Large v3 Turbo | 1,6 GB | möglichst genaue Erkennung |

Die Modelle werden von [huggingface.co/ggerganov/whisper.cpp](https://huggingface.co/ggerganov/whisper.cpp)
geladen und per Prüfsumme kontrolliert. Mit „Tempo messen“ siehst du, wie schnell
ein Modell auf deinem Rechner ist.

### Wo liegen die Daten?

| | Linux | Windows |
|---|---|---|
| Einstellungen | `~/.config/speecher/` | `%APPDATA%\Speecher\` |
| Modelle, Verlauf | `~/.local/share/speecher/` | `%LOCALAPPDATA%\Speecher\` |

Unter macOS liegt alles in `~/Library/Application Support/Speecher/`.

Beim Deinstallieren bleiben Modelle und Verlauf erhalten. Wer sie nicht mehr braucht,
löscht den Ordner von Hand.

## Selbst bauen

Die fertigen Pakete baut GitHub Actions (`.github/workflows/build.yml`) bei jeder
Änderung. Dabei läuft auf Linux, Windows und macOS ein Selbsttest
(`speecher --selbsttest <ordner>`): Pille und Einstellungen öffnen, Symbol setzen,
Spracherkennung mit einer Testaufnahme, Download über HTTPS, unter Windows zusätzlich
Tastenkombination und Einfügen.

**Linux:**

```bash
packaging/linux/build-whisper.sh /tmp/whisper-bin   # whisper.cpp übertragbar bauen
packaging/linux/build.sh /tmp/whisper-bin           # AppImage und .deb nach dist/
```

**Windows** (MSYS2 UCRT64, Pakete siehe Workflow):

```bash
pyinstaller packaging/windows/speecher.spec
```

Danach whisper.cpp (`whisper-cli.exe` und DLLs) nach `dist/Speecher/_internal/whisper/`
legen. Den Installer baut Inno Setup aus `packaging/windows/speecher.iss`.

**macOS** (Homebrew: `gtk+3 pygobject3 librsvg adwaita-icon-theme`, dazu PyInstaller und sounddevice):

```bash
packaging/macos/build-whisper.sh /tmp/whisper-bin
packaging/macos/build.sh /tmp/whisper-bin/whisper-cli python3   # App und DMG nach dist/
```

Direkt aus dem Quellcode starten (Linux): `python3 speecher.py`

## Lizenz

Speecher steht unter der [MIT-Lizenz](LICENSE). Fremde Bestandteile und ihre Lizenzen:
[THIRD_PARTY.md](THIRD_PARTY.md).

---

## English

**Speecher** is a small, free and open-source dictation tool for **Linux**, **Windows** and **macOS**.
Press a hotkey, speak, press it again – the text is typed where your cursor is.
Speech recognition runs locally with [whisper.cpp](https://github.com/ggml-org/whisper.cpp)
(OpenAI Whisper models); nothing is sent to the cloud.

- Download: [Releases](https://github.com/noosmedia/Speecher/releases/latest) –
  Windows installer or portable ZIP, macOS DMG (Apple silicon), Linux `.deb` or AppImage.
- macOS: the app is not notarized – allow it once under System Settings → Privacy & Security
  (“Open Anyway”), and grant Accessibility so it can paste.
- First start: download a model in the settings (start with *Small*).
- Default hotkey: Windows `Ctrl + Alt + Space`, macOS `Ctrl + Option + D`, Linux `Super + Shift + D` (changeable).
- On Linux the hotkey is registered automatically on Cinnamon only; on other desktops,
  bind `speecher --umschalten` yourself. Auto-paste is built for X11 (not tested on Wayland).
- The user interface is in German.
- License: MIT. Third-party licenses: [THIRD_PARTY.md](THIRD_PARTY.md).
