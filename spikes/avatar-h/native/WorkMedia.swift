import Foundation

// Commit the optional outfit only after all seven files have passed. AVURLAsset
// can reopen a URL long after validation, so retain private, verified snapshots.
final class WorkMedia {
    private static let pins = [
        "H9.bin": "5e89016656ae0352cffcd977489d48e1e38c1abf5873612bb5f62b2029e9f1d5",
        "V18.json": "920ae1f48d812b065e1663401af336236abfb33fd47002ecfc4c2cd9a4200d9c",
        "V18.mov": "040af14e5472b353d6a515f6d773bf7c01dc4f6d333f829eb64463cae495659e",
        "V19.json": "d8b60f4f9e302200771a8aae60fb2daca9a42e257bad5f2f8e2ae5d50c1c6ca6",
        "V19.mov": "44917012dd4c59765d04f575ecb7fd180675ee26cb930a3aed94554f4198fcc1",
        "V20.json": "dadf809bc2f50a5e77b56b7dc3113b09a3bd8d1164563379c44ad1d38f76a90f",
        "V20.mov": "d592b0f498124235f9587a8a1c8a3773e2ea64fd25e5362f799ba44e8b1c9a6e",
    ]
    // AppKit can exit with the last stage still retained by a callback or
    // autorelease pool. Register one backstop per process, never per switch.
    private static let scratch: URL = {
        let name = "ua-work-\(getpid())-\(UUID().uuidString)"
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(name)
        atexit_b { try? FileManager.default.removeItem(at:folder) }
        return folder
    }()

    static func retireProcess() {
        try? FileManager.default.removeItem(at:scratch)
    }

    let tiles: Data
    let clips: [Int:(Stream.Source,Hybrid.Clip)]
    private let directory: URL

    init(_ root: URL) throws {
        func checked(_ name: String, _ cap: Int) throws -> Data {
            let data = try snapshot(root.appendingPathComponent(name),cap)
            try require(digest(data) == Self.pins[name],"work media revision")
            return data
        }
        tiles = coldStorage(try Work.decode(checked("H9.bin",3*MiB)))
        let fs = FileManager.default
        let folder = Self.scratch.appendingPathComponent(UUID().uuidString)
        try fs.createDirectory(at:folder,withIntermediateDirectories:true,attributes:[.posixPermissions:0o700])
        do {
            var sources = [Int:(Stream.Source,Hybrid.Clip)]()
            for id in 18...20 {
                let stem = "V\(id)"
                let meta = try JSONDecoder().decode(Hybrid.Clip.self,from:checked(stem+".json",4096))
                let movie = folder.appendingPathComponent(stem+".mov")
                try checked(stem+".mov",12*MiB).write(to:movie,options:.withoutOverwriting)
                sources[id] = (try Stream.Source(movie),meta)
            }
            clips = sources
            directory = folder
        } catch {
            try? fs.removeItem(at:folder)
            throw error
        }
    }

    deinit { try? FileManager.default.removeItem(at:directory) }
}
