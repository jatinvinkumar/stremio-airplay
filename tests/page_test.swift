// Drives the app's page in Safari's engine, in a window placed off screen.
// page_test page|captions <address of the app> <folder for pictures>
import WebKit
setvbuf(stdout,nil,_IONBF,0)
let app=NSApplication.shared; app.setActivationPolicy(.accessory)
let part=CommandLine.arguments[1], base=CommandLine.arguments[2], out=CommandLine.arguments[3]
let cfg=WKWebViewConfiguration(); cfg.mediaTypesRequiringUserActionForPlayback=[]; cfg.allowsAirPlayForMediaPlayback=true
let w=WKWebView(frame:NSRect(x:0,y:0,width:1200,height:860),configuration:cfg)
let win=NSWindow(contentRect:NSRect(x:-3000,y:-3000,width:1200,height:860),styleMask:[.borderless],backing:.buffered,defer:false); win.contentView=w; win.orderBack(nil)
@MainActor func js(_ s:String) async->String { do { return "\(try await w.callAsyncJavaScript(s,arguments:[:],in:nil,contentWorld:.page) ?? "nil")" } catch { return "JSERR \(error.localizedDescription)" } }
@MainActor func until(_ s:String,_ sec:Double) async->Bool { let e=Date().addingTimeInterval(sec); while Date()<e { if await js("return !!("+s+")")=="1" { return true }; try? await Task.sleep(nanoseconds:150_000_000) }; return false }
@MainActor func snap(_ n:String) async { if let i=try? await w.takeSnapshot(configuration:nil), let t=i.tiffRepresentation, let b=NSBitmapImageRep(data:t), let p=b.representation(using:.png,properties:[:]) { try? p.write(to:URL(fileURLWithPath:out+"/"+n+".png")) } }
@MainActor func ok(_ c:Bool,_ t:String) { print((c ? "ok   ":"FAIL ")+t) }
let F="http://127.0.0.1:8795/go/"
let st="`t=${v.currentTime.toFixed(1)} rs=${v.readyState} settled=${settled} view=${view} err=${v.error?v.error.code:0} ${v.videoWidth}x${v.videoHeight} status=${$('status').textContent}`"
@MainActor func open(_ f:String) async { _=await js("$('link').value='\(f.hasPrefix("http") ? f : F+f)';$('f').requestSubmit();return 1"); try? await Task.sleep(nanoseconds:300_000_000) }
let cs="[...v.textTracks].map(t=>t.label+':'+t.mode+':'+(t.activeCues&&t.activeCues.length?[...t.activeCues].map(c=>(c.text||'').split('\\n')[0]).join('+'):'-')).join(' | ')"

@MainActor func pageTest() async {
  w.load(URLRequest(url:URL(string:base)!)); ok(await until("view==='home'",6),"start page shows"); await snap("home-empty")
  await open("nonsense"); await open("magnet:?xt=1"); 
  _=await js("$('link').value='magnet:?xt=1';$('f').requestSubmit();return 1"); ok(await until("$('bad').textContent.includes('Copy stream link')",3),"magnet link explained: "+(await js("return $('bad').textContent")))
  await open("Gone.mkv"); ok(await until("view==='home'&&$('bad').textContent.includes('expired')",8),"dead link explained"); await snap("home-error")
  await open("Test.Irregular.2020.720p.x264.mkv"); ok(await until("settled",20),"H.264 movie ready: "+(await js("return "+st)))
  ok(await js("return $('lang').selectedOptions[0].textContent")=="English – AAC mono","dub skipped, language = "+(await js("return $('lang').selectedOptions[0].textContent"))); 
  ok(await js("return $('cast').disabled")=="0","AirPlay button enabled when ready")
  _=await js("v.muted=true;v.currentTime=20;await v.play();return 1"); ok(await until("v.currentTime>27",25),"skips and plays: "+(await js("return "+st))); await snap("watch")
  _=await js("document.querySelector('[data-s=stereo]').click();return 1"); try? await Task.sleep(nanoseconds:500_000_000); ok(await until("settled&&v.currentTime>25",20),"switching sound keeps the spot: "+(await js("return "+st+"+' '+v.currentSrc.split('/')[4]")))
  _=await js("$('lang').value='0';$('lang').onchange({target:$('lang')});return 1"); try? await Task.sleep(nanoseconds:500_000_000); ok(await until("settled&&v.currentTime>25&&v.currentSrc.includes('-0/')",20),"switching language keeps the spot: "+(await js("return v.currentSrc.split('/')[4]")))
  _=await js("v.muted=true;await v.play();return 1"); try? await Task.sleep(nanoseconds:6_000_000_000); let at=await js("return Math.floor(v.currentTime)")
  w.reload(); try? await Task.sleep(nanoseconds:1_500_000_000); ok(await until("settled&&v.currentTime>25",20),"reload resumes near \(at): "+(await js("return "+st)))
  _=await js("$('back').click();return 1"); ok(await until("view==='home'&&document.querySelectorAll('.card').length===1",6),"back to start with one card: "+(await js("return document.querySelector('.card').innerText.replace(/\\n/g,' / ')")))
  for (f,c) in [("Test.HDR.DTS.2021.1080p.x265.mkv","converted"),("Test.Mp4.2019.mp4","untouched"),("Test.Vp9.Opus.2022.webm","converted"),("Test.Old.1999.avi","converted")] {
    await open(f); let r=await until("settled",30); _=await js("v.muted=true;v.currentTime=40;await v.play();return 1"); let p=await until("v.currentTime>42",25)
    ok(r&&p,f+": "+(await js("return "+st+"+' | '+$('facts').textContent+' | '+$('hint').textContent"))); if f.contains("HDR") { await snap("watch-hdr") }
    if await js("return $('hint').textContent.includes('\(c)')") != "1" { ok(false,"hint should say \(c)") }
    _=await js("$('back').click();return 1"); _=await until("view==='home'",5) }
  try? await Task.sleep(nanoseconds:700_000_000); await snap("home-full")
}

@MainActor func captionsTest() async {
  w.load(URLRequest(url:URL(string:base)!)); ok(await until("view==='home'",6),"start page")
  for f in ["Test.Captions.2023.mkv","Test.HDR.Ass.2024.mkv","Test.Tx3g.2025.mp4"] {
    await open(f); ok(await until("settled",25),f+" ready, way="+(await js("return cur?cur.way+' caption='+cur.caption:$('bad').textContent")))
    _=await js("v.muted=true;v.currentTime=21;await v.play();return 1"); ok(await until("v.currentTime>23",20),"plays: "+(await js("return "+st)))
    ok(await until("[...v.textTracks].some(t=>t.mode==='showing'&&t.label.startsWith('English'))",5),"English on: "+(await js("return "+cs))); await snap("cap-"+f)
    if f.contains("Captions") {
      _=await js("$('cap').value='2';$('cap').onchange({target:$('cap')});return 1"); try? await Task.sleep(nanoseconds:3_000_000_000); ok(await js("return [...v.textTracks].filter(t=>t.mode==='showing').map(t=>t.label).join()")=="English SDH","switch to SDH without reloading: "+(await js("return v.currentTime.toFixed(1)+' '+"+cs))); await snap("cap-sdh")
      _=await js("$('cap').value='-1';$('cap').onchange({target:$('cap')});return 1"); try? await Task.sleep(nanoseconds:1_000_000_000); ok(await js("return [...v.textTracks].filter(t=>t.mode==='showing').length")=="0","off"); await snap("cap-off")
      _=await js("$('cap').value='1';$('cap').onchange({target:$('cap')});return 1"); try? await Task.sleep(nanoseconds:500_000_000)
      _=await js("await refused();return 1"); try? await Task.sleep(nanoseconds:800_000_000); ok(await until("settled&&cur.way==='plain'&&v.currentTime>20",15),"TV turned captions down: keeps playing at the same spot "+(await js("return "+st))); await snap("cap-beside"); _=await js("$('cap').value='1';$('cap').onchange({target:$('cap')});return 1"); try? await Task.sleep(nanoseconds:600_000_000); _=await until("settled",15); _=await js("v.muted=true;await v.play();return 1"); ok(await until("cur.way==='master'&&v.currentTime>27&&[...v.textTracks].some(t=>t.mode==='showing'&&t.activeCues.length)",12),"captions switched back on by hand: "+(await js("return v.currentTime.toFixed(1)+' '+"+cs)))
    }
    _=await js("$('back').click();return 1"); _=await until("view==='home'",5) }
}

Task { @MainActor in if part=="page" { await pageTest() } else { await captionsTest() }; exit(0) }
DispatchQueue.main.asyncAfter(deadline:.now()+150) { print("FAIL timed out"); exit(1) }
app.run()
