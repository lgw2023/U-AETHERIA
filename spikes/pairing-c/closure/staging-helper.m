#import <Foundation/Foundation.h>
#import <dns_sd.h>
#import <net/if.h>
#import <poll.h>
#import <sys/socket.h>
#import <arpa/inet.h>
#import <ifaddrs.h>
#import <mach-o/dyld.h>
#import <mach-o/loader.h>
#import <libproc.h>
#import <unistd.h>
#import <signal.h>
extern pid_t responsibility_get_pid_responsible_for_pid(pid_t);

static volatile sig_atomic_t stopped;
static int callback_received;
static DNSServiceErrorType registration_error;
static void stop(int sig) { stopped=1; }
static void registered(DNSServiceRef ref,DNSServiceFlags flags,DNSServiceErrorType error,
                       const char *name,const char *type,const char *domain,void *ctx) {
    printf("registration callback code=%d\n",error); fflush(stdout);
    callback_received=1; registration_error=error;
    if (error) stopped=1;
}
static void browsed(DNSServiceRef ref,DNSServiceFlags flags,uint32_t index,DNSServiceErrorType error,
                    const char *name,const char *type,const char *domain,void *ctx) {
    printf("browse callback code=%d interface=%u\n",error,index);fflush(stdout);
    if(error) stopped=1;
}
int main(int argc,const char **argv) {
    @autoreleasepool {
        if (argc!=2) return 2;
        printf("helper pid=%d parent=%d responsible=%d\n",getpid(),getppid(),responsibility_get_pid_responsible_for_pid(getpid()));
        char path[PROC_PIDPATHINFO_MAXSIZE]={0};
        if (!proc_pidpath(getppid(),path,sizeof(path))) return 2;
        printf("parent-path=%s\n",path);
        if (!strcmp(argv[1],"offline")) return 0;
        // Exactly one selected Wi-Fi interface; IPv4 RFC1918/link-local only.
        unsigned idx=if_nametoindex(argv[1]);
        if (!idx || strncmp(argv[1],"en",2)) return 2;
        struct ifaddrs *all;
        if (getifaddrs(&all)) return 2;
        struct sockaddr_in local={.sin_family=AF_INET};
        for(struct ifaddrs *p=all;p;p=p->ifa_next) {
            if (!p->ifa_addr || p->ifa_addr->sa_family!=AF_INET || strcmp(p->ifa_name,argv[1])) continue;
            uint32_t ip=ntohl(((struct sockaddr_in*)p->ifa_addr)->sin_addr.s_addr);
            if ((ip>>24)==10 || (ip>>20)==0xac1 || (ip>>16)==0xc0a8 || (ip>>16)==0xa9fe)
                local.sin_addr=((struct sockaddr_in*)p->ifa_addr)->sin_addr;
        }
        freeifaddrs(all);
        if (!local.sin_addr.s_addr) {
            // Attribution needs a multicast browse only. Never bind a listener on shared space.
            DNSServiceRef browse=NULL;
            int code=DNSServiceBrowse(&browse,0,idx,"_uae-spike._tcp","local.",browsed,NULL);
            printf("browse-start=%d interface=%u listener=none registration=none\n",code,idx);fflush(stdout);
            if(code) return 3;
            struct pollfd events={DNSServiceRefSockFD(browse),POLLIN,0};
            double end=NSProcessInfo.processInfo.systemUptime+45;
            while(getppid()>1 && !stopped && NSProcessInfo.processInfo.systemUptime<end) {
                if(poll(&events,1,100)>0 && DNSServiceProcessResult(browse)!=0) break;
            }
            DNSServiceRefDeallocate(browse);
            puts("browse released; no listener; no in-flight requests");
            return 0;
        }
        int listener=socket(AF_INET,SOCK_STREAM,0);
        if(listener<0 || bind(listener,(struct sockaddr*)&local,sizeof(local)) || listen(listener,1)) return 4;
        socklen_t len=sizeof(local);
        if(getsockname(listener,(struct sockaddr*)&local,&len)) return 4;
        signal(SIGTERM,stop);signal(SIGINT,stop);
        DNSServiceRef ref=NULL;
        NSString *name=[@"IOS13-Stage-" stringByAppendingString:NSUUID.UUID.UUIDString];
        int code=DNSServiceRegister(&ref,kDNSServiceFlagsNoAutoRename,idx,name.UTF8String,"_uae-spike._tcp","local.",NULL,local.sin_port,0,NULL,registered,NULL);
        printf("register-start=%d port=%d name=%s\n",code,ntohs(local.sin_port),name.UTF8String);fflush(stdout);
        if (code) return 5;
        struct pollfd p={DNSServiceRefSockFD(ref),POLLIN,0};
        double end=NSProcessInfo.processInfo.systemUptime+60;
        while(!stopped && getppid()>1 && NSProcessInfo.processInfo.systemUptime<end) {
            if (poll(&p,1,100)>0) {
                DNSServiceErrorType status=DNSServiceProcessResult(ref);
                if (status) { registration_error=status; break; }
            }
        }
        DNSServiceRefDeallocate(ref);close(listener);
        printf("registration released; listener closed; accepted requests=0; callback=%d error=%d\n",
               callback_received,registration_error);
        if (registration_error) return 6;
        if (!callback_received) return 7;
    }
    return 0;
}
