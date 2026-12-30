#!/usr/bin/env python3
"""서명된 업데이트 팩(packs/<revision>/pack.zip + channels/stable.json)을 만든다.

catalog/ 의 release.json, base-integrity.json, client-patches.json 으로 무결성 목록을 합치고,
팩 ZIP 을 만들고, RSA-3072 개인키로 채널 descriptor 에 서명한다(RSA, SHA-256, PKCS#1 v1.5).
python3 와 openssl 만 쓴다. 개인키는 이 저장소 밖에 두고 --key 나 환경 변수
DK_COBBLEVERSE_SIGNING_KEY 로 경로만 넘긴다. 키 내용은 출력하지 않는다.

  python3 tools/publish_pack.py --validate-only
  python3 tools/publish_pack.py --key <개인키 PEM 경로> [--revision N] [--version 라벨]

이미 있는 revision 은 덮어쓰지 않는다. catalog/, security/ 는 고치지 않는다.
"""
import argparse, base64, datetime, hashlib, io, json, os, re, shutil, subprocess, sys, tempfile, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACK_ID = 'dk-cobbleverse'
MINIMUM_LAUNCHER = '0.3.2'
MINECRAFT = '1.21.1'
FABRIC = 'fabric-loader-0.19.5-1.21.1'
FONT_TEMPLATE = os.path.join(ROOT, 'catalog', 'font-template.zip')
MODERN_TEMPLATE = os.path.join(ROOT, 'catalog', 'modern-text.zip')
URL_BASE = 'https://raw.githubusercontent.com/PCloud63514/dk-cobbleverse-modpack/main'
RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {'COM%d' % i for i in range(1, 10)} | {'LPT%d' % i for i in range(1, 10)}
USER_DATA = {'saves', 'screenshots', 'logs', 'crash-reports', 'backups', 'journeymap', 'schematics', 'hotbar.nbt',
             'servers.dat', 'servers.dat_old', 'usercache.json', 'usernamecache.json', 'launcher_profiles.json',
             'options.txt', 'optionsof.txt', 'optionsshaders.txt', 'realms_persistence.json'}
MANAGED_ROOTS = ('mods', 'resourcepacks', 'shaderpacks', 'datapacks')


def fail(msg):
    raise SystemExit('오류: ' + msg)


def is_hex(value, length):
    return isinstance(value, str) and len(value) == length and re.fullmatch(r'[0-9a-fA-F]+', value) is not None


def safe_path(path, what, roots=()):
    if not isinstance(path, str) or not path or '\\' in path or path.startswith('/') or re.match(r'^[A-Za-z]:', path) or re.search(r'[\x00-\x1f<>:"|?*]', path):
        fail('%s: 안전하지 않은 경로 %r' % (what, path))
    segs = path.split('/')
    for s in segs:
        if s in ('', '.', '..') or s.endswith('.') or s.endswith(' ') or s.split('.')[0].upper() in RESERVED:
            fail('%s: 안전하지 않은 경로 %r' % (what, path))
    if segs[0].lower() in USER_DATA:
        fail('%s: 사용자 데이터 경로는 쓸 수 없습니다 %r' % (what, path))
    if roots and (segs[0] not in roots or len(segs) < 2):
        fail('%s: %s 아래여야 합니다 %r' % (what, ', '.join(roots), path))


def additional_path(path, what):
    safe_path(path, what, MANAGED_ROOTS)
    if path.startswith('mods/'):
        if path.count('/') != 1 or not path.lower().endswith('.jar'):
            fail('%s: mods/ 아래 .jar 파일 하나여야 합니다 %r' % (what, path))
    elif not path.lower().endswith('.zip'):
        fail('%s: .zip 파일이어야 합니다 %r' % (what, path))


def read_channel(path):
    env = json.load(open(path, encoding='utf-8'))
    return json.loads(base64.b64decode(env['Payload']).decode('utf-8'))


def public_key_numbers(xml_path):
    xml = open(xml_path, encoding='utf-8-sig').read()
    m = re.search(r'<Modulus>([^<]+)</Modulus>\s*<Exponent>([^<]+)</Exponent>', xml)
    if not m:
        fail('security/update-public-key.xml 형식이 올바르지 않습니다.')
    return base64.b64decode(m.group(1)).hex(), base64.b64decode(m.group(2)).hex()


def openssl(args, data=None):
    p = subprocess.run(['openssl'] + args, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != 0:
        fail('openssl ' + args[0] + ' 실패')
    return p.stdout


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--key', default=os.environ.get('DK_COBBLEVERSE_SIGNING_KEY', ''))
    ap.add_argument('--revision', type=int, default=0)
    ap.add_argument('--version', default='')
    ap.add_argument('--validate-only', action='store_true')
    args = ap.parse_args()

    catalog = os.path.join(ROOT, 'catalog')
    channel_path = os.path.join(ROOT, 'channels', 'stable.json')
    release_bytes = open(os.path.join(catalog, 'release.json'), 'rb').read()
    patches_bytes = open(os.path.join(catalog, 'client-patches.json'), 'rb').read()
    release = json.loads(release_bytes.decode('utf-8'))
    base = json.load(open(os.path.join(catalog, 'base-integrity.json'), encoding='utf-8'))
    patches = json.loads(patches_bytes.decode('utf-8')).get('Patches') or []

    current = read_channel(channel_path)['Revision'] if os.path.exists(channel_path) else 0
    revision = args.revision or current + 1
    if revision <= current:
        fail('Revision(%d)은 지금 채널(%d)보다 커야 합니다.' % (revision, current))
    version = args.version or '%s.%d' % (datetime.date.today().strftime('%Y.%m.%d'), revision)
    if not re.fullmatch(r'[0-9A-Za-z][0-9A-Za-z._+-]{0,63}', version):
        fail('Version 은 영숫자와 ._+- 64자 이하여야 합니다.')
    pack_dir = os.path.join(ROOT, 'packs', str(revision))
    notes_dir = os.path.join(ROOT, 'docs', 'updates')
    if not args.validate_only and (os.path.exists(pack_dir) or os.path.exists(os.path.join(notes_dir, '%d.md' % revision))):
        fail('packs/%d 가 이미 있습니다. 올린 revision 은 덮어쓰지 않습니다.' % revision)

    if release.get('MinecraftVersion') != MINECRAFT or release.get('FabricVersion') != FABRIC:
        fail('MinecraftVersion 은 %s, FabricVersion 은 %s 이어야 합니다(바꾸려면 런처도 새로 내야 합니다).' % (MINECRAFT, FABRIC))
    if release.get('ProfileId') != PACK_ID or not release.get('ProfileName') or not release.get('PackVersion'):
        fail('ProfileId 는 %s 이고 ProfileName, PackVersion 이 있어야 합니다.' % PACK_ID)
    if not is_hex(release.get('PackSha512'), 128) or not is_hex(release.get('JavaSha256'), 64):
        fail('PackSha512/JavaSha256 형식이 올바르지 않습니다.')
    for key in ('PackSize', 'JavaSize'):
        if not isinstance(release.get(key), int) or release[key] <= 0:
            fail(key + ' 는 양의 정수여야 합니다.')
    korean, hanna, modern = release.get('Korean'), release.get('HannaFont'), release.get('ModernText')
    if korean is not None:
        for k in ('Resource', 'Overrides'):
            if not str(korean.get(k + 'Url', '')).startswith('https://moru.gg/') or not is_hex(korean.get(k + 'Sha256'), 64) or not isinstance(korean.get(k + 'Size'), int) or korean[k + 'Size'] <= 0:
                fail('Korean.%s: Url(https://moru.gg/), Sha256, Size 가 필요합니다.' % k)
    if hanna is not None:
        if not str(hanna.get('ArchiveUrl', '')).startswith('https://woowahan-cdn.woowahan.com/') or not is_hex(hanna.get('ArchiveSha256'), 64) or not is_hex(hanna.get('FontSha256'), 64) \
                or not isinstance(hanna.get('ArchiveSize'), int) or not isinstance(hanna.get('FontSize'), int) or hanna['ArchiveSize'] <= 0 or hanna['FontSize'] <= 0 or not hanna.get('ArchiveEntry'):
            fail('HannaFont: ArchiveUrl(woowahan), ArchiveSha256, ArchiveSize, ArchiveEntry, FontSha256, FontSize 가 필요합니다.')
        if hanna.get('ResourcePackId') or hanna.get('FontPath'):
            fail('HannaFont.ResourcePackId/FontPath 는 기본값만 씁니다.')
        if not os.path.isfile(FONT_TEMPLATE):
            fail('HannaFont 가 있는데 catalog/font-template.zip 이 없습니다.')
    if modern is not None:
        if not isinstance(modern.get('Mod'), dict):
            fail('ModernText.Mod 가 필요합니다.')
        if not os.path.isfile(MODERN_TEMPLATE):
            fail('ModernText 가 있는데 catalog/modern-text.zip 이 없습니다.')
    for name in ('ResourcePacks', 'DisabledResourcePacks'):
        for pid in release.get(name) or []:
            if not isinstance(pid, str) or '..' in pid or not re.fullmatch(r'[A-Za-z0-9._ \-]+(/[A-Za-z0-9._ \-]+)?', pid):
                fail('%s 의 ID %r 가 올바르지 않습니다.' % (name, pid))

    retired = []
    for r in list(release.get('RetiredFiles') or []) + list((modern or {}).get('DisabledMods') or []):
        safe_path(r, 'RetiredFiles', MANAGED_ROOTS)
        retired.append(r)
    additional = []
    for name in ('AdditionalMods', 'AdditionalFiles'):
        for i, item in enumerate(release.get(name) or []):
            what = '%s[%d]' % (name, i)
            additional_path(item.get('Path'), what)
            if not str(item.get('Url', '')).startswith('https://') or not isinstance(item.get('Size'), int) or item['Size'] <= 0 or not is_hex(item.get('Sha256'), 64):
                fail(what + ': Url(https), Size, Sha256 이 필요합니다.')
            additional.append(item)
    if modern is not None:
        item = modern['Mod']
        additional_path(item.get('Path'), 'ModernText.Mod')
        if not str(item.get('Path', '')).startswith('mods/') or not str(item.get('Url', '')).startswith('https://') or not isinstance(item.get('Size'), int) or item['Size'] <= 0 or not is_hex(item.get('Sha256'), 64):
            fail('ModernText.Mod: Path(mods/), Url(https), Size, Sha256 이 필요합니다.')
        additional.append(item)

    game = {e['Path']: e for e in base['GameFiles']}
    removed = 0
    for r in retired:
        for k in list(game):
            if k.lower() == r.lower() or k.lower().startswith(r.lower() + '/'):
                del game[k]
                removed += 1

    def put(entry):
        for k in game:
            if k != entry['Path'] and k.lower() == entry['Path'].lower():
                fail('경로 %r 가 %r 와 대소문자만 다릅니다.' % (entry['Path'], k))
        game[entry['Path']] = entry

    for a in additional:
        put({'Kind': 'mod' if a['Path'].startswith('mods/') else 'binary', 'Path': a['Path'], 'Hash': a['Sha256'].lower(), 'Algorithm': 'SHA256', 'Size': a['Size']})
    extra_resources = []
    if korean is not None:
        put({'Kind': 'binary', 'Path': 'resourcepacks/COBBLEVERSE-ko.zip', 'Hash': korean['ResourceSha256'].lower(), 'Algorithm': 'SHA256', 'Size': korean['ResourceSize']})
    if hanna is not None:
        data = open(FONT_TEMPLATE, 'rb').read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                safe_path(info.filename, 'font-template ' + info.filename)
                if info.filename.lower().endswith('.ttf'):
                    fail('font-template.zip 에는 실제 TTF 를 넣지 않습니다.')
                body = z.read(info.filename)
                put({'Kind': 'binary', 'Path': 'resourcepacks/DK2611-HannaAir/' + info.filename, 'Hash': hashlib.sha256(body).hexdigest(), 'Algorithm': 'SHA256', 'Size': len(body)})
        put({'Kind': 'binary', 'Path': 'resourcepacks/DK2611-HannaAir/assets/dk2611/font/bmhannaair.ttf', 'Hash': hanna['FontSha256'].lower(), 'Algorithm': 'SHA256', 'Size': hanna['FontSize']})
        extra_resources.append(('font-template.zip', data))
    if modern is not None:
        data = open(MODERN_TEMPLATE, 'rb').read()
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue
                safe_path(info.filename, 'modern-text ' + info.filename, ('config',))
                body = z.read(info.filename)
                put({'Kind': 'presence', 'Path': info.filename, 'Hash': hashlib.sha256(body).hexdigest(), 'Algorithm': 'SHA256', 'Size': len(body)})
        extra_resources.append(('modern-text.zip', data))
    for i, p in enumerate(patches):
        path, mode, content = p.get('Path'), p.get('Mode'), p.get('Content')
        what = 'Patch[%d] %r' % (i, path)
        if mode not in ('json', 'toml', 'properties', 'options', 'text') or not isinstance(content, str):
            fail(what + ': Mode 는 json|toml|properties|options|text, Content 는 문자열이어야 합니다.')
        if path == 'options.txt':
            if mode != 'options':
                fail(what + ": options.txt 는 Mode 'options' 만 됩니다.")
            continue
        safe_path(path, what, ('config',))
        if path in game and game[path]['Kind'] != 'presence':
            fail(what + ': 이미 해시로 관리되는 경로입니다.')
        data = content.encode('utf-8')
        put({'Kind': 'presence', 'Path': path, 'Hash': hashlib.sha256(data).hexdigest(), 'Algorithm': 'SHA256', 'Size': len(data)})

    manifest = {'RuntimeFiles': base['RuntimeFiles'], 'GameFiles': [game[k] for k in sorted(game)],
                'RuntimeDirectory': base['RuntimeDirectory'], 'JavaRelativePath': base['JavaRelativePath']}
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, separators=(',', ':')).encode('utf-8')

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, data in (('release.json', release_bytes), ('integrity-manifest.json', manifest_bytes), ('client-patches.json', patches_bytes)) + tuple(extra_resources):
            info = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 0
            info.external_attr = 0
            z.writestr(info, data)
    pack_bytes = buf.getvalue()
    pack_sha = hashlib.sha256(pack_bytes).hexdigest()
    summary = {'PackId': PACK_ID, 'Version': version, 'Revision': revision,
               'PackageUrl': '%s/packs/%d/pack.zip' % (URL_BASE, revision), 'PackageSha256': pack_sha, 'PackageSize': len(pack_bytes),
               'GameFileCount': len(game), 'RetiredRemoved': removed, 'AdditionalFiles': len(additional), 'PatchCount': len(patches),
               'ValidateOnly': args.validate_only}
    if args.validate_only:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    if not args.key or not os.path.isfile(args.key):
        fail('개인키 파일이 없습니다. --key 나 DK_COBBLEVERSE_SIGNING_KEY 로 경로를 주세요.')
    real = os.path.realpath(args.key)
    if real.startswith(os.path.realpath(ROOT) + os.sep):
        fail('개인키를 저장소 안에 두지 마세요.')
    modulus, exponent = public_key_numbers(os.path.join(ROOT, 'security', 'update-public-key.xml'))
    key_modulus = openssl(['rsa', '-in', args.key, '-noout', '-modulus']).decode().strip().split('=', 1)[1].lower()
    if key_modulus.lstrip('0') != modulus.lstrip('0') or int(exponent, 16) != 65537 or len(bytes.fromhex(modulus)) != 384:
        fail('개인키가 security/update-public-key.xml 과 맞지 않거나 RSA-3072 가 아닙니다.')

    descriptor = {'Schema': 1, 'PackId': PACK_ID, 'Revision': revision, 'Version': version, 'MinimumLauncher': MINIMUM_LAUNCHER,
                  'PackageUrl': summary['PackageUrl'], 'PackageSha256': pack_sha, 'PackageSize': len(pack_bytes)}
    payload = json.dumps(descriptor, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    signature = openssl(['dgst', '-sha256', '-sign', args.key], payload)
    if len(signature) != 384:
        fail('서명 길이가 RSA-3072 가 아닙니다.')
    with tempfile.TemporaryDirectory() as tmp:
        pub, sig = os.path.join(tmp, 'pub.pem'), os.path.join(tmp, 'sig')
        open(pub, 'wb').write(openssl(['rsa', '-in', args.key, '-pubout']))
        open(sig, 'wb').write(signature)
        openssl(['dgst', '-sha256', '-verify', pub, '-signature', sig], payload)
    envelope = {'Schema': 1, 'Payload': base64.b64encode(payload).decode(), 'Signature': base64.b64encode(signature).decode()}
    notes = '\n'.join([
        '# DK COBBLEVERSE 업데이트 %s (revision %d)' % (version, revision), '',
        '- 날짜: %s' % datetime.date.today().isoformat(), '- Revision: %d' % revision, '- Version: %s' % version,
        '- COBBLEVERSE %s / Minecraft %s / Fabric Loader 0.19.5 / Java %s' % (release['PackVersion'], release['MinecraftVersion'], release['JavaVersion']),
        '- 패키지: packs/%d/pack.zip (SHA-256 %s, %d bytes)' % (revision, pack_sha, len(pack_bytes)),
        '- 관리 파일 수: %d, 폐기된 파일 제거: %d, 추가 파일: %d' % (len(game), removed, len(additional)), '',
        '월드, 서버 목록, 옵션 같은 사용자 데이터는 자동 업데이트 대상이 아닙니다.', ''])

    os.makedirs(os.path.join(ROOT, 'channels'), exist_ok=True)
    os.makedirs(notes_dir, exist_ok=True)
    os.makedirs(pack_dir)
    try:
        open(os.path.join(pack_dir, 'pack.zip'), 'wb').write(pack_bytes)
        for name in ('%d.md' % revision, 'latest.md'):
            open(os.path.join(notes_dir, name), 'w', encoding='utf-8', newline='\n').write(notes)
        tmp_channel = channel_path + '.tmp'
        open(tmp_channel, 'w', encoding='utf-8', newline='\n').write(json.dumps(envelope, indent=2) + '\n')
        os.replace(tmp_channel, channel_path)
    except Exception:
        shutil.rmtree(pack_dir, ignore_errors=True)
        raise
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
