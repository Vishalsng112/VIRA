import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/design/tokens/spacing.dart';
import '../application/devices_controller.dart';

class DevicesPage extends ConsumerWidget {
  const DevicesPage({super.key});

  Future<void> _pair(BuildContext context, WidgetRef ref) async {
    final pairing = await ref
        .read(devicesProvider.notifier)
        .createPairing(deviceName: 'VIRA Client');
    if (!context.mounted) {
      return;
    }
    if (pairing == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not create a pairing code.')),
      );
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Pair a device'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Enter this code on the device you want to pair.',
              style: Theme.of(context).textTheme.bodyMedium,
            ),
            const SizedBox(height: ViraSpacing.md),
            SelectableText(
              pairing.code,
              style: Theme.of(context).textTheme.displaySmall,
            ),
            const SizedBox(height: ViraSpacing.xs),
            Text('Expires ${pairing.expiresAt}'),
            if (pairing.qrPayload != null && pairing.qrPayload!.isNotEmpty) ...[
              const SizedBox(height: ViraSpacing.sm),
              Text(
                'QR payload available for the companion app.',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  Future<void> _claim(BuildContext context, WidgetRef ref) async {
    final code = TextEditingController();
    final name = TextEditingController(text: 'This device');
    final result = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Claim a pairing code'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(
              controller: code,
              decoration: const InputDecoration(labelText: 'Pairing code'),
            ),
            const SizedBox(height: ViraSpacing.xs),
            TextField(
              controller: name,
              decoration: const InputDecoration(labelText: 'Device name'),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Claim'),
          ),
        ],
      ),
    );
    if (result == true && context.mounted) {
      final claimed = await ref
          .read(devicesProvider.notifier)
          .claim(
            code: code.text.trim(),
            name: name.text.trim().isEmpty ? 'This device' : name.text.trim(),
            platform: _platform(),
          );
      if (context.mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text(
              claimed
                  ? 'This device is now paired.'
                  : 'Could not claim the pairing code.',
            ),
          ),
        );
      }
    }
    code.dispose();
    name.dispose();
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(devicesProvider);
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Text('Devices', style: theme.textTheme.headlineMedium),
              const Spacer(),
              OutlinedButton.icon(
                onPressed: () => _claim(context, ref),
                icon: const Icon(Icons.link),
                label: const Text('Claim code'),
              ),
              const SizedBox(width: ViraSpacing.xs),
              FilledButton.icon(
                onPressed: () => _pair(context, ref),
                icon: const Icon(Icons.qr_code_2),
                label: const Text('Pair device'),
              ),
            ],
          ),
        ),
        if (state.credential != null)
          Card(
            margin: const EdgeInsets.symmetric(horizontal: ViraSpacing.sm),
            child: ListTile(
              leading: const Icon(Icons.verified_user_outlined),
              title: Text('This device: ${state.credential!.name}'),
              subtitle: Text(
                'Credential stored in secure storage '
                '(${state.credential!.deviceId})',
              ),
            ),
          ),
        if (state.error != null)
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: ViraSpacing.sm),
            child: Text(
              state.error!,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.error,
              ),
            ),
          ),
        Expanded(
          child: state.loading && state.devices.isEmpty
              ? const Center(child: CircularProgressIndicator())
              : state.devices.isEmpty
              ? Center(
                  child: Text(
                    'No paired devices.',
                    style: theme.textTheme.bodySmall,
                  ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.all(ViraSpacing.sm),
                  itemCount: state.devices.length,
                  itemBuilder: (context, index) {
                    final device = state.devices[index];
                    return Card(
                      margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
                      child: ListTile(
                        leading: Icon(_icon(device.platform)),
                        title: Text(device.name),
                        subtitle: Text(
                          '${device.platform} · '
                          '${device.status ?? 'active'} · '
                          '${device.lastSeenAt ?? 'never seen'}',
                        ),
                        trailing: const Icon(Icons.chevron_right),
                        onTap: () => context.go('/devices/${device.deviceId}'),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  IconData _icon(String platform) {
    return switch (platform) {
      'android' => Icons.android,
      'ios' => Icons.phone_iphone,
      'linux' => Icons.computer,
      'macos' => Icons.laptop_mac,
      'windows' => Icons.desktop_windows,
      'web' => Icons.language,
      _ => Icons.devices_other,
    };
  }
}

String _platform() {
  if (kIsWeb) {
    return 'web';
  }
  return switch (defaultTargetPlatform) {
    TargetPlatform.android => 'android',
    TargetPlatform.iOS => 'ios',
    TargetPlatform.linux => 'linux',
    TargetPlatform.macOS => 'macos',
    TargetPlatform.windows => 'windows',
    TargetPlatform.fuchsia => 'fuchsia',
  };
}
