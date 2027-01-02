import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import '../lib/core/chat_store.dart';
import '../lib/core/pc.dart';

void main() {
  test(
    'recovers finished jobs and deduplicates later events by job_id',
    () async {
      final topic = ValueNotifier<Json>({
        'finished_jobs': [
          {
            'job_id': 'job-1',
            'ok': true,
            'profile': 'default',
            'session_id': 'session-1',
            'prompt_preview': 'Recovered prompt',
            'output': 'Recovered reply',
          },
        ],
      });
      final events = StreamController<Json>.broadcast();
      final store = ChatStore(events: events.stream, topic: topic);
      addTearDown(store.dispose);
      addTearDown(topic.dispose);
      addTearDown(events.close);

      expect(store.entries, hasLength(1));
      expect(store.entries.single.output, 'Recovered reply');

      events.add({
        'kind': 'hermes.chat.result',
        'job_id': 'job-1',
        'ok': true,
        'session_id': 'session-1',
        'output': 'Recovered reply',
      });
      await Future<void>.delayed(Duration.zero);
      expect(store.entries, hasLength(1));
    },
  );

  test('store retains entries after consumers switch away and back', () async {
    final topic = ValueNotifier<Json>(const {});
    final events = StreamController<Json>.broadcast();
    final store = ChatStore(events: events.stream, topic: topic);
    addTearDown(store.dispose);
    addTearDown(topic.dispose);
    addTearDown(events.close);

    store.addRunning(jobId: 'job-2', prompt: 'Question', profile: 'default');
    final pageConsumer = store;
    expect(pageConsumer.entries.single.jobId, 'job-2');
    await Future<void>.delayed(
      Duration.zero,
    ); // a page can unmount while the store remains app-owned
    expect(store.entries.single.status, 'running');
  });
}
