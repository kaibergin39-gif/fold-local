// One-shot Apple Vision worker. Document bytes travel through stdin only.
// Exit codes are translated into fixed UI messages by scan.py.
import CoreGraphics
import Foundation
import ImageIO
import Vision

let maxSide = 2560

func renderPage(_ data: Data, number: Int) -> (CGImage, Int) {
    guard let provider = CGDataProvider(data: data as CFData),
          let pdf = CGPDFDocument(provider), !pdf.isEncrypted, pdf.allowsCopying else { exit(2) }
    guard let page = pdf.page(at: number) else { exit(3) }
    let box = page.getBoxRect(.cropBox)
    guard box.width.isFinite, box.height.isFinite, box.width >= 1, box.height >= 1 else { exit(2) }
    let scale = min(3, CGFloat(maxSide) / max(box.width, box.height))
    let rotated = page.rotationAngle % 180 != 0
    let width = Int(((rotated ? box.height : box.width) * scale).rounded())
    let height = Int(((rotated ? box.width : box.height) * scale).rounded())
    guard width > 0, height > 0,
          let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8,
                                  bytesPerRow: 0, space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { exit(2) }
    let rect = CGRect(x: 0, y: 0, width: width, height: height)
    context.setFillColor(gray: 1, alpha: 1)
    context.fill(rect)
    context.concatenate(page.getDrawingTransform(.cropBox, rect: rect, rotate: 0, preserveAspectRatio: true))
    context.drawPDFPage(page)
    guard let image = context.makeImage() else { exit(2) }
    return (image, pdf.numberOfPages)
}

func decodeImage(_ data: Data) -> CGImage {
    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          CGImageSourceGetCount(source) == 1,
          let props = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
          let w = props[kCGImagePropertyPixelWidth] as? Int,
          let h = props[kCGImagePropertyPixelHeight] as? Int else { exit(2) }
    guard (1...12000).contains(w), (1...12000).contains(h), w * h <= 50_000_000 else { exit(4) }
    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: maxSide,
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { exit(2) }
    return image
}

struct Preview: Encodable {
    let pages: Int
    var text = ""
    var uncertain = [Int]()
    private var lineNumber = 0

    init(pages: Int) { self.pages = pages }
    enum CodingKeys: CodingKey { case pages, text, uncertain }

    mutating func append(_ cells: [String], check: Bool) {
        let line = cells.map { $0.split(whereSeparator: \.isNewline).joined(separator: " ") }
            .joined(separator: "\t")
        guard !line.trimmingCharacters(in: .whitespaces).isEmpty else { return }
        if !text.isEmpty { text += "\n" }
        text += line
        if text.utf8.count > 96_000 { exit(6) }
        lineNumber += 1
        if check { uncertain.append(lineNumber) }
    }

    mutating func add(_ document: DocumentObservation.Container) {
        // Vision includes table cells in the full-page text. Replace those
        // observations in reading order instead of duplicating every amount.
        let tables = document.tables
        var tableForLine = [UUID: Int]()
        for (index, table) in tables.enumerated() {
            for row in table.rows {
                for cell in row {
                    for line in cell.content.text.lines { tableForLine[line.uuid] = index }
                }
            }
        }
        var emitted = Set<Int>()
        for line in document.text.lines {
            guard let index = tableForLine[line.uuid] else {
                append([line.transcript], check: line.confidence < 0.85)
                continue
            }
            guard emitted.insert(index).inserted else { continue }
            for (r, row) in tables[index].rows.enumerated() {
                var cells = [String]()
                var check = false
                for (c, cell) in row.enumerated() {
                    let content = cell.content.text
                    if cell.rowRange.count > 1 || cell.columnRange.count > 1 ||
                        content.lines.contains(where: { $0.confidence < 0.85 }) { check = true }
                    // A merged cell can appear more than once in Vision's row grid.
                    cells.append(cell.rowRange.lowerBound == r && cell.columnRange.lowerBound == c
                        ? content.transcript : "")
                }
                append(cells, check: check)
            }
        }
    }
}

let input = FileHandle.standardInput.readDataToEndOfFile()
let page = Int(CommandLine.arguments[1])!
let (image, pages) = input.starts(with: "%PDF-".utf8) ? renderPage(input, number: page) : (decodeImage(input), 1)
var request = RecognizeDocumentsRequest()
request.barcodeDetectionOptions.enabled = false
request.textRecognitionOptions.automaticallyDetectLanguage = true
request.textRecognitionOptions.useLanguageCorrection = false
do {
    var result = Preview(pages: pages)
    for observation in try await request.perform(on: image) {
        result.add(observation.document)
    }
    guard !result.text.isEmpty else { exit(5) }
    guard result.text.unicodeScalars.count <= 24_000 else { exit(6) }
    FileHandle.standardOutput.write(try JSONEncoder().encode(result))
} catch {
    exit(7)
}
