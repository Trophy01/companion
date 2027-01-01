import 'dart:async';
import 'package:material_ui/material_ui.dart';
import '../core/look.dart';
import '../core/pc.dart';
import '../ui/kit.dart';
import 'media_bar.dart';

class MediaView extends StatelessWidget {
  const MediaView({super.key});

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          flex: 6,
          child: TopicBuilder('media', (context, Json d) {
            final players = (d['players'] as List?)
                    ?.cast<Map<String, dynamic>>()
                    .toList() ??
                <Map<String, dynamic>>[];
            final activeName = d['active'] as String?;
            final active = players.firstWhere(
              (p) => p['name'] == activeName,
              orElse: () => <String, dynamic>{},
            );
            final name = active['name'] as String?;
            final status = active['status'] as String?;
            final title = active['title'] as String? ?? '';
            final artist = active['artist'] as String? ?? '';
            final artUrl = active['art_url'] as String?;
            final length = active['length'] as num?;
            final position = active['position'] as num?;
            final canSeek = active['can_seek'] as bool? ?? false;

            return Glass(
              padding: const EdgeInsets.all(24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (players.length >= 2)
                    Wrap(
                      spacing: 8,
                      children: players.map((p) {
                        final pName = p['name'] as String?;
                        final isActive = pName == activeName;
                        return Tap(
                          onTap: isActive ? null : () => runCommand(context, 'media.player', args: {'player': pName}),
                          child: Chip(
                            label: Text(pName ?? 'Unknown'),
                            backgroundColor: isActive ? AppTheme.of(context).accent : AppTheme.of(context).surface,
                            labelStyle: TextStyle(color: isActive ? AppTheme.of(context).onAccent : AppTheme.of(context).text),
                          ),
                        );
                      }).toList(),
                    ),
                  const SizedBox(height: 16),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      AlbumArt(url: artUrl, size: 300, radius: 12),
                      const SizedBox(width: 24),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(title, style: const TextStyle(fontSize: 28, fontWeight: FontWeight.bold), maxLines: 2, overflow: TextOverflow.ellipsis),
                            const SizedBox(height: 8),
                            Text(artist, style: TextStyle(fontSize: 18, color: AppTheme.of(context).dim)),
                            const SizedBox(height: 24),
                            SeekBarWidget(
                              length: length?.toDouble(),
                              position: position?.toDouble(),
                              canSeek: canSeek,
                              status: status,
                              onSeek: (pos) => runCommand(context, 'media.seek', args: {'position': pos}),
                              onPlayPause: () => runCommand(context, 'media.play_pause', args: {'player': name}),
                              onPrevious: () => runCommand(context, 'media.previous', args: {'player': name}),
                              onNext: () => runCommand(context, 'media.next', args: {'player': name}),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            );
          }),
        ),
        const SizedBox(width: kGap),
        Expanded(
          flex: 4,
          child: Column(
            children: [
              Expanded(
                child: TopicBuilder('audio', (context, Json d) {
                  final volume = (d['volume'] as num?)?.toInt() ?? 0;
                  final outputs = (d['outputs'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
                  final defaultOutput = d['default'] as String?;

                  return Glass(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      children: [
                        Text('Output', style: const TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                        const SizedBox(height: 8),
                        VolumeSlider(
                          value: volume,
                          topicRevision: d,
                          onChanged: (v) => sendVolumeCommand(
                            context,
                            'audio.set_volume',
                            {'volume': v},
                          ),
                        ),
                        const SizedBox(height: 16),
                        Expanded(
                          child: ListView(
                            children: outputs.map((o) {
                              final oName = o['name'] as String?;
                              final oLabel = o['label'] as String? ?? oName ?? '';
                              final isDefault = oName == defaultOutput;
                              return Tap(
                                onTap: isDefault ? null : () => runCommand(context, 'audio.set_output', args: {'output': oName}),
                                child: Row(
                                  children: [
                                    Icon(isDefault ? Icons.check_circle : Icons.circle_outlined, color: isDefault ? AppTheme.of(context).good : AppTheme.of(context).dim),
                                    const SizedBox(width: 8),
                                    Text(oLabel),
                                  ],
                                ),
                              );
                            }).toList(),
                          ),
                        ),
                      ],
                    ),
                  );
                }),
              ),
              const SizedBox(height: kGap),
              Expanded(
                child: TopicBuilder('audio', (context, Json d) {
                  final apps = (d['apps'] as List?)?.cast<Map<String, dynamic>>() ?? const [];
                  return Glass(
                    padding: const EdgeInsets.all(16),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text('Apps', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                        const SizedBox(height: 8),
                        if (apps.isEmpty)
                          Text('No apps are playing sound', style: TextStyle(color: AppTheme.of(context).dim))
                        else
                          Expanded(
                            child: ListView(
                              children: apps.map((app) {
                                final id = app['id'] as int?;
                                final name = app['name'] as String? ?? 'Unknown';
                                final vol = (app['volume'] as num?)?.toInt() ?? 0;
                                final muted = app['muted'] as bool? ?? false;
                                return Column(
                                  children: [
                                    Row(
                                      children: [
                                        Expanded(child: Text(name)),
                                        Tap(
                                          onTap: () => runCommand(context, 'audio.set_app_mute', args: {'id': id, 'muted': !muted}),
                                          child: Icon(muted ? Icons.volume_off : Icons.volume_up, color: muted ? AppTheme.of(context).bad : AppTheme.of(context).text),
                                        ),
                                        const SizedBox(width: 8),
                                        Expanded(
                                          child: VolumeSlider(
                                            key: ValueKey('app-volume-${id ?? name}'),
                                            value: vol,
                                            topicRevision: d,
                                            onChanged: (v) => sendVolumeCommand(
                                              context,
                                              'audio.set_app_volume',
                                              {'id': id, 'volume': v},
                                            ),
                                          ),
                                        ),
                                      ],
                                    ),
                                    const Divider(height: 1),
                                  ],
                                );
                              }).toList(),
                            ),
                          ),
                      ],
                    ),
                  );
                }),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class SeekBarWidget extends StatefulWidget {
  final double? length;
  final double? position;
  final bool canSeek;
  final String? status;
  final Function(double) onSeek;
  final VoidCallback onPlayPause;
  final VoidCallback onPrevious;
  final VoidCallback onNext;

  const SeekBarWidget({
    super.key,
    this.length,
    this.position,
    this.canSeek = false,
    this.status,
    required this.onSeek,
    required this.onPlayPause,
    required this.onPrevious,
    required this.onNext,
  });

  @override
  State<SeekBarWidget> createState() => _SeekBarWidgetState();
}

class _SeekBarWidgetState extends State<SeekBarWidget> {
  double _localPos = 0;
  Timer? _timer;
  bool _isDragging = false;

  @override
  void initState() {
    super.initState();
    _updatePosition();
    _startTimer();
  }

  @override
  void didUpdateWidget(covariant SeekBarWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.status != oldWidget.status || widget.length != oldWidget.length || widget.position != oldWidget.position) {
      _updatePosition();
      if (widget.status != oldWidget.status) {
        _restartTimer();
      }
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  void _updatePosition() {
    if (widget.position != null) {
      _localPos = widget.position!;
    }
  }

  void _startTimer() {
    _timer?.cancel();
    if (widget.status == 'Playing') {
      _timer = Timer.periodic(const Duration(milliseconds: 250), (timer) {
        if (mounted && !_isDragging) {
          setState(() {
            if (widget.length != null && _localPos < widget.length!) {
              _localPos += 0.25;
            } else {
              _localPos = widget.length ?? 0;
            }
          });
        }
      });
    }
  }

  void _restartTimer() {
    _timer?.cancel();
    _startTimer();
  }

  String _formatTime(double seconds) {
    final mins = (seconds / 60).floor();
    final secs = (seconds % 60).floor();
    return '$mins:${secs.toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final isDisabled = !widget.canSeek || widget.length == null;
    final displayPos = _isDragging ? _localPos : (_localPos);
    final maxLen = widget.length ?? 0;
    final value = maxLen > 0 ? displayPos / maxLen : 0.0;

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            Text(_formatTime(displayPos), style: const TextStyle(fontSize: 14)),
            Text(_formatTime(maxLen), style: const TextStyle(fontSize: 14)),
          ],
        ),
        Slider(
          value: value.clamp(0.0, 1.0).toDouble(),
          onChanged: isDisabled ? null : (v) {
            setState(() {
              _isDragging = true;
              _localPos = v * maxLen;
            });
          },
          onChangeStart: (_) => setState(() => _isDragging = true),
          onChangeEnd: (v) {
            setState(() => _isDragging = false);
            if (mounted) {
              widget.onSeek(_localPos);
            }
          },
          activeColor: p.accent,
          inactiveColor: p.dim,
        ),
        const SizedBox(height: 16),
        Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Tap(
              onTap: isDisabled ? null : widget.onPrevious,
              child: Icon(Icons.skip_previous, size: 48, color: isDisabled ? p.dim : p.text),
            ),
            const SizedBox(width: 32),
            Tap(
              onTap: isDisabled ? null : widget.onPlayPause,
              child: Icon(
                widget.status == 'Playing' ? Icons.pause : Icons.play_arrow,
                size: 64,
                color: isDisabled ? p.dim : p.accent,
              ),
            ),
            const SizedBox(width: 32),
            Tap(
              onTap: isDisabled ? null : widget.onNext,
              child: Icon(Icons.skip_next, size: 48, color: isDisabled ? p.dim : p.text),
            ),
          ],
        ),
      ],
    );
  }
}
