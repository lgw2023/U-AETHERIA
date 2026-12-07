import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

guard CommandLine.arguments.count == 2 else {
    FileHandle.standardError.write(Data("Usage: swift local_portrait_photos.swift OUTPUT_DIRECTORY\n".utf8))
    exit(2)
}
let folder = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)

func fixture(_ name: String, _ type: UTType, width: Int, height: Int,
             orientation: Int, day: Int, draw: (CGContext) -> Void) throws {
    let canvas = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                           bytesPerRow: width * 4, space: CGColorSpace(name: CGColorSpace.sRGB)!,
                           bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    draw(canvas)
    let file = folder.appendingPathComponent(name)
    let destination = CGImageDestinationCreateWithURL(file as CFURL, type.identifier as CFString, 1, nil)!
    let properties = [kCGImagePropertyOrientation: orientation,
                      kCGImageDestinationLossyCompressionQuality: 1.0,
                      kCGImagePropertyExifDictionary: [kCGImagePropertyExifDateTimeOriginal: "2025:01:0\(day) 12:00:00"]] as CFDictionary
    CGImageDestinationAddImage(destination, canvas.makeImage()!, properties)
    precondition(CGImageDestinationFinalize(destination))
    // The system's capture-date sort puts the three synthetic images before
    // the Simulator's stock images and gives each a stable grid index.
    let date = ISO8601DateFormatter().date(from: "2025-01-0\(day)T12:00:00Z")!
    try FileManager.default.setAttributes([.creationDate: date, .modificationDate: date], ofItemAtPath: file.path)
}
func color(_ canvas: CGContext, _ red: CGFloat, _ green: CGFloat, _ blue: CGFloat, _ rect: CGRect) {
    canvas.setFillColor(red: red, green: green, blue: blue, alpha: 1)
    canvas.fill(rect)
}
try fixture("PortraitPNG.png", .png, width: 240, height: 120, orientation: 1, day: 2) {
    color($0, 0.95, 0.05, 0.58, CGRect(x: 0, y: 0, width: 120, height: 120))
}
try fixture("PortraitJPEG.jpg", .jpeg, width: 120, height: 240, orientation: 6, day: 1) {
    color($0, 0.1, 0.65, 0.2, CGRect(x: 0, y: 0, width: 120, height: 120))
    color($0, 0.06, 0.21, 0.9, CGRect(x: 0, y: 120, width: 120, height: 120))
}
try fixture("OverLimitPNG.png", .png, width: 4097, height: 128, orientation: 1, day: 3) {
    color($0, 0.9, 0.55, 0.1, CGRect(x: 0, y: 0, width: 4097, height: 128))
}
