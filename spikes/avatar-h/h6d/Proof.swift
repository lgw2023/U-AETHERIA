import Foundation
import Metal

private func face(_ id: Int) -> Affect {
  var m = Mixer()
  if id == 6 { m.select(.E06) }
  else if id != 1 { m.painted(id) }
  m.advance(1)
  return m.current
}

private func integrity(_ pixels: Pixels) throws -> Int {
  let s = Double(pixels.w)/1152
  var lowest = 255
  func check(_ l: Int, _ t: Int, _ r: Int, _ b: Int) {
    for y in Int(Double(t)*s)..<Int(Double(b)*s) {
      for x in Int(Double(l)*s)..<Int(Double(r)*s) {
        lowest = min(lowest,Int(pixels.rgba[4*(x+y*pixels.w)+3]))
      }
    }
  }
  check(436,488,738,638)
  check(523,646,652,840)
  check(505,804,670,890)
  check(389,841,763,891)
  check(413,828,437,842)
  check(719,825,741,843)
  try require(lowest>225,"internal alpha \(lowest)")
  return lowest
}

private func reading(_ p: StageH6,_ book: ReadingPass,_ dir: URL) throws {
  var a = Acting(), track = Tracking()
  let parts = try book.load(.open,old:0)
  try require(parts.peak+p.turn!.cost <= Budget.target,"combined peak")
  print("book",parts.cost,"combined",p.combined+parts.cost,"switch",parts.peak+p.turn!.cost)
  let base = p.combined+parts.cost
  try require(base+7*MiB<=24*MiB,"audit peak")
  for i in 0...1440 {
    if i == 0 { a.reader.receive(.read) }
    if i == 320 { a.reader.receive(.turn) }
    if i == 690 { a.reader.receive(.call(5)) }
    a.step()
    track.step(&a,pointer:SIMD2(1,0.45),demo:false,reduced:false)
    if [280,680,704,820,1440].contains(i) {
      p.head = track.head
      let frame = try sample(p,book,parts,a)
      try frame.encode().write(to:dir.appendingPathComponent("book-\(i).png"))
      print(i,p.head.yaw,p.head.pitch,a.reader.calls,a.reader.reversals)
    }
  }
  // All 997 possible call boundaries. Track the same live acting state,
  // including the seek, and check that the extension cannot mutate the reader.
  var initial = Acting()
  initial.reader.receive(.read)
  for _ in 0..<220 { initial.step() }
  initial.reader.receive(.turn)
  let mark = initial.reader.cursor
  var rows="boundary,brake,land,restore,page,errors\n"
  for boundary in 0...996 {
    var live = initial, follow = Tracking()
    live.reader.receive(.call(5))
    for j in 0..<3700 {
      if j==950 { live.reader.receive(.end(live.reader.token)) }
      live.step()
      let before = live.reader.cursor
      follow.step(&live,pointer:SIMD2(1,0),demo:false,reduced:false)
      try require(live.reader.cursor == before,"turn changed bookmark")
      if j==10 { try require(live.reader.looking>0 && live.reader.head==0,"eye lead") }
      if j==135 { try require(follow.head.yaw>10,"call yaw") }
      if live.reader.restores>0 { break }
    }
    let r=live.reader
    try require(r.markErrors==0 && r.restores==1 && (boundary<618 ?
      r.reversals==1 && r.committed==0 && r.cursor==mark :
      r.reversals==0 && r.committed==1 && r.cursor.page==2),"boundary \(boundary)")
    rows+="\(boundary),\(r.reversals),\(r.committed),\(r.restores),\(r.cursor.page),\(r.markErrors)\n"
    initial.step()
  }
  try rows.write(to:dir.appendingPathComponent("boundaries.csv"),atomically:true,encoding:.utf8)
}

func proveTurn(_ p: StageH6,_ book: ReadingPass,_ dir: URL) throws {
  try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
  guard let turn=p.turn else { throw Failure("no turn") }
  print(p.queue.device.name,p.resident,p.loading,p.combined,turn.buffers.map{$0.allocatedSize})
  let neutral = try p.sample(Pose(),Affect())
  func save(_ frame: Pixels,_ name: String) throws {
    try frame.encode().write(to:dir.appendingPathComponent(name+".png"))
  }
  let angles = [-12.0,-10,-7.5,-6,-5,0,5,6,7.5,10,12]
  var matrix="yaw,pitch,expression,phone,minAlpha,frameSHA256\n"
  for (i,x) in angles.enumerated() {
    for (j,y) in [-4.0,0,2.5].enumerated(){
      p.head = Head(x,y)
      let frame = try p.sample(Pose(),Affect())
      try save(frame,"pose-\(i)-\(j)")
      _ = try integrity(frame)
      for id in 1...12 {
        var affect=face(id)
        if [3,4,9,12].contains(id) && j==1 && [0,5,10].contains(i) {
          try save(p.sample(Pose(),affect),"E\(id)-\(i)")
        }
        var hashes=Set<String>()
        for slot in 0..<9 {
          affect.phoneme=slot
          let image = try p.sample(Pose(mouth:1),affect,width:576)
          let result = try integrity(image)
          let hash = digest(Data(image.rgba))
          hashes.insert(hash)
          matrix+="\(x),\(y),\(id),\(slot),\(result),\(hash)\n"
        }
        try require(hashes.count==9,"phone collision")
      }
    }
  }
  try matrix.write(to:dir.appendingPathComponent("matrix.csv"),atomically:true,encoding:.utf8)
  var sweep="yaw,pitch,minAlpha,frameSHA256\n"
  for pitch in [-4.0,0,2.5] {
    var expected=[Int:String]()
    for k in Array(-48...48)+Array((-48...48).reversed()) {
      p.head=Head(Double(k)/4,pitch)
      try turn.request(p.head.active,fenced:true,transferFree:true)
      let image=try p.sample(Pose(),Affect())
      let minimum=try integrity(image)
      let hash=digest(Data(image.rgba))
      if let value=expected[k] { try require(value==hash,"reversal") }
      expected[k]=hash
      sweep+="\(p.head.yaw),\(pitch),\(minimum),\(hash)\n"
    }
  }
  try require(turn.uploads==1,"cross-zero upload")
  try sweep.write(to:dir.appendingPathComponent("sweep.csv"),atomically:true,encoding:.utf8)
  try reading(p,book,dir)
  let loader=Loader(book)
  for i in 0..<60 {
    let intent: Reading = i%2==0 ? .open : .daily
    let until = Date().addingTimeInterval(3)
    repeat {
      loader.poll(intent)
      if loader.mode==intent { break }
      usleep(1000)
    } while Date()<until
    try require(loader.mode==intent,"switch timeout")
    p.head=Head(i%4<2 ? -12:12,-2)
    let frame=try sample(p,book,loader.current,Acting(),360)
    try require(frame.rgba[4*(180+360*180)+3]>245,"blank change")
  }
  try require(loader.close() && loader.refused==0,"unfenced")
  var follow=Tracking(), live=Acting()
  for i in 0..<800 {
    live.step()
    follow.step(&live,pointer:i<80 ? SIMD2(1,1):nil,demo:false,reduced:false)
  }
  try require(!follow.head.active,"rest")
  p.head=follow.head
  try require(try p.sample(Pose(),Affect()).rgba==neutral.rgba,"neutral")
  for _ in 0..<120 { try turn.request(false,fenced:true,transferFree:true) }
  try require(!turn.loaded,"idle retention")
  try turn.request(true,fenced:true,transferFree:true)
  try require(turn.loaded && turn.uploads==2,"turn reload")
  print("3564 combinations, 582 sweep frames, 997 interruption boundaries, 60 switches, rest and reload OK")
}

func movieTurn(_ p: StageH6,_ book: ReadingPass,_ dir: URL) throws {
  try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
  let path=dir.appendingPathComponent("preview.rgba")
  try require(FileManager.default.createFile(atPath:path.path,contents:nil),"movie")
  let file=try FileHandle(forWritingTo:path)
  defer { try? file.close() }
  let pages=try book.load(.open,old:0)
  var a=Acting(),follow=Tracking()
  var rows="frame,yaw,pitch,swing,mode,expression,phone,commits,recalls\n"
  for frame in 0..<(60*36) {
    for tick in 2*frame...2*frame+1 {
      switch tick {
      case 1020: a.reader.receive(.read)
      case 1300: a.reader.receive(.turn)
      case 2360: a.reader.receive(.turn)
      case 2690: a.reader.receive(.call(5))
      case 2900: a.reader.receive(.expression(3))
      case 3130: a.reader.receive(.expression(4))
      case 3370: a.reader.receive(.expression(9))
      case 3590: a.reader.receive(.expression(12))
      case 3820: a.reader.receive(.end(a.reader.token))
      default:break
      }
      Program.speech(tick-2720,&a.reader)
      a.step()
      let x = tick<1020 ? -1.23*sin(Double(tick)*Double.pi/500) : 1.1*cos(Double(tick-2740)/201)
      follow.step(&a,pointer:SIMD2(x,0.61*sin(Double(tick)/126)),demo:false,reduced:false)
    }
    p.head=follow.head
    let r=a.reader
    let image=try sample(p,book,r.entry>0 ? pages:nil,a,720)
    try file.write(contentsOf:Data(image.rgba))
    rows+="\(frame),\(p.head.yaw),\(p.head.pitch),\(p.head.swing),\(r.mode.rawValue),\(a.affect.plate),\(a.affect.phoneme),\(r.committed),\(r.reversals)\n"
  }
  try rows.write(to:dir.appendingPathComponent("timeline.csv"),atomically:true,encoding:.utf8)
}
