// Drive AppKit's destination callbacks with an isolated pasteboard.
#import <QuartzCore/QuartzCore.h>
@interface FileDragFixture : NSObject
@property(nonatomic,strong) NSPasteboard *draggingPasteboard;
@end
@implementation FileDragFixture
- (NSDragOperation)draggingSourceOperationMask { return NSDragOperationCopy; }
@end

static void exerciseDrop(NSPanel *panel, QuickChat *chat, NSString *root) {
    NSView *view = panel.contentView;
    FileDragFixture *drag = [FileDragFixture new];
    drag.draggingPasteboard = NSPasteboard.pasteboardWithUniqueName;
    id<NSDraggingInfo> info = (id)drag;
    NSCAssert([view.registeredDraggedTypes containsObject:NSPasteboardTypeFileURL], @"registration");
    for (NSString *name in @[@"file.bin",@"notes.txt",@"sample.py",@"image.png"]) {
        BOOL picture = [name hasSuffix:@"png"];
        NSURL *url = [NSURL fileURLWithPath:[root stringByAppendingPathComponent:name]];
        NSData *bytes = [@"print('local preview')" dataUsingEncoding:NSUTF8StringEncoding];
        if (picture) {
            NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil pixelsWide:16 pixelsHigh:16
                bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace
                bytesPerRow:0 bitsPerPixel:0];
            bytes = [rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        }
        NSCAssert([bytes writeToURL:url atomically:YES], @"create fixture");
        [drag.draggingPasteboard clearContents];
        NSCAssert([drag.draggingPasteboard writeObjects:@[url]], @"pasteboard");
        NSDragOperation op = [view draggingEntered:info];
        if ([name hasSuffix:@"bin"]) {
            NSCAssert(!op && !view.layer.borderWidth, @"reject");
            continue;
        }
        NSCAssert(op == NSDragOperationCopy && view.layer.borderWidth, @"highlight");
        [view draggingExited:info];
        NSCAssert(!view.layer.borderWidth && [view draggingEntered:info], @"leave");
        NSCAssert([view performDragOperation:info] && !view.layer.borderWidth, @"drop");
        NSStackView *preview = [chat valueForKey:@"preview"];
        NSTextField *label = [chat valueForKey:@"fileLabel"];
        NSCAssert([label.stringValue containsString:@"未发送"], @"explicit preview state");
        NSImageView *thumbnail = [chat valueForKey:@"thumbnail"];
        NSTextView *input = [chat valueForKey:@"input"];
        NSCAssert(chat.occupiesPresentation && !preview.hidden && !!thumbnail.image == picture &&
            !![chat valueForKey:@"fileText"] != picture && !input.string.length, @"local preview");
    }
    [drag.draggingPasteboard releaseGlobally];
    fprintf(stderr,"drop: unsupported, code, PNG, preview only and empty draft passed\n");
}
