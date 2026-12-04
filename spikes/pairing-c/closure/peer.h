#include <stdint.h>
int acceptPeer(void);
int authorizedPeer(int fd, const char *identifier);
int receiveRequest(int fd, uint8_t *buffer, int capacity);
int writeFrame(int fd, const void *data, unsigned size);
int templateTBS(char *root, char *leaf, int kind, char *dst);
int assembleCertificate(char *tbs, int n, char *sig, int m, char *dst);
#include <sqlite3.h>
int outerAccess(void *item);

int guardListen(const char *path);
int guardService(int listener,int live);
uint64_t guardInstance(const char *path);
