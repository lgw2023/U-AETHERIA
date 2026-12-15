#import "QuickChat.h"
#import "../apple/Spike.h"
#import <mutex>

NSURL *baseURL;
NSDictionary *config;
static int chatFD;
static NSDictionary *probe;
static double lastEdit, captureAfter;
static std::mutex gate;
double nowMs() { return channelMs(); }
static void (^mediaFence)(id,dispatch_block_t);
void evidence(NSDictionary *data) {
    if ([@[@"send:",@"cancel:"] containsObject:data[@"name"]?:@""])
        captureAfter=CACurrentMediaTime()+.21;
    if ([data[@"kind"] isEqual:@"attention"])
        lastEdit=[data[@"active"] boolValue] ? CACurrentMediaTime() : 0;
    if ([data[@"committedEdit"] boolValue] && mediaFence && !getenv("QG_NO_BARGE"))
        mediaFence(@"edit", ^{});
    if ([data[@"kind"] isEqual:@"chat_probe"]) probe=data;
    if ([config[@"qa"] boolValue]) record(@"quickChat",data);
}
static id exchangeChat(NSString *path, NSDictionary *body) {
    NSMutableData *data=[[NSJSONSerialization dataWithJSONObject:@[path,body] options:0 error:nil] mutableCopy];
    if (!data || data.length>262144) return nil;
    [data appendBytes:"\n" length:1];
    const char *p=(const char *)data.bytes;
    for (size_t n=data.length;n;) {
        ssize_t k=send(chatFD,p,n,0);
        if(k<=0) return nil;
        n-=k;
        p+=k;
    }
    uint32_t size;
    if (recv(chatFD,&size,4,MSG_WAITALL)!=4 || ntohl(size)>2097152) return nil;
    data=[NSMutableData dataWithLength:ntohl(size)];
    if (recv(chatFD,data.mutableBytes,data.length,MSG_WAITALL)!=(ssize_t)data.length) return nil;
    return [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
}

// RPCs run on the chat/control queues. Close any in-flight decoder before
// sending a scope mutation. Never wait for WebKit from the AppKit thread.
id post(NSString *path, NSDictionary *body) {
    std::lock_guard<std::mutex> lock(gate);
    BOOL changing = [@[@"chat_bind", @"chat_submit", @"conversation_reset_context"] containsObject:path];
    if (!changing || !mediaFence) return exchangeChat(path,body);
    if (NSThread.isMainThread) return nil;
    dispatch_semaphore_t closed = dispatch_semaphore_create(0);
    dispatch_async(dispatch_get_main_queue(), ^{
        mediaFence(@"changing", ^{ dispatch_semaphore_signal(closed); });
    });
    // A non-responsive renderer loses both its graph and its display lease
    // after 500 ms. A delayed callback cannot restart the old owner.
    long timeout = dispatch_semaphore_wait(closed, dispatch_time(DISPATCH_TIME_NOW, 750*NSEC_PER_MSEC));
    record(@"mediaBarrier", @{@"command":path, @"timeout":@(timeout!=0)});
    id reply = exchangeChat(path,body);
    // Bind intervening edits to the submit receipt even before the next pose.
    NSString *submitted = [path isEqual:@"chat_submit"] ? reply[@"submitted"] : nil;
    dispatch_async(dispatch_get_main_queue(), ^{
        mediaFence(@{@"changed":submitted ?: @""}, ^{});
    });
    return reply;
}
