import json
from functools import lru_cache
from collections import OrderedDict
import os
import re
import sqlite3
import threading
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone, date
from pathlib import Path

import numpy as np
from indexer import Index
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


@lru_cache(maxsize=64)
def _embed(text):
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


def vector(text):
    return _embed(text) if semantic else None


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

        CREATE INDEX IF NOT EXISTS dream_a ON dreams(a);
        CREATE INDEX IF NOT EXISTS dream_b ON dreams(b);
        CREATE INDEX IF NOT EXISTS notes_sort ON notes(deleted,updated DESC,id DESC);
        CREATE INDEX IF NOT EXISTS notes_book ON notes(book,deleted);
        CREATE TABLE IF NOT EXISTS search_epoch(id INTEGER PRIMARY KEY,version INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS dream_dirty(id INTEGER PRIMARY KEY);
        CREATE TRIGGER IF NOT EXISTS dream_changes BEFORE UPDATE ON notes BEGIN
          INSERT OR IGNORE INTO dream_dirty SELECT b FROM dreams WHERE active AND a=OLD.id;
          INSERT OR IGNORE INTO dream_dirty SELECT a FROM dreams WHERE active AND b=OLD.id;
          INSERT OR IGNORE INTO dream_dirty VALUES(OLD.id);
        END;
        CREATE TRIGGER IF NOT EXISTS dream_embeddings AFTER UPDATE OF embedding ON chunks BEGIN
          INSERT OR IGNORE INTO dream_dirty VALUES(NEW.id);
        END;
        CREATE TRIGGER IF NOT EXISTS invalidate_dreams AFTER UPDATE ON notes BEGIN
          UPDATE dreams SET active=0 WHERE a=NEW.id OR b=NEW.id;
        END;
        """)
        if not con.execute('SELECT 1 FROM search_epoch').fetchone():
            # Cover other MCP processes, restores, bulk imports and late reindexing.
            with con:
                con.execute('BEGIN IMMEDIATE')
                for table in ('notes','chunks'):
                    for event in ('INSERT','UPDATE','DELETE'):
                        con.execute(f'''CREATE TRIGGER IF NOT EXISTS bump_{table}_{event}
                            AFTER {event} ON {table} BEGIN
                            UPDATE search_epoch SET version=version+1; END''')
                con.execute('INSERT OR IGNORE INTO search_epoch(id) VALUES(1)')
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


def save(note, author, i=None, version=None, deleted=False, *, embed=vector):
    # Compute embeddings outside the transaction. Version check and index swap are atomic.
    parts = []
    if not deleted:
        for start in range(0, len(note.content), 128):
            chunk = note.content[start:start+160]
            v = embed(note.title[:40] + ' ' + chunk)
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


_indexes = OrderedDict()
_index_lock = threading.Lock()


def _index(c, where, params):
    epoch = c.execute('SELECT version FROM search_epoch').fetchone()[0]
    stat = DB.stat()
    key = (DB, stat.st_dev, stat.st_ino, epoch, where, tuple(params))
    with _index_lock:
        if key not in _indexes:
            notes = {r['id']: unpack(r) for r in c.execute(
                f'SELECT n.* FROM notes n WHERE {where} ORDER BY updated DESC,id DESC',params)}
            chunks = c.execute(f"""SELECT ch.* FROM notes n JOIN chunks ch ON n.id=ch.id
                                   WHERE {where} ORDER BY ch.id,ch.part""",params).fetchall()
            # Bound memory to two scopes, discarding superseded generations.
            for old in list(_indexes):
                if old[:4] != key[:4]:
                    del _indexes[old]
            if len(_indexes) >= 2:
                _indexes.popitem(last=False)
            _indexes[key] = Index(notes,chunks,tokens)
        _indexes.move_to_end(key)
        return _indexes[key]


def search(q='', book='', tag='', author='', pinned=False, deleted=False,
           since='', until='', limit=50, offset=0, order='', use_river=True):
    if since:
        date.fromisoformat(since)
    if until:
        date.fromisoformat(until)
    q = q.strip().lower()
    clauses, params = ['n.deleted=?'], [int(deleted)]
    for name, value in [('book',book),('author',author),('pinned',pinned)]:
        if value:
            clauses.append(f'n.{name}=?')
            params.append(value)
    if tag:
        clauses.append('EXISTS(SELECT 1 FROM json_each(n.tags) WHERE value=?)')
        params.append(tag.lower())
    if since:
        clauses.append('n.created>=?')
        params.append(since)
    if until:
        clauses.append('substr(n.created,1,10)<=?')
        params.append(until)
    where = ' AND '.join(clauses)
    with connect() as c:
        if not q or deleted:
            sort = {'最早创建':'created ASC','最新创建':'created DESC'}.get(order,'updated DESC')
            sql = f'SELECT n.* FROM notes n WHERE {where} ORDER BY {sort},id DESC'
            if q:
                found = [unpack(r) for r in c.execute(sql,params)]
                found = [n for n in found if q in (n['title']+n['content']+' '.join(n['tags'])).lower()]
                return {'total': len(found), 'items': found[offset:offset+limit]}
            total = c.execute(f'SELECT count(*) FROM notes n WHERE {where}',params).fetchone()[0]
            rows = c.execute(sql+' LIMIT ? OFFSET ?',(*params,limit,offset))
            return {'total':total,'items':[unpack(r) for r in rows]}
        index = _index(c,where,params)
        if not index.notes:
            return {'total':0,'items':[]}
        links = c.execute("""SELECT a,b,CASE WHEN status='accepted' THEN .23 ELSE .12 END
            FROM dreams WHERE active AND kind!='待核对' AND status!='dismissed'
            AND (status='accepted' OR confidence>=.72)""").fetchall()
    return index.search(q,set(tokens(q)),vector(q),use_river,links,offset,limit,order)
