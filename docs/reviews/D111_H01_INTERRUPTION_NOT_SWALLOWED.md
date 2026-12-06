# D111：閉じる処理の中断を飲み込まない（H01）と、D110 の点検の INFO（H02〜H04）の対応

> 文書の状態：**DRAFT**（実装した agent の記録。独立の審査ではない）
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 出典：D110 の点検（③）。証拠は agent-core-evidence の `claude/c6a-d110-check` `6adcb37`（この session で `sha256sum -c` が通ることを確かめた）。所見 H01〜H05 の本文はその `FINDINGS.md`。設計担当の判断で C6-A は内部受入（仮の受入）になった（STATUS に記録）。

---

## 1. 要約

- **H01（LOW、D110 から既存）【実験】**：失敗の処理の閉じる手順（`abandon`）への中断が飲み込まれていた。凍結 a724ff3 で、点検者の表の点について両 UID・両例外（RuntimeError・KeyboardInterrupt）で再現した：079・083・103・059 では呼び出し元に自然な失敗（`SourceFault`・`BudgetExceeded`）が届き、`_dispose` の閉じる点（027）では `dispose` が普通に戻った。中断が上がったのは記録の中断（025・026）だけ。RuntimeError も同じ（方針と合わないので同じく直した）。
- **訂正（H01）【実験】**：閉じる手順が中断されたら、予約と量を記録に残し（D110 と同じ）、自然な失敗も記録し（`accounting recovery: <中断> while handling <自然な失敗>`）、**中断の instance そのもの**を上げる。自然な失敗はその `__context__` から辿れる。`dispose` も同じで、失敗の記録と状態の確定（CLEANUP_INCOMPLETE など）をしたうえで中断を上げ、普通に戻らない。会計の結果（`unclosed` が残り、次の `dispose` が記録から閉じる）は D110 と同じ。
- **同じ種類の点（D111 の命令の掃引で新たに見つけた）【実験】**：失敗の処理の中の claim の状態の問い合わせ（`_claim_status`）への中断も飲み込まれ、`dispose` が普通に戻っていた（`dispose` の失敗の型と acquire の claim の失敗の型。凍結 a724ff3 で試験 6 が赤、7 章）。同じ方針で直した：fail closed の状態（CLEANUP_INCOMPLETE、acquire では claim を自分のものとして FAILED）を確定してから中断を上げる。registry 自身の拒否（`FoundationError`、偽の所有者など）は従来どおり「不明」として記録するだけ（D99 の試験のとおり）。
- **D111-N1（LOW、既存、新たに見つけた）【実験】**：H03 を試験で固定する途中で見つけた。検証の段階（`_submit`・`_rescan`）の失敗の記録が中断されると、FAILED への遷移が飛び、RETAINED のまま残る。やり直しが受け付けられ、許容量を再び消費した（submit：SQLITE_UNITS 8 → 16、両 UID・両例外、凍結 a724ff3 と同じ）。`_submit` の約束（中断された submission は FAILED、やり直しは拒否）に反する。記録の中断の後に FAILED（verification FAILED）を確定してから中断を上げるように直した。
- **二回の中断（範囲外、規則を固定）**：処理中の例外そのものが中断（`Exception` でないもの）で、閉じる手順や問い合わせも失敗したときは、最初の中断を上げ、二つ目は記録する（中断を普通の例外に置き換えない。D99・D101 の試験の判断を全体で揃えた）。
- **H02**：D110 1 章と D108 14 章 2 の「025・026 で源の例外が失われる」を「025 で失われる（026 は 177fee2 でも記録が残っていた）」に直した。
- **H03**：記録の中断で遷移が飛び、ACQUIRING／DISPOSING のまま残り、次の `dispose` で回復する振る舞いを D110 14 章 7 に書き、試験で固定した。
- **H04**：「`_Life` を一回の代入で替える」を固定する試験を足した（`_keep_unclosed` を含む記録の書き換えで `_commit` が一回だけ、`_Life` への代入は `__init__` と `_commit` の一か所ずつ）。点検者の変異 H4（二回の代入）は検出される（9 章）。
- **D110 9 章**：誤った記述（「中断されたら中断が上がる（079/083/103/059/027）」）を直し、この文書を参照させた。
- **試験【実験】**：新しい `test_d111_c6_interruption_not_swallowed.py`（73）。凍結 a724ff3 で 36 failed／37 passed（両 UID 同一）、訂正の後 73 passed。既存の試験の変更は一つ（7 章）。C6-A の全試験は 1009 → **1082**。
- 実装した agent 自身の確認は独立の審査ではない。C6-A の内部受入（仮）は Phase 2 の最後の Codex の審査で覆りうる。Phase 2 は 9/15 のまま。

## 2. SHA

| | 出発点 | 実装 | 文書 |
|---|---|---|---|
| A `impl/phase-2-evaluation` | `a724ff30ba8dde02b9cad9533e61fc2046badb6d` | `c8be561d2a63a5425cb461e1d0f7095aa2590b80` | この文書を含むコミット |
| B `dev/weekend-e6-development` | `cdbe3deec522d40006aff12fd12fbe45ded78827` | `7992fa916d213ec67817a3a8509472a7a13d5ac6`（A の実装の `cherry-pick -x`） | A の文書の `cherry-pick -x`（STATUS の 3 行目だけ branch ごと） |

実装の patch-id（`git patch-id --stable`）は両 branch で `cbad05efa76cbc3aaed38c7451cdb123080feec4`。push の後の先頭は報告に記す。

## 3. 再現（凍結 a724ff3）【実験】

道具：`repro_h01.py`（試験の注入と同じ、`sys.monitoring` の INSTRUCTION）。各点で一回中断し、呼び出し元が受け取ったものを分類し、その後 `dispose` を呼ぶ。

| 点（点検者の表） | 中断の位置 | a724ff3（両 UID・両例外） | D111 |
|---|---|---|---|
| readfail/079 | `_accounted` の閉じる手順の commit の前 | 自然な失敗 `SourceFault` | 中断の instance |
| readfail/083 | `_acquire_claimed` の閉じる手順の前 | 自然な失敗 `SourceFault` | 中断の instance |
| asmfail/103 | 同上 | 自然な失敗 `SourceFault` | 中断の instance |
| budget/059 | 同上 | 自然な失敗 `BudgetExceeded` | 中断の instance |
| dispose!raise/025 | 掃除の失敗の記録の前 | 中断の instance | 中断の instance |
| dispose!raise/026 | 掃除の失敗の記録の後 | 中断の instance | 中断の instance |
| dispose!raise/027 | `_dispose` の閉じる手順の前 | **普通に戻る** | 中断の instance |

- 記録：両方の木で、自然な失敗は記録に残り、閉じる点では予約が `unclosed` に残り、次の `dispose` の後の違反は 0（D110 の会計の結果は保たれていた。飲み込みだけが問題）。
- 両 UID の出力は同一（`out/repro_fa724_uid*.txt`、`out/repro_fix_uid*.txt`）。点検者の `finA_*.txt` の観測（caller=natural／returned）と一致する。
- **RuntimeError の扱い【実験】**：a724ff3 では KeyboardInterrupt と同じく飲み込まれた（同じ表）。D111 では閉じる手順と状態の問い合わせへの RuntimeError も中断として扱い、上げる（指示：方針と合わなければ同じく直す）。なお `dispose` の本体（失敗の処理の外）に入った RuntimeError は、従来どおり普通の失敗（記録して CLEANUP_INCOMPLETE、`dispose` は戻る。D101・D108 の設計）。11 章の掃引で、飲み込まれる RuntimeError の点はこの本体の点だけ。

## 4. 方針と設計

1. **閉じる手順（`_spend`・`_accounted`・`_acquire_claimed`）**：`except BaseException as primary:` の中で `abandon` を `try` に入れ、中断（secondary）されたら `_keep_unclosed(handle, actual, primary, secondary)` で予約を一回の代入で残し、自然な失敗とともに記録してから、`raise` で secondary そのものを上げる。Python の暗黙の連鎖で `secondary.__context__ is primary`。
2. **`_dispose`**：閉じる手順の `try` と失敗の記録を `try/finally` にした。`finally` は両方の道（閉じた・中断された）で `cleanup: <自然な失敗>` を保護つきで記録し、状態を確定する（`_settle_failed_disposal`）。中断が保留中ならその後で上がる。記録の中断は従来どおり `while recording` を記録して上げる（H03：確定は走らない）。
3. **状態の問い合わせ（`_claim_status(what, primary)`）**：問い合わせの失敗を記録し、registry の拒否（`FoundationError`）以外は上げる。呼び出し側（`_acquire` の during claim、`_settle_failed_disposal`）は `finally` で fail closed の状態を先に確定する。
4. **二回の中断**：`primary` が中断（`Exception` でない）なら、secondary は記録だけして primary を上げる（1〜3 のすべてで同じ。`dispose` は `if not isinstance(exc, Exception): raise`）。一回の中断の型の外。
5. **D111-N1**：`_rescan`・`_submit` の記録の中断の handler で、`_verification_failed()` が（まだなら）FAILED・verification FAILED を確定してから上げる。
6. 例外を変数に持ち続けない（参照の循環を作らない）：保留中の中断は `finally` を抜けた後に interpreter が上げる。

`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`SyntheticOwner._exclusive`・`SyntheticOwner._invocation` は AST で a724ff3 と同一（`out/ast/ast_diff_vs_a724ff3.txt`）。

## 5. 実装（`foundation.py`）

- `_keep_unclosed`：引数に `primary` を足し、記録を `accounting recovery: <secondary> while handling <primary>` に。代入は一回のまま。
- `_spend`・`_accounted`・`_acquire_claimed`：handler の中で secondary を上げる（primary が普通の失敗のとき）。`# noqa: BLE001` は不要になった（再送出するので）。
- `_dispose`：失敗の処理を `try/finally` に。`_settle_failed_disposal(exc)`。
- `_claim_status(what, primary)`・`_settle_failed_disposal(exc)`・`_acquire` の during claim：問い合わせの失敗を上げ、状態は `finally` で確定。
- `_verification_failed()` を追加し、`_rescan`・`_submit` の記録の中断の handler から呼ぶ。

変更したメソッド（AST）：`_keep_unclosed`・`_claim_status`・`_acquire`・`_spend`・`_accounted`・`_acquire_claimed`・`_rescan`・`_submit`・`_dispose`・`_settle_failed_disposal`、追加 `_verification_failed`。

## 6. D111-N1（検証の段階の記録の中断）【実験】

- 再現（`h03_submit_temp.py`、両 UID 同一）：SQLITE_UNITS を消費した後に TEMP_STORAGE_BYTES が拒否される submission。失敗の記録（`_fail_verification` の append）で一回中断すると、a724ff3・訂正前の D111 では RETAINED・verification NOT_RUN のまま残り、やり直しの submission が SQLITE_UNITS を再び消費した（8 → 16、やり直しも拒否されて FAILED）。中断が無ければ FAILED になり、やり直しは InvalidTransition で拒まれ消費 0。
- `h03_probe.py`（8 つの失敗の型の最初の失敗の記録で中断、前・後、両例外、両 UID 同一）：acquire の型は ACQUIRING のまま、やり直しは `attempted` で拒まれ、`dispose` で DISPOSED。dispose の型は DISPOSING のまま、次の `dispose` で CLEANUP_INCOMPLETE。submit_budget・rescan_budget は a724ff3 で RETAINED（予算が尽きているのでやり直しは BudgetExceeded）、D111 で FAILED（やり直しは InvalidTransition）。
- 訂正の後：FAILED・verification FAILED、やり直しは拒否・消費 0、`dispose` で DISPOSED。

## 7. 試験（`test_d111_c6_interruption_not_swallowed.py`、73）【実験】

| 試験 | 数 | a724ff3 |
|---|---|---|
| H01：表の 7 点 × 2 例外で、呼び出し元に同じ中断の instance が届き、自然な失敗が連鎖にある | 14 | 10 failed（025・026 は通る） |
| H01：表の 7 点 × 2 例外で、記録に自然な失敗と中断があり、閉じる点では `unclosed` が残り、次の `dispose` の後の違反 0 | 14 | 通る（記録は D110 で残っていた） |
| H01：`dispose` の閉じる点（027）で普通に戻らない（記録・CLEANUP_INCOMPLETE・源の処分 1 回） | 2 | 2 failed |
| H01：acquire の三つの閉じる手順（`_spend` は SCANS の拒否で到達） | 6 | 6 failed |
| H01（同じ種類）：`dispose` の状態の問い合わせの中断（dispose_raise・dispose_false） | 4 | 4 failed |
| H01（同じ種類）：acquire の claim の問い合わせの中断（claim の commit を普通の例外で失敗させる） | 2 | 2 failed |
| 二回の中断：最初の中断が上がる（`_accounted`・`_dispose`） | 2 | 通る（a724ff3 の規則） |
| H03：ACQUIRING のまま・次の `dispose` で DISPOSED／DISPOSING のまま・次の `dispose` で CLEANUP_INCOMPLETE | 4 | 通る（振る舞いの固定） |
| D111-N1：submit・rescan × 記録の前・後・遷移の commit × 2 例外で FAILED、やり直しは拒否・消費 0 | 12 | 12 failed |
| H04：閉じる 5 点 × 2 例外で `life@_keep_unclosed` の確定 1 回・`unclosed` の commit 1 回 | 10 | 通る |
| H04：`_Life` への代入は `__init__` と `_commit` に一つずつ（AST） | 1 | 通る |
| H04：`dispose` の閉じの後の記録の消去は commit 1 回 | 1 | 通る |
| 同一性の道具の自己確認 | 1 | 通る |

- 凍結 a724ff3：36 failed／37 passed（両 UID 同一、`out/red_fa724_uid*.txt`）。訂正の後：73 passed。
- **既存の試験の変更（一つ）**：`test_d99_c6_interruption.py::test_a_secondary_accounting_recovery_failure_is_recorded`。この試験は「読み込みの失敗（一次）の閉じる手順が中断されたら一次が上がる」という、H01 で方針が変わった振る舞いそのものを書いていた。D111 の方針（中断の instance が上がり、一次は `__context__` と記録に残る）に合わせて期待を直した。予約が IN_PROGRESS のまま保持され会計が未解決になる確認は変えていない。試験の無効化・削除はしていない。
- D99・D101 の「回復の問い合わせの失敗は記録し、一次を保つ」試験（一次が KeyboardInterrupt の二回の中断）は変えずに通る（4 章 4）。

## 8. H03（記録の中断による遷移の飛び）

D110 14 章 7 に書いた。試験：`test_h03_an_interrupted_acquisition_record_leaves_acquiring_and_dispose_recovers`・`test_h03_an_interrupted_disposal_record_leaves_disposing_and_dispose_recovers`（各 2 例外）。検証の段階で同じことが起きると約束に反したので直した（6 章、D111-N1）。

## 9. H04（一回の代入）

- 振る舞い：閉じる点で中断したとき、注入の後に到達する確定の点を記録し、`life@_keep_unclosed` が 1 回、`unclosed=` を含む `_commit` が 1 回、その値が最後の記録と同じ。
- 静的：`SyntheticOwner` の中の `self._life` への代入は `__init__` に 1、`_commit` に 1。
- 点検者の変異 H4（`(handle, None)` を入れてから `(handle, actual)` に替える二回の代入）：13 章で検出。

## 10. H02（文書）

- D110 1 章：「025 では源自身の例外も記録から失われた（026 は 177fee2 でも記録が残っていた。D111 で訂正、H02）」。
- D108 14 章 2：「dispose の失敗の記録の前（点 025）で中断されると、源自身の例外も記録から失われた（026 は 177fee2 でも記録が残っていた。D111 で訂正、H02）」。

## 11. 掃引【実験】

### 11.1 命令の掃引（飲み込みの検査、`swallow_sweep.py`）

8 つの失敗の型 × owner の全命令（`SyntheticOwner` の全 code object、sys.monitoring の INSTRUCTION）× 2 例外で一回中断し、(1) 呼び出し元に同じ instance が届くか、(2) 一回の `dispose` の後の D110 の判定、を見た。両 UID の出力は同一。

| | a724ff3 | D111 |
|---|---|---|
| 点（2 例外の合計） | 6,764 | 6,880 |
| KeyboardInterrupt が飲み込まれた点：signal で届く | 11 | **0** |
| KeyboardInterrupt が飲み込まれた点：計測でだけ届く | 53 | **0** |
| RuntimeError が飲み込まれた点：signal で届く | 56 | 45 |
| RuntimeError が飲み込まれた点：計測でだけ届く | 569 | 516 |
| D110 の判定の違反：signal で届く | 0 | 0 |
| D110 の判定の違反：計測でだけ届く（うち JUMP_BACKWARD） | 150（12） | 176（12） |

- D111 で RuntimeError が飲み込まれる 561 点は、すべて dispose_raise・dispose_false・acqfailed の型の `dispose` の本体（`_dispose`・`_enter_disposal`・`_transition`・`_commit`）。普通の失敗として記録して `dispose` が戻る設計（3 章）。a724ff3 で readfail・asmfail・budget・submit_budget・rescan_budget の型にあった RuntimeError の飲み込み（閉じる手順と問い合わせ）は D111 で 0。
- a724ff3 で飲み込まれた KeyboardInterrupt の点は、`_accounted`・`_acquire_claimed`・`_spend`・`_dispose` の閉じる手順と `_claim_status` の問い合わせ（各点で signal で届く 1 か所と、その前後の計測でだけ届く命令）。D111 で 0。
- 計測でだけ届く違反が 26 増えた理由【静的・実験】：handler で例外に名前を付けた（`except BaseException as primary`）ので、handler の入口の `STORE_FAST` と、出口の暗黙の後始末（`LOAD_CONST`・`STORE_FAST`・`DELETE_FAST`・`RERAISE`）の命令が増えた。どれも eval breaker を検査しない命令で、signal では届かない（D110 14 章 1 の限界と同じ種類）。
- 出力：`out/sweep/swallow_{d111,fa724}_uid{0,1000}.txt`。

### 11.2 D110 の commit 点の掃引

D110 の試験と同じ道具（`sweep_counts.py`）：662 条件、`dispose` の後の違反 **0**（両 UID 同一、`out/sweep/counts_d111_uid*.txt`）。

## 12. 保存した性質【実験】

D111 の木の写し（`foundation.py` は作業ツリーと同じ sha256 `1fe0c9e6…`）で、D108・D110 と同じ道具を両 UID で走らせた（`preserve111.sh`、出力は `out/preserve/`）。

| 性質 | 結果 |
|---|---|
| D105 の 30 の組の表（`matrix_d108.py`） | 凍結 D101 の出力と同一（両 UID） |
| P106 の連鎖の表（`chain_d108.py`） | 凍結 D101 の出力と同一（両 UID） |
| C4-N1 の掃引（`submit_sweep.py`・`budget_sweep.py`） | 違反 0。出力は D110 と同一（両 UID） |
| P107-01・P107-02・lock の数（`d108_counts.py`） | D110 と同一（両 UID） |
| D106A-02・掃除の二重の占有（`counts_add.py`） | D110 と同一（両 UID） |
| L1 の静的な検査（`lock_static.py`） | lock を外す前の eval breaker の点 0。D110 と同一（両 UID） |
| C6F-N1 の掃引（D110 の commit 点、11.2） | 662 条件、違反 0（両 UID） |

比べるときは、出力の先頭の uid・木・Python の版の行と、経過時間だけを除いた。

## 13. 変異【実験】

道具は D108 以来の `mutfull_x.py`（C6-A の全試験、`-x`、毎回ファイルを元に戻して byte で照合）。三つの写しで並べて走らせた（`mutall111.sh`、出力は `out/mut/`）。

### 13.1 D111 の変異（`mut_d111.py`、23、すべて検出）

| 変異 | 検出した試験（最初の失敗） |
|---|---|
| J1w 訂正をすべて戻す（凍結 a724ff3 の `foundation.py`） | `test_h01_the_interruption_instance_reaches_the_caller[asmfail/103-RuntimeError]` |
| **J1** すべての閉じる手順で自然な失敗を上げ直す形に戻す（`dispose` は戻る） | 同上 |
| J1s・J1a・J1c・J1d 同じことを `_spend`・`_accounted`・`_acquire_claimed`・`_dispose` の一つずつで | H01 の試験（`_spend`、079、103、027） |
| **J2d・J2s・J2a・J2c** 中断を記録して普通に戻る（`dispose`・`_spend`・`_accounted`・`_acquire_claimed`） | H01 の試験（027、`_spend`、079）／J2c は D101 の命令の掃引の試験 |
| J3 予約を残すときに自然な失敗を記録しない | D110 の `test_c6f_n1_…[asmfail/103-RuntimeError]` |
| **H4** 点検者の二回の代入（`(handle, None)` を入れてから `(handle, actual)`） | `test_h04_keeping_a_reservation_commits_the_record_once[asmfail/103-RuntimeError]` |
| J4 失敗した dispose の状態を確定しない | `test_a_failed_disposal_leaves_cleanup_incomplete` |
| J5 状態の問い合わせが中断をまた飲み込む | `test_h01_an_interrupted_recovery_query_in_dispose_propagates[dispose_raise-RuntimeError]` |
| J5b 状態の問い合わせが registry の拒否も上げる | `test_a_forged_stale_owner_cannot_dispose_the_new_owners_source[shared-gate]` |
| J6a・J6d・J6q 二つ目の中断が最初の中断を置き換える（`_accounted`・`dispose`・問い合わせ） | `test_a_double_interruption_keeps_the_first_interruption[…]`、D101 の `test_a_secondary_failure_during_disposal_recovery_keeps_the_primary` |
| J7・J8 問い合わせが失敗したときに状態を確定しない（dispose・acquire） | H01 の問い合わせの試験 |
| N1r・N1s・N1v 記録の中断の後に FAILED／verification FAILED を確定しない | `test_n1_…[rescan-record/A-…]`、`test_n1_…[submit-record/A-…]` |

指示の二つの変異（元の例外を上げ直す形に戻す＝J1 の群、中断を記録して普通に戻る＝J2 の群）は閉じる手順ごとに振る舞いで検出された。

### 13.2 既存の集合

D110 の集合（`mut_d110`・`mut_d108`・`mut_d107`・`mut_d105`・`re_ports_d105`・`mut_p106`・`mut_d103` 系・`re_mut_d101` 系・`re_mut_c6` 系・`mut_d108b`）をすべて走らせた。生き残り 0。

D111 の変更で文が無くなり適用されなくなった元の変異は、同じ意図で今の文に移植して検出した：

| 元 | 移植 | 結果 |
|---|---|---|
| D110 K6（記録してから閉じる、保護なし） | P-K6（`port_d111.py`） | 検出 |
| D101 N11（確定した処分と release から DISPOSED を導かない） | P-N11（`port_d111b.py`） | 検出 |
| D101 N12 ＝ D99-port M8c（release なしで DISPOSED） | P-N12（同） | 検出 |
| D97-port 検証の失敗の忘れ（FAILED の行が `_verification_failed` にも現れ、出現が 2 になった） | P-D97-port（同、元の場所 `_fail_verification` を変える） | 検出 |

D110 で移植した六つ（P-R1-M2・P-N1・P-N5・P-D101-N5・P-D97-port missing cleanup・P-D97-port masking）は D111 の文に合わせ直して `port_d111.py` に入れ、すべて検出。そのほかの適用されない元の変異は D110 と同じ一覧（以前の移植で扱い済み）。

合計：検出 108・生き残り 0。三つの写しはすべて byte で元に戻った。

## 14. 回帰と静的な検査【実験】

`runall111.sh`（D110 と同じ選び方）。UID 1000 と 0、`-W error::ResourceWarning`、fd の上限は既定（20000）のまま、UID 0 の basetemp は `/root/d111-basetemp`（root 所有 0700）。作業用の場所は world-writable にしていない。

| 集合 | A（UID 1000／0） | B（UID 1000／0） |
|---|---|---|
| D107 の集合（`a_set107`・`b_set107`） | 1893 passed／1893 passed | 2016 passed／2016 passed |
| D80 の二つ | — | 2 passed（34 deselected）／同じ |
| C6-A の全試験 | 1082 passed／1082 passed | 1082 passed／1082 passed |

静的な検査（両 branch）：`ruff format --check`、`ruff check`、`mypy`、`PYTHONPATH=src lint-imports`（10 kept, 0 broken）、`tools/secret_scan.py`（worktree・index・commit）。結果は報告に記す（失敗があれば push しない）。

## 15. 残る限界と、Codex に見てもらう点

1. **中断の扱い**：閉じる手順・状態の問い合わせ・記録への中断は、記録を残してから instance そのものを上げる。`dispose` の本体に入った普通の例外（RuntimeError を含む）は普通の失敗として記録し、`dispose` は戻る（D101・D108 の設計、変えていない）。上げるかどうかは、進行中の例外（主）が `Exception` かどうかで決まる。`_claim_status` は登録の側の拒否（`FoundationError`）だけを記録し、上げない（D113 で文言を訂正、P110-01）。
2. **記録の中断による遷移の飛び**：acquire・dispose では ACQUIRING／DISPOSING のまま残り、次の `dispose` が回復する（固定した）。検証の段階は D111-N1 で直した。
3. **計測でだけ届く点と Python の版の境界**：点検者の会計表（4644 条件）では 880 条件が計測でだけ届く（INSTR_ONLY）と分類された（`out/table/summary_headA.txt`）。D111 の命令の掃引でも、計測でだけ届く違反（176）は残る（eval breaker を検査しない命令。signal で届く違反は 0）。点検者の表の再実行はしていない（未確認の項目）。主張は CPython 3.12.3 で確認したもの。ほかの 3.12.x・3.13 以後・free-threaded・トレーサーは主張しない。
4. **二回の中断は対象外**：規則は固定した（最初の中断を上げ、二つ目は記録）が、二回目の中断の位置によっては記録が残らない（`_keep_unclosed` の確定の前の二回目など、D110 14 章 2）。
5. **会計表の A1・A2**：点検者の会計表（4644 条件、`summarize_ext.py`）は、A1（拒まれた claim のやり直し。設計で許す）と A2（掃除の予算が無く、中断の無い場合と同じ終わり）を道具の上の分類として違反から外している。この session では点検者の会計表を再実行していない（未確認の項目）。D111 は会計の結果を変えない方針で、点検者の表の点は 3 章・7 章の試験で同じ処理の位置に当てた。外し方が妥当かは Codex に見てもらう。
6. 一回の中断の型：C の水準の非同期の中断、プロセスの終了は含まない（D99 以来の範囲）。
7. 実装した agent 自身の確認は独立の審査ではない。

## 16. 費用

$0。有料 API・実モデル・外部 VM・E-5/E-6・validation/holdout・特権試験・deploy はしていない。subagent は使っていない。注入は sys.monitoring。

## 17. 付録：道具

`reviews/d111/` の証拠の tar（agent-core-evidence の `claude/d111-evidence`）に、`repro_h01.py`・`repro.sh`・`swallow_sweep.py`・`sweeps111.sh`・`h03_probe.py`・`h03_submit_temp.py`・`mut_d111.py`・`port_d111.py`・`mutall111.sh`・`preserve111.sh`・`snap.sh` と出力を入れる。
