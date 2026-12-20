import AppKit
import MetalKit

final class Review: MTKView, NSWindowDelegate {
    private let renderer: StageH6
    private let runSeconds: Double?
    private var score = Score()
    private var tick = 0, scene = 0, submitted = 0, switches = 0
    private var automatic = true, held = false, dirty = true
    private var timer: Timer?
    private var last: MTLCommandBuffer?
    private var start = 0.0, previous = 0.0, peakGap = 0.0, gpuTime = 0.0, cpuStart = 0.0
    private var hiddenCount = 0, samples = 0
    private var wasReduced = false
    private var reduced: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    init(_ renderer: StageH6, seconds: Double?) {
        self.renderer = renderer
        runSeconds = seconds
        super.init(frame:NSRect(x:0,y:0,width:360,height:480),device:renderer.queue.device)
        isPaused = true
        colorPixelFormat = Renderer.format
        layer?.isOpaque = false
        (layer as? CAMetalLayer)?.maximumDrawableCount = 2
    }

    required init(coder: NSCoder) { fatalError() }
    override var acceptsFirstResponder: Bool { true }

    func run() {
        let panel = NSWindow(contentRect:bounds,styleMask:[.titled,.closable,.miniaturizable],
                             backing:.buffered,defer:false)
        panel.isReleasedWhenClosed = false
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.contentView = self
        panel.delegate = self
        panel.center()
        if runSeconds != nil, let screen = panel.screen {
            let area = screen.visibleFrame
            panel.setFrameOrigin(NSPoint(x:area.maxX-panel.frame.width-12,y:area.minY+12))
        }
        panel.makeKeyAndOrderFront(nil)
        panel.makeFirstResponder(self)
        NSApp.activate(ignoringOtherApps:true)
        start = CACurrentMediaTime()
        cpuStart = cpu()
        print("start",ISO8601DateFormatter().string(from:Date()))
        timer = Timer.scheduledTimer(withTimeInterval:1/60,repeats:true) { [weak self] _ in self?.present() }
        if runSeconds != nil {
            DispatchQueue.main.asyncAfter(deadline:.now()+4) { panel.orderOut(nil) }
            DispatchQueue.main.asyncAfter(deadline:.now()+6) { panel.orderFront(nil) }
        }
        NSApp.run()
        withExtendedLifetime(panel) {}
    }

    private func cpu() -> Double { Double(clock_gettime_nsec_np(CLOCK_PROCESS_CPUTIME_ID))*1e-9 }

    func windowWillClose(_ notification: Notification) {
        timer?.invalidate()
        timer = nil
        last?.waitUntilCompleted()
        let elapsed = CACurrentMediaTime()-start
        var usage = rusage()
        getrusage(RUSAGE_SELF,&usage)
        print("end",ISO8601DateFormatter().string(from:Date()),"elapsed",elapsed,"submitted",submitted,
              "switches",switches,"hiddenTicks",hiddenCount,"maxGap",peakGap,"cpuPercent",100*(cpu()-cpuStart)/elapsed,
              "peakRSS",usage.ru_maxrss,"gpuSeconds",gpuTime,"timerStopped",timer == nil)
        NSApp.stop(nil)
        NSApp.postEvent(NSEvent.otherEvent(with:.applicationDefined,location:.zero,modifierFlags:[],
            timestamp:0,windowNumber:0,context:nil,subtype:0,data1:0,data2:0)!,atStart:false)
    }

    private func choose(_ index: Int) {
        scene = (index+Score.titles.count)%Score.titles.count
        tick = 0
        held = false
        dirty = true
        switches += 1
    }

    override func mouseDown(with event: NSEvent) { automatic = false; choose(scene+1) }
    override func keyDown(with event: NSEvent) {
        switch event.keyCode {
        case 123,124: automatic = false; choose(scene+(event.keyCode == 123 ? -1 : 1))
        case 49: held.toggle(); dirty = true
        case 36:
            if scene < 9 {
                score = Score()
                for f in 0...67 { score.step(scene,f) }
                tick = 68
                held = true
                dirty = true
            }
        case 53: window?.close()
        default:
            if event.charactersIgnoringModifiers == "a" { automatic = true; choose(0) }
            if event.charactersIgnoringModifiers == "s" {
                let w: CGFloat = bounds.width == 360 ? 180 : 360
                window?.setContentSize(NSSize(width:w,height:w*4/3))
                dirty = true
            }
        }
    }

    private func present() {
        let now = CACurrentMediaTime()
        if let end = runSeconds, now-start >= end { window?.close(); return }
        guard let panel = window, panel.occlusionState.contains(.visible) else {
            hiddenCount += 1
            previous = 0
            return
        }
        if reduced != wasReduced {
            wasReduced = reduced
            choose(scene)
        }
        let still = reduced || held
        if still && !dirty { return }
        if let last {
            if last.status == .error { print("Metal failed"); exit(1) }
            if last.status != .completed { return }
            gpuTime += last.gpuEndTime-last.gpuStartTime
        }
        guard let surface = layer as? CAMetalLayer, let drawable = surface.nextDrawable(),
              let command = renderer.queue.makeCommandBuffer() else { return }
        if wasReduced {
            score = Score()
            for f in 0...67 { score.step(scene,f) }
        } else if !held {
            score.step(scene,tick)
        }
        if tick == 0 || dirty {
            panel.title = "H6   " + Score.titles[scene] + (still ? "   Ⅱ" : "   ·   ← →")
        }
        dirty = false
        do {
            try renderer.encode(command,drawable.texture,score.pose,score.mix.current,audit:false)
            command.present(drawable)
            command.commit()
            last = command
            submitted += 1
            if previous > 0 { peakGap = max(peakGap,now-previous) }
            previous = now
            if !still {
                tick += 1
                if tick == Score.frames { choose(scene+(automatic ? 1 : 0)) }
            }
            if runSeconds != nil && Int(now-start) >= samples {
                print("sample",samples,submitted,cpu()-cpuStart,gpuTime,hiddenCount)
                fflush(stdout)
                samples = Int(now-start)+1
            }
        } catch { print(error); exit(1) }
    }
}
