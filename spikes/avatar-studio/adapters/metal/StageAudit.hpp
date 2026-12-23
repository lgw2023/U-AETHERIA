// Instrumented build only. No system input, desktop capture or conversation data.
// Hash the audited BGRA source of the copy to this window's drawable.
#pragma once
struct StageAudit {
    FILE *output = nullptr;
    double started = 0;
    void begin(NSString *dir) {
        NSString *name = [NSString stringWithFormat:@"stage-%d.jsonl",getpid()];
        output = fopen([dir stringByAppendingPathComponent:name].fileSystemRepresentation,"wx");
        check(output,"trace");
    }
    void recordFrame(Buffer sample, Renderer &r, NSWindow *window, Pose p, NSInteger seq,
                     NSString *phase, NSInteger hits, NSInteger misses, NSString *gesture, double now, double visualTime) {
        if (!output) return;
        unsigned char digest[32];
        CC_SHA256(sample.contents,(CC_LONG)sample.length,digest);
        NSMutableString *sha = [NSMutableString string];
        for (auto b : digest) [sha appendFormat:@"%02x",b];
        NSRect area = (window.screen ?: NSScreen.mainScreen).visibleFrame;
        auto &pool = r.pool;
        NSDictionary *row = @{
            @"sha256":sha, @"seq":@(seq), @"t":@(now), @"ms":@((now-started)*1000),
            @"adapter":pool.index[@"adapter"], @"visualTime":@(visualTime),
            @"pose":@[@(p.floating.x),@(p.floating.y),@(p.floating.z),@(p.floating.w)],
            @"face":p.frameKey ?: (pool.floating ? pool.floating[@"faces"][p.face] : faceName(p.face)), @"blink":@(p.blink), @"dy":@(p.dy), @"open":@(p.open),
            @"focus":@(p.focus), @"clip":@(p.frameKey!=nil), @"travel":@(p.travel),
            @"articulating":@(p.articulating), @"gaze":@(p.g), @"viseme":@(p.viseme),
            @"lips":@[@(p.lips[0]),@(p.lips[1]),@(p.lips[2]),@(p.lips[3]),@(p.lips[4]),@(p.lips[5]),@(p.lips[6])],
            @"color":@(p.color), @"sway":@[@(p.sway.x),@(p.sway.y),@(p.sway.z),@(p.sway.w)],
            @"salute":@(p.salute), @"fin":@(p.fin),
            @"wave":@(p.wave), @"walk":@(p.walk), @"page":@(p.book), @"work":@(p.work),
            @"cache":@(pool.resident), @"peak":@(pool.peak), @"decodes":@(pool.misses),
            @"maxDecodeMS":@(pool.worstMS), @"speaking":@([phase isEqual:@"speaking"]),
            @"phase":phase ?: @"idle", @"gesture":gesture, @"hits":@(hits), @"misses":@(misses),
            @"inside":@(NSContainsRect(area,window.frame)), @"x":@(window.frame.origin.x),
            @"transparent":@(!window.opaque && !window.hasShadow && window.backgroundColor.alphaComponent==0)
        };
        auto data = [NSJSONSerialization dataWithJSONObject:row options:0 error:nil];
        fwrite(data.bytes,1,data.length,output);
        fputc('\n',output);
        fflush(output);
    }
};
