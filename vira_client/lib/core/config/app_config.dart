const appName = 'VIRA Client';
const appVersion = '0.1.0';
const protocolVersion = 1;
const defaultServerUrl = String.fromEnvironment(
  'VIRA_SERVER_URL',
  defaultValue: 'http://127.0.0.1:8090',
);
const sessionStorageKey = 'vira.session.token';
const endpointStorageKey = 'vira.endpoints';

String normalizeBaseUrl(String value) {
  var url = value.trim();
  if (url.isEmpty) {
    return defaultServerUrl;
  }
  if (!url.startsWith('http://') && !url.startsWith('https://')) {
    url = 'http://$url';
  }
  while (url.endsWith('/')) {
    url = url.substring(0, url.length - 1);
  }
  return url;
}
