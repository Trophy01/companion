import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import '../core/look.dart';
import '../core/pc.dart';
import '../ui/kit.dart';

typedef AgentCommandSender = Future<dynamic> Function(String name, Json args);

enum _DetailTab { sessions, activity, chat, ops }

class _ChatEntry {
  _ChatEntry({
    required this.jobId,
    required this.prompt,
    required this.profile,
    required this.status,
    this.sessionId,
    this.output,
    this.error,
  });

  final String jobId;
  final String prompt;
  final String profile;
  final String? sessionId;
  String status; // running | done | error
  String? output;
  String? error;
}

/// Dashboard and Hermes control view backed by `server/agents.py` (`agents` topic).
class AgentView extends StatefulWidget {
  const AgentView({
    super.key,
    this.topic,
    this.events,
    this.send,
  });

  final ValueListenable<Json>? topic;
  final Stream<Json>? events;
  final AgentCommandSender? send;

  @override
  State<AgentView> createState() => _AgentViewState();
}

class _AgentViewState extends State<AgentView> {
  static const _agentOrder = ['hermes', 'codex', 'copilot', 'claude', 'antigravity'];

  String _selectedAgent = 'hermes';
  _DetailTab _tab = _DetailTab.sessions;
  String? _selectedSessionId;
  String? _selectedSessionTitle;
  String _selectedSessionProfile = 'default';
  String _chatProfile = 'default';
  bool _resumeSelectedSession = false;

  bool _loadingMessages = false;
  List<Json> _messages = const [];
  String? _messagesError;

  bool _loadingKanban = false;
  List<Json>? _kanbanTasks;
  String? _kanbanError;

  bool _sendingChat = false;
  final TextEditingController _promptController = TextEditingController();
  final List<_ChatEntry> _chatEntries = [];
  StreamSubscription<Json>? _eventSub;

  ValueListenable<Json> get _topic => widget.topic ?? Pc.instance.topic('agents');
  Stream<Json> get _events => widget.events ?? Pc.instance.events('agents');
  AgentCommandSender get _sender => widget.send ?? Pc.instance.send;

  @override
  void initState() {
    super.initState();
    _eventSub = _events.listen(_handleEvent);
  }

  @override
  void didUpdateWidget(covariant AgentView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.events != widget.events) {
      _eventSub?.cancel();
      _eventSub = _events.listen(_handleEvent);
    }
  }

  @override
  void dispose() {
    _eventSub?.cancel();
    _promptController.dispose();
    super.dispose();
  }

  void _handleEvent(Json event) {
    if (event['kind'] != 'hermes.chat.result') return;
    final jobId = _asString(event['job_id']);
    if (jobId == null) return;
    final ok = event['ok'] == true;
    final output = _asString(event['output']);
    final error = _asString(event['error']);
    final profile = _asString(event['profile']) ?? 'default';
    final sessionId = _asString(event['session_id']);

    if (!mounted) return;
    setState(() {
      final idx = _chatEntries.indexWhere((e) => e.jobId == jobId);
      if (idx >= 0) {
        final entry = _chatEntries[idx];
        entry.status = ok ? 'done' : 'error';
        entry.output = output;
        entry.error = error;
      } else {
        _chatEntries.insert(
          0,
          _ChatEntry(
            jobId: jobId,
            prompt: '(Remote job)',
            profile: profile,
            sessionId: sessionId,
            status: ok ? 'done' : 'error',
            output: output,
            error: error,
          ),
        );
      }
    });
  }

  Future<dynamic> _call(String name, [Json args = const {}]) async {
    final messenger = ScaffoldMessenger.maybeOf(context);
    try {
      return await _sender(name, args);
    } on PcException catch (e) {
      if (e.isConnectionFailure) {
        Pc.instance.reportConnectionTrouble();
        return null;
      }
      messenger
        ?..clearSnackBars()
        ..showSnackBar(SnackBar(content: Text(e.message)));
      return null;
    } catch (e) {
      messenger
        ?..clearSnackBars()
        ..showSnackBar(SnackBar(content: Text('$e')));
      return null;
    }
  }

  void _selectAgent(String id) {
    if (_selectedAgent == id) return;
    setState(() {
      _selectedAgent = id;
      _selectedSessionId = null;
      _selectedSessionTitle = null;
      _messages = const [];
      _messagesError = null;
      if (id != 'hermes' && (_tab == _DetailTab.chat || _tab == _DetailTab.ops)) {
        _tab = _DetailTab.sessions;
      }
    });
  }

  Future<void> _openSession(String agentId, Json session) async {
    final sid = _asString(session['id']);
    if (sid == null) return;
    final profile = _asString(session['profile']) ?? 'default';
    setState(() {
      _selectedSessionId = sid;
      _selectedSessionTitle = _asString(session['title']) ?? sid;
      _selectedSessionProfile = profile;
      _loadingMessages = true;
      _messagesError = null;
      _messages = const [];
    });

    final args = <String, dynamic>{
      'agent': agentId,
      'session_id': sid,
      'limit': 40,
      if (agentId == 'hermes') 'profile': profile,
    };
    final result = await _call('agents.messages', args);
    if (!mounted || _selectedSessionId != sid) return;
    final map = _asMap(result);
    final rawMessages = _asList(map['messages']);
    setState(() {
      _loadingMessages = false;
      if (result == null) {
        _messagesError = 'Could not load messages';
      } else {
        _messages = rawMessages;
      }
    });
  }

  void _closeSession() {
    setState(() {
      _selectedSessionId = null;
      _selectedSessionTitle = null;
      _messages = const [];
      _messagesError = null;
    });
  }

  Future<void> _confirmAndPauseHermes() async {
    final p = AppTheme.of(context);
    final reason = await showDialog<String?>(
      context: context,
      builder: (_) => _PauseHermesDialog(palette: p),
    );
    if (reason == null || !mounted) return;
    final args = reason.isEmpty ? const <String, dynamic>{} : <String, dynamic>{'reason': reason};
    await runCommand(context, 'agents.hermes.pause', args: args, send: _sender);
  }

  Future<void> _sendHermesChat() async {
    final prompt = _promptController.text.trim();
    if (prompt.isEmpty || _sendingChat) return;
    setState(() => _sendingChat = true);

    final args = <String, dynamic>{
      'prompt': prompt,
      'profile': _chatProfile,
      if (_resumeSelectedSession && _selectedAgent == 'hermes' && _selectedSessionId != null)
        'session_id': _selectedSessionId,
    };
    final result = await _call('agents.hermes.chat', args);
    if (!mounted) return;
    setState(() {
      _sendingChat = false;
      final map = _asMap(result);
      final jobId = _asString(map['job_id']);
      if (jobId != null) {
        _promptController.clear();
        _chatEntries.insert(
          0,
          _ChatEntry(
            jobId: jobId,
            prompt: prompt,
            profile: _asString(map['profile']) ?? _chatProfile,
            sessionId: _asString(map['session_id']),
            status: 'running',
          ),
        );
      }
    });
  }

  Future<void> _confirmCronAction(String action, String jobId, String profile) async {
    if (action == 'run' || action == 'pause') {
      final p = AppTheme.of(context);
      final verb = action == 'run' ? 'Run' : 'Pause';
      final ok = await showDialog<bool>(
        context: context,
        builder: (dialogContext) => AlertDialog(
          backgroundColor: const Color(0xFF1A1E24),
          title: Text('$verb cron job?', style: TextStyle(color: p.text)),
          content: Text(
            '$verb "$jobId" on profile "$profile"?',
            style: TextStyle(color: p.dim, fontSize: 13),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(dialogContext).pop(false),
              child: Text('Cancel', style: TextStyle(color: p.dim)),
            ),
            FilledButton(
              style: FilledButton.styleFrom(backgroundColor: p.accent, foregroundColor: p.onAccent),
              onPressed: () => Navigator.of(dialogContext).pop(true),
              child: Text(verb),
            ),
          ],
        ),
      );
      if (ok != true || !mounted) return;
    }
    await runCommand(
      context,
      'agents.hermes.cron',
      args: {'action': action, 'job_id': jobId, 'profile': profile},
      send: _sender,
    );
  }

  Future<void> _loadKanban() async {
    if (_loadingKanban) return;
    setState(() {
      _loadingKanban = true;
      _kanbanError = null;
    });
    final result = await _call('agents.hermes.kanban_list', {'limit': 30});
    if (!mounted) return;
    setState(() {
      _loadingKanban = false;
      if (result == null) {
        _kanbanError = 'Could not load kanban tasks';
      } else {
        _kanbanTasks = _asList(_asMap(result)['tasks']);
      }
    });
  }

  @override
  Widget build(BuildContext context) => ValueListenableBuilder<Json>(
        valueListenable: _topic,
        builder: (context, snapshot, _) {
          if (snapshot.isEmpty) {
            return _emptyState(context);
          }
          final summary = _asMap(snapshot['summary']);
          final agentsMap = _asMap(snapshot['agents']);
          final pendingJobs = _asList(snapshot['pending_jobs']);
          final orderedIds = [
            for (final id in _agentOrder)
              if (agentsMap.containsKey(id)) id,
            for (final key in agentsMap.keys)
              if (!_agentOrder.contains(key)) key,
          ];
          final activeId = orderedIds.contains(_selectedAgent)
              ? _selectedAgent
              : (orderedIds.isNotEmpty ? orderedIds.first : 'hermes');
          final selected = _asMap(agentsMap[activeId]);

          return Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Expanded(
                flex: 4,
                child: _buildSidebar(context, summary, agentsMap, orderedIds, activeId, pendingJobs),
              ),
              const SizedBox(width: kGap),
              Expanded(
                flex: 8,
                child: _buildDetail(context, activeId, selected, pendingJobs),
              ),
            ],
          );
        },
      );

  Widget _emptyState(BuildContext context) {
    final p = AppTheme.of(context);
    return Center(
      child: Glass(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.auto_awesome_rounded, color: p.dim, size: 32),
            const SizedBox(height: 12),
            Text('Waiting for agent status…', style: TextStyle(color: p.text, fontSize: 18)),
            const SizedBox(height: 6),
            Text('Agent snapshots appear here once the PC hub publishes.',
                style: TextStyle(color: p.dim, fontSize: 13)),
            const SizedBox(height: 16),
            Tap(
              label: 'Refresh agents',
              onTap: () => runCommand(context, 'agents.refresh', send: _sender),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                decoration: BoxDecoration(
                  color: p.accent,
                  borderRadius: BorderRadius.circular(18),
                ),
                child: Text('Refresh',
                    style: TextStyle(color: p.onAccent, fontWeight: FontWeight.w600)),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildSidebar(
    BuildContext context,
    Json summary,
    Json agentsMap,
    List<String> orderedIds,
    String activeId,
    List<Json> pendingJobs,
  ) {
    final p = AppTheme.of(context);
    final available = _asInt(summary['available_agents']);
    final totalAgents = _asInt(summary['total_agents']);
    final activeSessions = _asInt(summary['active_sessions']);
    final needsAttention = _asInt(summary['needs_attention']);
    final totalTokens = _asInt(_asMap(summary['tokens'])['total']);
    final hermesPaused = summary['hermes_paused'] == true;
    final hermesGateway = _asString(summary['hermes_gateway']) ?? 'unavailable';

    return Glass(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Text('Agents', style: TextStyle(color: p.text, fontSize: 20, fontWeight: FontWeight.w600)),
              const Spacer(),
              Tap(
                label: 'Refresh agents',
                onTap: () => runCommand(context, 'agents.refresh', send: _sender),
                child: Container(
                  padding: const EdgeInsets.all(8),
                  decoration: BoxDecoration(
                    color: p.faint,
                    borderRadius: BorderRadius.circular(14),
                  ),
                  child: Icon(Icons.refresh_rounded, size: 18, color: p.text),
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              _chip(p, '$available/$totalAgents ready', p.dim),
              _chip(p, '$activeSessions active', activeSessions > 0 ? p.good : p.dim),
              _chip(p, '${_formatTokens(totalTokens)} tok', p.dim),
              if (needsAttention > 0) _chip(p, '$needsAttention attention', p.warn),
            ],
          ),
          const SizedBox(height: 12),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            decoration: BoxDecoration(
              color: p.faint,
              borderRadius: BorderRadius.circular(16),
            ),
            child: Row(
              children: [
                _dot(_statusColor(p, hermesPaused ? 'paused' : hermesGateway)),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    hermesPaused ? 'Hermes paused' : 'Gateway: $hermesGateway',
                    style: TextStyle(color: p.text, fontSize: 13, fontWeight: FontWeight.w500),
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                Tap(
                  label: hermesPaused ? 'Resume Hermes' : 'Pause Hermes',
                  onTap: hermesPaused
                      ? () => runCommand(context, 'agents.hermes.resume', send: _sender)
                      : _confirmAndPauseHermes,
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                    decoration: BoxDecoration(
                      color: hermesPaused ? p.good : p.warn,
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      hermesPaused ? 'Resume' : 'Pause',
                      style: TextStyle(
                        color: p.onAccent,
                        fontSize: 12,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          Expanded(
            child: ListView(
              children: [
                for (final id in orderedIds) ...[
                  _agentTile(context, id, _asMap(agentsMap[id]), selected: id == activeId),
                  const SizedBox(height: 8),
                ],
                if (pendingJobs.isNotEmpty) ...[
                  const SizedBox(height: 6),
                  Text('Running Jobs',
                      style: TextStyle(color: p.dim, fontSize: 12, fontWeight: FontWeight.w600)),
                  const SizedBox(height: 6),
                  for (final job in pendingJobs) _pendingJobTile(context, job),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _agentTile(BuildContext context, String id, Json data, {required bool selected}) {
    final p = AppTheme.of(context);
    final label = _asString(data['label']) ?? id;
    final status = _asString(data['status']) ?? 'unavailable';
    final version = _asString(data['version']);
    final active = _asInt(data['active_sessions']);
    final total = _asInt(data['total_sessions']);
    final attn = _asInt(data['needs_attention']);
    final tokens = _asInt(_asMap(data['tokens'])['total']);

    return Tap(
      label: 'Select $label',
      onTap: () => _selectAgent(id),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 220),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: selected ? p.accent.withValues(alpha: .22) : p.faint.withValues(alpha: .55),
          borderRadius: BorderRadius.circular(18),
          border: Border.all(
            color: selected ? p.accent.withValues(alpha: .8) : Colors.transparent,
          ),
        ),
        child: Row(
          children: [
            _dot(_statusColor(p, status)),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Flexible(
                        child: Text(label,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                                color: p.text, fontSize: 15, fontWeight: FontWeight.w600)),
                      ),
                      if (version != null) ...[
                        const SizedBox(width: 6),
                        Text('v$version', style: TextStyle(color: p.dim, fontSize: 11)),
                      ],
                    ],
                  ),
                  const SizedBox(height: 2),
                  Text(
                    '$active active · $total total · ${_formatTokens(tokens)} tok',
                    style: TextStyle(color: p.dim, fontSize: 12),
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
            if (attn > 0)
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                decoration: BoxDecoration(
                  color: p.warn.withValues(alpha: .25),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text('$attn',
                    style: TextStyle(color: p.warn, fontSize: 11, fontWeight: FontWeight.w700)),
              ),
          ],
        ),
      ),
    );
  }

  Widget _pendingJobTile(BuildContext context, Json job) {
    final p = AppTheme.of(context);
    final jobId = _asString(job['job_id']) ?? '';
    final preview = _asString(job['prompt_preview']) ?? 'Hermes job';
    final profile = _asString(job['profile']) ?? 'default';

    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: p.accent.withValues(alpha: .14),
        borderRadius: BorderRadius.circular(14),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(preview,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: p.text, fontSize: 12, fontWeight: FontWeight.w600)),
                Text('$profile · running', style: TextStyle(color: p.dim, fontSize: 11)),
              ],
            ),
          ),
          if (jobId.isNotEmpty)
            Tap(
              label: 'Cancel job $jobId',
              onTap: () => runCommand(
                context,
                'agents.hermes.cancel',
                args: {'job_id': jobId},
                send: _sender,
              ),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                decoration: BoxDecoration(
                  color: p.bad.withValues(alpha: .25),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text('Cancel',
                    style: TextStyle(color: p.bad, fontSize: 11, fontWeight: FontWeight.w600)),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildDetail(
    BuildContext context,
    String agentId,
    Json data,
    List<Json> pendingJobs,
  ) {
    final p = AppTheme.of(context);
    final label = _asString(data['label']) ?? agentId;
    final status = _asString(data['status']) ?? 'unavailable';
    final error = _asString(data['error']);
    final estCost = (data['estimated_cost_usd'] as num?)?.toDouble();
    final pauseReason = _asString(data['pause_reason']);
    final isHermes = agentId == 'hermes';
    final tabs = [
      (_DetailTab.sessions, 'Sessions'),
      (_DetailTab.activity, 'Activity'),
      if (isHermes) (_DetailTab.chat, 'Chat'),
      if (isHermes) (_DetailTab.ops, 'Ops'),
    ];
    final activeTab = tabs.any((t) => t.$1 == _tab) ? _tab : _DetailTab.sessions;

    return Glass(
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              _dot(_statusColor(p, status)),
              const SizedBox(width: 8),
              Text(label,
                  style: TextStyle(color: p.text, fontSize: 20, fontWeight: FontWeight.w600)),
              const SizedBox(width: 8),
              _chip(p, status, _statusColor(p, status)),
              if (estCost != null && estCost > 0) ...[
                const SizedBox(width: 8),
                _chip(p, '\$${estCost.toStringAsFixed(2)} est', p.dim),
              ],
              const Spacer(),
              for (final (tab, title) in tabs) ...[
                Tap(
                  label: '$title tab',
                  onTap: () => setState(() => _tab = tab),
                  child: Container(
                    margin: const EdgeInsets.only(left: 6),
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                    decoration: BoxDecoration(
                      color: activeTab == tab ? p.accent : p.faint,
                      borderRadius: BorderRadius.circular(14),
                    ),
                    child: Text(
                      title,
                      style: TextStyle(
                        color: activeTab == tab ? p.onAccent : p.text,
                        fontSize: 13,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ),
              ],
            ],
          ),
          if (error != null) ...[
            const SizedBox(height: 8),
            Text(error, style: TextStyle(color: p.bad, fontSize: 12)),
          ],
          if (isHermes && data['paused'] == true && pauseReason != null) ...[
            const SizedBox(height: 8),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              decoration: BoxDecoration(
                color: p.warn.withValues(alpha: .16),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Text('Paused: $pauseReason',
                  style: TextStyle(color: p.warn, fontSize: 12, fontWeight: FontWeight.w500)),
            ),
          ],
          const SizedBox(height: 12),
          Expanded(
            child: switch (activeTab) {
              _DetailTab.sessions => _selectedSessionId != null
                  ? _buildTranscript(context, agentId)
                  : _buildSessions(context, agentId, _asList(data['sessions'])),
              _DetailTab.activity => _buildActivity(context, _asList(data['recent_activity'])),
              _DetailTab.chat => _buildHermesChat(context, data, pendingJobs),
              _DetailTab.ops => _buildHermesOps(context, data),
            },
          ),
        ],
      ),
    );
  }

  Widget _buildSessions(BuildContext context, String agentId, List<Json> sessions) {
    final p = AppTheme.of(context);
    if (sessions.isEmpty) {
      return Center(child: Text('No sessions recorded yet', style: TextStyle(color: p.dim)));
    }
    return ListView.separated(
      itemCount: sessions.length,
      separatorBuilder: (_, _) => const SizedBox(height: 8),
      itemBuilder: (context, index) {
        final s = sessions[index];
        final title = _asString(s['title']) ?? _asString(s['id']) ?? 'Session';
        final model = _asString(s['model']);
        final profile = _asString(s['profile']);
        final branch = _asString(s['branch']);
        final status = _asString(s['status']) ?? 'idle';
        final lastAt = _formatRelativeTime(s['last_activity_at']);
        final meta = [
          if (profile != null) profile,
          if (model != null) model,
          if (branch != null) branch,
          if (lastAt != null) lastAt,
        ].join(' · ');

        return Tap(
          label: 'Open session $title',
          onTap: () => _openSession(agentId, s),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
            decoration: BoxDecoration(
              color: p.faint.withValues(alpha: .6),
              borderRadius: BorderRadius.circular(16),
            ),
            child: Row(
              children: [
                _dot(_statusColor(p, status)),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(title,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: TextStyle(
                              color: p.text, fontSize: 14, fontWeight: FontWeight.w600)),
                      if (meta.isNotEmpty)
                        Text(meta,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(color: p.dim, fontSize: 12)),
                    ],
                  ),
                ),
                const SizedBox(width: 8),
                Icon(Icons.chevron_right_rounded, color: p.dim, size: 18),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildTranscript(BuildContext context, String agentId) {
    final p = AppTheme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Tap(
              label: 'Back to sessions',
              onTap: _closeSession,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                decoration: BoxDecoration(
                  color: p.faint,
                  borderRadius: BorderRadius.circular(12),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(Icons.arrow_back_rounded, size: 16, color: p.text),
                    const SizedBox(width: 4),
                    Text('Sessions', style: TextStyle(color: p.text, fontSize: 12)),
                  ],
                ),
              ),
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                _selectedSessionTitle ?? _selectedSessionId ?? '',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(color: p.text, fontSize: 14, fontWeight: FontWeight.w600),
              ),
            ),
            if (agentId == 'hermes')
              Tap(
                label: 'Chat in session',
                onTap: () => setState(() {
                  _chatProfile = _selectedSessionProfile;
                  _resumeSelectedSession = true;
                  _tab = _DetailTab.chat;
                }),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                  decoration: BoxDecoration(
                    color: p.accent.withValues(alpha: .25),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text('Resume in Chat',
                      style: TextStyle(color: p.accent, fontSize: 12, fontWeight: FontWeight.w600)),
                ),
              ),
          ],
        ),
        const SizedBox(height: 10),
        Expanded(
          child: _loadingMessages
              ? const Center(child: CircularProgressIndicator())
              : _messagesError != null
                  ? Center(child: Text(_messagesError!, style: TextStyle(color: p.bad)))
                  : _messages.isEmpty
                      ? Center(child: Text('No messages available', style: TextStyle(color: p.dim)))
                      : ListView.separated(
                          itemCount: _messages.length,
                          separatorBuilder: (_, _) => const SizedBox(height: 8),
                          itemBuilder: (context, index) {
                            final m = _messages[index];
                            final role = _asString(m['role']) ?? 'assistant';
                            final tool = _asString(m['tool']);
                            final text = _asString(m['text']) ?? (tool != null ? 'Called $tool' : '');
                            final isUser = role == 'user';
                            return Container(
                              padding: const EdgeInsets.all(12),
                              decoration: BoxDecoration(
                                color: isUser
                                    ? p.accent.withValues(alpha: .16)
                                    : p.faint.withValues(alpha: .6),
                                borderRadius: BorderRadius.circular(14),
                              ),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Row(
                                    children: [
                                      Text(
                                        tool != null ? '$role · $tool' : role,
                                        style: TextStyle(
                                            color: isUser ? p.accent : p.dim,
                                            fontSize: 11,
                                            fontWeight: FontWeight.w600),
                                      ),
                                      const Spacer(),
                                      if (_formatRelativeTime(m['timestamp']) case final t?)
                                        Text(t, style: TextStyle(color: p.dim, fontSize: 11)),
                                    ],
                                  ),
                                  const SizedBox(height: 4),
                                  Text(text, style: TextStyle(color: p.text, fontSize: 13)),
                                ],
                              ),
                            );
                          },
                        ),
        ),
      ],
    );
  }

  Widget _buildActivity(BuildContext context, List<Json> items) {
    final p = AppTheme.of(context);
    if (items.isEmpty) {
      return Center(child: Text('No recent activity', style: TextStyle(color: p.dim)));
    }
    return ListView.separated(
      itemCount: items.length,
      separatorBuilder: (_, _) => const SizedBox(height: 8),
      itemBuilder: (context, index) {
        final item = items[index];
        final kind = _asString(item['kind']) ?? 'event';
        final tool = _asString(item['tool']);
        final summary = _asString(item['summary']) ?? '';
        final at = _formatRelativeTime(item['timestamp']);
        return Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
          decoration: BoxDecoration(
            color: p.faint.withValues(alpha: .55),
            borderRadius: BorderRadius.circular(14),
          ),
          child: Row(
            children: [
              _chip(p, tool ?? kind, tool != null ? p.accent : p.dim),
              const SizedBox(width: 10),
              Expanded(
                child: Text(summary,
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                    style: TextStyle(color: p.text, fontSize: 13)),
              ),
              if (at != null) ...[
                const SizedBox(width: 8),
                Text(at, style: TextStyle(color: p.dim, fontSize: 11)),
              ],
            ],
          ),
        );
      },
    );
  }

  Widget _buildHermesChat(BuildContext context, Json hermesData, List<Json> pendingJobs) {
    final p = AppTheme.of(context);
    final profiles = _asList(hermesData['profiles'])
        .map((e) => _asString(e['name']))
        .whereType<String>()
        .toList();
    if (profiles.isEmpty) profiles.add('default');
    final activeProfile = profiles.contains(_chatProfile) ? _chatProfile : profiles.first;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Wrap(
          spacing: 8,
          runSpacing: 6,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            Text('Profile:', style: TextStyle(color: p.dim, fontSize: 12)),
            for (final prof in profiles)
              Tap(
                label: 'Profile $prof',
                onTap: () => setState(() => _chatProfile = prof),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                  decoration: BoxDecoration(
                    color: activeProfile == prof ? p.accent : p.faint,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(
                    prof,
                    style: TextStyle(
                      color: activeProfile == prof ? p.onAccent : p.text,
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
              ),
            if (_selectedSessionId != null)
              Tap(
                label: 'Toggle resume session',
                onTap: () => setState(() => _resumeSelectedSession = !_resumeSelectedSession),
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                  decoration: BoxDecoration(
                    color: _resumeSelectedSession ? p.good.withValues(alpha: .25) : p.faint,
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(
                    _resumeSelectedSession ? 'Resuming session' : 'New session',
                    style: TextStyle(
                      color: _resumeSelectedSession ? p.good : p.dim,
                      fontSize: 12,
                    ),
                  ),
                ),
              ),
          ],
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: TextField(
                controller: _promptController,
                maxLines: 2,
                minLines: 1,
                style: TextStyle(color: p.text, fontSize: 14),
                onSubmitted: (_) => _sendHermesChat(),
                decoration: InputDecoration(
                  hintText: 'Ask Hermes…',
                  hintStyle: TextStyle(color: p.dim),
                  filled: true,
                  fillColor: p.faint.withValues(alpha: .7),
                  contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(16),
                    borderSide: BorderSide.none,
                  ),
                ),
              ),
            ),
            const SizedBox(width: 8),
            Tap(
              label: 'Send prompt',
              onTap: _sendingChat ? null : _sendHermesChat,
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                decoration: BoxDecoration(
                  color: p.accent,
                  borderRadius: BorderRadius.circular(16),
                ),
                child: Text(
                  _sendingChat ? 'Sending…' : 'Send',
                  style: TextStyle(color: p.onAccent, fontWeight: FontWeight.w600),
                ),
              ),
            ),
          ],
        ),
        const SizedBox(height: 12),
        Expanded(
          child: _chatEntries.isEmpty
              ? Center(
                  child: Text(
                    pendingJobs.isEmpty
                        ? 'Send a one-shot prompt to Hermes'
                        : '${pendingJobs.length} job(s) running…',
                    style: TextStyle(color: p.dim),
                  ),
                )
              : ListView.separated(
                  itemCount: _chatEntries.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 8),
                  itemBuilder: (context, index) {
                    final entry = _chatEntries[index];
                    final statusColor = switch (entry.status) {
                      'done' => p.good,
                      'error' => p.bad,
                      _ => p.accent,
                    };
                    return Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: p.faint.withValues(alpha: .55),
                        borderRadius: BorderRadius.circular(14),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Row(
                            children: [
                              _chip(p, entry.status, statusColor),
                              const SizedBox(width: 8),
                              Text(entry.profile, style: TextStyle(color: p.dim, fontSize: 11)),
                              const Spacer(),
                              if (entry.status == 'running')
                                Tap(
                                  label: 'Cancel chat job',
                                  onTap: () => runCommand(
                                    context,
                                    'agents.hermes.cancel',
                                    args: {'job_id': entry.jobId},
                                    send: _sender,
                                  ),
                                  child: Text('Cancel',
                                      style: TextStyle(
                                          color: p.bad, fontSize: 12, fontWeight: FontWeight.w600)),
                                ),
                            ],
                          ),
                          const SizedBox(height: 6),
                          Text(entry.prompt,
                              style: TextStyle(
                                  color: p.text, fontSize: 13, fontWeight: FontWeight.w600)),
                          for (final job in pendingJobs.where(
                            (job) => job['job_id'] == entry.jobId,
                          ))
                            for (final control in _asList(
                              job['pending_controls'],
                            ).where(_validHermesApprovalControl)) ...[
                              const SizedBox(height: 8),
                              Text(
                                _asString(control['description']) ??
                                    'Hermes is waiting for approval',
                                style: TextStyle(
                                  color: p.warn,
                                  fontSize: 12,
                                ),
                              ),
                              Wrap(
                                spacing: 8,
                                children: [
                                  for (final (choice, label) in [
                                    ('once', 'Approve once'),
                                    ('deny', 'Deny'),
                                  ])
                                    Tap(
                                      label: label,
                                      onTap: () => _call(
                                        'agents.hermes.approval',
                                        {
                                          'job_id': entry.jobId,
                                          'request_id':
                                              control['prompt_id'] as String,
                                          'execution_generation':
                                              control['execution_generation']
                                                  as int,
                                          'choice': choice,
                                        },
                                      ),
                                      child: Text(
                                        label,
                                        style: TextStyle(
                                          color: choice == 'deny'
                                              ? p.bad
                                              : p.good,
                                          fontSize: 12,
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ],
                          if (entry.output != null && entry.output!.isNotEmpty) ...[
                            const SizedBox(height: 6),
                            Text(entry.output!, style: TextStyle(color: p.text, fontSize: 13)),
                          ],
                          if (entry.error != null) ...[
                            const SizedBox(height: 6),
                            Text(entry.error!, style: TextStyle(color: p.bad, fontSize: 12)),
                          ],
                        ],
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _buildHermesOps(BuildContext context, Json hermesData) {
    final p = AppTheme.of(context);
    final gateway = _asMap(hermesData['gateway']);
    final platforms = _asList(gateway['platforms']);
    final cron = _asMap(hermesData['cron']);
    final jobs = _asList(cron['jobs']);
    final kanban = _asMap(hermesData['kanban']);
    final tasks = _kanbanTasks ?? _asList(kanban['tasks']);

    return ListView(
      children: [
        Text('Platforms',
            style: TextStyle(color: p.text, fontSize: 14, fontWeight: FontWeight.w600)),
        const SizedBox(height: 6),
        if (platforms.isEmpty)
          Text('No platforms reported', style: TextStyle(color: p.dim, fontSize: 12))
        else
          for (final pl in platforms)
            Container(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              decoration: BoxDecoration(
                color: p.faint.withValues(alpha: .55),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Row(
                children: [
                  _dot(_statusColor(p, pl['needs_attention'] == true ? 'warn' : _asString(pl['state']))),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(_asString(pl['name']) ?? 'platform',
                            style: TextStyle(
                                color: p.text, fontSize: 13, fontWeight: FontWeight.w600)),
                        if (_asString(pl['error_message']) case final msg?)
                          Text(msg,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(color: p.warn, fontSize: 11)),
                      ],
                    ),
                  ),
                  Text(_asString(pl['state']) ?? 'unknown',
                      style: TextStyle(color: p.dim, fontSize: 12)),
                ],
              ),
            ),
        const SizedBox(height: 12),
        Text(
          'Cron Jobs (${_asInt(cron['enabled_jobs'])}/${_asInt(cron['total_jobs'])} enabled)',
          style: TextStyle(color: p.text, fontSize: 14, fontWeight: FontWeight.w600),
        ),
        const SizedBox(height: 6),
        if (jobs.isEmpty)
          Text('No scheduled jobs', style: TextStyle(color: p.dim, fontSize: 12))
        else
          for (final job in jobs)
            _cronJobRow(context, job),
        const SizedBox(height: 12),
        Row(
          children: [
            Text('Kanban (${tasks.length})',
                style: TextStyle(color: p.text, fontSize: 14, fontWeight: FontWeight.w600)),
            const Spacer(),
            Tap(
              label: 'Refresh kanban',
              onTap: _loadingKanban ? null : _loadKanban,
              child: Text(_loadingKanban ? 'Loading…' : 'Refresh',
                  style: TextStyle(color: p.accent, fontSize: 12, fontWeight: FontWeight.w600)),
            ),
          ],
        ),
        const SizedBox(height: 6),
        if (_kanbanError != null)
          Text(_kanbanError!, style: TextStyle(color: p.bad, fontSize: 12))
        else if (tasks.isEmpty)
          Text('No kanban tasks', style: TextStyle(color: p.dim, fontSize: 12))
        else
          for (final t in tasks)
            Container(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              decoration: BoxDecoration(
                color: p.faint.withValues(alpha: .55),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Text(_asString(t['title']) ?? _asString(t['id']) ?? 'Task',
                        style: TextStyle(color: p.text, fontSize: 13)),
                  ),
                  _chip(p, _asString(t['status']) ?? 'todo', p.dim),
                ],
              ),
            ),
      ],
    );
  }

  Widget _cronJobRow(BuildContext context, Json job) {
    final p = AppTheme.of(context);
    final jobId = _asString(job['id']) ?? '';
    final profile = _asString(job['profile']) ?? 'default';
    final name = _asString(job['name']) ?? jobId;
    final paused = job['paused'] == true || job['enabled'] == false;
    final schedule = _asString(job['schedule']);

    return Container(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        color: p.faint.withValues(alpha: .55),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(name, style: TextStyle(color: p.text, fontSize: 13, fontWeight: FontWeight.w600)),
                Text(
                  [profile, if (schedule != null) schedule, if (paused) 'paused'].join(' · '),
                  style: TextStyle(color: p.dim, fontSize: 11),
                ),
              ],
            ),
          ),
          if (jobId.isNotEmpty) ...[
            Tap(
              label: paused ? 'Resume cron $jobId' : 'Pause cron $jobId',
              onTap: () => _confirmCronAction(paused ? 'resume' : 'pause', jobId, profile),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                child: Text(paused ? 'Resume' : 'Pause',
                    style: TextStyle(color: p.warn, fontSize: 12, fontWeight: FontWeight.w600)),
              ),
            ),
            Tap(
              label: 'Run cron $jobId',
              onTap: () => _confirmCronAction('run', jobId, profile),
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                child: Text('Run',
                    style: TextStyle(color: p.accent, fontSize: 12, fontWeight: FontWeight.w600)),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _dot(Color color) => Container(
        width: 8,
        height: 8,
        decoration: BoxDecoration(color: color, shape: BoxShape.circle),
      );

  Widget _chip(Palette p, String text, Color color) => Container(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
        decoration: BoxDecoration(
          color: color.withValues(alpha: .16),
          borderRadius: BorderRadius.circular(10),
        ),
        child: Text(text, style: TextStyle(color: color, fontSize: 11, fontWeight: FontWeight.w600)),
      );

  Color _statusColor(Palette p, String? status) => switch (status) {
        'running' || 'active' || 'online' || 'connected' => p.good,
        'paused' || 'warn' || 'retrying' => p.warn,
        'error' || 'stale' || 'failed' => p.bad,
        _ => p.dim,
      };
}

class _PauseHermesDialog extends StatefulWidget {
  const _PauseHermesDialog({required this.palette});
  final Palette palette;

  @override
  State<_PauseHermesDialog> createState() => _PauseHermesDialogState();
}

class _PauseHermesDialogState extends State<_PauseHermesDialog> {
  final TextEditingController _controller = TextEditingController();

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = widget.palette;
    return AlertDialog(
      backgroundColor: const Color(0xFF1A1E24),
      title: Text('Pause Hermes?', style: TextStyle(color: p.text)),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Halts new gateway, cron, and kanban work until resumed. Running turns finish.',
            style: TextStyle(color: p.dim, fontSize: 13),
          ),
          const SizedBox(height: 12),
          TextField(
            controller: _controller,
            maxLength: 200,
            style: TextStyle(color: p.text, fontSize: 14),
            decoration: InputDecoration(
              hintText: 'Optional reason',
              hintStyle: TextStyle(color: p.dim),
              isDense: true,
              border: const OutlineInputBorder(),
            ),
          ),
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(null),
          child: Text('Cancel', style: TextStyle(color: p.dim)),
        ),
        FilledButton(
          style: FilledButton.styleFrom(backgroundColor: p.warn, foregroundColor: p.onAccent),
          onPressed: () => Navigator.of(context).pop(_controller.text.trim()),
          child: const Text('Pause'),
        ),
      ],
    );
  }
}

Json _asMap(Object? v) => v is Map ? v.cast<String, dynamic>() : const {};

bool _validHermesApprovalControl(Json control) =>
    control['prompt_id'] is String &&
    _safeHermesApprovalPromptId.hasMatch(control['prompt_id'] as String) &&
    control['execution_generation'] is int &&
    (control['execution_generation'] as int) > 0;

final _safeHermesApprovalPromptId = RegExp(
  r'^[A-Za-z0-9][A-Za-z0-9._:@/=-]{0,127}$',
);

List<Json> _asList(Object? v) =>
    v is List ? [for (final item in v) if (item is Map) item.cast<String, dynamic>()] : const [];

int _asInt(Object? v) => v is num ? v.toInt() : 0;

String? _asString(Object? v) {
  if (v is String) {
    final trimmed = v.trim();
    return trimmed.isEmpty ? null : trimmed;
  }
  return null;
}

String _formatTokens(int count) {
  if (count >= 1000000000) return '${(count / 1000000000).toStringAsFixed(1)}B';
  if (count >= 1000000) return '${(count / 1000000).toStringAsFixed(1)}M';
  if (count >= 1000) return '${(count / 1000).toStringAsFixed(1)}K';
  return '$count';
}

String? _formatRelativeTime(Object? raw) {
  if (raw is! num || raw <= 0) return null;
  final now = DateTime.now().millisecondsSinceEpoch / 1000.0;
  final diff = (now - raw.toDouble()).round();
  if (diff < 60) return 'now';
  if (diff < 3600) return '${diff ~/ 60}m ago';
  if (diff < 86400) return '${diff ~/ 3600}h ago';
  return '${diff ~/ 86400}d ago';
}
