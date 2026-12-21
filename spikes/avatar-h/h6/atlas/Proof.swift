import Foundation

// Extra proof frames stay in the private output directory. Drive the very same
// renderer used by the window, without touching the desktop or screen capture.
func artProof(_ p: Package, _ art: Painted, _ out: URL) throws {
    try FileManager.default.createDirectory(at:out,withIntermediateDirectories:false)
    let r = try autoreleasepool { try StageH6(p,art) }
    func save(_ pixels: Pixels, _ name: String) throws {
        try pixels.encode().write(to:out.appendingPathComponent(name+".png"))
    }
    try r.checkVerticalMesh()
    let rest = try r.sample(Pose(),Affect())
    let closed = try r.sample(Pose(blink:1),Affect())
    for n in 1...12 {
        var a = Affect()
        if n == 6 { a = Emotion.E06.target }
        else if n != 1 {
            var m = Mixer()
            m.painted(n)
            m.advance(1)
            a = m.current
        }
        let name = String(format:"E%02d",n)
        try save(r.sample(Pose(),a),name)
        try save(r.sample(Pose(),a,width:300),name+"-300")
        let blink = try r.sample(Pose(blink:1),a)
        for area in [[408,532,160,79],[611,532,160,79]] {
            try require(blink.crop(area).rgba == closed.crop(area).rgba,"blink override "+name)
        }
        if n == 9 {
            var dry = a
            dry.blush = 0
            let plain = try r.sample(Pose(),dry)
            try save(plain,"dry")
            dry.blush = 0.5
            let half = try r.sample(Pose(),dry)
            try save(half,"half")
            let full = try r.sample(Pose(),a)
            // Track the first dark pixel along the inner upper lash in
            // native coordinates, excluding the intentional outer spikes.
            var ridge = [Int]()
            for x in 655...690 {
                guard let y = (530...570).first(where: { full.rgba[4*($0*full.w+x)+1] < 90 })
                    else { throw Failure("missing lash") }
                ridge.append(y)
            }
            try require(ridge.allSatisfy { (554...563).contains($0) }
                        && zip(ridge,ridge.dropFirst()).allSatisfy { abs($0-$1) <= 1 },"E09 lash ridge")
            print("E09 ridge",ridge)
            var neutral = a
            neutral.gazeX = 0
            neutral.gazeY = 0
            for gaze in [SIMD2<Double>.zero, SIMD2(-0.35,0.2), SIMD2(0.8,-0.6)] {
                var tracked = a
                tracked.trackedGaze = gaze
                let expected = try r.sample(Pose(x:gaze.x,y:gaze.y),neutral)
                let actual = try r.sample(Pose(),tracked)
                try require(actual.rgba == expected.rgba && actual.rgba != full.rgba,"preset leaked")
            }
            try save(blink,"E09-blink")
            var changed = 0
            for i in plain.rgba.indices where plain.rgba[i] != full.rgba[i] {
                changed += 1
                try require(abs(2*Int(half.rgba[i])-Int(plain.rgba[i])-Int(full.rgba[i])) <= 2,"blush opacity")
            }
            try require(changed > 0,"empty blush")
            let left = try r.sample(Pose(x:-1,y:-1),a)
            let right = try r.sample(Pose(x:1,y:1),a)
            try save(left,"gazeMinus")
            try save(right,"gazePlus")
            for key in ["eyeL","eyeR"] {
                let region = p.stage.regions[key]!
                let mask = p.planes[region.mask]!
                let one = left.crop(region.rect), two = right.crop(region.rect)
                var count = 0
                for i in 0..<mask.w*mask.h {
                    let span = 4*i..<4*i+4
                    if one.rgba[span] == two.rgba[span] { continue }
                    try require(mask.rgba[4*i] != 0,"gaze escaped")
                    count += 1
                }
                try require(count > 0,"fixed pupil")
                print("gaze",key,count)
            }
        }
    }
    if r.hasSpeech {
        var distinct = Set<String>()
        for (i,slot) in Painted.speech.enumerated() {
            let face = Affect(plate:2,amount:1,phoneme:i)
            let image = try r.sample(Pose(mouth:1),face)
            let lip = image.crop([530,677,115,55])
            distinct.insert(digest(Data(lip.rgba)))
            try save(image,"slot-"+slot)
        }
        try require(distinct.count == 9,"duplicate mouth")
    }
    for n in 0..<60 {
        var m = Mixer()
        m.painted(n%2 == 0 ? 3:8)
        m.advance(0.48)
        m.beginSpeech()
        m.energy(0.75)
        var speaking = m.current
        if r.hasSpeech { speaking.phoneme = n%7 }
        let prior = try r.sample(Pose(mouth:m.speech),speaking)
        m.interrupt()
        m.energy(1)
        let silent = try r.sample(Pose(mouth:m.speech),m.current)
        try require(m.speech == 0 && m.current.amount == 1 && silent.crop([530,677,115,55]).rgba ==
                    rest.crop([530,677,115,55]).rgba && prior.crop([400,490,384,120]).rgba ==
                    silent.crop([400,490,384,120]).rgba,"interruption")
        m.advance(0.7)
        try require(m.current == Affect(),"decay")
    }
    print("PASS natural blink, gaze, blush, 60 interruptions, speech",r.hasSpeech,r.resident)
}
