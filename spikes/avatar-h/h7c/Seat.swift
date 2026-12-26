import CryptoKit
import Metal
import Foundation

struct Seat {
  static let revision = "36ea76cf0f3c96a328f324b51db8b5e4f2dfbc14d5bb9c3bb45aec18209bdda8"
  let index, colors: Data
  let descriptor: MTLTextureDescriptor

  private struct File: Decodable {
    let names: [String], rects: [[Int]], tiles: Int, table: Data, colors: Data
  }
  init(_ url: URL,_ key: URL) throws {
    let pub = try snapshot(key,65), bytes = try snapshot(url,6*MiB)
    let sig = try P256.Signing.ECDSASignature(derRepresentation:
      snapshot(url.appendingPathExtension("sig"),128))
    let issuer = try P256.Signing.PublicKey(x963Representation:pub)
    try require(digest(pub) == "97ce487387e00854314735ab2cda952def6560d2ae486675296a237178507720" &&
      digest(bytes) == Self.revision &&
      issuer.isValidSignature(sig,for:bytes),"H7C issuer, signature or revision")
    let f = try JSONDecoder().decode(File.self,from:bytes)
    let order = "rear seat front tail legs reading pinch bodice lap lean palm liftTail lift rearShin support cover turnPinch turnRelease leaf"
    try require(f.names.joined(separator:" ") == order && f.rects.count == 19 &&
      (1...16384).contains(f.tiles) && f.table.count <= 60000,"H7C manifest")
    var h = [SIMD4<Int32>](), i = 0, count = 0
    for r in f.rects {
      try require(r.count == 4 && (-150...800).contains(r[0]) && (0..<2080).contains(r[1]) &&
        (1...800).contains(r[2]) && (1...2080-r[1]).contains(r[3]),"crop")
      h.append(SIMD4(r.map(Int32.init)))
      var w = r[2], height = r[3], last = -1
      for _ in 0..<11 {
        if last >= 0 { h.append(h[last]); continue }
        h.append(SIMD4(Int32(i),Int32(w),Int32(height),Int32((w+15)/16)))
        if w == 1 && height == 1 { last = h.count-1 }
        let end = i + ((w+15)/16)*((height+15)/16)
        try require(end*2 <= f.table.count,"short map")
        while i < end {
          let id = Int(f.table[2*i])+256*Int(f.table[2*i+1])
          try require(id <= count+1,"unmapped tile")
          count = max(id,count)
          i += 1
        }
        w = max(1,w/2); height = max(1,height/2)
      }
      try require(last >= 0,"mip")
    }
    let rows = (count+63)/64*16
    try require(count == f.tiles && i*2 == f.table.count && f.colors.count == 1024*rows,"size")
    index = h.withUnsafeBytes { Data($0) } + f.table
    #if NATIVE_SCENES
    colors = coldStorage(f.colors)
    #else
    colors = f.colors
    #endif
    descriptor = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.astc_4x4_ldr,width:1024,
      height:rows,mipmapped:false)
    descriptor.storageMode = .shared
    descriptor.usage = .shaderRead
  }

  func upload(_ heap: MTLHeap,_ stage: MTLBuffer,_ limit: Int) throws -> MTLTexture {
    guard let t = heap.makeTexture(descriptor:descriptor), t.allocatedSize <= limit
      else { throw Failure("H7C storage") }
    colors.withUnsafeBytes { ptr in
      for i in stride(from:0,to:ptr.count,by:stage.length) {
        let n = min(stage.length,ptr.count-i)
        stage.contents().copyMemory(from:ptr.baseAddress!.advanced(by:i),byteCount:n)
        t.replace(region:MTLRegionMake2D(0,i/1024,1024,n/1024),mipmapLevel:0,
                  withBytes:stage.contents(),bytesPerRow:4096)
      }
    }
    return t
  }
}
