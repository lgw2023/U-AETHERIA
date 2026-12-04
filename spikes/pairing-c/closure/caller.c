// One sealed fixture request per executable. No caller-supplied request or signer path.
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <signal.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "peer.h"
#include "case.h"

int main(void) {
    char dir[]="/tmp/c2-peer.XXXXXX";
    if (!mkdtemp(dir)) return 2;
    signal(SIGPIPE,SIG_IGN);
    struct sockaddr_un address={.sun_family=AF_UNIX};
    snprintf(address.sun_path,sizeof(address.sun_path),"%s/s",dir);
    int listener=socket(AF_UNIX,SOCK_STREAM,0);
    if (bind(listener,(struct sockaddr*)&address,sizeof(address)) || listen(listener,1)) return 2;
    pid_t child=fork();
    if (!child) {
        dup2(listener,STDIN_FILENO); close(listener);
        execl(SIGNER,SIGNER,NULL);
        _exit(2);
    }
    int client=socket(AF_UNIX,SOCK_STREAM,0);
    int connected=connect(client,(struct sockaddr*)&address,sizeof(address))==0;
    close(listener);unlink(address.sun_path);rmdir(dir);
    if (!connected || child<1) return 2;
    if (ORPHAN) {
        // Parent that connected the socket exits. Its child holds the old connection.
        if (fork()!=0) _exit(0);
        usleep(200000);
    }
    writeFrame(client,REQUEST,strlen(REQUEST));
    if (DROP) { int rc=0;waitpid(child,&rc,0);close(client);return rc==0 ? 0 : 1; }
    uint8_t result[8192];
    int n=receiveRequest(client,result,sizeof(result));
    close(client);
    int status=0;
    if (!ORPHAN) waitpid(child,&status,0);
    if (n>0) fwrite(result,1,n,stdout);
    return n>0 && status==0 ? 0 : 1;
}
