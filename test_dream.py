from datetime import datetime, timezone, timedelta
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
import dream
import memory as m
import river


class DreamTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for obj, attr, value in [(m,'DB',Path(temp.name)/'dream.db'),(m,'semantic',False)]:
            p = patch.object(obj,attr,value)
            p.start()
            self.addCleanup(p.stop)
        env = patch.dict(dream.os.environ,{'MEMORIA_OLLAMA_MODEL':''})
        env.start()
        self.addCleanup(env.stop)

    def note(self,title,content,tags=None,book='测试'):
        return m.save(m.Note(title=title,content=content,tags=tags or [],book=book),'我')

    def test_poincare(self):
        x = river.project(np.array([1.,0.]),1.5)
        y = river.project(np.array([1.,0.]),2.5)
        self.assertAlmostEqual(river.distance(x,y),1.)
        self.assertAlmostEqual(river.distance(-x,y),4.)
        self.assertAlmostEqual(river.distance(x,x),0.)
        self.assertAlmostEqual(river.distance(x,y),river.distance(y,x))
        self.assertGreater(river.distance(y,-y),river.distance(x,-x))

    def test_path(self):
        self.note('A','苹果',['果园','种植'])
        self.note('B','梨树',['种植','土壤'])
        self.note('C','黄沙',['土壤'])
        self.note('D','花盆',['土壤'],'其他')
        result=m.search('果园',book='测试')['items']
        self.assertEqual({r['title'] for r in result},{'A','B','C'})
        self.assertIn('河网 · 果园 → 种植 → 土壤',result[-1]['reasons'])
        self.assertEqual(m.search('果园',use_river=False)['total'],1)

    def test_conflict_and_invalidation(self):
        a=self.note('发布日','每周四发布')
        self.note('发布日','每周五发布')
        self.note('发布日','每周五发布',book='其他')
        self.assertEqual(dream.run()['new'],1)
        group=dream.report()['items'][0]
        self.assertEqual(group['kind'],'待核对')
        self.assertEqual(dream.run()['new'],0)
        dream.review(group['key'],'accepted')
        self.assertEqual(m.search('周四')['total'],1)
        m.save(m.as_note(a),'我',a['id'],1,True)
        self.assertEqual(dream.report()['total'],0)
        with self.assertRaises(ValueError):
            dream.review(group['key'],'accepted')
        self.assertEqual(m.search('周四')['total'],0)

    def test_worker_and_review(self):
        self.note('数据集','火星探索计划',['宇航'])
        self.note('备忘','燃料补充',['宇航'])
        self.assertTrue(dream.run(True)['skipped'])
        with m.connect(True) as c:
            c.execute('UPDATE notes SET updated=?',((datetime.now(timezone.utc)-timedelta(minutes=11)).isoformat(),))
        self.assertEqual(dream.run(True)['new'],1)
        self.assertTrue(dream.run(True)['skipped'])
        k=dream.report()['items'][0]['key']
        dream.review(k,'accepted')
        self.assertTrue(any('梦境关联' in w for r in m.search('火星')['items'] for w in r['reasons']))
        dream.review(k,'dismissed')
        dream.run()
        self.assertFalse(any('梦境关联' in w for r in m.search('火星')['items'] for w in r['reasons']))
        self.assertEqual(len(m.history(1)),1)

    def test_group_split_and_ollama(self):
        self.note('A','珊瑚礁',['海洋'])
        self.note('B','光合作用',['海洋','植物'])
        self.note('C','森林',['植物'])
        with patch.dict(dream.os.environ,{'MEMORIA_OLLAMA_MODEL':'mock'}), patch('dream.http.client.HTTPConnection') as client:
            response = client.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"response":"hypothesis"}'
            dream.run()
            client.assert_called_with('127.0.0.1',11434,timeout=45)
        rows = dream.report()['items']
        self.assertEqual(len(rows),2)
        for r in rows:
            self.assertEqual(r['insight'],'hypothesis')
            dream.review(r['key'],'accepted')
        self.assertEqual(dream.report()['items'][0]['group'], [1,2,3])
        self.assertEqual(m.search('hypothesis')['total'],0)
        dream.review(rows[0]['key'],'dismissed')
        self.assertEqual(len(dream.report()['items'][0]['group']),2)

    def test_race(self):
        self.note('A','a',['x'])
        self.note('B','b',['x'])
        def save_during(*args):
            self.note('C','c')
            return '旧摘要'
        with patch.object(dream,'_summary',save_during):
            self.assertTrue(dream.run()['stale'])
        self.assertEqual(dream.report()['total'],0)
