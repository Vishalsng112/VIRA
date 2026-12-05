import '../../../generated/api/api.dart';

class SessionState {
  const SessionState({this.loading = false, this.token, this.user, this.error});

  final bool loading;
  final String? token;
  final AppUser? user;
  final String? error;

  bool get isAuthenticated => token != null && user != null;
  bool get isLocked => !loading && !isAuthenticated;

  SessionState copyWith({
    bool? loading,
    String? token,
    AppUser? user,
    String? error,
    bool clearToken = false,
    bool clearError = false,
  }) {
    return SessionState(
      loading: loading ?? this.loading,
      token: clearToken ? null : (token ?? this.token),
      user: clearToken ? null : (user ?? this.user),
      error: clearError ? null : (error ?? this.error),
    );
  }
}
