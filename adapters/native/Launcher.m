// Finder entry. The renderer and Host inherit no provider configuration.
#import <Foundation/Foundation.h>
#include <unistd.h>
int main(int argc,char **argv) {
    @autoreleasepool {
        NSString *script=[NSBundle.mainBundle pathForResource:@"start" ofType:@"zsh"];
        if (!script) return 2;
        char *env[]={"PATH=/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin","LANG=en_US.UTF-8",NULL};
        char *args[]={"/bin/zsh","-f",(char *)script.fileSystemRepresentation,argc==2?argv[1]:"live",NULL};
        execve(args[0],args,env);
        return 3;
    }
}
