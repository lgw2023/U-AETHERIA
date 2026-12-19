#include <initializer_list>
#import <signal.h>
#import <fcntl.h>

// Fixed records only. No exception descriptions, paths, arguments or user data.
static int crashFD = -1;
static void crashSignal(int code) {
    const char line[] = "native fatal signal\n";
    if (crashFD >= 0) write(crashFD,line,sizeof(line)-1);
    _exit(128+code);
}
static void installCrashLog(NSString *root) {
    NSString *path = [root stringByAppendingPathComponent:@"native-crash.log"];
    crashFD = open(path.fileSystemRepresentation,O_NOFOLLOW|O_APPEND|O_CREAT|O_CLOEXEC|O_WRONLY|O_NONBLOCK,0600);
    for (int code : {SIGABRT,SIGBUS,SIGSEGV,SIGILL,SIGFPE}) signal(code,crashSignal);
}
