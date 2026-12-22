import Foundation
import Metal

func anchorFace(_ pose:Destination) -> Affect {
  var face = Affect()
  if pose == .read { face.lids = 0.35; face.trackedGaze = SIMD2(0,0.65) }
  if pose == .rest { face.lids = 1 }
  return face
}

// Render neutral endpoints from the same signed layers and actual GPU pipeline as playback.
func anchors(_ player:StageH6,_ body:Wardrobe,_ folder:URL) throws {
  let gpu = player.queue.device
  let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,width:600,height:1040,mipmapped:false)
  d.usage = .renderTarget
  d.storageMode = .shared
  guard let target = gpu.makeTexture(descriptor:d), target.allocatedSize+Wardrobe.peak <= 24*MiB
  else { throw Failure("anchor capture") }
  for (name,dest) in [("R3",Destination.stand),("S1",.sit),("S2",.read),("S3",.rest),("stool",.sit)] {
    try autoreleasepool {
      var reader = Reader()
      body.motion.sample(dest,&reader)
      body.motion.previewPose()
      player.head = dest == .rest ? Head(0,-2) : Head()
      let selected = try body.select(dest == .stand,fenced:true)
      guard selected,let cmd = player.queue.makeCommandBuffer() else { throw Failure("anchor selection") }
      try body.encode(cmd,target,Pose(),anchorFace(dest),stoolOnly:name == "stool")
      cmd.commit()
      cmd.waitUntilCompleted()
      try require(cmd.status == .completed,"anchor readback")
      var data = Data(count:600*1040*4)
      data.withUnsafeMutableBytes {
        target.getBytes($0.baseAddress!,bytesPerRow:2400,from:MTLRegionMake2D(0,0,600,1040),mipmapLevel:0)
      }
      try data.write(to:folder.appendingPathComponent(name+".bgra"))
    }
  }
  try require(body.release(),"anchor drain")
}
