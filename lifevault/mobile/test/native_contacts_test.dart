import 'package:flutter_contacts/flutter_contacts.dart' as native;
import 'package:flutter_test/flutter_test.dart';
import 'package:lifevault_mobile/integrations/native_contacts.dart';

void main() {
  native.Contact contact(String name, String phone, String email) => native.Contact(
        displayName: name,
        phones: [native.Phone(number: phone)],
        emails: [native.Email(address: email)],
      );

  test('duplicate matching normalizes phone and email and marks repeated imports', () {
    final existing = [contact('Alex', '+1 (555) 123-4567', 'alex@example.test')];
    final candidates = [
      contact('Alex Smith', '+1-555-123-4567', 'other@example.test'),
      contact('Alex Duplicate', '+44 777 888', 'ALEX@example.test'),
      contact('Alex Duplicate', '+1 (555) 123-4567', 'another@example.test'),
    ];

    final duplicates = NativeContactsIntegration.duplicatesAgainst(candidates, existing);

    expect(duplicates.keys, containsAll([0, 1, 2]));
  });

  test('contacts without name, phone or email are not guessed as duplicates', () {
    final candidate = native.Contact(displayName: '');
    expect(
      NativeContactsIntegration.duplicatesAgainst([candidate], [candidate]),
      isEmpty,
    );
  });
}
