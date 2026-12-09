#!/usr/bin/env python3
"""E2E check for session pinning: API, ordering, and persistence across reload.

Runs against a throwaway service with two synthetic sessions.

    python e2e/session_pin_check.py
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

ROOT = Path(__file__).resolve().parent.parent
PORT = 4797
BASE = f'http://127.0.0.1:{PORT}'
WEB_PORT = 4715
WEB_BASE = f'http://127.0.0.1:{WEB_PORT}'
CWD = '/tmp/e2e-pin-project'


def build_sessions(directory: Path) -> None:
    project = directory / 'e2e-pin-project'
    project.mkdir(parents=True, exist_ok=True)
    for sid, title in [('session-older', 'Older session'), ('session-newer', 'Newer session')]:
        lines = [
            {'type': 'user', 'message': {'id': 'u1', 'content': [{'type': 'text', 'text': title}]},
             'cwd': CWD, 'timestamp': '2025-01-01T00:00:00.000Z'},
            {'type': 'assistant', 'message': {'id': 'a1', 'content': [{'type': 'text', 'text': 'hi'}]},
             'cwd': CWD, 'timestamp': '2025-01-01T00:00:01.000Z'},
        ]
        (project / f'{sid}.jsonl').write_text(
            '\n'.join(json.dumps(x) for x in lines) + '\n', encoding='utf-8')
        # Make "newer" genuinely newer on disk.
        if sid == 'session-newer':
            os.utime(project / f'{sid}.jsonl', (time.time() + 10, time.time() + 10))


def _wait_port(port: int, timeout: float = 30.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=1):
                return True
        except OSError:
            pass
        time.sleep(0.3)
    return False


def api(opener, method: str, path: str, body=None):
    data = json.dumps(body).encode('utf-8') if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={'Content-Type': 'application/json'} if data else {})
    with opener.open(req) as resp:
        return json.loads(resp.read().decode('utf-8'))


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix='agentui-pin-e2e-'))
    home = tmp / 'home'
    home.mkdir()
    claude = tmp / 'claude-projects'
    build_sessions(claude)
    env = os.environ.copy()
    env.update({
        'HOME': str(home),
        'AGENT_UI_CLAUDE_PROJECTS': str(claude),
        'AGENT_UI_PORT': str(PORT),
        'AGENT_UI_HOST': '127.0.0.1',
        'AGENT_UI_ADMIN_USER': 'e2e', 'AGENT_UI_ADMIN_PASSWORD': 'e2epassword',
    })
    log = (tmp / 'server.log').open('w', encoding='utf-8')
    server = subprocess.Popen(['npx', 'tsx', 'server/index.ts'], cwd=ROOT, env=env,
                              stdout=log, stderr=subprocess.STDOUT)
    vite_env = env.copy(); vite_env['AGENT_UI_ORIGIN'] = BASE
    web_log = (tmp / 'vite.log').open('w', encoding='utf-8')
    web = subprocess.Popen(['npx', 'vite', '--port', str(WEB_PORT), '--strictPort'], cwd=ROOT,
                           env=vite_env, stdout=web_log, stderr=subprocess.STDOUT)
    driver = None
    failures = []
    try:
        if not _wait_port(PORT) or not _wait_port(WEB_PORT):
            print('FAIL services did not start')
            print((tmp / 'server.log').read_text()[-2000:])
            return 1

        # API check with an authenticated opener.
        jar = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        api(opener, 'POST', '/api/auth/login', {'username': 'e2e', 'password': 'e2epassword'})
        before = api(opener, 'GET', '/api/sessions')['sessions']
        order_before = [s['id'] for s in before]
        print('order before:', order_before)
        assert len(order_before) == 2, f'expected 2 sessions, got {order_before}'

        api(opener, 'PATCH', '/api/sessions/session-older', {'pinned': True})
        after = api(opener, 'GET', '/api/sessions')['sessions']
        order_after = [s['id'] for s in after]
        pinned = next(s for s in after if s['id'] == 'session-older')
        print('order after pin:', order_after)
        assert order_after[0] == 'session-older', f'pinned session not first: {order_after}'
        assert pinned.get('pinnedAt'), 'pinnedAt missing from API response'
        print('  PASS  pin API puts session first and returns pinnedAt')

        # UI check: visit, confirm order, reload, confirm persistence.
        options = Options()
        options.add_argument('--headless=new'); options.add_argument('--no-sandbox')
        options.add_argument('--window-size=1440,960'); options.add_argument('--disable-gpu')
        driver = webdriver.Chrome(options=options)
        driver.get(WEB_BASE); time.sleep(2.5)
        if driver.find_elements(By.CSS_SELECTOR, '#auth-password'):
            driver.find_element(By.CSS_SELECTOR, '#auth-username').send_keys('e2e')
            driver.find_element(By.CSS_SELECTOR, '#auth-password').send_keys('e2epassword')
            driver.find_element(By.CSS_SELECTOR, 'button[type=submit]').click()
            time.sleep(2)
        driver.refresh(); time.sleep(2)

        def row_order():
            return driver.execute_script(
                "return [...document.querySelectorAll('.session-row')].map(r => r.getAttribute('data-session-id') || r.innerText.slice(0,40))")

        rows = row_order()
        print('UI rows:', rows)
        first_text = driver.execute_script(
            "return document.querySelector('.session-row') ? document.querySelector('.session-row').innerText : ''")
        if 'Older session' in first_text or 'first message' in first_text:
            print('  PASS  pinned session renders first')
        else:
            print('  FAIL  pinned session not first in UI:', first_text)
            failures.append('pinned first in UI')

        driver.refresh(); time.sleep(2)
        first_text2 = driver.execute_script(
            "return document.querySelector('.session-row') ? document.querySelector('.session-row').innerText : ''")
        if 'Older session' in first_text2 or 'first message' in first_text2:
            print('  PASS  pin order survives page reload')
        else:
            print('  FAIL  pin order lost after reload:', first_text2)
            failures.append('pin persisted after reload')

        print(f'\n{2 - len(failures)}/2 UI checks passed')
        return 1 if failures else 0
    finally:
        if driver:
            driver.quit()
        for proc in (server, web):
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        log.close(); web_log.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
