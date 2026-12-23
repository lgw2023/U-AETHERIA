import Foundation

// Only W1 has a stop take. Finish the complementary phase before exiting W2.
struct Journey {
  var queued = 0, stopping = false, touring = false, moving = false
  var distance = 0.0
  var last = 0.0

  mutating func advance(_ x:Double) {
    if moving { distance += x-last }
    last = x
  }

  mutating func next(_ edge:Int) -> Int? {
    last = 0
    switch edge {
    case 8: return 9
    case 10,14: return edge + (stopping ? 3 : 1)
    case 11,15: return edge+1
    case 12,16: return stopping || touring ? edge+1 : edge-1
    default: return nil
    }
  }
}

extension Journey {
  // Each delivery contains three contacts. Use the next W1, including
  // the internal contact, instead of waiting for two whole movies.
  func exit(_ edge:Int, _ prior:Int, _ wanted:Int) -> Int? {
    guard stopping else { return nil }
    let gate:Int
    switch edge {
    case 11: gate = 47
    case 12,16: gate = 23
    case 15: gate = 50
    default: return nil
    }
    return prior < gate && wanted >= gate ? gate : nil
  }
}
