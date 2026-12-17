"""Local constant-curvature retrieval and bounded tag transport."""
from collections import Counter, defaultdict
import math
import numpy as np


def project(v, depth):
    """Exponential map at the origin, curvature -1, depth in geodesic units."""
    mag = np.linalg.norm(v)
    if mag < 1e-9:
        return np.zeros_like(v)
    return v * (math.tanh(depth / 2) / mag)


def distance(a, b):
    delta = a - b
    denom = max(1e-12, (1 - float(a @ a)) * (1 - float(b @ b)))
    return math.acosh(1 + 2 * float(delta @ delta) / denom)


def unit(v):
    return v / max(np.linalg.norm(v), 1e-9)


def geometry(query, chunks, notes):
    """Observe tag centroids and chunks in the same filtered chart."""
    if query is None:
        return {}, {}
    rows = [(r, np.frombuffer(r['embedding'], np.float32)) for r in chunks if r['embedding']]
    if not rows:
        return {}, {}
    total = len(notes)
    # Give each note one vote even if split into many chunks.
    sums = defaultdict(lambda: np.zeros_like(query))
    for r, x in rows:
        sums[r['id']] += x
    centers = {i: unit(x) for i, x in sums.items()}
    axis = unit(sum(centers.values())) if len(centers) >= 3 else np.zeros_like(query)
    def point(x, depth):
        return project(x - .35 * max(0., float(x @ axis)) * axis, depth)
    by_tag = defaultdict(list)
    for i, x in centers.items():
        for tag in notes[i]['tags']:
            by_tag[tag].append(x)
    # Frequent tags are more central. Estimate query specificity by corpus alignment.
    depths = {t: 1.05 + math.log((total+1)/(len(xs)+1))/math.log(total+1)
              for t, xs in by_tag.items()}
    alignment = max(0., float(query @ axis))
    target = point(query, 2.05 - .85 * alignment)
    tags = {}
    for t, xs in by_tag.items():
        center = unit(sum(xs))
        d = distance(target, point(center, depths[t]))
        tags[t] = (float(query @ center), d)
    observations = {}
    for r, x in rows:
        ts = notes[r['id']]['tags']
        depth = .25 + sum(depths.get(t, 1.5) for t in ts)/len(ts) if ts else 1.8
        d = distance(target, point(x, depth))
        observations[r['id'], r['part']] = d
    return observations, tags


def routes(q, notes, hits, tag_geometry):
    """Strongest simple paths, at most two edges. No filtering after propagation."""
    freq, graph, seeds = Counter(), defaultdict(Counter), Counter()
    for i, note in notes.items():
        for t in note['tags']:
            freq[t] += 1
            graph[t].update(u for u in note['tags'] if u != t)
            if t in q:
                seeds[t] = 1.
            elif hits.get(i, (0,))[0] >= .44:
                seeds[t] = max(seeds[t], .35)
    for t, (sim, dist) in tag_geometry.items():
        if sim >= .62:
            seeds[t] = max(seeds[t], .42 * math.exp(-dist / 3))
    paths = {t: (s, [t]) for t, s in seeds.most_common(32)}
    front = paths.copy()
    for _ in range(2):
        nxt = {}
        for t, (value, path) in front.items():
            for u, count in graph[t].most_common(24):
                if u in path:
                    continue
                weight = count / math.sqrt(freq[t]*freq[u])
                score = value * .68 * weight
                if score >= .04 and score > max(paths.get(u, (0,))[0], nxt.get(u, (0,))[0]):
                    nxt[u] = (score, path + [u])
        paths.update(nxt)
        front = nxt
    return paths
