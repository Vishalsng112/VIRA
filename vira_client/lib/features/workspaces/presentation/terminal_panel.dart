import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/tokens/spacing.dart';
import '../application/workspace_controller.dart';

class TerminalPanel extends ConsumerStatefulWidget {
  const TerminalPanel({super.key});

  @override
  ConsumerState<TerminalPanel> createState() => _TerminalPanelState();
}

class _TerminalPanelState extends ConsumerState<TerminalPanel> {
  final _command = TextEditingController();
  final _scroll = ScrollController();

  @override
  void dispose() {
    _command.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _scrollToEnd() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scroll.hasClients) {
        _scroll.animateTo(
          _scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 150),
          curve: Curves.easeOut,
        );
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(workspaceProvider);
    ref.listen(
      workspaceProvider.select((value) => value.terminal.length),
      (previous, next) => _scrollToEnd(),
    );
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Chip(
                label: Text(
                  state.running
                      ? 'running'
                      : state.exitCode == null
                      ? 'idle'
                      : 'exit ${state.exitCode}',
                ),
                visualDensity: VisualDensity.compact,
              ),
              const Spacer(),
              TextButton(
                onPressed: () =>
                    ref.read(workspaceProvider.notifier).clearTerminal(),
                child: const Text('Clear'),
              ),
            ],
          ),
        ),
        Expanded(
          child: Container(
            width: double.infinity,
            margin: const EdgeInsets.symmetric(horizontal: ViraSpacing.sm),
            padding: const EdgeInsets.all(ViraSpacing.sm),
            decoration: BoxDecoration(
              color: theme.colorScheme.surfaceContainerHighest,
              borderRadius: BorderRadius.circular(8),
            ),
            child: state.terminal.isEmpty
                ? Center(
                    child: Text(
                      'Run a command in the workspace environment.',
                      style: theme.textTheme.bodySmall,
                    ),
                  )
                : ListView(
                    controller: _scroll,
                    children: [
                      SelectableText(
                        state.terminal,
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontFamily: 'monospace',
                        ),
                      ),
                    ],
                  ),
          ),
        ),
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _command,
                  decoration: const InputDecoration(
                    hintText: 'python3 app.py',
                    prefixText: '\$ ',
                  ),
                  onSubmitted: (value) {
                    ref.read(workspaceProvider.notifier).runCommand(value);
                    _command.clear();
                  },
                ),
              ),
              const SizedBox(width: ViraSpacing.xs),
              if (state.running)
                OutlinedButton(
                  onPressed: () =>
                      ref.read(workspaceProvider.notifier).cancelCommand(),
                  child: const Text('Stop'),
                )
              else
                FilledButton(
                  onPressed: () {
                    ref
                        .read(workspaceProvider.notifier)
                        .runCommand(_command.text);
                    _command.clear();
                  },
                  child: const Text('Run'),
                ),
            ],
          ),
        ),
      ],
    );
  }
}
