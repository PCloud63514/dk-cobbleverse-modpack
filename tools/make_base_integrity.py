#!/usr/bin/env python3
"""catalog/base-integrity.json 을 만든다.

원본 모드팩(.mrpack)과 Java 실행 환경 zip 을 catalog/release.json 에 적힌 주소에서 받아
크기와 해시를 확인한 뒤, 런처가 검사할 파일 목록(GameFiles, RuntimeFiles)을 적는다.
원본 팩 판이 바뀔 때만 다시 돌린다. 추가 모드(AdditionalMods)는 여기 넣지 않는다
(publish_pack.py 가 합친다).

  python3 tools/make_base_integrity.py [--cache <받은 파일을 둘 폴더>]
"""
import argparse, hashlib, json, os, re, sys, urllib.request, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = re.compile(r'^(saves|screenshots)/')


def fetch(url, path, size, algo, digest):
    if not (os.path.exists(path) and os.path.getsize(path) == size):
        req = urllib.request.Request(url, headers={'User-Agent': 'dk-cobbleverse-pack-tools/1.0'})
        with urllib.request.urlopen(req, timeout=300) as r, open(path + '.part', 'wb') as out:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                out.write(chunk)
        os.replace(path + '.part', path)
    h = hashlib.new(algo)
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    if os.path.getsize(path) != size or h.hexdigest() != digest.lower():
        raise SystemExit('크기 또는 해시가 release.json 과 다릅니다: ' + url)
    return path


def kind(path):
    if path.startswith('mods/'):
        return 'mod'
    if re.match(r'^(resourcepacks|shaderpacks|datapacks)/', path) or path.startswith('config/openloader/resources/'):
        return 'binary'
    if re.match(r'^kubejs/.*\.(js|class)$', path):
        return 'managed'
    return 'presence'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache', default=os.path.join(ROOT, '.cache'))
    args = ap.parse_args()
    os.makedirs(args.cache, exist_ok=True)
    rc = json.load(open(os.path.join(ROOT, 'catalog', 'release.json'), encoding='utf-8'))
    pack = fetch(rc['PackUrl'], os.path.join(args.cache, 'pack-' + rc['PackSha512'][:32] + '.mrpack'),
                 rc['PackSize'], 'sha512', rc['PackSha512'])
    java = fetch(rc['JavaUrl'], os.path.join(args.cache, 'java-' + rc['JavaSha256'][:32] + '.zip'),
                 rc['JavaSize'], 'sha256', rc['JavaSha256'])
    files = {}
    with zipfile.ZipFile(pack) as z:
        index = json.loads(z.read('modrinth.index.json'))
        deps = index['dependencies']
        if deps.get('minecraft') != rc['MinecraftVersion'] or 'fabric-loader-%s-%s' % (deps.get('fabric-loader'), deps.get('minecraft')) != rc['FabricVersion']:
            raise SystemExit('팩의 마인크래프트·패브릭 판이 release.json 과 다릅니다: %r' % deps)
        for f in index['files']:
            if (f.get('env') or {}).get('client') == 'unsupported':
                continue
            p = f['path'].replace('\\', '/')
            if SKIP.match(p) or p == 'servers.dat':
                continue
            files[p] = {'Kind': kind(p), 'Path': p, 'Hash': f['hashes']['sha512'], 'Algorithm': 'SHA512', 'Size': f['fileSize']}
        for prefix in ('overrides/', 'client-overrides/'):
            for info in z.infolist():
                if not info.filename.startswith(prefix) or info.filename.endswith('/'):
                    continue
                p = info.filename[len(prefix):].replace('\\', '/')
                if SKIP.match(p) or p == 'servers.dat':
                    continue
                files[p] = {'Kind': kind(p), 'Path': p, 'Hash': hashlib.sha256(z.read(info)).hexdigest(), 'Algorithm': 'SHA256', 'Size': info.file_size}
    runtime, javaw = [], ''
    with zipfile.ZipFile(java) as z:
        for info in z.infolist():
            if info.filename.endswith('/'):
                continue
            p = info.filename.replace('\\', '/')
            runtime.append({'Kind': 'runtime', 'Path': p, 'Hash': hashlib.sha256(z.read(info)).hexdigest(), 'Algorithm': 'SHA256', 'Size': info.file_size})
            if p.endswith('/bin/javaw.exe'):
                javaw = p
    if not javaw:
        raise SystemExit('Java zip 에 bin/javaw.exe 가 없습니다.')
    result = {
        'RuntimeFiles': sorted(runtime, key=lambda e: e['Path']),
        'GameFiles': [files[k] for k in sorted(files)],
        'RuntimeDirectory': 'runtime/java-' + rc['JavaVersion'] + '-' + rc['JavaSha256'][:16],
        'JavaRelativePath': javaw,
    }
    out = os.path.join(ROOT, 'catalog', 'base-integrity.json')
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, ensure_ascii=False, separators=(',', ':'))
        f.write('\n')
    print('게임 파일 %d (모드 %d), Java 파일 %d -> %s' % (len(files), sum(1 for e in files.values() if e['Kind'] == 'mod'), len(runtime), out))


if __name__ == '__main__':
    main()
