class AuthEvents {
  void Function()? onUnauthorized;

  void notifyUnauthorized() {
    onUnauthorized?.call();
  }
}
