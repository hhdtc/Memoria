import json
import math
import os
import re
import sqlite3
import threading
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone, date
from pathlib import Path

import numpy as np
import river
from pydantic import BaseModel, ConfigDict, Field, field_validator

from download import folder, files

DB = Path(os.environ.get('MEMORIA_DB', Path(__file__).resolve().parent / 'data/memory.db')).expanduser().resolve()
semantic = all((folder / Path(f).name).exists() for f in files)
lock = threading.Lock()
encoder = None


class Note(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=20000)
    book: str = Field(default='默认笔记本', min_length=1, max_length=40)
    tags: list[str] = Field(default_factory=list, max_length=16)
    pinned: bool = False

    @field_validator('tags')
    @classmethod
    def clean(cls, tags):
        result = list(dict.fromkeys(t.strip().lstrip('#').strip().lower() for t in tags if t.strip('# ')))
        if any(len(t) > 30 for t in result):
            raise ValueError('标签最长 30 字')
        return result


def vector(text):
    global encoder
    if not semantic:
        return None
    with lock:
        if encoder is None:
            from tokenizers import Tokenizer
            import onnxruntime as ort
            tokenizer = Tokenizer.from_file(str(folder / 'tokenizer.json'))
            tokenizer.enable_truncation(max_length=128)
            opts = ort.SessionOptions()
            opts.intra_op_num_threads = 2
            opts.log_severity_level = 3
            session = ort.InferenceSession(str(folder / 'model_quantized.onnx'), opts, providers=['CPUExecutionProvider'])
            encoder = tokenizer, session
        tokenizer, session = encoder
        ids = np.asarray([tokenizer.encode(text).ids], dtype=np.int64)
        v = session.run(None, dict(input_ids=ids, attention_mask=np.ones_like(ids),
                                   token_type_ids=np.zeros_like(ids)))[0].mean(axis=1)[0]
        return v / max(np.linalg.norm(v), 1e-8)


@contextmanager
def connect(write=False):
    DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        con.execute('PRAGMA journal_mode=WAL')
        con.executescript("""
        CREATE TABLE IF NOT EXISTS notes(
          id INTEGER PRIMARY KEY, title TEXT, content TEXT, book TEXT, tags TEXT,
          pinned INTEGER, author TEXT, editor TEXT, created TEXT, updated TEXT,
          version INTEGER DEFAULT 1, deleted INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS history(id INTEGER, version INTEGER, snapshot TEXT,
          PRIMARY KEY(id,version));
        CREATE TABLE IF NOT EXISTS chunks(id INTEGER, part INTEGER, body TEXT, embedding BLOB,
          PRIMARY KEY(id,part));
        CREATE TABLE IF NOT EXISTS dreams(
          key TEXT PRIMARY KEY,a INTEGER,av INTEGER,b INTEGER,bv INTEGER,
          kind TEXT,why TEXT,summary TEXT,insight TEXT,confidence REAL,created TEXT,
          status TEXT DEFAULT 'pending',active INTEGER DEFAULT 1);
        CREATE TABLE IF NOT EXISTS dream_state(
          id INTEGER PRIMARY KEY,enabled INTEGER DEFAULT 1,revision INTEGER DEFAULT 0,last_run TEXT);

        CREATE TRIGGER IF NOT EXISTS invalidate_dreams AFTER UPDATE ON notes BEGIN
          UPDATE dreams SET active=0 WHERE a=NEW.id OR b=NEW.id;
        END;
        """)
        if not con.execute('SELECT 1 FROM dream_state').fetchone():
            con.execute('INSERT OR IGNORE INTO dream_state(id) VALUES(1)')
            con.commit()
        with con:
            con.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield con
    finally:
        con.close()


def unpack(row):
    if not row:
        raise ValueError('找不到该记忆')
    d = dict(row)
    d.update(tags=json.loads(d['tags']), pinned=bool(d['pinned']), deleted=bool(d['deleted']))
    return d


def read(i, con=None):
    if con is None:
        with connect() as c:
            return read(i, c)
    return unpack(con.execute('SELECT * FROM notes WHERE id=?', (i,)).fetchone())


def history(i):
    with connect() as c:
        return [json.loads(r[0]) for r in c.execute(
            'SELECT snapshot FROM history WHERE id=? ORDER BY version DESC', (i,))]


def save(note, author, i=None, version=None, deleted=False):
    # Compute embeddings outside the transaction. Version check and index swap are atomic.
    parts = []
    if not deleted:
        for start in range(0, len(note.content), 128):
            chunk = note.content[start:start+160]
            v = vector(note.title[:40] + ' ' + chunk)
            parts.append((chunk, None if v is None else v.tobytes()))
            if start+160 >= len(note.content):
                break
    with connect(True) as c:
        now = datetime.now(timezone.utc).isoformat()
        values = (note.title, note.content, note.book, json.dumps(note.tags, ensure_ascii=False),
                  note.pinned, author, now)
        if i is None:
            i = c.execute('''INSERT INTO notes(title,content,book,tags,pinned,editor,updated,author,created)
                             VALUES(?,?,?,?,?,?,?,?,?)''', (*values, author, now)).lastrowid
        else:
            changed = c.execute('''UPDATE notes SET title=?,content=?,book=?,tags=?,pinned=?,editor=?,
              updated=?,deleted=?,version=version+1 WHERE id=? AND version=?''',
                                (*values, deleted, i, version)).rowcount
            if not changed:
                raise ValueError('记忆已变化，请重新读取后再编辑')
            c.execute('DELETE FROM chunks WHERE id=?', (i,))
        c.executemany('INSERT INTO chunks VALUES(?,?,?,?)', [(i, k, *p) for k, p in enumerate(parts)])
        result = read(i, c)
        c.execute('INSERT INTO history VALUES(?,?,?)', (i, result['version'], json.dumps(result)))
        return result


def as_note(d):
    return Note(**{k: d[k] for k in Note.model_fields})


def tokens(s):
    for word in re.findall(r'[一-鿿]+|[\w+#]+', s.lower(), re.ASCII):
        if '一' <= word[0] <= '鿿' and len(word) > 1:
            yield from (word[i:i+2] for i in range(len(word)-1))
        else:
            yield word


def search(q='', book='', tag='', author='', pinned=False, deleted=False,
           since='', until='', limit=50, offset=0, order='', use_river=True):
    if since:
        date.fromisoformat(since)
    if until:
        date.fromisoformat(until)
    q = q.strip().lower()
    with connect() as c:
        rows = [unpack(r) for r in c.execute('SELECT * FROM notes WHERE deleted=? ORDER BY updated DESC,id DESC', (deleted,))]
        notes = {n['id']: n for n in rows if (not book or n['book'] == book)
                 and (not tag or tag.lower() in n['tags']) and (not author or n['author'] == author)
                 and (not pinned or n['pinned']) and since <= n['created'][:10] <= (until or '9999-12-31')}
        if q and notes and not deleted:
            links = [r for r in c.execute("SELECT * FROM dreams WHERE active AND status!='dismissed'")
                     if r['a'] in notes and r['b'] in notes]
            chunks = [r for r in c.execute('SELECT * FROM chunks') if r['id'] in notes]
    if not q:
        ranked = list(notes.values())
    elif deleted:
        ranked = [n for n in notes.values() if q in (n['title']+n['content']+' '.join(n['tags'])).lower()]
    elif notes:
        ranked = rank(q, notes, chunks, links, use_river)
    else:
        ranked = []
    if order in ('最早创建', '最新创建', '最近更新'):
        ranked.sort(key=lambda n: n['updated' if order == '最近更新' else 'created'], reverse=order != '最早创建')
    return {'total': len(ranked), 'items': ranked[offset:offset+limit]}


def rank(q, notes, chunks, links, use_river):
    query = set(tokens(q))
    v = vector(q)
    distances, tag_geometry = river.geometry(v, chunks, notes) if use_river else ({}, {})
    # BM25, with document frequencies measured over the filtered chunk set.
    bags = []
    df = Counter()
    for row in chunks:
        n = notes[row['id']]
        bag = Counter(tokens(' '.join([n['title']]*2 + n['tags'] + [row['body']])))
        bags.append(bag)
        df.update(query.intersection(bag))
    avg = max(1, sum(b.total() for b in bags)/max(1, len(bags)))
    best = {}
    for row, bag in zip(chunks, bags):
        i = row['id']
        n = notes[i]
        length = 1.2*(.25+.75*bag.total()/avg)
        bm25 = sum(math.log((len(bags)+1)/(df[t]+.5))*bag[t]*2.2/(bag[t]+length)
                   for t in query.intersection(bag))
        exact = q in (n['title']+' '+row['body']).lower()
        sim = float(v @ np.frombuffer(row['embedding'], dtype=np.float32)) if v is not None and row['embedding'] else 0
        score = .48*bm25/(1+bm25) + .42*exact + .85*max(0, sim-.38)
        reasons = []
        if bm25 or exact:
            reasons.append('关键词')
        if sim >= .45:
            reasons.append('语义')
        dist = distances.get((i,row['part']))
        if dist is not None and (sim >= .43 or bm25 or exact):
            score += .18 * math.exp(-dist / 1.65)
            reasons.append(f'双曲距离 {dist:.2f}')
        if score > best.get(i, (0,))[0]:
            best[i] = (score, reasons, row['body'])
    paths = river.routes(q, notes, best, tag_geometry) if use_river else {}
    # One extra hop per dream, never propagate generated prose or disputed facts.
    related = {}
    for link in links:
        if link['kind'] == '待核对':
            continue
        for src,dst in [(link['a'],link['b']),(link['b'],link['a'])]:
            strength = best.get(src,(0,))[0]
            approved = link['status'] == 'accepted'
            if strength < .38 or (not approved and link['confidence'] < .72):
                continue
            reward = min(1.,strength) * (.23 if approved else .12)
            if reward > related.get(dst,(0,))[0]:
                related[dst] = (reward,src)
    results = []
    now = datetime.now(timezone.utc)
    for i, n in notes.items():
        score, why, excerpt = best.get(i, (0, [], n['content'][:160]))
        direct = [t for t in n['tags'] if t in q]
        if direct:
            score += .54
            why.append('标签 · ' + max(direct,key=len))
        strength, path = max((paths.get(t,(0,[])) for t in n['tags']), default=(0,[]))
        if path and not direct:
            score += min(.18, .42*strength)
            why.append('河网 · ' + ' → '.join(path))
        if i in related:
            reward, src = related[i]
            score += reward
            why.append(f'梦境关联 · #{src}')
        if score < .065 or not why:
            continue
        days = max(0, (now-datetime.fromisoformat(n['created'])).days)
        score = score * (.78+.22*2**(-days/45)) + .04*n['pinned']
        results.append(dict(n, score=round(score, 4), reasons=why, excerpt=excerpt))
    return sorted(results, key=lambda n: -n['score'])
