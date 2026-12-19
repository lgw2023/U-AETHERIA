// Offline v1.0 issuer. Only the two reviewed, byte-exact payloads may be signed.
import Foundation
import CryptoKit
import Metal

@main struct Issuer {
    typealias Key = SecureEnclave.P256.Signing.PrivateKey
    static let anchors = [
        "h01": "c0076fa5a542d3797371096ed1f730dc36acae1696e4eece77e02beffb0aabef",
        "c03": "f94ed02afeb74b3bbbc26dbfc3bf5ae75e686a4ada4b4be49e0f02f286b9507d"
    ]
    static let frozen = [
        "h01": "c06bbfbdd041b3f1870350c4d00720ce5af85fd9604d5b6ad9492d56f01f552c",
        "c03": "fb8de74db2945348d19ae01df1168048f3b3c81daf37b218f9933df5da4ef3d5"
    ]

    static func privateDirectory(_ url: URL) throws {
        var s = stat()
        try require(lstat(url.path,&s) == 0 && s.st_uid == getuid() && s.st_mode & S_IFMT == S_IFDIR
                    && s.st_mode & 0o077 == 0, "expected owned private directory")
        var dir = url.standardizedFileURL.resolvingSymlinksInPath()
        while dir.path != "/" {
            try require(!FileManager.default.fileExists(atPath:dir.appendingPathComponent(".git").path),
                        "keep issuer and outputs outside Git")
            dir.deleteLastPathComponent()
        }
    }

    static func run(_ args: [String]) throws {
        umask(0o077)
        guard args.count >= 4, let expected = frozen[args[1]] else {
            throw Failure("use init / sign / verify with h01 or c03")
        }
        func file(_ n: Int) -> URL { URL(fileURLWithPath:args[n]).standardizedFileURL }
        let op = args[0], pub = file(2)
        if op == "init" && args.count == 4 {
            let vault = file(3)
            try privateDirectory(vault.deletingLastPathComponent())
            try privateDirectory(pub.deletingLastPathComponent())
            try require(SecureEnclave.isAvailable, "Secure Enclave required")
            let key = try Key()
            try key.dataRepresentation.write(to:vault,options:.withoutOverwriting)
            let point = key.publicKey.x963Representation
            try point.write(to:pub,options:.withoutOverwriting)
            print(digest(point))
            return
        }
        let signing = op == "sign"
        try require(signing ? args.count == 7 : op == "verify" && args.count == 5,
                    "sign ROLE PUBLIC PIN FILE VAULT SOURCE or verify ROLE PUBLIC PIN FILE")
        let point = try snapshot(pub,65)
        try require(digest(point) == args[3] && args[3] == anchors[args[1]], "public anchor mismatch")
        let root = try P256.Signing.PublicKey(x963Representation:point)
        let avatar = file(4), sidecar = avatar.appendingPathExtension("sig")
        let h = args[1] == "h01"
        let bytes: Data
        if signing {
            try privateDirectory(avatar.deletingLastPathComponent())
            try privateDirectory(file(5).deletingLastPathComponent())
            try require(avatar.lastPathComponent == (h ? "qiguang-h01.avatar" : "stage.avatar"),
                        "wrong destination")
            bytes = try h ? Package.compile(file(6)) : snapshot(file(6),96*MiB)
        } else {
            bytes = try snapshot(avatar,96*MiB)
        }
        try require(digest(bytes) == expected, "unapproved payload")
        for marker in ["/Users/","/Volumes/","/private/","file://","PRIVATE KEY",".moc3",".model3.json"] {
            try require(bytes.range(of:Data(marker.utf8)) == nil, "private content")
        }
        let signature: Data
        if signing {
            let key = try Key(dataRepresentation:snapshot(file(5),4096))
            try require(key.publicKey.x963Representation == point, "wrong issuer")
            signature = try key.signature(for:bytes).derRepresentation
        } else {
            signature = try snapshot(sidecar,128)
        }
        let sig = try P256.Signing.ECDSASignature(derRepresentation:signature)
        try require(root.isValidSignature(sig,for:bytes), "signature mismatch")
        if h {
            let pkg = try Package(bytes,signature:signature,trusted:point)
            let stage = pkg.stage
            try require(stage.packageID == "qiguang-h01" && stage.licenseRef == "private-h01-only"
                        && stage.canvas.viewport == [0,0,1152,1536], "H01 v1.0 only")
            guard let gpu = MTLCreateSystemDefaultDevice(), let queue = gpu.makeCommandQueue()
                else { throw Failure("Metal unavailable") }
            let r = try StageRenderer(pkg,device:gpu)
            try require(r.rig != nil && r.resident <= 15_575_040, "H01 resident budget")
            _ = try r.render(queue,Pose(),animated:true).bounds()
            print("planes=\(stage.images.count) resident=\(r.resident)")
        }
        if signing {
            try signature.write(to:sidecar,options:.withoutOverwriting)
            do { try bytes.write(to:avatar,options:.withoutOverwriting) }
            catch { try? FileManager.default.removeItem(at:sidecar); throw error }
        }
        print("verified \(args[1]) v1.0 sha256=\(expected) pin=\(digest(point))")
    }

    static func main() {
        do { try run(Array(CommandLine.arguments.dropFirst())) }
        catch { fputs("issuer: \(error)\n",stderr); exit(1) }
    }
}
