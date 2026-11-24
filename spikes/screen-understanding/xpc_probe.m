// Packaged local XPC experiment. Both sides accept only the synthetic fixture protocol.
#import <Foundation/Foundation.h>
#import <CommonCrypto/CommonDigest.h>
#import <xpc/xpc.h>
#include <sys/resource.h>
#include <unistd.h>

#define HOST_ID "org.uaetheria.spike.synthetic-transport"
#define SERVICE_ID HOST_ID ".service"
#ifndef SPIKE_HOST_REQUIREMENT
#define SPIKE_HOST_REQUIREMENT "identifier \"" HOST_ID "\""
#define SPIKE_SERVICE_REQUIREMENT "identifier \"" SERVICE_ID "\""
#endif

static const size_t samples[] = {921600, 3686400};

static NSData *checksum(const void *bytes, size_t size) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes, (CC_LONG)size, digest);
    return [NSData dataWithBytes:digest length:sizeof(digest)];
}

static long long rss(void) {
    struct rusage usage = {0};
    return getrusage(RUSAGE_SELF, &usage) == 0 ? usage.ru_maxrss : -1;
}

#ifdef FIXTURE_XPC_SERVICE
static void acceptPeer(xpc_connection_t peer) {
    if (xpc_connection_set_peer_code_signing_requirement(peer, SPIKE_HOST_REQUIREMENT) != 0) {
        xpc_connection_cancel(peer);
        return;
    }
    xpc_connection_set_event_handler(peer, ^(xpc_object_t message) {
        if (xpc_get_type(message) != XPC_TYPE_DICTIONARY || xpc_connection_get_euid(peer) != geteuid())
            return;
        size_t count = 0;
        const void *bytes = xpc_dictionary_get_data(message, "fixture", &count);
        xpc_object_t reply = xpc_dictionary_create_reply(message);
        if (!reply)
            return;
        if (bytes && (count == samples[0] || count == samples[1])) {
            NSData *hash = checksum(bytes, count);
            xpc_dictionary_set_data(reply, "sha256", hash.bytes, hash.length);
            xpc_dictionary_set_int64(reply, "service_rss_bytes", rss());
        }
        xpc_connection_send_message(peer, reply);
    });
    xpc_connection_resume(peer);
}

int main(void) {
    xpc_main(acceptPeer);
}
#else
static xpc_connection_t connect(const char *requirement) {
    xpc_connection_t peer = xpc_connection_create(SERVICE_ID, NULL);
    if (xpc_connection_set_peer_code_signing_requirement(peer, requirement) != 0)
        return nil;
    xpc_connection_set_event_handler(peer, ^(xpc_object_t event) {});
    xpc_connection_resume(peer);
    return peer;
}

static xpc_object_t send(xpc_connection_t peer, NSData *payload) {
    xpc_object_t message = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_data(message, "fixture", payload.bytes, payload.length);
    dispatch_semaphore_t completed = dispatch_semaphore_create(0);
    __block xpc_object_t result = nil;
    xpc_connection_send_message_with_reply(peer, message, dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0),
                                          ^(xpc_object_t reply) {
        result = reply;
        dispatch_semaphore_signal(completed);
    });
    if (dispatch_semaphore_wait(completed, dispatch_time(DISPATCH_TIME_NOW, 8 * NSEC_PER_SEC)) != 0)
        return nil;
    return result;
}

int main(void) {
    @autoreleasepool {
        xpc_connection_t peer = connect(SPIKE_SERVICE_REQUIREMENT);
        if (!peer)
            return 2;
        NSMutableArray *rows = [NSMutableArray new];
        for (size_t index = 0; index < sizeof(samples) / sizeof(samples[0]); index++) {
            size_t size = samples[index];
            NSMutableData *payload = [NSMutableData dataWithLength:size];
            uint8_t *bytes = payload.mutableBytes;
            for (size_t i = 0; i < size; ++i)
                bytes[i] = (uint8_t)(i * 31 + i / 1024);
            NSData *expected = checksum(bytes, size);
            NSTimeInterval start = NSProcessInfo.processInfo.systemUptime;
            xpc_object_t reply = send(peer, payload);
            if (!reply || xpc_get_type(reply) != XPC_TYPE_DICTIONARY) {
                fprintf(stderr, "XPC fixture: %s\n", reply ? xpc_copy_description(reply) : "timeout");
                return 3;
            }
            size_t length = 0;
            const void *received = xpc_dictionary_get_data(reply, "sha256", &length);
            if (length != expected.length || !received || memcmp(received, expected.bytes, length) != 0)
                return 4;
            [rows addObject:@{@"bytes": @(size), @"checksum_verified": @YES,
                              @"latency_ms": @((NSProcessInfo.processInfo.systemUptime-start)*1000),
                              @"host_peak_rss_bytes": @(rss()),
                              @"service_peak_rss_bytes": @(xpc_dictionary_get_int64(reply, "service_rss_bytes"))}];
        }
        xpc_connection_cancel(peer);
        xpc_connection_t wrong = connect("identifier \"org.uaetheria.spike.unrelated\"");
        if (!wrong)
            return 5;
        xpc_object_t rejected = send(wrong, [NSData data]);
        BOOL rejectedIdentity = rejected == XPC_ERROR_PEER_CODE_SIGNING_REQUIREMENT;
        xpc_connection_cancel(wrong);
        NSData *result = [NSJSONSerialization dataWithJSONObject:@{@"samples": rows,
            @"wrong_service_identity_rejected": @(rejectedIdentity)} options:NSJSONWritingPrettyPrinted error:NULL];
        fwrite(result.bytes, 1, result.length, stdout);
        putchar('\n');
        return rejectedIdentity ? 0 : 6;
    }
}
#endif
