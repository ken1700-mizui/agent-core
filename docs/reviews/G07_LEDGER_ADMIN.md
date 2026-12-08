# G07 台帳への管理用の通信（E 41、E.Z46）

> 文書の状態：**DRAFT**（2026-12-08 UTC。実装の前に 2〜4 章を書き、実装の後に 1・3・5〜10 章を書いた）。書いたのは Claude Code ⑤（pre-3a）。枝 `dev/pre-3a`。本番の枝には入れない（① が Phase 3A の開始の後に取り込む）。
> 表記：**【確認】** は走らせて、または読んで確かめたこと。**【実験】** は測った値。**【推測】** は確かめていない考え。**【提案】** は案。

## 1. 要約

- E 41 の管理用の通信を、P3 の側の判定（`src/agent_core_egress/ledger_admin.py`）と、P1 の側の client（`src/agent_core/spend/admin_client.py`、G02 の store の代わり）に分けて作った。どちらも socket を使わない。今の package の境界（egress は `agent_core` も socket も import しない。`agent_core` は socket を import しない）は変えていない【確認】。
- 判定：P1 の uid だけ（`SO_PEERCRED`）、1 時間に 60 回、要求は 64 KiB まで、決まった 2 つのメッセージだけ、鍵と `seq` の確かめ、停止中は読みと `ENVELOPE_CLOSE`・`CHARGE`・`MONTH_STOP` だけ、裏の台帳を呼ぶ前と後の監査（記録の本文は入れない）、裏の台帳の呼び出しは 10 秒まで、読みは 256 件ずつ。`REFUSED` は「何も書いていない」、`OUTCOME_UNKNOWN` は「読み直して確かめる」【確認】。
- client：答えを G02 の store の結果と例外に写すので、G02 の台帳が、答えが消えた時に読み直し、確かめられない時に `SpendStoreError` で止まる（Run を始めない）【確認】。
- import の契約を 1 つ足した（`ledger-admin-off-the-agent-path`、既存の行は変えない、別の commit）。P3 の中の送信の経路と管理用の通信の分離は、G05 と同じく試験の中の設定で確かめる【確認】。
- 試験は 118。本物の AF_UNIX の socket の組と kernel の `SO_PEERCRED` を使い、両方の UID で root なしで走る【確認】。commit はコード `ad6301a`、契約 `0a11f3c`、試験 `864976e`。
- 変異は 38 のうち 37 を 1 回目で止め、残った C10 は試験を足して止めた（最後は両方の UID で 38/38）。前の G の変異 200 は、両方の UID で 198 を止め、S16（G06 で等価と判断）が残り、M20 は当てはまらない（G06b と同じ）【確認】。
- 回帰は離した木（`864976e`）で、両方の UID とも 3209 passed。静的な検査、守るもの（11 SAME、`tests/support`・C6-A の差分なし）、A との merge の確かめ（衝突なし、重なるファイルなし）も通った【確認】。
- 実の AF_UNIX の受け口と接続、裏の台帳の adapter、Run の開始への配線は作っていない（10 章の取り込みの時の変更）。

## 2. 作るもの（設計）

### 2.1 置き場所と範囲

- E 41 は、独立した台帳への書き込みを、P3 Gateway の中の管理用の経路で行う、とする。P1 は外部の network を持たないので、P1 は専用の IPC で P3 に頼む。
- 今ある package の境界【確認：`pyproject.toml` と `tests/unit/test_g05_egress_request.py`】：
  - `agent_core_egress`（P3）は `agent_core` を import できない。`socket` も import できない（G05 の試験）。
  - `agent_core`・CLI は `agent_core_egress` を import できない（契約 `core-does-not-import-egress`）。
  - `agent_core` は `socket` を import できない。例外は P2 の broker への client（`agent_core.adapters.broker_client`、S-5）だけ（契約 `phase1-no-network-or-process`）。
- この境界を変えずに、次の 2 つに分けて作る。
  1. **P3 の側：`src/agent_core_egress/ledger_admin.py`**。受け取ったバイト列と相手の資格情報（`SO_PEERCRED` で読んだ uid）から答えのバイト列を作る判定。メッセージの形、相手の確かめ、上限、停止中の許可の一覧、監査、裏の台帳（port）への中継。socket は使わない。
  2. **P1 の側：`src/agent_core/spend/admin_client.py`**。`SpendLedgerStore`（G02 の store の port）の代わりになる client。メッセージを作り、答えを G02 の結果と例外に写す。通信は `AdminLink`（port：バイト列を渡してバイト列を受け取る）で行い、socket は使わない。
- メッセージの形は、両方の側が互いを import できないので、両方に同じ定めを書く。両方の側をつないで回す試験（`tests/` は両方を import できる）で、形が一致することを確かめる。
- **作らないもの（取り込みの時）：** 実の AF_UNIX の受け口（P3）と接続（P1）。どちらも `socket` の import が要り、今の契約の例外を足すことになるため（P1 は S-5 と同じ形の例外、P3 は G05 の試験の例外）。試験では、`tests/pre3a_support/admin_fakes.py` の中で `socket.socketpair()` を使い、本物の kernel の `SO_PEERCRED` を読んで判定に渡す（root を要さず、両方の UID で走る）。
- 裏の台帳（外部の保存先への接続、台帳専用の認証情報、`purpose: ledger_admin` の宛先の登録）は作らない。P3 の判定は、裏の台帳を port（`LedgerBackend`）として受け取る。試験では G02 の偽の store を包んだ偽物を使う。
- P1 の PDP による管理用の操作の認可（E 41「認可と監査」）は、P1 の Run の開始と照合の処理への配線と一緒に取り込みの時に行う。この G は「Agent・Tool・Model の経路から管理用のメッセージを作れない」ことを import-linter の契約で守る。

### 2.2 メッセージ（両方の側で同じ）

- 1 回の接続で 1 つの要求と 1 つの答え。枠（長さの前置き）は通信の側（`AdminLink` と P3 の受け口）が扱い、判定と client は中身のバイト列だけを扱う。
- 中身は JSON の object。鍵の並びを決めた書き方（`sort_keys`、区切りに空白なし、ASCII）。読む時は、同じ鍵が 2 回ある object、`NaN`・`Infinity`、真偽値を整数として使うことを拒む。
- すべての要求と答えに `"proto": "agent-core/v1/ledger-admin"` を入れる。送信の関門のメッセージとは別の型（E 41「経路の区別」）。
- 要求：
  - `{"op": "LEDGER_APPEND_CONDITIONAL", "entry": {…}, "expected_head_seq": n, "idempotency_key": "…"}`
  - `{"op": "LEDGER_READ", "from_seq": n}`
- 答え：
  - `{"answer": "APPEND_RESULT", "status": "APPENDED|DUPLICATE|HEAD_MOVED", "head_seq": n, "existing": {…}|null}`
  - `{"answer": "READ_RESULT", "entries": […], "complete": true|false}`（1 回に最大 256 件。残りがあれば `complete: false`）
  - `{"answer": "REFUSED", "reason": "…"}`：**何も書いていない**ことが確かな拒否。
  - `{"answer": "OUTCOME_UNKNOWN", "reason": "…"}`：書いたか分からない（追記だけ）。P1 は読み直して確かめる。
- 上限の値（PROVISIONAL）：要求は 64 KiB まで、答えは 1 MiB まで、読みは 1 回に 256 件。

### 2.3 P3 の判定（`LedgerAdminService.handle(peer, request) -> answer`）

順に確かめ、最初に当たったもので答える。`handle` は例外を外に出さない（中の想定外の例外は `OUTCOME_UNKNOWN`、理由 `INTERNAL`）。

1. **相手**：`peer.uid` が P1 の uid でなければ `REFUSED PEER_NOT_P1`。回数に数えない（P1 でない相手が P1 の回数を使い切れないように）。
2. **回数**：P1 からの要求を、単調な時計の 3600 秒の窓で数える。窓の中に既に 60 回あれば `REFUSED RATE_LIMITED`（拒んだ要求は数えない）。それ以外は、この先で拒んでも 1 回と数える。窓から出るのは、時刻が `記録の時刻 + 3600` 以上になった時。
3. **大きさ**：要求が 64 KiB を超えれば `REFUSED TOO_LARGE`（ちょうど 64 KiB は通す）。
4. **形**：JSON と鍵の形が違えば `REFUSED BAD_REQUEST`。追記は、`entry` が object で、`entry.seq`（整数）、`entry.idempotency_key`（文字列）、`entry.body.kind`（G02 の記録の種類の 9 つのどれか）を持つこと。
5. **鍵と順番（追記）**：`idempotency_key` が `entry.idempotency_key` と違えば `REFUSED KEY_MISMATCH`。`entry.seq` が `expected_head_seq + 1` でなければ `REFUSED SEQ_MISMATCH`。
6. **停止中（E 41）**：停止の状態（外から渡す `is_stopped()`。例外を出したら停止として扱う）で、読みと、安全な側の記録の追記だけを許す。許す記録は `ENVELOPE_CLOSE`・`CHARGE`・`MONTH_STOP` の 3 つ。ほか（`ALLOCATE`・`ENVELOPE_OPEN`・`RELEASE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE`・`MONTH_RESUME`）は `REFUSED STOPPED`。
7. **監査（前）**：裏の台帳を呼ぶ前に、試みを監査に書く。書けなければ `REFUSED AUDIT_UNAVAILABLE`（何も書いていない）。監査の記録に、記録の本文（`entry`）を入れない。入れるのは、操作、相手の uid、`idempotency_key`、記録の種類、`expected_head_seq` か `from_seq`、要求の大きさ、答えと理由。
8. **裏の台帳を呼ぶ**：単調な時計で時間を測る。
   - 追記：`BackendWriteError` は `REFUSED WRITE_FAILED`、`BackendOutcomeUnknownError` は `OUTCOME_UNKNOWN LOST`、ほかの例外は `OUTCOME_UNKNOWN BACKEND_ERROR`。答えの形が違う（`DUPLICATE` に `existing` が無いなど）時は `OUTCOME_UNKNOWN BAD_BACKEND_ANSWER`。10 秒を超えた時は、答えが何であっても `OUTCOME_UNKNOWN TIMEOUT`（ちょうど 10 秒は通す）。
   - 読み：`BackendReadError` とほかの例外は `REFUSED UNAVAILABLE`。10 秒を超えたら `REFUSED TIMEOUT`。答えが 1 MiB を超えたら `REFUSED ANSWER_TOO_LARGE`。裏の台帳には 257 件を求め、257 件目があれば 256 件を返して `complete: false`。
9. **監査（後）**：答えを監査に書く。書けなければ、追記は `OUTCOME_UNKNOWN AUDIT_UNAVAILABLE`（書いたかもしれないので P1 は読み直す）、読みは `REFUSED AUDIT_UNAVAILABLE`。拒否（1〜6）も監査に書く。拒否の監査が書けなくても、答えは拒否のまま。

### 2.4 P1 の client（`LedgerAdminStore`、`SpendLedgerStore` の代わり）

- `append_conditional(entry, expected_head_seq)`：
  - `APPEND_RESULT` は `AppendResult` に写す。`DUPLICATE` の `existing` は `SignedEntry` として読み直す（形が違えば結果は分からない）。`APPENDED`・`HEAD_MOVED` に `existing` があれば、形が違うとして扱う。
  - `REFUSED` は `StoreWriteError`（何も書いていない）。理由を例外の文に入れる。
  - `OUTCOME_UNKNOWN`、答えの形の違い、答えの `proto` の違い、答えの種類の違い、1 MiB を超える答え、`AdminLinkLostError`（送ったが答えが無い）、ほかの例外は `StoreOutcomeUnknownError`。G02 の `SpendLedger` はこれで読み直して確かめる（E 41「応答が失われた場合と、再試行」）。
  - `AdminLinkNotSentError`（何も送っていないことが確か）は `StoreWriteError`。
- `read(from_seq)`：`complete: true` まで続けて読む。各回の記録は `SignedEntry` として読み直し、`seq` が途切れずに続くことを確かめる。どれかが違えば `StoreReadError`。`REFUSED`・`OUTCOME_UNKNOWN`・通信の失敗も `StoreReadError`。`complete: false` なのに 0 件なら `StoreReadError`。続けて読む回数は 1024 回まで。
- 「台帳の更新を確かめられなければ、実API の Run を始めない」（E 41、E.Z46）は、G02 の `SpendLedger` の既存の規則（確かめられなければ `SpendStoreError`）と、Run の開始の順（`ALLOCATE` を確かめてから Run を始める）で守る。この G は、管理用の通信の壊れ方（届かない、拒まれる、回数の上限、時間切れ、答えの消失と読み直しの失敗、停止中、P1 でない相手）のそれぞれで、`ALLOCATE` が `SpendStoreError` になる（Run を始める処理に進まない）ことを、本物の AF_UNIX の socket の組を通して試験で示す。Run の開始の処理そのものへの配線は取り込みの時。

### 2.5 import の契約

- `pyproject.toml` の契約の節の末尾に、新しい契約を 1 つ足す（既存の行は変えない。commit を分ける）：Agent の loop、context の組み立て、sandbox の実行、Tool、planning、context、Model の port と adapter の module は、`agent_core.spend.admin_client` を import できない（間接の import も）。
- P3 の側は、G05 の試験と同じ形で試験の中の設定を使う：送信の経路の module（`gate`・`transport`・`request`・`check`・`destination`・`inspector`）は `agent_core_egress.ledger_admin` を import できず、`ledger_admin` はそれらを import できない。

## 3. 性質と試験

### 3.1 試験の一覧

試験は `tests/unit/test_g07_ledger_admin.py`（118、parametrize を含む）。偽物は `tests/pre3a_support/admin_fakes.py`。

| まとまり | 確かめること |
|---|---|
| 通しの道 | 本物の AF_UNIX の socket の組を通して、P1 の台帳（G02 の `SpendLedger`）が P3 の判定と偽の裏の台帳に書き、読み、畳み込める。kernel が返す `SO_PEERCRED` の uid と pid が、走らせている UID と pid であること。両方の側の定数（`proto`、64 KiB、1 MiB、256 件、60 回、3600 秒、10 秒）が一致すること |
| 読みの区切り | 300 件は 256 件（`complete: false`）と 44 件（`complete: true`）に分かれ、client は 2 回で全部を読む。ちょうど 256 件は 1 回で `complete: true` |
| 形 | 同じ鍵が 2 回、`NaN`、真偽値、小数、範囲の外の `from_seq`・`expected_head_seq`、余分な鍵、別の `proto`、知らない `op`、UTF-8 でないもの、object でないもの、空、知らない記録の種類、object でない `entry`・`body`、長すぎる鍵（20 通り）は、裏の台帳を呼ぶ前に `BAD_REQUEST`。鍵の違いは `KEY_MISMATCH`、`seq` の違いは `SEQ_MISMATCH`。送信の関門の形のメッセージも `BAD_REQUEST` |
| 相手 | P1 でない uid を本物の socket で拒む（追記は `StoreWriteError`、読みは `StoreReadError`、台帳は `SpendStoreError`、裏の台帳は呼ばれない）。判定は pid ではなく uid。P1 でない相手の 100 回は P1 の回数に入らない |
| 回数 | 61 回目は裏の台帳を呼ぶ前に拒む。ちょうど 3600 秒後に窓から出る（3599.999 秒では出ない）。拒んだ要求は数えない（窓が空いた後にちょうど 60 回通る）。形で拒んだ要求は数える |
| 大きさ | ちょうど 64 KiB の要求は通り、1 バイト多いと `TOO_LARGE`。client は上限を超える要求を送らない |
| 停止中 | `ALLOCATE`・`ENVELOPE_OPEN`・`RELEASE`・`HOLD_NEXT_MONTH`・`HOLD_SETTLE`・`MONTH_RESUME` は `STOPPED`（裏の台帳を呼ばない）。`ENVELOPE_CLOSE`・`CHARGE`・`MONTH_STOP` と読みは通る。停止の状態が読めない時は停止として扱う。台帳で：停止中に `ALLOCATE` は `WRITE_FAILED`、`ENVELOPE_CLOSE` は書ける |
| 監査 | 前の監査が書けなければ裏の台帳を呼ばない（`AUDIT_UNAVAILABLE`）。監査に記録の本文（`run_id` の目印、署名、`prev_hash`）が入らず、鍵と種類は入る。後の監査が書けなければ、追記は `OUTCOME_UNKNOWN`（台帳は読み直して確かめ、記録は 1 つ）、読みは拒否。拒否の監査が書けなくても拒否のまま。拒否も監査される |
| 裏の台帳の結果 | 書けなかった→`REFUSED WRITE_FAILED`（台帳は `WRITE_FAILED`）。答えの消失→`OUTCOME_UNKNOWN LOST`（台帳は読み直して確かめる）。想定外の例外→`BACKEND_ERROR`。形の違う答え 6 通り→`BAD_BACKEND_ANSWER`。ちょうど 10 秒は通り、10.001 秒は `TIMEOUT`。読みの 10 秒超え・失敗・object でない記録・1 MiB 超えは拒否。中の例外は `INTERNAL` で答え、外に出さない |
| P1 の client | 拒否は 1 回で `StoreWriteError`。`OUTCOME_UNKNOWN`・答えの消失・想定外の例外は `StoreOutcomeUnknownError`、送っていないことが確かなら `StoreWriteError`。`DUPLICATE` の記録を読み直して渡す。形の違う追記の答え 8 通り、別の `proto`、1 MiB を超える答え（ちょうど 1 MiB は使う）、種類だけ違う答えは使わない。読みは続きの `seq` を確かめ、空の続きのページと 1024 ページ超えを拒む。読みで良いページ以外の答えと通信の失敗は `StoreReadError` |
| Technical Gate | 条件付きの追記（別の書き手が先に書いた時、台帳が次の `seq` で書き直す）、冪等性（同じ鍵の記録は 1 つ。`DUPLICATE` の記録を確かめて使う）、答えの消失（P3 が書いた後に答えが消えても読み直して確かめる）、再試行（P3 に届かなかった時、同じ鍵で書き直す） |
| Safety Gate：Run を始めない | P3 に届かない、回数を使い切った、停止中、毎回 10 秒を超える、答えの消失の後に読めない、P1 でない相手、の 6 通りで `ALLOCATE` が `SpendStoreError` になり、Run を始める処理に進まない。通信が正しければ始まる |
| Safety Gate：Agent の経路から送れない | `pyproject.toml` の契約 `ledger-admin-off-the-agent-path` が Agent の loop・Tool・Model の port と adapter などを挙げ、木の上で守られている。`tool/registry.py`・`runtime/agent_loop.py`・`adapters/fake_model.py` に import を植えると壊れる。P3 の中で送信の経路と管理用の通信が互いを import しない（植えると壊れる）。新しい 2 つのファイルは socket を使わない |
| Safety Gate：上限 | 上の「回数」「大きさ」「裏の台帳の結果」の時間の行 |

### 3.2 実装の後に足した試験と、変えた試験

1. C10（答えの種類を確かめない）が両方の UID で残った。答えの種類が違っても、鍵の組が違うので別の確かめで止まり、種類の確かめが見分けられていなかった。鍵の組は合っていて種類だけ違う答え（追記に `READ_RESULT`、読みに `APPEND_RESULT`）の試験を足した（`test_an_answer_of_another_kind_with_the_right_fields_is_not_used`）。実装は変えていない。
2. 赤の後、緑にする前に直した試験の側の誤り：別の書き手の封筒が月の上限を超えていた（`amount=1000, monthly_cap=1000` の封筒を 2 つ）ため、条件付きの追記の試験が別の理由で通らなかった。封筒の額を 200 にした。台帳の規則は G02 のまま。
3. lint のための書き換え（長い行、`pytest.raises` の中を 1 文に、型の注釈の不要な `ignore`、例外の名前）。試験の意味は変えていない。赤の時の試験との差分は証拠の `logs/test_diff_red_to_commit.txt`。

## 4. 変異の一覧（実装の前に決めたもの）

P3 の判定（`ledger_admin.py`）：

| 番号 | 変異 |
|---|---|
| L01 | 相手の確かめを外す（P1 でない uid も通す） |
| L02 | 相手の確かめに uid ではなく pid を使う |
| L03 | 回数の上限の比べを `>=` から `>` にする（61 回目を通す） |
| L04 | 回数を相手の確かめの前に数える（P1 でない相手の要求も数える） |
| L05 | 窓から出す比べを `>=` から `>` にする（ちょうど 3600 秒の記録を残す） |
| L06 | 拒んだ要求（回数の上限）も数える |
| L07 | 大きさの比べを `>` から `>=` にする（ちょうど 64 KiB を拒む） |
| L08 | 大きさの確かめを外す |
| L09 | 停止中の許可の一覧に `ALLOCATE` を足す |
| L10 | 停止の確かめを外す |
| L11 | `is_stopped()` の例外を「停止していない」として扱う |
| L12 | 停止中の読みを拒む |
| L13 | 鍵の一致の確かめを外す |
| L14 | `seq` の確かめを外す |
| L15 | 前の監査が書けなくても裏の台帳を呼ぶ |
| L16 | 監査の記録に `entry` を入れる |
| L17 | 追記の時間の確かめを外す |
| L18 | 時間の比べを `>` から `>=` にする（ちょうど 10 秒を拒む） |
| L19 | `BackendOutcomeUnknownError` を `REFUSED` にする |
| L20 | 想定外の例外（追記）を `REFUSED` にする |
| L21 | `DUPLICATE` に `existing` が無い答えをそのまま返す |
| L22 | 読みの `complete` をいつも `true` にする |
| L23 | 読みで 257 件をそのまま返す |
| L24 | 同じ鍵が 2 回ある JSON の object を受け付ける |
| L25 | 真偽値を整数として受け付ける（`expected_head_seq: true`） |
| L26 | 後の監査が書けない時、追記の答えをそのまま返す |
| L27 | 記録の種類を確かめない（知らない種類を通す） |

P1 の client（`admin_client.py`）：

| 番号 | 変異 |
|---|---|
| C01 | `REFUSED` を `StoreOutcomeUnknownError` にする |
| C02 | `OUTCOME_UNKNOWN` を `StoreWriteError` にする |
| C03 | `AdminLinkLostError` を `StoreWriteError` にする |
| C04 | 形の違う `APPEND_RESULT` の `existing` を確かめない（`DUPLICATE` の `existing` を読まずに `None` にする） |
| C05 | 読みを 1 回目の答えで止める（`complete` を見ない） |
| C06 | 読みで `seq` の続きを確かめない |
| C07 | 読みの `REFUSED` を 0 件として返す |
| C08 | 答えの大きさの上限を外す |
| C09 | 答えの `proto` を確かめない |
| C10 | 答えの種類（読みに `APPEND_RESULT` など）を確かめない |
| C11 | `AdminLinkNotSentError` を `StoreOutcomeUnknownError` にする |

- 変異は両方の UID で回す。生き残りは試験を足して殺す。等価の変異は理由を書く。
- G02〜G06b の変異（`mutate.py` の前の一覧）も、変えたファイルが無いことを確かめた上で、回帰として回す。

## 5. 変異の結果

【確認】`mutate.py`（各変異を木の写しに 1 つずつ入れ、名前を挙げた試験が落ちれば止めた）。両方の UID。作業の写しと basetemp は `/tmp/g07-work/mut/` の下だけ。各変異の前と後に `/tmp` が 1777 であることを確かめた（記録の `/tmp 0o1777` の行。1777 でない行は 0）。

| 一覧 | UID 1000 | UID 0 |
|---|---|---|
| G07（L01〜L27、C01〜C11）1 回目 | 37 止めた、1 残り（C10） | 37 止めた、1 残り（C10） |
| G07 最後（C10 の試験を足した後） | **38/38** | **38/38** |
| 前の G（G02・G03・G04・G04b・Q07 の 14・G06b・M20a・G05・G06、合計 200） | 198 止めた、S16 残り、M20 当てはまらない | 同じ |

- C10 の理由と足した試験は 3.2 の 1。
- S16 は G06 の 5.1 で等価な変異と判断したもの。M20 は G04b が行を変えたので当てはまらず、同じ弱め方を今の行に入れた M20a は止めた（G06b と同じ）。
- 前の G の変異は、G07 の試験も足して回した（spend の変異は spend の試験 5 つ ＋ G07、G05・G06 の変異は自分の試験 ＋ G07）。G07 は前の G のファイルを 1 つも変えていない（6 章の変えたファイルの一覧）。
- 変異を回した木は commit と同じ（最後の回の前に取ったハッシュが commit の中身と一致。`logs/mut_tree_vs_commit.txt`）。1 回目の後に変えたのは試験のファイルだけ（C10 の試験を足した）。

## 6. 回帰と静的な検査

【確認】

| 対象 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（68 ファイル）＋ pre-3a の試験 8 ファイル（G02〜G07）、離した木 `864976e` | **3209 passed**、rc=0 | **3209 passed**、rc=0 |

- basetemp は `/tmp/g07-work/u1000/g07` と `/tmp/g07-work/root/g07`。`/tmp` は走らせる前、UID 1000 の後、UID 0 の後のどれも 1777 root:root。時刻表は tzdata 2026e（`reglogs/g07_head.txt`）。
- G06b の 3091 に G07 の 118 を足すと 3209 で、数が合う。
- 静的な検査（離した木）：ruff check と format は通過（437 ファイル）、mypy は問題なし（437）、lint-imports は 13 kept・0 broken（G06b の 12 に新しい契約 1 つ）。
- 変えたファイル（`ad87529..864976e`）：`pyproject.toml`（24 行の追加だけ、削除 0）と新しいファイル 4 つ。
- A との merge の確かめ：`git merge-tree --write-tree` で A（`9689597`）と `864976e` は衝突なし。A が base から変えたファイルと、pre-3a が変えたファイルの重なりはない。

## 7. 守るもの

【確認】

- 守るクラスの AST：11 SAME。
- `tests/support/e6_*.py` と `tests/prototypes/c6_foundation/`：`ad87529..864976e` でも、pre-3a の base `d99edf8` からでも差分なし。
- `src/agent_core_cli`・`src/agent_core_broker`・`src/agent_core_supervisor`・`src/agent_core/types`・`tests/support`・`tests/prototypes`・`docs/STATUS.md`・`docs/decisions/` は変えていない。
- 既存の契約の行は変えていない（`pyproject.toml` は末尾への追加だけ）。G05 の試験も変えていない。
- 費用は $0。実の network、実の外部の台帳、実の model は使っていない。socket は試験の中の AF_UNIX の組だけ（ファイルの道も network の宛先も使わない）。印 privileged の試験はない。CI は起動していない。

## 8. 未確認の項目

1. 条件付きの追記ができる外部の台帳があるか（E 34.3、EXT）。裏の台帳は port と偽物だけ【未確認】。
2. 1 時間に 60 回で足りるか。G02 の台帳は書くたびに全体を読む（1 回の書き込みで、読み 1 回以上 ＋ 追記 1 回。`MONTH_STOP` が要る時は更に）。読みは 256 件ずつ 1 回と数えるので、台帳が 256 件を超えると読みの回数が増える。60 回では、1 時間に 20〜30 回の書き込みで使い切る見込み【推測：測っていない】。
3. 別の UID の本物の相手を拒む場面は、P1 の uid を別の値に設定して確かめた（本物の別の UID のプロセスを作るには root が要るので作っていない）。kernel が返す uid が走らせている UID と一致することは、両方の UID で確かめた【確認】。
4. P3 は裏の台帳の呼び出しを途中で止められない（同期の呼び出し）。10 秒を超えたら答えを「分からない」にするだけで、呼び出し自体は終わるまで待つ。実の adapter の時間切れは取り込みの時【未確認】。
5. Linux の `SO_PEERCRED` だけを対象にした（ほかの OS は対象外）。

## 9. 判断を仰ぐ点

1. **置き場所と、作らなかった部分。** P3 の AF_UNIX の受け口と P1 の接続は作らず、判定と client だけにした。作るには、P1 は契約 `phase1-no-network-or-process` に S-5 と同じ形の例外を 1 行（オーナーの承認が要る）、P3 は G05 の試験に socket の例外を足すことになるため。broker（P2）の IPC と共通の部品にするかも、取り込みの時に決めたい。
2. **停止中に許す記録。** E 41 の「`ENVELOPE_CLOSE` など」を、`ENVELOPE_CLOSE`・`CHARGE`（起きた支出の記録）・`MONTH_STOP`（止める記録）の 3 つと読んだ。使用額を下げる `RELEASE`・`HOLD_SETTLE` と、`HOLD_NEXT_MONTH`・`ENVELOPE_OPEN`・`MONTH_RESUME` は停止中は拒む（再開の後に書く）。`RELEASE` を許すかの判断がほしい。
3. **回数の数え方と上限の値。** P1 の要求は、形や大きさで拒んだものも数え、回数の上限で拒んだものと P1 でない相手のものは数えない。8 章の 2 のとおり、60 回はすぐ使い切る見込み。案：(a) 読みと書きを別に数える、(b) P1 の側で読んだ記録を持ち、`head_seq + 1` からだけ読む、(c) 値を見直す。
4. **P3 は記録の署名を確かめない。** P3 は中継するだけで、署名は P1 が畳み込む時に確かめる。HMAC で代えている間は、P3 に鍵を持たせない方が安全と考えた。Ed25519 になったら、P3 が公開鍵で確かめることを足せる。
5. **監査。** 拒否の監査が書けない時は拒否のまま答える（拒否は安全な側）。監査の書き先と形式（今ある監査のログへの配線）は取り込みの時。
6. **メッセージの定めを 2 か所に書いた。** P1 と P3 が互いを import できないため。共通の小さな package にまとめるかは取り込みの時に決めたい。
7. **停止の状態の出所。** `is_stopped` を外から渡す形にした。G06 の送信の関門の停止の状態と、P1 の Kill Switch のどちらにつなぐかを決めたい。
8. **PROVISIONAL の値：** 64 KiB、1 MiB、256 件、1024 ページ、60 回／3600 秒、10 秒。

## 10. 取り込む時に要る変更

1. **P3 の AF_UNIX の受け口：** 専用の socket の道とその mode、受けた接続の `SO_PEERCRED` を読んで `PeerCred` にする、枠（4 バイトの長さの前置き、64 KiB ＋ 1 バイトまでしか読まない）、socket の読み書きの時間切れ（10 秒）、1 つの接続で 1 つの要求。G05 の試験（egress は socket を import しない）に、この module だけの例外を足す。
2. **P1 の接続（`AdminLink` の実装）：** P3 の uid を相手の資格情報で確かめてから送る。`phase1-no-network-or-process` の `ignore_imports` に 1 行（S-5 と同じ形。オーナーの承認）。
3. **裏の台帳の adapter：** 条件付きの追記ができる外部の保存先、台帳専用の認証情報（P3 だけが持つ）、G05 の `Purpose` に `ledger_admin` を足し、送信の関門がその宛先に送れないことを確かめる。接続と読みの時間切れ。復元の接続（E 29.3）は別の認証情報。
4. **P1 の Run の開始と照合への配線：** pipeline の `BUDGET_RESERVED` の前に `ALLOCATE` を確かめる（G01 8 章）、P1 の PDP による管理用の操作の認可、`LedgerAdminStore` を composition root で作る（Agent の側には渡さない）。
5. **停止の状態**を `is_stopped` につなぐ（9 章の 7）。
6. **import-linter：** `agent_core_egress` を `root_packages` に入れる時、試験の中の 2 つの契約（送信の経路と管理用の通信の分離）を `pyproject.toml` に移す。Run の開始の module が `admin_client` を import するようになったら、契約 `ledger-admin-off-the-agent-path` の元の module（Agent の loop など）がそれを間接に import しないことを確かめ直す。
7. **監査の書き先**を今ある監査のログにつなぐ。
8. **PROVISIONAL の値の確定**（9 章の 8）と、回数の数え方（9 章の 3）。
