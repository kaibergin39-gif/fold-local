// No access until a single reviewed request arrives on stdin. The helper is
// deliberately limited to local sources, with no Outlook or synced accounts.
import EventKit
import Foundation

struct Selection: Decodable {
    let source: String
    let name: String
    let day: String
}

struct Interval: Encodable {
    let start: Int
    var end: Int
}

struct Titles: Encodable {
    let titles: [String]
    let more: Bool
}

// Restrict both the initial lookup and every returned item. In particular,
// never pass nil or an empty calendar list to an EventKit predicate.
func belongsToSelection(_ calendar: EKCalendar?, _ selected: EKCalendar) -> Bool {
    guard let calendar else { return false }
    return calendar.source?.sourceType == .local && calendar.type == .local &&
        calendar.calendarIdentifier == selected.calendarIdentifier
}

func busyTimes(_ store: EKEventStore, _ list: EKCalendar, _ day: Date, _ end: Date) -> [Interval] {
    let query = store.predicateForEvents(withStart: day, end: end, calendars: [list])
    var ranges: [Interval] = []
    for event in store.events(matching: query) {
        guard belongsToSelection(event.calendar, list),
              event.status != .canceled, event.availability != .free,
              let begin = event.startDate, let stop = event.endDate,
              begin < end, stop > day else { continue }
        let start = Int(floor(max(begin, day).timeIntervalSince(day) / 60))
        let finish = Int(ceil(min(stop, end).timeIntervalSince(day) / 60))
        if finish > start { ranges.append(Interval(start: start, end: finish)) }
    }
    var merged: [Interval] = []
    for interval in ranges.sorted(by: { $0.start < $1.start }) {
        if let prior = merged.last, prior.end >= interval.start {
            merged[merged.count - 1].end = max(prior.end, interval.end)
        } else {
            merged.append(interval)
        }
    }
    return merged
}

func dueTasks(_ store: EKEventStore, _ list: EKCalendar, _ day: Date,
              _ end: Date, _ local: Calendar) async -> Titles {
    let query = store.predicateForIncompleteReminders(
        withDueDateStarting: day.addingTimeInterval(-1), ending: end, calendars: [list])
    let rows: [EKReminder]? = await withCheckedContinuation { result in
        store.fetchReminders(matching: query) { reminders in result.resume(returning: reminders) }
    }
    guard let rows else { exit(6) }
    var names: [String] = []
    for task in rows {
        guard belongsToSelection(task.calendar, list), !task.isCompleted,
              let components = task.dueDateComponents, components.year != nil,
              components.month != nil, components.day != nil, let due = local.date(from: components),
              day <= due, due < end else { continue }
        if names.count == 20 { return Titles(titles: names, more: true) }
        let name = (task.title ?? "").split(whereSeparator: { $0.isWhitespace }).joined(separator: " ")
        names.append(name.isEmpty ? "Untitled reminder" : String(name.prefix(180)))
    }
    return Titles(titles: names, more: false)
}

@main
struct MacImport {
    static func main() async {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard let job = try? JSONDecoder().decode(Selection.self, from: data),
              job.source == "calendar" || job.source == "reminders",
              !job.name.isEmpty else { exit(6) }
        var local = Calendar(identifier: .gregorian)
        local.timeZone = .current
        let dateParts = job.day.split(separator: "-").compactMap { Int($0) }
        guard dateParts.count == 3,
              let day = local.date(from: DateComponents(year: dateParts[0], month: dateParts[1], day: dateParts[2])),
              let end = local.date(byAdding: .day, value: 1, to: day),
              end.timeIntervalSince(day) == 86400 else { exit(5) }
        let store = EKEventStore()
        let events = job.source == "calendar"
        do {
            let allowed = events ? try await store.requestFullAccessToEvents()
                                 : try await store.requestFullAccessToReminders()
            guard allowed else { exit(2) }
        } catch { exit(2) }
        let lists = store.sources.filter { $0.sourceType == .local }
            .flatMap { $0.calendars(for: events ? .event : .reminder) }
            .filter { $0.type == .local && $0.source?.sourceType == .local && $0.title == job.name }
        guard let list = lists.first, lists.count == 1 else { exit(3) }
        let output: Data?
        if events {
            output = try? JSONEncoder().encode(busyTimes(store, list, day, end))
        } else {
            let tasks = await dueTasks(store, list, day, end, local)
            output = try? JSONEncoder().encode(tasks)
        }
        guard let output else { exit(6) }
        FileHandle.standardOutput.write(output)
    }
}
