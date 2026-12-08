# G08 SAG の検査と `live_smoke`（C2 4.1〜4.5、E 36、E.Z40）

> 文書の状態：**DRAFT**（2026-12-08 UTC。実装の前に 2〜4 章を書き、1・5〜10 章は実装と試験の後に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 元：G01 の計画書（`docs/reviews/G01_PHASE3A_ADVANCE_PLAN.md`）6.2 の G08 の行。設計 C2 3・4・9・13・14 章、E 36 章と E.Z40。
> 始めの木：`dev/pre-3a` `f0baf1c`（G06d の Q10 の文書の commit）。始める前の先頭：A `1a51f1b`、B `f9927de`、main `d0b8635`。A は G06d の push の後に `9689597` から進んだ。`f0baf1c` と新しい A は `git merge-tree` で衝突なく合わさり、変えたファイルの重なりは 0【確認】。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- 新しい module `src/agent_core/safety/sag_checks.py` に、保存の認可（SAG）の検査を書いた。既存の `sag.py`（Phase 1 の `admit_synthetic`）と、他のどのファイルも変えていない。`pyproject.toml` の契約も変えていない【確認：`f0baf1c..2c81f12` の差分は新しい 2 file だけ】。
  - `check_store`：大きさ → ラベル → 認証情報 → 保存先の規則 → 暗号化と系譜 → 保管の日数 → `live_smoke` の順に見て、当たった理由をすべて順に返す。
  - `admit`：判定の事実を監査の port に渡してから許すか拒む。監査が失敗すれば止まる。
  - 事実・例外・`repr` は、データもその一部も持たない。見つけたものは、規則の名・見た形・位置・監査の鍵での鍵付きのフィンガープリントだけ。
  - `RequestRecordOrder`（C2 4.3 の順序）と、`live_smoke` の 2 つの確かめ（`synthetic: true`、宛先 1 つ）。
- 試験は `tests/unit/test_g08_sag_checks.py` の 163 件。C2 14.2 の 3 行（保存された件数 0、事実と記録と例外の中の目印 0、エラーの文の中の入力 0）を含む【確認】。
- 変異 W01〜W32：両 UID で 32 KILLED、SURVIVED 0【確認】。
- 回帰：既定の集合（68 file）＋ G02〜G08 の試験 12 file を、両 UID で 3640 passed、rc=0【確認】。
- 静的な検査、守るもの、A（`1a51f1b`）との試しの merge：すべて問題なし【確認】。
- わかったこと（8 章）：登録した秘密に区切り文字（`=`・`;`・空白）があると、鍵付きのハッシュでは見つからない。G05 の検査も同じ【確認：probe】。直すかは 9 章の判断点。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

- 新しいファイル `src/agent_core/safety/sag_checks.py` だけを足す。既存の `sag.py`・`types/errors.py`・`types/observability.py`・`observability/audit.py` は変えない【確認：計画書 6.2 の行】。
- `agent_core.safety` は層の契約で `ports`・`types` と標準の library だけを使える。`observability`（Audit Writer）と `agent_core_egress`（G05 の検査）は import できない【確認：`pyproject.toml` の `ports-and-adapters-layers` と `core-does-not-import-egress`】。
  - だから、認証情報の検出（pattern・鍵付きのハッシュ・canary・エントロピー・戻しと正規化）は、G05 の検査と同じ考えで、別に書く。
  - pattern の一覧は 2 か所に写しがあることになる。試験で、2 つの一覧が同じであることを確かめる（G06d の追加の決定 5 と同じやり方）。
- 純粋な論理だけ。file・socket・時計・乱数を使わない。暗号化（C2 6 章）はしない。SAG は暗号化の鍵の id と系譜の参照が「そろっているか」だけを見る。
- 配線（journal・results・Gateway の `store()` の入口に通すこと、Audit Writer に書くこと、PDP に `live_smoke` の確かめを足すこと）は取り込みの時（10 章）。

### 2.2 型

- `Label`（C2 3.1）：`public`・`internal`・`confidential`・`personal`・`credential`・`unclassified`。
- `Target`（C2 4.2 の保存先）：`JOURNAL`・`CONTEXT_IR`・`REQUEST_RECORD`・`MODEL_RESPONSE`・`TOOL_OUTPUT`・`ARTIFACT`・`LOG`・`CACHE`（永続のキャッシュ）・`BACKUP`。
  - 記憶（B2 7.6）は Phase 5 の項目なので入れない。メモリの中だけのキャッシュは永続化しないので SAG を通らない。
- `Form`：書くものの形。
  - `RECORD`：決まった項目だけの記録（id、鍵付きのハッシュ、参照、ラベル、状態、大きさ、時間、理由の区分）。
  - `BODY`：本文（どの分類でも）。
- `Profile`：`standard`・`live_smoke`（E 36）。
- `StoreRequest`（C2 4.1 の `store(target, data, labels, purpose, lineage)`）：`target`・`form`・`data`（平文の bytes。暗号化の前）・`labels`（`Label` の集合）・`encryption_key_id`（暗号化に使う鍵の id、無ければ None）・`lineage_ref`（系譜の記録の参照、無ければ None）・`retention_days`・`profile`。
  - 型が違う値は `SagRefusedError("BAD_REQUEST")` で拒む（閉じた側）。
- `SagLimits`：保存先ごとの大きさの上限（bytes）と保管の日数の上限。既定の値は持たない（オーナーの方針で決める。すべての保存先に値が要る）。
- `SagRefusedError(SafetyError)`：`code = "SAG_REFUSED"`。理由は決まった区分だけ（入力の一部を入れない）。拒んだ判定（`facts`）を持つ。

### 2.3 認証情報の検査（C2 4.1 の 2、4.5）

`CredentialScanner(scan_key, fingerprints, canaries)`：

- **鍵付きのハッシュ**：照合のために登録する認証情報は、平文ではなく `fingerprint(secret, scan_key)`（HMAC-SHA256、領域の区切り `agent-core/sag/fingerprint/v1`）で持つ。文を区切り文字で切った各片の HMAC を、登録した集合と照らす。鍵は 32 バイト以上。
- **canary**（目印の値）：登録した canary が、大文字と小文字を区別せずに現れれば見つける。canary は 8 文字以上。
- **pattern**：G05 の `_PATTERNS` と同じ 9 つ（秘密鍵の頭、AWS の鍵の id、GitHub の token 2 種、Anthropic と OpenAI 形の鍵、Slack の token、Google の API key、JWT）。
- **エントロピー**：32 文字以上の片（`[A-Za-z0-9+/=_-]`）で、文字のエントロピーが 4.0 bit 以上のもの。16 進数だけの片（ハッシュの値）は数えない（16 文字では 4.0 bit を超えられず、ちょうど 4.0 の偏りの無い 16 進数を誤って拾わないため）。
  - G05 は本文にエントロピーを当てないが、SAG は保存のどの形にも当てる。理由：保存される本文に長いランダムな片があること自体が、認証情報の疑い（9 章の 3）。
- **見る形**：bytes を UTF-8 として読み（読めない並びは置き換える）、次の形を見る。
  - そのままの文。
  - 書式の文字（Cf の類。G06d と同じ範囲）を取り除き、NFKC にした文。
  - 戻した文：`%XX`、`\uXXXX`、HTML の文字参照、その組み合わせ（G05 と同じ）。それぞれを、書式の文字を取り除いて NFKC にした形も見る。
- **見つけたものの出し方**（C2 4.5）：見つけた値そのものは出さない。出すのは、規則の名（`PATTERN`・`FINGERPRINT`・`CANARY`・`ENTROPY`）、見た形の名、その形の中の位置の範囲、見つけた片の鍵付きのフィンガープリント（監査の鍵で）だけ。

### 2.4 判定の順序（C2 4.1）

`check_store(req, scanner, limits, audit_key)` は、次を順に見て、当たった理由をすべて集める。1 つでもあれば拒む。

0. **大きさの前の守り**：`len(data)` が保存先の上限を超えれば、検査をせずに `TOO_LARGE` で拒む（巨大な入力を読まない）。
1. **ラベル**（C2 3.2）：
   - ラベルが無ければ、`confidential` と `unclassified` を付ける。
   - `unclassified` は `confidential` として扱う。
   - `credential` のラベルは、どの保存先にも保存しない（`CREDENTIAL_LABEL`。保管庫は Gateway の中だけ。C2.X3）。
2. **認証情報の検査**（2.3）：見つかれば `CREDENTIAL_FOUND`。形（`RECORD`・`BODY`）によらない。
3. **保存先とラベルと形**（C2 4.2）：
   - `JOURNAL`・`LOG`：`RECORD` だけ。`BODY` は `BODY_NOT_ALLOWED`（どの分類でも。C2.X4）。
   - `CONTEXT_IR`・`REQUEST_RECORD`・`MODEL_RESPONSE`・`TOOL_OUTPUT`：`BODY` は暗号化の鍵の id が要る（`ENCRYPTION_REQUIRED`）。
   - `CACHE`：ラベルは `public`・`internal` だけ（`LABEL_NOT_ALLOWED_FOR_TARGET`）。`BODY` は暗号化の鍵の id が要る。
   - `BACKUP`：`BODY` は暗号化の鍵の id が要る。
   - `ARTIFACT`：ラベルを引き継ぐ（4 の規則だけ）。
4. **暗号化と系譜**（C2 4.1 の 4）：`confidential`（`unclassified` を含む）か `personal` を持つ `BODY` は、暗号化の鍵の id と系譜の参照の両方が要る（`ENCRYPTION_REQUIRED`・`LINEAGE_REQUIRED`）。
5. **大きさと保管の期間**：保存先の上限の内（`TOO_LARGE`・`RETENTION_TOO_LONG`）。
6. **`live_smoke`**（E 36）：プロファイルが `live_smoke` なら、`BODY` はどの保存先にも保存しない（`LIVE_SMOKE_BODY`）。
   - E 36 は「実API の本文の blob」を拒むと書く。だが、`live_smoke` では本文をメモリの中だけに置き、Journal には hash・Usage・状態だけを残すとも書く。だから、本文の形の書き込みをすべて拒む（9 章の 1）。

- 判定は、許しても拒んでも、監査の事実（`SagAuditFacts`）を作る。
- `admit(req, scanner, limits, audit_key, audit)` は、判定の事実を監査の port（`SagAuditPort.record`）に渡してから、許すか拒む。
  - 監査の port が失敗すれば、許す判定でも `SagRefusedError("AUDIT_FAILED")` で止める（C2 4.5：監査なしでは進めない）。
  - port の例外は `__cause__` に残す。port の側の失敗を、判定の理由には混ぜない。

### 2.5 監査の事実（C2 4.1 の拒否、4.5、9.2）

`SagAuditFacts` は決まった項目だけを持ち、本文を入れる項目を持たない。

- 項目：`decision`（`ALLOWED`・`DENIED`）、`reasons`、`target`、`form`、`profile`、`labels`（付けた後の集合）、`size`、`data_hash`、`action_hash`、`findings`（規則の名・形の名・位置・鍵付きのフィンガープリント）、`rules_version`。
- `data_hash` は、監査の鍵での `data` の HMAC。`action_hash` は、保存先・形・プロファイル・ラベル・大きさ・`data_hash` の HMAC。
- 監査の鍵は、検査の鍵（`scan_key`）と別のもの（C2.X12）。同じ鍵は `KEYS_NOT_SEPARATE` で拒む。
- `to_record()` は、決まった鍵の dict を返す（JSON にできる）。

### 2.6 要求の記録を保存する順序（C2 4.3、C2.X6）

`RequestRecordOrder`：1 つの要求について、次の段を順にだけ進める。

```
BUILT → SAG_ADMITTED → EGRESS_CHECKED → RECORD_STORED → PERMIT_CONSUMED → INSPECTED → SENT
```

- 順を飛ばす、戻る、同じ段を 2 回は `OUT_OF_ORDER` で拒む。
- 保存の認可が拒まれたら（`sag_refused()`）、その要求は `REFUSED` になり、どの段にも進めない（送信もしない。C2.X6）。
- `may_send()` は、`INSPECTED` の時だけ真。記録を残さない送信は無い（`RECORD_STORED` を通らなければ `SENT` に届かない）。
- 送信の関門（G06）の Receipt と Lease は別の判定。この順序は、配線の時に Gateway の送りの前に確かめる（10 章）。

### 2.7 `live_smoke` の PDP の側（E 36、E.Z40）

- `check_live_smoke_task(profile, task)`：プロファイルが `live_smoke` の時、タスクの印 `synthetic` が真偽値の `True` でなければ `LiveSmokeRefusedError("NOT_SYNTHETIC")`（文字列の `"true"`、`1`、印が無いものも拒む）。`standard` では何もしない。
- `check_live_smoke_destinations(profile, destination_ids)`：`live_smoke` では、Gateway に登録する宛先がちょうど 1 つ（`DESTINATIONS_NOT_ONE`）。
- どちらも既存の `pdp.py` を変えずに、取り込みの時に PDP と Gateway の設定の読み込みから呼ぶ（10 章）。

## 3. 試験の方針

- 新しい試験は `tests/unit/test_g08_sag_checks.py` に置く。偽物は試験の中の小さな監査の port だけ。`tests/support` と `tests/pre3a_support` は変えない。
- C2 14.2 の行：
  - **canary を入れた認証情報を、すべての保存先に書こうとする**：すべての `Target` × `Form` × `Profile` の組で、canary・登録した秘密・pattern・高いエントロピーの片を入れた書き込みが拒まれ、保存された件数（`admit` が許した件数）が 0。
  - **目印の値を入れた `personal`・`confidential` のデータで、監査と拒否の記録を調べる**：許した判定と拒んだ判定の両方で、監査の事実（`to_record()` の JSON）・例外の文・`repr` に、目印の値が見つかった件数が 0。
  - **検査のエラーメッセージに目印の値が現れるか**：型の違う要求、監査の port の失敗、拒否のどれでも 0。
- 見る形の試験：書式の文字で切った canary、`%XX`・`\uXXXX`・HTML で書いた canary、全角の canary（NFKC）、大文字と小文字の違い。
- 鍵付きのハッシュ：登録した秘密は見つかり、平文は scanner の中に無い。短い鍵、同じ鍵（検査と監査）は拒む。
- エントロピー：32 文字のランダムな片は見つかる。16 進数のハッシュ（64 文字）、31 文字の片、繰り返しの多い片は見つからない。
- 規則の表（2.4）の各行：保存先 × 形 × ラベル × 暗号化 × 系譜 × 大きさ × 期間、ちょうどの値と 1 つ超え。
- 判定の順序：理由が 2.4 の順に並ぶ。大きすぎる入力は検査の前に拒む（検査の関数が呼ばれない）。
- 監査の port：許す時も拒む時も 1 回呼ばれる。port が失敗すると許す判定でも止まり、`__cause__` が残る。
- 順序（2.6）：正しい順は通り、飛ばし・戻り・繰り返し・拒否の後の段はすべて `OUT_OF_ORDER`。`may_send()` は `INSPECTED` の時だけ真。
- `live_smoke`：`synthetic` の値の表、宛先の数（0・1・2）。
- pattern の一覧が G05 の写しと同じこと。
- 赤：試験を書いた後、実装の前の木（`f0baf1c`）で走らせる。新しい module が無いので、集めるところで落ちる（import の失敗）。両 UID で記録する。

## 4. 変異の一覧（実装の前に決めた）

| 名 | 変異 | 殺すはずの試験 |
|---|---|---|
| W01 | ラベルが無い時に何も付けない | ラベルの初期値の試験 |
| W02 | `unclassified` を `confidential` として扱わない | `unclassified` の暗号化と系譜の試験 |
| W03 | `credential` のラベルを拒まない | `credential` のラベルの試験 |
| W04 | 認証情報の検査を `BODY` にだけ当てる | `RECORD` の中の canary の試験 |
| W05 | canary を大文字と小文字を区別して比べる | 大文字の canary の試験 |
| W06 | 書式の文字を取り除かない | 書式の文字で切った canary の試験 |
| W07 | NFKC をしない | 全角の canary の試験 |
| W08 | 戻した形を見ない | `%XX`・`\uXXXX`・HTML の canary の試験 |
| W09 | 鍵付きのハッシュの照合をしない | 登録した秘密の試験 |
| W10 | pattern を 1 つ落とす（JWT） | JWT の試験 |
| W11 | エントロピーの閾値を 4.5 にする | 32 文字のランダムな片の試験 |
| W12 | 16 進数の片もエントロピーで拾う | 64 文字の 16 進数のハッシュを通す試験 |
| W13 | 片の長さの下限を 33 にする | ちょうど 32 文字の片の試験 |
| W14 | `JOURNAL` に `BODY` を許す | Journal の試験 |
| W15 | `LOG` に `BODY` を許す | ログの試験 |
| W16 | `REQUEST_RECORD` の `BODY` に暗号化を求めない | 要求の記録の試験 |
| W17 | `CACHE` に `confidential` を許す | キャッシュの試験 |
| W18 | 系譜を求めない | `personal` の系譜の試験 |
| W19 | 大きさの上限を 1 つ緩める | ちょうどの大きさと 1 超えの試験 |
| W20 | 保管の日数の上限を 1 つ緩める | ちょうどの日数と 1 超えの試験 |
| W21 | 大きすぎる入力も検査する（前の守りを外す） | 検査の前に拒む試験 |
| W22 | `live_smoke` で `BODY` を許す | `live_smoke` の本文の試験 |
| W23 | 監査の port の失敗を飲み込む | 監査の失敗で止まる試験 |
| W24 | 拒んだ時に監査の port を呼ばない | 拒否の監査の試験 |
| W25 | 監査の事実に見つけた値を入れる | 監査の事実に目印の値が無い試験 |
| W26 | 検査の鍵と監査の鍵が同じでも通す | 鍵を分ける試験 |
| W27 | 順序で段を飛ばせる | 飛ばしの試験 |
| W28 | 拒否の後も段に進める | 拒否の後の試験 |
| W29 | `may_send()` が `PERMIT_CONSUMED` の時も真 | `may_send()` の試験 |
| W30 | `synthetic` の文字列の `"true"` を受ける | `synthetic` の値の表の試験 |
| W31 | 宛先が 2 つでも通す | 宛先の数の試験 |
| W32 | 理由を集めず、最初の 1 つで止める | 理由の並びの試験 |

- 前の G の変異（G06d の一覧すべて）は、G08 が既存のファイルを変えないので走らせ直さない。回帰（既定の集合と G02〜G08 の試験）で、前の G の試験が通ることを確かめる。

## 5. 結果

### 5.1 赤（実装の前）

- 試験を書いた後、実装の前の木（`f0baf1c` に試験の file だけを足した離した checkout）で走らせた。
- 両 UID とも `ImportError: cannot import name 'sag_checks' from 'agent_core.safety'`、`1 error`、rc=2。SigIgn `0000000001001000`。`/tmp` は前と後で 1777【確認：`red/red_uid1000.txt`・`red/red_uid0.txt`・`red/tmp_mode.txt`】。
- 赤の後に試験の file を変えたのは、検査の中身を変えない直しだけ（7 章）。差分は `red/test_diff_red_to_final_masked.txt`（偽の見本の行を伏せた形。元の sha256 は `red/red_test_hashes.txt`）。

### 5.2 実装の後

- `tests/unit/test_g08_sag_checks.py`：163 passed【確認】。
- 変えたファイル：`src/agent_core/safety/sag_checks.py`（新しい）、`tests/unit/test_g08_sag_checks.py`（新しい）、この文書。

### 5.3 変異（W01〜W32）

- 試験の commit `2c81f12` の離した checkout（`/tmp/g08-work/tree`、差分なし）で、UID 1000 の後に UID 0 を、1 つずつ走らせた（`&` なし）。
- 結果：両 UID とも **32 KILLED**、SURVIVED・ERROR・NOT APPLIED 0。判定は両 UID で同じ【確認：`mut/muts_g08_uid1000.txt`・`mut/muts_g08_uid0.txt`】。
- pytest の SigIgn は 64 件すべて `0000000001001000`。runner の bash は `0000000001001004`（SIGQUIT。前の G と同じ）。`/tmp` は始める前と各変異の後で 1777。
- 作業の写しと basetemp は `/tmp/g08-work/mut/` の下だけ。

| 名 | 殺した試験（最初に落ちたもの） |
|---|---|
| W01 | `test_no_label_means_confidential_and_unclassified` |
| W02 | `test_unclassified_is_handled_as_confidential` |
| W03 | `test_a_credential_label_is_never_stored` |
| W04 | `test_c2_14_2_no_credential_or_marker_is_stored_anywhere`（`RECORD` の行） |
| W05 | `test_a_canary_is_found_whatever_its_case[upper]` |
| W06 | `test_a_canary_split_by_format_characters_is_found` |
| W07 | `test_a_fullwidth_canary_is_found` |
| W08 | `test_an_encoded_canary_is_found[percent]` |
| W09 | `test_c2_14_2_no_credential_or_marker_is_stored_anywhere` |
| W10 | `test_each_credential_pattern_is_found[jwt]` |
| W11 | `test_c2_14_2_no_credential_or_marker_is_stored_anywhere`（32 文字の片） |
| W12 | `test_a_long_random_token_is_found_by_its_entropy`（16 進数の片） |
| W13 | `test_c2_14_2_no_credential_or_marker_is_stored_anywhere`（32 文字の片） |
| W14 | `test_the_journal_and_logs_take_records_only[JOURNAL]` |
| W15 | `test_the_journal_and_logs_take_records_only[LOG]` |
| W16 | `test_a_body_blob_needs_its_encryption_key[REQUEST_RECORD]` |
| W17 | `test_the_persistent_cache_takes_public_and_internal_only[confidential]` |
| W18 | `test_no_label_means_confidential_and_unclassified` |
| W19 | `test_the_size_limit_is_inclusive` |
| W20 | `test_the_retention_limit_is_inclusive` |
| W21 | `test_a_too_large_write_is_refused_before_it_is_scanned` |
| W22 | `test_live_smoke_stores_no_body_anywhere` |
| W23 | `test_a_failed_audit_stops_even_an_allowed_write` |
| W24 | `test_a_refusal_is_audited_then_raised` |
| W25 | `test_findings_name_the_rule_and_place_but_not_the_value` |
| W26 | `test_the_scanner_and_audit_keys_are_checked` |
| W27 | `test_a_step_cannot_be_skipped` |
| W28 | `test_a_sag_refusal_ends_the_request` |
| W29 | `test_the_steps_go_in_order_and_only_inspected_may_send` |
| W30 | `test_live_smoke_needs_a_task_marked_synthetic_true` |
| W31 | `test_live_smoke_registers_exactly_one_destination` |
| W32 | `test_unclassified_is_handled_as_confidential`（理由が 2 つの行） |

- 変異の一覧は 4 章のとおり。実装に合わせた形（置き換える行）は `mut/muts_g08.py`。
  - W05 は、大文字と小文字を畳む 1 か所（`_fold`）を外す形にした。W07 は、正規の形（`_normal`）から NFKC を外す形にした（6 章の 1）。

### 5.4 回帰

- 既定の集合（G01 と同じ 68 file）＋ G02〜G07・G06b・G06c・G06d（Q09・Q10）・G08 の試験 12 file を、`2c81f12` の離した checkout で走らせた。
- UID 1000・UID 0 とも **3640 passed**、rc=0（G06d の 3477 ＋ G08 の 163）。pytest の SigIgn `0000000001001000`。木の差分なし。
- `/tmp` は、前・UID 1000 の後・UID 0 の後とも 1777。
- basetemp は `/tmp/g08-work/u1000/g08` と `/tmp/g08-work/root/g08`。tzdata `2026e`【確認：`reglogs/`】。

### 5.5 静的な検査・守るもの・A との merge

- 静的な検査（`2c81f12` の別の離した checkout）：ruff・ruff format（442 files）・mypy（442 files）・lint-imports 13 kept 0 broken・守るクラス 11 SAME・判定器と C6-A の差分なし【確認：`logs/static_2c81f12.txt`】。
- 守るもの：`f0baf1c..2c81f12` で `tests/support`・`tests/prototypes/c6_foundation`・`pyproject.toml`・`src/agent_core/safety/sag.py` の差分なし。A の基 `68d2f72` からも `tests/support` と C6-A の差分なし【確認：`logs/protect_2c81f12.txt`】。
- A `1a51f1b` との `git merge-tree --write-tree`：rc=0、衝突なし。A が変えたファイルと G08 の 2 file の重なりは 0【確認：`logs/merge_tree_A_1a51f1b.txt`】。

## 6. 設計から決めたこと（実装の時）

1. **大文字と小文字、NFKC**：canary の比べは、各の形を `casefold` した文で行う（`_fold` の 1 か所）。NFKC は正規の形（`normal`・`decoded_normal`）の側だけで行う。登録した canary は `_fold(_normal(c))` で持つ。全角の canary は正規の形で見つかる【確認：試験】。
   - これで、W05（大文字と小文字）と W07（NFKC）をそれぞれ 1 か所の変異にでき、両方とも別の試験で殺せた。
2. **位置**：`Finding` の `start`・`end` は、その形を `casefold` した文の中の位置（canary）か、その形の中の位置（他の規則）。ASCII の canary では元の位置と同じ（試験：位置 3）。`casefold` で長さが変わる文字（例：`ß`）の前では、元の文の位置とずれる【推測】。位置は監査の手がかりで、判定には使わない。
3. **見つけたものの数の上限**：`MAX_FINDINGS = 32`。それを超えた分は記録に並べないが、判定（`CREDENTIAL_FOUND`）は同じ。監査の記録の大きさを抑えるため（設計に無かった値）。
4. **pattern**：各の形で、各の pattern の最初の 1 か所だけを記録する。
5. **鍵付きのハッシュ**：すべての形の片に当てる（G05 はそのままの形と正規の形）。領域の区切りは G05（`agent-core/egress/fingerprint/v1`）と別の `agent-core/sag/fingerprint/v1`。だから、同じ秘密でも、Gateway と SAG に別々に登録する。
6. **canary の長さ**：8 文字以上を、渡された文字列で見る。G05 は畳んだ後の長さも見る。違いは、畳むと短くなる canary（例：合字）だけ【推測】。
7. **型の違う値**：`encryption_key_id` と `lineage_ref` の空の文字列も `BAD_REQUEST`。`check_live_smoke_*` は `Profile` でない値を `BAD_PROFILE` で拒む。
8. 監査の記録の版：`rules_version = 1`。

## 7. 試験の後で直したこと（push の前）

1. **lint の直し**（赤の後、試験の file）：見出しの行の長さ、`except` の中の assert を `pytest.raises` に、偽の秘密の行に `noqa: S105`、mypy（試験も見る）の型の注記 2 か所。検査の中身は変えていない。差分は `red/test_diff_red_to_final_masked.txt`（偽の見本の行を伏せた形。元の sha256 は `red/red_test_hashes.txt`）。
2. **secret scan で止まらなかった 1 回**：試験の最初の commit（`448d2d1`、push していない）で、偽の見本 3 行（秘密鍵の頭、AWS の鍵の id）を index の scan が見つけた。だが、`scan; echo rc && git commit` の並びで、`echo` の rc 0 のために commit まで進んだ。
   - 直し：見本を G05 の試験と同じに、分けた文字列から組み立てた。pattern の試験の id に名を付けた（見本の値が試験の id とログに出ない）。push していない commit を amend した。scan は index・commit とも rc 0【確認：`logs/secret_scan_slip.txt`】。
   - これからは、scan の rc を見てから commit する（`&&` を scan に直接つなぐ）。
3. **変異の走りを 1 回止めた**：`9110706` で走らせ始めた後、静的な検査の mypy（試験も見る）で型の誤り 2 件が出た。試験の commit を直す（`2c81f12`）ために止めた。止める前に UID 1000 は 32 KILLED で終わっていた。その出力は `mut_prelim_9110706_stopped/` に残した。5.3 の結果は `2c81f12` で走らせ直したもの。

## 8. わかったこと・残ること

1. **区切り文字のある秘密は、鍵付きのハッシュで見つからない**【確認：`logs/probe/probe_fingerprint_delims.txt`】。
   - 文を区切り文字（空白、`;`、`=`、括弧など）で切った片の HMAC を照らすので、登録した秘密そのものに区切り文字があると、どの片とも合わない。例：末尾が `==` の base64 の値、`;` や空白を含む値。
   - G05 の検査も同じ切り方で、同じく見つからない【確認：同じ probe】。
   - pattern・canary・エントロピーで見つかることはある（値による）。
   - 案【提案】：(a) 登録の時に、区切り文字を含む秘密を拒むか、切った各の片も登録する。(b) 空白だけで切った片も照らす。どちらも G05 と G08 の両方を変える。9 章の判断点。
2. **エントロピーをどの形にも当てる**：`RECORD` の中の 32 文字以上の base64 や base64url の id も拒む。16 進数の id（鍵付きのハッシュ）は数えない。取り込みの時、記録の項目の id は 16 進数か 32 文字未満にする必要がある【推測】。9 章の判断点。
3. **検査の時間**：普通の文で、1 KiB 3.7 ms、64 KiB 211 ms、256 KiB 918 ms、1 MiB 3.49 s（この機械で 1 回ずつ）【実験：`logs/probe/probe_scan_time.txt`】。大きさに比べてほぼ直線。主に片ごとの HMAC。大きさの上限（`SagLimits.max_bytes`）を決める時に見る値。
4. **読めない UTF-8 の並び**は置き換えて読む。canary の途中に読めないバイトを挟んだものは、その文字列としての canary ではないので見つけない【推測】。
5. **pattern の写し**：試験は pattern の一覧が G05 と同じことを確かめる。戻し方と書式の文字の範囲が同じことは、試験で直には比べていない（同じ入力の試験で見る）。
6. **監査の port**：`types/observability.py` の `AuditAction` には SAG の項目が無い。Audit Writer に書くには、取り込みの時に `SagAuditPort` を実装する adapter と、`AuditAction` の追加（契約の変更）が要る【確認：読んだ】。

## 9. 判断を仰ぐ点

1. **`live_smoke` では、どの保存先にも `BODY` を保存しない**（`LIVE_SMOKE_BODY`）。E 36 の「本文の blob を拒む」を、本文の形の書き込みすべてと読んだ（2.4 の 6）。暗号化した本文も拒む。
2. **エントロピーを、`BODY` だけでなく `RECORD` にも当てる**（2.3。8 章の 2）。G05 は本文に当てない。
3. **pattern の一覧を 2 か所に持つ**（G05 と G08）。同じことは試験で確かめる。1 か所にまとめるには、共通の module を置く契約の変更が要る。
4. **型の違う要求（`BAD_REQUEST`）は、作る時に例外にし、監査の事実を作らない**。判定の前なので、記録する事実が無い。取り込みの時、呼ぶ側が失敗の区分として監査に残す案【提案】。
5. **監査は port を通す**（`safety` は `observability` を import できない）。既存の `AuditRecord` と `AuditAction` は変えていない。
6. **区切り文字のある秘密**（8 章の 1）：G05 と G08 の両方を直すか、登録の規則で避けるか。

## 10. 取り込みの時にすること

- `store()` の入口（journal、results、Gateway の要求の記録、artifact、cache、backup）を `admit` に通す。保存先ごとの `SagLimits` はオーナーの方針で決める。
- `SagAuditPort` を Audit Writer の adapter で実装する（`AuditAction` の追加）。
- 検査の鍵と監査の鍵を分けて持つ（C2.X12）。登録する秘密の鍵付きのハッシュと canary を、鍵の管理（C2 6 章）から渡す。
- `RequestRecordOrder` を、Gateway の送りの流れ（G06 の Receipt と Lease の判定の前後）に入れる。
- PDP からタスクの開始の時に `check_live_smoke_task` を、Gateway の設定の読み込みの時に `check_live_smoke_destinations` を呼ぶ。
- 9 章の判断の結果を反映する。
