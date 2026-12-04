// Included inside the A28 staging build only, before normal bootstrap or provider startup.
#import <mach-o/dyld.h>
#import <mach-o/loader.h>
#import <uuid/uuid.h>
static int stageProbe(void) {
    NSArray *args=NSProcessInfo.processInfo.arguments;
    BOOL offline=[args containsObject:@"--closure-offline"];
    NSURL *resources=NSBundle.mainBundle.resourceURL;
    NSDictionary *cfg=readJSON([NSData dataWithContentsOfURL:[resources URLByAppendingPathComponent:@"closure.json"]]);
    if (!cfg || !validSignature()) return 7;
    NSString *file=[cfg[@"receipts"] stringByAppendingPathComponent: [NSUUID.UUID.UUIDString stringByAppendingPathExtension:@"log"]];
    if (![NSFileManager.defaultManager createFileAtPath:file contents:nil attributes:@{NSFilePosixPermissions:@0600}]) return 8;
    NSFileHandle *log=[NSFileHandle fileHandleForWritingAtPath:file];
    const struct mach_header_64 *mh=(const void*)_dyld_get_image_header(0);
    const struct load_command *lc=(const void*)(mh+1);
    char uuid[37]={0};
    for(unsigned i=0;i<mh->ncmds;i++) {
        if(lc->cmd==LC_UUID) uuid_unparse(((const struct uuid_command*)lc)->uuid,uuid);
        lc=(const void*)((const char*)lc+lc->cmdsize);
    }
    NSString *line=[NSString stringWithFormat:@"staging=%@ pid=%d uuid=%s offline=%d\n",NSBundle.mainBundle.bundlePath,getpid(),uuid,offline];
    [log writeData:[line dataUsingEncoding:NSUTF8StringEncoding]];
    NSTask *helper=[NSTask new];
    helper.executableURL=[NSBundle.mainBundle.bundleURL URLByAppendingPathComponent:@"Contents/Helpers/ClosureBonjour"];
    helper.arguments=@[offline?@"offline":cfg[@"interface"]];
    helper.standardOutput=log; helper.standardError=log;
    NSError *error=nil;
    if(![helper launchAndReturnError:&error]) return 9;
    [helper waitUntilExit];
    [log closeFile];return helper.terminationStatus;
}
