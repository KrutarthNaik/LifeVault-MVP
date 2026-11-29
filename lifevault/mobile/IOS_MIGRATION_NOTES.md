# iOS migration integration notes

The Flutter sources use the system Photos library permission to enumerate explicitly selected photos/videos and the system document picker for files. This repository does not include the generated `ios/Runner` host project, so the usage strings below must be present in the host app before building for iOS.

## Required Xcode configuration

Add these keys to `ios/Runner/Info.plist` after generating the iOS platform folder:

```xml
<key>NSPhotoLibraryUsageDescription</key>
<string>LifeVault uses selected Photos files to create encrypted personal backups.</string>
<key>NSPhotoLibraryAddUsageDescription</key>
<string>LifeVault saves restored photos back to your photo library only when you choose to restore them.</string>
<key>NSContactsUsageDescription</key>
<string>LifeVault reads or restores contacts only when you choose a contacts backup or restore.</string>
<key>NSCalendarsUsageDescription</key>
<string>LifeVault reads or restores calendar events only when you choose a calendar backup or restore.</string>
<key>NSCalendarsFullAccessUsageDescription</key>
<string>LifeVault needs calendar access to preview and back up events or restore selected events.</string>
<key>NSCalendarsWriteOnlyAccessUsageDescription</key>
<string>LifeVault adds calendar events only when you choose to restore them.</string>
<key>UIFileSharingEnabled</key>
<true/>
<key>LSSupportsOpeningDocumentsInPlace</key>
<true/>
```

## Supported scope

- Explicitly selected media from the iOS Photos library (including limited library access)
- User-selected iCloud Drive or Files documents
- Encrypted backup upload
- Individual restore/download
- Migration item status and counts
- Native Contacts access with user selection; iOS limited Contacts access restores only from contacts made visible by the user
- Native Calendar read/write on iOS 13 and later, with explicit event and destination-calendar selection

## Not silently supported

- Full system backup
- SMS
- Call history
- WhatsApp or app-private data
- Installed-app state
- Password or passkey synchronization

Contact and calendar fields not represented by the cross-platform native provider may not round-trip. VCF/ICS file download remains available for unsupported fields. The generated iOS host project must include the usage descriptions above.

The app must never report these categories as migrated. The backend records unsupported categories separately.
