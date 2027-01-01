import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../lib/core/pc.dart';
import '../lib/ui/connection_notice.dart';
import '../lib/ui/kit.dart';

void main() {
  testWidgets('a link interruption shows a check-connection notice', (
    tester,
  ) async {
    final online = ValueNotifier(true);
    final trouble = ValueNotifier(0);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionNotice(online: online, trouble: trouble),
        ),
      ),
    );
    online.value = false;
    await tester.pump();

    expect(find.text('Check connection'), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 600));
    expect(
      tester.widget<FadeTransition>(find.byType(FadeTransition)).opacity.value,
      1,
    );
    online.dispose();
    trouble.dispose();
  });

  testWidgets('the notice fades away after the link recovers', (tester) async {
    final online = ValueNotifier(false);
    final trouble = ValueNotifier(0);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionNotice(online: online, trouble: trouble),
        ),
      ),
    );
    await tester.pump();
    online.value = true;
    // Build the new animation target, then sample its interpolated value.
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    final opacity = tester
        .widget<FadeTransition>(find.byType(FadeTransition))
        .opacity
        .value;
    expect(opacity, greaterThan(0));
    expect(opacity, lessThan(1));
    await tester.pump(const Duration(milliseconds: 350));
    expect(find.text('Check connection'), findsNothing);
    online.dispose();
    trouble.dispose();
  });

  testWidgets('a persistent outage changes the notice to reconnecting', (
    tester,
  ) async {
    final online = ValueNotifier(false);
    final trouble = ValueNotifier(0);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionNotice(online: online, trouble: trouble),
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Check connection'), findsOneWidget);

    await tester.pump(const Duration(seconds: 3));
    expect(find.text('Reconnecting…'), findsOneWidget);
    online.dispose();
    trouble.dispose();
  });

  testWidgets('transport failures use the connection notice, not a snackbar', (
    tester,
  ) async {
    final online = ValueNotifier(false);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ConnectionNotice(
            online: online,
            trouble: Pc.instance.connectionTroubles,
          ),
        ),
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

  testWidgets(
    'client acknowledgement timeout shows transient connection feedback',
    (tester) async {
      final online = ValueNotifier(true);
      var sends = 0;
      final status = Pc.instance.status;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Stack(
              children: [
                Builder(
                  key: const ValueKey('command-context'),
                  builder: (_) => const SizedBox.expand(),
                ),
                ConnectionNotice(
                  online: online,
                  trouble: Pc.instance.connectionTroubles,
                ),
              ],
            ),
          ),
        ),
      );

      await runCommand(
        tester.element(find.byKey(const ValueKey('command-context'))),
        'media.next',
        send: (_, _) async {
          sends++;
          throw PcException.acknowledgementTimeout('PC');
        },
      );
      await tester.pump();

      expect(find.text('Check connection'), findsOneWidget);
      expect(find.text('PC did not respond'), findsNothing);
      expect(online.value, isTrue);
      expect(sends, 1);
      expect(Pc.instance.status, status);

      await tester.pump(const Duration(seconds: 3));
      expect(find.text('Check connection'), findsNothing);
      expect(online.value, isTrue);
      online.dispose();
    },
  );

  testWidgets('actual server command errors remain visible', (tester) async {
    final online = ValueNotifier(true);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: Stack(
            children: [
              Builder(
                key: const ValueKey('command-context'),
                builder: (_) => const SizedBox.expand(),
              ),
              ConnectionNotice(
                online: online,
                trouble: Pc.instance.connectionTroubles,
              ),
            ],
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
    expect(find.text('Check connection'), findsNothing);
    online.dispose();
  });
}
