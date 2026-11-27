import argparse
import os
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn
import httpx

from .app import create_app
from .storage import digest


def main():
    parser = argparse.ArgumentParser(description="陪伴 APP 本机后台")
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true', help='在本机浏览器打开管理页面')
    parser.add_argument('--data-dir', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    app = create_app(args.data_dir)
    if args.open:
        url = f'http://127.0.0.1:{args.port}/admin#' + app.state.settings.admin_token
        expected = digest(app.state.settings.identity["account_id"].encode())[:16]
        def is_our_server():
            try:
                answer = httpx.get(f'http://127.0.0.1:{args.port}/health', timeout=1, trust_env=False)
                return answer.is_success and answer.json().get('instance') == expected
            except Exception:
                return False
        if is_our_server():
            app.state.archive.db.close()
            webbrowser.open(url)
            return
        def open_when_ready():
            for _ in range(20):
                if is_our_server():
                    webbrowser.open(url)
                    return
                time.sleep(.5)
        threading.Thread(target=open_when_ready, daemon=True).start()
    print(f'陪伴后台：本机管理 http://127.0.0.1:{args.port}/admin（使用 --open 自动登录）')
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, proxy_headers=False,
                ws_max_size=100000, timeout_keep_alive=15, log_level="warning")


if __name__ == '__main__':
    main()
