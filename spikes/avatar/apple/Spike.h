#import <Foundation/Foundation.h>
#import <MetalKit/MetalKit.h>
#import <TargetConditionals.h>

extern NSURL *baseURL;
extern NSDictionary *config;
extern NSData *loadAsset(NSString *path);
extern id post(NSString *path, NSDictionary *body);
extern void evidence(NSDictionary *body);
extern double nowMs(void);

@interface MetalAvatar : NSObject <MTKViewDelegate>
- (instancetype)initWithView:(MTKView *)view;
- (void)sample;
- (void)setStill:(BOOL)flag;
- (void)visible:(BOOL)visible;
@end
