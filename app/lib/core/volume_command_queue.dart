import 'dart:async';

/// Coalesces rapid volume changes while keeping the final released value.
class VolumeCommandQueue {
  VolumeCommandQueue({
    required Future<void> Function(int value) send,
    required bool Function() isOnline,
    this.interval = const Duration(milliseconds: 250),
    DateTime Function()? now,
    this.staleTimeout = const Duration(seconds: 10),
  })  : _send = send,
        _isOnline = isOnline,
        _now = now ?? DateTime.now;

  final Future<void> Function(int value) _send;
  final bool Function() _isOnline;
  final Duration interval;
  final Duration staleTimeout;
  final DateTime Function() _now;

  Timer? _cadenceTimer;
  int? _pendingValue;
  bool _pendingReleased = false;
  bool _inFlight = false;
  int? _inFlightValue;
  bool _inFlightReleased = false;
  bool _disposed = false;
  DateTime? _releasedAt;

  /// Keeps only the latest intermediate value and dispatches at the cadence.
  void update(int value) {
    if (_disposed || !_isOnline()) return;
    _pendingValue = value;
    _pendingReleased = false;
    _drain();
  }

  /// Preserves and promptly dispatches the exact final value.
  void release(int value) {
    if (_disposed) return;
    _pendingValue = value;
    _pendingReleased = true;
    _releasedAt = _now();
    _drain();
  }

  /// Called when the transport's online state changes.
  void connectionChanged() {
    if (_disposed) return;
    if (!_isOnline()) {
      _cadenceTimer?.cancel();
      _cadenceTimer = null;
      if (!_pendingReleased) _pendingValue = null;
      if (_inFlightReleased && !_pendingReleased) {
        _pendingValue = _inFlightValue;
        _pendingReleased = true;
      }
      return;
    } else {
      if (_releasedAt != null &&
          _now().difference(_releasedAt!) >= staleTimeout) {
        _pendingValue = null;
        _pendingReleased = false;
        _releasedAt = null;
      }
    }
    _drain();
  }

  void _drain() {
    if (_disposed || _inFlight || _pendingValue == null || !_isOnline()) {
      return;
    }

    if (!_pendingReleased && _cadenceTimer != null) return;
    final value = _pendingValue!;
    final released = _pendingReleased;
    _pendingValue = null;
    _pendingReleased = false;
    _inFlight = true;
    _inFlightValue = value;
    _inFlightReleased = released;

    _cadenceTimer?.cancel();
    _cadenceTimer = Timer(interval, () {
      _cadenceTimer = null;
      _drain();
    });

    Future<void>.sync(() => _send(value)).then<void>(
      (_) => _completeSend(value, released, succeeded: true),
      onError: (Object _, StackTrace __) =>
          _completeSend(value, released, succeeded: false),
    );
  }

  void _completeSend(int value, bool released, {required bool succeeded}) {
    if (_disposed) return;
    _inFlight = false;
    _inFlightValue = null;
    _inFlightReleased = false;

    if (succeeded &&
        released &&
        _pendingReleased &&
        _pendingValue == value) {
      _pendingValue = null;
      _pendingReleased = false;
    }

    _drain();
  }

  void dispose() {
    _disposed = true;
    _cadenceTimer?.cancel();
    _cadenceTimer = null;
    _pendingValue = null;
    _pendingReleased = false;
  }
}
