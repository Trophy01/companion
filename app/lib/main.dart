import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:wakelock_plus/wakelock_plus.dart';

import 'core/look.dart';
import 'core/pc.dart';
import 'core/chat_store.dart';
import 'ui/connection_notice.dart';
import 'ui/kit.dart';
import 'views/agent_view.dart';
import 'views/main_view.dart';
import 'views/media_view.dart';
import 'views/pairing_view.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  await SystemChrome.setPreferredOrientations(
      [DeviceOrientation.landscapeLeft, DeviceOrientation.landscapeRight]);
  runApp(const CompanionApp());
  unawaited(Pc.instance.init());
}

class CompanionApp extends StatefulWidget {
  const CompanionApp({super.key});
  @override
  State<CompanionApp> createState() => _CompanionAppState();
}

class _CompanionAppState extends State<CompanionApp> with WidgetsBindingObserver {
  final _wallpaper = WallpaperStore();
  final _pages = PageController();
  late final ChatStore _chatStore;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _chatStore = ChatStore(events: Pc.instance.events('agents'), topic: Pc.instance.topic('agents'));
    _enterFullscreen();
  }

  void _enterFullscreen() {
    SystemChrome.setEnabledSystemUIMode(SystemUiMode.immersiveSticky);
    unawaited(WakelockPlus.enable().catchError((_) {}));
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    switch (state) {
      case AppLifecycleState.resumed:
        _enterFullscreen();
        Pc.instance.resume();
      case AppLifecycleState.paused:
      case AppLifecycleState.hidden:
      case AppLifecycleState.detached:
        Pc.instance.pause();
      case AppLifecycleState.inactive:
        break; // Notification shade or a dialog: keep the connection.
    }
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _wallpaper.dispose();
    _chatStore.dispose();
    _pages.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: Listenable.merge([_wallpaper, Pc.instance.topic('wallpaper')]),
        builder: (context, _) {
          final colors = Pc.instance.topic('wallpaper').value['colors'];
          return TweenAnimationBuilder<Palette>(
            tween: PaletteTween(end: Palette.fromPc(colors is Map ? colors : const {})),
            duration: const Duration(milliseconds: 900),
            builder: (context, palette, _) => AppTheme(
              palette: palette,
              child: SceneScope(
                scene: _wallpaper.scene,
                motion: _pages,
                child: MaterialApp(
                  debugShowCheckedModeBanner: false,
                  title: 'Companion',
                  theme: ThemeData(
                    brightness: Brightness.dark,
                    fontFamily: 'Outfit',
                    colorScheme: ColorScheme.fromSeed(
                        seedColor: palette.accent, brightness: Brightness.dark),
                    scaffoldBackgroundColor: Colors.black,
                    snackBarTheme: const SnackBarThemeData(
                      behavior: SnackBarBehavior.floating,
                      backgroundColor: Color(0xFF202329),
                    ),
                  ),
                  home: Shell(pages: _pages, chatStore: _chatStore),
                ),
              ),
            ),
          );
        },
      );
}

class Shell extends StatelessWidget {
  const Shell({super.key, required this.pages, required this.chatStore});
  final PageController pages;
  final ChatStore chatStore;

  @override
  Widget build(BuildContext context) => Scaffold(
        resizeToAvoidBottomInset: true,
        body: Stack(fit: StackFit.expand, children: [
          const _Wallpaper(),
          ListenableBuilder(
            listenable: Pc.instance,
            builder: (context, _) => Stack(
              fit: StackFit.expand,
              children: [
                AnimatedSwitcher(
                  duration: const Duration(milliseconds: 500),
                  child: switch (Pc.instance.status) {
                    PcStatus.loading => const SizedBox.expand(),
                    PcStatus.unpaired => const PairingView(),
                    _ => _Home(key: const ValueKey('home'), pages: pages, chatStore: chatStore),
                  },
                ),
                if (Pc.instance.status == PcStatus.connecting ||
                    Pc.instance.status == PcStatus.online)
                  ConnectionNotice(
                    online: Pc.instance.onlineListenable,
                    trouble: Pc.instance.connectionTroubles,
                  ),
              ],
            ),
          ),
        ]),
      );
}

class _Wallpaper extends StatelessWidget {
  const _Wallpaper();
  @override
  Widget build(BuildContext context) {
    final scene = SceneScope.of(context).scene;
    return RepaintBoundary(
      child: Stack(fit: StackFit.expand, children: [
        AnimatedSwitcher(
          duration: const Duration(milliseconds: 1100),
          child: scene == null
              ? const DecoratedBox(
                  key: ValueKey('none'),
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [Color(0xFF1B2430), Color(0xFF0B0D11)],
                    ),
                  ),
                  child: SizedBox.expand(),
                )
              : SizedBox.expand(
                  key: ValueKey(scene.version),
                  child: RawImage(image: scene.sharp, fit: BoxFit.cover)),
        ),
        const DecoratedBox(
          decoration: BoxDecoration(
            gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: [Color(0x73000000), Color(0x40000000), Color(0x80000000)],
            ),
          ),
        ),
      ]),
    );
  }
}

class _Home extends StatelessWidget {
  const _Home({super.key, required this.pages, required this.chatStore});
  final PageController pages;
  final ChatStore chatStore;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(24, 18, 24, 20),
        child: Column(children: [
          Row(children: [
            const _Clock(),
            const SizedBox(width: 20),
            const _LinkBadge(),
            const Spacer(),
            _Tabs(pages: pages),
          ]),
          const SizedBox(height: kGap),
          Expanded(
            child: PageView(
              controller: pages,
              clipBehavior: Clip.none,
              children: [const MainView(), const MediaView(), AgentView(chatStore: chatStore)],
            ),
          ),
        ]),
      );
}

class _Tabs extends StatelessWidget {
  const _Tabs({required this.pages});
  final PageController pages;
  static const _items = [
    (Icons.dashboard_rounded, 'Main'),
    (Icons.music_note_rounded, 'Media'),
    (Icons.auto_awesome_rounded, 'Agent'),
  ];
  static const _w = 124.0;

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    return Glass(
      radius: 30,
      padding: const EdgeInsets.all(6),
      child: SizedBox(
        width: _w * _items.length,
        height: 48,
        child: ListenableBuilder(
          listenable: pages,
          builder: (context, _) {
            final page = pages.hasClients && pages.position.haveDimensions
                ? pages.page ?? 0
                : 0.0;
            return Stack(children: [
              Transform.translate(
                offset: Offset(page * _w, 0),
                child: Container(
                  width: _w,
                  decoration: BoxDecoration(
                      color: p.accent, borderRadius: BorderRadius.circular(24)),
                ),
              ),
              Row(children: [
                for (final (i, (icon, label)) in _items.indexed)
                  Tap(
                    label: label,
                    onTap: () => pages.animateToPage(i,
                        duration: const Duration(milliseconds: 520), curve: spring),
                    child: SizedBox(
                      width: _w,
                      height: 48,
                      child: _tab(icon, label,
                          Color.lerp(p.onAccent, p.text, (page - i).abs().clamp(0, 1))!),
                    ),
                  ),
              ]),
            ]);
          },
        ),
      ),
    );
  }

  Widget _tab(IconData icon, String label, Color color) => Row(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(icon, size: 20, color: color),
          const SizedBox(width: 8),
          Text(label,
              style: TextStyle(color: color, fontSize: 16, fontWeight: FontWeight.w600)),
        ],
      );
}

class _Clock extends StatefulWidget {
  const _Clock();
  @override
  State<_Clock> createState() => _ClockState();
}

class _ClockState extends State<_Clock> {
  late final Timer _timer =
      Timer.periodic(const Duration(seconds: 1), (_) => setState(() {}));
  @override
  void initState() {
    super.initState();
    _timer.isActive;
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Text(
        MaterialLocalizations.of(context)
            .formatTimeOfDay(TimeOfDay.now(), alwaysUse24HourFormat: true),
        style: TextStyle(
          color: AppTheme.of(context).text,
          fontSize: 40,
          fontWeight: FontWeight.w300,
          fontFeatures: const [FontFeature.tabularFigures()],
        ),
      );
}

/// Shows the link state; tap to reconnect at once.
class _LinkBadge extends StatelessWidget {
  const _LinkBadge();
  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: Pc.instance,
        builder: (context, _) {
          final p = AppTheme.of(context);
          final on = Pc.instance.online;
          return Tap(
            onTap: on ? () {} : Pc.instance.retryNow,
            child: Row(children: [
              AnimatedContainer(
                duration: const Duration(milliseconds: 400),
                width: 10,
                height: 10,
                decoration: BoxDecoration(
                    shape: BoxShape.circle, color: on ? p.good : p.warn),
              ),
              const SizedBox(width: 10),
              if (on)
                Text(
                  Pc.instance.host,
                  style: TextStyle(color: p.dim, fontSize: 16),
                ),
            ]),
          );
        },
      );
}
