"""Regression checks for the shared index, prompt budget and incremental grouping."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import memory as m
import dream
import recall
import shared


class Optimizations(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name,value in [('DB',Path(tmp.name)/'test.db'),('semantic',False)]:
            mock = patch.object(m,name,value)
            mock.start()
            self.addCleanup(mock.stop)

    def test_cache_invalidation_scope_and_paging(self):
        one = m.save(m.Note(title='测试',book='甲',content='请使用 SQLite',tags=['数据库']), 'Codex')
        m.save(m.Note(title='测试',book='乙',content='请使用 PostgreSQL',tags=['数据库']), 'Claude')
        rows = m.search('测试',tag='数据库')['items']
        self.assertEqual(m.search('测试',tag='数据库',limit=1,offset=1)['items'],rows[1:])
        self.assertEqual(m.search('测试',author='Claude')['items'][0]['book'],'乙')
        self.assertEqual(m.search('sqlite',book='甲')['total'],1)
        self.assertEqual(m.search('sqlite',book='乙')['total'],0)
        m.save(m.Note(title='更新',book='甲',content='改用 MySQL'),'我',one['id'],1)
        self.assertEqual(m.search('sqlite',book='甲')['total'],0)
        self.assertEqual(m.search('mysql',book='甲')['total'],1)
        self.assertEqual(m.search('测试',tag='数据库')['total'],1)

    def test_budget_and_fast_skip(self):
        with patch.object(shared,'request') as request:
            self.assertEqual(recall.context('谢谢！'),'')
            request.assert_not_called()
            request.return_value = dict(items=[
                dict(id=i,book='X',title='计划',content=str(i),score=.88,excerpt='文中含有 "quotes"。'*14)
                for i in range(15)])
            for budget in (150,250,400,1000):
                text = recall.context('谢谢，下一次发布是？','Project',budget)
                self.assertTrue(text)
                self.assertLessEqual(recall.estimate(text),budget)
                self.assertLessEqual(len(text.splitlines()),6)
            self.assertEqual(request.call_args.args[1]['book'],'Project')

    def test_incremental_preserves_unaffected_approvals(self):
        for book in ('甲','乙'):
            for text in ('画图','速写'):
                m.save(m.Note(title=text,book=book,content=text,tags=['美术']),'我')
        first = dream.run()
        self.assertEqual(first['comparisons'],2)
        key = dream.report('乙')['items'][0]['key']
        dream.review(key,'accepted')
        self.assertEqual(dream.run()['scanned'],0)
        m.save(m.Note(title='写生',book='甲',content='风景',tags=['美术']),'我')
        result = dream.run()
        self.assertEqual(result['scanned'],3)
        self.assertEqual(result['comparisons'],2)
        self.assertEqual(result['groups'],4)
        self.assertEqual(dream.report('乙')['items'][0]['status'],'accepted')
        self.assertEqual(dream.run(full=True)['scanned'],5)

    def test_large_candidate_bound_and_duplicate(self):
        group = {i:dict(title=str(i),content=str(i),tags=['popular'],_words={str(i)}) for i in range(1000)}
        group[999]['content']='0'
        pairs=list(dream._pairs(group,{},set(group)))
        self.assertIn((0,999),pairs)
        self.assertLess(len(pairs),10000)
        self.assertEqual(len(pairs),len(set(pairs)))

    def test_worker_fallback(self):
        m.save(m.Note(title='single',content='数据库'),'我')
        with patch.object(shared,'_request',side_effect=OSError):
            self.assertEqual(shared.request('search',dict(q='数据库'))['total'],1)
