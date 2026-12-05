# D107：C4-N1 の訂正（検証の枠の二重の消費）

> 状態：**DRAFT**（D106 の合同の審査の前。何も承認しない。開発者が書いた試験と、実装した agent 自身の挑戦は、独立の審査ではない）
>
> 範囲：C4-N1 の訂正。実装は `tests/prototypes/c6_foundation/` の中だけ（`foundation.py` の `SyntheticOwner._submit` と新しい試験のファイル）。製品のコード（`src/`）、C1〜C5、`Budget`・`_Ledger`、`OwnershipRegistry`・`_Claims`、門（`_Gate`・`_running`）、`_invocation`、依存関係、CI、gate、他の branch、P0・P1 の資料は変えていない。C6-B は始めていない。D107 の続き（16 章）で、P106-01 の訂正に限りオーナーの指示で `_exclusive`・`_invocation` の変更が許可され、`_exclusive` の一か所だけを変えた（C4-N1 の訂正の実装のコミットでは `_exclusive` は D105 と同一）。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：Codex の C05 の報告と C02 の夜間の監査の全文はこの session に無い。C4-N1 の内容は D107 の指示に書かれた条件（`submit_for_verification(5, 10)`、二つの消費の後で VERIFICATION_PENDING への遷移の直前の一回の中断、中断の直後 5/10、やり直しの後 10/20、失敗の記録は空）から独立に再現した。C05 が挙げた他の ID（STATUS に追跡として記録）の中身は読んでおらず、扱っていない。

---

## 1. 要約

- **再現【実験】**：凍結した D105（A `f01a86f`）の木で、`submit_for_verification(5, 10)` の `self._transition(OwnerState.VERIFICATION_PENDING)`（1358 行、`try` の外）で一回中断すると、状態は RETAINED、失敗の記録は空、claim は同じ token で HELD、消費は SQLITE_UNITS 5・TEMP_STORAGE_BYTES 10。やり直しは成功して 10/20。`RuntimeError` と `KeyboardInterrupt`、有効 UID 0 と 1000 の四通りで同じ（3 章）。C05 の数と一致する。
- **同じ種類の穴の一覧【実験・静的】**：六つの公開の操作を、行（D103 の掃引の集合）と owner のコードの全命令の各点で一回中断し、同じ操作を一回やり直し、`dispose` を二回した会計を、中断の無い基準と比べた（4 章）。超過は `submit` の 14 行点・37 命令点（C4-N1、**直した**）、`rescan` の 2 行点・14 命令点（仕事が終わった後の門の尾での中断の後のやり直し、**判断に迷うので直さない**）、`dispose` の 12 行点・19 命令点（begin の後で UNCONFIRMED の記録の前の中断。最初の掃除の走査が UNRESOLVED で残り、失敗は記録され、`accounting_unresolved=True` になる。**別の種類なので直さない**）。`acquire`・`pass_verification`・`fail_verification` は 0。
- **訂正【静的】**：方式 (b)。VERIFICATION_PENDING への遷移を失敗の処理（`try`）の内側に移した（`_submit` だけ、1 行の移動と docstring）。中断が submission のどこで起きても、記録された検証の失敗（FAILED、`verification=failed`、理由 `verification allowance: …`）になり、やり直しは予算に触れる前に拒否され、`dispose` が回復する。中断の後に RETAINED のままなら、何も消費していない（5 章）。
- **試験【実験】**：新しい `test_d107_c6_verification_allowance.py`（10）。凍結した D105 の上で 8 failed／2 passed（赤）、訂正の後 10 passed。既存の試験は変えていない。C6 の 7 ファイルで 649 passed。
- **掃引【実験】**：submission の行（422 点）と owner の命令（3290 点）に、両方の例外・両 UID で、中断→やり直し→回復をかけた。凍結した D105 は行 14 点・命令 94 点が違反、訂正の後は 0。`Budget` の命令（484 点）では、訂正の後の神託（oracle）の違反は 0 だが、**18 点で `Budget` の lock が保持されたまま残る**ことを見つけた（`with self._lock:` の正常な出口の `__exit__` の呼び出しの前。`consume` の 4 点×2 では owner の `abandon` が同じ lock を待って停止する）。CPython の `with` 文の一般的な隙間で、`Budget` の中にあり、C4-N1 の訂正とは関係しない。範囲の規則に従い **`Budget` は変えず**、新しい発見として報告する（8 章）。
- **D105 の振る舞い【実験】**：D105 の 30 の組（境界×例外）の表は、両 UID で凍結した D101 の出力とバイト単位で同一。
- **変異【実験】**：D107 の N1〜N6（N4b を含む 7）をすべて振る舞いで検出。D105 の M1〜M6 と既存の集合を再実行し、生き残り 0（10 章）。
- **回帰【実験】**：A 1893 passed、B 2016 passed、D80 2 passed・34 deselected を UID 1000 と 0 の両方で。集合の定義と命令の全文を 10.2 に載せた（D105 の `runall.sh` はリポジトリに無く、文書だけでは集合を再現できないため）。静的検査は両 branch で通過（10.7）。
- **D107 の続き：P106-01・P106-02（16 章）**：P106-01（運んだ `StopIteration` の `__context__` が、呼び出し元が処理中の例外に上書きされる）を凍結 D107 で再現し（108 行の連鎖の表で凍結 D101 と 20 行違う、両 UID）、運んだ例外を終わった invocation に `throw` する形に直した（連鎖の表は凍結 D101 とバイト単位で同一）。P106-02 の試験 192（凍結 D107 で 44 failed、訂正の後 192 passed、C6-A の全試験 841 passed）。変異 P1・P1b・M5x・D105 の M1〜M6 の移植・D107 の N1〜N6 をすべて検出。ただし M5x は訂正の後は連鎖について等価で、伝播の経路（traceback）の試験だけが検出する（16.4）。
- C6-A は D106 の合同の審査まで**未受入**。Phase 2 は 9/15 のまま。CI の起動はしていない。push は 16 章の確認がすべて通った場合だけ、指示の許可で行う（結果は報告に記す）。

## 2. 起点と最終の SHA

| | A `impl/phase-2-evaluation` | B `dev/weekend-e6-development` |
|---|---|---|
| 起点（凍結 D105、D105 の文書のコミット、2026-12-05 14:49Z に push 済み） | `f01a86ff70627ede07cae2d920b60d6680152b79` | `0f492af3cfdfc940f5e4a46b20ae7c2262ddf7c0` |
| D107 の実装 | `2aea07928e4d0595cfddcf636644abbd793a75dd` | `7eeacbe880022368c073049ec88a9fbd04f69ebf`（A の `cherry-pick -x`） |
| D107 の文書 | `f406161184d95b84e8faced43fcae6e51a9c6e5d` | `661cd028b4c1ba4406a7e782c88b012ee84654a8` |
| P106 の実装（16 章） | `061e7f3` | `9826cf7`（A の `cherry-pick -x`） |
| P106 の文書（この版） | この文書を含むコミット（SHA は報告に記す） | 同じ |

- 実装の patch-id は両方 `87df666a12338b127a604b43db42a9a88f09187d`。
- 作業の開始時に、リモートとローカルの先頭が上の起点と一致し、両方の作業ツリーが空であることを確かめた。

## 3. 再現【実験】

道具：`/tmp/d107r/scripts/repro.py`（凍結した D105 を `git archive f01a86f` で取り出した木で実行。`sys.monitoring` の LINE で `_submit` の `self._transition(OwnerState.VERIFICATION_PENDING)` の行に一回だけ例外を注入し、同じ呼び出しをやり直し、`dispose`）。

| 時点 | 状態 | 失敗の記録 | SQLITE_UNITS（consumed, held, unresolved） | TEMP_STORAGE_BYTES | claim |
|---|---|---|---|---|---|
| 中断の直後 | `retained` | 空 | (5, 0, 0) | (10, 0, 0) | 同じ token で `held` |
| やり直しの後（成功） | `verification_pending` | 空 | (10, 0, 0) | (20, 0, 0) | 同じ |
| `dispose` の後 | `disposed`（源の処分 1） | 空 | (10, 0, 0) | (20, 0, 0) | 解放 |

- `RuntimeError("injected")` と `KeyboardInterrupt()`、有効 UID 0 と 1000（`setpriv --reuid=1000 --regid=1000 --clear-groups`）の四通りで同じ出力（`repro_d105_uid{0,1000}.txt`）。
- 一回分の検証の枠が二回消費され、そのことは失敗の記録にも完了の報告にも現れない（`accounting_unresolved=False`。検証を通していないので `eligible_for_success` は False）。

## 4. 同じ種類の穴の一覧（手順 2）【実験・静的】

### 4.1 方法

道具：`/tmp/d107r/scripts/inventory.py`。操作ごとに、その操作の前の状態を作り、操作の呼び出しの間の**各行の事象**（D103 の `SWEPT`：owner のコード、`Budget._commit`、`OwnershipRegistry._commit`、源、組み立て）と**owner のコードの各命令**（`SyntheticOwner` の全関数と module の関数、入れ子のコードを含む）で一回中断し、同じ操作を一回やり直し、`dispose` を二回する。各資源の consumed＋held＋unresolved が、中断の無い基準（操作一回の後に `dispose` 二回）を超えるか、源の処分が二回以上なら「超過」。両方の例外、両 UID で同じ結果。

### 4.2 結果（凍結 D105 → 訂正の後、各欄は `RuntimeError` の数。`KeyboardInterrupt` も同じ）

| 操作（前の状態） | 行の点 | 行の超過 | 命令の点 | 命令の超過 | 判断 |
|---|---|---|---|---|---|
| `acquire`（UNACQUIRED） | 2200 | 0 → 0 | 1152 | 0 → 0 | 該当なし。`attempted` を最初に記録するので、やり直しは常に拒否される |
| `submit_for_verification(5, 10)`（RETAINED） | 422 | **14 → 0** | 230 | **37 → 0** | **C4-N1。直した** |
| `rescan`（RETAINED） | 400 | 2 → 2 | 152 | 14 → 14 | 判断に迷う。直さない（4.3）。D108 で訂正 |
| `rescan`（VERIFICATION_PENDING） | 432 | 2 → 2 | 152 | 14 → 14 | 同上 |
| `pass_verification` | 39 | 0 → 0 | 96 | 0 → 0 | 該当なし（会計なし） |
| `fail_verification` | 43 | 0 → 0 | 135 | 0 → 0 | 該当なし（会計なし） |
| `dispose`（検証済み） | 525 | 12 → 12 | 356 | 19 → 19 | 別の種類。直さない（4.4）。D108 で訂正 |

- `submit` の超過の点は、すべて `_submit` の遷移の行、`_transition`・`_commit` の中（`replace` で作る `_Life` の `__init__` を含む）で、`_Life` の代入の前。中断の後は RETAINED・失敗なしで、やり直しが二回目の消費をした。
- 訂正の後の `submit` の結果の内訳（行）：FAILED・記録あり・やり直し拒否 380 → 395、RETAINED・やり直し成功 39 → 25（訂正の後は全部が消費 0）、VERIFICATION_PENDING・やり直し拒否 3 → 2。命令：110 → 151、101 → 64、19 → 15。

### 4.3 `rescan`：仕事が終わった後の中断（直さない。13 章：約束どおりの消費と扱う）【D108 で訂正】

> **D108 による訂正**：この節は予算に余裕がある場合（`probe_other.py`）だけを読んでいた。予算に余裕が無いと（SCANS 3・予備 1）、同じ点でのやり直しは BudgetExceeded になり、検証の失敗（FAILED「mandatory rescan」）が記録される。つまり、会計の済んだ再走査が、二回目の消費か、誤った拒否のどちらかになる（P107-02）。「約束どおりの消費」という判断は、D108 で呼び出し元の鍵（案 R1）を入れて置き換えた：同じ鍵のやり直しは記録から答え、新しい鍵は新しい再走査。詳細と数は `docs/reviews/D108_P107_CLEANUP_RESCAN_LOCKEXIT.md` の 3.2・4.2・7.2。以下は D107 の時点の記述として残す。

- 約束（コードの docstring、`foundation.py` の `rescan`）：「A MANDATORY verification rescan of the retained copy. Its failure is a verification failure (FAILED), never forgotten.」 呼ぶたびに SCANS 1 と READ_BYTES（写しの大きさ）を消費する。D97 の試験 `test_a_failed_mandatory_rescan_persists_after_a_good_disposal` は二回の `rescan` を正当な使い方として扱い、二回目の予算の超過を FAILED として記録させる。D99 の文書 10 章の表：「必須の再走査、照合の割当：`prepare`＋`consume` を二つ（それぞれ一回の確定…）」。
- 超過の点：`_rescan` の `try` の終わりの命令（1337 行）、`rescan` の戻り（1328 行）、`_invocation` の `yield from ()`（1163・1166 行）、`_exclusive` の戻り（1152 行）。いずれも**二つの消費が終わった後**で、仕事は完了している。呼び出し元は例外を受け取るが、状態は変わらず失敗も記録されない（D103 の「仕事の後で応答を失う」と同じ型）。やり直しは二回目の再走査として消費する（SCANS 2→3、READ_BYTES 60→90、`probe_other.py`）。
- 二重の消費か：再走査の約束が「呼ぶたびに一回の再走査」なので、やり直しは約束どおりの二回目の再走査とも読める。一方、呼び出し元は「失った応答の前に再走査が会計されたか」を状態から区別できない（予算を読めば分かる）。仕事の前の中断（状態の検査の行）では何も消費しない。どちらと判断するかは仕様の決定で、**直さずに一覧に残す**。候補【提案】：再走査の回数を `_Life` に記録して報告する、または「応答を失った再走査は予算から分かる」と文書で約束する。

### 4.4 `dispose`：begin の後、UNCONFIRMED の記録の前の中断（別の種類なので直さない）【D108 で訂正】

> **D108 による訂正**：下の「やり直しは源を一回だけ処分し…DISPOSED」は、予算に余裕がある場合だけ正しい。SCANS の上限 2・掃除の予備 1 のように余裕が無いと、UNRESOLVED の最初の掃除の走査が予備を占め、以後の `dispose` はすべて BudgetExceeded で、源は永久に処分されない（取り残し、P107-01）。「安全側の振る舞い」という判断は誤りだった。D108 で案 A（`_dispose` の失敗の処理で、源が戻ったら 1、記録が NOT_ATTEMPTED なら 0、それ以外は None を `abandon` に渡す）を入れた。詳細と数は `docs/reviews/D108_P107_CLEANUP_RESCAN_LOCKEXIT.md` の 3.1・4.1・7.1。以下は D107 の時点の記述として残す。

- 点：`_dispose` の `budget.begin(handle)`（1431 行）の後、`self._commit(source_disposal=SourceDisposal.UNCONFIRMED)`（1432 行）の代入の前（`_commit`・`_Life.__init__` の中、`Budget._commit` の代入の後を含む）。
- 振る舞い（`probe_other.py`）：中断で `abandon(handle, None)` が掃除の走査を **UNRESOLVED** にし、`source_disposal` は NOT_ATTEMPTED、状態は CLEANUP_INCOMPLETE、失敗は記録される（`cleanup: …`）。やり直し（D101 の回復の経路）は源を一回だけ処分し、新しい掃除の走査を 1 精算する。結果は DISPOSED、源の処分 1、SCANS の掃除は UNRESOLVED 1＋SETTLED 1、`accounting_unresolved=True`（不適格のまま）。
- C4-N1 と違う点：(1) 失敗が記録され、黙った二重の消費ではない。(2) 最初の走査は「実際の量が分からない」として UNRESOLVED に保たれ、完了の報告が未精算を示す（fail closed、D99 の保守的な規則）。(3) やり直しは文書化された回復の経路。
- ただし、記録から「源は呼ばれていない」（NOT_ATTEMPTED）ことは分かるので、`abandon(handle, 0)` で精算できる可能性がある【提案】。これは D101 の処分の設計の変更で、D107 の範囲（検証の枠）の外なので直さない。

### 4.5 一覧の限界

- 一回の中断だけ。二回目の中断、C の水準の非同期の中断、プロセスの終了は含まない。
- 命令の掃引は owner のコードだけ。`Budget` の命令は submission についてだけ別に掃引した（7.3、8 章）。`OwnershipRegistry` の命令は掃引していない。
- 「超過」は会計の総量の比較で、資源ごとの意味（掃除の予約か仕事か）は 4.3・4.4 で個別に読んだ。

## 5. 訂正の方式と理由【静的】

```python
    def _submit(self, sqlite_units: object, temp_bytes: object) -> None:
        if self._life.state is not OwnerState.RETAINED:
            raise InvalidTransition(f"submit from {self._life.state.value}")
        try:
            units = _count(sqlite_units, "sqlite_units", minimum=1)
            temp = _count(temp_bytes, "temp_bytes", minimum=1)
            self._spend(Resource.SQLITE_UNITS, units)
            self._spend(Resource.TEMP_STORAGE_BYTES, temp)
            self._transition(OwnerState.VERIFICATION_PENDING)   # D107: inside the handler
        except BaseException as exc:
            self._fail_verification(f"verification allowance: {exc!r}")
            raise
```

- **選んだ方式：(b)**「未解決・失敗として記録され、やり直しは拒否され、回復の経路で扱える」。
- 中断の後の状態は次の三つに限られる（4.2 と 7 章の掃引で確かめた）：
  1. RETAINED・失敗なし：中断は `try` より前（状態の検査の行、門の頭）で、**何も消費していない**。やり直しは一回だけ消費する。
  2. FAILED・`verification=failed`・理由 `verification allowance: …`：中断は `try` の中のどこか。消費は 0、SQLITE_UNITS だけ（二つ目の前、D99 の保守的な規則）、または両方の一回分。やり直しは `submit from failed` で拒否され、予算に触れない。`dispose` が回復する。
  3. VERIFICATION_PENDING・失敗なし：仕事が完全に終わり、`_submit` から戻った後の門の尾での中断（D103 の「応答を失う」）。消費はちょうど一回分で、やり直しは `submit from verification_pending` で拒否される。
- 遷移の記録（`_Life` の代入）の直後、`_commit` の `return` の前の中断は 2 に入る：状態はすでに VERIFICATION_PENDING だが、`_fail_verification` が FAILED に移す（`_ALLOWED` が許す）。呼び出し元は成功を知らないので、記録された失敗にする（fail closed）。`acquire` が RETAINED の記録の後の中断を `during acquisition` として記録するのと同じ考え方。
- **(a) を選ばなかった理由**：(a) は「記録から枠は消費済みと分かり、やり直しは消費せずに遷移を完了する」。消費は `Budget` の確定、遷移は `_Life` の代入で、二つの確定点は一回の代入にまとめられない。消費済みの印を `_Life` に入れても、`Budget` の確定と印の代入の間に同じ隙間が残り、その隙間を閉じるのは結局失敗の処理の範囲（`try`）になる。`try` で覆えば (a) の印は要らず、(b) は D101 の原則（進捗を記録し、記録から回復し、確認していない副作用を繰り返さない）と、`acquire` の「一回の試み」の型にそのまま合う。変更も最小（1 行の移動）で、`_Life` の欄を増やさない。
- `_Life` を一回の代入で替える方式は変わらない（遷移も失敗も `_commit` の一回の代入）。

## 6. 会計の確定点の一覧（開発者の側）【静的】

> この表は実装した agent が foundation.py を読んで作った**開発者の側の一覧**で、Codex の独立の表（D104 の 40 の条件など）の代わりにはならない。

記号：`Budget` の確定は各 method の `self._commit(...)` の一回の代入（lock の中）。`OwnershipRegistry` の確定も同じ。owner の確定は `_commit` の `self._life = nxt`。

| 操作 | 順 | 確定点 | 種類 | 中断の後に記録から分かること |
|---|---|---|---|---|
| `acquire` | 1 | owner `_commit(attempted=True)` | owner | 試みは一回。以後のやり直しは拒否 |
| | 2 | registry `prepare_claim`（UNCOMMITTED の token） | claim の準備（何も登録しない） | 失敗なら FAILED、claim なし |
| | 3 | owner `_commit(claim=token)` | owner | token を先に保つ |
| | 4 | registry `commit_claim`（HELD） | **claim の登録** | 失敗は状態の照会で HELD か UNCOMMITTED かを決める。`DuplicateOwnership` なら `_commit(attempted=False, claim=None)` |
| | 5 | owner `_transition(ACQUIRING, identity)` | owner | （4 と 5 の間の中断は UNACQUIRED・attempted。`dispose` が回復） |
| | 6 | `_spend(INPUT_BYTES)`・`_spend(INVENTORY_ENTRIES)`・`_spend(SCANS, 1)`：各 `prepare`＋`consume` | **消費**（各一回の確定） | 失敗の処理が FAILED を記録 |
| | 7 | `WRITE_COPY_BYTES` の `prepare`＋`commit_reservation` | **予約** | 失敗は `abandon`（解放／精算／未精算） |
| | 8 | chunk ごとに `READ_BYTES` の `prepare`・`commit_reservation`・`begin`・`settle(実際)` | 予約→開始→**精算** | 読みの結果が不明なら UNRESOLVED |
| | 9 | 写しの `begin`・`settle(len)` | 開始→**精算** | 同上 |
| | 10 | owner `_transition(RETAINED, acquired, retained)` | owner | 失敗の処理の中。後の中断は `during acquisition` として記録 |
| `submit_for_verification` | 1 | `_spend(SQLITE_UNITS)` | **消費** | （D107）失敗の処理の中 |
| | 2 | `_spend(TEMP_STORAGE_BYTES)` | **消費** | 同上 |
| | 3 | owner `_transition(VERIFICATION_PENDING)` | owner | （D107）失敗の処理の中。前後の中断は FAILED |
| `rescan` | 1 | `_spend(SCANS, 1)` | **消費** | 失敗の処理が FAILED |
| | 2 | `_spend(READ_BYTES, len)` | **消費** | 同上。owner の確定は無い（4.3） |
| `pass_verification` | 1 | owner `_commit(verification=PASSED)` | owner | 会計なし |
| `fail_verification` | 1 | owner `_fail_verification`（FAILED） | owner | 会計なし |
| `dispose` | 1 | owner `_enter_disposal`（必要なら `_fail_work`、DISPOSING） | owner | |
| | 2 | `SCANS`（CLEANUP）の `prepare`＋`commit_reservation` | **予約**（掃除の予備） | 失敗は `abandon` |
| | 3 | registry `begin_disposal`（DISPOSING） | **claim の排他の権限** | 照会で DISPOSING なら再開 |
| | 4 | 掃除の走査の `begin` | 開始 | （3 と 5 の間の中断は 4.4） |
| | 5 | owner `_commit(source_disposal=UNCONFIRMED)` | owner（副作用の前の記録） | 以後、源の処分は繰り返さない |
| | 6 | `source.dispose()` の後 `settle(1)` | **精算** | |
| | 7 | owner `_commit(source_disposal=CONFIRMED)` | owner | |
| | 8 | registry `release`（RELEASED） | **claim の解放** | |
| | 9 | owner `_transition(DISPOSED, retained=None)` | owner | 失敗なら `_settle_failed_disposal` が DISPOSED か CLEANUP_INCOMPLETE を導く |

## 7. 試験と掃引【実験】

### 7.1 新しい試験（`test_d107_c6_verification_allowance.py`、10）

| 試験 | 数 | 内容 |
|---|---|---|
| `test_c4_n1_an_interrupted_submission_never_consumes_the_allowance_twice` | 2（exc・interrupt） | 元の再現。中断の後 FAILED・`verification=failed`・理由の記録・消費 5/10・同じ token で HELD。やり直しは `submit from failed` で拒否、消費は 5/10 のまま。`dispose` で DISPOSED、源の処分 1、未精算なし、不適格 |
| `test_an_interruption_after_the_pending_commit_is_recorded_and_not_repeated` | 2 | `_commit` の代入の直後（`return` の行）の中断：FAILED、消費は一回分、やり直しは拒否、回復で処分 1 |
| `test_a_clean_submission_still_consumes_once_and_completes` | 1 | 中断なし：VERIFICATION_PENDING、二回目は拒否、検証を通して処分すれば適格 |
| `test_an_interruption_anywhere_in_the_submission_consumes_at_most_once` | 4（行・命令×exc・interrupt） | 7.2 の掃引 |
| `test_the_sweeps_reach_every_line_of_the_submission` | 1 | 掃引が `_submit` の消費・遷移の行と `Budget._commit` を通ることの確認 |

- 赤（凍結した D105 の `foundation.py` に、この試験のファイルだけを加えた木、`/tmp/d107r/red`）：**8 failed、2 passed**。失敗：元の再現 2（RETAINED のまま）、代入の直後 2（VERIFICATION_PENDING のまま）、掃引 4（行の掃引は 56 の違反の文、命令の掃引は 376 の違反の文）。通ったのは中断なしの試験と、掃引の到達の確認（どちらも訂正の前でも成り立つ性質）。
- 訂正の後：10 passed。C6 の 7 ファイルで 649 passed（D105 の 639 に新しい 10）。
- 既存の試験は一つも変えていない（D97・D99・D101・D103・D105 の試験はそのまま通る）。

### 7.2 submission の掃引（中断→やり直し→回復）

神託（`_interrupted_submission`）：中断の後、RETAINED なら消費 0・失敗なし／FAILED なら理由の記録と `verification=failed`／VERIFICATION_PENDING なら消費はちょうど一回分。やり直しは RETAINED からだけ成功し、他は `InvalidTransition`。やり直しの後、各資源は 0 か一回分で、一回分に満たなければ失敗が記録されている。D103 の回復の神託（終わった呼び出しが門を持たない、`dispose` 二回で終端、取り残しなし）。回復は会計を変えない。源の処分は高々一回。

| 監視 | 点 | 凍結 D105 の違反の点 | 訂正の後の違反の点 |
|---|---|---|---|
| 行（D103 の `SWEPT`、`Budget._commit`・`OwnershipRegistry._commit` を含む） | 422 | 14（`RuntimeError`）／14（`KeyboardInterrupt`） | 0／0 |
| owner の全命令（D103 の `OWNER_CODES`） | 3290 | 94／94 | 0／0 |

- 凍結 D105 の違反の内容は全部同じ型：「RETAINED で消費あり」→やり直しで SQLITE_UNITS 10・TEMP_STORAGE_BYTES 20。
- 両 UID で同じ（`sweep_{final,d105}_uid{0,1000}.txt`）。

### 7.3 `Budget` の命令の掃引（lock を考慮した版、`budget_sweep.py`）

| | 点 | lock が残る点 | 神託を走らせた点 | 違反の点 |
|---|---|---|---|---|
| 訂正の後 UID 0 | 484 | 18／18 | 466／466 | 0／0 |
| 訂正の後 UID 1000 | 484 | 18／18 | 466／466 | 0／0 |
| 凍結 D105 UID 0 | 484 | 18／18 | 466／466 | 0／0 |
| 凍結 D105 UID 1000 | 484 | 18／18 | 466／466 | 0／0 |

lock が残る 18 点は 8 章。その点では神託を走らせない（走らせると停止する）。凍結 D105 でも違反が 0 なのは、C4-N1 の隙間が owner の命令（二つ目の `_spend` から戻った後、遷移の前）にあり、`Budget` の命令の中には無いため。この掃引は C4-N1 の検出には使えず、`Budget` の中の中断が二重の消費を起こさないことの確認として載せる。

### 7.4 D105 の振る舞いの保存

- D105 の 30 の組の表（`matrix_d105.py`、D105 の `/tmp/d105r/matrix.py` の写し）：訂正の後の出力は、凍結した D101 の出力と両 UID でバイト単位で同一。
- D105 の試験（55）、D103（206）、D101、D99、D97、C6 の基礎の試験は、変えずにすべて通る。

## 8. 新しい発見：`Budget` の lock が残る点（範囲外、変えていない）【実験】

- 点：`Budget.prepare`（511 行、`with self._lock:`）の正常な出口の `SWAP`・`LOAD_CONST`×3・`CALL`（`__exit__(None, None, None)` の呼び出し）と、`Budget.consume`（593 行）の `LOAD_CONST`×3・`CALL`。submission の二つの `_spend` でそれぞれ 9 点、計 18 点。両方の例外で同じ。
- 振る舞い：`with` 文の本体が終わり、`__exit__` を呼ぶ前の命令は例外の表の保護の外にある（CPython 3.12）。そこで中断すると lock は解放されない。`prepare` の点では呼び出しは戻るが（submission は FAILED を記録）、その `Budget` の以後の操作（`dispose` の掃除の予約など）は永久に待つ。`consume` の点では `_spend` の失敗の処理の `abandon` が同じ lock を待ち、**呼び出しそのものが戻らない**（5 秒の制限で検出）。
- 範囲：`Budget` の中で、C4-N1 の訂正とは関係しない（D105 にも同じく在る）。D107 の指示（`Budget` の変更が必要なら止めて報告）に従い、変えていない。C4-N1 の訂正には `Budget` の変更は要らない。
- `OwnershipRegistry` も `with self._lock:` を使うので、同じ型の点があると考えられる【静的、未確認】。D103 の門は lock を使わない（`dict.setdefault`）ので該当しない。
- これまでの掃引で見つからなかった理由：D99・D101・D103 の掃引は `Budget` を行（`Budget._commit` だけ）で監視し、命令の掃引は門と owner のコードだけだった。
- 候補【提案】：(1) 単一の中断の型の主張から「`Budget`・registry の lock の出入りの命令」を明示的に除く（D103 の「C の水準の非同期の中断は主張しない」と同じ扱い）、(2) `Budget` の確定を門と同じく lock を使わない一回の原子的な代入にする、(3) 製品では lock の代わりに単一の所有者の thread に限る。どれを選ぶかは D106 とオーナーの判断。

## 9. 実装した agent 自身の挑戦（独立の審査ではない）【実験】

| # | 問い | 結果 |
|---|---|---|
| C1 | 遷移の記録の後、`_commit` の `return` の前の中断で、成功した submission を失敗にするのは正しいか | 呼び出し元は成功を知らない。FAILED にすると枠は一回分のまま、やり直しは拒否、回復できる。VERIFICATION_PENDING のまま残す案（N6）は、同じ点で記録の無い「応答を失った」状態を作る。D107 は fail closed を選び、専用の試験で固定した（N6 は掃引では検出されない。掃引の神託は門の尾の「応答を失う」を許すため） |
| C2 | 門の尾（`_submit` から戻った後）の中断は VERIFICATION_PENDING・失敗なしで残る。C1 と一貫するか | 一貫しない点として開示する。門の尾は D103 が「仕事の後で応答を失う」として認めた型で、全操作に共通。submit ではやり直しが拒否されるので、枠は一回分のまま（掃引で確かめた） |
| C3 | 二つ目の消費の前の中断で、SQLITE_UNITS だけが消費されて残るのは「ちょうど一回分」か | 一回分を超えない。FAILED として記録される。D99 の「二つ目の拒否で一つ目は残る＝保守的」の規則のまま。神託は「各資源 0 か一回分、満たないなら記録あり」で確かめた |
| C4 | `_fail_verification` の中で二度目の中断が起きたら | 主張しない（一回の中断の型） |
| C5 | 遷移を `try` の中に入れたことで、`_transition` の `InvalidTransition`（状態の検査の失敗）が検証の失敗として記録されないか | 門が排他を保つので、状態の検査（RETAINED）と遷移の間に状態は変わらない。変わったなら FAILED として記録され、fail closed |
| C6 | D105 の 30 の組の `submit:clock` の行は変わらないか | 時計の失敗は `_spend` の中で、もともと `try` の中。30 の組は D101 と同一（7.4） |
| C7 | 既存の掃引（D103 の行・門の命令）の点の数と結果は変わるか | C6 の全試験が通る。D103 の parametrize の数は変わらない（C6 の総数は 639＋10） |
| C8 | `Budget` の命令の掃引で停止が起きた | 8 章。範囲外として報告 |

## 10. 回帰と変異の結果【実験】

### 10.1 環境

Python 3.12.3、Linux。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot PYTHONPATH=/tmp/d81-nonroot`、UID 0 は root（`uv run --offline`）。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。各試験の行に有効 UID を出す plugin（`euidplug`）で実際の UID を確かめた。

### 10.2 集合の定義と命令（全文）

UID 1000 の命令（`nonroot.sh`、`<worktree>` は `/home/user/wt-a` または `/home/user/wt-b`、`<files>` は下の一覧）：

```bash
cd <worktree>
setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot PYTHONPATH=/tmp/d81-nonroot \
  <worktree>/.venv/bin/python -B -m pytest -q -s -p no:cacheprovider -p euidplug \
  -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning \
  <files>
```

UID 0 の命令（`root.sh`）：

```bash
cd <worktree>
PYTHONPATH=/tmp/d81-nonroot uv run --offline python -B -m pytest -q -s -p no:cacheprovider -p euidplug \
  -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning \
  <files>
```

D80（B だけ、両 UID、上の命令の `<files>` の代わりに）：

```bash
tests/unit/test_d76_b_corrections.py tests/unit/test_d74_b_lifecycle_formal.py -k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"
```

`/tmp/d81-nonroot/euidplug.py`（診断だけの plugin、全文）：

```python
"""Diagnostic: record the effective UID at session start and for every test."""
import os
import pytest

def pytest_sessionstart(session):
    print(f"\nSESSION euid={os.geteuid()} uid={os.getuid()} egid={os.getegid()}")

@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    print(f"\nEUID {os.geteuid()} {item.nodeid}")
    yield
```

集合 A（`/home/user/wt-a`、51 ファイル）：

```text
tests/unit/test_d34_unit_stop_settings.py
tests/unit/test_d59_diagnostic_and_transition.py
tests/unit/test_d59_supervisor_timing.py
tests/unit/test_d61_corrections_a.py
tests/unit/test_d63_corrections_a.py
tests/unit/test_d63_corrections_b.py
tests/unit/test_d65_corrections_a.py
tests/unit/test_d65_corrections_b.py
tests/unit/test_d70_a_independent.py
tests/unit/test_d72_a_formal.py
tests/unit/test_d76_a_shared.py
tests/unit/test_d81_a_shared.py
tests/unit/test_d83_a_related.py
tests/unit/test_d83_a_shared.py
tests/unit/test_d85_a_diag.py
tests/unit/test_d85_a_inventory.py
tests/unit/test_d85_a_use.py
tests/unit/test_d87_a_lease.py
tests/unit/test_d89_a_disposal.py
tests/unit/test_d89_b_record_bytes.py
tests/unit/test_d89_c_diagnostic_bytes.py
tests/unit/test_d91_a_line_limits.py
tests/unit/test_d91_b_disposal_completion.py
tests/unit/test_d91_c_diagnostic_inputs.py
tests/unit/test_d91_d_read_at.py
tests/unit/test_d91_e_lock_at.py
tests/unit/test_d93_a_population.py
tests/unit/test_d93_b_lock_transfer.py
tests/unit/test_d93_c_released_lock.py
tests/unit/test_d93_d_read_close.py
tests/unit/test_d93_e_verified_snapshot.py
tests/unit/test_event_versions.py
tests/unit/test_import_contracts.py
tests/unit/test_journal_identity.py
tests/unit/test_journal_processes.py
tests/unit/test_journal_streaming_checks.py
tests/unit/test_sqlite_journal.py
tests/unit/test_sr01_deadline_supervisor.py
tests/unit/test_wp10_fixes.py
tests/unit/test_wp12_recovery.py
tests/unit/test_d95_c5_ownership.py
tests/unit/test_budget_ledger.py
tests/unit/test_permits.py
tests/prototypes/c6_foundation/test_c6_foundation.py
tests/unit/test_d97_c5_cleanup.py
tests/prototypes/c6_foundation/test_d97_c6_corrections.py
tests/prototypes/c6_foundation/test_d99_c6_interruption.py
tests/prototypes/c6_foundation/test_d101_c6_owner_lifecycle.py
tests/prototypes/c6_foundation/test_d103_c6_exclusive_gate.py
tests/prototypes/c6_foundation/test_d105_c6_exception_propagation.py
tests/prototypes/c6_foundation/test_d107_c6_verification_allowance.py
```

集合 B（`/home/user/wt-b`、61 ファイル）：

```text
tests/unit/test_d34_unit_stop_settings.py
tests/unit/test_d59_diagnostic_and_transition.py
tests/unit/test_d59_supervisor_timing.py
tests/unit/test_d61_corrections_a.py
tests/unit/test_d63_corrections_a.py
tests/unit/test_d63_corrections_b.py
tests/unit/test_d65_corrections_a.py
tests/unit/test_d65_corrections_b.py
tests/unit/test_d70_a_independent.py
tests/unit/test_d70_b_export.py
tests/unit/test_d70_b_scenarios.py
tests/unit/test_d72_a_formal.py
tests/unit/test_d72_b_lifecycle.py
tests/unit/test_d74_b_lifecycle_formal.py
tests/unit/test_d76_a_shared.py
tests/unit/test_d76_b_corrections.py
tests/unit/test_d81_a_shared.py
tests/unit/test_d81_b_real_replay.py
tests/unit/test_d83_a_related.py
tests/unit/test_d83_a_shared.py
tests/unit/test_d83_b_real_replay.py
tests/unit/test_d85_a_diag.py
tests/unit/test_d85_a_inventory.py
tests/unit/test_d85_a_use.py
tests/unit/test_d85_b_diag_codec.py
tests/unit/test_d85_b_real_replay.py
tests/unit/test_d87_a_lease.py
tests/unit/test_d87_b_lease_real_replay.py
tests/unit/test_d89_a_disposal.py
tests/unit/test_d89_b_record_bytes.py
tests/unit/test_d89_c_diagnostic_bytes.py
tests/unit/test_d91_a_line_limits.py
tests/unit/test_d91_b_disposal_completion.py
tests/unit/test_d91_c_diagnostic_inputs.py
tests/unit/test_d91_d_read_at.py
tests/unit/test_d91_e_lock_at.py
tests/unit/test_d93_a_population.py
tests/unit/test_d93_b_lock_transfer.py
tests/unit/test_d93_c_released_lock.py
tests/unit/test_d93_d_read_close.py
tests/unit/test_d93_e_verified_snapshot.py
tests/unit/test_event_versions.py
tests/unit/test_import_contracts.py
tests/unit/test_journal_identity.py
tests/unit/test_journal_processes.py
tests/unit/test_journal_streaming_checks.py
tests/unit/test_sqlite_journal.py
tests/unit/test_sr01_deadline_supervisor.py
tests/unit/test_wp10_fixes.py
tests/unit/test_wp12_recovery.py
tests/unit/test_d95_c5_ownership.py
tests/unit/test_budget_ledger.py
tests/unit/test_permits.py
tests/prototypes/c6_foundation/test_c6_foundation.py
tests/unit/test_d97_c5_cleanup.py
tests/prototypes/c6_foundation/test_d97_c6_corrections.py
tests/prototypes/c6_foundation/test_d99_c6_interruption.py
tests/prototypes/c6_foundation/test_d101_c6_owner_lifecycle.py
tests/prototypes/c6_foundation/test_d103_c6_exclusive_gate.py
tests/prototypes/c6_foundation/test_d105_c6_exception_propagation.py
tests/prototypes/c6_foundation/test_d107_c6_verification_allowance.py
```

- D105 の集合（`runall.sh` の `a_set.txt`・`b_set.txt`）から重複を除き（同じファイルが二度書かれていた 12 件。pytest は重複を一回だけ集めるので数は変わらない）、D107 の試験のファイルを加えた。
- この集合は D99 以来の「関連する集合」（C6-A、C5、descriptor、diagnostic、lease、evidence、SQLite、budget の互換など）で、リポジトリの全試験（181 ファイル）ではない。全試験の実行は CI の範囲で、起動していない。

### 10.3 結果

開始 2026-12-05T15:56:32Z、終了 2026-12-05T16:06:47Z（`runall107.sh`、出力は `runs/`）。

| 実行 | ファイル | 結果 | 有効 UID の確認 |
|---|---|---|---|
| A・UID 1000 | 51 | 1893 passed in 126.99s (0:02:06) | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 1893 件すべて EUID 1000 |
| A・UID 0 | 51 | 1893 passed in 135.69s (0:02:15) | `SESSION euid=0 uid=0 egid=0`・各試験の行 1893 件すべて EUID 0 |
| B・UID 1000 | 61 | 2016 passed in 163.50s (0:02:43) | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 2016 件すべて EUID 1000 |
| B・UID 0 | 61 | 2016 passed in 161.65s (0:02:41) | `SESSION euid=0 uid=0 egid=0`・各試験の行 2016 件すべて EUID 0 |
| B D80・UID 1000 | 2 | 2 passed, 34 deselected in 1.44s | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 2 件すべて EUID 1000 |
| B D80・UID 0 | 2 | 2 passed, 34 deselected in 1.39s | `SESSION euid=0 uid=0 egid=0`・各試験の行 2 件すべて EUID 0 |

- 数は D105 の A 1883・B 2006 に D107 の試験 10 を足したものと一致する。

### 10.4 D107 の変異（各一か所、`_submit`、C6 の 7 ファイル、試験の後にバイト単位で復元を確認、`m_d107.txt`）

| 変異 | 結果 | 検出した試験 | 検出の種類 |
|---|---|---|---|
| N1 遷移を `try` の外に戻す（D105 の形） | 8 failed | 元の再現 2、代入の直後 2、掃引 4 | 振る舞い |
| N2 消費済みの記録（FAILED）を読まない：記録された失敗の後のやり直しを受け入れる | 8 failed | 同上 | 振る舞い |
| N3 やり直しで再び消費する（その後で拒否） | 8 failed | 同上 | 振る舞い |
| N4 失敗を記録しない（理由なしで FAILED） | 11 failed | D105 の表の `submit:clock` 5、元の再現 2、掃引 4 | 振る舞い |
| N4b 何も記録しない（中断された owner をそのまま残す） | 14 failed | C6 の基礎の試験の予算の超過 1、D105 の表 5、元の再現 2、代入の直後 2、掃引 4 | 振る舞い |
| N5 普通の例外だけを扱う（中断を記録しない） | 5 failed | D105 の表の `interrupt` 1、元の再現・代入の直後・掃引の `interrupt` 4 | 振る舞い |
| N6 遷移の記録の後の中断を記録しない | 2 failed | 代入の直後 2（掃引は検出しない、9 章 C1） | 振る舞い |

- 最初の実行（`m_d107_pre.txt`）は、変異の木（`mutwt`）に整形と型の注釈だけが違う前の版の試験のファイルが入っていた。最終の試験のファイルを入れて再実行し（`m_d107.txt`）、七つの変異の失敗した試験の一覧は前の実行と一致した。上の表は最終の版の結果。

### 10.5 D105 の変異の再実行（D107 の上で、C6 の 7 ファイル、`m_d105.txt`・`m_ports105.txt`）

| 変異 | 結果 |
|---|---|
| M1 PEP 479 を戻す（生成器の中で `StopIteration` を再び送出） | 26 failed |
| M2 同一でない等価な新しい `StopIteration` を送出 | 25 failed |
| M3 `StopIteration` が原因のすべての `RuntimeError` をほどく | 28 failed |
| M3b M3 で元の連鎖の欄を保つ | 16 failed |
| M4 例外の伝播の間、呼び出しを中断したまま残す | 24 failed |
| M5 操作の `StopIteration` を捨てる（普通の戻り） | 26 failed |
| M6 運ばれる例外が包みの frame に参照されたまま残る | 1 failed |
| G2'（D103 の G2 の移植、早すぎる解放） | 13 failed |
| H1'（D103 の H1 の移植、module の関数の lock と `finally`） | 35 failed |

- すべて振る舞いで検出。数は D105 の記録と同じ（H1' だけ 31 → 35。D107 の掃引の試験 4 が加わったため）。

### 10.6 既存の変異の再実行（D107 の上で、C6 の 7 ファイル、`m_*.txt`）

| 集合 | 検出 | 適用されない | 説明 |
|---|---|---|---|
| D103 の G1〜G8（`mut_d103`、`m_g.txt`） | 7 | 1 | G1 は C6 の全体では module の収集の誤り（4 errors、診断だけ）。振る舞いは三つのファイル（C6 の基礎・D97・D99）で 144 failed（`m_g1.txt`）。G2 は D105 と同じく文字列が無い → G2'（10.5）。G6 は 54 failed（D107 の掃引の試験 4 を含む） |
| D103 の挑戦の H1〜H3（`mut_d103_ch`、`m_h.txt`） | 2 | 1 | H2 3 failed、H3 11 failed。H1 → H1'（10.5） |
| D101（`mut_d101`、`m_d101.txt`） | 10 | 4 | N6・N7・N11・N12 は D103・D105 と同じく適用されない。同じ意味は G 系と `mut_d101b`・移植が検出 |
| D101 の訂正版（`mut_d101b`、`m_d101b.txt`） | 2 | 0 | N11 4 failed、N12 8 failed |
| D101 の移植（`mut_ports`、`m_d101ports.txt`） | 4 | 0 | |
| D99（`mut_c6`、`m_c6.txt`） | 10 | 2 | M3・M8c は D101 から適用されない（N2・N12 に移植済み、上で検出） |
| D97 由来（`mut_c6_d97`、`m_c6d97.txt`） | 11 | 0 | |

- 生き残った変異は 0。適用されない 8 は D105 の記録と同じ理由・同じ移植で覆われている。
- 全部の実行の後、`foundation.py` は元とバイト単位で同一（`m_done.txt`）。

### 10.7 静的検査（両 branch、実装のコミットの上で、`static_{a,b}.txt`・`scan_*.txt`）

| 検査 | A | B |
|---|---|---|
| `ruff format --check .` | 379 files already formatted | 426 files already formatted |
| `ruff check .` | All checks passed | All checks passed |
| `mypy` | no issues in 379 source files | no issues in 426 source files |
| `PYTHONPATH=src lint-imports` | 10 kept, 0 broken | 10 kept, 0 broken |
| `python tools/secret_scan.py --mode index` | rc 0 | rc 0 |
| `python tools/secret_scan.py --mode commit --rev <実装のコミット>` | rc 0 | rc 0 |

- ruff・mypy・lint-imports は `wt-a` の固定した venv（`uv.lock` の版）の実行ファイルを直接、各 branch の作業ツリーで呼んだ。文書のコミットの後にも index と commit の走査をかける（報告に記す）。

## 11. 両 branch の一致【実験】

- 実装のコミットは A（`2aea079`）で作り、B に `cherry-pick -x` で適用した（`7eeacbe`）。patch-id は両方 `87df666a12338b127a604b43db42a9a88f09187d`。変更した二つのファイルは両 branch でバイト単位で同一。
- 文書のコミット：この文書は両 branch で同じファイル、STATUS だけ branch ごと。

## 12. 保護された経路の確認【静的・実験】

| ファイル | コミット | 範囲 |
|---|---|---|
| `tests/prototypes/c6_foundation/foundation.py` | 実装 | `SyntheticOwner._submit` だけ（遷移の行の移動と docstring） |
| `tests/prototypes/c6_foundation/test_d107_c6_verification_allowance.py`（新規） | 実装 | D107 の試験 |
| `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md`（新規） | 文書 | この文書 |
| `docs/STATUS.md` | 文書 | branch ごとの状態 |
| `tests/prototypes/c6_foundation/foundation.py` | P106 の実装 | `SyntheticOwner._exclusive` だけ（16.2） |
| `tests/prototypes/c6_foundation/test_d107_c6_exception_chain.py`（新規） | P106 の実装 | P106-02 の試験 |

- 起点から実装のコミットまでの差分は上の二つのファイルだけ（`git diff --stat`、両 branch）。`src/`、`pyproject.toml`、`uv.lock`、`.github/` の差分は 0 バイト。
- `foundation.py` を AST で比べ（`ast_diff.py`）、変わった定義は `SyntheticOwner` の中の `_submit` だけ。`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation` は同一。
- していないこと：製品のコード・C1〜C5・`Budget`・`OwnershipRegistry`・門の変更、C6-B の着手、依存関係・CI・gate の変更、他の branch・P0/P1 の資料への接触、C05 の他の指摘の中身の修正、特権の試験、E-5・E-6・validation・holdout、実のモデルの API の呼び出し、外部の VM、有料の操作、deploy、subagent

## 13. 残る限界と、合同の審査で見てほしい点

1. 一回の中断の型だけを主張する。二回目の中断、C の水準の非同期の中断、interpreter の侵害、プロセスの終了、free-threaded の CPython は主張しない。
2. **`Budget`・`OwnershipRegistry` の lock の出口の中断【D108 で扱った：案 L1。CPython 3.12.3 の通常の実行では signal も非同期の例外も窓に届かないことを静的に試験。計測でだけ届く】**：`with self._lock:` の正常な出口で `__exit__` を呼ぶ前に中断すると lock が残り、`consume` の点では `abandon` が同じ lock を待って停止する（8 章の 18 点）。内部の点検 P106-03（16 点）と同じ種類で、別々に二度見つかった。**直していない**。Codex の判断を待つ。C6-A の「一回の中断で取り残さない」の主張は、この点を除いた範囲でだけ成り立つ。
3. **`rescan` の尾（4.3）【D108 で訂正：案 R1】**：仕事が終わった後の中断のやり直しは、実際にもう一度写しを走査する（SCANS と READ_BYTES の消費は二回目の走査の実際の仕事に対応する）。約束は「呼ぶたびに一回の必須の再走査を消費する」なので、追加の消費は**約束どおり**と扱う（D107 の続きの指示）。理由：やり直しは黙った二重の会計ではなく二回目の走査そのもので、予算は実際の仕事を表す。呼び出し元は予算を読めば何回走査したかが分かる。この扱いが会計の条件と矛盾しないことは、Codex の会計表（D104 の 40 の条件）で確認されることを前提とする（この session には表が無く、未確認の項目）。
4. **`dispose` の掃除の走査の未精算（4.4）【D108 で訂正：予算に余裕が無いと取り残しになる。案 A】**：begin の後、UNCONFIRMED の記録の前の中断では、最初の掃除の走査が UNRESOLVED のまま残り、完了の報告に `accounting_unresolved=True` が立つ（不適格のまま）。失敗は記録され、やり直しの処分は一回。実際の量が分からないものを精算しない**安全側の振る舞い**として残す（`abandon(handle, 0)` の候補は採らない）。
5. 門の尾の中断（VERIFICATION_PENDING・失敗なし）と、`_commit` の代入の直後の中断（FAILED）の扱いが違う（9 章 C2）。
6. F5（終わった generator の枠が持ち主の寿命の間増え続ける）は開示のまま。製品の資源の保証はしない。
7. D104 の 40 の会計の条件の表はこの session に無く、未確認の項目。6 章の表は開発者の側の一覧で、その代わりではない。
8. 開発者の試験と自分の挑戦は独立の受け入れではない。

## 14. D106 の合同の審査（D105＋D107）の要件の提案【提案】

1. 凍結した D105（`f01a86f`／`0f492af`）で、3 章の C4-N1 の再現（両方の例外、両 UID）を独立に繰り返し、D107 の head で再現しないことを確かめる。
2. 5 章の訂正をコードから独立に読み、方式 (b) の三つの状態（RETAINED・消費 0／FAILED・記録あり／VERIFICATION_PENDING・一回分）以外が起きないこと、`_commit` の代入の直後の扱い（FAILED）が受け入れられるかを判断する。
3. 4 章の一覧を独立の道具で繰り返し、特に 4.3（`rescan` の尾のやり直し）を二重の消費とみなすか、4.4（`abandon(handle, 0)` の候補）を要件にするかを判断する。
4. 8 章の `Budget` の lock の出口の点を独立に確かめ、`OwnershipRegistry` の同じ点を調べ、8 章の三つの候補から方針を決める。
5. 6 章の確定点の一覧を、D104 の 40 の条件の表を持つ審査者が独立の表と突き合わせる。
6. D105 の要件（D105 の文書 13 章）を合わせて審査する：30 の組、例外の受け渡しの掃引、F5、C9。
7. 10.2 の集合と命令で、両 branch の回帰を両 UID で繰り返す（この文書の命令だけで再現できるかも確かめる）。
8. 変異（10 章）を独立に選び、振る舞いの assertion で検出されることを確かめる。特に遷移を `try` の外に戻す変異、記録を読まない変異、やり直しで再び消費する変異、失敗を記録しない変異。
9. 回帰の集合がリポジトリの全試験ではないこと（10.2）を受け入れるか、全試験の実行（CI）を求めるかを判断する。
10. 16 章の P106-01 の訂正（終わった invocation への `throw`）が CPython の保証として十分か、連鎖の表（108 行）と試験を独立に繰り返して確かめ、M5x を訂正の後の等価な変異として扱うか、経路（traceback）の試験での検出を受け入れるかを判断する。

## 15. 支出の確認

実の API の費用は **$0**。有料の API、有料の操作、外部の課金の仕組みは使っていない。CI も起動していない。push は、この文書のコミットの後に、16 章の確認がすべて通った場合だけ、D107 の続きの指示の許可で A・B へ通常 push する（結果は報告に記す）。

状態（変わらない）：C6-A は審査待ちの合成の試作で**未受入**（D105・D107 の訂正は D106 の合同の審査待ち）。C6-B〜G は未実装。Phase 2 は 9/15。Phase 3A の正式な実装は未許可。許可された支出は $0。

## 16. P106-01・P106-02 の訂正（D107 の続き）【実験・静的】

D105 の内部の事前点検（P106）の 2 件を、D107 の文書のコミット（A `f406161`・B `661cd02`）の上に追加のコミットとして訂正した。C4-N1 の訂正（方式 (b)）とは別のコミット・別の試験のファイルで、C4-N1 の訂正は変えていない。オーナーの指示により、この訂正に限って `_exclusive`・`_invocation` の変更が許可された（変えたのは `_exclusive` だけ）。`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running` は変えていない。

### 16.1 P106-01 の再現（凍結 D107 と凍結 D101 の比較）

- 道具：`chain.py`。境界 6（`read_chunk`・`assembler`・`on_tick`・`clock@submit`・`clock@rescan`・`source.dispose`）×例外の種類 9×呼び出し元の状態 2（何も処理していない／別の例外 `sentinel` を処理中）＝108 行。呼び出し元が受け取る例外の同一性・型・args・`__cause__`・`__context__`・`__suppress_context__` を、試験が作った物の名前（`err`・`inner`・`cause`・`sentinel`）で三段まで書き出し、`inner.__context__` も書く。
- 例外の種類：自分の `except` の中で投げた `StopIteration`（`__context__ = inner`）、その部分型、`raise … from inner`、`raise … from None`、原因が `StopIteration` の本物の `RuntimeError`（`__context__ = inner`）、普通の `RuntimeError`（`__context__ = inner`）、文脈の無い `StopIteration`・`RuntimeError`・`KeyboardInterrupt`。
- 結果（`chain_{d101,d107}_uid{0,1000}.txt`）：凍結 D107 は凍結 D101 と **20 行**違う。違うのは、`__context__` を既に持つ `StopIteration` の 4 種類（`stop-ctx`・`substop-ctx`・`stop-from`・`stop-from-none`）×境界 5（`source.dispose` は D101 から普通の例外を記録して投げないので対象外）で、呼び出し元が `sentinel` を処理中の行だけ。凍結 D107 では受け取る例外の `__context__` が `inner` ではなく `sentinel` になり、`inner` は連鎖から失われる（`inner.__context__ = sentinel` は D101 と同じ）。`stop-from` では `__cause__ = inner` は残るが `__context__` が `sentinel` に変わる。`RuntimeError` と `KeyboardInterrupt` の行は同一（`stopped` を通らないため）。両 UID で同じ。
- 原因【静的】：`_exclusive` の `raise stopped.pop()`。明示の `raise` は、処理中の例外（呼び出し元の `sentinel`。`sys.exc_info()` は呼び出しを越えて見える）が在れば暗黙の連鎖で `__context__` をそれに置き換える（`__context__` が既に在っても上書きする）。点検者の分析と一致する。同じ処理は、処理中の例外の連鎖の中に投げる例外が在るとき、循環を避けるためにその連鎖を切る。D101 では操作の例外は呼び出し元の stack をそのまま上がり、誰も投げ直さないので、どちらも起きなかった。

### 16.2 P106-01 の訂正

```python
        if stopped:
            # the operation's own instance, chain untouched; no frame keeps it (no cycle)
            invocation.throw(stopped.pop())
            raise AssertionError("a finished owner invocation resumed")
```

- 方法：運んだ `StopIteration` を、**終わった invocation の generator に `throw` する**。終わった generator には走る frame が無いので、interpreter は渡された例外をそのまま復元して返し（CPython 3.12：`gen.throw` は `PyErr_Restore` で例外を戻し、完了した generator はそれを誤りとしてそのまま返す。暗黙の連鎖をする `_PyErr_SetObject` を通らない。PEP 479 の変換は generator の frame の中の処理なので、走らない frame では起きない）、例外は `_exclusive` から上がる。同一性・型・args・`__cause__`・`__context__`・`__suppress_context__` は操作が投げたときのまま。処理中の例外の連鎖も切られない。
- D105 の性質の保存：(1) 門は例外が上がる前に空いている（generator は `throw` の前に終わっている、`_running` は frame で判定）。(2) 参照の循環が無い：例外は `pop()` の戻り値として評価の stack にだけ在り、`throw` の呼び出しが失敗すると stack は片付けられる。`_exclusive` の frame の局所変数（`cell`・`stopped`（空）・`invocation`（frame の無い generator））は例外を持たない。(3) 本物の `RuntimeError` を解かない：`StopIteration` 以外は従来どおり invocation から直接上がる（経路は変えていない）。
- `throw` が万一戻った場合（終わった generator が値を返すことは無い）は `AssertionError` で失敗する（fail closed）。
- 選ばなかった方法：`raise` の後に `__context__` を `finally` で書き戻す方法は、局所変数が例外を持ち（循環）、`finally` の分だけ中断の点が増え、処理中の例外の連鎖が切られる場合を戻せない。変異 P1b（16.4）がこの部分的な修理の形で、検出される。
- 中断の点：`throw` の行の命令は、D105 の `raise stopped.pop()` と同じく「`pop` の後、例外が上がる前」に一回の中断が入ると、中断の例外が `StopIteration` の代わりに上がる（門は空いている）。D105 と同じ型で、増えていない。

### 16.3 P106-02 の試験（`test_d107_c6_exception_chain.py`、192）

- (1)(2) `test_the_propagated_chain_is_the_frozen_d101_chain`（90）：境界 5×種類 9×呼び出し元の状態 2。受け取る例外が同じ物であること、型・args（同じ tuple）・`__cause__`・`__context__`・`__suppress_context__` が期待どおり（D101 と同じ）であること、`inner` の連鎖、`cause` の連鎖、呼び出し元の `sentinel` の連鎖が変わらないこと、門が空いていることを確かめる。指示の (1)（`__context__` を既に持つ `StopIteration` を、呼び出し元が別の例外を処理中に投げる）と (2)（本物の `RuntimeError`、原因が `StopIteration` のものと普通のもの、を同じ状態で投げる）を含む。
- `test_the_owner_is_transparent_to_the_chain`（90）：透明性の神託。同じ例外を同じ呼び出し元の状態で**直接**投げたときの連鎖（名前の付いた構造）と、owner を通したときの連鎖が等しいこと。D101 の性質（間で誰も触らない）をそのまま比べる。
- `test_only_a_stopiteration_is_carried_out_of_the_invocation`（8）と `test_a_stopiteration_is_rethrown_by_the_owner_after_the_invocation`（4）：伝播の経路。`StopIteration` 以外は走っている invocation から直接上がり（呼び出し元が受け取る traceback で、`_exclusive` の項は invocation を走らせる行、次の項は `_invocation`）、`StopIteration` だけが終わった invocation に `throw` される。
- 赤【実験】：凍結 D107 の上で 44 failed／148 passed（連鎖 20＋透明性 20＋`throw` の経路 4）。凍結 D101 の上では、連鎖と透明性の 180 がすべて通る（門の観察の一行だけ、門の無い D101 に合わせて変えた写しで実行）。経路の 12 は D103 以後の門の構造（`_exclusive`・`_invocation`）を前提にするので D101 では成り立たない（`red_d107.txt`・`ref_d101.txt`）。
- 訂正の後：192 passed、C6-A の全試験 841 passed（D107 の 649＋192）。既存の試験は変えていない。

### 16.4 変異（最終の木の写しで各一か所、C6-A の全試験、試験の後にバイト単位で復元を確認、`m_p106.txt`）

| 変異 | 結果（C6-A 全部 841） | 検出 |
|---|---|---|
| P1 明示の `raise` に戻す（D105・D107 の形、P106-01 そのもの） | 44 failed | 連鎖 20・透明性 20・経路 4 |
| P1b `raise` の後で文脈が空だったときだけ書き戻す（部分的な修理） | 141 failed | 連鎖・透明性・既存の D105 の試験 |
| **M5x** `except StopIteration` → `except BaseException`（すべての例外を運ぶ） | 8 failed | 経路の試験 `test_only_a_stopiteration_is_carried_out_of_the_invocation` の 8 だけ（下の注） |
| M1 PEP 479 を戻す | 130 failed | 振る舞い |
| M2' 同一でない等価な新しい `StopIteration` を `throw` | 129 failed | 振る舞い |
| M3' `StopIteration` が原因のすべての `RuntimeError` をほどく | 184 failed | 振る舞い |
| M3b' M3' で元の連鎖の欄を保つ | 162 failed | 振る舞い |
| M4' 例外の伝播の間、呼び出しを中断したまま残す | 98 failed | 振る舞い |
| M5' 運んだ `StopIteration` を捨てる（普通の戻り） | 130 failed | 振る舞い |
| M6' 運んだ例外を `stopped` に残したまま `throw`（参照の循環） | 1 failed | 寿命の試験 |

- D105 の元の M2〜M6 は `raise stopped.pop()` の行が無くなったので適用されない（`m_d105_orig.txt`、M1 は 130 failed で検出）。同じ意味を新しい形に移植した M2'〜M6' が上の表で検出される。
- D107 の N1〜N6（N4b を含む 7）：8・8・8・11・14・5・2 failed、すべて振る舞いで検出（`m_d107.txt`、D107 の 10.4 と同じ数）。
- 既存の変異の集合の再実行（`m_*.txt`）：D103 の移植 G2' 13・H1' 35 failed、G1〜G8 は 7 検出・G2 は適用されない、G1 の振る舞い 1 検出（`m_g1.txt`）、H2・H3 検出・H1 は適用されない、D101 10 検出・4 適用されない、D101b 2、D101 の移植 4、D99 10 検出・2 適用されない、D97 由来 11。**生き残り 0**。適用されない 8 は D105・D107 の記録と同じで、同じ移植が検出する。全部の後に `foundation.py` は元とバイト単位で同一（`m_done.txt`）。

- **M5x について**：凍結 D107 の形（明示の `raise`）の上では、M5x は新しい連鎖の試験で検出される（`RuntimeError` に `__context__` があり、呼び出し元が別の例外を処理中の 20 件、`m5x_d107_*.txt`）。既存の 649 の試験では検出されない（P106-02 の指摘のとおり）。**訂正の後の形では、運んで `throw` し直すことが連鎖について透明になったので、M5x は六つの性質（同一性・型・args・`__cause__`・`__context__`・`__suppress_context__`）について等価な変異になる**。残る違いは伝播の経路（`StopIteration` 以外の例外が invocation から直接上がらず、owner が投げ直す）だけで、それを `test_only_a_stopiteration_is_carried_out_of_the_invocation`（呼び出し元が受け取る traceback の `_exclusive` の項の行）が検出する。この検出は traceback の経路の観察で、六つの性質の振る舞いの検出ではなく、実装の行の文字列に結び付いている。合同の審査で、この検出の強さ（と、M5x を等価な変異として扱うか）を判断してほしい。

### 16.5 C6-A・D105 の 30 の組・D107 の掃引【実験】

- C6-A の全試験：両 branch・両 UID で 841 passed（10.2 の命令の形、`runs/{a,b}_c6_{0,1000}.txt`）。
- D105 の 30 の組（`matrix_d105.py`）：訂正の後の出力は凍結 D101 の出力とバイト単位で同一（UID 0・1000、`matrix_{d101,final}_{0,1000}.txt`）。
- 連鎖の表（`chain.py`、108 行）：訂正の後の出力は凍結 D101 とバイト単位で同一（UID 0・1000、`chain_fixed_uid{0,1000}.txt`）。
- D107 の掃引（`submit_sweep.py`）：submission の行 422 点・owner の命令 3290 点×`RuntimeError`・`KeyboardInterrupt`×UID 0・1000 で違反 0（`sweep_final_uid{0,1000}.txt`）。

### 16.6 回帰と静的検査【実験】

開始 2026-12-05T17:46:30Z、終了 2026-12-05T17:59:08Z（`runall_p106.sh`、出力は `runs/`）。

| 実行 | ファイル | 結果 | 有効 UID の確認 |
|---|---|---|---|
| A・UID 1000 | 51 | 1893 passed in 130.45s (0:02:10) | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 1893 件すべて EUID 1000 |
| A・UID 0 | 51 | 1893 passed in 125.69s (0:02:05) | `SESSION euid=0 uid=0 egid=0`・各試験の行 1893 件すべて EUID 0 |
| B・UID 1000 | 61 | 2016 passed in 150.36s (0:02:30) | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 2016 件すべて EUID 1000 |
| B・UID 0 | 61 | 2016 passed in 145.10s (0:02:25) | `SESSION euid=0 uid=0 egid=0`・各試験の行 2016 件すべて EUID 0 |
| B D80・UID 1000 | 2 | 2 passed, 34 deselected in 1.45s | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 2 件すべて EUID 1000 |
| B D80・UID 0 | 2 | 2 passed, 34 deselected in 1.38s | `SESSION euid=0 uid=0 egid=0`・各試験の行 2 件すべて EUID 0 |
| A C6-A 全部・UID 1000 | 1 | 841 passed in 38.35s | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 841 件すべて EUID 1000 |
| A C6-A 全部・UID 0 | 1 | 841 passed in 39.09s | `SESSION euid=0 uid=0 egid=0`・各試験の行 841 件すべて EUID 0 |
| B C6-A 全部・UID 1000 | 1 | 841 passed in 40.29s | `SESSION euid=1000 uid=1000 egid=1000`・各試験の行 841 件すべて EUID 1000 |
| B C6-A 全部・UID 0 | 1 | 841 passed in 38.86s | `SESSION euid=0 uid=0 egid=0`・各試験の行 841 件すべて EUID 0 |

静的検査（両 branch、P106 の実装のコミットの上で、`static_{a,b}.txt`・`scan_*.txt`）：

| 検査 | A | B |
|---|---|---|
| `ruff format --check .` | 380 files already formatted | 427 files already formatted |
| `ruff check .` | All checks passed | All checks passed |
| `mypy` | no issues in 380 source files | no issues in 427 source files |
| `PYTHONPATH=src lint-imports` | 10 kept, 0 broken | 10 kept, 0 broken |
| `python tools/secret_scan.py --mode index`・`--mode worktree` | rc 0 | rc 0 |
| `python tools/secret_scan.py --mode commit --rev <P106 の実装>` | rc 0 | rc 0 |

- 回帰の命令は 10.2 と同じ形に、`ulimit -n 1024` と、UID 0 の `--basetemp`（`/root/d107p-basetemp/<実行>`、親は root 所有の 0700 で、実行の前に所有者と権限を確かめる）を加えた（`scripts/nonroot.sh`・`root.sh`、出力の最初の行に `ULIMIT_N 1024` と basetemp を記録）。集合は D107 と同じ（A 51・B 61 ファイル、10.2）。新しい試験のファイルはこの集合に入れず、C6-A の全部（ディレクトリ）を別の実行で両 branch・両 UID で走らせた。
- 数は D107 と同じ（A 1893・B 2016）。C6-A の全部は 649＋192＝841。

### 16.7 限界

- 訂正は CPython の `generator.throw` の、終わった generator についての振る舞い（走る frame が無いので、渡した例外をそのまま上げる）に依る。言語の文書は「generator が渡された例外を捕まえなければ、その例外は呼び出し元へ伝わる」と書くが、連鎖を変えないことは明記していない。CPython 3.12.3 で確かめた（16.5 の表と試験）。別の版・実装では試験が検出する。
- traceback の経路の試験は、`_exclusive` の行の文字列（`for _ in invocation`・`invocation.throw(`）に依る。
- 一回の中断の型だけを主張することは変わらない。

## 付録：実行したスクリプトと出力

`/tmp/d107r/` の内容を一つの tar.gz にまとめた（名前と SHA-256 は D107 の報告に記す）。D107 の続き（P106）の分は別の tar.gz（`/tmp/d107p/` の内容、名前と SHA-256 は報告に記す）：`scripts/chain.py`、`scripts/mut_p106.py`、`scripts/mutall_p106.sh`、`scripts/runall_p106.sh`・`nonroot.sh`・`root.sh`・`runs_table.py`、`scripts/status_p106.py`・`doc_p106.py`、出力（`chain_*`、`red_d107.txt`、`ref_d101.txt`、`m5x_d107_*`、`matrix_*`、`sweep_final_*`、`m_*.txt`、`runs/`、`static_*`、`scan_*`、`ast_diff.txt`）。D107 の分の主なもの：`scripts/repro.py`、`scripts/inventory.py`、`scripts/probe_other.py`、`scripts/submit_sweep.py`、`scripts/budget_sweep.py`、`scripts/matrix_d105.py`、`scripts/ast_diff.py`、`scripts/mut_d107.py`・`mut_d105.py`・`mutfull.py`・`mutall107.sh`・`prior/`、`scripts/runall107.sh`・`nonroot.sh`・`root.sh`・`euidplug.py`・`a_set107.txt`・`b_set107.txt`、出力（`repro_*`、`inventory_*`、`probe_other_*`、`red_d105.txt`、`sweep_*`、`budget_sweep_*`、`matrix_final_*`、`m_*.txt`、`runs/`）。
