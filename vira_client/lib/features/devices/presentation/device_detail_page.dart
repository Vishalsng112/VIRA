import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import '../../../core/design/tokens/spacing.dart';
import '../application/devices_controller.dart';

const consentTypes = [
  'device_status',
  'hardware_state',
  'network_state',
  'app_usage',
  'screen_session',
  'battery_state',
  'active_window',
  'device_health',
  'idle_state',
];

class DeviceDetailPage extends ConsumerStatefulWidget {
  const DeviceDetailPage({super.key, required this.deviceId});

  final String deviceId;

  @override
  ConsumerState<DeviceDetailPage> createState() => _DeviceDetailPageState();
}

class _DeviceDetailPageState extends ConsumerState<DeviceDetailPage> {
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      ref.read(devicesProvider.notifier).select(widget.deviceId);
    });
  }

  Future<void> _revoke() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Revoke device?'),
        content: const Text('The device credential stops working immediately.'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Revoke'),
          ),
        ],
      ),
    );
    if (confirmed == true) {
      await ref.read(devicesProvider.notifier).revoke(widget.deviceId);
      if (mounted) {
        context.go('/devices');
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(devicesProvider);
    final device = state.selected;
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              IconButton(
                onPressed: () => context.go('/devices'),
                icon: const Icon(Icons.arrow_back),
                tooltip: 'Devices',
              ),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      device?.name ?? 'Device',
                      style: theme.textTheme.titleLarge,
                    ),
                    Text(
                      '${device?.platform ?? ''} · ${device?.status ?? ''}',
                      style: theme.textTheme.bodySmall,
                    ),
                  ],
                ),
              ),
              OutlinedButton(onPressed: _revoke, child: const Text('Revoke')),
            ],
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
          child: state.loading && device == null
              ? const Center(child: CircularProgressIndicator())
              : DefaultTabController(
                  length: 2,
                  child: Column(
                    children: [
                      const TabBar(
                        tabs: [
                          Tab(text: 'Consent'),
                          Tab(text: 'Insights'),
                        ],
                      ),
                      Expanded(
                        child: TabBarView(
                          children: [
                            _ConsentTab(consents: state.consents),
                            _InsightsTab(state: state),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
        ),
      ],
    );
  }
}

class _ConsentTab extends ConsumerWidget {
  const _ConsentTab({required this.consents});

  final Map<String, bool> consents;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ListView(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      children: [
        Text(
          'Every signal is opt-in. Turning a signal off stops collection.',
          style: Theme.of(context).textTheme.bodySmall,
        ),
        const SizedBox(height: ViraSpacing.sm),
        for (final type in consentTypes)
          SwitchListTile(
            title: Text(type.replaceAll('_', ' ')),
            value: consents[type] ?? false,
            onChanged: (value) =>
                ref.read(devicesProvider.notifier).setConsent(type, value),
          ),
      ],
    );
  }
}

class _InsightsTab extends StatelessWidget {
  const _InsightsTab({required this.state});

  final DevicesState state;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (state.insights.isEmpty && state.trend.isEmpty) {
      return Center(
        child: Text('No insights yet.', style: theme.textTheme.bodySmall),
      );
    }
    return ListView(
      padding: const EdgeInsets.all(ViraSpacing.sm),
      children: [
        for (final insight in state.insights)
          Card(
            margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
            child: ListTile(
              title: Text(insight.day),
              subtitle: Text(
                'focus ${insight.focusMinutes ?? 0} min · '
                'screen ${insight.screenMinutes ?? 0} min · '
                '${insight.eventCount ?? 0} events',
              ),
              trailing: Text(insight.summary ?? ''),
            ),
          ),
        if (state.trend.isNotEmpty) ...[
          const SizedBox(height: ViraSpacing.sm),
          Text('Trend', style: theme.textTheme.titleMedium),
          for (final point in state.trend)
            ListTile(
              dense: true,
              title: Text(point.day),
              trailing: Text(
                '${point.focusMinutes ?? 0} focus / '
                '${point.screenMinutes ?? 0} screen',
              ),
            ),
        ],
      ],
    );
  }
}
