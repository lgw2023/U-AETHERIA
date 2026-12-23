import AppKit
import Darwin

let raw = CommandLine.arguments
let painted = raw.count >= 6 && raw[3] == "--v2"
let args = painted ? Array(raw.prefix(3))+Array(raw.dropFirst(6)) : raw
do {
    try require([3,4,5].contains(args.count),"H6 AVATAR PIN [--soak | --probe | MASTER OUTPUT]")
    func load() throws -> Package {
        try verifiedH01(URL(fileURLWithPath:args[1]),URL(fileURLWithPath:args[2]))
    }
    func renderer(_ p: Package) throws -> StageH6 {
        let art = painted ? try Painted.load(raw[4],raw[5],p.stage) : nil
        return try StageH6(p,art)
    }
    if args.count == 5 {
        let package = try load()
        try audit(renderer(package),package,URL(fileURLWithPath:args[3]),URL(fileURLWithPath:args[4]))
    } else {
        let option = args.count == 4 ? args[3] : ""
        try require(["","--soak","--probe"].contains(option),"invalid option")
        // Release decoded source planes and the signed payload before the
        // first dynamic frame. Retain only the renderer and its GPU resources.
        let player = try autoreleasepool { try renderer(load()) }
        try player.prepareDisplay()
        malloc_zone_pressure_relief(nil,0)
        NSApplication.shared.setActivationPolicy(option.isEmpty ? .regular : .accessory)
        try Review(player,seconds:option.isEmpty ? nil : (option == "--probe" ? 12 : 1800)).run()
    }
} catch {
    if args.count == 5 { print(error) }
    exit(1)
}
