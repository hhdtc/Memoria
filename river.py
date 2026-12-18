"""Local constant-curvature retrieval and bounded tag transport."""
from collections import Counter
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


def routes(q, tags, graph, hits, tag_geometry):
    """Strongest simple paths, at most two edges, on the filtered index."""
    seeds = Counter()
    for t, idx in tags.items():
        if t in q:
            seeds[t] = 1.
        elif hits[idx].max() >= .44:
            seeds[t] = .35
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
                weight = count / math.sqrt(len(tags[t])*len(tags[u]))
                score = value * .68 * weight
                if score >= .04 and score > max(paths.get(u, (0,))[0], nxt.get(u, (0,))[0]):
                    nxt[u] = (score, path + [u])
        paths.update(nxt)
        front = nxt
    return paths
