"""Download and verify the optional multilingual MiniLM encoder."""
import hashlib
import shutil
import urllib.request
from pathlib import Path

folder = Path(__file__).resolve().parent / 'model'
files = {
    'onnx/model_quantized.onnx': '66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc',
    'tokenizer.json': 'b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441',
}

if __name__ == '__main__':
    folder.mkdir(exist_ok=True)
    for name, digest in files.items():
        target = folder / Path(name).name
        if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            continue
        print('Downloading', name)
        tmp = target.with_suffix('.part')
        url = 'https://huggingface.co/Xenova/paraphrase-multilingual-MiniLM-L12-v2/resolve/main/' + name
        with urllib.request.urlopen(url, timeout=120) as src, tmp.open('wb') as dest:
            shutil.copyfileobj(src, dest)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != digest:
            raise ValueError('Model checksum mismatch')
        tmp.replace(target)
