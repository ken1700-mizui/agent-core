# G06c P121 の指摘の直し（G04b の押さえ・G06 の関門・G05 の形の検査）

> 文書の状態：**DRAFT**（2026-12-08 UTC。実装の前に 2〜4 章を書き、実装の後に 1・5〜10 章を書いた。設計から変えたところは 5.3 に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 元：③ の P121（`agent-core-evidence` `claude/p121-evidence` `9b32416` の `reviews/p121/P121_REPORT.md`、点検の木 `ce4dca8`）と、設計担当の決定（MEDIUM 1・2、LOW、INFO）。
> 順序の注記：指示は「G06b の後、G07 の前に G06c」。G07 は、この指示が届く前に済んで push されていた（`3c7f15e`）。G06c はその上に作り、後で G07 を確かめ直す（9 章）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- P121 の MEDIUM 2 つ・LOW 5 つ・INFO 4 つを、設計担当の決定のとおりに直した。コードの commit は `7a4b7e5`、試験の commit は `6f7f47e`【確認】。
- MEDIUM 1：次の月の押さえは呼び出しごと（鍵は `hold:<alloc_id>:<month>:<call_id>`）。同じ割り当ての 2 つ目・3 つ目の呼び出しも自分の押さえを書ける。照合の後の解放も押さえ（= 呼び出し）ごと【確認】。
- MEDIUM 2：同じ `attempt_id` の 2 つ目の Receipt は受け付けで `ATTEMPT_EXISTS`。失効は始めたすべての送りを閉じ、ack に送りごとに載せる。S16 の確かめ直しは残し、白箱の試験（失効が見落とした送りも ack の後に書かない）で S16 を初めて殺した（両 UID）【確認】。
- LOW：厳しいパスの文法、資格のヘッダーの許可の一覧と値の上限、正規化した検査（casefold・NFKC・ゼロ幅・HTML・`\u`・`%`・重なった JSON の鍵）、本文は `application/json` と `identity` だけ、GET・HEAD・DELETE は本文なし、egress の import は許可の一覧（AST の試験）【確認】。
- INFO：どの transport の例外も途中の状態を残さず `OUTCOME_UNKNOWN`。送った後に失敗を返す adapter は `OUTCOME_UNKNOWN`（`nothing_sent` が無い限り）。同じ `pep_instance_id` の関門は作れない【確認】。
- 試験は新しく 137（関数 51）。直した前の試験は 6.2 の表のとおり（消した・飛ばした試験は無い）【確認】。
- 変異：G06c の 48 は両 UID で 48 KILLED。前の G の 238（G02〜G07）は、両 UID で 226 KILLED、11 は行が変わって NOT APPLIED、1（G06 の S12）は当てると文法の誤りになる。NOT APPLIED と S12 の代わり 11（M20 は前からの M20a）は全部 KILLED。S16R（P121 の乱れた順だけで S16）は見込みどおり生き残った【確認】。
- 回帰は離した checkout（`6f7f47e`）で両 UID とも 3346 passed（3209 ＋ 137）。静的な検査・守るもの・A との試しの merge も通った【確認】。
- G07 は G06c より前に済んでいた（9 章）。G06c の木で G07 の試験 118 と変異 38 を走らせ直し、全部通った・止まった【確認】。

## 2. 作るもの（設計）

### 2.1 MEDIUM 1（G04b）：次の月の押さえは呼び出しごと

- `HOLD_NEXT_MONTH` に `call_id` を足す。文字は `^[A-Za-z0-9][A-Za-z0-9._-]{0,55}$`（`:` を含まない）。
- 冪等の鍵を `hold:<alloc_id>:<month>:<call_id>` にする。`month` は形が決まり、`call_id` は `:` を含まないので、鍵から 3 つが一意に読める。長さは最大 198 で、鍵の上限 200 に収まる。
- `_check_hold` から「同じ割り当て・同じ月の押さえは 1 つ」（`HOLD_EXISTS`）を外す。代わりに：
  - 同じ（割り当て・月・呼び出し）の押さえがもうあれば `HOLD_EXISTS`（帳を通すと同じ鍵の再送で、同じ本文なら前の記録を返し、違えば `SpendConflictError`）。
  - 同じ `hold_id` が別の（割り当て・月・呼び出し）で使われていれば `HOLD_ID_EXISTS`（照合 `HOLD_SETTLE` は `hold_id` で押さえを指すので、1 つの `hold_id` は 1 つの押さえ）。
- `SpendLedger.hold_next_month` は `call_id` を要る引数にする。`next_month_holds` は `call_id` を本文に入れる（`hold_id` は前と同じ `hold-<call_id>-<month>`）。
- 照合の後の解放（`HOLD_SETTLE`）は前から押さえごと（= 呼び出しごと）。変えない。
- 押さえを書けなければ送らない：G04b の文書 10 章のとおり、呼び出しの側（統合）が `hold_next_month` の成功を確かめてから送る。⑤ の範囲では、書けない時に例外が出ることを試験で確かめる。
- 1 つの押さえの額は今のとおり `amount_max` 以下。同じ割り当ての押さえの和には上限を付けない（記録は起きたことの記録で、月の上限は止め（G06b）で扱う）。判断の点に挙げる。

### 2.2 MEDIUM 2（G06）：attempt_id は関門の中で一意

- `accept_receipt` は、もう受けた `attempt_id` の Receipt を `ATTEMPT_EXISTS` で拒む（`receipt_id` の重なりは前のとおり `RECEIPT_EXISTS`、先に見る）。拒んだ時は何も残さない。
- 関門は始めた送りを、`attempt_id` の表ではなく、始めた順の一覧で持つ。失効は一覧のすべての未完の送りの接続を閉じ、ack の `started_before`・`close_failed` に送りごとに 1 つずつ載せる。前の受け付けの検査をすり抜けて同じ `attempt_id` が 2 つあっても、両方を閉じて両方を載せる（深い守り）。
- `dispatch(attempt_id)` は前のとおり使える。
- S16（書くごとの世代の確かめ直し）は残す。P121 の probe（同じ `attempt_id` の 2 つの Receipt）は、直しの後は受け付けで拒まれるので、公の API からは S16 を殺せない。殺す道は白箱の試験にする：関門の送りの一覧を空にして（失効が送りを見落とした場合をまねる）失効し、その後の `step` が 1 バイトも書かないことを確かめる。

### 2.3 INFO（G06）

- 開く（`open`）・書く（`write`）が `TransportFailedError` 以外の例外を出したら、状態を `OUTCOME_UNKNOWN`（理由 `TRANSPORT_ERROR`）にし、例外を送りの `error` に残す。書く時は接続を閉じる。`Exception` でない例外（`KeyboardInterrupt` など）は、状態を同じく決めてから出し直す。途中の状態のままは残さない。
- 閉じる（`close`）がどんな例外を出しても `close_failed` にする（前は `TransportFailedError` だけ）。
- `TransportFailedError` に `nothing_sent`（既定 False）を足す。書く時の失敗が `FAILED_DEFINITE` になるのは、まだ 1 バイトも受け付けられておらず、かつ adapter が `nothing_sent=True` と言った時だけ。ほかは `OUTCOME_UNKNOWN`（送った後に失敗を返す adapter で二重に課金しない）。開く時の `TransportFailedError` は前のとおり `FAILED_DEFINITE`（要求のバイトはまだ無い）。
- 同じ `pep_instance_id` での再起動：`SendGate` は要る引数 `instances`（`PepInstanceRegistry`）を取り、作る時に `claim(pep_instance_id)` が `True` を返した時だけ作れる。前に使った id なら `PEP_INSTANCE_REUSED` で作れない。使った Receipt の持ち越しはしない（拒む方を選んだ）。台帳の永続は統合の項目。
- 本文のある GET・HEAD・DELETE は拒む（2.4 の本文の規則）。

### 2.4 LOW（G05）

**パス**（いつも厳しい文法。`allow_ambiguous_path=True` は登録で拒む）

- `/` で始まり、`/` で分けた区切りは空でなく、`.` だけの区切り（`.`・`..`・`...` など）でない。文字は `A-Z a-z 0-9 - . _ ~` だけ。
- 印字できない文字・非 ASCII（全角の点など）・`?`・`#`・`\` は `BAD_PATH`。
- `%` の符号化はどれも拒む：形が壊れていれば `BAD_PERCENT`、小文字の 16 進は `AMBIGUOUS_ENCODING`、ほかは `AMBIGUOUS_PATH`（`%00`・`%0D%0A`・`%3F`・`%23`・overlong UTF-8 の `%C0%AE` を含む）。
- `//` と `.` だけの区切りは `AMBIGUOUS_PATH`。ほかの文字（`;`・`=`・`,`・`!`・`$`・`'`・`(`・`)`・`*`・`+`・`&`・`@`・`:`）は `PATH_CHAR_NOT_ALLOWED`（`..;` も）。
- `allowed_paths` の各々も同じ文法（末の `/*` は前の部分を見る）。外れれば登録で `BAD_PATH`。

**credential_header**

- 名は許可の一覧 `authorization`・`x-api-key`・`api-key`・`x-goog-api-key` のどれか（外れれば `CREDENTIAL_HEADER_NOT_ALLOWED`）。枠のヘッダー（`host`・`content-length`・`transfer-encoding`・`connection` など、今の予約の一覧）は先に `CREDENTIAL_HEADER_RESERVED`。予約の一覧は `destination.py` に移す。
- 値は 512 バイトまで（超えれば `BAD_CREDENTIAL_VALUE`）。要求の大きさは、資格を入れた後のバイトでも確かめる（`REQUEST_TOO_LARGE`）。

**canary と検査の正規化**

- 照らす前に、各々の欄の文を戻す：HTML の文字参照（`html.unescape`）、`\uXXXX`（サロゲートの対も）、`%` の符号化（URL のほか、クエリ・ヘッダー・本文の値も。相手が二重に戻す場合に備える）、その組み合わせ。JSON の本文は、重なった鍵の値もすべて残して読む。
- 戻した各々の文を NFKC にし、ゼロ幅の文字（U+200B〜U+200D、U+2060、U+FEFF、U+180E、U+00AD）を除く。canary はさらに casefold して、同じく正規化した canary と照らす。資格の形・指紋・エントロピーは、戻した文と、その NFKC・ゼロ幅除きの文で見る（casefold はしない）。
- 残る限界（base64 などほかの符号化、欄をまたいだ分け、同形の別の文字のうち NFKC で寄らないもの）は 8 章に書く。

**本文の規則**（`check_request` の中、どの使い手も同じ）

- 本文・`content_type`・`content_encoding` を持てるのは POST・PUT・PATCH だけ。ほかの方法（GET・HEAD・DELETE など）は `BODY_NOT_ALLOWED`。
- `content_encoding` は無いか `identity` だけ（gzip などは `CONTENT_ENCODING_NOT_ALLOWED`）。
- `content_type` は、ちょうど `application/json` だけ（ほかは `CONTENT_TYPE_NOT_ALLOWED`。charset の引数も付けない）。本文があれば `content_type` が要る（`CONTENT_TYPE_REQUIRED`）。`application/json` の本文は UTF-8 の正しい JSON（`NaN`・`Infinity` は拒む。外れれば `BODY_NOT_JSON`）。
- これでフォームや multipart をエントロピーで誤って拒む形は無くなる（明示の理由で先に拒む）。

**egress の import**

- `agent_core_egress` のすべての `.py` の import（関数の中も）を AST で読み、許した名の一覧にあるものだけを通す試験にする。許すのは `__future__`・`agent_core_egress`（とその下）・`pydantic`・`typing`・`dataclasses`・`enum`・`collections`・`collections.abc`・`contextlib`・`threading`・`json`・`hashlib`・`hmac`・`math`・`re`・`datetime`・`unicodedata`・`html`。`__import__`・`importlib`・`eval`・`exec`・`compile` の名も拒む。
- 植えた試験：`import _ssl`・`import select`・関数の中の `import smtplib`・`__import__("socket")`・`import importlib` が落ちること。
- 前の import-linter の禁止の契約の試験はそのまま残す（二重の守り）。

## 3. 試験の方針

- 新しい試験は `tests/unit/test_g06c_p121_fixes.py`。P121 の probe（`test_p121_item34_g06.py`・`test_p121_item12_g05.py`・`test_p121_item6_g04b.py`）を、主張を `assert` にして入れる。
- 仕様が変わるので直す前の試験：
  - G04b：`_hold` の助けに `call_id` を足す。`HOLD_EXISTS` の試験は「同じ呼び出し」の形に直し、「別の呼び出しは書ける」を足す。
  - G05：パスの拒みの表（`%E2%82` などの理由）、`_loose()`（`allow_ambiguous_path=True`）を使う試験、URL の `%` の符号化を使う検査の試験（`CanonicalRequest` を直に作る形にする）、`application/json` 以外の本文の試験、import の試験。
  - G06：`_gate` の助けに `instances` を足す。`SendGate(...)` を直に作る試験にも足す。
  - G06b：`hold_next_month` の 3 つの呼び出しに `call_id` を足す。
- 試験の basetemp は `/tmp/g06c-work/...`（自分専用の深いフォルダ）。走らせる前と後に `/tmp` の mode が 1777 であることを確かめる。

## 4. 変異の一覧（実装の前に決めた）

名と弱め方をここで決める。行の型は実装の後に spec に書く。両方の UID で走らせる。

**押さえ（H）**

| 名 | 弱め方 |
|---|---|
| H01 | 冪等の鍵が `call_id` を含まない（`hold:<alloc>:<month>`） |
| H02 | `_check_hold` が前の「割り当て・月で 1 つ」を残す |
| H03 | 別の押さえと同じ `hold_id` を受ける（`HOLD_ID_EXISTS` を外す） |
| H04 | 同じ（割り当て・月・呼び出し）を `state.check` で受ける（`HOLD_EXISTS` を外す） |
| H05 | `call_id` の文字に `:` を許す |
| H06 | `next_month_holds` が `call_id` を本文に入れない（決まった値） |
| H07 | `hold_next_month` が `call_id` を本文に渡さない（決まった値） |

**関門（A）**

| 名 | 弱め方 |
|---|---|
| A01 | `accept_receipt` が `attempt_id` を確かめない |
| A02 | `ATTEMPT_EXISTS` で拒んだ Receipt を表に残す（受け付けの順を逆にする） |
| A03 | 失効が `attempt_id` の表（1 つの id に 1 つ）だけを見る |
| A04 | ack の `started_before` を `attempt_id` で重ねて 1 つにする |
| A05 | 閉じる時に `TransportFailedError` だけを捕る |
| A06 | 開く時のほかの例外で状態を `DISPATCH_STARTED` のまま残す |
| A07 | 書く時のほかの例外で状態を残す（捕らない） |
| A08 | 書く時のほかの例外で接続を閉じない |
| A09 | 書く時の失敗で `nothing_sent` を見ない（0 バイトならいつも `FAILED_DEFINITE`） |
| A10 | 例外を `error` に残さない |
| A11 | `Exception` でない例外で状態を残す |
| A12 | 作る時に `instances.claim` を呼ばない |
| A13 | `claim` の答えを見ない |
| S16 | 書くごとの世代の確かめ直しをしない（G06 の S16 と同じ弱め方。白箱の試験で殺す） |
| S16R | S16 を P121 の乱れた順の試験（collide）だけで走らせる。直しの後は重なりが受け付けで拒まれるので、生き残ると見込む（情報） |

**パス（P）**

| 名 | 弱め方 |
|---|---|
| P01 | 曖昧でない `%` の符号化を通す（前の規則） |
| P02 | 文字の許可の一覧を外す（`;` などを通す） |
| P03 | `.` だけの区切り `...` を通す |
| P04 | 末の空の区切り（`/v1/files/`）を通す |
| P05 | `allowed_paths` の各々の文法を確かめない |
| P06 | `allow_ambiguous_path=True` を登録で受ける |

**資格のヘッダー（C）**

| 名 | 弱め方 |
|---|---|
| C01 | 名の許可の一覧を外す |
| C02 | 予約の名を先に拒まない |
| C03 | 値の大きさの上限を外す |
| C04 | 要求の大きさを資格を入れる前だけで測る |

**検査（I）**

| 名 | 弱め方 |
|---|---|
| I01 | casefold しない |
| I02 | NFKC にしない |
| I03 | ゼロ幅の文字を除かない |
| I04 | HTML の文字参照を戻さない |
| I05 | `\uXXXX` を戻さない |
| I06 | JSON の重なった鍵の値は最後のものだけを見る |
| I07 | canary の側を正規化しない |
| I08 | 資格の形を NFKC の文で見ない |
| I09 | クエリ・ヘッダー・本文の `%` の符号化を戻さない |

**本文（B）**

| 名 | 弱め方 |
|---|---|
| B01 | `content_encoding` の gzip を通す |
| B02 | `application/json` 以外の `content_type` を通す |
| B03 | `content_type` の無い本文を通す |
| B04 | JSON でない本文を通す |
| B05 | GET の本文を通す |
| B06 | 本文の無い HEAD の `content_type` を通す |
| B07 | JSON の `NaN` を通す |

**前の変異**：G02・G03・G04・G04b・Q07・G06b・G05・G06・G07 の spec を G06c の木で走らせる。行が変わって当たらないものは n/a とし、同じ弱め方の代わりを足す（5 章に表）。

## 5. 結果

### 5.1 G06c の変異（`mut/muts_g06c.py`）

- 両 UID とも 48 KILLED、0 SURVIVED【確認】（`mut/muts_g06c_uid0.txt`・`_uid1000.txt`）。各変異の後に `/tmp` が 0o1777 であることを確かめた（全部 0o1777）。
- 殺した試験の例：H01 は G04b の鍵の試験、H04・H05 は G06c、A01〜A04 は G06c の受け付けと白箱の試験、A05〜A11 は G06c の INFO の試験、A12・A13 は再起動の試験、S16・S16P は白箱の「失効が見落とした送り」の試験、P・C・I・B は G06c の表の試験。
- S16R（`mut/muts_g06c_info.py`）：両 UID とも SURVIVED。直しの後は重なった `attempt_id` が受け付けで拒まれるので、P121 の乱れた順の試験だけでは S16 を殺せない。見込みどおり（4 章）【確認】。

### 5.2 前の G の変異（`mut/muts_prev_g06c.py`、元の一覧は `mut/prev/`）

| G | KILLED | NOT APPLIED | 備考 |
|---|---|---|---|
| G02 | 30（M20a を含む） | 1（M20） | M20 は G04b の時から M20a で代えている |
| G03 | 30 | 0 | |
| G04 | 25 | 0 | |
| G04b | 15 | 1（Q08） | Q08a で代えた |
| Q07 | 14 | 0 | |
| G06b | 23 | 0 | |
| G05 | 29 | 7（R14・R15・R18・R19・R20・R30・R31） | R14a〜R31a で代えた |
| G06 | 23 | 2（S15・S25） | S15a・S25a で代えた。S16 は初めて KILLED。S12 は下のとおり |
| G07 | 38 | 0 | |

- 両 UID で同じ【確認】。
- S12 は当たるが、新しい `except` の節の前に文を動かすので文法の誤り（`1 error`、試験の失敗ではない）。止まったとは数えず、同じ弱め方の S12a（`mut/muts_prev_adapted2_g06c.py`）を作り、両 UID で KILLED【確認】。
- 代え（`mut/muts_prev_adapted_g06c.py`、10 件）：両 UID とも 10 KILLED【確認】。
- G06c の自分の変異と代えの変異は、当てた後に文法が通ることを確かめた（誤りは S12 だけ）【確認】。

| 代え | 同じ弱め方 |
|---|---|
| Q08a | 同じ割り当て・月・呼び出しの押さえを受ける |
| R14a・R15a | 予約の一覧（`destination.py` に移した）から `host`、`content-length`・`transfer-encoding` を除く |
| R18a | `.` だけの区切りを通す |
| R19a | `%2E`・`%2F` を `%` の確かめから外す |
| R20a | 小文字の 16 進を通す |
| R30a | `%` を戻さない |
| R31a | JSON の文字列を読まない |
| S15a | 一部を書いた後の失敗を `FAILED_DEFINITE` にする |
| S25a | ack に始めた送りを載せない |
| S12a | `DISPATCH_STARTED` を開いた後に記録する |

### 5.3 設計から変えたところ

- 検査の戻しに `%`（クエリ・ヘッダー・本文の値）を足し、変異 I09 を足した。実装の前（文書の DRAFT の段階）に変えた。
- G06c の試験は、初め G04b・G05・G06 の試験のファイルから助けを import していたが、mypy が通らないので、助けを試験のファイルの中に写した（6.3 の赤は写した後の試験で取り直した）。

## 6. 試験

### 6.1 新しい試験（`tests/unit/test_g06c_p121_fixes.py`、関数 51、集めると 137）

- 押さえ：2 つ目・3 つ目の呼び出しが自分の押さえを書ける（P121 の probe）。鍵の形と長さ（最大 198）。`call_id` の文字（`:`・57 文字・空・先頭の `-`・`/`・空白は拒む）。1 つの `hold_id` は 1 つの押さえ（`HOLD_ID_EXISTS`）。同じ呼び出しの 2 つ目は `state.check` で `HOLD_EXISTS`、帳を通すと `SpendConflictError`。帳が渡した `call_id` を書く。書けなければ例外で、押さえは残らない。
- 関門：同じ `attempt_id` の 2 つ目の Receipt は `ATTEMPT_EXISTS`、表に何も残らず、開くのは 1 回。白箱（受け付けをすり抜けた重なり）で、失効が両方を閉じ、ack に 2 つずつ載る。どんな例外の close も `close_failed`。S16 を殺す白箱の試験（失効が見落とした送りも、ack の後に 1 バイトも書かない）。P121 の乱れた順（150 の種 × 200 の操作、重なり無しと重なり有り）とスレッド（送り 8 と失効 1、20 回）を主張つきで。
- INFO：開く・書くのほかの例外（`OSError`・`BrokenPipeError`）で `OUTCOME_UNKNOWN`・`TRANSPORT_ERROR`・`error` に残る・接続を閉じる。`KeyboardInterrupt` は状態を決めてから出し直す。書く時の失敗の分け（`fail`・`fail_after_send`・3 バイトの後・block の後）。送った後に失敗を返す adapter（P121 の probe）は `OUTCOME_UNKNOWN`。開く時の失敗は前のとおり `FAILED_DEFINITE`。同じ `pep_instance_id` の再起動は `PEP_INSTANCE_REUSED`（時計が 0 からでも 1000 からでも）、別の id の関門は古い Receipt を `PEP_MISMATCH`。登録簿の答えが `True` でなければ拒む。
- パス：25 の拒みの表（`;`・`..;`・`=`・`,`・`!`・`$`・`'`・`(`・`*`・`+`・`&`・`@`・`:`・`%00`・`%0D%0A`・`%3F`・`%23`・`%C0%AE`・`%E2%82%AC`・`...`・`....`・末の `/`・全角の点・NUL）。`build_http11` に直に作った要求を渡しても同じく拒む。文法どおりのパスは通る。`allowed_paths` の 9 つの悪い形は登録で拒む。
- 資格のヘッダー：許可の 4 つの名は登録でき、その名で入る。枠の 11 の名は `CREDENTIAL_HEADER_RESERVED`、ほかの 4 つの名は `CREDENTIAL_HEADER_NOT_ALLOWED`。値は 512 まで。要求の大きさは資格を入れて測る。
- 検査：大文字小文字、全角（NFKC）、7 つのゼロ幅の文字、HTML の文字参照（10 進・16 進）、JSON の外の `\uXXXX`、クエリ・ヘッダー・本文の `%`、重なった鍵の初めの値（`\/` の符号化で、JSON を読まないと見えない形）、canary の側の正規化、資格の形の全角とゼロ幅。P121 の canary の符号化の probe。きれいな JSON の要求は通る。
- 本文：`identity` 以外の `content_encoding`、`application/json` 以外の 6 つの `content_type`、`content_type` の無い本文、7 つの JSON でない本文（空・壊れ・UTF-8 でない・`NaN`・`Infinity`・`-Infinity`）、GET・HEAD・DELETE の本文・`content_type`・`content_encoding`。どれも `canonicalize` と、直に作った要求の `build_http11` で同じ理由。PUT の JSON は通る。
- import：`agent_core_egress` のすべての `.py`（`ledger_admin.py` を含む）が許可の一覧だけを使う。植えた 10 の形（`_ssl`・`select`・関数の中の `smtplib`・`__import__('socket')`・`importlib`・`from importlib import import_module`・相対 import・`os`・`http`・`getattr(object, '__import__')`）が見つかる。

### 6.2 直した前の試験（仕様が変わったため）

| 試験 | 直したこと | 理由 |
|---|---|---|
| G04b `_hold` の助け | `call_id`（既定は `call-<hold_id>`）を渡す | `hold_next_month` の要る引数 |
| G04b `test_the_hold_records_are_strict_and_keyed_by_their_body` | 鍵の期待を `hold:alloc-1:2027-01:call-1` に。`call_id` の無い本文は拒むことを足した | MEDIUM 1 |
| G04b `test_one_hold_per_allocation_and_month` | `test_one_hold_per_allocation_month_and_call` に置き換えた（別の呼び出しは書ける、同じ呼び出しは `SpendConflictError`、同じ `hold_id` は `HOLD_ID_EXISTS`） | MEDIUM 1 |
| G04b ほか 3 か所 | 本文に `call_id` を足した | MEDIUM 1 |
| G05 `test_ambiguous_paths_pass_only_where_the_destination_allows_them` | `test_ambiguous_paths_are_refused_at_every_destination` に置き換えた | LOW パス |
| G05 本文を持つ検査の試験（8 か所） | 本文を JSON にし `application/json` を付けた | LOW 本文 |
| G05 `_loose()` | `allow_ambiguous_path=True` を外した | LOW パス |
| G05 URL の `%` の canary（2 か所） | `CanonicalRequest` を直に作る（`_raw`）。検査は構造の規則とは別の補いなので、構造で拒まれる要求でも見つけることを確かめる | LOW パス |
| G05 `test_the_size_limits` | 大きな本文を JSON に | LOW 本文 |
| G06 `_gate` と `SendGate(...)` の 1 か所 | `instances=FakePepInstances()` を足した | INFO 再起動 |
| G06b 3 か所 | `hold_next_month` に `call_id` を足した | MEDIUM 1 |

試験を消したもの・飛ばしたものは無い。G05 の import-linter の禁止の契約の試験はそのまま残した。

### 6.3 赤（直す前の木 `3c7f15e` に、直した後の試験を置いて）

- 両方の UID で `223 failed, 238 passed`、落ちた試験の集まりは両方で同じ【確認】。内訳：G06c 109、G04b 51、G06 60（`instances` の引数）、G06b 2、G05 1（`allow_ambiguous_path` の試験）。
- G06c の試験で前の木でも通るもの（28）は、前からの振る舞いを留めるもの（文法どおりのパスが通る、import の許可の一覧に今のファイルが収まる、など）。
- 記録：`red/red_uid1000.txt`・`red/red_uid0.txt`。最初の赤（試験の助けを他の試験のファイルから import していた版）は `red/run0_*` に残した。結果は同じ 223 failed。

## 7. 回帰・静的な検査・守るもの

- 回帰：`6f7f47e` の離した checkout（`/tmp/g06c-work/tree-6f7f47e`。終わった後に消した）で、既定の集合（G01 と同じ 68 ファイル）＋ G02〜G07 と G06c の試験 9 ファイル。UID 1000・UID 0 とも 3346 passed、rc=0【確認】（`reglogs/`）。basetemp は `/tmp/g06c-work/u1000/g06c` と `/tmp/g06c-work/root/g06c`。`/tmp` は前・UID 1000 の後・UID 0 の後とも 1777。時刻表は tzdata `2026e`。
- 静的な検査：ruff・ruff format（438 files）・mypy（438 files）・lint-imports 13 kept・守るクラス 11 SAME・判定器と C6-A の差分なし【確認】（`logs/static.txt`）。
- 守るもの：`tests/support` と `tests/prototypes/c6_foundation` の差分なし【確認】（`logs/merge_check.txt`）。`pyproject.toml` は変えていない（契約の commit は無い）。
- A（`impl/phase-2-evaluation` `9689597`）との `git merge-tree`：衝突なし、変えたファイルの重なりなし【確認】。
- 赤から実装まで、`/tmp` を走らせる前と後に確かめた（いつも 1777）。

## 8. 残る限界

- 検査が戻さない符号化：base64・base32・16 進の文字列・gzip などの圧縮（本文は `identity` だけなので圧縮した本文は先に拒む）・UTF-16 などほかの文字の符号化（本文は UTF-8 の JSON だけなので先に拒む）・ROT13 など。canary が 2 つ以上の欄に分かれた形（クエリの 2 つの値、JSON の 2 つの文字列）も見つけない。NFKC で寄らない同形の文字（キリル文字の `А` など）も見つけない【確認：設計で除いた】。
- 検査は補いで、構造の規則（パス・ヘッダー・本文）と、送る先の登録・ラベル（EgressCheck）が主な守り。
- `PepInstanceRegistry` の永続は統合の項目。⑤ の範囲は約束（protocol）と偽物だけ。登録簿が失われると、同じ id での再起動を拒めない【推測：統合で、id を一度だけ作る仕組み（単調な世代つきの id など）と組み合わせる】。
- 1 つの割り当ての押さえの和には上限を付けていない（1 つの押さえは `amount_max` 以下）。月の上限を超えれば G06b の止めが働く。
- パスは根の `/` と末の `/` を拒む。Phase 3A の送り先（`/v1/messages` など）はこれで足りるが、末の `/` を要る API は登録できない。
- `content_type` は `application/json` ちょうど。`; charset=utf-8` を要る送り先は登録できない（JSON は UTF-8 と決まっているので要らない、と考えた）。
- 関門の重なりの守りは 2 段（受け付けで拒む、失効は一覧で全部）。公の API からは重なりを作れないので、2 段目は白箱の試験でだけ確かめている。

## 9. G07 の確かめ直し

- 順序：指示は G06b → G06c → G07 だったが、G06c の指示が届いた時、G07 はもう済んで push されていた（`3c7f15e`、証拠 `claude/g07-evidence` `4ae2ab1`）。G06c はその上に作った。
- G06c の木で：G07 の試験 118 は回帰の中で両 UID とも通った。G07 の変異 38 は両 UID とも 38 KILLED【確認】。
- egress の import の許可の一覧の試験は `ledger_admin.py` を含めて見ており（含むことを試験が確かめる）、`ledger_admin.py` の import（`contextlib`・`json`・`threading`・`collections`・`collections.abc`・`dataclasses`・`typing`）は一覧に収まる【確認】。
- G06c は `ledger_admin.py`・`admin_client.py` を変えていない。`HOLD_NEXT_MONTH` の本文の形が変わった（`call_id`）が、G07 の管理の通信（`ledger_admin.py`）は記録の種類の名（`ENTRY_KINDS`、止めの間に許す `STOPPED_ALLOWED`）で振り分け、`HOLD_NEXT_MONTH` の本文の欄は読まないので、影響はない【確認：コードを読んだ。G07 の試験が通る】。

## 10. 取り込む時に要る変更

- `HOLD_NEXT_MONTH` の本文に `call_id` が要り、冪等の鍵が変わる（`hold:<hold_id>` → `hold:<alloc_id>:<month>:<call_id>`）。⑤ の帳はまだ本番の記録を持たないので、移す記録は無い【確認：`dev/pre-3a` の外に Spend Ledger の記録は無い】。呼び出しの側は `hold_next_month(..., call_id=...)` を呼び、成功を確かめてから送る。
- `SendGate` は要る引数 `instances`（`PepInstanceRegistry`）を取る。統合で、プロセスを越えて残る登録簿を作る。
- `TransportFailedError(nothing_sent=True)` を言えるのは、本物の transport の adapter が「この呼び出しのバイトは 1 つも出ていない」と分かる時だけ。分からなければ既定（False）のままにする。
- `Destination`：`allow_ambiguous_path=True` は登録で拒む。`allowed_paths` は厳しい文法。`credential_header` は 4 つの名のどれか。送り先の登録を作る時に合わせる。
- 本文は `application/json` だけ。フォームや multipart を送る送り先は、Phase 3A の後に別の決定が要る。
- import-linter の契約（`pyproject.toml`）は変えていない。egress の import の許可の一覧は試験（AST）で確かめる。
- `docs/STATUS.md` と `OWNER_DECISIONS.md` は変えていない。
