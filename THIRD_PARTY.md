# Fremde Bestandteile / Third-party components

Speecher selbst steht unter der MIT-Lizenz (siehe `LICENSE`).
Die fertigen Pakete enthalten außerdem folgende fremde Bestandteile:

| Bestandteil | Wo | Lizenz | Quelle |
|---|---|---|---|
| whisper.cpp und ggml (`whisper-cli`, Bibliotheken) | Linux und Windows | MIT | https://github.com/ggml-org/whisper.cpp |
| `jfk.wav` (Testaufnahme, 11 s aus der Antrittsrede von John F. Kennedy, 1961) | Linux und Windows | aus dem whisper.cpp-Repository (MIT) | https://github.com/ggml-org/whisper.cpp/tree/master/samples |
| Mikrofon-Symbol (Pfad aus dem Adwaita-Symbolthema) | Linux und Windows | CC BY-SA 3.0 / LGPL-3.0 | https://gitlab.gnome.org/GNOME/adwaita-icon-theme |
| Python | Windows, macOS | PSF License | https://www.python.org |
| GTK 3, GLib, GdkPixbuf, Pango, cairo, librsvg, PyGObject, pycairo | Windows, macOS | LGPL-2.1 oder neuer (cairo/pycairo: LGPL-2.1 oder MPL-1.1) | Windows: MSYS2 UCRT64 (https://packages.msys2.org), macOS: Homebrew (https://brew.sh) |
| Adwaita-Symbolthema | Windows, macOS | CC BY-SA 3.0 / LGPL-3.0 | https://gitlab.gnome.org/GNOME/adwaita-icon-theme |
| certifi | Windows, macOS | MPL-2.0 | https://github.com/certifi/python-certifi |
| PyInstaller (Startprogramm) | Windows, macOS | GPL-2.0 mit Ausnahme für gebaute Programme | https://pyinstaller.org |
| sounddevice und PortAudio (Mikrofon) | macOS | MIT | https://github.com/spatialaudio/python-sounddevice, https://www.portaudio.com |
| SDL2 (liegt der whisper.cpp-Version für Windows bei) | Windows | zlib | https://www.libsdl.org |
| Microsoft Visual C++ Laufzeit (`msvcp140.dll`, `vcruntime140*.dll`) | Windows | Microsoft-Lizenzbedingungen für weitergebbare Dateien | https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files |

Die LGPL-Bibliotheken liegen in der Windows- und macOS-Version als einzelne
Bibliotheksdateien vor und können ausgetauscht werden. Ihr Quellcode ist über die
oben genannten Projektseiten, MSYS2 und Homebrew erhältlich.

**Sprachmodelle** sind nicht in den Paketen enthalten. Sie werden in den
Einstellungen auf Wunsch von https://huggingface.co/ggerganov/whisper.cpp
geladen. Die Whisper-Modelle stammen von OpenAI und stehen unter der MIT-Lizenz
(https://github.com/openai/whisper).
