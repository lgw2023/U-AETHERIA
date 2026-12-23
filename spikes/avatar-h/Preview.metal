#include <metal_stdlib>
using namespace metal;

// Synthetic vector parts only. Coordinates are in a 300 x 400 design space.
// Each instance is a separate premultiplied layer, ordered back to front.
struct Vertex {
    float4 clip [[position]];
    float2 p;
    uint z [[flat]];
};

vertex Vertex stageVertex(uint v [[vertex_id]], uint z [[instance_id]]) {
    constexpr float4 bounds[] = {
        {40, 14, 260, 242}, {16, 198, 284, 400}, {10, 202, 290, 400},
        {58, 52, 242, 246}, {63, 97, 237, 182}, {107, 165, 193, 227},
        {24, 4, 276, 251}, {172, 54, 285, 206}
    };
    float2 uv = float2(v & 1, v >> 1);
    float2 p = mix(bounds[z].xy, bounds[z].zw, uv);
    return {float4(p / float2(150,-200) + float2(-1,1), 0, 1), p, z};
}

float oval(float2 p, float2 r) {
    return (length(p/r) - 1) * min(r.x, r.y);
}

float segment(float2 p, float2 a, float2 b) {
    float2 d = b - a;
    return length(p - a - d * saturate(dot(p-a, d)/dot(d,d)));
}

float2 local(float2 p, float2 pivot, float angle) {
    float s = sin(angle), c = cos(angle);
    float2 q = p - pivot;
    return pivot + float2(c*q.x + s*q.y, -s*q.x + c*q.y);
}

float star(float2 p, float radius) {
    float2 a = abs(p);
    return min(a.x,a.y) * 2.45 + max(a.x,a.y) - radius;
}

void paint(thread float4 &dst, float distance, float3 rgb, float opacity = 1) {
    float a = (1 - smoothstep(-0.66, 0.66, distance)) * opacity;
    dst = float4(rgb * a, a) + dst * (1 - a);
}

fragment float4 avatar(Vertex v [[stage_in]], constant float4 *u [[buffer(0)]]) {
    float2 gaze = u[0].xy;
    float brow = u[0].z, blink = u[0].w;
    float mouth = u[1].x, breath = u[1].y, head = u[1].z, hair = u[1].w;
    float drop = u[2].x;
    float3 ink = float3(.024,.033,.091), blue = float3(.075,.105,.235);
    float3 ice = float3(.39,.63,.87), gold = float3(1,.59,.15);
    float3 white = float3(.96,.95,.91), skin = float3(1,.755,.64);
    float4 dst = 0;
    float2 p = v.p - float2(150, 0);
    p.y += 2.6 * breath * saturate((400 - p.y) / 132);
    if (v.z != 1 && v.z != 2) p = local(p, float2(0,205), head);
    float2 a = float2(abs(p.x), p.y);
    float side = p.x < 0 ? -1 : 1;
    if (v.z == 0) {
        float2 q = local(p, float2(0,100), hair * 0.65);
        paint(dst, oval(q-float2(0,129), float2(91,98)), mix(ink,ice,smoothstep(148.,248.,q.y)));
    } else if (v.z == 1) {
        paint(dst, max(a.x-22.,abs(a.y-232.)-25.), skin * .85);
        float suit = oval(a-float2(0,375),float2(114,140));
        paint(dst, suit, mix(ink,blue,smoothstep(10.,97.,a.x)));
        float seam = 29. + (a.y - 292.)*.29;
        paint(dst,max(suit,a.x-seam),mix(white,ice,.22));
        paint(dst,max(suit,abs(a.x-seam)-1.25),gold);
        paint(dst, max(a.x-23.,abs(p.y-241.)-13.),ink);
    } else if (v.z == 2) {
        // Sloping hood over a dark shoulder yoke, cut away at the collar.
        float x = a.x;
        float top = 224. + .008 * (x-40.)*(x-40.);
        float hem = 278. + .43*x - .003*x*x;
        float inside = 22. - .65*(a.y-238.) - x;
        float edge = x - 95. - .37*(a.y-253.);
        float cape = max(max(top-a.y,inside), max(edge,a.y-hem));
        paint(dst, cape, mix(white,float3(.53,.6,.8),smoothstep(top,hem,a.y)));
        float fold = 264. - .43*x + .004*x*x;
        paint(dst, max(cape,abs(a.y-fold)-1.2),white,.7);
        paint(dst, max(cape,hem-17.-a.y),ink);
        paint(dst, max(cape,abs(a.y-hem+4.)-1.2),gold);
        paint(dst, max(cape, star(a-float2(75,286),7)), gold);
        float2 badge = p - float2(0,279);
        paint(dst, star(badge,27),ink);
        paint(dst, star(badge,23),gold);
        paint(dst, star(badge,13),white);
        paint(dst, segment(p,float2(0,302),float2(0,332))-0.9, gold);
        paint(dst, star(p-float2(0,333),8),gold);
    } else if (v.z == 3) {
        float d = oval(p-float2(0,141),float2(71,79));
        paint(dst, d, mix(skin,white,0.29*smoothstep(160.,215.,p.y)));
        float blush = length((a-float2(43,171))/float2(19,10));
        paint(dst, -1, float3(.97,.28,.29), .28*(1-smoothstep(0.,1.,blush)));
        paint(dst, oval(p-float2(0,172),float2(2.1,1.3)),float3(.8,.37,.28));
    } else if (v.z == 4) {
        float2 e = a-float2(31,146);
        float arc = 1 - powr(min(1.,abs(e.x)/18.),2.);
        float upper = -10 * arc * (1-blink) + 3*blink*arc;
        float lower = (8-5*blink)*arc;
        float slit = max(abs(e.x)-18,max(upper-e.y,e.y-lower));
        float2 iris = e - float2(side*gaze.x*6,gaze.y*3);
        float3 color = mix(float3(.17,.075,.35), gold, smoothstep(-5.,7.,iris.y));
        color = mix(ink,color,smoothstep(2.8,4.,length(iris)));
        color = mix(color,white,1-smoothstep(1.6,2.2,length(iris-float2(-side*3,-3))));
        paint(dst, slit, mix(color, white, smoothstep(7.2,8.2,length(iris))), 1-blink);
        paint(dst, max(abs(e.x)-18,abs(e.y-upper)-1.55),ink);
        paint(dst, segment(e,float2(16,-1),float2(21,-4))-1,ink,1-blink);
        float b = e.y + 22 + 5*brow + 3*arc - side*gaze.y*0.75;
        paint(dst, max(abs(e.x)-16, abs(b)-1.35), ink);
    } else if (v.z == 5) {
        float2 q = p-float2(0,189);
        q.y += .018*q.x*q.x;
        paint(dst, oval(q,float2(12,1.1 + 6.3*mouth)),float3(.34,.069,.095));
        paint(dst, oval(q-float2(0,3*mouth),float2(7,1.5*mouth+.05)),float3(.98,.32,.31),mouth);
    } else if (v.z == 6) {
        float2 q = local(p,float2(0,82),hair);
        float2 l = float2(abs(q.x),q.y);
        float2 lock = local(l,float2(72,153),-.10);
        float edge = oval(lock-float2(74,150),float2(16,76));
        paint(dst, edge,mix(blue,ice,smoothstep(128.,228.,q.y)));
        paint(dst, max(edge+2,abs(lock.x-80)-1),ice,.42);
        float cap = oval(q-float2(0,107),float2(86,74));
        float fringe = 97 - .13*l.x + 31*exp(-powr(abs(q.x+12)/16.,2.))
                     + 21*exp(-powr(abs(q.x-42)/14.,2.));
        float d = max(cap, q.y-fringe);
        paint(dst, d, mix(blue,ink,smoothstep(65.,139.,q.y)));
        paint(dst, max(d+4,abs(q.y-67-.003*l.x*l.x)-2.2),ice,.19);
        float curl = oval(local(q,float2(12,38),.76)-float2(12,38),float2(10,25));
        paint(dst, max(abs(curl)-2., q.y-44),blue);
    } else {
        float2 q = local(p,float2(71,93),drop);
        paint(dst,segment(q,float2(71,93),float2(71,158))-1.1,gold);
        paint(dst,oval(q-float2(71,162),float2(4.5,8)),gold);
        paint(dst,oval(q-float2(70,160),float2(1.5,3)),white);
        paint(dst,star(p-float2(71,89),21),gold);
        paint(dst,star(p-float2(71,89),12),white);
    }
    return dst;
}
