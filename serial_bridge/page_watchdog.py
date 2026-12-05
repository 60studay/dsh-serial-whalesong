# -*- coding: utf-8 -*-
"""B5：僵尸页面自探端口。

页面主循环起一条线程，每 5 秒探一次自己（/status）；连续 2 次探不通就认定
"进程活着但服务死了"，主动 shutdown 并让 serve() 的 finally 清掉实例文件。
"""
import threading
import time
import urllib.error
import urllib.request

INTERVAL_S = 5.0
MISSES = 3


def _alive(port):
    """True=活着（含超时/忙）；只有连接被拒绝才判定服务已死。"""
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/status" % int(port),
                                    timeout=3.0) as resp:
            return resp.status == 200
    except urllib.error.HTTPError:
        return True          # 服务在，只是这个请求出错
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        return not isinstance(reason, ConnectionRefusedError)
    except ConnectionRefusedError:
        return False
    except Exception:
        return True          # 超时/忙：别误杀


def start(port, on_dead, interval=INTERVAL_S, misses=MISSES):
    """起一条守护线程；连续 misses 次探不通就调 on_dead()。"""
    def loop():
        bad = 0
        while True:
            time.sleep(interval)
            if _alive(port):
                bad = 0
                continue
            bad += 1
            if bad >= misses:
                try:
                    on_dead("自探端口 %d 连续 %d 次失败" % (int(port), bad))
                except Exception:
                    pass
                return

    thread = threading.Thread(target=loop, name="page-watchdog", daemon=True)
    thread.start()
    return thread


def guard_page(port, shutdown_event, httpd, logger=None):
    """页面用：探不到端口就让 serve() 收场（实例文件由 finally 清）。"""
    import sys

    def on_dead(why):
        if logger is not None:
            try:
                logger.append("SYSTEM", why)
            except Exception:
                pass
        print(why, "-> 页面自探失败，主动退出", file=sys.stderr)
        try:
            sys.stderr.flush()
        except Exception:
            pass
        shutdown_event.set()
        try:
            httpd.shutdown()
        except Exception:
            pass

    return start(port, on_dead)
