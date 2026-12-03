import XCTest
@testable import ClevertreeRoom

final class NetworkLocatorTests: XCTestCase {
    func testParseSmbLocator() {
        #if canImport(UIKit) && !os(watchOS)
        let p = ClevertreeSmbClient.parseLocator("smb://nas/Movies/Film.mkv")
        XCTAssertEqual(p?.host, "nas")
        XCTAssertEqual(p?.share, "Movies")
        XCTAssertEqual(p?.path, "/Film.mkv")
        XCTAssertNil(ClevertreeSmbClient.parseLocator("https://x/y"))
        #endif
    }
}
