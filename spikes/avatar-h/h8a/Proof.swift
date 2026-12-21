import Metal
import Foundation

// Offline readback only. No capture resource exists in interactive or timed runs.
func verify(_ player: StageH6,_ body: Wardrobe,_ dir: URL) throws {
  print(player.queue.device.name,player.loading,body.base,body.live,body.high)
  try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
  var rows = "case,width,height,frame,generation,tick,yaw,pitch,expression,phone,blink,breath,tailR,tailL,soleSHA256,live,peak,captureBytes\n"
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
      var soles: Data?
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
          var hash = ""
          if full {
            let band = raw.suffix(from:(h*92/100)*4*w)
            if soles == nil { soles = Data(band) }
            try require(band.elementsEqual(soles!),"foot drift")
            for sign in [-1,1] {
              let foot = w/2 + sign*h/26
              try require(raw[4*(h*93/100*w+foot)+3]>200,"missing boot")
            }
            hash = digest(soles!)
          }
          try file.write(contentsOf:raw)
          let shift = body.drape.offset
          rows += "\(mode),\(w),\(h),\(frame),\(body.generation),\(state.3),\(state.0.yaw),\(state.0.pitch),\(id),\(slot),\(state.1.blink),\(state.1.breath),\(shift.x),\(shift.y),\(hash),\(body.live),\(body.high),\(cost)\n"
        }
      }
    }
  }
  try rows.write(to:dir.appendingPathComponent("frames.csv"),atomically:true,encoding:.utf8)
  try require(body.release(),"audit drain")
}
