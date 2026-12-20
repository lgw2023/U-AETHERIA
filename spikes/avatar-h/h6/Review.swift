import AppKit
import Metal
import QuartzCore

// Only numerical probes cross queues. A stalled sink never owns a drawable,
// a command, or a lock needed by the display link.
private final class Trace: @unchecked Sendable {
    private let writer = DispatchQueue(label:"h6.trace",qos:.utility)
    private typealias Row = (String,Int,Double,Double,Double)
    private let slots = DispatchSemaphore(value:16)
    private let lock = NSLock()
    private var rows = [Row]()
    private let lost = NSLock()
    private var dropped = 0
    private let file: FileHandle?

    init(_ enabled: Bool) throws {
        if enabled {
            let url = URL(fileURLWithPath:"h6-events.csv")
            try Data().write(to:url,options:.withoutOverwriting)
            file = try FileHandle(forWritingTo:url)
        } else { file = nil }
    }
    func event(_ kind: String, _ id: Int, _ a: Double, _ b: Double = 0, _ c: Double = 0) {
        guard file != nil else { return }
        lock.withLock {
            rows.append((kind,id,a,b,c))
            if rows.count == 128 { submit() }
        }
    }
    // Bound queued records to 16 blocks. Never format or write under lock.
    private func submit() {
        guard !rows.isEmpty else { return }
        guard slots.wait(timeout:.now()) == .success else {
            lost.withLock { dropped += rows.count }
            rows.removeAll(keepingCapacity:true)
            return
        }
        let block = rows
        rows = []
        rows.reserveCapacity(128)
        writer.async { [self] in
            var batch = ""
            batch.reserveCapacity(block.count*72)
            for (kind,id,a,b,c) in block {
                batch += "\(kind),\(id),\(a),\(b),\(c)\n"
            }
            do { try file?.write(contentsOf:Data(batch.utf8)) }
            catch { lost.withLock { dropped += 1 } }
            slots.signal()
        }
    }
    func finish(_ done: @escaping (Bool)->Void) {
        lock.withLock { submit() }
        writer.async { [self] in
            do { try file?.close() } catch { done(false); return }
            done(lost.withLock { dropped == 0 })
        }
    }
}

private struct Input {
    var painted = false
    static let extended = Score.titles + Score.extra
    var titles: [String] { painted ? Self.extended : Score.titles }
    var scene = 0, tick = 0
    var automatic = true, held = false, reduced = false
    var score = Score()
    mutating func choose(_ i: Int) {
        scene = (i+titles.count)%titles.count
        score = Score()
        tick = 0
        held = false
        if reduced { freeze() }
    }
    mutating func freeze() {
        for i in 0...67 { score.step(scene,i,painted:painted) }
        tick = 68
        held = true
    }
    mutating func step() {
        if held || reduced { return }
        if tick == Score.frames { choose(scene+(automatic ? 1 : 0)) }
        score.step(scene,tick,painted:painted)
        tick += 1
    }
}

private final class Playback: @unchecked Sendable {
    let work = DispatchQueue(label:"h6.render",qos:.userInteractive,autoreleaseFrequency:.workItem)
    let renderer: StageH6
    let trace: Trace
    let surface: CAMetalLayer
    let pending = DispatchGroup()
    private let gate = NSLock()
    private var generation = 0
    private var visible = false
    private var request = 0

    // Only the serial render queue touches these fields.
    var input = Input()
    var driveFrom: Double?
    private var motion = Driver()
    private var motionPrimed = false
    private var previous = 0.0, phase = 0.0
    private var drawn = -1, submitted = 0
    private var lastPose: Pose?, lastFace: Affect?
    private var last: MTLCommandBuffer?
    var title: ((String)->Void)?
    var failed: (()->Void)?
    private var label: (Int,Bool) = (-1,false)

    init(_ renderer: StageH6, _ layer: CAMetalLayer, _ trace: Trace) {
        input.painted = renderer.painted
        self.renderer = renderer
        surface = layer
        self.trace = trace
    }
    func invalidate(_ show: Bool, _ change: @escaping (inout Input)->Void = { _ in }) {
        gate.withLock {
            visible = show
            generation += 1
            let g = generation
            trace.event(show ? "visible":"hidden",g,CACurrentMediaTime())
            work.async { [self] in
                previous = 0
                phase = 0
                change(&input)
            }
        }
    }
    func pulse(_ target: Double, _ drawable: CAMetalDrawable, _ arrived: Double) {
        let ticket: (Int,Int)? = gate.withLock {
            guard visible else { return nil }
            request += 1
            trace.event("request",request,target,arrived,Double(generation))
            return (generation,request)
        }
        guard let (g,id) = ticket else { return }
        // The dedicated clock serializes pulses. Run on its thread when the
        // queue is idle instead of waking a second worker for every hold.
        // Never wait for GPU completion or for AppKit on this path.
        work.sync {
            guard gate.withLock({ visible && generation == g }) else { return }
            do { try render(target,g,id,drawable) } catch {
                trace.event("error",id,CACurrentMediaTime())
                failed?()
            }
        }
    }
    private func render(_ t: Double, _ g: Int, _ id: Int, _ drawable: CAMetalDrawable) throws {
        let dt = t-previous
        // Advance the score independently of GPU availability. Never replay
        // missed frames. Reset the integration clock after a discontinuity.
        phase += previous == 0 || dt > 0.25 ? 1 : max(0,dt*60)
        previous = t
        while phase >= 0.99999 { input.step(); phase -= 1 }
        if let title, label != (input.scene,input.held) {
            label = (input.scene,input.held)
            title(input.titles[input.scene] + (input.held ? "   Ⅱ":"   ·   ← →"))
        }
        var pose = input.score.pose
        var face = input.score.mix.current
        if input.painted && !input.held && !input.reduced {
            if pose.mouth > 0 && renderer.hasSpeech { face.phoneme = (input.tick/7)%7 }
            if face.plate == 11 { pose.breath = 0.16*face.amount*sin(Double(input.tick)*0.041) }
            if face.plate == 5 { pose.nod = 0.045*face.amount*sin(Double(input.tick)*0.058) }
        }
        if let from = driveFrom, (0..<60).contains(t-from), !input.reduced {
            if !motionPrimed {
                _ = motion.step(t-1/60,Signal(state:.idle,gaze:nil),reduce:false)
                motionPrimed = true
            }
            let body = motion.step(t,Signal(state:.idle,gaze:nil),reduce:false)
            pose.breath = body.breath
            pose.shoulders = body.shoulders
            pose.hair = body.hair
            pose.locks = body.locks
            pose.blink = max(pose.blink,body.blink)
        }
        if last?.status == .error { throw Failure("GPU") }
        if drawn == g && pose == lastPose && face == lastFace {
            trace.event("hold",id,t)
            return
        }
        if let last, last.status != .completed {
            trace.event("busy",id,t)
            return
        }
        // The display link has already supplied the drawable. This interval
        // now measures command setup only.
        let acquire = CACurrentMediaTime()
        guard let cmd = renderer.queue.makeCommandBuffer() else {
            trace.event("unavailable",id,t)
            return
        }
        guard gate.withLock({ visible && g == generation }) else { return }
        let acquired = CACurrentMediaTime()
        try renderer.encode(cmd,drawable.texture,pose,face,audit:false)
        let encoded = CACurrentMediaTime()
        // Publish one generation atomically with respect to invalidation.
        // Do not hold this lock while acquiring, encoding or waiting for GPU work.
        let committed: Double? = gate.withLock {
            guard visible && g == generation else { return nil }
            pending.enter()
            drawable.addPresentedHandler { [trace,pending] d in
                trace.event("present",id,d.presentedTime,CACurrentMediaTime(),Double(d.drawableID))
                pending.leave()
            }
            pending.enter()
            cmd.addCompletedHandler { [trace,pending] c in
                trace.event(c.status == .completed ? "gpu":"error",id,c.gpuStartTime,c.gpuEndTime,CACurrentMediaTime())
                pending.leave()
            }
            cmd.present(drawable)
            cmd.commit()
            return CACurrentMediaTime()
        }
        guard let committed else {
            renderer.discard()
            return
        }
        trace.event("commit",id,committed,Double(g),Double(input.scene*1000+input.tick))
        trace.event("stages",id,acquire,acquired,encoded)
        last = cmd
        lastPose = pose
        lastFace = face
        submitted += 1
        drawn = g
    }
    func stop(_ done: @escaping (Bool)->Void) {
        invalidate(false)
        work.async { [self] in
            let drained = pending.wait(timeout:.now()+2) == .success
            trace.event("stop",submitted,CACurrentMediaTime(),Double(renderer.compositions),Double(renderer.meshWrites))
            trace.finish { ok in done(ok && drained) }
        }
    }
}

// Window layout, resize transactions and font loading may block AppKit's
// run loop. Keep display delivery on its own loop, with all link mutations
// serialized there. No view or window access from this thread.
private final class DisplayClock: NSObject, CAMetalDisplayLinkDelegate, @unchecked Sendable {
    private let playback: Playback
    private let ready = DispatchSemaphore(value:0)
    private var loop: CFRunLoop!
    private var link: CAMetalDisplayLink?

    init(_ playback: Playback) {
        self.playback = playback
        super.init()
        let thread = Thread { [self] in run() }
        thread.name = "h6.display"
        thread.qualityOfService = .userInteractive
        thread.start()
        ready.wait()
    }

    private func run() {
        let port = Port() // Keep the loop alive while occluded.
        RunLoop.current.add(port,forMode:.default)
        loop = CFRunLoopGetCurrent()
        let clock = CAMetalDisplayLink(metalLayer:playback.surface)
        link = clock
        clock.delegate = self
        clock.preferredFrameRateRange = CAFrameRateRange(minimum:60,maximum:60,preferred:60)
        clock.isPaused = true
        clock.add(to:.current,forMode:.default)
        ready.signal()
        while link != nil {
            autoreleasepool { _ = RunLoop.current.run(mode:.default,before:.distantFuture) }
        }
        port.invalidate()
    }

    private func schedule(_ action: @escaping ()->Void) {
        CFRunLoopPerformBlock(loop,CFRunLoopMode.defaultMode.rawValue,action)
        CFRunLoopWakeUp(loop)
    }
    func pause(_ paused: Bool) { schedule { [self] in link?.isPaused = paused } }
    // A timed stop must not cut the final motion request in half. Quiesce
    // between pulses before requesting window closure on the main thread.
    func finish(_ done: @escaping () -> Void) {
        schedule { [self] in
            link?.isPaused = true
            DispatchQueue.main.async { done() }
        }
    }
    func stop() {
        schedule { [self] in
            link?.invalidate()
            link = nil
            CFRunLoopStop(loop)
        }
    }
    func metalDisplayLink(_ link: CAMetalDisplayLink, needsUpdate update: CAMetalDisplayLink.Update) {
        let arrived = CACurrentMediaTime()
        playback.pulse(update.targetTimestamp,update.drawable,arrived)
    }
}

final class Review: NSView, NSWindowDelegate {
    private var clock: DisplayClock?
    private let playback: Playback
    private var displaySample = 0
    private func recordDisplay() {
        // Resolve the window's actual screen, including moves across displays.
        // Zero marks unknown. Only the exact CoreGraphics 'virt' model qualifies.
        let number = window?.screen?.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
        let id = number?.uint32Value ?? 0
        let model = id != 0 && CGDisplayIsActive(id) != 0 ? CGDisplayModelNumber(id) : 0
        playback.trace.event("display",displaySample,CACurrentMediaTime(),Double(id),Double(model))
        displaySample += 1
    }
    private var closing = false, failed = false
    private let seconds: Double?
    private var visible: Bool { window?.occlusionState.contains(.visible) == true && !closing }
    init(_ renderer: StageH6, seconds: Double?) throws {
        let surface = CAMetalLayer()
        surface.device = renderer.queue.device
        surface.pixelFormat = Renderer.format
        surface.isOpaque = false
        surface.displaySyncEnabled = true
        surface.maximumDrawableCount = 3
        playback = Playback(renderer,surface,try Trace(seconds != nil))
        self.seconds = seconds
        super.init(frame:NSRect(x:0,y:0,width:300,height:400))
        layer = surface
        wantsLayer = true
        if seconds == nil {
            playback.title = { [weak self] name in DispatchQueue.main.async { self?.window?.title = "H6   "+name } }
        }
        playback.failed = { [weak self] in DispatchQueue.main.async {
            self?.failed = true
            self?.window?.close()
        } }
    }
    required init(coder: NSCoder) { fatalError() }
    override var acceptsFirstResponder: Bool { true }
    func run() {
        // The automated surface has no caption. Avoid loading and laying out
        // new CJK title glyphs on the display-link run loop every scene.
        let style: NSWindow.StyleMask = seconds == nil ? [.titled,.closable,.miniaturizable] : .borderless
        let panel = NSWindow(contentRect:bounds,styleMask:style,
                             backing:.buffered,defer:false)
        panel.isReleasedWhenClosed = false
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.contentView = self
        panel.delegate = self
        panel.center()
        if let seconds, let screen = panel.screen {
            let from = CACurrentMediaTime() + (seconds > 60 ? 10 : 7)
            playback.work.async { [playback] in playback.driveFrom = from }
            playback.trace.event("motion",0,from,from+60)
            if seconds < 60 {
                // Race same-size visible invalidations against active encoding.
                for i in 0..<40 {
                    DispatchQueue.main.asyncAfter(deadline:.now()+0.25+Double(i)*0.037) { [weak self] in
                        self?.resize()
                    }
                }
                DispatchQueue.main.asyncAfter(deadline:.now()+2) {
                    panel.setContentSize(NSSize(width:180,height:240))
                }
                DispatchQueue.main.asyncAfter(deadline:.now()+3) {
                    panel.setContentSize(NSSize(width:300,height:400))
                }
            }
            let area = screen.visibleFrame
            panel.setFrameOrigin(NSPoint(x:area.maxX-panel.frame.width-12,y:area.minY+12))
            panel.level = .floating
            panel.orderFrontRegardless()
            DispatchQueue.main.asyncAfter(deadline:.now()+4) { panel.orderOut(nil) }
            DispatchQueue.main.asyncAfter(deadline:.now()+6) { panel.orderFrontRegardless() }
        } else {
            panel.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps:true)
        }
        panel.makeFirstResponder(self)
        NSWorkspace.shared.notificationCenter.addObserver(self,selector:#selector(preference),
            name:NSWorkspace.accessibilityDisplayOptionsDidChangeNotification,object:nil)
        preference()
        resize()
        recordDisplay()
        clock = DisplayClock(playback)
        playback.trace.event("resident",playback.renderer.resident,CACurrentMediaTime())
        playback.trace.event("start",0,CACurrentMediaTime(),Date().timeIntervalSince1970,panel.backingScaleFactor)
        if let seconds {
            DispatchQueue.main.asyncAfter(deadline:.now()+seconds) { [weak self] in
                self?.clock?.finish { panel.close() }
            }
        }
        clock?.pause(!visible)
        NSApp.run()
        withExtendedLifetime(panel) {}
        if failed { exit(1) }
    }
    @objc private func preference() {
        let reduced = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        playback.invalidate(visible) { $0.reduced = reduced; $0.choose($0.scene) }
    }
    private func resize() {
        let scale = window?.backingScaleFactor ?? 1
        let size = convertToBacking(bounds).size
        if playback.surface.contentsScale != scale { playback.surface.contentsScale = scale }
        if playback.surface.drawableSize != size { playback.surface.drawableSize = size }
        // Even same-size notifications still exercise the generation fence.
        playback.invalidate(visible)
    }
    func windowDidChangeBackingProperties(_ notification: Notification) { resize() }
    func windowDidChangeScreen(_ notification: Notification) { recordDisplay(); resize() }
    func windowDidResize(_ notification: Notification) { resize() }
    func windowDidChangeOcclusionState(_ notification: Notification) {
        playback.invalidate(visible)
        clock?.pause(!visible)
    }
    func windowWillClose(_ notification: Notification) {
        guard !closing else { return }
        closing = true
        clock?.stop()
        clock = nil
        playback.stop { ok in DispatchQueue.main.async { [self] in
            failed = failed || !ok
            NSApp.stop(nil)
            NSApp.postEvent(NSEvent.otherEvent(with:.applicationDefined,location:.zero,modifierFlags:[],
                timestamp:0,windowNumber:0,context:nil,subtype:0,data1:0,data2:0)!,atStart:false)
        } }
    }
    private func change(_ step: Int) {
        playback.invalidate(visible) { $0.automatic = false; $0.choose($0.scene+step) }
    }
    override func mouseDown(with event: NSEvent) { change(1) }
    override func keyDown(with event: NSEvent) {
        switch event.keyCode {
        case 123,124: change(event.keyCode == 123 ? -1 : 1)
        case 49: playback.invalidate(visible) { $0.held.toggle() }
        case 36: playback.invalidate(visible) { if $0.scene < 9 || (11...13).contains($0.scene) { $0.freeze() } }
        case 53: window?.close()
        default:
            if event.charactersIgnoringModifiers == "a" { playback.invalidate(visible) { $0.automatic = true; $0.choose(0) } }
            if event.charactersIgnoringModifiers == "s" {
                let w: CGFloat = bounds.width == 360 ? 180 : 360
                window?.setContentSize(NSSize(width:w,height:w*4/3))
            }
        }
    }
}
