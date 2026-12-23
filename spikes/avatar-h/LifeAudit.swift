import Foundation
import Metal
import simd

private func checkDriver() throws {
    var life = Life()
    var energy = 0.0, blink = 0.0, rest = 0.0
    for i in 0...1800 {
        let t = Double(i)/120
        let p = life.step(t,Signal(state:.idle,gaze:SIMD2(1,0)),reduce:false)
        if i == 12 { try require(p.x > 0.7 && p.head == 0, "eyes must lead") }
        if i == 20 { try require(p.head > 0, "late head") }
        if i == 520 { try require(p.x < 0.01, "fixed stare") }
        blink = max(blink,p.blink)
        rest = max(rest,p.breath)
    }
    try require(blink == 1 && rest > 0.84, "respiration or blink")
    let talk = Signal(state:.speaking,gaze:nil)
    for i in 1...180 {
        let p = life.step(15+Double(i)/60,talk,reduce:false)
        energy = max(energy,p.mouth)
        if i == 91 { try require(p.mouth < 0.01,"phrase gap") }
    }
    try require(energy > 0.7,"synthetic energy")
    let touch = Signal(state:.touch,gaze:nil)
    var pulse = [Pose]()
    for i in 1...180 { pulse.append(life.step(18+Double(i)/60,touch,reduce:false)) }
    try require(pulse[0].mouth == 0 && pulse.contains { $0.pendant < -0.04 && $0.ribbon > 0 }
        && pulse.contains { $0.pendant > 0.005 } && abs(life.pose.pendant)<0.002, "touch damping")
    try require(pulse.prefix(16).contains { $0.blink == 1 } && pulse[17].blink == 0 &&
                pulse.contains { $0.hair > 0.02 } && pulse.contains { $0.hair < -0.005 }, "touch close or rebound")
    for state in [Intent.listening, .thinking] {
        var driver = Life()
        for i in 0...36 {
            _ = driver.step(Double(i)/60,Signal(state:state,gaze:nil),reduce:false)
        }
        let p = driver.pose
        try require(state == .listening ? p.brow > 0.7 && p.head > 0.017 && p.nod > 0.3 :
                    p.brow < -0.65 && p.x > 0.72 && p.y < -0.60, "state readability")
    }
    let silent = Signal(state:.speaking,gaze:nil,speechEnergy:0)
    try require(life.step(21.01,silent,reduce:true) == Pose()
        && life.step(85,talk,reduce:false) == Pose(), "reduce or recovery")
    for i in 1...120 {
        let s = Signal(state:.speaking,gaze:nil,speechEnergy:i > 60 ? .nan : 0.617)
        let p = life.step(85+Double(i)/60,s,reduce:false)
        if i == 60 { try require(abs(p.mouth-0.617)<0.001,"speech input") }
    }
    try require(life.pose.mouth < 0.001,"nonfinite speech")
    var replay = Life()
    for i in 0...144000 {
        _ = replay.step(Double(i)/30,Signal(state:.idle,gaze:nil),reduce:false)
    }
    let (count,pairs) = replay.blinkCounts
    try require(count > 900 && (0.10...0.15).contains(Double(pairs)/Double(count)), "double blink rate")
    print("PASS offline timing, attention, recovery, speech, springs. Blinks \(count), pairs \(pairs)")
}

// Independent CPU rasterization of the animated triangles. Every sample must
// preserve the master's filtered coverage, including holes between fine hairs.
private func coverage(_ rig: Rig, _ pose: Pose, _ rest: Pixels, _ frame: Pixels) throws {
    typealias V = SIMD2<Float>
    func cross(_ a: V, _ b: V) -> Float { a.x*b.y-a.y*b.x }
    let vertices = rig.vertices(pose)
    var low = Float.infinity, high: Float = 0
    var visited = [Bool](repeating:false,count:rest.w*rest.h)
    var worst: Float = 0
    let w = rest.w, h = rest.h
    func alpha(_ x: Int, _ y: Int) -> Float {
        if x < 0 || y < 0 || x >= w || y >= h { return 0 }
        return Float(rest.rgba[4*(y*w+x)+3])
    }
    for t in stride(from:0,to:rig.indices.count,by:3) {
        let a = vertices[Int(rig.indices[t])]
        let b = vertices[Int(rig.indices[t+1])]
        let c = vertices[Int(rig.indices[t+2])]
        let p = V(a.x,a.y), q = V(b.x,b.y), r = V(c.x,c.y)
        let det = cross(q-p,r-p)
        let ratio = det/cross(V(b.z-a.z,b.w-a.w),V(c.z-a.z,c.w-a.w))
        low = min(low,ratio)
        high = max(high,ratio)
        try require(ratio > 0.39 && ratio < 1.7, "fold or stretch \(ratio) at \(a)")
        let m = simd_min(p,simd_min(q,r)), n = simd_max(p,simd_max(q,r))
        if n.x < 0 || n.y < 0 || m.x >= Float(w) || m.y >= Float(h) { continue }
        for y in max(0,Int(m.y))..<min(h,Int(n.y)+1) {
            for x in max(0,Int(m.x))..<min(w,Int(n.x)+1) {
                let u = V(Float(x)+0.5,Float(y)+0.5)-p
                let s = cross(u,r-p)/det, v = cross(q-p,u)/det
                if min(s,v) < -0.00001 || s+v > 1.00001 { continue }
                visited[y*w+x] = true
                let src = a+(b-a)*s+(c-a)*v
                let i = Int(floor(src.z-0.5)), j = Int(floor(src.w-0.5))
                let dx = src.z-0.5-Float(i), dy = src.w-0.5-Float(j)
                let top = alpha(i,j)*(1-dx)+alpha(i+1,j)*dx
                let bottom = alpha(i,j+1)*(1-dx)+alpha(i+1,j+1)*dx
                let expected = top*(1-dy)+bottom*dy
                let actual = Float(frame.rgba[(y*w+x)*4+3])
                worst = max(worst,abs(expected-actual))
            }
        }
    }
    let last = 4*(h-1)*w
    try require(rest.rgba[last...] == frame.rgba[last...],"waist drift")
    for i in visited.indices where !visited[i] {
        try require(frame.rgba[i*4+3] == 0 && rest.rgba[i*4+3] == 0,"uncovered material \(i%w),\(i/w) actual=\(frame.rgba[i*4+3])")
    }
    let bounds = try frame.bounds()
    try require(bounds[0]>1 && bounds[1]>1 && bounds[0]+bounds[2]<w-1,"edge escape")
    print("triangle area ratio \(low)...\(high), max alpha error \(worst)")
    try require(worst < 1.5,"coverage discrepancy")
}

func lifeAudit(_ renderer: StageRenderer, _ package: Package, _ queue: MTLCommandQueue,
               _ rest: Pixels, _ out: URL) throws {
    guard let rig = renderer.rig else { return }
    try checkDriver()
    var contact = Life(), prior = Pose(), closed = false
    for i in 0...36 {
        let p = contact.step(Double(i)/60,Signal(state:i < 6 ? .idle : .touch,gaze:nil),reduce:false)
        prior = package.stage.bounded(p,previous:prior,dt:1/60)
        closed = closed || prior.blink == 1
    }
    try require(closed && prior.blink == 0,"signed touch blink")
    let isolated = rig.vertices(Pose(hair:0.085,pendant:0.065,rear:0.012,locks:0.018,ribbon:-0.046))
    for k in ["starL","eyeL","eyeR"] {
        let a = package.stage.anchors[k]!
        let center = SIMD2(Float(a[0]),Float(a[1]))
        let radius = 48*rig.size.x/1152
        let local = isolated.filter { simd_length(SIMD2($0.z,$0.w)-center) < radius }
        try require(!local.isEmpty && local.allSatisfy { $0.x == $0.z && $0.y == $0.w },
                    "secondary motion reached rigid pin "+k)
    }
    let bound = package.stage.bounded(Pose(x:.nan,head:0.8,pendant:1))
    try require(bound.x == 0 && bound.head <= 0.034 && bound.pendant <= 0.065,"motion limits")
    func save(_ name: String, _ pose: Pose) throws -> Pixels {
        let f = try renderer.render(queue,pose,animated:true)
        try f.encode().write(to:out.appendingPathComponent(name+".png"))
        return f
    }
    let neutral = try save("skin-neutral",Pose())
    try require(neutral.rgba == rest.rgba,"mesh neutral differs")
    var moving = Set<String>()
    for i in 0..<8 {
        let d: Double = i&1 == 0 ? 1 : -1
        let f: Double = i&2 == 0 ? 1 : -1
        let g: Double = i&4 == 0 ? 1 : -1
        let p = package.stage.bounded(Pose(x:d,y:f,brow:g,blink:i%3 == 1 ? 0.75 : 0,
            mouth:1,breath:1,head:0.034*d,hair:0.085*f,pendant:0.095*g,
            shoulders:1,nod:f,rear:0.012*g,locks:0.018*f,ribbon:-0.070*g))
        let frame = try save("stress-\(i)",p)
        try coverage(rig,p,rest,frame)
        for l in package.stage.layers where !moving.contains(l.id) {
            let r = l.rect, src = package.planes[l.image]!
            for j in 0..<src.w*src.h where src.rgba[4*j+3] > 127 {
                let k = 4*((r[1]+j/src.w)*rest.w+r[0]+j%src.w)
                if (0..<3).contains(where:{ rest.rgba[k+$0] != frame.rgba[k+$0] }) {
                    moving.insert(l.id)
                    break
                }
            }
        }
    }
    let missing = Set(package.stage.layers.map { $0.id }).subtracting(moving)
    try require(missing.isEmpty, "static material "+missing.sorted().joined(separator:","))
    var life = Life()
    var trace = Data()
    for i in 0..<1080 {
        let t = Double(i)/60, p = life.step(t,.demo(t),reduce:false)
        trace.append(try JSONEncoder().encode(p))
        trace.append(10)
        if [82,208,402,562,630,780,905,915,930,960,1035].contains(i) {
            _ = try save("demo-\(i)",p)
        }
    }
    try trace.write(to:out.appendingPathComponent("poses.jsonl"))
    print("PASS animated neutral, \(moving.count) moving materials, 8 extremes, waist and alpha coverage")
}

// Fixed-seed QA only. Stream the real window shader at 300 pt @2x to an
// external encoder. This never reads desktop pixels and has no playback path.
func exportDemo(_ gpu: Renderer, _ stage: Stage) throws {
    var life = Life(), previous = Pose()
    for i in 0..<1080 {
        let t = Double(i)/60, signal = Signal.demo(t)
        let raw = life.step(t,signal,reduce:false)
        var pose = stage.bounded(raw,previous:previous,dt:1/60)
        if signal.state != .speaking { pose.mouth = 0 }
        previous = pose
        try autoreleasepool {
            let frame = try gpu.pixels(pose,scale:2)
            try FileHandle.standardOutput.write(contentsOf:Data(frame))
        }
    }
}
