// Local macOS Vision OCR. Receives PDF page numbers, returns text only over stdout.
// Never writes page images, starts a browser, or contacts a service.
import Foundation
import AppKit
import PDFKit
import Vision

guard CommandLine.arguments.count >= 3,
      let pdf = PDFDocument(url: URL(fileURLWithPath: CommandLine.arguments[1])) else {
    exit(2)
}
var results = [String: String]()
for arg in CommandLine.arguments.dropFirst(2) {
    autoreleasepool {
        guard let pageNumber = Int(arg), pageNumber > 0, pageNumber <= pdf.pageCount,
              let page = pdf.page(at: pageNumber - 1) else { return }
        let box = page.bounds(for: .cropBox)
        guard box.width > 0 && box.height > 0 else { return }
        let scale = 1830.0 / max(box.width, box.height)
        let size = NSSize(width: box.width*scale, height: box.height*scale)
        let image = page.thumbnail(of: size, for: .cropBox)
        guard let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = false
        request.recognitionLanguages = ["en-US", "zh-Hans"]
        do {
            try VNImageRequestHandler(cgImage:cg,options:[:]).perform([request])
            let lines = (request.results ?? []).compactMap { obs -> String? in
                guard let candidate = obs.topCandidates(1).first, candidate.confidence > 0.38 else {return nil}
                return candidate.string
            }
            if !lines.isEmpty { results[arg] = lines.joined(separator:"\n") }
        } catch {
            return
        }
    }
}
let payload = try JSONSerialization.data(withJSONObject:results,options:[.sortedKeys])
FileHandle.standardOutput.write(payload)
