import 'package:material_ui/material_ui.dart';

import '../core/look.dart';
import '../ui/kit.dart';

/// Placeholder until `server/agents.py` exists. See docs/STATUS.md.
class AgentView extends StatelessWidget {
  const AgentView({super.key});
  @override
  Widget build(BuildContext context) => Center(
        child: Glass(
          child: Text('Hermes chat is coming next',
              style: TextStyle(color: AppTheme.of(context).dim, fontSize: 18)),
        ),
      );
}
