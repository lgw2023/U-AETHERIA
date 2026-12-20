import AppKit

let args = CommandLine.arguments
do {
    try require([3,4,5].contains(args.count),"H6 AVATAR PIN [--soak | MASTER OUTPUT]")
    let package = try verifiedH01(URL(fileURLWithPath:args[1]),URL(fileURLWithPath:args[2]))
    let renderer = try StageH6(package)
    if args.count == 5 {
        try audit(renderer,package,URL(fileURLWithPath:args[3]),URL(fileURLWithPath:args[4]))
    } else {
        try require(args.count == 3 || args[3] == "--soak","invalid option")
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let review = Review(renderer,seconds:args.count == 4 ? 1800 : nil)
        review.run()
    }
} catch {
    print(error)
    exit(1)
}
