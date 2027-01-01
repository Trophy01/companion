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
      await tester.pumpWidget(const SizedBox.shrink());
    },
  );
}
