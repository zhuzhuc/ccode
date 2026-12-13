import asyncio
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from ccode.conversations import ConversationStore, StoredConversation, context_window


def history(turns):
    return [message for i in range(turns) for message in (
        {'role': 'user', 'content': f'问题 {i}'}, {'role': 'assistant', 'content': f'回答 {i}'})]


def test_legacy_json_migrates_atomically_and_preserves_all_records(tmp_path):
    path = tmp_path / 'old.sqlite3'
    messages = history(130)
    messages[1]['custom'] = {'unicode': '中文🙂'}
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE conversations(id TEXT PRIMARY KEY,messages TEXT NOT NULL)')
        db.execute('INSERT INTO conversations VALUES (?,?)', ('old', json.dumps(messages)))
    store = ConversationStore(path)
    assert store.load('old') == messages
    assert store.open_history('old')[-1]['content'] == '回答 129'
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT count(*) FROM conversation_messages').fetchone()[0] == 260
        assert db.execute('SELECT count(*) FROM conversations').fetchone()[0] == 0
    # A broken legacy row remains recoverable, without a partially migrated head.
    with sqlite3.connect(path) as db:
        db.execute('INSERT INTO conversations VALUES (?,?)', ('broken', '{bad json'))
    with pytest.raises(ValueError):
        store.load('broken')
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT messages FROM conversations WHERE id="broken"').fetchone()
        assert not db.execute('SELECT id FROM conversation_heads WHERE id="broken"').fetchone()


def test_append_does_not_update_old_messages_and_lazy_context_only_reads_tail(tmp_path, monkeypatch):
    store = ConversationStore(tmp_path / 'history.sqlite3')
    store.save('long', history(5000))
    with sqlite3.connect(store.path) as db:
        db.execute("CREATE TRIGGER forbid_message_rewrites BEFORE UPDATE ON conversation_messages BEGIN SELECT RAISE(ABORT,'old row rewritten'); END")
    lazy = store.open_history('long')
    spans = []
    read = store.read_range
    def tracked(cid, start, stop):
        spans.append((start, stop))
        return read(cid, start, stop)
    monkeypatch.setattr(store, 'read_range', tracked)
    monkeypatch.setattr(store, 'load', lambda cid: pytest.fail('Full history loaded'))
    assert len(context_window(lazy[:-1])) == 40
    assert all(stop - start <= 40 and start > 9900 for start, stop in spans)
    lazy.append({'role': 'user', 'content': 'new'})
    lazy.append({'role': 'assistant', 'content': 'done'})
    lazy.flush()
    assert len(lazy) == 10002 and not lazy.pending
    assert store.history('long', limit=2)['messages'][-1]['text'] == 'done'


def test_pages_are_ordered_duplicate_free_and_exclude_internal_protocol(tmp_path):
    store = ConversationStore(tmp_path / 'history.sqlite3')
    raw = history(150)
    raw[2:2] = [{'role': 'assistant', 'content': '{"tool":"terminal_run"}'},
                {'role': 'observation', 'content': 'private tool output'}]
    store.save('chat', raw)
    before, found = None, []
    while True:
        page = store.history('chat', before=before, limit=37)
        found = page['messages'] + found
        assert len(page['messages']) <= 37
        if not page['has_more']:
            break
        before = page['before']
    assert len(found) == 300
    assert len({m['seq'] for m in found}) == 300
    assert [m['seq'] for m in found] == sorted(m['seq'] for m in found)
    assert not any('terminal_run' in m['text'] or 'private tool' in m['text'] for m in found)
    assert len(store.load('chat')) == 302


def test_cursor_branch_keeps_full_prefix_and_source_is_unchanged(tmp_path):
    from ccode import web
    cid = 'paged-fork-context'
    data = history(500)
    data[800]['content'] = data[10]['content'] = '继续'
    web.conversation_store.save(cid, data)
    web.conversations.pop(cid, None)
    with TestClient(web.app) as client:
        response = client.post('/api/chat/' + cid + '/fork', json={'user_text': '继续', 'user_seq': 801, 'new_id': 'paged-fork-child'})
        assert response.status_code == 200, response.text
        assert response.json()['kept'] == 800
        child = web.conversation_store.load('paged-fork-child')
        assert child == data[:800]
        assert web.conversation_store.load(cid) == data
        assert client.post('/api/chat/' + cid + '/fork', json={'user_text': 'wrong', 'user_seq': 801}).status_code == 409
        assert client.post('/api/chat/' + cid + '/fork', json={'user_text': '继续', 'user_seq': 801, 'new_id': 'paged-fork-child'}).status_code == 409
        page = client.get('/api/chat/' + cid + '/history', params={'before': 801, 'limit': 40}).json()
        assert page['messages'][0]['seq'] == 761 and page['messages'][-1]['seq'] == 800
        assert isinstance(web.conversations[cid], StoredConversation)


def test_stale_lazy_writer_cannot_overwrite_new_history(tmp_path):
    store = ConversationStore(tmp_path / 'history.sqlite3')
    store.save('chat', history(2))
    first = store.open_history('chat')
    other = store.open_history('chat')
    other.append({'role': 'user', 'content': 'newer'})
    other.flush()
    first.append({'role': 'assistant', 'content': 'stale'})
    with pytest.raises(ValueError, match='changed'):
        first.flush()
    assert store.load('chat')[-1]['content'] == 'newer'


def test_new_turn_preserves_rich_history_metadata_and_unicode(monkeypatch):
    from ccode import web
    cid = 'incremental-public-history'
    web.conversations.pop(cid, None)
    class Model:
        async def complete_text(self, prompt):
            return '回答🙂'
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    result = asyncio.run(web.chat(web.ChatRequest(conversation_id=cid, message='你好🙂', use_tools=False)))
    assert result['user_seq'] == 1 and result['history_seq'] == 2
    assert isinstance(web.conversations[cid], StoredConversation)
    assert not web.conversations[cid].pending
    page = web.conversation_store.history(cid)
    assert [m['text'] for m in page['messages']] == ['你好🙂', '回答🙂']
    assert page['messages'][-1]['activity']['task_id'] == result['task_id']


def test_replacement_invalidates_memory_only_when_covered_source_changes(tmp_path):
    store = ConversationStore(tmp_path / 'history.sqlite3')
    messages = history(10)
    store.save('chat', messages)
    store.save_memory('chat', 'original constraints', 4)
    store.save('chat', messages + history(1))
    assert store.load_memory('chat')['summary'] == 'original constraints'
    messages[0]['content'] = 'changed constraint'
    store.save('chat', messages)
    assert store.load_memory('chat') is None


def test_conflicting_turn_evicted_without_overwriting_external_history(monkeypatch):
    from ccode import web
    from fastapi import HTTPException
    cid = 'history-concurrent-writer'
    web.conversations.pop(cid, None)
    class Model:
        async def complete_text(self, prompt):
            web.conversation_store.append(cid, [{'role': 'user', 'content': 'external writer'}])
            return 'This result cannot overwrite the external writer.'
    monkeypatch.setattr(web, 'create_llm', lambda **kw: Model())
    with pytest.raises(HTTPException) as error:
        asyncio.run(web.chat(web.ChatRequest(conversation_id=cid, message='hello', use_tools=False)))
    assert error.value.status_code == 409
    assert cid not in web.conversations
    assert web.conversation_store.load(cid) == [{'role': 'user', 'content': 'external writer'}]


def test_legacy_anchor_uses_json_for_long_unicode_prompts():
    from ccode import web
    cid = 'legacy-large-unicode-anchor'
    text = '旧消息中的中文🙂' * 2000
    web.conversation_store.save(cid, [{'role': 'user', 'content': text}, {'role': 'assistant', 'content': 'done'}])
    with TestClient(web.app) as client:
        response = client.post('/api/chat/' + cid + '/history/anchor', json={'type': 'user', 'text': text})
        assert response.status_code == 200
        assert response.json()['anchor_seq'] == 1


def test_earlier_match_is_nearest_even_after_many_hits(tmp_path):
    store = ConversationStore(tmp_path / "history.sqlite3")
    store.save("thread", [{"role": "user", "content": f"文档查询 {i}"} for i in range(105)])
    for query in ("文档", "文档查询"):
        result = store.search("thread", query, before=90, limit=1)
        assert result["matches"][0]["seq"] == 89
        assert result["total_matches"] == 89
        assert store.search("thread", query, limit=1)["matches"][0]["seq"] == 1
