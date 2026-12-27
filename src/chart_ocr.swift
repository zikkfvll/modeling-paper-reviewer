// Read text and a rotated vertical axis from one locally rendered figure band.
import Foundation
import AppKit
import Vision

guard CommandLine.arguments.count == 2,
      let image = NSImage(contentsOfFile: CommandLine.arguments[1]),
      let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
    exit(2)
}

var words = [[String: Any]]()
for rotated in [false, true] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    request.recognitionLanguages = ["en-US"]
    request.minimumTextHeight = 0.004
    let handler = VNImageRequestHandler(cgImage: cg, orientation: rotated ? .right : .up, options: [:])
    try handler.perform([request])
    for obs in request.results ?? [] {
        guard let candidate = obs.topCandidates(1).first, candidate.confidence >= 0.8 else { continue }
        let rect = obs.boundingBox
        // Return normalized midpoints measured from the top left of the original crop.
        if rotated && !candidate.string.lowercased().contains("failure") { continue }
        words.append(["text": candidate.string, "rotated": rotated,
                      "x": rotated ? 1-rect.midY : rect.midX,
                      "y": rotated ? 1-rect.midX : 1-rect.midY, "confidence": candidate.confidence])
    }
}
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: words))
