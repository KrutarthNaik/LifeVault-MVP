import 'package:flutter_contacts/flutter_contacts.dart' as native;

class NativeContactsAccess {
  const NativeContactsAccess({required this.granted, required this.status});
  final bool granted;
  final String status;
}

class NativeContactsIntegration {
  Future<NativeContactsAccess> requestReadWrite() async {
    final result = await native.FlutterContacts.permissions
        .request(native.PermissionType.readWrite);
    return NativeContactsAccess(
      granted: result.name == 'granted' || result.name == 'limited',
      status: result.name,
    );
  }

  Future<List<native.Contact>> readContacts() => native.FlutterContacts.getAll(
        properties: {
          native.ContactProperty.name,
          native.ContactProperty.phone,
          native.ContactProperty.email,
          native.ContactProperty.address,
          native.ContactProperty.organization,
          native.ContactProperty.website,
        },
      );

  String exportVCard(List<native.Contact> contacts) =>
      native.FlutterContacts.vCard.exportAll(contacts);

  List<native.Contact> importVCard(String text) =>
      native.FlutterContacts.vCard.import(text);

  Future<void> create(native.Contact contact) async {
    await native.FlutterContacts.create(contact);
  }

  static Set<String> keys(native.Contact contact) {
    final result = <String>{};
    for (final email in contact.emails) {
      final value = email.address.trim().toLowerCase();
      if (value.isNotEmpty) result.add('email:$value');
    }
    for (final phone in contact.phones) {
      final value = phone.number.replaceAll(RegExp(r'[^0-9+]'), '');
      if (value.replaceAll('+', '').isNotEmpty) result.add('phone:$value');
    }
    final display = (contact.displayName ?? '').trim().toLowerCase();
    if (display.isNotEmpty) result.add('name:$display');
    return result;
  }

  static Map<int, String> duplicatesAgainst(
    List<native.Contact> candidates,
    List<native.Contact> existing,
  ) {
    final existingKeys = <String, String>{};
    for (final contact in existing) {
      for (final key in keys(contact)) {
        existingKeys.putIfAbsent(key, () => contact.displayName ?? 'Existing contact');
      }
    }
    final found = <int, String>{};
    for (var index = 0; index < candidates.length; index++) {
      for (final key in keys(candidates[index])) {
        final name = existingKeys[key];
        if (name != null) {
          found[index] = name;
          break;
        }
      }
      for (final key in keys(candidates[index])) {
        existingKeys.putIfAbsent(key, () => candidates[index].displayName ?? 'Contact in this import');
      }
    }
    return found;
  }
}
