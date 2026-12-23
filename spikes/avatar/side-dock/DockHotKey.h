#import <Foundation/Foundation.h>

// Main-thread only. A failed registration leaves no event handler installed.
@interface DockHotKey : NSObject
- (nullable instancetype)initWithPreferences:(NSUserDefaults *_Nonnull)preferences
                                      action:(void (^_Nonnull)(void))action;
- (void)invalidate;
@end
