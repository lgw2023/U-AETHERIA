import XCTest

final class BrowseTests: XCTestCase {
  func testBrowse() throws {
    for (fixture, expected) in [
      ("expired", "本次查找已结束：输入已过期。"),
      ("missing", "无法查找：缺少测试输入。"),
      ("damaged", "无法查找：测试输入已损坏。"),
      ("valid", "正在查找"),
    ] {
      let app = XCUIApplication()
      app.launchEnvironment["IOS13_INPUT"] = fixture
      app.launch()
      let find = app.buttons["查找验证用 Mac"]
      XCTAssertTrue(find.waitForExistence(timeout: 8))
      find.tap()
      XCTAssertTrue(app.staticTexts[expected].waitForExistence(timeout: 4), fixture)
      XCTAssertEqual(app.state, .runningForeground)
      if fixture == "valid" {
        app.buttons["取消查找"].tap()
        XCTAssertTrue(app.staticTexts["已取消"].waitForExistence(timeout: 4))
      }
      app.terminate()
    }
  }
}
