import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import '../lib/core/look.dart';
import '../lib/core/pc.dart';
import '../lib/views/main_view.dart';

// Representative output shape from Agents._collect_all in server/agents.py.
const _agentsTopicSnapshot = <String, dynamic>{
  'summary': {
    'total_agents': 5,
    'available_agents': 3,
    'active_sessions': 2,
    'total_sessions': 12,
    'needs_attention': 1,
    'tokens': {'input': 600, 'output': 200, 'total': 800},
    'hermes_gateway': 'running',
    'hermes_paused': false,
  },
  'agents': {
    'hermes': {
      'id': 'hermes',
      'label': 'Hermes',
      'available': true,
      'status': 'running',
      'active_sessions': 1,
      'total_sessions': 4,
      'needs_attention': 1,
      'tokens': {'total': 600},
      'sessions': [],
      'recent_activity': [],
    },
    'codex': {
      'id': 'codex',
      'label': 'Codex',
      'available': true,
      'status': 'active',
      'active_sessions': 1,
      'total_sessions': 3,
      'needs_attention': 0,
      'tokens': {'total': 200},
      'sessions': [],
      'recent_activity': [],
    },
    'copilot': {
      'id': 'copilot',
      'label': 'GitHub Copilot',
      'available': true,
      'status': 'idle',
      'active_sessions': 0,
      'total_sessions': 2,
      'needs_attention': 0,
      'tokens': {'total': 0},
      'sessions': [],
      'recent_activity': [],
    },
    'claude': {
      'id': 'claude',
      'label': 'Claude Code',
      'available': false,
      'status': 'unavailable',
      'active_sessions': 0,
      'total_sessions': 0,
      'needs_attention': 0,
      'tokens': {'total': 0},
      'sessions': [],
      'recent_activity': [],
    },
    'antigravity': {
      'id': 'antigravity',
      'label': 'Antigravity',
      'available': false,
      'status': 'unavailable',
      'active_sessions': 0,
      'total_sessions': 0,
      'needs_attention': 0,
      'tokens': {'total': 0},
      'sessions': [],
      'recent_activity': [],
    },
  },
  'recent_activity': [],
  'pending_jobs': [],
};

void main() {
  testWidgets('Main renders compact gauges and notification history at 1280x800', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1280, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    Pc.instance.topic('stats').value = {
      'cpu': 42,
      'mem_used': 7,
      'mem_total': 16,
      'net': {'iface': 'eth0', 'down': 102400, 'up': 20480},
      'agents': _agentsTopicSnapshot['agents'],
      'temp': 61,
      'uptime': 7200,
    };
    Pc.instance.topic('notifications').value = {
      'unread': 2,
      'items': [
        {'id': 1, 'app': 'Calendar', 'title': 'Design review', 'body': 'Starts soon', 'urgency': 1, 'time': 0},
        {'id': 2, 'app': 'Mail', 'title': 'Release update', 'body': 'APK ready', 'urgency': 2, 'time': 0},
      ],
    };

    final motion = ValueNotifier<int>(0);
    addTearDown(motion.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: SceneScope(
            scene: null,
            motion: motion,
            child: const Scaffold(body: MainView()),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('CPU'), findsOneWidget);
    expect(find.text('Memory'), findsOneWidget);
    expect(find.text('Design review'), findsOneWidget);
    expect(find.text('Release update'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Main renders the real-shaped agents topic snapshot', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1920, 1200);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    Pc.instance.topic('stats').value = const {};
    Pc.instance.topic('notifications').value = const {};
    Pc.instance.topic('agents').value = _agentsTopicSnapshot;

    final motion = ValueNotifier<int>(0);
    addTearDown(motion.dispose);
    await tester.pumpWidget(
      MaterialApp(
        home: AppTheme(
          palette: const Palette(),
          child: SceneScope(
            scene: null,
            motion: motion,
            child: const Scaffold(body: MainView()),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Hermes'), findsOneWidget);
    expect(find.text('Codex'), findsOneWidget);
    expect(find.text('GitHub Copilot'), findsOneWidget);
    expect(find.text('Claude Code'), findsOneWidget);
    expect(find.text('Antigravity'), findsOneWidget);
    for (final id in ['hermes', 'codex']) {
      final indicator = tester.widget<Container>(
        find.byKey(ValueKey('agent-status-$id')),
      );
      expect(
        (indicator.decoration! as BoxDecoration).color,
        const Palette().good,
      );
    }
    final idleIndicator = tester.widget<Container>(
      find.byKey(const ValueKey('agent-status-copilot')),
    );
    expect(
      (idleIndicator.decoration! as BoxDecoration).color,
      const Palette().dim,
    );
    expect(tester.takeException(), isNull);
  });
}
