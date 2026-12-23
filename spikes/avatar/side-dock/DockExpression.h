#import <Foundation/Foundation.h>

typedef NS_ENUM(NSInteger, DockExpressionState) {
    DockExpressionNeutral, DockExpressionListening, DockExpressionThinking,
    DockExpressionHappy, DockExpressionCurious, DockExpressionBlink
};

static inline NSString *DockExpressionName(DockExpressionState state) {
    return @[@"neutral",@"listening",@"thinking",@"happy",@"curious",@"blink"][state];
}
