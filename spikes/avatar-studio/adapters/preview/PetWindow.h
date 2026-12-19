#import <Cocoa/Cocoa.h>

@interface PetWindow : NSWindow
@property (nonatomic) BOOL solo, unattended;
@property (copy) void (^input)(NSString *,CGFloat,CGFloat);
@property (readonly) BOOL holding;
- (void)acceptFrame:(NSDictionary *)frame;
- (void)routePointer;
- (void)fitScreen;
- (void)cancelHold;
- (NSDictionary *)probeAtSecond:(NSInteger)second underlay:(NSWindow *)underlay;
@end
