#import <AppKit/AppKit.h>
#import "DockChatService.h"

constexpr NSUInteger DockMaxAttachments = 3;
NSArray<NSPasteboardType> *DockFeedTypes(void);
NSArray<DockAttachment *> *DockReadFeed(NSPasteboard *board, NSUInteger limit);
NSString *DockFitHost(NSString *host, NSFont *font, CGFloat width);
