import SwiftUI

@main
struct NotificationRowBindingRegression {
    static func row(_ id: String) -> NotificationActivityRow {
        NotificationActivityRow(activity_id: id, version_id: "v1", work_order: "OT-1",
            name: id, location: "Patio", started_at: nil, ended_at: nil,
            responsible: "Responsable", description: "Inspección", final_status: "Operativo")
    }

    static func main() {
        let first = row("first")
        let second = row("second")
        var rows = [first, second]
        let collection = Binding(get: { rows }, set: { rows = $0 })
        let retained = second.binding(in: collection)

        retained.name.wrappedValue = "Editado"
        precondition(rows[1].name == "Editado", "Existing row must remain editable")

        rows.reverse()
        retained.work_order.wrappedValue = "OT-2"
        precondition(rows[0].work_order == "OT-2", "Reordering must follow identity, not index")
        precondition(rows[1] == first, "A different activity must not be edited")

        rows = []
        precondition(retained.wrappedValue == second, "Removed controls need a safe read during teardown")
        retained.name.wrappedValue = "Late keyboard callback"
        precondition(rows.isEmpty, "Late callbacks must not resurrect removed activities")

        rows = [first]
        retained.location.wrappedValue = "Late update"
        precondition(rows == [first], "Replaced collections must not receive stale writes")

        var replacement = second
        replacement.name = "Actualizado desde servidor"
        rows = [replacement, first]
        precondition(retained.name.wrappedValue == replacement.name, "Reloaded rows must provide current data")

        for _ in 0..<1000 {
            rows = []
            _ = retained.name.wrappedValue
            retained.name.wrappedValue = "Ignored"
            rows = [first, second]
            retained.name.wrappedValue = "Valid edit"
            precondition(rows[1].name == "Valid edit")
        }
        print("Notification row binding regression: passed (edit, reorder, removal, replacement, 1000 reloads).")
    }
}
