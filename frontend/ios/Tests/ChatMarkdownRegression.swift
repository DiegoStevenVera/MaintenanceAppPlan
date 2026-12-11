import Foundation

@main
struct ChatMarkdownRegression {
    static func main() {
        let sample = """
        # Inspección

        **Fecha:** 25/11. *Pendiente.* `EQ-01` [referencia](https://example.invalid)

        1. Inicio
           - Revisar etiqueta

        | Tarea | Estado | Observaciones |
        | --- | --- | --- |
        | **Inspección** | Lista | |
        | | Pendiente | Nota |

        ---

        ```
        | ejemplo literal |
        ```
        """
        let blocks = ChatMarkdown.blocks(sample)
        guard case let .text(title, 1, nil, 0, false) = blocks[0],
              case let .text(body, nil, nil, 0, false) = blocks[1],
              case .text(_, nil, "1.", 1, false) = blocks[2],
              case .text(_, nil, "•", 2, false) = blocks[3],
              case let .table(3, rows) = blocks[4],
              case .rule = blocks[5],
              case let .code(code) = blocks[6] else { fatalError("Unexpected Markdown structure") }
        precondition(String(title.characters) == "Inspección")
        precondition(body.runs.contains { $0.inlinePresentationIntent?.contains(.stronglyEmphasized) == true })
        precondition(body.runs.contains { $0.inlinePresentationIntent?.contains(.emphasized) == true })
        precondition(body.runs.allSatisfy { $0.link == nil })
        precondition(rows.count == 3 && rows[0].header && !rows[1].header)
        precondition(String((rows[1].cells[0] ?? AttributedString()).characters) == "Inspección")
        precondition(String((rows[2].cells[1] ?? AttributedString()).characters) == "Pendiente")
        precondition(code.characters.contains("|"))
        _ = ChatMarkdown.blocks(String(sample.prefix(175)))

        let documentary = ChatMarkdown.blocks(
            "### Conclusiones de SAP\n\n> **Resultado:** Conforme\n\n**Fuente:** Reporte 20"
        )
        guard case .text(_, 3, nil, 0, false) = documentary[0],
              case let .text(quote, nil, nil, _, true) = documentary[1],
              case let .text(reference, nil, nil, 0, false) = documentary[2] else {
            fatalError("Unexpected documentary response formatting")
        }
        precondition(String(quote.characters) == "Resultado: Conforme")
        precondition(quote.runs.contains { $0.inlinePresentationIntent?.contains(.stronglyEmphasized) == true })
        precondition(String(reference.characters) == "Fuente: Reporte 20")
        print("Markdown: encabezado, formato, listas, tabla, código y enlaces no activos.")
    }
}
