"""Offscreen AppKit controls. No Core, network, accessibility clicks or screen access."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HARNESS = r'''
#import "MemoryWindow.mm"
#import <objc/runtime.h>

id post(NSString *, NSDictionary *) { abort(); }
static NSAlert *sheet;
static void (^finish)(NSModalResponse);
@interface NSAlert (Test)
@end
@implementation NSAlert (Test)
- (void)capture:(NSWindow *)window completion:(void (^)(NSModalResponse))done {
    sheet = self;
    finish = [done copy];
}
@end

@interface TestWindow : MemoryWindow
@property(copy) NSString *last;
@property(copy) NSDictionary *sent;
@end
@implementation TestWindow
- (void)rpc:(NSString *)method fields:(NSDictionary *)fields done:(void (^)(NSDictionary *))done {
    self.last = method;
    self.sent = fields;
    if ([method isEqual:@"memory_evidence"]) done(@{@"items":@[]});
    if ([method isEqual:@"assisted_recall_review"]) done(@{@"enabled":@YES,@"review":@"grant",
        @"messages_url":@"loopback", @"model":@"fixture"});
    if ([method isEqual:@"memory_review"]) done(@{@"error":@"version_conflict"});
}
- (void)loadPage:(id)cursor selectID:(NSString *)target autoSelect:(BOOL)select {}
@end

int main() {
    @autoreleasepool {
        [NSApplication sharedApplication];
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        method_exchangeImplementations(class_getInstanceMethod(NSAlert.class,@selector(beginSheetModalForWindow:completionHandler:)),
                                       class_getInstanceMethod(NSAlert.class,@selector(capture:completion:)));
        TestWindow *window = [TestWindow new];
        [window build];
        [window setValue:@YES forKey:@"online"];
        NSSegmentedControl *section = [window valueForKey:@"section"];
        section.selectedSegment = 0;
        NSDictionary *person = @{@"external_id":@"p1",@"mention":@"岚"};
        NSDictionary *data = @{@"kind":@"event",@"phase":@"planned",@"action":@"寄信",@"actor":person,
            @"recipient":@"owner",@"content":@"准备寄信",@"quote":@"岚要给我寄信。"};
        NSDictionary *detail = @{@"stamp":@"proof",@"payload":data,@"people":@{},@"parents":@[],@"previous":NSNull.null};
        NSDictionary *row = @{@"id":@"local",@"typed":detail,@"version":@1,@"topic":@"m2.event.local",
            @"content":data[@"content"],@"assisted":@YES,@"memory_type":@"summary"};
        [window show:row];
        [window controls];
        NSTextView *evidence = [window valueForKey:@"evidence"];
        assert([evidence.string containsString:@"岚"] && [evidence.string containsString:@"寄信"]);
        [window review:[window valueForKey:@"accept"]];
        assert(sheet && [sheet.messageText containsString:@"事件"]);
        finish(NSAlertFirstButtonReturn);
        assert(![window.last isEqual:@"memory_review"]);
        [window review:[window valueForKey:@"accept"]];
        for (NSView *v in ((NSStackView *)sheet.accessoryView).arrangedSubviews)
            if ([v isKindOfClass:NSPopUpButton.class]) [(NSPopUpButton *)v selectItemAtIndex:1];
        finish(NSAlertFirstButtonReturn);
        assert([window.sent[@"change"][@"typed"][@"people"][@"p1"] isEqual:@"new"]);
        assert([window.sent[@"change"][@"action"] isEqual:@"accept"]);
        assert([[[window valueForKey:@"notice"] stringValue] containsString:@"版本冲突"]);
        section.selectedSegment = 1;
        [window show:row];
        [window controls];
        [window recallUse:nil];
        [window recallUse:[window valueForKey:@"recall"]];
        assert([window.last isEqual:@"assisted_recall_set"] && ![window.sent[@"allow"] boolValue]);
        assert([window.sent[@"memory_version"] isEqual:@1]);
        [window review:[window valueForKey:@"forget"]];
        assert([window.sent[@"change"][@"action"] isEqual:@"forget"]);
    }
}
'''


@unittest.skipUnless(sys.platform == "darwin", "AppKit")
class MemoryWindowTests(unittest.TestCase):
    def test_explicit_people_conflict_recall_and_forget(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "window.mm"
            source.write_text(HARNESS)
            binary = Path(tmp) / "window"
            pet = Path(__file__).resolve().parents[1] / "pet"
            subprocess.run(["clang++", "-std=c++17", "-fobjc-arc", "-I", pet, "-framework", "AppKit",
                            source, "-o", binary], check=True, timeout=60)
            subprocess.run([binary], cwd=tmp, timeout=20, check=True)
