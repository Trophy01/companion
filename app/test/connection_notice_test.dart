import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../lib/core/pc.dart';
import '../lib/ui/connection_notice.dart';
import '../lib/ui/kit.dart';

void main() {
  testWidgets('a link interruption shows a check-connection notice', (
    tester,
  ) async {
    final online = ValueNotifier(true);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: ConnectionNotice(online: online)),
      ),
    );
    online.value = false;
    await tester.pump();

    expect(find.text('Check connection'), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 600));
    expect(
      tester.widget<AnimatedOpacity>(find.byType(AnimatedOpacity)).opacity,
      1,
    );
    online.dispose();
  });

  testWidgets('the notice fades away after the link recovers', (tester) async {
    final online = ValueNotifier(false);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: ConnectionNotice(online: online)),
      ),
    );
    await tester.pump();
    online.value = true;
    await tester.pump(const Duration(milliseconds: 250));

    final opacity = tester
        .widget<AnimatedOpacity>(find.byType(AnimatedOpacity))
        .opacity;
    expect(opacity, greaterThan(0));
    expect(opacity, lessThan(1));
    await tester.pump(const Duration(milliseconds: 350));
    expect(find.text('Check connection'), findsNothing);
    online.dispose();
  });

  testWidgets('a persistent outage changes the notice to reconnecting', (
    tester,
  ) async {
    final online = ValueNotifier(false);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: ConnectionNotice(online: online)),
      ),
    );
    await tester.pump();
    expect(find.text('Check connection'), findsOneWidget);

    await tester.pump(const Duration(seconds: 3));
    expect(find.text('Reconnecting…'), findsOneWidget);
    online.dispose();
  });

  testWidgets('transport failures use the connection notice, not a snackbar', (
    tester,
  ) async {
    final online = ValueNotifier(false);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: ConnectionNotice(online: online)),
      ),
    );

    await runCommand(
      tester.element(find.byType(ConnectionNotice)),
      'media.next',
      send: (_, _) async =>
          throw PcException('Lost connection to PC', isConnectionFailure: true),
    );
    await tester.pump();

    expect(find.text('Check connection'), findsOneWidget);
    expect(find.text('Lost connection to PC'), findsNothing);
    online.dispose();
  });

  testWidgets('actual server command errors remain visible', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Builder(
            key: const ValueKey('command-context'),
            builder: (_) => const SizedBox(),
          ),
        ),
      ),
    );

    await runCommand(
      tester.element(find.byKey(const ValueKey('command-context'))),
      'media.next',
      send: (_, _) async => throw PcException('Player is unavailable'),
    );
    await tester.pump();

    expect(find.text('Player is unavailable'), findsOneWidget);
  });
}
