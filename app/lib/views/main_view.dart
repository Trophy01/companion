import 'dart:math' as math;
import 'package:material_ui/material_ui.dart';
import '../core/look.dart';
import '../core/pc.dart';
import '../ui/kit.dart';
import 'media_bar.dart';

class MainView extends StatelessWidget {
  const MainView({super.key});

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Expanded(
          child: Row(
            children: [
              Expanded(
                flex: 5,
                child: TopicBuilder(
                  'stats',
                  (context, Json d) => SystemCard(data: d),
                ),
              ),
              const SizedBox(width: kGap),
              Expanded(
                flex: 7,
                child: TopicBuilder(
                  'notifications',
                  (context, Json d) => NotificationsCard(data: d),
                ),
              ),
            ],
          ),
        ),
        const SizedBox(height: kGap),
        const MediaBar(),
      ],
    );
  }
}

class SystemCard extends StatelessWidget {
  final Json data;
  const SystemCard({super.key, required this.data});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final cpu = (data['cpu'] as num?)?.toDouble() ?? 0;
    final memUsed = (data['mem_used'] as num?)?.toInt() ?? 0;
    final memTotal = (data['mem_total'] as num?)?.toInt() ?? 1;
    final memPct = memTotal > 0 ? (memUsed / memTotal * 100).clamp(0, 100).toDouble() : 0.0;
    final temp = data['temp'] as num?;
    final fan = data['fan'] as num?;
    final battery = data['battery'] as Map<String, dynamic>?;
    final disks = (data['disks'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    final uptime = (data['uptime'] as num?)?.toInt() ?? 0;

    return Glass(
      padding: const EdgeInsets.all(16),
      child: SingleChildScrollView(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(child: _Gauge(label: 'CPU', value: cpu, color: p.accent)),
                const SizedBox(width: kGap),
                Expanded(child: _Gauge(label: 'Memory', value: memPct, color: p.good)),
              ],
            ),
            const SizedBox(height: kGap),
            _row('Temp', temp != null ? '${temp.toInt()}°C' : '–'),
            _row('Fan', fan != null ? '${fan.toInt()} RPM' : '–'),
            if (battery != null)
              _row('Battery', '${battery['percent'] ?? '–'}% ${battery['charging'] == true ? '(Charging)' : ''}'),
            ...disks.map((d) {
              final mount = d['mount'] as String? ?? 'Unknown';
              final used = (d['used'] as num?)?.toInt() ?? 0;
              final total = (d['total'] as num?)?.toInt() ?? 1;
              final pct = total > 0 ? used / total : 0.0;
              return Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(mount, style: const TextStyle(fontSize: 14)),
                    LinearProgressIndicator(value: pct, minHeight: 4),
                  ],
                ),
              );
            }),
            const SizedBox(height: 8),
            _row('Uptime', _formatUptime(uptime)),
            _NetworkSummary(data: data),
            const SizedBox(height: 8),
            _AgentSummary(),
          ],
        ),
      ),
    );
  }

  Widget _row(String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Row(
        children: [
          SizedBox(width: 100, child: Text(label, style: const TextStyle(fontSize: 14))),
          Expanded(child: Text(value, style: const TextStyle(fontSize: 14))),
        ],
      ),
    );
  }

  String _formatUptime(int seconds) {
    final h = seconds ~/ 3600;
    final m = (seconds % 3600) ~/ 60;
    return '$h h $m m';
  }
}

class _Gauge extends StatelessWidget {
  final String label;
  final double value;
  final Color color;
  const _Gauge({required this.label, required this.value, required this.color});

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(label, style: const TextStyle(fontSize: 14)),
        const SizedBox(height: 4),
        AspectRatio(
          aspectRatio: 1,
          child: TweenAnimationBuilder<double>(
            tween: Tween(begin: 0, end: value),
            duration: const Duration(milliseconds: 700),
            curve: spring,
            builder: (context, val, _) => CustomPaint(
              painter: _GaugePainter(value: val, color: color),
            ),
          ),
        ),
      ],
    );
  }
}

class _GaugePainter extends CustomPainter {
  final double value;
  final Color color;
  _GaugePainter({required this.value, required this.color});

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final radius = size.width / 2 - 4;
    final paint = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 8
      ..strokeCap = StrokeCap.round;

    canvas.drawCircle(center, radius, Paint()..color = color.withValues(alpha: 0.1));
    canvas.drawArc(
      Rect.fromCircle(center: center, radius: radius),
      -math.pi / 2,
      2 * math.pi * (value / 100),
      false,
      paint,
    );
    final text = TextPainter(
      text: TextSpan(text: '${value.toInt()}%', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
      textDirection: TextDirection.ltr,
    )..layout();
    text.paint(canvas, center - Offset(text.width / 2, text.height / 2));
  }

  @override
  bool shouldRepaint(covariant _GaugePainter old) => value != old.value;
}

class NetworkCard extends StatelessWidget {
  final Json data;
  const NetworkCard({super.key, required this.data});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final net = data['net'] as Map<String, dynamic>?;
    final down = (net?['down'] as num?)?.toInt() ?? 0;
    final up = (net?['up'] as num?)?.toInt() ?? 0;
    final iface = net?['iface'] as String? ?? 'Unknown';

    return Glass(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(iface, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
          const SizedBox(height: 16),
          Row(
            children: [
              Icon(Icons.arrow_downward, color: p.accent, size: 24),
              const SizedBox(width: 8),
              Expanded(child: Text(_human(down), style: const TextStyle(fontSize: 16))),
            ],
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Icon(Icons.arrow_upward, color: p.good, size: 24),
              const SizedBox(width: 8),
              Expanded(child: Text(_human(up), style: const TextStyle(fontSize: 16))),
            ],
          ),
        ],
      ),
    );
  }

  String _human(int bytes) {
    if (bytes < 1024) return '$bytes B/s';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB/s';
    return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB/s';
  }
}

class AgentsCard extends StatelessWidget {
  final Json data;
  const AgentsCard({super.key, required this.data});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final rawAgents = data['agents'];
    final agents = rawAgents is Map
        ? rawAgents.values
            .whereType<Map>()
            .map((agent) => agent.cast<String, dynamic>())
            .toList()
        : const <Map<String, dynamic>>[];

    return Glass(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Agents', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
          const SizedBox(height: 8),
          Expanded(
            child: agents.isEmpty
                ? const Center(child: Text('No agents running'))
                : ListView(
                    children: agents.map((a) {
                      final label = a['label'] as String? ?? 'Unknown';
                      final id = a['id'] as String? ?? label;
                      final status = a['status'] as String? ?? 'idle';
                      final detail = a['detail'] as String? ?? '';
                      final isWorking =
                          status == 'working' ||
                          status == 'running' ||
                          status == 'active';
                      return Padding(
                        padding: const EdgeInsets.symmetric(vertical: 4),
                        child: Row(
                          children: [
                            Container(
                              key: ValueKey('agent-status-$id'),
                              width: 12,
                              height: 12,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: isWorking ? p.good : p.dim,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(label, style: const TextStyle(fontSize: 14)),
                                  if (detail.isNotEmpty)
                                    Text(detail, style: TextStyle(fontSize: 12, color: p.dim)),
                                ],
                              ),
                            ),
                          ],
                        ),
                      );
                    }).toList(),
                  ),
          ),
        ],
      ),
    );
  }
}

class NotificationsCard extends StatelessWidget {
  final Json data;
  const NotificationsCard({super.key, required this.data});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final items = (data['items'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
    final unread = (data['unread'] as num?)?.toInt() ?? 0;

    return Glass(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              Text('Notifications', style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
              if (unread > 0)
                Text('$unread unread', style: TextStyle(fontSize: 12, color: p.warn)),
              Tap(
                onTap: () => runCommand(context, 'notifications.clear'),
                child: Text('Clear', style: TextStyle(fontSize: 14, color: p.accent)),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Expanded(
            child: items.isEmpty
                ? const Center(child: Text('All caught up'))
                : ListView(
                    children: items.map((n) {
                      final id = n['id'] as int? ?? 0;
                      final app = n['app'] as String? ?? 'App';
                      final title = n['title'] as String? ?? '';
                      final body = n['body'] as String? ?? '';
                      final urgency = (n['urgency'] as num?)?.toInt() ?? 0;
                      final time = (n['time'] as num?)?.toInt() ?? 0;
                      final relativeTime = _relativeTime(time);

                      return Dismissible(
                        key: ValueKey(id),
                        direction: DismissDirection.endToStart,
                        background: Container(color: p.bad),
                        onDismissed: (direction) {
                          runCommand(context, 'notifications.dismiss', args: {'id': id});
                        },
                        child: Container(
                          padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 12),
                          decoration: BoxDecoration(
                            border: Border(
                              left: BorderSide(color: urgency == 2 ? p.bad : p.dim, width: 4),
                            ),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                children: [
                                  Text(app, style: const TextStyle(fontSize: 12)),
                                  Text(relativeTime, style: TextStyle(fontSize: 12, color: p.dim)),
                                ],
                              ),
                              Text(title, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                              Text(
                                body,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: TextStyle(fontSize: 12, color: p.dim),
                              ),
                            ],
                          ),
                        ),
                      );
                    }).toList(),
                  ),
          ),
        ],
      ),
    );
  }

  String _relativeTime(int unixSeconds) {
    final now = DateTime.now().millisecondsSinceEpoch ~/ 1000;
    final diff = now - unixSeconds;
    if (diff < 60) return 'Just now';
    if (diff < 3600) return '${diff ~/ 60}m ago';
    if (diff < 86400) return '${diff ~/ 3600}h ago';
    return '${diff ~/ 86400}d ago';
  }
}

class _NetworkSummary extends StatelessWidget {
  final Json data;
  const _NetworkSummary({required this.data});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final net = data['net'] as Map<String, dynamic>?;
    final down = (net?['down'] as num?)?.toInt() ?? 0;
    final up = (net?['up'] as num?)?.toInt() ?? 0;
    final iface = net?['iface'] as String? ?? 'Network';
    String human(int bytes) {
      if (bytes < 1024) return '$bytes B/s';
      if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB/s';
      return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB/s';
    }

    return Padding(
      padding: const EdgeInsets.only(top: 6),
      child: Row(
        children: [
          Expanded(child: Text(iface, style: const TextStyle(fontSize: 14, fontWeight: FontWeight.w600))),
          Icon(Icons.arrow_downward, size: 16, color: p.accent),
          const SizedBox(width: 4),
          Text(human(down), style: const TextStyle(fontSize: 13)),
          const SizedBox(width: 10),
          Icon(Icons.arrow_upward, size: 16, color: p.good),
          const SizedBox(width: 4),
          Text(human(up), style: const TextStyle(fontSize: 13)),
        ],
      ),
    );
  }
}

class _AgentSummary extends StatelessWidget {
  const _AgentSummary();

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    return ValueListenableBuilder<Json>(
      valueListenable: Pc.instance.topic('agents'),
      builder: (context, topic, _) {
        final raw = topic['agents'];
        final agents = raw is Map
            ? raw.values.whereType<Map>().map((e) => e.cast<String, dynamic>()).toList()
            : const <Map<String, dynamic>>[];
        if (agents.isEmpty) return const SizedBox.shrink();
        return Wrap(
          spacing: 12,
          runSpacing: 6,
          children: agents.take(5).map((agent) {
            final label = agent['label'] as String? ?? 'Agent';
            final status = (agent['status'] as String? ?? 'idle').toLowerCase();
            final active = status == 'running' || status == 'active';
            return Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Container(
                  key: ValueKey('agent-status-${agent['id']}'),
                  width: 8,
                  height: 8,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    color: active ? p.good : p.dim,
                  ),
                ),
                const SizedBox(width: 6),
                Text(label, style: const TextStyle(fontSize: 14)),
              ],
            );
          }).toList(),
        );
      },
    );
  }
}
