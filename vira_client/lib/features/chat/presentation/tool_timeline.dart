import 'dart:convert';

import 'package:flutter/material.dart';

import '../../../core/design/tokens/spacing.dart';
import '../domain/chat_message.dart';

class ToolTimeline extends StatelessWidget {
  const ToolTimeline({super.key, required this.activities});

  final List<ToolActivity> activities;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return ExpansionTile(
      tilePadding: EdgeInsets.zero,
      childrenPadding: const EdgeInsets.only(bottom: ViraSpacing.sm),
      title: Text(
        '${activities.length} tool ${activities.length == 1 ? 'call' : 'calls'}',
        style: theme.textTheme.labelLarge,
      ),
      children: [
        for (final activity in activities)
          Padding(
            padding: const EdgeInsets.only(bottom: ViraSpacing.sm),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Icon(
                      activity.ok ? Icons.check_circle : Icons.error,
                      size: 16,
                      color: activity.ok
                          ? theme.colorScheme.primary
                          : theme.colorScheme.error,
                    ),
                    const SizedBox(width: ViraSpacing.xxs),
                    Expanded(
                      child: Text(
                        activity.tool,
                        style: theme.textTheme.labelLarge,
                      ),
                    ),
                  ],
                ),
                if (activity.input.isNotEmpty)
                  _Block(
                    label: 'input',
                    value: const JsonEncoder.withIndent('  ')
                        .convert(activity.input),
                  ),
                if (activity.output.isNotEmpty)
                  _Block(label: 'output', value: activity.output),
                if (activity.error.isNotEmpty)
                  _Block(label: 'error', value: activity.error, error: true),
              ],
            ),
          ),
      ],
    );
  }
}

class _Block extends StatelessWidget {
  const _Block({required this.label, required this.value, this.error = false});

  final String label;
  final String value;
  final bool error;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final text = value.length > 4000
        ? '${value.substring(0, 4000)}\n...'
        : value;
    return Container(
      width: double.infinity,
      margin: const EdgeInsets.only(top: ViraSpacing.xxs),
      padding: const EdgeInsets.all(ViraSpacing.xs),
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest,
        borderRadius: BorderRadius.circular(6),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: theme.textTheme.labelSmall),
          const SizedBox(height: ViraSpacing.xxs),
          SelectableText(
            text,
            style: theme.textTheme.bodySmall?.copyWith(
              color: error ? theme.colorScheme.error : null,
              fontFamily: 'monospace',
            ),
          ),
        ],
      ),
    );
  }
}
