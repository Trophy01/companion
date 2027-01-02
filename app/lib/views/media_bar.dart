import 'dart:async';
import 'dart:typed_data';

import 'package:material_ui/material_ui.dart';
import '../core/look.dart';
import '../core/pc.dart';
import '../core/volume_command_queue.dart';
import '../ui/kit.dart';

Future<void> sendVolumeCommand(
  BuildContext context,
  String command,
  Json args,
) async {
  try {
    await Pc.instance.send(command, args);
  } on PcException catch (error) {
    if (error.isConnectionFailure) {
      Pc.instance.reportConnectionTrouble();
    } else if (context.mounted) {
      ScaffoldMessenger.of(context)
        ..clearSnackBars()
        ..showSnackBar(SnackBar(content: Text(error.message)));
    }
    rethrow;
  }
}

class AlbumArt extends StatefulWidget {
  final String? url;
  final double size;
  final double radius;
  final bool disc;
  final bool isPlaying;

  const AlbumArt({
    super.key,
    required this.url,
    required this.size,
    this.radius = 18,
    this.disc = false,
    this.isPlaying = false,
  });

  @override
  State<AlbumArt> createState() => _AlbumArtState();
}

class _AlbumArtState extends State<AlbumArt> with SingleTickerProviderStateMixin {
  late final AnimationController _rotation;

  @override
  void initState() {
    super.initState();
    _rotation = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 12),
    )..repeat();
    if (!widget.isPlaying) _rotation.stop();
    _loadImage(widget.url);
  }

  Uint8List? _bytes;
  bool _error = false;
  String? _currentUrl;
  Timer? _fadeTimer;

  @override
  void didUpdateWidget(covariant AlbumArt oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.url != oldWidget.url) {
      _loadImage(widget.url);
    }
    if (widget.isPlaying != oldWidget.isPlaying || widget.disc != oldWidget.disc) {
      if (widget.disc && widget.isPlaying) {
        if (!_rotation.isAnimating) _rotation.repeat();
      } else {
        _rotation.stop();
      }
    }
  }

  Future<void> _loadImage(String? url) async {
    if (url == null || url.isEmpty) {
      if (mounted) setState(() { _bytes = null; _error = false; });
      return;
    }
    if (_currentUrl == url) return;
    _currentUrl = url;
    try {
      final data = await Pc.instance.bytes('/art', {'url': url});
      if (mounted && _currentUrl == url) {
        setState(() { _bytes = data; _error = false; });
      }
    } catch (_) {
      if (mounted && _currentUrl == url) {
        setState(() { _bytes = null; _error = true; });
      }
    }
  }

  @override
  void dispose() {
    _currentUrl = null;
    _fadeTimer?.cancel();
    _rotation.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    final hasImage = _bytes != null && !_error;
    final art = hasImage
        ? ClipOval(
            key: ValueKey<int>(_bytes.hashCode),
            child: Image.memory(
              _bytes!,
              fit: BoxFit.cover,
              gaplessPlayback: true,
              cacheWidth: 600,
            ),
          )
        : Container(
            key: const ValueKey<String>('empty'),
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              gradient: LinearGradient(
                colors: [Color(0xFF343941), Color(0xFF111318)],
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
              ),
            ),
            child: Icon(Icons.music_note, color: p.faint, size: widget.size * 0.42),
          );

    return SizedBox(
      width: widget.size,
      height: widget.size,
      child: RotationTransition(
        turns: _rotation,
        child: widget.disc
            ? Container(
                padding: EdgeInsets.all(widget.size * 0.055),
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: const Color(0xFF090A0C),
                  border: Border.all(color: p.faint, width: 1),
                ),
                child: Stack(
                  fit: StackFit.expand,
                  children: [
                    AnimatedSwitcher(duration: const Duration(milliseconds: 500), child: art),
                    IgnorePointer(
                      child: Center(
                        child: Container(
                          width: widget.size * 0.12,
                          height: widget.size * 0.12,
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: p.surface,
                            border: Border.all(color: p.text, width: 1),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              )
            : AnimatedSwitcher(duration: const Duration(milliseconds: 500), child: art),
      ),
    );
  }
}

class MediaBar extends StatelessWidget {
  const MediaBar({super.key});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    return TopicBuilder('media', (context, Json d) {
      final players = (d['players'] as List?)
              ?.cast<Map<String, dynamic>>()
              .toList() ??
          <Map<String, dynamic>>[];
      final activeName = d['active'] as String?;
      final player = players.firstWhere(
        (playerData) => (playerData['name'] as String?) == activeName,
        orElse: () => <String, dynamic>{},
      );
      final title = (player['title'] as String?) ?? 'Nothing playing';
      final artist = (player['artist'] as String?) ?? '';
      final artUrl = player['art_url'] as String?;
      final hasPlayer = activeName != null && activeName.isNotEmpty;
      final status = player['status'] as String?;

      return TopicBuilder('audio', (context, Json a) {
        final volume = (a['volume'] as num?)?.toInt() ?? 0;
        final muted = a['muted'] as bool? ?? false;
        final defaultOutput = a['default'] as String?;
        final outputs = (a['outputs'] as List?)?.cast<Map<String, dynamic>>() ?? const [];

        return Glass(
          padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
          child: Row(
            children: [
              Expanded(
                flex: 4,
                child: Row(
                  children: [
                    AlbumArt(
                      url: artUrl,
                      size: 76,
                      disc: true,
                      isPlaying: status == 'Playing',
                    ),
                    const SizedBox(width: kGap),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          Text(title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.bold), maxLines: 1, overflow: TextOverflow.ellipsis),
                          Text(artist, style: const TextStyle(fontSize: 14), maxLines: 1, overflow: TextOverflow.ellipsis),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
              _MediaControls(hasPlayer: hasPlayer, status: status),
              Expanded(
                flex: 4,
                child: Row(
                  mainAxisAlignment: MainAxisAlignment.end,
                  children: [
                    Tap(
                      onTap: () => runCommand(context, 'audio.set_mute', args: {'muted': !muted}),
                      child: Container(
                        width: 48,
                        height: 48,
                        decoration: BoxDecoration(shape: BoxShape.circle, color: muted ? p.accent : p.surface),
                        child: Icon(muted ? Icons.volume_off : Icons.volume_up, color: muted ? p.onAccent : p.text),
                      ),
                    ),
                    const SizedBox(width: kGap),
                    SizedBox(
                      width: 260,
                      child: VolumeSlider(
                        value: volume,
                        topicRevision: a,
                        onChanged: (v) => sendVolumeCommand(
                          context,
                          'audio.set_volume',
                          {'volume': v},
                        ),
                      ),
                    ),
                    const SizedBox(width: kGap),
                    _OutputSelector(outputs: outputs, defaultOutput: defaultOutput),
                  ],
                ),
              ),
            ],
          ),
        );
      });
    });
  }
}

class _MediaControls extends StatelessWidget {
  final bool hasPlayer;
  final String? status;
  const _MediaControls({required this.hasPlayer, required this.status});

  @override
  Widget build(BuildContext context) {
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Tap(
          onTap: hasPlayer ? () => runCommand(context, 'media.previous') : null,
          child: Container(width: 48, height: 48, child: Icon(Icons.skip_previous, color: AppTheme.of(context).text)),
        ),
        const SizedBox(width: 8),
        Tap(
          onTap: hasPlayer ? () => runCommand(context, 'media.play_pause') : null,
          child: Container(
            width: 60,
            height: 48,
            decoration: BoxDecoration(color: AppTheme.of(context).accent, borderRadius: BorderRadius.circular(24)),
            child: Icon(status == 'Playing' ? Icons.pause : Icons.play_arrow, color: AppTheme.of(context).onAccent),
          ),
        ),
        const SizedBox(width: 8),
        Tap(
          onTap: hasPlayer ? () => runCommand(context, 'media.next') : null,
          child: Container(width: 48, height: 48, child: Icon(Icons.skip_next, color: AppTheme.of(context).text)),
        ),
      ],
    );
  }
}

class _OutputSelector extends StatelessWidget {
  final List<Map<String, dynamic>> outputs;
  final String? defaultOutput;
  const _OutputSelector({required this.outputs, required this.defaultOutput});

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    return Tap(
      onTap: () {
        showModalBottomSheet(
          context: context,
          backgroundColor: Colors.transparent,
          builder: (ctx) {
            return Container(
              color: Colors.transparent,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: outputs.map((o) {
                  final name = o['name'] as String?;
                  final kind = o['kind'] as String?;
                  final label = o['label'] as String? ?? name ?? 'Unknown';
                  final isDefault = name == defaultOutput;
                  return Tap(
                    onTap: () {
                      runCommand(context, 'audio.set_output', args: {'output': name});
                      Navigator.of(context).pop();
                    },
                    child: Container(
                      width: double.infinity,
                      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 12),
                      decoration: BoxDecoration(color: p.surface, borderRadius: BorderRadius.circular(8)),
                      child: Row(
                        children: [
                          Icon(kind == 'bluetooth' ? Icons.bluetooth : Icons.speaker, color: p.text),
                          const SizedBox(width: 16),
                          Expanded(child: Text(label, style: const TextStyle(fontSize: 16))),
                          if (isDefault) Icon(Icons.check, color: p.accent),
                        ],
                      ),
                    ),
                  );
                }).toList(),
              ),
            );
          },
        );
      },
      child: Container(
        width: 48,
        height: 48,
        decoration: BoxDecoration(shape: BoxShape.circle, color: p.surface),
        child: Icon(Icons.speaker, color: p.text),
      ),
    );
  }
}

class VolumeSlider extends StatefulWidget {
  final int value;
  final Object topicRevision;
  final Future<void> Function(int) onChanged;

  const VolumeSlider({
    super.key,
    required this.value,
    required this.topicRevision,
    required this.onChanged,
  });

  @override
  State<VolumeSlider> createState() => _VolumeSliderState();
}

class _VolumeSliderState extends State<VolumeSlider> {
  double _localValue = 0.0;
  Timer? _releaseHoldTimer;
  late final VolumeCommandQueue _queue;
  bool _isDragging = false;
  bool _needsRemoteReconciliation = false;
  bool _interruptedGesture = false;
  bool _topicChangedDuringGesture = false;

  @override
  void initState() {
    super.initState();
    _localValue = widget.value.toDouble();
    _queue = VolumeCommandQueue(
      send: (value) => widget.onChanged(value),
      isOnline: () => Pc.instance.online,
    );
    Pc.instance.addListener(_onConnectionChanged);
  }

  @override
  void didUpdateWidget(covariant VolumeSlider oldWidget) {
    super.didUpdateWidget(oldWidget);
    final topicUpdated =
        !identical(widget.topicRevision, oldWidget.topicRevision);
    final valueUpdated = widget.value != oldWidget.value;

    if (_isDragging && (topicUpdated || valueUpdated)) {
      _topicChangedDuringGesture = true;
      if (_interruptedGesture) {
        _localValue = widget.value.toDouble();
        _needsRemoteReconciliation = false;
      } else if (_needsRemoteReconciliation) {
        _needsRemoteReconciliation = false;
      }
      return;
    }

    if (_needsRemoteReconciliation && (topicUpdated || valueUpdated)) {
      _localValue = widget.value.toDouble();
      _needsRemoteReconciliation = false;
    } else if (_releaseHoldTimer != null &&
        (topicUpdated || valueUpdated)) {
      _topicChangedDuringGesture = true;
    } else if (valueUpdated) {
      _localValue = widget.value.toDouble();
    }
  }

  @override
  void dispose() {
    Pc.instance.removeListener(_onConnectionChanged);
    _queue.dispose();
    _releaseHoldTimer?.cancel();
    super.dispose();
  }

  void _onConnectionChanged() {
    if (!Pc.instance.online && _isDragging) {
      _needsRemoteReconciliation = true;
      _interruptedGesture = true;
    }
    _queue.connectionChanged();
  }

  void _onChangeStart(double _) {
    _releaseHoldTimer?.cancel();
    _releaseHoldTimer = null;
    _topicChangedDuringGesture = false;
    _isDragging = true;
    if (!Pc.instance.online) {
      _needsRemoteReconciliation = true;
    }
  }

  void _onChanged(double value) {
    setState(() => _localValue = value);
    if (_interruptedGesture) return;
    if (!Pc.instance.online) {
      _needsRemoteReconciliation = true;
    }
    _queue.update(value.round());
  }

  void _onRelease(double value) {
    _isDragging = false;
    final discardRelease = _interruptedGesture && Pc.instance.online;
    _interruptedGesture = false;
    if (!discardRelease) {
      _needsRemoteReconciliation = false;
      _queue.release(value.round());
    } else if (!_needsRemoteReconciliation) {
      setState(() => _localValue = widget.value.toDouble());
    }
    _releaseHoldTimer?.cancel();
    _releaseHoldTimer = Timer(const Duration(milliseconds: 400), () {
      if (mounted) {
        _releaseHoldTimer = null;
        if (Pc.instance.online &&
            !_needsRemoteReconciliation &&
            !_topicChangedDuringGesture) {
          _localValue = widget.value.toDouble();
        }
        _topicChangedDuringGesture = false;
        setState(() {});
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    return SizedBox(
      width: 220,
      child: Row(
        children: [
          Expanded(
            child: Slider(
              value: _localValue,
              min: 0,
              max: 100,
              activeColor: p.accent,
              onChangeStart: _onChangeStart,
              onChanged: _onChanged,
              onChangeEnd: _onRelease,
            ),
          ),
          Text('${_localValue.round()}%', style: const TextStyle(fontSize: 14)),
        ],
      ),
    );
  }
}
