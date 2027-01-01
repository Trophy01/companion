import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../lib/core/look.dart';
import '../lib/core/pc.dart';
import '../lib/views/media_bar.dart';

void main() {
  testWidgets(
    'an unreleased drag reconciles to the audio topic after reconnect',
    (tester) async {
      final pc = Pc.instance;
      final previousStatus = pc.status;
      addTearDown(() {
        pc.status = previousStatus;
        pc.notifyListeners();
      });
      pc.status = PcStatus.online;
      pc.notifyListeners();

      final sent = <int>[];
      const remoteVolume = 30;
      var topicRevision = Object();

      Widget buildSlider() => MaterialApp(
            home: AppTheme(
              palette: const Palette(),
              child: Scaffold(
                body: VolumeSlider(
                  value: remoteVolume,
                  topicRevision: topicRevision,
                  onChanged: (value) async {
                    sent.add(value);
                  },
                ),
              ),
            ),
          );

      await tester.pumpWidget(buildSlider());
      final slider = find.byType(Slider);
      final rect = tester.getRect(slider);
      final gesture = await tester.startGesture(
        Offset(rect.left + rect.width * .25, rect.center.dy),
      );
      await gesture.moveTo(Offset(rect.left + rect.width * .8, rect.center.dy));
      await tester.pump();
      expect(find.text('30%'), findsNothing);

      pc.status = PcStatus.connecting;
      pc.notifyListeners();
      await tester.pump();

      final commandsBeforeReconnect = sent.length;
      pc.status = PcStatus.online;
      pc.notifyListeners();
      await tester.pump();
      expect(sent, hasLength(commandsBeforeReconnect));

      topicRevision = Object();
      await tester.pumpWidget(buildSlider());
      expect(find.text('30%'), findsOneWidget);

      await gesture.up();
      await tester.pump();
      expect(sent, hasLength(commandsBeforeReconnect));

      final refreshedRect = tester.getRect(slider);
      final nextGesture = await tester.startGesture(
        Offset(
          refreshedRect.left + refreshedRect.width * .25,
          refreshedRect.center.dy,
        ),
      );
      await nextGesture.moveTo(
        Offset(
          refreshedRect.left + refreshedRect.width * .8,
          refreshedRect.center.dy,
        ),
      );
      await tester.pump();
      await nextGesture.up();
      await tester.pump();
      expect(sent.length, greaterThan(commandsBeforeReconnect));

      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'release before the post-reconnect topic update is discarded',
    (tester) async {
      final pc = Pc.instance;
      final previousStatus = pc.status;
      addTearDown(() {
        pc.status = previousStatus;
        pc.notifyListeners();
      });
      pc.status = PcStatus.online;
      pc.notifyListeners();

      final sent = <int>[];
      var topicRevision = Object();
      await tester.pumpWidget(
        MaterialApp(
          home: AppTheme(
            palette: const Palette(),
            child: Scaffold(
              body: VolumeSlider(
                value: 30,
                topicRevision: topicRevision,
                onChanged: (value) async {
                  sent.add(value);
                },
              ),
            ),
          ),
        ),
      );

      final slider = find.byType(Slider);
      final rect = tester.getRect(slider);
      final gesture = await tester.startGesture(
        Offset(rect.left + rect.width * .25, rect.center.dy),
      );
      await gesture.moveTo(Offset(rect.left + rect.width * .8, rect.center.dy));
      await tester.pump();

      pc.status = PcStatus.connecting;
      pc.notifyListeners();
      await tester.pump();
      pc.status = PcStatus.online;
      pc.notifyListeners();
      await tester.pump();

      final sentBeforeRelease = sent.length;
      await gesture.up();
      await tester.pump();
      expect(sent, hasLength(sentBeforeRelease));

      topicRevision = Object();
      await tester.pumpWidget(
        MaterialApp(
          home: AppTheme(
            palette: const Palette(),
            child: Scaffold(
              body: VolumeSlider(
                value: 30,
                topicRevision: topicRevision,
                onChanged: (value) async {
                  sent.add(value);
                },
              ),
            ),
          ),
        ),
      );
      expect(find.text('30%'), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'a new drag is accepted while waiting for the reconnect topic update',
    (tester) async {
      final pc = Pc.instance;
      final previousStatus = pc.status;
      addTearDown(() {
        pc.status = previousStatus;
        pc.notifyListeners();
      });
      pc.status = PcStatus.online;
      pc.notifyListeners();

      final sent = <int>[];
      var topicRevision = Object();
      Widget buildSlider() => MaterialApp(
            home: AppTheme(
              palette: const Palette(),
              child: Scaffold(
                body: VolumeSlider(
                  value: 30,
                  topicRevision: topicRevision,
                  onChanged: (value) async {
                    sent.add(value);
                  },
                ),
              ),
            ),
          );
      await tester.pumpWidget(buildSlider());
      final slider = find.byType(Slider);
      var rect = tester.getRect(slider);

      final interruptedGesture = await tester.startGesture(
        Offset(rect.left + rect.width * .25, rect.center.dy),
      );
      await interruptedGesture.moveTo(
        Offset(rect.left + rect.width * .8, rect.center.dy),
      );
      await tester.pump();

      pc.status = PcStatus.connecting;
      pc.notifyListeners();
      await tester.pump();
      pc.status = PcStatus.online;
      pc.notifyListeners();
      await tester.pump();
      final sentBeforeInterruptedRelease = sent.length;
      await interruptedGesture.up();
      await tester.pump();
      expect(sent, hasLength(sentBeforeInterruptedRelease));

      rect = tester.getRect(slider);
      final freshGesture = await tester.startGesture(
        Offset(rect.left + rect.width * .25, rect.center.dy),
      );
      await freshGesture.moveTo(
        Offset(rect.left + rect.width * .7, rect.center.dy),
      );
      await tester.pump();
      final freshValue = tester.widget<Slider>(slider).value.round();
      expect(sent.length, greaterThan(sentBeforeInterruptedRelease));

      topicRevision = Object();
      await tester.pumpWidget(buildSlider());
      expect(tester.widget<Slider>(slider).value.round(), freshValue);

      await freshGesture.up();
      await tester.pump();
      expect(sent.last, freshValue);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );

  testWidgets(
    'a release made while offline flushes its exact value after reconnect',
    (tester) async {
      final pc = Pc.instance;
      final previousStatus = pc.status;
      addTearDown(() {
        pc.status = previousStatus;
        pc.notifyListeners();
      });
      pc.status = PcStatus.online;
      pc.notifyListeners();

      final sent = <int>[];
      await tester.pumpWidget(
        MaterialApp(
          home: AppTheme(
            palette: const Palette(),
            child: Scaffold(
              body: VolumeSlider(
                value: 30,
                topicRevision: Object(),
                onChanged: (value) async {
                  sent.add(value);
                },
              ),
            ),
          ),
        ),
      );

      final slider = find.byType(Slider);
      final rect = tester.getRect(slider);
      final gesture = await tester.startGesture(
        Offset(rect.left + rect.width * .25, rect.center.dy),
      );
      await gesture.moveTo(Offset(rect.left + rect.width * .8, rect.center.dy));
      await tester.pump();

      pc.status = PcStatus.connecting;
      pc.notifyListeners();
      await tester.pump();
      final sentBeforeRelease = sent.length;
      final explicitValue = tester.widget<Slider>(slider).value.round();
      await gesture.up();
      await tester.pump();
      expect(sent, hasLength(sentBeforeRelease));

      pc.status = PcStatus.online;
      pc.notifyListeners();
      await tester.pump();
      expect(sent.last, explicitValue);
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
