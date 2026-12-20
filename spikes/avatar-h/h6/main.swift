import AppKit
import Darwin

let args = CommandLine.arguments
do {
    try require([3,4,5].contains(args.count),"H6 AVATAR PIN [--soak | --probe | MASTER OUTPUT]")
    func load() throws -> Package {
        try verifiedH01(URL(fileURLWithPath:args[1]),URL(fileURLWithPath:args[2]))
    }
    if args.count == 5 {
        let package = try load()
        try audit(StageH6(package),package,URL(fileURLWithPath:args[3]),URL(fileURLWithPath:args[4]))
    } else {
        let option = args.count == 4 ? args[3] : ""
        try require(["","--soak","--probe"].contains(option),"invalid option")
        let renderer = try autoreleasepool { try StageH6(load()) }
        malloc_zone_pressure_relief(nil,0)
        NSApplication.shared.setActivationPolicy(option.isEmpty ? .regular : .accessory)
        try Review(renderer,seconds:option.isEmpty ? nil : (option == "--probe" ? 12 : 1800)).run()
    }
} catch {
    if args.count == 5 { print(error) }
    exit(1)
}
