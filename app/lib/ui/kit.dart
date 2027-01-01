import 'package:material_ui/material_ui.dart';
import 'package:flutter/services.dart';

import '../core/look.dart';
import '../core/pc.dart';

const spring = Cubic(.2, .9, .25, 1);
const kGap = 16.0;

/// Frosted card. It paints the matching part of the pre-blurred wallpaper.
class Glass extends StatelessWidget {
  const Glass({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(20),
    this.radius = 28,
    this.tint = .46,
    this.color,
  });
  final Widget child;
  final EdgeInsets padding;
  final double radius, tint;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    final scope = SceneScope.of(context);
    final p = AppTheme.of(context);
    return RepaintBoundary(
      child: CustomPaint(
        painter: _GlassPainter(
          context: context,
          scene: scope.scene,
          tint: (color ?? p.surface).withValues(alpha: tint),
          radius: radius,
          screen: MediaQuery.sizeOf(context),
          motion: scope.motion,
        ),
        child: Padding(padding: padding, child: child),
      ),
    );
  }
}

class _GlassPainter extends CustomPainter {
  _GlassPainter({
    required this.context,
    required this.scene,
    required this.tint,
    required this.radius,
    required this.screen,
    required Listenable motion,
  }) : super(repaint: motion);
  final BuildContext context;
  final Scene? scene;
  final Color tint;
  final double radius;
  final Size screen;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final shape = RRect.fromRectAndRadius(rect, Radius.circular(radius));
    canvas.save();
    canvas.clipRRect(shape);
    final img = scene?.blurred;
    final box = context.findRenderObject();
    if (img != null && box is RenderBox && box.attached) {
      final at = box.localToGlobal(Offset.zero);
      final src = Size(img.width.toDouble(), img.height.toDouble());
      final fit = applyBoxFit(BoxFit.cover, src, screen);
      canvas.drawImageRect(
        img,
        Alignment.center.inscribe(fit.source, Offset.zero & src),
        -at & screen,
        Paint()..filterQuality = FilterQuality.medium,
      );
    }
    canvas.drawRect(rect, Paint()..color = tint);
    canvas.drawRect(
      rect,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0x1FFFFFFF), Color(0x05FFFFFF)],
        ).createShader(rect),
    );
    canvas.restore();
    canvas.drawRRect(
      shape.deflate(.5),
      Paint()
        ..style = PaintingStyle.stroke
        ..shader = const LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [Color(0x59FFFFFF), Color(0x14FFFFFF)],
        ).createShader(rect),
    );
  }

  @override
  bool shouldRepaint(_GlassPainter o) =>
      o.scene != scene || o.tint != tint || o.radius != radius || o.screen != screen;
}

/// Springy press feedback for anything tappable.
class Tap extends StatefulWidget {
  const Tap({super.key, required this.child, required this.onTap, this.label});
  final Widget child;
  final VoidCallback? onTap;
  final String? label;
  @override
  State<Tap> createState() => _TapState();
}

class _TapState extends State<Tap> {
  bool _down = false;
  void _press(bool v) => setState(() => _down = v);
  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        enabled: widget.onTap != null,
        label: widget.label,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTapDown: widget.onTap == null ? null : (_) => _press(true),
          onTapUp: widget.onTap == null ? null : (_) => _press(false),
          onTapCancel: widget.onTap == null ? null : () => _press(false),
          onTap: widget.onTap == null
              ? null
              : () {
                  HapticFeedback.selectionClick();
                  widget.onTap!();
                },
          child: AnimatedScale(
            scale: _down ? .92 : 1,
            duration: Duration(milliseconds: _down ? 90 : 320),
            curve: _down ? Curves.easeOut : Curves.easeOutBack,
            child: AnimatedOpacity(
              opacity: widget.onTap == null ? .4 : 1,
              duration: const Duration(milliseconds: 200),
              child: widget.child,
            ),
          ),
        ),
      );
}

/// Runs a PC command and shows a short message if it fails.
Future<void> runCommand(
  BuildContext context,
  String name, {
  Json args = const {},
  Future<dynamic> Function(String, Json)? send,
}) async {
  final messenger = ScaffoldMessenger.of(context);
  try {
    await (send ?? Pc.instance.send)(name, args);
  } on PcException catch (e) {
    if (e.isConnectionFailure) {
      Pc.instance.reportConnectionTrouble();
      return;
    }
    messenger
      ..clearSnackBars()
      ..showSnackBar(SnackBar(content: Text(e.message)));
  }
}

/// Rebuilds only when its topic changes.
class TopicBuilder extends StatelessWidget {
  const TopicBuilder(this.topic, this.builder, {super.key});
  final String topic;
  final Widget Function(BuildContext, Json) builder;
  @override
  Widget build(BuildContext context) => ValueListenableBuilder<Json>(
        valueListenable: Pc.instance.topic(topic),
        builder: (c, v, _) => builder(c, v),
      );
}
