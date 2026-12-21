// Coordinates in the two pinned v1 closed plates. Only the working copy is
// touched. The alpha channel stores the moving lash anchor, not opacity.
func cleanLid(_ source: Pixels, left: Bool) throws -> Pixels {
    try require(source.w == 160 && source.h == 104,"lid registration")
    var plate = source
    let knots: [(Int,Int)] = left
        ? [(20,34),(30,28),(40,24),(55,22),(70,22),(86,24),(102,29)]
        : [(51,29),(65,25),(80,23),(96,24),(106,25),(116,28),(130,34)]
    for (a,b) in zip(knots,knots.dropFirst()) {
        for x in a.0..<b.0 {
            let center = a.1 + Int((Double((x-a.0)*(b.1-a.1))/Double(b.0-a.0)).rounded())
            let edge = min(x-knots.first!.0,knots.last!.0-x)
            for dy in -6...6 {
                let weight = min(8,edge)*min(3,7-abs(dy))
                for c in 0..<3 {
                    func index(_ d: Int) -> Int { 4*((center+d)*source.w+x)+c }
                    let top = Int(source.rgba[index(-7)])
                    let bottom = Int(source.rgba[index(7)])
                    let skin = (top*(7-dy)+bottom*(7+dy)+7)/14
                    let i = index(dy)
                    plate.rgba[i] = UInt8((skin*weight+Int(source.rgba[i])*(24-weight)+12)/24)
                }
            }
        }
    }
    return plate
}

// The neutral crease also bleeds through the feathered upper edge.
// Cover it with the clean plate inside the original support only. Red
// (iris bounds), green/blue (rims) and every zero-alpha texel stay intact.
func lidCoverage(_ source: Pixels, left: Bool) -> Pixels {
    var mask = source
    for x in 0..<source.w {
        let u = left ? 160-x : x
        let weight = min(1,max(0,min(Double(u-51)/11,Double(126-u)/12)))
        for y in 0..<25 {
            let i = (y*source.w+x)*4+3
            let a = Double(source.rgba[i])
            if a > 0 {
                let coverage = min(1,a/16)*weight
                mask.rgba[i] = UInt8((a+(255-a)*coverage).rounded())
            }
        }
    }
    return mask
}
