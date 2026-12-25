#pragma once
// A fixed, bounded vocabulary for one-piece, registered animation plates.
// No externally supplied shader, file name, clock or interaction command.
static inline bool floatDetail(NSDictionary *rig, NSString *name) {
    return [name isEqual:rig[@"portrait"]] || [[rig[@"eyeAtlases"] allValues] containsObject:name];
}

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
    NSDictionary *eyes=rig[@"eyeAtlases"];
    if (eyes) {
        check(atlas && [eyes isKindOfClass:NSDictionary.class] && eyes.count==7,"eye atlas set");
        keys=[keys arrayByAddingObject:@"eyeAtlases"];
    }
    check(exact(rig,keys) && number(rig[@"period"],3,8),"float rig");
    NSArray *faces=rig[@"faces"];
    check(array(faces,8) && images.count<=48,"float faces");
    auto image = [&](id name) {
        check([name isKindOfClass:NSString.class] && [name length]<=64 && images[name] &&
              !floatDetail(rig,name),"float image");
    };
    for (id name in faces) image(name);
    if (eyes) {
        // This layout registers each atlas to one plate and one expression slot.
        // Moving the closed donor would expose a speculative open design.
        for (NSUInteger i=0;i<faces.count;i++) {
            NSString *plate=[NSString stringWithFormat:@"full/E%02d",i==0 ? 2 : i==1 ? 1 : int(i+1)];
            check([faces[i] isEqual:plate],"eye plate");
            if (!i) continue;
            NSString *key=[@"portrait/" stringByAppendingString:plate];
            check([eyes[plate] isEqual:key] && images[key],"eye registration");
        }
        check([rig[@"lid"] isEqual:@5],"closed eye slot");
    }
    for (NSString *key in images) {
        NSArray *a=images[key];
        bool detail=floatDetail(rig,key);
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
    NSArray *baseTracks=@[@"primary",@"secondary",@"stroll"];
    NSArray *extended=[baseTracks arrayByAddingObjectsFromArray:@[@"tap",@"left",@"right"]];
    check(exact(tracks,baseTracks) || exact(tracks,extended),"float tracks");
    for (NSArray *track in tracks.allValues) {
        check([track isKindOfClass:NSArray.class] && track.count && track.count<=64,"float clip");
        for (NSArray *a in track) {
            check(array(a,4) && number(a[1],100,4000) && CFGetTypeID((__bridge CFTypeRef)a[2])==CFBooleanGetTypeID()
                  && number(a[3],-16,16),"float step");
            image(a[0]);
        }
    }
    if (tracks[@"tap"]) {
        for (NSString *key in @[@"tap",@"left",@"right"]) {
            NSArray *rows=tracks[key];
            check(rows.count==([key isEqual:@"tap"] ? 2 : 1),"feedback length");
            for (NSUInteger i=0;i<rows.count;i++) {
                NSArray *row=rows[i];
                NSString *name=rows.count==1 ? key : (i ? @"tap/1" : @"tap/0");
                check([row[0] isEqual:name] && ![row[2] boolValue] && [row[3] doubleValue]==0,
                      "feedback route");
            }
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
