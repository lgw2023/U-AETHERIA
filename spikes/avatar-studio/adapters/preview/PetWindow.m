#import "PetWindow.h"

static NSRect rect(NSArray *a){
    return NSMakeRect([a[0] doubleValue],[a[1] doubleValue],[a[2] doubleValue],[a[3] doubleValue]);
}
static NSPoint fit(NSRect frame,NSRect screen){
    return NSMakePoint(MAX(NSMinX(screen),MIN(NSMaxX(screen)-NSWidth(frame),NSMinX(frame))),
                       MAX(NSMinY(screen),MIN(NSMaxY(screen)-NSHeight(frame),NSMinY(frame))));
}
static BOOL inPanel(NSPoint p,NSRect r){
    if(!NSPointInRect(p,r))return NO;
    CGFloat x=MAX(0,fabs(p.x-NSMidX(r))-NSWidth(r)/2+14);
    CGFloat y=MAX(0,fabs(p.y-NSMidY(r))-NSHeight(r)/2+14);
    return x*x+y*y<=196;
}
@implementation PetWindow {
    NSRect canvas,controls;
    NSString *zone;
    BOOL nearby;
    NSPoint previous;
    NSTimeInterval sent;
    NSInteger edge;
    NSData *bits;
    NSInteger width,height;
    NSPoint focus,extent;
    NSPoint lastRoot,residue,down,origin,unit;
    BOOL dragging,awaitingDrop;
}
- (BOOL)canBecomeKeyWindow {return YES;}
- (void)cancelHold {
    if(_holding&&self.input)self.input(@"cancel",0,0);
    _holding=dragging=awaitingDrop=NO;
}
- (void)setSolo:(BOOL)solo {
    [self cancelHold];_solo=solo;
    bits=nil;residue=NSZeroPoint;zone=nil;nearby=NO;edge=NSIntegerMax;controls=NSZeroRect;
    [self routePointer];
}
- (void)place:(NSPoint)p screen:(NSScreen *)screen {
    NSRect frame=self.frame;
    frame.origin=p;
    NSPoint q=fit(frame,(screen?:NSScreen.mainScreen).visibleFrame);
    if(!NSEqualPoints(q,self.frame.origin))[self setFrameOrigin:q];
}
- (void)fitScreen {
    [self place:self.frame.origin screen:self.screen];
}
- (void)acceptFrame:(NSDictionary *)frame {
    if(!_solo)return;
    for(NSString *key in @[@"size",@"root",@"focus",@"extent"]){
        NSArray *pair=frame[key];
        if(![pair isKindOfClass:NSArray.class]||pair.count!=2)return;
        for(id n in pair)if(![n isKindOfClass:NSNumber.class]||!isfinite([n doubleValue]))return;
    }
    CGFloat W=[frame[@"size"][0] doubleValue],H=[frame[@"size"][1] doubleValue];
    NSPoint aim=NSMakePoint([frame[@"focus"][0] doubleValue],[frame[@"focus"][1] doubleValue]);
    NSPoint area=NSMakePoint([frame[@"extent"][0] doubleValue],[frame[@"extent"][1] doubleValue]);
    if(W<1||H<1||W>8192||H>8192||aim.x<0||aim.x>1||aim.y<0||aim.y>1||
       area.x<=0||area.x>1.000001||area.y<=0||area.y>1.000001)return;
    NSRect box=rect(frame[@"rect"]);
    NSInteger w=[frame[@"w"] integerValue],h=[frame[@"h"] integerValue];
    if(w<1||h<1||w>2048||h>2048||!isfinite(NSWidth(box))||!isfinite(NSHeight(box))||
       fabs(NSWidth(box)-w)>1||fabs(NSHeight(box)-h)>1||NSMaxX(box)>NSWidth(self.contentView.bounds)+1)return;
    NSData *mask=[[NSData alloc] initWithBase64EncodedString:frame[@"mask"] options:0];
    if(mask.length!=(w*h+7)/8)return;
    NSPoint root=NSMakePoint([frame[@"root"][0] doubleValue],[frame[@"root"][1] doubleValue]);
    if(!isfinite(root.x)||!isfinite(root.y))return;
    if([frame[@"rebase"] boolValue]){awaitingDrop=NO;residue=NSZeroPoint;}
    else if(bits&&!_holding&&!awaitingDrop){
        // Accumulate fractional points, never the overshoot at a screen edge.
        CGFloat dx=(root.x-lastRoot.x)*box.size.width/W+residue.x;
        CGFloat dy=(lastRoot.y-root.y)*box.size.height/H+residue.y;
        CGFloat scale=self.backingScaleFactor;
        NSPoint delta=NSMakePoint(round(dx*scale)/scale,round(dy*scale)/scale);
        residue=NSMakePoint(dx-delta.x,dy-delta.y);
        NSPoint p=self.frame.origin;
        [self place:NSMakePoint(p.x+delta.x,p.y+delta.y) screen:self.screen];
    }
    focus=aim;extent=area;
    lastRoot=root;bits=mask;width=w;height=h;canvas=box;
    controls=rect(frame[@"tray"]);
    [self routePointer];
}
// Convert from window base coordinates (bottom up) to CSS points (top down).
- (NSPoint)client:(NSPoint)p {
    return NSMakePoint(p.x,NSHeight(self.contentView.bounds)-p.y);
}
- (BOOL)ink:(NSPoint)p {
    if(!bits||!NSPointInRect(p,canvas))return NO;
    NSInteger x=floor((p.x-NSMinX(canvas))*width/NSWidth(canvas));
    NSInteger y=floor((p.y-NSMinY(canvas))*height/NSHeight(canvas));
    NSInteger k=y*width+x;
    return k>=0&&k<width*height&&(((const uint8_t *)bits.bytes)[k>>3]&(1<<(k&7)));
}
- (BOOL)passes:(NSPoint)p {
    if(!_solo||!bits||_holding||self.attachedSheet||p.y<0)return NO;
    return !inPanel(p,controls)&&![self ink:p];
}
- (void)track:(NSPoint)p {
    if(_holding||!self.input)return;
    // Share only relative offsets near the face. Never log global pointer
    // coordinates. Coalesce motion before crossing the WebKit bridge.
    CGFloat x=(p.x-NSMinX(canvas)-NSWidth(canvas)*focus.x)/(NSWidth(canvas)*extent.x*.46);
    CGFloat y=(p.y-NSMinY(canvas)-NSHeight(canvas)*focus.y)/(NSHeight(canvas)*extent.y*.54);
    NSTimeInterval now=NSProcessInfo.processInfo.systemUptime;
    if(hypot(x,y)<=(nearby?1.1:1)&&!inPanel(p,controls)){
        if(!nearby||(now-sent>=.033&&hypot(x-previous.x,y-previous.y)>.018)){
            nearby=YES;sent=now;previous=NSMakePoint(x,y);
            self.input(@"near",x,y);
        }
    }else if(nearby){
        nearby=NO;self.input(@"far",0,0);
    }
    NSString *next=inPanel(p,controls)?@"bar":[self ink:p]?@"ink":@"outside";
    if(![zone isEqual:next]){
        zone=next;
        self.input(zone,0,0);
    }
}
- (void)routePointer {
    BOOL ignore=_unattended;
    if(_solo&&bits){
        NSRect safe=(self.screen?:NSScreen.mainScreen).visibleFrame;
        CGFloat left=NSMinX(self.frame)-NSMinX(safe),right=NSMaxX(safe)-NSMaxX(self.frame);
        NSInteger inward=MIN(left,right)<100?(left<right?1:-1):0;
        if(self.input&&edge!=inward){edge=inward;self.input(@"edge",edge,0);}
        if(!_unattended){
            NSPoint p=[self client:[self convertPointFromScreen:NSEvent.mouseLocation]];
            ignore=[self passes:p];
            if(!self.attachedSheet)[self track:p];
        }
    }
    if(self.ignoresMouseEvents!=ignore)self.ignoresMouseEvents=ignore;
}
- (void)sendEvent:(NSEvent *)event {
    if(_solo&&self.input){
        NSPoint local=event.locationInWindow;
        if((event.type==NSEventTypeRightMouseDown||
           (event.type==NSEventTypeLeftMouseDown&&(event.modifierFlags&NSEventModifierFlagControl)))&&
           [self ink:[self client:local]]){
            self.input(@"menu",0,0);return;
        }
        if(event.type==NSEventTypeLeftMouseDown&&[self ink:[self client:local]]){
            [self track:[self client:local]];
            _holding=YES;dragging=NO;
            down=[self convertPointToScreen:local];origin=self.frame.origin;
            NSPoint p=[self client:local];
            unit=NSMakePoint((p.x-NSMinX(canvas))/NSWidth(canvas),(p.y-NSMinY(canvas))/NSHeight(canvas));
            self.input(@"hold",0,0);return;
        }
        if(_holding&&(event.type==NSEventTypeLeftMouseDragged||event.type==NSEventTypeLeftMouseUp)){
            NSPoint now=[self convertPointToScreen:local];
            CGFloat dx=now.x-down.x,dy=now.y-down.y;
            if(hypot(dx,dy)>=4)dragging=YES;
            if(dragging){
                NSScreen *screen=self.screen;
                for(NSScreen *s in NSScreen.screens)if(NSPointInRect(now,s.frame)){screen=s;break;}
                [self place:NSMakePoint(origin.x+dx,origin.y+dy) screen:screen];
            }
            if(event.type==NSEventTypeLeftMouseUp){
                _holding=NO;awaitingDrop=dragging;
                self.input(dragging?@"drop":@"tap",unit.x,unit.y);
                dragging=NO;[self routePointer];
            }
            return;
        }
    }
    [super sendEvent:event];
}
// Test events stay inside this window, even when the test is behind another app.
- (void)inject:(NSEventType)type point:(NSPoint)p {
    NSEvent *event=[NSEvent mouseEventWithType:type location:[self convertPointFromScreen:p]
      modifierFlags:0 timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:self.windowNumber
      context:nil eventNumber:1 clickCount:1 pressure:1];
    [self sendEvent:event];
}
- (NSDictionary *)probeAtSecond:(NSInteger)second underlay:(NSWindow *)underlay {
    if(!bits)return @{};
    NSPoint body=NSMakePoint(NSMidX(canvas),NSMinY(canvas)+NSHeight(canvas)*focus.y);
    for(int i=0;i<width&&![self ink:body];i++)body.x=NSMinX(canvas)+i+.5;
    NSPoint clear=NSMakePoint(NSMinX(canvas)+3,body.y);
    NSPoint bar=NSMakePoint(NSMidX(canvas),NSMaxY(canvas)+22);
    BOOL visible=!NSIsEmptyRect(controls);
    // Simulate window selection, then actually deliver a local click below.
    // Neither visible test window ever accepts system mouse input.
    if([self passes:clear]){
        NSPoint spot=[self convertPointToScreen:[self client:clear]];
        [underlay sendEvent:[NSEvent mouseEventWithType:NSEventTypeLeftMouseDown
          location:[underlay convertPointFromScreen:spot] modifierFlags:0
          timestamp:NSProcessInfo.processInfo.systemUptime windowNumber:underlay.windowNumber
          context:nil eventNumber:1 clickCount:1 pressure:1]];
    }
    NSPoint old=self.frame.origin;
    NSString *event=@"none";
    NSInteger phase=second%180;
    if(phase>=52&&phase<=55){
        CGFloat dx=phase<54?-.31:.31;
        [self track:NSMakePoint(NSMidX(canvas)+dx*NSWidth(canvas),NSMinY(canvas)+(dx<0?.28:.53)*NSHeight(canvas))];
    }else if(phase==7||phase==18)[self track:body];
    else if(phase>=8&&phase<=10)[self track:bar];
    else [self track:NSMakePoint(-80,0)];
    if(phase==18)[self inject:NSEventTypeRightMouseDown point:[self convertPointToScreen:[self client:body]]];
    if(phase==2||phase==6||phase==14||phase==36||phase==17||phase==49){
        BOOL drag=phase==6||phase==14||phase==17;
        NSPoint p=[self convertPointToScreen:[self client:body]];
        NSPoint end=NSMakePoint(p.x+(drag?(phase==14?1e5:phase==17?-320:64):1),p.y+(drag?(phase==14?1e5:-36):1));
        if(![self ink:body])exit(38);
        [self inject:NSEventTypeLeftMouseDown point:p];
        [self inject:NSEventTypeLeftMouseDragged point:end];
        [self inject:NSEventTypeLeftMouseUp point:end];
        [self track:NSMakePoint(-80,0)];
        event=drag?@"drop":@"tap";
    }
    NSRect frame=self.frame;
    return @{@"event":event,@"from":@[@(old.x),@(old.y)],@"window":@[@(frame.origin.x),@(frame.origin.y)],
             @"inside":@(NSContainsRect(self.screen.visibleFrame,frame)),@"clear":@([self passes:clear]),
             @"ink":@([self ink:body]&&![self passes:body]),@"controls":@([self passes:bar]!=visible),@"panel":@(visible),@"trayHeight":@(NSHeight(controls)),
             @"root":@[@(lastRoot.x),@(lastRoot.y)],@"size":@[@(NSWidth(canvas)),@(NSHeight(canvas))]};
}
@end
