import Foundation

enum PCONCalendarSupport {
    static var calendar: Calendar {
        var value = Calendar(identifier: .iso8601)
        value.timeZone = TimeZone(identifier: "America/Lima")!
        return value
    }

    static func startOfWeek(_ date: Date) -> Date {
        calendar.dateInterval(of: .weekOfYear, for: date)?.start ?? calendar.startOfDay(for: date)
    }

    static func weekDates(containing date: Date) -> [Date] {
        let start = startOfWeek(date)
        return (0..<7).compactMap { calendar.date(byAdding: .day, value: $0, to: start) }
    }

    struct Period: Hashable { let year: Int; let month: Int }

    static func periods(containing dates: [Date]) -> [Period] {
        var seen: Set<Period> = []
        return dates.compactMap {
            let period = Period(year: calendar.component(.year, from: $0), month: calendar.component(.month, from: $0))
            return seen.insert(period).inserted ? period : nil
        }
    }

    struct Event {
        let id: UUID
        let start: Date
        let end: Date
    }

    struct Block {
        let id: UUID
        let offset: Double
        let height: Double
        let lane: Int
    }

    static func blocks(_ events: [Event], on day: Date, hourHeight: Double) -> [Block] {
        guard hourHeight > 0 else { return [] }
        let start = calendar.startOfDay(for: day)
        guard let end = calendar.date(byAdding: .day, value: 1, to: start) else { return [] }
        let boardHeight = end.timeIntervalSince(start) / 3600 * hourHeight
        var laneEnds: [Date] = []
        return events.sorted {
            $0.start == $1.start ? $0.id.uuidString < $1.id.uuidString : $0.start < $1.start
        }.compactMap { event in
            guard event.start < end, event.end > start, event.end > event.start else { return nil }
            let visibleStart = max(event.start, start)
            let visibleEnd = min(event.end, end)
            let offset = visibleStart.timeIntervalSince(start) / 3600 * hourHeight
            let height = min(max(20, visibleEnd.timeIntervalSince(visibleStart) / 3600 * hourHeight), boardHeight - offset)
            // Short jobs reserve their displayed height so their buttons do not overlap.
            let visualEnd = visibleStart.addingTimeInterval(height / hourHeight * 3600)
            let lane = laneEnds.firstIndex { $0 <= visibleStart } ?? laneEnds.count
            if lane == laneEnds.count { laneEnds.append(visualEnd) } else { laneEnds[lane] = visualEnd }
            return Block(id: event.id, offset: offset, height: height, lane: lane)
        }
    }
}
