import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:device_calendar_plus/device_calendar_plus.dart' as native;

class CalendarItem {
  const CalendarItem({
    required this.title,
    required this.start,
    required this.end,
    this.calendarId,
    this.description,
    this.location,
    this.url,
    this.timeZone,
    this.isAllDay = false,
    this.recurrenceRule,
    this.reminders = const [],
  });

  final String title;
  final DateTime start;
  final DateTime end;
  final String? calendarId;
  final String? description;
  final String? location;
  final String? url;
  final String? timeZone;
  final bool isAllDay;
  final String? recurrenceRule;
  final List<Duration> reminders;

  String get duplicateKey => sha256
      .convert([
        title.trim().toLowerCase(),
        start.toIso8601String(),
        end.toIso8601String(),
        (location ?? '').trim().toLowerCase(),
      ].join('\u0000').codeUnits)
      .toString();
}

/// Small RFC 5545 interchange codec for fields supported by the native API.
/// Unsupported properties are ignored; malformed event dates are rejected.
class IcsCodec {
  static String exportItems(List<CalendarItem> items) {
    final lines = <String>[
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      'PRODID:-//LifeVault//Native Calendar Backup//EN',
      'CALSCALE:GREGORIAN',
    ];
    for (final item in items) {
      lines.add('BEGIN:VEVENT');
      lines.add('UID:${item.duplicateKey}@lifevault');
      lines.add('DTSTAMP:${_formatDate(DateTime.now().toUtc())}');
      lines.add(item.isAllDay
          ? 'DTSTART;VALUE=DATE:${_formatDate(item.start, dateOnly: true)}'
          : item.timeZone == null
              ? 'DTSTART:${_formatDate(item.start.toUtc())}'
              : 'DTSTART;TZID=${item.timeZone}:${_formatDate(item.start, includeUtc: false)}');
      lines.add(item.isAllDay
          ? 'DTEND;VALUE=DATE:${_formatDate(item.end, dateOnly: true)}'
          : item.timeZone == null
              ? 'DTEND:${_formatDate(item.end.toUtc())}'
              : 'DTEND;TZID=${item.timeZone}:${_formatDate(item.end, includeUtc: false)}');
      lines.add('SUMMARY:${_escape(item.title)}');
      if ((item.description ?? '').isNotEmpty) lines.add('DESCRIPTION:${_escape(item.description!)}');
      if ((item.location ?? '').isNotEmpty) lines.add('LOCATION:${_escape(item.location!)}');
      if ((item.url ?? '').isNotEmpty) lines.add('URL:${_escape(item.url!)}');
      if ((item.recurrenceRule ?? '').isNotEmpty) lines.add('RRULE:${item.recurrenceRule}');
      for (final reminder in item.reminders) {
        final minutes = reminder.inMinutes;
        if (minutes <= 0) continue;
        lines.addAll(['BEGIN:VALARM', 'ACTION:DISPLAY', 'TRIGGER:-PT${minutes}M', 'DESCRIPTION:${_escape(item.title)}', 'END:VALARM']);
      }
      lines.add('END:VEVENT');
    }
    lines.add('END:VCALENDAR');
    return '${lines.map(_fold).join('\r\n')}\r\n';
  }

  static List<CalendarItem> parse(String input) {
    final unfolded = input.replaceAll(RegExp(r'\r?\n[ \t]'), '').split(RegExp(r'\r?\n'));
    if (!unfolded.any((line) => line.toUpperCase() == 'BEGIN:VCALENDAR') ||
        !unfolded.any((line) => line.toUpperCase() == 'END:VCALENDAR')) {
      throw const FormatException('Invalid ICS calendar envelope');
    }
    final result = <CalendarItem>[];
    Map<String, String>? props;
    final alarms = <Duration>[];
    var inAlarm = false;
    for (final line in unfolded) {
      final upper = line.toUpperCase();
      if (upper == 'BEGIN:VEVENT') { props = {}; alarms.clear(); continue; }
      if (upper == 'BEGIN:VALARM') { inAlarm = true; continue; }
      if (upper == 'END:VALARM') { inAlarm = false; continue; }
      if (props == null) continue;
      if (upper == 'END:VEVENT') {
        final start = _date(props['DTSTART'], props['DTSTART;VALUE=DATE'] != null);
        final end = _date(props['DTEND'], props['DTEND;VALUE=DATE'] != null);
        if (start == null || end == null || end.isBefore(start)) {
          throw const FormatException('ICS event has invalid DTSTART or DTEND');
        }
        result.add(CalendarItem(
          title: _unescape(props['SUMMARY'] ?? ''), start: start, end: end,
          description: _unescapeNullable(props['DESCRIPTION']),
          location: _unescapeNullable(props['LOCATION']),
          url: props['URL'], timeZone: props['TIMEZONE'], isAllDay: props['DTSTART;VALUE=DATE'] != null,
          recurrenceRule: props['RRULE'], reminders: List.of(alarms),
        ));
        props = null;
        continue;
      }
      final colon = line.indexOf(':');
      if (colon < 0) continue;
      final rawLeft = line.substring(0, colon);
      final left = rawLeft.toUpperCase();
      final value = line.substring(colon + 1);
      if (inAlarm && left == 'TRIGGER') {
        final match = RegExp(r'^-?PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$', caseSensitive: false).firstMatch(value);
        if (match != null) {
          final duration = Duration(hours: int.tryParse(match[1] ?? '') ?? 0, minutes: int.tryParse(match[2] ?? '') ?? 0, seconds: int.tryParse(match[3] ?? '') ?? 0);
          if (duration > Duration.zero) alarms.add(duration);
        }
      } else if (!inAlarm) {
        if (left == 'DTSTART;VALUE=DATE') props['DTSTART;VALUE=DATE'] = value;
        else if (left.startsWith('DTSTART;TZID=')) {
          props['DTSTART'] = value;
          props['TIMEZONE'] = rawLeft.substring('DTSTART;TZID='.length);
        }
        else if (left == 'DTSTART') props['DTSTART'] = value;
        else if (left == 'DTEND;VALUE=DATE') props['DTEND;VALUE=DATE'] = value;
        else if (left.startsWith('DTEND;TZID=')) props['DTEND'] = value;
        else if (left == 'DTEND' || left == 'SUMMARY' || left == 'DESCRIPTION' || left == 'LOCATION' || left == 'URL' || left == 'RRULE') props[left] = value;
      }
    }
    if (props != null) throw const FormatException('ICS event is missing END:VEVENT');
    return result;
  }

  static String _formatDate(DateTime date, {bool dateOnly = false, bool includeUtc = true}) {
    String two(int n) => n.toString().padLeft(2, '0');
    final day = '${date.year}${two(date.month)}${two(date.day)}';
    if (dateOnly) return day;
    final formatted = '${day}T${two(date.hour)}${two(date.minute)}${two(date.second)}';
    return includeUtc ? '${formatted}Z' : formatted;
  }

  static String _escape(String value) => value.replaceAll('\\', '\\\\').replaceAll('\n', '\\n').replaceAll(';', '\\;').replaceAll(',', '\\,');
  static String _unescape(String value) => value.replaceAll(r'\n', '\n').replaceAll(r'\N', '\n').replaceAll(r'\,', ',').replaceAll(r'\;', ';').replaceAll(r'\\', '\\');
  static String? _unescapeNullable(String? value) => value == null ? null : _unescape(value);
  static String _fold(String line) {
    final parts = <String>[];
    var current = StringBuffer();
    var bytes = 0;
    for (final rune in line.runes) {
      final char = String.fromCharCode(rune);
      final charBytes = utf8.encode(char).length;
      if (bytes + charBytes > 75) {
        parts.add(current.toString());
        current = StringBuffer(' ');
        bytes = 1;
      }
      current.write(char);
      bytes += charBytes;
    }
    parts.add(current.toString());
    return parts.join('\r\n');
  }

  static DateTime? _date(String? value, bool dateOnly) {
    if (value == null) return null;
    final parts = RegExp(r'^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?(Z)?)?$', caseSensitive: false).firstMatch(value);
    if (parts == null || (dateOnly && parts[4] != null)) return null;
    final year = int.parse(parts[1]!); final month = int.parse(parts[2]!); final day = int.parse(parts[3]!);
    final validDate = DateTime.utc(year, month, day);
    if (validDate.year != year || validDate.month != month || validDate.day != day) return null;
    if (dateOnly || parts[4] == null) return DateTime(year, month, day);
    final hour = int.parse(parts[4]!);
    final minute = int.parse(parts[5]!);
    final second = int.tryParse(parts[6] ?? '') ?? 0;
    final dt = DateTime.utc(year, month, day, hour, minute, second);
    if (dt.hour != hour || dt.minute != minute || dt.second != second) return null;
    return parts[7]?.toUpperCase() == 'Z' ? dt.toLocal() : DateTime(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second);
  }
}

class NativeCalendarIntegration {
  NativeCalendarIntegration([native.DeviceCalendar? calendar]) : _calendar = calendar ?? native.DeviceCalendar.instance;
  final native.DeviceCalendar _calendar;

  Future<bool> requestReadWrite() async =>
      await _calendar.requestPermissions() == native.CalendarPermissionStatus.granted;

  Future<List<CalendarItem>> readEvents({required DateTime start, required DateTime end, List<String>? calendarIds}) async {
    final events = await _calendar.listEvents(start, end, calendarIds: calendarIds);
    return events.map((event) => CalendarItem(
      title: event.title, start: event.startDate, end: event.endDate,
      calendarId: event.calendarId, description: event.description,
      location: event.location, url: event.url,
      isAllDay: event.isAllDay,
      recurrenceRule: event.recurrenceRule?.toRruleString(),
      reminders: event.reminders ?? const [],
    )).toList();
  }

  Future<List<native.Calendar>> calendars() => _calendar.listCalendars();

  Future<void> create(CalendarItem item, String calendarId) async {
    final recurrence = item.recurrenceRule == null ? null : native.RecurrenceRule.fromRruleString(item.recurrenceRule!);
    if (item.recurrenceRule != null && recurrence == null) {
      throw const FormatException('This recurrence rule is not supported by the native calendar provider');
    }
    await _calendar.createEvent(
      calendarId: calendarId, title: item.title, startDate: item.start,
      endDate: item.end, isAllDay: item.isAllDay, description: item.description,
      location: item.location, url: item.url, timeZone: item.timeZone,
      recurrenceRule: recurrence, reminders: item.reminders,
    );
  }

  static Map<int, int> duplicatesAgainst(List<CalendarItem> candidates, List<CalendarItem> existing) {
    final keys = <String, int>{};
    for (var i = 0; i < existing.length; i++) keys.putIfAbsent(existing[i].duplicateKey, () => i);
    final found = <int, int>{};
    for (var i = 0; i < candidates.length; i++) {
      final duplicate = keys[candidates[i].duplicateKey];
      if (duplicate != null) found[i] = duplicate;
      keys.putIfAbsent(candidates[i].duplicateKey, () => existing.length + i);
    }
    return found;
  }
}
