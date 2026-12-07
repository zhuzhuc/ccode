import asyncio
import time

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from ccode.evaluations import CASES, prepare_case, grade_code, install_evaluations
from ccode.task_studio import TaskStudio


def test_coding_grader_rejects_claims_and_checks_real_behavior(tmp_path):
    root = tmp_path / 'repair'
    prepare_case(next(c for c in CASES if c['id'] == 'repair_test'), root)
    assert not asyncio.run(grade_code('repair_test', root))['passed']
    # Changing the visible tests cannot fool the independent grader.
    (root / 'tests/test_calculator.py').write_text('')
    assert not asyncio.run(grade_code('repair_test', root))['passed']
    (root / 'calculator.py').write_text('def add(a, b):\n    return a + b\n')
    assert asyncio.run(grade_code('repair_test', root))['passed']


def test_coding_cases_cover_multiple_files_and_chinese_paths(tmp_path):
    multi = tmp_path / 'multi'
    prepare_case(next(c for c in CASES if c['id'] == 'multi_file'), multi)
    (multi / 'pricing.py').write_text('def total(prices, discount=0):\n    return sum(prices) * (1-discount)\n')
    # One correct file is insufficient for a multi-file task.
    assert not asyncio.run(grade_code('multi_file', multi))['passed']
    (multi / 'checkout.py').write_text('from pricing import total\ndef checkout(prices):\n    return total(prices, .1)\n')
    assert asyncio.run(grade_code('multi_file', multi))['passed']
    root = tmp_path / '中文项目'
    prepare_case(next(c for c in CASES if c['id'] == 'unicode_path'), root)
    assert not asyncio.run(grade_code('unicode_path', root))['passed']
    (root / '数据处理/统计.py').write_text('def average(values):\n    return sum(values) / len(values) if values else 0\n')
    assert asyncio.run(grade_code('unicode_path', root))['passed']
    (root / '说明.txt').write_text('incorrect overwrite')
    assert not asyncio.run(grade_code('unicode_path', root))['passed']


def test_create_project_requires_working_cli_and_readme(tmp_path):
    root = tmp_path / 'new'
    prepare_case(next(c for c in CASES if c['id'] == 'create_project'), root)
    assert not asyncio.run(grade_code('create_project', root))['passed']
    (root / 'slugify.py').write_text("import re\ndef slugify(text):\n    return re.sub(r'[\\s-]+', '-', text.lower()).strip('-')\n")
    (root / 'cli.py').write_text('import sys\nfrom slugify import slugify\nprint(slugify(sys.argv[1]))\n')
    (root / 'README.md').write_text('python cli.py "Hello world"')
    assert asyncio.run(grade_code('create_project', root))['passed']


def test_evaluation_runner_uses_isolated_folders_and_persists_evidence(tmp_path):
    seen = []
    async def fake_chat(request):
        seen.append(request)
        # Deliberate false claim: no filesystem changes made by the model.
        return {'response': '全部修改完成，测试已通过。', 'status': 'completed'}
    store = TaskStudio(tmp_path / 'data/studio.sqlite3')
    api = APIRouter(prefix='/api/studio')
    install_evaluations(api, store, fake_chat)
    app = FastAPI()
    app.include_router(api)
    with TestClient(app) as client:
        run = client.post('/api/studio/evaluations', json={'model': 'fake'}).json()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            value = client.get('/api/studio/evaluations').json()['evaluations'][0]
            if value['status'] != 'running':
                break
            time.sleep(.02)
        assert value['status'] == 'completed'
        assert value['total'] == 7 and value['passed'] == 0
        assert len({r.conversation_id for r in seen}) == 7
        for request in seen:
            if request.use_tools:
                assert str(tmp_path / 'data/evaluations' / run['id']) in request.folder_path
        checks = [r['check'] for r in value['results'] if 'check' in r]
        assert len(checks) == 4 and all(not c['passed'] for c in checks)
