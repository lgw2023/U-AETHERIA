#include <metal_stdlib>
using namespace metal;
struct V {
    float2 pos, center, uv;
};
struct Raster {
    float4 position [[position]];
    float2 uv;
};
vertex Raster mesh(uint i [[vertex_id]], device const V *v [[buffer(0)]], constant float4 &box [[buffer(1)]],
                   constant uint &center [[buffer(2)]]) {
    float2 p = center ? v[i].center : v[i].pos;
    return {float4((p - box.xy) / box.zw * float2(2, -2) + float2(-1, 1), 0, 1), v[i].uv};
}
fragment float4 paint(Raster in [[stage_in]], texture2d<float> tex [[texture(0)]]) {
    constexpr sampler s(coord::normalized, address::clamp_to_edge, filter::linear);
    return tex.sample(s, in.uv);
}
inline float4 bytes(texture2d<float> t, uint2 p) { return round(t.read(p) * 255); }
inline bool interior(texture2d<float> t, uint2 p) {
    return min(min(t.read(p).a, t.read(p + uint2(1, 0)).a),
               min(t.read(p - uint2(1, 0)).a, min(t.read(p + uint2(0, 1)).a, t.read(p - uint2(0, 1)).a))) >=
           250. / 255.;
}
// Mask includes a halo. Each region must independently report an opaque interior.
kernel void cover(texture2d<float> base [[texture(0)]], texture2d<float> now [[texture(1)]],
                  device atomic_uint *status [[buffer(0)]], constant uint &bit [[buffer(1)]],
                  uint2 p [[thread_position_in_grid]]) {
    p += 1;
    if (interior(base, p)) {
        atomic_fetch_or_explicit(status + 1, bit, memory_order_relaxed);
        if (now.read(p).a < 128. / 255.)
            atomic_fetch_or_explicit(status, 1, memory_order_relaxed);
    }
}
// Read immutable source samples. Projection excludes every moving texel.
// Stationary coverage is diagnostic only in eyeCoverage and need not be drawn.
kernel void eyes(texture2d<float> full [[texture(0)]], texture2d<float> atlas [[texture(1)]],
                 texture2d<float> still [[texture(2)]], texture2d<float> centered [[texture(3)]],
                 texture2d<float> moving [[texture(4)]], texture2d<float> backing [[texture(5)]],
                 texture2d<float, access::write> dst [[texture(6)]], device atomic_uint *status [[buffer(0)]],
                 constant uint2 &offset [[buffer(1)]], constant float4 &basis [[buffer(2)]],
                 uint2 p [[thread_position_in_grid]]) {
    uint2 q = p + offset;
    float4 c = bytes(full, q), result = c;
    float a = c.a;
    bool inside = all(p > 0) && p.x + 1 < moving.get_width() && p.y + 1 < moving.get_height();
    if (interior(atlas, q)) {
        float m = bytes(moving, p).a, z = bytes(centered, p).a;
        if (a < 192) {
            float4 under = bytes(backing, p);
            if (under.a < 192 && m == 0 && z < 128) {
                float2 d = float2(q) + .5 - basis.xy;
                int2 at = int2(floor(basis.xy + float2(dot(d, basis.zw), dot(d, float2(-basis.w, basis.z)))));
                if (all(at >= 0) && all(at < int2(still.get_width(), still.get_height()))) {
                    float4 other = bytes(still, uint2(at));
                    if (other.a >= 250)
                        under = other;
                }
            }
            result = min(float4(255), floor(c + under * ((192 - a) / 192) + .5));
            if (result.a > a && max(m, z) > 0) {
                float light = 1;
                for (int y = -2; y <= 2; y++)
                    for (int x = -2; x <= 2; x++) {
                        int2 k = int2(p) + int2(x, y);
                        if (any(k < 0) || any(k >= int2(moving.get_width(), moving.get_height())))
                            continue;
                        float4 b = bytes(full, uint2(k) + offset);
                        if (b.a > 128)
                            light = min(light, 1 - min(1.f, (b.a - 128) / 64) *
                                                       (1 - dot(b.rgb, float3(.299, .587, .114)) / b.a));
                    }
                float3 detail = max(c.rgb, mix(result.rgb * light * light, c.rgb * result.a / max(a, 1.f),
                                               smoothstep(0.f, 160.f, a)));
                result.rgb =
                    min(float3(result.a), floor(mix(result.rgb, detail, min(1.f, max(m, z) / 192)) + .5));
            }
        }
    }
    if (inside && result.a < 128)
        atomic_fetch_or_explicit(status, 2, memory_order_relaxed);
    dst.write(result / 255, p);
}
