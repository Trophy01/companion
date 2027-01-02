import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../lib/core/look.dart';
import '../lib/views/media_view.dart';

void main() {
  testWidgets('seek drag ignores incoming position updates', (tester) async {
    double position = 10;
    late StateSetter rebuild;

    await tester.pumpWidget(MaterialApp(
      home: AppTheme(
        palette: const Palette(),
        child: StatefulBuilder(builder: (context, setState) {
          rebuild = setState;
          return Scaffold(
            body: SeekBarWidget(
              length: 100,
              position: position,
              canSeek: true,
              status: 'Playing',
              hasPlayer: true,
              onSeek: (_) {},
              onPlayPause: () {},
              onPrevious: () {},
              onNext: () {},
            ),
          );
        }),
      ),
    ));

    final slider = find.byType(Slider);
    final gesture = await tester.startGesture(tester.getCenter(slider));
    await gesture.moveBy(const Offset(100, 0));
    position = 90;
    rebuild(() {});
    await tester.pump();

    final value = tester.widget<Slider>(slider).value;
    expect(value, greaterThan(0.1));
    expect(value, lessThan(1));
    await gesture.up();
  });

  testWidgets('transport stays available without seek and is disabled without player',
      (tester) async {
    var previous = 0;
    var playPause = 0;
    var next = 0;

    await tester.pumpWidget(MaterialApp(
      home: AppTheme(
        palette: const Palette(),
        child: Scaffold(
          body: SeekBarWidget(
            length: 100,
            position: 10,
            canSeek: false,
            status: 'Paused',
            hasPlayer: true,
            onSeek: (_) {},
            onPlayPause: () => playPause++,
            onPrevious: () => previous++,
            onNext: () => next++,
          ),
        ),
      ),
    ));

    final taps = find.byType(Tap);
    expect(taps, findsNWidgets(3));
    await tester.tap(taps.at(0));
    await tester.tap(taps.at(1));
    await tester.tap(taps.at(2));
    await tester.pump();
    expect(previous, 1);
    expect(playPause, 1);
    expect(next, 1);
  });
}
