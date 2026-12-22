import Metal
import Foundation

// Offline readback only. No capture resource exists in interactive or timed runs.
func verify(_ player: StageH6,_ body: Wardrobe,_ dir: URL) throws {
  print(player.queue.device.name,player.loading,body.base,body.live,body.high)
  try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
  // Release the wardrobe before allocating a full H01 audit surface.
  try require(body.release(),"neutral drain")
  let neutral = try player.sample(Pose(),Affect())
  try neutral.encode().write(to:dir.appendingPathComponent("E01.png"))
  var rows = "case,width,height,frame,generation,tick,yaw,pitch,expression,phone,blink,breath,tailR,tailL,frontSHA256,rearSHA256,live,peak,captureBytes\n"
  for (w,h,mode,n) in [(600,1040,"matrix",324),(600,1040,"switch",480),
                        (300,520,"motion",600),(600,1040,"motion",600),
                        (220,380,"motion",600),(440,760,"motion",600)] {
    try autoreleasepool {
      let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,
        width:w,height:h,mipmapped:false)
      d.storageMode = .shared; d.usage = .renderTarget
      let gpu = player.queue.device
      let cost = Budget.aligned(gpu.heapTextureSizeAndAlign(descriptor:d).size)
      guard cost+body.high <= 24*MiB,let capture = gpu.makeTexture(descriptor:d),
        capture.allocatedSize <= cost else { throw Failure("capture budget") }
      let url = dir.appendingPathComponent("\(mode)-\(w).bgra")
      try require(FileManager.default.createFile(atPath:url.path,contents:nil),"raw")
      let file = try FileHandle(forWritingTo:url)
      defer { try? file.close() }
      var acting = Acting(), track = Tracking(), mixer = Mixer()
      var soles = [Data]()
      body.drape = Drape()
      var raw = Data(count:w*h*4)
      for frame in 0..<n {
        try autoreleasepool {
          let matrix = mode == "matrix"
          let id = matrix ? frame/27+1 : (frame/50)%12+1
          let slot = matrix ? (frame/3)%9 : (frame/32)%9
          if matrix || frame%50 == 0 {
            if id == 6 { mixer.select(.E06) }
            else if id == 1 { mixer.select(nil) }
            else { mixer.painted(id) }
          }
          for _ in 0..<2 {
            acting.step()
            mixer.advance(matrix ? 1 : 1/120)
            acting.affect = mixer.current
            acting.affect.phoneme = slot
            acting.pose.mouth = 1
            if matrix { acting.pose.blink = 0 }
            track.step(&acting,pointer:nil,demo:!matrix,reduced:false)
            player.head = matrix ? Head(Double(frame%3-1)*12) : track.head
            body.drape.step(acting,player.head,reduced:false)
          }
          let full = mode != "switch" || (frame/120)%2 == 1
          let state = (player.head,acting.pose,acting.affect,acting.reader.ticks)
          if full != body.full {
            let old = body.generation
            let refused = try body.select(full,fenced:false)
            try require(!refused && body.generation==old,"early release")
          }
          let ready = try body.select(full,fenced:true)
          try require(ready && full == body.full && state.0 == player.head && state.1 == acting.pose
            && state.2 == acting.affect && state.3 == acting.reader.ticks,"phase change")
          guard let cmd = player.queue.makeCommandBuffer() else { throw Failure("command") }
          try body.encode(cmd,capture,acting.pose,acting.affect)
          cmd.commit()
          cmd.waitUntilCompleted()
          try require(cmd.status == .completed,"GPU")
          raw.withUnsafeMutableBytes {
            capture.getBytes($0.baseAddress!,bytesPerRow:4*w,from:MTLRegionMake2D(0,0,w,h),mipmapLevel:0)
          }
          let neck = full ? Int(Double(h)*0.199) : Int(Double(h)*0.537)
          try require(raw[3]==0 && raw[4*(neck*w+w/2)+3]>220,"neck gap or blank")
          var hashes = ["",""]
          if full {
            for (index, foot) in [(366,1978),(501,1924)].enumerated() {
              let x = w/2 + (foot.0-400)*h/2080, y = foot.1*h/2080
              let radius = h*64/2080
              var band = Data()
              for row in y-h*55/2080...y+h*12/2080 {
                let offset = 4*(row*w+x-radius)
                band.append(raw[offset..<offset+8*radius])
              }
              try require(raw[4*((y-h*12/2080)*w+x)+3]>200,"missing contact")
              if soles.count == index { soles.append(band) }
              try require(band == soles[index],"contact drift \(index)")
              hashes[index] = digest(band)
            }
          }
          try file.write(contentsOf:raw)
          let shift = body.drape.offset
          rows += "\(mode),\(w),\(h),\(frame),\(body.generation),\(state.3),\(state.0.yaw),\(state.0.pitch),\(id),\(slot),\(state.1.blink),\(state.1.breath),\(shift.x),\(shift.y),\(hashes[0]),\(hashes[1]),\(body.live),\(body.high),\(cost)\n"
        }
      }
    }
  }
  try rows.write(to:dir.appendingPathComponent("frames.csv"),atomically:true,encoding:.utf8)
  try require(body.release(),"audit drain")
}

// Separate diagnostic run. Read only this app's own drawable before presentation.
// One shared buffer, synchronized after commit. Never used for timing or preview.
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
    let neck = h*(generation%2 == 1 ? 20 : 54)/100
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
