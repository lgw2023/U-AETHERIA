// Private socketpair inherited from the lease server. Never log payloads.
#import <arpa/inet.h>
#import <sys/socket.h>
static int channel;
static dispatch_queue_t io;
static NSData *exchange(NSData *request, NSUInteger limit) {
    if (!request || request.length >= 4096 || memchr(request.bytes, '\n', request.length))
        return nil;
    NSMutableData *wire = [request mutableCopy];
    [wire appendBytes:"\n" length:1];
    const char *p = (const char *)wire.bytes;
    NSUInteger left = wire.length;
    while (left) {
        ssize_t n = send(channel, p, left, 0);
        if (n <= 0)
            return nil;
        p += n;
        left -= n;
    }
    uint32_t size;
    if (recv(channel, &size, 4, MSG_WAITALL) != 4)
        return nil;
    size = ntohl(size);
    if (!size || size > limit)
        return nil;
    NSMutableData *body = [NSMutableData dataWithLength:size];
    return recv(channel, body.mutableBytes, size, MSG_WAITALL) == size ? body : nil;
}
static NSDictionary *poseReply(NSString *body) {
    NSData *raw = exchange([body dataUsingEncoding:NSUTF8StringEncoding], 256 * 1024);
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
    return @{@"trace" : trace, @"body" : [value substringFromIndex:NSMaxRange(split)]};
}
