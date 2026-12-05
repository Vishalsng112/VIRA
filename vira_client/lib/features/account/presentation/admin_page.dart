import 'package:flutter/material.dart';

import '../../../core/design/tokens/spacing.dart';
import 'admin_panel.dart';

class AdminPage extends StatelessWidget {
  const AdminPage({super.key});

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Align(
            alignment: Alignment.centerLeft,
            child: Text(
              'Administration',
              style: Theme.of(context).textTheme.headlineMedium,
            ),
          ),
        ),
        const Expanded(child: AdminPanel()),
      ],
    );
  }
}
