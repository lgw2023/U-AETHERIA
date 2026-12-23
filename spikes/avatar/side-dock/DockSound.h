#import <Foundation/Foundation.h>

@protocol DockAudioOutput <NSObject>
@property(nonatomic, readonly) BOOL running;
- (BOOL)play:(NSInteger)scene volume:(NSInteger)volume chime:(BOOL)chime;
- (void)fadeOut;
- (void)shutdown;
@end

@interface DockSound : NSObject <DockAudioOutput>
- (instancetype)initOffline;
- (BOOL)renderOffline;
@end
