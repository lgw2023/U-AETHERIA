import AppKit
import Metal

// A candidate cannot reach the window until the exact signed snapshot decodes,
// fits its budget and produces a nonempty Metal frame on the host device.
@objc(HNativeStage) final class NativeStage: NSObject {
    private let renderer: StageRenderer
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
    @objc var footprint: Int { renderer.resident }

    @objc(initWithFile:device:)
    init?(file: URL, device: MTLDevice) {
        do {
            guard file.isFileURL, file.pathExtension == "avatar", let q = device.makeCommandQueue()
                else { return nil }
            let bytes = try snapshot(file,96*MiB)
            guard bytes.prefix(8) == Package.magic else { return nil }
            let sig = try snapshot(file.appendingPathExtension("sig"),128)
            let pkg = try Package(bytes,signature:sig,trusted:buildPin)
            renderer = try StageRenderer(pkg,device:device)
            guard renderer.rig != nil else { return nil }
            queue = q
            let first = try renderer.render(q,Pose(),animated:true)
            _ = try first.bounds()
        } catch { return nil }
        super.init()
    }

    @objc func reset() {
        signals = NativeSignals()
        life = Life(seed:UInt64.random(in:1...UInt64.max))
        pose = nil
        last = nil
        inviteStart = nil
        pulse = 0
        nextFrame = 0
    }

    @objc(encode:at:packet:invite:tap:pointer:cancel:energy:reduce:)
    func encode(_ texture: MTLTexture, at t: Double, packet: NSDictionary?, invite: Bool,
                tap: Bool, pointer: NSValue?, cancel: Bool, energy: NSNumber?, reduce: Bool) -> MTLCommandBuffer? {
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
        let hold = life.blinkWindow ? 0.05 : min(0.8, life.untilBlink)
        nextFrame = reduce ? .infinity : t + (quiet ? hold : 0)
        pose = p
        last = t
        return cmd
    }
}
