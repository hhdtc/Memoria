import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
import memory as m

app = str(Path(__file__).resolve().with_name('app.py'))


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = m.DB
        m.DB = Path(self.tmp.name)/'test.db'
        self.env = dict(os.environ, MEMORIA_DB=str(m.DB))

    def tearDown(self):
        m.DB = self.old

    async def test_mcp(self):
        self.addCleanup(subprocess.run, [sys.executable,app,'stop'], env=self.env, check=True)
        async with AsyncExitStack() as stack:
            async def connect(name):
                server = StdioServerParameters(command=sys.executable, args=[app,'mcp','--agent',name], env=self.env)
                pipes = await stack.enter_async_context(stdio_client(server))
                session = await stack.enter_async_context(ClientSession(*pipes))
                await session.initialize()
                return session

            codex = await connect('Codex')
            claude = await connect('Claude')
            result = await codex.call_tool('memory_write', {'title':'版本策略','content':'每周五发布稳定版','tags':['发布']})
            self.assertFalse(result.isError, result)
            i = result.structuredContent['id']
            result = await claude.call_tool('memory_search', {'query':'发布'})
            self.assertEqual(result.structuredContent['items'][0]['author'], 'Codex')
            patch = {'id':i,'version':1,'content':'每周四发布稳定版'}
            result = await claude.call_tool('memory_update',patch)
            self.assertFalse(result.isError, result)
            result = await codex.call_tool('memory_read',{'id':i})
            self.assertEqual(result.structuredContent['content'],patch['content'])
            self.assertEqual(result.structuredContent['editor'],'Claude')
            self.assertTrue((await codex.call_tool('memory_update',patch)).isError)
            self.assertEqual(len(m.history(i)),2)
            await claude.call_tool('memory_write',{'title':'重复记录','content':patch['content']})
            result = await codex.call_tool('memory_consolidate',{})
            self.assertEqual(result.structuredContent['new'],1)
            result = await claude.call_tool('memory_dreams',{})
            self.assertEqual(result.structuredContent['items'][0]['kind'],'重复')
            result = subprocess.check_output([sys.executable,app,'hook'],env=self.env,
                input=json.dumps({'prompt':'稳定版什么时候发布？'}).encode())
            self.assertIn('周四',json.loads(result)['hookSpecificOutput']['additionalContext'])

    def test_recall(self):
        n = m.save(m.Note(title='长期归档', content='内容。'*120+'搜索关键字 ZEBRA',tags=['归档','备份']), '我')
        m.save(m.Note(title='文件', content='网盘路径',tags=['备份']), '我')
        self.assertIn('ZEBRA',m.search('zebra')['items'][0]['excerpt'])
        self.assertEqual(m.search('归档')['total'],2)
        self.assertEqual(m.search('归档',book='other')['total'],0)
        self.assertEqual(m.search('归档',since='2999-01-01')['total'],0)
        m.save(m.as_note(n),'我',n['id'],1,True)
        self.assertEqual(m.search('归档',deleted=True)['total'],1)
        self.assertEqual(m.search()['total'],1)
        m.save(m.as_note(n),'我',n['id'],2)
        self.assertEqual(m.search()['total'],2)

    @unittest.skipUnless(m.semantic,'MiniLM not downloaded')
    def test_multilingual(self):
        m.save(m.Note(title='饮食',content='我最喜欢的水果是苹果。'),'我')
        m.save(m.Note(title='数据库',content='连接到远程服务器必须使用专线。'),'我')
        hit = m.search('my favorite fruit')['items'][0]
        self.assertEqual(hit['title'],'饮食')
        self.assertTrue(any('双曲距离' in w for w in hit['reasons']))
        self.assertGreater(hit['score'],m.search('my favorite fruit',use_river=False)['items'][0]['score'])


if __name__ == '__main__':
    unittest.main()
