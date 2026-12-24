#pragma once
#import <Foundation/Foundation.h>

// UTF-16 offsets into the caller's immutable prefix. Only sealed spans are
// materialized for AVSpeech. A trailing period needs one unit of lookahead.
struct SpeechClause {
    NSUInteger consumed = 0, scanned = 0, readable = 0;
    bool closing = false;

    NSArray<NSString *> *take(NSString *prefix, BOOL final) {
        static NSCharacterSet *strong = [NSCharacterSet characterSetWithCharactersInString:@"。！？!?；;\n"];
        static NSCharacterSet *soft = [NSCharacterSet characterSetWithCharactersInString:@"，,：、"];
        static NSCharacterSet *quotes = [NSCharacterSet characterSetWithCharactersInString:@"”’」）】"];
        NSCharacterSet *space = NSCharacterSet.whitespaceAndNewlineCharacterSet;
        NSMutableArray *result = [NSMutableArray array];
        auto seal = [&] {
            NSRange range = NSMakeRange(consumed, scanned-consumed);
            NSString *text = [[prefix substringWithRange:range] stringByTrimmingCharactersInSet:space];
            if (text.length) [result addObject:text];
            consumed = scanned;
            readable = 0;
        };
        while (scanned < prefix.length) {
            unichar c = [prefix characterAtIndex:scanned];
            if (closing && [quotes characterIsMember:c]) {
                consumed = ++scanned;
                continue;
            }
            closing = false;
            if (c == '.' && scanned+1 == prefix.length && !final) break;
            if (CFStringIsSurrogateHighCharacter(c)) {
                if (scanned+1 == prefix.length && !final) break;
                if (scanned+1 < prefix.length && CFStringIsSurrogateLowCharacter([prefix characterAtIndex:scanned+1])) {
                    UTF32Char scalar = CFStringGetLongCharacterForSurrogatePair(c, [prefix characterAtIndex:scanned+1]);
                    if ([NSCharacterSet.alphanumericCharacterSet longCharacterIsMember:scalar]) ++readable;
                    scanned += 2;
                    continue;
                }
            }
            if ([NSCharacterSet.alphanumericCharacterSet characterIsMember:c]) ++readable;
            bool period = c == '.' && scanned+1 < prefix.length &&
                (!scanned || [prefix characterAtIndex:scanned-1] != '.') &&
                [space characterIsMember:[prefix characterAtIndex:scanned+1]];
            ++scanned;
            if (readable < 2 || !(period || [strong characterIsMember:c] ||
                                  (scanned-consumed >= 14 && [soft characterIsMember:c]))) continue;
            while (scanned < prefix.length && [quotes characterIsMember:[prefix characterAtIndex:scanned]])
                ++scanned;
            seal();
            closing = true;
        }
        if (final && scanned > consumed) seal();
        return result;
    }
};
