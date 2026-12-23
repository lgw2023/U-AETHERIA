import Foundation
import Metal

// Offline check of the actual hardware-decoded alpha plane, including both
// endpoints. The regions enclose the two screen marks after boot registration.
@main struct CheckAlpha {
  struct Clip: Decodable { let frames: Int }
  static func main() throws {
    guard let gpu = MTLCreateSystemDefaultDevice(), CommandLine.arguments.count > 1
    else { throw Stream.Fault("usage: check-alpha clip.mov ...") }
    print("width,clip,frame,topLeftMax,bottomRightMax")
    for path in CommandLine.arguments.dropFirst() {
      try autoreleasepool {
        let file = URL(fileURLWithPath:path)
        let meta = file.deletingPathExtension().appendingPathExtension("json")
        let count = try JSONDecoder().decode(Clip.self,from:Data(contentsOf:meta)).frames
        let s = try Stream(Stream.Source(file),gpu)
        let boxes = s.w == 540 ? [(0,0,96,60),(360,915,180,45)] :
                                 [(0,0,96,44),(400,1010,200,30)]
        guard let queue = gpu.makeCommandQueue(),
              let dst = gpu.makeBuffer(length:2*256*64,options:.storageModeShared)
        else { throw Stream.Fault("readback") }
        for i in 0..<count {
          try autoreleasepool {
            try s.advance()
            let alpha = s.views[2]
            guard alpha.width == s.w, alpha.height == s.h,
                  let cmd = queue.makeCommandBuffer(), let blit = cmd.makeBlitCommandEncoder()
            else { throw Stream.Fault("alpha plane") }
            for (slot,box) in boxes.enumerated() {
              let (x,y,w,h) = box
              blit.copy(from:alpha,sourceSlice:0,sourceLevel:0,sourceOrigin:MTLOriginMake(x,y,0),
                        sourceSize:MTLSizeMake(w,h,1),to:dst,destinationOffset:slot*256*64,
                        destinationBytesPerRow:256,destinationBytesPerImage:256*h)
            }
            blit.endEncoding()
            cmd.commit()
            cmd.waitUntilCompleted()
            guard cmd.status == .completed else { throw Stream.Fault("blit") }
            let maxima = boxes.enumerated().map { slot,box -> UInt8 in
              let base = dst.contents().assumingMemoryBound(to:UInt8.self)+slot*256*64
              return (0..<box.3).map { y in
                UnsafeBufferPointer(start:base+y*256,count:box.2).max()!
              }.max()!
            }
            print("\(s.w),\(file.deletingPathExtension().lastPathComponent),\(i),\(maxima[0]),\(maxima[1])")
            guard maxima == [0,0] else { throw Stream.Fault("nonzero corner") }
          }
        }
      }
    }
  }
}
