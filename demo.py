from datetime import datetime, timezone, timedelta
import json
import memory as m

items = [
('我','个人偏好','我的沟通与协作偏好','默认用中文交流，先给结论，再展开必要的细节。涉及技术选型时，列出不同方案的取舍和推荐理由。','沟通偏好 协作',True),
('Codex','项目开发','Memoria 系统架构','以 SQLite 作为统一存储，MCP 服务和网页共用同一个数据库。启用 WAL 模式，让多个客户端可以并发读写。','架构 SQLite MCP',True),
('Claude','研究笔记','VCP 的记忆召回机制','从日记片段出发，将语义相似度与关键词匹配结合，再通过标签共现找到没有直接提及的相关记忆。','VCP 记忆检索',False),
('Codex','项目开发','Git 提交规范','提交信息遵循 Conventional Commits，使用 feat、fix、docs 等前缀。每次提交只处理一个独立的变更。','Git 工作流',False),
('我','灵感收集','让记忆像花园一样生长','试着把记忆之间的关联画成一张可探索的地图。相似主题聚成小岛，偶然的连接也许会带来新的灵感。','灵感 可视化',False),
('Claude','个人偏好','界面设计偏好','喜欢温暖的米白底色、克制的配色和充足的留白。强调色只用于需要聚焦的操作和重点信息。','设计 偏好',False),
('Claude','研究笔记','多语言向量模型选型','MiniLM 可以在本地执行推理，将中英文句子映射到同一个 384 维向量空间，支持跨语言搜索。','模型 记忆检索',False),
('Codex','项目开发','多客户端的版本冲突处理','更新前读取当前版本号。遇到并发修改，重新加载最新内容，合并变更后再提交。','协作 SQLite',False),
('我','灵感收集','每周回顾清单','每周五整理项目进度、值得保留的决定和待验证的假设。把可复用的做法整理为简短的工作笔记。','工作流 复盘',False),
('我','个人偏好','文档阅读习惯','长文保留摘要和小标题，重要判断附上原始资料的链接，方便后续核对。','偏好 文档',False),
('Codex','项目开发','本地环境配置','Web 界面默认使用 3000 端口。Claude Code 和 Codex 通过 stdio 启动各自的 MCP 进程。','MCP 工作流',False),
('Claude','研究笔记','标签共现与联想','统计笔记本内经常一起出现的标签，降低高频标签的权重，避免无关记忆占据搜索结果。','VCP 标签',False)]
def seed():
    for k, (a,b,t,s,tags,p) in enumerate(items):
        n = m.save(m.Note(title=t,content=s,book=b,tags=tags.split(),pinned=p),a)
        stamp = (datetime.now(timezone.utc)-timedelta(minutes=[6,28,65,180,360,550,1460,2010,2880,4050,5660,7020][k])).isoformat()
        n.update(created=stamp,updated=stamp)
        with m.connect(True) as c:
            c.execute('UPDATE notes SET created=?, updated=? WHERE id=?',(stamp,stamp,n['id']))
            c.execute('UPDATE history SET snapshot=? WHERE id=?',(json.dumps(n),n['id']))
