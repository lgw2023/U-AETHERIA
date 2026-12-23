#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN
@class NSImage;

typedef NS_ENUM(NSInteger, DockAttachmentKind) {
    DockFile, DockCode, DockImage, DockLink, DockText
};

@interface DockAttachment : NSObject
@property(readonly) DockAttachmentKind kind;
@property(readonly, copy) NSString *displayName, *detail, *previewText;
@property(readonly, copy, nullable) NSImage *thumbnailImage;
- (instancetype)initWithKind:(DockAttachmentKind)kind name:(NSString *)name detail:(NSString *)detail
                     preview:(NSString *)preview thumbnail:(nullable NSImage *)thumbnail;
- (instancetype)init NS_UNAVAILABLE;
@end


@interface DockTechDetail : NSObject
@property(readonly, copy) NSString *model, *route, *persona;
- (instancetype)initWithModel:(NSString *)model route:(NSString *)route persona:(NSString *)persona;
- (instancetype)init NS_UNAVAILABLE;
@end

@interface DockMemoryCard : NSObject
@property(readonly, copy) NSString *title, *body, *source;
@property(readonly) DockTechDetail *detail;
- (instancetype)initWithTitle:(NSString *)title body:(NSString *)body source:(NSString *)source
                       detail:(DockTechDetail *)detail;
- (instancetype)init NS_UNAVAILABLE;
@end

@interface DockMessage : NSObject
@property(readonly) BOOL fromUser;
@property(readonly, copy) NSArray<DockAttachment *> *attachments;
- (instancetype)initWithText:(NSString *)text fromUser:(BOOL)user memory:(nullable DockMemoryCard *)memory
                 attachments:(NSArray<DockAttachment *> *)attachments;
@property(readonly, copy) NSString *text;
@property(readonly, nullable) DockMemoryCard *memory;
- (instancetype)initWithText:(NSString *)text fromUser:(BOOL)user memory:(nullable DockMemoryCard *)memory;
- (instancetype)init NS_UNAVAILABLE;
@end

// Immutable snapshots. Message indices are stable in an append-only conversation.
@interface DockConversation : NSObject
@property(readonly, copy) NSString *identifier, *title, *draft;
@property(readonly, copy) NSArray<DockMessage *> *messages;
- (instancetype)initWithID:(NSString *)identifier title:(NSString *)title
                  messages:(NSArray<DockMessage *> *)messages draft:(NSString *)draft;
- (instancetype)init NS_UNAVAILABLE;
@end

@interface DockMemoryLink : NSObject
@property(readonly, copy) NSString *conversationID;
@property(readonly) NSUInteger messageIndex;
@property(readonly) DockMemoryCard *card;
- (instancetype)initWithID:(NSString *)identifier index:(NSUInteger)index card:(DockMemoryCard *)card;
- (instancetype)init NS_UNAVAILABLE;
@end

// Main queue only. Retain the handle until completion. Cancellation is terminal.
@protocol DockTurnStream <NSObject>
- (void)cancel;
@end

@protocol DockChatService <NSObject>
- (DockConversation *)currentConversation;
- (NSArray<DockConversation *> *)conversations;
- (void)appendOpening:(DockMessage *)message; // preserve current draft and memory references
- (void)saveDraft:(NSString *)draft;
- (void)createConversation; // selects the new empty thread
- (BOOL)selectConversation:(NSString *)identifier;
- (NSArray<DockMemoryLink *> *)memoriesMatching:(NSString *)query; // newest first
- (NSArray<DockMessage *> *)initialMessages;
// Append to the current thread. Cancel the handle before switching.
// Deliver immutable cumulative snapshots asynchronously. Only the final snapshot has memory.
- (id<DockTurnStream>)replyTo:(NSString *)prompt
                       update:(void (^)(DockMessage *message, BOOL final))update;
@optional
- (void)interruptAudio; // also suppress narration of an in-flight reply
- (void)closeArchive; // retire private results and pending reads
- (BOOL)canSubmit; // preserve the editor and tray during an asynchronous bind
- (id<DockTurnStream>)replyTo:(NSString *)prompt attachments:(NSArray<DockAttachment *> *)attachments
                       update:(void (^)(DockMessage *message, BOOL final))update;
@end
NS_ASSUME_NONNULL_END
