# D105：D104-01 の訂正（元の例外をそのまま伝える）

> 状態：**DRAFT**（D106 の独立の審査の前。何も承認しない。開発者が書いた試験と、実装した agent 自身の挑戦は、独立の審査ではない）
>
> 範囲：D104-01（LOW）の訂正。実装は `tests/prototypes/c6_foundation/` の中だけ。製品のコード（`src/`）、C1〜C5、`Budget`・`_Ledger`、`OwnershipRegistry`・`_Claims`、門（`_Gate`・`_running`）、依存関係、CI、gate、並行の W45 の開発、P0・P1 の資料は変えていない。C6-B は着手していない。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：D104 の報告の全文はこの session に無い。指摘の内容は D105 の指示に書かれた再現の条件（`source.read_chunk` が `acquire()` の間に `StopIteration("source")` を投げる。凍結した D101 では同じ instance、凍結した D103 では `RuntimeError`、`__cause__ is e`）から読んだ。D104 の文言との完全な一致は**未確認の項目**。

---

## 1. 要約

- D104-01 を凍結した D101（`89b4794`）と凍結した D103（`9cffaf5`）で、独立の条件で先に**振る舞い**で再現した（3 章）。D101 では呼び出し元が同じ `StopIteration` の instance を受け取り、D103 では `RuntimeError`（`__cause__` が元の instance、PEP 479）を受け取る。どちらも FAILED、claim は HELD、処分は一回で、違いは例外の型と同一性だけ。
- 六つの境界×五つの例外の 30 の組で比べると、D103 は D101 と **10 の組**（五つの操作の境界×`StopIteration` とその subclass）で違い、残りの 20 の組は同じ（3.2）。
- 訂正（`foundation.py` の `_exclusive`／`_invocation` だけ、4 章）：invocation の generator の中で、**操作が投げた `StopIteration`（subclass を含む）だけ**を捕まえて list に移し、generator を正常に終わらせ（門はそこで空く）、`_exclusive` が generator の終わった後で**同じ instance**を投げ直す。`RuntimeError` は（原因が `StopIteration` でも）捕まえも解きもしない。門・台帳・registry・回復の規則は変えていない。
- 自分の挑戦（7 章、独立の審査ではない）で、最初の版（`raise stopped[0]`）が**参照の循環**を作ることを見つけた（例外 → traceback → `_exclusive` の frame → `stopped` → 例外）。D101 では例外は参照の数え上げで解放されるが、最初の版では循環の回収（gc）まで残った。`raise stopped.pop()` に直し、試験で固定した。
- 訂正の後、30 の組のすべてで凍結した D101 と同じ（例外の同一性・型・`__cause__`・`__context__`、状態、claim、registry、失敗の記録、回復、処分の回数）。両 UID で同じ【実験】。
- 試験：新しい `test_d105_c6_exception_propagation.py`（55）。凍結した D103 の上で 25 failed／29 passed（赤）、訂正の後 55 passed。D103 の試験の一つ（F4）を狭く直した（6.3）。
- 掃引：D101 の掃引・D103 の行の掃引・門の命令の掃引は違反 0。事象の数は増えた（D101 346→358、行 3174→3186、門の命令 313→337、6 章）。新しい例外の受け渡しの境界：門の命令（78／78／60 点×2 例外）、行（1067／1067／1063 点×2 例外）、競合の呼び出し（78 点）で違反 0。
- 会計：D99 の 52 の条件の試験は通る。D104 の 40 の条件の表はこの session に無く、再実行していない（**未確認の項目**。52 の条件を代わりとは扱わない）。
- 回帰：A 1883、B 2006、D80 2 passed・34 deselected を UID 1000 と 0 の両方で、`-W error::ResourceWarning` で。変異：D105 の M1〜M6（M3b を含む 7）をすべて振る舞いで検出。既存の変異の再実行で生き残り 0（適用されない G2・H1 は移植して検出）（10 章）。
- C6-A は D106 の審査まで**未受入**。Phase 2 は 9/15 のまま。push・CI の起動はしていない。

## 2. 起点と最終の SHA

| | A `impl/phase-2-evaluation` | B `dev/weekend-e6-development` |
|---|---|---|
| 起点（凍結、D103 の文書のコミット） | `9cffaf5dd927d4de2417d98950efa8deaa9b1e98` | `5be4856359839e068a2b6153d44bbccd115f6220` |
| D105 の実装のコミット | `df94ac0a1627128e5169971e22bc6e424e6eaf89` | `0b9842bf409d56a976fa5ec618436f0bea57948c`（`cherry-pick -x`） |
| D105 の文書のコミット | この文書を含むコミット（SHA は D105 の報告に記す） | 同じ（STATUS だけ branch ごと） |

- 参照：D103 の実装 A `3348879…`・B `a424ac7…`、D101 の基準 A `89b4794…`・B `6a6fd8e…`、設計の参照 `39d929f7906b9afecfac653718cd5003ff2886f4`（読むだけ）。
- 実装のコミットの patch-id（`git patch-id --stable`）：A・B とも `db1aeca5d6f38c54cbe8ac3bf5bf2769bcd9784f`【実験】。

## 3. 再現【実験】

### 3.1 D104-01 の元の条件

`e = StopIteration("source")` を `source.read_chunk` が `owner.acquire()` の間に投げる（scratch の `/tmp/d105r/repro.py`、凍結した木は `git archive` で取り出した）。

| | 凍結した D101（`89b4794`） | 凍結した D103（`9cffaf5`） | D105 |
|---|---|---|---|
| 呼び出し元が受け取る例外 | `StopIteration`、`caught is e` | `RuntimeError`、`caught is e` は偽、`__cause__ is e` | `StopIteration`、`caught is e` |
| 状態・claim | failed・held、`registry.held() == ('x',)` | 同じ | 同じ |
| 失敗の記録 | `("during acquisition: StopIteration('source')",)` | 同じ | 同じ |
| 門 | 空き | 空き | 空き |
| 回復（`dispose`） | disposed、claim released、処分 1、同じ token | 同じ | 同じ |
| 二回目の `dispose` | `InvalidTransition('disposal already completed')`、処分 1 | 同じ | 同じ |

- UID 0 と UID 1000 の出力は、有効 UID の行を除いて同一（`/tmp/d105r/repro_{d101,d103,final}_{0,1000}.txt`）。
- 呼び出し元が別の例外を処理している間に投げた場合の `__context__`：D101 と D105 は「元の instance、`__context__` は処理中の例外、`__cause__` は None」、D103 は `RuntimeError`（`/tmp/d105r/context.py`）。

### 3.2 境界×例外の表（30 の組）

境界：`acquire` の `read_chunk`・組み立て（assembler）・`on_tick`、`submit_for_verification` の時計、`rescan` の時計、`dispose` の `source.dispose`。例外：`StopIteration`、その subclass、原因が `StopIteration` の本物の `RuntimeError`、普通の `RuntimeError`、`KeyboardInterrupt`（`/tmp/d105r/matrix.py`）。

| | D101 | D103 | D105 |
|---|---|---|---|
| 操作の五つの境界×`StopIteration`・subclass（10） | 同じ instance → FAILED → 回復 → DISPOSED、処分 1 | **`RuntimeError`**（`__cause__` が元）、他は同じ | D101 と同じ |
| 操作の五つの境界×他の三つ（15） | 同じ instance、同じ結果 | 同じ | 同じ |
| `source.dispose`×`KeyboardInterrupt` 以外（4） | 例外なし（記録）、CLEANUP_INCOMPLETE、UNCONFIRMED、再試行の拒否、処分 1 | 同じ | 同じ |
| `source.dispose`×`KeyboardInterrupt`（1） | 同じ instance、CLEANUP_INCOMPLETE、再試行の拒否、処分 1 | 同じ | 同じ |

- D103 と D101 の違いは 10 の組だけ。D105 の出力は 30 の組のすべてで D101 とバイト単位で同一、両 UID で同一（`/tmp/d105r/matrix_{d101,d103,final}_{0,1000}.txt`）。
- `pass_verification`・`fail_verification` は差し替えられる callback（源・組み立て・tick・時計）に届かない（時計を武装しても例外は出ない）【実験】。六つの公開の操作はすべて同じ `_exclusive` を通るので、訂正は六つに等しく効く【静的】。

## 4. 訂正【静的】

`tests/prototypes/c6_foundation/foundation.py`、`SyntheticOwner._exclusive`（1137 行〜）と `_invocation`（1155 行〜）だけ。

```python
def _exclusive(self, operation):
    cell = []
    stopped: list[StopIteration] = []
    invocation = self._invocation(cell, operation, stopped)
    cell.append(invocation)
    for _ in invocation:  # runs to completion: the invocation never yields
        raise AssertionError("an owner invocation yielded")
    if stopped:
        raise stopped.pop()  # the operation's own instance; no frame keeps it (no cycle)

def _invocation(self, cell, operation, stopped):
    self._gate.enter(cell[0])  # cell[0] is this running generator
    try:
        operation()
    except StopIteration as stop:  # only the operation's own; nothing else is caught
        stopped.append(stop)
    yield from ()  # a generator: the interpreter ends the invocation
```

- **区別**：操作の `StopIteration` は generator の本文の中の `except` で捕まえるので、generator の正常な終わり（`yield from ()` の後の return）と混ざらない。PEP 479 の置き換えは generator の外へ `StopIteration` が出る時にだけ起きるので、捕まえた後は起きない。
- **同一性**：list に入れるのは捕まえた instance そのもの。`raise stopped.pop()` は同じ instance を投げる。`__cause__`・`__context__`・`args`・型は触らない（`raise ... from` を使わない）。
- **門**：例外を投げ直すのは generator が終わった**後**（`for` の後）。門の枠の持ち主は終わった generator で、`_running` は偽になる。実行中の呼び出しは例外の処理の間も門を持つ（`except` の本文は generator の中）。
- **捕まえないもの**：`RuntimeError`（原因が `StopIteration` でも）、`KeyboardInterrupt`、他のすべての例外は `except` に当たらず、これまでどおり generator を通ってそのまま伝わる。`RuntimeError` の原因を見て解く処理は無い。
- **循環が無いこと**：`stopped.pop()` の結果は frame の局所変数に残らないので、traceback が `_exclusive` の frame を指しても、その frame から例外へ戻る参照が無い（7 章 C1）。
- 変えていないもの：`_Gate`・`_running`・`_gate_active`、回復と終端の規則、`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`、失敗の記録の文言。D101・D103 の試験が使う印（`self._gate.enter(cell[0])`、`yield from ()`、`cell.append(invocation)`、`self._tip = epoch`、frame の局所変数 `operation`）はそのまま。
- traceback：D105 の traceback は `_invocation` の frame を含む（D103 と同じ。D101 には generator が無いので無い）。例外の instance・型・連鎖は D101 と同じ【実験】。

## 5. 互換の表（例外の種類ごと）【実験】

| 操作が投げる例外 | D101 | D103 | D105 | 根拠の試験 |
|---|---|---|---|---|
| `StopIteration` | 同じ instance | `RuntimeError` | 同じ instance | 表の試験、`test_d104_01_…` |
| `StopIteration` の subclass | 同じ instance・型・`args` | `RuntimeError` | 同じ | 表の試験、`test_a_stop_iteration_subclass_…` |
| 原因が `StopIteration` の本物の `RuntimeError` | 同じ instance、`__cause__` 同じ | 同じ | 同じ（解かない） | 表の試験、`test_a_genuine_runtime_error_is_never_unwrapped` |
| 普通の `RuntimeError` | 同じ | 同じ | 同じ | 表の試験 |
| `KeyboardInterrupt` | 同じ | 同じ | 同じ | 表の試験 |
| `StopAsyncIteration`（参考） | — | 同じ instance | 同じ instance | 探査（試験の外） |
| 例外なし | 正常に戻る | 同じ | 同じ（前の失敗の例外を再び投げない） | `test_a_clean_lifecycle_…`、`test_a_propagated_exception_is_never_raised_again` |

- 全種類で：失敗の記録（`repr` が failures に入る）、FAILED、claim HELD、同じ token で回復、処分 1、門は空き。`source.dispose` の失敗は従来どおり記録（CLEANUP_INCOMPLETE、UNCONFIRMED、再試行しない）。
- 例外の寿命：`StopIteration` の subclass、本物の `RuntimeError`、`KeyboardInterrupt` の subclass のすべてで、呼び出し元が手放すと gc なしで解放される（D101 と同じ）。D103 の `StopIteration` は `RuntimeError` に包まれるので比べられない。

## 6. 試験と掃引【実験】

### 6.1 新しい試験（`test_d105_c6_exception_propagation.py`、55）

| 要求 | 試験 |
|---|---|
| 1 元の再現 | `test_d104_01_the_original_stop_iteration_reaches_the_caller` |
| 2 同一性 | 表の 30 の組（`outcome is error`、`type`、`__cause__`、`__context__`）、`test_the_context_of_the_original_exception_is_left_as_raised` |
| 3 subclass | 表（`stop-subclass`）、`test_a_stop_iteration_subclass_keeps_its_class_and_instance` |
| 4 本物の `RuntimeError`（原因 `StopIteration`） | 表（`runtime-caused-by-stop`）、`test_a_genuine_runtime_error_is_never_unwrapped` |
| 5 普通の `RuntimeError` | 表（`runtime`） |
| 6 `KeyboardInterrupt` | 表（`interrupt`） |
| 7 失敗の状態と claim の保持 | 表、`test_d104_01_…`（token の同一性） |
| 8 失敗の後の回復 | 表、`test_d104_01_…`、掃引の回復の oracle |
| 9 処分はちょうど一回 | 表、`test_d104_01_…`、掃引 |
| 10 並行と再入の拒否 | `test_exclusion_holds_until_the_failing_call_has_ended`（源の中から再入と別の thread、両方 busy、効果なし）、`test_a_call_started_during_the_exception_transfer_never_overlaps`（78 点） |
| 11 例外なしの正常な完了 | `test_a_clean_lifecycle_completes_normally`、`test_a_propagated_exception_is_never_raised_again` |
| 12 終端の処分の応答の喪失 | `test_a_lost_response_after_disposal_is_still_terminal`（2 点） |
| 自分の挑戦（7 章） | `test_the_original_exception_is_not_kept_alive_by_a_reference_cycle`（3） |
| 例外の受け渡しの中断 | `test_an_interruption_at_any_gate_instruction_of_the_transfer_never_strands`（6）、`test_an_interruption_at_any_line_of_the_failing_call_never_strands`（6） |

- 赤（凍結した D103 の実装に D105 の試験を置いて実行）：**25 failed、29 passed**。失敗はすべて `StopIteration` に関わるもの（表の 10 の組、元の再現、subclass、文脈、再び投げない、排他、競合、掃引 8、寿命の subclass 1）。通った 29 は D103 でも正しかった組（`StopIteration` 以外の表の 20、本物の `RuntimeError` の試験 1、正常な完了 1、終端の 1 点、寿命の 2、本物の `RuntimeError` の掃引 4）。出力：scratchpad の `d105/red_d103_final.txt`。
- 緑：55 passed（UID 0、約 7 秒）。
- 最初の赤（掃引の前の版、43 の試験）：18 failed／25 passed（`d105/red_d103.txt`）。その版の門の命令の掃引は D103 でも通った（PEP 479 の置き換えは監視される命令の外の C の中で起きる）ので、中断の無い基準の実行が元の例外を届けることを掃引の前に確かめるよう直した。

### 6.2 門の回帰の掃引（D103 の道具、`/tmp/d105r/tally/`）

| 掃引 | D103 | D105 | 違反 |
|---|---|---|---|
| D101 の寿命の掃引の事象 | 346 | **358** | — |
| D103 の行の掃引（中断×2） | 3174 点 | **3186 点** | 0／0 |
| D103 の門の命令の掃引（中断×2） | 313 点（`_exclusive` 68、`_invocation` 76、`_Gate.enter` 136、`_running` 33） | **337 点**（`_exclusive` 88、`_invocation` 80、他は同じ） | 0／0 |

- 増えた理由：各呼び出しで `stopped` の行と `try:` の行（頭）、`if stopped:` の行（尾）が実行される。数は人為的に保っていない。
- D103 の試験の parametrize（境界を収集の時に発見する）も増えた：頭 148→164、D102-01 の尾 6→12 と 6→12、終端の尾 2→4。D103 の試験は 176→206。
- 注入の後の状態の分布（D105、行の掃引）：failed 2516、cleanup_incomplete 459、verification_pending 90、unacquired 59、retained 42、disposed 18、acquiring 2。回復の後：disposed 3071（成功の資格 34）、cleanup_incomplete（UNCONFIRMED）115。違反 0。
- 決定的な競合の試験、本物の thread の並行、再入、D102-01 の条件、終端の応答の喪失：D103 の試験（206）がすべて通る。

### 6.3 新しい例外の受け渡しの境界（一回の中断）

失敗する `acquire`（源が例外を投げる）の間に、`RuntimeError` または `KeyboardInterrupt` を一回注入する。

| 監視 | 例外 | 点 | 結果の分布 | 違反 |
|---|---|---|---|---|
| 門の命令 | `StopIteration`・subclass | 78 | 注入 → unacquired 50（操作の前）、注入 → failed・held 28（受け渡しの間） | 0（×2 例外） |
| 門の命令 | 本物の `RuntimeError` | 60 | unacquired 50、failed・held 10 | 0（×2） |
| 行（持ち主・台帳・registry） | `StopIteration`・subclass | 1067 | 注入 923（failed・held 786 など）、元の例外 144 | 0（×2） |
| 行 | 本物の `RuntimeError` | 1063 | 注入 919、元の例外 144 | 0（×2） |
| 競合の呼び出し（門の命令ごとに別の thread） | `StopIteration` | 78 | — | 0 |

- 判定の oracle：呼び出し元が受け取るのは元の例外（連鎖が変わらない）か注入した例外。終わった呼び出しは門を持たない。D103 の `_recover`（必要なら `acquire`、`dispose` 二回、busy の拒否なし）と `_strict`（D101 の会計の `_check`、終端の状態）。源の処分は高々一回。
- 「元の例外 144」は、操作の失敗の処理の中（会計の回復など）に当たった注入が二次の失敗として記録され、元の例外が伝わる点。D99 の設計どおりで、凍結した D103 の同じ掃引（本物の `RuntimeError`、1060 点）でも同じ 144【実験】。
- 受け渡しの間（generator の中の `except` の本文、generator の終わり、`if stopped:`、`raise`）の中断は、注入した例外が呼び出し元に届き、元の例外は `__context__` として残る。状態は FAILED・HELD で、回復で処分 1。止まった門・取り残し・盲目の UNCONFIRMED の再試行は無い。

### 6.4 既存の試験の変更（狭い訂正）

`test_d103_c6_exclusive_gate.py` の `test_a_stop_iteration_from_the_work_is_not_a_normal_finish`（D103 の挑戦の F4）：

```diff
-    """D103 challenge F4 (a documented behaviour change): the invocation is
-    a generator, so a StopIteration raised by the work reaches the caller as
-    RuntimeError (PEP 479) instead of being taken for a normal end of the
-    invocation. The failure is recorded and recovery is unaffected."""
+    """D103 challenge F4, corrected by D105 (D104-01): a StopIteration
+    raised by the work is not taken for a normal end of the invocation and
+    reaches the caller unchanged (not as the PEP 479 RuntimeError). The
+    failure is recorded and recovery is unaffected."""
@@
-    assert isinstance(outcome, RuntimeError)
-    assert isinstance(outcome.__cause__, StopIteration)
+    assert type(outcome) is StopIteration
+    assert outcome.args == ("source exhausted",)
```

- 試験の名前、FAILED、門が空き、`dispose` が通る、DISPOSED、処分 1 の assertion はそのまま。この試験の源は呼び出しごとに新しい instance を作るので同一性は D105 の試験で確かめる。
- 他の D97・D99・D101・D103 の試験は変えていない。

## 7. 実装した agent 自身の挑戦（独立の審査ではない）【実験】

AGENTS.md の「No subagents」に従い、挑戦は実装した agent が自分で行った。**独立の審査ではない**。

| # | 観点 | 見つけたこと | 処置 |
|---|---|---|---|
| C1 | 元の例外の保存（寿命） | 最初の版 `raise stopped[0]` は `_exclusive` の frame の `stopped` が例外を指し、例外の traceback がその frame を指す**参照の循環**を作った。gc を止めると、呼び出し元が手放した後も例外が残った（D101 では解放される） | `raise stopped.pop()` に変えた。gc なしで解放されることを試験で固定（3 種類）。変異 M6 として検出 |
| C2 | 元の例外の保存（連鎖） | `__cause__`・`__context__`・`args`・型は D101 と同じ。呼び出し元が処理中の例外があっても `__context__` は D101 と同じ | 試験で固定（`__context__` の assertion を表と再現に追加）。これが無いと「解いて `from None` で投げる」変異（M3）の一部の性質を見逃すので、先に加えた |
| C3 | generator の完了 | 捕まえた後 `yield from ()` で正常に終わる。`stopped` は呼び出しごとの局所変数で、次の呼び出しに漏れない | `test_a_propagated_exception_is_never_raised_again` |
| C4 | 例外の処理の間の中断 | 6.3 の掃引で違反 0 | — |
| C5 | 回復 | 全境界・全掃引で回復の oracle を満たす | — |
| C6 | 並行の排他 | 受け渡しの間に別の thread が始めても重ならない（78 点）。源の中からの再入・別の thread は busy で効果なし | — |
| C7 | 再入 | 受け渡しの間に実行されるのは門のコードだけで、利用者のコードは走らない【静的】 | — |
| C8 | 後始末と所有の一貫性 | registry の claim、token、処分の回数は全組で D101 と同じ | — |
| C9 | 範囲外の注入（参考、INFO） | 中断の**型として** `StopIteration` を門の命令に注入する（一回の中断のモデルの外）と、D105 の 61 点のうち 1 点（`_invocation` の `try:` の行の `NOP`、`try` の範囲の外）で呼び出しが正常に戻った（操作は走らず、状態は UNACQUIRED、門は空き）。D103 は 55 点で 0 点。単独の 10 行の generator でも同じで、CPython 3.12.3 の命令の監視の callback から `NOP` で投げた例外が PEP 479 の置き換えを受けない性質（`/tmp/d105r/probe5.py`）。残りは元の注入 26、`RuntimeError`（原因が注入）34 | 変えていない。実の非同期の中断（`KeyboardInterrupt` など）は `StopIteration` ではなく、`NOP` の命令の事象は監視の道具の中だけにある。D106 で範囲外と扱うか判断を求める（13 章） |
| C10 | 他の操作の境界 | `pass_verification`・`fail_verification` は外部の callback に届かない。六つの公開の操作はすべて `_exclusive` を通る | 3.2 |

## 8. 残る危険と制限

- 主張は**一回の**中断（`RuntimeError` または `KeyboardInterrupt`）について。二度目の中断、C の水準の任意の非同期の中断、interpreter の侵害、プロセスの終了への耐性は主張しない。中断の型としての `StopIteration` は範囲外（7 章 C9）。
- 受け渡しの間に中断が来ると、呼び出し元には中断が届き、元の例外は `__context__` に残る（普通の Python の例外の処理と同じ）。失敗の記録と回復は変わらない。
- traceback は `_invocation` の frame を含む（D103 と同じ）。
- 原子性の根拠は GIL のある CPython 3.12.3。free-threaded の CPython では試していない（**未確認の項目**）。
- **F5（開示のまま）**：終わった generator の枠（`_Gate._slots`）は持ち主の寿命の間保持され、保持は受け付けた呼び出しの数とともに増え、長く生きる持ち主に対する固定の上限は無い。D105 は F5 を設計し直していない。製品の資源の保証はしない。
- UNCONFIRMED の処分は CLEANUP_INCOMPLETE のまま残る（外部の照合が要る。OD-87）。
- D104 の 40 の条件の会計の表は、この session に正確な条件の一覧が無いので再実行していない（**未確認の項目**）。D99 の 52 の条件の試験（`test_an_interruption_at_any_accounting_commit_is_conservative`）は通るが、40 の条件と同等とは扱わない。
- `sys.monitoring` の道具の番号 4 を試験で使う。
- C6-A は試験の側の合成の試作で、実の資源を強制せず、証拠も権威も出さない。

## 9. 会計と完了の報告の保存【実験】

- `Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims` は変えていない（差分は `_exclusive`・`_invocation` だけ）。
- D99 の 52 の条件（`test_an_interruption_at_any_accounting_commit_is_conservative`）：52 passed。D99（159）と D97（110）の試験：269 passed。
- 会計の `_check` を、D103 の行の掃引 3186 点×2、門の命令の掃引 337 点×2、6.3 の新しい掃引（命令 216 点×2、行 3197 点×2）に適用して違反 0。

## 10. 回帰と変異の結果【実験】

### 10.1 環境

Python 3.12.3、Linux。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups`、UID 0 は root。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、各試験の行に有効 UID を出す plugin で実際の UID を確かめた。実行の命令は scratchpad の `d105/runall.sh`（D103 と同じ形、集合に D105 の試験を加えた。A 62 ファイル、B 72 ファイル）。

### 10.2 集合

| 集合 | ファイル | UID 1000 | UID 0 |
|---|---|---|---|
| A：C6-A 全部（6）、C5、descriptor、diagnostic、lease、evidence、SQLite、budget の互換 | 62 | **1883 passed**（115.16 秒） | **1883 passed**（114.83 秒） |
| B：同じ種類の集合（B に在るファイル） | 72 | **2006 passed**（135.47 秒） | **2006 passed**（134.94 秒） |
| B：D80（`test_d76_b_corrections.py`・`test_d74_b_lifecycle_formal.py` を `-k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`） | 2 | **2 passed, 34 deselected**（1.33 秒） | **2 passed, 34 deselected**（1.47 秒） |

- 収集の数＝passed（skip 0、xfail 0、failed 0、error 0）。deselected は D80 の `-k` による 34 だけ。有効 UID の行は実行の UID と全件一致。実行の時刻 2026-12-05T03:06:03Z〜03:14:43Z。
- 数の照合：D103 の集合は A 1798・B 1921。D105 の新規 55 と、D103 の試験の parametrize の増加 30（6.2）を足して A 1883・B 2006。
- C6-A だけ（UID 0、A）：639 passed、約 30 秒。
- 静的の検査：両 branch で `ruff format --check`、`ruff check`、`mypy`（A 378、B 425 のファイル）、`PYTHONPATH=src lint-imports`（10 kept、0 broken）。
- 並行と再入の試験の繰り返し：D105 の排他・競合の 2 と D103 の再入・並行・競合の 4 の計 6 の試験を 20 回繰り返し、20 回とも 6 passed（UID 0）。
- secret の走査：両 branch の index と実装のコミットで 0 件（`tools/secret_scan.py`）。
- 出力：scratchpad の `d105/{a,b}_all_{1000,0}.txt`、`d105/b_d80_{1000,0}.txt`。

### 10.3 D105 の変異（A、各一か所、試験の後にバイト単位で復元を確認、`d105/m_d105.txt`）

| 変異 | 結果（C6 の 6 ファイル） | 検出した試験の家族 | 検出の種類 |
|---|---|---|---|
| M1 PEP 479 の復活（generator の中で投げ直す） | 26 failed | 表 10、元の再現、subclass、文脈、寿命、再び投げない、排他、競合、掃引 8、D103 の F4 | 振る舞い |
| M2 誤った同一性（同じ引数の新しい `StopIteration`） | 25 failed | 表 10、元の再現、subclass、文脈、寿命、再び投げない、排他、競合、掃引 8 | 振る舞い |
| M3 無差別な解き（原因が `StopIteration` の `RuntimeError` を解いて `from None` で投げる） | 28 failed | 表 15（本物の `RuntimeError` の 5 を含む）、本物の `RuntimeError` の試験、元の再現、文脈、寿命 2、掃引 8 | 振る舞い |
| M3b 無差別な解き（連鎖の欄を保つ版。`StopIteration` の同一性と連鎖は保たれる） | 16 failed | 本物の `RuntimeError` の表の 5、本物の `RuntimeError` の試験、門の命令の掃引 2（本物の `RuntimeError`）、行の掃引 6（全種類）、寿命 2（解いた例外を局所変数が持つ循環と、誤った例外） | 振る舞い |
| M4 例外の伝播の後の門の保持（generator を止めたまま投げる） | 24 failed | 表 10（門が空かない）、元の再現、寿命、再び投げない、排他、競合、掃引 8、D103 の F4 | 振る舞い |
| M5 握りつぶし（`StopIteration` を捨てて正常に戻る） | 26 failed | M1 と同じ家族 | 振る舞い |
| M6 参照の循環（`raise stopped[0]`、最初の版） | 1 failed | 寿命（`StopIteration` の subclass） | 振る舞い（寿命の観測） |

- 本物の `RuntimeError` を解く変異（M3・M3b）は、本物の `RuntimeError` の試験で検出される。M3b は `StopIteration` の表・元の再現・文脈の試験では検出されない（同一性と連鎖は正しい）。本物の `RuntimeError` の試験と、例外の寿命・中断の掃引が検出する。
- 構造だけ・診断だけの検出は無い。

### 10.4 既存の変異の再実行（D105 の上で、C6 の 6 ファイル、`d105/m_*.txt`）

| 集合 | 検出 | 適用されない | 説明 |
|---|---|---|---|
| D103 の G1〜G8（`mut_d103`） | 7 | 1 | G1 は C6 の全体では D101・D103・D105 の module の収集の誤り（3 errors、診断だけ）。振る舞いは三つのファイル（C6 の基礎・D97・D99）で 144 failed（`m_g1.txt`）。G2 は `operation()` の行が `try` の中に入ったので文字列が無い → G2' として移植 |
| D103 の移植（`re_ports_d105`） | 2 | 0 | G2'（早すぎる解放）13 failed、H1'（module の関数の lock と `finally`）31 failed。意味は元と同じで、錨の文字列だけ変えた |
| D103 の挑戦の H1〜H3（`mut_d103_ch`） | 2 | 1 | H2 3 failed、H3 11 failed。H1 は同じ理由で文字列が無い → H1' |
| D101（`mut_d101`） | 10 | 4 | N6・N7（D101 の `_busy`）、N11・N12（D101 の時点の改行）は D103 と同じく適用されない。同じ意味は G 系と `mut_d101b` が検出 |
| D101 の訂正版（`mut_d101b`、N11・N12） | 2 | 0 | |
| D101 の移植（`mut_ports`） | 4 | 0 | |
| D99（`mut_c6`） | 10 | 2 | M3・M8c は D101 から適用されない（N2・N12 に移植済み、上で検出） |
| D97 由来（`mut_c6_d97`） | 11 | 0 | |

- 生き残った変異は 0。
- G5（UNCONFIRMED の再試行）と N8：最初の実行では、D105 の表の `source.dispose`×`KeyboardInterrupt` の行で再試行された処分が `KeyboardInterrupt` を試験の外へ出し、pytest の session が 345 の試験の後で止まった（12 failed、検出だが残りが走らない）。表の試験の拒否と回復の呼び出しを `_run` で捕まえるように直し（等価か厳しくなる変更）、G5・N8 を再実行して 639 の試験がすべて走り、それぞれ 18 failed で検出（`m_g5n8.txt`）。他の変異の結果はこの変更の前の試験で取ったが、変更は捕まえ方だけで判定は同じか厳しい。
- G7（非原子的な claim）は競合の試験（約 2 分）を含めて 4 failed。

## 11. 両 branch の一致【実験】

- 実装のコミットは A（`df94ac0`）で作り、B に `cherry-pick -x` で適用した（`0b9842b`）。patch-id は両方 `db1aeca5d6f38c54cbe8ac3bf5bf2769bcd9784f`。変更した三つのファイルは両 branch でバイト単位で同一。
- 文書のコミット：B の D105 の文書は A のファイルをそのまま使い、STATUS だけ branch ごと。

## 12. 保護された経路の確認【静的・実験】

| ファイル | コミット | 範囲 |
|---|---|---|
| `tests/prototypes/c6_foundation/foundation.py` | 実装 | `SyntheticOwner._exclusive`・`_invocation` だけ（docstring を含む） |
| `tests/prototypes/c6_foundation/test_d103_c6_exclusive_gate.py` | 実装 | 6.4 の一つの試験だけ |
| `tests/prototypes/c6_foundation/test_d105_c6_exception_propagation.py`（新規） | 実装 | D105 の試験 |
| `docs/reviews/D105_D104_EXCEPTION_PROPAGATION.md`（新規） | 文書 | この文書 |
| `docs/STATUS.md` | 文書 | branch ごとの状態 |

- 起点から実装のコミットまでの差分は上の三つのファイルだけ（`git diff --name-only`、両 branch）。`src/`、`pyproject.toml`、`uv.lock`、`.github/` は差分なし。
- `foundation.py` を AST で比べ、module の水準で変わった定義は `SyntheticOwner` だけ、その中で変わった method は `_exclusive`・`_invocation` だけ。`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running` は同一。
- していないこと：製品のコード・C1〜C5・`Budget`・`OwnershipRegistry`・門の変更、C6-B の着手、依存関係・CI・gate の変更、並行の W45 の開発・P0/P1 の資料への接触、夜間の監査の指摘の取り込み、特権の試験、E-5・E-6 の実行、holdout の repository への接触、実のモデルの API の呼び出し、有料の操作、deploy、OD-87 と S-C6-16〜20 の状態の変更、push、CI の起動、他の branch の変更。

## 13. D106 の独立の審査の要件【提案】

1. 凍結した D101（`89b4794`／`6a6fd8e`）と凍結した D103（`9cffaf5`／`5be4856`）で、3.1 の再現と 3.2 の 30 の組を独立に再現し、D105 の head で 30 の組がすべて D101 と同じになることを確かめる。
2. 4 章の訂正をコードから独立に読み、次を判断する：操作の `StopIteration` と generator の正常な終わりが区別されること、同じ instance が届くこと、`RuntimeError` を原因で解かないこと、例外を投げ直す時に門が空いていること、実行中の呼び出しが例外の処理の間も門を持つこと、参照の循環が無いこと。
3. 6.2 の門の回帰の掃引（3186 点、337 点）と 6.3 の受け渡しの掃引を、独立の注入の道具で、両方の例外と両 UID で繰り返す。
4. 終わった呼び出しが排他を保たないこと、実行中の呼び出しが排他を失わないこと、UNCONFIRMED の盲目の再試行が無いこと、処分が高々一回であることを確かめる。
5. 7 章 C9（中断の型としての `StopIteration`、`NOP` の点）を範囲外とするか、要件とするかを判断する。
6. F5 と 8 章の制限が受け入れられるかを判断する。
7. D104 の 40 の条件の会計の表を、条件の一覧を持つ審査者が独立に繰り返す（この session では未確認）。
8. 両 branch の全集合（10 章の数）を両 UID で、`-W error::ResourceWarning` で繰り返す。
9. 変異（10 章）を独立に選び、振る舞いの assertion で検出されることを確かめる。特に PEP 479 の復活、誤った同一性、無差別な解き、例外の伝播の後の門の保持、参照の循環。

## 14. 支出の確認

実の API の費用は **$0**。有料の API、有料の操作、外部の課金の仕組みは使っていない。CI も起動していない。push もしていない。

状態（変わらない）：C6-A は審査待ちの合成の試作で**未受入**（D105 の訂正は D106 の審査待ち）。C6-B〜G は未実装。Phase 2 は 9/15。Phase 3A の正式な実装は未許可。許可された支出は $0。
