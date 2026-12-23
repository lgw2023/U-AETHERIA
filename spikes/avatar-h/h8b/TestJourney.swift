@main struct TestJourney {
  static func main() {
    for start in [10,14] {
      var route = Journey()
      var edge = start
      for i in 0..<100 {
        edge = route.next(edge)!
        precondition(edge == start+1+i%2)
      }
      for phase in 0...2 {
        for frame in 0..<72 {
          var stop = Journey()
          stop.stopping = true
          var current = start+phase
          for n in frame..<216 {
            if stop.exit(current,n%72-1,n%72) != nil { current = start+3; break }
            if n%72==71 { current = stop.next(current)! }
            if current == start+3 { break }
          }
          precondition(current == start+3 && stop.next(current)==nil)
        }
      }
    }
    var route = Journey()
    precondition(route.next(8)==9 && route.next(9)==nil)
    route.advance(42)
    route.moving = true
    route.advance(50)
    precondition(route.distance==8)
  }
}
