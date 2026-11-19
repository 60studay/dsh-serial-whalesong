# -*- coding: utf-8 -*-
"""保留策略接口（其他设置弹窗）：usage / run / drop_theme。"""


from .listen_api import ListenMixin  # noqa: F401  (re-export)


class RetentionMixin(object):
    def retention(self, body):
        from .. import retention

        root = self.paths["runtime_root"]
        action = str((body or {}).get("action") or "usage")
        if action == "run":
            result = retention.run(root)
            return {"ok": True, "line": retention._retention_line(result),
                    "result": result, "usage": retention.usage(root),
                    "settings": retention.settings(self.paths)}
        if action == "budget_reset":
            from .. import budget
            return {"ok": True, "budget": budget.reset(root)}
        if action == "drop_theme":
            removed = 0
            import os
            folder = os.path.join(root, "theme")
            if os.path.isdir(folder):
                for name in os.listdir(folder):
                    full = os.path.join(folder, name)
                    try:
                        if os.path.isfile(full):
                            os.remove(full)
                            removed += 1
                    except OSError:
                        pass
            return {"ok": True, "removed": removed, "usage": retention.usage(root)}
        from .. import budget as _budget
        return {"ok": True, "usage": retention.usage(root),
                "budget": _budget.status(root),
                "settings": retention.settings(self.paths),
                "warn": retention.warn_line(retention.usage(root),
                                            retention.settings(self.paths))}
