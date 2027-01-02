import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../lib/core/look.dart';
import '../lib/views/media_bar.dart';

void main() {
  testWidgets('album art disc rotates only while playing', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: const Scaffold(
            body: AlbumArt(
              url: null,
              size: 96,
              disc: true,
              isPlaying: true,
            ),
          ),
        ),
      ),
    );

    final playingBefore = tester.widget<RotationTransition>(
      find.byType(RotationTransition).first,
    ).turns;
    await tester.pump(const Duration(milliseconds: 500));
    final playingAfter = tester.widget<RotationTransition>(
      find.byType(RotationTransition).first,
    ).turns;
    expect(playingAfter.value, isNot(playingBefore.value));

    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: const Scaffold(
            body: AlbumArt(
              url: null,
              size: 96,
              disc: true,
              isPlaying: false,
            ),
          ),
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.byType(RotationTransition), findsNWidgets(1));
  });
}
