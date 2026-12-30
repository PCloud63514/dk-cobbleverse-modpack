# DK COBBLEVERSE 모드팩 카탈로그

서명된 업데이트 채널로 DK Cobbleverse Launcher(v0.3.0 EXE)에 모드 구성을 알리는 공개 저장소입니다.
런처는 이 저장소의 파일을 `raw.githubusercontent.com` 에서 그냥 받습니다. 받는 쪽은 GitHub 계정도 git 도 필요 없습니다.
COBBLEVERSE 1.8.1 / Minecraft 1.21.1 / Fabric Loader 0.19.5 / Java 21 기준이고, 이 값은 배포 도구가 검사합니다.

## 구조

| 경로 | 설명 |
|---|---|
| `catalog/release.json` | 팩 구성(원본 모드팩 주소·해시, 추가 모드 목록, 서버 주소). **사람이 고치는 파일** |
| `catalog/base-integrity.json` | 원본 모드팩과 Java 의 파일 목록. `tools/make_base_integrity.py` 가 만든다. 손으로 고치지 않는다 |
| `catalog/client-patches.json` | `{ "Patches": [ ... ] }` 클라이언트 설정 패치 |
| `security/update-public-key.xml` | 서명 검증용 공개키 |
| `tools/publish_pack.py` | 팩 패키지와 서명 채널을 만드는 도구(python3, openssl) |
| `tools/make_base_integrity.py` | 원본 모드팩 판이 바뀔 때 기준 목록을 다시 만드는 도구 |
| `packs/<revision>/pack.zip` | 만들어진 패키지. 한 번 올리면 바꾸지 않는다 |
| `channels/stable.json` | 서명된 채널(가장 새 revision 을 가리킨다) |
| `docs/` | 배포 설명과 업데이트 기록 |

## 모드 구성 바꾸기

`catalog/release.json`:

- `AdditionalMods`: `[{ Path, Url, Size, Sha256, Source }]` 원본 팩에 더할 모드. `mods/*.jar` 만.
- `AdditionalFiles`: 같은 모양. `resourcepacks|shaderpacks|datapacks/*.zip` 도 된다.
- `RetiredFiles`: `string[]` 원본 팩에서 뺄 파일(`mods/`, `resourcepacks/`, `shaderpacks/`, `datapacks/` 아래).
- `ResourcePacks`, `DisabledResourcePacks`: 켜거나 끌 리소스팩 ID.

`Url` 은 `cdn.modrinth.com`, `mediafilez.forgecdn.net`(CurseForge), GitHub 릴리스만 받습니다(런처가 그 밖의 곳은 거절합니다).
`Size` 와 `Sha256` 은 실제 받은 파일로 확인해 넣습니다. 모드 JAR 를 이 저장소에 올리지 않고 공식 배포 주소만 가리킵니다.
서버의 모드도 같이 맞춰야 합니다. 이 저장소는 클라이언트만 다룹니다.

## 올리는 순서

1. `catalog/` 를 고친다. (원본 COBBLEVERSE 판을 바꿨으면 `python3 tools/make_base_integrity.py`)
2. 검증만: `python3 tools/publish_pack.py --validate-only` (키 필요 없음, 아무것도 쓰지 않음)
3. 만들기: `python3 tools/publish_pack.py --key <개인키 PEM 경로>`
4. 새로 생긴 `packs/<revision>/`, `channels/stable.json`, `docs/updates/` 를 **한 커밋으로** 올린다. 채널만 먼저 올리면 런처가 아직 없는 패키지를 찾는다.
5. 친구들은 같은 EXE 를 그대로 쓴다. 다음에 런처를 열면 업데이트 버튼이 나온다.

Minecraft·Fabric·Java 판을 바꾸는 일은 런처 EXE 도 새로 내야 합니다.

## 보안

- 개인키는 이 저장소에 없습니다. 올리지 않습니다(`.gitignore`). 공개키만 있습니다.
- 서명은 RSA-3072, SHA-256, PKCS#1 v1.5 입니다. 개인키를 잃으면 새 키로 런처 EXE 를 다시 내야 합니다.
- 월드, 서버 목록, `options.txt` 같은 사용자 데이터는 업데이트 대상이 아닙니다.

자세한 것은 [docs/PUBLISHING.md](docs/PUBLISHING.md).
