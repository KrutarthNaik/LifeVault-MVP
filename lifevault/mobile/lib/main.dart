import 'dart:typed_data';
import 'dart:convert';
import 'dart:math';
import 'dart:io';
import 'package:file_picker/file_picker.dart';
import 'package:file_saver/file_saver.dart';
import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:intl/intl.dart';
import 'package:cryptography/cryptography.dart';
import 'package:crypto/crypto.dart' as crypto;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:photo_manager/photo_manager.dart';
import 'api_client.dart';
import 'snapshot_manifest.dart';
import 'integrations/media_library.dart';
import 'integrations/file_access.dart';
import 'integrations/native_contacts.dart';
import 'integrations/native_calendar.dart';
import 'package:flutter_contacts/flutter_contacts.dart' as native_contacts;
import 'package:device_calendar_plus/device_calendar_plus.dart' as native_calendar;

const _navy = Color(0xFF173C69);
const _storage = FlutterSecureStorage();

void main() => runApp(const LifeVaultApp());

class LifeVaultApp extends StatelessWidget {
  const LifeVaultApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'LifeVault',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: _navy),
        scaffoldBackgroundColor: const Color(0xFFF5F7FB),
        useMaterial3: true,
        appBarTheme: const AppBarTheme(backgroundColor: Colors.white, foregroundColor: _navy),
        cardTheme: CardThemeData(color: Colors.white, elevation: 0, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16), side: const BorderSide(color: Color(0xFFE7EDF4)))),
      ),
      home: const RootScreen(),
    );
  }
}

class RootScreen extends StatefulWidget {
  const RootScreen({super.key});
  @override
  State<RootScreen> createState() => _RootScreenState();
}

class _RootScreenState extends State<RootScreen> {
  String? _token;
  bool _checking = true;

  @override
  void initState() {
    super.initState();
    _restoreSession();
  }

  Future<void> _restoreSession() async {
    final token = await _storage.read(key: 'access_token');
    if (!mounted) return;
    setState(() { _token = token; _checking = false; });
  }

  Future<void> _onAuthenticated(String token) async {
    await _storage.write(key: 'access_token', value: token);
    if (!mounted) return;
    setState(() => _token = token);
  }

  Future<void> _logout() async {
    await _storage.delete(key: 'access_token');
    if (!mounted) return;
    setState(() => _token = null);
  }

  @override
  Widget build(BuildContext context) {
    if (_checking) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    if (_token == null) return AuthScreen(onAuthenticated: _onAuthenticated);
    return VaultScreen(token: _token!, onLogout: _logout);
  }
}

class AuthScreen extends StatefulWidget {
  const AuthScreen({super.key, required this.onAuthenticated});
  final ValueChanged<String> onAuthenticated;
  @override
  State<AuthScreen> createState() => _AuthScreenState();
}

class _AuthScreenState extends State<AuthScreen> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  final _recoveryCode = TextEditingController();
  bool _register = true;
  bool _recover = false;
  bool _busy = false;
  String? _error;

  @override
  void dispose() { _email.dispose(); _password.dispose(); _recoveryCode.dispose(); super.dispose(); }

  Future<void> _submit() async {
    setState(() { _busy = true; _error = null; });
    final api = ApiClient();
    try {
      final result = _recover
          ? await api.recover(_email.text.trim(), _recoveryCode.text.trim(), _password.text)
          : _register
              ? await api.register(_email.text.trim(), _password.text)
              : await api.login(_email.text.trim(), _password.text);
      if (_register && result['recovery_code'] is String) {
        final code = result['recovery_code'] as String;
        if (mounted) {
          await showDialog<void>(
            context: context,
            barrierDismissible: false,
            builder: (context) => AlertDialog(
              title: const Text('Save your emergency recovery code'),
              content: SelectableText('$code\n\nStore this code outside this device in a password manager or secure location.'),
              actions: [FilledButton(onPressed: () => Navigator.pop(context), child: const Text('I saved it'))],
            ),
          );
        }
      }
      widget.onAuthenticated(result['access_token'] as String);
    } catch (error) {
      setState(() => _error = api.messageFrom(error));
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: Center(child: SingleChildScrollView(padding: const EdgeInsets.all(24), child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 420), child: Card(child: Padding(
        padding: const EdgeInsets.all(26), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const Icon(Icons.cloud_done_rounded, size: 54, color: _navy),
          const SizedBox(height: 12),
          const Text('LifeVault', textAlign: TextAlign.center, style: TextStyle(fontSize: 27, fontWeight: FontWeight.w800, color: _navy)),
          const SizedBox(height: 5),
          Text(_recover ? 'Emergency account recovery' : (_register ? 'Create your personal data vault' : 'Sign in to your data vault'), textAlign: TextAlign.center, style: const TextStyle(color: Colors.blueGrey)),
          const SizedBox(height: 24),
          TextField(controller: _email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'Email', border: OutlineInputBorder(), prefixIcon: Icon(Icons.email_outlined))),
          const SizedBox(height: 13),
          if (_recover) ...[
            TextField(controller: _recoveryCode, decoration: const InputDecoration(labelText: 'Emergency recovery code', border: OutlineInputBorder(), prefixIcon: Icon(Icons.key_outlined))),
            const SizedBox(height: 13),
          ],
          TextField(controller: _password, obscureText: true, decoration: InputDecoration(labelText: _recover ? 'New password (minimum 10 characters)' : 'Password (minimum 10 characters)', border: const OutlineInputBorder(), prefixIcon: const Icon(Icons.lock_outline))),
          if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.red))),
          const SizedBox(height: 18),
          FilledButton(onPressed: _busy ? null : _submit, child: Text(_busy ? 'Please wait…' : (_recover ? 'Recover account' : (_register ? 'Create account' : 'Sign in')))),
          TextButton(onPressed: () => setState(() { if (_recover) { _recover = false; _register = false; } else if (_register) { _register = false; } else { _recover = true; } _error = null; }), child: Text(_recover ? 'Back to sign in' : (_register ? 'Already have an account? Sign in' : 'Emergency recovery'))),
          const SizedBox(height: 8),
          const Text('MVP: backs up files you explicitly select. It does not copy all system or app data.', textAlign: TextAlign.center, style: TextStyle(fontSize: 11, color: Colors.blueGrey)),
        ]),
      )),
    ))),
  );
}

class _MediaAssetPickerDialog extends StatefulWidget {
  const _MediaAssetPickerDialog({required this.assets});
  final List<AssetEntity> assets;
  @override
  State<_MediaAssetPickerDialog> createState() => _MediaAssetPickerDialogState();
}

class _MediaAssetPickerDialogState extends State<_MediaAssetPickerDialog> {
  final Set<String> selectedIds = {};
  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('Select media (${selectedIds.length})'),
    content: SizedBox(width: 520, height: 440, child: widget.assets.isEmpty
      ? const Center(child: Text('No photos or videos are available in the permitted library.'))
      : GridView.builder(itemCount: widget.assets.length, gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(crossAxisCount: 4, crossAxisSpacing: 6, mainAxisSpacing: 6), itemBuilder: (context,index) {
          final asset=widget.assets[index]; final selected=selectedIds.contains(asset.id);
          return InkWell(onTap:()=>setState(()=>selected?selectedIds.remove(asset.id):selectedIds.add(asset.id)),child:Stack(fit:StackFit.expand,children:[
            FutureBuilder<Uint8List?>(future:asset.thumbnailDataWithSize(const ThumbnailSize(180,180)),builder:(context,snapshot)=>snapshot.data==null?const ColoredBox(color:Color(0xFFEAF0F6),child:Icon(Icons.image_outlined)):Image.memory(snapshot.data!,fit:BoxFit.cover)),
            Align(alignment:Alignment.topRight,child:Checkbox(value:selected,onChanged:(_)=>setState(()=>selected?selectedIds.remove(asset.id):selectedIds.add(asset.id)))),
            if(asset.type==AssetType.video)const Align(alignment:Alignment.bottomRight,child:Padding(padding:EdgeInsets.all(5),child:Icon(Icons.videocam,color:Colors.white,size:18))),
          ]));
        })),
    actions:[TextButton(onPressed:()=>Navigator.pop(context),child:const Text('Cancel')),FilledButton(onPressed:selectedIds.isEmpty?null:()=>Navigator.pop(context,widget.assets.where((asset)=>selectedIds.contains(asset.id)).toList()),child:Text('Back up ${selectedIds.length}'))],
  );
}

class _ContactPreviewDialog extends StatefulWidget {
  const _ContactPreviewDialog({required this.contacts, this.duplicates = const {}});
  final List<native_contacts.Contact> contacts;
  final Map<int, String> duplicates;
  @override
  State<_ContactPreviewDialog> createState() => _ContactPreviewDialogState();
}

class _ContactPreviewDialogState extends State<_ContactPreviewDialog> {
  late final Set<int> selected = {
    for (var i = 0; i < widget.contacts.length; i++)
      if (!widget.duplicates.containsKey(i)) i,
  };
  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('Select contacts (${selected.length}/${widget.contacts.length})'),
    content: SizedBox(width: 520, height: 440, child: widget.contacts.isEmpty
      ? const Center(child: Text('No contacts found.'))
      : ListView.builder(itemCount: widget.contacts.length, itemBuilder: (context, index) {
        final contact = widget.contacts[index];
        final duplicate = widget.duplicates[index];
        final detail = [
          ...contact.phones.map((e) => e.number),
          ...contact.emails.map((e) => e.address),
        ].where((e) => e.trim().isNotEmpty).take(2).join(' · ');
        return CheckboxListTile(
          value: selected.contains(index),
          onChanged: (value) => setState(() => value == true ? selected.add(index) : selected.remove(index)),
          title: Text(contact.displayName ?? 'Unnamed contact'),
          subtitle: Text(duplicate == null ? detail : 'Possible duplicate of $duplicate${detail.isEmpty ? '' : ' · $detail'}'),
          secondary: duplicate == null ? null : const Icon(Icons.content_copy, color: Colors.orange),
          controlAffinity: ListTileControlAffinity.leading,
        );
      })),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
      FilledButton(onPressed: selected.isEmpty ? null : () => Navigator.pop(context, selected.toList()..sort()), child: Text('Continue (${selected.length})')),
    ],
  );
}

class _CalendarPreviewDialog extends StatefulWidget {
  const _CalendarPreviewDialog({required this.events, this.duplicates = const {}});
  final List<CalendarItem> events;
  final Map<int, int> duplicates;
  @override
  State<_CalendarPreviewDialog> createState() => _CalendarPreviewDialogState();
}

class _CalendarPreviewDialogState extends State<_CalendarPreviewDialog> {
  late final Set<int> selected = {
    for (var i = 0; i < widget.events.length; i++)
      if (!widget.duplicates.containsKey(i)) i,
  };
  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text('Select events (${selected.length}/${widget.events.length})'),
    content: SizedBox(width: 520, height: 440, child: widget.events.isEmpty
      ? const Center(child: Text('No calendar events found.'))
      : ListView.builder(itemCount: widget.events.length, itemBuilder: (context, index) {
        final event = widget.events[index];
        final duplicate = widget.duplicates[index];
        return CheckboxListTile(
          value: selected.contains(index),
          onChanged: (value) => setState(() => value == true ? selected.add(index) : selected.remove(index)),
          title: Text(event.title.isEmpty ? 'Untitled event' : event.title),
          subtitle: Text('${DateFormat.yMMMd().add_jm().format(event.start.toLocal())}${event.isAllDay ? ' · All day' : ''}${duplicate == null ? '' : ' · Possible duplicate'}'),
          secondary: duplicate == null ? null : const Icon(Icons.content_copy, color: Colors.orange),
          controlAffinity: ListTileControlAffinity.leading,
        );
      })),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
      FilledButton(onPressed: selected.isEmpty ? null : () => Navigator.pop(context, selected.toList()..sort()), child: Text('Continue (${selected.length})')),
    ],
  );
}

class _CalendarSourceDialog extends StatefulWidget {
  const _CalendarSourceDialog({required this.calendars});
  final List<native_calendar.Calendar> calendars;
  @override
  State<_CalendarSourceDialog> createState() => _CalendarSourceDialogState();
}

class _CalendarSourceDialogState extends State<_CalendarSourceDialog> {
  late final Set<String> selected = widget.calendars.map((calendar) => calendar.id).toSet();
  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Select calendars to back up'),
    content: SizedBox(width: 450, height: 400, child: ListView(children: widget.calendars.map((calendar) => CheckboxListTile(
      value: selected.contains(calendar.id),
      onChanged: (value) => setState(() => value == true ? selected.add(calendar.id) : selected.remove(calendar.id)),
      title: Text(calendar.name),
      subtitle: Text(calendar.accountName ?? calendar.accountType ?? ''),
    )).toList())),
    actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')), FilledButton(onPressed: selected.isEmpty ? null : () => Navigator.pop(context, selected.toList()), child: Text('Continue (${selected.length})'))],
  );
}

class VaultScreen extends StatefulWidget {
  const VaultScreen({super.key, required this.token, required this.onLogout});
  final String token;
  final Future<void> Function() onLogout;
  @override
  State<VaultScreen> createState() => _VaultScreenState();
}

class _VaultScreenState extends State<VaultScreen> {
  late ApiClient _api;
  List<Map<String, dynamic>> _items = [];
  Map<String, dynamic> _summary = {};
  List<int>? _vaultKey;
  Map<String, dynamic> _readiness = {};
  bool _loading = true;
  bool _uploading = false;
  String? _message;
  String? _error;
  final List<Map<String, dynamic>> _uploadQueue = [];
  static const _queueKey = 'lifevault_upload_queue';
  final _mediaLibrary = MediaLibraryIntegration();
  final _fileAccess = FileAccessIntegration();
  final _nativeContacts = NativeContactsIntegration();
  final _nativeCalendar = NativeCalendarIntegration();
  String _mediaAccessLabel = 'Not checked';
  String _contactsAccessLabel = 'Not requested';
  String _calendarAccessLabel = 'Not requested';

  @override
  void initState() {
    super.initState();
    _api = ApiClient(token: widget.token);
    _load();
    _restoreUploadQueue();
    _refreshNativePermissionStatus();
  }

  Future<void> _refreshNativePermissionStatus() async {
    if (!Platform.isAndroid && !Platform.isIOS) return;
    try {
      final contacts = await native_contacts.FlutterContacts.permissions.check(native_contacts.PermissionType.readWrite);
      final calendar = await native_calendar.DeviceCalendar.instance.hasPermissions();
      if (mounted) setState(() { _contactsAccessLabel = contacts.name; _calendarAccessLabel = calendar.name; });
    } catch (_) {
      // A missing platform implementation is surfaced when the user invokes the integration.
    }
  }

  String _categoryFor(String name, String? mime) {
    final lower = name.toLowerCase();
    if (lower.endsWith('.vcf')) return 'contacts';
    if (lower.endsWith('.ics')) return 'calendar';
    if ((mime ?? '').startsWith('image/') || RegExp(r'\.(jpg|jpeg|png|gif|webp|heic)$').hasMatch(lower)) return 'photos';
    if ((mime ?? '').startsWith('video/') || RegExp(r'\.(mp4|mov|mkv|avi|webm)$').hasMatch(lower)) return 'videos';
    if ((mime ?? '').startsWith('audio/') || RegExp(r'\.(mp3|wav|m4a|aac|ogg)$').hasMatch(lower)) return 'audio';
    if (RegExp(r'\.(pdf|doc|docx|xls|xlsx|ppt|pptx|txt|csv)$').hasMatch(lower)) return 'documents';
    return 'other';
  }

  List<int> _pbkdf2Sha256(List<int> password, List<int> salt, int iterations) {
    List<int> block(int index) {
      final data = List<int>.from(salt)
        ..addAll([
          (index >> 24) & 0xff,
          (index >> 16) & 0xff,
          (index >> 8) & 0xff,
          index & 0xff,
        ]);
      var u = crypto.Hmac(crypto.sha256, password).convert(data).bytes;
      final result = List<int>.from(u);
      for (var i = 1; i < iterations; i++) {
        u = crypto.Hmac(crypto.sha256, password).convert(u).bytes;
        for (var j = 0; j < result.length; j++) {
          result[j] ^= u[j];
        }
      }
      return result;
    }
    return block(1);
  }

  Future<List<int>> _ensureVaultKey() async {
    if (_vaultKey != null) return _vaultKey!;
    final stored = await _storage.read(key: 'vault_key');
    if (stored != null) {
      _vaultKey = base64Url.decode(stored);
      return _vaultKey!;
    }

    final envelopes = await _api.listVaultEnvelopes();
    final passphrase = await showDialog<String>(
      context: context,
      barrierDismissible: false,
      builder: (context) {
        final controller = TextEditingController();
        return AlertDialog(
          title: const Text('Create an encrypted vault key'),
          content: TextField(
            controller: controller,
            obscureText: true,
            decoration: const InputDecoration(
              labelText: 'Recovery passphrase (12+ characters)',
              border: OutlineInputBorder(),
            ),
          ),
          actions: [
            FilledButton(
              onPressed: () => Navigator.pop(context, controller.text),
              child: const Text('Continue'),
            ),
          ],
        );
      },
    );
    if (passphrase == null || passphrase.length < 12) {
      throw Exception('A recovery passphrase of at least 12 characters is required');
    }

    if (envelopes.isNotEmpty) {
      final envelope = Map<String, dynamic>.from(envelopes.first as Map);
      final salt = base64Url.decode(envelope['salt'] as String);
      final parts = (envelope['envelope'] as String).split('.');
      final iv = base64Url.decode(parts[0]);
      final ciphertext = base64Url.decode(parts[1]);
      if (ciphertext.length < 16) throw Exception('Invalid encrypted vault envelope');
      final cipherText = ciphertext.sublist(0, ciphertext.length - 16);
      final macBytes = ciphertext.sublist(ciphertext.length - 16);
      final wrappingKey = _pbkdf2Sha256(utf8.encode(passphrase), salt, 600000);
      final encrypted = SecretBox(
        cipherText,
        nonce: iv,
        mac: Mac(macBytes),
      );
      final plaintext = await AesGcm.with256bits().decrypt(
        encrypted,
        secretKey: SecretKey(wrappingKey),
      );
      _vaultKey = plaintext;
      final fingerprint = crypto.sha256.convert(_vaultKey!).toString();
      final expectedFingerprint = envelope['key_fingerprint'] as String?;
      if (expectedFingerprint != null && expectedFingerprint != fingerprint) {
        throw Exception('Vault key fingerprint mismatch');
      }
    } else {
      final random = Random.secure();
      _vaultKey = List<int>.generate(32, (_) => random.nextInt(256));
      final salt = List<int>.generate(16, (_) => random.nextInt(256));
      final wrappingKey = _pbkdf2Sha256(utf8.encode(passphrase), salt, 600000);
      final iv = List<int>.generate(12, (_) => random.nextInt(256));
      final encrypted = await AesGcm.with256bits().encrypt(
        _vaultKey!,
        secretKey: SecretKey(wrappingKey),
        nonce: iv,
      );
      final envelope = '${base64Url.encode(iv).replaceAll('=', '')}.${base64Url.encode(encrypted.cipherText + encrypted.mac.bytes).replaceAll('=', '')}';
      await _api.saveVaultEnvelope(
        envelope: envelope,
        salt: base64Url.encode(salt).replaceAll('=', ''),
        keyFingerprint: crypto.sha256.convert(_vaultKey!).toString(),
      );
    }
    await _storage.write(key: 'vault_key', value: base64Url.encode(_vaultKey!).replaceAll('=', ''));
    return _vaultKey!;
  }

  Future<void> _saveUploadQueue() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_queueKey, jsonEncode(_uploadQueue));
  }

  Future<void> _restoreUploadQueue() async {
    final prefs = await SharedPreferences.getInstance();
    final encoded = prefs.getString(_queueKey);
    if (encoded == null) return;
    try {
      final decoded = jsonDecode(encoded) as List<dynamic>;
      _uploadQueue
        ..clear()
        ..addAll(decoded.map((item) => Map<String, dynamic>.from(item as Map)));
    } catch (_) {
      await prefs.remove(_queueKey);
      return;
    }
    if (_uploadQueue.isNotEmpty) {
      await _processUploadQueue();
    }
  }

  Future<void> _processUploadQueue() async {
    if (_uploadQueue.isEmpty) return;
    setState(() { _uploading = true; _error = null; });
    try {
      final vaultKey = await _ensureVaultKey();
      final remaining = List<Map<String, dynamic>>.from(_uploadQueue);
      for (final item in remaining) {
        final path = item['path'] as String?;
        if (path == null) continue;
        var source = File(path);
        if (!await source.exists() && item['source_kind'] == 'media' && item['asset_id'] is String) {
          final access = await _mediaLibrary.requestAccess();
          if (!access.hasAccess) throw Exception('Media access is needed to retry ${item['filename']}.');
          final asset = await _mediaLibrary.resolve(item['asset_id'] as String);
          source = asset == null ? source : await _mediaLibrary.fileFor(asset) ?? source;
          if (await source.exists()) {
            item['path'] = source.path;
            await _saveUploadQueue();
          }
        }
        if (!await source.exists()) {
          if (mounted) setState(() => _error = 'Queued source ${item['filename']} is unavailable. Select it again to retry.');
          continue;
        }
        // Upgrade queue records created before resumable encrypted sessions were persisted.
        if (item['plaintext_sha256'] is! String || item['encryption_nonce'] is! String) {
          item['plaintext_sha256'] = crypto.sha256.convert(await source.readAsBytes()).toString();
          item['encryption_nonce'] = base64Url.encode(
            List<int>.generate(12, (_) => Random.secure().nextInt(256)),
          ).replaceAll('=', '');
          await _saveUploadQueue();
        }
        await _uploadEncryptedFile(
          source: source,
          filename: item['filename'] as String,
          category: item['category'] as String,
          vaultKey: vaultKey,
          queueItem: item,
        );
        _uploadQueue.removeWhere((queued) => item['source_kind'] == 'media'
            ? queued['asset_id'] == item['asset_id']
            : queued['path'] == path);
        await _saveUploadQueue();
      }
      if (mounted) {
        setState(() => _message = _uploadQueue.isEmpty
            ? 'Upload queue completed.'
            : '${_uploadQueue.length} upload(s) remain queued.');
      }
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = _api.messageFrom(e));
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _uploadEncryptedFile({
    required File source,
    required String filename,
    required String category,
    required List<int> vaultKey,
    Map<String, dynamic>? queueItem,
  }) async {
    final plaintext = await source.readAsBytes();
    final plaintextHash = crypto.sha256.convert(plaintext).toString();
    if (queueItem != null && queueItem['plaintext_sha256'] != plaintextHash) {
      throw Exception('Queued source changed after the upload began. Select it again to create a fresh encrypted backup.');
    }
    await _uploadEncryptedBytes(
      plaintext: plaintext,
      filename: filename,
      category: category,
      vaultKey: vaultKey,
      plaintextHash: plaintextHash,
      nonce: queueItem != null && queueItem['encryption_nonce'] is String
        ? base64Url.decode(queueItem['encryption_nonce'] as String)
        : List<int>.generate(12, (_) => Random.secure().nextInt(256)),
      queueItem: queueItem,
    );
  }

  Future<void> _uploadEncryptedBytes({
    required List<int> plaintext,
    required String filename,
    required String category,
    required List<int> vaultKey,
    String? plaintextHash,
    List<int>? nonce,
    Map<String, dynamic>? queueItem,
  }) async {
    plaintextHash ??= crypto.sha256.convert(plaintext).toString();
    if (queueItem != null && queueItem['plaintext_sha256'] != plaintextHash) {
      throw Exception('Queued source changed after the upload began. Select it again to create a fresh encrypted backup.');
    }
    nonce ??= queueItem != null && queueItem['encryption_nonce'] is String
        ? base64Url.decode(queueItem['encryption_nonce'] as String)
        : List<int>.generate(12, (_) => Random.secure().nextInt(256));
    final encrypted = await AesGcm.with256bits().encrypt(
      plaintext,
      secretKey: SecretKey(vaultKey),
      nonce: nonce,
    );
    final encryptedBytes = Uint8List.fromList([
      ...encrypted.nonce,
      ...encrypted.cipherText,
      ...encrypted.mac.bytes,
    ]);
    Map<String, dynamic> status;
    var uploadId = queueItem?['upload_id'] as String?;
    if (uploadId == null) {
      final session = await _api.createUploadSession(
        filename: filename,
        category: category,
        contentType: 'application/octet-stream',
        sizeBytes: encryptedBytes.length,
        clientEncrypted: true,
        plaintextSha256: plaintextHash,
      );
      uploadId = session['upload_id'] as String;
      if (queueItem != null) {
        queueItem['upload_id'] = uploadId;
        await _saveUploadQueue();
      }
      status = await _api.uploadStatus(uploadId);
    } else {
      status = await _api.uploadStatus(uploadId);
      if (status['filename'] != filename || status['category'] != category ||
          status['plaintext_sha256'] != plaintextHash || status['client_encrypted'] != true ||
          (status['size_bytes'] as num?)?.toInt() != encryptedBytes.length) {
        throw Exception('Saved upload session does not match this encrypted source.');
      }
    }
    if (status['status'] == 'completed') return;
    final chunkBytes = (status['chunk_bytes'] as num).toInt();
    final received = (status['received_chunks'] as List<dynamic>? ?? const [])
        .map((value) => (value as num).toInt())
        .toSet();
    var index = 0;
    for (var offset = 0; offset < encryptedBytes.length; offset += chunkBytes) {
      if (received.contains(index)) {
        index++;
        continue;
      }
      final end = offset + chunkBytes < encryptedBytes.length
          ? offset + chunkBytes
          : encryptedBytes.length;
      await _api.uploadChunk(
        uploadId: uploadId,
        chunkIndex: index,
        bytes: encryptedBytes.sublist(offset, end),
      );
      index++;
    }
    await _api.completeUpload(
      uploadId: uploadId,
      plaintextSha256: plaintextHash,
      snapshotItemId: jsonInt(queueItem?['snapshot_item_id']),
      sourceSizeBytes: jsonInt(queueItem?['source_size_bytes']),
    );
  }

  Future<({int uploaded, int unchanged, int failed})> _uploadSnapshotBatch({
    required String label,
    required List<int> vaultKey,
    required List<Map<String, dynamic>> items,
    bool continueOnError = false,
    bool queueFiles = true,
  }) async {
    final used = <String>{};
    for (final item in items) {
      item['logical_path'] = assignLogicalPath(used, item['logical_path'] as String);
      item['mtime_ms'] ??= DateTime.now().millisecondsSinceEpoch;
    }
    final created = await _api.createSnapshot(
      label: label,
      files: [
        for (final item in items)
          {
            'logical_path': item['logical_path'],
            'sha256': item['plaintext_sha256'],
            'size_bytes': item['source_size_bytes'],
            'mtime_ms': item['mtime_ms'],
          },
      ],
    );
    final snapshotId = (created['snapshot_id'] as num).toInt();
    final pending = pendingSnapshotItemIds(created);
    var uploaded = 0;
    var failed = 0;
    Object? firstError;
    for (final item in items) {
      final itemId = pending[item['logical_path'] as String];
      if (itemId == null) continue;
      item['snapshot_id'] = snapshotId;
      item['snapshot_item_id'] = itemId;
      if (queueFiles && item['path'] is String && item['plaintext_bytes'] == null) {
        _uploadQueue.removeWhere((queued) => _sameQueuedSource(queued, item));
        _uploadQueue.add(item);
      }
    }
    if (queueFiles) await _saveUploadQueue();
    for (final item in items) {
      final itemId = jsonInt(item['snapshot_item_id']);
      if (itemId == null) continue;
      try {
        final plaintext = item.remove('plaintext_bytes');
        if (plaintext is List<int>) {
          await _uploadEncryptedBytes(
            plaintext: plaintext,
            filename: item['filename'] as String,
            category: item['category'] as String,
            vaultKey: vaultKey,
            plaintextHash: item['plaintext_sha256'] as String,
            queueItem: item,
          );
        } else {
          await _uploadEncryptedFile(
            source: File(item['path'] as String),
            filename: item['filename'] as String,
            category: item['category'] as String,
            vaultKey: vaultKey,
            queueItem: item,
          );
        }
        uploaded++;
        _uploadQueue.removeWhere((queued) => _sameQueuedSource(queued, item));
        if (queueFiles) await _saveUploadQueue();
      } catch (error) {
        failed++;
        firstError ??= error;
        try {
          await _api.failSnapshotItem(snapshotId, itemId, _api.messageFrom(error));
        } catch (_) {}
        if (!continueOnError) break;
      }
    }
    final stillQueued = _uploadQueue.any((queued) => jsonInt(queued['snapshot_id']) == snapshotId);
    if (!stillQueued) {
      final completed = await _api.completeSnapshot(snapshotId);
      if (!completed && failed == 0) {
        throw Exception('Snapshot $snapshotId could not be completed.');
      }
    }
    if (firstError != null && !continueOnError) throw firstError;
    return (uploaded: uploaded, unchanged: items.length - pending.length, failed: failed);
  }

  bool _sameQueuedSource(Map<String, dynamic> queued, Map<String, dynamic> item) {
    if (item['source_kind'] == 'media') return queued['asset_id'] == item['asset_id'];
    return queued['path'] != null && queued['path'] == item['path'];
  }

  Future<void> _load() async {
    setState(() { _loading = true; _error = null; });
    try {
      var deviceIdentifier = await _storage.read(key: 'device_identifier');
      if (deviceIdentifier == null) {
        final random = Random.secure();
        deviceIdentifier = base64Url.encode(List<int>.generate(18, (_) => random.nextInt(256))).replaceAll('=', '');
        await _storage.write(key: 'device_identifier', value: deviceIdentifier);
      }
      final platform = Platform.isIOS ? 'iOS' : Platform.isMacOS ? 'macOS' : Platform.isWindows ? 'Windows' : Platform.isAndroid ? 'Android' : 'Desktop';
      await _api.registerDevice('$platform device', platform, deviceIdentifier: deviceIdentifier);
      final values = await Future.wait([_api.listBackups(), _api.summary(), _api.readiness()]);
      if (!mounted) return;
      setState(() {
        _items = (values[0] as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
        _summary = Map<String, dynamic>.from(values[1] as Map);
        _readiness = Map<String, dynamic>.from(values[2] as Map);
      });
    } catch (e) {
      if (mounted) setState(() => _error = _api.messageFrom(e));
    } finally { if (mounted) setState(() => _loading = false); }
  }

  Future<void> _pickAndUpload({bool interchangeOnly = false}) async {
    final result = await _fileAccess.pickFiles(interchangeOnly: interchangeOnly);
    if (result == null) return;
    setState(() { _uploading = true; _error = null; _message = null; });
    var success = 0;
    try {
      final vaultKey = await _ensureVaultKey();
      for (final file in result.files) {
        final path = file.path;
        if (path == null) continue;
        final item = <String, dynamic>{
          'path': path,
          'filename': file.name,
          'category': _categoryFor(file.name, file.extension),
          'added_at': DateTime.now().toIso8601String(),
          'plaintext_sha256': crypto.sha256.convert(await File(path).readAsBytes()).toString(),
          'encryption_nonce': base64Url.encode(List<int>.generate(12, (_) => Random.secure().nextInt(256))).replaceAll('=', ''),
        };
        if (item['category'] == 'contacts' || item['category'] == 'calendar') {
          await _fileAccess.validateInterchangeFile(path, file.name);
        }
        _uploadQueue.removeWhere((queued) => queued['path'] == path);
        _uploadQueue.add(item);
        await _saveUploadQueue();
        await _uploadEncryptedFile(
          source: File(path),
          filename: file.name,
          category: item['category'] as String,
          vaultKey: vaultKey,
          queueItem: item,
        );
        _uploadQueue.removeWhere((queued) => queued['path'] == path);
        await _saveUploadQueue();
        success++;
      }
      setState(() => _message = '$success file(s) uploaded to your vault.');
      await _load();
    } catch (e) {
      setState(() => _error = _api.messageFrom(e));
    } finally { if (mounted) setState(() => _uploading = false); }
  }

  Future<void> _pickAndUploadMedia() async {
    setState(() { _uploading = true; _error = null; _message = null; });
    try {
      final access = await _mediaLibrary.requestAccess();
      if (!mounted) return;
      setState(() => _mediaAccessLabel = access.label);
      if (!access.hasAccess) {
        setState(() => _error = access.denied
            ? 'Photo and video library access was denied. Change it in system settings or continue using Files.'
            : 'Photo and video library access is not available on this platform.');
        return;
      }
      final assets = await _mediaLibrary.recentAssets(limit: 120);
      if (!mounted) return;
      final selected = await showDialog<List<AssetEntity>>(context: context, builder: (context) => _MediaAssetPickerDialog(assets: assets));
      if (selected == null || selected.isEmpty) return;
      final vaultKey = await _ensureVaultKey();
      var uploaded = 0;
      final failures = <String>[];
      for (final asset in selected) {
        final filename = asset.title ?? 'media-${asset.id}';
        File? file;
        try { file = await _mediaLibrary.fileFor(asset); }
        catch (e) { failures.add('$filename: ${_api.messageFrom(e)}'); continue; }
        if (file == null) { failures.add('$filename: the original media file is unavailable locally'); continue; }
        final category = asset.type == AssetType.video ? 'videos' : 'photos';
        final queueItem = <String, dynamic>{'path':file.path,'filename':filename,'category':category,'source_kind':'media','asset_id':asset.id,'added_at':DateTime.now().toIso8601String(),'plaintext_sha256':crypto.sha256.convert(await file.readAsBytes()).toString(),'encryption_nonce':base64Url.encode(List<int>.generate(12, (_) => Random.secure().nextInt(256))).replaceAll('=', '')};
        _uploadQueue.removeWhere((queued) => queued['asset_id'] == asset.id);
        _uploadQueue.add(queueItem);
        await _saveUploadQueue();
        try {
          await _uploadEncryptedFile(source:file,filename:filename,category:category,vaultKey:vaultKey,queueItem:queueItem);
          _uploadQueue.removeWhere((queued) => queued['asset_id'] == asset.id);
          await _saveUploadQueue();
          uploaded++;
        } catch (e) { failures.add('$filename: ${_api.messageFrom(e)}'); }
      }
      await _load();
      if (mounted) setState(() { _message='$uploaded selected photo/video file(s) backed up with client-side encryption.'; _error=failures.isEmpty?null:failures.join('\n'); });
    } catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
    finally { if (mounted) setState(() => _uploading = false); }
  }

  Future<void> _openMediaSettings() async {
    final state = await _mediaLibrary.currentAccess();
    if (state == PermissionState.limited) { await PhotoManager.presentLimited(); } else { await PhotoManager.openSetting(); }
    if (mounted) setState(() => _mediaAccessLabel = 'Refresh access when selecting media');
  }

  bool get _supportsNativeContacts => Platform.isAndroid || Platform.isIOS;
  bool get _supportsNativeCalendar => Platform.isAndroid || Platform.isIOS;

  Future<void> _openNativeContactsSettings() async {
    try { await native_contacts.FlutterContacts.permissions.openSettings(); }
    catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
  }

  Future<void> _openNativeCalendarSettings() async {
    try { await native_calendar.DeviceCalendar.instance.openAppSettings(); }
    catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
  }

  Future<void> _backupNativeContacts() async {
    if (!_supportsNativeContacts) { setState(() => _error = 'Native contacts are supported on Android and iOS. Use VCF import/export on this platform.'); return; }
    setState(() { _uploading = true; _error = null; _message = null; });
    try {
      final permission = await _nativeContacts.requestReadWrite();
      if (mounted) setState(() => _contactsAccessLabel = permission.status);
      if (!permission.granted) throw Exception('Contacts permission was ${permission.status}. Enable Contacts access in system settings to continue.');
      final contacts = await _nativeContacts.readContacts();
      final duplicates = NativeContactsIntegration.duplicatesAgainst(contacts, const []);
      if (!mounted) return;
      final selected = await showDialog<List<int>>(context: context, builder: (_) => _ContactPreviewDialog(contacts: contacts, duplicates: duplicates));
      if (selected == null || selected.isEmpty) return;
      final content = _nativeContacts.exportVCard(selected.map((i) => contacts[i]).toList());
      final vaultKey = await _ensureVaultKey();
      await _uploadEncryptedBytes(plaintext: utf8.encode(content), filename: 'native-contacts-${DateTime.now().toUtc().toIso8601String().replaceAll(':', '-')}.vcf', category: 'contacts', vaultKey: vaultKey);
      await _load();
      final omittedDuplicates = duplicates.keys.where((index) => !selected.contains(index)).length;
      if (mounted) setState(() => _message = '${selected.length} selected contact(s) backed up as an encrypted VCF; possible duplicates omitted: $omittedDuplicates.');
    } catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
    finally { if (mounted) setState(() => _uploading = false); }
  }

  Future<void> _backupNativeCalendar() async {
    if (!_supportsNativeCalendar) { setState(() => _error = 'Native calendar access is supported on Android and iOS. Use ICS import/export on this platform.'); return; }
    setState(() { _uploading = true; _error = null; _message = null; });
    try {
      final granted = await _nativeCalendar.requestReadWrite();
      if (mounted) setState(() => _calendarAccessLabel = granted ? 'Granted' : 'Denied');
      if (!granted) throw Exception('Calendar permission was denied. Enable Calendar access in system settings to continue.');
      final calendars = (await _nativeCalendar.calendars()).where((calendar) => !calendar.hidden).toList();
      if (calendars.isEmpty) throw Exception('No calendars are available to back up.');
      if (!mounted) return;
      final selectedCalendars = await showDialog<List<String>>(context: context, builder: (_) => _CalendarSourceDialog(calendars: calendars));
      if (selectedCalendars == null || selectedCalendars.isEmpty) return;
      final now = DateTime.now();
      final range = await showDateRangePicker(
        context: context,
        firstDate: DateTime(1900),
        lastDate: DateTime(2200),
        initialDateRange: DateTimeRange(start: DateTime(now.year - 10), end: DateTime(now.year + 20)),
        helpText: 'Choose calendar event date range',
      );
      if (range == null) return;
      final events = await _nativeCalendar.readEvents(start: range.start, end: range.end.add(const Duration(days: 1)), calendarIds: selectedCalendars);
      final duplicates = NativeCalendarIntegration.duplicatesAgainst(events, const []);
      if (!mounted) return;
      final selected = await showDialog<List<int>>(context: context, builder: (_) => _CalendarPreviewDialog(events: events, duplicates: duplicates));
      if (selected == null || selected.isEmpty) return;
      final content = IcsCodec.exportItems(selected.map((i) => events[i]).toList());
      final vaultKey = await _ensureVaultKey();
      await _uploadEncryptedBytes(plaintext: utf8.encode(content), filename: 'native-calendar-${DateTime.now().toUtc().toIso8601String().replaceAll(':', '-')}.ics', category: 'calendar', vaultKey: vaultKey);
      await _load();
      final omittedDuplicates = duplicates.keys.where((index) => !selected.contains(index)).length;
      if (mounted) setState(() => _message = '${selected.length} selected calendar event(s) backed up as an encrypted ICS; possible duplicates omitted: $omittedDuplicates.');
    } catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
    finally { if (mounted) setState(() => _uploading = false); }
  }

  Future<String?> _chooseWritableCalendar(List<native_calendar.Calendar> calendars) => showDialog<String>(
    context: context,
    builder: (context) => SimpleDialog(
      title: const Text('Choose destination calendar'),
      children: calendars.where((calendar) => !calendar.readOnly).map((calendar) => SimpleDialogOption(
        onPressed: () => Navigator.pop(context, calendar.id),
        child: Text('${calendar.name}${calendar.accountName == null ? '' : ' · ${calendar.accountName}'}'),
      )).toList(),
    ),
  );

  Future<void> _restoreNativeContacts(Map<String, dynamic> item) async {
    if (!_supportsNativeContacts) { setState(() => _error = 'Direct native contacts restoration is supported on Android and iOS. Download the VCF and import it using your contacts app on this platform.'); return; }
    setState(() { _uploading = true; _error = null; _message = null; });
    try {
      final permission = await _nativeContacts.requestReadWrite();
      if (mounted) setState(() => _contactsAccessLabel = permission.status);
      if (!permission.granted) throw Exception('Contacts permission was ${permission.status}. Enable Contacts access to restore contacts.');
      final bytes = await _downloadPlaintext(item);
      final name = item['original_filename'] as String? ?? 'restore.vcf';
      final vcard = utf8.decode(bytes);
      _fileAccess.validateInterchangeText(vcard, name.endsWith('.vcf') ? name : '$name.vcf');
      final candidates = _nativeContacts.importVCard(vcard);
      if (candidates.isEmpty) throw Exception('The VCF contains no importable contacts.');
      final existing = await _nativeContacts.readContacts();
      final duplicates = NativeContactsIntegration.duplicatesAgainst(candidates, existing);
      if (!mounted) return;
      final selected = await showDialog<List<int>>(context: context, builder: (_) => _ContactPreviewDialog(contacts: candidates, duplicates: {for (final entry in duplicates.entries) entry.key: entry.value}));
      if (selected == null || selected.isEmpty) return;
      var restored = 0; final failures = <String>[];
      for (final index in selected) {
        final contact = candidates[index];
        try { await _nativeContacts.create(contact); restored++; }
        catch (e) { failures.add('${contact.displayName ?? 'Contact ${index + 1}'}: ${_api.messageFrom(e)}'); }
      }
      final skippedDuplicates = duplicates.keys.where((index) => !selected.contains(index)).length;
      if (mounted) setState(() { _message = 'Contacts restored: $restored; skipped as duplicates: $skippedDuplicates; failed: ${failures.length}.'; _error = failures.isEmpty ? null : failures.take(5).join('\n'); });
    } catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
    finally { if (mounted) setState(() => _uploading = false); }
  }

  Future<void> _restoreNativeCalendar(Map<String, dynamic> item) async {
    if (!_supportsNativeCalendar) { setState(() => _error = 'Direct native calendar restoration is supported on Android and iOS. Download the ICS and import it using your calendar app on this platform.'); return; }
    setState(() { _uploading = true; _error = null; _message = null; });
    try {
      final granted = await _nativeCalendar.requestReadWrite();
      if (mounted) setState(() => _calendarAccessLabel = granted ? 'Granted' : 'Denied');
      if (!granted) throw Exception('Calendar permission was denied. Enable Calendar access to restore events.');
      final bytes = await _downloadPlaintext(item);
      final candidates = IcsCodec.parse(utf8.decode(bytes));
      if (candidates.isEmpty) throw Exception('The ICS contains no importable calendar events.');
      final calendars = (await _nativeCalendar.calendars()).where((calendar) => !calendar.readOnly).toList();
      if (calendars.isEmpty) throw Exception('No writable calendar is available.');
      final calendarId = await _chooseWritableCalendar(calendars);
      if (calendarId == null) return;
      final minDate = candidates.map((e) => e.start).reduce((a, b) => a.isBefore(b) ? a : b);
      final maxDate = candidates.map((e) => e.end).reduce((a, b) => a.isAfter(b) ? a : b).add(const Duration(days: 1));
      final existing = await _nativeCalendar.readEvents(start: minDate.subtract(const Duration(days: 1)), end: maxDate.add(const Duration(days: 1)), calendarIds: [calendarId]);
      final duplicates = NativeCalendarIntegration.duplicatesAgainst(candidates, existing);
      if (!mounted) return;
      final selected = await showDialog<List<int>>(context: context, builder: (_) => _CalendarPreviewDialog(events: candidates, duplicates: duplicates));
      if (selected == null || selected.isEmpty) return;
      var restored = 0; final failures = <String>[];
      for (final index in selected) {
        try { await _nativeCalendar.create(candidates[index], calendarId); restored++; }
        catch (e) { failures.add('${candidates[index].title}: ${_api.messageFrom(e)}'); }
      }
      final skippedDuplicates = duplicates.keys.where((index) => !selected.contains(index)).length;
      if (mounted) setState(() { _message = 'Calendar events restored: $restored; skipped as duplicates: $skippedDuplicates; failed: ${failures.length}.'; _error = failures.isEmpty ? null : failures.take(5).join('\n'); });
    } catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
    finally { if (mounted) setState(() => _uploading = false); }
  }

  Future<Uint8List> _downloadPlaintext(Map<String, dynamic> item) async {
    var bytes = await _api.download(item['id'] as int);
    if (item['client_encrypted'] == true) {
      final vaultKey = await _ensureVaultKey();
      final encryptedBytes = Uint8List.fromList(bytes);
      if (encryptedBytes.length < 28) throw Exception('Invalid encrypted backup');
      bytes = await AesGcm.with256bits().decrypt(
        SecretBox(encryptedBytes.sublist(12, encryptedBytes.length - 16), nonce: encryptedBytes.sublist(0, 12), mac: Mac(encryptedBytes.sublist(encryptedBytes.length - 16))),
        secretKey: SecretKey(vaultKey),
      );
    }
    if (item['sha256'] is String && crypto.sha256.convert(bytes).toString() != item['sha256']) throw Exception('Restored file integrity check failed');
    return Uint8List.fromList(bytes);
  }

  Future<void> _restore(Map<String, dynamic> item) async {
    try {
      final bytes = await _downloadPlaintext(item);
      final name = item['original_filename'] as String;
      final dot = name.lastIndexOf('.');
      final ext = dot > 0 ? name.substring(dot + 1) : 'bin';
      final base = dot > 0 ? name.substring(0, dot) : name;
      await FileSaver.instance.saveFile(name: base, bytes: Uint8List.fromList(bytes), ext: ext);
      final message = name.toLowerCase().endsWith('.vcf')
          ? 'VCF file saved. Open it and confirm import in your contacts app.'
          : name.toLowerCase().endsWith('.ics')
              ? 'ICS file saved. Open it and confirm import in your calendar app.'
              : 'File saved to the selected destination.';
      if (mounted) setState(() => _message = message);
    } catch (e) { if (mounted) setState(() => _error = _api.messageFrom(e)); }
  }

  Future<void> _verify(Map<String, dynamic> item) async {
    try {
      final result = await _api.verify(item['id'] as int);
      setState(() => _message = result['verified'] == true ? 'Integrity check passed.' : 'Integrity check failed.');
    } catch (e) { setState(() => _error = _api.messageFrom(e)); }
  }

  Future<void> _delete(Map<String, dynamic> item) async {
    final yes = await showDialog<bool>(context: context, builder: (context) => AlertDialog(
      title: const Text('Delete backup?'), content: Text('Delete ${item['original_filename']} from your vault?'),
      actions: [TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')), FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Delete'))],
    ));
    if (yes != true) return;
    try { await _api.delete(item['id'] as int); await _load(); } catch (e) { setState(() => _error = _api.messageFrom(e)); }
  }

  bool get _isDesktop => Platform.isWindows || Platform.isMacOS || Platform.isLinux;

  Future<void> _desktopBackupFolder() async {
    if (!_isDesktop) {
      setState(() => _error = 'Desktop folder migration is available only on Windows or macOS.');
      return;
    }
    final folder = await FilePicker.platform.getDirectoryPath(dialogTitle: 'Select a folder to back up');
    if (folder == null) return;
    setState(() { _uploading = true; _error = null; _message = null; });
    var restoredCount = 0;
    try {
      final vaultKey = await _ensureVaultKey();
      final directory = Directory(folder);
      await for (final entity in directory.list(recursive: true, followLinks: false)) {
        if (entity is! File) continue;
        await _uploadEncryptedFile(
          source: entity,
          filename: entity.uri.pathSegments.last,
          category: _categoryFor(entity.uri.pathSegments.last, null),
          vaultKey: vaultKey,
        );
        restoredCount++;
      }
      if (mounted) setState(() => _message = 'Desktop folder migration queued $restoredCount file(s).');
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = _api.messageFrom(e));
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  Future<void> _desktopRestoreFolder() async {
    if (!_isDesktop) {
      setState(() => _error = 'Desktop restore is available only on Windows or macOS.');
      return;
    }
    final folder = await FilePicker.platform.getDirectoryPath(dialogTitle: 'Select a restore destination');
    if (folder == null) return;
    setState(() { _uploading = true; _error = null; });
    var restoredCount = 0;
    try {
      final vaultKey = await _ensureVaultKey();
      final failures = <String>[];
      for (final item in _items) {
        try {
          final bytes = await _api.download(item['id'] as int);
          var plaintext = Uint8List.fromList(bytes);
          if (item['client_encrypted'] == true) {
            if (plaintext.length < 28) throw Exception('Invalid encrypted backup');
            final nonce = plaintext.sublist(0, 12);
            final cipherText = plaintext.sublist(12, plaintext.length - 16);
            final macBytes = plaintext.sublist(plaintext.length - 16);
            plaintext = Uint8List.fromList(await AesGcm.with256bits().decrypt(
              SecretBox(cipherText, nonce: nonce, mac: Mac(macBytes)),
              secretKey: SecretKey(vaultKey),
            ));
          }
          final digest = crypto.sha256.convert(plaintext).toString();
          if (digest != item['sha256'] || plaintext.length != item['size_bytes']) {
            throw Exception('Restored file integrity check failed');
          }
          final name = (item['original_filename'] as String).replaceAll(RegExp(r'[<>:"/\\|?*]'), '_');
          await File('$folder${Platform.pathSeparator}$name').writeAsBytes(plaintext);
          restoredCount++;
        } catch (e) {
          failures.add('${item['original_filename']}: ${_api.messageFrom(e)}');
        }
      }
      if (mounted) setState(() {
        _message = 'Restored $restoredCount verified file(s) to $folder.';
        _error = failures.isEmpty ? null : '${failures.length} file(s) failed: ${failures.join('; ')}';
      });
    } catch (e) {
      if (mounted) setState(() => _error = _api.messageFrom(e));
    } finally {
      if (mounted) setState(() => _uploading = false);
    }
  }

  String _size(dynamic value) {
    final bytes = (value as num?)?.toDouble() ?? 0;
    if (bytes < 1024) return '${bytes.toStringAsFixed(0)} B';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
  }

  IconData _icon(String category) => switch (category) {
    'photos' => Icons.image_outlined, 'videos' => Icons.video_file_outlined,
    'documents' => Icons.description_outlined, 'audio' => Icons.audiotrack_outlined,
    _ => Icons.insert_drive_file_outlined,
  };

  @override
  Widget build(BuildContext context) {
    final totalBytes = _summary['total_bytes'] ?? 0;
    return Scaffold(
      appBar: AppBar(title: const Row(children: [Icon(Icons.cloud_done_rounded), SizedBox(width: 9), Text('LifeVault', style: TextStyle(fontWeight: FontWeight.w800))]), actions: [IconButton(tooltip: 'Refresh', onPressed: _load, icon: const Icon(Icons.refresh)), IconButton(tooltip: 'Sign out', onPressed: widget.onLogout, icon: const Icon(Icons.logout))]),
      body: RefreshIndicator(onRefresh: _load, child: ListView(padding: const EdgeInsets.fromLTRB(16, 12, 16, 28), children: [
        const Text('Your data, in one safe place.', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 20, color: _navy)),
        const SizedBox(height: 5), const Text('Back up selected files and recover them on another device.', style: TextStyle(color: Colors.blueGrey)),
        const SizedBox(height: 16),
        Card(child: Padding(padding: const EdgeInsets.all(17), child: Row(children: [const CircleAvatar(backgroundColor: Color(0xFFEAF2FA), child: Icon(Icons.folder_copy_outlined, color: _navy)), const SizedBox(width: 13), Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text('${_summary['total_items'] ?? 0} backed-up items', style: const TextStyle(fontWeight: FontWeight.w700, fontSize: 17)), Text('${_size(totalBytes)} stored', style: const TextStyle(color: Colors.blueGrey, fontSize: 12))]))]))),
        const SizedBox(height: 12),
        Card(child: ListTile(
          leading: CircleAvatar(backgroundColor: const Color(0xFFEAF2FA), child: Icon(
            _readiness['status'] == 'ready' ? Icons.verified_outlined : Icons.health_and_safety_outlined,
            color: _navy,
          )),
          title: Text('Recovery ${_readiness['status'] ?? 'checking'}'),
          subtitle: Text('${_readiness['verified_items'] ?? 0} of ${_readiness['total_items'] ?? 0} files verified'),
          trailing: IconButton(tooltip: 'Verify recovery readiness', onPressed: () async {
            try {
              final result = await _api.readiness();
              if (mounted) setState(() => _readiness = result);
            } catch (e) {
              if (mounted) setState(() => _error = _api.messageFrom(e));
            }
          }, icon: const Icon(Icons.refresh)),
        )),
        const SizedBox(height: 12),
        FilledButton.icon(onPressed: _uploading ? null : _pickAndUpload, icon: const Icon(Icons.upload_file), label: Text(_uploading ? 'Uploading…' : 'Select files to back up'), style: FilledButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 14))),
        const SizedBox(height: 8),
        OutlinedButton.icon(onPressed: _uploading ? null : () => _pickAndUpload(interchangeOnly: true), icon: const Icon(Icons.contact_page_outlined), label: const Text('Back up contacts/calendar (VCF or ICS)')),
        if (Platform.isAndroid || Platform.isIOS) ...[
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: _uploading ? null : _backupNativeContacts, icon: const Icon(Icons.contacts_outlined), label: const Text('Back up native contacts')),
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: _uploading ? null : _backupNativeCalendar, icon: const Icon(Icons.calendar_month_outlined), label: const Text('Back up native calendar')),
          Text('Native access: contacts $_contactsAccessLabel · calendar $_calendarAccessLabel', style: const TextStyle(color: Colors.blueGrey, fontSize: 11)),
          Wrap(alignment: WrapAlignment.center, children: [
            TextButton.icon(onPressed: _openNativeContactsSettings, icon: const Icon(Icons.tune, size: 16), label: const Text('Contacts settings')),
            TextButton.icon(onPressed: _openNativeCalendarSettings, icon: const Icon(Icons.tune, size: 16), label: const Text('Calendar settings')),
          ]),
          const SizedBox(height: 8),
          OutlinedButton.icon(onPressed: _uploading ? null : _pickAndUploadMedia, icon: const Icon(Icons.photo_library_outlined), label: const Text('Choose photos and videos')),
          Text('Media access: $_mediaAccessLabel; selected or limited library access is supported.', style: const TextStyle(color: Colors.blueGrey, fontSize: 11)),
          TextButton.icon(onPressed: _openMediaSettings, icon: const Icon(Icons.tune, size: 16), label: const Text('Manage media access')),
        ],
        const Card(child: Padding(padding: EdgeInsets.all(12), child: Text('Native contacts and calendar access is requested only when you choose those actions. Select records in the preview before backup; restored records are reviewed for duplicates first. VCF and ICS file workflows remain available. Mobile upload retries resume when the app is reopened; scheduled background runs are provided by the enrolled Windows/macOS desktop agent.', style: TextStyle(color: Colors.blueGrey, fontSize: 11, height: 1.4)))),
        if (_uploadQueue.isNotEmpty) Padding(
          padding: const EdgeInsets.only(top: 8),
          child: OutlinedButton.icon(
            onPressed: _uploading ? null : _processUploadQueue,
            icon: const Icon(Icons.restart_alt),
            label: Text('Retry ${_uploadQueue.length} queued upload(s)'),
          ),
          if (_isDesktop) Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text(
                    'Desktop folder backup',
                    style: TextStyle(fontWeight: FontWeight.w800, fontSize: 16, color: _navy),
                  ),
                  const SizedBox(height: 5),
                  Text(
                    'Selected-folder backup and restore. Configure scheduled backups in the web dashboard using the installed desktop agent.',
                    style: const TextStyle(fontSize: 11, color: Colors.blueGrey),
                  ),
                  const SizedBox(height: 12),
                  OutlinedButton.icon(
                    onPressed: _desktopBackupFolder,
                    icon: const Icon(Icons.folder_copy_outlined),
                    label: const Text('Back up selected folder'),
                  ),
                  const SizedBox(height: 8),
                  OutlinedButton.icon(
                    onPressed: _desktopRestoreFolder,
                    icon: const Icon(Icons.restore_page_outlined),
                    label: const Text('Restore to selected folder'),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (_uploading) const Padding(padding: EdgeInsets.only(top: 12), child: LinearProgressIndicator()),
        if (_message != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_message!, style: const TextStyle(color: Colors.green))),
        if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.red))),
        const SizedBox(height: 21),
        Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [const Text('Your backups', style: TextStyle(fontWeight: FontWeight.w800, fontSize: 17)), Text('${_items.length} files', style: const TextStyle(color: Colors.blueGrey, fontSize: 12))]),
        const SizedBox(height: 9),
        if (_loading) const Center(child: Padding(padding: EdgeInsets.all(24), child: CircularProgressIndicator()))
        else if (_items.isEmpty) const Card(child: Padding(padding: EdgeInsets.all(25), child: Column(children: [Icon(Icons.cloud_upload_outlined, size: 38, color: Colors.blueGrey), SizedBox(height: 8), Text('Your vault is empty', style: TextStyle(fontWeight: FontWeight.w700)), Text('Choose your first photos, videos or documents.', style: TextStyle(color: Colors.blueGrey, fontSize: 12))])))
        else ..._items.map((item) {
          final category = item['category'] as String? ?? 'other';
          final created = DateTime.tryParse(item['created_at'] as String? ?? '');
          return Card(child: ListTile(
            leading: CircleAvatar(backgroundColor: const Color(0xFFEEF4FB), child: Icon(_icon(category), color: _navy)),
            title: Text(item['original_filename'] as String? ?? 'Untitled', maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 13)),
            subtitle: Text('$category · ${_size(item['size_bytes'])}${created == null ? '' : ' · ${DateFormat.yMMMd().add_jm().format(created.toLocal())}'}', style: const TextStyle(fontSize: 10)),
            trailing: PopupMenuButton<String>(onSelected: (action) {
              if (action == 'restore') _restore(item);
              if (action == 'restore-native-contacts') _restoreNativeContacts(item);
              if (action == 'restore-native-calendar') _restoreNativeCalendar(item);
              if (action == 'verify') _verify(item);
              if (action == 'delete') _delete(item);
            }, itemBuilder: (_) => [
              const PopupMenuItem(value: 'restore', child: Text('Restore / download')),
              if (_supportsNativeContacts && category == 'contacts') const PopupMenuItem(value: 'restore-native-contacts', child: Text('Import to device contacts')),
              if (_supportsNativeCalendar && category == 'calendar') const PopupMenuItem(value: 'restore-native-calendar', child: Text('Import to device calendar')),
              const PopupMenuItem(value: 'verify', child: Text('Verify integrity')),
              const PopupMenuItem(value: 'delete', child: Text('Delete backup')),
            ]),
          ));
        }),
        const SizedBox(height: 12),
        const Text('LifeVault backs up explicitly selected files and, with permission, selected native contacts and calendar events on Android/iOS. VCF/ICS import/export remains available. SMS, app-private data and full device settings are not accessed.', style: TextStyle(color: Colors.blueGrey, fontSize: 11, height: 1.45)),
      ])),
    );
  }
}
