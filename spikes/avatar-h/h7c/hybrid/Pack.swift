import AVFoundation
import VideoToolbox

// stdin: tightly packed premultiplied BGRA. Each sample is independently seekable.
@main struct Pack {
  static func main() throws {
    let args = CommandLine.arguments
    guard args.count == 4, let w = Int(args[2]), let h = Int(args[3]),
          [(600,1040),(540,960),(432,768),(360,640)].contains(where: { $0 == (w,h) })
    else { throw Failure("output.mov width height") }
    let writer = try AVAssetWriter(outputURL:URL(fileURLWithPath:args[1]),fileType:.mov)
    let settings: [String:Any] = [
      AVVideoCodecKey: AVVideoCodecType.hevcWithAlpha,
      AVVideoWidthKey:w, AVVideoHeightKey:h,
      AVVideoColorPropertiesKey:[AVVideoColorPrimariesKey:AVVideoColorPrimaries_ITU_R_709_2,
        AVVideoTransferFunctionKey:AVVideoTransferFunction_ITU_R_709_2,
        AVVideoYCbCrMatrixKey:AVVideoYCbCrMatrix_ITU_R_709_2],
      AVVideoCompressionPropertiesKey: [
        AVVideoAllowFrameReorderingKey:false, AVVideoMaxKeyFrameIntervalKey:1,
        AVVideoQualityKey:0.93, kVTCompressionPropertyKey_TargetQualityForAlpha as String:0.99,
        kVTCompressionPropertyKey_AlphaChannelMode as String:kVTAlphaChannelMode_PremultipliedAlpha
      ] as [String:Any]]
    let input = AVAssetWriterInput(mediaType:.video,outputSettings:settings)
    let dest = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput:input,
      sourcePixelBufferAttributes:[kCVPixelBufferWidthKey as String:w,kCVPixelBufferHeightKey as String:h,
        kCVPixelBufferPixelFormatTypeKey as String:kCVPixelFormatType_32BGRA])
    writer.add(input)
    guard writer.startWriting() else { throw writer.error ?? Failure("start") }
    writer.startSession(atSourceTime:.zero)
    var i:Int64 = 0
    while true {
      let more = try autoreleasepool { () throws -> Bool in
        let data = FileHandle.standardInput.readData(ofLength:w*h*4)
        if data.isEmpty { return false }
        let until = Date().addingTimeInterval(10)
        while !input.isReadyForMoreMediaData && writer.status == .writing && Date()<until {
          Thread.sleep(forTimeInterval:0.002)
        }
        var buffer:CVPixelBuffer?
        guard input.isReadyForMoreMediaData, data.count == w*h*4, let pool = dest.pixelBufferPool,
              CVPixelBufferPoolCreatePixelBuffer(nil,pool,&buffer) == 0, let b = buffer,
              CVPixelBufferLockBaseAddress(b,[]) == 0 else { throw writer.error ?? Failure("input") }
        data.withUnsafeBytes { ptr in
          for y in 0..<h {
            memcpy(CVPixelBufferGetBaseAddress(b)!+y*CVPixelBufferGetBytesPerRow(b),ptr.baseAddress!+y*w*4,w*4)
          }
        }
        CVPixelBufferUnlockBaseAddress(b,[])
        guard dest.append(b,withPresentationTime:CMTime(value:i,timescale:24)) else {
          throw writer.error ?? Failure("append")
        }
        i += 1
        return true
      }
      if !more { break }
    }
    guard i>=6 else { throw Failure("short clip") }
    input.markAsFinished()
    writer.endSession(atSourceTime:CMTime(value:i,timescale:24))
    let done = DispatchSemaphore(value:0)
    writer.finishWriting { done.signal() }
    guard done.wait(timeout:.now()+20) == .success, writer.status == .completed else {
      throw writer.error ?? Failure("finish")
    }
  }
  struct Failure:Error { let reason:String; init(_ s:String){reason=s} }
}
