import Foundation

func advance(_ reader: inout Reader, _ movement: inout Movement, _ count: Int) {
  for _ in 0..<count {
    movement.advance(&reader)
    reader.step(loaded:true,blink:0)
  }
}

func interruptions() {
  var reader = Reader(), movement = Movement()
  movement.command(13,&reader)
  advance(&reader,&movement,595)
  let start = reader.cursor
  precondition(movement.squat == 180 && reader.entry == 156 && start.ordinal > 1)
  movement.command(15,&reader)
  movement.advance(&reader)
  precondition(reader.action == .turn && reader.turn == 0)
  print("tick,release,committed,reversals,page,line,point,ordinal,remaining,restores,errors")
  for boundary in 0...996 {
    var r = reader, m = movement
    advance(&r,&m,boundary)
    m.command(17,&r)
    r.receive(.end(r.token-1))
    precondition(r.interaction)
    var closed = false
    for _ in 0..<3600 {
      advance(&r,&m,1)
      closed = closed || r.mode == .hold
      if r.restores == 1 { break }
    }
    let latch = boundary >= 618 ? 1 : 0
    let expected = latch == 0 ? start : Bookmark(page:start.page+1,ordinal:start.ordinal+1,seed:start.seed)
    precondition(r.committed == latch && r.reversals == 1-latch && r.markErrors == 0)
    precondition(r.restores == 1 && r.saved == nil && r.cursor == expected && closed)
    print("\(boundary),\(latch),\(r.committed),\(r.reversals),\(r.cursor.page),\(r.cursor.line),\(r.cursor.point),\(r.cursor.ordinal),\(r.cursor.remaining),\(r.restores),\(r.markErrors)")
    // Explicit undo has the same commitment threshold without a call.
    r = reader; m = movement
    advance(&r,&m,boundary)
    m.command(16,&r)
    var previous = PageTime.location(r.turn)
    var reversing = false
    for _ in 0..<1100 where r.action != .read {
      advance(&r,&m,1)
      let current = PageTime.location(r.turn)
      precondition(current>=0 && Int(current)+1<14)
      if latch==0 {
        precondition(current<9)
        if current<previous { reversing = true }
        if reversing { precondition(current<=previous) }
      } else if r.turn>0 { precondition(current>=previous && current>=9) }
      previous = current
    }
    precondition(previous==0)
    precondition(r.committed == latch && r.reversals == 1-latch && r.cursor == expected)
  }
}

func posture() {
  var r = Reader(), m = Movement(), a = Acting()
  for tick in 0...180 {
    m.command(12,&r)
    advance(&r,&m,tick)
    m.command(10,&r)
    advance(&r,&m,230)
    precondition(m.standing)
  }
  m.command(14,&r)
  advance(&r,&m,400)
  precondition(m.rest == 144)
  for yaw in -12...12 {
    m.resolve(&a,Head(Double(yaw),2.5))
    precondition(m.head == Head(0,-2))
  }
  m.command(17,&r)
  // No delay between releasing cheek pressure and lowering the forearm.
  precondition(m.armDrop == 0)
  var exit = m, probe = r
  for step in 1...84 {
    let before = exit.armDrop
    advance(&probe,&exit,1)
    precondition(exit.armDrop > before && exit.uniforms[1].z == Float(exit.armDrop))
    if step == 1 { precondition(exit.contact < 1) }
    if step == 62 { precondition(exit.armDrop > 0.82) } // F3040
  }
  precondition(exit.armDrop == 1)
  advance(&r,&m,55)
  m.resolve(&a,Head(12,2.5))
  precondition(m.head == Head(0,-2) && m.contact < 0.10)
  advance(&r,&m,100)
  m.resolve(&a,Head(12,2.5))
  precondition(m.rest == 0 && m.head == Head(12,2.5) && m.goal == .sit)
  for boundary in [12,617,618,980,996] {
    m.command(13,&r)
    advance(&r,&m,200)
    m.command(15,&r)
    advance(&r,&m,boundary)
    m.command(14,&r)
    for _ in 0..<1600 {
      advance(&r,&m,1)
      precondition(m.rest == 0 || !r.needPages)
    }
    precondition(m.rest == 144 && r.markErrors == 0)
    m.command(12,&r)
    advance(&r,&m,155)
  }
}

func seatedBookmarkParkAndResume() {
  var r = Reader(), m = Movement()
  m.command(13, &r)
  advance(&r, &m, 540)
  let mark = r.cursor
  precondition(m.squat == 180 && r.entry == 156 && r.canCloseBook)
  r.receive(.call(5))
  advance(&r, &m, 90)
  r.receive(.park)
  m.sample(.sit, &r)
  precondition(!r.needPages && r.hasBookmark && r.canReopenBook && m.goal == .sit)
  advance(&r, &m, 360)
  precondition(r.saved == mark && r.restores == 0)
  m.sample(.read, &r)
  r.receive(.resume)
  for _ in 0..<240 {
    advance(&r, &m, 1)
    if r.restores == 1 { break }
  }
  precondition(r.restores == 1 && r.markErrors == 0 && r.cursor == mark && !r.hasBookmark)
}

posture()
interruptions()
seatedBookmarkParkAndResume()

for interrupted in 0...10 {
  var ramp = QuietRamp()
  let expected: [Float] = [30,30,20,20,15,15,12,12,12,12]
  for hz in expected.prefix(interrupted) { precondition(ramp.next(quiet:true) == hz) }
  precondition(ramp.next(quiet:false) == 60 && ramp.next(quiet:false) == 60)
  for hz in expected { precondition(ramp.next(quiet:true) == hz) }
}
