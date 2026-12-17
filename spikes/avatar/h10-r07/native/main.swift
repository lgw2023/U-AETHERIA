import Foundation
import Darwin
// An absolute wake-up on a separate thread models an external player.
// No busy waiting. A missed deadline is retained in the interval trace.
@MainActor final class TestClock {
    private let queue = DispatchQueue(label:"H10.Playback.Pacer",qos:.userInteractive)
    private let origin = DispatchTime.now().uptimeNanoseconds
    func wake(_ index:Int) async {
        if index == 0 { return }
        let target = origin + UInt64((1e9 * Double(index)/60).rounded())
        let timer = DispatchSource.makeTimerSource(flags:.strict,queue:queue)
        await withCheckedContinuation { (continuation: CheckedContinuation<Void,Never>) in
            timer.setEventHandler { @Sendable in continuation.resume() }
            timer.schedule(deadline:DispatchTime(uptimeNanoseconds:target),leeway:.nanoseconds(0))
            timer.activate()
        }
        timer.cancel()
    }
    var ms: Double { Double(DispatchTime.now().uptimeNanoseconds-origin)/1e6 }
}
func peakRSS() -> Int {
    var info = rusage()
    getrusage(RUSAGE_SELF,&info)
    return info.ru_maxrss
}
func pixels(_ image: CGImage) -> Data {
    let ctx = CGContext(data:nil,width:600,height:800,bitsPerComponent:8,bytesPerRow:2400,
        space:CGColorSpace(name: CGColorSpace.sRGB)!,
        bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
    ctx.setBlendMode(.copy)
    ctx.draw(image,in:CGRect(x:0,y:0,width:600,height:800))
    return Data(bytes:ctx.data!,count:600*800*4)
}
import QuartzCore
let mainEntry = DispatchTime.now().uptimeNanoseconds
let dir = URL(fileURLWithPath: CommandLine.arguments[1])
let coldStart = DispatchTime.now().uptimeNanoseconds
let firstLayer = CALayer()
let layerReady = DispatchTime.now().uptimeNanoseconds
let cold = try Playback(dir,layer:firstLayer,bounds:CGRect(x:0,y:0,width:300,height:400),scale:2)
let indexed = DispatchTime.now().uptimeNanoseconds
cold.demand(0)
let inlineFirst = cold.shown == 0
await cold.drain()
let endCold = DispatchTime.now().uptimeNanoseconds
precondition(cold.shown == 0 && cold.count == Playback.capacity-1)
print("cold firstMs",Double(cold.committedAt-coldStart)/1e6,"fullMs",Double(endCold-coldStart)/1e6)
print("loadMs",Double(indexed-coldStart)/1e6,"demandToCommitMs",Double(cold.committedAt-indexed)/1e6)
precondition(pixels(firstLayer.contents as! CGImage) == pixels(try! cold.clip.decode(dir,at:0)))
print("mainNs",mainEntry,"coldNs",coldStart,"layerMs",Double(layerReady-coldStart)/1e6,
      "indexMs",Double(indexed-layerReady)/1e6,"commitNs",cold.committedAt,"fullNs",endCold)
print("PASS cold pixels", "inline",inlineFirst)
cold.demand(0.1)
precondition(cold.shown == 6 && cold.hits == 1)
await cold.close()
precondition(cold.count == 0 && cold.pending == 0 && firstLayer.contents == nil)
if CommandLine.arguments.contains("--first") { exit(0) }
let clip = try Portrait.load(dir)
let size = clip.frames.count
precondition(cold.clip.frames.count == size)
for i in 0..<size {
    let a = cold.clip.frames[i], b = clip.frames[i]
    precondition(a.hash == b.hash && a.file == b.file && a.tick == b.tick)
}
print("PASS full index",size)
print("sequence",dir.lastPathComponent,"baseline peak RSS bytes",peakRSS())
precondition([180,600].contains(size) && clip.index(at: -1) == 0 && clip.index(at: 11) == size-1)
let layer = CALayer()
for (w,h,s) in [(300,400,2),(390,844,3),(260,250,2)] {
    let bounds = CGRect(x:0,y:0,width:w,height:h)
    let rect = clip.rect(in:bounds)
    precondition(bounds.contains(rect) && rect.midX == bounds.midX && rect.maxY == bounds.maxY)
    let sample = try clip.decode(dir, at: 1)
    clip.present(sample,in:layer,bounds:bounds,scale:CGFloat(s))
    precondition(layer.contents != nil && !layer.isOpaque && layer.frame == rect)
    clip.present(nil,in:layer,bounds:bounds,scale:CGFloat(s))
    precondition(layer.contents == nil)
    print(bounds,rect)
}
for i in clip.frames.indices {
    try autoreleasepool {
        let t = (Double(i)+0.5)/60
        precondition(clip.index(at:t) == i)
        let image = try clip.decode(dir, at:t)
        let ctx = CGContext(data:nil,width:600,height:800,bitsPerComponent:8,bytesPerRow:2400,
                space:CGColorSpace(name: CGColorSpace.sRGB)!,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
        ctx.draw(image,in:CGRect(x:0,y:0,width:600,height:800))
        let bytes = ctx.data!.assumingMemoryBound(to:UInt8.self)
        precondition(bytes[3] == 0 && bytes[4*(400*600+300)+3] == 255)
    }
}
print("PASS", clip.frames.count, "frames")

let controller = try Playback(dir, layer: layer, bounds: CGRect(x:0,y:0,width:390,height:844), scale:3)
controller.demand(0)
await controller.drain()
precondition(controller.shown == 0 && layer.contents != nil)
for i in 10...109 { controller.demand(Double(i)/60) }
// Frames 10 and 11 are ready and must have been presented synchronously.
precondition(controller.shown == 11 && controller.hits == 2)
let beforePause = controller.delivered
controller.pause()
await controller.drain()
precondition(controller.shown == 11 && controller.delivered == beforePause && controller.pending == 0)
precondition(pixels(layer.contents as! CGImage) == pixels(try! clip.decode(dir,at:11.5/60)))
print("PASS retained cached 11, cancelled stale decodes")
controller.demand(2.8)
controller.demand(.init(0.52))
await controller.drain()
precondition(controller.shown == 31)
controller.resize(CGRect(x:0,y:0,width:300,height:400),scale:2)
precondition(layer.contentsScale == 2 && layer.frame == CGRect(x:0,y:0,width:300,height:400))
// Verify the actual CALayer contents across the whole strip, including refills.
await controller.close()
let stream = try Playback(dir,layer:layer,bounds:CGRect(x:0,y:0,width:300,height:400),scale:2)
try await stream.prime(0)
for i in 0..<size {
    let t = (Double(i)+0.5)/60
    stream.demand(t)
    await stream.drain()
    try autoreleasepool {
        let expected = try clip.decode(dir,at:t)
        precondition(stream.shown == i && layer.contents != nil)
        let actual = layer.contents as! CGImage
        precondition(pixels(actual) == pixels(expected))
    }
}
await stream.close()
precondition(stream.count == 0 && stream.pending == 0 && layer.contents == nil)
print("PASS",size,"exact decoded RGBA frames")
let timed = try Playback(dir,layer:layer,bounds:CGRect(x:0,y:0,width:390,height:844),scale:3)
for run in 1...3 {
    let warm = ContinuousClock.now
    try await timed.prime(0)
    print("warmup",warm.duration(to:.now),"prefetched",timed.count,"temporary bytes",0)
    precondition(timed.count == Playback.capacity)
    let start = ContinuousClock.now
    let before = timed.delivered, hits = timed.hits
    var missing = [Int]()
    var late = 0, overBudget = 0
    var maxLate = 0.0
    var times = [Double]()
    let clock = TestClock()
    for i in 0..<size {
        await clock.wake(i)
        let lag = clock.ms - Double(i)*1000/60
        maxLate = max(maxLate,lag)
        if lag > 1000/60 { overBudget += 1 }
        timed.demand((Double(i)+0.5)/60)
        times.append(clock.ms)
        if timed.shown != i { late += 1; missing.append(i) }
    }
    await timed.drain()
    let played = timed.delivered-before
    let intervals = zip(times.dropFirst(),times).map { $0.0-$0.1 }.sorted()
    let rate = Double(intervals.count)*1000 / (times.last! - times.first!)
    print("submission fps",rate,"p95",intervals[Int(Double(intervals.count-1)*0.95)],"p99",intervals[Int(Double(intervals.count-1)*0.99)],"max",intervals.last!,"long25",intervals.filter { $0>25 }.count)
    print("unavailable at deadline",missing)
    print("ticks ms",times)
    print("scheduler peak ms",maxLate,"ticks late by one period",overBudget,"workers",timed.workerPeak)
    print("run",run,"demands",size,"presented",played,"elapsed",start.duration(to:.now),"cache peak",timed.highWater,"hits",timed.hits-hits,"pending at tick",late)
    precondition(timed.failure == nil && timed.shown == size-1 && timed.highWater <= Playback.capacity && timed.workerPeak <= Playback.concurrency)
}
timed.demand(0.8)
await timed.close()
timed.demand(1.4)
await timed.drain()
let left = timed.count
precondition(timed.shown == nil && layer.contents == nil && left == 0 && timed.pending == 0)
print("PASS seek, pause, resize, release")

print("peak RSS bytes",peakRSS(),"ready",timed.count,"pending",timed.pending)
