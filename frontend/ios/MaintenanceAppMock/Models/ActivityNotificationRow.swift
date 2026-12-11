import SwiftUI

struct NotificationActivityRow: Codable, Identifiable, Equatable {
    let activity_id: String
    let version_id: String
    var work_order: String
    var name: String
    var location: String
    var started_at: String?
    var ended_at: String?
    var responsible: String
    var description: String
    var final_status: String
    var id: String { activity_id }

    func binding(in rows: Binding<[Self]>) -> Binding<Self> {
        // Controls may outlive their row while SwiftUI removes a reloaded list.
        Binding(
            get: { rows.wrappedValue.first { $0.id == id } ?? self },
            set: { updated in
                guard updated.id == id,
                      let index = rows.wrappedValue.firstIndex(where: { $0.id == id }) else { return }
                rows.wrappedValue[index] = updated
            }
        )
    }
}
