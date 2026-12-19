import AppKit
import QuartzCore

final class PanelView: NSView {
    var input: SIMD2<Double>?
    var touchedAt = -Double.infinity
    var fixed: Intent?
    var forceReduced = false
    var automated = false

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        for area in trackingAreas { removeTrackingArea(area) }
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.inVisibleRect, .activeAlways,
            .mouseEnteredAndExited, .mouseMoved], owner: self))
    }

    override func mouseMoved(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        input = Signal.pointer(p.x / bounds.midX - 1, 1 - p.y / bounds.midY)
    }
    override func mouseEntered(with event: NSEvent) { mouseMoved(with: event) }
    override func mouseExited(with event: NSEvent) { input = nil }
    override func mouseDown(with event: NSEvent) {
        if !automated { touchedAt = CACurrentMediaTime() }
    }
    override func rightMouseDown(with event: NSEvent) {
        if automated { return }
        let menu = NSMenu()
        for (i, title) in (["自动循环"] + Intent.allCases.map(\.rawValue) + ["减少动态", "退出"]).enumerated() {
            let item = menu.addItem(withTitle: title, action: #selector(choose(_:)), keyEquivalent: "")
            item.tag = i
            item.target = self
            if (i == 0 && fixed == nil) || title == fixed?.rawValue || (title == "减少动态" && forceReduced) {
                item.state = .on
            }
        }
        NSMenu.popUpContextMenu(menu, with: event, for: self)
    }
    @objc private func choose(_ item: NSMenuItem) {
        switch item.tag {
        case 0: fixed = nil
        case 1...6: fixed = Intent.allCases[item.tag - 1]
        case 7: forceReduced.toggle()
        default: NSApp.terminate(nil)
        }
    }
}

final class Host {
    let panel: NSPanel
    let view: PanelView
    let surface = CAMetalLayer()
    let renderer: Renderer
    var driver = Driver()
    var timer: Timer?
    var started = 0.0
    var count = 0
    var states = Set<String>()
    var maxGap = 0.0
    var previous = 0.0
    var lastCommand: MTLCommandBuffer?
    var lastPose: Pose?
    var reducedFrames = 0
    let duration: Double?

    init(_ gpu: Renderer, duration: Double?, fixed: Intent?, reduce: Bool) throws {
        renderer = gpu
        self.duration = duration
        guard let frame = NSScreen.main?.visibleFrame else { throw Failure("no display") }
        let rect = NSRect(x: frame.maxX - 316, y: frame.minY + 16, width: 300, height: 400)
        panel = NSPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel],
                        backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.level = .floating
        panel.hasShadow = false
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.acceptsMouseMovedEvents = true
        panel.ignoresMouseEvents = duration != nil
        view = PanelView(frame: NSRect(origin: .zero, size: rect.size))
        view.fixed = fixed
        view.forceReduced = reduce
        view.automated = duration != nil
        surface.device = gpu.device
        surface.pixelFormat = Renderer.format
        surface.colorspace = CGColorSpace(name: CGColorSpace.sRGB)
        surface.isOpaque = false
        surface.contentsScale = panel.backingScaleFactor
        surface.drawableSize = CGSize(width: rect.width * surface.contentsScale,
                                      height: rect.height * surface.contentsScale)
        view.layer = surface
        view.wantsLayer = true
        panel.contentView = view
    }

    func start() {
        panel.orderFrontRegardless()
        started = CACurrentMediaTime()
        previous = started
        let clock = Timer(timeInterval: 1.0/30, repeats: true) { [weak self] _ in
            do { try self?.tick() }
            catch {
                FileHandle.standardError.write(Data("preview: \(error)\n".utf8))
                exit(1)
            }
        }
        timer = clock
        RunLoop.main.add(clock, forMode: .common)
    }

    func tick() throws {
        let now = CACurrentMediaTime(), t = now - started
        maxGap = max(maxGap, now - previous)
        previous = now
        if let end = duration, t >= end {
            lastCommand?.waitUntilCompleted()
            try require(lastCommand?.status == .completed && count > 0, "no completed drawable")
            try require(panel.isVisible && panel.level == .floating && !panel.styleMask.contains(.titled)
                && !panel.isOpaque && !surface.isOpaque && panel.backgroundColor.alphaComponent == 0,
                "invalid panel")
            timer?.invalidate()
            panel.orderOut(nil)
            try require(timer?.isValid == false && !panel.isVisible, "cleanup")
            let result: [String: Any] = ["elapsed": t, "frames": count, "maxGap": maxGap,
                "states": states.sorted(), "reducedFrames": reducedFrames, "device": renderer.device.name,
                "transparentFloatingPanel": true, "timerStopped": true, "windowClosed": true]
            let json = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
            print(String(decoding: json, as: UTF8.self))
            fflush(stdout)
            NSApp.terminate(nil)
            return
        }
        let state = now - view.touchedAt < 0.85 ? Intent.touch : view.fixed ?? .demo(t)
        let gaze = view.automated ? Signal.demo(t).gaze : view.input
        let reduce = view.forceReduced || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let pose = driver.step(t, Signal(state: state, gaze: gaze), reduce: reduce)
        if reduce && pose == lastPose { return }
        guard let drawable = surface.nextDrawable() else { return }
        let command = try renderer.encode(pose, into: drawable.texture)
        command.present(drawable)
        command.addCompletedHandler { buffer in
            if buffer.status == .error {
                FileHandle.standardError.write(Data("Metal command failed\n".utf8))
                exit(1)
            }
        }
        command.commit()
        lastCommand = command
        lastPose = pose
        states.insert(state.rawValue)
        count += 1
        if reduce { reducedFrames += 1 }
    }
}
