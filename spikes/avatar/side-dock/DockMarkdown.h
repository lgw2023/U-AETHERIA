#import "DockHaptics.h"

NSAttributedString *DockProse(NSString *source, BOOL light);

@interface DockMarkdown : NSView
@property(nonatomic) DockHaptics *haptics;
@property(nonatomic) NSPasteboard *pasteboard;
- (CGFloat)arrange:(NSString *)source width:(CGFloat)width light:(BOOL)light;
@end
