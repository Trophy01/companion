import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

class ConnectionNotice extends StatefulWidget {
  const ConnectionNotice({
    super.key,
    required this.online,
    required this.trouble,
  });

  final ValueListenable<bool> online;
  final ValueListenable<int> trouble;

  @override
  State<ConnectionNotice> createState() => _ConnectionNoticeState();
}

class _ConnectionNoticeState extends State<ConnectionNotice> {
  static const _persistentAfter = Duration(seconds: 2);
  static const _transientDuration = Duration(seconds: 2);
  static const _fadeDuration = Duration(milliseconds: 500);

  Timer? _persistentTimer;
  Timer? _hideTimer;
  late bool _visible;
  bool _persistent = false;
  bool _transientTrouble = false;

  @override
  void initState() {
    super.initState();
    _visible = !widget.online.value;
    widget.online.addListener(_connectionChanged);
    widget.trouble.addListener(_troubleChanged);
    if (_visible) _schedulePersistentLabel();
  }

  @override
  void didUpdateWidget(covariant ConnectionNotice oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.online == widget.online &&
        oldWidget.trouble == widget.trouble) {
      return;
    }
    if (oldWidget.online != widget.online) {
      oldWidget.online.removeListener(_connectionChanged);
      widget.online.addListener(_connectionChanged);
    }
    if (oldWidget.trouble != widget.trouble) {
      oldWidget.trouble.removeListener(_troubleChanged);
      widget.trouble.addListener(_troubleChanged);
    }
    _visible = !widget.online.value;
    _persistent = false;
    _transientTrouble = false;
    _persistentTimer?.cancel();
    _hideTimer?.cancel();
    if (_visible) _schedulePersistentLabel();
  }

  void _connectionChanged() {
    _persistentTimer?.cancel();
    _hideTimer?.cancel();
    if (!widget.online.value) {
      setState(() {
        _visible = true;
        _persistent = false;
        _transientTrouble = false;
      });
      _schedulePersistentLabel();
    } else {
      setState(() {
        _persistent = false;
        _transientTrouble = false;
      });
      _hideTimer = Timer(_fadeDuration, () {
        if (mounted) setState(() => _visible = false);
      });
    }
  }

  void _troubleChanged() {
    if (!widget.online.value) return;
    _persistentTimer?.cancel();
    _hideTimer?.cancel();
    setState(() {
      _visible = true;
      _persistent = false;
      _transientTrouble = true;
    });
    _hideTimer = Timer(_transientDuration, () {
      if (!mounted) return;
      setState(() => _transientTrouble = false);
      _hideTimer = Timer(_fadeDuration, () {
        if (mounted && widget.online.value) {
          setState(() => _visible = false);
        }
      });
    });
  }

  void _schedulePersistentLabel() {
    _persistentTimer = Timer(_persistentAfter, () {
      if (mounted && !widget.online.value) {
        setState(() => _persistent = true);
      }
    });
  }

  @override
  void dispose() {
    widget.online.removeListener(_connectionChanged);
    widget.trouble.removeListener(_troubleChanged);
    _persistentTimer?.cancel();
    _hideTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final show = _visible && (!widget.online.value || _transientTrouble);
    return SafeArea(
      child: Align(
        alignment: Alignment.topCenter,
        child: Padding(
          padding: const EdgeInsets.only(top: 14),
          child: AnimatedOpacity(
            opacity: show ? 1 : 0,
            duration: _fadeDuration,
            child: AnimatedSlide(
              offset: show ? Offset.zero : const Offset(0, -.12),
              duration: _fadeDuration,
              child: IgnorePointer(
                ignoring: !show,
                child: _visible
                    ? Container(
                        padding: const EdgeInsets.symmetric(
                          horizontal: 18,
                          vertical: 11,
                        ),
                        decoration: BoxDecoration(
                          color: const Color(0xE61A1D22),
                          borderRadius: BorderRadius.circular(24),
                          border: Border.all(color: const Color(0x26FFFFFF)),
                          boxShadow: const [
                            BoxShadow(
                              color: Color(0x40000000),
                              blurRadius: 18,
                              offset: Offset(0, 5),
                            ),
                          ],
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(
                              Icons.wifi_off_rounded,
                              color: Color(0xFFFFC66D),
                              size: 18,
                            ),
                            const SizedBox(width: 10),
                            Text(
                              _persistent
                                  ? 'Reconnecting…'
                                  : 'Check connection',
                              style: const TextStyle(
                                color: Color(0xFFF2F0EC),
                                fontSize: 14,
                                fontWeight: FontWeight.w500,
                              ),
                            ),
                          ],
                        ),
                      )
                    : const SizedBox.shrink(),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
