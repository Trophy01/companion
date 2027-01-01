import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

enum PcStatus { loading, unpaired, connecting, online }

class PcException implements Exception {
  PcException(this.message, {this.isConnectionFailure = false});

  factory PcException.acknowledgementTimeout(String host) =>
      PcException('$host did not respond', isConnectionFailure: true);

  final String message;
  final bool isConnectionFailure;
  @override
  String toString() => message;
}

class FoundPc {
  FoundPc(this.host, this.address, this.port);
  final String host, address;
  final int port;
}

typedef Json = Map<String, dynamic>;

/// The one link to the PC. Views read [topic]s and call [send]; they never see
/// sockets. The last known state stays available while the PC is unreachable.
class Pc extends ChangeNotifier {
  Pc._();
  static final Pc instance = Pc._();

  static const _discoveryPort = 8788;
  static const _backoff = [1, 1, 2, 3, 5];

  PcStatus status = PcStatus.loading;
  String host = 'PC';

  late SharedPreferences _prefs;
  String? _address, _token, _pin;
  int _port = 8787;

  WebSocket? _ws;
  Timer? _retry;
  int _attempt = 0;

  /// Bumped whenever the current connection attempt becomes obsolete, so a late
  /// result from an old attempt can never replace a newer connection.
  int _generation = 0;
  bool _foreground = true;
  int _nextId = 0;
  final _pending = <String, Completer<dynamic>>{};
  final _topics = <String, ValueNotifier<Json>>{};
  final _events = StreamController<(String, Json)>.broadcast();

  bool get online => status == PcStatus.online;
  final ValueNotifier<bool> _onlineListenable = ValueNotifier(false);
  ValueListenable<bool> get onlineListenable => _onlineListenable;
  final ValueNotifier<int> _connectionTroubles = ValueNotifier(0);
  ValueListenable<int> get connectionTroubles => _connectionTroubles;

  void reportConnectionTrouble() => _connectionTroubles.value++;

  Stream<Json> events(String topic) =>
      _events.stream.where((e) => e.$1 == topic).map((e) => e.$2);
  ValueNotifier<Json> topic(String name) =>
      _topics.putIfAbsent(name, () => ValueNotifier(const {}));

  Uri uri(String path, [Map<String, String>? query]) => Uri(
      scheme: 'https', host: _address, port: _port, path: path, queryParameters: query);

  Future<void> init() async {
    _prefs = await SharedPreferences.getInstance();
    _address = _prefs.getString('address');
    _token = _prefs.getString('token');
    _pin = _prefs.getString('pin');
    _port = _prefs.getInt('port') ?? 8787;
    host = _prefs.getString('host') ?? 'PC';
    if (_token == null || _pin == null || _address == null) {
      _set(PcStatus.unpaired);
    } else {
      _set(PcStatus.connecting);
      _connect();
    }
  }

  void _set(PcStatus value) {
    if (status == value) return;
    status = value;
    _onlineListenable.value = online;
    notifyListeners();
  }

  // --- App lifecycle ------------------------------------------------------

  /// Tablet screen off or app hidden: drop the socket on purpose.
  void pause() {
    if (!_foreground) return;
    _foreground = false;
    _teardown();
    if (_token != null) _set(PcStatus.connecting);
  }

  void resume() {
    if (_foreground) return;
    _foreground = true;
    _attempt = 0;
    if (_token != null) _connect();
  }

  void retryNow() {
    if (_token == null || online) return;
    _attempt = 0;
    _teardown();
    _connect();
  }

  // --- Connection ---------------------------------------------------------

  HttpClient _client({String? pin, void Function(String)? onPin}) =>
      HttpClient(context: SecurityContext(withTrustedRoots: false))
        ..connectionTimeout = const Duration(seconds: 4)
        ..badCertificateCallback = (cert, _, _) {
          final seen = sha256.convert(cert.der).toString();
          onPin?.call(seen);
          return pin == null || seen == pin;
        };

  Future<void> _connect() async {
    _retry?.cancel();
    final gen = ++_generation;
    final client = _client(pin: _pin);
    WebSocket ws;
    try {
      ws = await WebSocket.connect(
        uri('/ws').replace(scheme: 'wss').toString(),
        headers: {'Authorization': 'Bearer $_token'},
        customClient: client,
      ).timeout(const Duration(seconds: 7));
    } catch (_) {
      client.close(force: true);
      if (gen != _generation) return;
      if (_attempt >= 1) await _relocate();
      if (gen == _generation) _scheduleRetry();
      return;
    }
    client.close();
    if (gen != _generation) {
      unawaited(ws.close());
      return;
    }
    _ws = ws;
    // Checks for a suspended laptop or lost Wi-Fi about every 30 seconds.
    ws.pingInterval = const Duration(seconds: 30);
    ws.listen(
      (data) {
        if (gen == _generation && data is String) _receive(data);
      },
      onError: (_) {},
      onDone: () {
        if (gen != _generation) return;
        _teardown();
        _set(PcStatus.connecting);
        if (_foreground) _scheduleRetry();
      },
      cancelOnError: false,
    );
  }

  void _scheduleRetry() {
    if (!_foreground || _token == null) return;
    final wait = _backoff[_attempt.clamp(0, _backoff.length - 1)];
    _attempt++;
    _retry?.cancel();
    _retry = Timer(Duration(seconds: wait), _connect);
  }

  /// The PC may have a new IP. The certificate pin still decides who is trusted.
  Future<void> _relocate() async {
    for (final pc in await discover(const Duration(milliseconds: 900))) {
      if (pc.host != host || pc.address == _address) continue;
      _address = pc.address;
      _port = pc.port;
      await _prefs.setString('address', pc.address);
      await _prefs.setInt('port', pc.port);
      return;
    }
  }

  void _teardown() {
    _generation++;
    _retry?.cancel();
    final ws = _ws;
    _ws = null;
    if (ws != null) unawaited(ws.close().catchError((_) {}));
    for (final c in _pending.values) {
      if (!c.isCompleted) {
        c.completeError(
          PcException('Lost connection to $host', isConnectionFailure: true),
        );
      }
    }
    _pending.clear();
  }

  void _receive(String raw) {
    final Json msg;
    try {
      msg = jsonDecode(raw) as Json;
    } catch (_) {
      return;
    }
    switch (msg['type']) {
      case 'hello':
        _attempt = 0;
        host = msg['host'] as String? ?? host;
        _set(PcStatus.online);
      case 'state':
        topic(msg['topic'] as String).value = (msg['data'] as Map).cast<String, dynamic>();
      case 'event':
        _events.add((msg['topic'] as String, (msg['data'] as Map).cast<String, dynamic>()));
      case 'ack':
        final c = _pending.remove(msg['id']);
        if (c == null || c.isCompleted) return;
        msg['ok'] == true
            ? c.complete(msg['result'])
            : c.completeError(PcException(msg['error'] as String? ?? 'Command failed'));
    }
  }

  Future<dynamic> send(String name, [Json args = const {}]) {
    final ws = _ws;
    if (ws == null || !online) {
      return Future.error(
        PcException('$host is not connected', isConnectionFailure: true),
      );
    }
    final id = '${++_nextId}';
    final done = Completer<dynamic>();
    _pending[id] = done;
    ws.add(jsonEncode({'type': 'cmd', 'id': id, 'name': name, 'args': args}));
    return done.future.timeout(const Duration(seconds: 25), onTimeout: () {
      _pending.remove(id);
      throw PcException.acknowledgementTimeout(host);
    });
  }

  Future<Uint8List> bytes(String path, [Map<String, String>? query]) async {
    final client = _client(pin: _pin);
    try {
      final req = await client.getUrl(uri(path, query));
      req.headers.set('Authorization', 'Bearer $_token');
      final res = await req.close().timeout(const Duration(seconds: 15));
      if (res.statusCode != 200) throw PcException('HTTP ${res.statusCode}');
      return await consolidateHttpClientResponseBytes(res)
          .timeout(const Duration(seconds: 30));
    } finally {
      client.close(force: true);
    }
  }

  // --- Discovery and pairing ----------------------------------------------

  Future<List<FoundPc>> discover([Duration wait = const Duration(seconds: 2)]) async {
    final found = <String, FoundPc>{};
    RawDatagramSocket? socket;
    try {
      socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
      socket.broadcastEnabled = true;
      final s = socket;
      s.listen((event) {
        if (event != RawSocketEvent.read) return;
        final d = s.receive();
        if (d == null) return;
        try {
          final m = jsonDecode(utf8.decode(d.data)) as Json;
          found.putIfAbsent(m['host'] as String,
              () => FoundPc(m['host'] as String, d.address.address, m['port'] as int));
        } catch (_) {}
      }, onError: (_) {});
      final query = utf8.encode('TABCOMPANION?');
      for (var i = 0; i < 2; i++) {
        s.send(query, InternetAddress('255.255.255.255'), _discoveryPort);
        await Future<void>.delayed(wait ~/ 2);
      }
    } catch (_) {
    } finally {
      socket?.close();
    }
    return found.values.toList();
  }

  String? _pairPin;

  Future<Json> _post(FoundPc pc, String path, Json body) async {
    final client = _client(pin: _pairPin, onPin: (p) => _pairPin ??= p);
    try {
      final req = await client.postUrl(
          Uri(scheme: 'https', host: pc.address, port: pc.port, path: path));
      req.headers.contentType = ContentType.json;
      req.write(jsonEncode(body));
      final res = await req.close().timeout(const Duration(seconds: 8));
      final text = await utf8.decodeStream(res);
      if (res.statusCode != 200) {
        throw PcException(text.isEmpty ? 'Pairing failed' : text);
      }
      return jsonDecode(text) as Json;
    } on PcException {
      rethrow;
    } catch (_) {
      throw PcException('Could not reach ${pc.host}');
    } finally {
      client.close(force: true);
    }
  }

  /// Makes the PC show a six-digit code.
  Future<void> startPairing(FoundPc pc) {
    _pairPin = null;
    return _post(pc, '/pair/start', const {});
  }

  Future<void> finishPairing(FoundPc pc, String code) async {
    final r = await _post(pc, '/pair/finish', {'code': code, 'name': 'Galaxy Tab A8'});
    _token = r['token'] as String;
    host = r['host'] as String;
    _pin = _pairPin;
    _address = pc.address;
    _port = pc.port;
    await _prefs.setString('token', _token!);
    await _prefs.setString('pin', _pin!);
    await _prefs.setString('host', host);
    await _prefs.setString('address', _address!);
    await _prefs.setInt('port', _port);
    _attempt = 0;
    _set(PcStatus.connecting);
    await _connect();
  }

  Future<void> forget() async {
    _token = null;
    _teardown();
    for (final k in ['token', 'pin', 'address', 'port', 'host']) {
      await _prefs.remove(k);
    }
    _set(PcStatus.unpaired);
  }
}
