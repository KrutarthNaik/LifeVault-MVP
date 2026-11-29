# Android setup notes

After running `flutter create --platforms=android,ios .` in this directory:

1. In `android/app/src/main/AndroidManifest.xml`, ensure the following is inside the root `<manifest>` element:

```xml
<uses-permission android:name="android.permission.INTERNET" />
<uses-permission android:name="android.permission.READ_MEDIA_IMAGES" />
<uses-permission android:name="android.permission.READ_MEDIA_VIDEO" />
<uses-permission android:name="android.permission.READ_MEDIA_VISUAL_USER_SELECTED" />
<uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE" android:maxSdkVersion="32" />
<uses-permission android:name="android.permission.READ_CONTACTS" />
<uses-permission android:name="android.permission.WRITE_CONTACTS" />
<uses-permission android:name="android.permission.READ_CALENDAR" />
<uses-permission android:name="android.permission.WRITE_CALENDAR" />
```

2. For local development only, if your API is served over plain HTTP, add `android:usesCleartextTraffic="true"` to the `<application ...>` element. Remove this setting for production and use HTTPS.

3. Android emulator access to the host machine commonly uses `http://10.0.2.2:8000/api/v1`. A physical phone must use your computer's LAN IP address, for example `http://192.168.1.10:8000/api/v1`, and both devices must be on the same network.

4. Run:

```bash
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000/api/v1
```

The app uses Android's file picker. The user explicitly selects files; it does not crawl the entire device storage.


The mobile app requests media-library access only when the user chooses **Choose photos and videos**. It displays the current full/selected access state and supports opening Android settings or the OS limited-selection editor. Media is selected explicitly and uploaded through LifeVault's client-encrypted resumable upload path. The system file picker remains the path for documents and VCF/ICS files; it does not require broad storage permission.

Native contact and calendar controls request provider permissions only when selected. Contacts can be read, exported to VCF and restored as individual contacts. Calendar events can be read, exported to ICS and restored into a selected writable calendar. Add the four contacts/calendar permissions above to the generated Android manifest. The app keeps the explicit `.vcf`/`.ics` system picker workflows as well. The native calendar plugin requires Android minSdk 24 and target/compile SDK 35; set these in the generated project before building.

Mobile queued file uploads preserve the AES-GCM nonce and server chunk-session ID so retries can resume when the app next opens and the selected source is still available; Android/iOS OS background scheduling is not included. Scheduled background runs remain supported through the enrolled Windows/macOS desktop agent.
