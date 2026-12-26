import AppKit
import Metal

#if NATIVE_LIBRARIES
func nativeLibrary(_ device: MTLDevice, _ file: URL) throws -> MTLLibrary {
    let library = file.deletingPathExtension().appendingPathExtension("metallib")
    let bytes = try snapshot(library, 8*MiB)
    try require(shaderPins[library.lastPathComponent] == digest(bytes), "unverified Metal library")
    return try device.makeLibrary(data: bytes.withUnsafeBytes { DispatchData(bytes: $0) })
}
#endif

// A candidate cannot reach the window until the exact signed snapshot decodes,
// fits its budget and produces a nonempty Metal frame on the host device.
@objc(HNativeStage) final class NativeStage: NSObject {
    private let renderer: StageRenderer?
    #if NATIVE_SCENES
    private var scene: SceneSlot?
    // exec replaces the address space without invoking atexit handlers.
    @objc static func retireSnapshots() { WorkMedia.retireProcess() }
    @objc var fullScene: Bool { scene != nil }
    @objc var hasHold: Bool { scene?.hybrid.hasHold ?? false }
    @objc var holdLoadFailed: Bool { scene?.hybrid.holdLoadFailed ?? false }
    @objc var holdingBook: Bool { scene?.hybrid.holdingBook ?? false }
    @objc var sceneCrossings: Int { scene?.hybrid.crossings ?? 0 }
    @objc var sceneFold: Double { scene?.hybrid.actor.reader.fold ?? 0 }
    @objc var sceneBuffer: Int { scene?.hybrid.transientSize ?? 0 }
    @objc var sceneCharged: Int { scene?.hybrid.charged ?? 0 }
    @objc var sceneMarkErrors: Int { scene?.hybrid.actor.reader.markErrors ?? 0 }
    @objc var hasWork: Bool { scene?.hybrid.hasWork ?? false }
    @objc var wearingWork: Bool { scene?.hybrid.body.work ?? false }
    @objc var sceneEdge: Int { scene?.hybrid.edge ?? 0 }
    @objc var scenePose: Int { scene?.hybrid.state.rawValue ?? -1 }
    @objc var sceneVoice: Int {
        guard let scene, scene.hybrid.actor.pose.mouth > 0 else { return 0 }
        return scene.hybrid.actor.affect.phoneme
    }
    @objc var sceneFace: Int { scene?.expression ?? 0 }
    @objc var scenePeak: Int { scene?.peak ?? 0 }
    @objc var focusReading: Bool {
        get { scene?.hybrid.actor.reader.automaticPages == false }
        set { scene?.hybrid.actor.reader.automaticPages = !newValue }
    }
    @objc var scenePage: Double { scene?.hybrid.actor.reader.turn ?? 0 }
    @objc var canCloseBook: Bool { scene?.canCloseBook ?? false }
    @objc var canCloseAfterPage: Bool { scene?.canCloseAfterPage ?? false }
    @objc var closingAfterPage: Bool { scene?.closingAfterPage ?? false }
    @objc var canReopenBook: Bool { scene?.canReopenBook ?? false }
    @objc var hasReadingBookmark: Bool { scene?.hybrid.actor.reader.hasBookmark ?? false }
    @objc var readingRestores: Int { scene?.hybrid.actor.reader.restores ?? 0 }
    @objc var autoPausedReading: Bool {
        get { scene?.autoPausedReading ?? false }
        set { scene?.autoPausedReading = newValue }
    }
    @objc func selectScene(_ tag: Int) {
        scene?.select(tag)
        nextFrame = 0
    }
    #endif
    @objc let queue: MTLCommandQueue
    private var life = Life(seed:UInt64.random(in:1...UInt64.max))
    private var signals = NativeSignals()
    private var last: Double?, pose: Pose?, inviteStart: Double?
    @objc private(set) var pulse = 0.0
    @objc private(set) var nextFrame = 0.0
    @objc private(set) var reduced = false
    @objc private(set) var intent = Intent.idle.rawValue
    @objc var speechEnergy: Double { life.speechEnergy }
    @objc var mouth: Double { pose?.mouth ?? 0 }
    @objc var footprint: Int {
        #if NATIVE_SCENES
        if let scene { return Budget.target + scene.reserve }
        #endif
        return renderer?.resident ?? 0
    }

    @objc(initWithFile:device:)
    init?(file: URL, device: MTLDevice) {
        do {
            guard file.isFileURL, file.pathExtension == "avatar"
                else { return nil }
            let bytes = try snapshot(file,96*MiB)
            guard bytes.prefix(8) == Package.magic else { return nil }
            let sig = try snapshot(file.appendingPathExtension("sig"),128)
            let pkg = try Package(bytes,signature:sig,trusted:buildPin)
            #if NATIVE_SCENES
            var location = ProcessInfo.processInfo.environment["AETHERIA_H_SCENE_ROOT"]
            #if COMPANION
            let args = UserDefaults.standard.volatileDomain(forName:UserDefaults.argumentDomain)
            location = args["sceneRoot"] as? String ?? location ??
                Bundle.main.bundleURL.deletingLastPathComponent().appendingPathComponent("scene").path
            #endif
            if let path = location,
               (path as NSString).isAbsolutePath,
               digest(bytes) == "c06bbfbdd041b3f1870350c4d00720ce5af85fd9604d5b6ad9492d56f01f552c",
               digest(buildPin) == "c0076fa5a542d3797371096ed1f730dc36acae1696e4eece77e02beffb0aabef" {
                do {
                    let slot = try autoreleasepool { try SceneSlot(pkg,URL(fileURLWithPath:path),device) }
                    scene = slot
                    renderer = nil
                    queue = slot.hybrid.player.queue
                    super.init()
                    return
                } catch {
                    NSLog("H scene unavailable, retaining signed H01")
                }
            }
            #endif
            guard let q = device.makeCommandQueue(maxCommandBufferCount: 4) else { return nil }
            let renderer = try StageRenderer(pkg,device:device)
            self.renderer = renderer
            guard renderer.rig != nil else { return nil }
            queue = q
            let first = try renderer.render(q,Pose(),animated:true)
            _ = try first.bounds()
        } catch { return nil }
        super.init()
    }

    @objc func reset() {
        #if NATIVE_SCENES
        scene?.reset()
        #endif
        signals = NativeSignals()
        life = Life(seed:UInt64.random(in:1...UInt64.max))
        pose = nil
        last = nil
        inviteStart = nil
        pulse = 0
        nextFrame = 0
    }

    @objc(encode:at:packet:invite:tap:pointer:cancel:energy:viseme:reduce:)
    func encode(_ texture: MTLTexture, at t: Double, packet: NSDictionary?, invite: Bool,
                tap: Bool, pointer: NSValue?, cancel: Bool, energy: NSNumber?, viseme: Int, reduce: Bool) -> MTLCommandBuffer? {
        guard let cmd = queue.makeCommandBuffer(),
              let surface = texture.makeTextureView(pixelFormat:Renderer.format) else { return nil }
        if let last, signals.quiet(t), !reduced, t-last <= 1.1 {
            // A planned neutral hold is not a suspension. Advance the same springs
            // without replaying a tap, speech, or a retired Core command.
            var cursor = last
            while t-cursor > 0.05 {
                cursor += 1.0/30
                _ = life.step(cursor,Signal(state:.idle,gaze:nil),reduce:false)
            }
        } else if let last = last, t-last > 0.25 && !reduced {
            // Drop physics time, keep the current command's audio authority.
            life = Life(seed:UInt64.random(in:1...UInt64.max))
            pose = nil
            inviteStart = nil
        }
        let point = pointer.map { SIMD2<Double>($0.pointValue.x,$0.pointValue.y) }
        let input = signals.input(packet,at:t,invite:invite,energy:energy?.doubleValue,tap:tap,pointer:point,cancel:cancel)
        intent = input.state.rawValue
        var raw = life.step(t,input,reduce:reduce)
        if let style = packet?["style"] as? NSDictionary {
            switch style["state"] as? String {
            case "settled": raw.breath *= 0.8; raw.shoulders *= 0.8
            case "engaged": raw.brow += 0.08
            case "fading": raw.head *= 0.8; raw.brow *= 0.8
            default: break
            }
        }
        // Only Motion.accept can admit a turn expression. Keep speech independent.
        if input.state == .idle || input.state == .speaking {
            switch packet?["turnExpression"] as? String {
            case "happy": raw.smile = 0.64
            case "warm_laugh": raw.smile = 0.85; raw.brow += 0.24
            case "surprised": raw.brow += 0.62
            case "shy": raw.smile = 0.45; raw.nod += 0.16
            case "pout", "annoyed": raw.brow -= 0.42; raw.smile = 0
            case "serious": raw.brow -= 0.28; raw.smile = 0
            case "sad": raw.nod += 0.22; raw.brow -= 0.18; raw.smile = 0
            case "comfort": raw.smile = 0.34; raw.head -= 0.008
            default: break
            }
        }
        #if NATIVE_SCENES
        if let scene {
            do {
                try scene.encode(cmd,surface,t,input,packet,energy:life.speechEnergy,viseme:viseme,
                                 reduced:reduce,quiet:signals.quiet(t))
            } catch { return nil }
            pulse = scene.invitation
            reduced = reduce
            nextFrame = scene.next
            pose = scene.hybrid.actor.pose
            last = t
            return cmd
        }
        #endif
        guard let renderer else { return nil }
        var p = reduce ? Pose() : renderer.stage.bounded(raw,previous:pose,dt:t-(last ?? t))
        if input.state != .speaking || input.speechEnergy == 0 { p.mouth = 0 }
        if reduce && input.state == .invite { p.smile = renderer.stage.limit(0.6,"mouth") }
        // Never witness a residual smile from the preceding touch.
        if input.state == .invite {
            if inviteStart == nil { inviteStart = t }
            pulse = reduce || t-(inviteStart ?? t) >= 0.05 ? p.smile : 0
        } else {
            inviteStart = nil
            pulse = 0
        }
        do { try renderer.present(cmd,surface,p) } catch { return nil }
        reduced = reduce
        let quiet = signals.quiet(t) && packet?["turnExpression"] as? String == nil
        // Keep the close/open trajectory, including double blinks, while
        // avoiding GPU submissions for the neutral interval between them.
        let hold = life.blinkWindow ? 1.0/15 : min(1.0, life.untilBlink)
        nextFrame = reduce ? .infinity : t + (quiet ? hold : 0)
        pose = p
        last = t
        return cmd
    }
}
