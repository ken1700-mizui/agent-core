# D101：D100 の指摘の訂正（回復できる持ち主の寿命）

> 状態：**DRAFT**（D102 の独立の審査の前。何も承認しない。開発者が書いた試験は独立の受け入れではない）
>
> 範囲：D100 の三つの指摘（MEDIUM 2、LOW 1）の訂正。実装は `tests/prototypes/c6_foundation/` の中だけ。製品のコード（`src/`）、C1〜C5、Budget の ledger の構造、W41 は変えていない。C5 はバイト単位で D99 と同じ。C6-B〜G・P1・Phase 3A は実装しない。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：D100 の報告の全文はこの session に無い。指摘の内容は D101 の指示に列挙された要件（行番号と手順を含む）から読んだ。D100 の文言との完全な一致は**未確認の項目**。

---

## 1. 要約

- D100 の三つの指摘を、凍結した D99（`099006f`）の試作に対して先に**振る舞い**で再現した。行 1105・1107・1112・1250・1292 の中断はすべて D100 の記述どおりの状態になった。両 UID で同じ出力【実験】。
- D100-01（取得）：持ち主の状態を**一つの不変の記録**（`_Life`）にまとめ、一回の代入（owner commit point）で替える。取得の試みは一回だけで、二度目の `acquire` は所有を変える前に拒否する（claim を上書きしない）。中断された取得（UNACQUIRED で claim あり、ACQUIRING）は `dispose` で回復でき、源を一回だけ処分して DISPOSED になる【実験】。
- D100-02（処分）：処分の永続の門（「一度始めたら二度と入れない」）をやめ、**呼び出しの間だけの排他**（`_busy`、`finally` で必ず放す）と、**記録した進捗からの回復**に替えた。副作用の前に「試みた」（UNCONFIRMED）を記録し、確認の後に CONFIRMED を記録する。回復は記録と registry の claim の正確な状態から決め、未着手の副作用だけを行い、確認済みなら解放だけをし、試みたが未確認の副作用は**決して繰り返さない**【実験】。
- 終端の区別：DISPOSED の commit の後の応答の喪失は「処分は既に完了」として拒否され、何も繰り返さない。DISPOSED の commit の前の中断は、記録された事実（CONFIRMED と RELEASED）から DISPOSED を導く【実験】。
- D100-03（文書）：D99 の文書の三か所（6.4、7 章の表、14 章）を訂正した。`reserve` の応答の喪失は held 10・outstanding 1・未解決、`spend` は consumed 10・outstanding 0・未解決ではない。会計の振る舞いは変えていない【実験】。
- 試験：C6-A は 378（D95 由来 72、D97 の回帰 110、D99 159、D101 の新規 37）。D101 の新規には、寿命の全体の 346 の行の事象の**すべて**に `RuntimeError` と `KeyboardInterrupt` を注入する掃引を含む（692 の中断、各点が実際に実行されたことを確かめる）【実験】。
- 変異：D101 の 14/14、D99 の再実行 12/12、D97 由来の再実行 13/13 を検出【実験】。
- 両 branch に同じ実装のコミットを適用した（`cherry-pick -x`、patch-id 一致）。**push も CI もしていない**（指示による）。

## 2. 起点と最終の SHA

| 対象 | branch | 起点（D99 の head、確認済み） | D101 の実装 | D101 の文書 |
|---|---|---|---|---|
| A | `impl/phase-2-evaluation` | `099006f1d4967cfaab374f5f98e98343b5d26aa9` | `704c710018f4e6db56f99fb8ebd490e7d14bbc9a` | この文書を含むコミット（SHA は報告に記す） |
| B | `dev/weekend-e6-development` | `e97726bfd983abf6257b0608304483f4921e2b43` | `c83027eb3480d2393a87b49269ee6cd005af09b0`（`cherry-pick -x`） | 同じ文書＋B の STATUS |

- 設計の参照（読むだけ）：`39d929f7906b9afecfac653718cd5003ff2886f4`（存在を確認）。
- 起点は両方とも作業木が清潔で、期待の head と remote が一致していた【実験】。
- 実装のコミットの patch-id（`git patch-id --stable`）：A・B とも `8d3df9dca7e9f77803b42ab35c151e1acafcc635`【実験】。

## 3. 三つの指摘

| 指摘 | 重さ | 内容 | D101 の訂正 |
|---|---|---|---|
| D100-01 | MEDIUM | `commit_claim` の戻りの後、ACQUIRING の前の中断で claim が残り、二度目の `acquire` が token を上書きして `DuplicateOwnership` で claim を消し、処分が何も回収せず DISPOSED と報告した。ACQUIRING の中の中断では処分が `InvalidTransition` で拒否され、持ち主が取り残された | 4 章・5 章 |
| D100-02 | MEDIUM | 処分の門の後の中断で DISPOSING・claim HELD のまま、再度の処分が拒否された（A）。解放の後、最終の遷移の前の中断で、回収済みなのに DISPOSING・NOT_DISPOSED に留まった（B） | 4 章・6 章 |
| D100-03 | LOW | D99 の文書が `reserve` と `spend` の応答の喪失を同じに扱っていた | 8 章 |

## 4. 凍結した D99 での再現と、訂正の後の同じ点【実験】

再現の道具：`sys.monitoring` の LINE の事象で、凍結した写しの指定の行に `KeyboardInterrupt` を起こす（scratchpad の `d101/repro.py`・`d101/repro_d101.py`、出力は `d101/repro_d99_{0,1000}.txt`・`d101/repro_d101_{0,1000}.txt`）。二つの UID の出力は、UID を示す一行目を除いて同一。

| 点 | 凍結した D99 | D101 |
|---|---|---|
| D100-01(a) `commit_claim` の後、ACQUIRING の前（D99 行 1105／D101 行 1157） | UNACQUIRED、held `('x',)`、ownership_unresolved True。二度目の `acquire` は `DuplicateOwnership`、claim は None に。処分は戻るが disposals 0、held `('x',)` のまま **DISPOSED・ownership_unresolved False** | 二度目の `acquire` は `InvalidTransition(an acquisition was already attempted: dispose to recover)`、claim と registry は変わらない。処分で disposals 1、held `()`、DISPOSED、不適格 |
| ACQUIRING の後の `try:`（行 1107／1158） | ACQUIRING。処分は `InvalidTransition(acquiring -> disposing)`、取り残される | 処分で DISPOSED、disposals 1、読みは増えない |
| RETAINED の commit の前（行 1112／1160）、読み 2・組み立て 1 の後 | ACQUIRING。処分は拒否 | FAILED（取得の失敗として記録）。処分で DISPOSED、disposals 1、読み 2・組み立て 1 のまま（繰り返さない） |
| D100-02(A) 門の後（行 1250／1341） | DISPOSING、claim held、disposals 0。再度の処分は `InvalidTransition(disposal already started)` | 一回目は CLEANUP_INCOMPLETE（claim held、NOT_ATTEMPTED）。再度の処分で DISPOSED、disposals 1 |
| D100-02(B) 解放の後、最終の遷移の前（行 1292／1374） | disposals 1、claim released、CONFIRMED なのに **DISPOSING・NOT_DISPOSED**。再度の処分は拒否 | 失敗の処理が記録から DISPOSED を導く。再度の処分は `InvalidTransition(disposal already completed)`、disposals 1 のまま |
| 対照：DISPOSED の commit の後（`dispose` の戻り）の応答の喪失 | DISPOSED。再度の処分は「disposal already started」 | DISPOSED。再度の処分は「disposal already completed」。副作用は繰り返さない |
| D100-03 `reserve`／`spend` の確定の後の応答の喪失 | reserve：held 10、outstanding 1、`accounting_unresolved=True`。spend：consumed 10、outstanding 0、`accounting_unresolved=False` | 同じ（会計は変えていない） |

## 5. 取得の寿命（D101-B）

### 5.1 構造【静的・実験】

- 持ち主の状態（`state`、`attempted`、`acquired`、`identity`、`claim`、`retained`、`verification`、`source_disposal`）を凍結した `_Life` にまとめた。変更は `_commit(**changes)` が `replace` で次の記録を作り、`self._life = nxt` の一回の代入（`# owner commit point`）で確定する。複数の欄が半分だけ変わる状態は無い。
- 清潔な寿命の owner commit は正確に 10（attempted、claim、ACQUIRING＋identity、RETAINED＋acquired＋retained、VERIFICATION_PENDING、verification PASSED、DISPOSING、source_disposal UNCONFIRMED、source_disposal CONFIRMED、DISPOSED＋retained None）。試験で数える（`test_a_clean_lifecycle_makes_exactly_ten_owner_commits`）。
- 取得の手順：①状態の検査（UNACQUIRED 以外、または試み済みなら変更の前に拒否）→ ②`attempted=True` を commit → ③源の識別と `prepare_claim`（失敗は FAILED、registry は空）→ ④持ち主に結んだ token を**registry の確定の前に** commit → ⑤`commit_claim` → ⑥ACQUIRING＋identity → ⑦読みと組み立て → ⑧RETAINED＋acquired＋retained を一つの commit で。
- 二度目の取得：試み済みなら `InvalidTransition`（所有も token も変えない）。例外は `DuplicateOwnership`（registry が確定を拒否した＝何も所有していない）で、この時だけ `attempted` と claim を戻し、再試行を許す（`test_a_refused_claim_may_be_retried_and_owns_nothing`）。
- 元の例外を保つ：`commit_claim` の中の失敗は `during claim: …`、取得の作業の失敗は `during acquisition: …` として記録し、元の例外をそのまま再送出する。記録の途中の二次の失敗（例：`_claim_status` の中断）は `claim recovery: …` として別に記録し、元の例外を置き換えない（`test_a_secondary_failure_while_recording_an_acquisition_failure`）。

### 5.2 取得の境界の表（`test_every_acquisition_boundary_recovers_into_a_disposable_state`）【実験】

各点に `KeyboardInterrupt` を注入し、注入の点が実際に実行されたこと（`seen`・`fired`）を確かめる。回復は「UNACQUIRED なら一度の `acquire`、その後に `dispose`」。

| 点 | 中断の後の状態 | claim | 二度目の acquire | 読み | 組み立て | 回復の後の処分の回数 | READ (c,h,u) | WRITE (c,h,u) |
|---|---|---|---|---|---|---|---|---|
| attempt-pre | UNACQUIRED（何も変わらない） | なし | 受け付ける（全取得の後に処分） | 0 | 0 | 1 | (30,0,0) | (30,0,0) |
| attempt-post | UNACQUIRED（試み済み） | なし | 拒否 | 0 | 0 | 0 | (0,0,0) | (0,0,0) |
| claim-pre | FAILED | UNCOMMITTED | 拒否 | 0 | 0 | 0 | (0,0,0) | (0,0,0) |
| claim-post | FAILED | HELD | 拒否 | 0 | 0 | 1 | (0,0,0) | (0,0,0) |
| acquiring-post | ACQUIRING | HELD | 拒否 | 0 | 0 | 1 | (0,0,0) | (0,0,0) |
| before-work | FAILED | HELD | 拒否 | 0 | 0 | 1 | (0,0,0) | (0,0,0) |
| after-assembly | FAILED | HELD | 拒否 | 4 | 1 | 1 | (30,0,0) | (0,0,30) |
| retained-pre | FAILED | HELD | 拒否 | 4 | 1 | 1 | (30,0,0) | (30,0,0) |
| retained-post | RETAINED | HELD | 拒否 | 4 | 1 | 1 | (30,0,0) | (30,0,0) |

- どの点でも `ownership_unresolved` は claim が HELD の時だけ真で、`eligible_for_success` は偽。読みと組み立ては回復で繰り返さない。
- after-assembly の WRITE (0,0,30) は D99 と同じ保守的な保留（組み立てが中断され、量が不明）。解かない。
- retained-post（RETAINED の commit の後、戻りの前の中断）は取得が完了した真実の状態として残る（`test_a_retained_commit_followed_by_an_interruption_is_truthful`）。

## 6. 処分の寿命（D101-C）

### 6.1 処分の回復の規則【静的・実験】

`dispose` は `_exclusive` の中で動く（呼び出しの間だけの排他。並行の二度目の呼び出しは何も変えずに `InvalidTransition(the owner is busy: …)`。`finally` で必ず放すので、中断された呼び出しの後も持ち主は回復できる）。

- 変更の前の拒否：DISPOSED は「disposal already completed」。CLEANUP_INCOMPLETE で源の処分が UNCONFIRMED なら「…never repeated」。
- 中断された取得の回収：UNACQUIRED（試み無し）は FAILED（disposed before acquisition）、UNACQUIRED（試み済み）・ACQUIRING は FAILED（the acquisition was interrupted）として記録し、DISPOSING へ。
- 回復は記録した事実と registry の claim の正確な状態から決める：

| registry の claim | 記録した源の処分 | 行うこと |
|---|---|---|
| HELD | — | 全部の処分（CLEANUP の走査の会計 → `begin_disposal` → `budget.begin` → UNCONFIRMED を commit → 副作用 → CONFIRMED を commit → 解放） |
| DISPOSING | NOT_ATTEMPTED | 副作用はまだ始まっていない：走査の会計 → UNCONFIRMED → 副作用 → CONFIRMED → 解放 |
| DISPOSING | CONFIRMED | 解放だけ（副作用を繰り返さない） |
| DISPOSING | UNCONFIRMED | `UnconfirmedReclamation`（試みたが確認されていない副作用は繰り返さない） |
| RELEASED | CONFIRMED | 報告の回復だけ：DISPOSED |
| RELEASED | CONFIRMED 以外 | `ForeignOwnership`（完了を作らない） |
| UNCOMMITTED／なし | — | 回収するものが無い：DISPOSED、源の処分は NOT_ATTEMPTED |
| その他 | — | `ForeignOwnership` |

- 失敗の時：`cleanup: …` を記録し、会計の予約は `abandon` で閉じる（副作用が戻っていれば 1、そうでなければ不明）。その後 `_settle_failed_disposal` が claim の状態を読み、**RELEASED かつ CONFIRMED の時だけ** DISPOSED、それ以外は CLEANUP_INCOMPLETE。二次の失敗は `cleanup recovery: …` として別に記録する（`test_a_secondary_failure_during_disposal_recovery_keeps_the_primary`）。
- CLEANUP_INCOMPLETE → DISPOSING を許した（`_ALLOWED`）。UNCONFIRMED の時は変更の前に拒否されるので、試みたが未確認の副作用は二度と呼ばれない。CLEANUP_INCOMPLETE と DISPOSED は別のまま、適格性は閉じたまま（失敗が一つでも記録されれば不適格）。

### 6.2 処分の境界の表（`test_every_disposal_boundary_is_recoverable_without_a_blind_repeat`）【実験】

検証を通った持ち主の `dispose` の各点に `KeyboardInterrupt` を注入する。

| 点 | 中断の後の状態 | claim | 源の処分 | 副作用の回数 | 再度の処分 | 最終 | 最終の回数 | 適格 |
|---|---|---|---|---|---|---|---|---|
| busy-pre | VERIFICATION_PENDING | HELD | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 真 |
| busy-post | VERIFICATION_PENDING | HELD | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 真 |
| disposing-pre | VERIFICATION_PENDING | HELD | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 偽 |
| disposing-post | CLEANUP_INCOMPLETE | HELD | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 偽 |
| authority-pre | CLEANUP_INCOMPLETE | HELD | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 偽 |
| authority-post | CLEANUP_INCOMPLETE | DISPOSING | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 偽 |
| attempt-pre | CLEANUP_INCOMPLETE | DISPOSING | NOT_ATTEMPTED | 0 | 成功 | DISPOSED | 1 | 偽 |
| attempt-post | CLEANUP_INCOMPLETE | DISPOSING | UNCONFIRMED | 0 | 拒否 | CLEANUP_INCOMPLETE | 0 | 偽 |
| side-effect | CLEANUP_INCOMPLETE | DISPOSING | UNCONFIRMED | 0 | 拒否 | CLEANUP_INCOMPLETE | 0 | 偽 |
| confirmed-pre | CLEANUP_INCOMPLETE | DISPOSING | UNCONFIRMED | 1 | 拒否 | CLEANUP_INCOMPLETE | 1 | 偽 |
| confirmed-post | CLEANUP_INCOMPLETE | DISPOSING | CONFIRMED | 1 | 成功（解放だけ） | DISPOSED | 1 | 偽 |
| release-pre | CLEANUP_INCOMPLETE | DISPOSING | CONFIRMED | 1 | 成功（解放だけ） | DISPOSED | 1 | 偽 |
| release-post | DISPOSED | RELEASED | CONFIRMED | 1 | 拒否（完了済み） | DISPOSED | 1 | 偽 |
| disposed-pre | DISPOSED | RELEASED | CONFIRMED | 1 | 拒否（完了済み） | DISPOSED | 1 | 偽 |
| disposed-post | DISPOSED | RELEASED | CONFIRMED | 1 | 拒否（完了済み） | DISPOSED | 1 | 偽 |

- 「試みたが未確認」（attempt-post、side-effect、confirmed-pre）と「未着手」（attempt-pre まで）を区別する。副作用が実際に呼ばれたか（0 か 1）に関わらず、UNCONFIRMED を記録した後は繰り返さない（保守的）。
- 処分が未解決の間（CLEANUP_INCOMPLETE で claim が HELD／DISPOSING）は registry が所有を保ち、`ownership_unresolved` は真。他の持ち主は取得できない。
- busy-pre・busy-post は持ち主に何も記録しない前の中断なので、再度の処分の後は適格。disposing-pre 以降は失敗が記録されるので不適格（保守的）。
- D100-02(B) と応答の喪失の区別：`test_d100_02_b_a_lost_final_transition_and_a_lost_response_are_distinct`。

### 6.3 その他の処分の試験【実験】

- 取得の間の処分は busy で拒否され、何も変えない（`test_disposal_is_refused_while_an_acquisition_is_in_progress`）。
- 呼び出しの排他を放す行の中断（`finally` の中）：持ち主は busy のまま残り、`ownership_unresolved` は真で不適格（閉じた側に失敗する）。9 章の制限（`test_an_interruption_while_releasing_the_call_lock_fails_closed`）。

## 7. 全体の遷移と回復の表、掃引（D101-D）

### 7.1 遷移【静的】

| から | へ（許可） |
|---|---|
| UNACQUIRED | ACQUIRING、FAILED |
| ACQUIRING | RETAINED、FAILED |
| RETAINED | VERIFICATION_PENDING、FAILED、DISPOSING |
| VERIFICATION_PENDING | FAILED、DISPOSING |
| FAILED | DISPOSING |
| DISPOSING | DISPOSED、CLEANUP_INCOMPLETE |
| DISPOSED | なし（終端） |
| CLEANUP_INCOMPLETE | DISPOSING（D101：回復。UNCONFIRMED の時は変更の前に拒否） |

UNACQUIRED と ACQUIRING からの処分は、まず FAILED（失敗を記録）を経てから DISPOSING へ入る。

### 7.2 掃引（`test_an_interruption_at_any_lifecycle_line_is_recoverable`）【実験】

- 清潔な寿命（`acquire`、`submit_for_verification(1,1)`、`pass_verification`、`dispose`）の間に、持ち主のすべてのコードと `Budget._commit`・`OwnershipRegistry._commit`・`Source.read_chunk`・`Source.dispose`・組み立て（`Counting.__call__`）で起きる LINE の事象は **346**。各 index で一つの事象に例外を起こし、`RuntimeError` と `KeyboardInterrupt` の両方で全部を走る（692）。標本ではない（`len(EVENTS) > 150` を確かめ、必要な関数と commit の行が事象に含まれることを `test_the_sweep_reaches_every_reported_boundary` で確かめる）。
- 各点で：注入の点が実行されたこと、注入以外の例外が無いこと、UNACQUIRED なら一度の `acquire` が所有を変えないこと、二回の `dispose` の後の不変条件（`_check`）：上限を越えない、READ が会計の範囲内、組み立ての会計、取得の副作用を繰り返さない、処分は高々一回、処分が CLEANUP の走査として会計済み、期限は偽、DISPOSED なら registry が空で claim が RELEASED なら CONFIRMED と処分 1、claim が無い／UNCOMMITTED なら処分 0、CLEANUP_INCOMPLETE なら UNCONFIRMED で所有は見えたまま、それ以外は busy の制限だけ、適格なら清潔な結果だけ、成功の操作なら取得が完了。

掃引の結果の内訳（scratchpad の `d101/sweep_tally.py`、`KeyboardInterrupt`、`RuntimeError` も同じ分布）：

| 中断の直後 | 数 |
|---|---|
| FAILED | 208 |
| CLEANUP_INCOMPLETE | 40 |
| VERIFICATION_PENDING（＋busy 4） | 38＋4 |
| UNACQUIRED | 26 |
| RETAINED（＋busy 2） | 16＋2 |
| DISPOSED（＋busy 2） | 8＋2 |
| ACQUIRING | 2 |

| 回復の後（状態、源の処分の回数、claim、源の処分、適格） | 数 |
|---|---|
| DISPOSED、1、RELEASED、CONFIRMED、偽 | 298 |
| DISPOSED、1、RELEASED、CONFIRMED、真（中断が何も記録しない点、または DISPOSED の commit の後） | 16 |
| DISPOSED、0、なし、NOT_ATTEMPTED、偽（claim の前） | 10 |
| DISPOSED、0、UNCOMMITTED、NOT_ATTEMPTED、偽 | 4 |
| CLEANUP_INCOMPLETE、1、DISPOSING、UNCONFIRMED、偽（副作用は起きたが未確認） | 9 |
| CLEANUP_INCOMPLETE、0、DISPOSING、UNCONFIRMED、偽（試みを記録した後、副作用の前） | 3 |
| VERIFICATION_PENDING＋busy、0、HELD、NOT_ATTEMPTED、偽 | 4 |
| RETAINED＋busy、0、HELD、NOT_ATTEMPTED、偽 | 2 |

- 取り残される持ち主は、排他を放す行（`finally` の `if taken:` と `self._busy.release()`）の中断の 6 点だけ（取得・検証の提出・検証の通過の各 2）。所有は見えたまま、不適格。処分の呼び出しのその 2 点は DISPOSED の後なので結果は真実（busy は残る）。9 章の制限。
- 源の処分が二度呼ばれた点は 0。所有の無い源を処分した点は 0。

### 7.3 源の呼び出しの回数【実験】

| 結果 | 読み | 組み立て | 源の処分 |
|---|---|---|---|
| 清潔な寿命 | 4 | 1 | 1 |
| 取得の境界（5.2） | 0 または 4（繰り返さない） | 0 または 1 | 0 または 1 |
| 処分の境界（6.2） | 4 | 1 | 0 または 1（試みた後は繰り返さない） |
| 掃引の 692 点 | ≤ 4 | ≤ 1 | ≤ 1 |

## 8. 会計の保存と D100-03 の文書の訂正

- `Budget` の ledger、commit point、`prepare`／`commit_reservation`／`consume`／`settle`／`abandon` の振る舞いは変えていない。`foundation.py` の差分は持ち主（新しい `_Life` と `SyntheticOwner`）と `_ALLOWED` の一行だけ（`git diff 099006f 704c710` の hunk で確認）【静的】。
- D99 の会計の中断の試験（取得の 26 の会計の commit のそれぞれの前と後、52 の条件：`test_an_interruption_at_any_accounting_commit_is_conservative`）を含む D99 の試験 159 は全部通る（`test_d99_c6_interruption.py`、変更は 10.5 の持ち主の振る舞いの三か所だけ）。D100 が行った 40 の中断の条件そのものはこの session に無く、同じ意味の D99 の試験の再実行で代える（未確認の項目：D100 の条件との一対一の対応）【実験】。
- D100-03：`docs/reviews/D99_D98_INTERRUPTION_SAFE_ACCOUNTING_AND_OWNERSHIP.md` の 6.4、7 章の表、14 章を訂正した。`reserve`：記録は RESERVED（held 10、outstanding 1、`accounting_unresolved=True`）。`spend`：記録は SETTLED で閉じる（consumed 10、outstanding 0、`accounting_unresolved=False`、消費は残る）。振る舞いを文書に合わせて変えてはいない。4 章の最終行が両方の実測。

## 9. 残る危険と制限

- 呼び出しの排他を放す `finally` の中の中断（6 点）では持ち主が busy のまま残る。閉じた側に失敗する（所有は見え、不適格）が、プロセスの中では回復できない。Python の水準では文の間の非同期の例外を完全には防げない。
- CPython のシグナルの処理は bytecode の境目で検査される。試験は LINE の事象での注入で、実のシグナルの時刻の全部を網羅することは主張しない。
- 試みたが未確認の処分（UNCONFIRMED）は CLEANUP_INCOMPLETE のまま残り、プロセスの中では解決できない（外部の照合が要る。OD-87）。
- 回復はプロセスの中だけ。プロセスの終了、`SIGKILL` の後には何も残らない。持続性・外部の監督は実装しない（OD-87-7、OD-87-11 は未決のまま）。
- 持ち主の排他は単一プロセスの中のロックで、偽の `Budget` や registry の実装を信頼の境界として扱わない（D99 と同じ）。
- `sys.monitoring` の道具の番号 4 を試験で使う。他の道具が同じ番号を使う環境では試験が失敗する（黙って通ることはない）。
- D99 の文書の 14 章の「取得と処分の並行の呼び出しは対象外（処分は ACQUIRING からの遷移を拒否し、印を戻す）」は D101 で置き換えた：並行の呼び出しは busy で拒否、中断された ACQUIRING は処分で回復する。D99 の文書は D100-03 の訂正だけを行い、この文は歴史の記録として残す。
- C6-A は試験の側の合成の試作で、実の資源を強制せず、証拠も権威も出さない。

## 10. 回帰と変異の結果【実験】

### 10.1 環境

Python 3.12.3、Linux。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups`、UID 0 は root。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`、各試験の行に有効 UID を出す plugin で実際の UID を確かめた。実行の命令は scratchpad の `d101/runall.sh`（D99 と同じ形、集合に D101 の試験を足した）。

### 10.2 集合

| 集合 | ファイル | UID 1000 | UID 0 |
|---|---|---|---|
| A：C6-A 全部（4）、C5、descriptor、diagnostic、lease、evidence、SQLite、budget の互換 | 60 | **1622 passed**（86.97 秒） | **1622 passed**（84.09 秒） |
| B：同じ種類の集合（B に在るファイル） | 70 | **1745 passed**（111.84 秒） | **1745 passed**（119.00 秒） |
| B：D80（`test_d76_b_corrections.py`・`test_d74_b_lifecycle_formal.py` を `-k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`） | 2 | **2 passed, 34 deselected**（1.55 秒） | **2 passed, 34 deselected**（1.66 秒） |

- 収集の数＝passed（skip 0、xfail 0、failed 0、error 0）。deselected は D80 の `-k` による 34 だけ。各試験の行の有効 UID は実行の UID と全件一致（他の UID の行 0）。
- 数の照合：D99 の集合は A 1585・B 1708。D101 の新規 37 を足して A 1622・B 1745。実測と一致する。
- C6-A だけ（開発の途中、UID 0）：378 passed、約 2.2 秒。
- 静的の検査：両 branch で `ruff format --check`、`ruff check`、`mypy`（A 376、B 423 のファイル）、`PYTHONPATH=src lint-imports`（10 kept、0 broken）。
- 出力：scratchpad の `d101/{a,b}_all_{1000,0}.txt`、`d101/b_d80_{1000,0}.txt`。

### 10.3 D101 の変異（A、各一か所、試験の後にバイト単位で復元を確認）

| 変異 | 結果 |
|---|---|
| N1 試みの検査を外す（二度目の取得が claim を上書き） | 検出（5 failed） |
| N2 claim を registry の確定の後に記録 | 検出（8 failed） |
| N3 中断された ACQUIRING を処分で回復しない | 検出（4 failed） |
| N4 中断された UNACQUIRED（claim あり）を回復しない | 検出（5 failed） |
| N5 RETAINED を記録の範囲の外で commit | 検出（3 failed） |
| N6 排他を通常の戻りの時だけ放す（D99 の取り残し） | 検出（138 failed） |
| N7 呼び出しの間の拒否を外す | 検出（4 failed） |
| N8 試みたが未確認の副作用を繰り返す | 検出（11 failed） |
| N9 試みの記録を副作用の後に | 検出（7 failed） |
| N10 確認済みの処分の解放だけの回復を外す | 検出（6 failed） |
| N11 CONFIRMED＋RELEASED から DISPOSED を導かない | 検出（4 failed） |
| N12 解放なしで DISPOSED を導く（誤った完了） | 検出（6 failed） |
| N13 CLEANUP_INCOMPLETE を終端に戻す | 検出（12 failed） |
| N14 DISPOSED と retained を別の commit に | 検出（2 failed、commit の数と commit の行の試験による構造の検出。振る舞いの帰結は無い） |

- N11・N12 は最初の変異のファイルでは `ruff format` の改行のために適用されず（「NOT APPLIED」と報告され、数えていない）、書き直したファイル（`d101/mut_d101b.py`）で適用して検出した。
- 検出は失敗した試験の振る舞いの assertion による（メッセージだけの一致を証拠にしていない）。

### 10.4 既存の変異の再実行

- D99 の変異：10 は直接適用して検出。M3（claim の受け渡し）と M8c（確認だけで DISPOSED）は D101 の構造で文字列が一致しないので、同じ意味の変更として移植（= N2、N12）して検出。12/12。
- D97 由来の変異：11 は直接適用して検出。適用されない 2（取得の後の claim の後始末の欠落、忘れた検証の失敗）を移植して検出。13/13。
- 適用されない変異を黙って除かず、移植の対応を `d101/mut_ports.py` に記録した。

### 10.5 D99 の試験の変更（同じ数 159、弱めていない）

| 試験 | 変更 | 理由 |
|---|---|---|
| 偽の持ち主の処分（共有の門、自身の門） | 両方とも `ForeignOwnership` を記録し CLEANUP_INCOMPLETE で終わることを期待 | D99 の永続の門は処分を取り残した（D100-02）。D101 では偽の持ち主の処分は registry の所有の検査で拒否され、閉じた側に失敗する |
| 並行の処分 | 期待のメッセージを「disposal already started」から「busy」に | 永続の門を呼び出しの間の排他に替えた。振る舞い（二度目が何も変えずに拒否）は同じく検査 |
| 各処分の点の中断（`test_an_interruption_at_each_disposal_point`） | 最後の「再度は拒否」を、回復できる点（UNCONFIRMED でも RELEASED でもない）では DISPOSED・held 空・処分 1、それ以外は拒否と処分の回数の不変に | D100-02 の訂正そのもの。拒否を期待していた点が回復できるようになった |

docstring の「sys.settrace」を「sys.monitoring LINE events」に直した（事実の訂正）。

## 11. 両 branch の一致【実験】

- 実装のコミットは A で作り、B に `cherry-pick -x` で適用した。patch-id は両方 `8d3df9dca7e9f77803b42ab35c151e1acafcc635`。`tests/prototypes/c6_foundation/` の四つの試験と `foundation.py` は両 branch でバイト単位で同一。
- 文書のコミット：B の文書は A のファイルをそのまま使い（`git show` で写す）、STATUS だけ branch ごと。

## 12. 保護された経路の確認【静的・実験】

| ファイル | コミット | 範囲 |
|---|---|---|
| `tests/prototypes/c6_foundation/foundation.py` | 実装 | `_Life`、`SyntheticOwner` と `_ALLOWED` の一行 |
| `tests/prototypes/c6_foundation/test_d99_c6_interruption.py` | 実装 | 10.5 の変更だけ |
| `tests/prototypes/c6_foundation/test_d101_c6_owner_lifecycle.py`（新規） | 実装 | D100 の回帰、境界、掃引 |
| `docs/reviews/D101_D100_OWNER_LIFECYCLE_CORRECTIONS.md`（新規） | 文書 | この文書 |
| `docs/reviews/D99_D98_INTERRUPTION_SAFE_ACCOUNTING_AND_OWNERSHIP.md` | 文書 | D100-03 の三か所だけ |
| `docs/STATUS.md` | 文書 | branch ごとの状態 |

- `src/` は D99 と同一（差分なし）。C5（`src/agent_core/adapters/sqlite_journal.py`、`tests/unit/test_d97_c5_cleanup.py`）はバイト単位で同一。C1〜C5 の受け入れ済みの部品も同一。
- していないこと：製品のコード・C1〜C5・Budget の ledger の構造・W41 の変更、C6-B〜G・P1・Phase 3A の着手、依存関係・CI・gate の変更、特権の試験、E-5・E-6 の実行、holdout の repository への接触、実のモデルの API の呼び出し、有料の操作、外部の監督・持続性の実装、OD-87 と S-C6-16〜20 の状態の変更、push、CI の起動。

## 13. D102 の独立の審査の要件【提案】

1. 凍結した D99（`099006f`／`e97726b`）で 4 章の再現を独立に繰り返し、D101 の head で同じ点の結果を確かめる。
2. 持ち主の遷移の表（7.1）と回復の規則（6.1）を、コードから独立に導いて照合する。特に、UNCONFIRMED の後に副作用が二度と呼ばれないこと、RELEASED＋CONFIRMED 以外から DISPOSED が導かれないこと。
3. 取得の 9 点、処分の 15 点、全寿命の 346 点の掃引を、独立の注入の道具（`sys.settrace` など）で、両方の例外と両 UID で繰り返す。各点が実際に実行されたことを確かめる。
4. 二度目の取得が所有を変えないこと（token の同一性と registry）、`DuplicateOwnership` の後だけ再試行が許されることを確かめる。
5. 9 章の制限（排他を放す `finally` の 6 点、未確認の処分、プロセスの終了）が閉じた側に失敗することを確かめ、受け入れられる制限かを判断する。
6. D99 の会計の不変条件（D100 の 40 の中断の条件）と D96／D98 の訂正の保存を独立に確かめる。D100-03 の訂正の文が実測と一致することを確かめる。
7. 両 branch の全集合（A 1622、B 1745、D80 2）を両 UID で、`-W error::ResourceWarning` で繰り返す。
8. 変異（10.3、10.4）を独立に選んで適用し、振る舞いの assertion で検出されることを確かめる。

## 14. 支出の確認

実の API の費用は **$0**。有料の API、有料の操作、外部の課金の仕組みは使っていない。CI も起動していない。

状態（変わらない）：E-5 は既存の範囲でだけ受入。C1〜C5 は既存の部品の範囲の独立の受入。C6-A は審査待ちの合成の試作（D100 で C6-A は FAIL、D101 の訂正は D102 の審査待ち）。C6-B〜G は未実装。E-6・SG-1 は未受入。Phase 2 は 9/15。Phase 3A の正式な実装は未許可。最初の実の provider は Anthropic Claude API。許可された支出は $0。OD-87 と S-C6-16〜20 の状態は変えていない。D101 の完了は D102 の独立の審査の準備ができたことを意味し、受け入れではない。
