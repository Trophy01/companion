import 'dart:async';
import 'package:material_ui/material_ui.dart';
import '../core/look.dart';
import '../core/pc.dart';
import '../ui/kit.dart';

class PairingView extends StatefulWidget {
  const PairingView({super.key, this.discover, this.startPairing});

  final Future<List<FoundPc>> Function()? discover;
  final Future<void> Function(FoundPc pc)? startPairing;

  @override
  State<PairingView> createState() => _PairingViewState();
}

class _PairingViewState extends State<PairingView> {
  List<FoundPc> _pcs = const [];
  bool _searching = false;
  String? _error;
  FoundPc? _selected;
  String _code = '';
  bool _processing = false;
  bool _pairStarted = false;
  Timer? _debounce;

  @override
  void initState() {
    super.initState();
    _startSearch();
  }

  @override
  void dispose() {
    _debounce?.cancel();
    super.dispose();
  }

  Future<void> _startSearch() async {
    if (!mounted) return;
    setState(() {
      _searching = true;
      _error = null;
      _pcs = const [];
    });
    try {
      final list = await (widget.discover ?? Pc.instance.discover)();
      if (!mounted) return;
      setState(() {
        _pcs = list.cast<FoundPc>();
        _searching = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _searching = false;
        _error = e.toString();
      });
    }
  }

  Future<void> _onTapPc(FoundPc pc) async {
    if (_processing) return;
    setState(() {
      _selected = pc;
      _code = '';
      _error = null;
      _processing = true;
      _pairStarted = false;
    });
    try {
      await (widget.startPairing ?? Pc.instance.startPairing)(pc);
      if (!mounted) return;
      setState(() {
        _processing = false;
        _pairStarted = true;
      });
    } catch (e) {
      if (!mounted) return;
      final msg = e is PcException ? e.message : e.toString();
      setState(() {
        _error = msg;
        _processing = false;
      });
    }
  }

  void _onCodeChanged(String val) {
    if (!_pairStarted || _processing) return;
    _debounce?.cancel();
    _debounce = Timer(const Duration(milliseconds: 300), () {
      if (!mounted) return;
      setState(() {
        _code = val;
      });
      if (_code.length == 6) {
        _submitCode();
      }
    });
  }

  Future<void> _submitCode() async {
    if (!_pairStarted || _selected == null || _code.length != 6) return;
    if (!mounted) return;
    setState(() {
      _processing = true;
      _error = null;
    });
    try {
      await Pc.instance.finishPairing(_selected!, _code);
      // App switches screens by itself
    } catch (e) {
      if (!mounted) return;
      final msg = e is PcException ? e.message : e.toString();
      setState(() {
        _error = msg;
        _processing = false;
        _code = '';
      });
    }
  }

  void _goBack() {
    if (!mounted) return;
    setState(() {
      _selected = null;
      _code = '';
      _error = null;
      _pairStarted = false;
    });
  }

  void _retrySearch() {
    if (!mounted) return;
    setState(() {
      _selected = null;
      _code = '';
      _error = null;
      _pairStarted = false;
    });
    _startSearch();
  }

  @override
  Widget build(BuildContext context) {
    final p = AppTheme.of(context);
    return Scaffold(
      backgroundColor: p.surface,
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.symmetric(horizontal: 24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 520),
            child: Glass(
              padding: const EdgeInsets.all(32),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (_selected != null) ..._buildStep2(p),
                  if (_selected == null) ..._buildStep1(p),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  List<Widget> _buildStep1(Palette p) {
    return [
      if (_searching)
        const Padding(
          padding: EdgeInsets.all(24),
          child: Column(
            children: [
              SizedBox(
                width: 48,
                height: 48,
                child: CircularProgressIndicator(),
              ),
              SizedBox(height: 16),
              Text(
                'Looking for your PC',
                style: TextStyle(fontSize: 20, color: Colors.white),
              ),
            ],
          ),
        )
      else if (_error != null)
        Padding(
          padding: const EdgeInsets.all(16),
          child: Text(_error!, style: TextStyle(color: p.bad, fontSize: 16)),
        )
      else if (_pcs.isEmpty)
        Column(
          children: [
            const Padding(
              padding: EdgeInsets.all(24),
              child: Text(
                'No PC found. Check that the companion service is running and both devices are on the same Wi-Fi.',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 18),
              ),
            ),
            Tap(
              onTap: _retrySearch,
              label: 'Search again',
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 24, vertical: 12),
                decoration: BoxDecoration(
                  color: p.accent,
                  borderRadius: BorderRadius.circular(8),
                ),
                child: const Text(
                  'Search again',
                  style: TextStyle(color: Colors.white, fontSize: 18),
                ),
              ),
            ),
          ],
        )
      else
        Column(
          children: _pcs.map((pc) {
            return Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Tap(
                onTap: () => _onTapPc(pc),
                label: pc.host,
                child: Container(
                  padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 16),
                  decoration: BoxDecoration(
                    color: p.dim,
                    borderRadius: BorderRadius.circular(8),
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.computer, size: 32, color: Colors.white),
                      const SizedBox(width: 16),
                      Expanded(
                        child: Text(
                          pc.host,
                          style: const TextStyle(fontSize: 18, color: Colors.white),
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            );
          }).toList(),
        ),
    ];
  }

  List<Widget> _buildStep2(Palette p) {
    return [
      Tap(
        onTap: _processing ? null : _goBack,
        label: 'Back',
        child: const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.arrow_back, color: Colors.white, size: 24),
            SizedBox(width: 8),
            Text('Back', style: TextStyle(color: Colors.white, fontSize: 18)),
          ],
        ),
      ),
      const SizedBox(height: 24),
      Text(
        'Enter the code shown on ${_selected!.host}',
        textAlign: TextAlign.center,
        style: const TextStyle(fontSize: 20, color: Colors.white),
      ),
      const SizedBox(height: 24),
      TextField(
        enabled: _pairStarted && !_processing,
        autofocus: true,
        keyboardType: const TextInputType.numberWithOptions(signed: false),
        maxLength: 6,
        textAlign: TextAlign.center,
        style: const TextStyle(fontSize: 48, letterSpacing: 12, color: Colors.white),
        decoration: InputDecoration(
          counterText: '',
          border: const OutlineInputBorder(),
        ),
        onChanged: _onCodeChanged,
      ),
      if (_error != null)
        Padding(
          padding: const EdgeInsets.only(top: 16),
          child: Text(
            _error!,
            style: TextStyle(color: p.bad, fontSize: 16),
            textAlign: TextAlign.center,
          ),
        ),
      if (_processing)
        const Padding(
          padding: EdgeInsets.only(top: 16),
          child: SizedBox(
            width: 24,
            height: 24,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
        ),
    ];
  }
}
