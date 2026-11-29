import test from 'node:test';
import assert from 'node:assert/strict';
import {parseIcs, parseVcf, selectIcsEvents, selectVcfRecords} from '../src/interchange.js';

test('parses VCF fields, quoted-printable folding, and duplicate contacts', () => {
  const vcf = [
    'BEGIN:VCARD', 'VERSION:3.0', 'FN:Jane Doe', 'TEL;TYPE=CELL:+1-555-0100',
    'EMAIL:jane@example.com', 'ADR;TYPE=HOME:;;1 Main St;Boston;MA;02108;USA',
    'ORG:Example Corp', 'BDAY:19900102', 'NOTE:Friends\\, family',
    'PHOTO;ENCODING=b:YWJj', 'END:VCARD', 'BEGIN:VCARD', 'VERSION:3.0',
    'FN:Jane Doe', 'TEL;TYPE=CELL:+1-555-0100', 'EMAIL:jane@example.com', 'END:VCARD',
  ].join('\r\n');
  const result = parseVcf(vcf);
  assert.equal(result.count, 2);
  assert.equal(result.contacts[0].addresses[0].locality, 'Boston');
  assert.equal(result.contacts[0].notes[0], 'Friends, family');
  assert.equal(result.contacts[0].photo_present, true);
  assert.deepEqual(result.duplicate_indexes, [2]);
  assert.equal(parseVcf('BEGIN:VCARD\nVERSION:2.1\nFN;CHARSET=UTF-8;ENCODING=QUOTED-PRINTABLE:Jos=C3=A9=20=\nGonz=C3=A1lez\nEND:VCARD').contacts[0].name, 'José González');
  assert.throws(() => parseVcf('BEGIN:VCARD\nVERSION:4.0\nEND:VCARD'), /missing FN or N/);
});

test('parses ICS timezone, recurrence, reminder and duplicate event fields', () => {
  const ics = [
    'BEGIN:VCALENDAR', 'VERSION:2.0', 'BEGIN:VTIMEZONE', 'TZID:America/New_York',
    'BEGIN:STANDARD', 'DTSTART:19701101T020000', 'TZOFFSETFROM:-0400', 'TZOFFSETTO:-0500',
    'END:STANDARD', 'END:VTIMEZONE', 'BEGIN:VEVENT', 'UID:event-1',
    'DTSTAMP:20261201T120000Z', 'DTSTART;TZID=America/New_York:20270102T120000',
    'DTEND;TZID=America/New_York:20270102T130000', 'SUMMARY:Planning\\, meeting',
    'RRULE:FREQ=WEEKLY;COUNT=4', 'BEGIN:VALARM', 'TRIGGER:-PT15M', 'ACTION:DISPLAY',
    'END:VALARM', 'END:VEVENT', 'BEGIN:VEVENT', 'UID:event-1', 'DTSTAMP:20261201T120000Z',
    'DTSTART:20270102T120000Z', 'SUMMARY:Duplicate', 'END:VEVENT', 'END:VCALENDAR',
  ].join('\r\n');
  const result = parseIcs(ics);
  assert.equal(result.events[0].summary, 'Planning, meeting');
  assert.equal(result.events[0].start_tzid, 'America/New_York');
  assert.match(result.events[0].recurrence, /FREQ=WEEKLY/);
  assert.deepEqual(result.events[0].reminders, ['-PT15M']);
  assert.deepEqual(result.duplicate_indexes, [2]);
  assert.throws(() => parseIcs('BEGIN:VCALENDAR\nVERSION:2.0\nEND:VCALENDAR'), /No calendar events/);
});

test('selected VCF/ICS exports retain source properties, timezones, and alarms', () => {
  const vcf = 'BEGIN:VCARD\r\nVERSION:4.0\r\nFN:First\r\nPHOTO:data:image/jpeg;base64,abc\r\nEND:VCARD\r\nBEGIN:VCARD\r\nVERSION:4.0\r\nFN:Second\r\nEND:VCARD\r\n';
  const selectedVcf = selectVcfRecords(vcf, [1]);
  assert.match(selectedVcf, /FN:Second/);
  assert.doesNotMatch(selectedVcf, /FN:First/);
  assert.equal(parseVcf(selectedVcf).count, 1);

  const ics = 'BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VTIMEZONE\r\nTZID:Europe/Paris\r\nEND:VTIMEZONE\r\nBEGIN:VEVENT\r\nUID:a\r\nDTSTAMP:20261201T120000Z\r\nDTSTART;TZID=Europe/Paris:20270102T120000\r\nBEGIN:VALARM\r\nTRIGGER:-PT5M\r\nEND:VALARM\r\nEND:VEVENT\r\nBEGIN:VEVENT\r\nUID:b\r\nDTSTAMP:20261201T120000Z\r\nDTSTART:20270103T120000Z\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n';
  const selectedIcs = selectIcsEvents(ics, [0]);
  assert.match(selectedIcs, /TZID:Europe\/Paris/);
  assert.match(selectedIcs, /TRIGGER:-PT5M/);
  assert.doesNotMatch(selectedIcs, /UID:b/);
  assert.equal(parseIcs(selectedIcs).count, 1);
});
