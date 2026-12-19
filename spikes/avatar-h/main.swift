import AppKit

do {
    var seconds: Double?
    var fixed: Intent?
    var samples: URL?
    var simulateOnly = false, test = false, reduce = false
    var args = CommandLine.arguments.dropFirst().makeIterator()
    while let arg = args.next() {
        switch arg {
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
    if let directory = samples {
        try exportSamples(Renderer(), directory: directory)
    } else if simulateOnly {
        try simulate(seconds: seconds ?? 18, fixed: fixed, reduce: reduce)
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
    FileHandle.standardError.write(Data("H0: \(error)\n".utf8))
    exit(1)
}
