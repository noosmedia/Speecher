// Nur für den Selbsttest unter macOS: ein natives Fenster mit einem Textfeld.
// Schreibt laufend den Inhalt des Feldes in die Datei aus dem ersten Argument.
//   swiftc -o einfuegeziel tools/einfuegeziel.swift
import Cocoa

let ausgabe = CommandLine.arguments[1]
let app = NSApplication.shared
app.setActivationPolicy(.regular)

// Cmd+V geht unter macOS über das Menü „Bearbeiten → Einsetzen“
let hauptmenue = NSMenu()
let appEintrag = NSMenuItem()
hauptmenue.addItem(appEintrag)
appEintrag.submenu = NSMenu()
let bearbeitenEintrag = NSMenuItem()
hauptmenue.addItem(bearbeitenEintrag)
let bearbeiten = NSMenu(title: "Bearbeiten")
bearbeiten.addItem(withTitle: "Einsetzen", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
bearbeitenEintrag.submenu = bearbeiten
app.mainMenu = hauptmenue

let fenster = NSWindow(contentRect: NSRect(x: 200, y: 300, width: 420, height: 80),
                       styleMask: [.titled], backing: .buffered, defer: false)
fenster.title = "Einfügeziel"
let feld = NSTextField(frame: NSRect(x: 10, y: 25, width: 400, height: 30))
fenster.contentView!.addSubview(feld)
fenster.makeKeyAndOrderFront(nil)
fenster.makeFirstResponder(feld)
app.activate(ignoringOtherApps: true)

Timer.scheduledTimer(withTimeInterval: 0.2, repeats: true) { _ in
    try? feld.stringValue.write(toFile: ausgabe, atomically: true, encoding: .utf8)
    if !app.isActive {
        app.activate(ignoringOtherApps: true)
        fenster.makeKeyAndOrderFront(nil)
        fenster.makeFirstResponder(feld)
    }
}
Timer.scheduledTimer(withTimeInterval: 90, repeats: false) { _ in exit(0) }
app.run()
