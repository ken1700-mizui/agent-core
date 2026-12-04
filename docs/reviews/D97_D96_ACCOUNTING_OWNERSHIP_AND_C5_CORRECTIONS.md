# D97：D96 の指摘の訂正（資源の会計、所有の分離、C5 の後始末）

> 状態：**DRAFT**（D98 の独立の審査の前。何も承認しない。開発者が書いた試験は独立の受け入れではない）
>
> 範囲：D96 の八つの指摘（HIGH 2、MEDIUM 5、LOW 1）の訂正。製品のコードの変更は `src/agent_core/adapters/sqlite_journal.py`（C5）だけ。C6-A は `tests/prototypes/c6_foundation/` の中だけ。C6-B〜G は実装しない。W37 の対象は変えていない。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 注：D96 の報告の全文はこの session に無い。指摘の内容は D97 の指示に列挙された要件から読んだ。D96 の文言との完全な一致は**未確認の項目**。

---

## 1. 要約

- D96 の八つの指摘を、すべて先に**振る舞い**で再現した（import の失敗ではない）。C5 は新しい試験 15 のうち 10 failed（両 UID）。C6-A は D95 の基礎に対する再現の台本で R1〜R7 の欠陥をすべて観測した（両 UID で同じ出力）【実験】。
- C5（D97-H）：schema の照合の補助の接続は、失敗の経路で close を一回試み、close の失敗は主の誤りに注記として付ける（主を置き換えない）。snapshot の読みの ROLLBACK の失敗は注記として残し、ROLLBACK に失敗した snapshot は止める。close の「試み」と「実際の回収」を区別し、文書の過大な主張（D93・D95）に訂正の注記を付けた【実験・静的】。
- C6-A（D97-B〜G）：予約は発行した Budget とその生きた記録に結ばれた不透明な handle になり、会計は Budget の記録だけが決める。方針はすべての資源の明示を要求する不変の写しになった。所有は claim ごとの token で、解放は同じ持ち主の現在の token だけ。取得の失敗はどの段でも後始末の責任を保つ。完了は六つの観点に分けて報告する。期限は新しい作業だけを止め、始まった作業の精算は期限の後も許す【実験】。
- 試験：C5 は 15（新規）＋既存。C6-A は 187（D95 の 69 を新しい API に合わせた 72 ＋ D96 の回帰 115）。変異は C5 が 8/8、C6-A が 15/15 を検出（C6-A の 1 は初回に生き残り、診断を固定して検出。9.3 節）【実験】。
- 両 branch に同じ共通のコードを適用した（patch-id 一致、ファイルはバイト単位で同一）。push と CI はしていない。
- 状態は変わらない：E-5 は既存の範囲でだけ受入、C1〜C4 は部品の範囲の受入、C5 は確認待ち、C6-A は再審査待ちの合成の試作、C6-B〜G は未実装、E-6・SG-1 は未受入、Phase 2 は 9/15、Phase 3A の正式な実装は未許可、最初の実の provider は Anthropic Claude API、許可された支出は $0。

## 2. 起点と最終の SHA

| 対象 | branch | 起点（D95 の head、確認済み） | D93 の基準 | D97 のコード | D97 の文書 |
|---|---|---|---|---|---|
| A | `impl/phase-2-evaluation` | `450477f40becc71d2ec45951ce493c5b6a621f63` | `ee0deceb0c62ef4c244a51581350f96d4470fcab` | C5 `c450d3cc12652b60f813c2514791a15ea8fb6709`、C6-A `0324eec`（完全な SHA は報告に記す） | この文書を含むコミット（SHA は報告に記す） |
| B | `dev/weekend-e6-development` | `486b7f1ae02dfce5f8d098595e50d988bc349852` | `d4e87c83c94be3445bb6a733be3a0fe56b5a5c36` | `cherry-pick -x`：C5 `7ce02d4`、C6-A `20bb5ff` | 同じ文書＋B の STATUS |

- 設計の参照（読むだけ）：`39d929f7906b9afecfac653718cd5003ff2886f4`。
- 起点は両方とも作業木が清潔で、期待の head と一致し、remote とも一致していた【実験】。
- push はしていない。CI も起動していない（指示による）。

## 3. 八つの指摘と訂正

| 指摘 | 重さ | package | 欠陥（D95） | 訂正（D97） |
|---|---|---|---|---|
| D96-01 | MEDIUM | D97-H | `_expected_schema_objects` は補助の `:memory:` 接続を `finally` で close し、close の失敗が主の誤りを置き換えた | 失敗では一回の close の試み。`Exception` の close の失敗は主に注記（`closing the schema reference connection also failed (not retried)`）。`BaseException` は伝え、`__context__` に主。成功の後の close の失敗では handle を出さない |
| D96-02 | LOW | D97-H | snapshot の読みは共有の `_rollback_quietly` を使い、ROLLBACK の失敗を黙って捨てた | snapshot 専用の `_abort_read`：ROLLBACK の失敗は注記（`rolling the snapshot read back also failed`）、続けて snapshot を止め close を一回試み、その失敗も注記。`SqliteJournal` 本体の振る舞いは変えない |
| D96-03 | HIGH | D97-B | 予約は値の等しい dataclass で、別の Budget の予約や写し、書き換えた予約が会計を動かした。拒否の前に状態を変えた | Budget が発行した handle と記録の同一性で検査。会計は Budget の記録だけを読む。拒否は状態を変えない。一つの lock |
| D96-04 | MEDIUM | D97-C | 方針は呼び出し元の dict を参照し、後からの変更が効いた。欠けた cleanup reserve は 0 になった | すべての資源の明示、写し、読み取り専用の view、未知・重複・不正な値の拒否 |
| D96-05 | HIGH | D97-D | 解放は書き換え可能な `source_id` で行われ、別の持ち主の資源を解放できた | claim ごとの token（registry・識別子・持ち主に結ぶ）。識別は claim の前に一度だけ写す |
| D96-06 | MEDIUM | D97-E | claim の後の時計の中断で UNACQUIRED のまま枠が残った。不正な読みの戻り値で ACQUIRING に取り残された | claim の直後から後始末の責任。どの段の `BaseException` も FAILED（token を保つ）。読みの戻り値を検査。処分は確認を要求 |
| D96-07 | MEDIUM | D97-F | 不正な metadata（size -5 など）が空に正規化され `clean=True`。必須の再走査の失敗が記録されず `clean=True` | 検査して拒否（正規化しない）。必須の照合の失敗は残る。完了を分けて報告 |
| D96-08 | MEDIUM | D97-G | 期限の後は精算を拒否し、解放で消費が消えた | 期限は新しい作業だけを止める。精算は期限の後も一回だけ許す。結果の分からない消費は保守的な保留 |

## 4. 前後の再現【実験】

### 4.1 C5（`tests/unit/test_d97_c5_cleanup.py`、15）

| 段階 | UID 1000 | UID 0 |
|---|---|---|
| D95 のコード（前） | 10 failed / 5 passed | 10 failed / 5 passed |
| D97 のコード（後、D95 C5・D93-E と合わせ） | 95 passed | 95 passed |

前に失敗した 10：schema の失敗が主のまま（reclaimed・kept）、sqlite でない schema の失敗が主のまま、`verify_tenant` の rollback と close の注記（reclaimed・kept）、変換した読みの誤りの注記、非致命の誤りの後の rollback の失敗で止まる、rollback からの中断でも close を一回、読みの終わりの失敗の注記、BEGIN の失敗の close の注記。前から通った 5：参照の close からの中断、成功の後の close の失敗で handle を出さない、普通の成功、良い rollback では開いたまま、`SqliteJournal` の rollback の振る舞いが不変。

### 4.2 C6-A（再現の台本、両 UID で同じ出力）

| 場合 | 指摘 | D95（前） | D97（後） |
|---|---|---|---|
| R1 | D96-03 | B の予約を A が消費：A の consumed 15・reserved -5 | `ForeignReservation`。A・B とも `held=5` のまま |
| R2a | D96-03 | 写しの解放で reserved が変わった後に `ValueError` | 写しは `TypeError`。held は 5 のまま |
| R2b | D96-03 | 予約の `consumed=-90` を書き換え、上限 10 で 100 を消費 | 書き換えた handle の資源と目的は無視。超過の精算は `BudgetExceeded`、READ の held 10 のまま、SCANS は 0 |
| R3 | D96-04 | 呼び出し元の dict の変更で remaining が 1000000 | remaining 10 のまま。view への書き込みは拒否 |
| R4 | D96-05 | o1 が id を "b" に書き換え処分し、o2 の "b" を解放、"a" が残る | "a" だけ解放、`held=('b',)`、o2 は `retained` |
| R5a | D96-06 | 時計の中断で `unacquired` のまま枠が残り、再試行は `DuplicateOwnership` | `failed`、token は残る。処分で `disposed`、registry は空 |
| R5b | D96-06 | str の chunk で `TypeError`、`acquiring` に取り残され、処分は `InvalidTransition` | `InvalidSource`、`failed`。処分で `disposed`、READ の未解決 4 |
| R6a | D96-07 | size -5 が空の保持に正規化、`clean=True` | `InvalidSource`。claim なし、`operation_succeeded=False`、不適格 |
| R6b | D96-07 | 二回目の再走査の `BudgetExceeded` が記録されず `clean=True` | `verification=failed`、`disposal=disposed`、不適格 |
| R7 | D96-08 | 期限の後の消費は `DeadlineExpired`、解放で consumed 0 | 期限の後の精算は成功、consumed 6、held 0。解放は `ReservationClosed` |

台本：scratchpad の `d97/repro_d95.py`（前）と `d97/repro_d97.py`（後）。リポジトリには入れていない（回帰は試験に入れた）。

## 5. 予算の不変条件と予約の寿命（D97-B・C・G）

### 5.1 残高

資源ごとに三つ：`consumed`（累積、減らない）、`held`（予約して未精算の容量、同時に保持している量）、`unresolved`（実際の使用が分からない保守的な保留）。上限の検査は `consumed + held + unresolved + 要求 ≤ 上限`。WORK の上限は `limit − cleanup reserve`、CLEANUP の上限は `limit`。`TRAVERSAL_DEPTH` は天井で、`check_ceiling` だけ（予約しない）。

### 5.2 寿命

| 状態 | 入る操作 | 出る操作 | 残高の動き |
|---|---|---|---|
| `RESERVED` | `reserve`（WORK は期限の前だけ） | `release` → `RELEASED`、`begin` → `IN_PROGRESS` | `held += n` |
| `IN_PROGRESS` | `begin`（WORK は期限の前だけ） | `settle` → `SETTLED`、`hold_unresolved` → `UNRESOLVED` | なし。ここから先は「使っていない」と言えない |
| `SETTLED` | `settle(actual)`、`0 ≤ actual ≤ n`、一回だけ、期限の後も可 | なし | `held −= n`、`consumed += actual` |
| `RELEASED` | `release`（始まっていない時だけ） | なし | `held −= n` |
| `UNRESOLVED` | `hold_unresolved` | なし（この試作では解かない） | `held −= n`、`unresolved += n` |

`abandon` は失敗の経路の補助：`RESERVED` は解放、`IN_PROGRESS` は保留、閉じた記録は何もしない。

> **D99 の訂正の注記**：この表の「残高の動き」は D97 の実装（三つの可変の dict を順に変える）で、二つの変更の間の中断で容量が生まれた（D98-01）。D99 では残高は不変の記録から導き、操作ごとに一回だけ確定する。`PREPARED` の状態と `prepare`・`commit_reservation`・`consume` を加え、`abandon` は既知の実際の量を受け取り結果の状態を返す。D99 の報告 6 章。

### 5.3 不変条件（すべて試験で確かめた）

1. 会計は Budget の内部の記録だけが決める。handle は残高を持たない。`object.__setattr__` で handle の資源・目的・番号を書き換えても会計は動かない（番号を変えれば拒否）。
2. handle の検査：型、発行した Budget の識別（`issued by another budget`）、記録の存在と同一性（`record.handle is handle`）、状態。偽造（全フィールドを写した別の object）、写し、pickle、直接の作成は拒否。
3. 検査は変更の前。拒否の後の `snapshot()`（全残高と全予約の不変の写し）は前と等しい。
4. 解放は消費を消さない。精算の未使用分だけが戻る。
5. 並行：16 の予約で上限 90 に 9 だけ。12 のスレッドの予約→精算→再予約で、consumed 63・held 20・remaining 7（手で導いた値）。同じ handle の 8 の並行の精算は一回だけ。30 回の繰り返しで安定。
6. 方針：limits と cleanup reserve の両方ですべての資源を明示。欠け、未知（文字列の名前、余分な鍵）、`items()` が同じ鍵を二度出す mapping、mapping でない入力、`bool`・`float`・負・`None`・文字列の値を拒否。天井の cleanup reserve は 0。入力は写し、公開は `MappingProxyType`、属性は不変。
7. 時計が int でない値を返せば `InvalidAmount` で、状態は変わらない。

**暗号の主張はしない**：handle と token の同一性はプロセスの中の object の同一性で、認証でも OS の分離でもない。API を使う限り二つの Budget や二つの持ち主を取り違えられない、というだけ。

## 6. 所有の識別と処分の寿命（D97-D・E・F）

### 6.1 所有

- `OwnershipRegistry.claim(resource_id, owner)`：識別子は正確な `str`（部分型は不可）、空でなく、印字可能、256 以下。持ち主は必須。衝突は待たずに `DuplicateOwnership`（OD-87-9 の隔離した方針、本番の決定ではない）。
- token は registry・識別子・持ち主・番号に結ぶ。写し・pickle・直接の作成は拒否。
- `release(token, owner)`：別の registry、別の持ち主、古い（同じ識別子の再 claim の後の）token、二度目の解放、偽造、識別子を書き換えた token をすべて `ForeignOwnership` で拒否し、registry は変わらない（拒否の前後で `held()` を比べた）。
- 8 の並行の claim は一つだけ、8 の並行の解放も一つだけ。6 の持ち主の並行の取得は一つが `retained`、五つが `unacquired`。

### 6.2 取得

1. 源の metadata を一度だけ写して検査（`SourceIdentity`）：識別子、`size` は int ≥ 1、`entries` は空でない tuple で各 depth は int ≥ 1。不正なら claim せず FAILED。後で源の属性が変わっても使わない。
2. claim。衝突なら UNACQUIRED のまま（何も持たない）。
3. 直ちに ACQUIRING。ここから後始末の責任がある。以後の `Exception`・`BaseException` はすべて FAILED に記録し、token を保ち、元の例外をそのまま伝える。
4. 会計：INPUT、INVENTORY、depth の天井、SCANS。chunk ごとに READ を予約→`begin`→読み→戻り値の検査（正確に `bytes` で長さが一致）→`settle`。読みの失敗や不正な戻り値は、始まった予約を保留にする。
5. WRITE_COPY を会計して RETAINED。

> **D99 の訂正の注記**：手順 5 は組み立ての後に会計しており、上限 0 でも組み立てが起きた（D98-05）。D99 では写しの全量を最初の読みの前に予約し、組み立ての直前に開始する。時計の読みは 19 から 16 になった（D99 の報告 10 章）。また手順 2 の claim は、登録の後に owner が token を受け取る前の中断で所有が見えなくなった（D98-02）。D99 で token を確定の前に owner に保つ二段に変えた（D99 の報告 8 章）。

時計の 19 の読みのすべての位置で、`RuntimeError` と `KeyboardInterrupt` を注入した（38 の場合）。どれも FAILED、元の例外の同一性、token は残る、未精算の予約は 0、読みの数と READ の consumed は手で導いた値、その後の処分で DISPOSED と空の registry【実験】。

### 6.3 処分

- 一回だけ試みる。cleanup reserve から走査を一つ会計し、源の `dispose()` が `True` を返した時だけ回収を確認したとみなし、その後に token を解放する。
- `False`・`None`・`1`・文字列は未確認（`UnconfirmedReclamation`）。例外も同じ。どれも CLEANUP_INCOMPLETE で token を保ち（責任が未解決のまま見える）、再試行しない。
- `BaseException` は記録してから伝える。
- 処分の試みは回収の証明ではない。プロセスの終了や捕まえられない失敗の後は、プロセスの中の処理は何も回収できない（外部の監督、OD-87-11）。

> **D99 の訂正の注記**：D97 の処分は token の検査の前に源の `dispose()` を呼んだため、写した古い持ち主が新しい持ち主の源を処分できた（D98-03）。D99 では副作用の前に registry の排他の処分の権限を取り、持ち主の写しを拒否する（D99 の報告 8・9 章）。

### 6.4 完了（`Outcome`）

`clean` を廃し、次を別々に報告する：`operation_succeeded`、`verification`（NOT_RUN・PASSED・FAILED）、`disposal`（NOT_DISPOSED・DISPOSED・CLEANUP_INCOMPLETE）、`ownership_unresolved`、`accounting_unresolved`（この Budget の未精算の予約または保留）、`deadline_expired`、`eligible_for_success`（すべて良い時だけ）、`reasons`。必須の照合（`rescan`、照合の割当、`fail_verification`）の失敗は `verification=FAILED` として残り、後の処分の成功で消えない。`can_rescan` は任意の問い合わせで何も変えない。`pass_verification` は試験のための合成の代役。**適格は照合でも証拠でも受け入れでもない。**

## 7. 期限と精算の意味（D97-G）

- 期限は新しい作業（WORK の `reserve`・`begin`・`check_ceiling`）だけを止める。CLEANUP は止めない。
- 期限の前に始まった作業は、期限の後に一回だけ精算できる。消費は消えない。
- 結果の分からない作業は `hold_unresolved`（または失敗の経路の `abandon`）で全量を保守的に保留し、解かない。
- 解放できるのは始まっていない予約だけ（使っていないと示せる容量）。
- 再現：予約→開始→期限→精算 6→解放の拒否、consumed 6・held 0・remaining 84。期限の後の新しい予約は `DeadlineExpired`。時計を進めても consumed は 6。
- 実の課金、本番の時間の閾値、外部の会計の仕組みは導入していない。

## 8. C5 の後始末の例外と所有の表（D97-H）

| 経路 | 接続の持ち主 | 失敗の時の後始末 | 主の誤り | 二次の失敗 |
|---|---|---|---|---|
| schema の参照（`_expected_schema_objects`、補助の `:memory:`） | この関数 | close を一回試みる | 元の誤り（`DatabaseError` など、sqlite でない誤りも） | `Exception` は注記、`BaseException` は伝え `__context__` に主 |
| schema の参照の成功の後の close | 同上 | — | close の失敗は誤りとして出て、handle は出ない | — |
| snapshot の `BEGIN` の失敗 | snapshot | snapshot を止め close を一回試みる | `JournalStorageError("cannot begin read")`、`__cause__` に元 | close の失敗は注記 |
| 読みの中の `JournalError` | snapshot | ROLLBACK を一回試みる。致命なら止めて close | 元の誤り | ROLLBACK の失敗は注記。ROLLBACK に失敗したら非致命でも止めて close（注記） |
| 読みの中の sqlite の誤り | snapshot | ROLLBACK、止めて close | `JournalStorageError("read failed")` | 両方の注記 |
| 読みの中の `BaseException` | snapshot | ROLLBACK、止めて close | 元の例外 | 注記。ROLLBACK からの中断でも close を一回試みる |
| 読みの終わり（COMMIT・ROLLBACK）の失敗 | snapshot | 同上 | `JournalStorageError("cannot end read")` | 注記 |
| `SqliteJournal` の読み（C5 でない） | journal | 変更なし | 変更なし | 変更なし（試験で固定） |

「close を一回試みる」は試みであり、回収の証明ではない。試験の fixture の「kept」（close が誤りを返し実際には閉じない）では、snapshot は閉じた状態として扱うが接続は回収されておらず、最後の後始末は fixture が行う。D93 の「失敗のすべての経路で接続を閉じる」と D95 の表の「一回の close」を、この意味に訂正する注記を各文書に付けた。

## 9. 回帰と変異の結果【実験】

### 9.1 環境

Python 3.12.3、SQLite 3.45.1、uv 0.11.32。有効 UID 1000（`setpriv`）と 0。marker `not privileged and not sandbox and not simulation and not e5 and not e6`、`-W error::ResourceWarning`。各試験が有効 UID を記録する。

### 9.2 集合

| 集合 | UID 1000 | UID 0 |
|---|---|---|
| A の全体の焦点の集合（46 のファイル：D95 の集合 ＋ SQLite の互換 ＋ D97 の二つ。D95 C5、D93 C5、C6-A、D91、D89、D87、D85、SQLite journal、budget ledger を含む） | 1431 passed（skip 0、deselect 0、全件が有効 UID 1000） | 1431 passed（同、全件が有効 UID 0） |
| B の全体の焦点の集合（56 のファイル：A の集合 ＋ B の固有） | 1554 passed（skip 0、deselect 0） | 1554 passed（skip 0、deselect 0） |
| B の D80 の対（`-k` で二つを選ぶ） | 2 passed、34 deselected（意図した選択） | 2 passed、34 deselected |
| C6-A（D95 を合わせた 72 ＋ D97 の 115） | 187 passed | 187 passed |
| C5：D97 ＋ D95 C5 ＋ D93-E | 95 passed | 95 passed |
| SQLite の互換（13 のファイル：journal、ledger、permits、回復、import の契約など） | 468 passed | 468 passed |

D95 の試験の変更：二つの名前の変更（`test_reserve_consume_release` → `test_reserve_begin_settle_and_release`、`test_consuming_a_work_reservation_after_the_deadline_is_refused` → `test_starting_work_on_a_reservation_after_the_deadline_is_refused`）。意図は保った：前者は部分の消費・超過の拒否・解放・二度目の拒否を新しい寿命で確かめ、後者は「期限の後に新しい作業を始めない」を確かめる（精算は D97 の回帰で別に確かめる）。`clean` の検査は `eligible_for_success` と個別の観点の検査に置き換えた。読みの失敗の試験は、二つ目の chunk を consumed 16 から「consumed 8 ＋ 保留 8」に改めた（D97-G の保守的な保留）。必須の再走査の失敗は FAILED と `verification=FAILED` を加えて確かめる。不正な遷移に `pass_verification` の 3 の場合を加えた（69 → 72）。削除・skip はしていない。

### 9.3 変異（どれも適用は一か所だけ、適用後にファイルをバイト単位で復元）

C5（95 の試験）：8/8 を検出。

| 変異 | 結果 |
|---|---|
| 補助の close を `finally` に戻す（主の喪失） | 3 failed |
| 補助の close の注記を別の文に | 3 failed |
| 成功の後の補助の close を省く | 3 failed |
| snapshot の読みを共有の rollback に戻す | 4 failed |
| ROLLBACK の失敗で止めない | 1 failed |
| ROLLBACK からの中断で close を省く | 1 failed |
| BEGIN の失敗の close の注記を落とす | 1 failed |
| ROLLBACK の注記を落とす | 5 failed |

C6-A（187 の試験）：15/15 を検出。

| 変異 | 結果 |
|---|---|
| Budget の識別と記録の同一性の検査を除く | 2 failed |
| Budget の識別の検査だけを除く（記録の同一性は残る） | 初回は生存（振る舞いは記録の検査が拒否、違いは診断だけ）。外部の handle の拒否の診断を試験に固定した後、1 failed |
| 精算で金額の検査の前に残高を変える | 2 failed |
| 呼び出し元の limits を参照のまま保つ | 1 failed |
| 書き換え可能な `source_id` で解放 | 1 failed |
| 古い token を受け入れる（同一性でなく存在の検査） | 2 failed |
| claim の後の中断が取得の処理を逃れる（`except Exception`） | 21 failed |
| 0 以下の size を受け入れる（正規化） | 2 failed |
| 0 以下の depth を受け入れる | 2 failed |
| 照合の失敗を忘れる | 5 failed |
| 期限の後の精算を拒否する | 26 failed |
| 始まった予約を保留でなく解放する | 9 failed |
| 読みの失敗を別の誤りに置き換える（主の喪失） | 12 failed |
| 処分の中の中断を飲み込む | 1 failed |
| 真偽値で回収の確認を受け入れる | 2 failed |

### 9.4 静的な検査

`ruff format`・`ruff check`：変更なし・合格。`mypy`（374 のファイル）：問題なし。`lint-imports`：10 の契約を保持。秘密の走査：index と各コミットで合格。

## 10. 両 branch の一致【実験】

| A | B | patch-id（`--stable`） |
|---|---|---|
| `c450d3c`（C5） | `7ce02d4` | `993aad3647ecb4d35f25f3d5855b7765e01b7f97`（一致） |
| `0324eec`（C6-A） | `20bb5ff` | `9a15eec505ede68e49ebdbc8f42c20d0b2647980`（一致） |

`sqlite_journal.py`、`test_d97_c5_cleanup.py`、`foundation.py`、`test_c6_foundation.py`、`test_d97_c6_corrections.py` は A と B でバイト単位で同一。文書のコミットは C5・C6-A と分けた。B の文書は A と同一で、STATUS だけ branch ごとに異なる。

## 11. C6-B の準備の評価（D97-I）【提案、何も実装しない】

### 11.1 C6-B の前に決めるべき区別

| 論点 | 現在 | C6-B の前に要るもの |
|---|---|---|
| 信頼できる期待の head と、実際の snapshot の照合 | C5 は与えられたバイトの形式と内容を照合する。期待の head が信頼できるかは扱わない | 期待の head の出所（誰が、どの識別で、いつ固定したか）と、snapshot の head との一致の検査を別の段にする（S-C6-11、OD-87-8） |
| DB と WAL の来歴の一貫 | C5 は WAL の形式を拒否する。一貫した DB＋WAL の像を作る責任は取得の側 | 一つの時点の DB＋WAL の取得、その来歴の記録、混ぜた像の拒否 |
| ロック・封印した記述子・一回の権威の所有 | C6-A は合成の token と handle だけ | 各資源の持ち主、受け渡しの一回性、受け渡しの失敗の後始末を状態の表（D95 7.3）に結ぶ |
| 使われなかった権威の処分 | 未設計 | 発行した権威が消費されずに終わる場合の失効と、その記録 |
| 消費の後の worker の喪失 | 未設計 | 消費が記録された後に worker が失われた時は不適格。資源は外部の監督が回収（OD-87-11） |
| 再起動による無効化 | 未設計（OD-87-7(b)） | 再起動をまたぐ権威と消費の記録の扱い。合成の範囲では「再起動で全部無効」を最小にする |
| 後始末の未完了と外部の確認 | C6-A は CLEANUP_INCOMPLETE と未解決の token で見える化するだけ | 外部の確認（監督）が無い限り不適格のまま、という規則 |
| 累積の I/O と同時の占有 | C6-A は累積だけ。メモリ・ディスクの同時の占有は模擬していない（`held` は予約の同時の量で、実の占有ではない） | 占有の資源（メモリ、一時のディスク、記述子の数）を累積と別の次元として定義する |
| 止まる操作の期限 | C6-A の期限は時計の問い合わせで、止まった操作を中断できない | 期限の強制はプロセスの外（監督、OD-87-11）。プロセスの中の検査は補助 |

### 11.2 13 段と S-C6-1〜15 の見直し

- 段 2（取得の前の会計）：C6-A の D97 の寿命（予約・開始・精算・保留）で前提が揃った。期限の外部の強制は未（段 2 の「外部の監督」）。
- 段 3（源とロック）：D97 の所有の token の型を段 3 のロックの所有に使える。実のロック（C3）との結合は C6-B の範囲外。
- 段 4（来歴）：11.1 の最初の二行が未解決。C6-B で合成の「期待の head」を入力にし、照合の段として表すことを提案する。
- 段 8・9（照合と発行）：D97 の `Verification` を段 8 の合成の結果に使える。発行は段 9 で、照合のすべてが PASSED の時だけ（S-C6-7・14）。
- 段 13（処分と受け入れ）：D97 の `Outcome` が「12 まで成功、DISPOSED」の区別の材料になる。`ACCEPTED` は D97 の `eligible_for_success` と同じではない（照合の代役は合成）。
- S-C6-9：C6-A で大部分を合成で覆う（D97 で期限の後の精算と保留を加えた）。S-C6-6・15：持ち主の状態の範囲で一部。S-C6-1〜5・7・8・10〜14：未着手（C6-B 以降）。S-C6-13（worker の喪失）と S-C6-11（来歴）は 11.1 の区別の確定が前提。

### 11.3 脅威のモデルの境界と依存

- C6-A と C6-B（合成）は、同じプロセスの中の誤り（取り違え、二重の操作、失敗の経路）を防ぐ。同じ UID の悪意のある agent（`object.__setattr__`、`gc`、記憶の書き換え）は防がない。それには識別の分離が要る（OD-87-1・OD-87-2）。
- OD-87-1：試験が主張できる範囲（同じプロセスの誤りの防止だけ）を確定する必要がある。
- OD-87-6：C6-B の範囲の拡張（`tests/prototypes/` の中の新しい合成の状態機械）の許可。
- OD-87-9：衝突の即座の拒否を C6-B でも保つかの確定。

## 12. 残る OD-87 の判断【提案、何も承認しない】

D95 の 9 章の候補の表は変えていない。D97 で関係が強まったもの：

- OD-87-1（脅威のモデル）：11.3 の境界。
- OD-87-6（変更の範囲）：C6-B に要る。
- OD-87-9（同時の使用）：D97 の registry は即座の拒否のまま。
- OD-87-10（予算の値）：D97 も値を決めない。試験の値は合成。
- OD-87-11（外部の監督）：止まる操作の期限、worker の喪失、後始末の外部の確認のすべてが依存。
- OD-87-7(b)（再起動をまたぐ消費）：11.1 の再起動の行。

## 13. 残る制限と危険

- C6-A は試験の側の合成の試作で、実の資源を強制しない。証拠も権威も出さない。
- 同一性はプロセスの中の object の同一性で、暗号でも OS の分離でもない。API を迂回する同じプロセスの書き換え（例：registry の内部の dict の直接の変更）は防がない。
- `claim` が registry に登録した後、owner が token を受け取る前の非同期の中断（Python のシグナル）の窓は残る。そこで中断されると token が登録されたまま owner に記録されない。プロセスの中では閉じられない（外部の監督）。
  - **D99 の訂正の注記**：この窓は D99 で閉じた（token を確定の前に owner に保ち、確定の有無を問い合わせる）。ただしプロセスの終了の後の回収は外部の監督のまま。D99 の報告 8 章。
- `accounting_unresolved` は Budget 全体を見る（その owner の分だけではない）。共有の Budget では保守的に不適格になる。
- 未解決の保留は解かない（この試作の範囲）。解く手続きは外部の確認が要る。
- 期限は協調的な検査で、止まった `read_chunk` や `dispose` を中断しない。
- C5：close の失敗の模擬は fixture の範囲。実の SQLite の close が誤りを返す条件は網羅していない。
- 開発者の書いた試験と変異は独立の受け入れではない。D98 の審査が要る。
- D96 の報告の全文が無く、指摘の文言との完全な一致は未確認。

## 14. 変更したファイルと範囲の確認【静的】

| ファイル | コミット | 範囲 |
|---|---|---|
| `src/agent_core/adapters/sqlite_journal.py` | C5 | 許可された C5 の訂正だけ |
| `tests/unit/test_d97_c5_cleanup.py`（新規） | C5 | 試験 |
| `tests/prototypes/c6_foundation/foundation.py` | C6-A | 隔離した試作 |
| `tests/prototypes/c6_foundation/test_c6_foundation.py` | C6-A | 新しい API への適合（意図は保つ） |
| `tests/prototypes/c6_foundation/test_d97_c6_corrections.py`（新規） | C6-A | D96 の回帰 |
| `docs/reviews/D97_D96_ACCOUNTING_OWNERSHIP_AND_C5_CORRECTIONS.md`（新規） | 文書 | この文書 |
| `docs/reviews/D93_EVIDENCE_CORRECTIONS_AND_SQLITE_SNAPSHOT.md` | 文書 | close の過大な主張への訂正の注記だけ |
| `docs/reviews/D95_C5_CORRECTIONS_AND_C6_FOUNDATION.md` | 文書 | C5 の表への訂正の注記だけ |
| `docs/STATUS.md` | 文書 | branch ごとの状態 |

していないこと：C6-B〜G の実装、本番の権威の発行、許可の外の新しい製品の部品、並行の別の試作の変更、W37 の branch の変更、依存関係と CI の変更、正式な gate の変更、実のモデルの API の呼び出し、有料の操作、特権の試験、E-5・E-6 の実行、holdout の repository への接触、配置、未解決の本番の方針の承認、SG-1 と Phase 2 の受け入れの宣言、商用の業務管理の機能。`src/` から試作への import が無いことは試験で確かめる。

## 15. 支出の確認

実の API の費用は **$0**。有料の API、有料の操作、外部の課金の仕組みは使っていない。CI も起動していない。
