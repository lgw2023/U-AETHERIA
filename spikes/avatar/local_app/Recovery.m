#import <Foundation/Foundation.h>
#import <Security/Security.h>
#import <spawn.h>
#import <sys/wait.h>

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 3 || strcmp(argv[1], "--state") != 0) {
            fputs("Usage: AetheriaRecovery --state /path/to/stopped/profile\n", stderr);
            return 2;
        }
        NSBundle *bundle = NSBundle.mainBundle;
        SecStaticCodeRef code = NULL;
        if (SecStaticCodeCreateWithPath((__bridge CFURLRef)bundle.bundleURL, 0, &code) != errSecSuccess)
            return 3;
        OSStatus result = SecStaticCodeCheckValidity(code, kSecCSStrictValidate | kSecCSCheckNestedCode, NULL);
        CFRelease(code);
        if (result != errSecSuccess) {
            fputs("Recovery bundle signature failed validation\n", stderr);
            return 3;
        }
        NSString *resources = bundle.resourcePath;
        NSData *data = [NSData dataWithContentsOfFile:[resources stringByAppendingPathComponent:@"build.json"]];
        NSDictionary *build = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        NSString *python = build[@"dependencies"][@"python"][@"path"];
        NSString *entry = [resources stringByAppendingPathComponent:@"runtime/spikes/avatar/local_app/recovery_entry.py"];
        if (!python.length || !entry.length)
            return 3;
        char *const command[] = {(char *)python.fileSystemRepresentation, "-I", "-B",
            (char *)entry.fileSystemRepresentation, argv[1], argv[2], NULL};
        char *const environment[] = {"PATH=/usr/bin:/bin", "LANG=en_US.UTF-8", NULL};
        pid_t child;
        if (posix_spawn(&child, command[0], NULL, NULL, command, environment))
            return 4;
        int status;
        while (waitpid(child, &status, 0) < 0) {
            if (errno != EINTR) return 4;
        }
        return WIFEXITED(status) ? WEXITSTATUS(status) : 4;
    }
}
