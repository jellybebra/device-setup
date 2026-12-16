import Foundation
import CoreGraphics

struct Window: Encodable {
    let id: Int
    let app: String
    let pid: Int
    let x, y, width, height: Double
}

guard let entries = CGWindowListCopyWindowInfo(
    [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
) as? [[String: Any]] else {
    FileHandle.standardError.write(Data("No graphical session\n".utf8))
    exit(1)
}

let windows = entries.compactMap { row -> Window? in
    guard row[kCGWindowLayer as String] as? Int == 0,
          let id = row[kCGWindowNumber as String] as? Int,
          let app = row[kCGWindowOwnerName as String] as? String,
          let pid = row[kCGWindowOwnerPID as String] as? Int,
          let rect = row[kCGWindowBounds as String] as? [String: Double],
          let x = rect["X"], let y = rect["Y"],
          let w = rect["Width"], let h = rect["Height"],
          w > 0, h > 0 else { return nil }
    return Window(id: id, app: app, pid: pid, x: x, y: y, width: w, height: h)
}
FileHandle.standardOutput.write(try JSONEncoder().encode(windows))
