#import <AppKit/AppKit.h>
#import "Audio.h"

NSFileHandle *checkedStageInput(void);

@interface Desktop : NSObject
@property(copy) void (^apply)(NSDictionary *binding, id packet);
@property(copy) void (^cancel)(void);
@property(copy) BOOL (^idle)(void);
@property(copy) NSDictionary *(^health)(void);
@property(copy) void (^replaceStage)(NSString *path);
@property(copy) void (^resizePet)(CGFloat zoom);
@property(readonly) CGFloat zoom;
@property(readonly) AudioEngine *audio;
@property(readonly) double mouthOpen;
@property(readonly) BOOL passThrough;
- (void)positionBadges;
- (BOOL)acceptDrop:(NSPasteboard *)board perform:(BOOL)perform;
- (void)stepZoom:(NSInteger)direction;
@property(readonly) NSMenu *menu;
@property(readonly) NSString *token;
- (NSString *)prepare;
- (void)start:(NSPanel *)panel;
- (void)reply:(NSDictionary *)state;
- (void)lost;
- (void)finish;
@end
