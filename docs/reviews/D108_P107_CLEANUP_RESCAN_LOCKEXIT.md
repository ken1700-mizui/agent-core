# D108：P107-01（掃除の予約の回復）・P107-02（再走査の尾）・lock の出口（L1）

> 状態：**DRAFT**（合同の最終審査の前。何も承認しない。開発者が書いた試験と、実装した agent 自身の確認は、独立の審査ではない）
>
> 範囲：P107-01（案 A）・P107-02（案 R1）・lock の出口（案 L1）。追加として、Codex の D106 会計表の D106A-02 と掃除の二重の占有（17・18 章）。実装は `tests/prototypes/c6_foundation/` の中だけ（`foundation.py` の `SyntheticOwner._dispose`・`rescan`・`_rescan`、`_Life` に欄を一つ、新しい試験のファイル、既存の試験の `rescan` の呼び出しに鍵を足すだけの変更）。`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation` は変えていない（AST で同一を確認、12 章）。製品のコード（`src/`）、C1〜C5、依存関係、CI、他の branch は変えていない。C6-B は始めていない。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：Codex の P107 の報告の全文はこの session に無い。P107-01・P107-02・lock の出口の内容は、D108 の指示と下調べ（`d108_precheck_evidence.tar.gz`、SHA-256 `57268f6656051ad3a25fe2902a33dcb2d6a3cf9dd82cb9421b5c6ec5b2700bd2`）で独立に再現したものに基づく。
>
> D110 での訂正（C6-A 最終の内部点検の F02・F04・F05）：1 章の L1、8 章の主張・根拠 3・4、7.4 の注、14 章の 2・6。訂正した箇所には「D110 で訂正」と書いた。元の文の誤りは消さずに、何をどう直したかを残した。

---

## 1. 要約

- **P107-01（案 A）【実験】**：凍結 D107 で、SCANS の上限 2・掃除の予備 1、`self._commit(source_disposal=SourceDisposal.UNCONFIRMED)` の行で一回中断すると、掃除の走査が UNRESOLVED で予備を占め、以後の `dispose` はすべて BudgetExceeded で、源は永久に処分されない（取り残し）。`_dispose` の失敗の処理で、`abandon` の実際の量を記録から決めるように直した：源が戻ったら 1、記録が NOT_ATTEMPTED なら 0、それ以外（試行の後で結果不明）は None。UNCONFIRMED の処分は従来どおり繰り返さない。一回の中断の掃引（6 つの公開の操作 × 行・命令 × 2 例外、最も厳しい予算）で取り残しは凍結 D107 の行 12・命令 76 点（各例外）から **0** に。実際の signal でも凍結 D107 の取り残し 186（UID 0）・188（UID 1000） から **0** に。
- **P107-02（案 R1）【実験】**：凍結 D107 で、終わった再走査の尾での中断の後のやり直しは二重に計上され（行 2・命令 14 点）、予算に余裕が無いと同じ点で BudgetExceeded→FAILED になった。`rescan` に呼び出し側の鍵を必須の引数として加え、完了した鍵を二つの消費と同じ `try` の中で `_Life` に一回の代入で確定し、同じ鍵のやり直しは記録から答える（何も消費しない）。違う鍵は新しい再走査（回数の制限なし）。鍵つきの掃引（行 416・命令 3257 点 × 2 予算 × 2 例外）で二重 **0**・予算による拒否 **0**。不変条件「鍵が記録されていれば二つの消費は確定済み」を各点で確かめた。
- **lock の出口（案 L1）【静的・実験】**：`foundation.py` の 19 の `with self._lock:` すべてについて、`dis` で入口の隙間 0、出口の窓（21 の出口、`__exit__` の CALL を含め 96 命令）に CPython 3.12 の signal・非同期例外の処理の点（RESUME oparg<2、JUMP_BACKWARD、CALL 系、CALL_FUNCTION_EX、INSTRUMENTED_*）が `__exit__` の CALL の前に無いこと、さらに窓の命令が `NOP`・`SWAP`・`LOAD_CONST` だけ（コードを走らせない）であることを試験で確かめる。版が 3.12 でなければ試験は**失敗**する（skip しない）。主張の版（D110 で訂正、F04）：CPython 3.12.3 で確認済み。ほかの 3.12.x では、静的な試験がその場の interpreter の命令の並びを毎回確かめる。3.13 以後・free-threaded・トレーサーは主張しない（8 章）。計測（sys.monitoring）で窓に注入すると lock が残る点（202 回、すべて窓の点）は「計測でだけ届く」として違反（0）と別の欄に数える。
- **試験【実験】**：新しい `test_d108_c6_cleanup_rescan_lockexit.py`（98）。凍結 D107（鍵の引数を外す一行だけの手直し、6.1）で 61 failed／37 passed、訂正の後 98 passed。C6-A の全試験 939 passed（841＋98）。既存の試験は `rescan` に鍵を足すだけで、assertion は変えていない（6.3）。
- **変異【実験】**：A1〜A3・R1-M1〜M3・L1（窓に CALL・JUMP_BACKWARD・RESUME・CALL_FUNCTION_EX）をすべて振る舞いで検出。D105 の M1・M2'〜M6'、D107 の N1〜N6、P106 の集合、D97〜D103 の集合を再実行し、生き残り 0（10 章）。
- **保存【実験】**：D105 の 30 の組の表は凍結 D101 とバイト単位で同一、P106 の連鎖の表（108 行）も同一（両 UID）。D107 の C4-N1 の掃引は違反 0（9 章）。
- **回帰【実験】**：D107 の集合と C6-A の全試験を、両 branch・有効 UID 1000 と 0・`-W error::ResourceWarning`・既定の fd の上限で走らせ、すべて通った（A 1893・B 2016・D80 2・C6-A 939、失敗 0）。静的検査（ruff format・ruff check・mypy・lint-imports・secret scan）も両 branch で通った。変異は D108 の 6 と既存の集合のすべてで生き残り 0。
- **追加：D106A-02【実験】**：Codex の D106 会計表（凍結 D105、624 条件、違反 32）の D106A-02（24 条件）。取得が attempt を記録した後に中断すると、UNACQUIRED・失敗なし・未解決の表示も偽で、回復が要ることが外から分からなかった。lifecycle の記録から導く `acquisition_unresolved` を `completion()` に出すようにした（attempt を記録する代入で立ち、完了・拒否・処分の引き継ぎの代入で戻る）。acquire の一回の中断の掃引で、隠れた点は凍結 D107 の行 32・命令 182 から 0 に（17 章）。
- **追加：掃除の二重の占有【実験】**：案 A の確認。dispose の一回の中断の掃引で、回復の後に掃除の走査が 2 回分占められる点は、凍結 D107（ample）の行 12・命令 76 から 0 に。UNCONFIRMED の後でも 0（18 章）。
- C6-A は合同の最終審査まで**未受入**。Phase 2 は 9/15 のまま。CI の起動はしていない。

## 2. 起点と最終の SHA

| | A `impl/phase-2-evaluation` | B `dev/weekend-e6-development` |
|---|---|---|
| 起点（凍結 D107、D107 の P106 の文書のコミット） | `fed1a24a45401cb079f87f23017f1c5fc6714814` | `2b49a7f81b3bd760f287373ff878efb303dbfc3c` |
| D108 の実装 | `d60e57cddbc9903f0882c3f3e8eef215106e2482` | `c6c32d6e5e4858bea72050f90e1019079ffab9af`（A の `cherry-pick -x`） |
| D108 の文書（最初の版） | `aeb287d23e3d06d35d0221a0743f927d82c7937f` | `b0c5dc0f4865368936a8a0b0e82d1434fa15cacd`（`cherry-pick -x`） |
| 追加の実装（D106A-02・掃除の占有の試験） | `3021794046cf17bc23fd5d198a266282c8966933` | `b719af4c1fd8e89f372f23d491c3abfe4f888502`（`cherry-pick -x`、patch-id `5903e6209e7a8ea5bf9d24a5c8ce684b90797e68`） |
| 追加の文書（この版） | この文書を含むコミット（SHA は報告に記す） | 同じ |

- 実装の patch-id は両方 `be31cab84c0328c0005c512f06b3de6d907528c3`。
- 作業の開始時に、リモートとローカルの先頭が上の起点と一致し、両方の作業ツリーが空であることを確かめた。

## 3. 再現【実験】

すべての注入は sys.monitoring（LINE または INSTRUCTION）。凍結した写しは `git archive` で作った（D107＝`fed1a24`、D105＝`f01a86f`、D101＝`89b4794`）。

### 3.1 P107-01：掃除の予備で取り残される

- 条件：SCANS の上限 2、予備 1。`acquire` の後、`_dispose` の `self._commit(source_disposal=SourceDisposal.UNCONFIRMED)` の行（D107 1449・D105 1432・D101 1352）で一回中断し、`dispose` を三回呼ぶ（`p107_01.py`）。
- 中断の直後：状態は CLEANUP_INCOMPLETE、源の処分 0、claim は DISPOSING、SCANS は consumed 1・unresolved 1（`abandon(handle, None)`）。
- 以後の三回の `dispose`：毎回 BudgetExceeded の失敗が記録されるだけで何も変わらない。三つの凍結した版 × 両 UID × 両例外で同じ。
- 境目（`p107_01_grid.py`）：処分できるのは「仕事で使った量＋UNRESOLVED の掃除＋1 ≤ 上限」のときだけ。仕事の枠を使い切っていると、予備 r は r−1 回の中断まで耐える（上限 2〜6・予備 1〜5、140 通り×2 例外で予測との違い 0）。
- 影響の範囲（`strand_sweep.py`、最も厳しい予算）：取り残しは `dispose` だけ。行 493 点のうち 12、命令 3661 点のうち 76。点はすべて `budget.begin` が IN_PROGRESS を確定した後から UNCONFIRMED の代入の前までの窓（`Budget._commit` の代入の後、`SyntheticOwner._commit`、`_Life.__init__`、`_dispose` の当該行）。
- 実際の signal（乱数の遅れの SIGALRM→KeyboardInterrupt、15 秒）：凍結 D107 で取り残し UID 0 186／19643、UID 1000 188／20105。

### 3.2 P107-02：再走査の尾

- 凍結 D107（`p107_02.py`、予算に余裕：SCANS 4・予備 1）：行 400 点で二重 2（`_exclusive` の `if stopped:`、`_invocation` の `yield from ()`）、命令 3155 点で二重 14（`_rescan` の `try` の後の RETURN_CONST 1、`_invocation` 8、`_exclusive` 3、`rescan` 2）。予算に余裕が無いと（SCANS 3・予備 1）同じ点でやり直しが BudgetExceeded になり FAILED「mandatory rescan」。中断された再走査は会計が完了している。D105 も同じ数。
- 実際の signal では二重は 0（各 UID、中断できた約 1.6 万回のうち）。CPython 3.12.3 では尾の命令に eval breaker の点が無いため（下調べ 2.2）。それでもプロジェクトの中断の模型（どの行・どの命令でも中断できる）の上では二重の計上なので、指示どおり C4-N1 と同じ種類として扱った。

### 3.3 lock の出口

- 19 の `with self._lock:`（`Budget` 14、`OwnershipRegistry` 5）。出口の窓（with の処理に覆われない、`__exit__` の CALL まで）に計測で注入すると、lock が残る（`prepare`・`check_ceiling`・`prepare_claim`）か、回復の `abandon`・`status` が自分のフレームが残した lock を待って止まる（`consume`・`begin`・`commit_reservation`・`settle`、registry の `commit_claim`・`begin_disposal`・`release`・`status`）。下調べの動的な掃引で 48 点、すべて静的な窓の中。
- 本物の SIGALRM→KeyboardInterrupt を約 13.5 万回（各 UID）送って lock が残ったのは 0 回（下調べ）。8 章の根拠と合わせて、通常の実行では signal はこの窓に届かない。

## 4. 設計の案と選んだ理由【静的・実験（試作）】

### 4.1 P107-01

| 案 | 変わる所 | D101 の原則との合い方 | 良い点 | 悪い点 |
|---|---|---|---|---|
| **A（選んだ）** 失敗の処理で、源が戻ったら 1、記録が NOT_ATTEMPTED なら 0、それ以外は None で `abandon` | `_dispose` の失敗の処理だけ | 試行は源を呼ぶ前に記録されるので、NOT_ATTEMPTED は推測でなく記録された事実。`abandon` は一回の確定。UNCONFIRMED は繰り返さない | 最小。守られているクラスを変えない | acquire の同じ種類の箇所（14 章）は直さない。処理の中の二度目の中断は範囲外 |
| B 掃除の予約を `_Life` に記録し、やり直しで同じ予約を続ける | `_Life`・`_dispose`・`_settle_failed_disposal` | 最もよく合う | 予算を余分に使わない | 状態が増え、試験の範囲が広がる。やり直すまで IN_PROGRESS が開く |
| C UNCONFIRMED を確定してから `begin` | `_dispose` | 合う | 小さい | 取り残しが恒久的な unconfirmed に変わるだけ（源は呼ばれていないのに二度と処分しない） |
| （却下）予備を 2 以上に強制 | `AcquisitionPolicy` | ― | ― | r−1 回までの緩和にすぎない |

選んだ理由：D107 の文書 4.4 が挙げた原因（記録から源が呼ばれていないと分かるのに UNRESOLVED で残す）を直接直す。変更は失敗の処理の数行で、`abandon` の意味（`Budget`）は変えない。

### 4.2 P107-02

| 案 | 変わる所 | 合い方 | 良い点 | 悪い点 |
|---|---|---|---|---|
| **R1（選んだ）** `rescan(request)`。完了した鍵を `try` の中で `_Life` に一回で確定し、同じ鍵のやり直しは記録から答える | `rescan`・`_rescan`、`_Life` に欄を一つ。公開の関数の形が変わる（鍵は必須） | 完了を記録し、記録から回復し、会計を繰り返さない。一回の確定 | 呼び出し側のフレームを含めすべての点を塞ぐ。回数の制限なし | 呼び出し側が鍵を使い回す必要がある |
| R2 方式 (b)：中断を記録された失敗にしてやり直しを拒否 | `_exclusive`・`_invocation` まで | 合う | `try` の中はすでにこの形 | 尾（`rescan` の 2 命令、`_exclusive` の最後、呼び出し側）を塞げない。完了した再走査を FAILED にする |
| R3 owner ごとに一回 | `_rescan`、`_Life` | 合う | 単純 | 約束が変わり、既存の試験 2 件の変更に許可が要る |
| R4 完了の回数を報告し呼び出し側が照合 | `_Life` | 部分的 | 小さい | 照合しない呼び出し側は二重に計上する |

選んだ理由：指示（案 R1、鍵は必須）。R2 は尾を塞げず、R3 は約束の変更になる。

### 4.3 lock の出口

| 案 | 変わる所 | 良い点 | 悪い点 |
|---|---|---|---|
| **L1（選んだ）** 主張の範囲を明記し、静的な試験で根拠を守る。掃引では窓の点を「計測でだけ届く」と分ける | 試験と文書だけ | 守られているクラスを変えない。版ごとに根拠を再確認できる | CPython の版に依存（版を上げるたびに再確認）。トレーサーからは守れない |
| L2 lock を使わない確定（`_Gate` と同じ原子的な `setdefault`） | `Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims` | lock そのものが無くなる | 大きな作り直し、並行性の証明のやり直し。許可が要る |
| L3 回復の側で待たない（時間制限つきの取得） | `Budget`・`OwnershipRegistry` | 止まらない | lock は残り、その `Budget` は使えなくなる。許可が要る |

`try/finally` への置き換えは効果が無い（`finally` の普通の道筋も release の CALL の前は覆われない）。選んだ理由：指示（案 L1）。

## 5. 実装【静的】

### 5.1 P107-01（`_dispose` の失敗の処理、1487〜1497 行）

```python
            if handle is not None:
                cleanup = handle
                # the actual from the record (D108, P107-01): the attempt is recorded
                # BEFORE the source is called, so NOT_ATTEMPTED proves it never ran
                if returned:
                    actual: int | None = 1
                elif self._life.source_disposal is SourceDisposal.NOT_ATTEMPTED:
                    actual = 0
                else:
                    actual = None  # attempted, outcome unknown: held unresolved
                self._recover("accounting recovery", lambda: budget.abandon(cleanup, actual))
```

- 読むのは処理の時点の記録（`self._life`）。関数の始めに読んだ `life` は試行の記録の前の値なので使わない（変異 A3）。
- `abandon(handle, 0)` は IN_PROGRESS を SETTLED（actual 0）にする一回の確定（`Budget` の既存の振る舞い）。PREPARED・RESERVED なら従来どおり RELEASED（actual は使われない）。

### 5.2 P107-02（`_Life`・`rescan`・`_rescan`）

```python
    rescans: frozenset[Hashable] = frozenset()  # completed rescan requests (D108, P107-02)
...
    def rescan(self, request: Hashable) -> None:
        self._exclusive(lambda: self._rescan(request))

    def _rescan(self, request: Hashable) -> None:
        if request is None:
            raise TypeError("a rescan needs the caller's request key")
        life = self._life
        if life.state not in (OwnerState.RETAINED, OwnerState.VERIFICATION_PENDING):
            raise InvalidTransition(f"rescan from {life.state.value}")
        assert life.retained is not None
        if request in life.rescans:  # unhashable: TypeError here, before any change
            return  # this request's rescan is accounted: answered from the record
        try:
            self._spend(Resource.SCANS, 1)
            self._spend(Resource.READ_BYTES, len(life.retained))
            self._commit(rescans=life.rescans | {request})  # completed: one commit
        except BaseException as exc:
            self._fail_verification(f"mandatory rescan: {exc!r}")
            raise
```

- 鍵の確定は二つの消費の後、同じ `try` の中、`_commit` の一回の代入。したがって「鍵が記録されている ⇒ 二つの消費は確定済み」。鍵の確定の前（または確定の中）の中断は従来どおり記録された検証の失敗（FAILED）。
- 状態の検査は鍵の検査より前。FAILED・DISPOSING などの後の同じ鍵のやり直しは InvalidTransition（何も消費しない）。
- 鍵が None、または hash できない値なら、何も変えずに TypeError（`_rescan` の先頭、`try` の外）。
- `can_rescan` は変えていない（鍵に関係なく次の再走査が収まるかを答える）。

### 5.3 L1（試験と文書だけ）

`foundation.py` は変えていない。試験は 6.2・8 章。

## 6. 試験【実験】

### 6.1 新しい試験（`test_d108_c6_cleanup_rescan_lockexit.py`、98）

| 試験 | 数 | 凍結 D107 | 訂正の後 |
|---|---|---|---|
| `test_p107_01_an_interruption_before_the_attempt_record_still_disposes`（報告の場合：上限 2・予備 1・一回の中断の後 DISPOSED、掃除の予約は SETTLED actual 0） | 2 | 2 failed | passed |
| `test_an_attempted_disposal_with_an_unknown_outcome_stays_unresolved`（源の呼び出しの行での中断、源の中での中断：UNRESOLVED のまま、やり直しは InvalidTransition で拒否、予算は不変） | 4 | passed | passed |
| `test_one_interruption_never_exhausts_the_cleanup_reserve`（上限 2〜6・予備 1〜上限−1、仕事の枠を使い切って一回の中断） | 30 | 30 failed | passed |
| `test_repeated_interruptions_before_the_attempt_record_never_strand`（同じ点で三回の中断） | 2 | 2 failed | passed |
| `test_a_single_interruption_anywhere_never_strands_the_source`（6 操作 × 行・命令 × 2 例外、最も厳しい予算） | 24 | 4 failed（`dispose` の行・命令 × 2 例外） | passed |
| `test_p107_02_a_retry_after_the_tail_is_accounted_once`（報告の場合：`_exclusive` の `if stopped:` の行／`_rescan` の最後の RETURN の命令 × 2 予算 × 2 例外） | 8 | 8 failed | passed |
| `test_a_keyed_retry_after_any_interruption_never_double_counts_or_refuses`（行 416・命令 3257 点 × 2 予算 × 2 例外、不変条件を各点で） | 8 | 8 failed | passed |
| `test_an_interruption_in_the_caller_after_rescan_returned_is_answered_from_the_record` | 4 | 4 failed | passed |
| `test_every_new_key_is_a_new_rescan` | 1 | failed | passed |
| `test_the_request_key_is_required` | 1 | failed | passed |
| `test_a_recorded_key_survives_verification_pending` | 1 | failed | passed |
| `test_l1_the_analysis_is_for_cpython_3_12` | 1 | passed | passed |
| `test_l1_every_lock_block_is_found` | 1 | passed | passed |
| `test_l1_no_lock_exit_window_can_run_a_signal_handler` | 1 | passed | passed |
| `test_l1_a_breaker_inserted_into_an_exit_window_is_detected`（CALL・JUMP_BACKWARD・RESUME・CALL_FUNCTION_EX） | 4 | passed | passed |
| `test_l1_held_locks_occur_only_at_exit_window_points`（6 操作） | 6 | 1 failed（`rescan`：鍵の引数が無いため） | passed |
| 合計 | 98 | **61 failed／37 passed** | **98 passed** |

- 凍結 D107 での実行（`red_on_frozen_d107_full.txt`）：試験のファイルを凍結 D107 の写しに置き、補助の関数 `_rescan` の一行 `owner.rescan(key)` を `owner.rescan()` に替えただけ（D107 には鍵の引数が無い）。失敗の内容は意味の上の失敗：P107-01 は掃除の予約が UNRESOLVED（`[(UNRESOLVED,1,0)] != [(SETTLED,1,0)]`）と BudgetExceeded、境目は BudgetExceeded「scans: 1 requested, 0 available」、掃引は `STRANDED 12`（行）・`STRANDED 76`（命令）、P107-02 は会計が二回分、予算が厳しいと BudgetExceeded。鍵の約束そのものの試験 3 と `rescan` の lock の掃引 1 は、D107 に鍵が無いことによる失敗。L1 の静的な試験は D107 でも通る（コードの出口の形は D107 と同じで、L1 は根拠の固定であって訂正ではない）。
- `test_an_attempted_disposal_with_an_unknown_outcome_stays_unresolved` は D107 でも通る（D107 も試行の後は UNRESOLVED）。訂正がこの振る舞いを壊さないことを守る試験（変異 A2・A3 を検出）。

### 6.2 L1 の試験の中身

- `_lock_blocks(code)`：`LOAD_FAST self`・`LOAD_ATTR _lock`・`BEFORE_WITH` の並びで `with self._lock:` を見つけ、例外の表から with の処理（`WITH_EXCEPT_START` に至る target）を特定し、その処理に覆われない命令を、入口の隙間（`BEFORE_WITH` の後、最初の覆われた命令の前）と、出口（覆われない連続の始めから最初の `CALL 2` まで）に分ける。`__exit__` の CALL の後の命令（`POP_TOP`・`RETURN_VALUE` など）は lock の解放の後なので数えない。
- `_window_violations(block)`：(a) 入口の隙間が空でない、(b) 出口の窓の `__exit__` の CALL の前に eval breaker の命令がある、(c) 窓の命令が `NOP`・`SWAP`・`LOAD_CONST` 以外（コードを走らせうる）、(d) 出口の形が `LOAD_CONST None`×3・`CALL 2` でない、のどれかを違反とする。(b) は指示の条件、(c)・(d) はより強い条件として加えた（例えば窓の `LOAD_ATTR` は property を通じて Python のコードを走らせうるので (b) だけでは足りない）。
- 版の検査：`sys.version_info[:2] == (3, 12)` と `sys.implementation.name == "cpython"` を assert する。他の版では失敗し、再確認を求める文を出す（`l1_version_guard.txt`：3.13・3.11 を模すと失敗、実際の 3.12.3 で通る）。skip は使っていない。
- 変異の試験：実際の窓の命令列を、同じ長さの別の命令で上書きした code object（実行はしない）を作り、静的な検査が違反を出すことを確かめる。CALL は 3 つの cache の単位を持つので `SWAP`＋`LOAD_CONST`×3 の 8 byte に、他の三つは一つの `LOAD_CONST` に上書きする。

### 6.3 既存の試験の変更（`rescan` に鍵を足すだけ。assertion は変えていない）

| ファイル | 試験 | 変更 |
|---|---|---|
| `test_c6_foundation.py` | `test_repeated_scans_are_each_accounted` | `owner.rescan()` ×3 → `owner.rescan("rescan-1")`・`("rescan-2")`・`("rescan-3")`（三回目は新しい鍵なので、従来どおり BudgetExceeded に届く） |
| `test_c6_foundation.py` | `test_invalid_transitions_are_refused` | `"rescan": owner.rescan` → `"rescan": lambda: owner.rescan("rescan")` |
| `test_d97_c6_corrections.py` | `test_a_failed_mandatory_rescan_persists_after_a_good_disposal` | `owner.rescan()` ×2 → `("rescan-1")`・`("rescan-2")`（二回目は新しい鍵なので、従来どおり BudgetExceeded→FAILED） |
| `test_d103_c6_exclusive_gate.py` | `Reentrant.__call__`（`test_a_reentrant_call_is_refused_without_effect` が使う） | `self.owner.rescan` → `lambda: self.owner.rescan("rescan")` |
| `test_d105_c6_exception_propagation.py` | `_case`（30 の組の試験が使う呼び出しの表） | `"rescan": owner.rescan` → `"rescan": lambda: owner.rescan("rescan")` |
| `test_d107_c6_exception_chain.py` | `_armed_owner`（P106 の連鎖の試験が使う呼び出しの表） | `"clock@rescan": owner.rescan` → `"clock@rescan": lambda: owner.rescan("rescan")` |

- ほかに `rescan` を呼ぶ既存の試験は無い（`grep` で確認）。D105・P106 の表の試験は呼び出しが lambda を一段通るようになったが、比べているのは例外の同一性・連鎖・状態で、表は凍結 D101 と同一のまま（9 章）。

## 7. 掃引【実験】

出力は両 UID で同一（`counts_d108_uid{0,1000}.txt`、UID の行を除いて `diff` が空）。

### 7.1 P107-01：一回の中断の掃引（最も厳しい予算 SCANS＝仕事＋1・予備 1、中断の後 `dispose` を最大三回）

| 監視 | 操作 | 点 | 訂正の後（各例外） | 凍結 D107（各例外） |
|---|---|---|---|---|
| 行 | acquire | 2203 | disposed 2203 | disposed 2199 |
| 行 | rescan | 416 | disposed 416 | disposed 400 |
| 行 | submit | 423 | disposed 423 | disposed 422 |
| 行 | pass | 40 | disposed 40 | disposed 39 |
| 行 | fail | 44 | disposed 44 | disposed 43 |
| 行 | dispose | 497 | disposed 389・unconfirmed 108 | **STRANDED 12**・disposed 374・unconfirmed 107 |
| 命令 | acquire | 17403 | disposed 17403 | disposed 17375 |
| 命令 | rescan | 3257 | disposed 3257 | ― |
| 命令 | submit | 3297 | disposed 3297 | ― |
| 命令 | pass | 199 | disposed 199 | ― |
| 命令 | fail | 238 | disposed 238 | ― |
| 命令 | dispose | 3689 | disposed 2862・unconfirmed 827 | **STRANDED 76**・disposed 2765・unconfirmed 820（下調べ） |

- 訂正の後、取り残し 0（合計 disposed 61542・unconfirmed 1870、`RuntimeError` と `KeyboardInterrupt` で同じ）。unconfirmed は UNCONFIRMED の記録の後の中断で、D101 の設計どおり処分を繰り返さない（14 章）。
- 点の数が D107 より少し多いのは、訂正で `_dispose` の処理と `_rescan` に行・命令が増えたため。
- 凍結 D107 の命令の行の一部（―）は、`counts` の D107 の写しでの実行が P107-02 の部で止まった（D107 の `_Life` に `rescans` が無い）ので、下調べ（`strand_d107_*`）の数を載せた。

### 7.2 P107-02：鍵つきの掃引（一回の中断の後、同じ鍵で一回やり直す）

| 監視 | 予算 | 点 | clean | recorded | DOUBLE | REFUSED |
|---|---|---|---|---|---|---|
| 行（owner のコード＋`Budget._commit`＋`OwnershipRegistry._commit`） | ample（SCANS 4・予備 1） | 416 | 31 | 385 | 0 | 0 |
| 行 | tight（SCANS 3・予備 1） | 416 | 31 | 385 | 0 | 0 |
| 命令（owner のコード） | ample | 3257 | 131 | 3126 | 0 | 0 |
| 命令 | tight | 3257 | 131 | 3126 | 0 | 0 |

- 各欄は `RuntimeError` と `KeyboardInterrupt` で同じ。clean＝やり直しが成功し会計は一回分。recorded＝中断された再走査が検証の失敗を記録した（FAILED。やり直しは InvalidTransition で拒否され、予算は変わらない）。凍結 D107 は二重が行 2・命令 14、tight で同じ点が REFUSED（下調べ）。
- 内訳（`keyed_detail_d108_uid0.txt`、ample）：
  - 鍵が記録されて RETAINED（尾での中断、やり直しは記録から答えた）：行 2・命令 15。凍結 D107 で二重だった点（行 2・命令 14）と `try` の終わりの 1 命令。
  - 鍵が記録されて FAILED：行 1（`SyntheticOwner._commit` の `return`）・命令 2（`_commit` の代入の後、`_rescan` の `_commit` から戻った直後）。代入は済んだが `try` の中で例外が起きた点。二つの消費は確定済み（不変条件どおり）で、検証の失敗が記録され、やり直しは InvalidTransition（予算は変わらない）。fail closed として開示する（13 章 C2）。
  - 鍵なしで FAILED・会計は一回分：行 13・命令 88（二つ目の消費の後、鍵の代入の前）。D107 と同じく記録された失敗。
  - 鍵なしで FAILED・会計は途中まで、または無し：行 371・命令 3036。
  - 鍵なしで RETAINED・会計無し（仕事の前の中断）：行 29・命令 116。
- 不変条件「鍵が記録されていれば二つの消費は確定済み」は全点で成り立った（試験の `_check_recorded_keys`）。

### 7.3 lock の出口：計測による掃引（`Budget`・`OwnershipRegistry` の lock を使う関数の全命令、`KeyboardInterrupt`）

| 操作 | 点 | 計測でだけ届く（窓の点で lock が残る） | 違反（窓の外で lock が残る） | lock は解放 | 届いた窓の点（異なり） |
|---|---|---|---|---|---|
| acquire | 1323 | 136 | 0 | 1187 | 35 |
| rescan | 172 | 18 | 0 | 154 | 9 |
| submit | 172 | 18 | 0 | 154 | 9 |
| pass | 0 | ― | ― | ― | 0 |
| fail | 0 | ― | ― | ― | 0 |
| dispose | 263 | 30 | 0 | 233 | 30 |
| 合計 | 1930 | **202** | **0** | 1728 | |

- 試験では、各インスタンスの `_lock` を待たない代わり（`_ProbeLock`：取れなければ `_WouldBlock` を送出）に替え、残った lock を停止なしで観測する（バイトコードは同じ。`Budget` のクラスは変えない）。窓の点で解放された例は 0（試験が assert）。
- 静的な一覧：19 の lock の区画、21 の出口（`abandon` に 2、他に 1 つ）、入口の隙間 0、窓の命令 96（`__exit__` の CALL を含む。前は `LOAD_CONST` 63・`SWAP` 11・`NOP` 1）、違反 0。下調べの「86 命令」は区画ごとに最初の出口だけを数えていた。D108 の試験はすべての出口を数える。

### 7.4 実際の signal（試験の集合に入れない再現の手順、`signal_owner_d108.py`・`signal_probe.py`）

乱数の遅れ（dispose 1〜400 µs、rescan 1〜120 µs）の一回の SIGALRM。handler は測る呼び出しの間だけ KeyboardInterrupt を送出する。各場合 15 秒。

| 木・UID | P107-01 dispose（中断できた回のうち） | P107-02 rescan ample | P107-02 rescan tight |
|---|---|---|---|
| D108・UID 0 | runs 19901：disposed 4762・unconfirmed 1133・**STRANDED 0** | runs 18704：clean 472・recorded 13858・**DOUBLE 0** | runs 16537：clean 391・recorded 12620・**REFUSED 0・DOUBLE 0** |
| D108・UID 1000 | runs 16594：disposed 4015・unconfirmed 952・**STRANDED 0** | runs 20204：clean 526・recorded 15798・DOUBLE 0 | runs 20299：clean 511・recorded 15805・REFUSED 0・DOUBLE 0 |
| 凍結 D107・UID 0 | runs 19643：**STRANDED 186**・disposed 4554・unconfirmed 1091 | runs 22834：clean 501・recorded 16179・DOUBLE 0 | runs 21385：clean 460・recorded 15603・REFUSED 0 |
| 凍結 D107・UID 1000 | runs 20105：**STRANDED 188**・disposed 4541・unconfirmed 1164 | runs 21461：clean 500・recorded 15760・DOUBLE 0 | runs 20877：clean 410・recorded 15608・REFUSED 0 |

- lock の出口（`signal_probe.py`、D108、20 秒、20 µs の間隔の timer）：UID 0：loops 137809・KeyboardInterrupt の送出 135005・lock が残った回 **0**・着地点 79（`Budget` の関数への着地あり、`OwnershipRegistry` への着地 0。点検者の別の計測では registry にも着地があり lock は残らなかった：8 章 3、D110 で訂正）。UID 1000：loops 138577・送出 135731・lock が残った回 **0**・着地点 81。
- 実際の signal での P107-02 の二重は D107 でも 0（3.2）。R1 は模型の上の穴を塞ぐ訂正で、実際の signal の数は変わらないことの確認として載せる。

## 8. L1 の主張の境界と根拠

**主張の版（D110 で訂正、F04）**：CPython 3.12.3 で確認済み。ほかの 3.12.x では、静的な試験がその場の interpreter の命令の並びを毎回確かめる。3.13 以後・free-threaded・トレーサーは主張しない。（D108 の元の文は「CPython 3.12.3 では」とだけ書き、コードの版の検査が 3.12 の全体を通すことと合っていなかった。コードの版の検査は 3.12 のまま。どの命令が eval breaker を検査するかの分類は、下の 1 の v3.12.3 のソースを読んで決めたもの。）

**主張**：通常の実行（GIL のある build、トレーサー・計測の仕組みなし）では、signal の handler と非同期の例外（`PyThreadState_SetAsyncExc`）は、`foundation.py` の 19 の `with self._lock:` の入口の隙間と出口の窓に届かない。したがって、それらによる中断で lock が残ることは無い。

**主張しない**：free-threaded の build、CPython 3.13 以降（と 3.11 以前）、他の実装、トレーサー・プロファイラ・sys.monitoring などの計測の仕組み（窓に届く：7.3）、C の水準の中断、プロセスの終了、`Budget`・registry の lock を他の thread が持つ場合の公平性。

**根拠**：

1. 読んだソース（CPython v3.12.3、公開のソース、SHA-256 は付録）：
   - `Python/bytecodes.c`：`CHECK_EVAL_BREAKER()` を含む命令は `CALL`・`CALL_BUILTIN_CLASS`・`CALL_BUILTIN_FAST_WITH_KEYWORDS`・`CALL_FUNCTION_EX`・`CALL_METHOD_DESCRIPTOR_FAST_WITH_KEYWORDS`・`CALL_NO_KW_BUILTIN_FAST`・`CALL_NO_KW_BUILTIN_O`・`CALL_NO_KW_METHOD_DESCRIPTOR_FAST`・`CALL_NO_KW_METHOD_DESCRIPTOR_NOARGS`・`CALL_NO_KW_METHOD_DESCRIPTOR_O`・`CALL_NO_KW_STR_1`・`CALL_NO_KW_TUPLE_1`・`JUMP_BACKWARD`・`INSTRUMENTED_JUMP_BACKWARD` の 14（数えた）。`RESUME` は `eval_breaker && oparg < 2` で `handle_eval_breaker` へ（145 行）。Python から Python への CALL は frame を積んで、呼ばれた側の `RESUME` で検査する。
   - `Python/ceval_macros.h`：`CHECK_EVAL_BREAKER()` の定義（117 行）。
   - `Python/ceval.c`・`Python/ceval_gil.c`：`handle_eval_breaker` → `_Py_HandlePending`（1021 行）→ `handle_signals`（840 行）・非同期の例外（451 行）。signal の handler と非同期の例外は、ここ以外では走らない。
   - `Modules/_threadmodule.c`：`acquire_timed`（95〜125 行）。lock の取得が中断された（`PY_LOCK_INTR`）ときだけ pending calls を走らせ、取得できたときは走らせない。よって `BEFORE_WITH` の `__enter__` の中で handler が走るのは lock を持つ前だけ。
2. 測った数（8 章の試験と 7.3）：19 の区画、21 の出口、入口の隙間 0、窓の命令 96（`__exit__` の CALL の前は `LOAD_CONST` 63・`SWAP` 11・`NOP` 1 だけ）、eval breaker の命令 0。窓の唯一の CALL は `__exit__`（`threading.Lock` の C の関数）で、その検査は呼び出しが戻った後（lock の解放の後）。
3. 実測：本物の SIGALRM→KeyboardInterrupt で lock が残った回数 0（下調べ 約 13.5 万回×2 UID、D108 約 13.8 万回×2 UID でも 0）。registry の関数への着地（D110 で訂正、F05）：D108 は「registry への実 signal の着地は 0」と書いたが、C6-A 最終の内部点検の計測（`out/rsig/lock.txt`、点検者の二つの木（A・B）× 2 UID、各 10 万回）では 10 万回あたり 1,584〜1,779 回着地し（A の木で UID 1000 が 1,584・UID 0 が 1,779、B の木で UID 1000 が 1,749・UID 0 が 1,707）、lock が残った回は 0 だった。D108 の下調べと 7.4 の計測が着地 0 だった理由は未確認（未確認の項目。計測の打ち方の違いによる可能性があるが、D110 では再計測も比較もしていない）。registry の部分にも、静的な根拠に加えて点検者の実測がある。
4. 版の依存：試験は 3.12 以外で失敗する。主張の版は上のとおり（3.12.3 で確認済み、ほかの 3.12.x は静的な試験が毎回確かめる）。版を上げるときは、上の 1 を新しい版で読み直し、試験の `_is_breaker` と `WINDOW_ALLOWED` を見直す。

## 9. 保存した性質【実験】

| 性質 | 結果 |
|---|---|
| D105 の 30 の組（境界×例外）の表（`matrix_d108.py`、D108 の木と凍結 D101） | 両 UID でバイト単位で同一（30 行） |
| P106 の連鎖の表（`chain_d108.py`） | 両 UID で、先頭の行（UID と木の名前）を除いてバイト単位で同一（108 行） |
| D107 の C4-N1 の掃引（`submit_sweep.py`、行 423・owner の命令 3297 点 × 2 例外） | 違反の点 0（両 UID） |
| D107 の `Budget` の命令の掃引（`budget_sweep.py`） | 両 UID・両例外で 484 点：lock が残る／deadlock 18（D107 の 8 章と同じ `Budget.prepare`・`Budget.consume` の正常な出口の窓 `SWAP`・`LOAD_CONST`×3・`__exit__` の `CALL` の手前。L1 の静的な試験の窓に含まれ、計測でしか届かない点）、照合した点 466、違反の点 0 |

- `matrix_d108.py`・`chain_d108.py` は D107 の `matrix_d105.py`・`chain.py` の写しで、`rescan` が鍵を取るときだけ鍵を渡す（`inspect.signature` で判定）。凍結 D101 では従来どおり鍵なしで呼ぶ。

## 10. 変異【実験】

最終の木の写し三つ（`/tmp/d108/mut{1,2,3}`、venv は wt-a の固定版）で、各変異を一か所ずつ入れ、C6-A の全試験を `-x`（最初の失敗で止める）で走らせ、試験の後に `foundation.py` がバイト単位で元に戻ったことを確かめた（`mutfull_x.py`）。`-x` は時間の短縮のため（C6-A の全試験は約 150 秒）。D108 の変異は、別に D108 の試験のファイルだけを `-x` なしで走らせ、検出した試験の一覧を取った（`m_d108_full.txt`）。

### 10.1 D108 の変異

`m_d108_full.txt`（D108 の試験のファイル 98 だけ、`-x` なし、最終の版の試験）と `m_d108.txt`（C6-A の全試験、`-x`）。

| 変異 | D108 の試験（98） | 検出した試験 | C6-A 全部（`-x`） |
|---|---|---|---|
| A1 NOT_ATTEMPTED でも `abandon(handle, None)`（D107 の形に戻す） | 38 failed | 報告の場合・境目（上限 2〜6・予備 1〜5）・繰り返しの中断・取り残しの掃引 | 検出 |
| A2 試行の後も 0 で精算（UNCONFIRMED を 0 に） | 4 failed | 結果不明は UNRESOLVED のまま | 検出 |
| A3 古い記録を読む（試行の前に読んだ局所の `life`） | 4 failed | 結果不明は UNRESOLVED のまま | 検出 |
| R1-M1 鍵の検査を除く | 23 failed | 尾の赤の試験・鍵つきの掃引・呼び出し元の境目・新しい鍵・鍵は必須・VERIFICATION_PENDING | 検出 |
| R1-M2 鍵の確定を `try` の外（後）へ移す | 8 failed | 鍵つきの掃引 | 検出 |
| R1-M3 鍵の確定を二つの消費の前へ移す | 8 failed | 鍵つきの掃引 | 検出 |

- L1 の変異（窓に `CALL`・`JUMP_BACKWARD`・`RESUME`・`CALL_FUNCTION_EX` を差し込む）は、試験 `test_l1_a_breaker_inserted_into_an_exit_window_is_detected`（4）の中で、`foundation.py` を変えずに命令の列を作り替えて行い、4 とも違反として検出される（6.2）。
- 各変異の後、`foundation.py` は元とバイト単位で同一（`restored identical: True`）。

### 10.2 既存の変異の再実行

最終の木の上で、C6-A の全試験（939）を `-x` で走らせた（各変異は最初の失敗で止まるので、失敗の数は 1。検出の有無だけを見る）。

| 集合 | 検出 | 適用されない | 生き残り |
|---|---|---|---|
| D105 の M1（`mut_d105`、`m_d105.txt`） | 1 | 6（M2〜M6・M3b：D107 の P106-01 で `raise stopped.pop()` の行が無くなった。移植の M2'〜M6' は P106 の集合で検出） | 0 |
| D105 の移植 G2'・H1'（`re_ports_d105`、`m_ports105.txt`） | 2 | 0 | 0 |
| P106 の集合 P1・P1b・M5x・M1・M2'・M3'・M3b'・M4'・M5'・M6'（`mut_p106`、`m_p106.txt`） | 10 | 0 | 0 |
| D107 の N1〜N6（N4b を含む 7、`mut_d107`、`m_d107.txt`） | 7 | 0 | 0 |
| D103 の G1〜G8（`m_g.txt`、G1 は三つのファイルで `m_g1.txt`） | 7（＋G1 1） | 1（G2 → G2'） | 0 |
| D103 の挑戦の H1〜H3（`m_h.txt`） | 2 | 1（H1 → H1'） | 0 |
| D101（`m_d101.txt`） | 10 | 4（N6・N7・N11・N12） | 0 |
| D101 の訂正版（`m_d101b.txt`） | 2 | 0 | 0 |
| D101 の移植（`m_d101ports.txt`） | 4 | 0 | 0 |
| D99（`m_c6.txt`） | 10 | 2（M3・M8c → N2・N12 に移植） | 0 |
| D97 由来（`m_c6d97.txt`） | 11 | 0 | 0 |

- 生き残った変異は 0。適用されない変異は D107 の記録と同じ（G2・H1・N6・N7・N11・N12・M3・M8c と、P106-01 で形の変わった D105 の M2〜M6・M3b）で、同じ意味の移植が検出される。
- 三つの写しとも、全部の実行の後に `foundation.py` は元とバイト単位で同一（`done1`〜`done3` の `restored`）。

## 11. 回帰と静的検査【実験】

### 11.1 環境と命令

Python 3.12.3、Linux。fd の上限は既定（`ulimit -n` 20000、D108 では `ulimit` を設定しない）。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot PYTHONPATH=/tmp/d81-nonroot`、UID 0 は root で、basetemp を root の 0700 のディレクトリ（`/root/d108-basetemp/bt/...`）に置く。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。各試験の行に有効 UID を出す plugin（`euidplug`、D107 の文書 10.2 に全文）で実際の UID を確かめた。

UID 1000（`reg/nonroot.sh`）：

```bash
cd <worktree>
setpriv --reuid=1000 --regid=1000 --clear-groups env -i PATH=/usr/bin:/bin HOME=/tmp/d81-nonroot PYTHONPATH=/tmp/d81-nonroot \
  <worktree>/.venv/bin/python -B -m pytest -q -s -p no:cacheprovider -p euidplug \
  -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning \
  <files>
```

UID 0（`reg/root.sh`）：

```bash
install -d -o root -g root -m 0700 /root/d108-basetemp/bt
cd <worktree>
PYTHONPATH=/tmp/d81-nonroot <worktree>/.venv/bin/python -B -m pytest -q -s -p no:cacheprovider -p euidplug \
  --basetemp=/root/d108-basetemp/bt/<name> \
  -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning \
  <files>
```

（B の venv は wt-b の `.venv`、`uv.lock` の同じ版。）

### 11.2 集合の定義（D107 の集合、全文）

A（51 ファイル、`a_set107.txt`）：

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

B（61 ファイル、`b_set107.txt`）：A の 51 に次の 10 を加えたもの（順は `b_set107.txt` のとおり）：

```text
tests/unit/test_d70_b_export.py
tests/unit/test_d70_b_scenarios.py
tests/unit/test_d72_b_lifecycle.py
tests/unit/test_d74_b_lifecycle_formal.py
tests/unit/test_d76_b_corrections.py
tests/unit/test_d81_b_real_replay.py
tests/unit/test_d83_b_real_replay.py
tests/unit/test_d85_b_diag_codec.py
tests/unit/test_d85_b_real_replay.py
tests/unit/test_d87_b_lease_real_replay.py
```

加えて、C6-A のディレクトリ全体（`tests/prototypes/c6_foundation`、P106 の連鎖の試験と D108 の試験を含む）と、B の D80 の二つ（`tests/unit/test_d76_b_corrections.py tests/unit/test_d74_b_lifecycle_formal.py -k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`）。

- `test_wp10_cli_process` はどの実行の集合にも含まれない。したがって「それを含む実行が失敗したときだけ `ulimit -n 1024` で単独に再実行する」の条件は生じなかった。

### 11.3 結果

開始 2026-12-05T22:16:07Z、終了 22:36:40Z（`reg/runs/start.txt`・`end.txt`）。各実行の各試験の有効 UID を plugin `euidplug` が出力し、数えた。

| 実行 | 結果 | 有効 UID（試験の数） | `ulimit -n` |
|---|---|---|---|
| A の D107 の集合（51 ファイル）・UID 1000 | 1893 passed | 1000（1893） | 20000（既定） |
| A の D107 の集合・UID 0 | 1893 passed | 0（1893） | 20000 |
| B の D107 の集合（61 ファイル）・UID 1000 | 2016 passed | 1000（2016） | 20000 |
| B の D107 の集合・UID 0 | 2016 passed | 0（2016） | 20000 |
| B の D80 の二つ・UID 1000 | 2 passed（34 deselected） | 1000（2） | 20000 |
| B の D80 の二つ・UID 0 | 2 passed（34 deselected） | 0（2） | 20000 |
| A の C6-A の全試験・UID 1000 | 939 passed | 1000（939） | 20000 |
| A の C6-A の全試験・UID 0 | 939 passed | 0（939） | 20000 |
| B の C6-A の全試験・UID 1000 | 939 passed | 1000（939） | 20000 |
| B の C6-A の全試験・UID 0 | 939 passed | 0（939） | 20000 |

- 失敗 0・エラー 0・skip 0。`-W error::ResourceWarning` で警告による失敗も 0。
- D107 の集合の数は D107 と同じ（A 1893・B 2016）。D108 の新しい試験（98）は D107 の集合の定義に入らないので、C6-A の全試験（D107 の 841＋98＝939）で走らせた。

### 11.4 静的検査（両 branch、実装のコミットの上で、`static_{a,b}.txt`）

| 検査 | A（`d60e57c`） | B（`c6c32d6`） |
|---|---|---|
| `ruff format --check .` | 381 files already formatted | 428 files already formatted |
| `ruff check .` | All checks passed | All checks passed |
| `mypy` | no issues in 381 source files | no issues in 428 source files |
| `PYTHONPATH=src lint-imports` | 10 kept, 0 broken | 10 kept, 0 broken |
| `python tools/secret_scan.py --mode index` | rc 0 | rc 0 |
| `python tools/secret_scan.py --mode commit --rev HEAD` | rc 0 | rc 0 |

ruff・mypy・lint-imports は `wt-a` の固定した venv の実行ファイルを、各 branch の作業ツリーで呼んだ。文書のコミットの後にも index と commit の走査をかける（報告に記す）。

## 12. 両 branch の一致と保護された部分【実験・静的】

- 実装のコミットは A（`d60e57c`）で作り、B に `cherry-pick -x` で適用した（`c6c32d6`）。patch-id は両方 `be31cab84c0328c0005c512f06b3de6d907528c3`。
- AST の比較（凍結 D107 の `foundation.py` と D108、`ast_diff.txt`）：変わったのは `collections.abc` の import（`Hashable`）、`_Life`、`SyntheticOwner`（の `_dispose`・`rescan`・`_rescan`）だけ。`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`SyntheticOwner._exclusive`・`SyntheticOwner._invocation`・`SyntheticOwner.can_rescan` は **IDENTICAL**。
- `-x` で走らせた変異の写しの D108 の試験のファイルは、最終の版と、整形・型の注釈・未使用の変数の名前・assert の分割・補助の関数（`_state`・`_pending`）だけが違う（振る舞いは同じ）。`m_d108_full.txt` は最終の版の試験のファイルを写してから走らせた（写しの `tests/prototypes/c6_foundation/` の 11 の `.py` ファイルがすべて最終の版とバイト単位で同一であることを確かめた）。

## 13. 実装した agent 自身の確認（独立の審査ではない）

| # | 問い | 結果 |
|---|---|---|
| C1 | 案 A で、源が「呼ばれたが戻らない」のに NOT_ATTEMPTED のままになる道はあるか | 無い。`self._commit(source_disposal=UNCONFIRMED)` の代入が源の呼び出しの直前にあり、代入の前の中断では源は呼ばれていない。代入の後は UNCONFIRMED（None→UNRESOLVED）。試験 `..._unknown_outcome_stays_unresolved` と変異 A2・A3 で固定 |
| C2 | R1 で、鍵の代入の後・`try` の終わりの前の中断が FAILED を記録する（7.2 の行 1・命令 2）。完了した再走査を失敗にしてよいか | 二つの消費は確定済みで、不変条件は成り立つ。呼び出し元は応答を得ていないので、D97・D101 の「中断された必須の再走査は検証の失敗」の規則のまま fail closed とした。やり直しは InvalidTransition で、予算に触れない。仕様の判断として合同の審査に挙げる（15 章） |
| C3 | 鍵の検査を状態の検査の後に置いたので、FAILED の後の同じ鍵のやり直しは「記録から答える」でなく InvalidTransition になる | 意図どおり。FAILED の後に成功を返すと、検証の失敗を隠す。何も消費しない点は同じ |
| C4 | `can_rescan` は鍵を見ないので、記録済みの鍵のやり直しでも False を返しうる | 開示する。`can_rescan` は「次の新しい再走査が収まるか」を答える問い合わせで、変えていない |
| C5 | `_Life.rescans` は鍵を際限なく溜める | 再走査の回数は予算（SCANS）で上限がある。鍵の数は消費した再走査の数を超えない |
| C6 | L1 の静的な試験が、窓の命令を少なく見積もる（見逃す）道はあるか | 出口は「覆われない連続の始めから最初の `CALL 2` まで」。連続が `CALL 2` に届かずに覆われた命令に戻れば試験が失敗する。出口の形（`LOAD_CONST None`×3・`CALL 2`）と許す命令の一覧の両方で確かめる。入れ子の with は対象に無い（入れ子なら内側の処理の範囲を外側の窓に数えるので、多めに見積もる側に倒れる） |
| C7 | 計測の掃引で `_ProbeLock` に替えると、窓の命令が変わらないか | 窓の命令は `Budget` のバイトコードで、インスタンスの属性に依らない。`__exit__` が Python の関数になるのは窓の外（CALL の中） |
| C8 | 実際の signal の試行の handler 自身が、測る呼び出しの外で KeyboardInterrupt を送出しないか | `ARMED` の旗で、測る呼び出しの間だけ送出する。`except` に入ってから旗を下ろすまでに eval breaker の点は無い |

## 14. 残る限界

1. **acquire の中の同じ種類の箇所（直していない）**：`acquire` で、`begin` の後、読み込み・組み立ての前に中断すると、READ_BYTES（下調べで 24 点）・WRITE_COPY_BYTES（2 点）の予約が UNRESOLVED で残る。acquisition は失敗し（FAILED）、源の取り残しにはならない。影響は完了の報告に「accounting is unresolved」（`accounting_unresolved=True`）が出ることだけ。D108 の範囲（掃除の予約）の外として残す。
2. **失敗の処理の中の中断（D110 で訂正、F02）**：D108 はここを「案 A の処理の中の二度目の中断（範囲外）。一回の中断の型の外」と書いたが、この境界は不完全だった。操作が**自然に失敗し**（源の読み込み・組み立て・源の `dispose` の失敗、予算の拒否）、**その失敗の処理の中に一回の中断が入る**と、一回の中断の型の中で予約が IN_PROGRESS／RESERVED のまま残り、`dispose` でも閉じなかった（C6F-N1、凍結 D105 から既存）。dispose の失敗の記録の前（点 025）で中断されると、源自身の例外も記録から失われた（026 は 177fee2 でも記録が残っていた。D111 で訂正、H02）。これは D110 が扱う（`docs/reviews/D110_C6F_N1_FAILURE_PATH_CLOSURE.md`）。D110 の後は、中断された閉じる処理の予約を lifecycle の記録に残し、次の `dispose` が記録から閉じる。中断が二回入る場合（一回目が失敗の原因、二回目が `abandon`）も同じ。
3. **UNCONFIRMED は繰り返さない**：UNCONFIRMED の記録の後の中断（行 108・命令 827 点）では、源が実際には呼ばれていなくても（源の呼び出しの行での中断）処分を繰り返さない。D101 の設計どおり（試行の後は結果不明として扱う）。
4. **R1 の鍵の後の FAILED**：13 章 C2。
5. **R1 は公開の関数の形を変える**：`rescan` は鍵が必須。呼び出し側は同じ要求のやり直しに同じ鍵を使う責任を持つ。違う鍵は新しい再走査として会計される。
6. **L1 は CPython の版に依存する（D110 で訂正、F04・F05）**：CPython 3.12.3 で確認済み。ほかの 3.12.x では、静的な試験がその場の interpreter の命令の並びを毎回確かめる。3.13 以後・free-threaded・トレーサーは主張しない（8 章）。3.12 以外では試験が失敗する。registry の関数の部分は、D108 は「実測が無い（静的な根拠だけ）」と書いたが、点検者の実測で着地があり、lock が残った回は 0 だった（8 章 3）。
7. 一回の中断の型：二回目の中断、C の水準の非同期の中断、プロセスの終了は含まない（D99 以来の範囲）。
8. **D106A-02 の表示は `completion()` の欄だけ**：`state` は UNACQUIRED のまま、`failures` も空のまま（失敗は dispose が記録する）。`state` を変える案は、D101 の遷移の表と既存の試験を変えるので採らなかった（17.3）。
9. **Codex の D106 会計表の条件ごとの照合は未確認**：表と報告の全文はこの session に無い。D106A-02 の 24 条件と掃除の 16 条件は、指示に書かれた点と型に当たる点を掃引で網羅して確かめた。D106A-01 の内容はこの session に無い（未確認の項目、触れていない）。

## 15. 合同の最終審査への要件の提案【提案】

1. P107-01：凍結 D107 で取り残しが再現し、D108 で 0 になること（7.1・7.4）を独立に確かめる。`abandon(handle, 0)` が「源が呼ばれていない」ことの記録に基づくこと（5.1、試行の記録の位置）を読む。
2. P107-02：「鍵が記録されていれば二つの消費は確定済み」が、鍵の確定の位置（`try` の中、二つの消費の後、一回の代入）から成り立つことを読む。鍵の後の FAILED（13 章 C2）を受け入れるか、仕様として決める。
3. `rescan` の公開の形の変更（鍵が必須）と、既存の試験の変更が鍵を足すだけであること（6.3）を確かめる。
4. L1：8 章の主張の境界を受け入れるか決める。受け入れるなら、版を上げるときの再確認の手順（8 章 4）を運用の決まりにする。計測の仕組みによる中断まで主張したい場合は L2 を別に検討する（守られているクラスの変更になる）。
5. 14 章の 1（acquire の UNRESOLVED）を、C6-A の範囲で直すか、限界として受け入れるか決める。
6. 変異の結果（10 章・19 章）と回帰（11 章・19 章）を独立に再実行する。実装した agent の確認（13 章）は独立の審査ではない。
7. D106A-02：表示を `Outcome.acquisition_unresolved`（記録から導く性質）にした設計（17.3）を受け入れるか決める。Codex の 24 条件を独立の道具で照らし、17.5 の HIDDEN 0 を確かめる。
8. 掃除の二重の占有：Codex の 16 条件が案 A の後に 0 になること（18.2）を、Codex の表の道具で確かめる。

## 16. 支出の確認

費用 $0。有料の API・実際のモデル・外部の VM・E-5/E-6・validation/holdout・特権の試験・deploy は使っていない。subagent は使っていない。注入はすべて sys.monitoring。

## 17. 追加：D106A-02（取得の途中の中断が外から見て分からない）【実験・静的】

### 17.1 出所と条件

- 出所：Codex が凍結 D105 で作った C6-A の会計の中断の表（624 条件、違反 32、指摘 D106A-01・D106A-02）。D106A-02（LOW）は、そのうち 24 条件。この表と Codex の報告の全文はこの session に無い。内容は D108 への追加の指示に書かれた範囲だけで、条件ごとの対応は**未確認の項目**。
- Codex の再現：acquire で `attempted` を確定した直後、または claim の token を `_life` に載せる直前・直後で一回中断する。
- Codex の観測：もう一度の acquire は拒否される。一方で、中断の直後の公開の状態は UNACQUIRED、失敗の記録は空、会計と所有の未解決の表示も偽。dispose で中断が記録され、正しく回復し、漏れも二重の消費も無い。

### 17.2 再現（凍結 D107、`hidden_detail.py`・`counts_add.py`）

- 試験 `test_d106a_02_an_interrupted_acquisition_is_visible_at_once` の三つの点（attempt の確定の直後＝`SyntheticOwner._commit` の `return` の一回目、token の確定の行の直前、token の確定の直後＝`return` の二回目）× 2 例外：凍結 D107 では 6 とも失敗する（表示が無い）。Codex の観測（UNACQUIRED・失敗なし・再度の acquire は拒否・dispose で回復）も同じ。
- acquire の一回の中断の掃引（行 2199 点・命令 17375 点、各例外）で、「`attempted` が確定し、取得は終わっておらず、状態は UNACQUIRED か ACQUIRING で、取得の未解決の表示が無い」点（HIDDEN）は、行 32・命令 182。内訳（UID 0、RuntimeError）：
  - **何も見えない**点（UNACQUIRED・失敗なし・`ownership_unresolved` も偽）は行 16・命令 81：`_Life.__init__`（`_commit` の中の `replace`）、`_commit` の代入の後、`_acquire` の attempt の確定と token の確定の周り。
  - UNACQUIRED だが、claim が HELD なので `ownership_unresolved` は真の点：行 14・命令 96（`commit_claim` の後、ACQUIRING への遷移の前）。
  - ACQUIRING の点：行 2・命令 5（状態そのものが取得中を示す）。
- 凍結 D107 では、FAILED に終わった取得（失敗は記録される）でも、「取得が終わっておらず回復が要る」ことを示す専用の表示は無い（掃引の MISMATCH 行 2135・命令 17034）。

### 17.3 設計

- 表示：`Outcome.acquisition_unresolved`（新しい欄）。真なら、`completion()` の理由に「the acquisition is unresolved: dispose to recover」を足し、`eligible_for_success` を偽にする。
- 値は lifecycle の記録（`_Life`）から導く性質 `_Life.acquisition_unresolved` で、新しい欄は持たない：
  `attempted and not acquired and state not in {DISPOSING, DISPOSED, CLEANUP_INCOMPLETE}`。
- D101 の原則（一つの不変の記録を一回の代入で替える）との関係：表示は記録の関数なので、記録を替える一回の代入で同時に変わり、別の段階は無い。
  - 立つ：`self._commit(attempted=True)`（attempt を記録する代入そのもの）。
  - 戻る：取得の完了（`_transition(RETAINED, acquired=True, …)`）、claim の拒否（`_commit(attempted=False, claim=None)`、何も登録されていないので回復は不要）、取得を引き継ぐ処分（`_enter_disposal` の DISPOSING への遷移。中断は失敗として記録される）。
  - FAILED に終わった取得（例：不正な源）では、処分が回復するまで真のまま。取得は完了も回復もしていないため。
- 欄を足す設計を採らなかった理由：既存の D101 の試験 `test_a_clean_lifecycle_makes_exactly_ten_owner_commits`（各 commit が替える欄の一覧）と `test_the_sweep_reaches_every_reported_boundary`（`_acquire` の行の文字列）が、欄の追加で失敗する。assertion を変えずに済む、導いた性質を選んだ（最初に欄の版を試して、この 2 つの失敗を確かめた）。
- `ownership_unresolved` を流用しなかった理由：D101 の試験（`done.ownership_unresolved is (claim is ClaimStatus.HELD)` など）がその意味を固定している。また、正常な取得の後は claim が HELD なので `ownership_unresolved` は真のままで、「完了の後は偽」を表せない。
- 守られているクラスは変えていない（AST、`ast_diff_vs_d107.txt`・`ast_diff_vs_d108impl.txt`）。D108 の実装（`aeb287d` の時点）からの変更は `Outcome`、`_Life`（性質の追加）、`_RECOVERING`（定数）、`SyntheticOwner.completion` だけ。`_acquire`・`_enter_disposal`・`_commit`・`_transition` は同一。

### 17.4 試験（`test_d108_c6_acquisition_and_cleanup_occupancy.py`、22 のうち 12）

| 試験 | 数 | 内容 |
|---|---|---|
| `test_d106a_02_an_interrupted_acquisition_is_visible_at_once` | 6 | 三つの点 × 2 例外。中断の直後に UNACQUIRED・失敗なしのまま表示が真で理由がある。再度の acquire は拒否され、表示は真のまま。dispose で DISPOSED、中断が記録され、registry は空、源の処分 0、表示は偽 |
| `test_a_completed_acquisition_clears_the_indicator` | 1 | 取得の前は偽、RETAINED の後は偽（`attempted` は真）、処分の後も偽 |
| `test_a_refused_claim_clears_the_indicator` | 1 | DuplicateOwnership の後、`attempted` は偽で表示も偽 |
| `test_a_failed_acquisition_stays_unresolved_until_disposed` | 1 | 不正な源で FAILED：処分まで真、処分の後は偽 |
| `test_a_single_interruption_anywhere_in_acquire_is_never_hidden` | 4 | 行・命令 × 2 例外の掃引。HIDDEN 0、表示＝「attempt が確定し取得が終わっていない」、dispose で回復し表示は偽、registry の漏れ 0 |
| （補助）`test_sweep_watches_are_the_d108_ones` | 1 | 掃引の対象に `_acquire` と `_commit` が入っていること |

- 凍結 D107（試験だけを写す）：22 のうち 15 failed／7 passed（`red_add_on_frozen_d107.txt`。D106A-02 の 11 と、17.4 の掃除の占有の ample の 4）。
- 訂正の後：22 passed。C6-A の全試験 961 passed（939＋22）。

### 17.5 掃引の数（`counts_add_*.txt`、両 UID で同一、各例外で同一）

| 木 | 行（2199／2203 点） | 命令（17375／17403 点） |
|---|---|---|
| 凍結 D107 | HIDDEN 32・MISMATCH 2135・attempt の前 32 | HIDDEN 182・MISMATCH 17034・attempt の前 159 |
| D108 の実装（`aeb287d`、この追加の前） | HIDDEN 34・MISMATCH 2136・attempt の前 33 | HIDDEN 196・MISMATCH 17041・attempt の前 166 |
| 最終 | **HIDDEN 0**・表示が立ち回復で戻る 2170・attempt の前 33 | **HIDDEN 0**・表示が立ち回復で戻る 17237・attempt の前 166 |

- 「attempt の前」は、attempt の確定の前の中断（何も起きていない。再度の acquire が通る）。最終では、表示が立った点はすべて dispose で DISPOSED になり、表示は偽、registry は空。
- 点の数が D107 と D108 で違うのは、`_dispose` の訂正（案 A）で行と命令が増えたため。

### 17.6 変異（`m_d108b_full.txt`：追加の試験のファイル 22 だけ、`-x` なし）

| 変異 | 結果 | 検出した試験 |
|---|---|---|
| D1 表示を立てない（常に偽） | 11 failed | 三つの点・FAILED・掃引 |
| D2 完了の時に戻さない（`not acquired` を外す） | 5 failed | 完了の試験・掃引 4 |
| D3 別の代入で立てる（欄 `flagged` を足し、attempt の確定の後の二回目の `_commit` で立てる） | 7 failed | attempt の確定の直後の点 2・拒否の試験・掃引 4 |
| D4 処分で戻さない（状態の条件を外す） | 11 failed | 三つの点・FAILED・掃引 |

- すべて振る舞いで検出。各変異の後、`foundation.py` は元とバイト単位で同一。C6-A の全試験（`-x`）での再実行は 19 章。

## 18. 追加：掃除の二重の占有（案 A の確認）【実験】

### 18.1 出所と条件

- 出所：同じ Codex の D106 会計表（凍結 D105）の 16 条件。CLEANUP の UNRESOLVED 1 と SETTLED 1 が同時に残る。確定の消費は 1 だが、未解決を含めて使える予算が 2 回分減る。
- 要件：案 A の後、記録から試していない（NOT_ATTEMPTED）と分かる掃除の走査の UNRESOLVED は解放される。回復の後に UNRESOLVED と SETTLED が同時に残るのは、結果が本当に分からない場合（UNCONFIRMED の後）だけ。

### 18.2 試験と掃引（`test_cleanup_is_occupied_twice_only_when_the_outcome_is_unknown`、8）

- dispose の行（497 点）と命令（3689 点）に一回中断し、その後 dispose を最大三回（UNCONFIRMED なら繰り返さない）。掃除の走査の「確定の実際の量＋UNRESOLVED の量」が 1 を超える点を数える。予算は tight（SCANS 2・予備 1）と ample（SCANS 4・予備 2）、両例外。
- 分類：`single`（1 以下）、`unconfirmed`（UNCONFIRMED、1）、`double-after-unconfirmed`（UNCONFIRMED の後の 2 以上、許す）、`DOUBLE`（それ以外の 2 以上、違反）、`UNACCOUNTED`（源の処分の回数が確定の量を超える、違反）。

| 木 | 予算 | 行 | 命令 |
|---|---|---|---|
| 凍結 D107 | tight | single 386・unconfirmed 107 | single 2841・unconfirmed 820 |
| 凍結 D107 | ample | **DOUBLE 12**・single 374・unconfirmed 107 | **DOUBLE 76**・single 2765・unconfirmed 820 |
| D108 の実装（`aeb287d`） | tight／ample | single 389・unconfirmed 108 | single 2862・unconfirmed 827 |
| 最終 | tight／ample | single 389・unconfirmed 108 | single 2862・unconfirmed 827 |

- 両 UID・両例外で同じ数（`counts_add_*.txt`）。
- 凍結 D107 の tight で DOUBLE が 0 なのは、二回目の処分が予算の超過で拒否される（P107-01 の取り残し）から。ample では回復が二つ目の走査を確定し、最初の走査は UNRESOLVED のまま残る。これが Codex の観測と同じ型。凍結 D107 の DOUBLE の数（行 12・命令 76）は、P107-01 の取り残しの点の数（7.1）と同じ。同じ窓（`begin` の後、UNCONFIRMED の記録の前）の点と考えられるが、点ごとの照合はしていない。
- 案 A の後は、`DOUBLE` 0。**`double-after-unconfirmed` も 0**：UNCONFIRMED の後は処分を繰り返さないので、掃除の走査は UNRESOLVED の 1 つだけ残る。つまり、要件の「同時に残るのは UNCONFIRMED の後だけ」より強く、同時に残る点は 0 だった。
- 変異：A1（NOT_ATTEMPTED でも None に戻す）は、この試験の ample の 4 で検出される（`m_d108b_full.txt`）。

## 19. 追加の後の再実行【実験】

追加の実装のコミット（A `3021794`・B `b719af4`）の上で、D108 と同じ手順を繰り返した。

### 19.1 変異の再実行（`out/mut/`、最終の木の写し三つ、C6-A の全試験 961 を `-x`）

| 集合 | 検出 | 適用されない | 生き残り |
|---|---|---|---|
| 追加の変異 D1〜D4・A1（`mut_d108b`、`m_d108b.txt`） | 5 | 0 | 0 |
| D108 の A1〜A3・R1-M1〜M3（`mut_d108`、`m_d108.txt`） | 6 | 0 | 0 |
| D107 の N1〜N6（N4b を含む 7、`m_d107.txt`） | 7 | 0 | 0 |
| D105 の M1（`m_d105.txt`） | 1 | 6（D108 の 10.2 と同じ） | 0 |
| D105 の移植 G2'・H1'（`m_ports105.txt`） | 2 | 0 | 0 |
| P106 の集合（`m_p106.txt`） | 10 | 0 | 0 |
| D103 の G1〜G8（`m_g.txt`、G1 は `m_g1.txt`） | 7（＋G1 1） | 1（G2） | 0 |
| D103 の挑戦の H1〜H3（`m_h.txt`） | 2 | 1（H1） | 0 |
| D101（`m_d101.txt`） | 10 | 4（N6・N7・N11・N12） | 0 |
| D101 の訂正版（`m_d101b.txt`） | 2 | 0 | 0 |
| D101 の移植（`m_d101ports.txt`） | 4 | 0 | 0 |
| D99（`m_c6.txt`） | 10 | 2（M3・M8c） | 0 |
| D97 由来（`m_c6d97.txt`） | 11 | 0 | 0 |

- 生き残り 0。適用されない変異は D108 の 10.2 と同じ集合。三つの写しとも、全部の実行の後に `foundation.py` は元とバイト単位で同一（`done1`〜`done3`）。
- `-x` では、D3（別の代入で立てる）を最初に止めたのは D101 の `test_a_clean_lifecycle_makes_exactly_ten_owner_commits`（owner の commit の数を固定する試験）。追加の試験のファイルだけの実行（17.6）では、追加の試験 7 が検出する。D97 の「size が正でない源を受け入れる」は、最初に追加の `test_a_failed_acquisition_stays_unresolved_until_disposed` で止まる（検出には変わりない）。

### 19.2 回帰（`reg/runs/`、`reg/runall108b.sh`、11 章と同じ環境と集合）

開始 2026-12-05T23:38:44Z、終了 2026-12-06T00:03:42Z。UID 0 の basetemp は `/root/d108b-basetemp/bt/...`（root 0700）。

| 実行 | 結果 | 有効 UID（試験の数） | `ulimit -n` |
|---|---|---|---|
| A の D107 の集合（51 ファイル）・UID 1000／0 | 1893 passed／1893 passed | 1000（1893）／0（1893） | 20000（既定） |
| B の D107 の集合（61 ファイル）・UID 1000／0 | 2016 passed／2016 passed | 1000（2016）／0（2016） | 20000 |
| B の D80 の二つ・UID 1000／0 | 2 passed（34 deselected）／同じ | 1000（2）／0（2） | 20000 |
| A の C6-A の全試験・UID 1000／0 | 961 passed／961 passed | 1000（961）／0（961） | 20000 |
| B の C6-A の全試験・UID 1000／0 | 961 passed／961 passed | 1000（961）／0（961） | 20000 |

- 失敗 0・エラー 0・skip 0（`-W error::ResourceWarning`）。C6-A は 939＋追加の 22＝961。

### 19.3 保存した性質（最終の木、`out/matrix_final_*`・`chain_final_*`・`c4n1_final_*`・`c4n1budget_final_*`）

| 性質 | 結果 |
|---|---|
| D105 の 30 の組の表（凍結 D101 と比べる） | 両 UID でバイト単位で同一（30 行） |
| P106 の連鎖の表 | 両 UID で、先頭の行を除いてバイト単位で同一（108 行） |
| D107 の C4-N1 の掃引（行 423・owner の命令 3297 点 × 2 例外） | 違反の点 0（両 UID） |
| D107 の `Budget` の命令の掃引 | 両 UID・両例外で 484 点、lock が残る／deadlock 18（9 章と同じ窓）、照合 466、違反 0 |

### 19.4 静的検査（追加の実装のコミットの上で、`out/static_add_impl.txt`）

| 検査 | A（`3021794`） | B（`b719af4`） |
|---|---|---|
| `ruff format --check .` | 382 files already formatted | 429 files already formatted |
| `ruff check .` | All checks passed | All checks passed |
| `mypy` | no issues in 382 source files | no issues in 429 source files |
| `PYTHONPATH=src lint-imports` | 10 kept, 0 broken | 10 kept, 0 broken |
| `secret_scan.py --mode index`／`--mode commit --rev HEAD` | rc 0／rc 0 | rc 0／rc 0 |

- 両 branch の追加の実装の patch-id は同じ `5903e6209e7a8ea5bf9d24a5c8ce684b90797e68`（A で作り、B に `cherry-pick -x`）。
- 追加の作業の出力は `/tmp/d108b/` に置き、別の tar.gz にまとめた（名前と SHA-256 は報告に記す）。主なもの：`scripts/counts_add.py`・`hidden_detail.py`・`ast_diff.py`・`mut_d108b.py`・`preserve108b.sh`・`mutall108b.sh`・`run2b.sh`、`reg/runall108b.sh`、`doc_add.md`、`out/` の全部。凍結 D107 の上の赤の記録（`red_add_on_frozen_d107.txt`）と、コミットの前の C6-A の実行（`c6_add_precommit.txt`）は `/tmp/d108/out/` で作り、`/tmp/d108b/out/` に写して同じ tar に入れた。

## 付録：実行したスクリプトと出力

`/tmp/d108/` の内容を一つの tar.gz にまとめた（名前と SHA-256 は報告に記す）。主なもの：

- スクリプト：`scripts/d108_counts.py`（7.1〜7.3 の数）、`scripts/keyed_detail.py`（7.2 の内訳）、`scripts/signal_owner_d108.py`・`signal_probe.py`・`signals108.sh`（7.4）、`scripts/matrix_d108.py`・`chain_d108.py`・`preserve108.sh`・`budget108.sh`（9 章）、`scripts/mut_d108.py`・`mutfull_x.py`・`mutall108.sh`（10 章）、`reg/runall108.sh`・`nonroot.sh`・`root.sh`・`a_set107.txt`・`b_set107.txt`（11 章）、下調べのスクリプト（`inject.py`・`p107_01.py`・`p107_01_grid.py`・`strand_sweep.py`・`p107_02.py`・`lock_static.py`・`lock_sweep.py` など）。
- 出力：`out/red_on_frozen_d107_full.txt`、`out/counts_*`、`out/keyed_detail_*`、`out/sig108_*`・`sigprobe_*`、`out/matrix_*`・`chain_*`・`c4n1_*`・`c4n1budget_*`、`out/mut/m_*.txt`、`reg/runs/`、`out/static_*`、`out/ast_diff.txt`、`out/l1_version_guard.txt`、`out/c6_precommit.txt`。
- CPython v3.12.3 のソース（`ext/`）：`bytecodes.c`（`b0b7ba76…0e39`）、`ceval_macros.h`（`3191f006…51fd`）、`ceval_gil.c`（`a9621cb0…5ceb`）、`ceval.c`（`353e9790…ef95`）、`_threadmodule.c`（`a053789a…77cb`）。全体の値は `ext/SHA256SUMS`。
- 凍結した写し（`d101`・`d105`・`d107`）は含めない。`git archive` で作り直せる。
