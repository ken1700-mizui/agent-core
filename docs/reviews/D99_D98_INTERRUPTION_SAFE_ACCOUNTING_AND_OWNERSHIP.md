# D99：D98 の指摘の訂正（中断に安全な会計と、排他の所有）

> 状態：**DRAFT**（D100 の独立の審査の前。何も承認しない。開発者が書いた試験は独立の受け入れではない）
>
> 範囲：D98 の五つの指摘（HIGH 1、MEDIUM 3、LOW 1）の訂正。実装は `tests/prototypes/c6_foundation/` の中だけ。製品のコード（`src/`）、C1〜C5、W39/W40 は変えていない。C5 はバイト単位で D97 と同じ。C6-B〜G は実装しない。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：D98 の報告の全文はこの session に無い。指摘の内容は D99 の指示に列挙された要件（行番号と手順を含む）から読んだ。D98 の文言との完全な一致は**未確認の項目**。

---

## 1. 要約

- D98 の五つの指摘を、凍結した D97（`2174406`）の基礎に対して先に**振る舞い**で再現した（import の失敗ではない）。D98-01 は指示の手順どおり：精算の二つの変更の間の中断で `IN_PROGRESS`・consumed 0・held 0、`abandon` で held −10・unresolved 10・remaining 10、続く 10 の消費が成功した。両 UID で同じ出力【実験】。
- D99-B（会計）：可変の残高の dict を順に変える構造をやめ、**一つの不変の ledger**（凍結した予約の記録）を唯一の正とし、残高は記録から導く。すべての変更の操作は「検査 → 次の ledger の準備 → `_commit` の一回の代入（commit point）」。例外の処理を足しただけの訂正ではない【実験】。
- D99-C（claim）：`prepare_claim` が持ち主に結んだ token を registry の確定の**前に**発行し、持ち主はそれを保ってから `commit_claim` を呼ぶ。中断の後は `status(token, owner)` で自分の claim が確定したか（UNCOMMITTED／HELD／DISPOSING／RELEASED）を知る【実験】。
- D99-D（処分）：副作用の前に registry の**排他の処分の権限**（HELD → DISPOSING）を正確な token と持ち主で取る。処分は一回だけで、並行の二度目は即座に拒否。DISPOSING の間は誰も取得できない。回収の確認の後にだけ RELEASED【実験】。
- D99-E：`Budget`・`OwnershipRegistry`・`SyntheticOwner` の `copy.copy`・`copy.deepcopy`・pickle を拒否。`Budget` と registry は `__slots__`（実体の辞書が無い）【実験】。
- D99-F：写しの全量（WRITE_COPY_BYTES）を**最初の読みの前**に予約し、組み立ての**直前**に開始する。上限 0 では読みも組み立ても起きない（組み立ての呼び出しを数えて 0）【実験】。
- D99-G：完了は六つの観点に claim の状態と源の処分（NOT_ATTEMPTED／UNCONFIRMED／CONFIRMED）を加え、時計が `Exception` で失敗すれば期限は `None`（不明）で不適格。記録された失敗が一つでもあれば不適格【実験】。
- 試験：C6-A は 341（D95 由来 72、D97 の回帰 110、D99 の新規 159）。変異は D99 の 12/12、D97 由来 13/13 を検出【実験】。
- 両 branch に同じ実装のコミットを適用した（`cherry-pick -x`、patch-id 一致）。**push も CI もしていない**（指示による）。
- 状態は変わらない（13 章の末尾）。

## 2. 起点と最終の SHA

| 対象 | branch | 起点（D97 の head、確認済み） | D97 の C6-A | D99 の実装 | D99 の文書 |
|---|---|---|---|---|---|
| A | `impl/phase-2-evaluation` | `2174406c122d3d0e0cb34beb16394119bc9f7da9` | `0324eece1f49162b3594ae883d109febc33629ae` | `74b3906276993f3e9c8d74d8e70ce3278f9bdc44` | この文書を含むコミット（SHA は報告に記す） |
| B | `dev/weekend-e6-development` | `38f7b9b4ccc861c921a5484b700ed4d2a07ed6b6` | `20bb5fffea845beeb4c2ba450e970c1c79947e7b` | `601f466d2a36e1d549a889228b601160359e7849`（`cherry-pick -x`） | 同じ文書＋B の STATUS |

- 設計の参照（読むだけ）：`39d929f7906b9afecfac653718cd5003ff2886f4`（存在を確認）。
- 起点は両方とも作業木が清潔で、期待の head と remote が一致し、D97 の C6-A のコミットが祖先であることを確かめた【実験】。
- 実装のコミットの patch-id（`git patch-id --stable`）：A・B とも `06dc9866e626eff5ebe4d10f0ff080c5b54a1b77`【実験】。

## 3. 五つの指摘

| 指摘 | 重さ | D97 の箇所（凍結した写しの行） | 欠陥 | 訂正の package |
|---|---|---|---|---|
| D98-01 | HIGH | `Budget.settle` 427–430、`abandon` 454 | held の減算と consumed の加算が別の文。間の中断で予約は `IN_PROGRESS` のまま held 0。続く `abandon` が再び held を引き held −10・unresolved 10 となり、容量 10 が生まれた | D99-B |
| D98-02 | MEDIUM | `claim` 597–598、`acquire` 801、`dispose` 905、`completion` 942 | registry の登録の後、owner が token を受け取る前の中断で owner は UNACQUIRED のまま。後の処分は源を 0 回処分して `DISPOSED`・`ownership_unresolved=False` | D99-C・G |
| D98-03 | MEDIUM | `SyntheticOwner` 717、`dispose` 905–916 | `copy.copy` した古い持ち主の処分が、token の検査の前に源の `dispose()` を呼び、新しい持ち主の源を二度目に処分した | D99-D |
| D98-04 | LOW | `Budget` | `copy.copy(budget)` が識別と記録を共有し、写しが元の handle を受け入れた | D99-E |
| D98-05 | MEDIUM | `_acquire_claimed` 839–842 | 組み立て（`b"".join`）の後に WRITE_COPY を会計。上限 0 でも `b'abcd'` を組み立ててから拒否し、WRITE の consumed は 0 のまま | D99-F |

## 4. 凍結した D97 での再現【実験】

方法：`git show 2174406:tests/prototypes/c6_foundation/foundation.py` を `/tmp/d99r/d97/d97c6/` に写し（リポジトリの外）、台本 `repro_d97.py` で公開の API だけを使って再現した。中断は `sys.settrace` で指定の行の実行の直前に一回だけ例外を投げる（内部の状態は直接書き換えない）。UID 0 と UID 1000（`setpriv --reuid=1000`）の出力は同一。

| 場合 | 期待（指示から独立に決めた値） | 観測（D97） |
|---|---|---|
| D98-01 | 428 行の前で中断 → `IN_PROGRESS`、consumed 0・held 0。`abandon` → held −10・unresolved 10・remaining 10。10 の再消費が成功 | `in_progress ResourceBalance(consumed=0, held=0, unresolved=0)` → `ResourceBalance(consumed=0, held=-10, unresolved=10) remaining 10` → `accepted ResourceBalance(consumed=10, held=-10, unresolved=10)` |
| D98-02 | `return token` の前で中断 → registry に x、owner は UNACQUIRED。処分 → 源の処分 0、`DISPOSED`、`ownership_unresolved=False` | `held ('x',) state unacquired` → `disposals 0 held ('x',) disposal disposed ownership_unresolved False eligible False` |
| D98-03 | 写しを作り、元を処分、新しい持ち主が同じ源を取得、写しを処分 → 源の処分が registry の拒否の前に増える | 処分の数 1 → 2、`held ('x',)`、新しい持ち主は `retained`、写しは `cleanup_incomplete`（`ForeignOwnership('the token belongs to another owner')`） |
| D98-04 | 写しは別の object で、元の handle を受け入れ、記録を共有する | `copy distinct True`、`copy accepts handle: reserved`、`shares records True` |
| D98-05 | WRITE 上限 0、2 バイトの chunk を二つ → `b'abcd'` を組み立ててから拒否、WRITE の consumed 0 | 拒否の時点の局所変数 `data == b'abcd'`、読み 2。拒否は `BudgetExceeded`、READ consumed 4、WRITE `ResourceBalance(0, 0, 0)` |

D98-05 は最終の拒否だけでなく、拒否の直前のフレームの局所変数を観測し、組み立てが実際に行われたことを確かめた。

同じ五つの場面を D99 の基礎に対して実行した（`repro_d99.py`、両 UID で同一の出力）：

| 場合 | D99 の観測 |
|---|---|
| D98-01 | commit point の前の中断 → `in_progress`、held 10（容量は保たれる）。`abandon` → `unresolved`、unresolved 10、remaining 0。10 の再消費は `BudgetExceeded` |
| D98-02 | `commit_claim` の確定の後の中断 → registry に x、owner は `failed`、claim `held`、`ownership_unresolved=True`。処分 → 源の処分 1、registry は空、`disposed`、claim `released`、不適格（中断が記録されている） |
| D98-03 | `copy.copy`・`copy.deepcopy` は `TypeError`。API を迂回した偽造（`object.__new__`＋実体の辞書）も、処分の数は 1 のまま、新しい持ち主は `retained` |
| D98-04 | `copy.copy`・`copy.deepcopy` は `TypeError`、元の状態は不変、handle は有効 |
| D98-05 | `BudgetExceeded`、読み 0、組み立ての呼び出し 0、READ・WRITE とも 0 |

台本と出力：scratchpad の `d99/repro_d97_{0,1000}.txt`、`d99/repro_d99_{0,1000}.txt`。リポジトリには入れていない（回帰は試験に入れた）。

## 5. 訂正と、独立に確かめられる期待の状態

期待の値は、方針の表（READ の上限 100・cleanup reserve 10、など）と D98-01 の予算（READ の上限 10、reserve 0）から手で導いた定数で、基礎の計算を使っていない。

| 訂正 | 試験（`test_d99_c6_interruption.py`） | 期待の状態（手で導いた値） |
|---|---|---|
| D98-01 | `test_d98_01_settle_interrupted_before_its_commit_creates_no_capacity`（catchable・`KeyboardInterrupt`） | 中断の後 `IN_PROGRESS`、(0,10,0)、remaining 0。`abandon` → `UNRESOLVED`、(0,0,10)、remaining 0。10 の消費は拒否で snapshot は不変 |
| D98-01（確定の後） | `test_settle_interrupted_after_its_commit_keeps_the_consumption` | `SETTLED`、(10,0,0)。二度目の精算は `ReservationClosed`、`abandon` は `SETTLED` を返し何もしない。1 の消費も拒否 |
| D99-B の全操作 | `test_every_mutating_operation_is_all_or_nothing`（12 の操作×前後×2 の例外＝48） | 前：記録と残高は操作の前の値。後：操作の後の値（6 章の表）。他の資源は 0 |
| 二重の適用 | `test_a_completed_operation_cannot_be_applied_twice`（12） | 二度目は拒否（`abandon` は同じ状態を返す）で snapshot は不変 |
| 受け渡しの前の handle の喪失 | `test_a_reservation_whose_handle_is_lost_stays_held` | `reserve` の確定の後の中断：(0,10,0)、remaining 0、outstanding 1。`prepare`＋`commit_reservation` では handle で `RESERVED` を知り、`abandon` で remaining 10 |
| 実際の取得の全 commit | `test_an_interruption_at_any_accounting_commit_is_conservative`（26×前後＝52） | どこで中断しても FAILED、claim は HELD、outstanding 0、`consumed ≤ 読んだバイト ≤ consumed + unresolved`、held 0、上限を越えない。処分で DISPOSED・RELEASED・CONFIRMED |
| D98-02 | `test_d98_02_a_committed_but_undelivered_claim_stays_with_its_owner` | FAILED、claim HELD、`ownership_unresolved=True`、読み 0。処分で源の処分 1、registry 空、DISPOSED・RELEASED・CONFIRMED、不適格、最初の理由 `during claim: KeyboardInterrupt()` |
| D98-03 | `test_d98_03_an_owner_cannot_be_copied_or_pickled`、`test_a_forged_stale_owner_cannot_dispose_the_new_owners_source`（共有の gate／自分の gate） | 写しは `TypeError`。偽造は副作用の前に拒否（`disposal already started`、または `ForeignOwnership('the token belongs to another owner')`）。源の処分は 1 のまま |
| D98-04 | `test_d98_04_a_budget_cannot_be_copied_pickled_or_cloned` | `copy.copy`・`copy.deepcopy`・`pickle.dumps`・`vars()` は `TypeError`、snapshot は不変、別名は使える |
| D98-05 | `test_d98_05_an_insufficient_copy_budget_prevents_reading_and_assembly`（上限 0・3・29） | `BudgetExceeded`、組み立て 0、読み 0、READ・WRITE とも (0,0,0)、FAILED |

## 6. 会計の不変条件と commit point（D99-B）

### 6.1 構造

- 唯一の正：`Budget._ledger`（`_Ledger`、不変）。中身は予約の番号 → 凍結した `_Record`（handle、資源、目的、量、状態、実際の量）。
- 残高は `_Ledger` の作成の時に記録から導く：`consumed` ＝ SETTLED の実際の量の和、`held` ＝ RESERVED と IN_PROGRESS の量の和、`unresolved` ＝ UNRESOLVED の量の和。記録と残高は別々に保存されないので食い違えない。記録の実際の量が `0 ≤ actual ≤ amount` を外れれば作成を拒否する（API からは起きない）。
- 変更の操作は lock の中で：(1) 入力と現在の ledger の検査、(2) 次の ledger の準備（現在のものは変えない）、(3) `_commit` の `self._ledger = nxt  # commit point`。commit の後の行は `return  # after commit`。試験はこの二つの印の行で中断を注入する。

### 6.2 操作の表

| 操作 | 前の状態 | 後の状態 | 確定の前の検査 |
|---|---|---|---|
| `prepare` | （なし） | `PREPARED`（容量を持たない） | 資源・目的の型、天井でない、量 ≥ 1 |
| `commit_reservation` | `PREPARED` | `RESERVED` | 期限（WORK）、上限 |
| `reserve` | （なし） | `RESERVED`（一回の確定） | 同上。拒否なら記録を作らない |
| `begin` | `RESERVED` | `IN_PROGRESS` | 期限（WORK） |
| `settle(actual)` | `IN_PROGRESS` | `SETTLED` | `0 ≤ actual ≤ amount`（期限の後も可） |
| `hold_unresolved` | `IN_PROGRESS` | `UNRESOLVED` | — |
| `release` | `PREPARED`・`RESERVED` | `RELEASED` | — |
| `abandon(known_actual=None)` | `PREPARED`・`RESERVED` → `RELEASED`；`IN_PROGRESS` → 既知なら `SETTLED`、不明なら `UNRESOLVED`；閉じた記録 → 変えない | 結果の状態を返す | 既知の量の検査 |
| `consume` | `PREPARED` | `SETTLED`（全量、一回の確定） | 期限（WORK）、上限 |
| `spend` | （なし） | `SETTLED`（一回の確定） | 同上。拒否なら記録を作らない |

### 6.3 不変条件（資源ごと。すべて試験で確かめた）

1. consumed・held・unresolved は 0 以上（記録から導くので負にならない。D97 の −10 は構造的に起きない）。
2. 記録と残高は一致する（残高は記録の関数）。
3. 中断は容量を作らない：確定の前の中断は何も変えず、後の中断は操作の全部が起きた状態。中間の状態は存在しない。
4. 生じた消費は消えない：SETTLED は終端。`abandon` は閉じた記録を変えない。
5. 結果の分からない消費は保守的に保つ：始まった予約の不明な結果は UNRESOLVED（解かない、照合の方針は入れない）。
6. 終端の遷移は二度適用されない（二度目は `ReservationClosed`、または `abandon` が同じ状態を返す）。
7. 拒否は確定した状態を変えない（拒否の前後の `snapshot()` が等しい）。
8. 使える容量は上限を越えない（`remaining = max(bound − consumed − held − unresolved, 0)`、bound は WORK なら `limit − reserve`、CLEANUP なら `limit`）。
9. 累積の消費（`consumed`、減らない）と同時の容量（`held`、精算や解放で戻る）は別の意味のまま。

### 6.4 呼び出し元から見た確定と回復

- handle を持つ操作は、結果を受け取れなくても `state_of(handle)` で確定したかが分かる。二度目の適用は拒否されるので、同じ操作を「念のため」繰り返しても二重にならない。
- 確定の後に handle を受け取る前の中断（`reserve`・`spend`）：handle は失われる。二つの帰結は異なる（D101 で訂正、D100-03）。
  - `reserve`：記録は RESERVED（保持）として残る。`held` が 10、`outstanding()` が 1 のままで、会計は未解決（`accounting_unresolved=True`）と報告される。容量は生まれない。
  - `spend`：記録は SETTLED（消費）として閉じている。`consumed` が 10、`outstanding()` は 0 で、会計は未解決と報告されない（`accounting_unresolved=False`）。消費は記録に残り、閉じる必要のある記録が無いので、これは正しい振る舞いで欠陥ではない。
  - handle が要る呼び出し元は先に `prepare` で handle を受け取り、`commit_reservation`・`consume` で確定する（持ち主の実装はすべてこちら）。
- 持ち主の回復の手順自体の失敗（例：`abandon` の中断）は `accounting recovery: …` として別に記録し、元の例外を置き換えない。その時の予約は IN_PROGRESS（保持）のまま残る（`test_a_secondary_accounting_recovery_failure_is_recorded`）。

### 6.5 プロセスの中の回復の限界

すべてはプロセスの記憶の中にある。プロセスの終了、`SIGKILL`、捕まえられない失敗の後には ledger も claim も残らず、**終了をまたぐ持続性は主張しない**。持続する会計と回収は外部の監督（OD-87-11）と持続する消費の記録（OD-87-7）の判断が前提で、D99 では実装しない。

## 7. 中断と回復の表【実験】

| 注入の位置 | 例外 | 確定 | 観測される状態 | 回復 |
|---|---|---|---|---|
| 各会計の操作の commit point の前 | `RuntimeError`・`KeyboardInterrupt` | なし | 操作の前と同じ | handle で状態を知り `abandon` |
| 各会計の操作の commit の後（戻りの前） | 同上 | あり | 操作の後と同じ | 同上。二度目の適用は拒否 |
| `reserve` の確定の後 | `KeyboardInterrupt` | あり | 保持として残る（handle は失われる）：held 10、outstanding 1 | 会計は未解決と報告。容量は生まれない |
| `spend` の確定の後 | `KeyboardInterrupt` | あり | 消費として閉じる（handle は失われる）：consumed 10、outstanding 0 | 未解決ではない（閉じる記録が無い）。消費は残る（D101 で訂正、D100-03） |
| 取得の 26 の commit のどれか（前・後） | `KeyboardInterrupt` | 位置による | FAILED、claim HELD、outstanding 0 | 処分で DISPOSED |
| 写しの精算の確定の前 | `KeyboardInterrupt` | なし | 実際の量が既知なので `abandon` が SETTLED に | WRITE (30,0,0) |
| 組み立ての失敗・不正な戻り値 | `MemoryError`・`InvalidSource` | — | WRITE (0,0,30) の保留 | 解かない、不適格 |
| `prepare_claim` の確定の前／後 | 両方 | なし／UNCOMMITTED（不活性） | FAILED、registry 空、claim なし | 処分は何も回収しない（DISPOSED、NOT_ATTEMPTED） |
| `commit_claim` の確定の前 | 両方 | なし | FAILED、claim UNCOMMITTED | 同上。識別子は他の持ち主が取得できる |
| `commit_claim` の確定の後 | 両方 | あり | FAILED、claim HELD | 処分で回収 |
| 上の回復の `status` の失敗 | `RuntimeError` | — | 主は `KeyboardInterrupt` のまま、`claim recovery: …` を記録、claim を保つ | 後の `completion`・処分で状態を問い合わせ |
| `begin_disposal` の確定の前 | `KeyboardInterrupt` | なし | CLEANUP_INCOMPLETE、claim HELD、源の処分 0 | 責任を保つ。新しい取得は拒否 |
| `begin_disposal` の確定の後 | `KeyboardInterrupt` | あり | CLEANUP_INCOMPLETE、DISPOSING、源の処分 0 | 同上 |
| 源の `dispose()` の中 | `KeyboardInterrupt` | — | CLEANUP_INCOMPLETE、DISPOSING、UNCONFIRMED | 繰り返さない |
| `release` の確定の前 | `KeyboardInterrupt` | なし | CLEANUP_INCOMPLETE、DISPOSING、CONFIRMED | 責任を保つ |
| `release` の確定の後（受け取りの前） | `KeyboardInterrupt` | あり | DISPOSED、RELEASED、CONFIRMED、中断は記録され不適格 | 新しい持ち主は取得できる |
| 完了の時の時計 | `RuntimeError` | — | `deadline_expired=None`、`deadline status unknown: …`、不適格 | — |
| 完了の時の時計 | `KeyboardInterrupt` | — | 伝わる | — |

注入の方法：`sys.monitoring`（Python 3.12）の LINE の事象で、印の行の実行の直前に一回（または n 回目に）例外を投げる。`sys.settrace` は追跡の関数が例外を投げると追跡を外すため、一つの場面で二つの位置に注入する試験には使えない（D99 で確かめた）。並行の試験は `threading.Event` と `Barrier` で決定的に同期し、待ちはすべて上限つき（10 秒、確認のための 0.2 秒の待ちが一つ）。

## 8. claim の登録と処分の寿命（D99-C・D）

### 8.1 registry

- 唯一の正：`_Claims`（不変）。番号 → `_Claim`（token、識別子、持ち主、状態）。活きている識別子（HELD・DISPOSING）は記録から導き、一つの識別子に二つの活きた claim があれば作成を拒否する。
- 状態：UNCOMMITTED（何も登録しない）→ HELD（`commit_claim`、衝突は即座に `DuplicateOwnership`）→ DISPOSING（`begin_disposal`、排他の処分の権限）→ RELEASED（`release`、HELD または DISPOSING から）。
- すべての操作は変更の前に：型、発行した registry、記録の token の同一性、token の欄と記録の一致（書き換えた token は「古い」として拒否）、持ち主の object の同一性、状態を検査する。
- `status(token, owner)` は正確な claim の状態を返す。別の持ち主には `ForeignOwnership`。
- `claim()` は `prepare_claim`＋`commit_claim` の便宜（拒否された claim は不活性の UNCOMMITTED として残る）。

### 8.2 持ち主の取得

1. 源の識別を一度だけ写して検査（D97 と同じ）。
2. `prepare_claim` → 持ち主に結んだ token。持ち主は確定の**前に** `self._claim` に保つ。
3. `commit_claim`。`DuplicateOwnership` → claim を捨てて UNACQUIRED（何も持たない）。その他の例外 → `during claim: …` を記録し、`status` で確定を確かめる（失敗は `claim recovery: …`）。確定していれば（または不明なら）識別を保ち FAILED、後始末の責任を持つ。未確定なら何も持たない FAILED。
4. ACQUIRING 以降は D97 と同じく、どの例外も FAILED に記録して claim を保つ。

### 8.3 処分

1. 非 blocking の lock を「処分を始めた」印として一度だけ取る。取れなければ `InvalidTransition('disposal already started')`（並行の二度目と再試行を、副作用の前に拒否）。遷移が許されなければ lock を戻す。
2. `status(claim, self)`：HELD なら続ける。UNCOMMITTED・claim なしなら回収するものは無い（DISPOSED、源の処分 NOT_ATTEMPTED）。その他は副作用の前に拒否。
3. cleanup reserve から走査を一つ予約（`prepare`＋`commit_reservation`）。
4. `begin_disposal`：正確な token と持ち主で HELD → DISPOSING。古い・別の持ち主はここで拒否（副作用の前）。
5. 走査の開始、源の処分を UNCONFIRMED（試みた）に、源の `dispose()`、走査の精算。
6. 戻り値が `True` の時だけ CONFIRMED、続けて `release`（DISPOSING → RELEASED）。
7. 失敗：`cleanup: …` を記録し、走査は既知なら精算・不明なら保留、`status` を問い合わせ、RELEASED かつ CONFIRMED なら DISPOSED（解放は確定していた）、それ以外は CLEANUP_INCOMPLETE（claim は HELD か DISPOSING のまま＝責任が見える）。`BaseException` は記録の後に伝える。

### 8.4 試みた・確かめた・未解決の処分

| 源の処分 | 意味 | claim | 完了 |
|---|---|---|---|
| NOT_ATTEMPTED | 源の `dispose()` を呼んでいない | HELD（予約の失敗、権限の前の中断）または DISPOSING（権限の後の中断）、または claim なし | 責任が残れば `ownership_unresolved` |
| UNCONFIRMED | 呼んだが回収の確認が無い（`False`、例外、中断） | DISPOSING | CLEANUP_INCOMPLETE、責任は残る、繰り返さない |
| CONFIRMED | `True` が返った | RELEASED（または解放の前の中断で DISPOSING） | 前者だけ DISPOSED |

DISPOSING または HELD の間、その識別子は誰も取得できない（`DuplicateOwnership`）。並行の試験：源の `dispose()` の中で止めた間に、二度目の処分は即座に拒否、別の持ち主の取得は拒否、claim は DISPOSING。再開の後、源の処分は 1 回、DISPOSED、取得は可能になった【実験】。

## 9. 写しの制限（D99-D・E）

| 対象 | `copy.copy` | `copy.deepcopy` | pickle | 実体の辞書 |
|---|---|---|---|---|
| `Budget` | `TypeError` | `TypeError` | `TypeError` | 無い（`__slots__`、`vars()` は `TypeError`） |
| `OwnershipRegistry` | `TypeError` | `TypeError` | `TypeError` | 無い（`__slots__`） |
| `SyntheticOwner` | `TypeError` | `TypeError` | `TypeError` | ある（下の注） |
| handle・token | `TypeError`（D97 から） | 同 | 同 | 無い |

- 別名（同じ object）は使える。一つの Budget を二つの持ち主で明示的に共有できる（試験：READ 22、WRITE 22、SCANS 4）。
- `copy.replace`（Python 3.13 の機構）は 3.12 に無い【静的、未確認の項目ではなく版の事実：実行環境は 3.12.3】。
- API の迂回（`object.__new__` と実体の辞書や `object.__setattr__`）による偽造は防がない。ただし持ち主の偽造は registry が claim を**元の持ち主の object** に結ぶので、処分の副作用の前に拒否される（8.3 の手順 2・4、試験で確かめた）。Budget の偽造（全スロットの写し）は二つの ledger を分岐させ得るが、これは API の外の書き換えで範囲外。
- **Python の object の同一性は認証でも OS の分離でもない。** 同じ UID の悪意のある code は防がない（OD-87-1・2）。

## 10. 操作の前の会計（D99-F）

| 段 | D97 | D99 |
|---|---|---|
| INPUT・INVENTORY・SCANS（数えるだけ） | `spend`（予約＋開始＋精算、時計 2 回） | `prepare`＋`consume`（一回の確定、時計 1 回） |
| depth | `check_ceiling` | 同じ |
| 写し（WRITE_COPY_BYTES） | 組み立ての**後**に `spend` | 全量を最初の読みの**前**に予約、組み立ての直前に開始、`len(data)` で精算、不確かなら保留 |
| 読み（READ_BYTES） | 予約→開始→読み→検査→精算 | 同じ（`prepare` で handle を先に保つ） |
| 組み立て | `b"".join`（固定） | 注入できる `assembler`（既定は `b"".join`）。戻り値が `bytes` で長さが一致しなければ `InvalidSource` で保留 |
| 必須の再走査、照合の割当 | `spend` を二つ | `prepare`＋`consume` を二つ（それぞれ一回の確定。二つ目の拒否で一つ目は残る＝保守的） |
| 処分の走査 | 予約→開始→精算 | 同じ（`prepare` で handle を先に保つ、既知なら精算） |

- 時計の読みは 19 から 16 になった（INPUT 1、INVENTORY 2、depth 3–5、SCANS 6、写しの予約 7、chunk k の予約・開始 8+2(k−1)・9+2(k−1)、写しの開始 16）。D97 の試験の表 `READS_BEFORE` をこの順に手で導き直し、清潔な取得で時計がちょうど 16 回読まれることを新しい試験で固定した（17〜19 の位置はもう存在しない。6 の場合が減ったのは段の数の変化で、範囲の縮小ではない）。
- 累積のバイトの会計は**実の最大のメモリやディスクの占有ではない**。「組み立てが起きない」は合成の `assembler` の呼び出しの数で確かめたもので、割り当て器や OS の強制を主張しない。

## 11. 回帰と変異の結果【実験】

### 11.1 環境

Python 3.12.3、SQLite 3.45.1、uv 0.11.32、Linux。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups`、UID 0 は root。両方で `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。

### 11.2 集合

実行の命令（scratchpad の `d99/runall.sh`。UID 1000 は `setpriv --reuid=1000 --regid=1000 --clear-groups env -i … .venv/bin/python -B -m pytest`、UID 0 は `uv run --offline python -B -m pytest`。共通の引数 `-q -s -p no:cacheprovider -p euidplug -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。各試験の行に有効 UID を出す plugin で、実際の UID を確かめた）：

| 集合 | ファイル | UID 1000 | UID 0 |
|---|---|---|---|
| A：C6-A 全部（3）、D97 の C5、D95・D93・D91・D89・D87・D85、SQLite、budget、ledger | 59 | **1585 passed**（88.95 秒） | **1585 passed**（87.36 秒） |
| B：同じ種類の集合（B に在るファイル） | 69 | **1708 passed**（116.36 秒） | **1708 passed**（120.22 秒） |
| B：D80（`test_d76_b_corrections.py`・`test_d74_b_lifecycle_formal.py` を `-k "test_d75c_02_the_real_replay_evidence_is_retained_then_synthetic or test_d73_05_the_bundle_comes_from_the_real_replay"`） | 2 | **2 passed, 34 deselected**（1.61 秒） | **2 passed, 34 deselected**（1.42 秒） |

- 収集の数＝passed（skip 0、xfail 0、failed 0、error 0）。deselected は D80 の `-k` による 34 だけ。
- 数の照合：D97 の集合は A 1431・B 1554 で、そのうち C6-A は 187。D99 の C6-A は 341（72＋110＋159）なので A 1431 − 187 + 341 = 1585、B 1554 − 187 + 341 = 1708。実測と一致する。
- C6-A だけの実行（開発の途中、UID 0）：341 passed、約 1.3 秒。
- 出力：scratchpad の `d99/{a,b}_all_{1000,0}.txt`、`d99/b_d80_{1000,0}.txt`。

### 11.3 変異（各変更は一か所ずつ適用、試験の後にファイルをバイト単位で復元して確認）

試験：`test_c6_foundation.py`、`test_d97_c6_corrections.py`、`test_d99_c6_interruption.py`（341）。

| 変異（D99 の要求） | 結果 | 検出した試験の例 | 検出の種類 |
|---|---|---|---|
| M1 会計の確定を二つに分ける（`settle` が RELEASED を確定してから SETTLED） | 検出（14 failed） | `test_settle_interrupted_after_its_commit_keeps_the_consumption`、行列の settle-post | 振る舞い |
| M2a 予約の状態の喪失（読みに `reserve` を使い、確定の後に handle を受け取る） | 検出（5） | `test_a_clean_acquisition_makes_exactly_26_accounting_commits`、掃引の 11・16・21-post | 振る舞い（outstanding が残る） |
| M2b 保守的な保留の喪失（`abandon` が始まった不明を解放） | 検出（28） | 不正な読みの保留、`test_a_failure_during_acquisition` | 振る舞い |
| M3 claim の受け渡し（確定の後に owner が token を保つ） | 検出（4） | `test_d98_02_…`、`commit-not-reached`、回復の問い合わせ | 振る舞い |
| M4a 古い処分の権限（副作用の後に `begin_disposal`） | 検出（4） | 並行の処分と取得、`authority-pre`・`authority-post`・`side-effect` | 振る舞い（源の処分の数、DISPOSING） |
| M4b registry の持ち主の検査の削除 | 検出（4） | `test_stale_and_foreign_tokens_…`、`test_claim_status_is_owner_bound_and_exact` は振る舞い（別の持ち主の確定・権限が通る）。`own-gate` と D97 の token の試験は診断の文言の違いでも検出 | 振る舞い＋診断 |
| M5 持ち主の写しを許す | 検出（1） | `test_d98_03_an_owner_cannot_be_copied_or_pickled` | 振る舞い |
| M6 Budget の写しを許す | 検出（1） | `test_d98_04_a_budget_cannot_be_copied_pickled_or_cloned` | 振る舞い |
| M7 予算の検査の前の写し（組み立ての後に WRITE を予約） | 検出（13） | 時計の段の表、`test_d98_05_…`、順序の観測 | 振る舞い |
| M8a 未解決の後始末の後の誤った完了（HELD だけを未解決とする） | 検出（11） | 処分の失敗・未確認・中断の試験 | 振る舞い |
| M8b 記録された失敗を無視した適格 | 検出（1） | `release-post` | 振る舞い |
| M8c 解放の確定を確かめずに DISPOSED | 検出（1） | `release-pre` | 振る舞い |

D97 の変異の持ち越し：D97 の 15 のうち 8 は D99 のコードにそのまま適用でき、すべて検出。5 は構造が変わったため同じ意図で書き直し（発行者と記録の同一性の削除、検査の前の確定、token の同一性の不要化、期限の後の精算の拒否、読みの失敗の置き換え）、すべて検出。2 は対象が無い：「書き換え可能な `source_id` での解放」は処分が source の属性を読まなくなり構造的に消えた（`test_a_mutated_source_id_cannot_free_another_owners_resource` は通る）。「始まった予約を保留でなく解放」は M2b と同じ。計 13/13 を検出【実験】。出力：scratchpad の `d99/mut_c6_a.txt`、`d99/mut_c6_d97_a.txt`。

C5 の変異は再実行していない：C5 のコードと試験は D97 とバイト単位で同一（`git diff 2174406 -- src tests/unit/test_d97_c5_cleanup.py` が空）で、D97 の 8/8 の結果がそのまま当てはまる。C5 の試験は 11.2 の集合で両 UID とも実行した。

### 11.4 試験の変更の説明（API の変化による）

| ファイル | 変更 | 理由 |
|---|---|---|
| `test_d97_c6_corrections.py` | `READS_BEFORE` を 19 位置から 16 位置に導き直した（同じ断言、6 の場合が減少） | D99-F の順序（写しの予約が読みの前）と、数えるだけの資源の一回の確定（時計 1 回）。新しい試験で読みが 16 回であることを固定 |
| `test_d97_c6_corrections.py` | 試験の補助の `kwargs` に `dict[str, Any]` の注釈 | 新しい `assembler` の引数で mypy の推論が変わった（実行の意味は不変） |
| `test_d97_c6_corrections.py` | 新規 1：清潔な取得の時計の読みは 16 回 | 上の表の固定 |
| `test_c6_foundation.py` | 変更なし | — |

試験は一つも削除・無効化・skip していない。期待の値を緩めた断言は無い。

### 11.5 静的な検査

両 branch：`ruff format --check`、`ruff check`、`mypy`（A 375・B 422 ファイル、問題なし）、`lint-imports`（10 kept、0 broken）。秘密の走査：作業木（index）と実装のコミット（A `74b3906`、B `601f466`）で 0【実験】。

## 12. 両 branch の一致【実験】

- 実装のコミットは A で作り、B に `cherry-pick -x` で適用した。patch-id は両方 `06dc9866e626eff5ebe4d10f0ff080c5b54a1b77`。`tests/prototypes/c6_foundation/` の三つの試験と `foundation.py` は両 branch でバイト単位で同一。
- 文書のコミット：B の文書は A のファイルをそのまま使い（`git show` で写す）、STATUS だけ branch ごと。
- B 固有の追加の試験の結果（D80 の二つの非 root の node）は 11.2。

## 13. C6-B の準備と、残る OD-87 の判断【提案、何も承認しない】

### 13.1 影響を受ける S-C6 の見直し

| 仕様 | D99 での変化 |
|---|---|
| S-C6-6（処分） | 補足：処分の前に排他の権限、処分は一回、不確かなら責任を保ち繰り返さない、試みた・確かめた・未解決を区別 |
| S-C6-9（予算） | 補足：会計の操作は一回の確定。中断の前後の状態の確認、確定の後の受け渡しの喪失、操作の前の承認 |
| S-C6-13（worker の喪失） | 変更なし：プロセスの終了の後の回収は外部の監督（OD-87-11）。D99 はプロセスの中の中断だけ |
| S-C6-15（遷移の表） | 補足：claim の状態（UNCOMMITTED・HELD・DISPOSING・RELEASED）を持ち主の状態と別に持つ |
| S-C6-16（新規の候補） | 会計の確定の一回性：commit point の前後の中断で、状態は全部か無か。記録と残高の一致 |
| S-C6-17（新規の候補） | claim の登録と受け渡し：確定の前の token、確定の有無の問い合わせ、他の持ち主の claim を解放しない |
| S-C6-18（新規の候補） | 排他の処分の権限：副作用の前に正確な token と持ち主で権限、その間は取得を拒否、並行の二度目を拒否 |
| S-C6-19（新規の候補） | 写しの拒否：Budget・registry・持ち主・handle・token |
| S-C6-20（新規の候補） | 操作の前の承認：保護する操作（読み、組み立て、処分）の前に予約と開始、不足なら操作しない |

D95 7.5 節に同じ追記を入れた。D97 の 5・6・13 章の D98 に関係する記述には訂正の注記を付けた。

### 13.2 C6-B の前提

- D99 で D98 の五つの指摘は C6-A の合成の範囲で訂正した。C6-B（合成の段 3〜13 の状態機械）を始める前提は、D100 の独立の審査の結果と、OD-87-6（範囲の拡張）の許可。
- C6-B は D99 で実装していない。

### 13.3 残る OD-87（どれも未決。D99 は仮定で決めていない）

- OD-87-1（脅威のモデル）：同じプロセスの誤りの防止だけを主張する範囲の確定。
- OD-87-2・13（権威の識別、署名の鍵）：未決。
- OD-87-6（変更の範囲）：C6-B に要る。
- OD-87-7（持続する消費の記録、再起動をまたぐ扱い）：D99 は持続性を主張しない（6.5）。
- OD-87-9（同時の使用）：即座の拒否のまま（隔離した方針）。
- OD-87-10（予算の実の値）：決めない。試験の値は合成。
- OD-87-11（外部の監督）：プロセスの終了の後の回収、止まった操作の期限、後始末の外部の確認。D99 で実装しない。
- UID の配置：未決。

## 14. 残る危険と制限

- C6-A は試験の側の合成の試作で、実の資源（メモリ、ディスク、記述子、時間）を強制しない。証拠も権威も出さない。
- 回復はプロセスの中だけ。プロセスの終了の後は何も残らない。
- `reserve` の便宜は、確定の後に handle を受け取れないと記録を閉じる手段が無い（保守的に保持として残り、outstanding 1 で会計は未解決と報告される）。`spend` の便宜は確定の時に記録を SETTLED で閉じるので、handle を失っても消費は残り、outstanding 0 で未解決とは報告されない（D101 で訂正、D100-03：以前の版は二つを同じに扱っていた）。回復が要る呼び出し元は `prepare` を使う必要がある（持ち主はそうしている）。
- UNRESOLVED の保留は解かない（照合の方針は入れない）。共有の Budget では他の持ち主の未解決も `accounting_unresolved` に効く（保守的）。
- 持ち主は単一のスレッドで使う前提（処分だけは並行の呼び出しを排他にする）。取得と処分の並行の呼び出しは対象外（処分は ACQUIRING からの遷移を拒否し、印を戻す）。
- `sys.monitoring` の道具の番号 4 を試験で使う。他の道具が同じ番号を使う環境では試験が失敗する（黙って通ることはない）。
- 期限は協調的な検査で、止まった `read_chunk`・`dispose`・組み立てを中断しない。
- 記録は増え続ける（試作の範囲。取り除かない）。
- 偽造した Budget（API の迂回）は ledger を分岐させ得る（9 章）。
- 開発者の書いた試験と変異は独立の受け入れではない。D100 の審査が要る。
- D98 の報告の全文が無く、指摘の文言との完全な一致は未確認。

## 15. 保護された経路の確認【静的・実験】

| ファイル | コミット | 範囲 |
|---|---|---|
| `tests/prototypes/c6_foundation/foundation.py` | 実装 | 隔離した試作 |
| `tests/prototypes/c6_foundation/test_d97_c6_corrections.py` | 実装 | 11.4 の変更だけ |
| `tests/prototypes/c6_foundation/test_d99_c6_interruption.py`（新規） | 実装 | D98 の回帰と中断の試験 |
| `docs/reviews/D99_D98_INTERRUPTION_SAFE_ACCOUNTING_AND_OWNERSHIP.md`（新規） | 文書 | この文書 |
| `docs/reviews/D95_C5_CORRECTIONS_AND_C6_FOUNDATION.md` | 文書 | 7.5 節の追記だけ |
| `docs/reviews/D97_D96_ACCOUNTING_OWNERSHIP_AND_C5_CORRECTIONS.md` | 文書 | 訂正の注記だけ |
| `docs/STATUS.md` | 文書 | branch ごとの状態 |

- `src/` は D97 と同一（差分なし）。C5（`src/agent_core/adapters/sqlite_journal.py`、`tests/unit/test_d97_c5_cleanup.py`）はバイト単位で同一。`src/` から試作への import が無いことは試験で確かめる【実験】。
- していないこと：製品のコード・C1〜C5・W39/W40 の変更、C6-B〜G・P1・Phase 3A の着手、依存関係・CI・gate の変更、特権の試験、E-5・E-6 の実行、holdout の repository への接触、実のモデルの API の呼び出し、有料の操作、配置、外部の監督の実装、未決の本番の方針の承認、商用の業務管理の機能、push、CI の起動。

## 16. 支出の確認

実の API の費用は **$0**。有料の API、有料の操作、外部の課金の仕組みは使っていない。CI も起動していない。

状態（変わらない）：E-5 は既存の範囲でだけ受入。C1〜C5 は既存の部品の範囲の独立の受入。C6-A は審査待ちの合成の試作。C6-B〜G は未実装。E-6・SG-1 は未受入。Phase 2 は 9/15。Phase 3A の正式な実装は未許可。最初の実の provider は Anthropic Claude API。許可された支出は $0。D99 の完了は D100 の独立の審査の準備ができたことを意味する。
