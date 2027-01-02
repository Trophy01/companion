import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import '../lib/core/look.dart';
import '../lib/core/pc.dart';
import '../lib/ui/kit.dart';
import '../lib/views/agent_view.dart';

Json _sampleSnapshot({bool hermesPaused = false, List<Json> pendingJobs = const []}) => {
      'summary': {
        'total_agents': 2,
        'available_agents': 2,
        'active_sessions': 1,
        'total_sessions': 14,
        'needs_attention': 1,
        'tokens': {'total': 1520000},
        'hermes_gateway': 'running',
        'hermes_paused': hermesPaused,
      },
      'agents': {
        'hermes': {
          'id': 'hermes',
          'label': 'Hermes',
          'available': true,
          'status': hermesPaused ? 'paused' : 'online',
          'paused': hermesPaused,
          'pause_reason': hermesPaused ? 'maintenance' : null,
          'version': '1.1.2',
          'active_sessions': 1,
          'total_sessions': 10,
          'needs_attention': 1,
          'estimated_cost_usd': 1.25,
          'tokens': {'total': 1200000},
          'profiles': [
            {'name': 'default', 'total_sessions': 8},
            {'name': 'cody', 'total_sessions': 2},
          ],
          'gateway': {
            'state': 'running',
            'platforms': [
              {
                'name': 'whatsapp',
                'state': 'retrying',
                'needs_attention': true,
                'error_message': 'Bridge exited',
              },
            ],
          },
          'cron': {
            'total_jobs': 1,
            'enabled_jobs': 1,
            'jobs': [
              {
                'id': 'daily-summary',
                'name': 'Daily Summary',
                'profile': 'default',
                'schedule': '0 9 * * *',
                'enabled': true,
                'paused': false,
              },
            ],
          },
          'kanban': {
            'available': true,
            'counts': {'running': 1},
            'total': 1,
            'tasks': [
              {'id': 't1', 'title': 'Ship Agent UI', 'status': 'running'},
            ],
          },
          'sessions': [
            {
              'id': 's1',
              'profile': 'default',
              'title': 'Companion planning',
              'model': 'gemini-3.1-flash-lite',
              'branch': 'main',
              'status': 'active',
              'last_activity_at': DateTime.now().millisecondsSinceEpoch / 1000,
            },
          ],
          'recent_activity': [
            {
              'kind': 'tool_call',
              'tool': 'read_file',
              'summary': 'Called read_file',
              'timestamp': DateTime.now().millisecondsSinceEpoch / 1000,
            },
          ],
        },
        'codex': {
          'id': 'codex',
          'label': 'Codex',
          'available': true,
          'status': 'idle',
          'version': '0.180.0',
          'active_sessions': 0,
          'total_sessions': 4,
          'needs_attention': 0,
          'tokens': {'total': 320000},
          'sessions': const [],
          'recent_activity': const [],
        },
      },
      'recent_activity': const [],
      'pending_jobs': pendingJobs,
      'hermes_chat': {'enabled': true, 'reason': null},
    };

Future<void> _pumpView(
  WidgetTester tester, {
  required ValueNotifier<Json> topic,
  required StreamController<Json> events,
  required Future<dynamic> Function(String, Json) send,
}) async {
  tester.view.physicalSize = const Size(1280, 720);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
  });
  final motion = ValueNotifier<int>(0);
  addTearDown(motion.dispose);

  await tester.pumpWidget(
    MaterialApp(
      home: AppTheme(
        palette: const Palette(),
        child: SceneScope(
          scene: null,
          motion: motion,
          child: Scaffold(
            body: AgentView(
              topic: topic,
              events: events.stream,
              send: send,
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
}

void main() {
  testWidgets('empty snapshot shows waiting state and triggers refresh', (tester) async {
    final topic = ValueNotifier<Json>(const {});
    final events = StreamController<Json>.broadcast();
    final calls = <(String, Json)>[];
    addTearDown(topic.dispose);
    addTearDown(events.close);

    await _pumpView(
      tester,
      topic: topic,
      events: events,
      send: (name, args) async {
        calls.add((name, args));
        return {'ok': true};
      },
    );

    expect(find.text('Waiting for agent status…'), findsOneWidget);
    await tester.tap(find.text('Refresh'));
    await tester.pump();

    expect(calls, hasLength(1));
    expect(calls.single.$1, 'agents.refresh');
  });

  testWidgets('hermes pause requires confirmation and resume sends directly', (tester) async {
    final topic = ValueNotifier<Json>(_sampleSnapshot());
    final events = StreamController<Json>.broadcast();
    final calls = <(String, Json)>[];
    addTearDown(topic.dispose);
    addTearDown(events.close);

    await _pumpView(
      tester,
      topic: topic,
      events: events,
      send: (name, args) async {
        calls.add((name, args));
        return {'ok': true};
      },
    );

    await tester.tap(find.text('Pause'));
    await tester.pumpAndSettle();
    expect(find.text('Pause Hermes?'), findsOneWidget);

    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(calls, isEmpty);

    await tester.tap(find.text('Pause'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField), 'bedtime');
    await tester.tap(find.widgetWithText(FilledButton, 'Pause'));
    await tester.pumpAndSettle();

    expect(calls, hasLength(1));
    expect(calls.single.$1, 'agents.hermes.pause');
    expect(calls.single.$2, {'reason': 'bedtime'});

    topic.value = _sampleSnapshot(hermesPaused: true);
    await tester.pump();
    expect(find.text('Paused: maintenance'), findsOneWidget);

    await tester.tap(find.text('Resume'));
    await tester.pump();
    expect(calls, hasLength(2));
    expect(calls.last.$1, 'agents.hermes.resume');
  });

  testWidgets('selecting a session loads transcript via agents.messages', (tester) async {
    final topic = ValueNotifier<Json>(_sampleSnapshot());
    final events = StreamController<Json>.broadcast();
    final calls = <(String, Json)>[];
    addTearDown(topic.dispose);
    addTearDown(events.close);

    await _pumpView(
      tester,
      topic: topic,
      events: events,
      send: (name, args) async {
        calls.add((name, args));
        return {
          'messages': [
            {'role': 'user', 'text': 'Hello Hermes', 'timestamp': 1000},
            {'role': 'assistant', 'text': 'Hi there!', 'tool': 'web_search', 'timestamp': 1001},
          ],
        };
      },
    );

    await tester.tap(find.text('Companion planning'));
    await tester.pumpAndSettle();

    expect(calls.single.$1, 'agents.messages');
    expect(calls.single.$2, {
      'agent': 'hermes',
      'session_id': 's1',
      'limit': 40,
      'profile': 'default',
    });
    expect(find.text('Hello Hermes'), findsOneWidget);
    expect(find.text('Hi there!'), findsOneWidget);
  });

  testWidgets('hermes chat sends prompt, updates on event, and cancels pending job', (tester) async {
    final topic = ValueNotifier<Json>(
      _sampleSnapshot(pendingJobs: [
        {'job_id': 'job-99', 'prompt_preview': 'running check', 'profile': 'default'},
      ]),
    );
    final events = StreamController<Json>.broadcast();
    final calls = <(String, Json)>[];
    addTearDown(topic.dispose);
    addTearDown(events.close);

    await _pumpView(
      tester,
      topic: topic,
      events: events,
      send: (name, args) async {
        calls.add((name, args));
        if (name == 'agents.hermes.chat') {
          return {'job_id': 'job-1', 'status': 'started', 'profile': 'cody'};
        }
        return {'ok': true};
      },
    );

    // Cancel pending sidebar job.
    await tester.tap(find.text('Cancel'));
    await tester.pump();
    expect(calls.last.$1, 'agents.hermes.cancel');
    expect(calls.last.$2, {'job_id': 'job-99'});

    // Send Hermes chat prompt on selected profile.
    await tester.tap(find.text('Chat'));
    await tester.pump();
    await tester.tap(find.text('cody'));
    await tester.pump();
    await tester.enterText(find.byType(TextField), 'Status report');
    await tester.tap(find.text('Send'));
    await tester.pumpAndSettle();

    expect(calls.last.$1, 'agents.hermes.chat');
    expect(calls.last.$2, {'prompt': 'Status report', 'profile': 'cody'});
    expect(find.text('running'), findsOneWidget);

    events.add({
      'kind': 'hermes.chat.result',
      'job_id': 'job-1',
      'ok': true,
      'profile': 'cody',
      'output': 'All green',
    });
    await tester.pump();
    await tester.pump();
    expect(find.text('done'), findsOneWidget);
    expect(find.text('All green'), findsOneWidget);
  });

  testWidgets('Hermes approval controls require a valid pending identity', (tester) async {
    final topic = ValueNotifier<Json>(
      _sampleSnapshot(pendingJobs: [
        {
          'kind': 'hermes.chat',
          'job_id': 'job-approve',
          'prompt_preview': 'Approve safe operation',
          'pending_controls': [
            {
              'description': 'Do the operation?',
              'prompt_id': '',
              'execution_generation': true,
            },
            {
              'description': 'Unsafe approval identity',
              'prompt_id': 'approval id',
              'execution_generation': 3,
            },
          ],
        },
      ]),
    );
    final events = StreamController<Json>.broadcast();
    final calls = <(String, Json)>[];
    addTearDown(topic.dispose);
    addTearDown(events.close);

    await _pumpView(
      tester,
      topic: topic,
      events: events,
      send: (name, args) async {
        calls.add((name, args));
        return {'ok': true};
      },
    );

    await tester.tap(find.text('Chat'));
    await tester.pumpAndSettle();
    expect(find.text('Do the operation?'), findsNothing);
    expect(find.text('Unsafe approval identity'), findsNothing);
    expect(find.text('Approve once'), findsNothing);
    expect(find.text('Deny'), findsNothing);

    topic.value = _sampleSnapshot(pendingJobs: [
      {
        'kind': 'hermes.chat',
        'job_id': 'job-approve',
        'prompt_preview': 'Approve safe operation',
        'pending_controls': [
          {
            'description': 'Do the operation?',
            'prompt_id': 'approval-1',
            'execution_generation': 4,
          },
        ],
      },
    ]);
    await tester.pumpAndSettle();
    expect(find.text('Do the operation?'), findsOneWidget);
    await tester.tap(find.text('Approve once'));
    await tester.pump();
    expect(calls, [
      (
        'agents.hermes.approval',
        {
          'job_id': 'job-approve',
          'request_id': 'approval-1',
          'execution_generation': 4,
          'choice': 'once',
        },
      ),
    ]);
  });

  testWidgets('non-hermes agent hides chat and ops tabs; ops actions confirm', (tester) async {
    final topic = ValueNotifier<Json>(_sampleSnapshot());
    final events = StreamController<Json>.broadcast();
    final calls = <(String, Json)>[];
    addTearDown(topic.dispose);
    addTearDown(events.close);

    await _pumpView(
      tester,
      topic: topic,
      events: events,
      send: (name, args) async {
        calls.add((name, args));
        if (name == 'agents.hermes.kanban_list') {
          return {
            'tasks': [
              {'id': 't2', 'title': 'Verify integration', 'status': 'ready'},
            ],
          };
        }
        return {'ok': true};
      },
    );

    expect(find.text('Chat'), findsOneWidget);
    expect(find.text('Ops'), findsOneWidget);

    await tester.tap(find.text('Codex'));
    await tester.pump();
    expect(find.text('Chat'), findsNothing);
    expect(find.text('Ops'), findsNothing);

    await tester.tap(find.text('Hermes'));
    await tester.pump();
    await tester.tap(find.text('Ops'));
    await tester.pump();

    expect(find.text('whatsapp'), findsOneWidget);
    expect(find.text('Bridge exited'), findsOneWidget);
    expect(find.text('Daily Summary'), findsOneWidget);

    await tester.tap(find.text('Run'));
    await tester.pumpAndSettle();
    expect(find.text('Run cron job?'), findsOneWidget);
    await tester.tap(find.widgetWithText(FilledButton, 'Run'));
    await tester.pumpAndSettle();
    expect(calls.last.$1, 'agents.hermes.cron');
    expect(calls.last.$2, {'action': 'run', 'job_id': 'daily-summary', 'profile': 'default'});

    await tester.tap(find.widgetWithText(Tap, 'Refresh').last);
    await tester.pumpAndSettle();
    expect(calls.last.$1, 'agents.hermes.kanban_list');
    expect(find.text('Verify integration'), findsOneWidget);
  });
}
