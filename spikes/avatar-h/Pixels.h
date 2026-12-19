#include <png.h>

// Keep straight RGBA, including RGB under low alpha, across encode/decode.
static inline int readRGBA(const void *bytes, size_t n, int w, int h, void *dst) {
    png_image im = {0};
    im.version = PNG_IMAGE_VERSION;
    if (!png_image_begin_read_from_memory(&im, bytes, n)) return 0;
    im.format = PNG_FORMAT_RGBA;
    int ok = im.width == w && im.height == h && png_image_finish_read(&im, NULL, dst, 0, NULL);
    png_image_free(&im);
    return ok;
}

static inline int writeRGBA(const void *src, int w, int h, void *dst, size_t *n) {
    png_image im = {0};
    im.version = PNG_IMAGE_VERSION;
    im.width = w;
    im.height = h;
    im.format = PNG_FORMAT_RGBA;
    return png_image_write_to_memory(&im, dst, n, 0, src, 0, NULL);
}
