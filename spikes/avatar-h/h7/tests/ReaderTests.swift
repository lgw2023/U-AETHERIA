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
  var r = Reader()
  r.receive(.read)
  tick(&r, 156)
  let start = r.cursor
  for _ in 0..<300 { r.step(loaded: true, blink: 0.5) }
  precondition(r.cursor == start)
  tick(&r, 6000)
  precondition(r.cursor.page > 1 && r.cursor.page == 1 + r.committed)
  print(
    "reader: recall through step 617, release, single landing, stale tokens, restart, natural reading OK"
  )
}
