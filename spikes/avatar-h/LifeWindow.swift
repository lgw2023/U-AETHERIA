import AppKit
import QuartzCore

final class DesktopView: NSView {
    weak var host: Desktop?
    var fixed: Intent?
    var forceReduced = false, envelope = true
    var touched = -Double.infinity
    var lastInput = CACurrentMediaTime()
    private var grab: NSPoint?, origin = NSPoint.zero
    private var dragging = false

    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        grab = NSEvent.mouseLocation
        origin = window?.frame.origin ?? .zero
        lastInput = CACurrentMediaTime()
        host?.wake()
    }
    override func mouseDragged(with event: NSEvent) {
        guard let grab = grab else { return }
        let p = NSEvent.mouseLocation, dx = p.x-grab.x, dy = p.y-grab.y
        if hypot(dx,dy) < 3 && !dragging { return }
        dragging = true
        window?.setFrameOrigin(NSPoint(x:origin.x+dx,y:origin.y+dy))
        lastInput = CACurrentMediaTime()
    }
    override func mouseUp(with event: NSEvent) {
        lastInput = CACurrentMediaTime()
        if dragging { place(bounds.width) } else { touched = lastInput }
        dragging = false
        grab = nil
        host?.wake()
    }
    func place(_ width: CGFloat) {
        guard let w = window, let screen = w.screen ?? NSScreen.main else { return }
        let visible = screen.visibleFrame, bottom = screen.frame.minY
        let height = width * 4/3
        var y = w.frame.minY
        if abs(y-bottom) < 15 { y = bottom }
        else if abs(y-visible.minY) < 20 { y = visible.minY }
        let x = max(visible.minX,min(visible.maxX-width,w.frame.midX-width/2))
        y = max(bottom,min(visible.maxY-height,y))
        w.setFrame(NSRect(x:x,y:y,width:width,height:height),display:true)
        host?.resize()
    }
    override func rightMouseDown(with event: NSEvent) {
        let menu = NSMenu()
        func add(_ tag: Int, _ title: String, _ on: Bool = false) {
            let item = menu.addItem(withTitle:title,action:#selector(choose(_:)),keyEquivalent:"")
            item.target = self
            item.tag = tag
            item.state = on ? .on : .off
        }
        add(0,"自动演示",fixed == nil)
        for (i,name) in ["静息","聆听","思考","说话","邀请","触碰"].enumerated() {
            let state = Intent.allCases[i]
            add(i+1,name+" · "+state.rawValue,fixed == state)
        }
        menu.addItem(.separator())
        add(7,"模拟语音包络",envelope)
        add(8,"减少动态",forceReduced || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion)
        menu.addItem(.separator())
        for width in [240,300,360] {
            add(width,"\(width) × \(width*4/3) pt",bounds.width == CGFloat(width))
        }
        menu.addItem(.separator())
        add(9,"退出预览")
        NSMenu.popUpContextMenu(menu,with:event,for:self)
    }
    @objc func choose(_ item: NSMenuItem) {
        lastInput = CACurrentMediaTime()
        touched = -.infinity
        switch item.tag {
        case 0: fixed = nil
        case 1...5: fixed = Intent.allCases[item.tag-1]
        case 6: touched = lastInput
        case 7: envelope.toggle()
        case 8: forceReduced.toggle()
        case 240,300,360: place(CGFloat(item.tag))
        default: NSApp.terminate(nil)
        }
        host?.wake()
    }
}

final class Desktop: NSObject {
    let panel: NSPanel, view: DesktopView, surface = CAMetalLayer()
    let gpu: Renderer, stage: StageRenderer
    private let duration: Double?
    private var life = Life(seed:UInt64.random(in:1...UInt64.max))
    private var timer: Timer?, lastCommand: MTLCommandBuffer?
    private var started = 0.0, previous = 0.0, maxGap = 0.0, demoTime = 0.0
    private var cpuStart = 0.0, cpuLast = 0.0, at = 0.0, samples = [Double]()
    private func cpu() -> Double {
        Double(clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID))*1e-9
    }
    private var count = 0, reducedFrames = 0, hiddenTicks = 0
    private var states = Set<String>()
    private var lastPose: Pose?
    private var suspended = false
    private let probe, power: Bool
    private var cover: NSPanel?
    private var locked = false
    private var mode = "", since = 0.0, cost = 0.0, first = 0
    private var segments = [[String:Any]]()
    private var fullCloses = 0, boosted = 0, minLift = 1.0, maxLift = 0.0

    private func record(_ next: String, _ t: Double) {
        guard duration != nil, next != mode else { return }
        let now = cpu()
        if !mode.isEmpty {
            segments.append(["mode":mode,"at":since,"seconds":t-since,"frames":count-first,
                             "cpu":100*(now-cost)/max(0.000001,t-since)])
        }
        since = t
        cost = now
        first = count
        mode = next
    }

    @objc private func screenChanged(_ note: Notification) {
        locked = note.name.rawValue == "com.apple.screenIsLocked"
        wake()
    }
    private var checkpoint = 0, stoppedAt = 0

    init(_ renderer: Renderer, _ stage: StageRenderer, duration: Double?, fixed: Intent?,
         reduce: Bool, probe: Bool, power: Bool) throws {
        gpu = renderer
        self.stage = stage
        self.probe = probe
        self.power = power
        self.duration = duration
        guard let screen = NSScreen.main?.visibleFrame else { throw Failure("no display") }
        let r = NSRect(x:screen.maxX-316,y:screen.minY,width:300,height:400)
        panel = NSPanel(contentRect:r,styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
        view = DesktopView(frame:NSRect(origin:.zero,size:r.size))
        super.init()
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.level = .floating
        panel.hasShadow = false
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.ignoresMouseEvents = duration != nil
        view.fixed = fixed ?? (duration == nil ? .idle : nil)
        view.forceReduced = reduce
        view.host = self
        surface.device = gpu.device
        surface.pixelFormat = Renderer.format
        surface.colorspace = CGColorSpace(name:CGColorSpace.sRGB)
        surface.isOpaque = false
        view.layer = surface
        view.wantsLayer = true
        panel.contentView = view
        resize()
        for name in ["com.apple.screenIsLocked","com.apple.screenIsUnlocked"] {
            DistributedNotificationCenter.default().addObserver(self,selector:#selector(screenChanged(_:)),
                name:Notification.Name(name),object:nil,suspensionBehavior:.deliverImmediately)
        }
        NSWorkspace.shared.notificationCenter.addObserver(self,selector:#selector(wake),
            name:NSWorkspace.accessibilityDisplayOptionsDidChangeNotification,object:nil)
        NotificationCenter.default.addObserver(self,selector:#selector(resize),
            name:NSWindow.didChangeBackingPropertiesNotification,object:panel)
        NotificationCenter.default.addObserver(self,selector:#selector(wake),
            name:NSWindow.didChangeOcclusionStateNotification,object:panel)
    }

    @objc func resize() {
        surface.contentsScale = panel.backingScaleFactor
        surface.drawableSize = CGSize(width:view.bounds.width*surface.contentsScale,
                                      height:view.bounds.height*surface.contentsScale)
        lastPose = nil
    }
    @objc func wake() {
        guard timer != nil else { return }
        timer?.fireDate = Date()
    }
    private func schedule(_ hz: Double) {
        let interval = 1/hz
        if let timer = timer, abs(timer.timeInterval-interval) < 0.00001 { return }
        timer?.invalidate()
        let clock = Timer(timeInterval:interval,repeats:true) { [weak self] _ in
            do { try self?.tick() }
            catch {
                FileHandle.standardError.write(Data("H3: \(error)\n".utf8))
                exit(1)
            }
        }
        timer = clock
        RunLoop.main.add(clock,forMode:.common)
    }
    func start() {
        panel.orderFrontRegardless()
        started = CACurrentMediaTime()
        previous = started
        cpuStart = cpu()
        cpuLast = cpuStart
        view.lastInput = started
        schedule(60)
    }

    // Only manipulate this test process's non-activating panel.
    private func exercise(_ t: Double) throws {
        if power, let duration = duration {
            if t >= duration*0.90 {
                if let window = cover {
                    window.orderOut(nil)
                    cover = nil
                    view.fixed = nil
                }
            } else if t >= duration*0.72 {
                if cover == nil {
                    let window = NSPanel(contentRect:panel.frame.insetBy(dx:-4,dy:-4),
                        styleMask:[.borderless,.nonactivatingPanel],backing:.buffered,defer:false)
                    window.level = NSWindow.Level(rawValue:panel.level.rawValue+1)
                    window.hidesOnDeactivate = false
                    window.isOpaque = true
                    window.backgroundColor = .windowBackgroundColor
                    window.ignoresMouseEvents = true
                    window.orderFrontRegardless()
                    cover = window
                }
            } else if t >= 18 && view.fixed == nil {
                view.fixed = .idle
                view.lastInput = started+t
            }
        }
        guard probe && t > Double(checkpoint+1) else { return }
        switch checkpoint {
        case 0,1,2:
            let width = CGFloat([240,360,300][checkpoint])
            view.place(width)
            try require(view.bounds.size == CGSize(width:width,height:width*4/3) &&
                panel.frame.minY == panel.screen?.visibleFrame.minY,"size or snap")
        case 3:
            stoppedAt = count
            panel.orderOut(nil)
        case 4:
            try require(count == stoppedAt && hiddenTicks > 0,"hidden submissions")
            panel.orderFrontRegardless()
        case 5: view.forceReduced = true
        case 6:
            try require(lastPose == Pose() && reducedFrames == 1,"reduce reset")
            view.forceReduced = false
        case 7:
            try require(lastPose != Pose(),"did not resume")
        default: return
        }
        checkpoint += 1
    }

    private func tick() throws {
        let now = CACurrentMediaTime(), t = now-started
        let dt = now-previous
        previous = now
        maxGap = max(maxGap,dt)
        if duration != nil && t-at >= 1 {
            let value = cpu()
            samples.append((value-cpuLast)*100/(t-at))
            at = t
            cpuLast = value
        }
        if let duration = duration, t >= duration { try finish(t); return }
        try exercise(t)
        guard !locked && panel.isVisible && panel.occlusionState.contains(.visible) && !NSApp.isHidden else {
            record(!locked && panel.isVisible && !NSApp.isHidden && cover?.isVisible == true ?
                   "covered" : "hidden",t)
            hiddenTicks += 1
            suspended = true
            schedule(4)
            return
        }
        var gaze: SIMD2<Double>?
        if duration == nil {
            let p = NSEvent.mouseLocation, r = panel.frame
            let x = (p.x-r.midX)/(r.width*0.67), y = (r.minY+r.height*0.62-p.y)/(r.height*0.67)
            gaze = Signal.pointer(x,y)
            if gaze != nil { view.lastInput = now }
        }
        if view.fixed == nil && gaze == nil { gaze = Signal.demo(demoTime).gaze }
        let state = now-view.touched < 1.1 ? Intent.touch : view.fixed ?? .demo(demoTime)
        let reduce = view.forceReduced || NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
        let quiet = view.fixed == .idle && state == .idle ? now-view.lastInput : 0
        let idle = quiet >= 15
        let input = Signal(state:state,gaze:gaze,speechEnergy:view.envelope ? nil : 0)
        if suspended || (!reduce && dt > 0.25) {
            life = Life(seed:UInt64.random(in:1...UInt64.max))
            lastPose = nil
        }
        suspended = false
        if !reduce && dt < 0.25 { demoTime += dt }
        let raw = life.step(t,input,reduce:reduce)
        var pose = reduce ? Pose() : stage.stage.bounded(raw,previous:lastPose,dt:dt)
        if state != .speaking { pose.mouth = 0 }
        record(reduce ? "reduced" : (idle ? "heartbeat" : "active"),t)
        schedule(reduce ? 4 : (idle && !life.blinkWindow ? 15 : 60))
        if reduce && lastPose == pose { return }
        guard let drawable = surface.nextDrawable() else { return }
        let command = try gpu.encode(pose,into:drawable.texture)
        command.present(drawable)
        command.addCompletedHandler { buffer in
            if buffer.status == .error { exit(1) }
        }
        command.commit()
        lastCommand = command
        if idle && !reduce {
            if life.blinkWindow { boosted += 1 }
            if pose.blink == 1 && lastPose?.blink != 1 { fullCloses += 1 }
            minLift = min(minLift,pose.breath)
            maxLift = max(maxLift,pose.breath)
        }
        lastPose = pose
        count += 1
        if reduce { reducedFrames += 1 }
        states.insert(state.rawValue)
    }

    private func finish(_ t: Double) throws {
        timer?.invalidate()
        timer = nil
        record("end",t)
        cover?.orderOut(nil)
        lastCommand?.waitUntilCompleted()
        try require(lastCommand?.status == .completed && count > 0,"incomplete display")
        try require(!probe || checkpoint == 8,"incomplete window probe")
        try require(!panel.isOpaque && !surface.isOpaque && panel.level == .floating &&
            panel.backgroundColor.alphaComponent == 0 && !panel.styleMask.contains(.titled),"panel")
        panel.orderOut(nil)
        try require(!panel.isVisible,"window cleanup")
        var usage = rusage()
        try require(getrusage(RUSAGE_SELF,&usage) == 0,"rusage")
        let result: [String:Any] = ["elapsed":t,"frames":count,"fps":Double(count)/t,
            "meanCPU":(cpu()-cpuStart)*100/t,"peakCPU":samples.max() ?? 0,
            "cpuSamples":samples,"peakRSSBytes":usage.ru_maxrss,
            "maxGap":maxGap,"states":states.sorted(),"reducedFrames":reducedFrames,
            "hiddenTicks":hiddenTicks,"segments":segments,"fullCloses":fullCloses,
            "boostFrames":boosted,"breathRange":max(0,maxLift-minLift),"probeSteps":checkpoint,
            "residentTextures":stage.resident,"device":gpu.device.name,
            "transparentFloatingPanel":true,"timerStopped":timer == nil,"windowClosed":true]
        print(String(decoding:try JSONSerialization.data(withJSONObject:result,options:.sortedKeys),as:UTF8.self))
        fflush(stdout)
        NSApp.terminate(nil)
    }
}
