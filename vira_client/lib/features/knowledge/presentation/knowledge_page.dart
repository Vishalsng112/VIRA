import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/tokens/spacing.dart';
import '../../../generated/api/api.dart';
import '../application/knowledge_controller.dart';

class KnowledgePage extends ConsumerStatefulWidget {
  const KnowledgePage({super.key});

  @override
  ConsumerState<KnowledgePage> createState() => _KnowledgePageState();
}

class _KnowledgePageState extends ConsumerState<KnowledgePage> {
  final _search = TextEditingController();

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  Future<void> _createItem() async {
    final title = TextEditingController();
    final content = TextEditingController();
    var scope = 'personal';
    var kind = 'note';
    final result = await showDialog<bool>(
      context: context,
      builder: (context) => StatefulBuilder(
        builder: (context, setDialogState) => AlertDialog(
          title: const Text('New knowledge item'),
          content: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: title,
                  decoration: const InputDecoration(labelText: 'Title'),
                ),
                const SizedBox(height: ViraSpacing.xs),
                TextField(
                  controller: content,
                  minLines: 3,
                  maxLines: 6,
                  decoration: const InputDecoration(labelText: 'Content'),
                ),
                const SizedBox(height: ViraSpacing.xs),
                DropdownButtonFormField<String>(
                  initialValue: scope,
                  decoration: const InputDecoration(labelText: 'Scope'),
                  items: const [
                    DropdownMenuItem(
                      value: 'personal',
                      child: Text('personal'),
                    ),
                    DropdownMenuItem(value: 'org', child: Text('organization')),
                    DropdownMenuItem(value: 'agent', child: Text('agent')),
                  ],
                  onChanged: (value) =>
                      setDialogState(() => scope = value ?? scope),
                ),
                DropdownButtonFormField<String>(
                  initialValue: kind,
                  decoration: const InputDecoration(labelText: 'Kind'),
                  items: const [
                    DropdownMenuItem(value: 'note', child: Text('note')),
                    DropdownMenuItem(value: 'fact', child: Text('fact')),
                    DropdownMenuItem(
                      value: 'decision',
                      child: Text('decision'),
                    ),
                    DropdownMenuItem(
                      value: 'preference',
                      child: Text('preference'),
                    ),
                    DropdownMenuItem(
                      value: 'procedure',
                      child: Text('procedure'),
                    ),
                    DropdownMenuItem(value: 'lesson', child: Text('lesson')),
                  ],
                  onChanged: (value) =>
                      setDialogState(() => kind = value ?? kind),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Cancel'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Create'),
            ),
          ],
        ),
      ),
    );
    if (result == true) {
      await ref
          .read(knowledgeProvider.notifier)
          .create(
            content: content.text,
            title: title.text,
            scope: scope,
            kind: kind,
          );
    }
    title.dispose();
    content.dispose();
  }

  Future<void> _editItem(KnowledgeItemDto item) async {
    final content = TextEditingController(text: item.excerpt);
    final result = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(item.title),
        content: TextField(
          controller: content,
          minLines: 4,
          maxLines: 10,
          decoration: const InputDecoration(labelText: 'Content'),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('Save'),
          ),
        ],
      ),
    );
    if (result == true) {
      await ref
          .read(knowledgeProvider.notifier)
          .update(item.itemId, content.text);
    }
    content.dispose();
  }

  Future<void> _upload() async {
    final selection = await FilePicker.pickFiles(withData: true);
    if (selection == null || selection.files.isEmpty) {
      return;
    }
    final file = selection.files.first;
    final bytes = file.bytes;
    if (bytes == null) {
      return;
    }
    await ref
        .read(knowledgeProvider.notifier)
        .upload(file.name, bytes, title: file.name);
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(knowledgeProvider);
    final theme = Theme.of(context);
    return DefaultTabController(
      length: 3,
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.all(ViraSpacing.sm),
            child: Row(
              children: [
                Text('Knowledge', style: theme.textTheme.headlineMedium),
                const Spacer(),
                FilledButton.icon(
                  onPressed: _createItem,
                  icon: const Icon(Icons.add),
                  label: const Text('New item'),
                ),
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
          const TabBar(
            tabs: [
              Tab(text: 'Search'),
              Tab(text: 'Items'),
              Tab(text: 'Documents'),
            ],
          ),
          Expanded(
            child: state.loading
                ? const Center(child: CircularProgressIndicator())
                : TabBarView(
                    children: [
                      _SearchTab(search: _search),
                      _ItemsTab(onEdit: _editItem),
                      _DocumentsTab(onUpload: _upload),
                    ],
                  ),
          ),
        ],
      ),
    );
  }
}

class _SearchTab extends ConsumerWidget {
  const _SearchTab({required this.search});

  final TextEditingController search;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final state = ref.watch(knowledgeProvider);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  controller: search,
                  decoration: const InputDecoration(
                    hintText: 'Search knowledge and memories',
                    prefixIcon: Icon(Icons.search),
                  ),
                  onSubmitted: (value) =>
                      ref.read(knowledgeProvider.notifier).search(value),
                ),
              ),
              const SizedBox(width: ViraSpacing.xs),
              FilledButton(
                onPressed: () =>
                    ref.read(knowledgeProvider.notifier).search(search.text),
                child: const Text('Search'),
              ),
            ],
          ),
        ),
        if (state.searching) const LinearProgressIndicator(),
        Expanded(
          child: state.results.isEmpty
              ? Center(
                  child: Text(
                    'No results yet.',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.symmetric(
                    horizontal: ViraSpacing.sm,
                  ),
                  itemCount: state.results.length,
                  itemBuilder: (context, index) =>
                      _KnowledgeTile(item: state.results[index]),
                ),
        ),
      ],
    );
  }
}

class _ItemsTab extends ConsumerWidget {
  const _ItemsTab({required this.onEdit});

  final ValueChanged<KnowledgeItemDto> onEdit;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final items = ref.watch(knowledgeProvider).items;
    if (items.isEmpty) {
      return Center(
        child: Text(
          'No knowledge items.',
          style: Theme.of(context).textTheme.bodySmall,
        ),
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.symmetric(horizontal: ViraSpacing.sm),
      itemCount: items.length,
      itemBuilder: (context, index) {
        final item = items[index];
        return Card(
          margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
          child: ListTile(
            title: Text(item.title),
            subtitle: Text('${item.scope} · ${item.kind} · ${item.status}'),
            trailing: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                IconButton(
                  tooltip: 'Edit item',
                  icon: const Icon(Icons.edit_outlined),
                  onPressed: () => onEdit(item),
                ),
                IconButton(
                  tooltip: 'Deprecate item',
                  icon: const Icon(Icons.delete_outline),
                  onPressed: () => ref
                      .read(knowledgeProvider.notifier)
                      .deprecate(item.itemId),
                ),
              ],
            ),
          ),
        );
      },
    );
  }
}

class _DocumentsTab extends ConsumerWidget {
  const _DocumentsTab({required this.onUpload});

  final VoidCallback onUpload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final documents = ref.watch(knowledgeProvider).documents;
    final theme = Theme.of(context);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.sm),
          child: Row(
            children: [
              Text('Documents', style: theme.textTheme.titleMedium),
              const Spacer(),
              FilledButton.icon(
                onPressed: onUpload,
                icon: const Icon(Icons.upload_file),
                label: const Text('Upload'),
              ),
            ],
          ),
        ),
        Expanded(
          child: documents.isEmpty
              ? Center(
                  child: Text(
                    'No documents indexed.',
                    style: theme.textTheme.bodySmall,
                  ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.symmetric(
                    horizontal: ViraSpacing.sm,
                  ),
                  itemCount: documents.length,
                  itemBuilder: (context, index) {
                    final document = documents[index];
                    return Card(
                      margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
                      child: ListTile(
                        leading: const Icon(Icons.description_outlined),
                        title: Text(document.title),
                        subtitle: Text(
                          'version ${document.version ?? 1} · '
                          '${document.chunkCount ?? 0} chunks',
                        ),
                        trailing: IconButton(
                          tooltip: 'Delete document',
                          icon: const Icon(Icons.delete_outline),
                          onPressed: () => ref
                              .read(knowledgeProvider.notifier)
                              .deleteDocument(document.documentId),
                        ),
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }
}

class _KnowledgeTile extends StatelessWidget {
  const _KnowledgeTile({required this.item});

  final KnowledgeItemDto item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Card(
      margin: const EdgeInsets.only(bottom: ViraSpacing.xs),
      child: ListTile(
        title: Text(item.title),
        subtitle: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(item.excerpt, maxLines: 2, overflow: TextOverflow.ellipsis),
            const SizedBox(height: ViraSpacing.xxs),
            Text(
              '${item.scope} · ${item.kind} · ${item.status}',
              style: theme.textTheme.labelSmall,
            ),
          ],
        ),
        trailing: item.score == null
            ? null
            : Chip(label: Text(item.score!.toStringAsFixed(2))),
      ),
    );
  }
}
