// Private socketpair inherited from the lease server. Never log payloads.
#import <arpa/inet.h>
#import <sys/socket.h>
static int channel;
static dispatch_queue_t io;
static double channelMs() { return CACurrentMediaTime() * 1000; }
static double threadMs() { return clock_gettime_nsec_np(CLOCK_THREAD_CPUTIME_ID) / 1e6; }
struct Wire {
    double start, sent, header, reading, done, cpu0, cpu1, cpu2, cpu3;
};
static NSData *exchange(NSData *request, NSUInteger limit, Wire *w = nullptr) {
    if (!request || request.length >= 4096 || memchr(request.bytes, '\n', request.length))
        return nil;
    NSMutableData *wire = [request mutableCopy];
    [wire appendBytes:"\n" length:1];
    const char *p = (const char *)wire.bytes;
    NSUInteger left = wire.length;
    if (w) {
        w->cpu0 = threadMs();
        w->start = channelMs();
    }
    while (left) {
        ssize_t n = send(channel, p, left, 0);
        if (n <= 0)
            return nil;
        p += n;
        left -= n;
    }
    if (w) {
        w->sent = channelMs();
        w->cpu1 = threadMs();
    }
    uint32_t size;
    if (recv(channel, &size, 4, MSG_WAITALL) != 4)
        return nil;
    if (w) {
        w->header = channelMs();
        w->cpu2 = threadMs();
    }
    size = ntohl(size);
    if (!size || size > limit)
        return nil;
    NSMutableData *body = [NSMutableData dataWithLength:size];
    if (w)
        w->reading = channelMs();
    if (recv(channel, body.mutableBytes, size, MSG_WAITALL) != size)
        return nil;
    if (w) {
        w->done = channelMs();
        w->cpu3 = threadMs();
    }
    return body;
}
static NSDictionary *poseReply(NSString *body) {
    Wire w{};
    NSData *raw = exchange([body dataUsingEncoding:NSUTF8StringEncoding], 256 * 1024, &w);
    if (!raw)
        return nil;
    NSString *value = [[NSString alloc] initWithData:raw encoding:NSUTF8StringEncoding];
    NSRange split = [value rangeOfString:@"\n"];
    if (!value || split.location == NSNotFound)
        return nil;
    NSData *header = [raw subdataWithRange:NSMakeRange(0, split.location)];
    NSArray *trace = [NSJSONSerialization JSONObjectWithData:header options:0 error:nullptr];
    if (trace.count != 5)
        return nil;
    return @{
        @"wire" : @[
            @(w.start), @(w.sent), @(w.header), @(w.reading), @(w.done), @(w.cpu1 - w.cpu0), @(w.cpu2 - w.cpu1),
            @(w.cpu3 - w.cpu2), @(raw.length)
        ],
        @"trace" : trace,
        @"body" : [value substringFromIndex:NSMaxRange(split)]
    };
}
