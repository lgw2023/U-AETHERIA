import AppKit
import CryptoKit

do {
    var probe = false, movie = false, power = false
    var avatar: URL?, key: URL?, master: URL?, output: URL?, build: URL?
    var seconds: Double?
    var fixed: Intent?
    var samples: URL?
    var simulateOnly = false, test = false, reduce = false
    var args = CommandLine.arguments.dropFirst().makeIterator()
    while let arg = args.next() {
        switch arg {
        case "--avatar", "--public-key", "--master", "--output", "--compile":
            guard let s = args.next() else { throw Failure("expected path") }
            let url = URL(fileURLWithPath: s)
            switch arg {
            case "--avatar": avatar = url
            case "--public-key": key = url
            case "--master": master = url
            case "--output": output = url
            default: build = url
            }
        #if SIGNED_STAGE
        case "--power-test": power = true
        case "--demo-bgra": movie = true
        case "--window-test": probe = true; seconds = 10
        case "--fixture":
            guard let path = args.next(), CommandLine.arguments.count == 3 else { throw Failure("fixture path") }
            try fixture(URL(fileURLWithPath:path))
            exit(0)
        #endif
        case "--seconds":
            guard let s = Double(args.next() ?? ""), s.isFinite, (0.5...86400).contains(s) else {
                throw Failure("expected duration 0.5...86400 seconds")
            }
            seconds = s
        case "--state":
            guard let state = Intent(rawValue: args.next() ?? "") else { throw Failure("unknown state") }
            fixed = state
        case "--simulate": simulateOnly = true
        case "--reduce-motion": reduce = true
        case "--samples":
            guard let path = args.next() else { throw Failure("missing samples directory") }
            samples = URL(fileURLWithPath: path, isDirectory: true)
        case "--test": test = true
        default: throw Failure("unknown argument: \(arg)")
        }
    }
    #if SIGNED_STAGE
    try require(!power || ((seconds ?? 0) >= 60 && !probe && !movie && fixed == nil &&
        !reduce && !simulateOnly && !test && build == nil && samples == nil), "power test needs >=60 s")
    try require(!movie || (!simulateOnly && !test && !probe && build == nil && samples == nil),
                "demo output requires signed playback")
    try require(!probe || (!simulateOnly && !test && build == nil && samples == nil),
                "window test requires signed playback")
    var signed: Package?
    if !test && !simulateOnly && samples == nil && build == nil && avatar == nil && key == nil,
       let root = Bundle.main.executableURL?.deletingLastPathComponent() {
        avatar = root.appendingPathComponent("qiguang-h01.avatar")
        key = root.appendingPathComponent("h01.x963")
    }
    if let project = build {
        guard let file = avatar, let pin = key, !test && !simulateOnly && samples == nil else {
            throw Failure("use --compile PROJECT --avatar FILE --public-key NEW_PIN")
        }
        let bytes = try Package.compile(project)
        let privateKey = P256.Signing.PrivateKey()
        let pinBytes = privateKey.publicKey.x963Representation
        let signature = try privateKey.signature(for: bytes).derRepresentation
        let pkg = try Package(bytes,signature:signature,trusted:pinBytes)
        let gpu = try Renderer()
        let stage = try StageRenderer(pkg,device:gpu.device)
        _ = try stage.render(gpu.queue,Pose())
        try bytes.write(to:file,options:.withoutOverwriting)
        try signature.write(to:file.appendingPathExtension("sig"),options:.withoutOverwriting)
        try pinBytes.write(to:pin,options:.withoutOverwriting)
        print("compiled \(pkg.stage.images.count) planes, \(stage.allocated) bytes resident")
        exit(0)
    }
    if avatar != nil || key != nil || master != nil || output != nil {
        guard let file = avatar, let pin = key, !simulateOnly && samples == nil else {
            throw Failure("signed mode requires --avatar FILE --public-key PIN")
        }
        let bytes = try snapshot(file,96*MiB)
        signed = try Package(bytes,signature:snapshot(file.appendingPathExtension("sig"),128),
                             trusted:snapshot(pin,65))
        if test { try rejectionTests(bytes) }
    }
    if let pkg = signed {
        let gpu = try Renderer()
        let stage = try StageRenderer(pkg,device:gpu.device)
        if let master = master, let output = output {
            try audit(stage,pkg,gpu.queue,master,output)
            exit(0)
        }
        try require(master == nil && output == nil && !test,"expected --master PNG --output DIR")
        let first = try stage.render(gpu.queue,Pose())
        try require(first.rgba.contains { $0 != 0 },"empty first frame")
        gpu.signedStage = stage
        if movie {
            guard stage.rig != nil else { throw Failure("expected signed skin") }
            try exportDemo(gpu,stage.stage)
            exit(0)
        }
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let host = try Desktop(gpu,stage,duration:seconds,fixed:fixed,reduce:reduce,probe:probe,power:power)
        host.start()
        withExtendedLifetime(host) { app.run() }
        exit(0)
    }
    #else
    try require(avatar == nil && key == nil && master == nil && output == nil && build == nil,
                "build with --signed to use packages")
    #endif
    if let directory = samples {
        try exportSamples(Renderer(), directory: directory)
    } else if simulateOnly {
        #if SIGNED_STAGE
        try simulateLife(seconds: seconds ?? 18, fixed: fixed, reduce: reduce)
        #else
        try simulate(seconds: seconds ?? 18, fixed: fixed, reduce: reduce)
        #endif
    } else if test {
        try tests(Renderer())
    } else {
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        let host = try Host(Renderer(), duration: seconds, fixed: fixed, reduce: reduce)
        host.start()
        withExtendedLifetime(host) { app.run() }
    }
} catch {
    FileHandle.standardError.write(Data("HPreview: \(error)\n".utf8))
    exit(1)
}
