import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import '../lib/core/volume_command_queue.dart';

void main() {
  testWidgets(
    'sends at most once per cadence and keeps only the latest value',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final queue = VolumeCommandQueue(
        send: (value) async {
          sent.add(value);
        },
        isOnline: () => online,
      );

      queue.update(10);
      queue.update(20);
      queue.update(30);
      await tester.pump();
      expect(sent, [10]);

      await tester.pump(const Duration(milliseconds: 249));
      expect(sent, [10]);
      await tester.pump(const Duration(milliseconds: 1));
      expect(sent, [10, 30]);

      queue.dispose();
    },
  );

  testWidgets(
    'bounds backlog to one latest value while an acknowledgement is delayed',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final firstAck = Completer<void>();
      final queue = VolumeCommandQueue(
        send: (value) {
          sent.add(value);
          return sent.length == 1 ? firstAck.future : Future<void>.value();
        },
        isOnline: () => online,
      );

      queue.update(1);
      await tester.pump();
      queue.update(2);
      queue.update(3);
      queue.update(4);
      await tester.pump(const Duration(seconds: 1));
      expect(sent, [1]);

      firstAck.complete();
      await tester.pump();
      expect(sent, [1, 4]);

      queue.dispose();
    },
  );

  testWidgets(
    'release immediately flushes the exact final value',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final queue = VolumeCommandQueue(
        send: (value) async {
          sent.add(value);
        },
        isOnline: () => online,
      );

      queue.update(10);
      queue.update(20);
      queue.release(27);
      await tester.pump();

      expect(sent, [10, 27]);
      queue.dispose();
    },
  );

  testWidgets(
    'disconnect drops an unreleased intermediate value',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final queue = VolumeCommandQueue(
        send: (value) async {
          sent.add(value);
        },
        isOnline: () => online,
      );

      queue.update(10);
      queue.update(20);
      await tester.pump();
      expect(sent, [10]);

      online = false;
      queue.connectionChanged();
      online = true;
      queue.connectionChanged();
      await tester.pump();
      expect(sent, [10]);

      queue.dispose();
    },
  );

  testWidgets(
    'offline updates are discarded and the released value sends on reconnect',
    (tester) async {
      var online = false;
      final sent = <int>[];
      final queue = VolumeCommandQueue(
        send: (value) async {
          sent.add(value);
        },
        isOnline: () => online,
      );

      queue.update(10);
      queue.release(42);
      await tester.pump();
      expect(sent, isEmpty);

      online = true;
      queue.connectionChanged();
      await tester.pump();
      expect(sent, [42]);

      queue.dispose();
    },
  );

  testWidgets(
    'a release made during a disconnect is the only buffered value',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final queue = VolumeCommandQueue(
        send: (value) async {
          sent.add(value);
        },
        isOnline: () => online,
      );

      queue.update(10);
      queue.update(20);
      await tester.pump();
      expect(sent, [10]);

      online = false;
      queue.connectionChanged();
      queue.release(47);
      await tester.pump();
      expect(sent, [10]);

      online = true;
      queue.connectionChanged();
      await tester.pump();
      expect(sent, [10, 47]);

      queue.dispose();
    },
  );

  testWidgets(
    'reconnect sends the newest released value after an in-flight command',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final firstAck = Completer<void>();
      final queue = VolumeCommandQueue(
        send: (value) {
          sent.add(value);
          return sent.length == 1 ? firstAck.future : Future<void>.value();
        },
        isOnline: () => online,
      );

      queue.release(40);
      queue.release(62);
      online = false;
      queue.connectionChanged();
      firstAck.completeError(StateError('connection lost'));
      await tester.pump();
      expect(sent, [40]);

      online = true;
      queue.connectionChanged();
      await tester.pump();
      expect(sent, [40, 62]);

      queue.dispose();
    },
  );

  testWidgets(
    'disposal cancels pending updates and ignores late acknowledgements',
    (tester) async {
      var online = true;
      final sent = <int>[];
      final firstAck = Completer<void>();
      final queue = VolumeCommandQueue(
        send: (value) {
          sent.add(value);
          return firstAck.future;
        },
        isOnline: () => online,
      );

      queue.update(1);
      queue.update(2);
      queue.dispose();
      await tester.pump(const Duration(seconds: 1));
      firstAck.complete();
      await tester.pump();

      expect(sent, [1]);
    },
  );

  testWidgets(
    'stale offline release is discarded after ten seconds',
    (tester) async {
      var online = false;
      var now = DateTime(2027, 1, 1);
      final sent = <int>[];
      final queue = VolumeCommandQueue(
        send: (value) async => sent.add(value),
        isOnline: () => online,
        now: () => now,
      );

      queue.release(42);
      now = now.add(const Duration(seconds: 11));
      online = true;
      queue.connectionChanged();
      await tester.pump();

      expect(sent, isEmpty);
      queue.dispose();
    },
  );
}
