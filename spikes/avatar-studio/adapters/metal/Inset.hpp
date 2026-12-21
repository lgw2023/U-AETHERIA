#pragma once
// Indexed separately from the original plates. A page can never be a clip,
// expression donor, or palette source. Both adapters use 4 x 2 tiles per page.
namespace Inset {
inline bool covered(NSData *pixels,int page,bool floating) {
    bool tail=page>=6;
    int w=tail ? 200 : floating ? 260 : 200;
    int h=tail ? 228 : floating ? 320 : 284;
    if (pixels.length!=size_t(w*h*8*4)) return false;
    // Source-space contact rectangles strictly inside the restored costume.
    int x=tail ? 58 : floating ? 140 : 167;
    int y=tail ? 154 : floating ? 165 : 127;
    int width=tail ? 29 : floating ? 95 : 13;
    int height=tail ? 37 : floating ? 107 : 17;
    auto p=static_cast<const unsigned char *>(pixels.bytes);
    for(int i=0;i<8;i++) for(int v=y;v<y+height;v++) for(int u=x;u<x+width;u++) {
        int j=((i/4*h+v)*4*w+i%4*w+u)*4;
        if (p[j+3]<240) return false;
    }
    return true;
}
}
