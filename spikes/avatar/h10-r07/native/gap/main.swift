import Foundation
import QuartzCore
import CoreGraphics
func pixels(_ image: CGImage) -> Data {
    let ctx = CGContext(data:nil,width:600,height:800,bitsPerComponent:8,bytesPerRow:2400,
        space:CGColorSpace(name: CGColorSpace.sRGB)!,
        bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.setBlendMode(.copy)
    ctx.draw(image,in:CGRect(x:0,y:0,width:600,height:800))
    return Data(bytes:ctx.data!,count:600*800*4)
}
let layer = CALayer()
let source = URL(fileURLWithPath:CommandLine.arguments[1])
let stream = try Playback(source,layer:layer,bounds:CGRect(x:0,y:0,width:300,height:400),scale:2)
try await stream.prime(0)
stream.demand(0)
precondition(stream.shown == 0)
for i in 1...10 {
    // The host skips 18 old deadlines. Only request its new playhead.
    try await Task.sleep(for:.milliseconds(i == 5 ? 1250 : 300))
    let newIndex = i == 10 ? stream.clip.frames.count-1 : (i*18+(i>=5 ? 57 : 0)) % stream.clip.frames.count
    let begin = DispatchTime.now().uptimeNanoseconds
    stream.demand((Double(newIndex)+0.5)/60)
    await stream.drain()
    print("resume",i,"refilled",stream.count,"firstMs",Double(stream.committedAt-begin)/1e6,"fullMs",Double(DispatchTime.now().uptimeNanoseconds-begin)/1e6)
    precondition(pixels(layer.contents as! CGImage) == pixels(try! stream.clip.decode(source,at:(Double(newIndex)+0.5)/60)))
    precondition(stream.shown == newIndex && stream.pending == 0 && stream.count <= Playback.capacity)
}
await stream.close()
precondition(stream.delivered == 11 && stream.pending == 0 && stream.count == 0 && layer.contents == nil)
print("PASS 10 long skips, no obsolete frames, released")
