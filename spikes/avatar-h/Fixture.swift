import Foundation

// Procedural calibration tiles only. No real artwork or persistent signing key.
func fixture(_ dir: URL) throws {
    try FileManager.default.createDirectory(at:dir,withIntermediateDirectories:false)
    let w = 1024, h = 1365
    var reference = Pixels(w:w,h:h,rgba:Array(repeating:0,count:w*h*4))
    let path = { (id: String) in dir.appendingPathComponent(id+".png") }
    let anchors = ["root":[500,1354],"chest":[500,912],"neck":[500,734],"head":[500,588],
                   "shoulderL":[704,821],"shoulderR":[316,821],"crown":[506,222],
                   "lockL":[702,443],"lockR":[347,448],"starL":[666,339],
                   "dropL":[701,392],"ribbonL":[728,372],"eyeL":[606,511],"eyeR":[444,518],
                   "browL":[604,454],"browR":[444,453],"lipL":[526,635],"lipR":[474,632],"jaw":[500,688]]
    let limits = Dictionary(uniqueKeysWithValues:"x y blink mouth brow breath head hair pendant"
        .split(separator:" ").map { (String($0),[($0 == "blink" || $0 == "mouth") ? 0 : -1000,0,1000,20000]) })
    var layers = [Stage.Layer](), groups = [String:[String]](), regions = [String:Stage.Region]()
    let tiles = [("body","torso",110),("hair","back",10),("optics","eyeR",400),
                 ("optics","eyeL",401),("mouth","mouth",510)]
    func tile(_ color: [UInt8]) -> Pixels {
        Pixels(w:96,h:112,rgba:Array(repeating:color,count:96*112).flatMap { $0 })
    }
    for (i,(group,id,z)) in tiles.enumerated() {
        let x = i == 0 ? (w-96)/2 : 230+160*i
        let y = i == 0 ? h-109 : (i == 1 ? 88 : 900)
        let rect = [x,y,96,min(112,h-y)]
        var image = tile([0,0,0,0])
        for row in 3..<109 {
            for col in 2..<94 {
                let color: [UInt8] = [UInt8(col),UInt8(row),row % 8 < 4 ? 180 : 68,UInt8(152+i)]
                let a = (row*96+col)*4, b = ((y+row)*w+x+col)*4
                image.rgba[a..<a+4] = color[...]
                reference.rgba[b..<b+4] = color[...]
            }
        }
        try image.crop([0,0,rect[2],rect[3]]).encode().write(to:path(id))
        layers.append(.init(id:id,group:group,pivot:"root",image:id,parent:nil,z:z,rect:rect))
        groups[group,default:[]].append(id)
        if i < 2 { continue }
        regions[id] = .init(layer:id,mask:id+"Mask",base:id+"Base",target:id+"Target",
                            detail:id+"Detail",rect:rect,travel:[5,3],lidModel:i == 4 ? nil : "arc-v1")
        var mask = tile([255,128,0,255])
        if i < 4 {
            for y in 0..<mask.h {
                for x in 0..<mask.w {
                    let u = Double(x-48)/48
                    let index = 4*(y*mask.w+x)
                    mask.rgba[index+1] = UInt8(60+u*u*50)
                    mask.rgba[index+2] = UInt8(180-u*u*50)
                    mask.rgba[index+3] = x < 4 || x >= 92 || y < 6 || y >= 106 ? 0 : 255
                    if mask.rgba[index+3] == 0 { mask.rgba[index] = 0 }
                }
            }
        }
        try mask.encode().write(to:path(id+"Mask"))
        try tile([225,240,250,255]).encode().write(to:path(id+"Base"))
        try tile([42,22,150,162]).encode().write(to:path(id+"Target"))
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
        anchors:anchors,groups:groups,layers:layers,images:[],regions:regions,guards:[guardPlate],limits:limits,motionModel:"welded-v1")
    try stage.canonical().write(to:dir.appendingPathComponent("stage.json"))
}
