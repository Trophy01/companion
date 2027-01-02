import 'dart:async';

import 'package:flutter/foundation.dart';

import 'pc.dart';

typedef ChatJson = Map<String, dynamic>;

class ChatEntry {
  ChatEntry({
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
  String? sessionId;
  String status;
  String? output;
  String? error;
}

/// Owns tablet chat history and its event stream independently of page lifetime.
class ChatStore extends ChangeNotifier {
  ChatStore({
    required Stream<ChatJson> events,
    required ValueListenable<ChatJson> topic,
  }) : _topic = topic {
    _subscription = events.listen(_handleEvent);
    _topic.addListener(_reconcileSnapshot);
    _reconcileSnapshot();
  }

  final ValueListenable<ChatJson> _topic;
  final List<ChatEntry> _entries = [];
  late final StreamSubscription<ChatJson> _subscription;
  List<ChatEntry> get entries => List.unmodifiable(_entries);

  void addRunning({
    required String jobId,
    required String prompt,
    required String profile,
    String? sessionId,
  }) {
    _upsert(
      ChatEntry(
        jobId: jobId,
        prompt: prompt,
        profile: profile,
        sessionId: sessionId,
        status: 'running',
      ),
    );
  }

  void _handleEvent(ChatJson event) {
    if (event['kind'] != 'hermes.chat.result') return;
    final jobId = event['job_id'];
    if (jobId is! String || jobId.isEmpty) return;
    _upsert(
      ChatEntry(
        jobId: jobId,
        prompt: '(Remote job)',
        profile: event['profile'] is String
            ? event['profile'] as String
            : 'default',
        sessionId: event['session_id'] as String?,
        status: event['ok'] == true ? 'done' : 'error',
        output: event['output'] as String?,
        error: event['error'] as String?,
      ),
    );
  }

  void _reconcileSnapshot() {
    final raw = _topic.value['finished_jobs'];
    if (raw is List) {
      for (final item in raw) {
        if (item is! Map) continue;
        final jobId = item['job_id'];
        if (jobId is! String || jobId.isEmpty) continue;
        _upsert(
          ChatEntry(
            jobId: jobId,
            prompt: item['prompt_preview'] is String
                ? item['prompt_preview'] as String
                : '(Recovered job)',
            profile: item['profile'] is String
                ? item['profile'] as String
                : 'default',
            sessionId: item['session_id'] as String?,
            status: item['ok'] == true ? 'done' : 'error',
            output: item['output'] as String?,
            error: item['error'] as String?,
          ),
          notify: false,
        );
      }
    }
    final pending = _topic.value['pending_jobs'];
    if (pending is List) {
      for (final item in pending) {
        if (item is! Map ||
            item['kind'] != 'hermes.chat' ||
            item['job_id'] is! String)
          continue;
        _upsert(
          ChatEntry(
            jobId: item['job_id'] as String,
            prompt: item['prompt_preview'] is String
                ? item['prompt_preview'] as String
                : '(Remote job)',
            profile: item['profile'] is String
                ? item['profile'] as String
                : 'default',
            sessionId: item['session_id'] as String?,
            status: 'running',
          ),
          notify: false,
        );
      }
    }
    notifyListeners();
  }

  void _upsert(ChatEntry entry, {bool notify = true}) {
    final index = _entries.indexWhere(
      (existing) => existing.jobId == entry.jobId,
    );
    if (index < 0) {
      _entries.insert(0, entry);
    } else {
      final old = _entries[index];
      old.status = entry.status;
      old.output = entry.output ?? old.output;
      old.error = entry.error;
      old.sessionId = entry.sessionId ?? old.sessionId;
      if (entry.prompt != '(Remote job)' && entry.prompt != '(Recovered job)') {
        _entries[index] = entry;
      }
    }
    if (notify) notifyListeners();
  }

  @override
  void dispose() {
    _topic.removeListener(_reconcileSnapshot);
    _subscription.cancel();
    super.dispose();
  }
}
