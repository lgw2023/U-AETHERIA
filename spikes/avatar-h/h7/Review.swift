import AppKit
import Metal
import QuartzCore

// Only numerical probes cross queues. A stalled sink never owns a drawable,
// a command, or a lock needed by the display link.
private final class Trace: @unchecked Sendable {
  private let writer = DispatchQueue(label: "h7.trace", qos: .utility)
  private typealias Row = (String, Int, Double, Double, Double)
  private let slots = DispatchSemaphore(value: 16)
  private let lock = NSLock()
  private var rows = [Row]()
  private let lost = NSLock()
  private var dropped = 0
  private let file: FileHandle?

  init(_ enabled: Bool) throws {
    if enabled {
      let url = URL(fileURLWithPath: "h7-events.csv")
      try Data().write(to: url, options: .withoutOverwriting)
      file = try FileHandle(forWritingTo: url)
    } else {
      file = nil
    }
  }
  func event(_ kind: String, _ id: Int, _ a: Double, _ b: Double = 0, _ c: Double = 0) {
    guard file != nil else { return }
    lock.withLock {
      rows.append((kind, id, a, b, c))
      if rows.count == 128 { submit() }
    }
  }
  // Bound queued records to 16 blocks. Never format or write under lock.
  private func submit() {
    guard !rows.isEmpty else { return }
    guard slots.wait(timeout: .now()) == .success else {
      lost.withLock { dropped += rows.count }
      rows.removeAll(keepingCapacity: true)
      return
    }
    let block = rows
    rows = []
    rows.reserveCapacity(128)
    writer.async { [self] in
      var batch = ""
      batch.reserveCapacity(block.count * 72)
      for (kind, id, a, b, c) in block {
        batch += "\(kind),\(id),\(a),\(b),\(c)\n"
      }
      do { try file?.write(contentsOf: Data(batch.utf8)) } catch { lost.withLock { dropped += 1 } }
      slots.signal()
    }
  }
  func finish(_ done: @escaping (Bool) -> Void) {
    lock.withLock { submit() }
    writer.async { [self] in
      do { try file?.close() } catch {
        done(false)
        return
      }
      done(lost.withLock { dropped == 0 })
    }
  }
}

private struct Input {
  var held = false, reduced = false, automatic = true
  var events = [Request]()
  var demoTick = 0
  var manualTurn = false, autoRecall = false, replay = false
}

private final class Playback: @unchecked Sendable {
  let work = DispatchQueue(
    label: "h7.render", qos: .userInteractive, autoreleaseFrequency: .workItem)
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
  let loader: Loader
  private var acting = Acting()
  private var driverTick = 0
  private var lastLog = (0, 0, 0, 0, 0)
  private let companion = CommandLine.arguments.last == "--quiet"
  private var eco = false
  private var meterTime = 0.0
  var quiet: Bool { eco }
  private var lastMode = Reading.daily
  private var lastLoaded = false
  private var previous = 0.0, phase = 0.0
  private var drawn = -1, submitted = 0
  private var last: MTLCommandBuffer?
  var title: ((String) -> Void)?
  var failed: (() -> Void)?
  private var label = ""

  init(_ renderer: StageH6, _ pass: ReadingPass, _ layer: CAMetalLayer, _ trace: Trace) {
    loader = Loader(pass)
    self.renderer = renderer
    surface = layer
    self.trace = trace
  }
  func invalidate(_ show: Bool, _ change: @escaping (inout Input) -> Void = { _ in }) {
    gate.withLock {
      visible = show
      generation += 1
      let g = generation
      trace.event(show ? "visible" : "hidden", g, CACurrentMediaTime())
      work.async { [self] in
        previous = 0
        phase = 0
        change(&input)
      }
    }
  }
  func pulse(_ target: Double, _ drawable: CAMetalDrawable, _ arrived: Double) {
    let ticket: (Int, Int)? = gate.withLock {
      guard visible else { return nil }
      request += 1
      trace.event("request", request, target, arrived, Double(generation))
      return (generation, request)
    }
    guard let (g, id) = ticket else { return }
    // The dedicated clock serializes pulses. Run on its thread when the
    // queue is idle instead of waking a second worker for every hold.
    // Never wait for GPU completion or for AppKit on this path.
    work.sync {
      guard gate.withLock({ visible && generation == g }) else { return }
      do { try render(target, g, id, drawable) } catch {
        trace.event("error", id, CACurrentMediaTime())
        failed?()
      }
    }
  }
  private func render(_ t: Double, _ g: Int, _ id: Int, _ drawable: CAMetalDrawable) throws {
    let dt = t - previous
    // Advance the score independently of GPU availability. Never replay
    // missed frames. Reset the integration clock after a discontinuity.
    phase += previous == 0 || dt > 0.25 ? 1 : max(0, dt * 60)
    previous = t
    if last?.status == .error { throw Failure("GPU") }
    let age = driveFrom.map { t - $0 } ?? 0
    let testing = driveFrom != nil
    let force = testing && !companion
    if !input.events.isEmpty {
      for event in input.events {
        if case .end(-1) = event {
          acting.reader.receive(.end(acting.reader.token))
        } else {
          acting.reader.receive(event)
        }
      }
      if input.manualTurn && (acting.reader.action == .turn || acting.reader.action == .land) {
        if input.autoRecall { acting.reader.receive(.undo) }
        input.autoRecall = false
        input.manualTurn = false
      }
      input.events.removeAll(keepingCapacity: true)
    }
    let overlap = last.map { $0.status != .completed } ?? false
    if !overlap { loader.poll(acting.reader.needPages ? .open : .daily) }
    let loaded = loader.current != nil
    while phase >= 0.49999 {
      if !input.held {
        if testing && age >= 0 {
          if companion {
            if driverTick == 0 { acting.reader.receive(.read) }
          } else {
            Program.stress(driverTick, &acting.reader)
          }
          driverTick += 1
        } else if !testing && input.replay {
          if acting.reader.entry == 0 && !acting.reader.wantsBook {
            input = Input(reduced: input.reduced)
          }
        } else if !testing && input.automatic {
          if input.demoTick == 0 { acting = Acting() }
          Program.demo(input.demoTick, &acting.reader)
          input.demoTick += 1
          if input.demoTick >= Program.length {
            input.automatic = false
            acting.reader.receive(.read)
          }
        }
        if input.manualTurn && acting.reader.entry == 156 && acting.reader.action == .read {
          acting.reader.receive(.turn)
          input.manualTurn = false
        }
        if input.autoRecall && !input.manualTurn && acting.reader.turn >= 360 {
          acting.reader.receive(.undo)
          input.autoRecall = false
        }
        acting.step(loaded: loaded, reduced: input.reduced)
      }
      phase -= 0.5
    }
    let r = acting.reader
    let mode = r.mode
    let pose = acting.pose
    let face = acting.affect
    let low = !force && !r.active && !input.automatic && r.entry == 156
    let wanted = low || (testing && !force && age >= 0 && !r.active)
    if testing && (meterTime == 0 || t - meterTime >= 1 || wanted != eco) {
      var usage = rusage()
      if getrusage(RUSAGE_SELF, &usage) == 0 {
        let a = usage.ru_utime
        let b = usage.ru_stime
        let user = Double(a.tv_sec) + Double(a.tv_usec) / 1e6
        let system = Double(b.tv_sec) + Double(b.tv_usec) / 1e6
        trace.event("cpu", id, CACurrentMediaTime(), user, system)
      }
      meterTime = t
    }
    if wanted != eco {
      eco = wanted
      trace.event("cadence", id, t, eco ? 12 : 60)
    }
    if let title {
      let text =
        "第 " + String(r.cursor.page) + " 跨页 · 第 " + String(r.cursor.line + 1) + " 行    "
        + ["日常", "阅读", "回应", "捏页", "落页"][mode.rawValue] + (input.held ? "   Ⅱ" : "")
      if text != label {
        label = text
        title(text)
      }
    }
    let counts = (r.calls, r.reversals, r.committed, r.restores, r.markErrors)
    if counts != lastLog {
      trace.event("reader", id, Double(r.calls), Double(r.reversals), Double(r.committed))
      trace.event("bookmark", id, Double(r.restores), Double(r.markErrors), Double(r.cursor.page))
      lastLog = counts
    }
    if drawn == g && input.held {
      trace.event("hold", id, t)
      return
    }
    // The display link has already supplied the drawable. This interval
    // now measures command setup only.
    let acquire = CACurrentMediaTime()
    guard let cmd = renderer.queue.makeCommandBuffer() else {
      trace.event("unavailable", id, t)
      return
    }
    guard gate.withLock({ visible && g == generation }) else { return }
    let acquired = CACurrentMediaTime()
    try renderer.encode(cmd, drawable.texture, pose, face, audit: false) { [self] draw in
      if let parts = loader.current, r.entry > 0 {
        loader.pass.append(draw, drawable.texture, parts, acting.cue)
      }
    }
    let encoded = CACurrentMediaTime()
    // Publish one generation atomically with respect to invalidation.
    // Do not hold this lock while acquiring, encoding or waiting for GPU work.
    let committed: Double? = gate.withLock {
      guard visible && g == generation else { return nil }
      pending.enter()
      drawable.addPresentedHandler { [trace, pending] d in
        trace.event("present", id, d.presentedTime, CACurrentMediaTime(), Double(d.drawableID))
        pending.leave()
      }
      pending.enter()
      cmd.addCompletedHandler { [trace, pending] c in
        trace.event(
          c.status == .completed ? "gpu" : "error", id, c.gpuStartTime, c.gpuEndTime,
          CACurrentMediaTime())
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
    trace.event("commit", id, committed, Double(g), Double(mode.rawValue))
    trace.event("stages", id, acquire, acquired, encoded)
    if mode != lastMode || loaded != lastLoaded {
      if mode != lastMode {
        trace.event(
          "switch", id, Double(mode.rawValue),
          Double(renderer.resident + (loader.current?.cost ?? 0)), Double(loader.peak))
      }
      if loaded != lastLoaded {
        trace.event(
          "atlas", id, t, loaded ? 1 : 0, Double(renderer.resident + (loader.current?.cost ?? 0)))
      }
    }
    lastMode = mode
    lastLoaded = loaded
    last = cmd
    submitted += 1
    drawn = g
  }
  func stop(_ done: @escaping (Bool) -> Void) {
    invalidate(false)
    work.async { [self] in
      let drained = pending.wait(timeout: .now() + 2) == .success
      trace.event(
        "stop", submitted, CACurrentMediaTime(), Double(renderer.compositions),
        Double(renderer.meshWrites))
      last = nil
      let released = loader.close()
      trace.event(
        "release", loader.refused, released ? 1 : 0, Double(loader.peak), Double(renderer.loading))
      trace.finish { ok in done(ok && drained && released && self.loader.refused == 0) }
    }
  }
}

// Window layout, resize transactions and font loading may block AppKit's
// run loop. Keep display delivery on its own loop, with all link mutations
// serialized there. No view or window access from this thread.
private final class DisplayClock: NSObject, CAMetalDisplayLinkDelegate, @unchecked Sendable {
  private let playback: Playback
  private let ready = DispatchSemaphore(value: 0)
  private var loop: CFRunLoop!
  private var link: CAMetalDisplayLink?

  init(_ playback: Playback) {
    self.playback = playback
    super.init()
    let thread = Thread { [self] in run() }
    thread.name = "h7.display"
    thread.qualityOfService = .userInteractive
    thread.start()
    ready.wait()
  }

  private func run() {
    let port = Port()  // Keep the loop alive while occluded.
    RunLoop.current.add(port, forMode: .default)
    loop = CFRunLoopGetCurrent()
    let clock = CAMetalDisplayLink(metalLayer: playback.surface)
    link = clock
    clock.delegate = self
    clock.preferredFrameRateRange = CAFrameRateRange(minimum: 60, maximum: 60, preferred: 60)
    clock.isPaused = true
    clock.add(to: .current, forMode: .default)
    ready.signal()
    while link != nil {
      autoreleasepool { _ = RunLoop.current.run(mode: .default, before: .distantFuture) }
    }
    port.invalidate()
  }

  private func schedule(_ action: @escaping () -> Void) {
    CFRunLoopPerformBlock(loop, CFRunLoopMode.defaultMode.rawValue, action)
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
    playback.pulse(update.targetTimestamp, update.drawable, arrived)
    let rate: Float = playback.quiet ? 12 : 60
    if link.preferredFrameRateRange.preferred != rate {
      link.preferredFrameRateRange = CAFrameRateRange(minimum: rate, maximum: rate, preferred: rate)
    }
  }
}

final class Review: NSView, NSWindowDelegate {
  private var controls: NSPanel?
  private var clock: DisplayClock?
  private let playback: Playback
  private var displaySample = 0
  private func recordDisplay() {
    // Resolve the window's actual screen, including moves across displays.
    // Zero marks unknown. Only the exact CoreGraphics 'virt' model qualifies.
    let number =
      window?.screen?.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber
    let id = number?.uint32Value ?? 0
    let model = id != 0 && CGDisplayIsActive(id) != 0 ? CGDisplayModelNumber(id) : 0
    playback.trace.event("display", displaySample, CACurrentMediaTime(), Double(id), Double(model))
    displaySample += 1
  }
  private var closing = false, failed = false
  private let seconds: Double?
  private var visible: Bool { window?.occlusionState.contains(.visible) == true && !closing }
  init(_ renderer: StageH6, _ pass: ReadingPass, seconds: Double?) throws {
    let surface = CAMetalLayer()
    surface.device = renderer.queue.device
    surface.pixelFormat = Renderer.format
    surface.isOpaque = false
    surface.displaySyncEnabled = true
    surface.maximumDrawableCount = 3
    playback = Playback(renderer, pass, surface, try Trace(seconds != nil))
    self.seconds = seconds
    super.init(frame: NSRect(x: 0, y: 0, width: 300, height: 400))
    layer = surface
    wantsLayer = true
    if seconds == nil {
      setFrameSize(NSSize(width: 480, height: 640))
      playback.title = { [weak self] name in
        DispatchQueue.main.async { self?.window?.title = "栖光   ·   H7     " + name }
      }
    }
    playback.failed = { [weak self] in
      DispatchQueue.main.async {
        self?.failed = true
        self?.window?.close()
      }
    }
  }
  required init(coder: NSCoder) { fatalError() }
  override var acceptsFirstResponder: Bool { true }
  func run() {
    // The automated surface has no caption. Avoid loading and laying out
    // new CJK title glyphs on the display-link run loop every scene.
    let style: NSWindow.StyleMask =
      seconds == nil ? [.titled, .closable, .miniaturizable] : .borderless
    let panel = NSWindow(
      contentRect: bounds, styleMask: style,
      backing: .buffered, defer: false)
    panel.isReleasedWhenClosed = false
    panel.isOpaque = false
    panel.backgroundColor = .clear
    panel.contentView = self
    panel.delegate = self
    panel.center()
    if let seconds, let screen = panel.screen {
      let from = CACurrentMediaTime() + (seconds > 60 ? 10 : 7)
      playback.work.async { [playback] in playback.driveFrom = from }
      playback.trace.event("motion", 0, from, from + (seconds > 75 ? 120 : 60))
      if seconds >= 60 {
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { [playback] in
          playback.work.async { playback.input.held = true }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [playback] in
          playback.work.async { playback.input.held = false }
        }
      }
      if seconds < 60 {
        // Race same-size visible invalidations against active encoding.
        for i in 0..<40 {
          DispatchQueue.main.asyncAfter(deadline: .now() + 0.25 + Double(i) * 0.037) {
            [weak self] in
            self?.resize()
          }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) {
          panel.setContentSize(NSSize(width: 180, height: 240))
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) {
          panel.setContentSize(NSSize(width: 300, height: 400))
        }
      }
      let area = screen.visibleFrame
      let gap: CGFloat = CommandLine.arguments.last == "--pipe" ? 332 : 12
      panel.setFrameOrigin(NSPoint(x: area.maxX - panel.frame.width - gap, y: area.minY + 12))
      panel.level = .floating
      panel.orderFrontRegardless()
      DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
        self?.clock?.finish {
          DispatchQueue.main.asyncAfter(deadline: .now() + 0.06) { panel.orderOut(nil) }
        }
      }
      DispatchQueue.main.asyncAfter(deadline: .now() + 6) { panel.orderFrontRegardless() }
    } else {
      panel.makeKeyAndOrderFront(nil)
      showControls(panel)
      if ProcessInfo.processInfo.environment["H7_PREVIEW_CHECK"] == "yes" {
        for (i, tag) in [0, 2, 3, 27, 41, 44, 50, 51, 6].enumerated() {
          DispatchQueue.main.asyncAfter(deadline: .now() + 1 + Double(i) * 1.1) { [weak self] in
            self?.selectAction(tag)
          }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 12) { panel.close() }
      }
      NSApp.activate(ignoringOtherApps: true)
    }
    panel.makeFirstResponder(self)
    NSWorkspace.shared.notificationCenter.addObserver(
      self, selector: #selector(preference),
      name: NSWorkspace.accessibilityDisplayOptionsDidChangeNotification, object: nil)
    preference()
    resize()
    recordDisplay()
    clock = DisplayClock(playback)
    playback.trace.event("resident", playback.renderer.resident, CACurrentMediaTime())
    playback.trace.event(
      "start", 0, CACurrentMediaTime(), Date().timeIntervalSince1970, panel.backingScaleFactor)
    if let seconds {
      DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [weak self] in
        self?.clock?.finish {
          DispatchQueue.main.asyncAfter(deadline: .now() + 0.06) { panel.close() }
        }
      }
    }
    clock?.pause(!visible)
    NSApp.run()
    withExtendedLifetime(panel) {}
    if failed { exit(1) }
  }
  @objc private func preference() {
    let reduced = NSWorkspace.shared.accessibilityDisplayShouldReduceMotion
    playback.invalidate(visible) { $0.reduced = reduced }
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
  func windowDidChangeScreen(_ notification: Notification) {
    recordDisplay()
    // Display notifications include color-profile changes. Only a
    // changed backing geometry requires invalidating the surface here.
    if playback.surface.contentsScale != (window?.backingScaleFactor ?? 1)
      || playback.surface.drawableSize != convertToBacking(bounds).size
    {
      resize()
    }
  }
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
    playback.stop { ok in
      DispatchQueue.main.async { [self] in
        failed = failed || !ok
        NSApp.stop(nil)
        NSApp.postEvent(
          NSEvent.otherEvent(
            with: .applicationDefined, location: .zero, modifierFlags: [],
            timestamp: 0, windowNumber: 0, context: nil, subtype: 0, data1: 0, data2: 0)!,
          atStart: false)
      }
    }
  }
  private func issue(_ event: Request) {
    playback.invalidate(visible) { state in
      state.held = false
      state.automatic = false
      state.replay = false
      state.manualTurn = false
      state.autoRecall = false
      state.events.append(event)
    }
  }

  override func mouseDown(with event: NSEvent) { issue(.call(5)) }

  private func showControls(_ panel: NSWindow) {
    let width: CGFloat = 276
    let height: CGFloat = 525
    let tools = NSPanel(
      contentRect: NSRect(x: 0, y: 0, width: width, height: height),
      styleMask: [.titled, .nonactivatingPanel], backing: .buffered, defer: false)
    tools.title = "阅读控制    /    H7"
    tools.isReleasedWhenClosed = false
    controls = tools
    func heading(_ text: String, _ y: CGFloat) {
      let label = NSTextField(labelWithString: text)
      label.font = .systemFont(ofSize: 13, weight: .medium)
      label.frame = NSRect(x: 15, y: height - y - 21, width: 249, height: 21)
      tools.contentView?.addSubview(label)
    }
    func buttons(_ names: [String], _ base: Int, _ y: CGFloat, _ cols: Int) {
      let w = (width - 24) / CGFloat(cols)
      for (i, name) in names.enumerated() {
        let b = NSButton(title: name, target: self, action: #selector(choose(_:)))
        b.bezelStyle = .rounded
        b.font = .systemFont(ofSize: 12)
        b.frame = NSRect(
          x: 12 + CGFloat(i % cols) * w, y: height - y - 30 - CGFloat(i / cols) * 31, width: w,
          height: 30)
        b.tag = base + i
        tools.contentView?.addSubview(b)
      }
    }
    heading("阅读与打断", 10)
    buttons(["自动阅读", "翻页", "撤页", "呼唤", "结束回应", "日常", "重播全剧", "暂停 / 继续", "缩放"], 0, 31, 3)
    heading("表情    /    选择即回应", 135)
    buttons(
      [
        "01 中性", "02 微笑", "03 开心", "04 闭眼", "05 倾听", "06 思考",
        "07 疑惑", "08 惊喜", "09 害羞", "10 关切", "11 守望", "12 困倦",
      ], 20, 157, 3)
    heading("口型    /    数字 1 至 9", 296)
    buttons(["闭口", "微开", "A", "I", "U", "E", "O", "E03", "E08"], 40, 319, 3)
    buttons(["停止发声  0", "结束回应  R"], 50, 418, 2)
    heading("点击角色呼唤   ·   空格暂停", 461)
    heading("T 翻页   Z 撤页   Esc 退出", 486)
    let screen = panel.screen?.visibleFrame ?? panel.frame
    panel.setFrameOrigin(
      NSPoint(
        x: screen.midX - (panel.frame.width + width + 20) / 2,
        y: screen.midY - panel.frame.height / 2))
    tools.setFrameOrigin(
      NSPoint(x: panel.frame.maxX + 16, y: panel.frame.maxY - tools.frame.height))
    panel.addChildWindow(tools, ordered: .above)
    tools.orderFront(nil)
  }
  @objc private func choose(_ sender: NSButton) { selectAction(sender.tag) }
  private func selectAction(_ tag: Int) {
    switch tag {
    case 0:
      issue(.read)
      issue(.end(-1))
    case 1, 2:
      playback.invalidate(visible) { state in
        state.automatic = false
        state.held = false
        state.replay = false
        state.events.append(.read)
        state.events.append(.end(-1))
        state.manualTurn = true
        state.autoRecall = (tag == 2)
      }
    case 3: issue(.call(5))
    case 4, 51: issue(.end(-1))
    case 5: issue(.leave)
    case 6:
      playback.invalidate(visible) {
        $0.automatic = false
        $0.held = false
        $0.replay = true
        $0.events = [.leave]
        $0.manualTurn = false
        $0.autoRecall = false
      }
    case 7: playback.invalidate(visible) { $0.held.toggle() }
    case 8:
      let w: CGFloat = bounds.width > 400 ? 360 : 480
      window?.setContentSize(NSSize(width: w, height: w * 4 / 3))
    case 20...31: issue(.expression(tag - 19))
    case 40...48: issue(.voice(tag - 40, 1))
    case 50: issue(.voice(nil, 0))
    default: break
    }
  }
  override func keyDown(with event: NSEvent) {
    if event.keyCode == 53 {
      window?.close()
      return
    }
    guard let k = event.charactersIgnoringModifiers?.lowercased() else { return }
    if let i = Int(k), (0...9).contains(i) { selectAction(i == 0 ? 50 : 39 + i) }
    if let tag = ["a": 0, "t": 1, "z": 2, "c": 3, "r": 4, "d": 5, "p": 6, " ": 7, "s": 8][k] {
      selectAction(tag)
    }
  }
}
