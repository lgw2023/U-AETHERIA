#import <AppKit/AppKit.h>
@class PerchView;

@interface PerchPanel : NSPanel
- (instancetype)initWithPerch:(PerchView *)view;
- (void)present;
- (void)updatePointer:(NSPoint)screenPoint;
- (void)resetPosition:(id)sender;
@end
