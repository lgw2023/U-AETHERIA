// Fixture-only access to one nonsecret generation marker in a dedicated file keychain.
#include <Security/Security.h>
#include <stdio.h>
#include <string.h>
#include <uuid/uuid.h>

int main(int argc, char **argv) {
    static const char service[] = "org.uaetheria.spike.c3.epoch";
    if (argc < 4 || argc > 5 || argv[2][0] != '/') return 2;
    const char *base = strrchr(argv[2], '/');
    uuid_t uuid;
    if (!base || strcmp(base, "/c3-anchor.keychain-db") || uuid_parse(argv[3], uuid)) return 2;
    if (argc == 5 && uuid_parse(argv[4], uuid)) return 2;
    SecKeychainRef keychain = NULL;
    if (SecKeychainSetUserInteractionAllowed(false) || SecKeychainOpen(argv[2], &keychain)) return 3;
    UInt32 length = 0;
    void *value = NULL;
    SecKeychainItemRef item = NULL;
    OSStatus status = SecKeychainFindGenericPassword(keychain, sizeof(service)-1, service,
        (UInt32)strlen(argv[3]), argv[3], &length, &value, &item);
    if (!strcmp(argv[1], "read") && argc == 4) {
        if (!status && length == 36) fwrite(value, 1, length, stdout);
        else if (!status) status = errSecDecode;
    } else if (!strcmp(argv[1], "create") && argc == 5 && status == errSecItemNotFound) {
        status = SecKeychainAddGenericPassword(keychain, sizeof(service)-1, service,
            36, argv[3], 36, argv[4], NULL);
    } else if (!strcmp(argv[1], "replace") && argc == 5 && !status) {
        status = SecKeychainItemModifyAttributesAndData(item, NULL, 36, argv[4]);
    } else if (!status) status = errSecParam;
    if (value) SecKeychainItemFreeContent(NULL, value);
    if (item) CFRelease(item);
    CFRelease(keychain);
    if (status) fprintf(stderr, "Keychain status %d\n", (int)status);
    return status ? 1 : 0;
}
