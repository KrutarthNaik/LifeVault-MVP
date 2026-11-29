import 'package:flutter_test/flutter_test.dart';
import 'package:lifevault_mobile/integrations/native_calendar.dart';

void main() {
  group('IcsCodec', () {
    test('round-trips timed event fields, alarms and recurrence', () {
      final original = CalendarItem(
        title: 'Review, Q4; planning',
        start: DateTime.utc(2026, 12, 1, 9, 30),
        end: DateTime.utc(2026, 12, 1, 10, 30),
        description: 'Line one\nLine two',
        location: 'Room 4, North',
        url: 'https://example.test/meeting',
        recurrenceRule: 'FREQ=WEEKLY;COUNT=4',
        reminders: const [Duration(minutes: 15)],
      );

      final parsed = IcsCodec.parse(IcsCodec.exportItems([original])).single;

      expect(parsed.title, original.title);
      expect(parsed.start.toUtc(), original.start);
      expect(parsed.end.toUtc(), original.end);
      expect(parsed.description, original.description);
      expect(parsed.location, original.location);
      expect(parsed.url, original.url);
      expect(parsed.recurrenceRule, original.recurrenceRule);
      expect(parsed.reminders, original.reminders);
    });

    test('round-trips floating all-day event dates', () {
      final original = CalendarItem(
        title: 'Birthday',
        start: DateTime(2026, 12, 1),
        end: DateTime(2026, 12, 2),
        isAllDay: true,
      );
      final parsed = IcsCodec.parse(IcsCodec.exportItems([original])).single;
      expect(parsed.isAllDay, isTrue);
      expect(parsed.start.year, 2026);
      expect(parsed.start.month, 12);
      expect(parsed.start.day, 1);
      expect(parsed.end.day, 2);
    });

    test('rejects missing calendar envelope and invalid event dates', () {
      expect(() => IcsCodec.parse('SUMMARY:orphan'), throwsFormatException);
      expect(
        () => IcsCodec.parse('BEGIN:VCALENDAR\nBEGIN:VEVENT\nSUMMARY:X\nEND:VEVENT\nEND:VCALENDAR'),
        throwsFormatException,
      );
      expect(
        () => IcsCodec.parse('BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART;VALUE=DATE:20260230\nDTEND;VALUE=DATE:20260301\nEND:VEVENT\nEND:VCALENDAR'),
        throwsFormatException,
      );
    });
  });

  test('duplicate detection catches existing and repeated imported events', () {
    final event = CalendarItem(
      title: 'Meeting',
      start: DateTime.utc(2026, 12, 1, 9),
      end: DateTime.utc(2026, 12, 1, 10),
      location: 'Office',
    );
    final same = CalendarItem(
      title: 'meeting',
      start: DateTime.utc(2026, 12, 1, 9),
      end: DateTime.utc(2026, 12, 1, 10),
      location: 'office',
    );
    final duplicates = NativeCalendarIntegration.duplicatesAgainst([event, same], [event]);
    expect(duplicates.keys, containsAll([0, 1]));
  });
}
