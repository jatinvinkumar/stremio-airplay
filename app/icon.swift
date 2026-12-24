// Draws the app icon. Only needed to change it:
//   cd app && swift icon.swift && iconutil -c icns AppIcon.iconset && rm -r AppIcon.iconset
import AppKit

func draw(_ px: Int) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8, samplesPerPixel: 4,
                               hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let t = NSAffineTransform()
    t.scale(by: CGFloat(px) / 1024)
    t.concat()
    let lamp = NSColor(red: 0.97, green: 0.835, blue: 0.545, alpha: 1)

    let tile = NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185)
    NSColor(red: 0.11, green: 0.095, blue: 0.08, alpha: 1).setFill()
    tile.fill()
    tile.addClip()
    NSGradient(colors: [lamp.withAlphaComponent(0.42), lamp.withAlphaComponent(0)])!
        .draw(in: NSBezierPath(ovalIn: NSRect(x: 150, y: 60, width: 724, height: 520)), relativeCenterPosition: .zero)
    lamp.setFill()
    NSBezierPath(roundedRect: NSRect(x: 232, y: 420, width: 560, height: 330), xRadius: 34, yRadius: 34).fill()

    let arrow = NSBezierPath()
    arrow.move(to: NSPoint(x: 512, y: 396))
    arrow.line(to: NSPoint(x: 352, y: 236))
    arrow.line(to: NSPoint(x: 672, y: 236))
    arrow.close()
    NSColor(red: 0.957, green: 0.93, blue: 0.88, alpha: 1).setFill()
    arrow.fill()
    return rep.representation(using: .png, properties: [:])!
}

try FileManager.default.createDirectory(atPath: "AppIcon.iconset", withIntermediateDirectories: true)
for size in [16, 32, 128, 256, 512] {
    try draw(size).write(to: URL(fileURLWithPath: "AppIcon.iconset/icon_\(size)x\(size).png"))
    try draw(size * 2).write(to: URL(fileURLWithPath: "AppIcon.iconset/icon_\(size)x\(size)@2x.png"))
}
