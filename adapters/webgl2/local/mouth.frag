#version 300 es
precision highp int;
precision highp float;
uniform highp usampler2DArray layers;
uniform highp sampler2D columns, filaments;
uniform vec3 opening;
layout(location=0) out vec4 color;
layout(location=1) out vec4 bands; // two lips, then two inner rims
layout(location=2) out vec4 detail; // cavity, backing, transported seam ink, total

uvec4 at(ivec2 p, int n) { return texelFetch(layers,ivec3(p,n),0); }
float span(float a,float b,float l,float r) { return max(0.,min(b,r)-max(a,l)); }

// Integrate the inverse image of the remaining part of this cell. At most
// 2x inverse stretch, so three consecutive source cells always suffice.
vec3 lip(int x,float l,float r,float pin,float seam,float edge,inout float ink) {
    if(r<=l) return vec3(0);
    float scale=(edge-pin)/(seam-pin);
    float a=pin+(l-pin)/scale, b=pin+(r-pin)/scale;
    int first=int(floor(a+.5));
    vec3 c=vec3(0);
    for(int i=0;i<3;i++){
        int y=first+i;
        float area=span(a,b,float(y)-.5,float(y)+.5)*scale;
        if(area<=0. || y<0 || y>=textureSize(layers,0).y) continue;
        ivec2 q=ivec2(x,y);
        c+=vec3(at(q,0).rgb)*area;
        ink+=float(at(q,3).a!=0u)*area;
    }
    return c;
}
void main(){
    ivec2 p=ivec2(gl_FragCoord.xy);
    vec4 base=vec4(at(p,0));
    color=base/255.;
    bands=detail=vec4(0);
    if(at(p,3).r==0u) return;
    float retreat=texelFetch(filaments,p,0).r;
    if(retreat>0.){
        float s=retreat*opening.z;
        color.rgb=roundEven(mix(base.rgb,vec3(at(p,5).rgb),s))/255.;
        detail=vec4(0,s,0,1);
        return;
    }
    vec4 shape=texelFetch(columns,ivec2(p.x,0),0);
    uvec4 limits=at(p,7);
    vec2 pins=vec2(limits.rb+256u*limits.ga)-.5;
    float mid=shape.x, top=mid-shape.y*opening.x, bottom=mid+shape.z*opening.y;
    float l=float(p.y)-.5, r=l+1.;
    float gap=span(l,r,top,bottom);
    float rim=min(.65,.17*(bottom-top));
    float u=span(l,r,top,top+rim)*shape.w, d=span(l,r,bottom-rim,bottom);
    float oral=max(0.,gap-u-d);
    float ink=0.;
    vec3 upper=lip(p.x,l,min(r,top),pins.x,mid,top,ink);
    vec3 lower=lip(p.x,max(l,bottom),r,pins.y,mid,bottom,ink);
    vec3 sum=upper+lower+vec3(at(p,1).rgb)*oral+vec3(at(p,2).rgb)*u+vec3(at(p,4).rgb)*d;
    color.rgb=roundEven(sum)/255.;
    bands=vec4(clamp(top-l,0.,1.),clamp(r-bottom,0.,1.),u,d);
    detail=vec4(oral,0,ink,bands.x+bands.y+gap);
}
