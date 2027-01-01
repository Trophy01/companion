import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../lib/core/look.dart';
import '../lib/core/pc.dart';
import '../lib/views/pairing_view.dart';

void main() {
  final pc = FoundPc('Living room PC', '192.168.1.20', 8787);

  testWidgets('selecting a PC starts pairing exactly once', (tester) async {
    final selected = <FoundPc>[];
    final motion = ValueNotifier<int>(0);

    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: SceneScope(
            scene: null,
            motion: motion,
            child: PairingView(
              discover: () async => [pc],
              startPairing: (selectedPc) async => selected.add(selectedPc),
            ),
          ),
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.text(pc.host));
    await tester.pump();

    expect(selected, hasLength(1));
    expect(selected.single, same(pc));
    expect(tester.widget<TextField>(find.byType(TextField)).enabled, isTrue);
    motion.dispose();
  });

  testWidgets('pair-start failure is shown and Back allows retry', (
    tester,
  ) async {
    var attempts = 0;
    final motion = ValueNotifier<int>(0);

    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: SceneScope(
            scene: null,
            motion: motion,
            child: PairingView(
              discover: () async => [pc],
              startPairing: (_) async {
                attempts++;
                if (attempts == 1) throw StateError('Pair start failed');
              },
            ),
          ),
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.text(pc.host));
    await tester.pump();
    await tester.pump();

    expect(find.textContaining('Pair start failed'), findsOneWidget);
    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.enabled, isFalse);

    await tester.tap(find.text('Back'));
    await tester.pump();

    expect(find.text(pc.host), findsOneWidget);
    expect(find.textContaining('Enter the code shown on'), findsNothing);
    await tester.tap(find.text(pc.host));
    await tester.pump();

    expect(attempts, 2);
    motion.dispose();
  });

  testWidgets('code entry stays disabled while pair start is pending', (
    tester,
  ) async {
    final pairStart = Completer<void>();
    final motion = ValueNotifier<int>(0);

    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: SceneScope(
            scene: null,
            motion: motion,
            child: PairingView(
              discover: () async => [pc],
              startPairing: (_) => pairStart.future,
            ),
          ),
        ),
      ),
    );
    await tester.pump();

    await tester.tap(find.text(pc.host));
    await tester.pump();

    final field = tester.widget<TextField>(find.byType(TextField));
    expect(field.enabled, isFalse);
    pairStart.complete();
    await tester.pump();
    motion.dispose();
  });
}
