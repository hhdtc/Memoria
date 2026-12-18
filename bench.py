"""Run from the project directory with the model installed. Never uses real notes."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

import demo
import memory as m


QUERIES = ['怎么配置数据库并发读写','我希望用什么方式交流','MCP 服务端口是什么',
           '标签共现如何使用','项目开发的 Git 工作流']


def run():
    cases = []
    stamp = datetime.now(timezone.utc).isoformat()
    for a,b,t,s,tags,p in demo.items:
        body = (s*4)[:100]
        v = m.vector(t+' '+body)
        cases.append((a,b,t,body,tags.split(),v.tobytes() if v is not None else None))
    app = str(Path(__file__).with_name('app.py'))
    for count in (100,1000,10000):
        with tempfile.TemporaryDirectory() as tmp:
            m.DB = Path(tmp)/'bench.db'
            env = dict(os.environ, MEMORIA_DB=str(m.DB))
            with m.connect(True) as c:
                for i in range(1,count+1):
                    a,b,t,body,tags,vec = cases[i%len(cases)]
                    body = f'{i} '+body
                    c.execute('''INSERT INTO notes(id,title,content,book,tags,pinned,author,editor,created,updated)
                                 VALUES(?,?,?,?,?,0,?,?,?,?)''',
                              (i,t,body,b,json.dumps(tags+['分类'+str(i%100)]),a,a,stamp,stamp))
                    c.execute('INSERT INTO chunks VALUES(?,0,?,?)',(i,body,vec))
            elapsed = []
            for q in QUERIES:
                start = time.perf_counter()
                m.search(q,limit=8)
                elapsed.append(round((time.perf_counter()-start)*1000))
            hooks, lengths = [],[]
            try:
                for q in QUERIES:
                    start = time.perf_counter()
                    output = subprocess.check_output([sys.executable,app,'hook'],env=env,
                        input=json.dumps({'prompt':q}).encode(),timeout=35)
                    hooks.append(round((time.perf_counter()-start)*1000))
                    lengths.append(len(json.loads(output)['hookSpecificOutput']['additionalContext']) if output else 0)
                print(count,'search ms',elapsed,'median',statistics.median(elapsed),
                      'hook ms',hooks,'warm median',statistics.median(hooks[1:]),'characters',lengths,flush=True)
            finally:
                subprocess.run([sys.executable,app,'stop'],env=env,check=True)


if __name__ == '__main__':
    run()
