import Foundation

@main
struct PCONCalendarRegression {
    static func date(_ value: String) -> Date {
        ISO8601DateFormatter().date(from: value + "-05:00")!
    }

    static func main() {
        let week = PCONCalendarSupport.weekDates(containing: date("2027-01-01T12:00:00"))
        precondition(week.count == 7)
        precondition(week.first == date("2026-12-28T00:00:00"))
        precondition(week.last == date("2027-01-03T00:00:00"))
        let periods = PCONCalendarSupport.periods(containing: week)
        precondition(periods.map(\.year) == [2026, 2027] && periods.map(\.month) == [12, 1])
        precondition(PCONCalendarSupport.startOfWeek(date("2027-01-03T23:59:00")) == week.first)
        let day = date("2026-11-18T00:00:00")
        let overnight = PCONCalendarSupport.Event(id: UUID(), start: date("2026-11-18T23:00:00"), end: date("2026-11-19T02:00:00"))
        let firstDay = PCONCalendarSupport.blocks([overnight], on: day, hourHeight: 44)
        let nextDay = PCONCalendarSupport.blocks([overnight], on: date("2026-11-19T00:00:00"), hourHeight: 44)
        precondition(firstDay.count == 1 && firstDay[0].offset == 23 * 44 && firstDay[0].height == 44)
        precondition(nextDay.count == 1 && nextDay[0].offset == 0 && nextDay[0].height == 88)
        let events = [
            PCONCalendarSupport.Event(id: UUID(), start: date("2026-11-18T08:00:00"), end: date("2026-11-18T10:00:00")),
            PCONCalendarSupport.Event(id: UUID(), start: date("2026-11-18T09:00:00"), end: date("2026-11-18T11:00:00")),
            PCONCalendarSupport.Event(id: UUID(), start: date("2026-11-18T11:00:00"), end: date("2026-11-18T12:00:00")),
        ]
        let blocks = PCONCalendarSupport.blocks(events, on: day, hourHeight: 44)
        precondition(blocks.map(\.lane) == [0, 1, 0])
        let midnightEnd = PCONCalendarSupport.Event(id: UUID(), start: day.addingTimeInterval(-3600), end: day)
        precondition(PCONCalendarSupport.blocks([midnightEnd], on: day, hourHeight: 44).isEmpty)
        let late = PCONCalendarSupport.Event(id: UUID(), start: date("2026-11-18T23:59:00"), end: date("2026-11-19T00:01:00"))
        let lateBlock = PCONCalendarSupport.blocks([late], on: day, hourHeight: 44)[0]
        precondition(lateBlock.height > 0 && lateBlock.offset + lateBlock.height <= 24 * 44)
        let midnight = PCONCalendarSupport.Event(id: UUID(), start: day, end: day.addingTimeInterval(15 * 60))
        let shortBlock = PCONCalendarSupport.blocks([midnight], on: day, hourHeight: 44)[0]
        precondition(shortBlock.offset == 0 && shortBlock.height == 20,
                     "A short midnight activity must start exactly on the zero-hour grid line")
        let morning = PCONCalendarSupport.Event(id: UUID(), start: day.addingTimeInterval(8 * 3600), end: day.addingTimeInterval(21 * 3600))
        let morningBlock = PCONCalendarSupport.blocks([morning], on: day, hourHeight: 44)[0]
        precondition(morningBlock.offset == 8 * 44 && morningBlock.height == 13 * 44,
                     "Fixing short blocks must not move long activities at 08:00")
        print("PCON calendar regression passed: week/year boundaries, month periods, midnight clipping and overlap lanes.")
    }
}
