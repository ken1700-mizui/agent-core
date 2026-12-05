# D103：D102-01 の訂正（回復できる排他の門）

> 状態：**DRAFT**（D104 の独立の審査の前。何も承認しない。開発者が書いた試験と、同じ session の中の新しい文脈の挑戦は、独立の受け入れではない）
>
> 範囲：D102-01（MEDIUM）の訂正。実装は `tests/prototypes/c6_foundation/` の中だけ。製品のコード（`src/`）、C1〜C5、`Budget`、`OwnershipRegistry`、依存関係、CI、gate、W43 は変えていない。C6-B〜G・P1・Phase 3A の正式な実装は着手していない。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：D102 の報告の全文はこの session に無い。指摘の内容は D103 の指示に列挙された要件（行 1077・1089・1090、六つの位置、終端の二つの場合）から読んだ。D102 の文言との完全な一致は**未確認の項目**。

---

## 1. 要約

- D102-01 を凍結した D101（`89b4794`）で先に**振る舞い**で再現した。`_exclusive` の後始末の行（1089 `if taken:`、1090 `self._busy.release()`）での中断は、`acquire`・`submit_for_verification`・`pass_verification` の三つの呼び出し×二行×二つの例外の 12 の条件のすべてで、呼び出しが終わった後も排他の門を取ったままにし、以後の `dispose` を busy で永久に拒否した。`dispose` の二つの終端の場合は DISPOSED・処分 1 で正しいが、再度の処分が「busy」と答えた（「already completed」ではない）。両 UID で同じ出力【実験】。
- 訂正（構造）：排他の門を**実行中の呼び出しそのものが持つ**ようにした。各呼び出しは generator（`_invocation`）の中で走り、その generator 自身が `_Gate` の epoch の枠を一回の原子的な `dict.setdefault` で取る。枠の持ち主の generator が終わる（`gi_frame is None`）まで、その枠は通れない。**放す手順が存在しない**ので、放す行での中断で門が残ることがない。時間・持ち主の状態・thread の同一性による強制の解放は無い【静的・実験】。
- 試験：C6-A は 554（D95 由来 72、D97 の回帰 110、D99 159、D101 37、D103 の新規 176）。D103 の新規には、D102-01 の回帰（呼び出しの頭と尾を実行して発見）、終端の応答の喪失、再入・並行・競合、持ち主の全行の掃引（module の関数を含む 3174 点×2、busy の免除なし）、門の全 bytecode 命令の掃引（313 点×2）、門の全命令での二つ目の呼び出しの決定的な割り込み、全行での排他の探査を含む【実験】。
- 新しい文脈の読むだけの挑戦（subagent）は、門の契約の違反を**見つけなかった**が、試験の oracle の弱さを三つ（F1 module の関数が掃引の外、F2 非原子的な claim が全試験を通る、F3 行の途中の中断を注入しない）と振る舞いの変化一つ（F4 `StopIteration` が `RuntimeError` になる）を再現つきで示した。三つの弱さを試験で塞ぎ、挑戦者の変異体が検出されることを確かめた。F4 は試験で固定し文書にした（8 章）【実験】。
- 変異：D103 の G1〜G8 と挑戦の H1〜H3 の 11/11 を検出。既存の変異の再実行：D101 の最初のファイルは 14 中 10 を検出、適用されない 4（N6・N7 は D101 の `_busy` が無くなったので文字列が無い。同じ意味は G1・G2・G3・G8 が検出。N11・N12 は D101 でも適用されなかった版で、訂正版で 2/2）。移植 4/4、D99 は 10 を検出（適用されない 2 は D101 と同じで、移植済み）、D97 由来 11/11。生き残り 0（10 章）【実験】。
- 両 branch に同じ実装のコミットを適用した（`cherry-pick -x`、patch-id 一致）。**push も CI もしていない**（指示による）。

## 2. 起点と最終の SHA

| 対象 | branch | 起点（D101 の head、確認済み） | D103 の実装 | D103 の文書 |
|---|---|---|---|---|
| A | `impl/phase-2-evaluation` | `89b479412ffb02d7921723762d4f0850bec8d59a` | `3348879e01fb5d5e3bbfe2f6ea9c1e2f079d6ac4` | この文書を含むコミット（SHA は報告に記す） |
| B | `dev/weekend-e6-development` | `6a6fd8e1712ca84b687a1310a20b9b02bc9e3a88` | `a424ac79345db9382ba5a38ad4e8c82b014af7fa`（`cherry-pick -x`） | 同じ文書＋B の STATUS |

- 設計の参照（読むだけ）：`39d929f7906b9afecfac653718cd5003ff2886f4`（存在を確認）。
- 起点は両方とも作業木が清潔で、期待の head と remote が一致していた【実験】。
- 実装のコミットの patch-id（`git patch-id --stable`）：A・B とも `0bab9f943405b9b6ce8ba6695e5258f815139ebd`【実験】。

## 3. 凍結した D101 での再現（D102-01）【実験】

再現の道具：`sys.monitoring` の LINE の事象で、凍結した写しの指定の行に例外を起こす（scratchpad の `d103/repro_gate.py`、出力は `d103/repro_d101_{0,1000}.txt`）。二つの UID の出力は、UID を示す一行目を除いて同一。

| 呼び出し | 行 | 例外 | 中断の直後 | その後の `dispose` |
|---|---|---|---|---|
| `acquire` | 1089・1090 | `RuntimeError`・`KeyboardInterrupt` | RETAINED、門は取られたまま、held `('x',)`、claim HELD、NOT_ATTEMPTED、処分 0、`ownership_unresolved=True`、会計は正確（outstanding 0） | `InvalidTransition(the owner is busy …)`、何も変わらない（取り残し） |
| `submit_for_verification(1,1)` | 1089・1090 | 同 | VERIFICATION_PENDING、門は取られたまま、claim HELD、処分 0 | 同じく busy で拒否 |
| `pass_verification` | 1089・1090 | 同 | VERIFICATION_PENDING（適格の記録は済み）、門は取られたまま、claim HELD | 同じく busy で拒否 |
| `dispose`（終端） | 1089・1090 | 同 | DISPOSED、処分 1、CONFIRMED、RELEASED、適格 | 再度の処分は「busy」（「already completed」でない） |

- 開発者の新しい試験（D103 の試験の最初の版）を凍結した D101 で走らせた結果：33 failed、54 passed。失敗は 12 の尾の条件（処分が busy）、12 の継続の条件、4 の終端の条件（メッセージが「already completed」でない）など。尾の発見は各呼び出しにちょうど二行（＝D102-01 の六つの位置）を見つけた（scratchpad の `d103/red_d101.txt`）。
- 挑戦者の追加の発見（F3）：凍結した D101 の `_exclusive` を**命令ごと**に中断すると、行の始まりでは届かない `+62`（行 1084、`acquire()` が True を返した後、`taken` に格納する前）でも取り残される。行ごとの注入は 28 点中 8（1089・1090）、命令ごとの注入は 96 点中 28（7 の位置：+62、+104、+106、+108、+110、+130、+150）。両方の例外で同じ（scratchpad の `/tmp/d103r/tally/frozen_instr.py` の出力）。D103 ではこれらすべてが無くなる（6 章）。

## 4. 訂正の構造【静的】

### 4.1 門（`_Gate`、`foundation.py` 981〜1040 行）

- `_running(invocation)`：`types.GeneratorType` でなければ True（想定外の持ち主は閉じた側＝門を持ったまま）。generator なら `gi_frame is not None`（終われば None。例外の traceback が frame を生かしていても None になることを確かめた）。
- `_Gate.enter(invocation)`：`_tip` から始めて、`self._slots.setdefault(epoch, invocation)` で枠を取る（**原子的な一回の claim**）。持ち主が自分なら `_tip` を進めて戻る。持ち主が実行中なら `InvalidTransition("the owner is busy …")`。持ち主が終わっていれば次の epoch へ（終わった呼び出しは何も持たない）。
- `_Gate.active()`：`_tip` から連続する最後の枠の持ち主が実行中か（観察だけ）。
- `_tip` は手がかりに過ぎない。古い `_tip` は、終わった持ち主の枠を通り越すだけで、排他にも回復にも影響しない。

### 4.2 呼び出し（`SyntheticOwner._exclusive`／`_invocation`、1137〜1158 行）

```python
def _exclusive(self, operation):
    cell = []
    invocation = self._invocation(cell, operation)
    cell.append(invocation)
    for _ in invocation:  # runs to completion: the invocation never yields
        raise AssertionError("an owner invocation yielded")

def _invocation(self, cell, operation):
    self._gate.enter(cell[0])  # cell[0] is this running generator
    operation()
    yield from ()
```

- 門は `_invocation` の generator が**走っている間だけ**持たれる。正常の終わり、例外、`KeyboardInterrupt` のいずれでも、interpreter が generator を閉じた時点で門は空く。放す手順・放したかの印・後始末の `finally` は無い（「空隙を隣の行に移すだけの新しい印」を作らない）。
- 再入（同じ thread の入れ子の呼び出し）：外側の generator は実行中なので、内側の `enter` は busy で拒否される。並行（他の thread）も同じ。
- generator の外側の行（generator の生成、`cell.append`、`for`）での中断：claim の前なら何も持たない。claim の後の中断は generator の中で起き、generator が閉じて門が空く。
- 外からの `close()`・`throw()`・`next()`：実行中の generator には `ValueError`（門は持たれたまま、実行は続く）。終わった generator は再び動かない（挑戦者が確かめた。8 章）。

### 4.3 回復と終端（D101 の規則のまま）

- 回復は元の claim の token と持ち主で行う。NOT_ATTEMPTED の処分は回復できる。CONFIRMED は繰り返さず解放だけ。UNCONFIRMED は繰り返さず CLEANUP_INCOMPLETE。DISPOSED は CONFIRMED と RELEASED からだけ導く。DISPOSED の後の処分は「disposal already completed」。
- `Budget`・`OwnershipRegistry`・`_Ledger`・`_Claims` のクラスの本文は D101 とバイト単位で同一（`git show` の比較）【実験】。

## 5. 訂正の後の同じ点【実験】

出力は scratchpad の `d103/repro_d103_{0,1000}.txt`（UID の行を除いて同一）。24 の条件。

| 点 | 結果 |
|---|---|
| `acquire`・`submit_for_verification`・`pass_verification` の尾（`yield from ()`、旧 1089・1090 の相当）×2 例外 | 呼び出しは例外で終わり、**門は空き**、claim HELD、NOT_ATTEMPTED。その後の `dispose` は戻り、DISPOSED、処分 1、claim RELEASED、CONFIRMED、held `()` |
| `dispose` の尾×2 例外 | DISPOSED、処分 1。再度の処分は `InvalidTransition(disposal already completed)`（終端で、未解決ではない） |
| `acquire` の門の中（`_Gate.enter` の `self._tip = epoch`・`return`）×2 例外 | 何も取得していない（UNACQUIRED、claim なし）。`dispose` は DISPOSED、claim なし、処分 0 |

## 6. 試験（`test_d103_c6_exclusive_gate.py`、176）【実験】

### 6.1 D102-01 の回帰と終端

| 試験 | 数 | 内容 |
|---|---|---|
| `test_every_gated_call_has_a_tail_and_a_head` | 1 | 呼び出しの頭（仕事の前の行の事象）と尾（仕事の後）を実行で発見。発見の失敗は収集を壊さず記録し、この試験で失敗させる |
| `test_d102_01_an_interruption_after_the_work_never_blocks_disposal` | 6 | 三つの呼び出しの尾×2 例外。門が空き、同じ token で処分、処分 1、claim RELEASED |
| `test_d102_01_the_lifecycle_continues_after_a_lost_response` | 6 | 尾の中断の後、残りの寿命が続き、`pass_verification` の後だけ適格 |
| `test_a_lost_response_after_disposal_is_terminal_not_unresolved` | 2 | 終端の二つの場合：DISPOSED、処分 1、再度は「already completed」 |
| `test_an_interruption_before_the_work_changes_nothing` | 148 | 四つの呼び出しの頭のすべての行×2 例外。持ち主・会計・源に変化なし、門は空き |

### 6.2 実行中と終わった呼び出しの区別、再入、並行

| 試験 | 内容 |
|---|---|
| `test_a_reentrant_call_is_refused_without_effect` | 組み立ての中から五つの入れ子の呼び出し。すべて busy、効果なし |
| `test_a_concurrent_call_is_refused_while_disposal_is_active` | 源の処分の中で止めた間に他の thread の呼び出しは busy |
| `test_racing_calls_dispose_at_most_once` | 20 回×8 thread（Barrier）。源の処分は高々一回 |
| `test_an_ended_call_leaves_no_active_invocation` | 終わった呼び出しは門を持たない |
| `test_a_call_started_at_any_gate_instruction_never_overlaps[0,2]`（F2） | 一つ目の呼び出しの門の**すべての命令**で二つ目の呼び出しを他の thread で始め、入れたら仕事の中で止める。二つの仕事が同時に走らないこと、少なくとも一つが走ること、両方の拒否がないこと、終わった後に門が空くこと。先行の終わった呼び出し 0 と 2（枠を通り越す道） |
| `test_a_stop_iteration_from_the_work_is_not_a_normal_finish`（F4） | 仕事の `StopIteration` は `RuntimeError`（`__cause__` が `StopIteration`）として届き、FAILED、門は空き、処分は一回 |
| `test_every_active_point_keeps_exclusion_and_every_ended_point_releases` | 全行の事象で：仕事の中なのに門が無ければ違反。門があれば同じ thread の再入と他の thread の呼び出しが busy で拒否され、`_life`・処分・読み・失敗が変わらないこと |

### 6.3 掃引

| 試験 | 点 | oracle |
|---|---|---|
| `test_an_interruption_at_any_line_never_strands_the_owner[exc,interrupt]` | 3174 の行の事象（持ち主の全クラス、**module の全関数**（F1）、`Budget._commit`、`OwnershipRegistry._commit`、`Source.read_chunk`・`dispose`、組み立て） | 注入の点が実行されたこと。中断の後に門が空くこと。回復（UNACQUIRED なら取得、処分を二回）で busy が出ないこと。D101 の `_check`（上限、会計、源の回数）。終端は DISPOSED（claim は RELEASED・UNCOMMITTED・なし）、または UNCONFIRMED の時だけの CLEANUP_INCOMPLETE。それ以外は「取り残し」（`ownership_unresolved=True` だけでは通らない）。門が空くこと |
| `test_an_interruption_at_any_gate_instruction_never_strands_the_owner[exc,interrupt]`（F3） | 門のコード（`_exclusive`、`_invocation`、`_gate_active`、`_Gate`、`_running`）の 313 の bytecode 命令 | 同じ oracle |
| D101 の `test_an_interruption_at_any_lifecycle_line_is_recoverable` | 346 の行の事象（D101 の範囲。数は凍結した D101 と同じだが内訳は変わった：`_exclusive` 28 → `_exclusive` 16＋`_invocation` 12） | busy の免除を**除いた** D101 の `_check` |

- 数は実測で、D101 の 346／692 を人為的に保たない。D103 の行の掃引は 3174 点（仕事の中 3105）、門の命令の掃引は 313 点（`_exclusive` 68、`_invocation` 76、`_Gate.enter` 136、`_running` 33）。module の関数の行の事象：`_count` 84、`capture_source` 13、`_running` 6、`_resource_id` 4、`_no_tick` 4。

掃引の結果の内訳（scratchpad 外の `/tmp/d103r/tally/sweep_tally_d103b.py`、両方の例外で同じ分布、違反 0）：

| 行の掃引：中断の直後 | 数 |
|---|---|
| FAILED | 2516 |
| CLEANUP_INCOMPLETE | 459 |
| VERIFICATION_PENDING | 84 |
| UNACQUIRED | 57 |
| RETAINED | 39 |
| DISPOSED | 17 |
| ACQUIRING | 2 |
| 門が持たれたまま | **0** |

| 行の掃引：回復の後（状態、源の処分の回数、claim、源の処分、適格） | 数 |
|---|---|
| DISPOSED、1、RELEASED、CONFIRMED、偽 | 2954 |
| DISPOSED、1、RELEASED、CONFIRMED、真 | 30 |
| DISPOSED、0、なし、NOT_ATTEMPTED、偽（claim の前） | 56 |
| DISPOSED、0、UNCOMMITTED、NOT_ATTEMPTED、偽 | 19 |
| CLEANUP_INCOMPLETE、1、DISPOSING、UNCONFIRMED、偽（副作用は起きたが未確認） | 112 |
| CLEANUP_INCOMPLETE、0、DISPOSING、UNCONFIRMED、偽（試みを記録した後、副作用の前。繰り返さない） | 3 |

| 門の命令の掃引：中断の直後 → 回復の後 | 数 |
|---|---|
| VERIFICATION_PENDING 172、RETAINED 86、UNACQUIRED 46、DISPOSED 9（門が持たれたまま 0） | 313 |
| 回復の後：DISPOSED、1、RELEASED、CONFIRMED（偽 218、真 95） | 313 |

- 源の処分が二度呼ばれた点は 0。所有の無い源を処分した点は 0。回復が busy で拒否された点は 0。
- 両方の掃引で「門の中の点が終わった後に門が残る」場合は 0、「実行中に排他を失う」場合は 0（探査）。

### 6.4 D99・D101 の試験の変更（弱めていない）

| 試験 | 変更 | 理由 |
|---|---|---|
| D101 `_check` | busy の免除を削除（`else: # D103: no busy exemption remains (D102-01)` → 取り残し） | D102-01 の訂正そのもの。免除は D101 の制限だった |
| D101 `test_an_interruption_while_releasing_the_call_lock_fails_closed` | 名前は保ち、`_invocation` の `yield from ()` での中断の後の**回復**を要求（RETAINED、門は空き、処分で同じ token、DISPOSED、処分 1、held `()`、不適格） | D101 では「閉じた側に失敗」を記録していた。D103 では回復できる |
| D101 の busy-pre／busy-post の点 | `_exclusive` の `cell.append(invocation)`（dispose から）、`_Gate.enter` の `self._tip = epoch`（`_invocation` から）へ | `_busy` が無くなったので同じ境界（門の前、門の claim の直後）に移した |
| D99 の偽の持ち主（自身の門） | `forged.__dict__["_gate"] = _Gate()` | 門の型が替わった。振る舞いの期待は同じ |

D101 の試験の数（37）と D99 の試験の数（159）は変わらない。

## 7. 新しい文脈の読むだけの挑戦【実験】

- 方法：Agent の道具で新しい文脈の subagent（同じ session の中、読むだけ、push・CI なし）。渡したのは、凍結した D101 の参照、D102-01 の再現の条件、D103 の差分（`/tmp/d103r/challenge_d103.diff`、263 行）、寿命の契約、新しい試験だけ。分離した worktree（`/tmp/d103r/challenge`、`89b4794` に D103 の作業木を重ねた）で実行した。挑戦者は何も変えていないこと（差分の一致、537 passed）を報告した。
- 独立性：同じ model の系列の新しい文脈で、**独立の審査ではない**。Codex の D104 を置き換えない。

| 発見 | 重さ | 内容 | 対応 |
|---|---|---|---|
| F1 | LOW（試験の強さ） | 掃引と探査が module の関数（`_running` を含む）を含まない。module の関数の中の D101 型の `finally` の lock（変異体 `mut_hidden`）が 537 の全試験を通った | `OWNER_CODES` に module の全関数を加え、漏れが無いことを試験で検査（`test_the_sweep_covers_the_gate_and_the_work`）。H1 として検出（24 failed） |
| F2 | LOW（試験の強さ） | `setdefault` を `get`＋代入にした非原子的な claim が全試験を通った（実の D103：40363 の操作で重なり 0、変異体：14） | 決定的な割り込みの試験（6.2）。H2 として検出（2 failed、決定的）。G7 も 2 分の競合の試験に加えて決定的に検出 |
| F3 | LOW／INFO（試験の強さ） | 試験は行の始まりでだけ注入。凍結した D101 には行の途中の穴（`+62`）があった | 門の命令の掃引（6.3）。行の途中だけの空隙を作る変異体 H3 を検出（4 failed） |
| F4 | LOW（振る舞いの変化） | 仕事の `StopIteration` が呼び出し側で `RuntimeError`（PEP 479）。状態・記録・処分は正しい | 試験で固定（6.2）。8 章に記録 |
| F5 | INFO | `_slots` は門を通った呼び出しごとに終わった generator を一つ保つ（拒否された呼び出しも含む） | 8 章に記録（呼び出しの数で有界） |
| 既存（D101 から） | INFO | UNCONFIRMED の記録の後、`source.dispose()` の前の中断は処分 0 の CLEANUP_INCOMPLETE で、繰り返さない（契約どおり、保守的） | 8 章に記録 |

挑戦者が実行した範囲（報告から。この文書の作者が全部を再実行したのではない）：

- 門の全命令（313 点×2）：626/626 が DISPOSED／CONFIRMED に回復。凍結した D101 では同じ道具で例外ごとに 22 の取り残し（道具の感度）。
- 門の他の事象（CALL、C_RETURN、C_RAISE、PY_START、PY_RETURN、PY_RESUME、STOP_ITERATION、BRANCH、JUMP）：93×2、違反 0。
- 全寿命の全命令（25011 点×2）：違反 0（DISPOSED／CONFIRMED 23651、所有なしの DISPOSED 462、UNCONFIRMED の CLEANUP_INCOMPLETE 898）。
- 失敗する源（False を返す、例外）と全命令の注入：3868＋3828 点×2、違反 0。
- 各呼び出しの全ての stack の深さでの `RecursionError`：480、違反 0。
- 全命令での排他の探査（24745 点）：仕事が stack にある 24400 点で再入と並行が busy、門が無い時の誤った busy 0、違反 0。
- 実の thread：8×3000 の呼び出しで重なり 0。4 の競合する呼び出しに `PyThreadState_SetAsyncExc` で非同期の `KeyboardInterrupt` を送る 400 回：終わった後に門が残る 0、回復の busy 0、各回の処分はちょうど一回。
- この文書の作者が再実行したもの：F1〜F3 の変異体の検出（H1〜H3、10 章）、凍結した D101 の行と命令の比較（3 章）、F4 の試験。

## 8. 残る危険と制限

- 主張は**一回の**中断（`RuntimeError` または `KeyboardInterrupt`）について。回復の途中の二度目の中断、C の水準の任意の非同期の中断、interpreter の侵害、プロセスの終了・`SIGKILL` への耐性は主張しない。
- 原子性の根拠は GIL のある CPython 3.12.3 の `dict.setdefault`。free-threaded の CPython では試していない（**未確認の項目**）。
- `gi_frame` の読み取りは audit の事象を起こす。例外を投げる audit hook は busy の拒否を別の例外に変える（interpreter の侵害として範囲外、試していない）。
- 仕事の `StopIteration` は `RuntimeError` として届く（F4、試験で固定）。`GeneratorExit` は変わらない。
- `_slots` は門を通った呼び出しごとに一つ増える（F5）。合成の試作で、呼び出しの数で有界。長く走る持ち主に使うなら枠の回収が要る（未実装）。
- UNCONFIRMED の処分は CLEANUP_INCOMPLETE のまま残り、プロセスの中では解決できない（外部の照合が要る。OD-87）。UNCONFIRMED の記録の後、副作用の前の中断（行の掃引で 3 点）は処分 0 でも繰り返さない。保守的な取り残しで、契約どおり。
- 試験の命令の掃引は門のコードだけ（313 点）。全寿命の命令の掃引は挑戦者の道具での実行の報告（25011 点）で、試験の集合には入れていない（実行時間のため）。
- 回復はプロセスの中だけ。持続性・外部の監督は実装しない（OD-87-7、OD-87-11 は未決のまま）。
- `sys.monitoring` の道具の番号 4 を試験で使う。他の道具が同じ番号を使う環境では試験が失敗する（黙って通ることはない）。
- D100 の 40 の中断の会計の条件の独立の表は、この session に正確な条件の一覧が無いので再現できない（**未確認の項目**）。代わりに D99 の 52 の条件の試験（会計の掃引）が両 branch・両 UID で通ることを記す（10 章）。これは 40 の条件の再実行ではない。
- C6-A は試験の側の合成の試作で、実の資源を強制せず、証拠も権威も出さない。

## 9. 会計と完了の報告の保存【実験】

- 会計：D101 の `_check`（上限を越えない、READ が会計の範囲内、組み立ての会計、outstanding、`accounting_unresolved`）を行の掃引の全 3174 点×2 と門の命令の掃引の 313 点×2 に適用し、違反 0。D99 の会計の試験（159、52 の条件の掃引を含む）と D97 の回帰（110）は変更なしで通る。
- 完了の報告の次元（状態、claim、源の処分、処分の記録、`ownership_unresolved`、`accounting_unresolved`、適格）は 6.3 の表のとおり。DISPOSED の claim は RELEASED・UNCOMMITTED・なしだけ、CLEANUP_INCOMPLETE は UNCONFIRMED の時だけ。

## 10. 回帰と変異の結果【実験】

### 10.1 環境

Python 3.12.3、Linux。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups`、UID 0 は root。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、各試験の行に有効 UID を出す plugin で実際の UID を確かめた。実行の命令は scratchpad の `d103/runall.sh`（D101 と同じ形、集合に D103 の試験を足した）。

### 10.2 集合

| 集合 | ファイル | UID 1000 | UID 0 |
|---|---|---|---|
| A：C6-A 全部（5）、C5、descriptor、diagnostic、lease、evidence、SQLite、budget の互換 | 61 | **1798 passed**（102.16 秒） | **1798 passed**（104.84 秒） |
| B：同じ種類の集合（B に在るファイル） | 71 | **1921 passed**（118.34 秒） | **1921 passed**（116.30 秒） |
| B：D80（`test_d76_b_corrections.py`・`test_d74_b_lifecycle_formal.py` を `-k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`） | 2 | **2 passed, 34 deselected**（3.21 秒） | **2 passed, 34 deselected**（1.29 秒） |

- 収集の数＝passed（skip 0、xfail 0、failed 0、error 0）。deselected は D80 の `-k` による 34 だけ。各試験の行の有効 UID は実行の UID と全件一致。
- 数の照合：D101 の集合は A 1622・B 1745。D103 の新規 176 を足して A 1798・B 1921。
- C6-A だけ（UID 0）：554 passed、約 21 秒。
- 静的の検査：両 branch で `ruff format --check`、`ruff check`、`mypy`（A 377、B 424 のファイル）、`PYTHONPATH=src lint-imports`（10 kept、0 broken）。
- 並行と再入の試験の繰り返し：再入・並行・競合・終わった呼び出し・割り込み（2）・`StopIteration`・探査の 8 の試験を 20 回繰り返し、20 回とも 8 passed（UID 0、A）。
- 出力：scratchpad の `d103/{a,b}_all_{1000,0}.txt`、`d103/b_d80_{1000,0}.txt`。

### 10.3 D103 の変異（A、各一か所、試験の後にバイト単位で復元を確認）

| 変異 | 結果（強化した試験、`d103/mut_d103_b.txt`・`mut_d103_ch.txt`・`mut_d103_g1_c.txt`） | 検出の種類 |
|---|---|---|
| G1 放棄された門の保持（終わった呼び出しが門を持ち続ける） | 検出：D99・D97・C6 の基礎の試験で 144 failed（振る舞い）。D101・D103 の試験は module の読み込みで収集の誤り（D101 の module の水準の `EVENTS` が busy で失敗。診断だけ） | 振る舞い＋診断 |
| G2 早すぎる解放（仕事の開始で門を放す） | 検出（11 failed） | 振る舞い |
| G3 再入の受け入れ（同じ thread の入れ子が走る） | 検出（7 failed） | 振る舞い |
| G4 回復の間の重複の処分（CONFIRMED を繰り返す） | 検出（8 failed） | 振る舞い |
| G5 誤った UNCONFIRMED の回復（未確認を再試行） | 検出（13 failed） | 振る舞い |
| G6 空隙の移動（generator の開始の前に門を取る） | 検出（38 failed） | 振る舞い |
| G7 非原子的な claim（確認してから設定） | 検出（3 failed：競合の試験（約 2 分）と決定的な割り込みの試験 2） | 振る舞い |
| G8 claim が実行中を確かめない（busy を出さない） | 検出（11 failed） | 振る舞い |
| H1 module の関数の中の lock と `finally` の解放（F1） | 検出（24 failed） | 振る舞い |
| H2 非原子的な claim、`get`＋代入（F2） | 検出（2 failed、決定的） | 振る舞い |
| H3 同じ行の中で置き換える予約の印（行の途中だけの空隙、F3） | 検出（4 failed：門の命令の掃引 2、割り込み 2） | 振る舞い |

- 強化の前（最初の版の試験、`d103/mut_d103_a.txt`）の結果：G1〜G8 はすべて検出（G7 は競合の試験だけ、108 秒）。H1〜H3 は挑戦者の報告では強化の前の 537 の試験を通った（H1・H2 の相当を挑戦者が実行。H3 はこの文書の作者が作った）。
- 構造だけの検出・診断だけの検出・注入の点が無いもの：G1 の D101・D103 の収集の誤りは診断だけ（振る舞いの検出は他のファイル）。構造だけで検出された変異は無い。注入の点が無くて試せない変異は無い。

### 10.4 既存の変異の再実行（D103 の上で、`d103/re_*.txt`）

| 集合 | 検出 | 適用されない | 説明 |
|---|---|---|---|
| D101（`mut_d101`） | 10 | 4 | N6（排他を通常の戻りの時だけ放す）・N7（呼び出しの間の拒否を外す）は `_busy` が無くなったので文字列が無い。同じ意味は G1・G2・G3・G8 が検出。N11・N12 は D101 でも適用されなかった版（`ruff format` の改行）で、訂正版で検出 |
| D101 の訂正版（`mut_d101b`、N11・N12） | 2 | 0 | |
| D101 の移植（`mut_ports`） | 4 | 0 | |
| D99（`mut_c6`） | 10 | 2 | M3・M8c は D101 から適用されない（D101 で N2・N12 に移植済み、上で検出） |
| D97 由来（`mut_c6_d97`） | 11 | 0 | |

生き残った変異は 0。

## 11. 両 branch の一致【実験】

- 実装のコミットは A で作り、B に `cherry-pick -x` で適用した。patch-id は両方 `0bab9f943405b9b6ce8ba6695e5258f815139ebd`。`tests/prototypes/c6_foundation/` の四つの変更したファイルは両 branch でバイト単位で同一。
- 文書のコミット：B の文書は A のファイルをそのまま使い（`git show` で写す）、STATUS だけ branch ごと。

## 12. 保護された経路の確認【静的・実験】

| ファイル | コミット | 範囲 |
|---|---|---|
| `tests/prototypes/c6_foundation/foundation.py` | 実装 | `import` の一行、`_running`・`_Gate`（新規）、`SyntheticOwner` の docstring、`__init__` の門、`_exclusive`・`_invocation`・`_gate_active` |
| `tests/prototypes/c6_foundation/test_d103_c6_exclusive_gate.py`（新規） | 実装 | D103 の試験 |
| `tests/prototypes/c6_foundation/test_d101_c6_owner_lifecycle.py` | 実装 | 6.4 の変更だけ |
| `tests/prototypes/c6_foundation/test_d99_c6_interruption.py` | 実装 | 6.4 の変更だけ |
| `docs/reviews/D103_D102_EXCLUSIVE_GATE_RECOVERY.md`（新規） | 文書 | この文書 |
| `docs/STATUS.md` | 文書 | branch ごとの状態 |

- 起点から実装のコミットまでの差分は上の四つのファイルだけ（`git diff --name-only`）。`src/` は D101 と同一。`Budget`・`OwnershipRegistry`・`_Ledger`・`_Claims` のクラスの本文は同一。C1〜C5 の部品、依存関係（`pyproject.toml`、`uv.lock`）、CI（`.github/`）、gate、W43 は変えていない。
- していないこと：製品のコード・C1〜C5・`Budget`・`OwnershipRegistry` の変更、C6-B〜G・P1・Phase 3A の着手、依存関係・CI・gate の変更、特権の試験、E-5・E-6 の実行、holdout の repository への接触、実のモデルの API の呼び出し、有料の操作、外部の監督・持続性の実装、OD-87 と S-C6-16〜20 の状態の変更、push、CI の起動、他の branch の変更。

## 13. D104 の独立の審査の要件【提案】

1. 凍結した D101（`89b4794`／`6a6fd8e`）で 3 章の 16 の条件（六つの位置×2 例外＋終端の 2×2）を独立に再現し、D103 の head で同じ点が回復することを確かめる。命令の水準の `+62` も確かめる。
2. 門の構造（4 章）をコードから独立に読み、次を判断する：実行中の呼び出しが排他を失う点が無いこと、終わった呼び出しが回復を妨げる点が無いこと、放す手順が無いこと、時間・状態・thread による強制の解放が無いこと、空隙を隣に移す新しい印が無いこと。
3. 行の掃引（3174 点）、門の命令の掃引（313 点）、割り込み、探査を、独立の注入の道具（`sys.settrace`、`sys.setprofile`、非同期の例外など）で、両方の例外と両 UID で繰り返す。全寿命の命令の掃引（挑戦者の報告の 25011 点）も独立に確かめる。
4. 再入と並行（組み立て・源の callback・他の thread）で、拒否が効果なしであること、源の処分が高々一回であることを確かめる。
5. UNCONFIRMED が繰り返されないこと、CONFIRMED が繰り返されないこと、NOT_ATTEMPTED が回復できること、registry の解放の順序、会計と完了の報告の正確さを確かめる。
6. 8 章の制限（一回の中断、GIL、F4、F5、UNCONFIRMED、プロセスの終了）が受け入れられるかを判断する。free-threaded の CPython は範囲外か要件かを決める。
7. D100 の 40 の中断の会計の条件を、条件の一覧を持つ審査者が独立に繰り返す（この session では未確認）。
8. 両 branch の全集合（A 1798、B 1921、D80 2）を両 UID で、`-W error::ResourceWarning` で繰り返す。
9. 変異（10.3、10.4）を独立に選んで適用し、振る舞いの assertion で検出されることを確かめる。特に門の放棄・早すぎる解放・再入の受け入れ・非原子的な claim・行の途中の空隙。

## 14. 支出の確認

実の API の費用は **$0**。有料の API、有料の操作、外部の課金の仕組みは使っていない。CI も起動していない。push もしていない。

状態（変わらない）：E-5 は既存の範囲でだけ受入。C1〜C5 は既存の部品の範囲の独立の受入。C6-A は審査待ちの合成の試作で**未受入**（D103 の訂正は D104 の審査待ち）。C6-B〜G は未実装。E-6・SG-1 は未受入。Phase 2 は 9/15。Phase 3A の正式な実装は未許可。最初の実の provider は Anthropic Claude API。許可された支出は $0。OD-87 と S-C6-16〜20 の状態は変えていない。
