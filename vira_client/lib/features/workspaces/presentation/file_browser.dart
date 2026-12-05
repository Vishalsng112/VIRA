import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/design/tokens/spacing.dart';
import '../../../generated/api/api.dart';
import '../application/workspace_controller.dart';

class FileBrowser extends ConsumerStatefulWidget {
  const FileBrowser({super.key});

  @override
  ConsumerState<FileBrowser> createState() => _FileBrowserState();
}

class _FileBrowserState extends ConsumerState<FileBrowser> {
  final _editor = TextEditingController();
  String? _path;

  @override
  void dispose() {
    _editor.dispose();
    super.dispose();
  }

  Future<void> _open(WorkspaceFileEntry entry) async {
    if (entry.kind == 'dir') {
      return;
    }
    await ref.read(workspaceProvider.notifier).openFile(entry.path);
    final state = ref.read(workspaceProvider);
    setState(() {
      _path = entry.path;
      _editor.text = state.fileContent ?? '';
    });
  }

  Future<void> _save() async {
    final path = _path;
    if (path == null) {
      return;
    }
    await ref.read(workspaceProvider.notifier).saveFile(path, _editor.text);
  }

  Future<void> _newFile() async {
    final controller = TextEditingController();
    final path = await showDialog<String>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('New file'),
        content: TextField(
          controller: controller,
          autofocus: true,
          decoration: const InputDecoration(labelText: 'Path'),
          onSubmitted: (value) => Navigator.of(context).pop(value),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(),
            child: const Text('Cancel'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(controller.text),
            child: const Text('Create'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (path == null || path.trim().isEmpty) {
      return;
    }
    await ref.read(workspaceProvider.notifier).saveFile(path.trim(), '');
    setState(() {
      _path = path.trim();
      _editor.text = '';
    });
  }

  @override
  Widget build(BuildContext context) {
    final state = ref.watch(workspaceProvider);
    return LayoutBuilder(
      builder: (context, constraints) {
        final wide = constraints.maxWidth >= 820;
        final list = _FileList(
          files: state.files,
          selected: _path,
          onSelected: _open,
          onNew: _newFile,
          onDelete: (path) async {
            await ref.read(workspaceProvider.notifier).deleteFile(path);
            if (_path == path) {
              setState(() {
                _path = null;
                _editor.text = '';
              });
            }
          },
        );
        final editor = _FileEditor(
          path: _path,
          controller: _editor,
          truncated: state.fileTruncated,
          onSave: _save,
        );
        if (wide) {
          return Row(
            children: [
              SizedBox(width: 300, child: list),
              const VerticalDivider(width: 1),
              Expanded(child: editor),
            ],
          );
        }
        return Column(
          children: [
            SizedBox(height: constraints.maxHeight * 0.4, child: list),
            const Divider(height: 1),
            Expanded(child: editor),
          ],
        );
      },
    );
  }
}

class _FileList extends StatelessWidget {
  const _FileList({
    required this.files,
    required this.selected,
    required this.onSelected,
    required this.onNew,
    required this.onDelete,
  });

  final List<WorkspaceFileEntry> files;
  final String? selected;
  final ValueChanged<WorkspaceFileEntry> onSelected;
  final VoidCallback onNew;
  final ValueChanged<String> onDelete;

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.xs),
          child: Row(
            children: [
              Text('Files', style: Theme.of(context).textTheme.titleMedium),
              const Spacer(),
              IconButton(
                onPressed: onNew,
                icon: const Icon(Icons.note_add_outlined),
                tooltip: 'New file',
              ),
            ],
          ),
        ),
        Expanded(
          child: files.isEmpty
              ? Center(
                  child: Text(
                    'No files',
                    style: Theme.of(context).textTheme.bodySmall,
                  ),
                )
              : ListView.builder(
                  itemCount: files.length,
                  itemBuilder: (context, index) {
                    final entry = files[index];
                    final isDirectory = entry.kind == 'dir';
                    return ListTile(
                      dense: true,
                      selected: entry.path == selected,
                      leading: Icon(
                        isDirectory
                            ? Icons.folder_outlined
                            : Icons.description_outlined,
                      ),
                      title: Text(
                        entry.path,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      trailing: isDirectory
                          ? null
                          : IconButton(
                              tooltip: 'Delete file',
                              icon: const Icon(Icons.delete_outline, size: 18),
                              onPressed: () => onDelete(entry.path),
                            ),
                      onTap: isDirectory ? null : () => onSelected(entry),
                    );
                  },
                ),
        ),
      ],
    );
  }
}

class _FileEditor extends StatelessWidget {
  const _FileEditor({
    required this.path,
    required this.controller,
    required this.truncated,
    required this.onSave,
  });

  final String? path;
  final TextEditingController controller;
  final bool truncated;
  final VoidCallback onSave;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    if (path == null) {
      return Center(
        child: Text(
          'Select a file to edit.',
          style: theme.textTheme.bodyMedium,
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.all(ViraSpacing.xs),
          child: Row(
            children: [
              Expanded(child: Text(path!, style: theme.textTheme.titleMedium)),
              if (truncated)
                Text(
                  'truncated',
                  style: theme.textTheme.labelSmall?.copyWith(
                    color: theme.colorScheme.error,
                  ),
                ),
              const SizedBox(width: ViraSpacing.xs),
              FilledButton(onPressed: onSave, child: const Text('Save')),
            ],
          ),
        ),
        Expanded(
          child: Padding(
            padding: const EdgeInsets.all(ViraSpacing.xs),
            child: TextField(
              controller: controller,
              expands: true,
              maxLines: null,
              textAlignVertical: TextAlignVertical.top,
              style: theme.textTheme.bodyMedium?.copyWith(
                fontFamily: 'monospace',
              ),
              decoration: const InputDecoration(
                alignLabelWithHint: true,
                hintText: 'File content',
              ),
            ),
          ),
        ),
      ],
    );
  }
}
