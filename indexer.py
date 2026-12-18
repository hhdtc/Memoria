"""A bounded, process-local BM25 and dense-vector index per filtered snapshot."""
from array import array
from collections import Counter, defaultdict
from datetime import datetime, timezone
import math
import os

import numpy as np

import river


def _backend():
    mode = os.getenv("MEMORIA_BACKEND", "auto").lower()
    if mode == "python":
        return None
    if mode not in ("auto", "rust"):
        raise ValueError("MEMORIA_BACKEND must be auto, rust or python")
    try:
        import memoria_native
        if getattr(memoria_native, "API_VERSION", None) != 1:
            raise ImportError("Incompatible memoria-native extension")
    except ImportError:
        if mode == "rust":
            raise
        return None
    return memoria_native


_native = _backend()
BACKEND = "rust" if _native else "python"


def _unit_rows(x):
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-9)


def _dot(x, y):
    # A single query is bandwidth bound. Don't start a BLAS thread pool for GEMV.
    return np.einsum('ij,j->i', x, y)


class Index:
    def __init__(self, notes, chunks, tokenizer, *, backend=_native):
        self.native = backend is not None
        self.notes = list(notes.values())
        self.ids = {n['id']: i for i, n in enumerate(self.notes)}
        self.tags = defaultdict(list)
        self.graph = defaultdict(Counter)
        self.created = np.array([datetime.fromisoformat(n['created']).timestamp() for n in self.notes])
        self.pin = np.array([.04*n['pinned'] for n in self.notes])
        for i, n in enumerate(self.notes):
            for t in n['tags']:
                self.tags[t].append(i)
                if not self.native:
                    self.graph[t].update(u for u in n['tags'] if u != t)
        self.tags = {t: np.asarray(xs) for t, xs in self.tags.items()}
        self.owner = np.array([self.ids[r['id']] for r in chunks], dtype=np.intp)
        self.body = [r['body'] for r in chunks]
        if self.native:
            self.graph = backend.TagGraph([note['tags'] for note in self.notes])
            # Normalize on the Python side to preserve Unicode case mappings.
            rows = []
            for i, body in zip(self.owner, self.body):
                note = self.notes[i]
                weighted = ' '.join([note['title']]*2 + note['tags'] + [body])
                rows.append((weighted.lower(), (note['title']+' '+body).lower()))
            self.lexical = backend.LexicalIndex(rows)
        else:
            self._build_postings(notes,chunks,tokenizer)
        self.vectors = None
        self.present = np.array([bool(r['embedding']) for r in chunks])
        if self.present.any():
            zero = bytes(len(next(r['embedding'] for r in chunks if r['embedding'])))
            self.vectors = np.frombuffer(b''.join(r['embedding'] or zero for r in chunks),
                                         dtype=np.float32).reshape(len(chunks), -1)
            self._geometry()

    def _build_postings(self,notes,chunks,tokenizer):
        self.text = []
        # Compact postings, so a query only visits occurrences of its own terms.
        self.postings = {}
        sizes = []
        for k, r in enumerate(chunks):
            note = notes[r['id']]
            self.text.append((note['title'] + ' ' + r['body']).lower())
            bag = Counter(tokenizer(' '.join([note['title']]*2 + note['tags'] + [r['body']])))
            sizes.append(bag.total())
            for word, count in bag.items():
                if word not in self.postings:
                    self.postings[word] = array('I'), array('I')
                idx, tf = self.postings[word]
                idx.append(k)
                tf.append(count)
        self.length = 1.2*(.25+.75*np.asarray(sizes)/max(1,sum(sizes)/max(1,len(sizes))))

    def _geometry(self):
        # One vote per embedded note. Hyperbolic point norms and the background
        # axis are independent of the query, so compute them once per snapshot.
        n = len(self.notes)
        centers = np.zeros((n,self.vectors.shape[1]),np.float32)
        np.add.at(centers,self.owner,self.vectors)
        centers = _unit_rows(centers)
        valid = np.zeros(n,bool)
        valid[self.owner[self.present]] = True
        self.axis = river.unit(centers.sum(0)) if valid.sum() >= 3 else np.zeros_like(centers[0])
        self.tag_points = {}
        depths = {}
        for t, idx in self.tags.items():
            selected = idx[valid[idx]]
            if not len(selected):
                continue
            depth = 1.05 + math.log((n+1)/(len(selected)+1))/math.log(n+1)
            depths[t] = depth
            center = river.unit(centers[selected].sum(0))
            self.tag_points[t] = center, self._point(center,depth)
        depth = np.array([.25+sum(depths.get(t,1.5) for t in row['tags'])/len(row['tags'])
                          if row['tags'] else 1.8 for row in self.notes], np.float32)
        residual = self.vectors - (.35*np.maximum(_dot(self.vectors,self.axis),0))[:,None]*self.axis
        points = _unit_rows(residual)*np.tanh(depth[self.owner,None]/2)
        # Store scalar factors instead of a second full matrix of projected points.
        self.norm2 = np.einsum('ij,ij->i',points,points)
        self.scale = np.sqrt(self.norm2)/np.maximum(np.linalg.norm(residual,axis=1),1e-9)
        self.component = .35*np.maximum(_dot(self.vectors,self.axis),0)

    def _point(self, v, depth):
        return river.project(v - .35*max(0.,float(v@self.axis))*self.axis, depth)

    def _lexical(self, q, words):
        if self.native:
            bm, exact = self.lexical.search(q, list(words))
            return np.frombuffer(bm, np.float64), np.frombuffer(exact, np.bool_)

        bm = np.zeros(len(self.body))
        for t in words:
            if t not in self.postings:
                continue
            idx, tf = (np.frombuffer(x,np.uint32) for x in self.postings[t])
            bm[idx] += math.log((len(bm)+1)/(len(idx)+.5))*tf*2.2/(tf+self.length[idx])
        exact = np.fromiter((q in text for text in self.text), bool, count=len(bm))
        return bm, exact

    def _base(self, q, words, v, use_river):
        bm, exact = self._lexical(q, words)
        lexical = (bm > 0) | exact
        dense = v is not None and self.vectors is not None
        sim = _dot(self.vectors,v) if dense else np.zeros(len(bm))
        scores = .48*bm/(1+bm)+.42*exact+.85*np.maximum(sim-.38,0)
        distances = np.full(len(bm),np.inf)
        tags = {}
        if dense and use_river:
            target = self._point(v,2.05-.85*max(0.,float(v@self.axis)))
            for t,(center,point) in self.tag_points.items():
                cosine = float(v@center)
                if cosine >= .62:
                    tags[t] = cosine,river.distance(target,point)
            mask = self.present & ((sim >= .43) | lexical)
            product = self.scale*(_dot(self.vectors,target)-self.component*(target@self.axis))
            d2 = np.maximum(self.norm2+float(target@target)-2*product,0)
            denom = (1-self.norm2)*(1-float(target@target))
            distances[mask] = np.arccosh(1+2*d2[mask]/np.maximum(denom[mask],1e-12))
            scores += .18*np.exp(-distances/1.65)
        return scores, lexical, sim, distances, tags

    def _routes(self, q, best, tag_geometry, use_river):
        if self.native:
            geometry = [(t, float(sim), float(d)) for t,(sim,d) in tag_geometry.items()]
            bonus, paths = self.graph.routes(q, best.tobytes(), geometry, use_river)
            return np.frombuffer(bonus, np.float64), paths
        paths = river.routes(q,self.tags,self.graph,best,tag_geometry) if use_river else {}
        bonus = np.zeros(len(best))
        for t,idx in self.tags.items():
            if t in q:
                bonus[idx] = .54
            elif t in paths:
                bonus[idx] = np.maximum(bonus[idx],min(.18,.42*paths[t][0]))
        return bonus, paths

    def search(self, q, words, v, use_river, links, offset, limit, order):
        scores, lexical, sim, distances, tag_geometry = self._base(q,words,v,use_river)
        # Reduce all chunks by parent, preferring the first on ties.
        n = len(self.notes)
        best = np.zeros(n)
        np.maximum.at(best,self.owner,scores)
        winners = np.full(n,len(scores),np.intp)
        candidates = np.flatnonzero((scores == best[self.owner]) & (scores>0))
        np.minimum.at(winners,self.owner[candidates],candidates)
        evidence = np.zeros(n,bool)
        hits = np.flatnonzero(winners<len(scores))
        parts = winners[hits]
        evidence[hits] = lexical[parts] | (sim[parts]>=.45) | np.isfinite(distances[parts])
        bonus, paths = self._routes(q, best, tag_geometry, use_river)
        source = np.zeros(n,np.int64)
        reward = np.zeros(n)
        for a,b,weight in links:
            if a not in self.ids or b not in self.ids:
                continue
            for src,dst in ((a,b),(b,a)):
                strength = best[self.ids[src]]
                k = self.ids[dst]
                if strength >= .38 and min(1.,strength)*weight > reward[k]:
                    reward[k] = min(1.,strength)*weight
                    source[k] = src
        combined = best+bonus+reward
        ids = np.flatnonzero((combined>=.065) & (evidence | (bonus>0) | (reward>0)))
        days = np.maximum(0,(datetime.now(timezone.utc).timestamp()-self.created)//86400)
        final = np.round(combined*(.78+.22*np.exp2(-days/45))+self.pin,4)
        if order in ('最早创建','最新创建'):
            ids = ids[np.argsort(self.created[ids]*(1 if order=='最早创建' else -1),kind='stable')]
        elif order != '最近更新':
            ids = ids[np.argsort(-final[ids],kind='stable')]
        # Only materialize and explain the requested page.
        items = []
        for i in ids[offset:offset+limit]:
            note, part = self.notes[i], winners[i]
            why, excerpt = [], note['content'][:160]
            if part < len(scores):
                excerpt = self.body[part]
                if lexical[part]:
                    why.append('关键词')
                if sim[part]>=.45:
                    why.append('语义')
                if np.isfinite(distances[part]):
                    why.append(f'双曲距离 {distances[part]:.2f}')
            direct = [t for t in note['tags'] if t in q]
            if direct:
                why.append('标签 · '+max(direct,key=len))
            elif bonus[i]:
                path = max(paths.get(t,(0,[])) for t in note['tags'])[1]
                why.append('河网 · '+' → '.join(path))
            if source[i]:
                why.append(f'梦境关联 · #{source[i]}')
            items.append(dict(note,tags=list(note['tags']),score=float(final[i]),reasons=why,excerpt=excerpt))
        return {'total':len(ids),'items':items}
