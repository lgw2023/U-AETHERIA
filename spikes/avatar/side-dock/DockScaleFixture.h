// Only Tests and Preview import this in-memory fixture.
#import "DockMockChatService.h"
#import "DockChatView.h"
#import "DockMockProactiveService.h"

static DockRuntimeServices *fixtureServices(id<DockChatService> chat) {
    return [[DockRuntimeServices alloc] initWithChat:chat
        proactive:[[DockMockProactiveService alloc] initWithChat:chat] voice:[DockMockVoiceInputService new]];
}

@interface DockMockChatService (ScaleFixture)
- (id)addThread:(NSString *)title;
- (void)seed:(NSString *)prompt reply:(NSString *)reply title:(NSString *)name
        body:(NSString *)body date:(NSString *)date;
@end

static DockMockChatService *scaleArchive(BOOL empty) {
    DockMockChatService *chat = [[DockMockChatService alloc] initTemporary];
    if (empty) return chat;
    NSArray *themes = @[@"窗台花园",@"旅行手帐",@"晚舟的故事"];
    NSArray *subjects = @[@"薄荷",@"海岸",@"晚舟"];
    NSArray *moments = @[@"初见",@"晨光",@"小雨",@"风声",@"暮色",@"灯影",
                         @"晴空",@"新月",@"微光",@"夜色",@"雾散",@"拂晓"];
    for (int group=0;group<3;++group) {
        [chat addThread:themes[group]];
        for (int i=0;i<12;++i) {
            NSString *title = [NSString stringWithFormat:@"%@ · %@",subjects[group],moments[i]];
            NSString *text = [NSString stringWithFormat:@"把「%@」留在今天的手帐里。",title];
            [chat seed:@"记下这一刻吧。" reply:text title:title body:text
                  date:[NSString stringWithFormat:@"12月%d日",i+1]];
        }
    }
    return chat;
}

@interface DockChatView (ScaleFixture)
- (void)pinRow:(NSView *)row;
@end
static void pinThree(DockChatView *chat) {
    NSView *stack = [chat valueForKey:@"stack"];
    for (int i=1;i<=5;i+=2) [chat pinRow:stack.subviews[i]];
}
