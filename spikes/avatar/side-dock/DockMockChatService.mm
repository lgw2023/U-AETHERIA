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

@implementation DockMockChatService
- (DockMessage *)answer:(NSString *)prompt {
    NSString *text;
    DockMemoryCard *memory = nil;
    if ([prompt containsString:@"船"] || [prompt containsString:@"晚舟"]) {
        DockTechDetail *detail = [[DockTechDetail alloc] initWithModel:@"Perch Mock"
            route:@"本地关键词 · 故事" persona:@"栖光 v1"];
        memory = [[DockMemoryCard alloc] initWithTitle:@"晚舟" body:@"故事里的小船叫「晚舟」。"
            source:@"12月15日  ·  会话 2" detail:detail];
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

- (NSArray<DockMessage *> *)initialMessages {
    NSMutableArray *messages = [NSMutableArray array];
    for (NSString *prompt in @[@"上次的小船叫什么名字？", @"那我早餐最爱吃什么？"]) {
        [messages addObject:[[DockMessage alloc] initWithText:prompt fromUser:YES memory:nil]];
        [messages addObject:[self answer:prompt]];
    }
    return messages;
}

- (id<DockTurnStream>)replyTo:(NSString *)prompt update:(void (^)(DockMessage *, BOOL))update {
    DockMockStream *stream = [DockMockStream new];
    DockMessage *answer = [self answer:prompt];
    __block NSUInteger cursor = 0;
    stream.timer = [NSTimer timerWithTimeInterval:.058 repeats:YES block:^(NSTimer *timer) {
        cursor = NSMaxRange([answer.text rangeOfComposedCharacterSequenceAtIndex:cursor]);
        if (cursor == answer.text.length) {
            [timer invalidate];
            update(answer, YES);
            return;
        }
        NSString *partial = [answer.text substringToIndex:cursor];
        if ([@"，。！？" containsString:[partial substringFromIndex:cursor - 1]])
            timer.fireDate = [NSDate dateWithTimeIntervalSinceNow:.19];
        update([[DockMessage alloc] initWithText:partial fromUser:NO memory:nil], NO);
    }];
    stream.timer.fireDate = [NSDate dateWithTimeIntervalSinceNow:.26];
    [NSRunLoop.mainRunLoop addTimer:stream.timer forMode:NSRunLoopCommonModes];
    return stream;
}
@end
