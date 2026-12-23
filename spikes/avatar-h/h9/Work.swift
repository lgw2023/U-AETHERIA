import Foundation
import Metal

enum Work {
  static func load(_ file:URL) throws -> Data {
    try decode(snapshot(file,3*MiB))
  }
  static func decode(_ data:Data) throws -> Data {
    var w = 608, h = 1664, entries = 0
    var header = [SIMD4<Int32>(96,384,608,1664)]
    for _ in 0..<11 {
      header.append(SIMD4(Int32(entries),Int32(w),Int32(h),Int32((w+15)/16)))
      entries += ((w+15)/16)*((h+15)/16)
      w = max(1,w/2); h = max(1,h/2)
    }
    try require(data.count>entries*2,"work map")
    var count = 0
    for i in 0..<entries {
      let slot = Int(data[2*i])+256*Int(data[2*i+1])
      if slot>0 {
        count += 1
        try require(slot==count,"work slot")
      }
    }
    try require(count<=3000 && 2*entries+count*1024==data.count,"work length")
    var result = header.withUnsafeBytes { Data($0) }
    result.count = 168*16
    result.append(data.prefix(2*entries))
    try require(result.count<=32768,"work metadata")
    result.count = 32768
    result.append(data.dropFirst(2*entries))
    return result
  }
}

#if !NATIVE_SCENES
func workProof(_ player:StageH6,_ body:Wardrobe,_ dir:URL) throws {
  let gpu = player.queue.device
  let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:Renderer.format,width:600,height:1040,mipmapped:false)
  d.storageMode = .shared; d.usage = .renderTarget
  guard let t = gpu.makeTexture(descriptor:d) else { throw Failure("work target") }
  try require(body.release(),"work retirement")
  body.work = true
  guard try body.select(true,fenced:true) else { throw Failure("work upload") }
  var csv = "expression,phone,yaw,resident,uploadPeak,deviceNoTarget,bootR,bootL,face\n"
  var soles = [String]()
  for i in -1..<324 {
    try autoreleasepool {
      let id = max(0,i)/27+1, phone = (max(0,i)/3)%9, yaw = i<0 ? 0 : i%3*12-12
      var mixer = Mixer()
      if id==6 { mixer.select(.E06) } else if id != 1 { mixer.painted(id) }
      for _ in 0..<120 { mixer.advance(1/120) }
      var face = mixer.current
      if i>=0 {
        face.phoneme = phone
        body.drape.breath = sin(Double(i)*0.11)
        body.drape.drift = cos(Double(i)*0.14)
        body.drape.offset = SIMD2(2,-2)*body.drape.breath
      }
      player.head = Head(Double(yaw),0)
      guard let cmd = player.queue.makeCommandBuffer() else { throw Failure("work probe") }
      try body.encode(cmd,t,Pose(mouth:i<0 ? 0 : 0.87),face)
      cmd.commit(); cmd.waitUntilCompleted()
      try require(cmd.status == .completed,"work render")
      var data = Data(count:600*1040*4)
      data.withUnsafeMutableBytes {
        t.getBytes($0.baseAddress!,bytesPerRow:2400,from:MTLRegionMake2D(0,0,600,1040),mipmapLevel:0)
      }
      func region(_ x:Int,_ y:Int,_ w:Int,_ h:Int) throws -> String {
        var part = Data()
        for j in y..<y+h {
          let pos = (j*600+x)*4
          part.append(data[pos..<pos+w*4])
        }
        try require(part.contains(where: { $0 != 0 }),"empty probe")
        return digest(part)
      }
      let contacts = try [region(246,938,71,60),region(325,904,78,62)]
      if i<0 { soles = contacts }
      try require(contacts==soles,"boot motion")
      let measured = gpu.currentAllocatedSize-t.allocatedSize
      try require(measured<=1753*MiB/100 && body.uploadPeak-t.allocatedSize<=1778*MiB/100,"work device peak \(measured) \(body.uploadPeak-t.allocatedSize)")
      if i<0 || phone==0 || id==2 {
        let file = i<0 ? "H9" : "rig-\(id)-\(phone)-\(yaw)"
        try data.write(to:dir.appendingPathComponent(file+".bgra"))
      }
      if i>=0 {
        csv += "\(id),\(phone),\(yaw),\(body.live),\(body.uploadPeak-t.allocatedSize),\(measured),\(contacts[0]),\(contacts[1]),\(try region(216,50,180,160))\n"
      }
    }
  }
  try csv.write(to:dir.appendingPathComponent("rig.csv"),atomically:true,encoding:.utf8)
  try require(body.release(),"work release")
}
#endif
