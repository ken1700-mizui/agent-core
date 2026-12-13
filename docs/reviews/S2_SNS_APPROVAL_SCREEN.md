# S2：S1 の限りへの答えと、承認の Web の画面

状態：**DRAFT**。枝 `dev/pre-3a`、`34fa8fa` から。元は S2 の指示（オーナーの指示で始めた S1 の続き）。code の commit は `55a5d95`。

**受け取っていない元の文書**：`SNS_HARNESS_DESIGN v1` の本文は今も受け取っていない。読んだのは S1・S2 の指示の要点だけ。設計書との突き合わせはしていない。

## 1. 要約

- 変えたのは S1 で足した package `src/agent_core_harness/` と `tests/sns_support/`、それに S1・S2 の試験の file だけ。G の module（`agent_core`、`agent_core_egress` ほか）、守る部品、`c6_foundation`、`e6_c6.py`、`tests/conftest.py`、`tests/support` は変えていない。止めて相談する場面は出なかった。
- 1. 投稿の記録（1 日の数を含む）とアカウント帳を、harness 自身の folder に置いた（`store.py`）。形は G17 の P1 の folder と同じ：追記の file、行の連鎖、fsync、先頭の印。再起動しても数は消えず、上限を超えない。書けなかったら harness は止まる（G18 と同じ決まり）。
- 2. harness は `ExactApproval` を検証するだけにした。署名の鍵と働きは「オーナーの端末」（試験では `tests/sns_support/device.py` の `FakeOwnerDevice`）だけが持つ。harness の object から署名の口に届かないこと、harness が作った承認が検証で拒まれることを試験で固定した（R05、R06）。
- 3. 緊急停止を 2 段にした：アカウントごとの停止と、SNS 全体の停止。どちらもオーナーの署名つきの記録で、解くのも同じ。止めると、その範囲の SNS の Run を入口で終える。台帳の止め（`MONTH_STOP`）には触らない。
- 4. 承認の Web の画面（`web.py`）。loopback の住所だけに開き、スマホのブラウザに合わせた形で、一覧・本文・宛先・アカウント・AI ラベル・検査の結果・本文の SHA-256 を見せ、承認・直し・却下ができる。承認は端末（Fake）が署名し、harness が検証する。表示した本文の hash と承認の hash が違えば拒む。ログインは口だけ。
- 5. モデルの呼び出しも、実のモデルをつなぐ時に関門（秘密の検査・予算）を通す、と 7 章に書いた。
- 試験：S2 は 16 件（`tests/unit/test_s2_sns_harness.py`、赤を先に書いた）。S1 の 30 件は新しい形に合わせて直した（弱めていない、3.4）。変異 34 個のうち 33 個を両 UID で殺した。残る 1 個は等価（6 章）。

## 2. 部品

| 部品 | file | 役目 |
|---|---|---|
| `SnsFolder` | `store.py` | harness の folder。`book.jsonl`／`book.head`（アカウント帳）と `posts.jsonl`／`posts.head`（投稿の記録）、`folder.json`。0700 の自分の folder だけ、flock で 1 つの process だけ。 |
| `AccountBook` | `accounts.py` | 登録・上限・停止・再開を、オーナーの署名を確かめてから folder に書き、書けてから効かせる。開く時に記録を読み直す。 |
| `PostLog` / `Publisher` | `publisher.py` | 入口に頼む前に `STARTED` を書く。呼び出しが壊れたら `UNKNOWN`。どちらも数に入る。 |
| `SnsRuns` / `SnsStop` | `stop.py` | アカウントごとの投稿の Run と、モデルの Run。停止の記録を書いてから、その範囲の Run を `finish_run` で終える。 |
| `ApprovalDesk` | `approval.py` | 下書きを提案（`Proposal`）にし、端末の答えを検証する。署名の口は持たない。 |
| `ApprovalWeb` | `web.py` | 承認の画面。 |
| `FakeOwnerDevice` | `tests/sns_support/device.py` | 承認者の署名と `ExactApproval` の署名を持つ Fake の端末。署名の前に、見せられた本文と hash と宛先を自分で確かめる。 |

## 3. 自分で決めたこと

### 3.1 folder の形

- G17 の `p1_folder.py` を import しない（S1 の境界の試験が harness から `agent_core.adapters` を禁じている）。同じ形を `store.py` に書き写した。行の hash は `sha256(b"agent-core/v1/sns-folder/line\x00" + 行)`。
- 先頭の印は一時の名前（`O_EXCL`、0600）に書いて fsync、rename、folder を fsync。行の追記は file を fsync（新しい file なら folder も）。
- 開く時：前の行の hash が合わなければ `CHAIN_BROKEN`、最後の行と先頭の印が合わなければ `HEAD_MISMATCH`、印が無ければ `HEAD_MISSING`。書きかけで切れた最後の行は捨て、印が 1 つ遅れていれば印を直す。
- 書けなかった時：何も書けていなければ `WRITE_FAILED`、書いたかもしれなければ `OUTCOME_UNKNOWN`。どちらも folder を止め、以後の読み書きは `STORE_STOPPED`。

### 3.2 承認：検証だけ（HMAC の限りつき）

- 入口の `ExactApproval` の検査は HMAC（`check_approval(signed, key=SecretKey)`）。HMAC では、検証する者も鍵の bytes を持つ。uv.lock に公開鍵の暗号の library は無く、足すにはオーナーの承認が要る。
- そこで今は：harness には「検証だけの object」（`ApprovalVerifier`、承認者の `Verifier`）を渡し、署名の object（`OwnerApprovalChannel`、承認者の `HmacSha256Signer`）は `FakeOwnerDevice` だけが持つ。R05 は harness の object（desk・publisher・book・checker・予算つきモデル・集め係・計画係・書き係）から参照をたどり、署名の object に届かないことを確かめる。
- **限り**：検証の object の中には鍵の bytes がある。同じ process の悪意ある code が bytes を取り出せば署名できる。本当に分けるには、公開鍵の署名（パスキー）と、入口の検査（G の module）の変更が要る。どちらも鍵の決定の後。
- **前提**：R05 は `SendEntrance` と `SpendLedger` を境として、その先はたどらない（本番では P1 の部品で、別の process）。本番では harness を P1 とは別の process で動かす必要がある。
- 端末は、見せられた本文と本体の本文が同じか、hash が合うか、アカウントと action の hash（宛先と本文から自分で計算する）が合うかを確かめてから署名する（`DEVICE_TEXT_MISMATCH`、`DEVICE_ACCOUNT_MISMATCH`、`DEVICE_ACTION_MISMATCH`）。

### 3.3 停止

- 停止と再開は帳の記録（`STOP`／`RESUME`、範囲はアカウント id か `ALL`）。帳の連番と book id ごとオーナーが署名する。承認者の鍵・P1 の鍵では効かない（R09）。再起動しても残る（R10）。
- 止めると、その範囲の Run（`ALL` なら全アカウントの投稿の Run とモデルの Run）を入口で `finish_run` する。PEP の検査の途中で待っている投稿は `("PERMIT", "RUN_FINISHED")` で送られない（R11）。
- **再開しても終えた Run は戻らない**。再開の後に投稿するには、オーナーの支出の承認つきの新しい Run が要る（R07：再開の直後は `NO_RUN`）。
- SNS の外の Run は止めない。台帳の `spending_stopped` は None のまま（R08）。

### 3.4 そのほか

- 承認の id の乱数：S1 は 3 つ目の引数に数を入れていた。再起動すると数が戻り、id がぶつかった（赤の R01 で見つけた）。今は `secrets.randbits(RANDOM_BITS)`（80 bit）。
- `ALREADY_POSTED` は、同じ承認 id の最後の記録が数に入る時（`SENT`・`STARTED`・`UNKNOWN`）だけ。拒まれた試みは、もう一度試せる。
- S1 の試験の直し（弱めていない）：
  - 呼び出しの形を合わせた（`publish(post)`、`stop=w.stops`、desk の `issue` を `verify` に）。
  - 「緊急停止は台帳も止める」の試験は、S2 の決まりに従って「SNS の停止は台帳に触らない、入口は終えた Run を拒む」に変えた。入口の答えは `("BINDING", "BINDING_CONSUMED")` と正確に固定した。
  - 境界の試験：harness の中で `web.py` だけが `socket`・`socketserver`・`http.server`・`urllib.parse` を import できる。`http.client`・`urllib.request`・egress・adapters・sqlite3 は今までどおり禁じる。ほかの部品は `web.py` を import しない。

## 4. 画面

- 開けるのは `127.0.0.1` か `::1` だけ。ほかは socket を作る前に `NOT_LOOPBACK`。bind する時に名前を引かない（`getfqdn` を使わない）。
- `Host` は `住所:port` か `localhost:port` だけ（ほかは 421）。外のサイトの名前を自分に向けても届かない。
- form は画面が始まる時に作った token が要る。`Origin` が来たら画面自身のものだけ（ほかは 403）。form は 64 KiB まで、同じ欄が 2 つあれば 400。
- 応答には CSP（`default-src 'none'`）、`X-Frame-Options: DENY`、`nosniff`、`no-referrer`、`no-store` をつける。画面は script を動かさない。署名の材料（challenge）は JSON のデータとして載せるだけ。
- 承認の form は、表示した本文の SHA-256 を一緒に送る。desk はそれが提案の hash と違えば `TEXT_CHANGED` で拒む（R14）。
- **ログインは口だけ**（`AccessCheck`、今は誰でも通す）。loopback に届く者は誰でも画面を使える。実のパスキーでは、ブラウザに出すページの JS を信じることになる。そのため、端末自身が本文を見せて確かめる形が要る。鍵の決定の後に決める。

### 4.1 試験の網の守りとの関係

- `tests/conftest.py` は、AF_UNIX 以外の socket を作ること、接続、bind、名前引きを拒む。conftest は変えていない。
- R13〜R15 は、画面の request handler を AF_UNIX の socket pair の上で動かす（`ApprovalWeb.serve_connection`、`tests/sns_support/web_client.py`）。
- R12 だけは本物の loopback の socket を使う。そのため、この試験の中だけで守りを狭く緩める fixture（`own_addresses`）を使う。許すのは、この機械の住所（`/proc/net/fib_trie` の LOCAL と `::1`）への bind と接続だけ。ほかの住所・`sendto`・名前引きは拒んだまま。
- R12 の中身：画面は `127.0.0.1` に開き、違う `Host` には 421 を返す。機械の外向きの住所（この環境では 1 つ）の同じ port には接続できない（`ConnectionRefusedError`）。外向きの住所が 1 つも無い機械では、R12 は成功にせず失敗する。

## 5. 試験（`tests/unit/test_s2_sns_harness.py`、16 件）

| 試験 | 確かめること |
|---|---|
| R01 | 再起動しても 1 日の数が残り、上限を超えない |
| R02 | 入口に頼んでいる間に落ちた投稿（`STARTED`）も、再起動の後に数に入る |
| R03 | 書けなかったら harness が止まる（`STORE_*`） |
| R04 | 前の行を変えると `CHAIN_BROKEN`、最後の行を変えると `HEAD_MISMATCH`、印が無いと `HEAD_MISSING` |
| R05 | harness の object から署名の口に届かない |
| R06 | harness が作った承認は desk でも入口でも拒まれる。送った承認を別の本文に使うと `ALREADY_POSTED`、数は 1 のまま |
| R16 | desk は自分が提案した承認だけを受ける（`APPROVAL_MISMATCH`、`APPROVAL_ACTION`） |
| R07 | アカウントの停止は他のアカウントを止めない。待っている承認も拒む。再開の後は新しい Run が要る |
| R08 | SNS 全体の停止は SNS の Run を終え、台帳と SNS の外の Run には触らない |
| R09 | 停止・再開はオーナーの署名だけ |
| R10 | 停止は再起動しても残る |
| R11 | PEP で待っている投稿は、アカウントの停止の後に送られない |
| R12 | 画面は loopback だけに開く（4.1） |
| R13 | 画面で承認すると端末が署名し、desk が検証し、送れる。本文の全文・AI ラベル・hash・viewport を見せる |
| R14 | 画面が見せた後に本文が変わると `TEXT_CHANGED`。端末も本文の違う challenge を拒む |
| R15 | 画面で直す・却下する。token が無いと 403 |

## 6. 検証の結果

- **赤**：試験を先に書き、`34fa8fa` の写し（`/tmp/s2/red`）で両 UID とも走らせた。結果は 15 件とも失敗（SigIgn `0000000001001000`）。
  - R05 は振る舞いで落ちた：S1 の desk から `HmacSha256Signer` と `OwnerApprovalChannel` に届いた。
  - ほかは部品が無いことで落ちた：`world()` に `folder` が無い（6 件）、`store` が無い（2 件）、`web` が無い（4 件）、`DeviceApproval` と `stop_document` が無い。
- **赤の後に試験を直した所**（正直に書く）：
  - R04 は最初「最後の行を変えたら `CHAIN_BROKEN`」と書いていた。これは設計どおり `HEAD_MISMATCH` になる。そこで、前の行を変える場合（`CHAIN_BROKEN`）と最後の行を変える場合（`HEAD_MISMATCH`）の 2 つに分けた。
  - R12〜R15 は網の守りで落ちたので、4.1 の形に変えた。
  - R16 と、R06・R07・R08・R13 への assert は、変異の後に足した。
- **変異**（変えた所だけ、両 UID、`/tmp/s2/tools/muts_s2.py`）：34 個。1 回目は 27 個を殺した。生き残った 7 個のうち 6 個は試験を足して殺した：M11（重複の検査）、M22（`ALL` がアカウントを覆う）、M25（提案した承認だけ）、M26（action の hash）、M28（desk の停止の検査）、M33（画面が全文を見せる）。
  - M05（`keep` の止まった journal の検査）は等価。folder の `append` が自分で `STOPPED` を上げて同じ `STORE_STOPPED` になり、`MemoryJournal` は止まらない。
  - 結果は 33 殺／1 等価。
- **静的検査**：ruff、ruff format、mypy（502 files）、import-linter（14 kept）、すべて通った。守る定義の AST は `34fa8fa` と同じ（11 件、DIFF 0）。
- **秘密の検査**：commit の前（`--mode index`）も後（`--mode commit`）も rc 0。
- **全体の回帰**：6.1。

### 6.1 全体の回帰

`55a5d95` の既定の選びを、走る UID が持つ git clone の中で 1 回ずつ、SIGINT／SIGHUP を既定に戻す wrapper 経由で走らせた。

| UID | 結果 | SigIgn |
|---|---|---|
| 1000 | 8683 passed、141 deselected、失敗 0、rc 0（608 秒） | `0000000001001000` |
| 0 | 8683 passed、141 deselected、失敗 0、rc 0（618 秒） | `0000000001001000` |

S1 の 8667 件に S2 の 16 件を足した数。`/tmp` は 1777 のまま。この文書を足す commit は文書だけを変える（文書を読む試験を別に走らせた）。

## 7. 限り（今の骨組みでしていないこと）

1. **承認の分離は HMAC の限りつき**（3.2）。本当に分けるのは、パスキーの署名と入口の変更の後。
2. **harness は P1 と別の process で動かす前提**（3.2）。今の試験は同じ process の中で、R05 は入口と台帳を境として扱う。
3. **モデルの呼び出し**：今は Fake のモデルで、予算の台帳に hold と charge を書くだけ（S1 と同じ）。実のモデルをつなぐ時は、モデルの呼び出しも関門を通す必要がある。秘密の検査（送る prompt に秘密が無いか）、予算（呼ぶ前の hold と上限）、外への通信は送信と同じ入口・PEP、の 3 つ。今は PEP を通らない。
4. **画面のログインは口だけ**（4 章）。loopback に届く同じ機械の者は誰でも使える。
5. **停止で終えた Run は再開で戻らない**（3.3）。再開の後は新しい Run とオーナーの支出の承認が要る。
6. 測り係の数字は Fake の口のまま（S1 の限り 4 と同じ）。
7. 検査は文字の照合だけ（S1 の限り 7 と同じ）。
8. S1 の限り 1（記録がメモリだけ）、5（停止が台帳も止める）、6（承認の口が署名を持つ）には、この S2 で答えた。

## 8. 未確認の項目

- `SNS_HARNESS_DESIGN v1` の本文（受け取っていない）。
- パスキー（WebAuthn）での署名の形と、入口の検査をどう変えるか（鍵の決定の後）。
- Threads・Instagram・note の実の API・字数・投稿数の上限（S1 と同じ）。
