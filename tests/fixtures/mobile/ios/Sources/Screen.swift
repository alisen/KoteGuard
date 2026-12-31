import SwiftUI
import Foundation

@main
struct FixtureApp: App {
    var body: some Scene {
        WindowGroup {
            Screen()
        }
    }
}

struct Screen: View {
    private let message = "before"
    var body: some View {
        Text(message)
            .onAppear {
                let documents = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                try! message.write(to: documents.appendingPathComponent("runtime.txt"), atomically: true, encoding: .utf8)
            }
    }
}
