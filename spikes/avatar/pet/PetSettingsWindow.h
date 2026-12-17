#import <AppKit/AppKit.h>

// Controls send user-selected values. Rendering a new snapshot never sends actions.
@interface PetSettingsWindow : NSWindow
- (instancetype)initWithPerception:(BOOL)perception appearance:(BOOL)appearance;
@property(copy) void (^perform)(NSString *command, NSNumber *value);
- (void)displayFlags:(NSDictionary *)flags size:(NSSize)size screen:(NSString *)screen
           opacity:(NSInteger)opacity
           canMove:(BOOL)move gaze:(BOOL)gaze expressions:(BOOL)expressions resume:(BOOL)resume
            motion:(NSString *)motion status:(NSString *)status saveFailed:(BOOL)failed;
@end
