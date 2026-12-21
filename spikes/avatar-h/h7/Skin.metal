// Evaluate the signed welded-v1 lattice at its original nodes. Per-draw
// constants replace the 27,985 CPU vertex writes and their staging copy.
struct SkinInput {
    float2 pin[16];
    float4 body, motion, detail;
};
float ramp7(float a,float b,float x) {
    float t=saturate((x-a)/(b-a));
    return t*t*(3-2*t);
}
float2 turn7(float angle,float2 p) {
    float c=cos(angle)-1, s=sin(angle);
    return float2(c*p.x-s*p.y,s*p.x+c*p.y);
}
vertex Quad welded7(uint i [[vertex_id]],constant float4 &rect [[buffer(0)]],
                    constant SkinInput &k [[buffer(1)]],constant float2 &canvas [[buffer(2)]]) {
    float2 p=float2(i%145,i/145)*8;
    float2 head=k.pin[1];
    bool left=p.x>head.x;
    int j=left?7:11;
    float2 brow=p-k.pin[j+2], eye=p-k.pin[j+3];
    float offset=abs(p.x-head.x);
    float outer=ramp7(90,250,offset);
    float waist=ramp7(k.pin[5].y,k.pin[6].y,p.y);
    float upper=ramp7(k.pin[0].y+76,k.pin[0].y-60,p.y);
    float arm=ramp7(0,abs(k.pin[j].x-head.x)+1,offset);
    float lift=waist*(1-upper);
    float signX=left?1.f:-1.f;
    float2 body=float2(signX*arm*lift*2.7f*k.body.y,
        lift*((1-arm)*(-6*k.body.x)+arm*(-7.6f*k.body.y))+upper*(-5.5f*k.body.y+4*k.body.z));
    float bw=ramp7(64,26,abs(brow.x))*ramp7(27,8,abs(brow.y));
    float2 tuft=(p-k.pin[3])*ramp7(0,112,k.pin[3].y-p.y)*ramp7(195,75,offset);
    float hair=ramp7(30,245,p.y-k.pin[j+1].y)*outer*ramp7(130,-8,p.y-k.pin[0].y);
    float back=ramp7(-145,8,p.y-k.pin[0].y);
    float rigid=ramp7(65,95,length(p-k.pin[2]));
    float2 a=p-k.pin[4], r=p-k.detail.zw;
    float blade=ramp7(-18,14,a.y)*ramp7(169,100,a.y)*ramp7(71,20,abs(a.x-0.16f*a.y));
    float bow=ramp7(0,50,r.y)*ramp7(192,124,r.y)*ramp7(70,21,abs(r.x-0.43f*r.y));
    float orbital=ramp7(78,112,length(eye*float2(1,1.38f)));
    float strands=orbital*(left?0.88f:1.f)*hair*rigid*(1-max(blade,bow));
    float2 local=turn7(k.motion.y,tuft)+turn7(k.motion.z,(p-k.pin[j+1])*strands*(1-back))
         +turn7(k.motion.w,(p-head)*strands*back)+turn7(k.detail.x,a*blade*rigid*orbital)
         +turn7(k.detail.y,r*bow*rigid*(1-blade)*orbital)+float2(signX,-4.7f)*bw*k.body.w;
    float2 q=p+turn7(k.motion.x,(p-k.pin[0])*upper+local)+local+body;
    return {float4(q/canvas*float2(2,-2)+float2(-1,1),0,1),rect.xy+rect.zw*p/canvas};
}
