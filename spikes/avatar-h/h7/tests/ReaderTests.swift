import Foundation

func runReaderChecks() {
  func tick(_ r: inout Reader, _ n: Int) { for _ in 0..<n { r.step(loaded: true, blink: 0) } }
  for boundary in [0, 1, 259, 610, 611, 617, 618, 979, 980, 995] {
    var r = Reader()
    r.receive(.read)
    tick(&r, 222)
    let mark = r.cursor
    r.receive(.turn)
    tick(&r, boundary)
    r.receive(.call(8))
    r.receive(.call(5))
    r.receive(.end(1))
    precondition(r.interaction)
    tick(&r, 2200)
    precondition(r.mode == .hold)
    r.receive(.end(2))
    tick(&r, 450)
    r.receive(.call(9))
    tick(&r, 1900)
    r.receive(.end(3))
    for _ in 0..<2300 {
      tick(&r, 1)
      if r.restores > 0 { break }
    }
    precondition(r.restores == 1 && r.markErrors == 0 && !r.interaction)
    if boundary < 618 {
      precondition(r.cursor == mark && r.committed == 0 && r.reversals == 1)
    } else {
      precondition(r.cursor.page == 2 && r.cursor.line == 0 && r.committed == 1 && r.reversals == 0)
    }
  }
  // Exercise the actual long-run score, including natural blinks,
  // display sampling and an asynchronous atlas handoff.
  var actor = Acting()
  var retired = 0, loaded = false
  var wasReading = false
  var dailyFrames = 0
  for frame in 0..<(1790 * 60) {
    let next = actor.reader.needPages
    for offset in 0...1 {
      Program.stress(2 * frame + offset, &actor.reader)
      actor.step(loaded: loaded)
    }
    if wasReading && !next {
      retired += 1
      dailyFrames = 0
    }
    if !next { dailyFrames += 1 }
    if !wasReading && next && retired > 0 {
      precondition(dailyFrames >= 20)
    }
    wasReading = next
    loaded = next
  }
  precondition(retired == 28 && actor.reader.markErrors == 0)
  precondition(actor.reader.reversals >= 100 && actor.reader.restores >= 100)
  print("stress: 28 complete unload intervals and preserved bookmarks")

  var r = Reader()
  r.receive(.read)
  tick(&r, 156)
  let start = r.cursor
  for _ in 0..<300 { r.step(loaded: true, blink: 0.5) }
  precondition(r.cursor == start)
  tick(&r, 6000)
  precondition(r.cursor.page > 1 && r.cursor.page == 1 + r.committed)
  // H10 Step 5.1: closeAfterPage at page boundary and exact next-6-fixations continuation parity.
  for targetPage in [1, 2] {
    var s = Reader(), ref = Reader()
    s.receive(.read)
    ref.receive(.read)
    tick(&s, 156)
    tick(&ref, 156)
    while s.cursor.page < targetPage {
      tick(&s, 1)
      tick(&ref, 1)
    }
    tick(&s, 180)
    tick(&ref, 180)
    precondition(s.canCloseAfterPage && !s.closeAfterPage)
    s.receive(.closeAfterPage)
    precondition(s.closeAfterPage)
    while !s.hasBookmark {
      tick(&s, 1)
      if s.action == .read { tick(&ref, 1) }
    }
    precondition(!s.closeAfterPage && s.saved?.page == targetPage && s.saved?.atEnd == true)
    while s.mode != .hold { tick(&s, 1) }
    precondition(s.canReopenBook && !s.canCloseBook)
    s.receive(.end(s.token))
    while s.restores == 0 { tick(&s, 1) }
    precondition(s.markErrors == 0 && s.cursor == ref.cursor && s.cursor.atEnd)
    var sNext = [Bookmark](), refNext = [Bookmark]()
    var lastS = s.cursor.ordinal, lastRef = ref.cursor.ordinal
    while sNext.count < 6 {
      tick(&s, 1)
      if s.cursor.ordinal != lastS { sNext.append(s.cursor); lastS = s.cursor.ordinal }
    }
    while refNext.count < 6 {
      tick(&ref, 1)
      if ref.cursor.ordinal != lastRef { refNext.append(ref.cursor); lastRef = ref.cursor.ordinal }
    }
    precondition(sNext == refNext && s.committed == targetPage)
  }

  // H10 Step 5.1: full-body seated park / repeated call while parked / resume / abandon checks.
  var seated = Reader()
  seated.receive(.read)
  tick(&seated, 520)
  let expectedMark = seated.cursor
  seated.receive(.call(5))
  tick(&seated, 84)
  seated.receive(.park)
  precondition(!seated.needPages && seated.hasBookmark && seated.canReopenBook)
  tick(&seated, 600)
  seated.receive(.call(2))
  precondition(!seated.needPages && seated.saved == expectedMark && seated.canReopenBook)
  seated.receive(.resume)
  precondition(seated.needPages && seated.entry == 156 && seated.action == .seek)
  while seated.restores == 0 { tick(&seated, 1) }
  precondition(seated.markErrors == 0 && seated.cursor == expectedMark && !seated.hasBookmark)
  seated.receive(.call(5))
  seated.receive(.park)
  seated.receive(.abandon)
  precondition(!seated.hasBookmark && !seated.canReopenBook && !seated.interaction)
  print(
    "reader: recall through step 617, release, single landing, stale tokens, restart, natural reading, H10 park/resume OK"
  )
}
