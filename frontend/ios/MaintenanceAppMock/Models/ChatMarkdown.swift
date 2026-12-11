import Foundation

enum ChatMarkdown {
    enum Block {
        case text(AttributedString, heading: Int?, marker: String?, depth: Int, quoted: Bool)
        case code(AttributedString)
        case rule
        case table(columns: Int, rows: [Row])
    }

    struct Row {
        var header: Bool
        var cells: [Int: AttributedString] = [:]
    }

    static func blocks(_ source: String) -> [Block] {
        guard var parsed = try? AttributedString(markdown: source) else {
            return [.text(AttributedString(source), heading: nil, marker: nil, depth: 0, quoted: false)]
        }
        // Model output is untrusted text; no navigation or remote resources.
        parsed.link = nil
        var groups: [(intent: PresentationIntent?, text: AttributedString)] = []
        for run in parsed.runs {
            let intent = run.presentationIntent
            var text = AttributedString(parsed[run.range])
            text.presentationIntent = nil
            if groups.last?.intent == intent, !groups.isEmpty {
                groups[groups.count - 1].text += text
            } else {
                groups.append((intent, text))
            }
        }
        var blocks: [Block] = []
        var tableID: Int?
        var rowID: Int?
        var printedItems = Set<Int>()
        for group in groups {
            let components = group.intent?.components ?? []
            if let table = components.first(where: { if case .table = $0.kind { true } else { false } }),
               case .table(let columns) = table.kind,
               let leaf = components.first, case .tableCell(let column) = leaf.kind,
               let row = components.dropFirst().first {
                if tableID != table.identity {
                    blocks.append(.table(columns: columns.count, rows: []))
                    tableID = table.identity
                    rowID = nil
                }
                guard case .table(let count, var rows) = blocks.removeLast() else { continue }
                if rowID != row.identity {
                    let isHeader: Bool
                    if case .tableHeaderRow = row.kind { isHeader = true } else { isHeader = false }
                    rows.append(Row(header: isHeader))
                    rowID = row.identity
                }
                rows[rows.count - 1].cells[column] = group.text
                blocks.append(.table(columns: count, rows: rows))
                continue
            }
            tableID = nil
            switch components.first?.kind {
            case .thematicBreak: blocks.append(.rule)
            case .codeBlock: blocks.append(.code(group.text))
            default:
                let heading: Int?
                if case .header(let level) = components.first?.kind { heading = level } else { heading = nil }
                let items = components.enumerated().filter {
                    if case .listItem = $0.element.kind { true } else { false }
                }
                var marker: String?
                if let item = items.first, case .listItem(let ordinal) = item.element.kind,
                   printedItems.insert(item.element.identity).inserted {
                    if case .orderedList = components.dropFirst(item.offset + 1).first?.kind {
                        marker = "\(ordinal)."
                    } else {
                        marker = "•"
                    }
                }
                let quoted = components.contains { if case .blockQuote = $0.kind { true } else { false } }
                blocks.append(.text(group.text, heading: heading, marker: marker,
                                    depth: items.count, quoted: quoted))
            }
        }
        return blocks
    }
}
