# -*- coding: utf-8 -*-
"""H21b 根因：HTTPServer 构造时 server_bind() 里 socket.getfqdn(host) 会做反解，
Windows 上实测卡 5.8 秒（冷启动 9.8s 的大头）。这里跳过 getfqdn：

- 只绑 127.0.0.1，server_name 用 host 字符串即可（我们没有基于它做虚拟主机）
- 页面就绪时间从 ~5.9s 降到 ~0.1s
"""

import socketserver
from http.server import ThreadingHTTPServer


class FastThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer，但 server_bind 不做 getfqdn。"""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = host
        self.server_port = port
