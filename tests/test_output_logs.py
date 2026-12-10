import asyncio
import os
import shlex
import sys

from ccode.output_logs import OutputLogs, preview
from ccode.scope import Scope
from ccode.terminal import TerminalSession
from ccode.tools import Action, ToolRegistry, PROJECT_TOOL_ARGS, project_tool_schemas, validate_project_action


def test_unicode_pages_reconstruct_full_output_and_isolate_sessions(tmp_path):
    logs = OutputLogs(tmp_path, 'one')
    text = '开始\n' + '中间日志🙂\n' * 4000 + '最终错误\n'
    log_id = logs.save(text)
    offset = 0
    pages = []
    while True:
        page = logs.read(log_id, offset)
        assert page['ok'] and len(page['output']) <= 4200
        pages.append(page['output'])
        offset = page['next_offset']
        if offset is None:
            break
    assert ''.join(pages) == text
    assert not OutputLogs(tmp_path, 'two').read(log_id)['ok']
    assert not logs.read('../../escape')['ok']
    assert not logs.read(log_id, -1)['ok']
    assert logs.read(log_id, len(text) + 10)['next_offset'] is None
    short = preview(text)
    assert len(short) <= 6000 and short.startswith('开始') and short.endswith('最终错误\n')


def test_foreground_archive_retains_middle_tail_and_exit_state(tmp_path):
    async def run():
        session = TerminalSession(cwd=str(tmp_path), policy='trust', session_id='archive-test')
        session.audit_path = tmp_path / 'terminal_audit.jsonl'
        script = "print('HEAD'); print('中' * 30000); print('MIDDLE'); print('x' * 30000); print('TAIL'); raise SystemExit(7)"
        if os.name == 'nt':
            command = f'& "{sys.executable}" -c "{script}"'
        else:
            command = shlex.quote(sys.executable) + ' -c ' + shlex.quote(script)
        result = await session.run(command)
        assert result['exit_code'] == 7
        assert 'TAIL' in result['output']
        logs = OutputLogs(tmp_path, session.session_id)
        offset, pages = 0, []
        while True:
            page = logs.read(result['log_id'], offset)
            pages.append(page['output'])
            offset = page['next_offset']
            if offset is None:
                break
        output = ''.join(pages).replace('\r\n', '\n')
        assert '中' * 30000 in output and 'MIDDLE' in output and output.endswith('TAIL\n')
        assert '__CF_DONE_' not in output
    asyncio.run(run())


def test_project_tools_expose_archive_reader():
    action = validate_project_action({'tool': 'tool_output_read', 'reason': 'read middle', 'log_id': 'a' * 32, 'offset': 4200})
    assert action.offset == 4200
    async def run():
        registry = ToolRegistry('http://localhost', Scope.from_file(None))
        try:
            schema = next(s for s in project_tool_schemas([d for d in registry.descriptions() if d["tool"] in PROJECT_TOOL_ARGS]) if s['function']['name'] == 'tool_output_read')
            assert 'log_id' in schema['function']['parameters']['required']
            log_id = OutputLogs(registry.terminal.audit_path.parent, registry.terminal.session_id).save('first\nlast')
            result = await registry.execute(Action(tool='tool_output_read', reason='read', log_id=log_id))
            assert result.ok and 'first\nlast' in result.output and 'next_offset=None' in result.output
        finally:
            await registry.close()
    asyncio.run(run())


def test_large_mcp_result_is_archived_before_preview():
    class Plugin:
        def has_tool(self, name):
            return name == 'mcp__fixture__logs'

        async def call_tool(self, name, args):
            return {'ok': True, 'output': 'HEAD\n' + '中间' * 10000 + '\nTAIL'}

    async def run():
        registry = ToolRegistry('http://localhost', Scope.from_file(None), mcp=Plugin(), terminal_session_id='mcp-archive')
        try:
            result = await registry.execute(Action(tool='mcp__fixture__logs', reason='read logs'))
            assert 'HEAD' in result.output and 'TAIL' in result.output
            assert len(result.output) < 6000
            page = await registry.execute(Action(tool='tool_output_read', reason='read omitted middle', log_id=result.metadata['log_id'], offset=4200))
            assert page.ok and '中间' * 100 in page.output
            assert page.metadata['next_offset'] == 8400
        finally:
            await registry.close()
    asyncio.run(run())


def test_log_quota_retention_index_and_session_deletion(tmp_path, monkeypatch):
    import os
    import time
    logs = OutputLogs(tmp_path, 'quota')
    monkeypatch.setenv('CCODE_LOG_MAX_BYTES', '1024')
    monkeypatch.setenv('CCODE_LOG_TOTAL_BYTES', '2048')
    log_id = logs.save('中' * 1000)
    page = logs.read(log_id)
    assert page['limited'] is True and len(page['output'].encode()) <= 1024
    assert (logs.root / (log_id + '.index.json')).is_file()
    old = logs.root / (log_id + '.txt')
    os.utime(old, (time.time() - 20 * 86400,) * 2)
    assert logs.cleanup()['removed'] == 1
    assert not logs.read(log_id)['ok']
    for i in range(4):
        logs.save(str(i) * 1000)
    assert logs.stats()['bytes'] <= 2048
    logs.delete_session()
    assert not logs.root.exists()


def test_indexed_unicode_read_does_not_rescan_prefix(tmp_path, monkeypatch):
    logs = OutputLogs(tmp_path, 'indexed')
    content = 'a🙂中\r\n' * 100000
    log_id = logs.save(content)
    assert logs.read(log_id, 300000)['output'] == content[300000:304200]
    # Persisted index: loading a late page seeks to its nearest checkpoint.
    path = logs.root / (log_id + '.txt')
    first = logs._index(path)
    assert len(first['points']) > 2
    assert logs._index(path) == first
    assert logs.read(log_id, 490000)['output'] == content[490000:494200]


def test_deleting_conversation_removes_archives(tmp_path):
    from ccode import web
    async def run():
        cid = 'archive-delete-conversation'
        terminal = web._terminal(cid)
        logs = OutputLogs(terminal.audit_path.parent, cid)
        log_id = logs.save('private task output')
        assert logs.read(log_id)['ok']
        result = await web.clear_conversation(cid)
        assert result['status'] == 'cleared'
        assert not logs.root.exists()
    asyncio.run(run())
