#import "DockScaleFixture.h"
#import "ExpressionAudit.h"
#import "DockChatView.h"
#import "DockConstellation.h"
#import "DockWhisperPanel.h"
#import "DockMockProactiveService.h"
#import "DockMockChatService.h"
// Offline comparison. Only the desktop and system blur are simulated.
// All foreground layers, including the glass highlights, come from PerchView.
#import "PerchView.h"
#import "PerchGeometry.h"
#import "PerchAvatarLayer.h"

// Two registered, synthetic PNGs let the preview exercise the full loader
// without redistributing art. The palms belong to the sharp foreground.
static BOOL fixture(NSString *path, BOOL front,
                    DockExpressionState state = DockExpressionNeutral, BOOL resting = NO) {
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:324 pixelsHigh:372 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
    CGContextRef c = NSGraphicsContext.currentContext.CGContext;
    CGContextScaleCTM(c, 3, 3);
    CGContextClearRect(c, CGRectMake(0, 0, 108, 124));
    auto oval = [c](CGRect rect, unsigned rgb) {
        CGContextSetRGBFillColor(c, (rgb >> 16) / 255., ((rgb >> 8) & 255) / 255., (rgb & 255) / 255., 1);
        CGContextFillEllipseInRect(c, rect);
    };
    if (front) {
        if (resting) {
            CGContextSetRGBFillColor(c,.49,.43,.82,1);
            CGContextFillRect(c,CGRectMake(21,29,51,35));
        }
        oval(CGRectMake(8, 46, 79, 70), 0x39375e);
        NSGradient *glaze = [[NSGradient alloc] initWithStartingColor:NSColor.whiteColor
            endingColor:[NSColor colorWithSRGBRed:.65 green:.63 blue:.97 alpha:1]];
        [glaze drawInBezierPath:[NSBezierPath bezierPathWithOvalInRect:NSMakeRect(9, 47, 77, 68)] angle:-60];
        oval(CGRectMake(14, 56, 64, 45), 0x302d55);
        for (CGFloat x : {29., 55.}) {
            CGFloat dx = state == DockExpressionThinking ? 5 : state == DockExpressionListening ? -3 : 0;
            CGFloat y = state == DockExpressionThinking ? 80 : state == DockExpressionListening ? 71 : 74;
            CGFloat h = state == DockExpressionCurious && x == 55 ? 17 : 12;
            if (state == DockExpressionBlink) oval(CGRectMake(x-2,78,11,2),0xffdf99);
            else if (state == DockExpressionHappy) {
                oval(CGRectMake(x-3,76,13,10),0xffdf99);
                oval(CGRectMake(x-4,72,15,11),0x302d55);
            } else {
                oval(CGRectMake(x+dx,y,6,h),0xffdf99);
                oval(CGRectMake(x+dx+1,y+h-6,3,5),0xffffff);
            }
            oval(CGRectMake(x - 2, 68, 9, 2), 0xe19399);
        }
        oval(CGRectMake(40, 71, 7, 4), 0xe4deff);
        oval(CGRectMake(39, 72.5, 9, 4), 0x302d55);
        if (resting) {
            for (CGFloat x : {18.,57.}) {
                oval(CGRectMake(x,23,18,17),0x403962);
                oval(CGRectMake(x+1,24,16,15),0xedeaff);
                oval(CGRectMake(x+3,31,10,6),0xffffff);
            }
        } else for (CGFloat y : {24., 45.}) {
            oval(CGRectMake(61, y, 20, 15), 0x403962);
            oval(CGRectMake(62, y + 1, 18, 13), 0xe8e4ff);
            oval(CGRectMake(64, y + 7, 11, 6), 0xffffff);
        }
    } else {
        oval(CGRectMake(51, 5, 56, 66), 0x7365da);
        oval(CGRectMake(52, 36, 54, 22), 0xf9c16d);
        oval(CGRectMake(80, 19, 10, 10), 0xfce5a4);
    }
    [NSGraphicsContext restoreGraphicsState];
    return [[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES];
}

static void backdrop(CGContextRef c, BOOL light, BOOL glass) {
    CGFloat night[] = {.09,.11,.21,1, .21,.28,.41,1, .08,.12,.22,1};
    CGFloat day[] = {.66,.72,.86,1, .82,.85,.95,1, .55,.65,.81,1};
    CGFloat obsidian[] = {.12,.13,.21,1, .21,.23,.33,1, .13,.15,.24,1};
    CGFloat pearl[] = {.84,.87,.95,1, .95,.95,1,1, .78,.81,.91,1};
    CGColorSpaceRef rgb = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGGradientRef g = CGGradientCreateWithColorComponents(rgb,
        glass ? (light ? pearl : obsidian) : (light ? day : night), nullptr, 3);
    CGContextDrawLinearGradient(c, g, {0, 0}, {40, 300},
        kCGGradientDrawsBeforeStartLocation | kCGGradientDrawsAfterEndLocation);
    CGGradientRelease(g);
    CGColorSpaceRelease(rgb);
}

static BOOL drawColumn(CGContextRef c, NSInteger index, NSDictionary *images, BOOL white) {
    BOOL light = white || index >= 2, hover = index % 2;
    PerchDockSide side = white && index >= 2 ? PerchLeft : PerchRight;
    PerchView *view = [[PerchView alloc] initWithImages:images];
    view.dockSide = side;
    view.materialMode = light ? PerchLight : PerchDark;
    view.motionPaused = NO;
    CGFloat extension = hover ? perch::lift : 0;
    [view displayExtension:extension];

    CGContextSaveGState(c);
    CGContextTranslateCTM(c, index * 196, 0);
    CGContextClipToRect(c, CGRectMake(0, 0, 195, 324));
    if (white) {
        CGContextSetGrayFillColor(c, 1, 1);
        CGContextFillRect(c, CGRectMake(0, 0, 195, 324));
    } else backdrop(c, light, NO);
    NSString *label = white ? (side == PerchRight ? @"右侧" : @"左侧") : (light ? @"浅色柔雾" : @"深色星雾");
    NSString *caption = [NSString stringWithFormat:@"%@   /   %@", label,
                         hover ? @"悬停" : @"常驻"];
    [caption drawAtPoint:NSMakePoint(16, 294) withAttributes:@{
        NSFontAttributeName: [NSFont systemFontOfSize:12 weight:NSFontWeightMedium],
        NSForegroundColorAttributeName: light ? [NSColor colorWithWhite:.15 alpha:.9] : NSColor.whiteColor
    }];
    CGContextTranslateCTM(c, side == PerchLeft ? 0 : 195 - perch::width, 16);
    CGContextSaveGState(c);
    CGPathRef shape = perch::contour(extension, true, side);
    CGContextAddPath(c, shape);
    CGPathRelease(shape);
    CGContextClip(c);
    if (!white) backdrop(c, light, YES);
    CGContextRestoreGState(c);
    [view.subviews.lastObject.layer renderInContext:c];
    CGContextRestoreGState(c);
    return YES;
}

// Exercise the same controls, text layout, materials and layer stack as the panel.
static NSButton *findButton(NSView *view, NSString *hint) {
    if ([view isKindOfClass:NSButton.class] && [view.toolTip isEqual:hint]) return (NSButton *)view;
    for (NSView *child in view.subviews) {
        NSButton *b = findButton(child, hint);
        if (b) return b;
    }
    return nil;
}

static BOOL comparison(NSString *dir, NSDictionary *images, NSInteger pair) {
    DockMockChatService *sample = nil;
    auto tag = [](DockAttachmentKind kind, NSString *name, NSString *detail) {
        return [[DockAttachment alloc] initWithKind:kind name:name detail:detail preview:@"" thumbnail:nil];
    };
    if (pair == 7) {
        sample = [DockMockChatService new];
        [sample createConversation];
        [sample appendOpening:[[DockMessage alloc] initWithText:@"天快黑了。今天要不要把上次的故事写完？"
            fromUser:NO memory:nil]];
        __block BOOL done = NO;
        id<DockTurnStream> stream = [sample replyTo:@"还记得故事里的小船吗？"
            attachments:@[tag(DockFile,@"晚舟手记.pdf",@"PDF · 1.2 MB")]
            update:^(DockMessage *, BOOL final) { done = final; }];
        NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:6];
        while (!done && limit.timeIntervalSinceNow > 0)
            [NSRunLoop.currentRunLoop runUntilDate:[NSDate dateWithTimeIntervalSinceNow:.05]];
        [stream cancel];
        if (!done) return NO;
    }
    BOOL blade = pair == 4 || pair == 5;
    NSRect frame = blade ? perch::bladeFrame(NSMakeRect(0,0,1440,1000),PerchRight)
                         : NSMakeRect(0,0,perch::expandedWidth,perch::expandedHeight);
    BOOL dual = images[@"expandedAvatarImage"] != nil;
    if (!blade && dual) frame.size.height += perch::restInset;
    frame.origin = NSZeroPoint;
    CGFloat column = NSWidth(frame)+32, height = NSHeight(frame)+(blade ? 28 : 32);
    NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:2*(2*column+1) pixelsHigh:2*height bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
    CGContextRef c = NSGraphicsContext.currentContext.CGContext;
    CGContextScaleCTM(c, 2, 2);
    CGContextSetGrayFillColor(c, .65, 1);
    CGContextFillRect(c, CGRectMake(0,0,2*column+1,height));
    for (int i : {0,1}) {
        BOOL white = pair == 1 && i, left = pair == 2;
        BOOL light = pair == 1 || (pair >= 2 && i);
        PerchView *view = [[PerchView alloc] initWithImages:images];
        NSWindow *window = [[NSWindow alloc] initWithContentRect:frame styleMask:NSWindowStyleMaskBorderless
            backing:NSBackingStoreBuffered defer:NO];
        window.releasedWhenClosed = NO;
        window.contentView = view;
        view.frame = frame;
        view.motionPaused = YES;
        view.materialMode = light ? PerchLight : PerchDark;
        view.dockSide = left ? PerchLeft : PerchRight;
        DockMockChatService *service = sample ?: [DockMockChatService new];
        view.chat = [[DockChatView alloc] initWithServices:fixtureServices(service)];
        view.chat.blade = blade;
        view.expansion = 1;
        [view layoutSubtreeIfNeeded];
        if (pair == 7) {
            [view.chat attach:@[tag(DockImage,@"河灯.png",@"PNG · 860 KB"),
                                tag(DockLink,@"example.org",@"网页链接"),
                                tag(DockText,@"风停了，水面只剩一盏灯",@"文本 · 10 字")]];
            [view showExpression:DockExpressionHappy];
        }
        if (pair == 6) {
            DockMockProactiveService *source = [[DockMockProactiveService alloc] initWithChat:service];
            source.deliver = ^(DockWhisperItem *item) { [view.chat receiveOpening:item.opening]; };
            [source preview];
            [view showExpression:DockExpressionHappy];
        }
        if ((pair == 0 && i) || (pair == 1 && !i) || left || pair == 3 || pair == 4) {
            NSButton *b = findButton(view.chat, @"查看记忆");
            if (!b) return NO;
            [b sendAction:b.action to:b.target];
        }
        if (blade) {
            NSButton *b = findButton(view.chat,pair == 4 ? @"切换会话" : @"记忆星匣");
            if (!b) return NO;
            [b sendAction:b.action to:b.target];
        }
        [view layoutSubtreeIfNeeded];
        CGContextSaveGState(c);
        CGContextTranslateCTM(c, (column+1)*i, 0);
        CGContextClipToRect(c, CGRectMake(0,0,column,height));
        if (white) {
            CGContextSetGrayFillColor(c, 1, 1);
            CGContextFillRect(c, CGRectMake(0,0,column,height));
        } else backdrop(c, light, NO);
        CGContextTranslateCTM(c, left ? 0 : 32, blade ? 14 : 16);
        CGContextSaveGState(c);
        CGPathRef shape = perch::liquid(frame.size, 0, 1, true, view.dockSide, view.dualPose);
        CGContextAddPath(c,shape);
        CGPathRelease(shape);
        CGContextClip(c);
        if (!white) backdrop(c, light, YES);
        CGContextRestoreGState(c);
        [view.subviews[1].layer renderInContext:c];
        NSBitmapImageRep *chat = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
            pixelsWide:NSWidth(view.chat.bounds)*2 pixelsHigh:NSHeight(view.chat.bounds)*2
            bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
            colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
        chat.size = view.chat.bounds.size;
        [view.chat cacheDisplayInRect:view.chat.bounds toBitmapImageRep:chat];
        [chat drawInRect:view.chat.frame fromRect:NSZeroRect operation:NSCompositingOperationSourceOver fraction:1 respectFlipped:NO hints:nil];
        CGContextRestoreGState(c);
        [window close];
    }
    [NSGraphicsContext restoreGraphicsState];
    NSString *name = @[@"dark.png", @"light.png", @"left.png", @"whisper.png", @"blade.png", @"memories.png", @"continuation.png", @"attachments.png"][pair];
    return [[bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
        writeToFile:[dir stringByAppendingPathComponent:name] atomically:YES];
}

// Same corner as the whisper and blade previews, with extra sampling for
// the two small contact shadows. The two rows show the settled hover states.
static BOOL contacts(NSString *dir, NSDictionary *images) {
    const int width = 252, height = 185, scale = 4;
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:(width*2+1)*scale pixelsHigh:(height*2+1)*scale bitsPerSample:8 samplesPerPixel:4
        hasAlpha:YES isPlanar:NO colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
    CGContextRef c = NSGraphicsContext.currentContext.CGContext;
    CGContextScaleCTM(c,scale,scale);
    CGContextSetGrayFillColor(c,.62,1);
    CGContextFillRect(c,CGRectMake(0,0,2*width+1,2*height+1));
    for (int col : {0,1}) {
        PerchView *view = [[PerchView alloc] initWithImages:images];
        view.frame = NSMakeRect(0,0,perch::expandedWidth,perch::expandedHeight+perch::restInset);
        view.motionPaused = YES;
        view.materialMode = col ? PerchLight : PerchDark;
        view.expansion = 1;
        for (int row : {0,1}) {
            view.hoveringRest = row;
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,col*(width+1),(1-row)*(height+1));
            CGContextClipToRect(c,CGRectMake(0,0,width,height));
            backdrop(c,col,NO);
            NSString *caption = [NSString stringWithFormat:@"%@   /   %@",col ? @"浅色柔雾" : @"深色星雾",
                                 row ? @"悬停" : @"趴沿"];
            [caption drawAtPoint:NSMakePoint(15,height-26) withAttributes:@{
                NSFontAttributeName: [NSFont systemFontOfSize:11 weight:NSFontWeightMedium],
                NSForegroundColorAttributeName: col ? [NSColor colorWithWhite:.15 alpha:.9] : NSColor.whiteColor
            }];
            CGContextTranslateCTM(c,-28,height-29-NSHeight(view.frame));
            CGContextSaveGState(c);
            CGPathRef path = perch::liquid(view.frame.size,0,1,true,PerchRight,true);
            CGContextAddPath(c,path);
            CGPathRelease(path);
            CGContextClip(c);
            backdrop(c,col,YES);
            CGContextRestoreGState(c);
            [view.subviews[1].layer renderInContext:c];
            CGContextRestoreGState(c);
        }
    }
    [NSGraphicsContext restoreGraphicsState];
    return [[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}]
        writeToFile:[dir stringByAppendingPathComponent:@"contacts.png"] atomically:YES];
}

static BOOL sheet(NSString *path, int width, int height, void (^paint)(CGContextRef)) {
    NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
        pixelsWide:2*width pixelsHigh:2*height bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
        colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
    [NSGraphicsContext saveGraphicsState];
    NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:rep];
    CGContextRef c = NSGraphicsContext.currentContext.CGContext;
    CGContextScaleCTM(c,2,2);
    CGContextSetGrayFillColor(c,.72,1);
    CGContextFillRect(c,CGRectMake(0,0,width,height));
    paint(c);
    [NSGraphicsContext restoreGraphicsState];
    return [[rep representationUsingType:NSBitmapImageFileTypePNG properties:@{}] writeToFile:path atomically:YES];
}

static BOOL feedSheets(NSString *dir, NSDictionary *images) {
    PerchView *v = [[PerchView alloc] initWithImages:images];
    v.feeding = YES;
    [v displayExtension:perch::pocket];
    if (!sheet([dir stringByAppendingPathComponent:@"drag-feed.png"],803,300,^(CGContextRef c) {
        for (int i : {0,1,2,3}) {
            BOOL light = i >= 2;
            v.materialMode = light ? PerchLight : PerchDark;
            v.dockSide = i%2 ? PerchRight : PerchLeft;
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,201*i,0);
            CGContextClipToRect(c,CGRectMake(0,0,200,300));
            backdrop(c,light,NO);
            CGContextTranslateCTM(c,i%2 ? 68 : 0,20);
            CGContextSaveGState(c);
            CGPathRef path = perch::contour(perch::pocket,true,v.dockSide);
            CGContextAddPath(c,path);
            CGPathRelease(path);
            CGContextClip(c);
            backdrop(c,light,YES);
            CGContextRestoreGState(c);
            [v.subviews[1].layer renderInContext:c];
            CGContextRestoreGState(c);
        }
    })) return NO;
    v.feeding = NO;
    v.motionPaused = YES;
    v.frame = NSMakeRect(0,0,448,586);
    v.expansion = 1;
    return sheet([dir stringByAppendingPathComponent:@"mood-aura.png"],1104,599,^(CGContextRef c) {
        for (int row : {0,1,2}) for (int i : {0,1,2,3,4}) {
            BOOL light = row != 0;
            v.materialMode = light ? PerchLight : PerchDark;
            [v showExpression:(DockExpressionState)i];
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,221*i,200*(2-row));
            CGContextClipToRect(c,CGRectMake(0,0,220,199));
            if (row == 2) {
                CGContextSetGrayFillColor(c,1,1);
                CGContextFillRect(c,CGRectMake(0,0,220,199));
            } else backdrop(c,light,NO);
            NSString *name = DockExpressionName((DockExpressionState)i);
            NSDictionary *attrs = @{NSForegroundColorAttributeName:light ? NSColor.blackColor : NSColor.whiteColor,
                NSFontAttributeName:[NSFont systemFontOfSize:13 weight:NSFontWeightMedium]};
            [name drawAtPoint:{110-[name sizeWithAttributes:attrs].width/2,168} withAttributes:attrs];
            CGContextClipToRect(c,CGRectMake(0,0,220,160));
            CGContextTranslateCTM(c,110-perch::restCenter,155-586);
            CGContextSaveGState(c);
            CGPathRef path = perch::liquid(v.bounds.size,0,1,true,PerchRight,v.dualPose);
            CGContextAddPath(c,path);
            CGPathRelease(path);
            CGContextClip(c);
            if (row != 2) backdrop(c,light,YES);
            CGContextRestoreGState(c);
            [v.subviews[1].layer renderInContext:c];
            CGContextRestoreGState(c);
        }
    });
}

static BOOL hudSheet(NSString *dir, NSDictionary *images) {
    return sheet([dir stringByAppendingPathComponent:@"state1-hud-fix.png"],602,641,^(CGContextRef c) {
        for (int col=0;col<3;++col) for (int row=0;row<2;++row) {
            BOOL light = col>0;
            PerchView *v = [[PerchView alloc] initWithImages:images];
            v.chat = [[DockChatView alloc] initWithServices:fixtureServices(scaleArchive(NO))];
            pinThree(v.chat);
            v.motionPaused = NO;
            v.materialMode = light ? PerchLight : PerchDark;
            v.dockSide = row ? PerchLeft : PerchRight;
            [v displayExtension:perch::lift];
            v.soundName = @"静夜细雨";
            v.hoveringPerch = YES;
            [v focusRemaining:1070 total:1500 hover:YES];
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,col*201,row*321);
            CGRect cell = CGRectMake(0,0,200,320);
            CGContextClipToRect(c,cell);
            if (col==2) {
                CGContextSetGrayFillColor(c,1,1);
                CGContextFillRect(c,cell);
            } else backdrop(c,light,NO);
            NSString *caption = [NSString stringWithFormat:@"%@   /   %@",@[@"深空",@"浅雾",@"纯白"][col],
                                  row ? @"左侧停靠" : @"右侧停靠"];
            [caption drawAtPoint:{16,287} withAttributes:@{
                NSFontAttributeName:[NSFont systemFontOfSize:12 weight:NSFontWeightMedium],
                NSForegroundColorAttributeName:light ? NSColor.darkGrayColor : NSColor.whiteColor}];
            CGContextTranslateCTM(c,row ? 0 : 200-perch::width,13);
            [v.subviews[1].layer renderInContext:c];
            CGContextRestoreGState(c);
        }
    });
}

enum SheetKind { Markdown, Slash, Stars, Sound, Notes, Scale, Organic };

static BOOL chatSheet(NSString *dir, NSDictionary *images, SheetKind kind) {
    BOOL markdown = kind==Markdown, organic = kind==Organic, atlas = kind==Scale || organic;
    NSString *file = @[@"markdown-code.png",@"slash-ephemeral.png",@"constellation.png",
        @"soundscape-focus.png",@"notes-voice-slash.png",@"constellation-scale.png",@"constellation-organic.png"][kind];
    int columns = (kind==Stars || atlas) ? 3 : 2;
    int rows = organic ? 3 : kind==Stars ? 1 : 2;
    int height = organic ? 1100 : kind==Scale ? 1024 : kind==Stars ? 1000 : 716;
    int width = kind==Sound ? 688 : 496;
    __block BOOL ok = YES;
    NSPasteboard *board = [NSPasteboard pasteboardWithUniqueName];
    BOOL written = sheet([dir stringByAppendingPathComponent:file],kind==Sound ? width : (width+1)*columns-1,
                         (height+1)*rows-1,^(CGContextRef c) {
        for (int row=0;row<rows;++row) for (int col=0;col<(kind==Sound ? 1 : columns);++col) {
            BOOL light = kind==Stars ? col>0 : row, white = organic ? row==2 : kind==Stars && col==2;
            BOOL blade = (markdown && col) || kind==Stars || atlas;
            PerchView *view = [[PerchView alloc] initWithImages:images];
            NSRect frame = NSMakeRect(0,0,blade ? 484 : 448,blade ? height-28 : 552+(view.dualPose ? perch::restInset : 0));
            NSWindow *window = [[NSWindow alloc] initWithContentRect:frame styleMask:NSWindowStyleMaskBorderless
                backing:NSBackingStoreBuffered defer:NO];
            window.releasedWhenClosed = NO;
            window.contentView = view;
            view.frame = frame;
            view.motionPaused = YES;
            view.materialMode = light ? PerchLight : PerchDark;
            view.dockSide = row ? PerchLeft : PerchRight;
            DockMockChatService *service = atlas && !(organic && !col) ? scaleArchive(col==0) : [DockMockChatService new];
            if (markdown) {
                [service createConversation];
                [service appendOpening:[[DockMessage alloc] initWithText:DockCodeDemo() fromUser:NO memory:nil]];
            }
            DockChatView *chat = [[DockChatView alloc] initWithServices:fixtureServices(service)];
            view.chat = chat;
            chat.blade = blade;
            view.expansion = 1;
            [view layoutSubtreeIfNeeded];
            if (kind==Stars || atlas) {
                NSButton *b = findButton(chat,@"记忆星匣");
                [b sendAction:b.action to:b.target];
                NSSegmentedControl *mode = [chat valueForKey:@"mode"];
                NSTextField *search = [chat valueForKey:@"search"];
                search.stringValue = atlas ? @"" : col==2 ? @"薄荷" : col==1 ? @"听雨" : @"";
                mode.selectedSegment = 1;
                [mode sendAction:mode.action to:mode.target];
                DockConstellation *sky = [chat valueForKey:@"sky"];
                if (atlas) {
                    if (col==2) {
                        NSButton *chip = findButton(sky,@"旅行手帐");
                        [chip sendAction:chip.action to:chip.target];
                        sky = [chat valueForKey:@"sky"];
                    }
                    if (sky.targets.count!=(col==0 ? (organic ? 9 : 0) : col==1 ? 36 : 12)) ok = NO;
                    if (col && (!organic || col==2)) [sky highlight:5];
                } else {
                    [sky highlight:col==2 ? 8 : col==1 ? 5 : 0];
                    if (!sky.matches.count) ok = NO;
                }
            } else if (kind==Sound) {
                chat.focusSeconds = 1070;
                view.soundName = @"静夜细雨";
                [view showExpression:DockExpressionNeutral];
            } else if (kind==Notes) {
                NSView *stack = [chat valueForKey:@"stack"];
                for (int n : {1,3}) {
                    [stack.subviews[n] mouseEntered:[NSEvent new]];
                    NSButton *pin = findButton(stack.subviews[n],@"钉为便签");
                    [pin sendAction:pin.action to:pin.target];
                    [stack.subviews[n] mouseExited:[NSEvent new]];
                }
                if (chat.noteCount!=2) ok = NO;
                if (col) {
                    [chat toggleVoice:nil];
                    NSTextField *echo = [chat valueForKey:@"transcript"];
                    echo.stringValue = @"今晚的雨很轻，我们继续写晚舟的故事吧。";
                    [view showExpression:DockExpressionListening];
                    [[stack.subviews[3] valueForKey:@"actions"] setHidden:NO];
                } else {
                    [chat.editor insertText:@"/" replacementRange:NSMakeRange(0,0)];
                    for (int i=0;i<4;++i) [chat handleCommandKey:125];
                }
            } else if (markdown) {
                chat.pasteboard = board;
                [chat layoutSubtreeIfNeeded];
                NSButton *b = findButton(chat,@"复制代码");
                if (!b) ok = NO;
                [b sendAction:b.action to:b.target];
            } else if (col) {
                NSButton *b = findButton(chat,@"切换临时轻语");
                [b sendAction:b.action to:b.target];
                if (!chat.ephemeral) ok = NO;
                [chat receiveOpening:[[DockMessage alloc] initWithText:@"嗯，我在听。我们可以从这句话慢慢聊起。" fromUser:NO memory:nil]];
            } else {
                [chat.editor insertText:@"/" replacementRange:NSMakeRange(0,0)];
                if (![chat handleCommandKey:125]) ok = NO;
            }
            [view layoutSubtreeIfNeeded];
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,(width+1)*col,(height+1)*(rows-row-1));
            CGRect cell = CGRectMake(0,0,width,height);
            CGContextClipToRect(c,cell);
            if (white) {
                CGContextSetGrayFillColor(c,1,1);
                CGContextFillRect(c,cell);
            } else backdrop(c,light,NO);
            if (kind==Sound) {
                PerchView *perchView = [[PerchView alloc] initWithImages:images];
                perchView.dockSide = view.dockSide;
                perchView.materialMode = view.materialMode;
                perchView.motionPaused = YES;
                [perchView displayExtension:perch::lift];
                perchView.soundName = view.soundName;
                perchView.hoveringPerch = YES;
                [perchView focusRemaining:1070 total:1500 hover:YES];
                CGContextSaveGState(c);
                CGContextTranslateCTM(c,light ? width-188 : 56,(height-260)/2);
                [perchView.subviews[1].layer renderInContext:c];
                CGContextRestoreGState(c);
            }
            CGContextTranslateCTM(c,light ? 0 : width-NSWidth(frame),(height-NSHeight(frame))/2);
            CGContextSaveGState(c);
            CGPathRef shape = perch::liquid(frame.size,0,1,true,view.dockSide,view.dualPose);
            CGContextAddPath(c,shape);
            CGPathRelease(shape);
            CGContextClip(c);
            if (!white) backdrop(c,light,YES);
            CGContextRestoreGState(c);
            [view.subviews[1].layer renderInContext:c];
            NSBitmapImageRep *rep = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
                pixelsWide:NSWidth(chat.bounds)*2 pixelsHigh:NSHeight(chat.bounds)*2
                bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
                colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
            rep.size = chat.bounds.size;
            [chat cacheDisplayInRect:chat.bounds toBitmapImageRep:rep];
            [rep drawInRect:chat.frame fromRect:NSZeroRect operation:NSCompositingOperationSourceOver fraction:1 respectFlipped:NO hints:nil];
            CGContextRestoreGState(c);
            [window close];
        }
    });
    [board releaseGlobally];
    return written && ok;
}

static BOOL focusSheet(NSString *dir, NSDictionary *images) {
    return sheet([dir stringByAppendingPathComponent:@"focus-arc.png"],802,842,^(CGContextRef c) {
        for (int row : {0,1,2}) for (int col : {0,1,2}) {
            BOOL light = row > 0, white = row == 2;
            PerchDockSide side = row == 1 ? PerchLeft : PerchRight;
            PerchView *v = [[PerchView alloc] initWithImages:images];
            v.dockSide = side;
            v.materialMode = light ? PerchLight : PerchDark;
            v.motionPaused = YES;
            CGFloat amount = col == 1 ? perch::lift : col == 2 ? perch::lift*.63 : 0;
            [v displayExtension:amount];
            if (col < 2) [v focusRemaining:1070 total:1500 hover:col == 1];
            else {
                [v celebrateFocus];
                [v.subviews[1].layer insertSublayer:[v focusFlare] above:[v valueForKey:@"arc"]];
            }
            CGFloat w = col == 2 ? 440 : 180;
            NSRect panel = NSMakeRect(side == PerchLeft ? 0 : w-perch::width,10,perch::width,260);
            NSRect safe = NSMakeRect(0,0,w,280);
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,181*col,281*(2-row));
            CGContextClipToRect(c,safe);
            if (white) {
                CGContextSetGrayFillColor(c,1,1);
                CGContextFillRect(c,safe);
            } else backdrop(c,light,NO);
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,NSMinX(panel),10);
            CGContextSaveGState(c);
            CGPathRef path = perch::contour(amount,true,side);
            CGContextAddPath(c,path);
            CGPathRelease(path);
            CGContextClip(c);
            if (!white) backdrop(c,light,YES);
            CGContextRestoreGState(c);
            [v.subviews[1].layer renderInContext:c];
            CGContextRestoreGState(c);
            if (col==2) {
                DockWhisperPanel *pill = [DockWhisperPanel new];
                pill.mode = v.materialMode;
                pill.text = @"25 分钟专注完成，要不要起身喝口水？";
                NSRect rect = [DockWhisperPanel frameForText:pill.text safe:safe perch:panel side:side];
                [pill setFrame:rect display:NO];
                CGContextTranslateCTM(c,NSMinX(rect),NSMinY(rect));
                [pill drawPill];
                [pill close];
            }
            CGContextRestoreGState(c);
        }
    });
}

static BOOL proactive(NSString *dir, NSDictionary *images) {
    return sheet([dir stringByAppendingPathComponent:@"proactive.png"],881,782,^(CGContextRef c) {
        for (int row : {0,1,2}) for (int col : {0,1}) {
            BOOL light = row > 0, white = row == 2;
            PerchDockSide side = col ? PerchLeft : PerchRight;
            PerchView *v = [[PerchView alloc] initWithImages:images];
            v.dockSide = side;
            v.materialMode = light ? PerchLight : PerchDark;
            v.motionPaused = NO;
            v.whispering = YES;
            CGFloat amount = perch::lift*.63;
            [v displayExtension:amount];
            NSRect panel = NSMakeRect(col ? 0 : 440-perch::width,0,perch::width,260);
            NSRect safe = NSMakeRect(0,0,440,260);
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,441*(1-col),261*(2-row));
            CGContextClipToRect(c,safe);
            if (white) {
                CGContextSetGrayFillColor(c,1,1);
                CGContextFillRect(c,safe);
            } else backdrop(c,light,NO);
            CGContextSaveGState(c);
            CGContextTranslateCTM(c,NSMinX(panel),0);
            CGContextSaveGState(c);
            CGPathRef path = perch::contour(amount,true,side);
            CGContextAddPath(c,path);
            CGPathRelease(path);
            CGContextClip(c);
            if (!white) backdrop(c,light,YES);
            CGContextRestoreGState(c);
            [v.subviews[1].layer renderInContext:c];
            CGContextRestoreGState(c);

            DockWhisperPanel *pill = [DockWhisperPanel new];
            pill.mode = v.materialMode;
            pill.hovered = col;
            pill.text = row == 1 ? @"要不要一起歇一会儿，听听窗外的声音？" : @"刚才想到「晚舟」的新段落了。";
            NSRect rect = [DockWhisperPanel frameForText:pill.text safe:safe perch:panel side:side];
            [pill setFrame:rect display:NO];
            CGContextTranslateCTM(c,NSMinX(rect),NSMinY(rect));
            [pill drawPill];
            [pill close];
            CGContextRestoreGState(c);
        }
    });
}

static BOOL expressions(NSString *dir, NSDictionary *images, BOOL auditMode = NO) {
    NSMutableDictionary *options = [images mutableCopy];
    if (!images[@"expressionDir"]) {
        NSString *slots = [dir stringByAppendingPathComponent:@"synthetic"];
        if (![NSFileManager.defaultManager createDirectoryAtPath:slots withIntermediateDirectories:YES
            attributes:nil error:nil]) return NO;
        for (NSInteger i = 0; i <= DockExpressionBlink; ++i) {
            NSString *name = [NSString stringWithFormat:@"rest-%@.png",DockExpressionName((DockExpressionState)i)];
            if (!fixture([slots stringByAppendingPathComponent:name],YES,(DockExpressionState)i,YES)) return NO;
        }
        options[@"expressionDir"] = slots;
        options[@"expandedAvatarImage"] = [slots stringByAppendingPathComponent:@"rest-neutral.png"];
        [options removeObjectForKey:@"expandedAvatarBackImage"];
    }
    PerchView *v = [[PerchView alloc] initWithImages:options];
    v.motionPaused = YES;
    BOOL real = images[@"expressionDir"] != nil;
    NSString *file = auditMode ? @"expressions-real.png" : @"expressions.png";
    return sheet([dir stringByAppendingPathComponent:file],965,real ? 395 : 197,^(CGContextRef c) {
        for (int row = 0; row <= (real ? 1 : 0); ++row) {
            BOOL rest = row == 0;
            v.frame = rest ? NSMakeRect(0,0,448,586) : NSMakeRect(0,0,132,260);
            v.expansion = rest ? 1 : 0;
            [v displayExtension:0];
            for (NSInteger i = 0; i <= DockExpressionBlink; ++i) {
                DockExpressionState state = (DockExpressionState)i;
                [v showExpression:state];
                CGContextSaveGState(c);
                CGContextTranslateCTM(c,161*i,198*row);
                CGContextClipToRect(c,CGRectMake(0,0,160,197));
                backdrop(c,NO,NO);
                NSString *name = DockExpressionName(state);
                if (real && ![v hasSlot:state resting:rest]) name = [name stringByAppendingString:@" · base"];
                NSDictionary *attrs = @{NSForegroundColorAttributeName:NSColor.whiteColor,
                    NSFontAttributeName:[NSFont monospacedSystemFontOfSize:13 weight:NSFontWeightMedium]};
                [name drawAtPoint:{80-[name sizeWithAttributes:attrs].width/2,164} withAttributes:attrs];
                CGContextClipToRect(c,CGRectMake(0,0,160,155));
                CGContextTranslateCTM(c,rest ? 80-perch::restCenter : 10,rest ? 147-586 : -78);
                CGContextSaveGState(c);
                CGPathRef path = rest ? perch::liquid(v.bounds.size,0,1,true,PerchRight,YES)
                                      : perch::contour(0,true,PerchRight);
                CGContextAddPath(c,path);
                CGPathRelease(path);
                CGContextClip(c);
                backdrop(c,NO,YES);
                CGContextRestoreGState(c);
                [v.subviews[1].layer renderInContext:c];
                CGContextRestoreGState(c);
            }
        }
    });
}

static int audit(NSString *dir, NSString *art) {
    NSString *peek = [art stringByAppendingPathComponent:@"qiguang-perch-peek.png"];
    NSString *rest = [art stringByAppendingPathComponent:@"qiguang-dock-rest.png"];
    NSDictionary *images = @{@"avatarImage":peek,@"expandedAvatarImage":rest,@"expressionDir":dir};
    if (![[PerchAvatarLayer alloc] initWithPNG:peek] || ![[PerchAvatarLayer alloc] initWithPNG:rest]) {
        fprintf(stderr,"FAIL need qiguang-perch-peek.png and qiguang-dock-rest.png in art directory\n");
        return 1;
    }
    PerchView *v = [[PerchView alloc] initWithImages:images];
    BOOL valid = YES;
    NSUInteger found = 0;
    for (NSString *pose in @[@"perch",@"rest"]) {
        BOOL resting = [pose isEqual:@"rest"];
        for (NSInteger i=0;i<=DockExpressionBlink;++i) @autoreleasepool {
            DockExpressionState state = (DockExpressionState)i;
            NSString *name = [NSString stringWithFormat:@"%@-%@.png",pose,DockExpressionName(state)];
            NSString *file = [dir stringByAppendingPathComponent:name];
            if (![NSFileManager.defaultManager fileExistsAtPath:file]) {
                fprintf(stderr,"BASE %s missing, using pose\n",name.UTF8String);
                continue;
            }
            ++found;
            if (!auditExpression(resting ? rest : peek,file,!resting)) valid = NO;
            if (![v hasSlot:state resting:resting]) {
                fprintf(stderr,"FAIL %s rejected by runtime registration\n",name.UTF8String);
                valid = NO;
            }
        }
    }
    fprintf(stderr,"Loaded %lu of %lu supplied slots\n",(unsigned long)v.slotCount,(unsigned long)found);
    if (!found || !valid || !v.dualPose) return 1;
    return expressions(dir,images,YES) ? 0 : 1;
}

int main() {
    @autoreleasepool {
        [NSApplication.sharedApplication setActivationPolicy:NSApplicationActivationPolicyAccessory];
        NSArray *args = NSProcessInfo.processInfo.arguments;
        if (args.count==4 && [args[1] isEqual:@"--audit-expressions"]) return audit(args[2],args[3]);
        BOOL white = [args.lastObject isEqual:@"--white"];
        if (white) args = [args subarrayWithRange:NSMakeRange(0, args.count - 1)];
        NSMutableDictionary *images = [NSMutableDictionary dictionary];
        while (args.count >= 4 && ([args[args.count-2] hasPrefix:@"-expandedAvatar"] ||
               [args[args.count-2] isEqual:@"-expressionDir"])) {
            images[[args[args.count-2] substringFromIndex:1]] = args.lastObject;
            args = [args subarrayWithRange:NSMakeRange(0,args.count-2)];
        }
        if (args.count < 2 || args.count > 4) return 2;
        NSString *front = args.count > 2 ? args[2] : nil;
        NSString *back = args.count > 3 ? args[3] : nil;
        if (!front) {
            NSString *dir = [args[1] stringByDeletingLastPathComponent];
            front = [dir stringByAppendingPathComponent:@"front.png"];
            back = [dir stringByAppendingPathComponent:@"back.png"];
            if (!fixture(front, YES) || !fixture(back, NO)) return 1;
        }
        images[@"avatarImage"] = front;
        images[@"avatarBackImage"] = back;
        for (NSString *key in images)
            if (![key isEqual:@"expressionDir"] && ![[PerchAvatarLayer alloc] initWithPNG:images[key]]) return 1;
        NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithBitmapDataPlanes:nil
            pixelsWide:1566 pixelsHigh:648 bitsPerSample:8 samplesPerPixel:4 hasAlpha:YES isPlanar:NO
            colorSpaceName:NSDeviceRGBColorSpace bytesPerRow:0 bitsPerPixel:32];
        NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
        CGContextRef c = NSGraphicsContext.currentContext.CGContext;
        CGContextScaleCTM(c, 2, 2);
        CGContextSetGrayFillColor(c, white ? .88 : .45, 1);
        CGContextFillRect(c, CGRectMake(0, 0, 783, 324));
        for (int i = 0; i < 4; ++i) {
            if (!drawColumn(c, i, images, white)) {
                fprintf(stderr, "Cannot load preview input.\n");
                return 1;
            }
        }
        if (images[@"expandedAvatarImage"] && !contacts([args[1] stringByDeletingLastPathComponent],images)) return 1;
        NSString *dir = [args[1] stringByDeletingLastPathComponent];
        if (!hudSheet(dir,images) || !chatSheet(dir,images,Scale) || !chatSheet(dir,images,Organic)) return 1;
        for (SheetKind kind : {Markdown,Slash,Stars,Sound,Notes}) if (!chatSheet(dir,images,kind)) return 1;
        if (!focusSheet(dir,images) || !feedSheets(dir,images) || !proactive(dir,images) || !expressions(dir,images)) return 1;
        for (int pair : {0,1,2,3,4,5,6,7}) {
            if (!comparison([args[1] stringByDeletingLastPathComponent], images, pair)) return 1;
        }
        NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
        return [png writeToFile:args[1] atomically:YES] ? 0 : 1;
    }
}
