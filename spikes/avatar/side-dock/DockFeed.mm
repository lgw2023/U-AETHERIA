#import "DockFeed.h"

NSArray<NSPasteboardType> *DockFeedTypes(void) {
    static NSArray *types = @[NSPasteboardTypeFileURL, NSPasteboardTypeURL, NSPasteboardTypePNG,
        NSPasteboardTypeTIFF, @"public.jpeg", @"public.heic", NSPasteboardTypeString];
    return types;
}

static DockAttachment *fileTag(NSURL *url) {
    if (!url.isFileURL || (url.host.length && ![url.host isEqual:@"localhost"])) return nil;
    NSDictionary *meta = [url resourceValuesForKeys:@[NSURLFileSizeKey,NSURLIsRegularFileKey] error:nil];
    if (![meta[NSURLIsRegularFileKey] boolValue]) return nil;
    NSString *ext = url.pathExtension.lowercaseString;
    DockAttachmentKind kind = DockFile;
    if ([@[@"jpg",@"jpeg",@"png",@"heic",@"heif",@"gif",@"webp",@"tiff",@"tif",@"bmp",@"svg",@"avif",@"raw"] containsObject:ext])
        kind = DockImage;
    else if ([@[@"swift",@"m",@"mm",@"h",@"hpp",@"c",@"cpp",@"cc",@"py",@"js",@"jsx",@"ts",@"tsx",@"go",@"rs",
                @"java",@"kt",@"rb",@"sh",@"css",@"html",@"json",@"sql",@"lua",@"php",@"cs",@"dart"] containsObject:ext])
        kind = DockCode;
    NSString *size = [NSByteCountFormatter stringFromByteCount:[meta[NSURLFileSizeKey] longLongValue]
        countStyle:NSByteCountFormatterCountStyleFile];
    NSString *detail = [NSString stringWithFormat:@"%@ · %@",ext.length ? ext.uppercaseString : @"文件",size];
    return [[DockAttachment alloc] initWithKind:kind name:url.lastPathComponent detail:detail preview:@"" thumbnail:nil];
}

static DockAttachment *readItem(NSPasteboardItem *item) {
    NSString *type = [item availableTypeFromArray:DockFeedTypes()];
    if (!type) return nil;
    if ([type isEqual:NSPasteboardTypeFileURL])
        return fileTag([NSURL URLWithString:[item stringForType:type] ?: @""]);
    // Image-only drags can be promised representations. Never request their bytes.
    BOOL explicitURL = [type isEqual:NSPasteboardTypeURL];
    if (!explicitURL && ![type isEqual:NSPasteboardTypeString])
        return [[DockAttachment alloc] initWithKind:DockImage name:@"图片" detail:@"图像 · 拖入" preview:@"" thumbnail:nil];
    NSString *value = [[item stringForType:type] stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    if (!value.length) return nil;
    NSURL *url = value.length <= 8192 && [value rangeOfCharacterFromSet:NSCharacterSet.whitespaceAndNewlineCharacterSet].location == NSNotFound
        ? [NSURL URLWithString:value] : nil;
    if (url.host.length && [@[@"https",@"http"] containsObject:url.scheme.lowercaseString]) {
        NSURLComponents *parts = [NSURLComponents componentsWithURL:url resolvingAgainstBaseURL:NO];
        parts.user = parts.password = parts.query = parts.fragment = nil;
        NSString *preview = parts.string;
        if (preview.length > 240) preview = url.host;
        return [[DockAttachment alloc] initWithKind:DockLink name:[url.host.lowercaseString stringByTrimmingCharactersInSet:[NSCharacterSet characterSetWithCharactersInString:@"."]] detail:@"网页链接"
            preview:preview thumbnail:nil];
    }
    if (explicitURL) return nil;
    NSUInteger end = 0, count = 0;
    while (end < value.length && count < 240) {
        NSUInteger next = NSMaxRange([value rangeOfComposedCharacterSequenceAtIndex:end]);
        if (next > 2048) break;
        end = next;
        ++count;
    }
    if (!count) return nil;
    NSString *preview = [[value substringToIndex:end] stringByReplacingOccurrencesOfString:@"[[:cntrl:]]+"
        withString:@" " options:NSRegularExpressionSearch range:NSMakeRange(0,end)];
    NSString *detail = [NSString stringWithFormat:@"文本 · %lu%@ 字",count,end < value.length ? @"+" : @""];
    return [[DockAttachment alloc] initWithKind:DockText name:preview detail:detail preview:preview thumbnail:nil];
}

NSArray<DockAttachment *> *DockReadFeed(NSPasteboard *board, NSUInteger limit) {
    if (!limit) return @[];
    NSMutableArray *result = [NSMutableArray array];
    for (NSPasteboardItem *item in board.pasteboardItems) {
        if (result.count >= MIN(limit,DockMaxAttachments)) break;
        DockAttachment *tag = readItem(item);
        if (tag) [result addObject:tag];
    }
    return [result copy];
}

// Fit the label ourselves so AppKit never places a truncation token beside a dot.
NSString *DockFitHost(NSString *host, NSFont *font, CGFloat width) {
    auto fits = [=](NSString *s) { return [s sizeWithAttributes:@{NSFontAttributeName:font}].width <= width; };
    if (fits(host)) return host;
    NSRange dot = [host rangeOfString:@"." options:NSBackwardsSearch];
    NSString *tail = dot.location != NSNotFound ? [host substringFromIndex:NSMaxRange(dot)] : @"";
    if (!fits([@"W…" stringByAppendingString:tail])) tail = @"";
    NSString *best = @"…";
    for (NSUInteger i=0; i<host.length;) {
        i = NSMaxRange([host rangeOfComposedCharacterSequenceAtIndex:i]);
        NSString *prefix = [host substringToIndex:i];
        if ([prefix hasSuffix:@"."]) continue;
        NSString *s = [NSString stringWithFormat:@"%@…%@",prefix,tail];
        if (!fits(s)) break;
        best = s;
    }
    return best;
}
