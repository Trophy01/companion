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
  Widget build(BuildContext context) => MaterialApp(
        debugShowCheckedModeBanner: false,
        title: 'Companion',
        theme: ThemeData(
          brightness: Brightness.dark,
          fontFamily: 'Outfit',
          colorScheme: ColorScheme.fromSeed(
              seedColor: const Palette().accent, brightness: Brightness.dark),
          scaffoldBackgroundColor: Colors.black,
          snackBarTheme: const SnackBarThemeData(
            behavior: SnackBarBehavior.floating,
            backgroundColor: Color(0xFF202329),
          ),
        ),
        home: ListenableBuilder(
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
                  child: Shell(pages: _pages, chatStore: _chatStore),
                ),
              ),
            );
          },
        ),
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

class _Home extends StatefulWidget {
  const _Home({super.key, required this.pages, required this.chatStore});
  final PageController pages;
  final ChatStore chatStore;

  @override
  State<_Home> createState() => _HomeState();
}

class _HomeState extends State<_Home> {
  static const _titles = ['Main', 'Media', 'Agent'];
  Timer? _titleTimer;
  String? _settledTitle;

  @override
  void initState() {
    super.initState();
    widget.pages.addListener(_onPageSettled);
  }

  void _onPageSettled() {
    if (!widget.pages.hasClients || !widget.pages.position.haveDimensions) return;
    final page = widget.pages.page;
    if (page == null || (page - page.round()).abs() > .01) return;
    final title = _titles[page.round().clamp(0, _titles.length - 1)];
    if (_settledTitle == title) return;
    _titleTimer?.cancel();
    setState(() => _settledTitle = title);
    _titleTimer = Timer(const Duration(milliseconds: 900), () {
      if (mounted) setState(() => _settledTitle = null);
    });
  }

  @override
  void dispose() {
    widget.pages.removeListener(_onPageSettled);
    _titleTimer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(24, 18, 24, 20),
        child: Stack(
          fit: StackFit.expand,
          children: [
            Column(children: [
              Row(children: [
                const _Clock(),
                const SizedBox(width: 20),
                const _LinkBadge(),
              ]),
              const SizedBox(height: kGap),
              Expanded(
                child: PageView(
                  controller: widget.pages,
                  clipBehavior: Clip.none,
                  onPageChanged: (index) {
                    _titleTimer?.cancel();
                    setState(() => _settledTitle = _titles[index]);
                    _titleTimer = Timer(const Duration(milliseconds: 900), () {
                      if (mounted) setState(() => _settledTitle = null);
                    });
                  },
                  children: [
                    const MainView(),
                    const MediaView(),
                    AgentView(chatStore: widget.chatStore),
                  ],
                ),
              ),
            ]),
            if (_settledTitle != null)
              Align(
                alignment: Alignment.topCenter,
                key: const ValueKey('settled-page-title'),
                child: AnimatedOpacity(
                  opacity: _settledTitle == null ? 0 : 1,
                  duration: const Duration(milliseconds: 180),
                  child: Glass(
                    radius: 18,
                    padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 8),
                    child: Text(
                      _settledTitle!,
                      style: TextStyle(
                        color: AppTheme.of(context).text,
                        fontSize: 16,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ),
                ),
              ),
          ],
        ),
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
