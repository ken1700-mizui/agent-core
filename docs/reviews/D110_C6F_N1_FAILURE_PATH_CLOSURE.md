# D110：C6F-N1 の訂正（失敗の経路の中断の閉じ）と、最終の内部点検で見つかった文書の直し

> 文書の状態：**DRAFT**（実装した agent の記録。独立の審査ではない）
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 出典：C6-A 最終の内部点検（Claude Code B、条件付きで推奨）。証拠は agent-core-evidence の `claude/c6a-final-internal` `df9ddb5` の `reviews/c6a-final-internal/`（この session で `sha256sum -c` が通ることを確かめた）。所見 F01〜F07 の本文はその `FINDINGS.md`。

---

## 1. 要約

- **C6F-N1（LOW、既存、fail closed）【実験】**：凍結 177fee2 で、自然に失敗する操作（源の読み込み・組み立て・源の `dispose` の失敗、予算の拒否）の失敗の処理の中に一回の中断が入ると、予約が IN_PROGRESS／RESERVED のまま残り、`dispose` でも閉じなかった。点検者の 7 点（readfail/079・083、asmfail/103、budget/059、dispose!raise/025・026・027）を両 UID・両例外（RuntimeError・KeyboardInterrupt）で再現した（各点 4 条件、計 28 条件すべて違反、両 UID 同一）。025 では源自身の例外も記録から失われた（026 は 177fee2 でも記録が残っていた。D111 で訂正、H02）。
- **新たに見つけた同じ種類の点【実験】**：`_acquire` の「during acquisition」の記録が中断されると、自然な失敗（源の例外）が記録から失われる（readfail・asmfail、各例外 1 条件）。点検者の 7 点の外。D110 で一緒に直した。
- **訂正【実験】**：
  1. 失敗の記録（`_acquire` の 4 か所、`_rescan`、`_submit`、`_dispose`）を入れ子の `try` で守り、記録が中断されたら `while recording <自然な失敗>: <中断>` を記録して中断を上げる。自然な失敗（源の例外を含む）は失われない。
  2. 失敗の処理で予約を閉じる手順（`abandon`）が中断されたら、その予約と、その時点で分かっていた実際の量を `_Life.unclosed` に一回の代入で残す。`dispose` は最初に記録から閉じる：何も消費していないと記録が示すなら 0、量が分かっていればその量で精算、結果が本当に分からないときだけ None（UNRESOLVED）。
  3. `_dispose` の失敗の処理は「閉じてから記録する」順に変えた（D108 の実際の量の決め方 A1〜A3 はそのまま）。
  4. `Budget.abandon` は冪等（閉じた予約には触れない）なので、二重に数えない。
  5. `completion()` は `unclosed` が残っていれば「accounting is unresolved」を出す。
- **試験【実験】**：新しい `test_d110_c6_failure_path_closure.py`（48）。凍結 177fee2 で 36 failed／12 passed、訂正の後 48 passed。7 点 × 2 例外は 177fee2 ですべて赤、訂正の後すべて緑。C6-A の全試験は 961 → **1009**。
- **一回の中断の掃引【実験】**：8 つの失敗の型 × 失敗の経路の commit 点（ledger・claims・lifecycle の確定、失敗の記録の CALL、源の `dispose` の CALL）× 前・後（・戻り）× 2 例外、662 条件。`dispose` の後に閉じていない予約は D110 で **0**（両 UID 同一）。凍結 177fee2 では 18 条件（各例外 9：点検者の 7 点＋during acquisition の 2）。
- **変異【実験】**：指示の三つ（訂正を戻す K1・源の例外を記録しない K2・常に None で閉じる K3）と追加の K4〜K8 をすべて振る舞いで検出。既存の変異の集合と D110 の文に移植した 6 つも含め、検出 86・生き残り 0（11 章）。
- **保存【実験】**：D105 の 30 の組の表と P106 の連鎖の表は凍結 D101 と同一。C4-N1・P107-01・P107-02・D106A-02・占有の掃引は違反 0。L1 の静的な試験は通る（10 章）。
- **文書の直し**：F02（D108 14 章 2）・F04（L1 の主張の版）・F05（D108 8 章 3 の registry の着地）・F03（STATUS の C6-A の試験の数）。12 章。
- 実装した agent 自身の確認は独立の審査ではない。C6-A は合同の最終審査まで未受入のまま。Phase 2 は 9/15 のまま。

## 2. SHA

| 項目 | A（`impl/phase-2-evaluation`） | B（`dev/weekend-e6-development`） |
|---|---|---|
| 出発点 | `177fee24f72fa35d39869144ca775b6468567193` | `1d61049934074dac1b7bb79dc824f83cc5efe1aa` |
| 実装の commit | `57c4415` | `09c8d83`（`cherry-pick -x`） |
| 実装の patch-id | `d7d5834f889ad5eb55f07942ca4642ab4f323d27` | 同じ |
| 文書の commit | 下の push の記録（STATUS の報告）を見る | 同 |

## 3. 再現（凍結 177fee2）【実験】

点検者の道具の点の名前（`acquire!readfail/079` など）を、この session の注入（`sys.monitoring`）で同じ処理の位置に当てた。各点で、自然な失敗の後の失敗の処理の中で一回中断し、その後 `dispose` を呼ぶ。

| 点 | 失敗の型 | 中断の位置 | 177fee2 の結果（両 UID・両例外） |
|---|---|---|---|
| readfail/079 | 源の 2 回目の読み込みが失敗 | `_accounted` の閉じる手順の前 | READ_BYTES が IN_PROGRESS のまま、読んだ 16 に対し会計 8 |
| readfail/083 | 同上 | `_acquire_claimed` の閉じる手順の前 | 予約が残る（outstanding 1） |
| asmfail/103 | 組み立てが失敗 | `_acquire_claimed` の閉じる手順の前 | 予約が残る、組み立てた写しが会計されない |
| budget/059 | READ_BYTES の上限で拒否 | `_acquire_claimed` の閉じる手順の前 | 予約が残る |
| dispose!raise/025 | 源の `dispose` が失敗 | 掃除の失敗の記録の前 | 予約が残る、源の例外が記録されない |
| dispose!raise/026 | 同上 | 掃除の失敗の記録の後 | 予約が残る、源の処分が会計されない |
| dispose!raise/027 | 同上 | `_dispose` の閉じる手順の前 | 予約が残る、源の処分が会計されない |

各点 4 条件（2 UID × 2 例外）、計 28 条件すべて違反（`out/repro_f177_summary.txt`、両 UID 同一）。079/083/103/059/027 では、注入した例外は `_recover` に飲まれて記録され、呼び出し元は一次の例外を得る（点検者の記述どおり）。

## 4. 設計

D101 の原則（lifecycle の確定は `_commit` の一回の代入、副作用は記録から決め、繰り返さない、fail closed）を変えずに、二つを足した。

1. **記録の保護**：失敗の記録の呼び出しを入れ子の `try` に入れる。記録が中断されたら `_interrupted_record(primary, secondary)` で「while recording」の行を `_recovery_failures` に足し、中断を上げる（自然な失敗は呼び出し元へは中断に置き換わるが、記録には残る）。
2. **閉じる手順の保持**：失敗の処理の `abandon` を `try` に入れ、中断されたら `_keep_unclosed(handle, actual, secondary)` で `_Life.unclosed` に `(handle, actual)` を一回の代入で足し、`accounting recovery: ...` を記録する。（D111、H01：D110 のこの形は中断を飲み込み、自然な失敗を上げ直していた。D111 の後は `_keep_unclosed(handle, actual, primary, secondary)` が自然な失敗も記録し、中断の instance そのものを上げる。`docs/reviews/D111_H01_INTERRUPTION_NOT_SWALLOWED.md`）`actual` は、閉じる手順を走らせた時点で分かっていた量（`_accounted` の `known`、`_acquire_claimed` の `copied`、`_dispose` の A1〜A3、`_spend` は None）。
3. **dispose の閉じ**：`_dispose` の最初（DISPOSED・UNCONFIRMED の拒否より前）に、`unclosed` があれば `_close_unclosed()` がすべてを `abandon(handle, actual)` で閉じ、その後で `unclosed=()` を一回の代入で確定する。途中で中断されたら記録を残したまま上げ、次の `dispose` が同じ記録から閉じる（`abandon` は冪等なので、すでに閉じたものは触れない）。
4. **閉じる量の決まり**（`Budget.abandon` の既存の意味）：PREPARED・RESERVED → RELEASED（0）、IN_PROGRESS → 量が分かれば SETTLED、None なら UNRESOLVED、閉じた記録はそのまま。

`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`SyntheticOwner._exclusive`・`SyntheticOwner._invocation` は AST で 177fee2 と同一（`out/ast/ast_diff_vs_177fee2.txt`）。

**閉じる手順の `try` を各処理の中に直接書いた理由【静的】**：以前の `_recover(what, step)` は閉じる手順を lambda で渡した。lambda を呼ぶ CALL と lambda の RESUME は `_recover` の `try` の外側（呼び出し側の handler の中）に来るので、そこでの中断は保護されない。`try` を handler の中に直接書くと、`abandon` の CALL と callee の RESUME が `try` の中に入る。

## 5. 実装（`foundation.py`）

- `_Life.unclosed: tuple[tuple[ReservationHandle, int | None], ...] = ()` を追加。
- `_recover` を削除し、`_keep_unclosed`・`_interrupted_record`・`_close_unclosed` を追加。
- `_acquire`（invalid source・claim preparation・during claim・during acquisition）、`_rescan`、`_submit` の失敗の記録を保護。
- `_spend`・`_accounted`・`_acquire_claimed` の閉じる手順を handler の中の `try` に。
- `_dispose`：最初に `_close_unclosed`。失敗の処理は閉じてから記録（記録は保護）。
- `completion()`：`unclosed` を会計の未解決に含める。

差分は 114 行（+）／19 行（−）。

## 6. 試験（`test_d110_c6_failure_path_closure.py`、48）【実験】

| 試験 | 数 | 177fee2 | D110 |
|---|---|---|---|
| `test_c6f_n1_a_failure_path_interruption_is_closed_by_dispose`（7 点 × 2 例外） | 14 | 14 failed | passed |
| `test_the_review_points_are_reached_in_their_failure_handling` | 1 | passed | passed |
| `test_a_single_interruption_on_a_failure_path_leaves_nothing_unclosed`（8 型 × 2 例外） | 16 | 8 failed（readfail・asmfail・budget・dispose_raise） | passed |
| `test_the_sweep_reaches_the_failure_handling_of_every_fixture` | 1 | passed | passed |
| `test_dispose_closes_a_kept_reservation_with_the_recorded_actual`（4 × 2 例外） | 8 | 8 failed | passed |
| `test_a_reservation_closed_before_the_interruption_is_not_closed_again` | 2 | passed | passed |
| `test_the_source_exception_is_kept_with_the_interruption` | 2 | 2 failed | passed |
| `test_an_interrupted_closure_in_dispose_keeps_the_record_for_the_next` | 2 | 2 failed | passed |
| `test_a_kept_reservation_is_reported_until_dispose_closes_it` | 2 | 2 failed | passed |
| 計 | 48 | **36 failed／12 passed** | **48 passed** |

- 赤は振る舞いで出る：177fee2 には `unclosed` が無いので、試験の判定は `getattr(owner._life, "unclosed", ())` で読み、未閉じの予約は `Budget` の記録から数える。
- 閉じる量の 4 つの場合（二回の中断：一回目で失敗、二回目で閉じる手順）：処分が走らなかった → 0、処分が戻った → 1、読み込みが戻った → 8、写しを組み立てた → 30。いずれも `dispose` の後の記録が SETTLED でその量。結果が分からない場合は None で閉じ、UNRESOLVED になる（`Budget.abandon` の既存の意味）。
- 判定する性質（各条件）：`dispose` の後に Budget の未閉じの予約 0・`unclosed` 空、読んだ量・組み立てた写し・源の処分が会計されている、自然な失敗（源の例外を含む）が記録にある、二重に数えない（`abandon` を二回呼んでも記録が変わらない）。

## 7. 掃引【実験】

### 7.1 commit 点の掃引（試験と同じ道具、両 UID）

| 木 | 条件 | 届かない | 違反の条件 |
|---|---|---|---|
| D110（UID 0・1000） | 662 | 2（dispose_raise、各例外 1） | **0** |
| 177fee2＋D110 の試験（UID 0・1000） | 662 | 2 | 18 |

177fee2 の 18 の内訳（各例外）：readfail 3（自然な失敗の欠落 1・outstanding 2・会計の不足 1）、asmfail 2（自然な失敗の欠落 1・outstanding 1）、budget 1、dispose_raise 3。dispose_false・acqfailed・submit_budget・rescan_budget は 0。届かない 1 は点検者の NOT_REACHED（dispose!raise/024）と同じ型（その commit 点の前で操作が別の経路に進む）。

### 7.2 命令の掃引（失敗の処理の関数の全命令、sys.monitoring の INSTRUCTION、両 UID 同一）

各命令の前で一回中断し、`dispose` の後の違反を見た。違反の点は、CPython 3.12.3 の eval breaker の点（RESUME oparg<2・CALL 系。JUMP_BACKWARD は下の注）かどうかで「signal で届く」と「計測でだけ届く」に分けた。

| 型 | D110 点 | D110 signal で届く違反 | D110 計測でだけ | 177fee2 点 | 177fee2 signal で届く違反 | 177fee2 計測でだけ |
|---|---|---|---|---|---|---|
| readfail | 561 | **0** | 27（JUMP_BACKWARD 1 を含む） | 591 | 7 | 67 |
| asmfail | 783 | **0** | 19（同 3） | 797 | 4 | 42 |
| budget | 635 | **0** | 8（同 2） | 665 | 3 | 23 |
| dispose_raise | 352 | **0** | 21 | 363 | 4 | 44 |

（数は各例外。両例外で同じ。）

- D110 の「計測でだけ届く」点は、handler の入口（`PUSH_EXC_INFO`・`CHECK_EXC_MATCH`・`POP_JUMP_IF_FALSE`・`STORE_FAST`・`NOP`）と出口（`POP_EXCEPT`・`RERAISE`・`COPY`）など、eval breaker を検査しない命令。CPython 3.12.3 の通常の実行では signal の handler も非同期の例外もここでは走らない（D108 8 章 1 の根拠と同じ）。L1 と同じ形の主張で、同じ版の境界を持つ（14 章）。
- **JUMP_BACKWARD の注【静的】**：3.12.3 の `bytecodes.c` 2150〜2153 行で `JUMP_BACKWARD` は `JUMPBY(-oparg)` の後に `CHECK_EVAL_BREAKER()` する。`exception_unwind` は `next_instr` から求めた `INSTR_OFFSET()-1` を使う（`ceval.c` 946 行、`ceval_macros.h` 141・148 行）ので、実際の signal は飛び先の一つ前の位置で上がり、それは `try` の中。計測で `JUMP_BACKWARD` 自身の位置（`_acquire_claimed` の 764）で上げると例外表の範囲（464〜762・766〜1012 → 1018）の外になり、そこでの違反は計測の産物。

## 8. 点検者の道具の表

点検者の会計表（finA 4644 条件）の再実行は、この session では行っていない（約 15 分 × UID。必須ではない項目）。点検者の 7 点は 3 章・6 章の試験で同じ処理の位置に当てた。

## 9. 変わらないこと【静的・実験】

- D101 の遷移の表、D105 の 30 の組、P106 の連鎖：10 章。
- 副作用（源の `dispose`）は繰り返さない：`_close_unclosed` は会計だけ。UNCONFIRMED の処分は従来どおり繰り返さない。
- 呼び出し元が受け取る例外：自然な失敗の処理が中断されなければ従来どおり一次の例外。
  - **D111 で訂正（H01）**：D110 の時点でここに書いた「中断されたら中断が上がり、自然な失敗は記録に残る（079/083/103/059/027）」は**誤り**だった。D110 では、閉じる手順（`abandon`）への中断は飲み込まれ、079・083・103・059 では呼び出し元に自然な失敗（`SourceFault`・`BudgetExceeded`）が届き、`_dispose` の閉じる点（027）では `dispose` が普通に戻った（177fee2 と同じ振る舞い。D111 で凍結 a724ff3 について両 UID・両例外で再現した）。D110 で中断が呼び出し元に上がったのは、失敗の記録が中断された場合（025・026、during acquisition など）だけだった。D111 の後は、記録（予約の保持と自然な失敗）を残したうえで、中断の instance そのものが上がり、自然な失敗はその `__context__` から辿れる。詳細は `docs/reviews/D111_H01_INTERRUPTION_NOT_SWALLOWED.md`。

## 10. 保存した性質【実験】

| 性質 | 結果 |
|---|---|
| D105 の 30 の組の表（両 UID） | 凍結 D101 とバイト単位で同一（30 行） |
| P106 の連鎖の表（両 UID、108 行） | 凍結 D101 と同一（1 行目の木の名前を除く） |
| C4-N1 の掃引（行 424・命令 3304 点 × 2 例外、両 UID） | 違反 0 |
| C4-N1 の予算つきの掃引（両 UID） | 違反 0（表示の「LOCK HELD」は計測でだけ届く窓の点、D108 と同じ欄） |
| P107-01 の取り残しの掃引（最も厳しい予算、行・命令 × 6 操作 × 2 例外、両 UID） | 取り残し 0（disposed 61,728・unconfirmed 1,886） |
| P107-02 の鍵つきの再走査の掃引（行 417・命令 3,264 点 × 2 予算 × 2 例外、両 UID） | 二重 0・拒否 0（clean 648・recorded 14,076） |
| D106A-02 の掃引（acquire の行 2,207・命令 17,431 点 × 2 例外、両 UID） | 外から分からない点 0（nothing-attempted・shown-then-recovered だけ） |
| 掃除の占有の掃引（dispose の行 502・命令 3,721 点 × 2 予算 × 2 例外、両 UID） | 二重の占有 0（single・unconfirmed だけ） |
| L1 の lock の掃引（計測の注入） | lock が残る点は 202 で、すべて窓の点（計測でだけ届く、D108 と同じ数）。解放 1,728 |
| L1 の静的な検査（19 の区画、21 の出口） | 入口の隙間 0、窓の命令 96（`__exit__` の前は `LOAD_CONST` 63・`SWAP` 11・`NOP` 1）、eval breaker の点 0（両 UID）。L1 の静的な試験は C6-A の全試験（13 章、1009 passed）の中で通った |

## 11. 変異【実験】

変異の道具は `mutfull_x.py`（各変異の置き換えが元の文にちょうど一回現れるときだけ適用し、c6_foundation の全体を `pytest -x` で走らせる）。三つの写しで並行に走らせ、終わった後に写しが commit と同じに戻ったことを `cmp` で確かめた。

### 11.1 D110 の変異（指示の三つ＝K1〜K3、追加＝K4〜K8）

| 変異 | 結果 | 最初に失敗した試験 |
|---|---|---|
| K1 訂正を戻す（凍結 177fee2 の `foundation.py`） | 検出（1 failed、692 passed） | `test_c6f_n1_..._closed_by_dispose[asmfail/103-RuntimeError]` |
| K2 源の例外を中断の記録に入れない | 検出（1 failed、696 passed） | `test_c6f_n1_..._closed_by_dispose[dispose!raise/025-RuntimeError]` |
| K3 残した予約を常に None で閉じる | 検出（1 failed、724 passed） | `test_dispose_closes_a_kept_reservation_with_the_recorded_actual[copy assembled: its size-RuntimeError]` |
| K4 `dispose` が残した予約を閉じない | 検出 | `test_c6f_n1_..._closed_by_dispose[asmfail/103-RuntimeError]` |
| K5 中断された閉じる手順を記録に残さない | 検出 | 同上 |
| K6 dispose が閉じる前に記録する（177fee2 の順、保護なし） | 検出 | `test_c6f_n1_..._closed_by_dispose[dispose!raise/025-RuntimeError]` |
| K7 残した予約を閉じる前に記録を消す | 検出 | `test_an_interrupted_closure_in_dispose_keeps_the_record_for_the_next[RuntimeError]` |
| K8 `completion()` が残した予約を見ない | 検出 | `test_a_kept_reservation_is_reported_until_dispose_closes_it[RuntimeError]` |

### 11.2 既存の変異の集合の再実行

| 集合 | 検出 | 生き残り | 適用されない |
|---|---|---|---|
| D108（A1〜A3・R1-M1〜M3） | 5 | 0 | 1（R1-M2：移植して検出、11.3） |
| D108 の追加（D1〜D4・A1 の占有） | 5 | 0 | 0 |
| D107（N1〜N6） | 5 | 0 | 2（N1・N5：移植して検出） |
| D105（M1〜M6） | 1 | 0 | 6（M2〜M6・M3b：D108 の追加の時点ですでに適用されない、既存） |
| D105 の移植 | 2 | 0 | 0 |
| P106 | 10 | 0 | 0 |
| D103（G・H・G1） | 7・2・1 | 0 | G2・H1（既存） |
| D101（N1〜N14、N11・N12 は別の集合） | 9＋2 | 0 | 5（N5：移植して検出。N6・N7・N11・N12（本の集合で）：既存） |
| D101 の移植（D97・D99） | 3 | 0 | 1（D97-port missing cleanup：移植して検出） |
| C6（M1〜M8c） | 10 | 0 | 2（M3・M8c：既存） |
| C6 の D97 | 10 | 0 | 1（D97-port masking：移植して検出） |

「既存」は D108 の追加の再実行でも適用されなかったもの（同じ一覧）。D110 で新たに適用されなくなったのは、D110 が書き換えた文に当たる 6 つ（R1-M2、N1、N5、D101 の N5、D97-port missing cleanup、D97-port masking）で、すべて D110 の文に移植して検出した。

### 11.3 移植した変異（`port_d110.py`）

| 変異 | 結果 | 最初に失敗した試験 |
|---|---|---|
| P-R1-M2 鍵の確定を `try` の外（後）へ | 検出 | `test_a_keyed_retry_after_any_interruption_never_double_counts_or_refuses[line-ample-RuntimeError]` |
| P-N1 遷移を `try` の外へ（D105 の形） | 検出 | `test_c4_n1_an_interrupted_submission_never_consumes_the_allowance_twice[exc]` |
| P-N5 通常の例外だけを処理（中断を記録しない） | 検出 | `test_every_boundary_propagates_the_original_exception[submit:clock-interrupt]` |
| P-D101-N5 RETAINED の確定を記録の範囲の外へ | 検出 | `test_every_acquisition_boundary_recovers_into_a_disposable_state[retained-pre]` |
| P-D97-port missing cleanup after claim | 検出 | `test_an_interruption_during_acquisition_fails_closed` |
| P-D97-port primary exception masking | 検出（最初の実行では移植の文の注釈が古く適用されなかったので、文を直して単独で再実行した） | `test_a_failure_during_acquisition` |

計：検出 86、生き残り **0**。

## 12. 文書の直し

| 所見 | 直したところ | 内容 |
|---|---|---|
| F02 | D108 14 章 2 | 「二度目の中断（範囲外）」を訂正。自然な失敗の処理の中の一回の中断で届くこと、C6F-N1 として D110 が扱うことを書いた |
| F04 | D108 1 章の L1、8 章（主張の版・根拠 4）、14 章 6 | 主張の版を「CPython 3.12.3 で確認済み。ほかの 3.12.x では、静的な試験がその場の interpreter の命令の並びを毎回確かめる。3.13 以後・free-threaded・トレーサーは主張しない」に |
| F05 | D108 8 章 3、7.4 の注、14 章 6 | registry への実 signal の着地は 0 ではなく、点検者の計測で 10 万回あたり 1,584〜1,779 回、lock が残った回は 0。D108 で 0 だった理由は未確認 |
| F03 | `docs/STATUS.md` | C6-A の試験の数を D110 の後の実数（1009）に |

F06（wp10 の断続的な失敗、環境）・F07（D106A-02 の表示は `completion()` だけ、文書どおり）は直す対象ではない。STATUS に記録した。

## 13. 回帰と静的な検査【実験】

両 branch で、実装の commit（A `57c4415`・B `09c8d83`）の木で走らせた（文書は試験に読まれない。文書の commit の後に静的な検査と秘密情報の検査をもう一度走らせた）。

| 集合 | UID 1000 | UID 0 |
|---|---|---|
| A の D107 の集合（51 ファイル） | 1893 passed | 1893 passed |
| B の D107 の集合（61 ファイル） | 2016 passed | 2016 passed |
| B の D80 の二つ | 2 passed（34 deselected） | 2 passed（34 deselected） |
| A の C6-A の全試験 | 1009 passed | 1009 passed |
| B の C6-A の全試験 | 1009 passed | 1009 passed |

条件：既定の fd の上限（`ulimit -n` 20000、変えていない）、`-W error::ResourceWarning`、UID 0 の basetemp は root 所有の 0700 の場所（`/root/d110-basetemp/bt/...`）、UID 1000 は `setpriv` で降格。開始 2026-12-06T04:31:43Z、終了 04:59:48Z。

静的な検査（両 branch、固定した venv）：`ruff format --check`（A 383・B 430 files already formatted）、`ruff check`（All checks passed）、`mypy`（A 383・B 430 source files、no issues）、`PYTHONPATH=src lint-imports`（10 kept、0 broken）、`tools/secret_scan.py`（worktree・index、0）。

## 14. 残る限界

1. **計測でだけ届く点**：7.2 の D110 の「計測でだけ届く」点（handler の入口・出口の、eval breaker を検査しない命令）は、sys.monitoring などで注入すると予約が残る・自然な失敗が記録されないことがある。主張は L1 と同じ版の境界（CPython 3.12.3 で確認済み。ほかの 3.12.x は命令の並びが同じことを試験では確かめていない。3.13 以後・free-threaded・トレーサーは主張しない）。この点の静的な試験は D110 では足していない。
2. **二回以上の中断**：閉じる手順の二回目の中断（`_keep_unclosed` の中）や、`dispose` の閉じの中断が続く場合は、一回の中断の型の外。`_close_unclosed` の中断は記録を残す（試験あり）が、`_keep_unclosed` の確定の前の二回目の中断は記録を残せない。
3. **呼び出し元が受け取る例外**：記録が中断されたとき、呼び出し元は自然な失敗ではなく中断を受け取る（自然な失敗は記録だけに残る）。`KeyboardInterrupt` を自然な失敗に置き換えないための選択。ただし D110 では閉じる手順への中断がこの選択に従っていなかった（9 章の訂正、D111 の H01）。D111 の後は閉じる手順への中断も同じ扱い。
4. **点検者の会計表の再実行**：8 章のとおり行っていない。
5. 一回の中断の型：C の水準の非同期の中断、プロセスの終了は含まない（D99 以来の範囲）。
6. 実装した agent 自身の確認は独立の審査ではない。
7. **記録の中断による遷移の飛び（D111 で記録、H03）【実験】**：失敗の記録（`_acquire` の during acquisition などの記録、`_dispose` の `cleanup:` の記録）が書かれる途中で中断されると、`while recording <自然な失敗>: <中断>` を記録して中断を上げるので、その記録の後の遷移（FAILED への遷移、`_settle_failed_disposal`）は走らない。所有者は ACQUIRING か DISPOSING のまま残る。acquire のやり直しは `attempted` で拒まれ、次の `dispose` が回復する：ACQUIRING からは「the acquisition was interrupted: acquiring」を記録して処分し DISPOSED、DISPOSING からは試行済みで未確認の源の処分を繰り返さずに CLEANUP_INCOMPLETE を確定する。試験で固定した（`test_d111_c6_interruption_not_swallowed.py` の `test_h03_*`）。検証の段階（`_submit`・`_rescan`）の記録の中断では RETAINED のまま残り、やり直しが受け付けられて許容量を再び消費した（D111-N1）。これは D111 で直した（D111 の文書 6 章）。

## 15. 費用

$0。有料 API・実モデル・外部 VM・E-5/E-6・validation/holdout・特権試験・deploy は使っていない。subagent は使っていない。注入は sys.monitoring。

## 16. 付録：道具

- 注入と掃引：試験の中の `_injection`・`_trace`・`_violations`（`sys.monitoring` の CALL・LINE・INSTRUCTION）。
- 命令の掃引：`/tmp/d110/scripts/instr_sweep.py`（証拠の tar に含む）。
- 変異：`/tmp/d108/scripts/mutfull_x.py` に `mut_d110.py`・`port_d110.py` と既存の集合。
