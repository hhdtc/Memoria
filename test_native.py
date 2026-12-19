"""Cross-backend checks. Install ./native before running this suite."""
import random
import unittest
from unittest.mock import patch

import numpy as np

import indexer
import memory as m

try:
    import memoria_native as rust
except ImportError:
    rust = None


class Selection(unittest.TestCase):
    def test_force_python(self):
        with patch.dict('os.environ', MEMORIA_BACKEND='python'):
            self.assertIsNone(indexer._backend())

    def test_missing_wheel(self):
        with patch.dict('sys.modules', memoria_native=None):
            with patch.dict('os.environ', MEMORIA_BACKEND='auto'):
                self.assertIsNone(indexer._backend())
            with patch.dict('os.environ', MEMORIA_BACKEND='rust'):
                with self.assertRaises(ImportError):
                    indexer._backend()


@unittest.skipUnless(rust, 'Install the Rust extension with pip install ./native')
class NativeParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = random.Random(123)
        vec = np.random.default_rng(123)
        notes, chunks = {}, []
        for i in range(128):
            tags = ['common',f'group{i%36}',f'分类{i%7}']
            notes[i+1] = dict(id=i+1, title='记忆 '+str(i), tags=tags, pinned=i%5==0,
                              created='2020-01-01T00:00:00+00:00', content='正文')
            for k in range(1+i%3):
                text = ''.join(rng.choices('，我中英水山词语开心Ａİü🙂_++#42foo 한글\n',k=55))
                v = vec.normal(size=8).astype('f')
                blob = (v/np.linalg.norm(v)).tobytes() if i%4 else None
                chunks.append(dict(id=i+1,body=text,embedding=blob))
        cls.fallback = indexer.Index(notes,chunks,m.tokens,backend=None)
        cls.fast = indexer.Index(notes,chunks,m.tokens,backend=rust)
        cls.vec = np.frombuffer(chunks[1]['embedding'], np.float32)

    def test_bm25_and_unicode(self):
        for q in ('词','水山','水山开心','记忆 2','_+','42','🙂','Üİ'.lower(),'한글',
                  'common','common 语','.','不存在','group3','x'*1000):
            words = set(m.tokens(q))
            a, b = [idx._lexical(q,words) for idx in (self.fast,self.fallback)]
            np.testing.assert_allclose(a[0], b[0], rtol=1e-13)
            np.testing.assert_array_equal(a[1], b[1])

    def test_route_order_and_cutoffs(self):
        geometry = {f'group{i}':(.72,(i%3)/2) for i in range(36)}
        for q in ('common','group34','分类5','none'):
            for hit in (0., .44, .9):
                best = np.full(128,hit)
                a,b = [idx._routes(q,best,geometry,True) for idx in (self.fast,self.fallback)]
                np.testing.assert_allclose(a[0],b[0],rtol=1e-13)
                self.assertEqual(a[1].keys(),b[1].keys())
                for t,(s,path) in a[1].items():
                    self.assertEqual(path,b[1][t][1])
                    self.assertAlmostEqual(s,b[1][t][0])

    def test_response_parity(self):
        for q in ('common','水山','记忆 12','42','group13','不存在','分类6'):
            for use_river in (False,True):
                for vec in (self.vec,None):
                    args = (q,set(m.tokens(q)),vec,use_river,[(1,2,.23)],0,128,'')
                    self.assertEqual(self.fast.search(*args),self.fallback.search(*args))

    def test_invalid_buffer(self):
        for length in (0, 128 * 8 - 1, 128 * 8 + 1):
            with self.subTest(length=length), self.assertRaises(ValueError):
                self.fast.graph.routes('abc', bytes(length), [], True)

    def test_binding_keywords_and_empty_buffers(self):
        lexical = rust.LexicalIndex(rows=[])
        graph = rust.TagGraph(rows=[])
        self.assertEqual(lexical.search(q='词', words=['词']), (b'', b''))
        self.assertEqual(graph.routes(q='词', hits=b'', geometry=[], enabled=False), (b'', {}))

    def test_returned_paths_outlive_graph(self):
        graph = rust.TagGraph([['水', '山']])
        bonuses, paths = graph.routes(q='水', hits=bytes(8), geometry=[], enabled=True)
        del graph
        self.assertEqual(np.frombuffer(bonuses, np.float64).tolist(), [.54])
        self.assertEqual(paths['山'][1], ['水', '山'])
