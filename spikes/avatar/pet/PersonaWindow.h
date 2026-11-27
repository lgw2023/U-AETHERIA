#import <AppKit/AppKit.h>

@interface PersonaWindow : NSObject <NSWindowDelegate, NSTextFieldDelegate>
- (void)openForOwner:(NSString *)owner character:(NSString *)character name:(NSString *)name;
- (void)memoryChanged:(NSString *)character;
- (void)closeForCharacter:(NSString *)character;
- (void)close;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
