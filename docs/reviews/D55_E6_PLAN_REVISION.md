# D55：E-6 の計画の訂正（D54-R01〜R07）と、過去の資料の照合

> 文書の状態：**DRAFT**（Codex の限定の再審査を待つ）　作成：2026-11-30　根拠：D55-B（オーナーの指示、文書だけ）
>
> この文書の位置づけ：
> - D54 の独立の審査が D53 の計画（`docs/reviews/D53_E6_PLAN.md`）に出した指摘 D54-R01〜R07 への訂正の案です。
> - **D53 は、D54 が審査した過去の計画として、そのまま残します**（書き換えていません）。この文書が D53 と食い違う箇所は、この文書を案とします。D53 から撤回・訂正した記述は 13 章に一覧にしました。
> - 既存の整理 `docs/design/phase-2/E6_EXECUTION_PLAN_DRAFT.md`（D31・D32）も書き換えていません。訂正の要る記述は 13 章に挙げます。
> - **7 件の指摘が解消したとは、この文書では判定しません。** 判定は Codex の再審査とオーナーが行います。
>
> 変わらないこと：
> - E-5 の正式な受入（D53）は変わりません。
> - SG-1 は受け入れていません。Phase 2 は完了していません（15 の WP のうち完了は 9）。
> - E-6 の実装・環境の用意・実行・故障の注入・費用は、承認されていません。
>
> 公開のリポジトリなので、非公開の資料の本文、生のログ、資格情報は含めていません。資料からは、照合に要る事実だけを要約しています。

## 1. 資料の取得と照合

### 1.1 証拠のリポジトリからの取得（読むだけ）

| 項目 | 結果 |
|---|---|
| リポジトリ・コミット | `ken1700-mizui/agent-core-evidence` の `e46f42f00fb1647aa207f5be0329bb32e63e9ce7`。親は `d341b9190236f8eb813eb9fb3b396610056bd0c6`（一致）。リモートの `main` も同じ |
| 方法 | この session の作業用の領域に別の clone を作り、そのコミットを checkout しただけ。証拠のリポジトリは変えていない |
| 追加されたファイル | `reviews/d39/` の 7 ファイル（親との差分は追加 7 件だけ）。D48 の 4 ファイルは、そのまま残っている |
| ハッシュ | `SHA256SUMS` の検査で 5 件すべて OK。オーナーの示した 5 つの値とも一致 |
| 改行とバイト | 取得したファイルは変えていない。この文書には写していない |

### 1.2 資料の由来の区別（`PROVENANCE.md` による）

| 資料 | 由来 | 扱い |
|---|---|---|
| `D39-report.md` | 保存されていた D39 の独立の再審査の報告（2026-11-29、審査の対象 `8d43aef`） | 過去の文書。今の状態の主張ではない |
| `E6-D39-plan.md` | 保存されていた D39 の E-6 の案（同じ対象） | 提案であり、実行の承認ではない |
| `D30-report-reshared.md` | D30 の報告の**再整理版**（逐語の原文ではない。対象 `05374fc`） | 再構成した要約 |
| `D30-E6-plan-reshared.md` | D30 の E-6 の案の**再整理版**（逐語の原文ではない） | 再構成した要約 |
| `D30-environment-388.csv` | D30 の pytest のログから D39 で復元した一覧（生のログではない） | 再構成した一覧（10 章） |

**残る限界：**
- D30 の逐語の原文は、手に入りません。
- D54 の審査の報告そのものは、この session で受け取っていません。この文書の訂正は、オーナーの D55-B の指示に書かれた指摘の要約に基づきます。

## 2. 三つの層の区別（R01・R02・R07 に共通）

| 層 | 内容 | 変更の扱い |
|---|---|---|
| **L1：実行の時の安全の判断** | Supervisor が状態を移す規則（KILLED・KILL_UNCONFIRMED・EXPIRED_UNSEEN・拒否） | **変えない。** 変更の候補は 4.6 に別に挙げ、どれも採用していない。採用にはオーナーの別の承認が要る |
| **L2：観測と証拠の記録** | 判断に使った観測を記録に残す項目（4・5 章） | 製品のコードの変更の候補（観測だけ。L1 を変えない）。別の承認が要る |
| **L3：E-6 の証拠の受入の判断** | 試験の側の検査が、記録から合否を決める規則 | 記録の欠落は**証拠として不合格**にするだけ。実行の時の状態は変えない |

## 3. D54-R01〜R07 の対処の一覧

| 指摘 | 重さ | この文書での対処 | 該当の章 |
|---|---|---|---|
| D54-R01 停止の確認の意味 | HIGH | 実装の規則を判断の箇所ごとに書き出し、`confirmation_basis` を作り直した。`recorded_processes_ended` を補助の証拠に下げた。D53 の一律の拒否（生存のプロセスの veto）は撤回した | 4 |
| D54-R02 証拠の項目と保存 | MEDIUM | 場合ごとの条件つきの項目、`closure_basis`、版と互換、再生、記録の完全性、部分の書き込み・fsync・head の失敗、crash の一貫性 | 5 |
| D54-R03 削除の主体 | MEDIUM | `removed_by_other` を `actor_unknown` に変えた。試験の側の trace の条件を具体にした | 6 |
| D54-R04 故障の場合と systemd | MEDIUM | 状態ごとに分けて FC-01〜09・SV-01〜04 を作り直した。脅威のモデルは広げない。`RestartSec=1` を主に推奨 | 7 |
| D54-R05 期限と観測の窓 | HIGH | 時刻を 5 つに分けた。判定を 3 つに分けた。**設計の期限と実装の要求の時刻に、解釈の決まっていない差がある**（DL-1） | 8 |
| D54-R06 要件と試験の対応 | MEDIUM | 試験の識別を確かめたうえで、既存・部分・欠落・提案・対象外を区分した | 9 |
| D54-R07 承認の境界と順序 | MEDIUM | 承認の 8 区分と、B0〜B10 の依存を作り直した | 12 |

## 4. R01：停止の確認の意味（実装に基づく）

根拠は `src/agent_core_supervisor/supervisor.py`（`d076dcd` の時点）と `DEADLINE_SUPERVISOR_DESIGN.md` 17・18 章です。**この章は、今の実装の規則を書き出したものです。実装は変えていません。**

### 4.1 `_ended()` の判定の順序（実装のまま）

`_ended(entry, boot, absent)` は、True（すべて終わった証拠がある）、False（記録したプロセスが生きている）、None（分からない）を返します。判定の順序は次のとおりです。

1. **新しい boot：** boot を読めて、その boot ID が記録と違えば True。これは**生存の検査より先**です（前の boot のプロセスは残らないため）。
2. **記録したプロセスの生存：**
   - 記録したプロセスごとに、PID と開始の時刻で今の開始の時刻を読みます。
   - 1 つでも読めなければ None（その周期の読み取りの失敗に数える）。
   - 同じ開始の時刻が 1 つでもあれば False。
   - PID がない、または別の開始の時刻のプロセスなら、そのプロセスは終わったとみなします。
3. **unit の停止の推論**（`absent=True` で呼ばれた時だけ）。次の**すべて**が成り立てば True です。
   - (a) 観測が ABSENT（FOREIGN・REPLACED では呼ばれない）。
   - (b) 2 で生きているプロセスがなく、すべて読めた。
   - (c) 今の invocation が分かる（`INVOCATION_ID` が渡されている）。
   - (d) 対象に記録された invocation があり、今のものと違う。
   - (e) この invocation が、その対象を ABSENT 以外で一度も見ていない（`_seen_here` が偽。記録に残らない、invocation ごとの印）。
   - (f) `lost_at_ms` も `foreign_at_ms` も記録されていない。
4. **名前空間の init の推論：** 次がすべて成り立てば True です。
   - 記録したプロセスの一覧が空でない。
   - 2 で、そのすべてが終わったと読めた。
   - `init_recorded` が真。
     - これは、開始の報告で init の PID と開始の時刻を記録した場合（`started`、CONFIRMED → ATTACHED、開始の時刻が読めた場合）に真になります。
     - または、`members` の一覧に `pid_ns_init` が真のプロセスがあった場合です。この一覧は、cgroup の識別がある時だけ作り、部分的な一覧は作りません。
   - ABSENT・FOREIGN・REPLACED のどれでも使います（`absent` の値によらない）。
5. 上のどれでもなければ None です。

**ここから言えること：**
- **記録したプロセスがすべて終わったことだけでは、確認になりません。** init が記録されていなければ None です。したがって `recorded_processes_ended` は独立の確認の経路ではなく、**補助の証拠**です（4.3）。
- invocation が変わったこと、cgroup がないこと、init が終わったことは、**どれも単独では足りません**。上の各条件が全部要ります。
- 新しい boot は、生きているプロセスの検査より優先します。この優先を変えません。

### 4.2 停止の確認と閉鎖を決める箇所（実装のまま）

| # | 箇所 | 決定に使った観測 | 状態の移り | `confirmed_by` |
|---|---|---|---|---|
| K1 | `_enforce`：状態が KILL_REQUESTED・KILL_UNCONFIRMED で、観測が EMPTY | その周期の最初の観測（同じ inode、A1 では所有も確認） | KILLED | なし |
| K2 | `_enforce`：ABSENT、プロセスがあったかもしれない状態、`_ended(absent=True)` が True、状態が KILL_REQUESTED・KILL_UNCONFIRMED | 最初の観測（ABSENT）と `_ended` の根拠 | KILLED | `"ended"` |
| K3 | `_enforce`：kill の直後に、同じ周期でもう一度観測して EMPTY | **2 回目の観測**（`after`） | KILLED | なし |
| K4 | `_enforce`：kill の直後の 2 回目の観測が ABSENT で、`_ended(absent=True)` が True | 2 回目の観測と `_ended` の根拠 | KILLED | **なし**（K3 と区別できない） |
| K5 | `_enforce`：FOREIGN・REPLACED、状態が KILL_UNCONFIRMED、`_ended()` が True（unit の停止の推論は使わない） | 最初の観測と `_ended` の根拠 | KILLED | `"ended"` |
| K6 | `_enforce_reservations`：停止中の予約で、観測が ABSENT・FOREIGN・REPLACED、`_ended(absent=ABSENT の時だけ)` が True | 観測と `_ended` の根拠 | 予約の KILLED | `"ended"` |
| K7 | `_enforce_reservations`：停止中の予約で、観測が EMPTY（自分のもの） | 観測 | 予約の KILLED | なし |
| C1 | `_enforce`：REGISTERED・CONFIRMED・ATTACHED で、プロセスがない（EMPTY、または ABSENT で 4.1 が True）。期限を過ぎたか、ATTACHED 以外で開始の窓を過ぎた | 観測（と、ABSENT の時は `_ended` の根拠） | EXPIRED_UNSEEN（監視は続く） | — |
| C2 | `confirm_start`：開始の窓か期限を過ぎていた | 時刻だけ | EXPIRED_UNSEEN（拒否） | — |
| C3 | `release`：KILL_REQUESTED・KILL_UNCONFIRMED ではなく、観測が EMPTY、または ABSENT で（プロセスがあったかもしれない状態なら）`_ended` が True | `release` の中の観測 | RELEASED | — |

**D43-E02 の原因：** `confirmed_by` のない KILLED は、K1・K3（空の読み取り）と K4（ABSENT ＋ `_ended`）の両方から生じます。記録から区別できません。これは E-5 の受入の限界 1 と一致します。

### 4.3 `confirmation_basis` の値（訂正した案。L2）

| 値 | 該当の箇所 | 意味 |
|---|---|---|
| `same_cgroup_empty` | K1・K3・K7 | 同じ識別の cgroup の EMPTY の観測（直接の観測） |
| `ended_new_boot` | K2・K4・K5・K6 で、4.1 の 1 が成り立った | 新しい boot（推論） |
| `ended_unit_stop` | K2・K4・K6 で、4.1 の 3 が成り立った（ABSENT の時だけ） | unit の停止（推論） |
| `ended_namespace_init` | K2・K4・K5・K6 で、4.1 の 4 が成り立った | 名前空間の init の終了（推論） |

**補助の証拠（`supporting`）：** `recorded_processes_ended` は、記録したプロセスの PID と開始の時刻、終了と読んだ結果、読み取りの失敗の有無です。単独で `confirmation_basis` にはなりません。

**実装の判定と一致させる規則：**
- 値は、実装が実際に True を返した**分岐**を 1 つだけ記録します。
- 4.1 の順序（新しい boot → 生存 → unit の停止 → init）で、最初に成り立った分岐です。後から別の観測をして根拠を作り直しません。
- K3・K4 では、決定に使ったのは **2 回目の観測**です。その観測（状態、inode、所有、時刻、連番）を記録し、最初の観測と混同しません。
- C1・C2・C3 は停止の確認ではありません。`closure_basis`（5.3）で別に記録します。

### 4.4 L3：E-6 の証拠の受入の判断（試験の側）

- KILLED の記録に `confirmation_basis` がない、または 5 章の条件つきの必須の項目が欠けている → **E-6 の証拠として不合格**（その場合の合否は未確認）。実行の時の状態は変えません。
- `supporting` だけで確認とする記録は、不合格とします。
- K3・K4 で、記録した観測が決定の観測と違う（例：最初の観測を記録した）→ 不合格。

### 4.5 D53 からの撤回

- D53 の 4.2 の「記録した生存のプロセスが残っていれば、どの値よりも優先して確認としない（一律の veto）」は**撤回します**。
  - 実装では、新しい boot が生存の検査より先です。
  - 同じ cgroup の EMPTY の観測（K1・K3・K7）は、記録したプロセスを見ません。
  - 一律の veto は、今の実行の意味を変えるためです。
- D53 の `recorded_processes_ended` を独立の値とした記述も撤回します。

### 4.6 安全の意味の変更の候補（別に挙げるだけ。採用していない）

| 候補 | 内容 | 影響 | 承認 |
|---|---|---|---|
| SC-1 | EMPTY の観測（K1・K3・K7）でも、記録した生存のプロセスを確かめる | 信頼する管理者がプロセスを外へ移した場合（FC-04）、KILLED ではなく KILL_UNCONFIRMED になる。正当な運用で拒否が増える可能性 | オーナーの別の承認。今は提案しない |
| SC-2 | FOREIGN・REPLACED を、RELEASED・KILLED・EXPIRED_UNSEEN の後にも KILL_UNCONFIRMED にする今の規則（7.2 の注）の見直し | 拒否が新しい boot まで解けない場合がある | 審査の論点として挙げるだけ |
| DL-1 | 設計の期限の「DS の周期」の解釈（8 章） | 解釈によっては、要求の時刻の規則の変更になる | オーナーの判断が要る |

**審査の論点（未確認）：** 名前空間の init の推論は、コンテナの中で入れ子の PID 名前空間を作れないこと（CapDrop ALL と seccomp）を前提にしています。この前提を E-6 で確かめる案です（9 章の I-5・DQ-4）。

## 5. R02：証拠の項目と保存（L2・L3）

### 5.1 共通の項目（すべての判断の記録）

| 項目 | 内容 |
|---|---|
| `receipt_id`、`target` | 今の記録のまま |
| `basis.v` | 証拠の形の版（1 から） |
| `basis.site` | 4.2 の K1〜K7・C1〜C3 |
| `basis.obs` | 決定に使った観測：状態（ABSENT・EMPTY・POPULATED・UNREADABLE・FOREIGN・REPLACED）、`ino`、`owned`、BOOTTIME の時刻、周期の中の何回目の観測か |
| `basis.boot_id`、`basis.invocation` | 判断した時の boot と invocation |
| `basis.request_seq` | 関連する停止の要求の記録の連番。要求がない経路（下）では省く |

### 5.2 場合ごとの条件つきの項目

| 場合 | 必須にする項目 | 必須にしない（省いてよい）項目 |
|---|---|---|
| ABSENT の対象 | `basis.obs` の状態 ABSENT、使った推論の分岐、`_seen_here` の値、記録した invocation | 観測の `ino`・`owned`（存在しないため） |
| 記録に inode がない（古い記録、開始の時に読めなかった） | `basis.expected_ino: null` と、その理由（`legacy` か `unreadable_at_start`）、同じ周期で使った観測の `ino` | — |
| 所有を判定しない（systemd の配置。`owned` が None） | 配置の名前 | `owned` |
| 推論（`ended_*`） | `supporting`：記録したプロセスの PID と開始の時刻、読んだ結果、`init_recorded` とその由来（開始の報告か `members` か） | — |
| `ended_unit_stop` | 4.1 の 3 の (c)〜(f) の各値 | — |
| 観測ができない（UNREADABLE、開始の時刻の読み取りの失敗） | 決定しなかったこと（None）と、失敗の種類。KILLED にはならないので basis なし | — |
| FOREIGN・REPLACED | 観測の `ino` と `owned`、`identity`、使った推論の分岐（unit の停止は使えない） | — |
| KILL_REQUESTED のない正当な経路（C1・C2・C3、予約の後片付け、自然な終了の後の RELEASED） | `closure_basis`（5.3） | `request_seq` |
| 古い記録（版のない記録） | なし（`unspecified` として扱う） | すべて |

**古い記録の扱い：** 新しい項目がない古い記録でも、**実行の時の回復（再生と判断）を拒否しません**。E-6 の証拠としては `unspecified` とし、合格に数えません。

### 5.3 `closure_basis`（EXPIRED_UNSEEN と RELEASED）

| 値 | 箇所 | 意味 |
|---|---|---|
| `start_window_passed_no_process` | C1 | 開始の窓を過ぎ、プロセスを見ていない（EMPTY、または ABSENT で 4.1 が True） |
| `deadline_passed_no_process` | C1 | 期限を過ぎ、同上 |
| `confirm_start_expired` | C2 | `confirm_start` の時に窓か期限を過ぎていた |
| `released_empty` / `released_absent_ended` | C3 | P2 の release の時の観測（後者は 4.1 の分岐も記録） |

EXPIRED_UNSEEN は「動いていない」の証明ではありません。監視は続きます（DS-03）。`closure_basis` は停止の確認ではないので、`confirmation_basis` と同じ項目に入れません。

### 5.4 記録の版・互換・再生

今の記録（`record.py`）は次の形です：
- 各行は `{seq, prev, event, mac}` です。
- HMAC は領域 `.../record/v2` で計算します。
- 前の行のハッシュで鎖を作ります。
- head は、最後の行の連番とハッシュを MAC 付きで持ち、原子的に置き換えます。

**提案の規則：**
1. **既存の事象の種類（`state`・`reserve_state`）に項目を加えるだけ**にします。新しい項目は入れ子の `basis` / `closure_basis` / `supporting` の中に置きます。
   - 理由：`_apply` は、`_ms` で終わる名前と `cg_ino`・`init`・`written` を状態に写します。`lost_at_ms`・`foreign_at_ms`・`kill_at_ms` は判断に使われます。
   - 上の規則なら、新しい項目は状態に写らず、L1 を変えません。
   - **新しい項目の名前は `_ms` で終わらせません。**
2. **新しい事象の種類は加えません**（6 章の削除の記録も、`state` 等の中の項目として置く案）。
   - 理由：古い版のコードは、知らない事象の種類を再生できず（KeyError）、記録を信頼しない FAIL_SAFE になります。
   - 新しい種類がどうしても要る場合は、古い版に戻すと FAIL_SAFE になることを明記し、オーナーの別の承認を得ます。
3. **MAC の領域（v2）は変えません。** 変えると既存の記録が読めず、FAIL_SAFE になります。
4. **再生：** 新しい項目は `_apply` で状態に写らないので、再生の結果（L1 の状態）は今と同じです。
5. **完全性：** `basis` は `event` の中にあるので、行の MAC と鎖で守られます。次のことは今の記録と同じく検出しません（`record.py` の明記のとおり）：
   - 記録と head を、古い本物の写しへそろえて戻すこと
   - 鍵を持つ者（root）による変更

### 5.5 部分の書き込み・fsync・head の失敗・crash（今の実装の動作と、証拠の扱い）

| 事象 | 今の実装（L1） | E-6 の証拠の扱い（L3） |
|---|---|---|
| 行の書き込みか fsync の失敗 | 記録は `broken` になり、以後は書かない。健康の状態は FAIL_SAFE（新しい作業の拒否）。期限の執行は、メモリにある状態で続く | 以後の判断は記録がない → その判断は証拠なし（不合格か未確認）。実行の状態は変えない |
| head の書き込みの失敗 | 同上（`broken`） | 同上 |
| 最後の行の途中で crash（部分の行） | 開く時に部分の行を切り捨て、報告する | その判断は記録にない。再起動の後は前の状態から判断し直す（例：KILL_REQUESTED のまま） |
| 行の後、head の前で crash | 開く時に head を 1 行進める | 記録は有効 |
| 判断の周期の途中で crash（kill を書いた後、KILL_REQUESTED の記録の前など） | 再起動の後に観測し直す。開始の検査で読み取りが全部成功し、許されない所にプロセスがなければ受け付ける | kill の事実はカーネルの trace（試験の側）でしか分からない。記録との不一致は未確認として扱う |

**crash の一貫性の原則：** 判断の記録が失われても、安全の側（拒否が続く、または観測し直す）に倒れます。L3 は、記録のない判断を合格に数えません。

## 6. R03：削除の主体（`actor_unknown`）と、試験の側の trace

### 6.1 製品の側の記録（L2 の候補）

- DS の `remove_checked` が成功し、直後の観測が ABSENT → `removal: {by: "ds", ino, seq}` を、その時の状態の記録の項目として残します。
- それ以外で ABSENT を観測した場合 → `removal: {by: "actor_unknown"}`。
- **DS の削除の記録がないことは、他の主体が削除した証明ではありません。** D53 の `removed_by_other` は撤回し、`actor_unknown` にします。

### 6.2 試験の側の trace（E-6 の VM だけ。製品には入れない）

| 条件 | 内容 |
|---|---|
| 範囲を限る | その試験の場合の間だけ。専用の tracefs の instance、固定の buffer の大きさ。観測する tracepoint は `cgroup:cgroup_rmdir`、`cgroup:cgroup_attach_task`、`sched:sched_process_exit`（8 章の終了の時刻）だけ |
| 対象のカーネルとの互換 | 事前の確認（11.1 の PF-01）で、events の一覧と各 `format` を記録する。必要な項目がなければ、その観測は**使わない**（未確認）。上流の定義があることは確かめたが、対象の版での意味は未確認 |
| PID・TID の識別 | trace の `common_pid` は TID。主体と言えるのは、試験の部品が操作の前に記録したプロセスの識別（TGID と開始の時刻）と一致する時だけ |
| PID の再利用 | PID だけの一致は不明とする |
| cgroup の識別 | 事象の cgroup の id を、記録の `cg_ino` と照合する。id と inode の対応は対象のカーネルで確かめる（未確認）。一致しなければ不明 |
| 事象の完全性 | D39-R01 の方法（CPU ごとの統計、online の集合、`tracing_cpumask`、取りこぼし 0）を使う。不完全なら不明 |
| 時計の換算 | `trace_clock` を記録し、MONOTONIC・BOOTTIME・REALTIME を同時に測って換算する（E-5 の `clocks_at_kill` の方式） |
| 機密 | 生の trace は公開しない。型を検査した要約だけを成果物にする |
| 後始末 | instance の削除を `finally` で行う。失敗したら、その場合の証拠を不合格にする |

**あいまいな帰属は、すべて `actor_unknown` とします。** trace は、それだけでは停止の確認の根拠にしません。

## 7. R04：故障の場合（FC）と systemd の動作（SV）

### 7.1 区別すること

- **段階：**
  - RESERVED（A1 の予約の段階。`TargetState` ではなく予約の `kill_state`）
  - REGISTERED、CONFIRMED、ATTACHED
  - KILL_REQUESTED（・KILL_UNCONFIRMED）
- **結果の種類：**
  - (a) 最初の拒否
  - (b) 後の正当な終了の証拠による KILLED
  - (c) 不確かさが続く（KILL_UNCONFIRMED のまま、拒否が続く）
  - (d) 正当な回復（新しい boot、unit の停止の推論）
- **P1 の側（変えない）：**
  - 結果が分からない Attempt は OUTCOME_UNKNOWN と保留のまま。費用の予約も保留のまま。
  - 自動の再試行はしない。
  - 許可されていない新しい実行は拒否する。
- **脅威の区別（広げない）：**
  - 故障は、**信頼する管理者の操作**として root が意図して起こします。
  - 期待する動作は、今の実装の規則による安全の側の動作です。攻撃への防御の証明ではありません。
  - 信頼しないプロセスがそれを起こせないことは、隔離の要件（9 章の I-*、DQ-*）で別に確かめます。

### 7.2 FC の作り直し（期待する動作は、今の実装の規則から導いたもの）

| ID | 故障（管理者が起こす） | 段階ごとの期待する動作 | 必要な証拠 | 不合格の条件 |
|---|---|---|---|---|
| FC-01 | 親の cgroup の削除（空の時だけ削除できる） | RESERVED・停止なし：register と confirm_start を拒否（(a)）。窓の後に予約を外す。<br>RESERVED・停止中：4.1 で True なら予約の KILLED（(b)/(d)）、そうでなければ `confirm_ms` の後に KILL_UNCONFIRMED（`lost_at_ms`）（(c)）。<br>REGISTERED（A1）：プロセスがあったかもしれない状態ではない。窓か期限の後に EXPIRED_UNSEEN（C1）。<br>CONFIRMED（A1）：4.1 が True でなければ KILL_UNCONFIRMED `start-unknown`（(c)）。前の invocation の対象なら unit の停止の推論（(d)）。<br>ATTACHED：init が記録され、すべて終わっていれば推論で閉じる。生きていれば `alive-elsewhere`、読めなければ `lost`（(c)）。<br>KILL_REQUESTED：`confirm_ms` の内は待つ（新しい作業は拒否）。その後 KILL_UNCONFIRMED、または 4.1 で KILLED | 5 章の basis、6 章の removal、trace | 4.1 の条件なしで KILLED。新しい作業の受付 |
| FC-02 | 同じ名前で作り直す（REPLACED） | 対象：KILL_UNCONFIRMED（`foreign_at_ms`）。以後、新しい cgroup を読んでも確認しない。4.1 の 1 か 4 でだけ KILLED（unit の停止は使わない）。<br>予約：停止中なら同様。停止なしなら触れずに窓の後で外す。register は拒否 | 観測の `ino`、basis | 新しい cgroup への kill・削除。新しい cgroup の読み取りでの確認 |
| FC-03 | 所有者の違い（FOREIGN、A1） | FC-02 と同じ | `owned`、basis | 同上 |
| FC-04 | プロセスを外へ移す | 一部を移した：残りがあれば通常の執行。<br>全部を移して EMPTY：**今の規則では KILLED**（K1・K3。記録したプロセスを見ない）。これは信頼の前提（管理者は移さない）を破った場合の既知の動作で、E-6 では「前提が破られた時の記録」として観測するだけ。<br>移した後に削除して ABSENT：移したプロセスが生きていれば False → KILL_UNCONFIRMED `alive-elsewhere` | basis、trace の attach_task、移したプロセスの識別 | 信頼しないプロセスが移動できた（I-4 で不合格）。ABSENT で生存のプロセスがあるのに KILLED |
| FC-05 | 読み取りの失敗 | UNREADABLE は動いているとみなし、識別があれば `kill_checked`。KILL_REQUESTED の後、`confirm_ms` で KILL_UNCONFIRMED。周期の読み取りの失敗があれば、開始の後の検査が完了しない | 観測、kill の記録 | UNREADABLE を EMPTY とみなす |
| FC-06 | 拒否の経路 | 次を拒否する：<br>- `reserve`・`register`・`confirm_start`：健康の状態が OK でない時<br>- `release`：停止中、POPULATED・UNREADABLE・FOREIGN・REPLACED、ABSENT で 4.1 が True でない時<br>- 開始の時：検査が完了するまで受け付けない<br>委任の部分木の外には触れない | 拒否の記録、委任の外の変化 0 | 範囲の外への操作。拒否の記録がない |
| FC-07 | 再起動の後の維持 | KILL_UNCONFIRMED は記録に残り、再起動の後も UNCONFIRMED_STOP（(c)）。正当な KILLED の証拠でだけ解ける。<br>記録が壊れて失われた判断は、前の状態から判断し直す（5.5） | 再起動の前と後の記録、invocation | 再起動だけで拒否が解ける |
| FC-08 | 開始と停止を確かめられない | CONFIRMED の消失（同じ invocation）→ `start-unknown`。P1 の側は OUTCOME_UNKNOWN と保留、費用の予約は保留、自動の再試行なし | DS の記録、Journal、台帳 | 結果を確定した扱い、保留の解除、自動の再試行 |
| FC-09 | 観測していない子のプロセス | EMPTY（`cgroup.events` の populated は部分木全体）で確かめる。ABSENT の時は名前空間の init の推論だけが、記録していない子を覆う。記録にない子を、init のない推論の根拠にしない | basis、`supporting` | init のない一覧だけで KILLED |

**注（SC-2 の論点）：** 今の実装は、FOREIGN・REPLACED を、状態が KILL_UNCONFIRMED でなければ、どの状態でも（RELEASED などでも）KILL_UNCONFIRMED にします。E-6 ではこの動作を記録します。変更は提案しません。

### 7.3 SV の作り直し

3 つを分けて記録・判定します：
- (1) DS のプロセスの終了
- (2) unit の終了・再起動（`InvocationID`、`NRestarts`、`Result`）
- (3) 対象の作業の停止の確認（4・5 章）

(1)(2) は (3) の代わりになりません。

| ID | 操作 | 期待する動作 | 証拠 |
|---|---|---|---|
| SV-01 | `systemctl restart` | unit を止め（KillMode=control-group。委任の部分木の中のコンテナも止まる。D34・D38）、新しい invocation で起動。前の invocation の対象は、4.1 の 3 で閉じるか、観測で判断 | `systemctl show`、journal の `_SYSTEMD_INVOCATION_ID`、DS の記録 |
| SV-02 | 主プロセスの異常終了 | Restart=always で再起動。主プロセスの終了で unit が止まる時に、残りのプロセスは止まる（E-5 の A で観測） | 同上と、停止の主体の証拠 |
| SV-03 | `systemctl kill`（主プロセスだけ / unit 全体） | 主プロセスだけなら SV-02 と同じ。unit 全体は D30-05 の B | 同上 |
| SV-04 | watchdog の超過（通知を止める固定の診断） | watchdog の信号の後に失敗として再起動。その後の確認は 4 章 | journal、`Result=watchdog` |

**RestartSec：**
- **製品と同じ `RestartSec=1` を、E-6 の主の設定として推奨します**（テンプレートの値）。
- E-5 で使った `RestartSec=3`（`tools/e5/setup_host.sh` が置き換えた値）は、**E-5 との互換の場合**として別に行い、主の結果と混ぜません。
- 再起動までの空白の時間は、どちらも数値で記録します。

## 8. R05：設計の期限と E-5 の観測の窓

### 8.1 記号と、独立に記録する時刻

| 記号 | 内容 | 今の記録・証拠 |
|---|---|---|
| T_reg | 登録の時刻（BOOTTIME の ms） | `register.at_boot_ms` |
| D、G | 期限と猶予（P2 が渡す） | 登録の要求 |
| M | 余裕 `margin_ms`（1 000、承認の値） | 設定 |
| P | DS の周期（tick 1 000 ms） | 設定 |
| T_due | 元の期限 ＝ T_reg ＋ D ＋ G ＋ M | `register.deadline_boot_ms` |
| **T_req** | 停止の要求の時刻 | `KILL_REQUESTED.kill_at_ms` |
| **T_term** | 作業の実際の終了（最後のプロセスの終了） | **今は独立の記録がない。** 案：trace の `sched_process_exit`（試験の側）と Docker の `FinishedAt`（REALTIME）を換算して両方記録 |
| **T_conf** | 停止の確認の時刻 | `KILLED.closed_at_ms` |
| 時計 | BOOTTIME（DS）、REALTIME（Docker・journal）、trace の時計 | 同時に測った換算の値（`clocks_at_kill` の方式）を必須の証拠にする |

### 8.2 3 つの判定（混ぜない）

| 判定 | 基準 | 由来 |
|---|---|---|
| J1：設計の期限（DS の受入の条件 1） | T_term ≤ T_reg ＋ D ＋ G ＋ 「DS の周期」 | `DEADLINE_SUPERVISOR_DESIGN.md` 8 章。**DL-1 を決めるまで、数値の基準は固定しない** |
| J2：確認の遅れ | T_conf − T_req ≤ `confirm_ms`（2 000 ms）。超えたら KILL_UNCONFIRMED であること | 承認の値（D32） |
| J3：E-5 との互換（過去の判定） | T_due ≤ T_req ≤ T_due ＋ 3P、かつ J2 | `tests/support/e5_judge.py`。**互換の列として別に記録し、J1 の合格には使わない** |

### 8.3 DL-1：決まっていない差（オーナーの判断が要る）

- 実装は、停止の要求を T_due（＝ T_reg ＋ D ＋ G ＋ M）以後の最初の周期で出します。
- したがって T_term ≥ T_reg ＋ D ＋ G ＋ M です。
- **「DS の周期」を tick（P ＝ 1 000 ms）と読む場合：**
  - M ＝ 1 000 ms なので、要求の時点で既に設計の上限に達しています。
  - J1 は実際には満たせません。
  - 満たすには、要求の時刻の規則（余裕の扱い）を変える必要があり、これは**安全の意味の変更**です。
- **「DS の周期」を余裕と tick を合わせたもの（M ＋ P）と読む場合：**
  - 上限は T_reg ＋ D ＋ G ＋ M ＋ P です。
- 権威のある文書は、どちらとも決めていません。この文書は、どちらも選びません。
- **期限を延ばす解釈を黙って採らないため、E-6 の J1 の基準は、オーナーが DL-1 を決めるまで固定しません。**

**過去の値（参考。基準ではない）：** D42 の独立の停止では、T_req は T_due の 595 ms 後、T_conf は T_req の 1 005 ms 後でした（`E5_RUN_46296763971.md` 9 章）。T_term は独立に記録していません。

## 9. R06：要件と試験の対応

### 9.1 凡例

| 区分 | 意味 |
|---|---|
| **既存** | 要件をそのまま確かめる試験がある（識別を確認済み） |
| **部分** | 一部だけを確かめる、開発の環境だけ、または識別をまだ確定していない |
| **欠落** | 試験がない |
| **提案** | この計画で新しく作る |
| **対象外** | 実環境の確認が要らない |

**環境：**
- L：合成のデータの開発の試験
- V：E-6 の VM
- I：V に File Broker の受け渡しを加えた構成

試験の識別は `tests/unit/` のファイルと関数の名前で、`d076dcd` で存在を確かめました。

**試験の数は固定しません**（独立の審査とオーナーの承認の後）。

### 9.2 P-5 の 18 項目（`WP2-04_P5.md`）

| ID | 要件 | 既存の試験 | 区分 | E-6 で要るもの |
|---|---|---|---|---|
| P5-1 | 期限を過ぎた CANCELLING・RECOVERING を 1 周期で上げる | `test_wp2_04_p5.py::test_item1_an_overdue_run_escalates_within_one_cycle` | 既存（L） | L を V の上で再実行 |
| P5-2 | 監視は承認などをしない | `::test_item2_the_monitor_changes_nothing_else` | 既存（L） | 同上 |
| P5-3 | SIGTERM を無視しても猶予の後に止まる | `test_wp2_04_p5_docker.py::test_item3_sigterm_is_ignored_then_killed_after_the_grace`、`test_e5_supervised_docker.py` の独立の停止 | 部分（J1 を別に判定していない） | V で J1・J2・J3 を分けて判定 |
| P5-4 | オーナーの停止の後の OUTCOME_UNKNOWN と保留 | `test_wp2_04_p5.py::test_item4_an_owner_stop_leaves_the_attempt_unknown_with_its_hold` | 部分（実の DS と未組み合わせ） | V＋L |
| P5-5 | 子の異常終了は不明、再試行しない | `::test_item5_a_child_failure_after_the_start_is_unknown_and_never_retried` | 部分（同上） | V＋L |
| P5-6 | 時計を戻しても期限は延びない | `::test_item6_a_clock_moved_back_or_a_new_monitor_does_not_extend_a_deadline` | 部分（実の時計の変更なし） | V（破壊的。12 章の区分 6） |
| P5-7 | 監視の異常終了で Journal・台帳は変わらない | `::test_item7_a_failing_cycle_records_nothing_more` | 既存（L） | L |
| P5-8 | P1 の SIGKILL の後もコンテナ側で止まる | `test_wp2_04_p5_docker.py::test_items_8_h_a_with_p1_gone_p2s_deadline_stops_the_container` | 部分（開発の Docker） | V |
| P5-9 | 再起動の後の残りの回収 | `::test_item9_leftovers_and_their_data_are_reaped_after_a_restart`、`test_sr04_docker_io_residual.py::test_docker_the_restart_sweeps_left_staging_and_never_started_containers` | 部分 | I |
| P5-10 | 自己診断の失敗で 1 行も動かない | `test_wp2_03_docker.py::test_a_failed_self_diagnosis_refuses_every_start` | 部分（MAC を外す実の確認なし） | V（設定の変更。区分 6） |
| P5-A | P1・P2 なしでの停止 | `test_wp2_04_p5_docker.py::test_both_down_only_the_supervisor_stops_a_cooperative_program`、8・H と同じ試験、E-5 の独立の停止 | 部分 | V（P2 の停止と DS だけの停止を分けて） |
| P5-B | PID 1 の監督を止められる（保護の根拠にしない） | `::test_item_b_code_inside_can_stop_the_supervisor` | 既存（記録だけ） | V で記録 |
| P5-C | 生存の記録は 1 つ | `test_wp2_04_p5.py::test_item_c_one_liveness_record_overwritten` | 部分（D39 の案の「旧 DB の互換」を確かめる試験の識別は未確定） | L |
| P5-D | P2 の停止中の新しい実行の拒否 | 既存の整理は `test_wp2_02_os_users.py` を挙げるが、P2 の停止中の拒否を直接確かめる関数の識別は未確定 | 部分 | V |
| P5-E | P2 の停止中の Attempt | `test_wp2_04_p5_docker.py::test_item_e_p2_down_the_container_keeps_running_until_p2_is_back` | 部分 | V＋L |
| P5-F | 古い epoch の記録を信じない | `test_wp2_04_p5.py::test_item_f_liveness_records_that_are_not_trusted` | 既存（L） | L |
| P5-G | IPC（UID、ID、重複、古い epoch） | `test_wp2_02_os_users.py::test_p2_refuses_a_peer_that_is_not_p1`、`::test_p1_refuses_a_broker_that_is_not_p2`、`::test_other_users_cannot_reach_the_socket` | 部分（Receipt の重複と古い epoch の実の確認は識別を未確定） | V |
| P5-H | P1 の SIGKILL の後も期限で止まる | `test_items_8_h_a_...`（上と同じ） | 部分 | V |

### 9.3 自己診断：実装の健康の検査 9 と、動的な検査 9（別のもの）

| ID | 要件 | 既存の試験 | 区分 |
|---|---|---|---|
| HC-1〜9 | 実装の 9 個の健康・設定の検査（daemon、API の版、seccomp、userns、no-new-privileges、cgroup の制限、イメージの ID とダイジェスト、管理外の残り、MAC。`WP2-03_DOCKER_SANDBOX.md` 3 章） | `test_e5_conforming_host.py::test_container_profile_passes_all_nine_self_diagnosis_checks`、`::test_container_runs_confined_by_the_approved_mac_profile` | 既存（E-5。userns-remap は有効だった。13 章） |
| DQ-1 | root でない | WP2-03 の 4 章（開発の確認）。関数の識別は未確定 | 部分 |
| DQ-2 | capabilities 0 | 同上 | 部分 |
| DQ-3 | NoNewPrivs 1 | 同上 | 部分 |
| DQ-4 | seccomp 2 と禁止の操作の失敗（`unshare(CLONE_NEWUSER)` などを含む） | 同上。禁止の操作の実の確認の識別は未確定 | 部分 |
| DQ-5 | Docker のソケットがない | `test_e5_conforming_host.py::test_os_p1_reaches_neither_docker_nor_the_supervisor`（P1 の側）。コンテナの中の確認の識別は未確定 | 部分 |
| DQ-6 | ネットワークが none | `test_e5_conforming_host.py::test_container_has_no_network` | 既存（E-5） |
| DQ-7 | pids・memory・workspace の上限が効く | WP2-03 の 4 章（開発）。fork を繰り返す固定のプログラムはない | 部分・**欠落**（fork） |
| DQ-8 | ルートは読みだけ、tmpfs の上限 | WP2-03 の 4 章（開発） | 部分 |
| DQ-9 | ホストのファイルが見えない（合成の目印） | なし | **欠落** |

`PHASE_2_SANDBOX_DESIGN.md` 4.1 の 9 項目（DQ）と、HC の 9 項目は別のものです。両方を要件にします（D39 の案の指摘）。

### 9.4 隔離

| ID | 要件 | 既存の試験 | 区分 |
|---|---|---|---|
| I-1 | P1・P2・DS の UID の分離と到達の制限 | `test_e5_conforming_host.py::test_os_users_p1_p2_and_the_supervisor_are_distinct_and_not_root`、`::test_os_p1_reaches_neither_docker_nor_the_supervisor`、`::test_os_the_supervisor_service_has_no_root_no_capabilities_no_docker`、`test_wp2_02_os_users.py::test_p2_cannot_read_the_journal_or_p1s_key` | 既存（E-5） |
| I-2 | DS の権限と委任の範囲（A1） | `test_e5_a1_feasibility.py`（ファイルの全件）、`test_e5_r03_a1_parent.py` | 既存（E-5） |
| I-3 | カーネルの所属の照合（名前だけで許さない） | `test_e5_r02_cgroup_membership.py`、`test_e5_r03_docker_parent.py` | 既存（E-5） |
| I-4 | 子のプロセスの境界、fork の繰り返しの停止、委任の外へ移せない | なし | **欠落・提案** |
| I-5 | host の PID・IPC・network・mount の不適合の拒否 | `test_wp2_03_docker.py`（設定の違う 7 通りの拒否。関数の識別は未確定） | 部分 |
| ISO-X | 独立の担当による逃げ道の探索（`SG1_AND_SR04_PLAN.md`） | 手順がない | **欠落・提案** |

### 9.5 DS の受入の 6 条件

| ID | 既存の試験 | 区分 | E-6 |
|---|---|---|---|
| DS-1 | E-5 の独立の停止 | 部分（fork の繰り返しと PID 1 の監督の停止がない。J1 は DL-1 待ち） | 提案（fork） |
| DS-2 | `test_e5_conforming_host.py::test_ds_service_abnormal_exit_is_observed`、`::test_ds_service_refuses_new_work_while_down`、`::test_ds_service_starts_a_new_instance`、`::test_ds_service_restores_the_existing_deadlines`、`test_e5_supervisor_crash_cases.py`（2 件） | 既存（E-5） | V で再実行 |
| DS-3 | DS の契約の試験（開発）、P5-6 | 部分 | V（破壊的） |
| DS-4 | `test_e5_a1_feasibility.py`、`test_os_the_supervisor_service_has_no_root_no_capabilities_no_docker` | 既存（E-5） | V |
| DS-5 | `test_d30_01_reservation_kill.py`（14 件）、`test_d32_stop_window.py`（5 件）、`test_d39_r02_lost_target.py`（23 件）、`test_d41_identity_and_unknown_start.py`（24 件） | 部分（偽の cgroup） | FC（V＋root） |
| DS-6 | `test_e5_r03_a1_parent.py::test_the_a1_service_refuses_outside_systemd_and_outside_its_own_cgroup` | 既存（E-5） | V |

### 9.6 S-R04（正と負の場合）

| ID | 要件 | 既存の試験（`test_sr04_*.py`） | 区分 |
|---|---|---|---|
| S-1 | 正：完了した WP-08 の読み取りから入力の束 | `sandbox_io::test_the_bundle_is_built_from_completed_wp08_reads`、`::test_p2_checks_the_staged_bundle`、`docker_io::test_p2_stages_a_checked_bundle_from_the_inbox` | 既存（L・開発の Docker） |
| S-1n | 負：完了していない読み取り、束の不一致 | `::test_a_read_that_did_not_complete_is_refused`、`::test_a_mismatched_bundle_never_reaches_the_sandbox`、`docker_io::test_a_damaged_bundle_refuses_the_prepare`、`residual::test_a_named_input_missing_from_the_inbox_refuses_the_prepare` | 既存 |
| S-2n | 負：リンク・特殊ファイル・逸脱・上限 | `::test_unsafe_paths_are_refused`、`::test_output_limits`、`::test_content_must_match_its_digest` | 既存 |
| S-3 | 別の UID の inbox（0640、承認した群） | `test_d30_04_inbox_permissions.py`（6 件、同じ利用者） | 部分・**実の別 UID は欠落** |
| S-4 | 出力の数・大きさ・digest・終端・ログの上限 | 9.8 | 9.8 |
| S-5 | 正：正式な反映は WP-08 の経路だけ | `::test_nothing_is_written_without_the_wp08_path`、`::test_an_approved_reflection_writes_exactly_the_output`、`docker_io::test_the_whole_path_with_input_goes_through_the_receipt` | 既存 |
| S-5n | 負：承認と違う内容、変わった対象、未読の対象 | `::test_content_that_differs_from_the_approved_change_is_refused`、`::test_a_replace_of_a_file_that_changed_since_the_proposal_is_refused`、`::test_an_unchanged_or_unread_target_is_not_proposed` | 既存 |
| S-6 | 途中の失敗は UNKNOWN と保留、勝手な再試行なし | `::test_a_crash_during_reflection_is_unknown_and_keeps_the_hold`、`residual::test_a_failed_copy_out_is_a_refusal_and_returns_no_outputs`、`::test_a_failed_clean_up_leaves_the_run_unreaped_and_a_retry_completes` | 既存（L）。V は I で再実行 |

### 9.7 回帰・故障・その他

| ID | 要件 | 既存の試験 | 区分 |
|---|---|---|---|
| D29-1 | 主プロセスだけの異常終了でコンテナが止まるか | `test_e5_supervisor_crash_cases.py`（A） | 既存（E-5） |
| D29-2 | journal と DS の記録の時計 | E-5 の証拠の収集（`clocks_at_kill`） | 既存（E-5）。8 章の必須の証拠にする |
| D29-3 | `stopped_by` の文言と journal | `test_d30_05_crash_judge.py` と D36・D37 の判定 | 既存 |
| D30-01 | 予約の段階の停止と拒否 | `test_d30_01_reservation_kill.py`、`test_d32_stop_window.py` | 部分（V の実の予約の停止は**欠落**） |
| D30-02・03 | 試行の枠、最終の検証 | `test_d30_02_trial_slots.py`、`test_d30_03_final_verification.py` | 対象外（純粋な検査。L の回帰だけ） |
| D30-04 | inbox の権限 | S-3 | 部分 |
| D30-05 | A・B の区別 | `test_e5_supervisor_crash_cases.py` | 既存（E-5） |
| D43-E02 | 停止の確認の経路を記録から区別する | なし | **欠落**（4・5 章の L2 の実装が前提） |
| FC-01〜09 | 7.2 | 開発：`test_d39_r02_lost_target.py`、`test_d41_identity_and_unknown_start.py`（偽の cgroup） | 部分（V＋root は**提案**） |
| SV-01〜04 | 7.3 | SV-02・03 は E-5 の A・B。SV-01・04 はなし | 部分・**欠落**（SV-01・04） |
| RS-1 | 予約の段階の拒否と停止 | D30-01 と同じ | 部分 |
| UO-1 | 結果不明、費用の予約の保留、自動の再試行の禁止 | `test_wp2_04_p5.py::test_item4_*`、`::test_item5_*`、`test_sr04_sandbox_io.py::test_a_crash_during_reflection_is_unknown_and_keeps_the_hold`、`test_qr01_reconcile.py` | 部分（実の DS との組み合わせなし） |
| RES-1〜4 | memory 256 MiB、pids 64、CPU 1、tmpfs 16 MiB（`docker_backend.py` の既定） | WP2-03 の 4 章（開発の確認） | 部分（関数の識別は未確定） |
| NV-1 | 実環境が要らない回帰（通常の pytest の全件と、10 章の 388 件） | 通常の pytest | 10 章 |

### 9.8 出力の上限（それぞれ別に）

| ID | 対象 | 今の上限（`d076dcd`） | 既存の試験 | 区分 |
|---|---|---|---|---|
| OL-1 | stdout（Docker のログから読む） | `MAX_OUTPUT_BYTES` 64 KiB。超えたら「切れた」とし、完全な結果にしない | `test_sr04_docker_io_residual.py::test_a_truncated_log_is_never_a_complete_result` | 既存 |
| OL-2 | Docker API の応答 | `docker_api.py` の `MAX_RESPONSE_BYTES` 4 MiB | 上限を直接確かめる試験の識別は見つからない | **欠落（未確認）** |
| OL-3 | 出力のファイル | `IoLimits`：32 ファイル、1 ファイル 16 384 バイト、合計 32 768 バイト（既定） | `test_sr04_sandbox_io.py::test_output_limits`、`::test_outputs_over_p2s_limits_are_not_copied_and_not_run_again`、`docker_io::test_the_output_channel_takes_only_declared_well_formed_files` | 既存 |
| OL-4 | daemon のログ | `deploy/deadline-supervisor/daemon.json.example`：json-file、`max-size` 1m、`max-file` 1（E-5 の準備で設置） | 実際に効いていることを確かめる試験はない | **欠落**（環境の事前の確認 PF-05） |
| OL-5 | 不完全な出力・証拠 | 宣言の不完全、内容の途中の切断、E-5 の証拠の欠損 | `residual::test_an_incomplete_or_damaged_declaration_takes_nothing`、`::test_a_file_cut_inside_its_content_fails_its_digest`、`test_e5_result_checker.py` | 既存 |

## 10. 過去の 388 件の照合

### 10.1 内訳（`D30-environment-388.csv`）

| 分類 | 件数 | 結果の内訳 | 主なファイル |
|---|---|---|---|
| AREA_UNSAFE | 259 | FAILED・ERROR | `test_wp08_*`（156）、`test_wp15_*`（78）、ほかに `test_sr04_sandbox_io.py`・`test_wp12_*`・`test_qr0*`・`test_runtime_service.py` |
| HOME_UNSAFE | 46 | 同上 | `test_wp10_cli*.py`（34）、`test_wp13_integration.py`（11）、`test_wp10_fixes.py`（1） |
| INIT_ASSERT_1_EQ_0 | 83 | 同上 | `test_wp10_fixes.py`（35）、`test_wp12_cli_and_faults.py`（12）、`test_p2_*`・`test_p6_*` |
| 計 | 388 | FAILED 137、ERROR 251 | — |

- 388 件の試験の識別は、すべて `d076dcd` に残っています（ファイルと関数の名前で確認。parameter つきは 127 件）。
- **どれも成功に換算しません。**

### 10.2 照合の結果

1. **どれも Docker・DS・VM を使わない試験です。** E-5 の固定の 41 件とは重なりません。
2. **AREA_UNSAFE の原因の候補：**
   - `file_broker.py` の `_safe_ancestor` は、祖先のディレクトリの所有者が root か自分でなければ拒否します（fail closed）。
   - D30・D39 の審査の環境は、`/` の所有者が UID 65534 でした（両方の報告に記載）。
   - HOME_UNSAFE も、同じ安全な開き方（`open_private_dir`）の拒否です。
   - これは設計どおりの拒否と**整合します**が、各件の原因を個別に証明したものではありません。
3. **INIT_ASSERT_1_EQ_0 の原因は確定していません**（D39 の報告のとおり、分類は個々の根本の原因を示さない）。
4. **扱い：**
   - 388 件を E-6 の場合として**自動では加えません**。
   - 代わりに **NV-1** を E-6 の前の要件とします。適合した非 VM の環境（`/` と祖先が root の所有）で、388 件の識別ごとに成功を JUnit で示します（skip・未実行は不合格）。
   - これは E-6 の VM の事前の確認（PF-12）と同じ環境で行えます。
5. **限界：**
   - CI の `checks` ジョブ（例：D42 の run）は通常の pytest に成功したと記録されています。
   - しかし、388 件の識別ごとの照合は、この session では行っていません。
   - D39 が参照した `D30-failures-all.csv`（389 行）と生のログは、受け取っていません（受け渡しの対象外）。
   - 1 件の INBOX_MODE（D30-04）は 388 件の外で、D31 で修正済みです（S-3）。

### 10.3 D39・D30 の資料と、この計画の対応

| 資料の項目 | この計画 |
|---|---|
| D39 の案の P-5 の 18 項目（C・F を含む） | 9.2 |
| D39 の案の Q1〜Q9 と、9 個の健康の検査の区別 | 9.3（DQ・HC） |
| D39 の案の I1〜I5 | 9.4 |
| D39 の案の DS1〜DS6 | 9.5 |
| D39 の案の S1〜S6、R1〜R9 | 9.6・9.7・7 章 |
| D39 の案の「E-5 互換の判定と、設計の期限の達成を別の列で判定」 | 8.2 の J1・J3 |
| D39 の案の「製品の RestartSec=1 と E-5 の 3 を分けて記録」 | 7.3 |
| D39 の案の CPU の最小の公開の証拠 | 6.2（trace の完全性） |
| D30 の再整理版の U1〜U8 | SV-02・03（U1・U2）、FC-07・SV-01（U3・U4）、FC-01〜03（U5）、FC-06（U6）、6 章・8 章（U7）、OL-5（U8） |
| D39 の報告の D39-R01〜R03 | D40・D41 で修正。その後の独立の判定の資料（D54）は受け取っていないので、ここでは解消を判定しない |

## 11. 環境と費用

### 11.1 事前の確認（必須。破壊しない。承認の区分 5）

| ID | 確認 |
|---|---|
| PF-01 | OS・カーネルの版。必要な tracepoint の有無と `format`（6.2） |
| PF-02 | cgroup v2 だけ。委任の部分木、`cgroup.kill` があること、cgroup の識別（inode）が安定していること |
| PF-03 | systemd の版。unit の有効な設定（KillMode、KillSignal、TimeoutStopSec、Restart、**RestartSec=1**、WatchdogSec、Delegate、NotifyAccess）、`InvocationID` が DS に渡ること |
| PF-04 | AppArmor の enforcing と、承認したプロファイルの読み込み |
| PF-05 | Docker の固定の版。`daemon.json` の有効な値（`userns-remap`、cgroupfs の driver、no-new-privileges、icc false、ログの json-file・max-size・max-file）。`SecurityOptions` に userns があること |
| PF-06 | **userns-remap と A1 の両立：** 予約 → `CgroupParent` → コンテナの cgroup が親の下にある、所属の照合、親の所有者が DS の UID のまま。E-5 の runner では両立を観測した（13 章）が、E-6 の VM で改めて確かめる |
| PF-07 | 権限：UID の分離と非 root、DS の capabilities なし、P1 から Docker のソケットに届かない。root は試験の担当の管理用のアカウントだけで、使用を記録 |
| PF-08 | ホストの側のネットワークの隔離：外への通信の遮断（事業者・ホストの firewall）。確認は試験用の宛先だけで行い、公開のネットワークは使わない |
| PF-09 | 資源の上限（VM と試験ごと）、時間の上限 |
| PF-10 | 証拠の取り出し（読むだけの取得、manifest とハッシュ）。保管の場所の承認（D48・D55-A3 の例外は E-6 の証拠を含まない） |
| PF-11 | 後始末の手順と、その確認（VM・ディスク・snapshot・IP、課金の停止） |
| PF-12 | 非 VM の回帰の環境の適合（`/` と祖先が root の所有。NV-1） |

### 11.2 環境の比較

| 案 | 長所 | 短所・未確認 |
|---|---|---|
| 使い捨てのクラウドの VM | 開発の環境と分離。毎回作り直せる。独立の担当が作り、壊せる | 費用がかかる（単価は未確認）。外への通信の遮断を事業者の側でも確かめる |
| 適切に隔離したオーナーの手元の VM | 追加のインフラの費用が 0 になりうる | 手元の機械の有無・性能は未確認。オーナーの他のデータ・ネットワークからの隔離の設計が要る。独立の担当が触れるかも未確認 |
| GitHub の hosted runner | E-5 と同じ。互換の確認の補助 | E-6 の条件（独立の担当、外への通信の遮断、root の故障の注入の記録）に適合しない |

**インフラの用意は承認されていません。** 次の事項は、それぞれ別の承認が要ります：
- 現在の価格
- 総額の上限
- 月の上限
- VM の最長の存続の期間
- E-6 の証拠の保管

実モデルの API の費用は 0 です（D1）。

## 12. R07：承認の境界と、実装の順序

### 12.1 承認の 8 区分

| 区分 | 内容 | 承認 |
|---|---|---|
| 1 | 製品と試験のコードの実装（L1 を変えないもの） | オーナー |
| 2 | 観測の変更（L2：4・5・6 章の記録の項目） | オーナー（区分 1 と別に明示） |
| 3 | 安全の意味の変更（SC-1、SC-2、DL-1 に伴う変更） | オーナー（影響を示したうえで、1 件ずつ） |
| 4 | 環境の用意と費用 | オーナー（価格・上限・期間を含む） |
| 5 | 破壊しない事前の確認（PF-01〜12） | オーナー |
| 6 | 破壊的な試験（故障の注入、時計の変更、資源の枯渇、MAC を外す） | オーナー（実行の承認に含め、明示） |
| 7 | E-6 の正式な実行 | オーナー（回数と範囲） |
| 8 | 証拠の保管と最終の受入 | オーナー（独立の照合の後） |

### 12.2 バッチと依存（D53 の 9 章を置き換える案）

| バッチ | 内容 | 区分 | 依存 |
|---|---|---|---|
| B0 | この訂正の Codex による限定の再審査 | — | — |
| B1 | オーナーの判断：<br>- 訂正の受入<br>- DL-1<br>- SC-1・SC-2 の採否<br>- RestartSec の主の値<br>- E-6 の担当 | — | B0 |
| B2 | 試験のコード（再利用の部品と新しい試験）の実装 | 1 | B1 |
| B3 | 観測の記録（basis・closure_basis・removal）の実装 | 2 | B1 |
| B3S | 承認された安全の意味の変更だけ（なければ空） | 3 | B1 |
| B4 | 開発の環境での確認（偽の cgroup、破壊しない試験）。**これは E-6 の結果ではない** | — | B2・B3・B3S |
| B5 | 実装の独立の審査（Codex） | — | B4 |
| B6 | 環境の用意（VM の作成）と費用 | 4 | B1（費用の承認）。作成は B5 の後 |
| B7 | 事前の確認（PF-01〜12） | 5 | B5・B6 |
| B8 | E-6 の確認の一覧と合格の基準の固定（担当とオーナー。結果の前） | — | B7 |
| B9 | E-6 の正式な実行（破壊的な試験は、この承認の後だけ） | 6・7 | B8 |
| B10 | 証拠の保管、独立の照合、オーナーの最終の受入 | 8 | B9 |

**故障の注入は、B9 の明示の承認の前には行いません。**

## 13. D53 と既存の整理からの訂正の一覧

| 記述 | 訂正 |
|---|---|
| D53 の 4.2：一律の生存の veto | 撤回（4.5） |
| D53 の 4.2：`recorded_processes_ended` を値とした | 補助の証拠に変更（4.3） |
| D53 の 4.3：すべての項目を必須 | 条件つきに変更（5.2） |
| D53 の 4.4：`removed_by_other` | `actor_unknown` に変更（6.1） |
| D53 の 5.2：FC-01〜09 の期待する動作（特に FC-04） | 7.2 に置き換え |
| D53 の 6 章：RestartSec を未決定とした | `RestartSec=1` を主に推奨、3 は互換の場合（7.3） |
| D53 の 7 章：対応表 | 9 章に置き換え |
| D53 の 8.1・8.2、`E6_EXECUTION_PLAN_DRAFT.md` の 2.2：「E-5 の runner は userns-remap ではない」「userns-remap と A1 の両立は未確認」 | **事実と違う。** E-5 の準備（`tools/e5/setup_host.sh`）は `userns-remap: default` を含む `daemon.json` を置き、E-5 の記録（例：run `46190511330`・`46272039292` の報告）と D42 の成果物の Docker の記録は、`SecurityOptions` に `name=userns` を示す。E-5 の runner では A1 と userns-remap が両立した。E-6 の VM では PF-05・PF-06 で改めて確かめる |
| D53 の 9 章：バッチ | 12 章に置き換え |

## 14. 残る止まっている事項

1. D54 の審査の報告そのものは受け取っていません。指摘ごとの本文との照合はできません。
2. D30 の逐語の原文は手に入りません。
3. DL-1（「DS の周期」の解釈）はオーナーの判断待ちです。J1 の基準は固定しません。
4. 9 章で「識別は未確定」とした試験は、B0 か B2 で確定します。
5. 対象のカーネルでの tracepoint の意味（cgroup の id と inode、common_pid）は未確認です。
6. 388 件の識別ごとの成功の証拠はありません（NV-1）。
7. 試験の数、合格の基準の数値、費用は固定していません。

## 15. この作業でしていないこと（D55-B）

次のことは行っていません：
- 製品・試験・workflow の変更
- CI の実行
- E-5 の再実行
- E-6 の実装と実行
- VM の用意
- 故障の注入
- 新しい依存関係
- 実モデルの API
- 費用
- holdout・validation への接続
- 証拠のリポジトリの変更
- main・Phase 1 の変更
- merge・rebase・force-push

取得した資料の中の script は実行していません。D42 の成果物は、Docker の設定の記録を読むためだけに開きました（作業用の領域で、変更なし）。
