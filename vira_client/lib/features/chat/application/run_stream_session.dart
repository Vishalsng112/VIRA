import 'dart:async';

import '../../../generated/api/api.dart';
import '../domain/chat_state.dart';

class RunStreamSession {
  RunStreamSession({
    required this.open,
    required this.onEvent,
    required this.onState,
    this.reconnectDelay = const Duration(milliseconds: 400),
    this.maxAttempts = 5,
  });

  final Stream<ServerSentEvent> Function(String? lastEventId) open;
  final void Function(RunEventDto event) onEvent;
  final void Function(StreamState state) onState;
  final Duration reconnectDelay;
  final int maxAttempts;

  StreamSubscription<ServerSentEvent>? _subscription;
  Timer? _timer;
  String? _lastEventId;
  int _lastSequence = 0;
  int _attempts = 0;
  bool _terminal = false;
  bool _disposed = false;

  void start() {
    onState(StreamState.connecting);
    _connect();
  }

  void _connect() {
    if (_disposed || _terminal) {
      return;
    }
    _subscription = open(_lastEventId).listen(
      _handle,
      onError: (Object error) => _scheduleReconnect(),
      onDone: _scheduleReconnect,
      cancelOnError: true,
    );
  }

  void _handle(ServerSentEvent raw) {
    _lastEventId = raw.id ?? _lastEventId;
    final event = RunEventDto.fromJson(raw.data);
    if (event.sequence <= _lastSequence) {
      return;
    }
    _lastSequence = event.sequence;
    _attempts = 0;
    onEvent(event);
    if (event.type == 'run.finished') {
      _terminal = true;
      onState(StreamState.finished);
      _close();
      return;
    }
    if (event.type == 'run.failed') {
      _terminal = true;
      onState(StreamState.failed);
      _close();
      return;
    }
    if (!_terminal) {
      onState(StreamState.streaming);
    }
  }

  void _scheduleReconnect() {
    if (_disposed || _terminal) {
      return;
    }
    _close();
    if (_attempts >= maxAttempts) {
      onState(StreamState.failed);
      return;
    }
    _attempts += 1;
    onState(StreamState.reconnecting);
    _timer = Timer(reconnectDelay * _attempts, _connect);
  }

  void _close() {
    _timer?.cancel();
    _timer = null;
    _subscription?.cancel();
    _subscription = null;
  }

  Future<void> dispose() async {
    _disposed = true;
    _close();
  }
}
