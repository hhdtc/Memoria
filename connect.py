"""Register local MCP clients and print a ready-to-merge UserPromptSubmit configuration."""
import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

app = str(Path(__file__).resolve().with_name('app.py'))
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--compose', action='store_true', help='Use the running Docker Compose service')
parser.add_argument('--register', nargs='+', choices=['codex','claude'])
parser.add_argument('--book', help='Limit automatic recall to this notebook')
parser.add_argument('--budget', type=int, default=400, help='Approximate token budget per prompt')
opts = parser.parse_args()
if opts.compose:
    compose = str(Path(app).with_name('compose.yaml'))
    prefix = ['docker', 'compose', '-f', compose, 'exec', '-T', 'memoria', 'python', 'app.py']
else:
    prefix = [sys.executable, app]
failed = []
for name in opts.register or []:
    cli = shutil.which(name)
    if not cli:
        failed.append(name)
        continue
    scope = ['--scope','user'] if name == 'claude' else []
    cmd = [cli,'mcp','add',*scope,'memoria','--',*prefix,'mcp','--agent',name.title()]
    if subprocess.run(cmd).returncode:
        failed.append(name)

hook = [*prefix, 'hook', '--budget',str(opts.budget)]
if opts.book:
    hook += ['--book',opts.book]
command = subprocess.list2cmdline(hook) if os.name == 'nt' else shlex.join(hook)
print('可选自动召回配置（请合并到已有配置，未自动写入）：')
print(json.dumps({'hooks':{'UserPromptSubmit':[{'hooks':[{
    'type':'command','command':command,'timeout':15}]}]}}, indent=2, ensure_ascii=False))
if failed:
    sys.exit('注册失败，请检查 CLI 是否已安装、是否已有同名服务：' + ', '.join(failed))
