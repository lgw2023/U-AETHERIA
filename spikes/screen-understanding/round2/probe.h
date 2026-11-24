#import <AppKit/AppKit.h>
#import <CommonCrypto/CommonDigest.h>
#import <ScreenCaptureKit/ScreenCaptureKit.h>
#include <unistd.h>

#define HOST_ID "org.uaetheria.spike.picker-host"
#define HELPER_ID HOST_ID ".capture"
#define FIXTURE_ID "org.uaetheria.spike.picker-blue-green"
#define DECOY_ID "org.uaetheria.spike.picker-red"
#define WIDTH 320
#define HEIGHT 200

static inline NSString *sha256(const void *bytes, size_t length) {
    unsigned char digest[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(bytes, (CC_LONG)length, digest);
    NSMutableString *hex = [NSMutableString stringWithCapacity:sizeof(digest) * 2];
    for (size_t i = 0; i < sizeof(digest); ++i)
        [hex appendFormat:@"%02x", digest[i]];
    return hex;
}

static inline void clearBytes(void *bytes, size_t length) {
    volatile uint8_t *cursor = bytes;
    while (length--)
        *cursor++ = 0;
}

// Optional empty output slot receives a retained frame only after an exact match.
NSDictionary *validatePixels(CGImageRef image, CGImageRef *validatedHold);
void report(NSDictionary *row);
BOOL sessionAllowsProbe(uid_t expected, NSString *mode);
BOOL signedInSession(uid_t expected);
NSDictionary *fixtureIdentity(pid_t pid, CGWindowID window);
NSDictionary *processIdentity(void);
CGImageRef createSyntheticFrame(void) CF_RETURNS_RETAINED;
NSDictionary *consumeSyntheticPNG(const void *bytes, size_t length);

@interface PickerProbe : NSObject <SCContentSharingPickerObserver>
- (instancetype)initWithUID:(uid_t)uid fixturePID:(pid_t)pid window:(CGWindowID)window
                    options:(NSString *)mode event:(void (^)(NSDictionary *))event
                       done:(void (^)(NSDictionary *))done;
- (void)start;
- (void)stop:(NSString *)reason;
@end
