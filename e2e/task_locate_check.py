#!/usr/bin/env python3
"""E2E check for inline task locating: scroll, highlight, auto-expand.

Synthetic session with an Agent card and 40 filler messages after it, so the
card starts off-screen. `/api/agents/running` is overridden in-page to report a
running task, making the inline TaskMonitor show a 定位 button. Clicking it must
scroll the card into view, highlight it, and expand its folded body.

    python e2e/task_locate_check.py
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
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

ROOT = Path(__file__).resolve().parent.parent
PORT = 4796
BASE = f'http://127.0.0.1:{PORT}'
WEB_PORT = 4714
WEB_BASE = f'http://127.0.0.1:{WEB_PORT}'
SESSION_ID = 'task-locate-0001'
PROJECT_ID = 'e2e-task-project'
CWD = '/tmp/e2e-task-project'
TASK_ID = 'e2e-subagent-42'
TOOL_USE_ID = 'tool-task-42'


def build_conversation(directory: Path) -> None:
    project = directory / PROJECT_ID
    project.mkdir(parents=True, exist_ok=True)
    lines = [
        {'type': 'user', 'message': {'id': 'u0', 'content': [{'type': 'text', 'text': 'start a subagent'}]}, 'cwd': CWD, 'timestamp': '2025-01-01T00:00:00.000Z'},
        {'type': 'assistant', 'message': {'id': 'a1', 'content': [
            {'type': 'tool_use', 'id': TOOL_USE_ID, 'name': 'Agent',
             'input': {'description': 'E2E subagent task', 'subagent_type': 'Explore'}},
        ]}, 'cwd': CWD, 'timestamp': '2025-01-01T00:00:01.000Z'},
        {'type': 'user', 'message': {'id': 'u1', 'content': [
            {'type': 'tool_result', 'tool_use_id': TOOL_USE_ID, 'content': 'done'},
        ]}, 'cwd': CWD, 'timestamp': '2025-01-01T00:00:02.000Z'},
    ]
    for i in range(40):
        lines.append({'type': 'assistant', 'message': {'id': f'filler{i}', 'content': [
            {'type': 'text', 'text': f'filler message {i} ' + 'x' * 120},
        ]}, 'cwd': CWD, 'timestamp': f'2025-01-01T00:01:{i:02d}.000Z'})
    (project / f'{SESSION_ID}.jsonl').write_text(
        '\n'.join(json.dumps(x) for x in lines) + '\n', encoding='utf-8')

    sub = project / SESSION_ID / 'subagents'
    sub.mkdir(parents=True, exist_ok=True)
    (sub / f'agent-{TASK_ID}.meta.json').write_text(json.dumps({
        'agentType': 'Explore', 'description': 'E2E subagent task',
        'toolUseId': TOOL_USE_ID, 'finished': True,
    }), encoding='utf-8')
    (sub / f'agent-{TASK_ID}.jsonl').write_text(json.dumps({
        'type': 'assistant', 'message': {'id': 'sub1', 'content': [{'type': 'text', 'text': 'subagent did work'}]},
        'cwd': CWD, 'timestamp': '2025-01-01T00:00:01.500Z',
    }) + '\n', encoding='utf-8')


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
    tmp = Path(tempfile.mkdtemp(prefix='agentui-task-locate-'))
    home = tmp / 'home'; home.mkdir()
    claude = tmp / 'claude-projects'; build_conversation(claude)
    env = os.environ.copy()
    env.update({
        'HOME': str(home), 'AGENT_UI_CLAUDE_PROJECTS': str(claude),
        'AGENT_UI_PORT': str(PORT), 'AGENT_UI_HOST': '127.0.0.1',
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

        # Override runningSessions so the inline TaskMonitor has a task to show.
        fake_running = {'sessions': [{
            'sessionId': SESSION_ID, 'root': CWD, 'agent': 'claude', 'busy': True,
            'tasks': [{
                'taskId': TASK_ID, 'toolUseId': TOOL_USE_ID, 'status': 'running',
                'description': 'E2E subagent task', 'subagentType': 'Explore',
                'taskType': 'local_agent', 'startedAt': int(time.time() * 1000),
            }],
        }]}
        driver.execute_script("""
            (() => {
                const orig = window.fetch.bind(window);
                const fake = %s;
                window.fetch = (url, opts) => {
                    if (typeof url === 'string' && url.includes('/api/agents/running')) {
                        return Promise.resolve(new Response(JSON.stringify(fake), {
                            status: 200, headers: {'Content-Type': 'application/json'},
                        }));
                    }
                    return orig(url, opts);
                };
            })();
        """ % json.dumps(fake_running))

        # Open the synthetic session.
        WebDriverWait(driver, 20).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, '.session-row'))).click()
        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.CSS_SELECTOR, '.chat-list .chat-anchor')))
        time.sleep(3)  # TaskMonitor polls every 2s

        results = []
        def check(name, ok, detail=''):
            results.append((name, bool(ok)))
            print(('  PASS  ' if ok else '  FAIL  ') + name + ('' if not detail else '  — ' + detail), flush=True)
            if not ok:
                failures.append(name)

        locate_buttons = driver.find_elements(By.CSS_SELECTOR, '.task-monitor-actions .chip')
        check('任务面板显示定位按钮', len(locate_buttons) >= 1, f'buttons={len(locate_buttons)}')
        if not locate_buttons:
            print('task strip:', driver.execute_script(
                "const e=document.querySelector('.composer-status');return e?e.innerText.slice(0,500):'(none)'"))
            return 1

        scroll_before = driver.execute_script(
            "return document.querySelector('.chat-list').scrollTop")

        locate_buttons[0].click()
        time.sleep(0.7)

        info = driver.execute_script("""
            const list = document.querySelector('.chat-list');
            const hit = document.querySelector('.chat-anchor.chat-hit');
            if (!hit) return {hit: 0};
            const r = hit.getBoundingClientRect();
            const lr = list.getBoundingClientRect();
            return {
                hit: 1,
                scrollTop: list.scrollTop,
                inView: r.top >= lr.top - 4 && r.bottom <= lr.bottom + 4,
                folded: !!hit.closest('details:not([open])'),
                outline: getComputedStyle(hit).outlineStyle,
            };
        """)
        check('点击定位后目标卡片高亮', info.get('hit') == 1, str(info))
        if info.get('hit'):
            check('自动滚动到目标卡片', info.get('inView'),
                  f'before={scroll_before} after={info.get("scrollTop")} inView={info.get("inView")}')
            check('目标卡片已展开', not info.get('folded'), str(info))
            check('高亮有可见描边', info.get('outline') not in ('', 'none'), str(info))

        print(f'\n{len(results) - len(failures)}/{len(results)} 通过')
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
