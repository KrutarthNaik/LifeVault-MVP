import 'package:dio/dio.dart';
import 'dart:typed_data';

class ApiClient {
  ApiClient({String? token})
      : _dio = Dio(BaseOptions(
          baseUrl: const String.fromEnvironment(
            'API_BASE_URL',
            defaultValue: 'http://10.0.2.2:8000/api/v1',
          ),
          connectTimeout: const Duration(seconds: 20),
          receiveTimeout: const Duration(minutes: 2),
          sendTimeout: const Duration(minutes: 2),
        )) {
    if (token != null) _dio.options.headers['Authorization'] = 'Bearer $token';
  }

  final Dio _dio;

  String messageFrom(Object error) {
    if (error is DioException) {
      final data = error.response?.data;
      if (data is Map && data['detail'] != null) return data['detail'].toString();
      return error.message ?? 'Network request failed';
    }
    return error.toString();
  }

  Future<Map<String, dynamic>> register(String email, String password) async {
    final response = await _dio.post('/auth/register', data: {'email': email, 'password': password});
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> login(String email, String password) async {
    final response = await _dio.post('/auth/login', data: {'email': email, 'password': password});
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> recover(String email, String recoveryCode, String newPassword) async {
    final response = await _dio.post('/auth/recover', data: {
      'email': email,
      'recovery_code': recoveryCode,
      'new_password': newPassword,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<List<dynamic>> listBackups() async {
    final response = await _dio.get('/backups');
    return List<dynamic>.from(response.data as List);
  }

  Future<Map<String, dynamic>> summary() async {
    final response = await _dio.get('/backups/summary');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<void> registerDevice(String name, String platform, {String? deviceIdentifier}) async {
    await _dio.post('/devices', data: {
      'name': name,
      'platform': platform,
      if (deviceIdentifier != null) 'device_identifier': deviceIdentifier,
    });
  }

  Future<Map<String, dynamic>> uploadFile({
    required String path,
    required String filename,
    required String category,
  }) async {
    final form = FormData.fromMap({
      'category': category,
      'file': await MultipartFile.fromFile(path, filename: filename),
    });
    final response = await _dio.post('/backups', data: form);
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<List<int>> download(int id) async {
    final response = await _dio.get<List<int>>(
      '/backups/$id/download',
      options: Options(responseType: ResponseType.bytes),
    );
    return response.data ?? <int>[];
  }

  Future<Map<String, dynamic>> verify(int id) async {
    final response = await _dio.post('/backups/$id/verify');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> readiness() async {
    final response = await _dio.post('/backups/readiness');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> saveVaultEnvelope({
    required String envelope,
    required String salt,
    String algorithm = 'AES-256-GCM+PBKDF2',
    String? keyFingerprint,
  }) async {
    final response = await _dio.post('/vault/key-envelope', data: {
      'envelope': envelope,
      'salt': salt,
      'algorithm': algorithm,
      'version': 1,
      if (keyFingerprint != null) 'key_fingerprint': keyFingerprint,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<List<dynamic>> listVaultEnvelopes() async {
    final response = await _dio.get('/vault/key-envelope');
    return List<dynamic>.from(response.data as List);
  }

  Future<Map<String, dynamic>> createUploadSession({
    required String filename,
    required String category,
    required String contentType,
    required int sizeBytes,
    required bool clientEncrypted,
    required String plaintextSha256,
  }) async {
    final response = await _dio.post('/backups/upload-sessions', data: {
      'filename': filename,
      'category': category,
      'content_type': contentType,
      'size_bytes': sizeBytes,
      'client_encrypted': clientEncrypted,
      'plaintext_sha256': plaintextSha256,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> uploadStatus(String uploadId) async {
    final response = await _dio.get('/backups/upload-sessions/$uploadId');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<List<dynamic>> pendingUploadSessions() async {
    final response = await _dio.get('/backups/upload-sessions');
    return List<dynamic>.from(response.data as List);
  }

  Future<void> cancelUploadSession(String uploadId) async {
    await _dio.delete('/backups/upload-sessions/$uploadId');
  }

  Future<Map<String, dynamic>> createMigrationSession({
    required String sourcePlatform,
    required String destinationPlatform,
  }) async {
    final response = await _dio.post('/backups/migration-sessions', data: {
      'source_platform': sourcePlatform,
      'destination_platform': destinationPlatform,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> recordMigrationItem({
    required int sessionId,
    required String originalName,
    required String category,
    required String status,
    String? sha256,
    String? reason,
  }) async {
    final response = await _dio.post('/backups/migration-sessions/$sessionId/items', data: {
      'original_name': originalName,
      'category': category,
      'status': status,
      if (sha256 != null) 'sha256': sha256,
      if (reason != null) 'reason': reason,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> migrationItemSummary(int sessionId) async {
    final response = await _dio.get('/backups/migration-sessions/$sessionId/summary');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> uploadChunk({
    required String uploadId,
    required int chunkIndex,
    required Uint8List bytes,
  }) async {
    final form = FormData.fromMap({
      'file': MultipartFile.fromBytes(bytes, filename: 'chunk-$chunkIndex.bin'),
    });
    final response = await _dio.put(
      '/backups/upload-sessions/$uploadId/chunks/$chunkIndex',
      data: form,
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> completeUpload({
    required String uploadId,
    required String plaintextSha256,
    int? snapshotItemId,
    int? sourceSizeBytes,
  }) async {
    final response = await _dio.post(
      '/backups/upload-sessions/$uploadId/complete',
      data: {
        'sha256': plaintextSha256,
        if (snapshotItemId != null) 'snapshot_item_id': snapshotItemId,
        if (sourceSizeBytes != null) 'source_size_bytes': sourceSizeBytes,
      },
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> createSnapshot({
    required String label,
    required List<Map<String, dynamic>> files,
  }) async {
    final response = await _dio.post('/backups/snapshots', data: {
      'label': label,
      'files': files,
    });
    return Map<String, dynamic>.from(response.data as Map);
  }

  /// Returns true when the snapshot completed. A 409 means failed or unfinished
  /// items were recorded and the snapshot is no longer in progress.
  Future<bool> completeSnapshot(int snapshotId) async {
    try {
      await _dio.post('/backups/snapshots/$snapshotId/complete');
      return true;
    } on DioException catch (error) {
      if (error.response?.statusCode == 409) return false;
      rethrow;
    }
  }

  Future<void> failSnapshotItem(int snapshotId, int itemId, String reason) async {
    await _dio.post('/backups/snapshots/$snapshotId/items/$itemId/failed', data: {
      'reason': reason,
    });
  }

  Future<List<dynamic>> currentFiles() async {
    final response = await _dio.get('/backups/files/current');
    return List<dynamic>.from(response.data as List);
  }

  Future<List<dynamic>> fileHistory(String logicalPath) async {
    final response = await _dio.get('/backups/files/history', queryParameters: {
      'logical_path': logicalPath,
    });
    return List<dynamic>.from(response.data as List);
  }

  Future<List<int>> downloadVersion(int versionId) async {
    final response = await _dio.get<List<int>>(
      '/backups/versions/$versionId/download',
      options: Options(responseType: ResponseType.bytes),
    );
    return response.data ?? <int>[];
  }

  Future<Map<String, dynamic>> restoreVersion(int versionId) async {
    final response = await _dio.post('/backups/versions/$versionId/restore');
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<void> delete(int id) async => _dio.delete('/backups/$id');
}
