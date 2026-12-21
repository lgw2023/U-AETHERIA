// The four taps are addressed separately, including the taps which
// cross a sparse block boundary. No filtering against a neighboring limb.
// Six articulated poses. The rows bind identical anatomical contacts:
// finger pads, knuckles, palm, wrist, inside/outside cuff and dangling hem.
constant float2 pins7[6][23] = {
 {{747,1174},{695,1217},{682,1238},{693,1258},{801,1175},{771,1214},{763,1236},{756,1259},
  {831,1209},{822,1269},{755,1293},{815,1294},{766,1346},{838,1420},{855,1328},{861,1373},
  {931,1225},{998,1277},{1026,1364},{1018,1456},{1021,1535},{841,1535},{806,1535}},
 {{769,959},{814,994},{835,1012},{855,1018},{824,904},{842,931},{857,955},{877,977},
  {903,931},{926,978},{851,1031},{939,1037},{895,1080},{934,1135},{967,1071},{953,1170},
  {970,1090},{1001,1144},{1037,1203},{1040,1310},{988,1535},{1006,1491},{807,1535}},
 {{859,1042},{856,1101},{861,1155},{876,1174},{928,1075},{921,1095},{916,1131},{921,1160},
  {947,1105},{957,1160},{833,1166},{930,1257},{869,1276},{927,1365},{963,1294},{961,1356},
  {972,1249},{1046,1288},{1058,1358},{1065,1450},{1063,1535},{933,1535},{818,1535}},
 {{726,1282},{619,1298},{647,1306},{669,1324},{807,1270},{727,1296},{727,1313},{730,1330},
  {836,1279},{843,1315},{750,1346},{858,1285},{812,1347},{887,1379},{908,1304},{922,1355},
  {962,1213},{1027,1265},{1037,1361},{1040,1445},{1037,1535},{932,1535},{821,1535}},
 {{441,1144},{461,1190},{453,1213},{432,1234},{367,1123},{381,1156},{382,1196},{379,1217},
  {317,1161},{310,1200},{374,1252},{310,1267},{358,1292},{291,1374},{270,1280},{276,1352},
  {219,1244},{145,1284},{127,1358},{124,1453},{116,1535},{249,1535},{341,1535}},
 {{716,1106},{739,1139},{735,1158},{718,1175},{645,1103},{668,1129},{652,1155},{658,1178},
  {592,1127},{561,1160},{585,1252},{531,1200},{548,1269},{479,1320},{481,1216},{452,1287},
  {241,1169},{172,1231},{160,1332},{173,1428},{169,1535},{409,1535},{422,1535}}
};
struct BookVertex {
    float4 pos [[position]];
    float2 canvas;
    float4 primary,secondary;
};
struct Cue { float2 shift, flags; float lift, fold, leaf, reserved; };
float2 relative7(float2 p,constant Cue &cue) {
    return p-0.5f-cue.shift*(1-smoothstep(1420.f,1535.f,p.y))-float2(0,540*(1-cue.lift));
}
// Local affine fit of inverse skin displacement on a regular mesh.
// Regularize the covariance at fingertips and extrapolate the cloth to
// the bottom edge. Both endpoint UV sets follow the same moving joints.
float4 bind7(float2 q,int from,int to,float t) {
    float wsum=0;
    float2 a=0, d=0;
    float3 pp=0;
    float4 pd=0;
    for(int i=0;i<23;i++) {
        float2 base=pins7[from][i], target=pins7[to][i];
        float2 delta=target-base;
        float2 p=base+t*delta-q;
        float w=1.f/(dot(p,p)+1300.f);
        w*=w;
        wsum+=w;
        a+=p*w;
        d+=delta*w;
        pp+=float3(p.x*p.x,p.x*p.y,p.y*p.y)*w;
        pd+=float4(p.x*delta,p.y*delta)*w;
    }
    a/=wsum; d/=wsum;
    pp=pp/wsum-float3(a.x*a.x,a.x*a.y,a.y*a.y)+float3(3600,0,3600);
    pd=pd/wsum-float4(a.x*d,a.y*d);
    float2 k=(float2(pp.z,pp.x)*a-pp.y*a.yx)/(pp.x*pp.z-pp.y*pp.y);
    float2 displacement=d-k.x*pd.xy-k.y*pd.zw;
    // Sleeve length is a separate degree of freedom. End the textile
    // at the canvas hem for every interpolant, including the raised cuff.
    float2 wa=pins7[from][11],wb=pins7[to][11];
    float join=mix(wa.y,wb.y,t);
    float skirt=saturate((q.y-join)/(1535-join));
    float blend=smoothstep(join-24.f,join+109.f,q.y);
    displacement.y=mix(displacement.y,(wb.y-wa.y)*(1-skirt),blend);
    float2 endA=pins7[from][21],endB=pins7[to][21];
    float lateral=mix(wb.x-wa.x,endB.x-endA.x,skirt);
    displacement.x=mix(displacement.x,lateral,blend*.62f);
    displacement.y=clamp(displacement.y,-max(0.f,1535-q.y)/max(t,.01f),
                           max(0.f,1535-q.y)/max(1-t,.01f));
    return float4(q-t*displacement,q+(1-t)*displacement);
}
vertex BookVertex bookVertex(uint i [[vertex_id]],constant Cue &cue [[buffer(3)]]) {
    int tri=int(i%6);
    float2 cell=float2((i/6)%96,i/576);
    float2 offset=float2(tri==1||tri>=4,tri==2||tri==3||tri==5);
    float2 p=cue.reserved>0 ? float2(0,856)+offset*float2(1152,680)
                            : float2(0,856)+(cell+offset)*float2(12,10);
    float2 q=relative7(p,cue);
    float4 r=float4(q,q),l=r;
    float sec=cue.leaf;
    if(cue.fold>0 && cue.fold<1) {
        float c=cue.fold*660, b=smoothstep(90.f,480.f,c);
        float t=.88f*smoothstep(36.f,432.f,c)+.12f*smoothstep(432.f,570.f,c);
        l=bind7(q,4,5,t);
        r=bind7(q,0,3,b);
    } else if(sec>.091f && sec<7.65f) {
        float reach=smoothstep(.091f,2.16f,sec);
        float drop=smoothstep(5.148f,6.35f,sec);
        float grasp=smoothstep(6.35f,7.65f,sec);
        float sweep=smoothstep(2.896f,5.148f,sec);
        float2 pull=float2(-132*sweep,-10*sin(M_PI_F*sweep));
        float2 arc=0;
        if(sec<5.148f) arc=pull+float2(22,-16)*4*reach*(1-reach);
        else if(sec<6.35f) arc=pull*(1-drop)+float2(17,-12)*4*drop*(1-drop);
        else arc=float2(8,16)*4*grasp*(1-grasp);
        q-=arc*(1-smoothstep(1070.f,1535.f,q.y));
        if(sec<5.148f) r=bind7(q,0,1,reach);
        else if(sec<6.35f) r=bind7(q,1,2,drop);
        else r=bind7(q,2,0,grasp);
    }
    return {float4(p*float2(2,-2)/float2(1152,1536)+float2(-1,1),0,1),p,r,l};
}
struct Atlas {
    device const ushort *idx;
    device const uchar4 *pixels;
    float4 tap(int layer, int2 p) const {
        p.y-=880;
        if (any(p<0)||p.x>=1152||p.y>=656) return 0;
        int block=idx[(layer*41+(p.y>>4))*72+(p.x>>4)];
        if (!block) return 0;
        return float4(pixels[(block-1)*256+(p.y&15)*16+(p.x&15)])/255.f;
    }
    float4 at(int layer,float2 q) const {
        int2 a=int2(floor(q));
        float2 f=fract(q);
        float4 c=tap(layer,a);
        if (all(f==0)) return premultiplied(c);
        float4 b=tap(layer,a+int2(1,0)),d=tap(layer,a+int2(0,1)),e=tap(layer,a+1);
        return mix(mix(premultiplied(c),premultiplied(b),f.x),
                   mix(premultiplied(d),premultiplied(e),f.x),f.y);
    }
};
float4 over7(float4 top,float4 base) {return top+base*(1-top.a);}
float4 jointMix(float4 a,float4 b,float t) {
    float4 f=mix(a,b,t);
    float edge = mix(f.a,smoothstep(0.36f,0.64f,f.a),smoothstep(0.f,.025f,min(t,1-t)));
    return f*(edge/max(f.a,0.00001f));
}
float4 arm(Atlas a,float4 uv,int from,int to,float t) {
    float k=smoothstep(.407f,.593f,t);
    if(k<=0) return a.at(from,uv.xy);
    if(k>=1) return a.at(to,uv.zw);
    return jointMix(a.at(from,uv.xy),a.at(to,uv.zw),k);
}
float4 turning(Atlas a,float2 q,float t,float4 uv) {
    float4 book=a.at(1,q);
    float4 support=a.at(2,q);
    if (t<=0.091f||t>=7.65f)
        return book+support+a.at(3,q);
    float reach=smoothstep(.091f,2.16f,t), drop=smoothstep(5.148f,6.35f,t);
    float grasp=smoothstep(6.35f,7.65f,t);
    float opening=smoothstep(0.f,.06f,reach)*(1-smoothstep(.94f,1.f,grasp));
    if(q.x>665 && q.y>1130) book=mix(book,a.at(11,q),opening);
    float sweep=smoothstep(2.896f,5.148f,t);
    float2 pull=float2(-132*sweep,-10*sin(M_PI_F*sweep));
    float4 right;
    if(t<5.148f) right=arm(a,uv,3,4,reach);
    else if(t<6.35f) right=arm(a,uv,4,6,drop);
    else right=arm(a,uv,6,3,grasp);
    // The pinched corner rides the index pad. A curved sheet grows from
    // the gutter behind it. After release its trajectory is independent.
    float4 page=0;
    if (q.y<1135 && q.x>310 && q.x<830) {
        float pinch=smoothstep(1.78f,2.16f,t);
        float fly=smoothstep(5.148f,5.40f,t);
        float down=smoothstep(6.35f,8.167f,t);
        if(pinch>0 && fly<1) {
            // Front surface from the pinching fingertips to the gutter.
            // Vary the span with depth; the bottom edge stays inside the
            // book while the corner is carried by the index pad.
            float tip=771+pull.x-52*fly;
            float height=1+.43f*sweep;
            float y=963+(q.y-963-pull.y-53*(1-pinch))/height;
            float depth=saturate((y-963)/91);
            float x=(q.x-tip-13*sweep*depth*(1-depth))/(1-.53f*sweep)+771;
            page=a.at(5,float2(x,y))*pinch*(1-smoothstep(.38f,.92f,fly));
        }
        if(t>5.148f && down<1) {
            // Once the pad releases, rotate the reverse surface through
            // edge-on, with an independent, damped landing on the left.
            float f=smoothstep(5.148f,6.35f,t);
            float theta=1.5707963f*f;
            float2 v=q-float2(585,1094);
            float side=cos(theta);
            float h=max(.06f,(1+.25f*side)*(1-down));
            float depth=saturate(-v.y/(112*h));
            float u=(v.x-42*side*depth)/(.14f+.86f*sin(theta));
            float2 uv=float2(585+u,1094+v.y/h+8*side*sin(depth*M_PI_F));
            float4 sheet=a.at(7,uv);
            sheet.rgb*=1-.18f*side*(1-depth);
            page=over7(sheet*smoothstep(.1f,.74f,fly)*(1-smoothstep(.82f,1.f,down)),page);
        }
    }
    float4 held=book+support;
    return over7(right,over7(held,page));
}
float4 folding(Atlas a,float2 q,float clock,float4 l,float4 r) {
    float k=smoothstep(36.f,432.f,clock);
    if(clock<=36) return turning(a,q,0,r);
    float adjust=smoothstep(432.f,570.f,clock);
    float t=.88f*k+.12f*adjust;
    float arc=4*t*(1-t);
    float2 hinge=mix(float2(584,1222),float2(648,1152),t)+float2(0,-6*arc);
    float2 v=q-hinge;
    float2 opened=float2(584+v.x/(v.x<0?max(.025f,1-k):1),1222+v.y);
    float2 closed=float2(648+v.x,1152+v.y);
    // Align the spine, upper corners and single gold star in projection.
    float side=smoothstep(-10.f,50.f,v.x);
    float yTop=mix(-128.f-.225f*(v.x-24),-149.f-.054f*(v.x-24),t);
    float yBase=mix(115.f-.234f*(v.x-24),146.f-.086f*(v.x-24),t);
    float h=(v.y-yTop)/(yBase-yTop);
    float edge=mix(227.f-31*h,227.f-10*h,t);
    float width=(v.x-24)/(edge-24);
    float bell=smoothstep(.0f,.52f,width)*(1-smoothstep(.52f,1.f,width))*smoothstep(.04f,.28f,h)*(1-smoothstep(.53f,.9f,h));
    opened.x=mix(opened.x,608+width*(203-31*h)-18*bell*t,side);
    closed.x=mix(closed.x,672+width*(203-10*h)+18*bell*(1-t),side);
    opened.y=mix(opened.y,1094-.225f*(v.x-24)+h*(243-.009f*(v.x-24))-21*bell*t,side);
    closed.y=mix(closed.y,1003-.054f*(v.x-24)+h*(295-.032f*(v.x-24))+21*bell*(1-t),side);
    float4 book=a.at(1,opened);
    if(opened.x>665 && opened.y>1130) book=mix(book,a.at(11,opened),smoothstep(0.f,.06f,k));
    if(opened.x<485) book=mix(book,a.at(12,opened),smoothstep(0.f,.09f,k));
    float4 back=a.at(8,closed);
    back=mix(a.at(13,closed),back,smoothstep(.97f,1.f,t));
    float blend=smoothstep(.68f,.835f,k);
    // The far board pivots out of projection behind the spine.
    if(v.x < -23) book*=1-smoothstep(.83f,1.f,k);
    book=jointMix(book,back,blend);
    float4 left=arm(a,l,2,9,t);
    float b=smoothstep(90.f,480.f,clock);
    float4 palm=arm(a,r,3,10,b);
    return over7(left,over7(palm,book));
}
fragment float4 bookFragment(BookVertex v [[stage_in]],float4 under [[color(0)]],
        device const ushort *indices [[buffer(0)]],device const uchar4 *pixels [[buffer(1)]],
        constant Cue &cue [[buffer(2)]]) {
    Atlas a={indices,pixels};
    bool proof=cue.flags.x>0;
    int2 p=int2(v.canvas);
    if (cue.lift==0) return cue.flags.y>0?float4(0):under;
    float4 body=proof?premultiplied(under):under;
    bool hem=p.y>=1524 && p.x>=375 && p.x<780;
    if (p.y>=1280 && !hem) {
        float4 base=premultiplied(a.tap(0,p));
        float edge=min(v.canvas.x,1152-v.canvas.x);
        // Hold the upper garment behind the elbow. Only uncover the
        // reconstructed area as the rising sleeve moves across its seam.
        float line=1325+82*smoothstep(115.f,300.f,edge);
        float blend=smoothstep(line,line+12,v.canvas.y-540*(1-cue.lift));
        if(edge>=334) blend=1;
        float motion=max(float(p.x>580)*smoothstep(0.f,.6f,cue.leaf)*(1-smoothstep(7.1f,7.65f,cue.leaf)),
            max(1-smoothstep(.85f,1.f,cue.lift),4*cue.fold*(1-cue.fold)));
        blend=mix(1.f,blend,smoothstep(0.f,.3f,motion));
        body=mix(body,base,blend);
    }
    float2 q=relative7(v.canvas,cue);
    float4 fg;
    if (cue.fold<=0) fg=turning(a,q,cue.leaf,v.primary);
    else if(cue.fold>=1) fg=a.at(8,q)+a.at(9,q)+a.at(10,q);
    else fg=folding(a,q,cue.fold*660,v.secondary,v.primary);
    if (hem && fg.a==0 && cue.flags.y==0) return under;
    float4 c=cue.flags.y>0?fg:over7(fg,body);
    if (!proof) return c;
    return c.a>=0.5f/255 ? float4(encodedRGB(c.rgb/c.a),c.a):float4(0);
}
