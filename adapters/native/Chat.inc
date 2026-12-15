#import "QuickChat.h"
#import "../apple/Spike.h"
#import <mutex>

NSURL *baseURL;
NSDictionary *config;
static int chatFD;
static NSDictionary *probe;
static double attentiveUntil;
static std::mutex gate;
double nowMs() { return channelMs(); }
void evidence(NSDictionary *data) {
    if ([data[@"kind"] isEqual:@"attention"])
        attentiveUntil=[data[@"active"] boolValue] ? CACurrentMediaTime()+3.5 : 0;
    if ([data[@"kind"] isEqual:@"chat_probe"]) probe=data;
    if ([config[@"qa"] boolValue]) record(@"quickChat",data);
}
id post(NSString *path, NSDictionary *body) {
    std::lock_guard<std::mutex> lock(gate);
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
