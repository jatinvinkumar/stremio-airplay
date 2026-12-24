import WebKit
// SA_PORT lets a test copy run beside the real one.
let port = Int(ProcessInfo.processInfo.environment["SA_PORT"] ?? "") ?? 8788
let page = URL(string: "http://localhost:\(port)/")!
let home = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/Stremio AirPlay")

final class Delegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    var window: NSWindow!, web: WKWebView!, server: Process?, busy: NSObjectProtocol?, failures = 0

    func applicationDidFinishLaunching(_ n: Notification) {
        busy = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Playing to the TV")
        let c = WKWebViewConfiguration()
        c.allowsAirPlayForMediaPlayback = true
        c.mediaTypesRequiringUserActionForPlayback = []
        c.preferences.isElementFullscreenEnabled = true
        c.userContentController.addScriptMessageHandler(self, contentWorld: .page, name: "paste")
        web = WKWebView(frame: .zero, configuration: c)
        web.navigationDelegate = self
        web.underPageBackgroundColor = NSColor(red: 0.063, green: 0.055, blue: 0.047, alpha: 1)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1160, height: 880), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Stremio AirPlay"
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = web.underPageBackgroundColor
        window.contentView = web
        window.minSize = NSSize(width: 520, height: 520)
        window.center()
        window.setFrameAutosaveName("main")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        start()
    }

    /// Starts the helper unless it is already running, then shows the page.
    func start() {
        ask("api/state") { up in
            if !up && self.server?.isRunning != true {
                try? FileManager.default.createDirectory(at: home, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
                let log = home.appendingPathComponent("log.txt")
                FileManager.default.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions: 0o600])
                let p = Process()
                p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
                p.arguments = [Bundle.main.resourceURL!.appendingPathComponent("server.py").path]
                p.standardInput = FileHandle.nullDevice
                p.standardOutput = FileHandle.nullDevice
                p.standardError = try? FileHandle(forWritingTo: log)
                try? p.run()
                self.server = p
            }
            self.show()
        }
    }

    func show() {
        ask("api/state") { up in
            if up { self.web.load(URLRequest(url: page)); return }
            self.failures += 1
            if self.failures > 60 {
                let a = NSAlert()
                a.messageText = "Stremio AirPlay couldn’t start"
                a.informativeText = "Its helper didn’t answer. Quit and open the app again."
                a.runModal()
                return
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.show() }
        }
    }

    func ask(_ path: String, then: @escaping (Bool) -> Void) {
        var r = URLRequest(url: page.appendingPathComponent(path))
        r.timeoutInterval = 2
        URLSession.shared.dataTask(with: r) { _, x, _ in DispatchQueue.main.async { then((x as? HTTPURLResponse)?.statusCode == 200) } }.resume()
    }

    func userContentController(_ c: WKUserContentController, didReceive m: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
        replyHandler(m.frameInfo.securityOrigin.host == "localhost" ? NSPasteboard.general.string(forType: .string) ?? "" : "", nil)
    }

    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(a.request.url?.host == "localhost" && a.request.url?.port == port ? .allow : .cancel)
    }

    @objc func reload() { web.load(URLRequest(url: page)) }
    func applicationShouldTerminateAfterLastWindowClosed(_ a: NSApplication) -> Bool { true }

    func applicationWillTerminate(_ n: Notification) {
        var r = URLRequest(url: page.appendingPathComponent("api/quit"))
        r.httpMethod = "POST"
        r.timeoutInterval = 2
        r.setValue("1", forHTTPHeaderField: "X-Stremio-AirPlay")
        let s = DispatchSemaphore(value: 0)
        URLSession.shared.dataTask(with: r) { _, _, _ in s.signal() }.resume()
        _ = s.wait(timeout: .now() + 2)
        if server?.isRunning == true { server?.terminate() }
    }
}

let app = NSApplication.shared, delegate = Delegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
let bar = NSMenu()
func menu(_ title: String, _ items: [(String, Selector?, String)]) {
    let top = NSMenuItem(), m = NSMenu(title: title)
    for (t, a, k) in items { m.addItem(t == "-" ? .separator() : NSMenuItem(title: t, action: a, keyEquivalent: k)) }
    top.submenu = m
    bar.addItem(top)
}
menu("Stremio AirPlay", [("Hide Stremio AirPlay", #selector(NSApplication.hide(_:)), "h"), ("-", nil, ""), ("Quit Stremio AirPlay", #selector(NSApplication.terminate(_:)), "q")])
menu("Edit", [("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
menu("View", [("Reload", #selector(Delegate.reload), "r"), ("Enter Full Screen", #selector(NSWindow.toggleFullScreen(_:)), "f")])
menu("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m"), ("Close", #selector(NSWindow.performClose(_:)), "w")])
app.mainMenu = bar
app.run()
