import 'dart:io';

import 'package:file_picker/file_picker.dart';

/// Files and interchange data are accessed only through the platform document picker.
class FileAccessIntegration {
  Future<FilePickerResult?> pickFiles({bool interchangeOnly = false}) {
    return FilePicker.platform.pickFiles(
      allowMultiple: true,
      type: interchangeOnly ? FileType.custom : FileType.any,
      allowedExtensions: interchangeOnly ? const ['vcf', 'ics'] : null,
      withData: false,
    );
  }

  Future<void> validateInterchangeFile(String path, String filename) async {
    validateInterchangeText(await File(path).readAsString(), filename);
  }

  void validateInterchangeText(String input, String filename) {
    final lower = filename.toLowerCase();
    final text = input.toUpperCase();
    final valid = lower.endsWith('.vcf')
        ? text.contains('BEGIN:VCARD') && text.contains('END:VCARD')
        : lower.endsWith('.ics')
            ? text.contains('BEGIN:VCALENDAR') && text.contains('END:VCALENDAR')
            : false;
    if (!valid) throw FormatException('$filename is not a valid VCF or ICS interchange file');
  }
}
