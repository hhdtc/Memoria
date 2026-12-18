"""Compare the two index implementations on identical inputs, without touching a DB."""
import argparse
import gc
from statistics import median
from time import perf_counter

import numpy as np

from bench import QUERIES
import demo
from indexer import Index
import memory as m


def corpus(count):
    # Same template mix as bench.py. Encode once, outside the timed regions.
    rows = []
    for _, _, title, text, tags, _ in demo.items:
        body = (text*4)[:100]
        vec = m.vector(title+' '+body)
        rows.append((title, body, tags.split(), vec.tobytes() if vec is not None else None))
    notes, chunks = {}, []
    for i in range(1, count+1):
        title, text, tags, blob = rows[i % len(rows)]
        text = f'{i} {text}'
        notes[i] = dict(id=i, title=title, content=text, tags=tags+['分类'+str(i%100)],
                        pinned=False, created='2025-01-01T00:00:00+00:00')
        chunks.append(dict(id=i, body=text, embedding=blob))
    return notes, chunks


def run(count, rounds):
    import memoria_native
    notes, chunks = corpus(count)
    queries = [(q.lower(), set(m.tokens(q)), m.vector(q.lower())) for q in QUERIES]
    print(f"{count} notes, {rounds} rounds, vectors={m.semantic}")
    timings = {k: ([],[]) for k in ('python','rust')}
    backends = [('python',None),('rust',memoria_native)]
    for r in range(rounds):
        reference = {}
        for name, backend in backends[::1 if r%2==0 else -1]:
            gc.collect()
            start = perf_counter()
            idx = Index(notes,chunks,m.tokens,backend=backend)
            builds, searches = timings[name]
            builds.append((perf_counter()-start)*1000)
            for _ in range(2):
                for q, words, v in queries:
                    start = perf_counter()
                    result = idx.search(q,words,v,True,[],0,8,'')
                    searches.append((perf_counter()-start)*1000)
                    if result != reference.setdefault(q,result):
                        raise AssertionError(f'Results differ for {q}')
            del idx
    for name, (builds,searches) in timings.items():
        print(f'{name}: median build {median(builds):.1f} ms, '
              f'median search {median(searches):.2f} ms, p95 {np.percentile(searches,95):.2f} ms')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--count',type=int,default=10000)
    parser.add_argument('--rounds',type=int,default=5)
    args = parser.parse_args()
    if min(args.count,args.rounds)<1:
        parser.error('count and rounds must be positive')
    run(args.count,args.rounds)
