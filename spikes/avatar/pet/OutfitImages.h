#import <AppKit/AppKit.h>

NSString *outfitImageDigest(NSData *bytes);

NSDictionary *expressionDescriptor(NSString *outfit);
NSString *expressionImagePath(NSString *outfit, NSString *code);

// Background preparation from the launcher's verified loopback resources.
NSImage *readOutfitImage(NSString *path, NSString *digest);
NSDictionary *readNaturalIdleImages(void);
NSDictionary *readOutfitMotion(NSString *outfit, NSDictionary *motion, NSImage *neutral, NSOperation *operation);
