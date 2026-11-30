// mikzfix: card "Atualização disponível / A instalar a atualização" in the left pane.
//
// The state comes from the Rust side (`mainGetCommonSync(key: 'mikzfix-update')`, JSON): the
// window checks the production manifest on mikzfix.tech at start and every ~12 h, and the
// installed service leaves a marker while it installs. Theme colours only, no native controls.

import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_hbb/common.dart';
import 'package:flutter_hbb/models/platform_model.dart';
import 'package:url_launcher/url_launcher.dart';

class MikzfixUpdateState {
  final String estado; // nenhuma | disponivel | a-instalar
  final String versao;
  final bool auto;
  final String pagina;

  const MikzfixUpdateState(this.estado, this.versao, this.auto, this.pagina);

  static const none = MikzfixUpdateState('nenhuma', '', false, '');

  static MikzfixUpdateState read() {
    try {
      final raw = bind.mainGetCommonSync(key: 'mikzfix-update');
      if (raw.isEmpty) return none;
      final m = jsonDecode(raw);
      if (m is! Map) return none;
      // The app ships in pt-PT and en only: follow the language the UI is showing.
      final en = translate('mikzfix_update_download') == 'Download';
      return MikzfixUpdateState(
        '${m['estado'] ?? 'nenhuma'}',
        '${m['versao'] ?? ''}',
        m['auto'] == true,
        '${(en ? m['pagina_en'] : m['pagina']) ?? ''}',
      );
    } catch (_) {
      return none;
    }
  }

  bool get visible =>
      versao.isNotEmpty && (estado == 'disponivel' || estado == 'a-instalar');

  @override
  bool operator ==(Object other) =>
      other is MikzfixUpdateState &&
      other.estado == estado &&
      other.versao == versao &&
      other.auto == auto &&
      other.pagina == pagina;

  @override
  int get hashCode => Object.hash(estado, versao, auto, pagina);
}

class MikzfixUpdateCard extends StatefulWidget {
  const MikzfixUpdateCard({Key? key}) : super(key: key);

  @override
  State<MikzfixUpdateCard> createState() => _MikzfixUpdateCardState();
}

class _MikzfixUpdateCardState extends State<MikzfixUpdateCard> {
  Timer? _timer;
  MikzfixUpdateState _s = MikzfixUpdateState.none;

  @override
  void initState() {
    super.initState();
    _s = MikzfixUpdateState.read();
    // Cheap: reads a cached value and, while installing, a small marker file.
    _timer = Timer.periodic(const Duration(seconds: 20), (_) {
      final s = MikzfixUpdateState.read();
      if (s != _s && mounted) setState(() => _s = s);
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!_s.visible) return const SizedBox.shrink();
    final theme = Theme.of(context);
    final small = theme.textTheme.bodySmall;
    final installing = _s.estado == 'a-instalar';
    final title = translate(
        installing ? 'mikzfix_update_installing_title' : 'mikzfix_update_title');
    final text = installing
        ? translate('mikzfix_update_installing_{${_s.versao}}')
        : _s.auto
            ? translate('mikzfix_update_auto_{${_s.versao}}')
            : translate('mikzfix_update_manual_{${_s.versao}}');
    return Container(
      margin: const EdgeInsets.only(left: 20, right: 11, top: 12),
      padding: const EdgeInsets.all(10),
      decoration: BoxDecoration(
        color: theme.cardColor,
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: theme.colorScheme.primary.withOpacity(0.5)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              if (installing)
                Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: SizedBox(
                    width: 14,
                    height: 14,
                    child: CircularProgressIndicator(
                        strokeWidth: 2, color: theme.colorScheme.primary),
                  ),
                )
              else
                Padding(
                  padding: const EdgeInsets.only(right: 6),
                  child: Icon(Icons.system_update_alt,
                      size: 16, color: theme.colorScheme.primary),
                ),
              Expanded(
                child: Text(title,
                    style: theme.textTheme.titleSmall
                        ?.copyWith(fontWeight: FontWeight.w600)),
              ),
            ],
          ),
          const SizedBox(height: 4),
          Opacity(opacity: 0.8, child: Text(text, style: small)),
          if (!installing && !_s.auto && _s.pagina.isNotEmpty) ...[
            const SizedBox(height: 8),
            Align(
              alignment: Alignment.centerLeft,
              child: _LinkButton(
                label: translate('mikzfix_update_download'),
                onTap: () => launchUrl(Uri.parse(_s.pagina)),
              ),
            ),
          ],
        ],
      ),
    );
  }
}

/// Small filled button in the theme colour (our own, not a platform control).
class _LinkButton extends StatelessWidget {
  final String label;
  final VoidCallback onTap;
  const _LinkButton({required this.label, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return MouseRegion(
      cursor: SystemMouseCursors.click,
      child: GestureDetector(
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
          decoration: BoxDecoration(
            color: theme.colorScheme.primary,
            borderRadius: BorderRadius.circular(6),
          ),
          child: Text(label,
              style: const TextStyle(
                  color: Colors.white,
                  fontSize: 12,
                  fontWeight: FontWeight.w600)),
        ),
      ),
    );
  }
}
