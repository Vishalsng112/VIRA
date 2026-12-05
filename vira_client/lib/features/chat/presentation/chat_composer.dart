import 'package:flutter/material.dart';

import '../../../core/design/tokens/spacing.dart';

class ChatComposer extends StatelessWidget {
  const ChatComposer({
    super.key,
    required this.controller,
    required this.onChanged,
    required this.onSend,
    required this.onCancel,
    required this.onRetry,
    required this.streaming,
    required this.failed,
  });

  final TextEditingController controller;
  final ValueChanged<String> onChanged;
  final VoidCallback onSend;
  final VoidCallback onCancel;
  final VoidCallback onRetry;
  final bool streaming;
  final bool failed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      decoration: BoxDecoration(
        color: theme.colorScheme.surface,
        border: Border(
          top: BorderSide(color: theme.colorScheme.outlineVariant),
        ),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(
            child: TextField(
              controller: controller,
              minLines: 1,
              maxLines: 6,
              onChanged: onChanged,
              onSubmitted: (_) => streaming ? null : onSend(),
              decoration: const InputDecoration(hintText: 'Message the agent'),
            ),
          ),
          const SizedBox(width: ViraSpacing.xs),
          if (streaming)
            OutlinedButton(onPressed: onCancel, child: const Text('Stop'))
          else if (failed)
            OutlinedButton(onPressed: onRetry, child: const Text('Retry'))
          else
            Semantics(
              label: 'Send message',
              button: true,
              child: FilledButton(
                onPressed: onSend,
                child: const Icon(Icons.arrow_upward),
              ),
            ),
        ],
      ),
    );
  }
}
