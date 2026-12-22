import Foundation
import Metal

func record(_ player:StageH6,_ body:Wardrobe,_ dir:URL,_ stress:Bool) throws {
  let h = try Hybrid(player,body,dir)
  h.diagnostics = true
  let gpu = h.device
  let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,width:600,height:1040,mipmapped:false)
  d.usage = .renderTarget
  d.storageMode = .shared
  guard let target = gpu.makeTexture(descriptor:d),
        target.allocatedSize+Hybrid.ceiling<=24*MiB else { throw Failure("target") }
  var raw = Data(count:600*1040*4)
  var csv = "frame,state,edge,index,tick,turn,commit,undo,charged,device,output,drains,retired,plate,phone,expression\n"
  if !stress { h.command(19) }
  var n = 0, sampled = -1
  while stress ? h.crossings<60 : !h.done {
    try require(n<12000,"score timeout")
    try autoreleasepool {
      if stress && h.edge==0 { h.command(h.state == .stand ? 12 : 10) }
      guard let cmd = player.queue.makeCommandBuffer() else { throw Failure("proof queue") }
      try h.render(cmd,target,ticks:stress ? 5 : 2)
      cmd.commit()
      cmd.waitUntilCompleted()
      try require(cmd.status == .completed && h.charged<=Hybrid.ceiling,"proof budget")
      if h.edge != 0 && h.frame == 24 && sampled != h.crossings && ProcessInfo.processInfo.environment["H7C_MAP"]=="1" {
        sampled = h.crossings
        // Freeze the sole output after GPU completion for a companion vmmap snapshot.
        let url = dir.appendingPathComponent("map.ready")
        let row = "\(getpid()),\(h.crossings),\(gpu.currentAllocatedSize),\(target.allocatedSize)"
        try row.write(to:url,atomically:true,encoding:.utf8)
        let end = Date().addingTimeInterval(20)
        while FileManager.default.fileExists(atPath:url.path) {
          try require(Date()<end,"map timeout")
          Thread.sleep(forTimeInterval:0.02)
        }
      }
      let r = h.actor.reader
      csv += "\(n),\(h.state.rawValue),\(h.edge),\(h.frame),\(r.ticks),\(r.turn),\(r.committed),\(r.reversals),"
      csv += "\(h.charged),\(gpu.currentAllocatedSize),\(target.allocatedSize),\(h.crossings),\(body.retired),\(h.actor.affect.plate),\(h.actor.affect.phoneme),\(h.expression)\n"
      if !stress {
        raw.withUnsafeMutableBytes {
          target.getBytes($0.baseAddress!,bytesPerRow:2400,from:MTLRegionMake2D(0,0,600,1040),mipmapLevel:0)
        }
        try FileHandle.standardOutput.write(contentsOf:raw)
      }
      n += 1
    }
  }
  try require(h.close(),"release")
  let prefix = stress ? "stress" : "movie"
  try csv.write(to:dir.appendingPathComponent(prefix+".csv"),atomically:true,encoding:.utf8)
  try h.log.write(to:dir.appendingPathComponent(prefix+"-decode.csv"),atomically:true,encoding:.utf8)
  if !stress {
    try require(h.actor.reader.committed==1 && h.actor.reader.reversals==1 && h.crossings==6,"incomplete circuit")
  }
}
