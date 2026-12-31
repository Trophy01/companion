import 'dart:async';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';

import 'pc.dart';

/// Colours taken from the PC's current theme, with safe fallbacks.
@immutable
class Palette {
  const Palette({
    this.accent = const Color(0xFFB6C9DB),
    this.onAccent = const Color(0xFF1F3241),
    this.surface = const Color(0xFF14161A),
    this.text = const Color(0xFFF1F1F4),
    this.good = const Color(0xFF7BE3A8),
    this.warn = const Color(0xFFFFCB7A),
    this.bad = const Color(0xFFFFB4AB),
  });

  factory Palette.fromPc(Map<dynamic, dynamic> c) {
    const d = Palette();
    Color pick(String key, Color fallback) => _hex(c[key]) ?? fallback;
    final accent = pick('primary', d.accent);
    return Palette(
      accent: accent,
      onAccent: ThemeData.estimateBrightnessForColor(accent) == Brightness.light
          ? const Color(0xFF111418)
          : Colors.white,
      surface: pick('surface', pick('background', d.surface)),
      bad: pick('error', d.bad),
    );
  }

  final Color accent, onAccent, surface, text, good, warn, bad;
  Color get dim => text.withValues(alpha: .64);
  Color get faint => text.withValues(alpha: .14);

  static Color? _hex(Object? v) {
    if (v is! String || !v.startsWith('#')) return null;
    var h = v.substring(1);
    if (h.length == 3) h = h.split('').map((x) => '$x$x').join();
    if (h.length == 8) h = h.substring(6) + h.substring(0, 6);
    if (h.length == 6) h = 'FF$h';
    final n = int.tryParse(h, radix: 16);
    return n == null || h.length != 8 ? null : Color(n);
  }

  static Palette lerp(Palette a, Palette b, double t) => Palette(
        accent: Color.lerp(a.accent, b.accent, t)!,
        onAccent: Color.lerp(a.onAccent, b.onAccent, t)!,
        surface: Color.lerp(a.surface, b.surface, t)!,
        text: Color.lerp(a.text, b.text, t)!,
        good: Color.lerp(a.good, b.good, t)!,
        warn: Color.lerp(a.warn, b.warn, t)!,
        bad: Color.lerp(a.bad, b.bad, t)!,
      );
}

class PaletteTween extends Tween<Palette> {
  PaletteTween({super.begin, super.end});
  @override
  Palette lerp(double t) => Palette.lerp(begin!, end!, t);
}

class AppTheme extends InheritedWidget {
  const AppTheme({super.key, required this.palette, required super.child});
  final Palette palette;
  static Palette of(BuildContext c) =>
      c.dependOnInheritedWidgetOfExactType<AppTheme>()!.palette;
  @override
  bool updateShouldNotify(AppTheme old) => old.palette != palette;
}

/// The wallpaper as shown, plus one pre-blurred copy that every glass card
/// samples. Blurring once is what keeps the interface smooth on a Mali-G52.
class Scene {
  Scene(this.sharp, this.blurred, this.version);
  final ui.Image sharp, blurred;
  final String version;
}

class WallpaperStore extends ChangeNotifier {
  WallpaperStore() {
    Pc.instance.topic('wallpaper').addListener(_sync);
    Pc.instance.addListener(_sync);
    _sync();
  }

  Scene? scene;
  bool _busy = false;
  Timer? _retry;

  Future<void> _sync() async {
    final want = Pc.instance.topic('wallpaper').value['version'] as String?;
    if (_busy || want == null || want == scene?.version || !Pc.instance.online) return;
    _busy = true;
    var failed = false;
    try {
      final next = await _load(await Pc.instance.bytes('/wallpaper', {'v': want}), want);
      // The previous images may still be on screen in a cross-fade; the engine
      // frees them once nothing references them.
      scene = next;
      notifyListeners();
    } catch (_) {
      failed = true;
    } finally {
      _busy = false;
    }
    if (failed) {
      _retry?.cancel();
      _retry = Timer(const Duration(seconds: 5), _sync);
    } else {
      unawaited(_sync());
    }
  }

  static Future<Scene> _load(Uint8List bytes, String version) async {
    final sharp = await _decode(bytes, 1920);
    final small = await _decode(bytes, 480);
    final size = Size(small.width.toDouble(), small.height.toDouble());
    final rec = ui.PictureRecorder();
    Canvas(rec).drawImage(
      small,
      Offset.zero,
      Paint()
        ..imageFilter =
            ui.ImageFilter.blur(sigmaX: 14, sigmaY: 14, tileMode: TileMode.mirror),
    );
    final pic = rec.endRecording();
    final blurred = await pic.toImage(size.width.toInt(), size.height.toInt());
    pic.dispose();
    small.dispose();
    return Scene(sharp, blurred, version);
  }

  static Future<ui.Image> _decode(Uint8List bytes, int maxWidth) async {
    final buffer = await ui.ImmutableBuffer.fromUint8List(bytes);
    final codec = await ui.instantiateImageCodecWithSize(buffer,
        getTargetSize: (w, h) => ui.TargetImageSize(width: w > maxWidth ? maxWidth : w));
    final frame = await codec.getNextFrame();
    codec.dispose();
    return frame.image;
  }

  @override
  void dispose() {
    _retry?.cancel();
    Pc.instance.topic('wallpaper').removeListener(_sync);
    Pc.instance.removeListener(_sync);
    super.dispose();
  }
}

class SceneScope extends InheritedWidget {
  const SceneScope(
      {super.key, required this.scene, required this.motion, required super.child});
  final Scene? scene;

  /// Ticks while pages slide, so glass keeps lining up with the wallpaper.
  final Listenable motion;
  static SceneScope of(BuildContext c) =>
      c.dependOnInheritedWidgetOfExactType<SceneScope>()!;
  @override
  bool updateShouldNotify(SceneScope old) => old.scene != scene || old.motion != motion;
}
