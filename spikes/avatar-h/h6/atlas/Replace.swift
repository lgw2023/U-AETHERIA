import Foundation
import Metal

// A page update is quiescent: the preview and offline acceptance runner never
// share a queue. The old page remains bound until the staged copy completes.
// Publication copies into that same allocation. No second persistent atlas.
func replaceTest(_ p: Package, _ base: Painted, _ candidate: Painted) throws {
    try require(base.sources["C2"] == nil && candidate.sources["C2"] != nil &&
                candidate.sources.filter { $0.key != "C2" } == base.sources,"different sources")
    for (a,b) in zip(base.entries,candidate.entries) {
        try require(a.key == b.key && a.address == b.address && a.limit == b.limit,"different layout")
    }
    let target = 2
    for (i,pair) in zip(base.pages,candidate.pages).enumerated() {
        let (a,b) = pair
        try require(a.w == b.w && a.h == b.h,"page extent")
        if i != target { try require(a.bytes == b.bytes,"unrelated page"); continue }
        var masked = b.bytes
        for c in base.entries where c.key.hasPrefix("s") {
            try require(c.page == target,"scattered speech")
            for y in c.v-2..<c.v+c.h+2 {
                let j = 4*(a.w*y+c.u-2)
                masked.resetBytes(in:j..<j+4*(c.w+4))
            }
        }
        try require(masked == a.bytes && a.bytes != b.bytes,"unexpected change")
    }
    let host = try autoreleasepool { try StageH6(p,base) }
    let device = host.queue.device
    var budget = Ledger()
    try budget.add(host.resident)
    print(device.name,"steady",host.resident,"startup",host.loading)
    func verifyBytes(_ texture: MTLTexture, _ page: Painted.Page) throws {
        var bytes = [UInt8](repeating:0,count:page.bytes.count)
        texture.getBytes(&bytes,bytesPerRow:page.w*4,from:MTLRegionMake2D(0,0,page.w,page.h),mipmapLevel:0)
        try require(Data(bytes) == page.bytes,"GPU mismatch")
    }
    for i in host.pages.indices {
        let active = host.pages[i], page = candidate.pages[i]
        try verifyBytes(active,base.pages[i])
        for cancel in [true,false] {
            weak var staged: AnyObject?
            weak var staging: AnyObject?
            try autoreleasepool {
                let desc = MTLTextureDescriptor.texture2DDescriptor(pixelFormat:.rgba8Unorm,
                    width:page.w,height:page.h,mipmapped:false)
                desc.storageMode = .shared
                desc.usage = .shaderRead
                let size = max(active.allocatedSize,device.heapTextureSizeAndAlign(descriptor:desc).size)
                let stride = (page.w*4+255) & ~255
                let length = stride*page.h
                let upload = (device.heapBufferSizeAndAlign(length:length,options:.storageModeShared).size+16383) & ~16383
                try budget.begin(old:size,new:size,staging:upload)
                guard let next = device.makeTexture(descriptor:desc),
                      let buffer = device.makeBuffer(length:length,options:.storageModeShared)
                    else { throw Failure("upload") }
                try require(next.allocatedSize <= size && buffer.allocatedSize <= upload,"allocation \(next.allocatedSize)/\(size), \(buffer.allocatedSize)/\(upload)")
                staged = next
                staging = buffer
                page.bytes.withUnsafeBytes { src in
                    for y in 0..<page.h {
                        buffer.contents().advanced(by:y*stride).copyMemory(
                            from:src.baseAddress!.advanced(by:y*page.w*4),byteCount:page.w*4)
                    }
                }
                guard let cmd = host.queue.makeCommandBuffer(), let copy = cmd.makeBlitCommandEncoder()
                    else { throw Failure("blit") }
                copy.copy(from:buffer,sourceOffset:0,sourceBytesPerRow:stride,sourceBytesPerImage:length,
                    sourceSize:MTLSizeMake(page.w,page.h,1),to:next,destinationSlice:0,destinationLevel:0,
                    destinationOrigin:MTLOriginMake(0,0,0))
                copy.endEncoding()
                cmd.commit()
                try rejects { try budget.begin(old:size,new:size,staging:upload) }
                cmd.waitUntilCompleted()
                try require(cmd.status == .completed,"copy failure")
                try verifyBytes(next,page)
                if !cancel {
                    guard let commit = host.queue.makeCommandBuffer(),let blit = commit.makeBlitCommandEncoder()
                        else { throw Failure("publication") }
                    blit.copy(from:next,to:active)
                    blit.endEncoding()
                    commit.commit()
                    commit.waitUntilCompleted()
                    try require(commit.status == .completed,"publication failed")
                }
                try budget.completed(cancel:cancel)
                try rejects { try budget.begin(old:size,new:size,staging:upload) }
                print("page",i,cancel ? "cancel":"publish",size,upload,"peak",host.resident+size+upload)
            }
            try require(staged == nil && staging == nil,"upload retained")
            try budget.reclaimed()
            try verifyBytes(active,cancel ? base.pages[i]:page)
        }
    }
    let peak = max(host.loading,budget.high)
    try require(24*MiB-peak >= 5*MiB,"headroom")
    print("PASS switching",budget.high,"inclusive",peak,"reserve",24*MiB-peak)
}
