#pragma once
#import <CommonCrypto/CommonDigest.h>
#include <vector>
#include <map>
#include <set>
#include <simd/simd.h>
#include "Motion.hpp"
using F = simd_float2;
using D = simd_double2;
using Texture = id<MTLTexture>;
using Buffer = id<MTLBuffer>;
static D point(NSArray *a) {
    check(a.count == 2, "point");
    return {[a[0] doubleValue], [a[1] doubleValue]};
}
static double cross(D a, D b) { return a.x * b.y - a.y * b.x; }
struct Vertex {
    F pos, center, uv;
};
struct Layer {
    int first, count, cols, rows;
    bool moving, rotating, under, visible;
    D rigid;
    double limit;
    uint32_t cover;
    Texture texture;
    Buffer indices;
    vector<uint32_t> tri;
    vector<int> edge;
};
struct Pin {
    int i, j, k;
    double b, c;
    D at(vector<D> &v) { return v[i] + b * (v[j] - v[i]) + c * (v[k] - v[i]); }
};
struct Seam {
    Pin a, b;
    double limit;
};
#include "StagePool.hpp"
struct Model {
    StagePool pool;
    Pose stagePose;
    struct Region {
        D at;
        int radius, x, y, side;
        uint32_t bit;
        Texture neutral, isolated;
    };
    vector<Region> regions;
    vector<pair<int, int>> coincident;
    uint32_t expectedMask = 0;
    bool shared, hasEyes, neutralOnly;
    int w, h, x = 0, y = 0, ew = 0, eh = 0;
    double angle, slope, shift, jump, restore;
    D pivot;
    simd_float4 basis;
    vector<Layer> parts;
    Caps caps{{0, 1}, {-1, 1}, {}};
    vector<D> rest, world, prior, skin;
    vector<double> weights;
    vector<Seam> seams;
    vector<pair<Pin, double>> soles;
    Buffer vertices;
    Texture atlas, still;
    id<MTLDevice> dev;
    Texture texture(int width, int height, bool render = false) {
        auto d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm
                                                                    width:width
                                                                   height:height
                                                                mipmapped:NO];
        d.storageMode = render ? MTLStorageModePrivate : MTLStorageModeShared;
        d.usage =
            MTLTextureUsageShaderRead |
            (render ? (MTLTextureUsageRenderTarget | MTLTextureUsageShaderWrite) : MTLTextureUsageUnknown);
        Texture t = [dev newTextureWithDescriptor:d];
        check(t != nil, "allocation");
        return t;
    }
    // Each joint contributes one rotation coefficient and one world Y gain.
    // Translations below the rotating joint would require a different basis.
    struct FixedRig {
        NSDictionary *joints;
        NSString *turn = nil;
        NSMutableDictionary *lift = [NSMutableDictionary dictionary];
        D blend(NSDictionary *row) {
            check([row isKindOfClass:NSDictionary.class] && row.count, "weights");
            D result = {};
            double sum = 0;
            for (NSString *key in row) {
                double w = number(row[key]);
                check(w > 0 && w <= 1, "joint weight");
                sum += w;
                NSUInteger remaining = joints.count;
                bool rotated = false;
                for (id k = key; k != NSNull.null; k = joints[k][@"parent"]) {
                    check(remaining-- && k && joints[k], "joint hierarchy");
                    if ([k isEqual:turn]) {
                        check(!rotated, "rotation order");
                        result.x += w;
                    }
                    if (lift[k]) {
                        rotated = true;
                        result.y += w * [lift[k] doubleValue];
                    }
                }
            }
            check(abs(sum - 1) < 1e-10, "weight sum");
            return result;
        }
    };
    static double number(id n) {
        check([n isKindOfClass:NSNumber.class] &&
                  CFGetTypeID((__bridge CFTypeRef)n) != CFBooleanGetTypeID() && isfinite([n doubleValue]),
              "number");
        return [n doubleValue];
    }
    FixedRig fixed(NSDictionary *model, NSDictionary *report) {
        NSDictionary *recipe = model[@"recipe"], *bindings = model[@"bindings"];
        FixedRig rig{recipe[@"joints"]};
        caps = {};
        if (neutralOnly) {
            check(!report && !angle, "neutral");
            return rig;
        }
        double margin = number(report[@"margin"]);
        NSArray *axes = report[@"axes"];
        check(margin > 0 && margin <= .8 && number(report[@"count"]) == 722 && regions.size() &&
                  axes.count == 2 * bindings.count && axes.count && slope == 1,
              "calibration");
        for (NSString *control in bindings) {
            bool head = [control isEqual:@"head"];
            check(head || [control isEqual:@"breath"], "control");
            NSDictionary *b = bindings[control], *param = recipe[@"parameters"][b[@"parameter"]];
            NSArray *effects = param[@"effects"];
            check([b[@"checked"] isEqual:@[ @0, @0 ]] && number(b[@"direction"]) == 1 &&
                      [b[@"limits"] isEqual:@[ @(-1), @1 ]] && [param[@"range"] isEqual:b[@"limits"]] &&
                      effects.count,
                  "search domain");
            auto &range = head ? caps.head : caps.breath;
            for (NSDictionary *a in axes) {
                if (![a[@"control"] isEqual:control])
                    continue;
                double sign = number(a[@"sign"]), cap = number(a[@"cap"]), single = number(a[@"single"]);
                check([a[@"parameter"] isEqual:b[@"parameter"]] && abs(sign) == 1 &&
                          number(a[@"extent"]) == 1 && cap > 0 && cap <= single && single <= 1,
                      "sample bounds");
                (sign > 0 ? range.high : range.low) = sign * cap * margin;
            }
            check(range.low < 0 && range.high > 0, "axis pair");
            for (NSDictionary *e in effects) {
                id key = e[@"target"];
                check(rig.joints[key] != nil, "joint");
                double gain = number(e[@"gain"]);
                if (head) {
                    rig.turn = key;
                    D at = point(recipe[@"anchors"][rig.joints[key][@"pivot"]][@"point"]);
                    check(effects.count == 1 && [e[@"channel"] isEqual:@"rotate"] &&
                              angle == gain * M_PI / 180 && simd_distance(at, pivot) == 0,
                          "rotation");
                } else {
                    check([e[@"channel"] isEqual:@"y"] && !rig.lift[key], "translation");
                    rig.lift[key] = @(gain);
                }
            }
        }
        return rig;
    }
    void load(NSString *path) {
        if (pool.open(path)) {
            shared = hasEyes = neutralOnly = false;
            w = 576;
            h = 768;
            caps = {{-1,1},{-1,1},{-1,1}};
            expectedMask = 7;
            world.push_back(D{0,0});
            return;
        }
        NSData *raw = [NSData dataWithContentsOfFile:path options:NSDataReadingMappedIfSafe error:nil];
        check(raw.length > 81 && raw.length <= 96 * 1024 * 1024, "size");
        const char *body = (const char *)raw.bytes + 81;
        unsigned char digest[32];
        CC_SHA256(body, (CC_LONG)raw.length - 81, digest);
        NSMutableString *header = [@"AVATAR-STUDIO/1\n" mutableCopy];
        for (auto b : digest)
            [header appendFormat:@"%02x", b];
        [header appendString:@"\n"];
        check(!memcmp(raw.bytes, header.UTF8String, 81), "digest");
        NSDictionary *pkg =
            [NSJSONSerialization JSONObjectWithData:[raw subdataWithRange:NSMakeRange(81, raw.length - 81)]
                                            options:0
                                              error:nil];
        NSDictionary *model = pkg[@"rig"][@"model"], *n = pkg[@"rig"][@"native"], *profile = n[@"profile"],
                     *variant = pkg[@"variant"];
        check([pkg[@"adapter"] isEqual:@"pose-v1"] && [variant[@"name"] length] &&
                  [variant[@"textures"] isEqual:model[@"textures"]],
              "adapter");
        for (NSString *key in @[ @"base", @"revision" ]) {
            NSString *idKey = [key isEqual:@"base"] ? @"manifest" : @"recipeHash";
            check(hexID(pkg[key], 64) && [pkg[key] isEqual:variant[key]] && [pkg[key] isEqual:model[idKey]] &&
                      [pkg[key] isEqual:profile[idKey]],
                  "binding");
        }
        D size = point(model[@"recipe"][@"canvas"][@"size"]);
        w = size.x;
        h = size.y;
        check(w > 0 && h > 0 && w <= 8192 && h <= 8192 && w * h <= 4194304, "canvas");
        shared = [model[@"sharedCoverage"] boolValue];
        neutralOnly = [n[@"neutralOnly"] boolValue];
        hasEyes = n[@"eyes"] ? [n[@"eyes"] boolValue] : true;
        check(shared == [n[@"shared"] boolValue] && !(shared && hasEyes), "coverage mode");
        NSArray *rect = n[@"rect"];
        if (hasEyes) {
            check(rect.count == 4, "missing eye region");
            x = [rect[0] intValue];
            y = [rect[1] intValue];
            ew = [rect[2] intValue];
            eh = [rect[3] intValue];
            check(x > 0 && y > 0 && ew > 2 && eh > 2 && ew < w && eh < h && x < w - ew && y < h - eh,
                  "eye region");
        } else
            check(!rect && [n[@"shift"] doubleValue] == 0, "unexpected gaze");
        NSArray *covers = profile[@"covers"];
        check([covers isKindOfClass:NSArray.class] && covers.count <= 32 &&
                  (n[@"coverCount"] ? [n[@"coverCount"] isEqual:@(covers.count)] : covers.count == 1),
              "cover count");
        for (NSDictionary *cover in covers) {
            D at = point(cover[@"at"]);
            int r = [cover[@"radius"] intValue];
            check(r > 0 && r <= 128 && [cover[@"limit"] doubleValue] == 0 &&
                      (!cover[@"follow"] || cover[@"follow"] == NSNull.null),
                  "fixed cover");
            int cx = floor(at.x) - r - 1, cy = floor(at.y) - r - 1, side = 2 * r + 3;
            check(cx >= 0 && cy >= 0 && cx + side <= w && cy + side <= h, "cover region");
            uint32_t bit = 1u << regions.size();
            regions.push_back({at, r, cx, cy, side, bit, nil, nil});
            expectedMask |= bit;
        }
        if (regions.empty())
            expectedMask = 1; // Explicitly unprotected rigs still need a nonempty composite.
        angle = [n[@"angle"] doubleValue] * M_PI / 180;
        slope = [n[@"slope"] doubleValue];
        pivot = point(n[@"pivot"]);
        shift = [n[@"shift"] doubleValue];
        jump = profile[@"jump"] ? [profile[@"jump"] doubleValue] : max(w, h) * .035;
        restore = profile[@"restore"] ? [profile[@"restore"] doubleValue] : .25;
        FixedRig rig{};
        check(shared || !n[@"calibration"], "unexpected calibration");
        if (shared)
            rig = fixed(model, n[@"calibration"]);
        else if (neutralOnly)
            caps = {};
        else
            check(hasEyes && slope > 0 && slope <= 1, "restored");
        NSArray *layers = n[@"layers"], *geometry = model[@"geometry"][@"parts"];
        check(layers.count && layers.count <= 512 && layers.count == geometry.count &&
                  layers.count == [model[@"textures"] count],
              "layers");
        NSMutableDictionary *ids = [NSMutableDictionary dictionary];
        map<pair<double, double>, pair<int, int>> sharedPoints;
        vector<uint32_t> ownership(hasEyes ? w * h : 0), stationary(ownership.size());
        vector<Vertex> vs;
        size_t pixels = 0;
        for (NSDictionary *p in layers)
            @autoreleasepool {
                NSString *key = p[@"id"];
                NSDictionary *g = geometry[parts.size()];
                check([key isEqual:g[@"id"]] && !ids[key] &&
                          [p[@"vertices"] isEqual:g[@"geometry"][@"vertices"]],
                      "pose geometry");
                ids[key] = @(parts.size());
                Layer l = {};
                l.first = vs.size();
                l.rotating = [p[@"rotating"] boolValue];
                l.moving = [p[@"moving"] boolValue];
                l.visible = [p[@"opacity"] boolValue];
                l.under = [p[@"under"] boolValue];
                check(hasEyes || !(l.moving || l.under || [p[@"exclusive"] boolValue]),
                      "unexpected eye layer");
                if (!n[@"coverCount"] && [p[@"cover"] boolValue])
                    l.cover = 1;
                check(!shared || [g[@"ownership"] isEqual:@"allocate"], "shared material");
                NSArray *b = g[@"bounds"];
                int left = [b[0] intValue], top = [b[1] intValue], right = [b[2] intValue],
                    bottom = [b[3] intValue];
                check(left >= 0 && top >= 0 && left < right && top < bottom && right <= w && bottom <= h,
                      "bounds");
                int tw = right - left, th = bottom - top;
                pixels += tw * th;
                check(pixels <= 32 * 1024 * 1024, "texture budget");
                NSString *url = model[@"textures"][key];
                check([url hasPrefix:@"data:image/png;base64,iVBORw0KGgo"], "PNG");
                NSData *data =
                    [[NSData alloc] initWithBase64EncodedString:[url substringFromIndex:22] options:0];
                auto provider = CGDataProviderCreateWithCFData((__bridge CFDataRef)data);
                auto image =
                    CGImageCreateWithPNGDataProvider(provider, nullptr, false, kCGRenderingIntentDefault);
                check(image && CGImageGetWidth(image) == tw && CGImageGetHeight(image) == th, "registration");
                vector<uint32_t> rgba(tw * th);
                auto color = CGColorSpaceCreateDeviceRGB();
                auto ctx = CGBitmapContextCreate(rgba.data(), tw, th, 8, tw * 4, color,
                                                 kCGBitmapByteOrder32Little |
                                                     uint32_t(kCGImageAlphaPremultipliedFirst));
                CGContextDrawImage(ctx, CGRectMake(0, 0, tw, th), image);
                CGContextRelease(ctx);
                CGColorSpaceRelease(color);
                CGImageRelease(image);
                CGDataProviderRelease(provider);
                l.texture = texture(tw, th);
                [l.texture replaceRegion:MTLRegionMake2D(0, 0, tw, th)
                             mipmapLevel:0
                               withBytes:rgba.data()
                             bytesPerRow:4 * tw];
                if ([p[@"exclusive"] boolValue])
                    for (int v = 0; v < th; v++)
                        for (int u = 0; u < tw; u++) {
                            int k = (v + top) * w + u + left;
                            uint32_t pixel = rgba[v * tw + u];
                            if (!(pixel >> 24))
                                continue;
                            check(!ownership[k], "exclusive");
                            ownership[k] = pixel;
                            if (!l.moving)
                                stationary[k] = pixel;
                        }
                NSDictionary *deform = g[@"deformation"];
                NSArray *rows = deform[@"vertex_weights"];
                check(!deform ||
                          (shared && number(deform[@"version"]) == 1 && [rows isKindOfClass:NSArray.class] &&
                           rows.count == [p[@"vertices"] count] && ![deform[@"controls"] count] &&
                           number(deform[@"max_offset_px"]) > 0),
                      "fixed weights");
                if (shared) {
                    check(!l.rotating && [g[@"weights"] count] == 1, "shared joint");
                    l.rigid = rig.blend(g[@"weights"]);
                    l.limit = [deform[@"max_offset_px"] doubleValue];
                }
                for (NSArray *xy in p[@"vertices"]) {
                    D v = point(xy);
                    check(isfinite(v.x) && isfinite(v.y), "vertex");
                    if (shared) {
                        skin.push_back(rows ? rig.blend(rows[rest.size() - l.first]) : l.rigid);
                        auto [it, inserted] = sharedPoints.emplace(make_pair(double(v.x), double(v.y)),
                                                                   make_pair(l.first, int(rest.size())));
                        if (!inserted && it->second.first != l.first)
                            coincident.emplace_back(it->second.second, int(rest.size()));
                    }
                    rest.push_back(v);
                    double distance = INFINITY;
                    for (auto &region : regions)
                        distance = min(distance,
                                       max(abs(v.x - region.at.x), abs(v.y - region.at.y)) / region.radius);
                    weights.push_back(smooth((distance - 1.75) / 1.1));
                    vs.push_back({{}, {}, {float((v.x - left) / tw), float((v.y - top) / th)}});
                }
                l.count = vs.size() - l.first;
                D grid = point(g[@"geometry"][@"grid"]);
                int a = l.cols = grid.x, d = l.rows = grid.y;
                check(a >= 2 && d >= 2 && a <= 1024 && d <= 1024 && a * d == l.count, "grid");
                for (int i = 0; i < a; i++)
                    l.edge.push_back(i);
                for (int i = 1; i < d; i++)
                    l.edge.push_back(i * a + a - 1);
                for (int i = a - 2; i >= 0; i--)
                    l.edge.push_back((d - 1) * a + i);
                for (int i = d - 2; i > 0; i--)
                    l.edge.push_back(i * a);
                for (NSArray *tri in g[@"geometry"][@"triangles"]) {
                    check(tri.count == 3, "triangle");
                    for (NSNumber *i in tri) {
                        check(i.unsignedIntegerValue < l.count, "index");
                        l.tri.push_back(i.intValue + l.first);
                    }
                }
                check(l.tri.size() == 6 * (a - 1) * (d - 1), "grid topology");
                l.indices = [dev newBufferWithBytes:l.tri.data()
                                             length:l.tri.size() * 4
                                            options:MTLResourceStorageModeShared];
                parts.push_back(std::move(l));
            }
        vertices = [dev newBufferWithBytes:vs.data()
                                    length:vs.size() * sizeof(Vertex)
                                   options:MTLResourceStorageModeShared];
        if (shared)
            check(!coincident.empty(), "shared topology");
        for (size_t i = 0; i < regions.size(); i++) {
            NSArray *group = covers[i][@"parts"];
            if (n[@"coverCount"])
                check([group isKindOfClass:NSArray.class] && group.count, "cover members");
            for (NSString *key in group) {
                check(ids[key] != nil, "cover part");
                parts.at([ids[key] intValue]).cover |= regions[i].bit;
            }
        }
        if (hasEyes) {
            atlas = texture(w, h);
            still = texture(w, h);
            [atlas replaceRegion:MTLRegionMake2D(0, 0, w, h)
                     mipmapLevel:0
                       withBytes:ownership.data()
                     bytesPerRow:w * 4];
            [still replaceRegion:MTLRegionMake2D(0, 0, w, h)
                     mipmapLevel:0
                       withBytes:stationary.data()
                     bytesPerRow:w * 4];
        }
        auto pin = [&](NSString *key, D xy) -> Pin {
            check(ids[key] != nil, "pin");
            auto &t = parts [[ids [key] intValue]].tri;
            for (size_t j = 0; j < t.size(); j += 3) {
                int a = t[j], b = t[j + 1], c = t[j + 2];
                D u = rest[b] - rest[a], v = rest[c] - rest[a], z = xy - rest[a];
                double s = cross(z, v) / cross(u, v), q = cross(u, z) / cross(u, v);
                if (min({s, q, 1 - s - q}) >= -1e-8)
                    return {a, b, c, s, q};
            }
            check(false, "anchor");
            return {};
        };
        for (NSDictionary *s in profile[@"seams"]) {
            D xy = point(s[@"at"]);
            seams.push_back({pin(s[@"a"], xy), pin(s[@"b"], xy), [s[@"limit"] doubleValue]});
        }
        for (NSDictionary *s in profile[@"soles"])
            soles.push_back({pin(s[@"part"], point(s[@"at"])), [s[@"limit"] doubleValue]});
        world.resize(rest.size());
        set<pair<double, double>> corners;
        if (shared)
            for (double h : {0., caps.head.low, caps.head.high})
                for (double b : {0., caps.breath.low, caps.breath.high})
                    corners.emplace(h, b);
        check([n[@"reference"] count] == (shared ? corners.size() : neutralOnly ? 1 : 4), "reference");
        for (NSDictionary *ref in n[@"reference"]) {
            Pose p{number(ref[@"h"]), number(ref[@"g"]), false, ref[@"b"] ? number(ref[@"b"]) : 0};
            if (shared)
                check(corners.erase({p.h, p.b}) == 1, "calibration corners");
            check(pose(p, false), "baseline");
            NSArray *v = ref[@"vertices"];
            check(v.count == rest.size(), "vertex count");
            for (size_t i = 0; i < v.count; i++)
                check(simd_distance(world[i], point(v[i])) < 1e-7, "PoseEvaluator parity");
        }
    }
    bool pose(Pose p, bool interrupt) {
        if (pool.file) {
            if (p.salute < -1 || p.salute >= 48 || p.fin < -1 || p.fin >= 32 ||
                ((p.salute>=0 || p.fin>=0) && (!pool.insets || p.frameKey || p.walk>=0 ||
                  p.wave>=0 || p.book>=0 || (!pool.floating && (p.fin>=0 || p.face<8 || !p.work)))))
                return false;
            if (!pool.floating) {
                if (p.walk < -1 || p.walk >= (int)[pool.index[@"walk"] count] ||
                    p.wave < -1 || p.wave >= (int)[pool.index[@"wave"] count] ||
                    p.book < -1 || p.book >= (int)[pool.index[p.work ? @"work" : @"base"] count] ||
                    (int(p.walk>=0)+int(p.wave>=0)+int(p.book>=0)>1) ||
                    !(p.faceBlend>=0 && p.faceBlend<=1) ||
                    (p.faceBlend && (p.previousFace<0 || p.previousFace>=11 ||
                     (p.previousFace>=8)!=(p.face>=8) || p.walk>=0 || p.wave>=0 || p.book>=0))) return false;
            }
            if (pool.floating) {
                if (pool.floating[@"portrait"]) {
                    if (p.viseme>6 || (p.frameKey && floatDetail(pool.floating,p.frameKey))) return false;
                    float sum=0;
                    for (float weight:p.lips) {
                        if (!(weight>=0 && weight<=1)) return false;
                        sum+=weight;
                    }
                    if (abs(sum-1)>.001f) return false;
                }
                auto v=p.floating;
                if (!(p.face>=0 && p.face<8 && (!p.frameKey || pool.images[p.frameKey]) &&
                      p.faceBlend>=0 && p.faceBlend<=1 &&
                      (!p.faceBlend || (!p.frameKey && p.previousFace>=0 && p.previousFace<8)) &&
                      v.x>=-25 && v.x<=21 && abs(v.y)<=5 && v.z>=.97f && v.z<=1.045f && abs(v.w)<=1))
                    return false;
            }
            stagePose = p;
            return caps.head.contains(p.h) && caps.gaze.contains(p.g) && caps.breath.contains(p.b)
                && p.face >= 0 && p.face < 11 && p.blink >= 0 && p.blink <= 1 && abs(p.dy)<=1 && simd_all(simd_abs(p.brows)<=1)
                && simd_all(simd_abs(p.sway)<=1) && p.color>=0 && p.color<=2
                && p.open >= 0 && p.open <= 1 && p.smile >= 0 && p.smile <= 1;
        }
        if (!caps.head.contains(p.h) || !caps.gaze.contains(p.g) || !caps.breath.contains(p.b))
            return false;
        double t = p.h * angle, c = cos(t), s = sin(t), ic = cos(t * slope), is = sin(t * slope);
        basis = {float(pivot.x), float(pivot.y), float(c), float(s)};
        auto *out = (Vertex *)vertices.contents;
        for (auto &l : parts) {
            for (int i = l.first; i < l.first + l.count; i++) {
                auto transform = [&](double dx) -> D {
                    if (!l.rotating)
                        return rest[i];
                    D a = rest[i] - pivot + D{dx, 0}, outer = {c * a.x - s * a.y, s * a.x + c * a.y},
                      inner = {ic * a.x - is * a.y, is * a.x + ic * a.y};
                    return pivot + inner + (outer - inner) * weights[i];
                };
                D z = transform(0), v = l.moving ? transform(shift * p.g) : z;
                if (shared) {
                    D a = rest[i] - pivot, delta = {c * a.x - s * a.y - a.x, s * a.x + c * a.y - a.y};
                    auto offset = [&](D k) { return k.x * delta + D{0, k.y * p.b}; };
                    D d = offset(skin[i]);
                    if (simd_distance(d, offset(l.rigid)) > l.limit)
                        return false;
                    v = z = rest[i] + d;
                }
                if (l.moving && simd_length(v - z - D{c, s} * (shift * p.g)) >= .5)
                    return false;
                if (!isfinite(v.x) || !isfinite(v.y) ||
                    (!prior.empty() && simd_distance(v, prior[i]) > (interrupt ? restore : jump)))
                    return false;
                world[i] = v;
                out[i].pos = simd_make_float2(v.x, v.y);
                out[i].center = simd_make_float2(z.x, z.y);
            }
            auto pos = [&](int i) -> D {
                auto v = out[i].pos;
                return {v.x, v.y};
            };
            for (size_t k = 0; k < l.tri.size(); k += 3) {
                int a = l.tri[k], b = l.tri[k + 1], d = l.tri[k + 2];
                double area = cross(rest[b] - rest[a], rest[d] - rest[a]);
                if (area <= 0 || cross(pos(b) - pos(a), pos(d) - pos(a)) < .01 * area)
                    return false;
            }
            int n = l.edge.size();
            auto edge = [&](int i) { return pos(l.first + l.edge[i % n]); };
            for (int i = 0; i < n; i++)
                for (int j = i + 2; j < n; j++) {
                    if (!i && j == n - 1)
                        continue;
                    D a = edge(i), b = edge(i + 1), u = edge(j), v = edge(j + 1);
                    if (simd_any(simd_max(simd_min(a, b), simd_min(u, v)) >
                                 simd_min(simd_max(a, b), simd_max(u, v))))
                        continue;
                    if (cross(b - a, u - a) * cross(b - a, v - a) <= 0 &&
                        cross(v - u, a - u) * cross(v - u, b - u) <= 0)
                        return false;
                }
        }
        for (auto [a, b] : coincident)
            if (simd_distance(world[a], world[b]) > 1e-4)
                return false;
        for (auto &s : seams)
            if (simd_distance(s.a.at(world), s.b.at(world)) > s.limit)
                return false;
        for (auto &[pin, limit] : soles)
            if (simd_distance(pin.at(world), pin.at(rest)) > limit)
                return false;
        return true;
    }
};
