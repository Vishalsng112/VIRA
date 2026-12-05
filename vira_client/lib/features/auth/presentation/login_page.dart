import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/config/app_config.dart';
import '../../../core/design/tokens/spacing.dart';
import '../../../core/network/providers.dart';
import '../application/session_controller.dart';

class LoginPage extends ConsumerStatefulWidget {
  const LoginPage({super.key});

  @override
  ConsumerState<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends ConsumerState<LoginPage> {
  final _username = TextEditingController(text: 'admin');
  final _password = TextEditingController();
  late final TextEditingController _server;
  bool _submitting = false;

  @override
  void initState() {
    super.initState();
    _server = TextEditingController(text: ref.read(endpointProvider).baseUrl);
  }

  @override
  void dispose() {
    _username.dispose();
    _password.dispose();
    _server.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_submitting) {
      return;
    }
    setState(() => _submitting = true);
    final reachable = await ref
        .read(endpointProvider.notifier)
        .updateAndCheck(_server.text);
    if (!reachable) {
      if (mounted) {
        setState(() => _submitting = false);
      }
      return;
    }
    await ref
        .read(sessionProvider.notifier)
        .login(_username.text.trim(), _password.text);
    if (mounted) {
      setState(() => _submitting = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final session = ref.watch(sessionProvider);
    final endpoint = ref.watch(endpointProvider);
    final theme = Theme.of(context);
    return Scaffold(
      body: Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(ViraSpacing.lg),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 460),
            child: Card(
              child: Padding(
                padding: const EdgeInsets.all(ViraSpacing.lg),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Text(appName, style: theme.textTheme.displaySmall),
                    const SizedBox(height: ViraSpacing.xs),
                    Text(
                      'Sign in to your self-hosted VIRA server.',
                      style: theme.textTheme.bodyMedium,
                    ),
                    const SizedBox(height: ViraSpacing.lg),
                    TextField(
                      controller: _server,
                      decoration: const InputDecoration(
                        labelText: 'Server URL',
                        helperText:
                            'The client checks /livez before signing in.',
                      ),
                      keyboardType: TextInputType.url,
                      textInputAction: TextInputAction.next,
                    ),
                    if (endpoint.checking) ...[
                      const SizedBox(height: ViraSpacing.xs),
                      const LinearProgressIndicator(),
                    ],
                    if (endpoint.error != null) ...[
                      const SizedBox(height: ViraSpacing.xs),
                      Text(
                        endpoint.error!,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: theme.colorScheme.error,
                        ),
                      ),
                    ],
                    const SizedBox(height: ViraSpacing.md),
                    TextField(
                      controller: _username,
                      decoration: const InputDecoration(labelText: 'Username'),
                      textInputAction: TextInputAction.next,
                      autofillHints: const [AutofillHints.username],
                    ),
                    const SizedBox(height: ViraSpacing.sm),
                    TextField(
                      controller: _password,
                      decoration: const InputDecoration(labelText: 'Password'),
                      obscureText: true,
                      onSubmitted: (_) => _submit(),
                      autofillHints: const [AutofillHints.password],
                    ),
                    if (session.error != null) ...[
                      const SizedBox(height: ViraSpacing.sm),
                      Text(
                        session.error!,
                        style: theme.textTheme.bodyMedium?.copyWith(
                          color: theme.colorScheme.error,
                        ),
                      ),
                    ],
                    const SizedBox(height: ViraSpacing.lg),
                    FilledButton(
                      onPressed: _submitting ? null : _submit,
                      child: _submitting
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('Sign in'),
                    ),
                    const SizedBox(height: ViraSpacing.md),
                    Text(
                      'Protocol v$protocolVersion',
                      textAlign: TextAlign.center,
                      style: theme.textTheme.labelSmall,
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
