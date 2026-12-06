# D57：E-6 の計画の最後の限定の訂正（D56-01〜05）と、DL-1 の時間の契約

> 文書の状態：**DRAFT**（Codex の限定の再審査を待つ）　作成：2026-11-30　根拠：D57（オーナーの指示、文書だけ）
>
> この文書の位置づけ：
> - D56 の独立の審査が D55 の計画に求めた必須の訂正 D56-01〜05 と、オーナーが選んだ DL-1 の案 A を、計画に反映する限定の訂正です。
> - **D53 と D55 は、審査の対象だった過去の計画として、そのまま残します。** この文書が上書きする D55 の記述は 11 章に一覧にしました。上書きしない部分は D55 のままです。
> - **D56 の指摘が解消したとは、この文書では判定しません。** 判定は Codex とオーナーが行います。
>
> 変わらないこと：
> - E-5 の正式な受入は変わりません。
> - SG-1 は受け入れていません。Phase 2 は 15 の WP のうち 9 が完了です。
> - 製品と試験の実装、VM の用意、実行、費用、新しい証拠の upload は、承認されていません。

## 1. 資料と開始の状態

| 項目 | 内容 |
|---|---|
| D56 の審査の本文 | オーナーが 2026-11-30 の指示文の中に直接載せた全文を、主の資料にした。独立に認証した原本のファイルを受け取ったわけではない |
| 審査の行の参照 | D56 の参照（審査者の作業用のディレクトリの行番号）は、`b7e81a4` の該当のファイルで解決した。例：<br>- `supervisor.py:599`：登録の期限の計算<br>- `:673`：`release`<br>- `:865`〜`:880`：`_enforce` の ABSENT の分岐<br>- `cgroups.py:427`：`kill_checked`<br>- `__main__.py:129`：執行の繰り返し |
| 開始の状態 | `impl/phase-2-evaluation` は手元とリモートとも `b7e81a45abccb6a90b440c4be389b4719f8c1ed5`。作業ツリーはきれい |
| 今回したこと | 文書・実装・試験のコードを、読むだけで照合した。pytest の収集と実行はしていない |

## 2. 状態と、D57 のオーナーの判断

| 事項 | 状態 |
|---|---|
| D54-R07（承認の境界） | **RESOLVED**（D56） |
| D54-R01〜R06 | **一部の解消**。残る訂正（この文書）が独立に受け入れられるまで |
| D55 の資料の取得と照合 | 記録のまま。繰り返さない |
| D30 の再構成の資料 | 逐語の原文ではない |
| 過去の失敗・error | 変えない |

**D57 のオーナーの判断：**
- D56 の結論と、必須の指摘 D56-01〜05 を受け入れる。
- **DL-1 は案 A：**
  - 元の厳しい終了の期限を保つ。
  - 今の実装に合わせて安全の期限を延ばさない。
  - 明示した、試験のできる、環境の条件つきの時間の契約を作る。
  - 汎用の Linux で無条件の hard real-time の保証を主張しない。
  - 受入の試験のために、通常の作業を「期限＋猶予」より前に止めない。
- **SC-1・SC-2：延期**（採用しない）。
- **RestartSec：** 1 を E-6 の主の設定、3 を過去の E-5 の互換の設定として別に扱う。
- **移行：** 時間の意味を変える前に、古い実行が安全に終わるのを待つ（drain）方を選ぶ。過去の期限を黙って書き換えない。
- **試験の証拠：** 認証された過去の試験の証拠を、十分な所では再利用する。残る必要な回帰だけを、別の承認の後に実行する。

## 3. D56-01：閉鎖と確認の条件（C1・C3・FC-06・FC-09）

### 3.1 `_may_have_run` の分岐（実装のまま）

| 配置 | `_may_have_run` が真の状態 | 偽の状態 |
|---|---|---|
| A1（`a1-parent`） | CONFIRMED、ATTACHED、KILL_REQUESTED、KILL_UNCONFIRMED | REGISTERED、KILLED、EXPIRED_UNSEEN、RELEASED |
| systemd | ATTACHED、KILL_REQUESTED、KILL_UNCONFIRMED | REGISTERED、CONFIRMED、KILLED、EXPIRED_UNSEEN、RELEASED |

`_ended()` は、ABSENT で、しかも `_may_have_run` が真の時だけ求められます（`_enforce`、`release`、開始の時の検査）。

### 3.2 C1（`_enforce` での EXPIRED_UNSEEN）：訂正

前提：
- 観測は FOREIGN・REPLACED ではない（それらは先に KILL_UNCONFIRMED の分岐へ行く）。
- 状態が REGISTERED・CONFIRMED・ATTACHED である。
- 次のどちらかが成り立つ：
  - 期限を過ぎた（boot の違いを含む）
  - ATTACHED 以外で開始の窓を過ぎた

| 分岐 | 観測 | 推論 | `closure_basis`（訂正の案） |
|---|---|---|---|
| C1-a | EMPTY | 要らない | `observed_empty` |
| C1-b | ABSENT、`_may_have_run` が偽（A1 の REGISTERED、systemd の REGISTERED・CONFIRMED） | **要らない**（開始の前の正当な不在） | `absent_no_inference_required`（理由として状態を記録） |
| C1-c | ABSENT、`_may_have_run` が真、`_ended(absent=True)` が True | 要る | `absent_ended`（4.1 の分岐：`new_boot`・`unit_stop`・`namespace_init`） |

**注：**
- C1-c で期限の前の ATTACHED は、何も記録されず ATTACHED のままです（実装のまま）。
- `_ended` が True でなければ C1 にならず、KILL_UNCONFIRMED の側（または確認の時間の内の待ち）へ行きます。

### 3.3 C3（`release` での RELEASED）：訂正。FC-06 の正確な条件

`release` は健康の状態によらず受け付けます（報告であり、`_require_ok` を通らない）。

| 順 | 条件 | 結果 |
|---|---|---|
| 0 | 状態がすでに RELEASED | 状態は変えない（A1 では親の削除だけを試みる） |
| 1 | 状態が KILL_REQUESTED・KILL_UNCONFIRMED | 拒否（STILL_RUNNING、停止を確かめていない） |
| 2 | 観測（`_look`。読み取りの失敗の数には入れず、`_seen_here` も付けない）が POPULATED・UNREADABLE・FOREIGN・REPLACED | 拒否（STILL_RUNNING） |
| 3 | ABSENT、`_may_have_run` が真、`_ended(今の boot, absent=True)` が True でない | 拒否（終了が示されていない） |
| 4 | それ以外 | RELEASED |

RELEASED になる場合の `closure_basis`：

| 分岐 | 観測 | 値 |
|---|---|---|
| C3-a | EMPTY | `released_observed_empty` |
| C3-b | ABSENT、`_may_have_run` が偽（例：A1 の REGISTERED・KILLED・EXPIRED_UNSEEN） | `released_absent_no_inference_required`（状態を記録） |
| C3-c | ABSENT、`_may_have_run` が真、`_ended` が True | `released_absent_ended`（4.1 の分岐） |

**正当な閉鎖と、作業の終了の証拠の区別：**
- C1・C3（EXPIRED_UNSEEN・RELEASED）は**正当な閉鎖**です。
- 停止の確認（KILLED の `confirmation_basis`）でも、J1 の終了の時刻の証拠でもありません。
- E-6 の証拠の検査は、閉鎖を作業の終了の成功に数えません。

### 3.4 FC-09 の訂正

D55 の「ABSENT では名前空間の init の推論だけが、記録していない子を覆う」は誤りでした。正しくは次のとおりです。
- ABSENT では、**新しい boot（4.1 の 1）**、**unit の停止（4.1 の 3）**、**名前空間の init（4.1 の 4）**のどれかが成り立つ時だけ、記録していない子を含めて終わったとみなせます。
- init のない記録の一覧だけでは、覆いません。
- EMPTY の観測（populated は部分木の全体）は、推論なしで子を含めて空と示します。

一律の生存の veto は加えません（D55 の 4.5 のまま）。

## 4. D56-02：条件つきの項目と保存

### 4.1 「観測していない」「当てはまらない」の表し方

| 表し方 | 理由の値 | 使う場面 |
|---|---|---|
| `{"not_observed": 理由}` | `time_only_decision` | C2（`confirm_start` は時刻だけで EXPIRED_UNSEEN にし、cgroup を読まない） |
| | `observation_error` | observe の失敗（CgroupError・OSError） |
| | `not_performed` | その判断の箇所が観測をしない |
| `{"not_applicable": 理由}` | `absent_has_no_inode` | ABSENT の観測の `ino`・`owned` |
| | `layout_has_no_owner_check` | systemd の配置の `owned` |
| | `new_boot_precedes_process_check` | 新しい boot の判断（記録したプロセスを読まずに成り立つ）の `supporting` |
| | `no_recorded_processes` | 記録したプロセスがない |
| | `no_stop_request` | 停止の要求のない KILLED（4.2） |
| | `not_own_cgroup` | FOREIGN・REPLACED の予約を外す時の削除 |
| | `before_reservation_persisted` | `reserve` の中の、予約の記録の前の失敗（4.3 の R-a） |

### 4.2 停止の要求の連番は条件つき

- **要求の連番（`request_seq`）：** 対象（または予約）に、最後に停止の状態でなかった時より後の KILL_REQUESTED の記録がある時だけ必須です。
- **要求のない KILLED：** 次の場合は `{"not_applicable": "no_stop_request"}` とし、代わりに KILL_UNCONFIRMED にした記録の連番（`prior_state_seq`）を必須にします。
  - K5：FOREIGN・REPLACED から直接 KILL_UNCONFIRMED になり、後で KILLED。
  - K2：CONFIRMED・ATTACHED の消失から直接 KILL_UNCONFIRMED（`start-unknown`・`lost`・`alive-elsewhere`）になり、後で KILLED。
- **新しい boot の判断：** 記録の boot ID と今の boot ID を必須にします。`supporting` は `new_boot_precedes_process_check` で、プロセスの読み取りの結果を求めません。

### 4.3 削除の観測の保存先（状態の移りを作らない）

| ID | 場面（実装） | 既存の記録の事象 | 保存先の案 |
|---|---|---|---|
| R-a | `reserve` の中、新しい親を識別できず削除 | なし（予約は拒否され、記録の前） | 診断の記録（4.4）だけ。`before_reservation_persisted` |
| R-b | `release` の後の親の削除 | RELEASED の記録は**削除の前に書かれる** | 診断の記録。順序を変えない（削除を記録の前に動かすと、crash の時の判断が変わるため） |
| R-c | 毎 tick の、RELEASED・KILLED の親の削除 | なし | 診断の記録 |
| R-d | `cleanup_pending` の再試行 | なし（`_cleanup` はメモリだけ） | 診断の記録。再試行ごとではなく、最初の結果、理由の変化、最後の成功だけを残す（量を限る） |
| R-e | 開始の窓の後の予約の親の削除が成功し ABSENT | **`unreserve` の記録がある** | その `unreserve` の事象に入れ子の `removal` を加える（既存の事象に項目を足すだけ） |
| R-e' | 同上で削除が失敗 | なし（`unreserve` しない） | 診断の記録 |
| R-f | FOREIGN・REPLACED の予約を、触れずに外す | `unreserve` がある | `unreserve` に `removal: {"not_applicable": "not_own_cgroup"}` |

**観察（変更は提案しない）：** R-a の削除に失敗すると、その親は記録にない `_cleanup` に残ります。再起動の後は追跡されません（コンテナは置かれていない空の親）。審査の論点として挙げるだけです。

### 4.4 別の認証された診断の記録（候補。別の承認が要る）

主の記録に新しい事象の種類を足すと、古い版で再生できず FAIL_SAFE になります。そのため、状態を持たない観測（R-a〜R-d、R-e'）は、別の診断の記録に置く案です。

| 要件 | 内容 |
|---|---|
| 形 | `<record>.diag`。主の記録と同じディレクトリ・所有者・権限の規則。genesis に主の記録の `record_id` を結び付ける |
| 認証 | 同じ鍵で、**別の領域の文字列**の HMAC（例：`agent-core/deadline-supervisor-diagnostic/v1`）。前の行のハッシュの鎖と head |
| 主の記録との関係 | 主の記録（領域 v2、事象の全体の MAC、`sort_keys` の JSON）は変えない。主の記録への項目の追加は、既存の事象の中の入れ子だけ |
| 再生 | 実行の時の状態に**再生しない** |
| 失敗の扱い | 診断の記録の書き込み・fsync の失敗や破損は、実行の時の安全の判断（FAIL_SAFE・`broken`）に影響しない。E-6 の証拠としてだけ「不完全」と記録する |
| crash の一貫性 | 診断の行は、操作の後に書く。行の欠落は「観測の記録がない」であり、他の主体の証明にしない |
| 互換 | 古い版はこのファイルを開かない（要確認：ディレクトリの中の別のファイルを拒否しないこと） |
| 耐久 | E-6 の部品が証拠として読む前に fsync されていること |

**D57 では、新しい形を実装しません。** 主の記録の MAC v2 は、既存の直列化と事象の全体の認証を保つ限り変えません。

## 5. D56-03：削除と終了の帰属

### 5.1 識別の結び付き

| 関係 | 規則 |
|---|---|
| TID と TGID | trace の `common_pid` は、操作をした**スレッド**の TID。DS は複数のスレッドで動く（執行のスレッドと、要求ごとのスレッド）。帰属には TID → TGID の対応が要る。案：tracefs の `options/record-tgid`（対応する版で）。使えない、または対応が記録にない時は `actor_unknown` |
| スレッドとプロセスの識別 | 帰属の単位はプロセス（TGID ＋ 開始の時刻）。スレッドの TID は、その TGID の一員であったことが示せる時だけ使う |
| 開始の時刻と寿命 | 試験の部品は、観測の窓の**始め**に、主体になりうるプロセス（DS の MainPID、故障を注入する部品のプロセス）の TGID と開始の時刻を記録する。窓の**終わり**にも同じ TGID が同じ開始の時刻で生きていることを確かめる |
| PID の再利用 | 窓の中でその TGID のプロセスが終わった、または開始の時刻が変わった → その TGID の番号への帰属は `actor_unknown` |
| cgroup の識別 | 事象の cgroup の id を、記録の `cg_ino` と照合する。id と inode の対応は対象のカーネルで確かめる（事前の確認 PF-01。確立した結果ではない）。一致しない、または不明 → 帰属しない |
| 観測の窓 | trace を有効にしてから無効にするまで。窓の外の事象は帰属しない。窓の中の完全性（CPU ごとの統計、取りこぼし 0）が示せない → `actor_unknown` |

帰属が確立できなければ、すべて `actor_unknown` のままです。

### 5.2 既存の観測との関係

- 追加の `cgroup:cgroup_rmdir`・`cgroup:cgroup_attach_task`・`sched:sched_process_exit` は、**削除・移動・終了のための追加の観測**です。
- Supervisor の異常終了の試験 A・B に要る**既存の `signal:signal_generate` の観測**（`tests/support/e5_signal_trace.py`、D36・D37・D39-R01）を置き換えません。両方を保ちます。
- 範囲を限った収集、完全性の検査、機密（生の trace は公開しない）、後始末（`finally` で instance を消す。失敗は証拠の不合格）は、D55 の 6.2 のままです。
- 対象のカーネルとの互換は、事前の確認の要件（PF-01）であり、確立した結果ではありません。

## 6. D56-04：DL-1 の時間の契約（案 A）

### 6.1 今の経路（`b7e81a4`）と、成り立たない保証

1. 登録の時に BOOTTIME を取り、`deadline_boot_ms ＝ T_reg ＋ D ＋ G ＋ M` を記録する（M ＝ 1 000 ms）。
2. 執行のスレッドは `tick()` の後に `tick_s`（1 秒）眠る。周期は「処理の時間 ＋ 1 秒」。
3. `tick()` の冒頭の `now` を、各対象の `kill_at_ms`・`closed_at_ms` にも使う。実際の書き込みや確認の時刻ではない。
4. 対象ごとに、観測、`members` の読み取り、`cgroup.kill` の書き込み、記録の fsync を、順に一つのロックの中で行う。

したがって、今の実装は、**期限を強制する経路について、元の期限の上限の保証が成り立ちません**。

D55 の 8.3 の「J1 は実際には満たせません」は、**自然な終了などを含む全ての実行が満たせないという意味ではありません**。このように訂正します（D56）。

### 6.2 契約（案 A）

| 記号 | 定義 |
|---|---|
| T_reg | 登録の時刻（BOOTTIME） |
| D | 元の実行の期限（P2 から） |
| G | 承認された猶予（P2 から） |
| **B** | **T_reg ＋ D ＋ G**（強制の停止を始めてよい最初の時刻） |
| **H** | **B ＋ 1 000 ms**（元の、作業の最後の終了の上限） |

**規則：**
1. **H を保ちます。** H を延ばしません。
2. 通常の期限の強制の経路では、**B より前に強制の停止を始めません**。
3. B の後の強制の開始を、正の余裕（M）で遅らせません。
4. **独立の理由のある即時の安全の停止は、そのまま保ちます：**
   - boot の違い（期限を過ぎた扱い）
   - 開始の窓・期限の後に現れたプロセス
   - 停止の後・release の後に現れたプロセス
   - 予約の親の中のプロセス
   - 確認できない開始の状態
   - FAIL_SAFE
   - 再起動の後の、期限を過ぎた対象の回復
5. **J1 の合否（6.5）：**
   - 合格：B の後に強制し、同じ対象（同じ識別）の空を示す観測の時刻の上限が H 以内。
   - 不合格：上限を超えた。
   - 未確認：測定の欠落、対象の不一致、時計の誤差で境界を決められない。
6. 停止を確認できない時の扱いは変えません：
   - 新しい受付の拒否
   - 停止の試みの継続
   - OUTCOME_UNKNOWN
   - 費用の保留
7. 環境の前提（6.3）を満たせない環境では、**期限を保証したとして受け入れません**。
8. 汎用の Linux で、無条件の hard real-time の保証とは呼びません。有限の回数の測定は、あらゆる状態での上限を証明しません。この限界をオーナーが環境の条件つきの受入の契約として判断します。

### 6.3 時間の予算

| 記号 | 内容 | 区間（重ならない） |
|---|---|---|
| Q | 監視の待ち（B から、その対象の処理を始めるまで） | [B, t_wake] |
| J | スケジューラ・ロックの待ち・処理・必要な記録の永続化（kill の前に要るもの） | [t_wake, t_kill_written] |
| L | 作業の実際の終了の遅れ（カーネルの終了の処理を含む） | [t_kill_written, T_term] |
| E | 時計と測定の不確かさ（BOOTTIME の ms への切り捨て、別の時計への換算の誤差、観測の間隔） | 区間ではなく、境界に足す |

- **環境の条件つきの契約：Q ＋ J ＋ L ＋ E ≤ 1 000 ms。** その環境と負荷の範囲を、実行の前に固定します。
- **考慮する要因：**
  - 監視の段階（眠りの位相）
  - 登録された複数の作業
  - ロックの競合（要求のスレッドの durable な fsync）
  - スケジューラの揺れ（GC・GIL を含む）
  - 記録の永続化
  - カーネルの終了の遅れ（D 状態など）
  - 時計の分解能と換算の誤差
- **数値の上限は測っていません。** この文書では、Q・J・L・E のどれにも値を入れません。**設計の目標（合計 ≤ 1 000 ms）と、検証された環境の上限（未測定）は別のもの**です。

### 6.4 測定と適格の確認の方法（案）

1. **時刻の点**（BOOTTIME の ns。製品の観測の記録と試験の側の trace）：
   - B（計算）
   - t_wake（執行のスレッドが目覚めた）
   - t_lock（ロックを取った）
   - t_kill_start と t_kill_written（`cgroup.kill` の書き込みの前と後）
   - T_term（下）
   - t_empty_obs（空を示した観測）
   - t_conf（確認の記録）
2. **T_term：** 対象の**全体**の終了で決めます。
   - 方法は次の 2 つです：
     - 試験の側の trace の `sched_process_exit`。窓の中で完全であることを示し、その cgroup のすべてのメンバーについて最後の事象をとる。
     - 同じ識別の cgroup の populated が 0 になったことの観測（その時刻を上限とする）。
   - init の終了や、Docker の `FinishedAt` だけを、すべての子の終了の証明にしません。
3. **負荷の範囲（実行の前に固定。値はオーナーが決める）：**
   - 同時に登録された作業の最大数
   - fork を繰り返す固定の診断の有無
   - 記録のディスクの負荷
   - B と tick の位相の分布（ランダム化）
   - 試行の回数
4. **合否：**
   - すべての試行で、測った Q ＋ J ＋ L と、E の上限の和が 1 000 ms 以下であること。
   - 試行ごとに、Q・J・L・E を分けて報告します。
   - 1 回でも超えた、または欠落した場合は、適格としません。
   - 固定した範囲の外の負荷については、何も主張しません。
5. **満たせなかった場合：** H を緩めず、要件を満たしたとも言いません。その環境と負荷を、明確な阻害の事項として報告します。

### 6.5 J1・J2・J3（独立の 3 つの判定）

| 判定 | 基準 | 注 |
|---|---|---|
| J1：元の作業の終了の期限 | B の後の強制、T_term（または空の観測の上限の時刻）≤ H | P1・P2 を失った時の保証。**DS 自身の異常終了からの回復（DS の受入の条件 2）とは別の要件**で、混ぜない |
| J2：停止の確認の遅れ | t_conf − t_kill_written ≤ `confirm_ms`（2 000 ms） | **遅れの違反と、最後の状態を分ける。** 確認の時間を過ぎた後の観測で EMPTY なら、実装は直接 KILLED にする（正当）。この場合も J2 は不合格。違反を示すために KILL_UNCONFIRMED の記録を求めない（作らない） |
| J3：過去の E-5 との互換 | 過去の E-5 の成果物（古い実装）にだけ、当時の式（T_due ＝ T_reg ＋ D ＋ G ＋ M、要求が T_due から 3 tick 以内、確認が 2 000 ms 以内）を当てる | **訂正の後の実装には、古い正の余裕の式を当てない。** 新しい実装は J1・J2 で判定する |

### 6.6 最小の実装の案（承認の後に検討。今は実装しない）

| ID | 内容 | 区分 |
|---|---|---|
| IM-1 | 新しい登録の強制の開始の基準を B にする（正の M で遅らせない）。新しい登録には、時間の意味の版（`timing: 2`。名前は `_ms` で終わらせない）と B を記録する | 製品（時間の意味の変更。DL-1 案 A で選択済み。実装は別の承認） |
| IM-2 | 「処理の後に 1 秒眠る」を見直す。次の目覚めを、次の周期と、最も早い B の早い方にする。登録の時に執行のスレッドを起こす | 製品 |
| IM-3 | 期限を意識した処理の順序：B に達した対象の、識別に結び付いた kill を先に行い、他の対象の観測・記録の fsync は後にする。ロックを保つ時間の予算を設ける | 製品 |
| IM-4 | 実際の操作の時刻（kill の書き込みの前後、確認の観測の前後）を、観測の記録（入れ子）に記録する。tick の冒頭の時刻と区別する。既存の `kill_at_ms`（確認の窓の計算に使う）は変えない | 観測（L2） |
| IM-5 | 作業の全体の終了の証拠（6.4 の 2） | 試験の側と観測 |
| IM-6 | 再起動の後も、記録した期限を延ばさない（今の規則を保つ。版ごとの期限の解釈を明記する） | 製品 |
| IM-7 | 古い記録の扱い（6.7）：版のない登録は、今の `deadline_boot_ms` の意味のまま。M を引かない | 製品 |

**margin を取り除くだけでは DL-1 は解消しません**（Q・J・L・E が残るため）。新しい監督の構造は導入しません。今の構造（一つの執行のスレッドと一つのロック）で予算が満たせないと示された場合に限り、別の判断とします。

### 6.7 古い記録からの移行

**方針（オーナーの選択）：** 時間の意味を切り替える前に、古い実行を安全に終わらせます（drain）。

**古い実行が残っていないことの確認**（切り替えの前。読むだけの確認の道具で、記録と cgroup を照合する）：
1. P2 が新しい作業を出さない状態にする（運用の手順）。
2. 記録のすべての古い形の登録が、次のどれかであること：
   - RELEASED
   - KILLED
   - EXPIRED_UNSEEN（期限を過ぎ、プロセスを見ていない）
3. 以下がないこと：
   - REGISTERED・CONFIRMED・ATTACHED・KILL_REQUESTED・KILL_UNCONFIRMED の古い登録
   - 予約
   - `cleanup_pending`
4. 健康の状態が OK で、すべての読み取りが成功した周期が完了していること。

古い形の EXPIRED_UNSEEN・RELEASED・KILLED は、切り替えの後も監視を続けます。現れたプロセスは即時に止めます（期限の後なので、余裕の値に依存しない）。

**移行の規則が要る場合**（drain ができない場合）は、別に承認できる契約として固定します：
- 古い登録は古い式のまま
- 新しい登録だけ新しい式
- 混在の試験と、古い版への戻し（FAIL_SAFE になる条件）の明記

過去の `deadline_boot_ms` から、今の M を一律に引くことはしません（D・G・M が別々に記録されていないため）。

### 6.8 残る実現の制限（阻害になりうる事項）

1. Q・J・L・E の実測値がありません。予算の成立は未確認です。
2. 汎用の Linux とインタプリタ（GC、GIL）では、上限を証明できません。環境の条件つきの受入になります。
3. 記録の fsync の遅れは、VM のディスクに依存します。IM-3 で kill の前から外す案ですが、要求のスレッドのロックの保持（durable な書き込み）が J に入ります。
4. `cgroup.kill` の後の終了の遅れ（L）は、カーネルの状態に依存します。
5. P1・P2 を失った時の保証（J1）と、DS 自身の異常終了の回復（DS-2）は別の要件です。`WatchdogSec=5` と `RestartSec=1` は、期限の直前の DS の停止に対して 1 秒の内の終了を保証しません。

## 7. D56-05：要件と試験の対応の訂正

D55 の 9 章のうち、次の行を置き換えます。試験の識別は `b7e81a4` で関数と parameter を確かめました。

### 7.1 S-2n の分離（パスの文字列・容量・digest と、実のファイルの種類）

| 条件 | 試験（実際に確かめること） | 区分 |
|---|---|---|
| 出力のパスの文字列 | `test_sr04_sandbox_io.py::test_unsafe_paths_are_refused`（7 つの文字列：`../x`、`/abs`、`a/./b`、`a//b`、`a\b`、空、`a/../b`。型の検査だけ） | 既存（文字列だけ） |
| 出力の数と大きさ | `::test_output_limits` | 既存（容量だけ） |
| 出力の digest | `::test_content_must_match_its_digest` | 既存 |
| 出力の宣言の形 | `test_sr04_docker_io.py::test_the_output_channel_takes_only_declared_well_formed_files`（形の崩れ、重複、`../`、大きさ） | 既存。出力はログの宣言で、ファイルを写し出さないので、リンク・特殊ファイルは**対象外** |
| 置いた入力の束のファイルが symlink | `test_sr04_sandbox_io.py::test_p2_checks_the_staged_bundle`（symlink → UNREADABLE） | 既存（束のファイルだけ） |
| Sandbox への入力の写しの symlink・FIFO・大きさ | `test_wp2_03_docker.py::test_unsafe_input_is_refused[symlink]`、`[fifo]`、`[large]` | 既存（`sandbox` の印。通常の実行から除外） |
| 入力の源（WP-08 の読み取り）の symlink・hard link・FIFO・socket・char device | `test_wp08_read.py::test_only_a_regular_file_with_one_link_is_read[symlink・hardlink・fifo・socket・char-device]`（char-device は特権の印）、`::test_a_link_at_any_level_refuses_the_read` | 既存 |
| 反映（WP-08 の書き込み）の link と特殊な対象 | `test_wp08_write.py::test_create_refuses_a_link_at_the_target_name`、`::test_replace_refuses_special_targets[symlink・hardlink・fifo・char-device]`、`::test_a_link_in_the_parent_chain_refuses_the_write`、`::test_a_target_appearing_before_the_link_is_not_overwritten` | 既存 |
| inbox のリンク | `test_d30_04_inbox_permissions.py::test_an_inbox_behind_a_link_is_refused`、`::test_anything_already_at_the_bundle_name_is_never_written_through` | 既存 |
| 入力の写しの hard link・socket・device | 見つからない | **欠落（提案）** |

### 7.2 I-5 の設定ごとの分離

製品の照合（`docker_backend.py` の inspect との比較）は、次を確かめます：
- 設定の値の一致（`NetworkMode`、`ReadonlyRootfs`、`CapDrop`、`Privileged`、`PidsLimit`、`Memory`、`SecurityOpt`、`CgroupnsMode` private、`IpcMode` private など）
- `PidMode`・`UTSMode`・`UsernsMode` が空
- `CapAdd`・`Devices`・`PortBindings` がない
- `Mounts` が読みだけの bind
- イメージ・利用者・環境の変数

| 設定 | 既存の試験（`test_wp2_03_docker.py::test_a_container_that_differs_from_the_profile_never_starts` の parameter） | 区分 |
|---|---|---|
| NetworkMode | `bridge` | 既存 |
| ReadonlyRootfs | `False` | 既存 |
| CapDrop | `[]` | 既存 |
| Privileged | `True`（userns-remap では daemon が先に拒否） | 既存 |
| PidsLimit | `4096` | 既存 |
| Memory | `0` | 既存 |
| SecurityOpt | `[]` | 既存 |
| PidMode（host） | なし | **欠落** |
| IpcMode（host・shareable） | なし | **欠落** |
| CgroupnsMode（host） | なし | **欠落** |
| UTSMode・UsernsMode（host） | なし | **欠落** |
| Mounts（rw の bind、bind 以外、Docker のソケット） | なし | **欠落** |
| CapAdd・Devices・PortBindings | なし | **欠落** |
| イメージ・利用者・環境の変数の違い | なし | **欠落** |

**注：** 既存の試験はすべて `sandbox` の印で、通常の実行から除外されます（D39 の報告の Sandbox 56 件）。E-6 では V で実行します。

### 7.3 動的な検査（DQ）の訂正

`test_wp2_03_docker.py::test_the_isolation_checks_hold_inside_the_container` の parameter が実際に確かめるもの：

| 要件 | parameter | 確かめること | 区分 |
|---|---|---|---|
| DQ-1 root でない | `diag.identity` | uid・gid ＝ 65534 | 既存 |
| DQ-2 capabilities 0 | `diag.status` | CapEff だけ（CapPrm・CapBnd は見ない） | 部分 |
| DQ-3 NoNewPrivs | `diag.status` | 1 | 既存 |
| DQ-4 seccomp | `diag.status` | Seccomp 2 だけ。禁止の操作の試みはない | 部分（試みは**欠落**） |
| DQ-6 ネットワーク | `diag.network` | 外への接続が失敗。ただし試みの宛先が公開のアドレス | 部分（E-6 では公開のネットワークを使わず、試験用の宛先に変える。**提案**） |
| DQ-7 pids・memory | `diag.pids_limit`、`diag.memory_limit` | **設定の値を読むだけ**（fork・割り当ての実の制限ではない） | 部分（実の制限は**欠落**） |
| DQ-8 ルート・tmpfs | `diag.rootfs`、`diag.tmpfs_limit`、`diag.tmpfs_noexec` | ルートへの書き込みの失敗、tmpfs の 16 MiB の実の制限、noexec | 既存 |
| DQ-5 Docker のソケット（コンテナの中） | なし | — | **欠落** |
| DQ-9 ホストのファイル | なし | — | **欠落** |

### 7.4 資源の試験の条件（実行の前に固定する。値はこの文書では決めない）

| 項目 | 固定すること |
|---|---|
| 入力の上限 | 割り当ての大きさ、書き込みの量、fork の数の上限（例：pids の上限 64 を超える要求の回数） |
| 操作の最大の回数 | 各診断のプログラムの繰り返しの上限（無限の繰り返しにしない） |
| プロセスの上限 | プロファイルの `pids_limit`（64）と、VM の側の上限 |
| 時間の上限 | 各試験の期限と、試験の部品の外側の時間の上限 |
| 終了の条件 | 期待する失敗（ENOSPC、EAGAIN、OOM の kill）を観測したら終わる |
| 緊急の停止 | 外側の時間の上限を超えたら、試験の部品が cgroup の kill で止める。それも失敗したら VM を破棄する |
| 回収 | コンテナ、一時データ、cgroup の削除と、その確認 |

対象：RES-1〜4（memory 256 MiB、pids 64、CPU 1、tmpfs 16 MiB）、DQ-7、DS-1 の fork の繰り返し。

**試験の数は固定しません**（独立の審査とオーナーの承認の後）。

## 8. NV-1：388 件の証拠の再利用と、限定の確認

### 8.1 変えない過去の結果

- 388 件
- 結果：FAILED 137、ERROR 251
- 分類：AREA_UNSAFE 259、HOME_UNSAFE 46、INIT_ASSERT_1_EQ_0 83
- parameter つき：127 件

各件の原因は、個別には証明されていません。

### 8.2 区別すること

| 段階 | 今の状態 |
|---|---|
| 源のファイルと関数がある | 388/388（D55・D56 で確認） |
| 収集した node ID が正確に一致する（parameter の ID を含む） | **未確認**（pytest の収集をしていない） |
| その node ID が成功した | **未確認** |

### 8.3 再利用の条件（十分な証拠があれば重ねて実行しない）

再利用する結果ごとに、次の結び付きを要します。
1. 実行のコミット（完全な SHA）。
2. 正確な試験の識別と parameter（収集した node ID）。
3. 選択の条件（marker、`-m` の式、環境の変数、利用者）。
4. 実際の成功の結果（JUnit などの、識別ごとの結果。skip は成功ではない）。
5. 実行の後の変更の影響：
   - 実行のコミットから今のコミットまでの差分が、その試験と、その試験が使う製品のコードに触れていないこと。
   - 触れている場合は、影響がないと示せること。

**今ある証拠の評価：**
- 今の workflow の通常の試験（`checks` ジョブ）は、識別ごとの JUnit を保存していません。
- CI の成功の総数だけでは、上の 2・4 を満たしません。
- D42 の `e5.xml` は、固定の 41 件だけが対象です。
- したがって、**現時点で再利用できる識別ごとの証拠は見つかっていません**。
- 別の真正な結果（識別ごとの成功を含むもの）があれば、先に照合します。

### 8.4 限定の確認（別の承認の後だけ）

1. 既存の真正な識別ごとの結果を照合する（あれば）。
2. 今のコードとの差分と、対象の試験への影響を確かめる。
3. 証拠がない、変更の影響がある、または parameter の対応が不明な識別だけを、適合した環境で実行する。

**適合した環境の条件：** 製品の規則（`file_broker.py` の `_safe_ancestor`）は、祖先のディレクトリについて次を求めます。
- 所有者が root か**実行の利用者**であること。
- group・other が書けないこと（sticky の場合を除く）。

管理の場所そのものは private であることも求めます。したがって、「祖先がすべて root の所有」は十分条件の一つであり、**唯一の条件ではありません**（D55 の PF-12 の記述を訂正）。

**D57 では、試験を実行しません。**

## 9. 環境（事実の訂正を保つ）

- **保つ事実（D55・D56）：** E-5 では、Docker の userns-remap、A1、cgroupfs の driver が一緒に動いたことを観測しました（設定と D42 の成果物の記録）。
  - 将来のすべての VM の構成で両立するとは推論しません。
  - PF-05・PF-06 を保ちます。
- **DL-1 の契約が求める環境の前提**（実行の前に独立に適格を確かめる。D57 では何もしない）：

| ID | 前提 |
|---|---|
| PF-13 | 6.4 の時間の適格の確認（固定した負荷の範囲での Q・J・L・E）。破壊しない測定と、fork・負荷を伴う測定を分け、後者は破壊的な試験の承認に含める |
| PF-14 | trace の時計と BOOTTIME の換算の誤差の上限（E の一部）の測定 |
| PF-15 | 記録のディスクの fsync の遅れの分布（J の一部） |

VM の用意、購入、OS の権限の追加、故障の注入、実環境の試験は、承認されていません。

## 10. 将来の実装の範囲（まとめ。承認は別）

### 10.1 必須

| 群 | 内容 | 承認の区分（D55 の 12.1） |
|---|---|---|
| G1 DL-1 | IM-1〜IM-3、IM-6、IM-7（6.6）と、drain の確認の道具（読むだけ） | 1（時間の意味は DL-1 案 A で選択済み。実装の承認は別） |
| G2 停止の観測 | `confirmation_basis`・`closure_basis`・`supporting`・`not_observed`・`not_applicable`・`removal`（3・4 章）、IM-4 | 2 |
| G3 記録の互換と保存 | 既存の事象への入れ子の追加。診断の記録（4.4）を採るかの判断 | 2（診断の記録は別の判断） |
| G4 回帰の試験 | 期限の直前と直後、tick の位相、複数の対象と記録の遅れ、fork の中の停止、再起動と boot の変更、時計の換算、期限の超過、確認の遅れ、kill の失敗、未確定の費用の保持。C1・C3 の分岐、要求のない KILLED、新しい boot の supporting | 1 |
| G5 E-6 の試験 | 7 章の欠落・提案の行、FC・SV、J1・J2、PF-13〜15 | 1（作成）。実行は 5〜7 |

### 10.2 延期・任意

- SC-1、SC-2（延期）
- 新しい監督の構造
- 全試験の重複した実行
- 過去の E-5 の成果物の作り直し
- MAC の版の変更

### 10.3 バッチ（細かい編集ごとの審査は求めない）

| バッチ | 内容 | 依存 |
|---|---|---|
| I-1 | G1・G2・G3 と、それらの G4（一つのまとまりとして実装） | この訂正の受入と、実装の承認 |
| I-2 | G5（試験の部品と提案の試験） | 実装の承認 |
| R-1 | I-1・I-2 をまとめた独立の審査 | I-1・I-2 |

この後は、D55 の 12.2 の順序（環境と費用 → 破壊しない事前の確認 → 基準の固定 → 正式な実行 → 証拠の保管と受入）です。承認の区分はそれぞれ別のままです。開発の環境での確認は、E-6 の結果ではありません。

## 11. 上書きする D55 の記述

| D55 の箇所 | この文書 |
|---|---|
| 4.2 の C1・C3 の行 | 3.2・3.3 |
| 5.1 の共通の必須の項目（`basis.obs` を全判断に必須） | 4.1・4.2（条件つき） |
| 5.2 の表 | 4.1〜4.3 で補う |
| 5.3 の `closure_basis` の値 | 3.2・3.3 の値に置き換え |
| 6.1 の削除の記録の保存先（「その時の状態の記録の項目」） | 4.3・4.4 |
| 6.2 の「観測する tracepoint は 3 つだけ」と、TID の規則 | 5.1・5.2（追加の観測であり、既存の signal の観測を保つ） |
| 7.2 の FC-06・FC-09 の記述 | 3.3・3.4 |
| 8.2・8.3（J1・J2・J3、DL-1） | 6 章 |
| 9 章の S-2n、I-5、DQ、RES の行 | 7 章 |
| 10.2 の NV-1 と、11.1 の PF-12（root の所有だけ） | 8 章 |
| 12.2 のバッチ | 10.3（D55 の承認の区分と順序は保つ） |

## 12. 残る阻害の事項と、要るオーナーの承認

**阻害の事項：**
1. Q・J・L・E の実測値がなく、DL-1 の予算の成立は未確認。
2. 対象のカーネルでの trace（`record-tgid`、cgroup の id と inode）の対応は未確認。
3. 388 件の識別ごとの成功の証拠は、現時点で見つかっていない。
4. D30 の逐語の原文は手に入らない。
5. D56 の本文は、オーナーが指示文に載せた全文で、独立に認証した原本ではない。

**要る承認：**
- この訂正の受入（Codex の限定の再審査の後）。
- 実装（I-1・I-2）の承認。
- 診断の記録を採るかの判断。
- 負荷の範囲と試行の回数の固定。
- 環境と費用。
- 破壊しない事前の確認。
- 破壊的な試験と正式な実行。
- NV-1 の限定の確認。
- 証拠の保管。

## 13. この作業でしていないこと（D57）

次のことは行っていません：
- 製品・試験・workflow の変更
- CI・pytest の実行（収集を含む）
- E-5 の再実行
- E-6 の実装と実行
- VM の用意
- 故障の注入
- 新しい依存関係・OS の権限
- 実モデルの API
- 費用
- holdout・validation への接続
- 証拠のリポジトリの変更
- main・Phase 1 の変更
- merge・rebase・force-push
- 承認のない安全の意味の変更
- 期限の緩和

## 14. 追記（D113）：E-6 で使う名前は ASCII だけ

> 節の状態：**DRAFT**（D113 の指示の決定 1 による追記。D57 のほかの記述は変えていない）

- E-6 の case のプログラムが作る出力の file と directory の名前、入力の束の名前は、**ASCII の名前だけ**を使う。
- 理由：非 ASCII の名前は JSON で `\uXXXX` に膨らむので、P2 の出力の上限（`DEFAULT_LIMITS`）の内の出力でも、COLLECT の返答が 64 KiB の枠を超えることがある（C02 の T11-F5）。D112 で、P2 は送る前にこれを検出して拒否する（SANDBOX_FAILURE。P2 は落ちない）が、その出力は集められない。
- 非 ASCII の名前の出力を集められるようにする直し（上限・枠・符号化のどれを変えるか）は後回しにし、`docs/STATUS.md` の追跡の行で追う。E-6 の case の作りで非 ASCII の名前を使えば、その case は SANDBOX_FAILURE になり、結果を集められない。
- 記録：`docs/reviews/D112_RESIDUAL_DEFECTS_BEFORE_E6.md` 4.4・11 章、`docs/reviews/D113_RETRY_BUDGET_AND_RECORDS.md` 1 章。
