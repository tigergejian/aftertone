import AppKit
import Foundation
import UniformTypeIdentifiers


func reply(_ value: [String: Any]) {
    // Return one JSON result for the Python server to read
    let data = try! JSONSerialization.data(withJSONObject: value)
    FileHandle.standardOutput.write(data)
    FileHandle.standardOutput.write(Data([10]))
}


do {
    // Read the prepared image path and suggested name without using a shell
    let input = FileHandle.standardInput.readDataToEndOfFile()
    let request = try JSONSerialization.jsonObject(with: input) as? [String: String]
    guard let request = request,
          let sourcePath = request["source"],
          let suggestedName = request["name"],
          let fileFormat = request["format"],
          ["png", "jpg", "webp"].contains(fileFormat) else {
        throw NSError(domain: "Aftertone", code: 1,
                      userInfo: [NSLocalizedDescriptionKey: "The save request is invalid."])
    }
    let source = URL(fileURLWithPath: sourcePath)
    guard FileManager.default.isReadableFile(atPath: source.path) else {
        throw NSError(domain: "Aftertone", code: 2,
                      userInfo: [NSLocalizedDescriptionKey: "The prepared image is unavailable."])
    }

    // AppKit runs in this helper's main thread, separate from the web server
    let previousApp = NSWorkspace.shared.frontmostApplication
    let application = NSApplication.shared
    application.setActivationPolicy(.accessory)
    application.finishLaunching()

    // macOS provides the filename, folder selection and overwrite confirmation
    let panel = NSSavePanel()
    panel.title = "Save image — Aftertone"
    panel.prompt = "Save"
    panel.nameFieldStringValue = suggestedName
    panel.canCreateDirectories = true
    panel.isExtensionHidden = false
    panel.allowsOtherFileTypes = false
    if let contentType = UTType(filenameExtension: fileFormat) {
        panel.allowedContentTypes = [contentType]
    }
    panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory,
                                                  in: .userDomainMask).first
    panel.level = .floating
    application.activate(ignoringOtherApps: true)
    panel.makeKeyAndOrderFront(nil)

    // Cancelling closes the panel without writing an output image
    let response = panel.runModal()
    guard response == .OK, let destination = panel.url else {
        reply(["saved": false, "cancelled": true])
        previousApp?.activate(options: [.activateIgnoringOtherApps])
        exit(0)
    }

    // Keep the file extension consistent with the encoded image format
    let extensionName = destination.pathExtension.lowercased()
    let validExtensions = fileFormat == "jpg" ? ["jpg", "jpeg"] : [fileFormat]
    guard validExtensions.contains(extensionName) else {
        throw NSError(domain: "Aftertone", code: 3,
                      userInfo: [NSLocalizedDescriptionKey: "Choose a filename with the selected image format."])
    }

    // Replace the selected file atomically after macOS has confirmed the location
    let imageData = try Data(contentsOf: source, options: .mappedIfSafe)
    try imageData.write(to: destination, options: .atomic)
    reply(["saved": true, "cancelled": false, "path": destination.path])
    previousApp?.activate(options: [.activateIgnoringOtherApps])
} catch {
    reply(["error": error.localizedDescription])
    exit(1)
}
