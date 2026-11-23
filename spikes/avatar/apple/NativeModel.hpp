// Cubism SDK for Native is supplied by the operator. No vendor code is distributed here.
#pragma once
#import <Foundation/Foundation.h>
#include <Live2DCubismCore.h>
#include <algorithm>
#include <cmath>
#include <vector>

struct NativeModel {
    void *mocStorage = nullptr, *modelStorage = nullptr;
    csmModel *model = nullptr;
    std::vector<csmVector2> uv, positions;
    std::vector<uint32_t> indices;
    std::vector<int> order, eyes;
    NSMutableArray *parts = [NSMutableArray array];
    NSDictionary *motion = nil, *expression = nil;
    NSMutableDictionary *parameters = [NSMutableDictionary dictionary];
    float fit[4]{};
    ~NativeModel() {
        free(modelStorage);
        free(mocStorage);
    }
    bool load(NSData *data) {
        if (!data.length || posix_memalign(&mocStorage, csmAlignofMoc, data.length))
            return false;
        memcpy(mocStorage, data.bytes, data.length);
        if (!csmHasMocConsistency(mocStorage, (unsigned)data.length))
            return false;
        auto moc = csmReviveMocInPlace(mocStorage, (unsigned)data.length);
        if (!moc)
            return false;
        auto size = csmGetSizeofModel(moc);
        if (posix_memalign(&modelStorage, csmAlignofModel, size))
            return false;
        model = csmInitializeModelInPlace(moc, modelStorage, size);
        if (!model || csmGetOffscreenCount(model))
            return false;
        csmUpdateModel(model);
        csmVector2 canvas, origin;
        float ppu;
        csmReadCanvasInfo(model, &canvas, &origin, &ppu);
        fit[0] = std::min(1.95f * ppu / canvas.X, 1.95f * ppu / canvas.Y * 512 / 384);
        fit[1] = fit[0] * 384 / 512;
        fit[2] = (canvas.X / 2 - origin.X) / ppu;
        fit[3] = (origin.Y - canvas.Y / 2) / ppu;
        for (int i = 0; i < csmGetParameterCount(model); i++) {
            auto name = @(csmGetParameterIds(model)[i]);
            parameters[name] = @(i);
            if ([name isEqual:@"ParamEyeLOpen"] || [name isEqual:@"ParamEyeROpen"])
                eyes.push_back(i);
        }
        for (int i = 0; i < csmGetDrawableCount(model); i++) {
            int nv = csmGetDrawableVertexCounts(model)[i], ni = csmGetDrawableIndexCounts(model)[i];
            auto u = csmGetDrawableVertexUvs(model)[i];
            auto ix = csmGetDrawableIndices(model)[i];
            NSMutableArray *masks = [NSMutableArray array];
            for (int j = 0; j < csmGetDrawableMaskCounts(model)[i]; j++)
                [masks addObject:@(csmGetDrawableMasks(model)[i][j])];
            [parts addObject:@{
                @"texture" : @(csmGetDrawableTextureIndices(model)[i]),
                @"start" : @(indices.size()),
                @"count" : @(ni),
                @"flags" : @(csmGetDrawableConstantFlags(model)[i]),
                @"masks" : masks
            }];
            for (int j = 0; j < ni; j++)
                indices.push_back((uint32_t)uv.size() + ix[j]);
            uv.insert(uv.end(), u, u + nv);
        }
        positions.resize(uv.size());
        order.resize(parts.count);
        return true;
    }

    static double bezier(double a, double b, double c, double d, double t) {
        double k = 1 - t;
        return k * k * k * a + 3 * k * k * t * b + 3 * k * t * t * c + t * t * t * d;
    }
    static float sample(NSArray<NSNumber *> *s, double t) {
        double x = s[0].doubleValue, y = s[1].doubleValue;
        for (NSUInteger i = 2; i < s.count;) {
            int type = s[i++].intValue;
            NSUInteger n = type == 1 ? 6 : 2;
            if (i + n > s.count || type < 0 || type > 3)
                break;
            double xx = s[i + n - 2].doubleValue, yy = s[i + n - 1].doubleValue;
            if (t < xx && xx > x) {
                if (type == 0)
                    return y + (yy - y) * (t - x) / (xx - x);
                if (type == 2 || type == 3)
                    return type == 2 ? y : yy;
                double lo = 0, hi = 1;
                for (int j = 0; j < 12; j++) {
                    double m = (lo + hi) / 2;
                    if (bezier(x, s[i].doubleValue, s[i + 2].doubleValue, xx, m) < t)
                        lo = m;
                    else
                        hi = m;
                }
                return bezier(y, s[i + 1].doubleValue, s[i + 3].doubleValue, yy, (lo + hi) / 2);
            }
            x = xx;
            y = yy;
            i += n;
        }
        return y;
    }
    void update(double t, bool animate) {
        float *values = csmGetParameterValues(model);
        const float *defaults = csmGetParameterDefaultValues(model);
        std::copy_n(defaults, csmGetParameterCount(model), values);
        if (animate) {
            for (int i : eyes)
                values[i] = std::min(1., std::abs(fmod(t, 2.5) - 1.25) * 10);
            for (NSDictionary *curve in motion[@"Curves"]) {
                NSNumber *index = parameters[curve[@"Id"]];
                if (!index || ![curve[@"Target"] isEqual:@"Parameter"])
                    continue;
                values[index.intValue] = sample(curve[@"Segments"], t);
            }
            for (NSDictionary *param in expression[@"Parameters"]) {
                NSNumber *index = parameters[param[@"Id"]];
                if (!index)
                    continue;
                float &v = values[index.intValue], value = [param[@"Value"] floatValue];
                v = [param[@"Blend"] isEqual:@"Multiply"]    ? v * value
                    : [param[@"Blend"] isEqual:@"Overwrite"] ? value
                                                             : v + value;
            }
        }
        csmUpdateModel(model);
        size_t offset = 0;
        for (size_t i = 0; i < order.size(); i++) {
            auto count = csmGetDrawableVertexCounts(model)[i];
            std::copy_n(csmGetDrawableVertexPositions(model)[i], count, positions.begin() + offset);
            offset += count;
            order.at(csmGetRenderOrders(model)[i]) = (int)i;
        }
    }
};
