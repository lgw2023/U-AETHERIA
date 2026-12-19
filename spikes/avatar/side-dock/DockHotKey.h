#import <Foundation/Foundation.h>

// Main-thread only. A failed registration leaves no event handler installed.
@interface DockHotKey : NSObject
- (nullable instancetype)initWithShift:(BOOL)shift action:(void (^_Nonnull)(void))action;
- (void)invalidate;
@end
