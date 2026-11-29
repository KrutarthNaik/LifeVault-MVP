import 'dart:io';

import 'package:photo_manager/photo_manager.dart';

class MediaLibraryAccess {
  const MediaLibraryAccess({required this.hasAccess, required this.denied, required this.label});
  final bool hasAccess;
  final bool denied;
  final String label;
}

/// Scoped photo/video library access. It never requests broad filesystem access.
class MediaLibraryIntegration {
  Future<MediaLibraryAccess> requestAccess() async {
    final state = await PhotoManager.requestPermissionExtend();
    return MediaLibraryAccess(
      hasAccess: state.isAuth || state.hasAccess,
      denied: !state.isAuth && !state.hasAccess,
      label: state.isAuth ? 'Full library access' : state.hasAccess ? 'Selected or limited library access' : 'Not granted',
    );
  }

  Future<PermissionState> currentAccess() => PhotoManager.getPermissionState(
        requestOption: const PermissionRequestOption(),
      );

  Future<List<AssetEntity>> recentAssets({int limit = 120}) async {
    if (limit < 1) return const [];
    final albums = await PhotoManager.getAssetPathList(
      onlyAll: true,
      type: RequestType.common,
    );
    if (albums.isEmpty) return const [];
    return albums.first.getAssetListPaged(page: 0, size: limit);
  }

  Future<File?> fileFor(AssetEntity asset) => asset.originFile;

  Future<AssetEntity?> resolve(String id) => AssetEntity.fromId(id);
}
