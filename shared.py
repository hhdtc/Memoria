"""Small stdlib-only client and idle-expiring local worker for one database.

No pickle or remote commands. Prove possession of the per-run key in both
directions before sending any prompt, even if a stale port has been reused.
"""
import hmac
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
DB = Path(os.getenv('MEMORIA_DB', ROOT/'data/memory.db')).expanduser().resolve()
ENDPOINT = Path(str(DB)+'.memoria')
HOST = '127.0.0.1'
IDLE = 900


def _proof(key, message):
    return hmac.digest(key, message, 'sha256')


def _call(action, args, timeout=12):
    port, key = ENDPOINT.read_text().split()
    key = bytes.fromhex(key)
    with socket.create_connection((HOST,int(port)),timeout=.5) as conn, conn.makefile('rb') as stream:
        conn.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
        nonce = os.urandom(32)
        conn.sendall(nonce)
        conn.settimeout(timeout)
        peer = stream.read(32)
        if len(peer)!=32 or not hmac.compare_digest(stream.read(32),_proof(key,nonce+peer)):
            raise ConnectionError('Invalid engine')
        body = json.dumps([action,args],ensure_ascii=False).encode()+b'\n'
        conn.sendall(_proof(key,peer+nonce)+body)
        raw = stream.readline()
        if not raw:
            raise ConnectionError('Engine disconnected')
        result = json.loads(raw)
        if 'error' in result:
            raise RuntimeError(result['error'])
        return result['data']


def stop():
    try:
        _call('stop',{})
    except (ValueError,OSError):
        return
    for _ in range(40):
        if not ENDPOINT.exists():
            break
        time.sleep(.025)


def _request(action, args):
    try:
        return _call(action,args)
    except (OSError,ValueError):
        pass
    flags = dict(creationflags=subprocess.CREATE_NO_WINDOW) if os.name=='nt' else dict(start_new_session=True)
    with open(os.devnull,'r+b') as null:
        child = subprocess.Popen([sys.executable,str(ROOT/'shared.py')],
            env=dict(os.environ,MEMORIA_DB=str(DB)),stdin=null,stdout=null,stderr=null,**flags)
    # Reap a worker if this client stays alive longer than its idle timeout.
    import threading
    threading.Thread(target=child.wait,daemon=True).start()
    for _ in range(80):
        time.sleep(.025)
        try:
            return _call(action,args)
        except (OSError,ValueError):
            if child.returncode not in (None,0):
                break
    raise ConnectionError('Memoria worker unavailable')


def request(action, args):
    if os.getenv('MEMORIA_SHARED','1') != '0':
        try:
            return _request(action,args)
        except (OSError,ValueError):
            pass  # Restricted clients can still run entirely in process.
    return _local(action,args)


def _local(action,args):
    import memory
    if action=='backend':
        from indexer import BACKEND
        return BACKEND
    if action=='search':
        return memory.search(**args)
    if action=='embed':
        v = memory.vector(args)
        return v.tobytes().hex() if v is not None else None
    raise ValueError('Unsupported operation')


def embed(text):
    import numpy as np
    raw = request('embed',text)
    return np.frombuffer(bytes.fromhex(raw),dtype=np.float32) if raw else None


def serve():
    # A single writer holds the lease even during startup. OS releases it on crash.
    DB.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    lease = open(str(ENDPOINT)+'.lock','a+b')
    try:
        if os.name=='nt':
            import msvcrt
            lease.seek(0)
            msvcrt.locking(lease.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(lease,fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return
    key = os.urandom(32)
    with socket.socket() as server:
        server.bind((HOST,0))
        server.listen(32)
        server.settimeout(2)
        with tempfile.NamedTemporaryFile(dir=DB.parent,delete=False,mode='w') as f:
            f.write(f'{server.getsockname()[1]} {key.hex()}')
        os.replace(f.name,ENDPOINT)
        deadline = time.monotonic()+IDLE
        try:
            while time.monotonic()<deadline and ENDPOINT.exists():
                try:
                    conn,_ = server.accept()
                except socket.timeout:
                    continue
                try:
                    with conn, conn.makefile('rb') as stream:
                        conn.settimeout(2)
                        nonce = stream.read(32)
                        if len(nonce)!=32:
                            continue
                        peer = os.urandom(32)
                        conn.sendall(peer+_proof(key,nonce+peer))
                        if not hmac.compare_digest(stream.read(32),_proof(key,peer+nonce)):
                            continue
                        action,args = json.loads(stream.readline(1<<20))
                        if action=='stop':
                            conn.sendall(b'{"data":true}\n')
                            return
                        try:
                            result = {'data':_local(action,args)}
                        except Exception as exc:
                            result = {'error':str(exc)}
                        conn.sendall(json.dumps(result,ensure_ascii=False).encode()+b'\n')
                        deadline = time.monotonic()+IDLE
                except (OSError, ValueError, TypeError):
                    continue
        finally:
            ENDPOINT.unlink(missing_ok=True)
            lease.close()


if __name__ == '__main__':
    serve()
