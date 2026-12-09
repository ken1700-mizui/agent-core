# G08c：P129 の直し（戻し方を 1 つに、登録した秘密の探し方、エントロピー、空白と base64、`live_smoke` の RECORD、repr）

> 文書の状態：**DRAFT**（2026-12-08 UTC。2〜4 章は実装の前に書き、1・5〜9 章は実装と試験の後に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。
> 元：設計担当の指示「G08c：③の P129（G08 の点検、木 `7d2b7c2`）の直し。G06f の後、G09 に戻る前に」。③の点検は `agent-core-evidence` `claude/p129-evidence` `e88d062` の `reviews/p129/P129_REPORT.md`。
> 始めの木：`e8a1da9`（G06f の doc の commit、5.1）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- #1：戻し方（書式の文字、NFKC、空白、`%`・`\u`・HTML の戻し、二重の符号化、JSON の文字列、base64）を新しい純粋な module `agent_core_textscan.text` にまとめ、G05（`agent_core_egress`）と G08（`agent_core.safety.sag_checks`）の両方がそれを使う。import の契約を `pyproject.toml` の末尾に 1 つ足した（14 kept）。書式の文字の範囲は 1 つで、P129 の Q23・Q24 は KILLED。
- #2：登録した秘密は、区切りと空白を除いた文の中の、登録した長さのすべての窓を鍵付きハッシュで照らす（語の境目に頼らない）。登録の下限は 8 字。P129 の場面（文の終わりの `.`・`:`・`!`・`?`、URL の一節、`*…*` など）は G05・G08 とも見つかる。
- #3：UUID と 8 字以上の 16 進の並びを測る前に外す。RECORD の path らしい値は `/`・`_`・`-` で切った節ごとに測る。この木の path の誤検知は RECORD で 44.2% → 0%（5.2）。
- #4：空白に見える字はそろえ、canary は空白を除いて比べる。base64 らしい長い並びは戻して照らす。
- #5：`live_smoke` の RECORD は、決まった形（UTF-8 の JSON の object、許した鍵、値は文字列・整数・真偽・null、大きさの上限）に合う時だけ RECORD。合わなければ本文として `LIVE_SMOKE_BODY`。#6：`repr(StoreRequest)` は data を `<N bytes>` で伏せる。
- 赤：両 UID とも **69 failed・16 passed**（5.1）。
- 変異：G08c の 43 件・P129 の写し 28 件・前の変異の写し 22 件は、両 UID とも **すべて KILLED**。前の一覧（G08 の 32 件、G08b の 15 件、G08b の時の前の 56 件）は、所が共通の module に移ったものが NOT APPLIED（その写しは上の 22 件と 4.3 の対応で KILLED）。生き残りは G08 の W12 だけで、同値（5.4）。
- 回帰：88 file を両 UID で **4026 passed**、rc=0。静的な検査・守るクラス 11 SAME・A との merge の衝突なし（5.5）。
- 重さ：1 MiB で G08 は前と同じ（約 3.6 秒）、G05 は約 1.3 秒 → 約 5.0 秒（5.3）。
- 判断を仰ぐ点は 8 章（JSON を形で決める、path を `_`・`-` でも切る、本文の path、重さ、RECORD の形を `live_smoke` だけで確かめる、canary を空白を除いて比べる）。

## 2. 設計担当の決定と、P129 の指摘

| 決定 | P129 | 中身 |
|---|---|---|
| #1（MEDIUM） | #1、#9（Q23・Q24） | 戻し方（正規化）を 1 つの新しい純粋な module にまとめ、G05 と G08 の両方が使う。中身は G05 の今の形を正とする（書式の文字は戻す前に除く、二重の符号化は `DOUBLE_ENCODING` で拒む、JSON の content_type なら解析して文字列を読む）。import の契約は pyproject の末尾に足すだけ。書式の文字の範囲が 1 つであることを試験で守る |
| #2（MEDIUM） | #2 | 登録した秘密は、正規化した文の中を部分文字列として探す（語の境目に頼らない）。G08b の区切り文字を除いた形でも探す。登録できる長さの下限は 8 文字。P129 の場面（文の終わりの `.` `:` `!` `?`、URL のパスの一節、`*…*`）を試験にする |
| #3（LOW） | #3 | RECORD の path らしい値は `/` で区切った節ごとに測る。UUID・16 進数の hash・決まった id の形は、測る前に外す。見逃し（小文字だけ、`id.secret` の形）は限界として書く。測り直した誤検知の割合を書く |
| #4（LOW） | #4 | 空白に見える字（`isspace`・Zs・U+2800 など）は、照らす前に普通の空白にそろえる（U24 と同じ決まり）。base64 らしい長い節は戻して照らす（戻せなければそのまま）。似た字と、欄や要求をまたいで分けたものは限界として書く |
| #5（LOW） | #5 | `live_smoke` で RECORD の名乗りを信じない。決まった形（JSON の object で許した鍵だけ、大きさの上限つき）に合う時だけ RECORD とし、合わなければ本文として `LIVE_SMOKE_BODY` で拒む |
| #6（LOW） | #6 | `repr(StoreRequest)` は本文を伏せる。例外の文と記録に局所変数を出さない形にし、文書に書く |
| #9（LOW） | #9 | P129 で生き残った 14 個の変異を殺す試験を足す（同値のものは理由を書く） |
| INFO #7 ほか | #7・#8・#10〜#12 | 監査の鍵を持つ者は短い値の `data_hash` を戻せる：限界として書く。ほかの INFO は書くだけ |

## 3. 直し（設計）

### 3.1 #1：戻し方を 1 つの module に

- 新しい package `agent_core_textscan`（`src/agent_core_textscan/`、module は `text.py` の 1 つ）。標準の library だけを import する純粋な module。
  - `agent_core` の中にも `agent_core_egress` の中にも置かない。G05 の契約（`agent_core_egress` は `agent_core` を import しない）と `core-does-not-import-egress`（`agent_core` は `agent_core_egress` を import しない）の両方を守ったまま、両方から使えるようにするため。
- 中に置くもの（どれも今の G05 の形を正とする）：
  - 書式の文字：`is_format_char`・`strip_format_chars`・`has_format_chars`（今の `request.py` の範囲。1 つだけ。#4 で U+17B4・U+17B5 を足す。7 章）。
  - 戻し方：`%XX`、`\uXXXX`（サロゲートの対をつなぐ）、HTML の文字参照、G05 の順（percent → `\u` → HTML → `\u`）の組み合わせ（`decoded_forms`）。書式の文字は戻す前に除く。
  - `still_encoded`（1 回ずつ戻した後に、まだ戻せる）。
  - 正規化 `normal`：書式の文字を除く → NFKC → 書式の文字を除く → 空白に見える字を U+0020 に（#4）。
  - canary の畳み方 `fold_canary`：G05 の形（`NFKC(normal(x).casefold())`。P129 #11 の食い違いもこれで無くなる）。
  - JSON：`json_too_deep`・`JsonObject`・`json_strings`（今の `request.py` の形）。
  - 秘密の形の pattern（`PATTERNS`、9 つ。今は G05 と G08 に 2 つ写しがある）。
  - 登録した秘密の探し方（#2）と、base64 の節を戻す形（#4）。
- G05：`request.py` と `inspector.py` は、自分の写し（書式の文字、戻し方、JSON の読み方、pattern、区切りと探し方）を消し、`agent_core_textscan.text` を使う。外への名（`request.is_format_char` など）は、その名で import し直して残す（前の試験と呼び手が変わらない）。
- G08：`sag_checks.py` も自分の写しを消して同じものを使う。G05 と同じ読み方にする：
  - 書式の文字は戻す前に除く（P129 の C15〜C17）。
  - まだ符号化が残る値は `DOUBLE_ENCODING`（新しい理由）。JSON の本文そのものの文は、JSON の `\u` の書き方なので見ない（G05 と同じ）。
  - JSON の文字列を読む：`StoreRequest` に `content_type` の欄は無いので、名乗りではなく形で決める。本文（`RECORD` も）が `{` か `[` で始まり、JSON として解析できる時は、各文字列も見る（`\/`・`\\u…` が戻る。P129 の F02・C11）。二重の符号化の検査は、JSON の本文そのものの文ではなく、読んだ各文字列に当てる。深すぎる JSON は `BODY_TOO_DEEP`。解析できないものは、ただの文として今までどおり見る（拒む理由を足さない）。
    - 実装の前の下書き（`content_type` の欄を足し、解析できなければ `BAD_JSON`）から、試験を書く時に改めた。欄を足すと呼び手が名乗らない限り JSON として読まれず、#5 の「名乗りを信じない」と同じ理由で、名乗りに頼らない形にした（8 章の判断点）。
- 見る形の名（監査の `Finding.view`）：`raw`・`normal`・`decoded`・`decoded_normal` に、#4 の `base64` を足す。
- import の契約：
  - `pyproject.toml` の末尾に 1 つ足す：`agent_core` の中で、この module を import できるのは `agent_core.safety` だけ（ほかの層からは使わない）。
  - この module 自身が標準の library だけを使うことは、G05 の試験（`test_the_egress_package_imports_no_network_core_or_process_module`）と同じ形の、試験の中の設定で確かめる。`root_packages` は既存の行なので変えない（8 章）。

### 3.2 #2：登録した秘密を部分文字列として探す

- 登録の形は変えない（G08b：区切り文字と空白をすべて除いた形の長さと鍵付きハッシュ、`"<長さ>:<hex>"`、長さは 8 以上）。
- 探し方：見る形の文から、区切り文字と空白をすべて除いた文（squeezed）を作り、その中の、登録した長さのすべての窓（すべての位置）をハッシュして照らす。片の境目に頼らない。
  - 区切りを除いた文で探すので、秘密の中の区切り（G08b）も、秘密の外の隣の句読点（P129 #2）も、同じ 1 回の探し方で見つかる。秘密が区切りを含まない時、それは除いた文の中でも続いた並びなので、「正規化した文の中を部分文字列として探す」ことも、これに含まれる。
  - 所見の位置は、窓の初めと終わりの字の、元の文での位置。
- 区切りでない字（英字・数字・`!` `?` `*` `@` `#` `%` など）が隣にあっても、窓は秘密の所にもあるので見つかる。
- 重さ：窓 1 つに HMAC 1 つ。文の長さ × 登録した長さの種類 × 見る形の数。5 章で時間を測る。
- G05 も同じ（同じ関数を使う）。

### 3.3 #3：エントロピーの誤検知（G08 だけ）

- 測る前に外す（その所を区切りに置き換える）：
  - UUID（`8-4-4-4-12` の 16 進数、大文字も）。
  - 8 文字以上の 16 進数の並び（前後が英数字でない所）。`sha256:`・`sha1:` の後の 16 進数、`run-20261208-<hex>-<hex>` の形の id も、ここで外れる。
- `RECORD` の文字列の値のうち path らしいもの（`/` を含み、`+`・`=` を含まない）は、`/` で区切った節ごとに測る。`RECORD` 以外（本文）は今までどおり。
- 変えないもの：32 文字・4.0 bit の決まり、16 進数だけの片は数えない決まり、G05 のエントロピー（URL・query・header）。
- 限界（7 章に書く）：小文字だけの値、`id.secret` の形（`.`・`:` で分けた片が 32 文字未満）、base64 の hash（SRI など）は秘密と区別できない、`/` を含み `+`・`=` を含まない base64 の値は RECORD では節ごとにしか測らない。

### 3.4 #4：空白に見える字と base64

- `normal` の最後に、`str.isspace()` が真の字、Zs の字、U+2800 を U+0020 に置き換える（U24 と同じ決まり）。G05 は運ぶ文を変えず、照らす文だけを変える（G05 は運ぶ文から書式の文字を除くが、空白はそろえない。8 章）。
- 書式の文字に U+17B4・U+17B5（見えない Mn）を足す（default ignorable の残り）。
- base64：見る形の文の中の、`[A-Za-z0-9+/_-]` の 12 文字以上の並び（後ろの `=` は 2 つまで）を、普通の base64、だめなら base64url で戻し、UTF-8 として読めれば、その文を `base64` の形として、canary・登録した秘密・pattern で照らす（エントロピーは当てない）。戻せなければ、その並びは今までどおり（形を足さない）。1 段だけ（base64 の中の base64 は戻さない）。
- 限界（7 章）：似た字（キリル文字の A など、NFKC が畳まない字）、結合文字（U+0300）、欄や要求をまたいで分けたもの、逆順、gzip などの圧縮。

### 3.5 #5：`live_smoke` の RECORD

- `SagLimits` に、オーナーが決める 2 つを足す（既定なし。今の 2 つと同じ形）：
  - `record_keys`：RECORD に許す鍵の集合。
  - `max_record_bytes`：RECORD の大きさの上限。
- `live_smoke` の時、`Form.RECORD` は次をすべて満たす時だけ RECORD とする。満たさなければ本文として扱い、`LIVE_SMOKE_BODY` で拒む（ほかの規則も本文として当てる）：
  - UTF-8 の JSON の object（重なった鍵なし、`NaN` などの定数なし）。
  - 鍵が `record_keys` の中だけ。
  - 値が文字列・整数・真偽・`null` だけ（入れ子の object や配列は無し）。
  - 大きさが `max_record_bytes` 以下。
- `live_smoke` でない時は今までどおり（名乗りで決まる）。広げるかは 8 章。

### 3.6 #6：repr と局所変数

- `StoreRequest` の `repr` は、`data` の代わりに長さだけを出す（`data=<N bytes>`）。
- 例外の文（`str`・`args`）と監査の記録は、今も理由の名と所見の位置・HMAC だけ。これを試験で守る。
- traceback の局所変数：SAG の frame は、要求（`repr` は伏せる）と鍵（`scan_key`・`audit_key` の bytes）を局所変数に持つ。局所変数を集めるエラー追跡（`capture_locals` など）は、SAG と Gateway の process では使わない、と文書に書く（7 章、9 章）。

### 3.7 #9：P129 で生き残った変異（14 個）

| P129 | 中身 | 殺す試験（作り直した後の形で） |
|---|---|---|
| Q02 | HTML の後の `\u` を戻さない | `&#92;u0041` の形の canary |
| Q04 | 最初の `\u` を戻さない | `&#65;` の形の canary |
| Q05 | `decoded_normal` の形が無い | 符号化した書式の文字（`%E2%80%8B`）を挟んだ canary が `decoded_normal` で見つかる |
| Q06 | `normal` の形が無い | 全角の canary の所見の形の名が `normal`（同じ文が `decoded_normal` にもあるので、名だけの違い。名を試験で守る） |
| Q07 | サロゲートの対をつながない | `😀` を挟んだ形と、`\u` で書いた BMP の外の字 |
| Q08 | `MAX_FINDINGS` を 1 に | 所見が 32 で止まり、それより多くない試験 |
| Q09 | 所見の HMAC を検査の鍵で作る | 所見の HMAC が監査の鍵のもの（再計算して比べる） |
| Q11 | `action_hash` からラベルを外す | ラベルだけ違う 2 つで `action_hash` が違う |
| Q17 | canary を正規化せずに登録 | 全角で登録した canary が半角の文で見つかる |
| Q18 | `AUDIT_FAILED` が `facts` を持たない | `facts` が在り、決定が入っている |
| Q23 | U+3164 を外す | 範囲が 1 つ（同じ関数）であることと、U+3164 を挟んだ canary |
| Q24 | 蒙古文字の選択子を外す | 同上（U+180B〜U+180F） |
| Q25 | タスクの側の `BAD_PROFILE` を外す | `check_live_smoke_task("live_smoke", …)` が `BAD_PROFILE` |
| Q27 | 所見の HMAC の領域の区切りを外す | 所見の HMAC を、領域つきで再計算して比べる |

### 3.8 INFO

- #7：`data_hash` は監査の鍵での HMAC。鍵を持つ者は、短い値なら試して戻せる。鍵を持つ者は信頼する側なので、限界として書く。
- #8（宛先の数え方、タスクが Mapping でない時）、#10（import の契約）、#11（canary の畳み方：#1 で G05 の形に 1 つ）、#12（pattern：#1 で 1 つ）：書くだけ。

### 3.9 前の試験への影響（予想）

- G08b の試験のうち、「ほかの字にくっついた秘密は見つからない」を守るものは、#2 で見つかるようになる（期待が変わる）。
- G08 の `test_live_smoke_stores_no_body_anywhere`：既定の `data`（JSON でない）の RECORD は、#5 で本文として拒まれる。RECORD の形の data にする。
- G08 の `SagLimits` を作る所（3 か所）：`record_keys`・`max_record_bytes` を足す。
- G05 と G08 の「2 つの写しが同じ」を守る試験は、同じ物を指すので、そのまま通る（中身は「同じ物である」に強める）。
- G05 の試験：区切りでない字の隣の秘密（`x<secret>y`）は見つかるようになる。前に「見つからない」を守る試験があれば期待が変わる。

## 4. 試験と変異

### 4.1 新しい試験（`tests/unit/test_g08c_p129_fixes.py`）

- #1：P129 の場面（C05・C06・C10・S04・F04・F08 の二重の符号化、C15〜C17 の escape の中の書式の文字、F02・C11 の JSON の書き方）を、G08 と G05 の両方に通し、両方が拒む（G08 は `CREDENTIAL_FOUND` か `DOUBLE_ENCODING`、G05 は今までどおり）。JSON の本文そのものの `\u` は G08 でも `DOUBLE_ENCODING` にならない。G05 と G08 の書式の文字の関数・pattern・戻し方が同じ物。新しい module の import が標準の library だけ（試験の中の設定で lint-imports）。
- #2：P129 の P02〜P16（文の終わりの `.` `:` `!` `?`、`@`・`#`・`-`・`%` の後、URL のパスの一節、file の名、`**…**`、`*…*`）が、G08 と G05 の両方で見つかる。区切りを中に含む秘密（G08b の場面）も、隣に句読点がある形で見つかる。7 文字の秘密は登録できない。
- #3：UUID を `_` でつないだ id、`run-YYYYMMDD-<hex>-<hex>-<hex>` の id、16 進数の hash、`sha256:`＋16 進数、この木の file のパスの `RECORD` が、`ENTROPY` にならない。base64 の 256 bit の値（`+` か `=` を含むもの）は、RECORD でも見つかる。
- #4：NBSP・U+3000・U+2028・U+205F・U+2800 で切った canary が見つかる（G08・G05）。U+17B4 で切った canary も。base64 の canary・登録した秘密が見つかる（G08・G05）。戻せない base64 の並びは、今までどおり。
- #5：`live_smoke` で、RECORD の形に合うものは通り、合わないもの（JSON でない、配列、許さない鍵、入れ子の値、上限を超える大きさ、重なった鍵）は `LIVE_SMOKE_BODY`。`live_smoke` でない時は今までどおり。`SagLimits` の新しい 2 つの値の確かめ（`BAD_LIMITS`）。
- #6：`repr(StoreRequest)` に本文が無く、長さがある。例外の文・`args`・`repr`、監査の記録に本文が無い（P129 の 36 通り）。
- #9：3.7 の表のとおり。

### 4.2 変異（実装の前に決めた）

| 名 | 変える所 | 殺すはずの試験 |
|---|---|---|
| N01 | G08 が書式の文字を戻す前に除かない | C15〜C17 |
| N02 | G08 が `DOUBLE_ENCODING` を見ない | C05・C06・C10・S04・F04・F08 |
| N03 | G08 が JSON の文字列を読まない | F02・C11 |
| N04 | G08 が JSON の本文そのものにも `DOUBLE_ENCODING` を当てる | JSON の `\u` の本文が通る試験 |
| N05 | 書式の文字から U+3164 を外す（1 つの範囲） | U+3164 の canary |
| N06 | 蒙古文字の選択子を外す | U+180B〜U+180F の canary |
| N07 | U+17B4・U+17B5 を足さない | U+17B4 の canary |
| N08 | 窓を片の初めからだけにする（G08b の形に戻す） | P02〜P16 |
| N09 | 区切りを除かない文で探す（区切りを含む秘密を探さない） | G08b の場面に句読点を足した試験 |
| N10 | 空白をそろえない | NBSP などで切った canary |
| N11 | U+2800 をそろえない | U+2800 の canary |
| N12 | base64 の形を作らない | base64 の canary |
| N13 | base64url を戻さない | base64url の登録した秘密 |
| N14 | UUID を外さない | UUID を `_` でつないだ id |
| N15 | 16 進数の並びを外さない | `run-…-<hex>` の id、`sha256:` の値 |
| N16 | RECORD の path を節ごとに測らない | file のパスの RECORD |
| N17 | `+`・`=` を含む値も path として扱う | base64 の RECORD の値が見つかる試験 |
| N18 | `live_smoke` の RECORD の形を見ない | P129 #5 の場面 |
| N19 | 許した鍵を見ない | 許さない鍵の RECORD |
| N20 | RECORD の大きさを見ない | 上限を超える RECORD |
| N21 | 入れ子の値を許す | 入れ子の RECORD |
| N22 | `repr` に本文を出す | repr の試験 |
| N23 | canary の畳み方を G08 の前の形（`casefold(normal(x))`）に | U+0390 などの canary（P129 #11） |

- 合わせて、P129 の Q01〜Q28 を新しい形に合わせて写したもの、G08 の W01〜W32、G08b の変異、G05・G06c・G06d・G06e の `inspector.py`・`request.py` の変異（前の一覧）を走らせ直す。当てはまらなくなったものは、わけを 6 章に書き、要るものは新しい形の写しを足す。

### 4.3 実装の時に足した・変えた変異

- 4.2 の N05・N06 は、P129 の Q23・Q24 と同じ所（共通の module の 1 つの範囲）なので、Q23・Q24 として走らせる。N23 は二つに分けた（N23a 見る形を casefold だけで畳む、N23b canary を `casefold(normal(x))` で登録する）。
- 足したもの：N12b（G05 が base64 を見ない）、N17b（path を `/` だけで切る）、N21b〜N21d（浮動小数、重なった鍵、配列を RECORD とする）、N24・N25（`WindowHasher`）、N26（G05 が `normal` の形を見ない）、N27・N28（canary を空白を残して比べる、G08・G05）、N29（base64 の形にもエントロピー）、N30（深すぎる JSON を拒まない）、N31（JSON として読まない）、N32a〜N32d（`SagLimits` の新しい値の確かめ）、N33（ASCII の近道が空白をそろえない）、N34（`still_encoded` が始めに書式の文字を除かない）、N35・N36（canary の畳んだ長さを見ない）。
- P129 の Q01〜Q28 は新しい形に写した（`/tmp/g08c/tools/muts_p129_adapted.py`）。G08 の W・G08b の X/Y・G06c〜G06e の I/U のうち、所が共通の module に移ったものは、新しい形の写し（`a`・`b` の付いた名、`/tmp/g08c/tools/muts_prev_adapted_g08c.py`）を足した。G08b の X03・X04・Y03・Y04（片の決まり）は、窓の探し方で決まりそのものが無くなったので写さない（N08 が逆の形）。X07・I08 は N26、R30a・I04 は Q03・Q01、I02a は W07a と同じ。

## 5. 結果

### 5.1 赤（実装の前）

- 【確認】木：`e8a1da9`（G06f の doc の commit。G06f の 1・5 章を足す doc の commit は、G08c の commit の後になった。G06f の doc の変更は文書だけで、code は同じ）に、新しい試験の file だけを置いた（`/tmp/g08c-work/red`、`/tmp/g08c/evid/red/red_test_files.sha256`）。
- 【確認】1 回目は、試験の file が `agent_core_textscan` を先頭で import していたので、集める段で止まった（`ModuleNotFoundError`、両 UID で rc=2。`/tmp/g08c/evid/red/first_attempt_collection_error/`）。共通の module は使う所で import し、`SagLimits` も試験ごとに作る形に直して、走らせ直した。
- 【確認】2 回目：UID 1000（basetemp `/tmp/g08c-work/u1000/red`）と UID 0（`/tmp/g08c-work/root/red`）の両方で **69 failed、16 passed、rc=1**。落ちた試験の名は両 UID で同じ。`/tmp` は前後とも 1777。
- 【確認】通った 16 は、今の作りで既に正しいもの：P129 の生き残りを殺すための試験（q02・q04・q05・q06・q17・q25、c11）、短すぎる登録の拒み、1 字足りない秘密、base64 でない並び、#2 の場面のうち区切り文字（`.`・`:`・`/`・`-`）が隣にある 5 つ（G08b の片の決まりで既に見つかった。`!`・`?`・`@`・`#`・`*`・`%`・字が隣にある形は落ちた）。
- 赤の後に足した・変えた試験は 6.7 の表。

### 5.2 誤検知の割合（#3）

【確認】`/tmp/g08c/tools/fp_rates.py`（種を決めた見本、`/tmp/g08c/evid/logs/fp_rates.txt`）。前の木 `e8a1da9` と直した木で、同じ見本を `JOURNAL` に書いた時の `ENTROPY` の所見の数：

| 見本 | 数 | 前（RECORD / 本文） | 後（RECORD / 本文） |
|---|---|---|---|
| `uuid_uuid` | 200 | 17.0% / 17.0% | 0% / 0% |
| `UUID_uuid`（前が大文字） | 200 | 96.0% / 96.0% | 0% / 0% |
| `req<uuid>x<uuid>` | 200 | 78.5% / 78.5% | 0% / 0% |
| `run-YYYYMMDD-<hex8>-<hex8>-<hex8>` | 200 | 16.5% / 16.5% | 0% / 0% |
| `sha256:<hex64>` | 100 | 0% / 0% | 0% / 0% |
| この木の file のパス（32 字以上） | 242 | 44.2% / 44.2% | 0% / 44.2% |
| 256 bit の base64（見つかるのが正しい） | 200 | RECORD 100% | RECORD 100% |

- パスの節を `/` だけで切った形（決定のとおり）では、RECORD で 242 のうち 6（2.5%）が残った（6.4、8 章 2）。
- 本文の中のパスは測り方を変えていない（8 章 3）。

### 5.3 重さ（#2）【実験】

- 測り方（`/tmp/g08c/tools/perf.py`、出力は `/tmp/g08c/evid/logs/perf_idle.txt`）：種を決めた英語の語の並び（4 KiB・64 KiB・1 MiB）。登録した秘密 2 つ（詰めて 20 字と 17 字）と canary 1 つ。G08 は `CredentialScanner.scan`、G05 は JSON の本文の `FinalEgressInspector.inspect`。それぞれ 3 回の最も速い値。前の木 `e8a1da9`（src は G08b のまま）と、試験の commit `a24b8f5` の離した checkout を、2 回ずつ交互に測った。Python 3.12.3、4 CPU。変異と回帰の走りが終わった後に測った（私の走りは無い）。load average は前も後も約 1.0 だった（同じ機械のほかのチームの分と【推測】）。

| 大きさ | G08 `scan`（前 → 後） | G05 `inspect`（前 → 後） |
|---|---|---|
| 4 KiB | 0.013 → 0.013 秒 | 0.004 → 0.019 秒 |
| 64 KiB | 0.21 → 0.22 秒 | 0.08 → 0.31〜0.37 秒 |
| 1 MiB | 3.73〜3.74 → 3.53〜3.62 秒 | 1.29〜1.40 → 4.98〜5.08 秒 |

- G08 は、窓の数が増えた分を `WindowHasher` と同じ文を 2 度見ないことで埋め、前とほぼ同じ。G05 は前は片ごとに照らしていたので、窓（位置 × 登録の長さの種類）の分だけ増え、約 3.8 倍になった。登録の長さの種類が増えれば、両方とも比例して増える（G08b の 5.3 と同じ形）。
- 走りと重なった時に測った値（`/tmp/g08c/evid/logs/perf.txt`、`WindowHasher` の前の作業の形を含む）は、比べに使わない。

### 5.4 変異

- 試験の commit `a24b8f5` の離した checkout（`/tmp/g08c-work/tree`、差分なし）で、UID 1000 の後に UID 0 を、1 つずつ走らせた（`&` なし、`-x` なし）。作業の写しと basetemp は UID ごとの 0700 の folder（`/tmp/g08c-work/u1000/mut`・`/tmp/g08c-work/root/mut`）の下だけ。runner は SIGINT と SIGHUP を既定に戻す wrapper（`sigdfl.py`）から始めた。各の変異の結果と落ちた試験の名は、両 UID で同じ【確認：`mut/*_uid1000.txt` と `_uid0.txt` を比べた】。

| 一覧 | 件数 | 両 UID の結果 |
|---|---|---|
| `muts_g08c.py`（4.2・4.3） | 43 | **43 KILLED** |
| `muts_p129_adapted.py`（P129 の Q01〜Q28 の写し） | 28 | **28 KILLED** |
| `muts_prev_adapted_g08c.py`（前の G の変異の写し） | 22 | **22 KILLED** |
| `muts_g08.py`（G08 の一覧） | 32 | 24 KILLED・7 NOT APPLIED・1 SURVIVED（W12） |
| `muts_g08b.py`（G08b の一覧） | 15 | 2 KILLED・13 NOT APPLIED |
| `muts_prev_g08b.py`（G08b の時の前の一覧） | 56 | 30 KILLED・25 NOT APPLIED・1 SURVIVED（W12。G08 の一覧を含む） |

- 試しの変異（`wt-p` の作業の木、root で 1 回）では N34・N35・N36・Q22 が生き残った。試験を 3 つ足し（6.7、`a24b8f5`）、正式な走りでは 4 つとも KILLED（N34 は `test_a_format_character_inside_a_single_percent_escape_is_not_a_double_encoding`、N35・N36 は `test_a_canary_shorter_than_eight_once_folded_cannot_be_registered`、Q22 は `test_a_github_token_needs_thirty_six_characters[35-False]`）。
- P129 で生き残った 14 件（3.7）は、写した形ですべて KILLED。Q23・Q24 は `test_one_range_of_format_characters_in_both`（範囲が 1 つ）で落ちた。
- 落ちた数が多いもの：N24（`WindowHasher` の内の pad の違い）96、N13（base64url を戻さない）55、N09（窓の前に区切りを除かない）53、Q03（`%` を戻さない）41。
- NOT APPLIED：所が共通の module に移った、または行の形が変わったもの。
  - G08 の W04〜W10 と G08b の W09a：写し W04a・W05a・W05b・W06a・W07a・W08a・W09b・W10a は KILLED。
  - G08b の X/Y の 13 件：写し X01a・X02a・X06a・X08a・Y01a・Y02a・Y06a・Y07a は KILLED。X03・X04・Y03・Y04（片の決まり）は決まりそのものが無くなった（N08 が逆の形）。X07 は N26 と同じ。
  - G06e の一覧の G05 の 17 件：R29・R30・R31・R31a・I02・I03・I06 の 7 件は G08b の時から NOT APPLIED（G08B の文書 5.4）。新しい 10 件のうち I01・I05・I07・I09・U11・U12 は写し（`a` の名）が KILLED。I04 は Q01、R30a は Q03、I08 は N26、I02a は W07a と同じ（4.3）。
- **W12（16 進だけの並びもエントロピーで測る）は同値**：`_measured` は測る前に、英数字に挟まれない 8 字以上の 16 進の並びを空白にする（#3）。測る並び（`[A-Za-z0-9+/=_-]` の最長の並び、RECORD の path ならその節）が 16 進だけなら、その前後は英数字でないので、先に空白にされている。だから `_HEX.fullmatch(token)` は真にならない。ランダムな文 200,000 個（16 進の並び・区切り・ほかの字を混ぜたもの）× 2 つの形で、`_measured` が返した 155,633 の並びに 16 進だけのものは 0 だった【確認：`/tmp/g08c/tools/w12_fuzz.py`、`/tmp/g08c/evid/logs/w12_equivalence.txt`】。`_HEX.fullmatch` の確かめは今は死んだ枝で、取り込みの時に外せる（9 章）【提案】。
- SigIgn：各 log の SigIgn の 326 行（runner・mutate.py の始めと各 pytest）はすべて `0000000001001000`（SIGPIPE・SIGXFSZ だけ）。runner の bash は `0000000001001004`（SIGQUIT。前の G と同じ）。`/tmp` は始める前・各変異の後・終わりで 1777【確認：`mut/run_mut_sig.txt`・各 log の `/tmp 0o1777`・`mut/tmp_*.txt`】。

### 5.5 回帰と静的な確かめ

- 回帰：既定の集合（68 file）＋ G02〜G09・G06f・G08c の試験（88 file）を、`a24b8f5` の離した checkout で走らせた。UID 1000・UID 0 とも **4026 passed**、rc=0（G06f の 3925 ＋ G08c の 101）。pytest の SigIgn `0000000001001000`。basetemp は `/tmp/g08c-work/u1000/g08c` と `/tmp/g08c-work/root/g08c`。`/tmp` は前・UID 1000 の後・UID 0 の後とも 1777。tzdata `2026e`【確認：`reglogs/`】。
- 静的な検査（`a24b8f5`）：ruff・ruff format（458 files）・mypy（458 files）・lint-imports 14 kept 0 broken・守るクラス 11 SAME・守る path（`tests/support`・C6-A）の差分なし・A（`6f86c6b`）との merge-tree rc=0・`pyproject.toml` は `e8a1da9` から足した行だけ（消した行 0）【確認：`logs/static_a24b8f5.txt`。`9d9671f` の分は `logs/static_9d9671f.txt`、植えた import で契約が破れることもそこで確かめた】。
- push：`e8a1da9 → 9d9671f`、`df788ea`（G09 の文書と一緒に `a24b8f5`）、`c58f926` を、それぞれ `ls-remote` で前と後に確かめた。CI の走りは 0 件【確認：`logs/push*_*.txt`】。

## 6. 実装の時に決めたこと

### 6.1 共通の module（`src/agent_core_textscan/text.py`）

- 【確認】中身：書式の文字（`is_format_char`・`strip_format_chars`・`has_format_chars`）、戻し方（`decode_percent`・`decode_backslash_u`・`decoded_forms`・`still_encoded`）、`normal`・`fold_canary`・`drop_spaces`・`is_space_like`、`PATTERNS`・`SEPARATORS`・`MIN_SECRET_CHARS`・`squeezed`・`windows`、`base64_texts`、`WindowHasher`、JSON（`MAX_JSON_DEPTH`・`json_too_deep`・`JsonObject`・`json_strings`・`looks_like_json`）。import は `base64`・`hashlib`・`html`・`re`・`unicodedata`・`collections.abc`・`__future__` だけ。
- 【確認】G05 の `request.py` は自分の写しを消し、同じ名で import し直す（`request.is_format_char` などは前の試験と呼び手のために残る）。`strip_json_format_chars`・`has_encoded_format_chars`（G05 が運ぶ文を直す・拒む規則）は G05 の物なので `request.py` に残した。
- 【確認】G05 の `inspector.py` と G08 の `sag_checks.py` は、書式の文字・戻し方・pattern・区切り・探し方の写しを消した。`inspector._PATTERNS` は G08 の前の試験が読む名なので、`PATTERNS` の別名として残した。
- 【確認】import の契約：`pyproject.toml` の末尾に `textscan-only-in-safety` を 1 つ足した（`agent_core` の中で `agent_core_textscan` を直に import できるのは `agent_core.safety` だけ。間を通る import は許す）。lint-imports は 14 kept。別の層（`agent_core.spend.ledger`）に import を植えると、この契約が壊れることを確かめた（5 章）。この module 自身が標準の library だけを使うことは、試験の中の設定（`textscan-pure`）で確かめ、`import os` を植えると壊れることも試験にした。
- 【確認】G06c の試験 `test_the_egress_package_imports_only_what_is_allowed`（egress が import してよい module の一覧を AST で確かめる）は、`agent_core_textscan.text` を知らずに落ちた。一覧に `agent_core_textscan.text` と `base64` を足し、`src/agent_core_textscan/` の file もこの検査の対象にした（共通の module も egress と同じ一覧に縛られる）。

### 6.2 #1：G08 の JSON の読み方（下書きから改めた）

- 実装の前の下書きは `StoreRequest` に `content_type` の欄を足す形だった。試験を書く時に、名乗りではなく形で決める形に改めた：本文（RECORD も）が `{` か `[` で始まり JSON として解析できれば、各文字列も見る（見る形の名は `json_raw`・`json_normal`・`json_decoded` など、`json_` を前に付ける。位置はその文字列の中の位置）。解析できなければ、ただの文として今までどおり見る（拒む理由は足さない）。理由：欄を足すと、呼び手が名乗らない限り JSON として読まれない（#5 の「名乗りを信じない」と同じ）。8 章の判断点 1。
- 二重の符号化の検査（`DOUBLE_ENCODING`）は、JSON として読めた時は各文字列に、読めない時は文全体に当てる。JSON の文そのものの `\uXXXX` は JSON の書き方なので見ない（G05 と同じ）。深すぎる JSON は `BODY_TOO_DEEP`（解析しない）。
- 書式の文字は戻す前に除く：`decoded`・`decoded_normal`・`base64` の形は、書式の文字を除いた文から作る。`raw`・`normal` は今までどおり（`raw` は書いたまま）。
- 理由の順：`CREDENTIAL_FOUND` の後に `BODY_TOO_DEEP` か `DOUBLE_ENCODING`、`LIVE_SMOKE_BODY` は今までどおり最後。

### 6.3 #2：窓で探す、と重さ

- 【確認】`windows(text, lengths)`：区切りと空白を除いた文の、登録した長さのすべての窓を、すべての位置で返す（位置は元の文での初めと終わり）。G05 と G08 が同じ関数を使う。G08b の「片の初めから片の終わりまで」の決まりは無くなった。
- 【確認】窓ごとに鍵付きハッシュが 1 つ要る。`hmac.new(...).copy()` の形は窓 1 つに約 0.9 µs、`hmac.digest` は約 1.3 µs、鍵を詰めた 2 つの状態を持つ形（RFC 2104 のとおり、`WindowHasher`）は約 0.53 µs だった（同じ process での比べ、`/tmp/g08c/evid/logs/hmac_bench.txt`）。`WindowHasher` を使い、`hmac.new` と同じ値であることを鍵の長さ 0・1・32・63・64・65・100 で試験にした。
- 【確認】G05 は `normal(form)` が `form` と同じ時、2 度目を見ない（G08 は前から同じ文を 2 度見ない）。`normal` は ASCII の文なら `str.translate` だけで済ます（答えは同じ。ASCII は NFKC のままで、書式の文字を含まない）。
- 重さの測り直しは 5 章。

### 6.4 #3：エントロピー

- 【確認】測る前に、UUID（大文字も、前後に字が付いていても）と、前後が英数字でない 16 進数 8 文字以上の並びを、同じ長さの空白に置き換える（位置は変わらない）。
- 【確認】RECORD の、`/` を含み `+`・`=` を含まない並び（path らしいもの）は、節ごとに測る。節は `/` だけでなく、`_` と `-` でも切った（決定は「`/` で区切った節ごと」）。理由：`/` だけで切ると、この木の file のパス 242 のうち 6（2.5%、`D103_D102_EXCLUSIVE_GATE_RECOVERY` などの長い file の名）が残った。`/` を含む base64 は標準の alphabet で、`_`・`-` を含まない（base64url は `/` を含まない）ので、`_`・`-` で切っても base64 の見つけ方は変わらない。8 章の判断点 2。
- 【確認】「path らしい値」は JSON の値ごとではなく、`_LONG_TOKEN` の並びごとに決める（位置がそのまま残るため）。RECORD は JSON の値が短いので、差は無い【推測】。
- 【確認】本文（BODY）の path は今までどおり並び全体で測る（決定は RECORD だけ）。5 章の割合を見ると、本文のこの木のパスは 44.2% のまま。8 章の判断点 3。
- `scan()` に `form`（キーワード、既定 `None`）を足した。`check_store` は、本文として扱う時は `Form.BODY`、RECORD として扱う時は `Form.RECORD` を渡す。G08 の前の試験の `Spy.scan` は 2 引数だったので、`form` を受け取る形に直した（6.7）。
- 【確認】base64 の形にはエントロピーを当てない（並びそのものは書いたままの形で測る）。これも試験にした。

### 6.5 #4：空白、canary、base64

- 【確認】`normal` の最後で、`str.isspace()` が真の字・Zs の字・U+2800 を U+0020 にする。
- 【確認】canary は、両方を畳んだ後、空白に見える字を除いて比べる（`drop_spaces`）。G05 は `drop_spaces(fold_canary(x))` を両方に、G08 は canary を `drop_spaces(fold_canary(c))`、見る形を `drop_spaces(NFC(casefold(view)))` にする。G08 が見る形に NFKC でなく NFC を当てるのは、全角の canary を `normal` の形で見つけたことを形の名で残すため（P129 Q06 を殺す試験が、その名を守る）。NFC は、casefold で 3 字に分かれる U+0390 などを 1 字に戻すために要る（P129 #11。これを試験にした）。
- 【確認】canary の登録で、畳んで空白を除いた長さも 8 字以上を求める（G05 は前から畳んだ長さを見ていた。G08 にも足し、両方とも空白を除いた長さにした）。
- 【確認】base64：`[A-Za-z0-9+/_-]{12,}={0,2}` の並びで、長さを 4 で割った余りが 1 でなく、二つの alphabet を混ぜていないものを戻し、UTF-8 として読めれば `base64` の形として見る（canary、登録した秘密、pattern）。UTF-8 でなければ、その並びは書いたままの形だけで見る（例外は「base64 の文でない」という答えで、飲み込む失敗ではない）。1 段だけ。G05 も同じ（`decoded_forms` の各形の中の並び）。
- 書式の文字に U+17B4・U+17B5 を足した（共通の module の 1 つの範囲）。

### 6.6 #5・#6

- 【確認】`SagLimits` に `record_keys`（空でない `frozenset[str]`）と `max_record_bytes`（0 以上の整数）を足した。既定は無い（今の 2 つと同じ）。違えば `BAD_LIMITS`。
- 【確認】`live_smoke` の時、RECORD は次をすべて満たす時だけ RECORD：大きさが `max_record_bytes` 以下、UTF-8 の JSON の object、鍵が重ならず `record_keys` の中だけ、値が文字列・整数・真偽・null（浮動小数・入れ子・配列は不可。`NaN` などの定数も不可）。満たさなければ、すべての規則で本文として扱い、最後に `LIVE_SMOKE_BODY`。監査の事実の `form` は名乗りのまま（理由で本文として扱ったことがわかる）。
- 【確認】`StoreRequest` の `repr` は `data=<N bytes>`。dataclass の `repr` を切り、手で書いた。
- 【確認】例外の文・`args`・`repr`、監査の記録（`to_record`）に本文が無いことを、9 つの target × 2 つの form で試験にした。

### 6.7 前の試験の変更

| 試験 | 変えたこと | わけ |
|---|---|---|
| `test_g08_sag_checks.py` の `LIMITS`、`test_the_limits_name_every_target` | `record_keys`・`max_record_bytes` を足した | #5 で必須の値になった |
| `test_g08_sag_checks.py::test_live_smoke_stores_no_body_anywhere` | RECORD の場面の data を `{"run_id": "run-1", "event": "done"}` にした | 既定の data（JSON でない文）は #5 で本文になる（3.9 の予想どおり） |
| `test_g08_sag_checks.py::test_a_too_large_write_is_refused_before_it_is_scanned` | `Spy.scan` が `form` を受け取る | 6.4 |
| `test_g08b_split_secrets.py::test_what_is_not_the_secret_is_not_found` | `glued`・`glued-start`・`glued-end`・`inside-start`・`inside-end` を外し、新しい試験 `test_g08c_a_secret_glued_to_other_letters_is_found` で「見つかる」にした。`plus`・`short` は残した | #2 で見つかるようになった（期待が逆になった） |
| `test_g06c_p121_fixes.py::test_the_egress_package_imports_only_what_is_allowed` | 6.1 | 共通の module |
| `test_g08c_p129_fixes.py`（赤の後） | q08 を、40 個の canary から 40 個の登録した秘密に変えた。U+0390 の canary、UUID の前後に字の付いた id、`json_` の形の名、base64 の形にエントロピーを当てない試験、浮動小数の RECORD、`WindowHasher` の試験を足した | q08：canary は 1 つの形に 1 つの所見なので 32 に届かない（窓は位置ごと）。ほかは実装の時に見つけた変異（4.2 に足した N23a・N14・N29・N21b・N24・N25）を殺すため |
| `test_g08c_p129_fixes.py`（試しの変異の後、commit `a24b8f5`） | 3 つの試験（5 件）を足した：1 つの `%` の escape の中の書式の文字は二重の符号化でない（`x %` ZWSP `41 y`）、畳むと 8 字に足りない canary（`abcd   efg`、`abcdefg` ＋ ZWSP）は G05・G08 とも登録できない、GitHub の token は `ghp_` の後に 36 字で見つかり 35 字では見つからない | 試しの変異（`wt-p` の作業の木で、root で 1 回）で N34・N35・N36・Q22 が生き残ったため。N34 は同値でない（呼ぶ側は書式の文字を除かずに渡す。`still_encoded` が初めに除かないと、1 回だけの `%` の escape を `DOUBLE_ENCODING` で拒む）。足した後、4 つとも殺せた |

## 7. わかったこと・残ること（限界）

- #3：エントロピーは補助の検査。小文字だけの値、`id.secret` の形（`.`・`:` で分けた片が 32 文字未満）、base64 の hash（SRI など）と秘密の区別、`/` を含み `+`・`=` を含まない base64 の値（RECORD では節ごとにしか測らない）は、見逃すか誤って見つける。本文の path は前のまま（5 章の 44.2%）。
- #4：似た字（キリル文字の A など NFKC が畳まない字）、結合文字（U+0300 など）、欄や要求をまたいで分けた値、逆順、圧縮（gzip など）、base64 の中の base64、16 進数や base32 で書いた値は見つけない。canary は空白を除いて比べるので、canary の字が空白をはさんで並ぶ普通の文も canary として拒む【推測：canary は合成の値なので、実際には起きにくい】。
- #2：窓で探すので、重さは文の長さ × 登録した長さの種類 × 見る形の数に比べる（5 章）。登録が 8 文字の秘密は、文の中の 8 文字の窓のすべてと照らすので、偶然の一致は鍵付きハッシュの 256 bit に任せる。
- #6：SAG の frame は要求と鍵（`scan_key`・`audit_key` の bytes）を局所変数に持つ。局所変数を集めるエラー追跡（`capture_locals`、`--showlocals`、`rich` の traceback など）は、SAG と Gateway の process では使わない。例外の文と監査の記録には局所変数を出さない。
- INFO #7：`data_hash` は監査の鍵での HMAC。鍵を持つ者は短い値を試して戻せる。鍵を持つ者は信頼する側なので限界とする。
- INFO #8・#10〜#12：#8（宛先の数え方、タスクが Mapping でない時）は今のまま書くだけ。#10（import の契約）は 6.1、#11（canary の畳み方）・#12（pattern）は #1 で 1 つになった。
- G05 の `request.py` の `has_encoded_format_chars` と `strip_json_format_chars` は G05 が運ぶ文の規則として残した。G08 は運ぶ文を直さないので、これに当たる物は無い。
- **分かっている限界（設計担当の決定、G06g-add2、2026-12-09）**：次の 2 つは今は直さない。
  - 本文（BODY）の中の path の誤検知：この木の file のパス（32 字以上）で **44.2%**（5.2）。RECORD は節ごとに測るので 0%。本文には広げない（広げると、本文の中の `/` を含む base64 の秘密の一部を見逃す。8 章の 3）。
  - G05 の `inspect` の重さ：1 MiB の文で **約 5 秒**（前は約 1.3 秒。5.3）。G08 の `scan` は約 3.6 秒（前と同じ）。上限か探し方は取り込みの時に決める（8 章の 4）。

## 8. 判断を仰ぐ点

1. #1 の JSON：`content_type` の欄を足さず、`{`・`[` で始まり解析できる本文を JSON として読む形にした（6.2）。名乗りに頼る形がよければ戻す。
2. #3 の path：決定の「`/` で区切った節ごと」に加えて、`_`・`-` でも切った（6.4。`/` だけだと 242 のうち 6 が残る）。`/` だけに戻すなら、その 6 は誤検知として残る。
3. #3 の本文：本文の中の path は前のまま並び全体で測る（この木のパスで 44.2%）。本文にも節ごとの測り方を広げるかは決定を仰ぐ（広げると、本文の中の `/` を含む base64 の秘密の一部を見逃す）。
4. #2 の重さ：1 MiB の文で G08 の `scan` は約 3.6 秒（前と同じ）、G05 の `inspect` は約 1.3 秒から約 5.0 秒になった（5.3）。上限（`max_bytes`、G05 の本文の大きさ）をこの重さで決めるか、窓の探し方を変える（例：登録の形を変える）かは、取り込みの時に決める【提案】。
5. #5：`live_smoke` でない時の RECORD は、今までどおり名乗りで決まる。広げるか（すべての profile で形を確かめる）は決定を仰ぐ。
6. #4：canary を空白を除いて比べる形（6.5）。U24 の決まり（空白をそろえる）より一歩強い。合わなければ、空白をそろえるだけに戻す。

### 8.1 設計担当の決定（G06g-add2、2026-12-09）

- 承認：1（JSON を形で決める）、2（path を `_`・`-` でも区切る）、6（canary を空白を除いて比べる）。
- 3（本文の path の誤検知 44.2%）と 4（G05 の重さ、1 MiB で約 5 秒）：今は直さず、7 章の「分かっている限界」に書いた。
- 5（RECORD の形の確かめを `live_smoke` の時だけ）：試験で `live_smoke` の道を必ず通すことを条件に承認。試験は G06g で足した（`tests/unit/test_g06g_add2.py`、`docs/reviews/G06G_Q15_FIXES.md` の 10 章）。
- W12 の死んだ枝（`_HEX.fullmatch`）は、取り込みの時に外してよい（9 章）。

## 9. 取り込みの時にすること

- `agent_core_textscan` を `root_packages` に入れ、試験の中の設定（`textscan-pure`）を pyproject の契約に移す。
- SAG と Gateway の process で、局所変数を集めるエラー追跡を使わないことを、設定と試験で守る（7 章 #6）。
- 8 章 4 の重さに合わせて、`max_bytes` と G05 の本文の上限を決める。
- G08 の `_HEX.fullmatch(token)` の確かめ（変異 W12 が同値になった所、5.4）を外すか、16 進の並びを外す所を 1 つにまとめる。
