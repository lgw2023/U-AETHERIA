import Foundation

// Build the permitted set from the signed masks and independent anatomical extents.
// Any output pixel touching no permitted texel must match the neutral render exactly.
private struct Protection {
    let w: Int
    var allowed: [Bool]

    init(_ p: Package) {
        w = p.stage.canvas.width
        allowed = Array(repeating:false,count:w*p.stage.canvas.height)
        for area in p.stage.regions.values {
            let mask = p.planes[area.mask]!
            for y in 0..<mask.h {
                for x in 0..<mask.w where mask.rgba[4*(y*mask.w+x)+3] > 0 {
                    allowed[(area.rect[1]+y)*w+area.rect[0]+x] = true
                }
            }
        }
        for x in [490,677] {
            for y in 490...528 {
                for i in x-50...x+50 { allowed[y*w+i] = true }
            }
        }
        for (cx,cy) in [(505,641),(670,638)] {
            for y in cy-31...cy+31 {
                for x in cx-57...cx+57 {
                    if (x-cx)*(x-cx)*961+(y-cy)*(y-cy)*3249 < 961*3249 { allowed[y*w+x] = true }
                }
            }
        }
    }

    func check(_ a: Pixels, _ base: Pixels) throws -> Int {
        var count = 0
        for i in 0..<a.w*a.h {
            let j = i*4
            if a.rgba[j+3] != base.rgba[j+3] { throw Failure("alpha at \(i)") }
            if a.rgba[j] == base.rgba[j] && a.rgba[j+1] == base.rgba[j+1]
                && a.rgba[j+2] == base.rgba[j+2] { continue }
            let x = i%a.w, y = i/a.w
            if a.w == w && allowed[i] { count += 1; continue }
            let u = (Double(x)+0.5)*Double(w)/Double(a.w)-0.5
            let v = (Double(y)+0.5)*Double(w)/Double(a.w)-0.5
            let k = Int(v)*w+Int(u)
            guard a.w != w && k+w+1 < allowed.count &&
                    (allowed[k] || allowed[k+1] || allowed[k+w] || allowed[k+w+1])
                else { throw Failure("protected pixel \(x),\(y) at \(a.w)") }
            count += 1
        }
        return count
    }
}

private func eyes(_ image: Pixels) -> [UInt8] {
    image.crop([408,532,363,80]).rgba
}

private func lips(_ image: Pixels) -> [UInt8] {
    image.crop([530,677,115,55]).rgba
}

private func mechanics(_ r: StageH6, _ p: Package, _ neutral: Pixels) throws {
    let shut = try r.sample(Pose(blink:1),Affect())
    for emotion in Emotion.allCases {
        let a = try r.sample(Pose(x:1,y:-1,blink:1),emotion.target)
        try require(eyes(a) == eyes(shut),"natural closure overridden: "+emotion.rawValue)
    }
    let smile = try r.sample(Pose(),Emotion.E04.target)
    try require(eyes(smile) != eyes(shut),"missing crescent")
    // Vary gaze without changing the lid pose. Even an intermediate
    // smile arc must not pull iris colour outside the signed aperture.
    func checkIris(_ affect: Affect, _ blink: Double) throws {
        let a = try r.sample(Pose(x:-1,y:-1,blink:blink),affect)
        let b = try r.sample(Pose(x:1,y:1,blink:blink),affect)
        for side in ["eyeL","eyeR"] {
            let area = p.stage.regions[side]!, mask = p.planes[area.mask]!
            let first = a.crop(area.rect), second = b.crop(area.rect)
            for i in 0..<mask.w*mask.h where mask.rgba[i*4] == 0 {
                let range = i*4..<i*4+4
                try require(first.rgba[range] == second.rgba[range],"iris escaped during warp")
            }
        }
    }
    for e in Emotion.allCases {
        for b in [0.0,0.5,1.0] { try autoreleasepool { try checkIris(e.target,b) } }
    }
    for i in 1..<10 {
        try autoreleasepool { try checkIris(Affect().toward(Emotion.E04.target,Double(i)/10),0) }
    }
    for side in ["eyeL","eyeR"] {
        let area = p.stage.regions[side]!
        let mask = p.planes[area.mask]!
        let base = neutral.crop(area.rect)
        for x in [-1.0,1.0] {
            for y in [-1.0,1.0] {
                let gaze = try r.sample(Pose(x:x,y:y),Affect()).crop(area.rect)
                try require(gaze.rgba != base.rgba,"missing gaze")
                for i in 0..<mask.w*mask.h where mask.rgba[i*4] == 0 {
                    let range = i*4..<i*4+4
                    try require(gaze.rgba[range] == base.rgba[range],"iris escaped aperture")
                }
            }
        }
    }
    var mix = Mixer()
    for i in 0..<60 {
        mix.select(Emotion.allCases[i%9])
        mix.advance(0.12)
        mix.beginSpeech()
        mix.energy(0.8)
        let before = mix.current
        mix.interrupt()
        mix.energy(1)
        try require(mix.speech == 0 && mix.current == before,"stale energy or premature decay")
        mix.advance(0.7)
        try require(mix.current == Affect(),"incomplete cancellation")
    }
    try require(r.resident <= 33*MiB/2,"H6 target")
    print("PASS closed lash priority, iris bounds, 60 mixer cancellations, allocation")
}

func audit(_ r: StageH6, _ p: Package, _ master: URL, _ out: URL) throws {
    let reference = try Pixels(snapshot(master,16*MiB),width:1152,height:1536)
    let neutral = try r.sample(Pose(),Affect())
    try require(neutral.rgba == reference.rgba,"master mismatch")
    try FileManager.default.createDirectory(at:out,withIntermediateDirectories:false)
    let gate = Protection(p)
    if r.painted {
        try paintedAudit(r,p,neutral,gate,out)
        return
    }
    try mechanics(r,p,neutral)
    let sizes = [180,300,360,600,720]
    let rests = try sizes.map { try r.sample(Pose(),Affect(),width:$0) }
    func save(_ pixels: Pixels, _ name: String) throws {
        try pixels.encode().write(to:out.appendingPathComponent(name+".png"))
    }
    try save(neutral,"neutral")
    try save(r.sample(Pose(blink:1),Affect()),"blink")
    var trace = Data()
    let encoder = JSONEncoder()
    encoder.outputFormatting = .sortedKeys
    struct Record: Encodable {
        let scene, frame: Int
        let pose: Pose
        let affect: Affect
    }
    var targets = Set<String>()
    for scene in Score.titles.indices {
        let id = scene < 9 ? Emotion.allCases[scene].rawValue : (scene == 9 ? "blink" : "interrupt")
        let checkpoints = scene == 9 ? [0,60,65,67,72,80,155] :
            (scene == 10 ? [0,52,65,89,90,105,132,155] : ([0,4,8].contains(scene) ? [0,17,21,25,28,31,35,38,67,117,130,155] : [0,67,155]))
        var score = Score()
        var before = Affect()
        var latest = neutral
        var previous = Pose()
        for frame in 0..<Score.frames {
            try autoreleasepool {
                score.step(scene,frame)
                let pose = score.pose, a = score.mix.current
                trace.append(try encoder.encode(Record(scene:scene,frame:frame,pose:pose,affect:a)))
                trace.append(10)
                let snapshot = checkpoints.contains(frame)
                if snapshot || previous != pose || before != a {
                    latest = try r.sample(pose,a)
                    let count = try gate.check(latest,neutral)
                    if frame == 0 || frame == 155 { try require(count == 0,"incomplete return") }
                    if scene < 9 && frame == 67 {
                        try require(a == Emotion.allCases[scene].target && count > 0,"inactive target")
                        targets.insert(digest(Data(latest.rgba)))
                    }
                    if scene == 9 && (62...78).contains(frame) {
                        let natural = try r.sample(pose,Affect())
                        if pose.blink == 1 { try require(eyes(latest) == eyes(natural),"blink") }
                        let mouth = try r.sample(Pose(),Emotion.E02.target)
                        try require(lips(latest) == lips(mouth),"blink changed smile")
                    }
                    if scene == 10 {
                        if (52...89).contains(frame) { try require(pose.mouth > 0,"lost speech") }
                        if frame == 90 {
                            let silent = try r.sample(Pose(),before)
                            try require(previous.mouth > 0 && pose.mouth == 0 && before == a
                                        && latest.rgba == silent.rgba,"interrupt order")
                        }
                        if frame > 90 {
                            try require(pose.mouth == 0 && abs(a.corners) <= abs(before.corners),"rebound")
                        }
                    }
                    if snapshot {
                        let name = "\(id)-\(frame)"
                        try save(latest,name)
                        for (i,w) in sizes.enumerated() {
                            let scaled = try r.sample(pose,a,width:w)
                            let n = try gate.check(scaled,rests[i])
                            try require((n == 0) == (count == 0),"scale mismatch")
                            try save(scaled,"\(name)-\(w)")
                        }
                        print(name,"changed",count)
                    }
                }
                if scene >= 9 {
                    try save(latest.crop([400,480,384,256]),"\(id)-crop-\(frame)")
                }
                previous = pose
                before = a
            }
        }
    }
    try require(targets.count == 9,"duplicate expression")
    try trace.write(to:out.appendingPathComponent("trace.jsonl"))
    print("PASS 9 round trips, 2 interactions, protected RGBA, native and 180/300/360/600/720 px")
}

private func paintedAudit(_ r: StageH6, _ p: Package, _ neutral: Pixels,
                          _ gate: Protection, _ out: URL) throws {
    print("v2 steady",r.resident,"load",r.loading,"speech",r.hasSpeech)
    let widths = [180,300,360,600,720]
    let rests = try widths.map { try r.sample(Pose(),Affect(),width:$0) }
    func save(_ image: Pixels, _ name: String) throws {
        try image.encode().write(to:out.appendingPathComponent(name+".png"))
    }
    let shut = try r.sample(Pose(blink:1),Affect())
    try save(shut,"blink")
    var unique = Set<String>()
    let names = Emotion.allCases.map(\.rawValue)+["blinkSmile","interrupt","E01","E03","E08","stop03","stop08"]
    var trace = Data()
    for (scene,name) in names.enumerated() {
        var score = Score(), previous = Affect()
        var pose = Pose()
        let interaction = [9,10,14,15].contains(scene)
        for frame in 0..<Score.frames {
            try autoreleasepool {
                score.step(scene,frame,painted:true)
                let a = score.mix.current, next = score.pose
                trace.append(Data("\(scene),\(frame),\(a.plate),\(a.amount),\(next.mouth),\(next.blink)\n".utf8))
                if a != previous || next != pose || [0,67,90,155].contains(frame) {
                    let image = try r.sample(next,a)
                    let delta = try gate.check(image,neutral)
                    if name == "E04" && (16...26).contains(frame) {
                        // These two pupil cores are still exposed before the rims meet.
                        for area in [[485,573,16,5],[668,570,16,5]] {
                            try require(image.crop(area).rgba == neutral.crop(area).rgba,"compressed iris")
                        }
                    }
                    if frame == 0 || frame == 155 { try require(delta == 0,"return "+name) }
                    if frame == 67 && !interaction {
                        unique.insert(digest(Data(image.rgba)))
                        try save(image,name)
                        for (i,w) in widths.enumerated() {
                            let scaled = try r.sample(next,a,width:w)
                            let d = try gate.check(scaled,rests[i])
                            try require((d == 0) == (name == "E01"),"scale "+name)
                            try save(scaled,"\(name)-\(w)")
                        }
                        print(name,delta)
                    }
                    if interaction && scene != 9 && frame == 90 {
                        var silent = previous
                        silent.muted = true
                        let held = try r.sample(Pose(),previous)
                        try require(pose.mouth > 0 && next.mouth == 0 && a == silent &&
                                    lips(image) == lips(neutral) && eyes(image) == eyes(held),
                                    "speech did not stop first")
                    }
                    if interaction && scene != 9 && frame > 90 {
                        try require(next.mouth == 0 && lips(image) == lips(neutral),"reopened after stop")
                    }
                    if scene == 9 && next.blink >= 0.05 {
                        let reference = next.blink == 1 ? shut : try r.sample(next,Affect())
                        try require(eyes(image) == eyes(reference),"natural track")
                    }
                    if interaction || (["E04","E09","E12"].contains(name) && [20,25,28,32,37,115].contains(frame)) {
                        try save(image.crop([400,480,384,256]),"\(name)-crop-\(frame)")
                    }
                }
                previous = a
                pose = next
            }
        }
    }
    try require(unique.count == 12,"duplicate expression")
    try trace.write(to:out.appendingPathComponent("score.csv"))
    print("PASS 12 distinct, 4 interactions and protected RGBA")
}
