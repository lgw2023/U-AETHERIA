#import <Foundation/Foundation.h>
#import <Security/Security.h>
#include <bsm/libbsm.h>
#include <poll.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include "peer.h"

int acceptPeer(void) {
    struct pollfd ready = {STDIN_FILENO, POLLIN, 0};
    if (poll(&ready, 1, 2500) != 1) return -1;
    int fd = accept(STDIN_FILENO, NULL, NULL);
    if (fd >= 0) {
        struct timeval limit = {2,0};
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof(limit));
    }
    return fd;
}

static uint64_t checkedPeer(int fd, const char *identifier, int requireParent) {
    audit_token_t peer, self;
    socklen_t length = sizeof(peer);
    mach_msg_type_number_t count = TASK_AUDIT_TOKEN_COUNT;
    if (getsockopt(fd, SOL_LOCAL, LOCAL_PEERTOKEN, &peer, &length) || length != sizeof(peer) ||
        task_info(mach_task_self(), TASK_AUDIT_TOKEN, (task_info_t)&self, &count) != KERN_SUCCESS)
        return 0;
    pid_t parent = getppid();
    if ((requireParent && (parent <= 1 || audit_token_to_pid(peer) != parent)) || audit_token_to_euid(peer) != geteuid() ||
        audit_token_to_asid(peer) != audit_token_to_asid(self)) return 0;
    NSString *req = [NSString stringWithFormat:@"anchor apple generic and certificate leaf[subject.OU] = \"962554J6D3\" and identifier \"%s\"", identifier];
    SecRequirementRef requirement = NULL;
    SecCodeRef guest = NULL;
    NSDictionary *attributes = @{(__bridge id)kSecGuestAttributeAudit:[NSData dataWithBytes:&peer length:sizeof(peer)]};
    BOOL ok = SecRequirementCreateWithString((__bridge CFStringRef)req,0,&requirement)==0 &&
        SecCodeCopyGuestWithAttributes(NULL,(__bridge CFDictionaryRef)attributes,0,&guest)==0 &&
        SecCodeCheckValidity(guest,kSecCSStrictValidate,requirement)==0 && parent==getppid();
    if (guest) CFRelease(guest);
    if (requirement) CFRelease(requirement);
    if (!ok) return 0;
    return ((uint64_t)(uint32_t)audit_token_to_pid(peer)<<32) | (uint32_t)audit_token_to_pidversion(peer);
}
int authorizedPeer(int fd,const char *identifier) { return checkedPeer(fd,identifier,1)!=0; }
static int localSocket(const char *path,int serve) {
    struct sockaddr_un a={.sun_family=AF_UNIX};
    if (strlcpy(a.sun_path,path,sizeof(a.sun_path))>=sizeof(a.sun_path)) return -1;
    int fd=socket(AF_UNIX,SOCK_STREAM,0);
    if (fd<0) return -1;
    int rc=serve ? bind(fd,(struct sockaddr*)&a,sizeof(a)) : connect(fd,(struct sockaddr*)&a,sizeof(a));
    if(rc || (serve && listen(fd,8))) { close(fd);return -1; }
    return fd;
}
int guardListen(const char *path) { return localSocket(path,1); }
int guardService(int listener,int live) {
    struct pollfd fds[2]={{STDIN_FILENO,POLLIN,0},{listener,POLLIN,0}};
    int ready=poll(fds,2,50);
    if(ready<0 || fds[0].revents) return 0;
    if(fds[1].revents&POLLIN) {
        int fd=accept(listener,NULL,NULL);
        if(fd>=0) {
            if(live && checkedPeer(fd,"org.uaetheria.spike-c2.signer",0)) writeFrame(fd,"alive",5);
            close(fd);
        }
    }
    return 1;
}
uint64_t guardInstance(const char *path) {
    int fd=localSocket(path,0);
    if(fd<0) return 0;
    uint8_t msg[8];
    uint64_t peer=checkedPeer(fd,"org.uaetheria.spike-c2.host-supervisor",0);
    int n=receiveRequest(fd,msg,8);
    close(fd);
    return n==5 && !memcmp(msg,"alive",5) ? peer : 0;
}

static int exact(int fd, uint8_t *out, size_t n, uint64_t deadline) {
    while(n) {
        uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC);
        if (now >= deadline) return 0;
        struct pollfd ready = {fd,POLLIN,0};
        if (poll(&ready,1,(int)((deadline-now)/1000000)) != 1) return 0;
        ssize_t count = recv(fd,out,n,MSG_DONTWAIT);
        if (count <= 0) return 0;
        n -= count;
        out += count;
    }
    return 1;
}

int receiveRequest(int fd, uint8_t *out, int capacity) {
    uint32_t header;
    uint64_t end = clock_gettime_nsec_np(CLOCK_MONOTONIC) + 2000000000ULL;
    if (!exact(fd,(uint8_t*)&header,4,end)) return -1;
    uint32_t size = ntohl(header);
    if (!size || size>(unsigned)capacity || !exact(fd,out,size,end)) return -1;
    return (int)size;
}

int writeFrame(int fd, const void *data, unsigned size) {
    uint32_t header = htonl(size);
    if (send(fd,&header,4,0)!=4) return 0;
    const uint8_t *p=data;
    while(size) {
        ssize_t n=send(fd,p,size,0);
        if(n<=0) return 0;
        p+=n; size-=(unsigned)n;
    }
    return 1;
}

// Return only the count of restricted decrypt ACL entries. No item data or ACL dump leaves the process.
int outerAccess(void *item) {
    SecAccessRef access=NULL;
    if (SecKeychainItemCopyAccess((SecKeychainItemRef)item,&access)!=0) return -1;
    CFArrayRef entries=SecAccessCopyMatchingACLList(access,kSecACLAuthorizationDecrypt);
    CFRelease(access);
    if(!entries) return -1;
    int restricted=0;
    for(id acl in (__bridge NSArray*)entries) {
        CFArrayRef apps=NULL;
        SecKeychainPromptSelector flags;
        CFStringRef label=NULL;
        OSStatus status=SecACLCopyContents((__bridge SecACLRef)acl,&apps,&label,&flags);
        if(label) CFRelease(label);
        if(status!=0 || !apps) {
            restricted=-1;break;
        }
        if(CFArrayGetCount(apps)>0) restricted++;
        CFRelease(apps);
    }
    CFRelease(entries);
    return restricted;
}
