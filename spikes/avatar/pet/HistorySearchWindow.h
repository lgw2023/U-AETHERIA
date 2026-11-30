#import <AppKit/AppKit.h>

@interface HistorySearchWindow : NSObject <NSWindowDelegate, NSTextFieldDelegate, NSTableViewDataSource, NSTableViewDelegate>
@property (nonatomic, copy) BOOL (^isBound)(NSDictionary *target);
@property (nonatomic, copy) void (^continueChat)(NSDictionary *target);
- (void)open:(NSDictionary *)scope selected:(NSDictionary *)card;
- (void)close;
- (void)selectionChanged:(NSDictionary *)card;
- (void)invalidateResults;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
