import Foundation
import Metal
import CryptoKit

// Cold wardrobe and page data must survive a source replacement, but do
// not need dirty, anonymous pages between uploads. Map our own unlinked
// snapshot, never the mutable sibling file. Fall back to the verified bytes
// if temporary storage is unavailable.
func coldStorage(_ parts: Data...) -> Data {
    coldStorage(parts, minimum: 256*1024) ?? (parts.count == 1 ? parts[0] : parts.reduce(Data(), +))
}

// Optional overlays can require a read-only mapping even for very sparse art.
func coldStorage(_ parts: [Data], minimum: Int) -> Data? {
    let size = parts.reduce(0) { $0 + $1.count }
    guard size >= minimum, let file = tmpfile() else { return nil }
    defer { fclose(file) }
    for part in parts {
        let written = part.withUnsafeBytes { fwrite($0.baseAddress, 1, part.count, file) }
        guard written == part.count else { return nil }
    }
    guard fflush(file) == 0,
          let address = mmap(nil, size, PROT_READ, MAP_PRIVATE, fileno(file), 0),
          address != MAP_FAILED else { return nil }
    return Data(bytesNoCopy: address, count: size, deallocator: .unmap)
}

// One renderer owns the signed face, seated/standing wardrobe and video decoder.
// The window supplies one command at a time. Never keep a second H01 renderer.
final class SceneSlot {
    static let width = 448, height = 776
    static let pool = 24 * MiB
    let hybrid: Hybrid
    let reserve: Int
    private var clock = 0.0
    private var fallbackEnergy = 0.0
    private var command: Int?
    private var lastPulse: NSNumber?
    private var memoryUntil = 0.0
    private var moving = false
    private var inviting = false
    private var goal = Destination.stand
    var autoPausedReading = false
    private(set) var speaking = false
    var canCloseBook: Bool { hybrid.canCloseBook }
    var canCloseAfterPage: Bool { hybrid.canCloseAfterPage }
    var closingAfterPage: Bool { hybrid.closingAfterPage }
    var canReopenBook: Bool { !speaking && hybrid.canReopenBook }
    private(set) var peak = 0
    private(set) var invitation = 0.0
    private(set) var expression = 1
    private(set) var next = 0.0

    // Approved V01–V17, V05 page atlas and stool. No executable or shader is
    // read from this directory. The independent package issuers are pinned too.
    private static func mediaDigest(_ file: URL, _ cap: Int) throws -> String {
        let fd = open(file.path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC)
        guard fd >= 0 else { throw Failure("missing scene media") }
        defer { close(fd) }
        var info = stat()
        try require(fstat(fd, &info) == 0 && info.st_mode & S_IFMT == S_IFREG &&
                    info.st_size > 0 && info.st_size <= cap, "invalid scene media")
        var hash = SHA256(), total = 0
        var bytes = [UInt8](repeating: 0, count: min(cap, 256*1024))
        while true {
            let count = bytes.withUnsafeMutableBytes { read(fd, $0.baseAddress, $0.count) }
            if count == 0 { break }
            if count < 0 && errno == EINTR { continue }
            total += count
            try require(count > 0 && total <= info.st_size, "scene media changed")
            bytes.withUnsafeBytes { hash.update(bufferPointer: UnsafeRawBufferPointer(rebasing: $0[..<count])) }
        }
        try require(total == info.st_size, "short scene media")
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private static func validateMedia(_ root: URL) throws {
        var inventory = Data()
        for n in 1...17 where n != 5 {
            for ext in ["json","mov"] {
                let name = String(format:"V%02d.",n) + ext
                let hash = try mediaDigest(root.appendingPathComponent(name),ext == "mov" ? 12*MiB : 4096)
                inventory.append(contentsOf:hash.utf8)
            }
        }
        for name in ["V05.bin","stool.bin"] {
            inventory.append(contentsOf:try mediaDigest(root.appendingPathComponent(name),7*MiB).utf8)
        }
        try require(digest(inventory) == "aa67d58443db35280751d233fbe76005b1ea6000fd65bdce2e9ab97d59b4ddac","scene media revision")
    }

    init(_ package: Package, _ root: URL, _ device: MTLDevice) throws {
        func art(_ n: Int) -> URL { root.appendingPathComponent("bundle/\(n)") }
        func pin(_ n: Int) -> URL { root.appendingPathComponent("pin/\(n)") }
        try require(device.name == "Apple M4","unqualified decoder profile")
        try Self.validateMedia(root)
        let player = try autoreleasepool { () throws -> StageH6 in
            let face = try Painted.load(art(1).path,pin(1).path,package.stage)
            _ = try BookScene.open(art(2),pin(2),package.stage)
            let turn = try TurnArt.read(art(3),pin(3),art(2))
            let player = try StageH6(package,face)
            try require(player.queue.device.registryID == device.registryID,"scene device")
            player.turn = try TurnPass(player,turn)
            return player
        }
        malloc_zone_pressure_relief(nil, 0)
        let data = try Atlas.read(art(4),pin(4),art(3))
        let body = try Wardrobe(player,data,Seat(art(5),pin(5)))
        hybrid = try Hybrid(player,body,root)
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.bgra8Unorm,
            width:Self.width,height:Self.height,mipmapped:false)
        d.storageMode = .private
        d.usage = [.renderTarget,.shaderRead,.shaderWrite]
        // Both pointer surfaces plus the transient invitation readback.
        reserve = 2*Budget.aligned(device.heapTextureSizeAndAlign(descriptor:d).size)
            + Budget.aligned(device.heapBufferSizeAndAlign(length:Self.width*Self.height*4,options:.storageModeShared).size)
        try require(Hybrid.ceiling == Budget.target && reserve+Budget.target <= Self.pool,"scene surfaces")
        try autoreleasepool {
            d.storageMode = .shared
            guard let trial = device.makeTexture(descriptor:d),
                  let view = trial.makeTextureView(pixelFormat:Renderer.format),
                  let cmd = player.queue.makeCommandBuffer() else { throw Failure("scene trial") }
            try hybrid.render(cmd,view,ticks:2)
            cmd.commit()
            cmd.waitUntilCompleted()
            try require(cmd.status == .completed,"scene first frame")
            var bytes = [UInt8](repeating:0,count:Self.width*Self.height*4)
            bytes.withUnsafeMutableBytes { p in
                trial.getBytes(p.baseAddress!,bytesPerRow:Self.width*4,
                    from:MTLRegionMake2D(0,0,Self.width,Self.height),mipmapLevel:0)
            }
            try require(stride(from:3,to:bytes.count,by:4).contains { bytes[$0] > 128 },"empty scene")
        }
        try account()
    }

    private func account() throws {
        peak = max(peak,hybrid.body.high,hybrid.charged)
        try require(peak <= Budget.target && peak + reserve <= Self.pool,"scene peak")
    }

    func select(_ tag: Int) {
        guard (hybrid.hasHold && (tag == 11 || tag == 19)) || [10,12,13,14,15,16,17,18,21,70,71,72,74].contains(tag) ||
              (hybrid.hasWork && (77...79).contains(tag)) else { return }
        if tag == 18 && speaking { return }
        command = tag
        next = 0
    }

    func reset() {
        // Rebinding retires the previous user's face, gaze and audio immediately.
        restartFace()
        hybrid.tracker = Tracking()
        hybrid.actor = Acting()
        inviting = false
        lastPulse = nil
        memoryUntil = 0
        clock = 0
        fallbackEnergy = 0
        invitation = 0
        autoPausedReading = false
        speaking = false
        select(74)
    }

    // Hybrid switches the mixer only on an expression ID change. Prime the
    // current ID as well so two consecutive invites cannot reuse an old smile.
    private func restartFace() {
        hybrid.mixer = Mixer()
        if hybrid.expression == 6 { hybrid.mixer.select(.E06) }
        else if hybrid.expression != 1 { hybrid.mixer.painted(hybrid.expression) }
    }

    private func face(_ phase: Intent, _ label: String?, _ t: Double) -> Int {
        switch phase {
        case .invite, .touch: return 2
        case .listening: return 5
        case .thinking: return 6
        case .speaking, .idle:
            if t < memoryUntil { return 4 }
            switch label {
            case "happy": return 2
            case "warm_laugh": return 3
            case "surprised": return 8
            case "shy": return 9
            case "pout", "annoyed": return 7
            case "serious": return 11
            case "sad", "comfort": return 10
            default: return phase == .speaking ? 5 : 1
            }
        }
    }

    func encode(_ cmd: MTLCommandBuffer, _ out: MTLTexture, _ t: Double, _ signal: Signal,
                _ packet: NSDictionary?, energy: Double, viseme: Int, reduced: Bool, quiet: Bool) throws {
        if packet == nil { memoryUntil = 0 }
        let entering = signal.state == .invite && !inviting
        inviting = signal.state == .invite
        if entering { restartFace() }
        if let seq = packet?["sequence"] as? NSNumber, seq != lastPulse,
           (packet?["memoryCommittedPulse"] as? Bool) == true {
            lastPulse = seq
            memoryUntil = t + 0.9
        }
        let sounding = signal.state == .speaking && energy > 0
        speaking = sounding
        let active = signal.state != .idle
        if (active || reduced) && moving { command = 74 }
        if signal.state == .touch && command == nil && !reduced && hybrid.canCloseBook {
            autoPausedReading = false
            command = 17
        }
        if let tag = command {
            command = nil
            moving = (70...72).contains(tag) && !reduced && !active
            switch tag {
            case 15, 18: goal = .read
            case 16, 21: break
            case 17:
                if hybrid.state == .read || hybrid.edge == 3 { goal = hybrid.hasHold ? .read : .sit }
                else if hybrid.state == .rest { goal = .sit }
            default: goal = Destination(rawValue:tag-10) ?? .stand
            }
            hybrid.command(moving || tag < 70 || tag >= 77 ? tag : 74)
        }
        if hybrid.listeningHold && hybrid.state == .sit { goal = .sit }
        if hybrid.edge == 9 { moving = false }
        let dt = entering || clock == 0 || t-clock > 1 ? 1.0/60 : max(0,t-clock)
        let ticks = Int((dt*120).rounded())
        clock = t
        expression = face(signal.state,packet?["turnExpression"] as? String,t)
        // SpeechShape and Painted.speech share slots 1 (parted), 2...6 (A I U E O).
        // Smooth only the energy fallback. Explicit silence bypasses the filter.
        if !sounding || fallbackEnergy == 0 { fallbackEnergy = sounding ? energy : 0 }
        else { fallbackEnergy += (energy - fallbackEnergy) * (1 - exp(-32 * dt)) }
        let voice = !sounding ? 0 : (1...6).contains(viseme) ? viseme : min(6,1+Int(fallbackEnergy*6))
        try hybrid.render(cmd,out,ticks:max(1,ticks),expression:expression,voice:voice,
                          point:signal.gaze,reduced:reduced)
        try account()
        // No presentation claim while a movie, neutral transition or prior face is visible.
        let shown = hybrid.actor.affect
        invitation = signal.state == .invite && hybrid.edge == 0 && shown.plate == 2 ? shown.amount : 0
        let resting = hybrid.holdingBook && hybrid.actor.reader.action == .answer &&
            hybrid.actor.reader.interaction && !speaking && signal.state == .idle
        let still = quiet && !moving && !hybrid.changing && hybrid.state == goal && hybrid.edge == 0 &&
            expression == 1 && (resting || (!hybrid.actor.reader.active && hybrid.state == .stand))
        next = t + (still ? 0.8 : 0)
    }

    deinit { _ = hybrid.close() }
}
