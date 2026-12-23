#pragma once
// Only the stroke coverage changes during a blink. Columns and contours are
// immutable. The same serial renderer audits and publishes one frame at a time.
struct StageOptics {
    Buffer data = nil;
    vector<float> curves;
    static constexpr int width=416, height=150, count=275, columns=width*3*8;
    void prepare(id<MTLDevice> device, NSDictionary *chart, double close) {
        if (!data) {
            data = [device newBufferWithLength:columns*sizeof(float)+width*height options:MTLResourceStorageModeShared];
            check(data,"eye controls");
            float *dst = (float *)data.contents;
            for (NSNumber *v in chart[@"columns"]) *dst++ = v.floatValue;
            for (NSNumber *v in chart[@"curves"]) curves.push_back(v.floatValue);
        }
        if (!close) return;
        vector<uint8_t> coverage(width*height*9);
        auto space=CGColorSpaceCreateDeviceGray();
        auto ctx=CGBitmapContextCreate(coverage.data(),width*3,height*3,8,width*3,space,kCGImageAlphaNone);
        CGColorSpaceRelease(space);
        check(ctx,"lid coverage");
        CGContextTranslateCTM(ctx,0,height*3);
        CGContextScaleCTM(ctx,3,-3);
        CGContextSetGrayFillColor(ctx,1,1);
        int segment=close<.5 ? 0 : 1;
        double t=close*2-segment, correction=pow(sin(M_PI*t),2);
        for (int eye=0;eye<2;eye++) {
            CGContextSaveGState(ctx);
            CGContextTranslateCTM(ctx,208*eye,0);
            CGContextClipToRect(ctx,CGRectMake(0,0,208,height));
            for (int i=0;i<count;i++) {
                auto a=curves.data()+((eye*3+segment)*count+i)*6;
                auto coord=[&](int j) {
                    return .5+a[j]*(1-t)+a[count*6+j]*t+correction*a[2+segment*2+j];
                };
                if (!i) CGContextMoveToPoint(ctx,coord(0),coord(1));
                else CGContextAddLineToPoint(ctx,coord(0),coord(1));
            }
            CGContextEOFillPath(ctx);
            CGContextRestoreGState(ctx);
        }
        CGContextRelease(ctx);
        auto dst=(uint8_t *)data.contents+columns*sizeof(float);
        for (int y=0;y<height;y++) for (int x=0;x<width;x++) {
            int sum=0;
            for (int i=0;i<3;i++) {
                auto row=&coverage[3*((3*y+i)*width+x)];
                sum+=row[0]+row[1]+row[2];
            }
            dst[y*width+x]=(sum+4)/9;
        }
    }
};
