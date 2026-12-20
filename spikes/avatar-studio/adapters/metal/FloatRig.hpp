#pragma once
// A fixed, bounded vocabulary for one-piece, registered animation plates.
// No externally supplied shader, file name, clock or interaction command.
static inline void validateFloatRig(NSDictionary *rig, NSDictionary *images) {
    auto array = [](id a, int count) {
        return [a isKindOfClass:NSArray.class] && [a count]==count;
    };
    auto number = [](id n,double lo,double hi) {
        return [n isKindOfClass:NSNumber.class] && CFGetTypeID((__bridge CFTypeRef)n)!=CFBooleanGetTypeID()
            && [n doubleValue]>=lo && [n doubleValue]<=hi;
    };
    check([rig isKindOfClass:NSDictionary.class],"float rig");
    NSArray *keys=@[@"faces",@"states",@"tracks",@"zones",@"patches",@"period",@"pivot",@"tip",@"lid",@"vowel"];
    NSString *atlas=rig[@"portrait"];
    if (atlas) {
        check([atlas isEqual:@"portrait/eyes-lips-v1"] && images[atlas],"portrait capability");
        keys=[keys arrayByAddingObject:@"portrait"];
    }
    check(exact(rig,keys) && number(rig[@"period"],3,8),"float rig");
    NSArray *faces=rig[@"faces"];
    check(array(faces,8) && images.count<=48,"float faces");
    auto image = [&](id name) {
        check([name isKindOfClass:NSString.class] && [name length]<=64 && images[name] && ![atlas isEqual:name],"float image");
    };
    for (id name in faces) image(name);
    for (NSString *key in images) {
        NSArray *a=images[key];
        bool detail=[atlas isEqual:key];
        check([a[3] isEqual:@(detail ? 1152 : 543)] && [a[4] isEqual:@(detail ? 1152 : 724)],"float dimensions");
    }
    auto face = [&](id n) { return number(n,0,7) && [n doubleValue]==[n intValue]; };
    check(face(rig[@"lid"]) && face(rig[@"vowel"]),"float donors");
    NSDictionary *states=rig[@"states"];
    check(exact(states,@[@"idle",@"listening",@"thinking",@"speaking",@"engaged",@"settled",
                         @"fading",@"tapHead",@"tapFace",@"greet"]),"float states");
    for (NSArray *a in states.allValues)
        check(array(a,4) && face(a[0]) && number(a[1],-8,8) && number(a[2],-3,3) &&
              number(a[3],.25,1.25),"float response");
    NSDictionary *tracks=rig[@"tracks"];
    check(exact(tracks,@[@"primary",@"secondary",@"stroll"]),"float tracks");
    for (NSArray *track in tracks.allValues) {
        check([track isKindOfClass:NSArray.class] && track.count && track.count<=64,"float clip");
        for (NSArray *a in track) {
            check(array(a,4) && number(a[1],100,4000) && CFGetTypeID((__bridge CFTypeRef)a[2])==CFBooleanGetTypeID()
                  && number(a[3],-16,16),"float step");
            image(a[0]);
        }
    }
    for (NSString *key in @[@"patches",@"zones"]) {
        bool zone=[key isEqual:@"zones"];
        check(array(rig[key],zone?4:3),"float regions");
        double width=zone?1:543, height=zone?1:724, span=zone?.02:16;
        for (NSArray *a in rig[key])
            check(array(a,4) && number(a[0],0,width) && number(a[1],0,height) &&
                  number(a[2],span,width-[a[0] doubleValue]) && number(a[3],span,height-[a[1] doubleValue]),"float box");
    }
    for (NSString *key in @[@"pivot",@"tip"]) {
        NSArray *a=rig[key];
        check(array(a,2) && number(a[0],0,543) && number(a[1],0,724),"float joint");
    }
    check(abs([rig[@"tip"][0] doubleValue]-[rig[@"pivot"][0] doubleValue])>=60,"float joint span");
}
