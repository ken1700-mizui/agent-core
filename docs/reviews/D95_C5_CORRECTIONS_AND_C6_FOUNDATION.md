# D95：C5 の所有の訂正と、隔離した C6 の基礎

> 状態：**DRAFT**（独立の審査の前。何も承認しない。候補の設計を本番の決定として扱わない）
>
> 範囲：D94 の三つの指摘（D94-01 MEDIUM、D94-02 LOW、D94-03 LOW）の訂正、C5 の所有と誤りの経路の表、C6 の順序の訂正（文書）、隔離した合成の C6-A の基礎（`tests/prototypes/c6_foundation/`）、OD-87-1〜14 の候補の表。
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。

---

## 0. 起点（凍結した基準）とコミット

| 対象 | 開始時の SHA（確認済み） |
|---|---|
| A `impl/phase-2-evaluation` | `ee0deceb0c62ef4c244a51581350f96d4470fcab` |
| B `dev/weekend-e6-development` | `d4e87c83c94be3445bb6a733be3a0fe56b5a5c36` |
| main | `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c` |
| 設計の参照 | `39d929f7906b9afecfac653718cd5003ff2886f4` |

A のコミット（範囲を分けた三つ）：

1. `37a4497356367252824a3ae8f8716b7fcfe6c159` — D95-A〜C（`src/agent_core/adapters/sqlite_journal.py`、`tests/unit/test_d95_c5_ownership.py`）
2. `21cc2aff0ee1b6e367831f414c8e9a1cd8b24ff2` — D95-F（`tests/prototypes/` だけ）
3. 文書と設計（この文書、D93 の文書の訂正の注記、STATUS）

B には 1・2 を `cherry-pick -x` で移した（`git patch-id --stable` が A と一致）。B の文書のコミットは、共有の文書を A とバイトで同じにし、STATUS だけ B 用にした別のコミット。B のコミットの SHA は最終の報告に記す。

関係の無い枝と、並行の W35 の開発には触れていない。

---

## 1. D94 の三つの指摘：先に再現し、後で直した【実験】

`tests/unit/test_d95_c5_ownership.py`（25 の試験）を先に書き、直す前の `sqlite_journal.py`（`ee0dece` の版）で実行した。

| 時点 | UID 1000 | UID 0 |
|---|---|---|
| 直す前（赤） | 19 failed / 6 passed | 19 failed / 6 passed |
| 直した後（緑）。D93-E の 55 と合わせて | 80 passed | 80 passed |

直す前の失敗の内訳（UID 1000。UID 0 も同じ集合）：

| 指摘 | 失敗した試験 | 直す前に観測した事実 |
|---|---|---|
| D94-01 | 構築の失敗 4（Exception・BaseException × 初期化の前・後）、後始末の二次の失敗 2、後始末からの中断 1 | `VerifiedJournalSnapshot` の構築が失敗すると、接続を閉じる者がいない（close の回数 `0 == 1`）。部分的な handle は返らないが、生きた接続が持ち主なしで残った |
| D94-02 | 照合の失敗 2、sqlite の誤りの変換 1、照合中の中断 1、rollback の失敗 1、致命の読みの誤り 1、`with` を出る例外 1、単独の close の失敗 2 | 二次の close の失敗（`sqlite3.OperationalError: synthetic close failure`）が元の誤り（`JournalCorruptionError` など）を置き換えて送出された |
| D94-03 | close の後の metadata 3 | close の後も `owner_epoch`・`instance_id` が値を返した（`DID NOT RAISE JournalClosedError`） |

直す前から通っていた 6 は、環境の記録、成功の受け渡し、8 回の独立の構築、公開の制限、開いている間の metadata、rollback の成功の後の失敗。これらは訂正の後も通る（回帰の確認）。

---

## 2. D95-A（D94-01、MEDIUM）：接続の所有の受け渡し

### 2.1 欠陥

D93 の `open_verified_bytes` は、照合が済んでから `try` の外で `VerifiedJournalSnapshot(...)` を作っていた。構築が失敗すると、factory はすでに接続の後始末の範囲を出ており、handle はまだ無いので、接続の持ち主がいなかった。

### 2.2 契約（実装）

- factory は handle ができるまで接続を排他で所有する。構築は後始末の範囲の内に置いた。
- 構築の失敗（`Exception` と `BaseException` の両方）では、後始末をちょうど一回だけ試みる（`_close_after_failure`）。
- 元の失敗を保ち、部分的な handle を返さない。修復も代替も、盲目の再試行もしない。
- 受け渡しの点は、構築子が戻った時。その後、factory は参照を持たずに `return` する。
- C3 は変えていない。

### 2.3 試験

| 試験 | 確かめること |
|---|---|
| 成功と受け渡し | handle が接続を持ち、close で実際に閉じる |
| 構築の失敗（4 通り、照合の完了も確認） | close はちょうど一回。例外は注入した元の誤りのまま |
| 後始末の二次の失敗（reclaimed・kept） | 元の誤りに注記が付く。fixture の範囲の内で、接続が実際に閉じたかを区別して確かめる |
| 後始末が出した中断 | 抑えずに伝える。`__context__` は元の誤り |
| 8 回の繰り返しの構築 | 独立の handle。記述子は増えない |
| 公開の制限 | D93-E の制限（直接の構築、写し、pickle）を保つ |

---

## 3. D95-B（D94-02、LOW）：元の例外を保つ

### 3.1 契約

- 元の誤りを主として送出する。sqlite の誤りの `JournalStorageError` への変換は保つ。
- 二次の close の失敗は、主の例外の注記（`add_note`）に記す。close は一回だけ。
- `BaseException` を一律には抑えない。close が出した中断は伝え、その `__context__` に主の誤りが残る。
- 後始末に失敗した時に証拠を返さない。

### 3.2 隣の失敗の経路の監査【静的＋実験】

| 経路 | D93 での振る舞い | D95 での振る舞い |
|---|---|---|
| 照合（`_verify_snapshot`）の失敗 | `finally` の ROLLBACK と close の失敗が主の誤りを置き換えうる | ROLLBACK を一回試み、その失敗は注記。続けて factory が close を一回試みる |
| 照合の成功の後の ROLLBACK の失敗 | — | `JournalStorageError`。証拠を返さない |
| 致命の読みの誤り（`_stop`） | close の失敗が主を置き換える | `sys.exception()` で主を取り、close の失敗は注記 |
| `with` の本体の例外（`__exit__`） | close の失敗が本体の例外を置き換える | 本体の例外を主にし、close の失敗は注記。例外は抑えない |
| 単独の `close` | sqlite の誤りがそのまま出る | `JournalStorageError("cannot close the snapshot (not retried)")`。参照を先に外すので再試行されない |

### 3.3 「実際に閉じた」と「閉じる前に失敗を注入した」の区別

試験の代理の接続には二つの型の失敗がある。

- **reclaimed**：本物の `close` を呼んだ後に誤りを出す。接続は実際に閉じている。
- **kept**：`close` を呼ばずに誤りを出す。接続は開いたまま。

kept では、C5 の handle は閉じた状態になるが、接続は回収されていない。最後の後始末は試験の fixture が行う。D95 は、kept の場合に接続が回収されたとは主張しない（C5 は再試行しない契約）。

---

## 4. D95-C（D94-03、LOW）：閉じた後の metadata

- `owner_epoch` と `instance_id` は close の後 `JournalClosedError`。開いている間は値を返す。
- 開いた状態の検査は、`read_tenant`・`read_run`・`head`・`verify_tenant`・`owner_epoch`・`instance_id` の全部で同じ（`_require_open`）。
- 致命の停止の後も同じく拒否する。
- `close` は冪等。閉じた handle への `with` の進入は拒否する。
- 単一のスレッドの所有は保つ（`check_same_thread=True`）。
- **境界**：metadata の accessor は C6 の lease の代わりにならない。close の後に要る metadata は、将来の証拠の持ち主が、開いている間に写し取る。C5 の中に C6 の権威を置かない。

---

## 5. D95-D：C5 の所有と誤りの経路の表【静的＋実験】

| 段 | 持ち主 | 許す受け渡し | 失敗の振る舞い | 後始末の責任 | 公開の例外の契約 |
|---|---|---|---|---|---|
| 入力の検査（型、`max_bytes`、形式 6.3） | 呼び出し元（`data`） | なし（接続はまだ無い） | 即座に拒否 | なし | `JournalArgumentError`・`JournalSchemaError`・`JournalCorruptionError` |
| 接続の作成（`:memory:`、`check_same_thread=True`） | factory（作成が戻った時から） | なし | 作成の失敗では接続は無い | なし（`conn is None`） | `JournalStorageError` |
| 防御の設定（`_restrict_snapshot_connection`） | factory | なし | 一回の close。close の失敗は注記 | factory | sqlite の誤り → `JournalStorageError`。ほかはそのまま |
| deserialize（`data` の写し一つ） | factory | なし | 同上 | factory | 同上 |
| `query_only` と authorizer | factory | なし | 同上 | factory | 同上 |
| schema の検査、journal と ledger の照合（`BEGIN DEFERRED` … `ROLLBACK`） | factory | なし | ROLLBACK を一回（失敗は注記）、続けて close を一回 | factory | `JournalSchemaError`・`JournalCorruptionError` はそのまま。sqlite の誤り → `JournalStorageError`。成功の後の ROLLBACK の失敗 → `JournalStorageError` |
| handle の構築 | factory | なし | close を一回。元の誤りを保つ | factory | 構築の誤りをそのまま（`BaseException` を含む） |
| 所有の受け渡し | 構築子が戻った時に handle へ | factory → handle の一回だけ | — | handle | — |
| 公開の読み | handle | なし（接続を外へ出さない） | 閉じていれば拒否。致命の誤りでは handle が一回閉じる | handle | `JournalClosedError`。致命の誤りは主のまま、close の失敗は注記 |
| 文脈の出口（`__exit__`） | handle | なし | 本体の例外があれば close の失敗を注記。無ければ close の失敗は送出 | handle | 本体の例外を抑えない。単独では `JournalStorageError` |
| 明示の close | handle | 参照を外す（以後は閉じた状態） | 一回だけ試みる。冪等 | handle | `JournalStorageError("cannot close the snapshot (not retried)")` |
| 主と二次の例外 | — | — | 主を送出。二次の `Exception` は注記。二次の `BaseException` は伝え、`__context__` に主 | — | — |

**D97 の訂正**：この表は二つの経路を欠いていた（D96-01・D96-02）。(1) schema の照合のための補助の `:memory:` 接続（`_expected_schema_objects`）：D95 では `finally` で close しており、close の失敗が元の誤り（主）を置き換えた。(2) `verify_tenant` などの読みの ROLLBACK の失敗：D95 では共有の `_rollback_quietly` が黙って捨て、診断が残らなかった。また表の「一回の close」「handle が一回閉じる」は、close を一回**試みる**ことを意味し、回収の保証ではない。訂正後の表は D97 の 8 節。

### 5.1 保った性質

- バイトの上限（`max_bytes`、呼び出し元の注入、本番の値は未承認）。
- 単独の rollback journal の形式（18・19 番が 1・1）。WAL の形式は拒否し、直さない。
- WAL の前提：C5 は WAL を集めない。一貫した像を作る責任は信頼できる取得の側にある（OD-87-8）。
- 読むだけの消費、防御の設定、authorizer、journal の互換（`test_sqlite_journal*`・journal identity・budget ledger・permits の回帰が通る。11 節）。

### 5.2 主張しないこと

- `query_only` だけでは隔離にならない（D93 6.5：`query_only` の層だけでは `VACUUM INTO` がファイルを作った）。隔離は多層の防御（防御の設定・authorizer・`query_only`）の組で、その上でも本番の隔離は主張しない。
- SQLite の内部の一時の記憶、CPU、メモリは `max_bytes` の保証の外。一時の記憶の方針は変えていない。

---

## 6. C5 の互換【実験】

- C1〜C4 の本番の実装は変えていない（`git diff ee0dece..37a4497` は `sqlite_journal.py` と新しい試験だけ）。
- `open_verified_bytes` と `VerifiedJournalSnapshot` を使う本番のモジュールは無い（`src` の中の参照は `sqlite_journal.py` だけ）【静的】。
- 書き手、supervisor の実行、`transition.py`、暗号、記録の形式、依存、CI、gate は変えていない。

---

## 7. D95-E：C6 の順序の訂正【提案】

### 7.1 D93 8 節の欠陥（D94 の指摘）

| 欠陥 | D93 の記述 | 訂正 |
|---|---|---|
| 証拠の早すぎる発行 | S-C6-1「段 1〜5 を順に通した結果だけが `VerifiedEvidence` になる」。目録の結び付け（段 6）と権威（段 7）の前 | `VerifiedEvidence` は、目録の結び付けと C1〜C5 の照合のすべての後に、権威だけが発行する（新しい段 9） |
| 使用の後の照合が解放の後 | 処分と後始末（段 10）の後に、使用の後の検出（段 11） | 使用の後の照合は、それに要る資源（封印した snapshot、ロック）を解放する前（新しい段 12） |
| 予算と期限が最後 | 全体の予算（段 12）、外部の期限（段 13） | 資源の会計と期限の監督は取得の前から（新しい段 2） |
| 仮の取得物と証拠の区別が無い | 段 2 の取得物の扱いが無い | 仮に取得した物は照合済みの証拠ではない。型で区別し、消費者に渡さない |
| 不完全な結末 | 照合の未完了、worker の喪失、不確かな後始末の扱いが無い | どれも受け入れにならない。拒否として記録する |

D93 の文書の本文は履歴として残し、8 節と 14 節に訂正の注記を加えた。

### 7.2 訂正した 13 段の寿命

| 段 | 内容 | 使う部品・前提 | 出口の条件 |
|---|---|---|---|
| 1 | 信頼できる入力と方針（run・scope・record id、注入した方針） | D66-01 の信頼できる承認、方針の明示 | 方針のすべての値が明示されている |
| 2 | 取得の前の資源の会計と期限の監督 | C6-A の会計（8 節）、外部の監督（OD-87-11） | 予算と期限が動いている。これより前に読まない |
| 3 | 保持する源とロックの識別 | C3 `acquire_lock_at`、C2 の識別 | ロックと源の識別を保持 |
| 4 | 一貫した SQLite の snapshot の来歴 | 信頼できる取得の側の DB＋WAL の扱い、信頼できる期待の head（OD-87-8） | 来歴が期待の head と結ばれた |
| 5 | 上限つきの取得 | C2 `read_at`、予算 | 仮の取得物（証拠ではない） |
| 6 | 不変の snapshot と封印の確認 | 候補：封印した memfd（OD-87-3） | 封印を `F_GET_SEALS` で確認 |
| 7 | 完全な目録と、証拠の識別の結び付け | D85-A の目録、C2・C3 の識別 | 欠けも余りも無い |
| 8 | C1〜C5 の照合 | C1・C4（封印したバイト）、C5（封印した journal の像） | すべて実行され、すべて合格 |
| 9 | 権威の発行（すべての照合の後だけ） | 権威の識別と鍵（OD-87-2・13） | `VerifiedEvidence` |
| 10 | 原子的な一回の消費と、有効な lease | 一回の消費の記録（OD-87-7）、重複は即座に拒否（OD-87-9 の候補） | lease が有効 |
| 11 | 所有を保ったままの消費 | 同じ封印した記述子だけを使う | 使用の完了 |
| 12 | 要る資源を解放する前の、使用の後の照合 | digest の再確認（検出の層、OD-87-5） | 一致の確認 |
| 13 | 処分、後始末、最終の受け入れの判断 | D91-B の確かめた不在 | 受け入れは「1〜12 がすべて成功し、後始末が確かめられた」時だけ |

### 7.3 状態の遷移と資源の所有の表

| 状態 | 段 | 持つ資源 | 持ち主 | 許す次の状態 | 失敗の行き先 | 後始末の責任 |
|---|---|---|---|---|---|---|
| `INPUT_ACCEPTED` | 1 | なし | 呼び出し元 | `BUDGETED`、`REJECTED` | `REJECTED` | なし |
| `BUDGETED` | 2 | 予算の予約、期限 | C6 の持ち主 | `SOURCE_RETAINED`、`FAILED` | `FAILED` | 予約の解放 |
| `SOURCE_RETAINED` | 3 | ＋ロック、源の識別 | 同上 | `PROVENANCE_BOUND`、`FAILED` | `FAILED` | ロックの解放 |
| `PROVENANCE_BOUND` | 4 | 同上 | 同上 | `ACQUIRED`、`FAILED` | `FAILED` | 同上 |
| `ACQUIRED` | 5 | ＋仮の取得物（証拠ではない） | 同上 | `SEALED`、`FAILED` | `FAILED` | 取得物の破棄 |
| `SEALED` | 6 | ＋封印した snapshot の記述子 | 同上 | `BOUND`、`FAILED` | `FAILED` | 記述子を閉じる |
| `BOUND` | 7 | 同上＋目録の結び付け | 同上 | `VERIFIED`、`FAILED` | `FAILED` | 同上 |
| `VERIFIED` | 8 | 同上（まだ証拠ではない） | 同上 | `ISSUED`、`FAILED` | `FAILED` | 同上 |
| `ISSUED` | 9 | ＋`VerifiedEvidence`（権威の発行） | 権威 → 持ち主 | `LEASED`、`FAILED` | `FAILED` | 証拠の失効 |
| `LEASED` | 10 | ＋lease、消費の印 | 持ち主（lease の間は処分を拒否） | `IN_USE` | `FAILED` | lease の終了 |
| `IN_USE` | 11 | 同上 | 消費者（所有は持ち主に残る） | `POST_VERIFIED`、`FAILED` | `FAILED` | 同上 |
| `POST_VERIFIED` | 12 | 同上 | 持ち主 | `DISPOSING` | `FAILED` | 同上 |
| `FAILED` | どこでも | その時に持つもの | 持ち主 | `DISPOSING` | — | 持つ資源のすべて |
| `DISPOSING` | 13 | 後始末の予約（cleanup reserve） | 持ち主 | `DISPOSED`、`CLEANUP_INCOMPLETE` | `CLEANUP_INCOMPLETE` | 一回だけ試みる |
| `DISPOSED` | 13 | なし | — | `ACCEPTED`（12 まで成功した時だけ）、`REJECTED` | — | — |
| `CLEANUP_INCOMPLETE` | 13 | 不確か | — | `REJECTED` だけ | — | 外部の回収（OD-87-11） |
| `ACCEPTED`・`REJECTED` | 終端 | なし | — | なし | — | — |

worker の喪失、照合の未完了、期限の超過、不確かな後始末は、どの状態からでも `REJECTED` に行く。`ACCEPTED` には行かない。

C6-A（8 節）の持ち主の状態との対応：`UNACQUIRED`＝段 1〜2、`ACQUIRING`＝段 3〜5、`RETAINED`＝段 5〜7 の合成の代わり、`VERIFICATION_PENDING`＝段 8 の前、`FAILED`・`DISPOSING`・`DISPOSED`・`CLEANUP_INCOMPLETE`＝同じ名の状態。段 9〜12 は C6-A に無い。

### 7.4 訂正した試験の仕様（S-C6）

| 仕様 | 内容 | D93 からの変化 |
|---|---|---|
| S-C6-1 | 段 1〜9 をすべて通った時だけ `VerifiedEvidence`。どの段の失敗でも記述子・memfd・ロックが残らない（UID 1000 と 0 で記述子を数える）。仮の取得物を消費者が受け取れない | 訂正（段 5 ではなく段 9） |
| S-C6-2 | 封印の確認：封印が欠けた memfd を拒否。封印の後の書き込み・伸長・縮小が EPERM | 変更なし |
| S-C6-3 | 照合したバイトと使うバイトが同じ封印した記述子（段 11 の使用を含む） | 補足 |
| S-C6-4 | 消費と lease の開始は一つの原子的な段。二度目と並行の消費は即座に拒否（待たない、OD-87-9 の候補） | 訂正 |
| S-C6-5 | lease：D87-A の 11 の場合。lease の終了は段 12 の後だけ | 補足 |
| S-C6-6 | 処分は段 12 の後。後始末の失敗は `CLEANUP_INCOMPLETE` で再試行しない。結果は拒否 | 訂正 |
| S-C6-7 | 権威の発行は、目録の結び付けと照合の完了が前提。結び付けの前に発行できないことを試験する | 訂正 |
| S-C6-8 | 使用の後の digest の不一致を、解放の前に検出して拒否する（検出であって防止ではない） | 訂正（順序） |
| S-C6-9 | 予算：会計は取得の前から。ちょうど、一つ超え、累積、繰り返しの走査、cleanup reserve、開始の前の期限切れ、作業中の期限切れ。値は注入（最終の値は無い） | 訂正 |
| S-C6-10 | C5 の統合：lease の間に C5 で消費。`owner_epoch`・`instance_id` は開いている間に証拠の持ち主が写す。閉じた後は拒否 | 補足 |
| S-C6-11 | 来歴：信頼できる期待の head と一致する一貫した DB＋WAL の像。古い像と head の不一致を拒否 | 新規 |
| S-C6-12 | 目録の完全性：欠けや余りがあれば発行しない | 新規 |
| S-C6-13 | worker の喪失：外部の照合のプロセスが失われたら拒否し、監督が資源を回収する | 新規 |
| S-C6-14 | 照合の未完了：C1〜C5 のどれかが実行されていなければ発行しない | 新規 |
| S-C6-15 | 遷移の表との一致：表に無い遷移はすべて拒否。`ACCEPTED` は段 12 まで成功し、`DISPOSED` に至った時だけ | 新規 |

C6-A が合成で覆うのは S-C6-9 の大部分と、S-C6-6・S-C6-15 の一部（持ち主の状態の範囲）だけ。

### 7.5 D99 の追記【提案、C6-A の合成の範囲で実験】

D98 の指摘（会計の中断、claim の受け渡し、処分の権限、写し、操作の前の会計）を受け、D99 で次を変えた。詳細は `docs/reviews/D99_D98_INTERRUPTION_SAFE_ACCOUNTING_AND_OWNERSHIP.md` の 6〜10 章と 13 章。上の 13 段と状態の表の枠は変えない。

- 段 2（会計）：各資源の変更は「検査 → 次の不変の状態の準備 → 一回の代入による確定（commit point）」。確定の前の中断は何も起きなかったこと、後の中断は全部が起きたことになる。結果を受け取れなかった呼び出し元は handle の状態で確定の有無を知る。
- 段 3（所有）：claim は「持ち主に結んだ token の発行（未確定）→ registry の確定（HELD）」の二段。中断で確定の有無が分からない時は、持ち主が保った token で状態を問い合わせる。
- 段 5（取得）：写しの全量（WRITE_COPY_BYTES）を最初の読みの前に予約し、組み立ての直前に開始する。足りなければ読みも組み立ても行わない。
- 段 13（処分）：副作用の前に registry の排他の処分の権限（DISPOSING）を取る。DISPOSING の間は誰も取得できない。回収の確認の後にだけ解放（RELEASED）。結果が不確かなら責任を保ち、繰り返さない。
- S-C6 への追加の候補（未承認）：S-C6-16 会計の確定の一回性、S-C6-17 claim の登録と受け渡しの回復、S-C6-18 排他の処分の権限、S-C6-19 写しの拒否、S-C6-20 操作の前の承認（D99 の報告 13 章）。

---

## 8. D95-F：隔離した合成の C6-A の基礎【実験】

### 8.1 置き場と隔離

- `tests/prototypes/c6_foundation/`（`foundation.py`、`test_c6_foundation.py`）。本番の C6 のモジュールは作っていない。
- `src` のどのモジュールも `prototypes` を import しない（AST で試験する）。基礎は標準のモジュールだけを import し、`Evidence`・`Authority`・`Lease` の名を持たない（試験する）。
- 実際の資源は何も強制しない。バイト・走査・時刻は合成の源が自分で数える数で、本物の部品は測る必要がある。

### 8.2 会計の契約（候補）

- **方針**：`AcquisitionPolicy` は、すべての資源（入力のバイト、累積の読みのバイト、累積の書き込み・写しのバイト、目録の項目、走査の深さ、繰り返しの走査、SQLite の処理の許容量、一時の記憶の許容量）の上限、資源ごとの cleanup reserve（`0 ≤ reserve ≤ limit`）、合成の時刻の絶対の期限を明示する。既定の値は無い。値は正確な `int`（`bool` は拒否）。
- **予約**：`reserve(resource, amount, purpose)`。累積の資源では「予約＋消費」を上限と比べる。通常の作業（`WORK`）は `limit − reserve` まで、後始末（`CLEANUP`）は `limit` まで。走査の深さは天井の型で、一つの値を同じ上限と比べ、累積しない。
- **消費**：`consume(reservation, amount)` は予約の残りまで。超えれば拒否。
- **解放**：`release(reservation)` は一回だけ。二度目と解放の後の消費は `ReservationClosed`。
- **拒否**：`BudgetExceeded`・`DeadlineExpired`・`InvalidAmount`・`ReservationClosed` は状態を変えない。
- **期限**：`now ≥ deadline` で作業を拒否する。後始末は許す。期限を過ぎた寿命は清潔な完了にならない。
- **並行**：状態の変更はすべて一つのロックの下。
- **持ち主**：状態は `UNACQUIRED`・`ACQUIRING`・`RETAINED`・`VERIFICATION_PENDING`・`FAILED`・`DISPOSING`・`DISPOSED`・`CLEANUP_INCOMPLETE`。入力のバイト・目録・深さの会計は最初の合成の読みの前。同じ源の二つ目の持ち主は即座に拒否（OD-87-9 の候補の方針）。`CLEANUP_INCOMPLETE` は終端で、再試行しない。
- **清潔な完了**：`DISPOSED` に至り、失敗が無く、期限を過ぎず、未解決の予約が無い時だけ。これは照合でも証拠でも受け入れでもない。

### 8.3 独立に導いた期待値

期待値は試験の中の文字の表で、方針の表から手で計算した。基礎の計算を再利用していない。

方針の表（合成の値。本番の閾値を意味しない）：

| 資源 | 上限 | reserve | 作業の上限（手計算） |
|---|---|---|---|
| 入力のバイト | 32 | 0 | 32 |
| 読みのバイト | 100 | 10 | 90 |
| 書き込み・写しのバイト | 64 | 0 | 64 |
| 目録の項目 | 4 | 0 | 4 |
| 走査の深さ（天井） | 3 | 0 | 3 |
| 走査 | 4 | 1 | 3 |
| SQLite の単位 | 12 | 0 | 12 |
| 一時の記憶のバイト | 24 | 4 | 20 |

累積の読み（作業の上限 90）：30 → 残り 60、30 → 30、29 → 1、2 → 拒否（残り 1 のまま）、1 → 0、1 → 拒否。

cleanup reserve（一時の記憶、上限 24・reserve 4）：作業 20 → 作業の残り 0・後始末の残り 4、作業 1 → 拒否、後始末 3 → 0・1、後始末 2 → 拒否、後始末 1 → 0・0、後始末 1 → 拒否。消費の合計 24。

清潔な経路（大きさ 30、塊 8、深さ (1, 2, 3)）：読みは (0,8)(8,8)(16,8)(24,6)。消費は入力 30、読み 30、書き込み 30、目録 3、深さ 0（天井）、走査 2（取得 1、後始末 1）、SQLite 12、一時の記憶 20。

期限の時系列（期限 2、各塊は会計 → 時刻を一つ進める → 読む）：塊 1 は t=0、塊 2 は t=1、塊 3 は t=2 で拒否。読みは 2 回、読みのバイトの消費 16。

並行（読みのバイト、作業の上限 90、16 のスレッドが 10 ずつ）：9 が成功、7 が拒否、残り 0、未解決の予約 9。持ち主の主張（8 のスレッド）：1 が成功、7 が拒否。

### 8.4 試験（69）と結果

方針の検査（明示、型、reserve ≤ limit、既定の無いこと）、全資源のちょうどと一つ超え、累積の超過、天井、予約・消費・解放、不正な数の型、cleanup reserve の保護、期限（開始の前、作業中、期限の後の後始末、期限の後の完了）、清潔な経路の正確な会計、読みの前の入力の会計、深すぎる目録、取得中の失敗と中断、繰り返しの走査、照合の許容量の超過、照合の失敗、処分の失敗と中断、未解決の予約、不正な遷移、重複の持ち主（直列と 8 スレッド）、並行の予約、隔離（import の検査）。

| 時点 | UID 1000 | UID 0 |
|---|---|---|
| 赤（基礎のモジュールが無い状態で収集） | 収集の誤り（`ImportError`） | 収集の誤り（`ImportError`） |
| 緑 | 69 passed | 69 passed |

赤の記録の正直な注：基礎の初版は試験より先に書き下ろした。試験を書いた後、基礎を scratchpad に退けて赤（収集の誤り）を記録し、戻して緑にした。初回の緑の実行で一つの欠陥（`RETAINED → FAILED` の遷移の欠落）が見つかり、直した。試験の感度は 8.5 の変異で確かめた。

### 8.5 変異【実験】

| 変異 | 結果 |
|---|---|
| 作業が cleanup reserve を使える | 11 failed |
| 累積が予約を数えない（消費だけ） | 8 failed |
| 一つ超えを許す | 20 failed |
| 期限の後の作業を許す | 4 failed |
| `bool` を数として受け入れる | 3 failed |
| 入力のバイトを読みの前に会計しない（会計を除く） | 2 failed |
| 重複の主張を許す | 3 failed |
| 処分の失敗を `DISPOSED` と報告する | 2 failed |
| 完了が期限を無視する | 2 failed |
| 完了が未解決の予約を無視する | 1 failed |
| 二度目の解放を許す | 1 failed |
| 繰り返しの走査を会計しない | 1 failed |

12 のすべてを検出した。ファイルは戻し、`cmp` で同一を確かめた。

C5 の変異（D95-A〜C）：構築を後始末の外に置く 41 failed、factory の close が主を置き換える 6、`owner_epoch` の開いた検査を除く 3、`instance_id` の同 2、`_stop` が主を保たない 1、`__exit__` が主を保たない 1、rollback が主を保たない 1、close の再試行 4、snapshot の close が主を置き換える 2。すべて検出し、戻して `cmp` で確かめた。

### 8.6 会計と所有の限界

- 合成の数を数えるだけで、メモリ・ディスク・プロセス・時刻を強制しない。
- 期限は注入した合成の時刻で、壁の時計や外部の監督ではない。
- 重複の拒否はプロセスの内だけ（再起動やプロセスをまたぐ一回性は無い）。
- 証拠、権威、lease、鍵、memfd、UID の分離、WAL の収集、受け入れとの統合を持たない。
- 本番の依存にしない（`tests/` の内だけ、import の試験あり）。

---

## 9. OD-87-1〜14 の候補の表【提案、何も承認しない】

注：D94 の報告の全文はこの session に無い。候補は D95 の指示に列挙された区別に沿って書いた。D94 の推奨の文言との完全な一致は**未確認の項目**。

| OD | 論点と区別 | 候補（未承認） |
|---|---|---|
| OD-87-1 | 脅威のモデル：同じ UID の権限の無い agent と、信頼できる権威の侵害を区別する。root と kernel は除外 | 同じ UID の agent に対しては防止（識別の分離が要る）と検出を目標にする。権威の侵害は防止の範囲の外で、部分的な検出だけ。root と kernel は除外 |
| OD-87-2 | 識別の配置：生産者、agent、照合者を別の識別にする | 三つの別の UID。本番の UID の割り当ては未承認 |
| OD-87-3 | snapshot の仕組み：封印した memfd と代わりの仕組み | 封印した memfd（Linux 依存）。代わり：照合者だけが書ける場所の私的な写しと digest（検出だけ）、ファイルシステムの snapshot（外部の依存） |
| OD-87-4 | プロセスの強化と記述子の継承 | 権威と照合者の dumpable の無効化、ptrace の制限、no_new_privs、`CLOEXEC` と継承する記述子の最小化。実装と検証は未着手 |
| OD-87-5 | 使用の後の digest の確認 | 必須にし、解放の前に置く（7.2 段 12）。検出の層で、防止ではない |
| OD-87-6 | 製品のコードの変更の範囲 | D95 では C5 の訂正と `tests/prototypes/` だけ。次の package ごとに範囲の拡張が要る |
| OD-87-7 | (a) C6 の置き場と import-linter の契約。(b) 再起動をまたぐ永続の消費の権威 | (a) 独立の package と契約（名前は未定）。基礎は `tests/` に留める。(b) 一回の消費を永続の記録に残す（置き場、書き手の識別、再起動の後の照合は未定） |
| OD-87-8 | SQLite の deserialize への依存、WAL の取得の責任、信頼できる期待の head | 信頼できる取得の側（照合者の識別）が一貫した DB＋WAL の像に責任を持つ。期待の head は信頼できる記録から。C5 は WAL の形式を拒否し続ける |
| OD-87-9 | 同時の使用：即座の拒否と、上限つきの待ち | 即座の拒否（D95-F の隔離した方針）。待ちは導入しない |
| OD-87-10 | 予算の値と全体の予算 | run ごとの全体の予算と cleanup reserve。値は事前登録した測定で決める。D95 は値を決めない |
| OD-87-11 | 外部の監督 | 照合を別のプロセスに置き、期限で止める。worker の喪失は拒否、資源は監督が回収 |
| OD-87-12 | E-5 の再度の適格の確認 | E-5 の受入は既存の範囲で保つ。C6 が E-5 の証拠の経路に触れる統合の前に、再度の適格の確認の要否を決める。今は実行も拡張もしない |
| OD-87-13 | 起動の部品と鍵の配送 | 起動の部品は別の識別。鍵は agent が読める場所に置かず、権威のプロセスにだけ専用の経路で渡す。実際の鍵と起動の部品は未承認 |
| OD-87-14 | W13〜W17 の試作の取り込み | 訂正した寿命（7 節）に照らして再評価する。取り込まない |

### 9.1 次の C6 の package ごとに要る所有者の判断【提案】

| package | 内容（すべて隔離・合成から） | 前に要る判断 |
|---|---|---|
| C6-B | 13 段の状態機械の合成の版（照合の代役、目録の結び付け、照合の後だけの発行、遷移の表の試験 S-C6-12・14・15） | OD-87-6 の拡張、OD-87-9 の確定、OD-87-1（試験が主張する範囲） |
| C6-C | 封印した memfd の snapshot の隔離した試作（S-C6-2・3） | OD-87-3、OD-87-6、OD-87-8（journal の像を扱うなら） |
| C6-D | 権威の発行と一回の消費（合成の鍵、プロセスの内、S-C6-4・7） | OD-87-2、OD-87-13（合成の範囲）、OD-87-7(a) |
| C6-E | 外部の監督と worker の喪失（S-C6-9・13） | OD-87-11、OD-87-4、OD-87-10 |
| C6-F | 再起動をまたぐ永続の消費 | OD-87-7(b) |
| C6-G | 消費者と起動の部品への統合（本番） | 上のすべて、OD-87-12 の再度の適格の確認、OD-87-14、本番の UID（OD-87-2）、実際の鍵（OD-87-13） |

### 9.2 本番への阻害要因

本番の権威、本番の UID の割り当て、統合した memfd の権威、全体の資源の強制、実際の起動の部品と鍵の配送、再起動をまたぐ一回性、外部の監督、本番の適格の確認。どれも未着手か未承認。

---

## 10. E-5 への影響【静的】

E-5 の受入は既存の範囲（commit `893f4e64195df7d731fd60db331ed09986e9f721`、run `46296763971`、artifact `15323849764`）に限る。D95 の変更は、本番の消費者が使わない C5 の factory と handle（`src` の中の参照なし）と、`tests/` の内の試作だけ。E-5 の証拠の経路には触れない。E-5 の実行も範囲の拡張もしていない。

---

## 11. 試験の環境・命令・結果【実験】

環境：Python 3.12.3（`uv.lock` で固定）、SQLite 3.45.1。UID 1000（非 root）と UID 0。

印：`-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。外側を `timeout` で区切った。全体の実行はしていない。資源の枯渇の試験はしていない。

選んだ集合：D95 の C5 の試験、C6 の基礎の試験、D93-E、D93-A〜D、D91 の C1〜C4、該当する D89・D87・D85、SQLite の journal・journal identity・budget ledger・permits の互換。B ではさらに B の該当の試験と D80 の二つ。

| 枝 | UID 1000 | UID 0 |
|---|---|---|
| A（44 ファイル） | 1298 passed | 1298 passed |
| B（54 ファイル） | 1421 passed | 1421 passed |
| B の D80 の二つ | 2 passed（34 deselected） | 2 passed（34 deselected） |

各試験は実効 UID を一行ずつ記録し、UID 1000 の実行は 1000 だけ、UID 0 の実行は 0 だけだった。

静的な検査：`ruff format --check`、`ruff check`、`mypy`（変更したファイル）、`lint-imports`（10 kept）、秘密の走査（index と各コミット）。すべて清潔。

---

## 12. 変更したファイル

| ファイル | 種類 |
|---|---|
| `src/agent_core/adapters/sqlite_journal.py` | 本番（C5 の訂正だけ） |
| `tests/unit/test_d95_c5_ownership.py` | 新しい試験（25） |
| `tests/prototypes/__init__.py`、`tests/prototypes/c6_foundation/__init__.py`、`foundation.py`、`test_c6_foundation.py` | 隔離した試作と試験（69） |
| `docs/reviews/D95_C5_CORRECTIONS_AND_C6_FOUNDATION.md` | この文書 |
| `docs/reviews/D93_EVIDENCE_CORRECTIONS_AND_SQLITE_SNAPSHOT.md` | 訂正の注記（本文は保つ） |
| `docs/STATUS.md` | 枝ごと |

---

## 13. 残る制限と未確認

- 正式な DR-1 と DR-2 は開いたまま。HT-SQL-1 は別に追う。
- 本番の権威、全体の資源の強制、実際の起動の部品、本番の適格の確認は未完了。
- C6-A は合成の会計で、実際の強制を主張しない。
- kept の場合、C5 は接続の回収を主張しない（再試行しない契約）。
- SQLite の内部の一時の記憶・CPU・メモリは `max_bytes` の外。
- D94 の推奨の文言と 9 節の候補の一致は未確認。
- CI、配置、実環境の実行、有料の API、holdout への接触は無い。独立の受入は宣言しない。

---

## 14. 状態

E-5 は既存の範囲で受入。SG-1 は受入されていない。Phase 2 は 9/15。E-6 は受入されていない。D95 は DRAFT で、独立の審査を待つ。
