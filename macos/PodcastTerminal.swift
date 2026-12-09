// Podcast-Terminal als Mac-App: eigenes Fenster, Menü und Dock-Symbol für den lokalen Server.
//
// Die App ist eine schlanke Hülle. Programm, Python-Umgebung und Sendungen liegen im Projektordner
// (Info.plist, Schlüssel PodcastProjektOrdner). Beim Start fährt sie den Server hoch, beim Beenden wieder herunter.
// Bauen und installieren: macos/app_bauen.sh
// Selbsttest in der fertigen App: Podcast-Terminal --selbsttest <Ordner> [--folge <ID>]

import Cocoa
import UniformTypeIdentifiers
import WebKit

// ---------- Einstellungen ----------

let info = Bundle.main.infoDictionary ?? [:]
let projektOrdner = (info["PodcastProjektOrdner"] as? String) ?? (NSHomeDirectory() + "/ai-podcast-creator-app")
let zusatzPfad = (info["PodcastZusatzPfad"] as? String) ?? ""
let logOrdner = NSHomeDirectory() + "/Library/Logs/Podcast-Terminal"
let logDatei = logOrdner + "/server.log"

func argument(_ name: String) -> String? {
    let a = CommandLine.arguments
    if let i = a.firstIndex(of: name), i + 1 < a.count { return a[i + 1] }
    return nil
}

let selbsttestOrdner = argument("--selbsttest")
let selbsttestFolge = argument("--folge")

// ---------- Kleine Helfer ----------

final class Kasten: @unchecked Sendable { var wert: Any? }

/// Holt JSON vom lokalen Server und wartet höchstens `timeout` Sekunden darauf.
func holeJSON(_ adresse: String, timeout: TimeInterval = 1.5) -> Any? {
    guard let url = URL(string: adresse) else { return nil }
    var anfrage = URLRequest(url: url)
    anfrage.timeoutInterval = timeout
    anfrage.cachePolicy = .reloadIgnoringLocalCacheData
    let fertig = DispatchSemaphore(value: 0)
    let kasten = Kasten()
    let aufgabe = URLSession.shared.dataTask(with: anfrage) { daten, antwort, _ in
        if let http = antwort as? HTTPURLResponse, http.statusCode == 200, let daten = daten {
            kasten.wert = try? JSONSerialization.jsonObject(with: daten, options: [.fragmentsAllowed])
        }
        fertig.signal()
    }
    aufgabe.resume()
    if fertig.wait(timeout: .now() + timeout + 0.5) == .timedOut { aufgabe.cancel() }
    return kasten.wert
}

func html(_ s: String) -> String {
    s.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;").replacingOccurrences(of: ">", with: "&gt;")
}

func seite(titel: String, text: String, klein: String = "") -> String {
    """
    <!doctype html><html lang="de"><head><meta charset="utf-8"><title>Podcast-Terminal</title><style>
    html,body{height:100%;margin:0;background:#0d0a06;color:#ffb52e;font:16px/1.5 ui-monospace,Menlo,monospace}
    main{box-sizing:border-box;min-height:100%;display:flex;flex-direction:column;justify-content:center;max-width:46rem;margin:0 auto;padding:3rem}
    h1{font-size:1.5rem;margin:0 0 1rem;color:#ffd27a} p{margin:0 0 1rem}
    pre{white-space:pre-wrap;word-break:break-word;font-size:.8rem;color:#c98a1c;border-top:1px solid #6b4a10;padding-top:1rem;margin:1rem 0 0}
    </style></head><body><main><h1>\(html(titel))</h1><p>\(text)</p>\(klein.isEmpty ? "" : "<pre>\(html(klein))</pre>")</main></body></html>
    """
}

func logEnde() -> String {
    guard let daten = FileManager.default.contents(atPath: logDatei), let text = String(data: daten, encoding: .utf8) else { return "" }
    return text.split(separator: "\n").suffix(12).joined(separator: "\n")
}

// ---------- Der lokale Server ----------

final class Server: @unchecked Sendable {
    private var prozess: Process?
    var port = 0
    var beendetSich = false
    var beiAbsturz: (() -> Void)?

    /// Wahr, wenn die App den Server selbst gestartet hat. Nur dann fährt sie ihn beim Beenden herunter.
    var gehoertUns: Bool { prozess?.isRunning ?? false }

    /// Port einer laufenden Instanz, wenn sie wirklich antwortet (die Datei allein kann veraltet sein).
    func laufenderPort() -> Int? {
        guard let daten = FileManager.default.contents(atPath: projektOrdner + "/library/.server.json"),
              let eintrag = (try? JSONSerialization.jsonObject(with: daten)) as? [String: Any],
              let p = eintrag["port"] as? Int,
              let status = holeJSON("http://127.0.0.1:\(p)/api/status") as? [String: Any],
              status["version"] != nil
        else { return nil }
        return p
    }

    func starte() throws {
        let fm = FileManager.default
        let python = projektOrdner + "/.venv/bin/python"
        guard fm.isExecutableFile(atPath: python) else {
            throw NSError(domain: "PodcastTerminal", code: 1, userInfo: [NSLocalizedDescriptionKey: "Im Projektordner \(projektOrdner) fehlt die Python-Umgebung (.venv)."])
        }
        try? fm.createDirectory(atPath: logOrdner, withIntermediateDirectories: true)
        fm.createFile(atPath: logDatei, contents: nil)
        let log = FileHandle(forWritingAtPath: logDatei)

        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-m", "podcreator", "--no-browser", "--mit-app"]
        p.currentDirectoryURL = URL(fileURLWithPath: projektOrdner)
        // Eine per Doppelklick gestartete App kennt nur die Systempfade. ffmpeg und die claude-CLI liegen woanders.
        var umgebung = ProcessInfo.processInfo.environment
        let heim = NSHomeDirectory()
        let pfade = [zusatzPfad, heim + "/.local/bin", "/opt/homebrew/bin", "/usr/local/bin", umgebung["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"]
        umgebung["PATH"] = pfade.filter { !$0.isEmpty }.joined(separator: ":")
        umgebung["PYTHONUNBUFFERED"] = "1"
        p.environment = umgebung
        if let log = log {
            p.standardOutput = log
            p.standardError = log
        }
        p.terminationHandler = { [weak self] _ in
            guard let self = self, !self.beendetSich, self.port != 0 else { return }
            DispatchQueue.main.async { self.beiAbsturz?() }
        }
        try p.run()
        prozess = p
    }

    /// Wartet, bis der Server antwortet. Gibt den Port zurück oder nil, wenn er nicht hochkommt.
    func warteBisBereit(sekunden: Double) -> Int? {
        let ende = Date().addingTimeInterval(sekunden)
        while Date() < ende {
            if let p = laufenderPort() { return p }
            if let pr = prozess, !pr.isRunning { return laufenderPort() }
            Thread.sleep(forTimeInterval: 0.25)
        }
        return nil
    }

    func auftragLaeuft() -> Bool {
        guard port > 0, let auftrag = holeJSON("http://127.0.0.1:\(port)/api/jobs/active", timeout: 1.0) as? [String: Any] else { return false }
        return ["wartet", "laeuft"].contains((auftrag["status"] as? String) ?? "")
    }

    func stoppe() {
        beendetSich = true
        guard let p = prozess, p.isRunning else { return }
        p.terminate()  // SIGTERM: der Server fährt geordnet herunter
        let ende = Date().addingTimeInterval(5)
        while p.isRunning && Date() < ende { Thread.sleep(forTimeInterval: 0.1) }
        if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        prozess = nil
    }
}

// ---------- Fenster und Ablauf ----------

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate {
    var fenster: NSWindow!
    var web: WKWebView!
    let server = Server()
    var signalQuelle: DispatchSourceSignal?
    var beendenBestaetigt = false
    var selbsttestGestartet = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        baueMenue()
        baueFenster()
        // "Beenden" von außen (kill, Abmelden) soll denselben geordneten Weg gehen wie Cmd+Q.
        signal(SIGTERM, SIG_IGN)
        let quelle = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        quelle.setEventHandler { NSApp.terminate(nil) }
        quelle.resume()
        signalQuelle = quelle
        server.beiAbsturz = { [weak self] in
            self?.zeige(seite(titel: "Der Server hat sich beendet.", text: "Mit <b>Darstellung → Neu laden</b> (⌘R) startet er wieder.", klein: logEnde()))
        }
        fahreHoch()
        if let ordner = selbsttestOrdner {
            DispatchQueue.main.asyncAfter(deadline: .now() + 90) { self.schreibeBericht(ordner, ["fehler": "Zeitüberschreitung nach 90 Sekunden"]); exit(2) }
        }
    }

    func fahreHoch() {
        zeige(seite(titel: "Podcast-Terminal startet …", text: "Der Server fährt hoch. Das dauert ein paar Sekunden."))
        let server = self.server
        server.beendetSich = false
        DispatchQueue.global(qos: .userInitiated).async {
            var port = server.laufenderPort()
            var fehler = ""
            if port == nil {
                do {
                    try server.starte()
                    port = server.warteBisBereit(sekunden: 45)
                    if port == nil { fehler = "Der Server hat nach 45 Sekunden nicht geantwortet." }
                } catch {
                    fehler = error.localizedDescription
                }
            }
            DispatchQueue.main.async {
                if let port = port {
                    server.port = port
                    var adresse = "http://127.0.0.1:\(port)/"
                    if selbsttestOrdner != nil, let folge = selbsttestFolge { adresse += "#player=\(folge)" }
                    self.web.load(URLRequest(url: URL(string: adresse)!))
                } else {
                    self.zeige(seite(titel: "Podcast-Terminal kann nicht starten.", text: html(fehler) + "<br><br>Die App erwartet das Projekt in <b>\(html(projektOrdner))</b>. Liegt es woanders, die App mit <b>macos/app_bauen.sh</b> neu bauen.", klein: logEnde()))
                    if let ordner = selbsttestOrdner { self.schreibeBericht(ordner, ["fehler": fehler, "log": logEnde()]); exit(2) }
                }
            }
        }
    }

    func zeige(_ inhalt: String) { web.loadHTMLString(inhalt, baseURL: nil) }

    func baueFenster() {
        let konfiguration = WKWebViewConfiguration()
        konfiguration.mediaTypesRequiringUserActionForPlayback = []
        web = WKWebView(frame: .zero, configuration: konfiguration)
        web.navigationDelegate = self
        web.uiDelegate = self
        web.setValue(false, forKey: "drawsBackground")  // kein weißes Aufblitzen vor dem ersten Bild
        let zoom = UserDefaults.standard.double(forKey: "zoom")
        web.pageZoom = zoom > 0 ? zoom : 1.0

        fenster = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 900), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        fenster.title = "Podcast-Terminal"
        fenster.minSize = NSSize(width: 980, height: 660)
        fenster.backgroundColor = NSColor(calibratedRed: 0.05, green: 0.04, blue: 0.025, alpha: 1)
        fenster.isReleasedWhenClosed = false
        fenster.delegate = self
        fenster.contentView = web
        fenster.center()
        fenster.setFrameAutosaveName("Hauptfenster")
        if selbsttestOrdner == nil {
            fenster.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
        } else {
            fenster.orderFrontRegardless()  // sichtbar, damit der Selbsttest ein Bild bekommt
        }
    }

    func baueMenue() {
        let leiste = NSMenu()
        func menue(_ titel: String) -> NSMenu {
            let eintrag = NSMenuItem()
            leiste.addItem(eintrag)
            let m = NSMenu(title: titel)
            eintrag.submenu = m
            return m
        }
        let app = menue("Podcast-Terminal")
        app.addItem(withTitle: "Über Podcast-Terminal", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Podcast-Terminal ausblenden", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        app.addItem(withTitle: "Andere ausblenden", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h").keyEquivalentModifierMask = [.command, .option]
        app.addItem(withTitle: "Alle einblenden", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        app.addItem(.separator())
        app.addItem(withTitle: "Podcast-Terminal beenden", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        // Ohne dieses Menü funktionieren Kopieren und Einsetzen in den Textfeldern nicht.
        let bearbeiten = menue("Bearbeiten")
        bearbeiten.addItem(withTitle: "Widerrufen", action: Selector(("undo:")), keyEquivalent: "z")
        bearbeiten.addItem(withTitle: "Wiederholen", action: Selector(("redo:")), keyEquivalent: "z").keyEquivalentModifierMask = [.command, .shift]
        bearbeiten.addItem(.separator())
        bearbeiten.addItem(withTitle: "Ausschneiden", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        bearbeiten.addItem(withTitle: "Kopieren", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        bearbeiten.addItem(withTitle: "Einsetzen", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        bearbeiten.addItem(withTitle: "Alles auswählen", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        let darstellung = menue("Darstellung")
        darstellung.addItem(withTitle: "Neu laden", action: #selector(neuLaden(_:)), keyEquivalent: "r").target = self
        darstellung.addItem(.separator())
        darstellung.addItem(withTitle: "Größer", action: #selector(groesser(_:)), keyEquivalent: "+").target = self
        darstellung.addItem(withTitle: "Kleiner", action: #selector(kleiner(_:)), keyEquivalent: "-").target = self
        darstellung.addItem(withTitle: "Originalgröße", action: #selector(originalgroesse(_:)), keyEquivalent: "0").target = self

        let fensterMenue = menue("Fenster")
        fensterMenue.addItem(withTitle: "Im Dock ablegen", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        fensterMenue.addItem(withTitle: "Zoomen", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        NSApp.mainMenu = leiste
        NSApp.windowsMenu = fensterMenue
    }

    @objc func neuLaden(_ sender: Any?) {
        if server.laufenderPort() != nil, web.url?.host == "127.0.0.1" { web.reload() } else { fahreHoch() }
    }

    func setzeZoom(_ wert: Double) {
        web.pageZoom = min(1.6, max(0.7, wert))
        UserDefaults.standard.set(Double(web.pageZoom), forKey: "zoom")
    }

    @objc func groesser(_ sender: Any?) { setzeZoom(Double(web.pageZoom) + 0.1) }
    @objc func kleiner(_ sender: Any?) { setzeZoom(Double(web.pageZoom) - 0.1) }
    @objc func originalgroesse(_ sender: Any?) { setzeZoom(1.0) }

    // ---------- Beenden ----------

    /// Fragt nach, wenn gerade eine Sendung gerechnet wird: Mit der App endet auch der Server und damit der Auftrag.
    func darfBeenden() -> Bool {
        if beendenBestaetigt || selbsttestOrdner != nil || !server.gehoertUns || !server.auftragLaeuft() { return true }
        let frage = NSAlert()
        frage.alertStyle = .warning
        frage.messageText = "Gerade wird eine Sendung berechnet."
        frage.informativeText = "Wenn du die App jetzt beendest, bricht der laufende Auftrag ab."
        frage.addButton(withTitle: "Weiterrechnen lassen")
        frage.addButton(withTitle: "Trotzdem beenden")
        beendenBestaetigt = frage.runModal() == .alertSecondButtonReturn
        return beendenBestaetigt
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { darfBeenden() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply { darfBeenden() ? .terminateNow : .terminateCancel }
    func applicationWillTerminate(_ notification: Notification) { server.stoppe() }

    // ---------- Was die Seite darf ----------

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction) async -> WKNavigationActionPolicy {
        guard let url = navigationAction.request.url else { return .cancel }
        let schema = url.scheme ?? ""
        if ["about", "data", "blob"].contains(schema) { return .allow }
        if schema == "http", url.host == "127.0.0.1" || url.host == "localhost" { return .allow }
        if ["http", "https", "mailto"].contains(schema) { NSWorkspace.shared.open(url) }  // fremde Adressen gehören in den Browser
        return .cancel
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, ["http", "https"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        return nil
    }

    /// Der Datei-Dialog für "Kontexte laden". Ohne diese Methode öffnet ein Mac-Fenster keinen Dialog.
    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo) async -> [URL]? {
        let dialog = NSOpenPanel()
        dialog.allowsMultipleSelection = parameters.allowsMultipleSelection
        dialog.canChooseDirectories = false
        dialog.canChooseFiles = true
        dialog.allowedContentTypes = [.text, .pdf]
        dialog.prompt = "Laden"
        let antwort = await dialog.beginSheetModal(for: fenster)
        return antwort == .OK ? dialog.urls : nil
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        guard (error as NSError).code != NSURLErrorCancelled else { return }
        zeige(seite(titel: "Die Oberfläche lässt sich nicht laden.", text: html(error.localizedDescription) + "<br><br>Mit <b>Darstellung → Neu laden</b> (⌘R) noch einmal versuchen.", klein: logEnde()))
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard let ordner = selbsttestOrdner, !selbsttestGestartet, webView.url?.host == "127.0.0.1" else { return }
        selbsttestGestartet = true
        Task { @MainActor in await self.selbsttest(ordner) }
    }

    // ---------- Selbsttest: prüft in der echten App, ob die Oberfläche lädt und der Player spielt ----------

    func schreibeBericht(_ ordner: String, _ bericht: [String: Any]) {
        try? FileManager.default.createDirectory(atPath: ordner, withIntermediateDirectories: true)
        if let daten = try? JSONSerialization.data(withJSONObject: bericht, options: [.prettyPrinted, .sortedKeys]) {
            FileManager.default.createFile(atPath: ordner + "/selbsttest.json", contents: daten)
        }
    }

    /// Bild des Fensterinhalts für den Selbsttest. Gibt eine Fehlermeldung zurück, wenn es nicht klappt.
    func speichereBild(_ ordner: String, _ name: String) async -> String? {
        let einstellung = WKSnapshotConfiguration()
        einstellung.afterScreenUpdates = true
        do {
            let bild = try await web.takeSnapshot(configuration: einstellung)
            guard let tiff = bild.tiffRepresentation, let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) else { return "Bild ließ sich nicht umwandeln" }
            try? FileManager.default.createDirectory(atPath: ordner, withIntermediateDirectories: true)
            FileManager.default.createFile(atPath: ordner + "/" + name, contents: png)
            return nil
        } catch {
            return "\(error)"
        }
    }

    @MainActor
    func selbsttest(_ ordner: String) async {
        var bericht: [String: Any] = ["server_von_app_gestartet": server.gehoertUns, "port": server.port, "projekt": projektOrdner]
        // Findet WebKit die beiden Methoden nicht, öffnet sich kein Datei-Dialog und fremde Links landen im Fenster statt im Browser.
        bericht["datei_dialog_angebunden"] = responds(to: NSSelectorFromString("webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:"))
        bericht["seitenregeln_angebunden"] = responds(to: NSSelectorFromString("webView:decidePolicyForNavigationAction:decisionHandler:"))
        // Teil 1: Seite, Schrift, Status, dann START im Player drücken (stumm) und kurz laufen lassen
        let teil1 = """
        const warte = (ms) => new Promise((r) => setTimeout(r, ms));
        await warte(5000);
        const out = { titel: document.title };
        out.tasten = [...document.querySelectorAll('.taste span')].map((t) => t.textContent.trim());
        out.schrift_geladen = document.fonts.check('16px VT323');
        out.lampenzeile = (document.querySelector('#lampen') || {}).textContent || '';
        const st = await (await fetch('/api/status')).json();
        out.status = { version: st.version, ffmpeg: st.ffmpeg, llm: st.llm, tts: st.tts };
        out.sendungen_im_archiv = (await (await fetch('/api/podcasts')).json()).length;
        const start = document.querySelector('#b-start');
        out.player_offen = !!start;
        if (start) {
          out.sendung = (document.querySelector('.kopf h2') || {}).textContent || '';
          const a = document.querySelector('#audio');
          a.muted = true;
          start.click();
          await warte(3000);
          out.nach_start = { spielt: !a.paused, zeit_s: a.currentTime, dauer_s: a.duration, zaehler_laeuft: document.querySelector('#zaehler').classList.contains('laeuft'), anzeige: document.querySelector('#zaehler').textContent.trim() };
        }
        return JSON.stringify(out);
        """
        let teil2 = """
        const warte = (ms) => new Promise((r) => setTimeout(r, ms));
        const a = document.querySelector('#audio');
        const out = {};
        if (!document.querySelector('#b-start')) return JSON.stringify(out);
        document.querySelector('#b-pause').click();
        await warte(500);
        out.nach_pause = { spielt: !a.paused, zeit_s: a.currentTime };
        document.querySelector('#b-stop').click();
        await warte(500);
        out.nach_stop = { spielt: !a.paused, zeit_s: a.currentTime };
        a.muted = false;
        return JSON.stringify(out);
        """
        for (name, skript) in [("teil1", teil1), ("teil2", teil2)] {
            do {
                let roh = try await web.callAsyncJavaScript(skript, arguments: [:], in: nil, contentWorld: .page)
                if let text = roh as? String, let daten = text.data(using: .utf8), let obj = try? JSONSerialization.jsonObject(with: daten) as? [String: Any] {
                    bericht.merge(obj) { _, neu in neu }
                }
            } catch {
                bericht["fehler_" + name] = "\(error)"
            }
            if name == "teil1", let fehler = await speichereBild(ordner, "fenster.png") { bericht["fehler_bild"] = fehler }
        }
        schreibeBericht(ordner, bericht)
        NSApp.terminate(nil)
    }
}

// ---------- Start ----------

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
