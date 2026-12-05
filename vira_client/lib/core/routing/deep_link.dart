import 'package:flutter/material.dart';

sealed class DeepLink {
  const DeepLink();

  String get route;
}

class ChatDeepLink extends DeepLink {
  const ChatDeepLink({this.conversationId, this.runId});

  final String? conversationId;
  final String? runId;

  @override
  String get route => '/chat';
}

class WorkspaceDeepLink extends DeepLink {
  const WorkspaceDeepLink(this.workspaceId);

  final String workspaceId;

  @override
  String get route => '/workspaces/$workspaceId';
}

class DeviceDeepLink extends DeepLink {
  const DeviceDeepLink(this.deviceId);

  final String deviceId;

  @override
  String get route => '/devices/$deviceId';
}

class KnowledgeDeepLink extends DeepLink {
  const KnowledgeDeepLink({this.query = ''});

  final String query;

  @override
  String get route => '/knowledge';
}

abstract final class DeepLinkParser {
  static DeepLink? parse(String value) {
    final uri = Uri.tryParse(value.trim());
    if (uri == null || uri.scheme != 'vira') {
      return null;
    }
    final segments = uri.pathSegments;
    return switch (uri.host) {
      'chat' => ChatDeepLink(
        conversationId: segments.isEmpty ? null : segments.first,
        runId: segments.length > 1 ? segments[1] : null,
      ),
      'run' => ChatDeepLink(runId: segments.isEmpty ? null : segments.first),
      'workspace' =>
        segments.isEmpty ? null : WorkspaceDeepLink(segments.first),
      'device' => segments.isEmpty ? null : DeviceDeepLink(segments.first),
      'knowledge' => KnowledgeDeepLink(query: uri.queryParameters['q'] ?? ''),
      _ => null,
    };
  }

  static DeepLink? extract(String text) {
    final match = RegExp(r'vira://[^\s]+').firstMatch(text);
    if (match == null) {
      return null;
    }
    return parse(match.group(0)!);
  }
}

IconData deepLinkIcon(DeepLink link) {
  return switch (link) {
    ChatDeepLink() => Icons.forum_outlined,
    WorkspaceDeepLink() => Icons.workspaces_outlined,
    DeviceDeepLink() => Icons.devices_outlined,
    KnowledgeDeepLink() => Icons.library_books_outlined,
  };
}
