#import "DockMockChatService.h"

@interface DockMockStream : NSObject <DockTurnStream>
@property(nonatomic) NSTimer *timer;
@end

@implementation DockMockStream
- (void)cancel {
    [_timer invalidate];
    _timer = nil;
}
- (void)dealloc { [_timer invalidate]; }
@end

@interface DockThread : NSObject
@property(nonatomic, copy) NSString *identifier, *title, *draft;
@property(nonatomic) NSMutableArray<DockMessage *> *messages;
@end
@implementation DockThread
- (DockConversation *)snapshot {
    return [[DockConversation alloc] initWithID:_identifier title:_title messages:_messages draft:_draft];
}
@end

@implementation DockMockChatService {
    BOOL _temporary;
    NSMutableArray<DockThread *> *_recent;
    NSMutableArray<DockMemoryLink *> *_archive;
}

- (DockThread *)addThread:(NSString *)title {
    DockThread *thread = [DockThread new];
    thread.identifier = NSUUID.UUID.UUIDString;
    thread.title = title;
    thread.draft = @"";
    thread.messages = [NSMutableArray array];
    [_recent insertObject:thread atIndex:0];
    return thread;
}

- (void)seed:(NSString *)prompt reply:(NSString *)reply title:(NSString *)name
        body:(NSString *)body date:(NSString *)date {
    DockThread *thread = _recent.firstObject;
    DockTechDetail *detail = [[DockTechDetail alloc] initWithModel:@"Perch Mock"
        route:@"本地关键词 · 日常" persona:@"栖光 v1"];
    NSString *source = [NSString stringWithFormat:@"%@  ·  %@", date, thread.title];
    DockMemoryCard *card = [[DockMemoryCard alloc] initWithTitle:name body:body source:source detail:detail];
    [thread.messages addObject:[[DockMessage alloc] initWithText:prompt fromUser:YES memory:nil]];
    [thread.messages addObject:[[DockMessage alloc] initWithText:reply fromUser:NO memory:card]];
    [_archive insertObject:[[DockMemoryLink alloc] initWithID:thread.identifier
        index:thread.messages.count-1 card:card] atIndex:0];
}

- (instancetype)initTemporary {
    if (!(self = [super init])) return nil;
    _temporary = YES;
    _recent = [NSMutableArray array];
    _archive = [NSMutableArray array];
    [self addThread:@"临时轻语"];
    return self;
}

- (instancetype)init {
    if (!(self = [super init])) return nil;
    _recent = [NSMutableArray array];
    _archive = [NSMutableArray array];
    [self addThread:@"清晨备忘"];
    [self seed:@"薄荷冒了两片新叶。" reply:@"明早拉开窗帘时，再数数看？" title:@"窗台的薄荷"
          body:@"清晨第一件小事，看看窗台上的薄荷。" date:@"12月11日"];
    [self seed:@"周六想早点去河边。" reply:@"那就趁桥上的灯还没熄，带上相机吧。" title:@"桥上的灯"
          body:@"周六要去河边，拍下天亮前的最后一盏灯。" date:@"12月12日"];
    [self addThread:@"日常碎片"];
    [self seed:@"雨声正好，想写点东西。" reply:@"我把音乐关小些，你听，雨点落在窗沿上了。" title:@"听雨"
          body:@"写作时喜欢听雨，音乐轻一点就好。" date:@"12月13日"];
    [self seed:@"今天在旧书里找到一片银杏叶。" reply:@"还记得是哪年秋天夹进去的吗？" title:@"秋天的书签"
          body:@"那本旧诗集里，藏着一片金黄的银杏叶。" date:@"12月14日"];
    DockThread *story = [self addThread:@"晚舟的故事"];
    for (NSString *prompt in @[@"上次的小船叫什么名字？", @"那我早餐最爱吃什么？"]) {
        [story.messages addObject:[[DockMessage alloc] initWithText:prompt fromUser:YES memory:nil]];
        [story.messages addObject:[self answer:prompt]];
    }
    [_archive insertObject:[[DockMemoryLink alloc] initWithID:story.identifier
        index:1 card:story.messages[1].memory] atIndex:0];
    return self;
}

- (DockConversation *)currentConversation { return _recent.firstObject.snapshot; }
- (NSArray<DockMessage *> *)initialMessages { return [_recent.firstObject.messages copy]; }
- (void)appendOpening:(DockMessage *)message { [_recent.firstObject.messages addObject:message]; }
- (void)saveDraft:(NSString *)draft { _recent.firstObject.draft = draft; }
- (void)createConversation { [self addThread:[NSString stringWithFormat:@"新对话 %lu", _recent.count+1]]; }

- (BOOL)selectConversation:(NSString *)identifier {
    NSUInteger index = [_recent indexOfObjectPassingTest:^BOOL(DockThread *t, NSUInteger, BOOL *) {
        return [t.identifier isEqual:identifier];
    }];
    if (index == NSNotFound) return NO;
    DockThread *thread = _recent[index];
    [_recent removeObjectAtIndex:index];
    [_recent insertObject:thread atIndex:0];
    return YES;
}

- (NSArray<DockConversation *> *)conversations {
    NSMutableArray *result = [NSMutableArray array];
    for (DockThread *t in _recent) [result addObject:t.snapshot];
    return [result copy];
}

- (NSArray<DockMemoryLink *> *)memoriesMatching:(NSString *)query {
    NSString *term = [query stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    if (!term.length) return [_archive copy];
    NSMutableArray *result = [NSMutableArray array];
    for (DockMemoryLink *link in _archive) {
        DockMemoryCard *m = link.card;
        if ([m.title localizedCaseInsensitiveContainsString:term] ||
            [m.body localizedCaseInsensitiveContainsString:term] ||
            [m.source localizedCaseInsensitiveContainsString:term]) [result addObject:link];
    }
    return [result copy];
}

NSString *DockCodeDemo(void) {
    return @"**把星光装进数组**，用 `map` 逐颗点亮。\n"
           @"> 原数组保持不变，结果放进新数组。\n"
           @"```swift\nlet stars = [1, 3, 5]  // 亮度\nlet lights = stars.map { $0 * 2 }\nprint(\"星光\", lights)\n```\n"
           @"```python\nstars = [1, 3, 5]\nprint(\"星光\", [s * 2 for s in stars])\n```";
}

- (DockMessage *)answer:(NSString *)prompt {
    NSString *text;
    DockMemoryCard *memory = nil;
    if ([prompt isEqual:@"/代码"]) text = DockCodeDemo();
    else if (_temporary) text = @"嗯，我在听。我们可以从这句话慢慢聊起。";
    else if ([prompt containsString:@"船"] || [prompt containsString:@"晚舟"]) {
        DockTechDetail *detail = [[DockTechDetail alloc] initWithModel:@"Perch Mock"
            route:@"本地关键词 · 故事" persona:@"栖光 v1"];
        memory = [[DockMemoryCard alloc] initWithTitle:@"晚舟" body:@"故事里的小船叫「晚舟」。"
            source:@"12月15日  ·  晚舟的故事" detail:detail];
        text = @"叫「晚舟」。你还在写吗？";
    } else if ([prompt containsString:@"早餐"]) {
        text = @"这个你还没告诉过我。要不要从今天早上吃了什么说起？";
    } else if ([prompt containsString:@"累"] || [prompt containsString:@"困"]) {
        text = @"把肩膀松一松吧。你歇一会儿，我在这里陪你。";
    } else if ([prompt containsString:@"代码"] || [prompt containsString:@"报错"]) {
        text = @"卡在哪一行了？可以先跟我说说，你本来希望它做什么。";
    } else if ([prompt containsString:@"故事"] || [prompt containsString:@"继续"]) {
        text = @"风停了，水面只剩一盏摇晃的灯。岸上有人喊了一声，船里的人却迟迟没有回头。你猜，他在等谁？";
    } else {
        NSArray *lines = @[@"嗯，我在听。刚才说的这些，你最想从哪一件聊起？",
                           @"我把手里的书合上了。你慢慢说，后来呢？",
                           @"今天还有一点空闲。想一起理理思路，还是只想找个人听你说说？"];
        text = lines[prompt.hash % lines.count];
    }
    return [[DockMessage alloc] initWithText:text fromUser:NO memory:memory];
}

- (id<DockTurnStream>)replyTo:(NSString *)prompt update:(void (^)(DockMessage *, BOOL))update {
    return [self replyTo:prompt attachments:@[] update:update];
}

- (id<DockTurnStream>)replyTo:(NSString *)prompt attachments:(NSArray<DockAttachment *> *)attachments
                       update:(void (^)(DockMessage *, BOOL))update {
    DockMockStream *stream = [DockMockStream new];
    DockMessage *answer = [self answer:prompt];
    if (attachments.count) {
        DockAttachment *first = attachments.firstObject;
        NSString *name = first.displayName;
        if (name.length > 16)
            name = [[name substringToIndex:NSMaxRange([name rangeOfComposedCharacterSequenceAtIndex:14])]
                    stringByAppendingString:@"…"];
        NSString *line;
        switch (first.kind) {
            case DockImage: line = @"收到这张图啦。想先聊构图，还是一起挑一组配色？"; break;
            case DockCode: line = @"「%@」收好啦。把最拿不准的几行贴过来，我们一起过一遍？"; break;
            case DockFile: line = @"「%@」这个标题让我有点好奇。哪一页最想和我聊聊？"; break;
            case DockLink: line = @"在 %@ 遇见什么有意思的了？说给我听听吧。"; break;
            case DockText: line = @"你摘的「%@」，读到这里时想起了什么？"; break;
        }
        NSMutableString *context = [prompt mutableCopy];
        for (DockAttachment *item in attachments) {
            [context appendFormat:@" %@ %@",item.displayName,item.previewText];
        }
        DockMemoryCard *memory = [self answer:context].memory;
        NSString *reply = [NSString stringWithFormat:line,name];
        if (memory) reply = [NSString stringWithFormat:@"看到「%@」，我又想起晚舟了。要一起接着写吗？",name];
        answer = [[DockMessage alloc] initWithText:reply fromUser:NO memory:memory];
    }
    DockThread *thread = _recent.firstObject;
    [thread.messages addObject:[[DockMessage alloc] initWithText:prompt fromUser:YES memory:nil attachments:attachments]];
    thread.draft = @"";
    NSUInteger index = thread.messages.count;
    __block NSUInteger cursor = 0;
    stream.timer = [NSTimer timerWithTimeInterval:[prompt isEqual:@"/代码"] ? .016 : .058 repeats:YES block:^(NSTimer *timer) {
        cursor = NSMaxRange([answer.text rangeOfComposedCharacterSequenceAtIndex:cursor]);
        if (cursor == answer.text.length) {
            [timer invalidate];
            thread.messages[index] = answer;
            update(answer, YES);
            return;
        }
        NSString *partial = [answer.text substringToIndex:cursor];
        if ([@"，。！？" containsString:[partial substringFromIndex:cursor - 1]])
            timer.fireDate = [NSDate dateWithTimeIntervalSinceNow:.19];
        DockMessage *snapshot = [[DockMessage alloc] initWithText:partial fromUser:NO memory:nil];
        thread.messages[index] = snapshot;
        update(snapshot, NO);
    }];
    stream.timer.fireDate = [NSDate dateWithTimeIntervalSinceNow:.26];
    [NSRunLoop.mainRunLoop addTimer:stream.timer forMode:NSRunLoopCommonModes];
    return stream;
}
@end
