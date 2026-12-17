import Foundation
import CoreGraphics
import Compression

// Offline, one frame at a time. Store premultiplied sRGB with the same
// orientation and byte order as the exact CALayer pixel comparison.
let dir = URL(fileURLWithPath: CommandLine.arguments[1])
let clip = try Portrait.load(dir)
let folder = dir.appendingPathComponent("fast")
try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
let w=clip.width, h=clip.height, size=w*h*4
var bytes=0
for i in clip.frames.indices {
    try autoreleasepool {
        let image = try clip.decode(dir,at:(Double(i)+0.5)/60)
        let ctx = CGContext(data:nil,width:w,height:h,bitsPerComponent:8,bytesPerRow:w*4,
            space:CGColorSpace(name:CGColorSpace.sRGB)!,
            bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        ctx.setBlendMode(.copy)
        ctx.draw(image,in:CGRect(x:0,y:0,width:w,height:h))
        let src = ctx.data!.assumingMemoryBound(to:UInt8.self)
        if i == 0 {
            try Data(bytes:src,count:size).write(to:folder.appendingPathComponent(clip.frames[0].hash+".rgba"),options:.atomic)
        }
        var compressed=Data(count:size+65536)
        let n = compressed.withUnsafeMutableBytes { dst in
            compression_encode_buffer(dst.bindMemory(to:UInt8.self).baseAddress!,dst.count,src,size,nil,COMPRESSION_LZ4)
        }
        guard n>0 else { throw ClipError.invalidImage }
        compressed.count=n
        let path=folder.appendingPathComponent(clip.frames[i].hash+".lz4")
        try compressed.write(to:path,options:.atomic)
        bytes+=n
    }
}
try clip.writeIndex(dir)
let test = try Portrait.load(dir,accelerated:true)
precondition(test.frames.map(\.hash)==clip.frames.map(\.hash) && test.frames.map(\.file)==clip.frames.map(\.file))
print("packed",clip.frames.count,"LZ4 bytes",bytes)
