#import "PerchDockAnchor.h"

@interface DockWhisperPanel : NSPanel
@property(nonatomic, copy) void (^choose)(BOOL close);
@property(nonatomic, copy) void (^contextMenu)(NSEvent *event);
@property(nonatomic, copy) NSString *text;
@property(nonatomic) PerchAppearance mode;
@property(nonatomic) BOOL hovered;
- (BOOL)trackScreenPoint:(NSPoint)point;
- (void)drawPill;
@end
