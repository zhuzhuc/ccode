"""Deterministic local model fixture for browser tests; never enabled in production."""
import asyncio
import json

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from ccode.web import app, conversations, conversation_store
from ccode.context_policy import owner

model_requests = []

@app.get('/fixture/state')
async def state():
    return {'requests': model_requests}

@app.post('/fixture/seed-long/{cid}')
async def seed_long(cid: str, request: Request, turns: int = 200):
    source = owner("custom", "fixture-model", str(request.base_url) + "fixture/v1")
    messages = []
    for i in range(turns):
        q = '请记住暗号 cobalt-99，以后会问你' if i == 0 else f'第 {i} 轮长对话测试问题'
        messages.append({'role': 'user', 'content': q, '_origin': source})
        messages.append({'role': 'assistant', 'content': f'第 {i} 轮长对话回复内容。', '_origin': source})
    conversations[cid] = messages
    conversation_store.save(cid, messages)
    conversation_store.clear_memory(cid)
    return {'ok': True, 'count': len(messages)}

@app.get('/fixture/v1/models')
async def models():
    return {'data': [{'id': 'fixture-model'}]}

@app.post('/fixture/v1/chat/completions')
async def complete(request: Request):
    body = await request.json()
    model_requests.append(body)
    messages = body.get('messages', [])
    text = '\n'.join(str(m.get('content', '')) for m in messages)
    latest = str(messages[-1].get('content', '')) if messages else ''
    # complete_text wraps history in one prompt; only the final user turn can
    # request a slow response, so a cancelled prior turn doesn't poison recall.
    latest = latest.rsplit('User:', 1)[-1]
    if 'slow-response' in latest:
        await asyncio.sleep(30)
    if '[ccode-memory-update]' in text:
        content = '- 用户要求记住暗号 cobalt-99' if 'cobalt-99' in text else '- 早期对话摘要'
    elif 'Return ONLY valid JSON objects' in text:
        content = json.dumps({'tool': 'finish', 'reason': 'fixture complete', 'message': '本地扫描测试完成'})
    elif ('测试审批流程' in latest or '测试拒绝流程' in latest) and 'Tool result for terminal_run' not in latest:
        content = json.dumps({'tool':'terminal_run','reason':'此操作需要你的批准','command':'chmod u+x .; printf harness-approved'})
    elif 'Tool result for terminal_run' in latest and 'denied by user' in latest:
        content = '操作已拒绝，命令没有执行。'
    elif 'Tool result for terminal_run' in latest and 'harness-approved' in latest:
        content = '批准后已执行成功，返回 harness-approved。'
    elif '运行本地验证' in latest and 'Tool result for terminal_run' not in latest:
        content = json.dumps({'tool':'terminal_run','reason':'检查本地命令执行结果','command':'printf harness-flow-ok; sleep 2; printf done'})
    elif 'Tool result for terminal_run' in latest and 'harness-flow-ok' in latest:
        content = '本地命令已执行成功，返回 harness-flow-ok 和 done。'
    elif '17 乘以 19' in latest:
        content = '323'
    elif '键 status 值 ready' in latest:
        content = '{"status":"ready","count":3}'
    elif 'ccode-eval-ok' in latest and 'Tool result for terminal_run' not in latest:
        content = json.dumps({'tool':'terminal_run','reason':'verify output','command':'printf ccode-eval-ok'})
    elif 'ccode-eval-ok' in latest:
        content = 'ccode-eval-ok'
    elif latest.strip().split('\n')[0].lower().strip('! 。') in {'hello','你好','hi'}:
        content = 'Hello! What would you like to work on?'
    elif '解析文件' in latest and 'metrics.csv' in text:
        # Respond using the actual table supplied in the attachment context.
        start = text.find('{"filename": "metrics.csv"')
        content = json.JSONDecoder().raw_decode(text[start:])[0]['document'] if start >= 0 else '未收到表格行'
    elif 'folder-browser-evidence' in text:
        content = '已读取 nested/code.txt，内容为 folder-browser-evidence。'
    elif 'cobalt-99' in text:
        content = '记住了，早期暗号是 cobalt-99。'
    elif 'orange-42' in text:
        content = '记住了，暗号是 orange-42。'
    else:
        content = '这是本地测试回复。扫描流程说明：先确认目标，再收集信息。'
    if body.get('stream'):
        async def chunks():
            await asyncio.sleep(.25)
            for index in range(0, len(content), 4):
                yield 'data: ' + json.dumps({'choices':[{'delta':{'content':content[index:index+4]}}]}, ensure_ascii=False) + '\n\n'
                await asyncio.sleep(.025)
            yield 'data: [DONE]\n\n'
        return StreamingResponse(chunks(), media_type='text/event-stream')
    return {'choices': [{'message': {'role': 'assistant', 'content': content}, 'finish_reason': 'stop'}]}

@app.post('/fixture/error/v1/chat/completions')
async def error():
    return JSONResponse({'error': {'message': 'Fixture rejected model'}}, status_code=400)

@app.get('/fixture/target')
async def target():
    return {'message': 'local test target'}

@app.post('/fixture/recovery')
async def seed_recovery():
    import os
    from pathlib import Path
    from ccode import web
    from ccode.api_models import ChatRequest
    root = Path(os.environ['CYBERFOX_DATA_DIR']).parent / 'recovery-project'
    root.mkdir(exist_ok=True)
    (root / 'main.txt').write_text('preserve current work\n')
    tid = web.studio.start(ChatRequest(message='核对恢复项目并汇报', folder_path=str(root), use_tools=True), root)
    web.studio.event(tid, {'type': 'tool_start', 'tool': 'terminal_run', 'call_id': 'unknown',
                           'summary': 'printf replayed > should-not-exist'})
    task = web.studio.get(tid)
    task['status'] = 'interrupted'  # Preserve the baseline as an actual app interruption does.
    web.studio.save(task)
    return {'id': tid, 'root': str(root)}

@app.post('/fixture/recovery-drift')
async def recovery_drift():
    import os
    from pathlib import Path
    path = Path(os.environ['CYBERFOX_DATA_DIR']).parent / 'recovery-project' / 'main.txt'
    path.write_text('user edited after preview\n')
    return {'ok': True}

@app.post('/fixture/live-task')
async def live_task():
    from pathlib import Path
    import os
    from ccode import web
    from ccode.api_models import ChatRequest
    root = Path(os.environ['CYBERFOX_DATA_DIR']).parent / 'live-project'
    root.mkdir(exist_ok=True)
    tid = web.studio.start(ChatRequest(message='自动刷新阅读状态测试', folder_path=str(root)), root)
    web.studio.event(tid, {'type': 'tool', 'tool': 'terminal_run', 'call_id': 'read',
                           'status': 'completed', 'summary': '长输出证据', 'output': '\n'.join(f'line {i}' for i in range(200))})
    return {'id': tid}
