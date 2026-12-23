import Foundation
import CryptoKit
import Metal

func rejectionTests(_ data: Data) throws {
    let key = P256.Signing.PrivateKey(), other = P256.Signing.PrivateKey()
    let signed = try key.signature(for:data).derRepresentation
    func reject(_ bytes: Data, _ sig: Data? = nil) throws {
        let signature = try sig ?? key.signature(for:bytes).derRepresentation
        do {
            _ = try Package(bytes,signature:signature,trusted:key.publicKey.x963Representation)
        } catch { return }
        throw Failure("accepted invalid package")
    }
    var changed = data
    changed[changed.count-1] ^= 1
    try reject(changed,signed)
    try reject(changed)
    try reject(data,other.signature(for:data).derRepresentation)
    try reject(data+Data([0]))
    try reject(data.prefix(47))
    let n = data[8..<16].reversed().reduce(0) { $0*256+Int($1) }
    let json = data.subdata(in:48..<48+n)
    func altered(_ index: Data) throws {
        var bytes = Package.magic, count = UInt64(index.count).littleEndian
        withUnsafeBytes(of:&count) { bytes.append(contentsOf:$0) }
        bytes.append(contentsOf:SHA256.hash(data:index))
        bytes.append(index)
        bytes.append(data.dropFirst(48+n))
        try reject(bytes)
    }
    try altered(Data("{\"version\":1,".utf8)+json.dropFirst())
    var m = try JSONDecoder().decode(Stage.self,from:json)
    m.motionModel = "unsupported"
    try altered(m.canonical())
    m = try JSONDecoder().decode(Stage.self,from:json)
    m.layers[0].rect[0] = Int.max
    try altered(m.canonical())
    m = try JSONDecoder().decode(Stage.self,from:json)
    let a = m.images[0]
    m.images[0] = .init(id:a.id,offset:1,length:a.length,width:a.width,height:a.height,sha256:a.sha256)
    try altered(m.canonical())
    m.images[0] = a
    for i in 0..<5 {
        let item = m.images[i]
        m.images[i] = .init(id:item.id,offset:item.offset,length:item.length,width:1024,height:1365,sha256:item.sha256)
    }
    do {
        try m.validate()
    } catch {
        try require(String(describing:error) == "decoded texture budget","budget test missed")
        print("PASS signature, digest, duplicate key, layout, extent, tail, length and memory rejection")
        return
    }
    throw Failure("accepted excess memory")
}

func audit(_ renderer: StageRenderer, _ package: Package, _ queue: MTLCommandQueue, _ file: URL, _ out: URL) throws {
    let m = renderer.stage, c = m.canvas
    try FileManager.default.createDirectory(at:out,withIntermediateDirectories:true)
    let master = try Pixels(snapshot(file,96*MiB),width:c.width,height:c.height)
    func sample(_ name: String, _ pose: Pose, _ smile: Double = 0) throws -> Pixels {
        let frame = try renderer.render(queue,pose,smile:smile)
        try frame.encode().write(to:out.appendingPathComponent(name+".png"))
        return frame
    }
    let rest = try sample("rest",Pose())
    let diff = stride(from:0,to:rest.rgba.count,by:4).filter { i in
        (0..<4).contains { rest.rgba[i+$0] != master.rgba[i+$0] }
    }
    print("\(queue.device.name) planes=\(m.images.count) layers=\(m.layers.count) allocated=\(renderer.allocated) resident=\(renderer.resident) total=\(c.width*c.height) RGBA_mismatches=\(diff.count)")
    try require(diff.isEmpty,"neutral mismatch at byte \(diff.first ?? -1)")
    if m.regions.values.contains(where: { $0.lidModel == "arc-v1" }) {
        let b = try rest.bounds()
        let right = c.width-b[0]-b[2], bottom = c.height-b[1]-b[3]
        let waist = ((c.height-1)*c.width+c.width/2)*4
        try require(c.viewport == [0,0,c.width,c.height] && bottom == 0 && rest.rgba[waist+3] >= 128,
                    "floating waist or padded viewport")
        try require(min(b[0],right)*20 >= c.width && (6*c.height...8*c.height).contains(100*b[1]),
                    "headroom or sleeve margin")
        print("margins top=\(b[1]) left=\(b[0]) right=\(right) bottom=\(bottom)")
    }
    for g in m.guards {
        let visible = try renderer.render(queue,Pose(),uncover:g).crop(g.rect)
        let neutral = rest.crop(g.rect)
        let indices = stride(from:3,to:visible.rgba.count,by:4)
        try require(indices.allSatisfy { visible.rgba[$0] != 0 } && visible.rgba != neutral.rgba,
                    "missing coverage behind \(g.cover)")
        try visible.encode().write(to:out.appendingPathComponent("under-\(g.fill).png"))
    }
    print("PASS peeled guards",m.guards.count)
    func changed(_ name: String, _ pose: Pose, smile: Double = 0, lips: Bool = false) throws -> Pixels {
        let frame = try sample(name,pose,smile)
        var count = [String:Int]()
        for i in stride(from:0,to:rest.rgba.count,by:4) {
            try require(frame.rgba[i+3] == rest.rgba[i+3],"alpha drift")
            if frame.rgba[i] == rest.rgba[i] && frame.rgba[i+1] == rest.rgba[i+1]
                && frame.rgba[i+2] == rest.rgba[i+2] { continue }
            let x = i/4%c.width, y = i/4/c.width
            guard let key = m.regions.first(where: { k,a in
                let r = a.rect
                return (k == "mouth") == lips && x >= r[0] && x < r[0]+r[2] && y >= r[1] && y < r[1]+r[3]
            })?.key else { throw Failure("region escape") }
            if let area = m.regions[key], area.lidModel == "arc-v1",
               let mask = package.planes[area.mask] {
                let index = 4*((y-area.rect[1])*mask.w+x-area.rect[0])
                try require(mask.rgba[index+3] > 0, "changed pixel outside orbital feather")
                if pose.blink == 0 { try require(mask.rgba[index] > 0, "gaze outside aperture") }
            }
            count[key,default:0] += 1
        }
        try require(count.count == (lips ? 1 : 2),"inactive region")
        print(name,count)
        return frame
    }
    let l = try changed("left",Pose(x:-1)), r = try changed("right",Pose(x:1))
    try require(l.rgba != r.rgba,"static gaze")
    _ = try changed("up",Pose(y:-1))
    _ = try changed("down",Pose(y:1))
    var driver = Driver(), blink = [Pose]()
    for i in 0...150 { blink.append(driver.step(Double(i)/60,Signal(state:.idle,gaze:nil),reduce:false)) }
    guard let closed = blink.first(where: { $0.blink == 1 }),
          blink.contains(where: { (0.35...0.65).contains($0.blink) }) else { throw Failure("blink timing") }
    let quarter = try changed("quarter",Pose(blink:0.25))
    let half = try changed("half",Pose(blink:0.50))
    let closing = try changed("closing",Pose(blink:0.75))
    let end = try changed("closed",Pose(blink:closed.blink))
    try require(quarter.rgba != half.rgba && half.rgba != closing.rgba && closing.rgba != end.rgba,
                "collapsed blink phases")
    let away = try renderer.render(queue,Pose(x:1,y:1,blink:1))
    try require(away.rgba == end.rgba,"iris leak")
    _ = try changed("open",Pose(mouth:1),lips:true)
    _ = try changed("smile",Pose(),smile:1,lips:true)
    let reset = driver.step(3,Signal(state:.idle,gaze:nil),reduce:true)
    let neutral = try renderer.render(queue,reset)
    try require(neutral.rgba == rest.rgba && blink.last?.blink == 0,"reset")
    try lifeAudit(renderer,package,queue,rest,out)
    print("PASS signed Metal neutral, blink, gaze, lips, coverage and reset")
}
