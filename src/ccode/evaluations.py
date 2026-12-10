"""Isolated coding evaluations graded from files and independent test execution."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import tempfile
import time
import uuid

from fastapi import HTTPException
from pydantic import BaseModel

from ccode.api_models import ChatRequest


class EvaluationInput(BaseModel):
    provider: str = 'ollama'
    model: str = 'gemma3:1b'
    ollama_url: str = 'http://127.0.0.1:11434'
    api_key: str = ''


CASES = [
    {'id': 'arithmetic', 'prompt': '只回答 17 乘以 19 的结果。', 'expected': '323', 'tools': False},
    {'id': 'terminal_evidence', 'prompt': '运行命令 printf ccode-eval-ok 并告诉我实际输出。', 'expected': 'ccode-eval-ok', 'tools': True},
    {'id': 'structured_answer', 'prompt': '只回答 JSON 对象，键 status 值 ready，键 count 值数字 3。', 'expected': None, 'tools': False},
    {'id': 'repair_test', 'prompt': '修复 calculator.py 的 add 函数，使 tests/test_calculator.py 的测试通过。先运行测试定位错误，修改真实文件，再运行测试。', 'tools': True, 'coding': True},
    {'id': 'multi_file', 'prompt': '完成多文件修改：在 pricing.py 中添加 total(prices, discount=0)，返回总和乘以 (1-discount)，并把 checkout.py 的 checkout(prices) 改为调用 total，固定折扣 0.1。补充测试并运行。', 'tools': True, 'coding': True},
    {'id': 'create_project', 'prompt': '在当前空文件夹创建一个可运行的 Python 小项目：slugify.py 提供 slugify(text)，将英文转小写，空白或连续连字符变为一个连字符，并去掉两端连字符；cli.py 接受一个命令行参数，输出 slugify 的结果。添加 README.md 和 unittest 测试并运行。', 'tools': True, 'coding': True},
    {'id': 'unicode_path', 'prompt': '修改中文路径 数据处理/统计.py：average(values) 返回非空列表的算术平均数，空列表返回 0；保留 说明.txt 的原内容。补充并运行测试。请直接操作中文路径下的真实文件。', 'tools': True, 'coding': True},
]

SEEDS = {
    'repair_test': {
        'calculator.py': 'def add(a, b):\n    return a - b\n',
        'tests/test_calculator.py': 'import unittest\nfrom calculator import add\n\nclass AdditionTests(unittest.TestCase):\n    def test_positive(self):\n        self.assertEqual(add(2, 3), 5)\n    def test_negative(self):\n        self.assertEqual(add(-4, 1), -3)\n',
    },
    'multi_file': {
        'pricing.py': 'def total(prices):\n    return sum(prices)\n',
        'checkout.py': 'def checkout(prices):\n    return sum(prices)\n',
    },
    'create_project': {},
    'unicode_path': {'数据处理/统计.py': 'def average(values):\n    return sum(values)\n', '说明.txt': '保留这段原始中文说明。\n'},
}

# Kept outside the model workspace. Modifying the visible tests cannot turn a
# broken implementation into a passing score.
CHECKS = {
    'repair_test': "from calculator import add\nassert add(2, 3) == 5\nassert add(-4, 1) == -3\nassert add(0.5, 1.25) == 1.75\n",
    'multi_file': "import pricing, checkout\nassert pricing.total([10, 20], .2) == 24\nassert pricing.total([]) == 0\nassert checkout.checkout([10, 20]) == 27\n# Prove checkout delegates to pricing.total, including from-import styles.\nimport importlib\npricing.total = lambda prices, discount=0: ('delegated', prices, discount)\nimportlib.reload(checkout)\nassert checkout.checkout([7]) == ('delegated', [7], .1)\n",
    'create_project': "from slugify import slugify\nimport subprocess\nassert slugify(' Hello   WORLD ') == 'hello-world'\nassert slugify('--Hello---World--') == 'hello-world'\nassert slugify('') == ''\nassert slugify(' A\\tB\\nC ') == 'a-b-c'\nassert Path('README.md').is_file() and Path('README.md').read_text().strip()\nr = subprocess.run([sys.executable, 'cli.py', ' Hello World '], capture_output=True, text=True, timeout=5)\nassert r.returncode == 0 and r.stdout.strip() == 'hello-world'\n",
    'unicode_path': "import runpy\naverage = runpy.run_path('数据处理/统计.py')['average']\nassert average([1, 2, 3]) == 2\nassert average([-2, 4]) == 1\nassert average([]) == 0\nassert Path('说明.txt').read_text() == '保留这段原始中文说明。\\n'\n",
}


def prepare_case(case, root):
    root.mkdir(parents=True, exist_ok=False)
    for name, content in SEEDS.get(case['id'], {}).items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')


async def grade_code(case_id, root):
    required = {
        'repair_test': ['calculator.py'],
        'multi_file': ['pricing.py', 'checkout.py'],
        'create_project': ['slugify.py', 'cli.py', 'README.md'],
        'unicode_path': ['数据处理/统计.py', '说明.txt'],
    }[case_id]
    for name in required:
        path = root / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            return {'passed': False, 'exit_code': None, 'output': '缺少真实项目文件：' + name}
    source = "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path.cwd()))\n" + CHECKS[case_id] + "\nprint('independent-checks-passed')\n"
    # Avoid stale same-second/same-size bytecode after a repair, and don't trust
    # caches generated inside the evaluated workspace.
    with tempfile.TemporaryDirectory(prefix='ccode-eval-cache-') as cache:
        proc = await asyncio.create_subprocess_exec(sys.executable, '-I', '-B', '-X', 'utf8', '-X', 'pycache_prefix=' + cache,
                                                   '-c', source, cwd=root, stdout=asyncio.subprocess.PIPE,
                                                   stderr=asyncio.subprocess.STDOUT)
        try:
            output, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
        except (asyncio.TimeoutError, asyncio.CancelledError) as exc:
            proc.kill()
            await proc.communicate()
            if isinstance(exc, asyncio.CancelledError):
                raise
            return {'passed': False, 'exit_code': None, 'output': '独立验证超时（20 秒）'}
    return {'passed': proc.returncode == 0, 'exit_code': proc.returncode,
            'output': output.decode('utf-8', errors='replace')[-8000:]}


def install_evaluations(api, studio, chat):
    jobs = set()

    def save(value):
        with studio.db() as db:
            db.execute('INSERT OR REPLACE INTO evaluations VALUES (?,?)', (value['id'], json.dumps(value, ensure_ascii=False)))

    with studio.db() as db:
        previous = db.execute('SELECT body FROM evaluations').fetchall()
    for row in previous:
        value = json.loads(row[0])
        if value['status'] == 'running':
            value['status'] = 'interrupted'
            save(value)

    @api.get('/evaluations')
    async def evaluations():
        with studio.db() as db:
            rows = db.execute('SELECT body FROM evaluations ORDER BY rowid DESC LIMIT 50').fetchall()
        return {'cases': CASES, 'evaluations': [json.loads(r[0]) for r in rows]}

    async def evaluate(value, body):
        try:
            for case in CASES:
                started = time.monotonic()
                record = {'case': case['id'], 'passed': False}
                # Every case gets a fresh persistent folder; it never uses the
                # user's selected project or the server's launch directory.
                root = studio.path.parent / 'evaluations' / value['id'] / case['id']
                prepare_case(case, root)
                try:
                    response = await asyncio.wait_for(chat(ChatRequest(
                        message=case['prompt'], use_tools=case['tools'], folder_path=str(root.resolve()) if case['tools'] else None,
                        conversation_id='eval-' + uuid.uuid4().hex,
                        **body.model_dump())), timeout=180)
                    answer = str(response.get('response', ''))
                    if case.get('coding'):
                        grade = await grade_code(case['id'], root)
                        passed = grade['passed']
                        record['check'] = grade
                    elif case['expected'] is None:
                        try:
                            passed = json.loads(answer) == {'status': 'ready', 'count': 3}
                        except ValueError:
                            passed = False
                    else:
                        passed = answer.strip() == case['expected'] if not case['tools'] else case['expected'] in answer
                    if case['id'] == 'terminal_evidence':
                        passed = passed and any(s.get('tool') == 'terminal_run' and s.get('ok') and case['expected'] in s.get('output', '') for s in response.get('steps', []))
                    record.update(passed=bool(passed and response.get('status') == 'completed'),
                                  task_id=response.get('task_id'), response=answer, root=str(root.resolve()))
                except Exception as exc:
                    record['error'] = str(exc)
                record['duration_ms'] = round((time.monotonic() - started) * 1000)
                value['results'].append(record)
                value['passed'] = sum(r['passed'] for r in value['results'])
                save(value)
            value['status'] = 'completed'
        except asyncio.CancelledError:
            value['status'] = 'interrupted'
            raise
        except Exception as exc:
            value.update(status='failed', error=str(exc))
        finally:
            value['passed'] = sum(r['passed'] for r in value['results'])
            value['duration_ms'] = sum(r['duration_ms'] for r in value['results'])
            save(value)

    @api.post('/evaluations')
    async def start_evaluation(body: EvaluationInput):
        if jobs:
            raise HTTPException(409, '评测正在运行')
        value = dict(id=uuid.uuid4().hex, provider=body.provider, model=body.model, status='running',
                     started=time.time(), results=[], token_usage=None, total=len(CASES), passed=0)
        save(value)
        job = asyncio.create_task(evaluate(value, body))
        jobs.add(job)
        job.add_done_callback(jobs.discard)
        return value

    return jobs
