#import "WorkshopPlayer.h"
#import "../apple/Spike.h"

@implementation WorkshopPlayer {
    NSImageView *_view;
    NSImage *_idle;
    NSDictionary *_options;
    NSMutableDictionary<NSString *, NSImage *> *_images;
    NSArray<NSImage *> *_expressions;
    NSArray<NSImage *> *_frames;
    NSArray<NSNumber *> *_durations;
    NSTimer *_timer;
    NSString *_selection;
    NSUInteger _index;
}

- (instancetype)initWithView:(NSImageView *)view options:(NSDictionary *)options {
    if ((self = [super init])) {
        _view = view;
        _idle = view.image;
        _options = options;
        _images = [NSMutableDictionary new];
        _selection = @"待机";
    }
    return self;
}

- (void)reset {
    [_timer invalidate];
    _timer = nil;
    _frames = nil;
    _durations = nil;
    _index = 0;
    _selection = @"待机";
    _view.image = _idle;
}

- (void)cancelMotion {
    if (_timer)
        [self reset];
}

- (void)showFrame {
    _view.image = _frames[_index];
    NSTimeInterval seconds = _durations[_index].doubleValue / 1000.;
    if (!seconds)
        return;
    __weak WorkshopPlayer *weak = self;
    _timer = [NSTimer timerWithTimeInterval:seconds repeats:NO block:^(NSTimer *timer) {
        WorkshopPlayer *player = weak;
        if (!player || player->_timer != timer)
            return;
        if (++player->_index == player->_frames.count)
            [player reset];
        else
            [player showFrame];
    }];
    [NSRunLoop.mainRunLoop addTimer:_timer forMode:NSRunLoopCommonModes];
}

- (NSImage *)frame:(NSString *)route mirror:(BOOL)mirror {
    NSString *key = mirror ? [@"mirror/" stringByAppendingString:route] : route;
    NSImage *image = _images[key];
    if (image)
        return image;
    if (mirror) {
        NSImage *source = [self frame:route mirror:NO];
        if (!source)
            return nil;
        image = [NSImage imageWithSize:source.size flipped:NO drawingHandler:^BOOL(NSRect rect) {
            NSAffineTransform *transform = [NSAffineTransform transform];
            [transform translateXBy:NSWidth(rect) yBy:0];
            [transform scaleXBy:-1 yBy:1];
            [transform concat];
            [source drawInRect:rect];
            return YES;
        }];
    } else {
        NSData *data = loadAsset(route);
        image = data ? [[NSImage alloc] initWithData:data] : nil;
    }
    if (image)
        _images[key] = image;
    return image;
}

- (NSArray<NSImage *> *)expressionImages {
    if (_expressions)
        return _expressions;
    NSImage *sheet = [self frame:@"workshop/expressions" mirror:NO];
    CGImageRef board = [sheet CGImageForProposedRect:NULL context:nil hints:nil];
    if (!board)
        return nil;
    // The pinned 4000px boards have eight 500px columns with captions above and below.
    size_t height = CGImageGetHeight(board);
    if (CGImageGetWidth(board) != 4000 || height <= 128)
        return nil;
    NSMutableArray *images = [NSMutableArray arrayWithCapacity:8];
    for (NSUInteger column = 0; column < 8; column++) {
        CGRect rect = CGRectMake(column * 500 + 30, 86, 440, height - 126);
        CGImageRef crop = CGImageCreateWithImageInRect(board, rect);
        if (!crop)
            return nil;
        [images addObject:[[NSImage alloc] initWithCGImage:crop size:rect.size]];
        CGImageRelease(crop);
    }
    _expressions = [images copy];
    return _expressions;
}

- (BOOL)select:(NSString *)command motionAllowed:(BOOL)allowed {
    if ([command isEqual:@"待机"]) {
        [self reset];
        return YES;
    }
    NSArray *names = _options[@"expressions"];
    NSUInteger column = [names indexOfObject:command];
    if (names.count && column != NSNotFound) {
        NSImage *image = [self expressionImages][column];
        if (!image)
            return NO;
        [self reset];
        _view.image = image;
        _selection = command;
        return YES;
    }
    for (NSDictionary *clip in _options[@"clips"]) {
        if (![clip[@"name"] isEqual:command])
            continue;
        NSArray *times = clip[@"ms"];
        if (!allowed && [times.firstObject integerValue] > 0)
            return NO;
        NSMutableArray *frames = [NSMutableArray array];
        for (NSString *route in clip[@"frames"]) {
            NSImage *image = [self frame:route mirror:[clip[@"mirror"] boolValue]];
            if (!image)
                return NO;
            [frames addObject:image];
        }
        [self reset];
        _selection = command;
        _frames = frames;
        _durations = times;
        [self showFrame];
        return YES;
    }
    return NO;
}

- (void)addMenusTo:(NSMenu *)menu target:(id)target action:(SEL)action motionAllowed:(BOOL)allowed {
    NSArray *clips = _options[@"clips"];
    NSArray *expressions = _options[@"expressions"];
    for (NSString *title in @[@"角色动作", @"角色表情"]) {
        BOOL motion = [title isEqual:@"角色动作"];
        NSArray *names = motion ? [clips valueForKey:@"name"] : expressions;
        if (!names.count)
            continue;
        NSMenuItem *parent = [menu addItemWithTitle:title action:nil keyEquivalent:@""];
        NSMenu *sub = [[NSMenu alloc] initWithTitle:title];
        sub.autoenablesItems = NO;
        parent.submenu = sub;
        for (NSString *name in [@[@"待机"] arrayByAddingObjectsFromArray:names]) {
            NSMenuItem *item = [sub addItemWithTitle:name action:action keyEquivalent:@""];
            item.target = target;
            item.representedObject = [@"workshop/" stringByAppendingString:name];
            item.enabled = !motion || allowed || [name isEqual:@"待机"] || [name isEqual:@"等待确认"];
            item.state = [_selection isEqual:name] ? NSControlStateValueOn : NSControlStateValueOff;
        }
    }
}

- (NSDictionary *)state {
    return @{@"selection": _selection, @"frame": @(_index), @"playing": @(_timer != nil)};
}
@end
