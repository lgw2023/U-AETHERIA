import AVFoundation
import Metal

// The clock is advanced by the display or proof driver, never by decoder callbacks.
final class Hybrid {
  struct Clip:Decodable { let frames,width,height:Int }
  static let ceiling = 19*MiB+MiB/2
  let player:StageH6, body:Wardrobe
  let movies:[Int:(Stream.Source,Clip)]
  let pageData, stoolData:Data
  let video, page, stool:MTLRenderPipelineState
  var actor = Acting(), tracker = Tracking(), mixer = Mixer()
  private var stream:Stream?
  private var buffer:MTLBuffer?
  private var loaded = -1
  private(set) var expression = 1
  private var queuedTurn = false, call = false
  private var target = Destination.stand, landing = Destination.stand
  private(set) var state = Destination.stand
  private(set) var edge = 0, age = 0, done = false, showStool = true
  private(set) var crossings = 0, surfacePeak = 0, charged = 0
  private(set) var log = "edge,frame,hardware,surfaces,bytes,base,reservedTotal\n"
  var diagnostics = false
  private var demoStep = -1
  private var drainTicks = 0
  var device:MTLDevice { player.queue.device }
  var frame:Int { stream?.index ?? -1 }

  init(_ player:StageH6,_ body:Wardrobe,_ dir:URL) throws {
    self.player = player; self.body = body
    let gpu = player.queue.device
    let code = try String(contentsOf:dir.appendingPathComponent("Bridge.metal"),encoding:.utf8)
    let lib = try gpu.makeLibrary(source:code,options:nil)
    func pipeline(_ name:String) throws -> MTLRenderPipelineState {
      let d = MTLRenderPipelineDescriptor()
      d.vertexFunction = lib.makeFunction(name:"canvas")
      d.fragmentFunction = lib.makeFunction(name:name)
      let c = d.colorAttachments[0]!
      c.pixelFormat = Renderer.format
      c.isBlendingEnabled = name == "stool"
      c.sourceRGBBlendFactor = .one; c.sourceAlphaBlendFactor = .one
      c.destinationRGBBlendFactor = .oneMinusSourceAlpha
      c.destinationAlphaBlendFactor = .oneMinusSourceAlpha
      return try gpu.makeRenderPipelineState(descriptor:d)
    }
    video = try pipeline("video"); page = try pipeline("page"); stool = try pipeline("stool")
    stoolData = try snapshot(dir.appendingPathComponent("stool.bin"),208*320*4)
    pageData = try snapshot(dir.appendingPathComponent("V05.bin"),7*MiB)
    try require(stoolData.count==208*320*4 && pageData.count%14==0,"overlay length")
    let step = pageData.count/14
    try require(step>512 && step<=448*1024 && (step-512)%2048==0,"page stride")
    for frame in 0..<14 {
      for index in 0..<240 {
        let j = frame*step+index*2
        try require(Int(pageData[j])+256*Int(pageData[j+1]) <= (step-512)/2048,"page map")
      }
    }
    var clips = [Int:(Stream.Source,Clip)]()
    for i in [1,2,3,4,6,7] {
      let meta = try JSONDecoder().decode(Clip.self,from:snapshot(dir.appendingPathComponent("V0\(i).json"),4096))
      let source = try Stream.Source(dir.appendingPathComponent("V0\(i).mov"))
      try require((6...240).contains(meta.frames),"clip length")
      clips[i] = (source,meta)
    }
    movies = clips
  }

  func command(_ tag:Int) {
    switch tag {
    case 10...14:
      target = Destination(rawValue:tag-10)!
      queuedTurn = false
      if target != .stand { showStool = true }
      if target != .read && actor.reader.turn>0 { actor.reader.receive(.undo) }
    case 15: target = .read; queuedTurn = true; showStool = true
    case 16: queuedTurn = false; actor.reader.receive(.undo)
    case 17:
      queuedTurn = false
      if state == .read {
        actor.reader.receive(.call(5)); call = true
      }
      target = .sit
    case 18: actor.reader.receive(.end(actor.reader.token))
    case 19:
      demoStep = 0; done = false; target = .stand; showStool = true; queuedTurn = false
      if edge == 0 { age = 0 }
      if actor.reader.turn>0 { actor.reader.receive(.undo) }
    case 64: if state == .stand && edge == 0 { showStool.toggle() }
    default: break
    }
    if tag != 19 && tag != 64 { demoStep = -1 }
  }

  private func score() {
    switch demoStep {
    case 0 where state == .stand && age>=90: target = .sit
    case 1 where state == .sit && age>=84: target = .read
    case 2 where state == .read && age>=96: queuedTurn = true
    case 3 where age>=422: actor.reader.receive(.undo)
    case 4 where age>=814 && actor.reader.turn==0: queuedTurn = true
    case 5 where age>=1880 && actor.reader.turn==0:
      actor.reader.receive(.call(5)); call = true; target = .sit
    case 6 where state == .sit && age>=852: target = .rest
    case 7 where state == .rest && age>=144: target = .sit
    case 8 where state == .sit && age>=84: target = .stand
    case 9 where state == .stand && age>=90: done = true
    default: return
    }
    demoStep += 1
  }

  private func tick(_ id:Int,_ voice:Int,_ point:SIMD2<Double>?,_ reduced:Bool) {
    age += 1
    if edge == 0 { score() }
    if queuedTurn && state == .read && actor.reader.entry == 156 && actor.reader.action == .read {
      actor.reader.receive(.turn)
      queuedTurn = false
    }
    actor.step(reduced:reduced)
    let speaking = demoStep == 6 && state == .sit && edge == 0 && age<792
    let e = speaking ? min(12,1+age/66) : id
    if e != expression {
      expression = e
      if e==1 { mixer.select(nil) } else if e==6 { mixer.select(.E06) } else { mixer.painted(e) }
    }
    mixer.advance(1/120)
    if e != 1 || speaking { actor.affect = mixer.current }
    let slot = speaking ? (age/12)%9 : voice
    if slot>=0 { actor.affect.phoneme = slot; actor.pose.mouth = !speaking && slot == 0 ? 0 : 0.87 }
    tracker.step(&actor,pointer:point,demo:false,reduced:reduced)
    body.motion.resolve(&actor,tracker.head)
    body.motion.previewPose()
    player.head = body.motion.head
  }

  private func route() -> (Int,Destination)? {
    if target == state || actor.reader.turn>0 { return nil }
    if call && actor.reader.action == .wait { return nil }
    switch state {
    case .stand: return (1,.sit)
    case .read: return (4,.sit)
    case .rest: return (7,.sit)
    case .balance: return (0,target == .stand ? .stand : .sit)
    case .sit:
      if target == .read { return (3,.read) }
      if target == .rest { return (6,.rest) }
      return (2,.stand)
    }
  }

  private func settle(_ dest:Destination) throws {
    stream = nil
    state = dest; edge = 0; age = 0; drainTicks = 0
    let selected = try body.select(dest == .stand,fenced:true)
    try require(selected && body.retired,"destination drain")
    body.motion.sample(dest,&actor.reader)
    body.motion.previewPose()
    if call {
      actor.reader.receive(.end(actor.reader.token))
      call = false
    }
  }

  private func begin(_ id:Int,_ dest:Destination) throws {
    guard let (src,clip) = movies[id] else { throw Failure("edge") }
    buffer = nil; loaded = -1
    try require(body.release() && body.retired && body.live==body.base,"body still resident")
    // Device profile includes four compressed references, alpha scratch, one three-plane
    // output and a margin for control storage. No BGRA conversion target.
    charged = body.base+7*MiB+MiB/4
    try require(charged<=Self.ceiling && device.name=="Apple M4","unqualified decoder budget")
    let s = try Stream(src,device)
    try require(s.w==clip.width && s.h==clip.height,"stream geometry")
    stream = s; edge = id; landing = dest; age = 5
    if id == 3 { actor.reader.receive(.read) }
    if id == 4 && !call { actor.reader.receive(.leave) }
  }

  private func neutral(_ weight:Double) {
    let w = Float(weight)
    let anchor = anchorFace(state)
    actor.affect = actor.affect.toward(anchor,weight)
    if weight==1 {
      actor.pose = Pose(); actor.affect = anchor
      player.head = state == .rest ? Head(0,-2) : Head()
    } else {
      player.head.yaw *= 1-Double(w)
      actor.pose.head *= 1-weight; actor.pose.nod *= 1-weight
      actor.pose.blink *= 1-weight; actor.pose.mouth *= 1-weight
    }
  }

  // Caller has fenced and released the last command and holds one drawable.
  func render(_ cmd:MTLCommandBuffer,_ out:MTLTexture,ticks:Int,expression:Int=1,voice:Int = -1,
              point:SIMD2<Double>?=nil,reduced:Bool=false) throws {
    for _ in 0..<ticks { tick(expression,voice,point,reduced) }
    if let clip = movies[edge],age >= (clip.1.frames-1)*5 {
      crossings += 1
      try settle(landing)
    } else if edge==0,let (id,dest) = route() {
      drainTicks += ticks
      if drainTicks>=26 {
        if id == 0 || target == .balance { try settle(target == .balance ? .balance : dest) }
        else { try begin(id,dest) }
      }
    } else { drainTicks = 0 }
    if let s = stream {
      let needed = min(movies[edge]!.1.frames-2, max(1,age/5))
      while s.index < needed { try autoreleasepool { try s.advance() } }
      surfacePeak = max(surfacePeak,s.peak)
      if diagnostics {
        log += "\(edge),\(s.index),\(s.hardware),\(s.seen.count),\(s.peak),\(body.live),\(charged)\n"
      }
      let pass = MTLRenderPassDescriptor()
      pass.colorAttachments[0].texture = out
      pass.colorAttachments[0].loadAction = .clear
      pass.colorAttachments[0].clearColor = MTLClearColorMake(0,0,0,0)
      pass.colorAttachments[0].storeAction = .store
      guard let draw = cmd.makeRenderCommandEncoder(descriptor:pass) else { throw Failure("bridge") }
      quad(draw,video,out,SIMD4(0,0,600,1040))
      for (i,v) in s.views.enumerated() { draw.setFragmentTexture(v,index:i) }
      draw.drawPrimitives(type:.triangleStrip,vertexStart:0,vertexCount:4)
      draw.endEncoding()
      return
    }
    if age<26 || drainTicks>0 { neutral(max(1-Double(age)/26,min(1,Double(drainTicks)/24))) }
    let turn = actor.reader.turn
    let withPage = state == .read && turn>0
    let withStool = state == .stand && showStool
    let stride = pageData.count/14
    let t = PageTime.location(turn)
    let i = Int(t)
    if withPage || withStool {
      let n = withStool ? stoolData.count : 2*stride
      if buffer?.length != n {
        buffer = nil; loaded = -1
        let size = Budget.aligned(device.heapBufferSizeAndAlign(length:n,options:.storageModeShared).size)
        guard body.live+size<=Self.ceiling,let b = device.makeBuffer(length:n,options:.storageModeShared),
              b.allocatedSize<=size else { throw Failure("overlay allocation") }
        buffer = b
      }
      if loaded != i {
        (withStool ? stoolData : pageData).withUnsafeBytes {
          buffer!.contents().copyMemory(from:$0.baseAddress!+(withStool ? 0 : i*stride),byteCount:n)
        }
        loaded = i
      }
    } else { buffer = nil; loaded = -1 }
    charged = body.live+(buffer?.allocatedSize ?? 0)
    try body.encode(cmd,out,actor.pose,actor.affect,under:{ [self] draw in
      if withStool {
        quad(draw,stool,out,SIMD4(160,656,208,320))
        draw.setFragmentBuffer(buffer,offset:0,index:0)
        draw.drawPrimitives(type:.triangleStrip,vertexStart:0,vertexCount:4)
      }
    },over:{ [self] draw in
      if withPage {
        quad(draw,page,out,SIMD4(128,336,240,256))
        var f = Float(t-Double(i))
        draw.setFragmentBuffer(buffer,offset:0,index:0)
        draw.setFragmentBuffer(buffer,offset:stride,index:1)
        draw.setFragmentBytes(&f,length:4,index:2)
        draw.drawPrimitives(type:.triangleStrip,vertexStart:0,vertexCount:4)
      }
    })
  }
  private func quad(_ draw:MTLRenderCommandEncoder,_ pipe:MTLRenderPipelineState,_ out:MTLTexture,_ r:SIMD4<Float>) {
    var rect = r, size = SIMD2(Float(out.width),Float(out.height))
    draw.setRenderPipelineState(pipe)
    draw.setVertexBytes(&rect,length:16,index:0)
    draw.setVertexBytes(&size,length:8,index:1)
  }
  func close() -> Bool {
    buffer = nil; stream = nil
    return body.release()
  }
}
