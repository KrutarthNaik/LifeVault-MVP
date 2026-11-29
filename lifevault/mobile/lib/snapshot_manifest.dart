/// Logical paths and snapshot manifest helpers for mobile uploads.
/// Paths stay relative so they match the backend snapshot contract.
library;

class SnapshotManifestEntry {
  const SnapshotManifestEntry({
    required this.logicalPath,
    required this.sha256,
    required this.sizeBytes,
    required this.mtimeMs,
  });

  final String logicalPath;
  final String sha256;
  final int sizeBytes;
  final int mtimeMs;

  Map<String, dynamic> toJson() => {
        'logical_path': logicalPath,
        'sha256': sha256,
        'size_bytes': sizeBytes,
        'mtime_ms': mtimeMs,
      };
}

int? jsonInt(dynamic value) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  return null;
}

String mobileLogicalPath({
  required String category,
  required String filename,
  String? sourceId,
}) {
  final safeCategory = _segment(category.isEmpty ? 'other' : category);
  final safeName = _segment(_basename(filename));
  if (sourceId == null || sourceId.trim().isEmpty) {
    return 'mobile/$safeCategory/$safeName';
  }
  return 'mobile/$safeCategory/${_segment(sourceId)}/$safeName';
}

String desktopLogicalPath(String root, String fullPath) {
  final normalizedRoot = _posix(root);
  final normalizedFull = _posix(fullPath);
  final prefix = normalizedRoot.endsWith('/') ? normalizedRoot : '$normalizedRoot/';
  final relative = normalizedFull.startsWith(prefix)
      ? normalizedFull.substring(prefix.length)
      : _basename(normalizedFull);
  final parts = relative.split('/').where((part) => part.isNotEmpty && part != '.' && part != '..');
  final joined = parts.join('/');
  return 'desktop/${joined.isEmpty ? 'untitled' : joined}';
}

String assignLogicalPath(Set<String> used, String path) {
  var candidate = path;
  var index = 2;
  while (!used.add(candidate)) {
    candidate = _withSuffix(path, index);
    index++;
  }
  return candidate;
}

/// Item ids that still need an upload. Unchanged manifest rows are omitted.
Map<String, int> pendingSnapshotItemIds(Map<String, dynamic> snapshot) {
  final pending = <String, int>{};
  final items = snapshot['items'];
  if (items is! List) return pending;
  for (final raw in items) {
    if (raw is! Map) continue;
    final status = raw['status'];
    final path = raw['logical_path'];
    final id = jsonInt(raw['id']);
    if ((status == 'pending' || status == 'failed') && path is String && id != null) {
      pending[path] = id;
    }
  }
  return pending;
}

String _posix(String value) => value.replaceAll('\\', '/');

String _basename(String value) {
  final parts = _posix(value).split('/');
  for (var index = parts.length - 1; index >= 0; index--) {
    if (parts[index].isNotEmpty) return parts[index];
  }
  return 'untitled';
}

String _segment(String value) {
  final cleaned = value.replaceAll('\x00', '').replaceAll('\\', '/').trim();
  final base = _basename(cleaned);
  final safe = base.replaceAll(RegExp(r'[^A-Za-z0-9._ -]'), '_');
  final trimmed = safe.trim();
  if (trimmed.isEmpty || trimmed == '.' || trimmed == '..') return 'untitled';
  return trimmed.length > 180 ? trimmed.substring(0, 180) : trimmed;
}

String _withSuffix(String path, int index) {
  final slash = path.lastIndexOf('/');
  final name = slash >= 0 ? path.substring(slash + 1) : path;
  final prefix = slash >= 0 ? path.substring(0, slash + 1) : '';
  final dot = name.lastIndexOf('.');
  if (dot > 0) {
    return '$prefix${name.substring(0, dot)}-$index${name.substring(dot)}';
  }
  return '$prefix$name-$index';
}
