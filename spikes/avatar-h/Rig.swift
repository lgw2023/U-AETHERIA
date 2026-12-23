import Metal
import simd

extension Stage {
    func limit(_ input: Double, _ key: String) -> Double {
        let a = limits[key]!
        return input.isFinite ? max(Double(a[0])/1000,min(input,Double(a[2])/1000)) : 0
    }

    // Secondary components share their parent's signed amplitude and slew budget.
    func bounded(_ input: Pose, previous: Pose? = nil, dt: Double = 0) -> Pose {
        var p = input
        func channel(_ k: WritableKeyPath<Pose,Double>, _ name: String, _ cap: Double) {
            var x = max(-cap,min(cap,limit(input[keyPath:k],name)))
            if let last = previous {
                let step = Double(limits[name]![3])*dt/1000
                let old = last[keyPath:k]
                x = max(old-step,min(old+step,x))
            }
            p[keyPath:k] = x
        }
        channel(\.x,"x",1); channel(\.y,"y",1)
        channel(\.blink,"blink",1); channel(\.mouth,"mouth",1)
        channel(\.smile,"mouth",1); channel(\.brow,"brow",1)
        channel(\.breath,"breath",1); channel(\.shoulders,"breath",1)
        channel(\.head,"head",0.034); channel(\.nod,"breath",1)
        channel(\.hair,"hair",0.085); channel(\.rear,"hair",0.012)
        channel(\.locks,"hair",0.018); channel(\.pendant,"pendant",0.065)
        channel(\.ribbon,"pendant",0.046)
        return p
    }
}

// A welded skin for interlocking material cutouts. Bind in canvas coordinates,
// interpolate weights across the joins and rotate the two drops about separate pins.
// The only per-frame allocation is one transient position/UV stream.
final class Rig {
    typealias V = SIMD2<Float>
    typealias Vertex = SIMD4<Float>
    static let columns = 144, rows = 192
    struct Bind {
        let p, head, brow, tuft, lock, back, plaque, ribbon: V
        let body: SIMD4<Float>
    }
    let bind: [Bind]
    let indices: [UInt16]
    let index: MTLBuffer
    let size: V

    init(_ m: Stage, _ device: MTLDevice, gpuSkin: Bool = false) throws {
        try require(m.motionModel == "welded-v1" && m.anchors["ribbonL"] != nil,"missing ribbon pin")
        let w = Float(m.canvas.width), h = Float(m.canvas.height)
        size = V(w,h)
        let scale = w / 1152
        func pin(_ key: String) -> V {
            let a = m.anchors[key]!
            return V(Float(a[0]),Float(a[1]))
        }
        func ramp(_ a: Float, _ b: Float, _ x: Float) -> Float {
            let t = min(1,max(0,(x-a)/(b-a)))
            return t*t*(3-2*t)
        }
        let neck = pin("neck"), head = pin("head"), star = pin("starL")
        let crown = pin("crown"), drop = pin("dropL"), tie = pin("ribbonL")
        let root = pin("root"), chest = pin("chest")
        try require(m.canvas.viewport == [0,0,m.canvas.width,m.canvas.height] &&
                    root.y > chest.y && chest.y > neck.y && neck.y > head.y && head.y > crown.y,
                    "invalid skin axes")
        var points = [Bind](), triangles = [UInt16]()
        if !gpuSkin { points.reserveCapacity((Self.columns+1)*(Self.rows+1)) }
        triangles.reserveCapacity(6*Self.columns*Self.rows)
        for j in 0...Self.rows {
            for i in 0...Self.columns {
                if i < Self.columns && j < Self.rows {
                    let a = UInt16(j*(Self.columns+1)+i), b = a+UInt16(Self.columns+1)
                    triangles += [a,a+1,b,b,a+1,b+1]
                }
                // StageH6's welded vertex shader computes the same bindings
                // from grid coordinates. Only the CPU renderer needs the array.
                if gpuSkin { continue }
                let p = V(Float(i)*w/Float(Self.columns),Float(j)*h/Float(Self.rows))
                let side = p.x > head.x ? "L" : "R"
                let shoulder = pin("shoulder"+side), lock = pin("lock"+side)
                let offset = abs(p.x-head.x)/scale
                let outer = ramp(90,250,offset)
                let waist = ramp(root.y,chest.y,p.y)
                let upper = ramp(neck.y+scale*76,neck.y-scale*60,p.y)
                let arm = ramp(0,abs(shoulder.x-head.x)+scale,abs(p.x-head.x))
                let lift = waist*(1-upper)
                let spread = arm*lift*scale*(side == "L" ? 1 : -1)
                let body = SIMD4(spread,scale*lift*(1-arm),scale*lift*arm,scale*upper)
                // Confine brow displacement above the aperture and inside the fringe.
                let b = (p-pin("brow"+side))/scale
                let bw = ramp(64,26,abs(b.x))*ramp(27,8,abs(b.y))
                let brow = V(side == "L" ? 1 : -1,-4.7)*bw*scale
                let tuft = (p-crown)*ramp(0,112,(crown.y-p.y)/scale)*ramp(195,75,offset)
                let start = ramp(30,245,(p.y-lock.y)/scale)
                let hair = start*outer*ramp(130,-8,(p.y-neck.y)/scale)
                let back = ramp(-145,8,(p.y-neck.y)/scale)
                let rigid = ramp(65,95,simd_length(p-star)/scale)
                let a = (p-drop)/scale, r = (p-tie)/scale
                let blade = ramp(-18,14,a.y)*ramp(169,100,a.y)*ramp(71,20,abs(a.x-0.16*a.y))
                let bow = ramp(0,50,r.y)*ramp(192,124,r.y)*ramp(70,21,abs(r.x-0.43*r.y))
                let eye = (p-pin("eye"+side))/scale
                let orbital = ramp(78,112,simd_length(V(eye.x,eye.y*1.38)))
                let strands = orbital*(side == "L" ? 0.88 : 1.0)*hair*rigid*(1-max(blade,bow))
                points.append(Bind(p:p,head:(p-neck)*upper,brow:brow,tuft:tuft,
                    lock:(p-lock)*strands*(1-back),back:(p-head)*strands*back,
                    plaque:(p-drop)*blade*rigid*orbital,ribbon:(p-tie)*bow*rigid*(1-blade)*orbital,body:body))
            }
        }
        guard let buffer = device.makeBuffer(bytes:triangles,length:triangles.count*2) else {
            throw Failure("skin indices")
        }
        bind = points
        index = buffer
        indices = triangles
    }

    func vertices(_ pose: Pose) -> [Vertex] {
        let angle = Float(pose.head)
        let rotation = simd_float2x2(columns:(V(cos(angle)-1,sin(angle)),V(-sin(angle),cos(angle)-1)))
        let breath = Float(pose.breath), shoulder = Float(pose.shoulders)
        let lift = V(-6*breath,-7.6*shoulder)
        let headY = -5.5*shoulder + Float(pose.nod)*4
        func turn(_ a: Double) -> simd_float2x2 {
            let x = Float(cos(a)-1), y = Float(sin(a))
            return simd_float2x2(columns:(V(x,y),V(-y,x)))
        }
        let tuft = turn(pose.hair), side = turn(pose.locks), back = turn(pose.rear)
        let plaque = turn(pose.pendant), ribbon = turn(pose.ribbon)
        return bind.map { v in
            let body = V(v.body.x*shoulder*2.7,simd_dot(V(v.body.y,v.body.z),lift)+v.body.w*headY)
            let locks = tuft*v.tuft + side*v.lock + back*v.back
            let drops = plaque*v.plaque + ribbon*v.ribbon
            let local = locks + drops + v.brow*Float(pose.brow)
            let q = v.p + rotation*(v.head+local) + local + body
            return Vertex(q.x,q.y,v.p.x,v.p.y)
        }
    }
}
