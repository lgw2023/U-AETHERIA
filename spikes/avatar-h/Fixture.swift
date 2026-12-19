import Foundation

// Procedural calibration tiles only. No real artwork or persistent signing key.
func fixture(_ dir: URL) throws {
    try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
    let w = 1536, h = 2048
    var reference = Pixels(w:w,h:h,rgba:Array(repeating:0,count:w*h*4))
    let path = { (id: String) in dir.appendingPathComponent(id+".png") }
    let names = "root chest shoulderL shoulderR neck head crown lockL lockR starL dropL eyeL eyeR browL browR lipL lipR jaw"
    let anchors = Dictionary(uniqueKeysWithValues:names.split(separator:" ").map { (String($0),[768,1024]) })
    let limits = Dictionary(uniqueKeysWithValues:"x y blink mouth brow breath head hair pendant"
        .split(separator:" ").map { (String($0),[($0 == "blink" || $0 == "mouth") ? 0 : -1000,0,1000,20000]) })
    var layers = [Stage.Layer](), groups = [String:[String]](), regions = [String:Stage.Region]()
    let tiles = [("body","torso",110),("hair","back",10),("optics","eyeR",400),
                 ("optics","eyeL",401),("mouth","mouth",510)]
    func tile(_ color: [UInt8]) -> Pixels {
        Pixels(w:96,h:112,rgba:Array(repeating:color,count:96*112).flatMap { $0 })
    }
    for (i,(group,id,z)) in tiles.enumerated() {
        let x = 320+160*i, y = 900
        let rect = [x,y,96,112]
        var image = tile([0,0,0,0])
        for row in 3..<109 {
            for col in 2..<94 {
                let color: [UInt8] = [UInt8(col),UInt8(row),180,UInt8(122+i)]
                let a = (row*96+col)*4, b = ((y+row)*w+x+col)*4
                image.rgba[a..<a+4] = color[...]
                reference.rgba[b..<b+4] = color[...]
            }
        }
        try image.encode().write(to:path(id))
        layers.append(.init(id:id,group:group,pivot:"root",image:id,parent:nil,z:z,rect:rect))
        groups[group,default:[]].append(id)
        if i < 2 { continue }
        regions[id] = .init(layer:id,mask:id+"Mask",base:id+"Base",target:id+"Target",
                            detail:id+"Detail",rect:rect,travel:[5,3])
        try tile([255,128,0,255]).encode().write(to:path(id+"Mask"))
        try tile([225,240,250,255]).encode().write(to:path(id+"Base"))
        try tile([42,22,150,255]).encode().write(to:path(id+"Target"))
        let detail = i == 4 ? tile([220,70,45,255]) : image
        try detail.encode().write(to:path(id+"Detail"))
    }
    let master = try reference.encode()
    try master.write(to:path("master"))
    try tile([12,34,56,255]).encode().write(to:path("fill"))
    let guardPlate = Stage.Guard(anchor:"root",cover:"back",fill:"fill",rect:layers[1].rect)
    let stage = Stage(format:"h-stage-v1",packageID:"calibration",sourceDigest:digest(master),
        licenseRef:"synthetic",version:1,revision:1,
        canvas:.init(width:w,height:h,cropEdges:["bottom"],viewport:[0,0,w,h]),
        anchors:anchors,groups:groups,layers:layers,images:[],regions:regions,guards:[guardPlate],limits:limits)
    try stage.canonical().write(to:dir.appendingPathComponent("stage.json"))
}
