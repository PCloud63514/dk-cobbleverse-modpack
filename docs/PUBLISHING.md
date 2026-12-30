# 배포 상세 (tools/publish_pack.py)

## 인자

| 이름 | 기본값 | 설명 |
|---|---|---|
| `--key` | 환경 변수 `DK_COBBLEVERSE_SIGNING_KEY` | RSA-3072 개인키 PEM 의 경로. 저장소 안의 경로는 거절한다 |
| `--revision` | 채널 Revision + 1 (없으면 1) | 지금 채널보다 커야 한다 |
| `--version` | `yyyy.MM.dd.<revision>` | 사람이 읽는 라벨(영숫자와 `._+-`, 64자 이하) |
| `--validate-only` | 꺼짐 | 키 없이 검사와 합치기만 하고 아무것도 쓰지 않는다 |

## 하는 일

1. `catalog/release.json`, `base-integrity.json`, `client-patches.json` 을 읽고 검사한다(Minecraft 1.21.1, Fabric 0.19.5, 해시·크기·주소·경로. `..`, 절대 경로, `\`, 윈도우 예약 이름, 사용자 데이터 경로는 거절).
2. 무결성 목록을 합친다.
   - `RetiredFiles` 의 경로와 그 아래를 뺀다.
   - `AdditionalMods`, `AdditionalFiles` 를 더한다. `mods/` 는 `Kind: mod`, 그 밖은 `binary`, SHA256.
   - `client-patches.json` 의 `config/` 경로는 `presence`(있는지만 본다). `options.txt` 는 넣지 않는다.
3. `pack.zip` 을 만든다. 안에는 `release.json`, `integrity-manifest.json`, `client-patches.json` 셋뿐이다.
4. 개인키가 `security/update-public-key.xml` 과 짝인지 확인하고 descriptor 에 서명한 뒤 스스로 검증한다.
5. `packs/<revision>/pack.zip`, `docs/updates/<revision>.md`, `docs/updates/latest.md`, `channels/stable.json` 을 쓴다.

`catalog/`, `security/` 는 고치지 않는다.

## 채널 형식

`channels/stable.json`:

```json
{ "Schema": 1, "Payload": "<base64 UTF-8 descriptor JSON>", "Signature": "<base64 RSA-SHA256 PKCS#1 서명(payload 바이트)>" }
```

Descriptor:

```json
{ "Schema": 1, "PackId": "dk-cobbleverse", "Revision": 1, "Version": "...", "MinimumLauncher": "0.3.0",
  "PackageUrl": "https://raw.githubusercontent.com/PCloud63514/dk-cobbleverse-modpack/main/packs/<revision>/pack.zip",
  "PackageSha256": "...", "PackageSize": 0 }
```

## 런처에 내장하는 것

런처 EXE 를 새로 낼 때는 `catalog/release.json`, `pack.zip` 안의 `integrity-manifest.json`, `security/update-public-key.xml`,
`channels/stable.json`(→ `bootstrap-channel.json`), `packs/<revision>/pack.zip`(→ `bootstrap-pack.zip`)을 런처 소스 폴더로 옮겨 빌드한다.
