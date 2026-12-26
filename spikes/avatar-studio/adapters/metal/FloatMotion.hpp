#pragma once
// Like StageMotion, a candidate is discarded when its drawable is retired.
struct FloatMotion {
    NSDictionary *rig = nil;
    NSString *clip = nil, *reaction = nil;
    Salute salute;
    bool hasInsets=false;
    double finOrigin=-1;
    int cursor = 0, manual = 0;
    NSString *dismissed = nil, *replyCommand = nil;
    int replyFace = -1, blendFrom = 0;
    double blendAt = -1;
    double end = 0, tap = -2, blink = 5, nod = -2, speech = -1, last = -1;
    double lift = 0, roll = 0, gain = 1;
    VerticalLook vertical;
    bool reviewing = false;
    std::array<float,7> lips{1};
    uint64_t speechRevision=0;
    long long seen = 0;

    void step(Pose &p, double t, Event event, NSDictionary *packet, double invitation,
              optional<double> mouth, bool narrating, unsigned viseme, bool waveRequest=false) {
        NSString *phase = narrating ? @"speaking" : packet[@"phase"] ?: @"idle";
        bool speaking=[phase isEqual:@"speaking"], busy=![phase isEqual:@"idle"];
        id style=packet[@"style"];
        NSString *state=busy ? phase : !style || style==NSNull.null ? @"idle" : style[@"state"];
        bool invited=packet && packet[@"invite"]!=NSNull.null;
        bool pressed=event.type==Input::press || event.type==Input::touch;
        bool tapped=event.type==Input::release && event.action>=Event::tapHead && event.action<=Event::tapBody;
        // Use the common expression slots. Only the rig can name their textures.
        NSString *command=packet[@"command_id"];
        int face=invited ? -1 : turnFace(packet);
        if (face>=0 && !speaking && (pressed || tapped)) dismissed=command;
        if ([dismissed isEqual:command]) face=-1;
        // Fade back only on an ordinary release of this live reply. Never
        // sample a retired command after expiry, replacement or interruption.
        if (![replyCommand isEqual:command] || busy || invited || pressed || tapped || face>=0)
            blendAt=-1;
        else if (replyFace>=0) {
            blendFrom=replyFace;
            blendAt=t;
        }
        replyCommand=command;
        replyFace=face;
        busy |= face>=0;
        vertical.input(event);
        if (busy || invited || pressed || tapped) {
            clip=nil;
            reaction=nil;
            tap=-2;
        }
        if (!busy && !invited && pressed) {
#ifdef AETHERIA_SIDE_DOCK
            // Earlier float rigs have a greeting pose but no inset arm.
            if (event.action==Event::wave && !hasInsets) { reaction=@"greet"; tap=t; }
#endif
            if (event.action==Event::read) clip=@"primary";
            if (event.action==Event::closeBook) clip=@"secondary";
            if (event.action==Event::stroll) clip=@"stroll";
            cursor=0;
            end=0;
        }
        if (!busy && !invited && (tapped || event.type==Input::touch)) {
            tap=t;
            if (event.action==Event::tapBody) manual=(manual+1)%8;
            reaction=event.action==Event::tapBody ? @"manual" : event.action==Event::tapHead ?
                     @"tapHead" : event.action==Event::tapFace ? @"tapFace" : @"greet";
        }
        if (tapped && !busy && !invited && rig[@"tracks"][@"tap"] &&
            (event.action==Event::tapHead || event.action==Event::tapHand)) {
            clip=@"tap";
            cursor=0;
            end=0;
        }
        bool detailed=rig[@"portrait"]!=nil;
        if (detailed) {
            // No vowel guessing from a reply packet or a timer. Zero and
            // stop are authoritative, including during a transient expression.
            p.articulating=speaking && mouth && isfinite(*mouth);
            double level=p.articulating ? clamp(*mouth,0.,1.) : 0;
            p.open=level;
            p.viseme=level>0 ? (viseme>=2 && viseme<=6 ? viseme : 1) : 0;
            double amount=p.viseme<2 ? 0 : smooth(level/.24);
            double blend=last<0 || !p.viseme ? 1 : 1-exp(-32*max(0.,t-last));
            for (unsigned i=0;i<lips.size();++i) {
                double target=!p.viseme ? double(i==0) :
                    (i==1 ? 1-amount : i==p.viseme ? amount : 0);
                lips[i]+=blend*(target-lips[i]);
                if (abs(lips[i]-target)<.0001) lips[i]=target;
            }
            p.lips=lips;
        }
        if (clip && ![clip isEqual:@"tap"]) {
            NSArray *rows=rig[@"tracks"][clip];
            bool advance=!end || t>=end;
            if (end && advance && ++cursor==rows.count) clip=nil;
            if (clip) {
                NSArray *row=rows[cursor];
                if (advance) end=t+[row[1] doubleValue]*.001;
                p.frameKey=row[0];
                p.mirror=[row[2] boolValue];
                p.travel=advance ? [row[3] doubleValue] : 0;
                if (hasInsets) { salute={}; finOrigin=-1; }
                return;
            }
        }
        if (hasInsets) {
            salute.step(p,t,(tapped && event.action==Event::tapHand) ||
                        (pressed && event.action==Event::wave),waveRequest);
            // Front restarts near neutral after a side/back clip. Face changes
            // leave the loop clock untouched.
            if (finOrigin<0) finOrigin=t;
            p.fin=int(floor(fmod(max(t-finOrigin,0.),1.6)*20))%32;
        }
        if (t>=blink+.16) blink=t+4+arc4random_uniform(5001)*.001;
        if (packet && !invited) {
            bool review=[packet[@"hasPendingReflection"] boolValue];
            auto seq=[packet[@"sequence"] longLongValue];
            if ((review && !reviewing) || ([packet[@"memoryCommittedPulse"] boolValue] && seq!=seen)) nod=t;
            reviewing=review;
            seen=seq;
        }
        if (!packet || invited || p.touch || pressed || tapped || t-nod>=.68) nod=-2;
        double dip=nod>=0 ? pow(sin(M_PI*(t-nod)/.68),2) : 0;
        bool manualFace=[reaction isEqual:@"manual"];
        if (reaction && !manualFace && t-tap<1.05) state=reaction;
        if (invitation>0) state=@"greet";
        NSArray *response=rig[@"states"][state];
        p.face=manualFace && t-tap<4 ? manual : [response[0] intValue];
        if (face>=0) p.face=face;
        if (blendAt>=0) {
            p.previousFace=blendFrom;
            p.faceBlend=1-smooth((t-blendAt)/.18);
            if (!p.faceBlend) blendAt=-1;
        }
        if (detailed && (!p.face || rig[@"eyeAtlases"])) {
            // Fast close, brief contact, slower release. Keep the old
            // full-contact instant for the existing five-second fixture.
            p.blink=smooth((t-blink+.116)/.116)-smooth((t-blink-.034)/.126);
        } else if (!p.face && t>=blink) p.blink=1;
        if (!speaking || detailed) speech=-1;
        else {
            if (speech<0) speech=t;
            p.open=mouth && isfinite(*mouth) ? clamp(*mouth,0.,1.) : .42-.42*cos((t-speech)*19);
        }
        // Integrate the state offsets, never reset the carrier on packet refresh.
        double mix=last<0 ? 1 : 1-exp(-12*(t-last));
        last=t;
        lift+=mix*([response[1] doubleValue]-lift);
        roll+=mix*([response[2] doubleValue]-roll);
        gain+=mix*([response[3] doubleValue]-gain);
        double u=t*2*M_PI/[rig[@"period"] doubleValue];
        p.dy=vertical.sample(.26*sin(u),p.focus,mix);
        double bounce=t-tap<.82 ? sin((t-tap)*10)*exp(-4*(t-tap)) : 0;
        double rise=clamp(bounce*1.6+invitation, -.4, 1.);
        double y=lift-gain*(8*sin(u)+2*sin(2*u-.55))-15*rise+11*dip-4*p.open;
        double degrees=roll+1.4*sin(u-.8)+2.7*p.h+2.2*rise-3*dip;
        double scale=1+.012*p.b+.034*rise-.014*dip+.009*p.open;
        double flex=.76*sin(2*u-.8)+.18*sin(3*u)+.3*p.g+.42*rise;
        // Optional fixed cels own their entire face. Preserve speech, manual
        // expressions and the original tap envelope on both new and old rigs.
        if ([clip isEqual:@"tap"]) {
            NSArray *rows=rig[@"tracks"][clip];
            if (end && t>=end) { ++cursor; end=0; }
            if (cursor>=rows.count) clip=nil;
            else {
                if (!end) end=t+[rows[cursor][1] doubleValue]*.001;
                p.frameKey=rows[cursor][0];
                p.faceBlend=0;
            }
        } else if (rig[@"tracks"][@"left"] && !busy && !invited && (!reaction || t-tap>=4) && !p.face &&
                   !p.faceBlend && !p.blink && p.focus && abs(p.g)>.82) {
            p.frameKey=p.g<0 ? @"left" : @"right";
        }
        p.floating={float(clamp(y,-25.,21.)),float(clamp(degrees,-5.,5.)),
                    float(clamp(scale,.97,1.045)),float(clamp(flex,-1.,1.))};
    }
};
