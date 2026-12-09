#!/usr/bin/env python3
"""E2E check for chat search: persistent highlight, text marks, auto-expand.

Runs against a throwaway service with a synthetic conversation, so no real
session or token is touched. Verifies:

1. A search hit keeps its `.find-hit` highlight while the find box stays open.
2. The matched words are wrapped in `<mark class="find-mark">` inside the card.
3. The highlight survives beyond the old flash window.
4. Editing the query or closing the find box clears the highlight and marks.
5. A hit inside a collapsed tool card expands the card.

    python e2e/chat_find_highlight_check.py

Requires selenium + Chrome (see e2e/requirements.txt).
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
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parent.parent
PORT = 4799
BASE = f'http://127.0.0.1:{PORT}'
WEB_PORT = 4713
WEB_BASE = f'http://127.0.0.1:{WEB_PORT}'
SESSION_ID = 'e2e-find-highlight-0001'
PROJECT_ID = 'e2e-find-project'
CWD = '/tmp/e2e-find-project'
NEEDLE = 'NEEDLEUNIQUE42'
LONG_PREFIX = 'start-of-a-very-long-message ' * 60


def build_conversation(directory: Path) -> None:
    project = directory / PROJECT_ID
    project.mkdir(parents=True, exist_ok=True)
    lines = [
        {'type': 'user', 'message': {'id': 'u1', 'content': [{'type': 'text', 'text': 'first message'}]}, 'cwd': CWD},
        {'type': 'assistant', 'message': {'id': 'a1', 'content': [
            {'type': 'text', 'text': LONG_PREFIX + NEEDLE + ' end-of-message'},
        ]}, 'cwd': CWD},
        {'type': 'assistant', 'message': {'id': 'a2', 'content': [
            {'type': 'tool_use', 'id': 'tool-find-1', 'name': 'Bash',
             'input': {'command': 'echo ' + NEEDLE}},
        ]}, 'cwd': CWD},
        {'type': 'user', 'message': {'id': 'u2', 'content': [
            {'type': 'tool_result', 'tool_use_id': 'tool-find-1', 'content': 'done'},
        ]}, 'cwd': CWD},
    ]
    (project / f'{SESSION_ID}.jsonl').write_text(
        '\n'.join(json.dumps(line, ensure_ascii=False) for line in lines) + '\n',
        encoding='utf-8',
    )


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


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix='agentui-find-e2e-'))
    home = tmp / 'home'
    home.mkdir()
    claude_projects = tmp / 'claude-projects'
    build_conversation(claude_projects)

    env = os.environ.copy()
    env.update({
        'HOME': str(home),
        'AGENT_UI_CLAUDE_PROJECTS': str(claude_projects),
        'AGENT_UI_PORT': str(PORT),
        'AGENT_UI_HOST': '127.0.0.1',
        # Skip the login form entirely.
        'AGENT_UI_ADMIN_USER': 'e2e',
        'AGENT_UI_ADMIN_PASSWORD': 'e2epassword',
    })
    log = (tmp / 'server.log').open('w', encoding='utf-8')
    server = subprocess.Popen(
        ['npx', 'tsx', 'server/index.ts'], cwd=ROOT, env=env,
        stdout=log, stderr=subprocess.STDOUT,
    )
    vite_env = env.copy()
    vite_env['AGENT_UI_ORIGIN'] = BASE
    web_log = (tmp / 'vite.log').open('w', encoding='utf-8')
    web = subprocess.Popen(
        ['npx', 'vite', '--port', str(WEB_PORT), '--strictPort'], cwd=ROOT, env=vite_env,
        stdout=web_log, stderr=subprocess.STDOUT,
    )
    driver = None
    failures = []
    try:
        if not _wait_port(PORT):
            print('FAIL server did not start; log:\n' + (tmp / 'server.log').read_text(encoding='utf-8')[-2000:])
            return 1
        if not _wait_port(WEB_PORT):
            print('FAIL vite did not start; log:\n' + (tmp / 'vite.log').read_text(encoding='utf-8')[-2000:])
            return 1

        options = Options()
        options.add_argument('--headless=new')
        options.add_argument('--window-size=1440,960')
        options.add_argument('--disable-gpu')
        options.add_argument('--no-sandbox')
        driver = webdriver.Chrome(options=options)
        driver.get(WEB_BASE)
        time.sleep(2.5)
        # Log in if the setup env did not take effect.
        if driver.find_elements(By.CSS_SELECTOR, '#auth-password'):
            driver.find_element(By.CSS_SELECTOR, '#auth-username').send_keys('e2e')
            driver.find_element(By.CSS_SELECTOR, '#auth-password').send_keys('e2epassword')
            driver.find_element(By.CSS_SELECTOR, 'button[type=submit]').click()
            time.sleep(2)

        session_button = WebDriverWait(driver, 20).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, '.session-row'))
        )
        session_button.click()
        WebDriverWait(driver, 20).until(EC.presence_of_element_located((By.CSS_SELECTOR, '.chat-list .chat-anchor')))

        results = []

        def check(name: str, ok: bool, detail: str = '') -> None:
            results.append((name, bool(ok), detail))
            print(('  PASS  ' if ok else '  FAIL  ') + name + ('' if not detail else '  — ' + detail), flush=True)
            if not ok:
                failures.append(name)

        # Open find and search.
        driver.execute_script(
            "const el = document.querySelector('.chat');"
            "el.dispatchEvent(new KeyboardEvent('keydown', {key:'f', ctrlKey:true, bubbles:true}));"
        )
        find = WebDriverWait(driver, 10).until(EC.presence_of_element_located((By.CSS_SELECTOR, '.chat-find input')))
        find.send_keys(NEEDLE)
        WebDriverWait(driver, 10).until(
            lambda d: any(
                el.text.strip() not in ('', '…')
                for el in d.find_elements(By.CSS_SELECTOR, '.chat-find-count')
            )
        )
        find.send_keys(Keys.ENTER)
        time.sleep(0.6)

        def hit_info():
            return driver.execute_script("""
                const nodes = [...document.querySelectorAll('.chat-anchor.find-hit')];
                return {
                    count: nodes.length,
                    marks: document.querySelectorAll('.chat-anchor.find-hit mark.find-mark').length,
                    markText: [...document.querySelectorAll('.chat-anchor.find-hit mark.find-mark')]
                        .map(m => m.textContent).join('|'),
                    foldedAncestors: nodes.filter(n => {
                        let p = n.parentElement;
                        while (p) {
                            if (p.tagName === 'DETAILS' && !p.open) return true;
                            p = p.parentElement;
                        }
                        return false;
                    }).length,
                    outline: nodes.length ? getComputedStyle(nodes[0]).outlineStyle : '',
                };
            """)

        info = hit_info()
        check('搜索命中出现持久高亮', info['count'] >= 1, str(info))
        check('具体匹配词被 <mark> 标出', info['marks'] >= 1 and NEEDLE in info['markText'], str(info))
        check('高亮容器未被折叠', info['foldedAncestors'] == 0, str(info))
        check('高亮有可见描边', info['outline'] not in ('', 'none'), str(info))

        # Survive past the old flash window.
        time.sleep(5)
        check('高亮超过 5 秒仍存在', hit_info()['count'] >= 1, str(hit_info()))

        # Editing the query clears both highlight and marks.
        find.send_keys('X')
        time.sleep(0.5)
        cleared = hit_info()
        check('修改查询后清除高亮与标记', cleared['count'] == 0 and cleared['marks'] == 0, str(cleared))

        # Re-search, then close: must clear again.
        find.clear()
        find.send_keys(NEEDLE)
        time.sleep(0.6)
        find.send_keys(Keys.ENTER)
        time.sleep(0.4)
        check('再次搜索可重新高亮并标词', hit_info()['count'] >= 1 and hit_info()['marks'] >= 1, str(hit_info()))
        find.send_keys(Keys.ESCAPE)
        time.sleep(0.3)
        cleared = hit_info()
        check('关闭搜索框后清除高亮与标记', cleared['count'] == 0 and cleared['marks'] == 0, str(cleared))

        passed = len(results) - len(failures)
        print(f'\n{passed}/{len(results)} 通过')
        return 1 if failures else 0
    finally:
        if driver:
            driver.quit()
        server.terminate()
        web.terminate()
        for proc in (server, web):
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        log.close()
        web_log.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
