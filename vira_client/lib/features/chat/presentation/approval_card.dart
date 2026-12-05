import 'package:flutter/material.dart';

import '../../../core/design/tokens/radii.dart';
import '../../../core/design/tokens/spacing.dart';
import '../domain/chat_state.dart';

class ApprovalCard extends StatelessWidget {
  const ApprovalCard({
    super.key,
    required this.approval,
    required this.onApprove,
    required this.onDeny,
  });

  final PendingApproval approval;
  final VoidCallback onApprove;
  final VoidCallback onDeny;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      margin: const EdgeInsets.only(bottom: ViraSpacing.sm),
      padding: const EdgeInsets.all(ViraSpacing.sm),
      decoration: BoxDecoration(
        color: theme.colorScheme.tertiaryContainer,
        borderRadius: BorderRadius.circular(ViraRadii.md),
        border: Border.all(color: theme.colorScheme.outlineVariant),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text('Approval required', style: theme.textTheme.titleMedium),
          const SizedBox(height: ViraSpacing.xxs),
          Text(
            approval.reason.isEmpty
                ? '${approval.tool} wants to run on ${approval.resource}.'
                : approval.reason,
            style: theme.textTheme.bodyMedium,
          ),
          const SizedBox(height: ViraSpacing.sm),
          Row(
            children: [
              FilledButton(onPressed: onApprove, child: const Text('Approve')),
              const SizedBox(width: ViraSpacing.xs),
              OutlinedButton(onPressed: onDeny, child: const Text('Deny')),
            ],
          ),
        ],
      ),
    );
  }
}
