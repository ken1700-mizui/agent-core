# G06e：Q12 と Q10 の残りの直し、G06d（その 4）への決定

> 文書の状態：**DRAFT**（2026-12-08 UTC。2〜4 章は実装の前に書き、1・5〜9 章は実装と試験の後に書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。
> 元：設計担当の指示「G06e：②の Q12・Q10 の残りの直しと、G06d の報告への決定（G09 の前に）」。②の点検は `agent-core-evidence` `claude/q12-evidence` の `reviews/q12/Q12_REPORT.md`（木 `1197626`）。
> 始めの木：`dev/pre-3a` `f710b57`（G06d その 4 の文書の commit）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- **直し 1（中）**：P1（`SpendLedger`）は、確かめ終えた状態（印：`head_seq`・`head_hash` と fold の結果）を持ち、次の読みは印の記録から始めて、つながることを確かめ、続きだけを `fold_more` で確かめる。印は、P1 の鍵で MAC を付けた残す所（`SpendCheckpointStore`、file の置き場所は 0600・0700 の `SpendCheckpointFile`）に書き、起動し直しはそこから続ける。書き換えた残す所は拒む。窓の途中で読みが切れても、確かめた分で印を進めて残すので、記録が何件でも、時間をかければ読み終わる。10,000 件で、続き 1 件の fold は 16〜24 ms（初めからの 30 秒の 1,285〜2,004 分の 1）。
- **直し 2**：client は記録を持たない。壊れたページを一度受けても、次の正しい答えで通る。
- **直し 3**：`%E2%80%8E` などの符号化された書式の文字は `FORMAT_CHAR_NOT_ALLOWED`。
- **直し 4**：押さえの和 ＋ その割り当ての請求済み（確定＋未確定）≤ `amount_max`。
- **直し 5**：`settle_unsent_hold` で、送っていないことが台帳から確かな押さえを `kept=0` で外す。
- **直し 6**：変異の runner から `-x` を外し、UID ごとの 0700 の folder で走らせた。
- 結果：変異は W01〜W26 で 25 KILLED、W10 は試験の場面を足して KILLED。前の G の 280 件は判定が G06d と名ごとに同じ（違いはすべてわけが分かっている）。両 UID とも回帰は 3746 passed。
- 判断を仰ぐ点は 8 章（未確定も押さえの和に数える、MAC の合わない残す所を拒む、印が動くたびに全部を書く、印より短い台帳を `MARK_MISSING` で止める、残す所の大きさの上限）。

## 2. Q12 の場面を `f710b57` で走らせ直した結果（済み・未）

- 走らせ方：`f710b57` の離した checkout に Q12 の probe（`scripts/test_q12_g07.py`・`scripts/test_q10_g05.py`）を 1 つずつ写し、UID 1000 の後に UID 0 で走らせた。S10（`scripts/q12_scen.py`）は file の外の空の folder から走らせた。植える確かめ（`plant_q12.sh` と同じ 3 通り）は写しの木で本物の `lint-imports` を走らせた。basetemp は UID ごとに自分の深い folder（`/tmp/g06e-work/u1000/probe/…`・`/tmp/g06e-work/root/probe/…`、どちらも 0700）。pytest は sigdfl を通し、SigIgn を記録した。
- 出力：証拠の `q12rerun/`（`test_q12_g07_u{1000,0}.{txt,pytest}`、`test_q10_g05_u{1000,0}.{txt,pytest}`、`q12_scen_u{1000,0}.txt`、`plant.txt`、`rcs.txt`）。4 つの pytest は両 UID とも rc=0（probe は「どうなるか」を書き出すもので、落ちる assert は持たない）。両 UID の出力は、道の名のほかは同じ。SigIgn は両方 `0000000001001000`。`/tmp` は走る前も後も 1777【確認】。

| Q12 の項 | `f710b57` で見たこと【確認】 | 判定 |
|---|---|---|
| 2.1 大きな台帳（15,361 件以上） | 同じ client は 1 時間後に通る（G06d その 3）。新しい client（P1 の起動し直し）は 20,001 件で `UNAVAILABLE`。冷えた起動の 15,361 件・20,000 件は最初の 1 時間で通らない。起動し直すと読んだ分を失う | **半分済み**。起動し直しは未 → 直し 1 |
| 2.2 確かめる前の記録を持つ | 1 ページを書き換えて返した後、正しい答えに戻しても `SIGNATURE` のまま（読み直し、ALLOCATE、1 時間後のどれも） | **未** → 直し 2 |
| 2.3 符号化された書式の文字 | Q12 の probe には場面が無い。`f710b57` の `_check_format_chars` は、戻す前の文字だけを見る（`has_format_chars`）ので、`%E2%80%8E` は運ぶ文に残る【確認：読んだ】。生の U+200E は `CANARY` で拒む | **未** → 直し 3 |
| Q10 の低 1（書式の文字・二重の符号化） | `MISSED` の 7 行は、`DOUBLE_ENCODING` で拒むもの 5 行と、文書に書いた 2 行（Cyrillic の似た字、2 つの JSON の文字列に分けたもの） | 済み |
| Q10 の低 2（深い JSON） | `BODY_TOO_DEEP` で拒む | 済み |
| `APPENDED head_seq=77` で何も書かない backend | ALLOCATE は通り、記録は本当に書かれている（`['ENVELOPE_OPEN', 'ALLOCATE']`）。状態も読める | 済み |
| `file_broker` に植える | 何も植えない 13 kept。`agent_loop`・`adapters.file_broker` に植えると 12 kept・1 broken | 済み |
| 指摘 1（読みの回数） | 温まった ALLOCATE は読み 2・書き 1。CHARGE は読み 3・書き 1、止めを生む CHARGE は読み 6・書き 2（Q12 の数と少し違うのは、数えた所の違い【推測】） | 指摘だけ（9 章） |
| 指摘 2（巻き戻し） | 1 件短くすると `head_seq=2`、次の ALLOCATE は `NOT_CONFIRMED` | 指摘だけ（G06e では、印より短い台帳を `MARK_MISSING` で拒む。3.1） |
| 指摘 3（S10） | `a1 charged 500 of 500, then hold 500 into 2027-01: OK` | **未** → 直し 4 |
| 指摘 5（runner） | `mutate.py` は `-x` を付け、basetemp は 1777 の共用の folder の下 | **未** → 直し 6 |

## 3. 直し（設計）

### 3.1 直し 1（中）：P1 の確かめ済みの印と状態を残し、続きだけを読んで fold する

**今（`f710b57`）【確認：読んだ】**

- `SpendLedger.state()` は、毎回 `store.read(1)` で台帳を初めから受け取り、`fold` で初めから確かめ直す。
- 台帳の admin の通信では、`LedgerAdminStore` が読んだ記録を object の中（`_kept`）に持ち、P3 には続きだけを頼む。持つのは確かめる前で、process の中だけ。
- `fold` は、`ENVELOPE_OPEN`・`ALLOCATE` の確かめのたびに、すべての割り当てと封筒を見る。1 回の `fold` は記録の数の 2 乗で遅くなる（G06d その 3 の 8.2：10,000 件の `ALLOCATE` で 35.9 秒）。

**直した後の形**

1. 台帳の印（`SpendLedger` が持つ）
   - `SpendLedger` は、確かめ終えた状態（`SpendLedgerState`。`head_seq` と `head_hash` を含む）を object の中に持つ。
   - 次の `state()` は、印の `head_seq` から読む（印の記録を 1 件重ねて受け取る）。
   - 受け取った最初の記録が、印の記録と同じであることを確かめる。違えば拒む（閉じた側）。理由は `fold` と同じ順で名付ける：`SEQ`（seq が違う）、`PREV_HASH`、`SIGNATURE`、どれでもなければ `MARK_MISMATCH`（P1 の署名のある別の記録。分かれた台帳）。印の記録が無い（台帳が印より短い）なら `MARK_MISSING`。どれも `SpendIntegrityError`。
   - 続きの記録だけを、持っている状態の写しの上で `fold` と同じ確かめにかける（新しい関数 `fold_more`）。通れば、その写しを新しい印にする。通らなければ、持っている状態は変わらない（直し 2）。
   - 返す状態は、呼び手にとって変わらない（写しの上で進めるため、前に返した状態は動かない）。
2. 残す所（`SpendCheckpointStore`）
   - 新しい Protocol（`agent_core.spend.checkpoint`）：`load() -> bytes | None`（無ければ `None`）、`save(data: bytes) -> None`。
   - `SpendLedger(..., checkpoint=...)` で渡す。渡さなければ、印は process の中だけ。
   - 中身は、確かめ終えた状態の全部（記録、割り当て、封筒、押さえ、月の止め、`head_seq`・`head_hash`、台帳の id、P1 の鍵の id）を決まった形の JSON にし、P1 の鍵で MAC を付けたもの。MAC の領域は `agent-core/v1/spend-ledger/checkpoint`（記録や `MONTH_RESUME` の署名と取り違えない）。
   - 書くのは、印が進んだ時。読みが途中で失敗した時も、それまでに受け取って確かめた分で進んだ印を書く（下の 4）。
3. 起動し直した時
   - 持っている状態が無ければ、`load()` で読む。
   - 無い（`None`）、または形が壊れている（JSON でない、欄が違う、MAC の形が違う）なら、初めから読む。壊れていたことは `SpendLedger.checkpoint_problem` に残す（`BROKEN`）。
   - 形は正しく MAC が合わない（書き換えた、または別の鍵）なら拒む：`SpendIntegrityError("CHECKPOINT_SIGNATURE")`。初めから読み直すことはしない（閉じた側）。直すのはオーナー（file を消せば初めから読む）。
   - MAC が合うが中身が合わない（記録の seq・鎖・署名・鍵の一致、`head_seq`・`head_hash` と最後の記録）なら `CHECKPOINT_INVALID`。台帳の id が違えば `CHECKPOINT_LEDGER`。中の記録の確かめは 1 件ずつで、2 乗にはならない。割り当てなどの状態は、MAC を信じて確かめ直さない。
   - その後は 1 と同じく、印の記録から読み、つながることを確かめ、続きだけを `fold` する。
   - `load()`・`save()` の失敗（読めない、書けない）は `SpendStoreError("CHECKPOINT_UNAVAILABLE")`。Run は始まらない（閉じた側）。
4. 窓をまたぐ読み（直し 1 の 2 つ目）
   - `StoreReadError` に `partial`（失敗の前に受け取った、続いた記録。確かめる前）を足す。既定は空。
   - `LedgerAdminStore.read(from_seq)` は、ページの途中で失敗したら、それまでに受け取った続いた記録を `partial` に入れて `StoreReadError` を投げる。client は記録を持たない（直し 2）。
   - `SpendLedger.state()` は `partial` を受け取ったら、それを 1 と同じ確かめにかけ、通った分で印を進め、残す所に書いてから、`SpendStoreError("UNAVAILABLE")` を返す。次の窓は、その印から続ける。だから、記録が何件でも、時間をかければ読み終わる（窓 1 つで 60 ページ、15,360 件ずつ進む）。
   - `partial` が確かめに通らなければ `SpendIntegrityError`（印は進まない）。
5. 置き場所の file（`agent_core.adapters.spend_checkpoint_file`、新しい module）
   - `SpendCheckpointFile(path)`。`spend` からは import しない（`spend` は file を扱えない契約のため、形だけの Protocol で渡す）。`spend` も import しない。
   - 書き：親の folder が今の UID のもので、ほかの誰も書けも読めもしない（mode の `0o077` が 0）ことを確かめる。一時 file を `O_CREAT|O_EXCL|O_NOFOLLOW`・0600 で作り、書いて fsync し、rename し、folder を fsync する。
   - 読み：`O_NOFOLLOW` で開き、普通の file で、今の UID のもので、mode の `0o077` が 0 であることを確かめる。違えば `CheckpointFileError`（閉じた側）。無ければ `None`。大きさの上限（`MAX_CHECKPOINT_BYTES`、256 MiB、PROVISIONAL）を超えれば `CheckpointFileError`。
   - 置き場所の folder（P1 だけの 0700）を作るのは、取り込みの時の配備の仕事。
6. 契約：import の契約（`pyproject.toml`）は変えない。新しい module は今の契約の内に入る（`spend` は `adapters` を import しない、`adapters` の新しい module は `spend` を import しない）。外の契約（P3 の通信の形）も変えない（`from_seq` は前からある）。

**1 回の `fold` の時間**

- 10,000 件の台帳で、初めからの `fold` と、続き 1 件だけの `fold_more` の時間を測って、5 章に書く。測り方は 5 章。

### 3.2 直し 2（低）：確かめる前の記録を持たない

- `LedgerAdminStore` は記録を持たない（`_kept` を消す）。持つのは `SpendLedger` の確かめ終えた状態だけ（3.1）。
- 壊れたページを受けた `state()` は `SpendIntegrityError`。持っている状態は変わらないので、次に正しい答えが来れば、印から読み直して通る。

### 3.3 直し 3（低）：符号化された書式の文字を運ばない

- `check_request` の書式の文字の確かめ（`_check_format_chars`）で、運ぶ文（path、query、header の値、JSON の文字列）のそれぞれを、検査と同じ順に 1 回ずつ戻した形（`%XX` → `\uXXXX` → HTML の文字参照 → `\uXXXX`）でも見る。どれかの形に書式の文字があれば `FORMAT_CHAR_NOT_ALLOWED` で拒む。
- `canonicalize` は、符号化されたものを戻して消すことはしない（運ぶ文を書き換えない）。拒むだけ。
- 照らす文と運ぶ文が同じになる：検査は戻した形から書式の文字を除いて照らすが、戻した形に書式の文字が無ければ、除くものも無い。

### 3.4 直し 4（Q12 の指摘 3）：押さえの和に、請求済みの額を足す

- `_check_hold`：その割り当ての押さえの和（精算の後は `kept`）＋ その割り当ての `actual_confirmed + pending_unknown` ＋ 新しい押さえ ≤ `amount_max`。超えれば `HOLDS_ABOVE_ALLOCATION`。
- 「請求済みの額」は、確定（`actual_confirmed`）と未確定（`pending_unknown`）の和とする。未確定も請求されうるので、閉じた側【判断を仰ぐ点】。
- 使い切った割り当て（`actual + pending = amount_max`）には、次の月の押さえは 1 も通らない。

### 3.5 直し 5（その 4 の判断 1）：送らなかった呼び出しの押さえを照合で外す

- 新しい `SpendLedger.settle_unsent_hold(*, hold_id, settle_id)`：`HOLD_SETTLE`（`kept=0`）を書く。
- 書けるのは、台帳から「送っていない」ことが確かな押さえだけ：押さえを書いた時に、その月が止まっていて（書かれた止めでも借りでも。押さえ自身が止めを生んだ時も）、その後にその月の `MONTH_RESUME` が無いもの。そうでなければ `SpendRefusedError("HOLD_MAY_HAVE_BEEN_SENT")`。
  - わけ：その間は `hold_next_month` がどの呼び直しにも `SpendHoldNotSendableError` を返すので、送りの門は送っていない（G06d その 4）。`MONTH_RESUME` の後は、呼び直しが記録を返し、送られうる。
  - この確かめは、書く前の状態（条件付きの追記の元の状態）の上で行う。頭が動いて読み直す時も、もう一度行う。
- 状態の押さえの見え方（`HoldView`）に `unsent`（上の条件を満たすか）を足す。
- 外すのは照合（統合）の仕事。台帳はその書き方を用意する。月の上限が戻るので、オーナーの `MONTH_RESUME` が通りやすくなる。

### 3.6 直し 6（Q12 の指摘 5）：変異の runner

- `mutate.py` から `-x` を外す（名指しの試験を全部走らせ、落ちた試験をすべて記録する）。
- 作業の写しと basetemp は、UID ごとに自分だけの深い folder：UID 1000 は `/tmp/g06e-work/u1000/mut`（UID 1000 のもの、0700）、UID 0 は `/tmp/g06e-work/root/mut`（root のもの、0700）。共用の 1777 の folder は使わない。runner は、その folder が今の UID のもので 0700 であることを確かめてから始める。

### 3.7 変えないもの

- 記録の形、署名と鎖、P3 の通信の形、import の契約。
- `fold`（初めからの確かめ）の振る舞い。`fold_more` は同じ確かめを続きに当てる。
- G06d の決定（9 章の 1・2・4〜7、ZWJ・ZWNJ も消す、停止中の `CHARGE`・`MONTH_STOP` は通す）。

### 3.8 前の試験への影響（予想）

- G06d（その 3）で「client が読んだ記録を持つ」ことを確かめた試験（`test_g06d_q10_fixes.py` の 2.1 の 5 件、`test_g06d_q09_fixes.py` の 8 の 3 件）は、client が持たなくなるので、`SpendLedger` の印で同じことを確かめる形に変える【推測：数は実装の後に確かめる】。
- G02 の、印の記録（最後の記録）を書き換える試験 4 件は、理由（`SIGNATURE`・`PREV_HASH`・`SEQ`）が同じになるように 3.1 の 1 の順を決めたので、変えずに通る見込み【推測】。
- 押さえの和の試験で、請求済みの割り当てに押さえを書くものは、`HOLDS_ABOVE_ALLOCATION` になりうる【推測】。

## 4. 試験と変異

### 4.1 新しい試験（`tests/unit/test_g06e_q12_fixes.py`）

- 直し 1：
  - 温まった台帳は印から読む（読みの `from_seq` が印の `head_seq`）。
  - 印の記録を書き換えると拒む（理由ごと）。台帳が印より短いと `MARK_MISSING`。P1 の署名のある別の記録は `MARK_MISMATCH`。
  - 起動し直し（新しい `SpendLedger` と新しい client、同じ残す所）は、印から読み、続きだけを `fold` する。
  - 残す所を書き換える（MAC が合わない）と `CHECKPOINT_SIGNATURE`。別の台帳の id は `CHECKPOINT_LEDGER`。P1 の鍵で署名した、中身の合わないものは `CHECKPOINT_INVALID`。形の壊れたもの・無いものは初めから読む。
  - 前に返した状態は、後の読みで動かない。
  - Q12 の場面：15,361 件を超える台帳（20,000 件と 40,000 件）で、P1 を起動し直しても、ALLOCATE がいつか通る。起動し直しを窓の途中に挟んでも通る。
  - `load`・`save` の失敗は `CHECKPOINT_UNAVAILABLE`。
  - file の置き場所：0600 で書き、ほかの UID の読み書きできる file・folder、symlink を拒む。無ければ `None`。
- 直し 2：壊れたページを一度受けても、次の正しい答えで通る（Q12 の `test_q12_a_bad_page_is_kept` の場面）。途中で失敗した読みの確かめに通らない `partial` は印を進めない。
- 直し 3：`%E2%80%8E` などの符号化された書式の文字（`%`、`\u`、HTML の 10 進・16 進、名前の参照）を、query・header・JSON の文字列・path で拒む。1 段の普通の符号化（`%41`）は通す。
- 直し 4：使い切った割り当てに押さえが通らない。請求と押さえの和が `amount_max` ちょうどなら通り、1 超えると拒む。未確定も数える。
- 直し 5：止まった月の押さえは `settle_unsent_hold` で外れ、月の使用額が戻り、`MONTH_RESUME` が通る。止まっていない月の押さえ、`MONTH_RESUME` の後の押さえは拒む。同じ呼び直しは同じ記録を返す。

### 4.2 変異（実装の前に決めた）

| 名 | 変える所 | 殺すはずの試験 |
|---|---|---|
| W01 | `state()` が持っている状態を使わず、毎回初めから読む | 温まった台帳の `from_seq` の試験 |
| W02 | 印の記録の確かめを飛ばす（印の次から読む） | 分かれた台帳・書き換えの試験 |
| W03 | 印の記録の比べで、seq だけを見る | `MARK_MISMATCH` の試験 |
| W04 | 残す所の MAC を確かめない | `CHECKPOINT_SIGNATURE` の試験 |
| W05 | 残す所の台帳の id を比べない | `CHECKPOINT_LEDGER` の試験 |
| W06 | 形の壊れた残す所で、初めから読まずに拒む | 壊れた残す所の試験 |
| W07 | `partial` を捨てる（印を進めない） | Q12 の場面（大きな台帳） |
| W08 | 続きを、持っている状態の上で直に進める（写さない） | 前に返した状態が動かない試験 |
| W09 | 印が進んでも残す所に書かない | 起動し直しの試験 |
| W10 | 残す所の中の記録の鎖を確かめない | `CHECKPOINT_INVALID` の試験 |
| W11 | file の mode を確かめない | 0640 の file を拒む試験 |
| W12 | file を `O_NOFOLLOW` なしで開く | symlink を拒む試験 |
| W13 | folder の mode を確かめない | 0755 の folder を拒む試験 |
| W14 | 印の記録が無くても通す | `MARK_MISSING` の試験 |
| W15 | client が途中の失敗で、受け取った分を完全な読みとして返す | 途中の失敗が `UNAVAILABLE` の試験 |
| W16 | 書式の文字の確かめで `%` を戻さない | `%E2%80%8E` の試験 |
| W17 | HTML の文字参照を戻さない | `&#x200E;` の試験 |
| W18 | `\u` を戻さない | `\u200e` の試験（query） |
| W19 | 押さえの和に `actual` を足さない | 使い切った割り当ての試験 |
| W20 | 押さえの和に `pending` を足さない | 未確定の試験 |
| W21 | `>` を `>=` に（ちょうどを拒む） | ちょうどの試験 |
| W22 | `settle_unsent_hold` の確かめを飛ばす | 止まっていない月の試験 |
| W23 | `MONTH_RESUME` で `unsent` を外さない | resume の後の試験 |
| W24 | `unsent` を止めを生む前に決める | 押さえ自身が月を止める試験 |
| W25 | `settle_unsent_hold` の確かめを、読み直しの時にしない（初めの 1 回だけ） | 頭が動いた時の試験 |
| W26 | 印の次から読む（印の記録を重ねて受け取らない）。実装の時に足した | 印の記録の確かめの試験 |

- W10 は、実装で記録の鎖（seq・`prev_hash`）と署名の確かめを別の行にしたので、署名の確かめの行を消すものにした（名：「the checkpoint's records' signatures are not checked」）。

- 合わせて、前の G の `spend` と `agent_core_egress` の変異（G06d その 4 の 200 件と、G06d その 3 の `request.py` の分）を走らせ直す。

## 5. 結果

### 5.1 commit と試験

- `dev/pre-3a`：`f710b57` の上に、`414f631` fix(spend,egress)、`ab9cc9c` test(g06e)、`88b15d8` test(g06e)（W10 のための場面を 1 つ足した。5.3）、`a249ed7` docs(g06e)（結果の前の DRAFT）、結果を足した docs の commit。
- 署名の直し：`414f631`・`ab9cc9c` は、はじめ `git commit-tree` で作り直した（commit の文に書式の文字が入ったのを消すため）ので署名が無かった（`94996ce`・`d5a3b4a`）。push の前に、4 つの commit を `--amend --reset-author` で署名し直した。tree の hash は同じ（`94996ce`→`414f631`、`d5a3b4a`→`ab9cc9c`、`0128125`→`88b15d8`、`c414d54`→`a249ed7`）【確認：`logs/resign_before.txt`・`resign_after.txt`】。変異と回帰は、署名の前の commit（同じ tree）の離した checkout で走らせた。
- 変えた src：`spend/state.py`・`spend/ledger.py`・`spend/admin_client.py`・`spend/store.py`・`agent_core_egress/request.py`、新しい `spend/checkpoint.py`・`adapters/spend_checkpoint_file.py`。
- 新しい試験 `tests/unit/test_g06e_q12_fixes.py`：98 件（`d5a3b4a` で 97 件、`0128125` で 1 件足した）。
- 前の試験で、直しの決定で期待が動いたもの（どれも決定どおりの動き。消した試験・飛ばした試験は無い）【確認】：
  - `test_g06d_hold_send.py` の 1 件：押さえの和に請求済みの額が入ったので、超える押さえを別の割り当て（alloc-2）から作る形にした。
  - `test_g06d_q09_fixes.py` の 4 件：z10 の resume の場面で植える押さえを alloc-2 に。client が記録を持たなくなったので、続きだけを読むことを `SpendLedger` の印で確かめる形に（読みの `from_seq` が `[1,2,1,3,5]` など）。途中で失敗した読みは `partial` で印を進める形に。
  - `test_g06d_q10_fixes.py` の 5 件：15,105 件・20,000 件の場面の読みの数、途中の失敗の読み（`[1,257,513,600]`）、鎖が切れた時の読み（`[1,1]`）、書いた `\u` の場面（書式の文字の `\u` は拒むようになったので、書式でない字の場面に変えた）。
- 赤の後に、私の期待の書き違い 4 つを直した（ページの数、印が自分の追記の 1 件後ろにいること（6 章の 5）、月の上限が封筒より先に効くこと、P3 が 257 件を返すと続きがあると見なすこと）。直しの後の試験の sha は、赤の時（`9bb73c60…`）と違う。

### 5.2 赤

- `d5a3b4a` の試験 file を `f710b57` の離した checkout に置いて走らせた：両 UID とも import の失敗（`ModuleNotFoundError`、新しい module が無い）で rc=2。SigIgn は両方 `0000000001001000`【確認：`red/`】。

### 5.3 変異（両 UID、`-x` なし、1 つずつ）

- 木：`d5a3b4a`（= `ab9cc9c` と同じ tree）の離した checkout。UID 1000 の後に UID 0。作業場と basetemp は UID ごとの 0700 の folder（`/tmp/g06e-work/u1000/mut`・`/tmp/g06e-work/root/mut`）。mutate.py・pytest は sigdfl を通し、SigIgn はすべて `0000000001001000`。`/tmp` は各の変異の前と後で 1777【確認：`mut/`】。

| 一覧 | UID | KILLED | SURVIVED | NOT APPLIED | ERROR |
|---|---|---|---|---|---|
| `muts_g06e.py`（W01〜W26） | 1000 | 25 | 1（W10） | 0 | 0 |
| 同 | 0 | 25 | 1（W10） | 0 | 0 |
| `muts_prev_g06e.py`（前の G の 280 件） | 1000 | 251 | 2（Z1・Z8） | 27 | 0 |
| 同 | 0 | 251 | 2（Z1・Z8） | 27 | 0 |

- 両 UID の判定は、名ごとにすべて同じ【確認：`mut_applicability/compare_uid0_vs_uid1000.txt`】。
- **W10 が生き残った**（残す所の中の記録の署名を確かめない）。わけ：試験は 2 件目の記録の署名を書き換えていたが、署名は次の記録の `prev_hash` が覆う hash に入るので、鎖の確かめが先に見つけていた。最後の記録の署名を書き換え、`head_hash` を作り直す場面（`last_signature`）を足した（`0128125` = `88b15d8`）。その木（`/tmp/g06e-work/tree2`）で W10 だけを走らせ直し、両 UID とも KILLED（足した場面 1 件だけが落ちる）【確認：`mut_rerun/`】。
- 前の G の 280 件を G06d の最後の判定と名ごとに比べた（UID 1000）：同じ 270、変わった 7、G06d に無い 3【確認：`mut_applicability/compare_uid1000_vs_g06d.txt`】。
  - 変わった 7：V13・V14・V26a・M16・U01・U02 は G06e で当てはまらなくなった（6 章の 9）。V27（P1 が途中で失敗した読みの記録を持つ）は、G06d で SURVIVED、今は KILLED（G06e は持たないことを試験で確かめるため）。
  - G06d に無い 3：V13a・V14a・M16a。3 つとも KILLED。
  - NOT APPLIED の 27 は、21 が G06e の前（`f710b57`）から当てはまらないもの、6 が上の G06e で当てはまらなくなったもの【確認：`mut_applicability/prev_applicability.txt`】。
  - Z1・Z8 は G06d でも SURVIVED（G06d の文書の判断どおり）。
- 走りの途中で、この session の worker が起動し直し、UID 0 の前の G の一覧が 84 件目で切れた（77 KILLED・7 NOT APPLIED まで）。切れた出力は `mut/muts_prev_g06e_uid0_interrupted.txt` に残し、同じ木で初めから走らせ直した（上の表の数は走らせ直したもの）。

### 5.4 1 回の `fold` の時間（10,000 件）

- 測り方：同じ process で、10,000 件の台帳を初めから `fold` する時間と、その状態に 1 件足して `fold_more` で続ける時間を測った。台帳は ALLOCATE だけのもの（封筒 1 つ）と ENVELOPE_OPEN だけのものの 2 つ。Python 3.12.3、4 CPU、UID 0、1 回ずつ【確認：`measure/measure_10000.txt`】。

| 台帳 | 初めからの `fold` | 続き 1 件の `fold_more` | 温まった `state()`（1 件増えた） | 残す所の大きさ・作る・読んで確かめる |
|---|---|---|---|---|
| ALLOCATE × 10,000 | 30.28 秒 | 23.6 ms（1,285 分の 1） | 23.9 ms | 5.7 MB・138 ms・395 ms |
| ENVELOPE_OPEN × 10,000 | 31.49 秒 | 15.7 ms（2,004 分の 1） | 16.1 ms | 4.9 MB・92 ms・385 ms |

- 起動し直しの時は、残す所を読んで確かめる（約 0.4 秒）ことと続きの `fold_more` で済み、初めからの 30 秒はかからない。

### 5.5 回帰

- 木：`d5a3b4a`（= `ab9cc9c` と同じ tree）。既定の 68 file と G の 14 file（G06e を含む）。既定の印の除外（privileged・sandbox・simulation・e5・e6）。
- UID 1000：**3746 passed**、rc=0（223.9 秒）。UID 0：**3746 passed**、rc=0（206.2 秒）。SigIgn は両方 `0000000001001000`。basetemp は `/tmp/g06e-work/u1000/g06e`・`/tmp/g06e-work/root/g06e`。`/tmp` は前も後も 1777【確認：`reglogs/`】。
- G06d その 4 の 3649 件に、G06e の 97 件を足した数。足した 1 件（`0128125`）は 5.7 で走らせた。

### 5.6 静的な検査・守るもの・A との試しの merge

- `d5a3b4a` で：ruff check は通った。ruff format は 446 files。mypy は 446 source files で誤りなし。lint-imports は 13 kept・0 broken。守るクラスは 11 SAME。判定の file と C6-A の試作の差分は無し。`tests/support` の差分は無し【確認：`logs/static_d5a3b4a.txt`】。
- A（`impl/phase-2-evaluation` `14ea044`）との `git merge-tree`：rc=0、衝突なし【確認：`logs/merge_tree_A.txt`】。
- push の時：1 回目の push（`f710b57..a249ed7`）の前に、A は `14ea044` のままで、`a249ed7` との merge-tree は rc=0。2 回目の push（`a249ed7..4b9e101`）の間に A は `bdc329b`、B は `130521b` に進んだ。`4b9e101` と `bdc329b` の merge-tree は rc=0、衝突なし。G06e が変えた file と、A が merge-base から変えた file の重なりは 0【確認：`logs/merge_tree_A_a249ed7.txt`・`merge_tree_A_bdc329b.txt`・`overlap_A_bdc329b.txt`】。
- push の前後の先頭は `logs/push{1,2}_{before,after}.txt`。A・B・main に push していない。CI の run は 0【確認：`logs/ci_push1.txt`】。

### 5.7 直した後の木での確かめ

- 試験の file（98 件）を、最後の木（`0128125` = `88b15d8` と同じ tree）で両 UID に走らせた：両方 98 passed、rc=0。SigIgn は `0000000001001000`。`/tmp` は前も後も 1777【確認：`final_testfile/`】。
- Q12 の probe（`test_q12_g07.py`）と S10 を、同じ木で両 UID に走らせた。両 UID の出力は同じ【確認：`q12after/`】。2 章の `f710b57` の出力と比べて：
  - 2.2：1 ページを書き換えた後、正しい答えに戻すと、`state()`・ALLOCATE・1 時間後・新しい client のどれも通る（前は `SIGNATURE` のまま）。**閉じた**。
  - S10（直し 4）：`a1 charged 500 of 500, then hold 500 into 2027-01: REFUSED ... HOLDS_ABOVE_ALLOCATION`、2027-01 の total は 0（前は OK で 500）。**閉じた**。
  - 巻き戻しの場面（`test_q12_rollback_seen_by_kept_records`）は、印より短くなった台帳で `state()` が `SpendIntegrityError: MARK_MISSING at seq 2` を投げ、probe が受け止めないので 1 failed（rc=1）。6 章の 6 の決めたとおりの動き。
  - 2.1 の「P1 の起動し直し」の場面は、probe が残す所を渡さないので、前と同じく最初の 1 時間は `UNAVAILABLE`（7 章の 7）。同じ ledger の 1 時間後は通る。残す所を渡した起動し直しで通ることは、試験 `test_q12_a_restarted_p1_gets_through_a_ledger_above_15361_records`・`test_q12_three_windows_and_restarts_in_between_still_load` で確かめた。
  - そのほかの行（読みと書きの数、冷えた起動、`APPENDED head_seq=77`）は `f710b57` と同じ。

## 6. 実装の時に決めたこと

1. **請求済みの額は `actual_confirmed + pending_unknown`**（3.4）。未確定も請求されうるので数える（閉じた側）。8 章の 1。
2. **残す所の壊れ方で分ける**：形が壊れたもの（JSON でない、欄が違う、版が違う、MAC の形が違う）は初めから読み、`checkpoint_problem="BROKEN"` に残す。形は正しく MAC が合わないものは拒む（`CHECKPOINT_SIGNATURE`）。わけ：MAC の合わないものは、書き換えか別の鍵で、気づかずに初めから読むと、書き換えた者の思いどおりに P1 を何時間も止められる形が見えなくなる【推測】。形の壊れたものは、書きの途中の事故でも起こる（rename で書くので起こりにくいが、0 にはできない）。8 章の 2。
3. **MAC の合う残す所でも、中の記録は 1 件ずつ確かめる**（seq、`prev_hash`、P1 の署名と鍵、`idempotency_key`、重なり）。割り当て・封筒・押さえ・月の止めの値は MAC を信じるが、その id の組が記録の種類（`ALLOCATE`・`ENVELOPE_OPEN`・`HOLD_NEXT_MONTH`）と同じであることだけは見る（`CHECKPOINT_PARTS`。1 次の手間）。
4. **残す所は、印が動くたびに全部を書く**（`head_seq` が前に書いたものと違う時）。差分で書く形は、形と確かめが増えるのでしなかった。大きさは 7 章の 1。8 章の 3。
5. **印は、自分の追記の 1 件後ろにいる**：`SpendLedger` が書いた記録は、次の `state()` で印の続きとして読み、確かめて取り込む（書いた時に状態へ足すことはしない。書いた記録も P3 から読み直して確かめるため）。だから起動し直しの直後の読みは、印の記録とその後の数件になる。試験の期待（読みの `from_seq`）はこれに合わせた（5.1）。
6. **印より短い台帳は拒む**（`MARK_MISSING`、`SpendIntegrityError`）。前は、client が持っていた記録で `head_seq` を答え、次の ALLOCATE が `NOT_CONFIRMED` になった（Q12 の指摘 2）。今は印より短くなれば `state()` が止まる。印より後ろの巻き戻しは、今も見つけない（7 章の 4）。8 章の 4。
7. **client は何も持たない**。ページの途中で失敗したら、それまでに受け取った続いた記録を `StoreReadError.partial` に入れて投げる。台帳はそれを確かめてから印を進め、残す所に書き、`UNAVAILABLE` を返す（3.1 の 4）。
8. **変異 W26 を足した**（印の次から読む）。W02（印の記録の確かめを飛ばす）とは別の書き方の間違いなので。
9. **前の G の変異の一覧**：G06e で当てはまらなくなったもの 6 件のうち、3 件（V13・V14・M16）は新しい形に合わせた写し（V13a・V14a・M16a）を足し、3 件（V26a・U01・U02。client が記録を持つことの変異）は W01・W07・W15 が同じ所を見るので足さない。一覧（`muts_prev_g06e.py`）は、ほかの file を読まない 1 つの file にした（Q12 の指摘 6）。
10. **W10 が生き残ったので、試験の場面を 1 つ足した**（5.3）。

## 7. わかったこと・残ること

1. **残す所の大きさは記録の数に比例する**【確認：10,000 件で 4.9〜5.7 MB】。印が動くたびに全部を書くので、ALLOCATE 1 回ごとに数 MB を書く。上限 `MAX_CHECKPOINT_BYTES`（256 MiB、PROVISIONAL）は、比例で 45 万件ほど【推測】。超えると `CheckpointFileError` で Run は始まらない（閉じた側）。そこまで台帳が育つ前に、差分の形か、月をまたいだ締めの形が要る【提案】。
2. **続き 1 件の `fold_more` も 16〜24 ms かかる**【確認：10,000 件】。状態の写し（1 次）と、`ALLOCATE`・`ENVELOPE_OPEN` の確かめがすべての割り当て・封筒を見ること（1 次）のため。2 乗は無くなった（初めからの `fold` の 30 秒に対して 1,285〜2,004 分の 1）が、1 次は残る。
3. **残す所が書き換えられた・1 bit 壊れた時**：MAC が合わなければ拒み、Run は始まらない。オーナーが file を消せば、初めから読み、窓をまたいで（1 時間に 15,360 件ずつ）読み終わる。
4. **巻き戻し**：印より短い台帳は拒むようになった。印より後ろ（P1 がまだ読んでいない所）の巻き戻しは、今も見つけない（Q12 の指摘 2、G06d の 8 章の 5 のまま）。
5. **`settle_unsent_hold` で外せるのは、台帳から送っていないことが確かなものだけ**。`MONTH_RESUME` の後の押さえや、月が止まる前に書いた押さえは、送ったかどうかが台帳から分からないので外せない（`HOLD_MAY_HAVE_BEEN_SENT`）。送りの門の記録（attempt）と照らして外す形は、統合の時の仕事。
6. **符号化の戻しは 1 段ずつ、検査と同じ順**。二重の符号化は、前からの `DOUBLE_ENCODING` が拒む（2 章の表）。
7. **Q12 の probe の「P1 の起動し直し」の場面は、残す所を渡さない**（`checkpoint` は G06e の新しい引数）。だから直した後の木でも、その場面は最初の 1 時間に通らない（5.7）。残す所を渡した起動し直しは、新しい試験（`test_q12_*`）で確かめた。取り込みで残す所を配線しないと、本番の起動し直しは G06d と同じく読み直しになる（9 章の 1）。

## 8. 判断を仰ぐ点

1. **押さえの和に、未確定（`pending_unknown`）も足した**（6 章の 1）。確定だけにすれば、請求の答えが来ない間に押さえが通りやすくなる。今は閉じた側。
2. **MAC の合わない残す所は拒み、初めから読み直さない**（6 章の 2）。その間 Run は始まらず、オーナーが file を消すまで止まる。初めから読む形（ただし記録に残す）にすることもできる（台帳の記録はどちらでも全部確かめ直すので、通る状態は同じ）。
3. **印が動くたびに残す所の全部を書く**（6 章の 4、7 章の 1）。台帳が大きくなると 1 回の書きが重くなる。差分の形・間隔をあけた書きは、Phase 3A の後でよいか。
4. **印より短い台帳を `SpendIntegrityError("MARK_MISSING")` で拒む**（6 章の 6）。前の `NOT_CONFIRMED`（`SpendStoreError`）より強い止め方になる。
5. **`MAX_CHECKPOINT_BYTES` は 256 MiB（PROVISIONAL）**。

## 9. 取り込みの時にすること

1. P1 だけが読み書きできる folder（P1 の UID のもの、0700）を配備し、`SpendCheckpointFile` を `SpendLedger(checkpoint=...)` に渡す（Run の開始の配線。G06d で「取り込みの時に決める」としたものと一緒に）。
2. `SpendLedger.checkpoint_problem`（`BROKEN`）と、`CHECKPOINT_*` の止めを、監査の記録とオーナーへの知らせに出す。
3. 照合（統合）で、`HoldView.unsent` の押さえに `settle_unsent_hold` を呼ぶ。
4. Q12 の指摘だけのもの（G06e では直さない）：
   - 指摘 1：温まった CHARGE は読み 3・書き 1、止めを生む CHARGE は読み 6・書き 2（2 章の表）。読み 60 の値（PROVISIONAL）は、Run ごとの ALLOCATE と CHARGE の回数を入れて、3A の Technical Gate で決める。
   - 指摘 2：印より後ろの巻き戻し（7 章の 4）。
   - 指摘 4：写しの試験は client が作る要求を見ない（書き方の問題。X03 は G07 の通しの試験で殺される）。直すなら、client の要求を記録する fake で比べる形【提案】。
   - 指摘 6：前の G の一覧が証拠の中だけで走らない。G06e の一覧（`muts_g06e.py`・`muts_prev_g06e.py`）は、ほかの file を読まない形にし、証拠の tar に入れた。
   - 指摘 7：同じ台帳の id を 2 つの台帳に設定すると、署名は両方で効く（G06d の 8 章の 1 のまま）。配備で台帳の id を 1 つにする。
   - 指摘 8：指示の切れた後ろ（G07 の 2「停止中は ENVELOPE_CLOSE・C…」）は、設計担当が全文で確かめる。
5. A の D118 の時間の試験（その 4 の判断 4）は①が直す。⑤はしない。
