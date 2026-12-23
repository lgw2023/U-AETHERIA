#import <AppKit/AppKit.h>

@interface MemoryWindow : NSObject <NSWindowDelegate>
@property (copy) void (^changed)(NSString *character);
@property (copy) void (^openTextSettings)(void);
@property (copy) void (^openCompanionSettings)(void);
- (void)refreshOverview;
- (void)open;
- (BOOL)openReceipt:(NSDictionary *)receipt withdraw:(BOOL)withdraw;
- (void)close;
- (void)bind:(NSDictionary *)binding title:(NSString *)title;
@property (readonly) BOOL watchingUse;
- (void)serviceChanged;
- (void)observeBasis:(NSArray *)basis route:(NSDictionary *)route;
- (void)connectionLost:(NSString *)reason;
- (void)selectSourceAtSequence:(NSNumber *)seq;
- (void)replaceSources:(NSArray *)rows;
@property (readonly) NSUInteger sourceCount;
@property (readonly) BOOL hasSelectedSource;
- (void)clearSources;
#ifdef PET_INSTRUMENTATION
- (NSDictionary *)probe:(NSDictionary *)command;
#endif
@end
