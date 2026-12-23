import AVFoundation
import Metal
import VideoToolbox
import IOSurface

// One ordered, synchronous output. The renderer finishes sampling before advance().
final class Stream {
  struct Fault:Error { let detail:String; init(_ s:String){detail=s} }
  let reader:AVAssetReader, output:AVAssetReaderTrackOutput, session:VTDecompressionSession
  let cache:CVMetalTextureCache
  private(set) var index = -1
  private(set) var views = [MTLTexture]()
  private var leases = [CVMetalTexture]()
  private var surface:CVPixelBuffer?
  private(set) var seen = [UInt32:Int]()
  private(set) var peak = 0
  let w:Int,h:Int
  final class Source: @unchecked Sendable {
    let asset:AVURLAsset
    private(set) var track:AVAssetTrack?
    private(set) var format:CMFormatDescription?
    init(_ file:URL) throws {
      asset = AVURLAsset(url:file)
      let ready = DispatchSemaphore(value:0)
      Task.detached { [self] in
        defer { ready.signal() }
        guard let t = try? await asset.loadTracks(withMediaType:.video).first,
              let formats = try? await t.load(.formatDescriptions), formats.count == 1,
              let chars = try? await t.load(.mediaCharacteristics),chars.contains(.containsAlphaChannel)
        else { return }
        track = t
        format = formats[0]
      }
      guard ready.wait(timeout:.now()+5) == .success, format != nil else { throw Fault("alpha track") }
    }
  }
  init(_ src:Source,_ device:MTLDevice) throws {
    guard let track = src.track, let fmt = src.format else { throw Fault("track") }
    let dim = CMVideoFormatDescriptionGetDimensions(fmt)
    w = Int(dim.width); h = Int(dim.height)
    guard (w==600 && h==1040) || (w==540 && h==960) else { throw Fault("dimensions") }
    reader = try AVAssetReader(asset:src.asset)
    output = AVAssetReaderTrackOutput(track:track,outputSettings:nil)
    output.alwaysCopiesSampleData = false
    reader.add(output)
    var c:CVMetalTextureCache?
    guard reader.startReading(), CVMetalTextureCacheCreate(nil,nil,device,nil,&c)==0,let cache = c
    else { throw Fault("reader") }
    self.cache = cache
    var s:VTDecompressionSession?
    let attrs:[CFString:Any] = [kCVPixelBufferPixelFormatTypeKey:kCVPixelFormatType_420YpCbCr8VideoRange_8A_TriPlanar,
      kCVPixelBufferMetalCompatibilityKey:true,kCVPixelBufferIOSurfacePropertiesKey:[:] as [String:Any]]
    let rc = VTDecompressionSessionCreate(allocator:nil,formatDescription:fmt,
      decoderSpecification:[kVTVideoDecoderSpecification_RequireHardwareAcceleratedVideoDecoder:true] as CFDictionary,
      imageBufferAttributes:attrs as CFDictionary,outputCallback:nil,decompressionSessionOut:&s)
    guard rc == 0,let valid = s else { throw Fault("require hardware \(rc)") }
    session = valid
    VTSessionSetProperty(session,key:kVTDecompressionPropertyKey_OutputPoolRequestedMinimumBufferCount,value:1 as NSNumber)
  }
  var hardware:Bool {
    var value:Unmanaged<CFTypeRef>?
    return VTSessionCopyProperty(session,key:kVTDecompressionPropertyKey_UsingHardwareAcceleratedVideoDecoder,
      allocator:nil,valueOut:&value)==0 && (value?.takeRetainedValue() as? Bool)==true
  }
  func advance() throws {
    // The caller fenced the previous command. Return the pixel to VT, keep only the
    // Metal plane views on the same surface. Reject a different output before reuse.
    leases.removeAll(); surface = nil
    var next = output.copyNextSampleBuffer()
    while next?.numSamples == 0 { next = output.copyNextSampleBuffer() }
    guard let sample = next,
      CMTimeCompare(sample.presentationTimeStamp,CMTime(value:Int64(index+1),timescale:24)) == 0
    else { throw Fault("sample timing") }
    var pixel:CVPixelBuffer?
    let rc = VTDecompressionSessionDecodeFrame(session,sampleBuffer:sample,flags:[],infoFlagsOut:nil) {
      status,_,image,_,_ in if status == 0 { pixel = image }
    }
    guard rc==0,let b = pixel,hardware, CVPixelBufferGetWidth(b)==w,CVPixelBufferGetHeight(b)==h,
      let ref = CVPixelBufferGetIOSurface(b)?.takeUnretainedValue() else {
      throw Fault("decode \(rc), hardware=\(hardware), pixel=\(pixel != nil)")
    }
    let size = IOSurfaceGetAllocSize(ref)
    seen[IOSurfaceGetID(ref)] = size
    guard seen.count == 1, size <= 1632*1024, CVPixelBufferGetPlaneCount(b)==3 else { throw Fault("missing alpha plane") }
    if views.isEmpty {
      for i in 0..<3 {
        var tex:CVMetalTexture?
        guard CVMetalTextureCacheCreateTextureFromImage(nil,cache,b,nil,i==1 ? .rg8Unorm : .r8Unorm,
                CVPixelBufferGetWidthOfPlane(b,i),CVPixelBufferGetHeightOfPlane(b,i),i,&tex)==0,
              let texture = tex,let t = CVMetalTextureGetTexture(texture),let mapped = t.iosurface,
              IOSurfaceGetID(mapped)==IOSurfaceGetID(ref) else { throw Fault("mapping") }
        views.append(t)
        leases.append(texture)
      }
    }
    peak = max(peak,size)
    surface = b; index += 1
  }
  deinit {
    views.removeAll(); leases.removeAll(); surface = nil
    VTDecompressionSessionInvalidate(session)
    CVMetalTextureCacheFlush(cache,0)
    reader.cancelReading()
  }
}
