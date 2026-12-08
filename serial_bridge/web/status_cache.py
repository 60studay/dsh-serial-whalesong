# -*- coding: utf-8 -*-
"""H31-b：/status 的快照缓存（从 status.py 抽出来，避免主文件继续涨）。

请求路径只回缓存；过期了在后台单飞重算（补采占口时算一次要 0.3~2s）。
少数“点一下就要立刻看到”的字段在 status() 里覆盖成实时值：
控制权 / watch / 定时发送计数 / 补采状态。
"""

import time

from ..swallow import swallow


class StatusCacheMixin(object):
    STATUS_STALE_S = 0.5

    def status(self):
        """H31-b：/status 只回缓存快照，请求路径上不等串口。

        stale-while-revalidate：第一次同步算一份；之后立刻返回缓存，
        过期了就在后台单飞重算（补采占口时算一次要 0.3~2s，不能拖住请求）。
        `stale_ms` 告诉前端这份旧了多久。
        """
        snap = getattr(self, "_status_snap", None)
        now = time.time()
        if snap is None:
            value = self._status_snapshot()
            self._status_snap = (now, value)
            return value
        at, value = snap
        stale_ms = (now - at) * 1000.0
        if stale_ms > self.STATUS_STALE_S * 1000 and not getattr(self, "_status_busy", False):
            self._refresh_status_async()
        data = dict(value)
        # 少数“点一下就要立刻看到”的字段不做缓存：控制权、定时发送计数、补采状态。
        # 它们都只读状态文件（毫秒级），缓存反而会让页面/自检看到上一秒的值。
        try:
            current = self.state.read()
            data["control"] = current.get("state")
            data["control_since"] = current.get("since")
            data["control_until"] = current.get("control_until")
            data["control_changed_by"] = current.get("changed_by") or ""
            data["watch"] = self.effective_watch()
        except Exception as exc:
            swallow("status.py:live-state", exc)
        autosend_alive = self._autosend_thread is not None and self._autosend_thread.is_alive()
        data["sent_count"] = self.autosend_stats.get("sent", 0)
        data["sent_skipped"] = self.autosend_stats.get("skipped", 0)
        data["avg_gap_ms"] = self.autosend_stats.get("avg_gap_ms", 0)
        data["autosend_error"] = self.autosend_stats.get("last_error", "")
        data["port_held"] = self.loop.running
        try:
            send_enabled = bool((data.get("watch") or {}).get("send_enabled"))
        except Exception:
            send_enabled = False
        data["watch_running"] = self.loop.running or (autosend_alive and send_enabled)
        try:
            from .. import polls as _polls
            state = _polls.read_state(self.paths) or {}
            data["polls"] = {
                "active": bool(state.get("active")),
                "configured_ms": state.get("configured_ms"),
                "actual_interval_ms": state.get("actual_interval_ms"),
                "avg_interval_ms": state.get("avg_interval_ms"),
                "wait_owner_ms": state.get("wait_owner_ms"),
            }
        except Exception as exc:
            swallow("status.py:live-polls", exc)
        data["stale_ms"] = round(stale_ms, 1)
        data["cached"] = True
        return data

    def _refresh_status_async(self):
        if getattr(self, "_status_busy", False):
            return
        self._status_busy = True
        try:
            import threading

            def _run():
                try:
                    self._status_snap = (time.time(), self._status_snapshot(write_timing=False))
                except Exception as exc:
                    swallow("status.py:snapshot-bg", exc)
                finally:
                    self._status_busy = False

            threading.Thread(target=_run, name="status-snapshot", daemon=True).start()
        except Exception as exc:
            swallow("status.py:snapshot-start", exc)
            self._status_busy = False

