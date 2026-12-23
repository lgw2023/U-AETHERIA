import Foundation
import Metal

// Independent of the timed path. stdout is raw premultiplied BGRA for the encoder.
func verify(_ player: StageH6,_ body: Wardrobe,_ dir: URL) throws {
  let gpu = player.queue.device
  try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
  var rows = "case,width,height,frame,tick,pose,squat,rest,book,turn,page,line,point,commits,undo,restores,yaw,pitch,expression,phone,live,high,capture,soleR,soleL,stool,contact\n"
  for (w,h,mode,n) in [(600,1040,"movie",Movement.length/2),(600,1040,"matrix",324),
                       (300,520,"motion",600),(600,1040,"motion",600),
                       (220,380,"motion",600),(440,760,"motion",600)] {
    try autoreleasepool {
      let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,width:w,height:h,mipmapped:false)
      d.storageMode = .shared; d.usage = .renderTarget
      let cost = Budget.aligned(gpu.heapTextureSizeAndAlign(descriptor:d).size)
      guard cost+Wardrobe.peak <= 24*MiB, let target = gpu.makeTexture(descriptor:d),
            target.allocatedSize <= cost else { throw Failure("capture") }
      var a = Acting(), track = Tracking(), mix = Mixer()
      body.motion = Movement()
      body.drape = Drape()
      let matrix = mode == "matrix", movie = mode == "movie"
      var references = [Int:String]()
      var raw = Data(count:w*h*4)
      if !movie { body.motion.sample(.read,&a.reader) }
      if matrix { for _ in 0..<156 { a.step() } }
      for frame in 0..<n {
        try autoreleasepool {
          let id = matrix ? 1+frame/27 : (frame/50)%12+1
          let slot = matrix ? (frame/3)%9 : (frame/32)%9
          if matrix || frame%50 == 0 {
            if id == 6 { mix.select(.E06) }
            else if id == 1 { mix.select(nil) }
            else { mix.painted(id) }
          }
          for tick in 2*frame...2*frame+1 {
            if movie { body.motion.demo(tick,&a.reader) }
            if mode == "motion" && tick == 170 { body.motion.command(15,&a.reader) }
            body.motion.advance(&a.reader)
            a.step()
            if !movie {
              mix.advance(matrix ? 1 : 1/120)
              a.affect = mix.current
              a.pose.mouth = 1
              a.affect.phoneme = slot
              a.cue.lift = 0
              if matrix { a.pose.blink = 0 }
            }
            track.step(&a,pointer:nil,demo:true,reduced:false)
            body.drape.step(a,track.head,reduced:false)
            body.motion.resolve(&a,matrix ? Head(Double(frame%3-1)*12) : track.head)
            player.head = body.motion.head
          }
          let m = body.motion
          if m.standing != body.full {
            let old = body.generation
            let early = try body.select(m.standing,fenced:false)
            try require(!early && body.generation == old,"unfenced")
          }
          let ready = try body.select(m.standing,fenced:true)
          try require(ready && body.full == m.standing && body.retired,"stale generation")
          guard let cmd = player.queue.makeCommandBuffer() else { throw Failure("queue") }
          try body.encode(cmd,target,a.pose,a.affect)
          cmd.commit()
          cmd.waitUntilCompleted()
          try require(cmd.status == .completed,"proof")
          raw.withUnsafeMutableBytes {
            target.getBytes($0.baseAddress!,bytesPerRow:w*4,from:MTLRegionMake2D(0,0,w,h),mipmapLevel:0)
          }
          try require(raw[3] == 0,"opaque corner")
          var marks = ["","",""]
          if !m.standing {
            for (k,(left,right,top,bottom)) in [(293,433,1390,1493),(434,562,1380,1471),
                                                (97,143,1410,1449)].enumerated() {
              if k != 2 && m.squat != 180 { continue }
              var region = Data()
              let x = w/2+(left-300)*h/1560, width = (right-left)*h/1560
              for y in top*h/1560..<bottom*h/1560 {
                let base = (y*w+x)*4
                region.append(raw[base..<base+width*4])
              }
              try require(stride(from:3,to:region.count,by:4).contains { region[$0] > 200 },"empty foot")
              marks[k] = digest(region)
              if let old = references[k] { try require(old == marks[k],"contact drift \(mode) \(frame) \(k)") }
              references[k] = marks[k]
            }
          }
          if m.contact == 1 {
            try require(player.head == Head(0,-2) && a.pose.head == 0 && a.pose.nod == 0,"cheek lock")
          }
          if movie {
            try FileHandle.standardOutput.write(contentsOf:raw)
            if [45,106,187,360,570,706,801,930,1202,1330,1900,2690,2930,3018,3026,3034,3040,3048,3054,3250].contains(frame) {
              try raw.write(to:dir.appendingPathComponent("shot-\(frame).bgra"))
            }
          } else if matrix {
            try raw.write(to:dir.appendingPathComponent("matrix-\(frame).bgra"))
          }
          let r = a.reader
          rows += "\(mode),\(w),\(h),\(frame),\(r.ticks),\(m.goal.rawValue),\(m.squat),\(m.rest),\(m.book),\(r.turn),"
          rows += "\(r.cursor.page),\(r.cursor.line),\(r.cursor.point),\(r.committed),\(r.reversals),\(r.restores),"
          rows += "\(player.head.yaw),\(player.head.pitch),\(movie ? r.expression : id),\(movie ? r.phone ?? -1 : slot),"
          rows += "\(body.live),\(body.high),\(cost),\(marks.joined(separator:",")),\(m.contact)\n"
        }
      }
      if movie {
        try require(body.full && a.reader.committed == 1 && a.reader.restores == 1
          && a.reader.reversals == 1 && a.reader.markErrors == 0,"demo")
      }
    }
  }
  try rows.write(to:dir.appendingPathComponent("frames.csv"),atomically:true,encoding:.utf8)
  try require(body.release(),"proof drain")
}
final class WindowProbe {
  private var pixels: MTLBuffer?
  private var previous = 0
  func copy(_ cmd: MTLCommandBuffer, _ t: MTLTexture, peak: Int) throws {
    let row = t.width*4, bytes = row*t.height
    if pixels == nil {
      let cost = Budget.aligned(t.device.heapBufferSizeAndAlign(length:bytes,options:.storageModeShared).size)
      try require(peak+cost <= 24*MiB,"window proof budget")
      pixels = t.device.makeBuffer(length:bytes,options:.storageModeShared)
      try require((pixels?.allocatedSize ?? Int.max) <= cost,"window proof allocation")
    }
    guard let buffer = pixels, buffer.length >= bytes, let b = cmd.makeBlitCommandEncoder()
      else { throw Failure("window proof") }
    b.copy(from:t,sourceSlice:0,sourceLevel:0,sourceOrigin:MTLOrigin(x:0,y:0,z:0),
           sourceSize:MTLSize(width:t.width,height:t.height,depth:1),to:buffer,
           destinationOffset:0,destinationBytesPerRow:row,destinationBytesPerImage:bytes)
    b.endEncoding()
  }

  func check(_ cmd: MTLCommandBuffer, _ t: MTLTexture, _ generation: Int, _ id: Int) throws {
    cmd.waitUntilCompleted()
    try require(cmd.status == .completed,"drawable readback")
    let w = t.width, h = t.height
    let data = Data(bytesNoCopy:pixels!.contents(),count:w*h*4,deallocator:.none)
    let neck = h*(generation%2 == 1 ? 20 : 45)/100
    let offset = (neck*w+w/2)*4
    try require(data[3] == 0 && data[offset+3] > 220 &&
      data[offset...offset+2].contains(where: { $0 > 20 }),"blank drawable")
    if generation != previous {
      let name = "window-\(generation)-\(id)-\(w)x\(h).bgra"
      try data.write(to:URL(fileURLWithPath:name),options:.withoutOverwriting)
      previous = generation
    }
  }
}
