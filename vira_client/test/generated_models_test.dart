import 'package:flutter_test/flutter_test.dart';
import 'package:vira_client/generated/api/api.dart';

void main() {
  test('AppUser decodes and encodes', () {
    final user = AppUser.fromJson({
      'user_id': 1,
      'public_id': 'public',
      'username': 'admin',
      'roles': ['admin'],
      'organization_ids': ['org-1'],
    });
    expect(user.userId, 1);
    expect(user.roles, ['admin']);
    expect(user.organizationIds, ['org-1']);
    expect(user.toJson()['username'], 'admin');
  });

  test('BootstrapResponse decodes capabilities and models', () {
    final bootstrap = BootstrapResponse.fromJson({
      'server': {
        'version': 'mock',
        'protocol': 'app-v1',
        'environment': 'mock',
      },
      'user': {
        'user_id': 1,
        'public_id': 'public',
        'username': 'admin',
        'roles': ['admin'],
      },
      'models': {'default_model': 'echo', 'models': <Object>[]},
      'capabilities': {'chat': true, 'admin': true},
      'agents': <Object>[],
      'workspaces': <Object>[],
    });
    expect(bootstrap.server.protocol, 'app-v1');
    expect(bootstrap.capabilities.chat, true);
    expect(bootstrap.capabilities.admin, true);
    expect(bootstrap.models.defaultModel, 'echo');
  });

  test('Page envelope decodes', () {
    final page = PageAgentSummary.fromJson({
      'items': [
        {
          'agent_id': 'chat',
          'name': 'chat',
          'description': 'Assistant',
          'mode': 'primary',
          'strategy': 'react',
        },
      ],
      'next_cursor': null,
    });
    expect(page.items.length, 1);
    expect(page.items.first.agentId, 'chat');
  });
}
