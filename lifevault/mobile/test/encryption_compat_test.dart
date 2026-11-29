import 'dart:convert';
import 'dart:io';

import 'package:cryptography/cryptography.dart';
import 'package:crypto/crypto.dart' as crypto;
import 'package:flutter_test/flutter_test.dart';

List<int> _hex(String value) => [
  for (var i = 0; i < value.length; i += 2) int.parse(value.substring(i, i + 2), radix: 16),
];

String _toHex(List<int> bytes) => bytes.map((b) => b.toRadixString(16).padLeft(2, '0')).join();

List<int> _pbkdf2Sha256(List<int> password, List<int> salt, int iterations) {
  final data = [...salt, 0, 0, 0, 1];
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

Future<Map<String, dynamic>> _vectors() async =>
    jsonDecode(await File('../test-vectors/encryption_vectors.json').readAsString()) as Map<String, dynamic>;

void main() {
  test('mobile AES-GCM matches the shared web nonce || ciphertext || tag vector', () async {
    final vectors = await _vectors();
    final vector = vectors['file_aes_gcm'] as Map<String, dynamic>;
    final key = _hex(vector['key_hex'] as String);
    final nonce = _hex(vector['nonce_hex'] as String);
    final plaintext = utf8.encode(vector['plaintext_utf8'] as String);
    final algorithm = AesGcm.with256bits();
    final encrypted = await algorithm.encrypt(plaintext, secretKey: SecretKey(key), nonce: nonce);
    final framed = [...encrypted.nonce, ...encrypted.cipherText, ...encrypted.mac.bytes];
    expect(_toHex(framed), vector['framed_hex']);
    expect(crypto.sha256.convert(plaintext).toString(), vector['plaintext_sha256']);

    final opened = await algorithm.decrypt(
      SecretBox(framed.sublist(12, framed.length - 16), nonce: framed.sublist(0, 12), mac: Mac(framed.sublist(framed.length - 16))),
      secretKey: SecretKey(key),
    );
    expect(utf8.decode(opened), vector['plaintext_utf8']);
    await expectLater(
      algorithm.decrypt(
        SecretBox(framed.sublist(12, framed.length - 16), nonce: framed.sublist(0, 12), mac: Mac(framed.sublist(framed.length - 16))),
        secretKey: SecretKey(List<int>.filled(32, 9)),
      ),
      throwsA(anything),
    );
    final altered = List<int>.from(framed);
    altered[altered.length - 1] ^= 1;
    await expectLater(
      algorithm.decrypt(
        SecretBox(altered.sublist(12, altered.length - 16), nonce: altered.sublist(0, 12), mac: Mac(altered.sublist(altered.length - 16))),
        secretKey: SecretKey(key),
      ),
      throwsA(anything),
    );
    final wrongNonce = List<int>.from(nonce);
    wrongNonce[0] ^= 1;
    await expectLater(
      algorithm.decrypt(
        SecretBox(framed.sublist(12, framed.length - 16), nonce: wrongNonce, mac: Mac(framed.sublist(framed.length - 16))),
        secretKey: SecretKey(key),
      ),
      throwsA(anything),
    );
    await expectLater(
      algorithm.decrypt(
        SecretBox(framed.sublist(12, framed.length - 16), nonce: nonce.sublist(1), mac: Mac(framed.sublist(framed.length - 16))),
        secretKey: SecretKey(key),
      ),
      throwsA(anything),
    );
  });

  test('mobile envelope parsing recovers both web and mobile v1 serialized vectors', () async {
    final vectors = await _vectors();
    final vector = vectors['vault_envelope_v1'] as Map<String, dynamic>;
    final web = vector['web'] as Map<String, dynamic>;
    final mobile = vector['mobile'] as Map<String, dynamic>;
    final expectedKey = _hex((vectors['file_aes_gcm'] as Map<String, dynamic>)['key_hex'] as String);
    final algorithm = AesGcm.with256bits();

    for (final format in [web, mobile]) {
      final parts = (format['envelope'] as String).split('.');
      expect(parts, hasLength(2));
      final iv = base64Url.decode(parts[0]);
      final combined = base64Url.decode(parts[1]);
      final salt = base64Url.decode(format['salt'] as String);
      expect(base64Url.encode(iv).replaceAll('=', ''), base64Url.encode(_hex(vector['iv_hex'] as String)).replaceAll('=', ''));
      expect(base64Url.encode(salt).replaceAll('=', ''), base64Url.encode(_hex(vector['salt_hex'] as String)).replaceAll('=', ''));
      final wrappingKey = _pbkdf2Sha256(utf8.encode(vector['passphrase'] as String), salt, vector['iterations'] as int);
      final wrapped = await algorithm.encrypt(expectedKey, secretKey: SecretKey(wrappingKey), nonce: iv);
      final encodedIv = identical(format, web)
          ? base64.encode(iv)
          : base64Url.encode(iv).replaceAll('=', '');
      final encodedWrapped = identical(format, web)
          ? base64.encode([...wrapped.cipherText, ...wrapped.mac.bytes])
          : base64Url.encode([...wrapped.cipherText, ...wrapped.mac.bytes]).replaceAll('=', '');
      expect('$encodedIv.$encodedWrapped', format['envelope']);
      final recovered = await algorithm.decrypt(
        SecretBox(combined.sublist(0, combined.length - 16), nonce: iv, mac: Mac(combined.sublist(combined.length - 16))),
        secretKey: SecretKey(wrappingKey),
      );
      expect(recovered, expectedKey);
      await expectLater(
        algorithm.decrypt(
          SecretBox(combined.sublist(0, combined.length - 16), nonce: iv, mac: Mac(combined.sublist(combined.length - 16))),
          secretKey: SecretKey(_pbkdf2Sha256(utf8.encode('wrong-vector-passphrase'), salt, vector['iterations'] as int)),
        ),
        throwsA(anything),
      );
    }

    expect(base64Url.encode(_hex(vector['iv_hex'] as String)).replaceAll('=', ''), startsWith('_v38-'));
    expect(base64.encode(_hex(vector['iv_hex'] as String)), startsWith('/v38+'));
    await expectLater(
      algorithm.decrypt(
        SecretBox(
          _hex(vector['wrapped_vault_key_ciphertext_hex'] as String),
          nonce: _hex(vector['iv_hex'] as String),
          mac: Mac(_hex(vector['tag_hex'] as String)),
        ),
        secretKey: SecretKey(List<int>.filled(32, 0)),
      ),
      throwsA(anything),
    );
  });
}
