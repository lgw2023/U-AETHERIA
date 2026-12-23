#import "PerchDockAnchor.h"

@interface DockWhisperPanel : NSPanel
+ (NSRect)frameForText:(NSString *)text safe:(NSRect)safe perch:(NSRect)panel side:(PerchDockSide)side;
@property(nonatomic, copy) void (^choose)(BOOL close);
@property(nonatomic, copy) void (^contextMenu)(NSEvent *event);
@property(nonatomic, copy) NSString *text;
@property(nonatomic) PerchAppearance mode;
@property(nonatomic) BOOL hovered;
- (BOOL)trackScreenPoint:(NSPoint)point;
@property(nonatomic,readonly,copy) NSString *drawnText;
- (void)drawPill;
@end
