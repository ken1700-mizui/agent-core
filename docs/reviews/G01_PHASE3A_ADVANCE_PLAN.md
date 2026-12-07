# G01 Phase 3A の先行開発の計画書（pre-3a）

> 文書の状態：**DRAFT**（2026-12-07）。書いたのは Claude Code ⑤（pre-3a、Phase 3A の先行開発）。この文書は計画だけで、コードは書いていない。
> 枝：`dev/pre-3a`（A `impl/phase-2-evaluation` の `68d2f72` から作成）。この枝の中身は本番の枝に入れない。Phase 3A の開始の条件（Phase 2 の完了）を満たした後に、① が取り込む。
> 表記：**【確認】** はこの session でファイルや grep や試験の実行で確かめた事実。**【推測】** は確かめていない見込み。何も付けていない文は、計画としての提案である。

## 1. 要約

- ROADMAP 0.2 の 9 機能と、Phase 3A の「実装の範囲」の 8 項目、3A のゲートの追加の項目（月の境、管理用の通信、失効の 2 段階）を、A の `68d2f72` の実装と突き合わせた（3 章）。
- **今の A に「有る」ものは無い。** 「一部」が 7（SAG、Run の予算の記録、古い状態の復活の防止、結果不明の操作、構成の固定、Process Supervisor、状態遷移と台帳の試験）。ほかは「無い」【確認】（根拠は各行）。
- **今すぐ偽物（Fake）で作れるもの**：独立した予算の台帳（Spend Ledger）の中心の論理、SpendApproval と RunPlanBinding、月の境の規則、Egress Gateway の論理（封をしたリクエスト、組み立て、送信先の登録と EgressCheck、最終の検査、送信の関門、Lease、`REQUEST_SENT_POSSIBLY`）、管理用の通信の契約、SAG の検査の論理と `live_smoke` の強制、失効の 2 段階の判定、証人との照合の規則。どれも**新しいファイルだけ**で作り、既存のファイルを変えない。
- **後でないと作れないもの**：暗号化と鍵の管理（依存の追加の承認が要る）、LiveProvider の L1（I10 の今の文言が経路の存在を禁じる。オーナーの承認が要る）、評価の対象の構成の固定（Phase 2 の完了が前提）、OS のレベルの隔離と Supervisor による停止・遮断の実の試験（root と実の環境が要る。印 privileged・e6 の範囲）、評価の側の環境（別のホストか VM）、既存の経路（pipeline・ledger・recovery・service）への配線（④・① の作業と同じファイル）。
- **ぶつかる所**：④ の C02 の予算の直し（`sqlite_ledger.py`・`experiment_budget.py`・`sqlite_home_chain.py`・`experiment_home.py` ほか）と、① の `src/agent_core_broker/`・`tests/support/e6_*.py`。避け方は「新しいファイルだけ」「既存の型を変えない」「配線は取り込みの後」（5 章）。
- **作る順番の案**：G02 Spend Ledger の中心 → G03 SpendApproval と RunPlanBinding → G04 月の境 → G05 Gateway の要求の形と検査 → G06 送信の関門 → G07 管理用の通信 → G08 SAG の検査と `live_smoke` → G09 失効の 2 段階と証人の照合（6 章）。

## 2. 読んだもの

| 文書 | 場所 | 読んだ所 |
|---|---|---|
| 引き継ぎ文 | agent-core-evidence `claude/handoff-main-dev-20261207`（`194ef3b`）`handoff/HANDOFF.md`、`handoff/scripts/` | 全部（環境の作り方、走らせ方） |
| ROADMAP | `docs/design/phase-0/ROADMAP.md` | 0.1、0.2、Phase 2、3A、3B |
| 設計 E | `docs/design/phase-0/E_INTEGRATION.md` | 3、4、21.3〜21.4、24、30〜31、34〜42 章 |
| 設計 C2 | `docs/design/phase-0/C2_DATA_SECURITY.md` | 4、5、6、10、12、14 章 |
| 設計 C1 | `docs/design/phase-0/C1_SAFETY.md` | 12 章（12.1・12.2） |
| 設計 A | `docs/design/phase-0/A_RUNTIME.md` | I10 の行 |
| 進捗 | `docs/STATUS.md` | 1 章（今の段階、次の作業、禁止事項）、追跡の行（P113-I3、C02） |
| オーナーの決定 | `docs/decisions/OWNER_DECISIONS.md` | D1、D2、D8、D14（D5 は無い【確認】） |
| 残る課題 | `docs/design/phase-0/RESOLUTION_MATRIX.md` | A-P3〜A-P5、9 章の「実API を使う前に必要」、F01〜F05 |
| C02 の夜間の監査 | agent-core-evidence `claude/agent-core-overnight-audit-2tye3n` の束の `FINDINGS_INDEX.md`、`reports/T03.md`・`T04.md`・`T08.md` | T03-F1、T04-F1、T04-F2、T08-F2 の行と、出てくるファイルの名 |
| 開発の決まり | `AGENTS.md` | 3〜5 章（依存、有料 API、subagent の禁止） |

## 3. 機能ごとの状態（A `68d2f72`）

状態は「有る／一部／無い」。「作れる時期」は「今（Fake）」「後」のどちらか。手戻りの危険は「低／中／高」。

### 3.1 ROADMAP 0.2（実API を使う前に必要な安全の機能、F02）

| # | 機能 | 設計の参照 | A の状態と根拠 | 何に依るか | 作れる時期 | 手戻りの危険 |
|---|---|---|---|---|---|---|
| 0.2-1 | 機密の保存の認可（SAG） | C2 4.1〜4.5、E 36（`live_smoke`） | **一部**。`src/agent_core/safety/sag.py` の `admit_synthetic` は、固定した合成の出どころとラベル `synthetic` だけを許す。docstring に「credential scanning, encryption, lineage records and the full SAG」は未実装とある【確認】。監査の経路（C2 4.5）は `src/agent_core/observability/audit.py` に最小の形がある【確認】。`canary` の検査は src に無い【確認】 | 分類のラベル（C2 3）、保存先の規則（C2 4.2）、暗号化（0.2-2） | **検査の論理は今**（認証情報の pattern・登録したハッシュ・canary・エントロピー、保存先とラベルの照合、4.3 の順序の判定、`live_smoke` の本文の拒否）。**配線は後**（`store()` の入口を journal・results の adapter に通すと既存のファイルに触る） | 中（入口の形は配線の時に決まる） |
| 0.2-2 | 実データの暗号化と鍵の管理 | C2 6、E 20 | **無い**。`encrypt` などの語は `sag.py` の「未実装」の docstring だけ【確認】。依存は `pydantic` だけ（`pyproject.toml`）で、AEAD と Ed25519 の部品が無い【確認】 | 暗号の依存の追加（AGENTS 3.3・4.7、C2 6.1「独自の方式は作らない」）、KEK の置き場の決定（C2 6.2） | **後**（依存の承認の後）。`live_smoke` だけなら 3B の後でもよい（ROADMAP 0.2） | 中 |
| 0.2-3 | リクエストと応答の保護 | C2 4.3、5.1〜5.6 | **無い**。`data_policy`・`CanonicalRequest`・Final Egress Inspector・Gateway は src に無い【確認】。`request_hash`（`src/agent_core/types/model.py`）は鍵の無い SHA-256 で、C2 6.2 の HMAC ではない【確認】 | Egress Gateway（3.2-d）、`request_hash` の HMAC の鍵（C2 6.2） | **今**（送信先の登録と `data_policy`、EgressCheck、CanonicalRequest、決定的な HTTP/1.1 の組み立て、ヘッダーとパスの拒否、canary の検査。どれも純粋な論理） | 低〜中 |
| 0.2-4 | Run の単位の、独立した耐久性のある予算の記録 | E 34、E.Z27・E.Z37 | **一部**。Journal の中の予算の台帳（`src/agent_core/adapters/sqlite_ledger.py`、範囲 `RUN` など。`src/agent_core/types/cost.py` の `BudgetScopeType`、`OVERRUN`）と、実験のホームの連鎖（`src/agent_core/adapters/sqlite_home_chain.py`、docstring に「no independent witness until Phase 3A」）がある【確認】。**独立した台帳**（`ENVELOPE_OPEN/CLOSE`・`ALLOCATE`・`CHARGE`・`RELEASE`、`seq` と `prev_hash`、条件付きの追記、月額の上限）は無い（`ENVELOPE`・`monthly_cap` の grep は 0）【確認】 | 条件付きの追記ができる保存先（E 34.3、EXT）、署名の方式（E 34.1「P1 の鍵で署名」）、管理用の通信（E 41） | **今**（記録の型、月の使用額の計算、解放の決まり、二重の適用の防止、条件付きの追記の契約、書き込みの失敗の扱い（34.5）、部分的な Run（34.6）。保存先は Fake） | 中（④ の直しと概念が重なる。5 章） |
| 0.2-5 | SpendApproval と RunPlanBinding の強制 | E 4.5、30.2、E.Z30 | **無い**。`src/agent_core/safety/approval.py` の docstring に「ScopedApproval and SpendApproval are not implemented」【確認】。`RunPlanBinding`・`approval_epoch` の grep は 0【確認】。`ExactApproval` は有る【確認】 | D5 の採否（オーナー、E 31.3）。予約の時の検査は Cost Engine（`sqlite_ledger.py`）に入る | **型と検査と Fake の結び付けの保管は今**。**予約への配線は後** | 低〜中（D5 の文言で項目が変わりうる） |
| 0.2-6 | 古い権限、予算、承認の復活の防止 | E 21.3（R3・R6・R7・R11）、21.4、E.Z23・E.Z28 | **一部**。Journal を開くと新しい `owner_epoch` になり、前の持ち主の未使用の Permit と Receipt を失効させる（`src/agent_core/runtime/recovery.py` の docstring、`sqlite_ledger.py` の `revoke_stale`）【確認】。`Receipt` は `owner_epoch` と `revocation_gen` を持つ（`src/agent_core/types/safety.py`）【確認】。**証人（21.4 の単調な記録）、`approval_epoch`、`policy_version` の照合、`cost_checkpoint`、復元の手順 R0〜R12** は無い（grep 0）【確認】 | 0.2-4、0.2-5、証人の置き場所（E 17.2、オーナーの判断）、バックアップ（E 21、ROADMAP では Phase 4） | **証人の port と Fake、照合の規則（単調な seq、証人を正とする）、復元の関門の判定は今**。**journal の open・recovery への配線は後** | 中〜高（バックアップの設計が Phase 4 にあり、3A の試験の範囲の線引きが要る） |
| 0.2-7 | 結果が分からない操作の管理 | E 3、35、30.3、E.Z32・E.Z39 | **一部**。合成の実行の関門（`src/agent_core/runtime/execution_gate.py`）が `DISPATCH_AUTHORIZED`・`DISPATCH_STARTED`・`OUTCOME_UNKNOWN`・`ABORTED_BEFORE_DISPATCH` を扱い、復旧は `OUTCOME_UNKNOWN` を保守的に扱い、hold を残す（`recovery.py`、`sqlite_ledger.py`）【確認】。**外部通信の段階（X0〜X4）、`REQUEST_SENT_POSSIBLY`、失効の後に接続を閉じること（35.3）、再開ごとの確かめ直し（35.4）、`verified_retry_safe`** は無い（grep 0）【確認】 | Egress Gateway（3.2-d） | **今**（Gateway の送信の関門の中で、偽の transport を使う） | 低〜中 |
| 0.2-8 | 必要な復元の試験 | E 24（「使用済みの予算の復活」「古い承認と Permit の復活」「外部操作の重複した実行」の行） | **無い**（復元の仕組みが無い）【確認】 | 0.2-4〜0.2-7 | **Fake の範囲の試験は、それぞれの G の中で今**。**実の復元（バックアップから戻す）は後** | 中 |
| 0.2-9 | 評価の環境の分離 | C2 10、10.1 | **無い**（別のホストか VM が要る）【確認：src に評価の側の構成要素は無い】 | 外部の VM（今は禁止）、Phase 2 の評価の基盤 | **後**（3C の前） | — |

### 3.2 Phase 3A の「実装の範囲」（0.2 以外）

| # | 項目 | 設計の参照 | A の状態と根拠 | 何に依るか | 作れる時期 | 手戻りの危険 |
|---|---|---|---|---|---|---|
| 3A-a | 評価の対象の構成の固定 | ROADMAP 0.1、E.Z41 | **一部**。`config_hash` は `src/agent_core/types/evaluation.py`・`types/provenance.py`・`adapters/sqlite_results.py` に有る【確認】。固定する対象（コーディングエージェント v1 と Baseline B）が未完成（Batch 3 の WP2-09・10・12〜15 は禁止のまま。`docs/STATUS.md` 1 章）【確認】 | Phase 2 の完了（SG-1、WP2-13 など） | **後** | 高（対象が未完成） |
| 3A-b | LiveProvider の L1 | E 31、A の I10 | **無い**。`src/agent_core/types/profile.py` は「no LiveProvider and no Gateway」【確認】。import-linter の契約が `agent_core`・`agent_core_cli` に network と provider SDK を禁じる（`pyproject.toml`）【確認】。**A の I10 の今の文言は「Phase 3B のゲートを通るまで、LiveProvider に到達する経路（コード・認証情報・通信許可）が存在しない」で、書き換えの案（E 31.3）はオーナーの承認待ち**【確認】。E 31.3 は「承認されるまでは、今の D1 の補足と I10 を、より厳しい側として守る」とする【確認】 | I10・D1 の補足・D5 の承認、A-P3・A-P4（外部の仕様）、Gateway（3A-c） | **後**（オーナーの承認の後。8 章の判断 1） | 中 |
| 3A-c | Egress Gateway（封をしたリクエスト、30.3 の段階、送信の関門、`revocation_gen`、送信の Lease） | E 3.2、30.3、35、C2 5.4〜5.6 | **無い**（P3 の package が無い。src には `agent_core`・`agent_core_broker`・`agent_core_cli`・`agent_core_supervisor` だけ）【確認】。P1 の側の `revocation_gen` と `pep_instance_id`、Receipt の CAS の考え方は合成の関門に有る（`execution_gate.py`、`types/safety.py` の `ReceiptState`：`ISSUED/CLAIMED/USED/REVOKED/NOT_DISPATCHED`）【確認】。送信の Lease は無い（grep 0）【確認】 | 新しい package と import-linter の契約（`pyproject.toml`） | **今**（偽の transport。実の socket は使わない） | 中 |
| 3A-d | Process Supervisor による停止とファイアウォール | E 30.1（(b)・(c)）、E.Z29 | **一部**。Deadline Supervisor（`src/agent_core_supervisor/`、登録した cgroup を kill する。docstring）は有る【確認】。PEP の停止の確認と、P3 の OS ユーザーの外への通信の遮断は無い【確認：該当の語の grep 0】 | root、systemd、nftables などの実の環境（印 privileged・e6 の範囲）、PEP（3A-c） | **判定の論理（(a)・(b)・(c) のどれかの証拠で ENFORCED にする）は今**。**OS の強制の実の試験は後** | 中 |
| 3A-e | OS のレベルの隔離（rootless の Docker、名前空間か firewall） | C2 5.5、C1 12.2 | **無い**（Phase 2 は論理の分離。C2 5.5 の表の「Phase 1〜2」の欄）【確認：設計】。実装の有無は grep で見つけていない | 実の環境、root（禁止の範囲） | **後** | 中 |
| 3A-f | SAG と送信の認可 | C2 4、5.2 | 0.2-1・0.2-3 と同じ | — | 0.2-1・0.2-3 と同じ | — |
| 3A-g | 評価の側の環境 | C2 10.1 | 0.2-9 と同じ | — | **後** | — |

### 3.3 Phase 3A のゲートで足された項目

| # | 項目 | 設計の参照 | A の状態と根拠 | 何に依るか | 作れる時期 | 手戻りの危険 |
|---|---|---|---|---|---|---|
| G-1 | 月の境（AUDIT-02） | E 39、E.Z44 | **無い**。期間は合成の `synthetic-YYYY-MM` だけで、`types/cost.py` に「Real calendar months and time zones are AUDIT-02 (E 39) and are not used in Phase 1」【確認】 | 予算の管理のタイムゾーン（オーナーの承認待ち、E 39.1）、余裕の値（30 分、PROVISIONAL） | **今**（タイムゾーンと余裕は引数にし、決まるまでは「早いほうの境」の規則で試す） | 低 |
| G-2 | 管理用の通信（AUDIT-04） | E 41、E.Z46 | **無い**（`LEDGER_APPEND`・`ledger_admin` の grep 0）【確認】 | 0.2-4、Gateway（3A-c）、`SO_PEERCRED` の IPC（P2 の broker に例がある） | **今**（メッセージの型、上限、冪等性、応答の消失と読み直し、Agent の経路から作れないことの import の契約。保存先は Fake） | 中 |
| G-3 | 失効の 2 段階（`REVOCATION_RECORDED` → `REVOCATION_ENFORCED`） | E 3.3、30.1、E.Z29 | **無い**（両方の語の grep 0）【確認】。`revocation_gen` を上げる `_bump` は `sqlite_ledger.py` に有る【確認】 | PEP（3A-c）、Supervisor（3A-d） | **判定の論理は今**。**P1 の journal・ledger への配線は後** | 中 |
| G-4 | 状態遷移と費用の台帳の試験（E 3・4） | ROADMAP 3A の Technical Gate | **一部**（合成の範囲で試験が多くある【確認：`tests/unit/test_budget_ledger.py` ほか】）。外部通信の状態は無い | 3A-c | G06 の中で | — |

## 4. 今すぐ作れるか、後か（まとめ）

| 区分 | 項目 |
|---|---|
| **今（Fake、新しいファイルだけ）** | 0.2-3、0.2-4 の中心、0.2-5 の型と検査、0.2-7 の Gateway の側、G-1、G-2、3A-c、0.2-1 の検査の論理、G-3・3A-d・0.2-6 の判定の論理 |
| **後：Phase 2 の残りの後** | 3A-a（SG-1、Batch 3、WP2-13 の後） |
| **後：Phase 3A の開始の後（取り込みと配線）** | 0.2-1・0.2-4・0.2-5・0.2-6・G-3 の、既存の pipeline・ledger・journal・recovery・service への配線（④ の直しが A に入った後） |
| **後：オーナーの判断の後** | 0.2-2（暗号の依存）、3A-b（I10・D1 の補足・D5、A-P3・A-P4）、0.2-4 の外部の保存先（EXT）と署名の方式、G-1 のタイムゾーン |
| **後：実の環境の後** | 3A-d・3A-e の OS の強制の試験、0.2-9・3A-g（VM）、0.2-8 の実の復元 |

## 5. 他の係とぶつかる所と、避け方

### 5.1 ④（`dev/post-sg1`、C02 の予算の超過の直し）

- `dev/post-sg1` は、この session の `git ls-remote` ではまだ無い【確認、2026-12-07】。触るファイルは、C02 の報告に出てくるファイルから見込んだ【推測】：

| 指摘 | C02 の報告に出てくるファイル【確認：報告の本文】 | ④ が変える見込み【推測】 |
|---|---|---|
| T03-F1（予約を超えた既知の下限が上限に数えられない） | `adapters/sqlite_ledger.py`（830〜842 行）、`cost/rules.py`、`ports/ledger.py`、`types/ledger.py`、`runtime/execution_gate.py`、`runtime/experiment_budget.py`、`runtime/pipeline.py` | `sqlite_ledger.py` の usage の報告と OVERRUN、`cost/rules.py` |
| T04-F1（実験の停止がホームごと） | `runtime/experiment_budget.py`（280〜325、463〜509 行）、`adapters/experiment_home.py`、`adapters/sqlite_home_chain.py`、`types/experiment_budget.py`、`ports/experiment.py` | `experiment_budget.py`、`sqlite_home_chain.py`、`types/experiment_budget.py` |
| T04-F2（閉じる時に既知の下限でなく hold を運ぶ） | 同上 | 同上 |
| T08-F2（ホームの連鎖の MAC が鍵の列を含まない） | `adapters/sqlite_home_chain.py`（142〜152 行）、`runtime/experiment_budget.py`（126〜132 行） | `sqlite_home_chain.py` の MAC と保存の形式 |
| WP2-08 | `docs/design/phase-2/WP2-08_COST_ENGINE.md` と上のファイル | 同上と文書 |

- **避け方**
  1. G02〜G09 は、**新しいファイルだけ**を足す。次の既存のファイルは変えない：`adapters/sqlite_ledger.py`、`adapters/sqlite_home_chain.py`、`adapters/experiment_home.py`、`runtime/experiment_budget.py`、`runtime/pipeline.py`、`runtime/execution_gate.py`、`runtime/agent_loop.py`、`runtime/recovery.py`、`runtime/service.py`、`cost/rules.py`、`ports/ledger.py`、`ports/experiment.py`、`types/ledger.py`、`types/cost.py`、`types/experiment_budget.py`、`types/safety.py`。
  2. 新しい型は新しいファイルに置く（例：`types/spend.py`）。既存の型（`BudgetScopeType`、`ReservationState`、`Receipt` など）に値を足さない。要る時は 8 章に「取り込みの時の変更」として書き、取り込みの時に ① が足す。
  3. 「Run の単位の予算の記録」（0.2-4）は、Journal の中の台帳（④ が直す）とは**別の、独立した台帳**として作る（E 34 の Spend Ledger）。Journal の台帳の `RUN` の範囲には触れない。二つの台帳の突き合わせ（`CHARGE` の値を Journal の台帳の確定した額から作る所）は、④ の直しが A に入った後の配線で作る。
  4. 意味の上のずれを避ける：④ の T03-F1 の直し（予約を超えた既知の下限を上限に数え、OVERRUN にする）と、Spend Ledger の `CHARGE`（`actual_confirmed`・`pending_unknown`）・`RELEASE` の決まり（E 34.2）は、同じ考え（使った額と未確定の額は解放で消えない）である。G02 の試験に「予約を超えた額は、解放されず、月の使用額に数えられる」を入れる。④ の直しの方針と食い違えば、止めて報告する。
  5. `pyproject.toml`（import-linter の契約）は ① と ④ も変えうる共通のファイル。G05 で新しい package を足す時だけ、契約の節の末尾に新しい契約を足す（既存の契約の行は変えない）。取り込みの時の衝突は、足した行を足し直すだけで済む形にする。
  6. ④ の枝が作られたら、各 G の始めに `git ls-remote` で先頭を見て、触るファイルの重なりを `git diff --stat` で確かめ、報告に書く。

### 5.2 ①（A `impl/phase-2-evaluation`、`src/agent_core_broker/`、`tests/support/e6_*.py`）

- ① は D120 で ② の判定器を A・B に取り込む（`docs/STATUS.md` の次の作業）【確認】。P2 の broker（`src/agent_core_broker/`）と `tests/support/e6_*.py`、C6-A の試作（`tests/prototypes/c6_foundation/`）を変えうる。
- **避け方**
  1. `src/agent_core_broker/`、`src/agent_core_supervisor/`、`tests/support/`、`tests/prototypes/c6_foundation/` は変えない（読むだけ）。G07 の `SO_PEERCRED` の IPC は、broker の実装を写さず、新しい package の中に作る（共通の部品にまとめるのは取り込みの時に決める。8 章）。
  2. `docs/STATUS.md` は変えない（STATUS は A と B の進捗の正本で、① が書く）。pre-3a の進捗は `docs/reviews/G*.md` に書く。
  3. 守るクラスの AST の比べ（`ast_protected.py`、11 SAME）と、`tests/support/e6_*.py`・`tests/prototypes/c6_foundation/` の差分なしを、各 G の受入の基準に入れる。
  4. P113-I3（C1_SAFETY 8.5 の既定の除外。Phase 3A の前に直す）は ① の追跡の行にある。pre-3a では扱わない。

### 5.3 取り込みの時の形

- `dev/pre-3a` は A の `68d2f72` から分かれている。取り込みは、新しいファイルの commit を A の上に cherry-pick する形を見込む【推測】。そのため、各 G は「新しいファイルの commit」と「文書の commit」を分け、既存のファイルの変更（`pyproject.toml` の契約の追加）は別の commit にする。

## 6. 作る順番の案と、作業の分け方

### 6.1 順番の理由

1. 0.2 の表で最も多くの項目が依るのは、独立した予算の記録（0.2-4）と承認（0.2-5）である（E 36 の `live_smoke` でも省かない、と書かれている）。そこで G02・G03 を先にする。
2. 月の境（G04）は G02 の `ALLOCATE` の条件に入るので、その次にする。
3. Gateway（G05・G06）は 0.2-3・0.2-7・3A-c をまとめて満たす。G06 の送信の関門は G03 の承認の期限と、G05 の封をしたリクエストを使う。
4. 管理用の通信（G07）は G02 の台帳と G05・G06 の package を使う。
5. SAG（G08）は Gateway の要求の記録の順序（C2 4.3）と `live_smoke`（E 36）に関わるので、G05 の後にする。
6. 失効の 2 段階と証人の照合（G09）は、G06 の PEP の ack と G02 の台帳の `seq` を使うので最後にする。

### 6.2 作業の一覧

大きさは、A の Phase 2 の WP の 1.0（`PHASE_2_IMPLEMENTATION_PLAN.md` 4 章の目安）と比べた見込み【推測】。

| G | 内容 | 設計 | 足すファイル（案） | 大きさ | 試験の方針 | 受入の基準の案 |
|---|---|---|---|---|---|---|
| **G02** | Spend Ledger の中心：記録の型（`ENVELOPE_OPEN/CLOSE`、`ALLOCATE`、`CHARGE`、`RELEASE`）、`seq` と `prev_hash` の連鎖、月の使用額（34.2）、解放の上限、冪等の鍵、二重の適用の拒否、条件付きの追記の port と Fake、書き込みの失敗と不明の扱い（34.5）、部分的な Run の扱い（34.6）、封筒の移し替え（34.4） | E 34、E.Z27・E.Z28・E.Z37 | `src/agent_core/types/spend.py`、`src/agent_core/ports/spend_ledger.py`、`src/agent_core/cost/spend_ledger.py`、`tests/unit/test_g02_spend_ledger.py`、Fake は `tests/` の中 | 1.0 | 性質の試験（台帳の不変条件：月の使用額 ≤ 上限、解放 ≤ `amount_max − 請求の累計`、同じ `release_id` は 1 回）、競合（同じ `expected_head_seq` で 2 つの `ALLOCATE`）、応答の消失の後の読み直し、整数の上限（E 4.3） | 両 UID で全部が通る。変異の試験で生き残り 0（等価は理由を書く）。既存のファイルの差分 0（5.1 の一覧）。import-linter・ruff・mypy・秘密の検査が通る |
| **G03** | SpendApproval と RunPlanBinding：型、Run の計画の検査（`run_plans` に載っていない Run は拒否）、結び付けの状態（`AVAILABLE/BOUND/CONSUMED/VOID`）、`run_plan_id`・`run_id` の一意、`environment_id`・`site_id`・`approval_epoch` の照合、再開・新しい Run・再試行の区別 | E 4.5、30.2、E.Z30 | `src/agent_core/types/spend_approval.py`、`src/agent_core/safety/spend_approval.py`、`tests/unit/test_g03_*.py` | 0.8 | 拒否の表（30.2 の「違いを分ける」）の各行、期限の境目、`approval_epoch` の更新の後の拒否、G02 の `ALLOCATE` と 1 対 1 | G02 と同じ。加えて D5 の文案（E 31.3）と項目が一致することを文書で突き合わせる |
| **G04** | 月の境：予算の月（タイムゾーンは引数。決まるまでは UTC と管理のタイムゾーンの早いほう）、呼び出しを始めてよい条件（今 ＋ 最大の時間 ＋ 余裕 < 境）、またいだ呼び出しを両方の月に数える、次の月に続ける時の新しい Run・承認・`ALLOCATE` | E 39、E.Z44 | `src/agent_core/cost/budget_month.py`、`tests/unit/test_g04_*.py` | 0.5 | 境の直前・ちょうど・直後、閏年、タイムゾーンの差で月が違う場合、両方の月に数えた額が照合まで解放されない | G02 と同じ。時計は注入（実の時刻を読まない） |
| **G05** | Gateway の要求の形と検査：新しい package（案 `agent_core_gateway`）、送信先の登録と `data_policy`（`unverified` には `public` だけ）、EgressCheck（C2 5.2）、CanonicalRequest、決定的な HTTP/1.1 の組み立て（C2 5.6：重複ヘッダー、CR・LF、折り返し、制御文字、あいまいなパス、`Content-Length` を自分で計算、chunked を使わない）、Final Egress Inspector（canary） | C2 5.1〜5.3、5.6、C1 9.2・9.5 | `src/agent_core_gateway/`（`request.py`、`destination.py`、`inspector.py`）、`pyproject.toml` の import-linter の契約の追加（network・provider SDK・`agent_core` の journal と ledger を import しない）、`tests/unit/test_g05_*.py` | 1.0 | 同じ CanonicalRequest から同じバイト列（C2 14.1）、拒否の表の各行、canary の検出 100%（C2 14.2 の行）、property の試験（ヘッダーの組み合わせ） | G02 と同じ。加えて import-linter で、新しい package が socket・ssl・http・provider SDK を import しないこと |
| **G06** | 送信の関門：読み書きのロック、Receipt の CAS（1 回）、`pep_instance_id`・`revocation_gen`・期限（単調な時計 ＋ 余裕）・停止の状態・送信の Lease（TTL と更新、切れたら閉じる）、`DISPATCH_STARTED`（35.2：最初の呼び出し）と `REQUEST_SENT_POSSIBLY`（OS に 1 バイト以上）、失効で未送信の接続を閉じる（35.3）、再開ごとの確かめ直し（35.4）、`FAILED_DEFINITE` と `OUTCOME_UNKNOWN` の分け方、自動の再試行をしない（`verified_retry_safe` の 3 条件） | E 3.2、3.4、30.1、30.3、35、E.Z31・E.Z32・E.Z39 | `src/agent_core_gateway/gate.py`、`transport.py`（port だけ。実の socket は作らない）、`tests/unit/test_g06_*.py`（偽の transport：0 バイト、一部、EAGAIN、書いた後の切断） | 1.2 | 競合の試験（失効と送信を同時に、ack の前後、Lease の切れ目、再起動の後の古い Receipt）、C2 14.2 の「失効と送信の競合」の行、C1 12.2 の「同時実行」の行。スレッドの試験は決定的な順序の注入で行う（時間で待たない） | G02 と同じ。加えて「ack の後に送信を始めた件数 0」「使い回しを受け付けた件数 0」を数えて示す |
| **G07** | 管理用の通信：`LEDGER_APPEND_CONDITIONAL{entry, expected_head_seq, idempotency_key}` と `LEDGER_READ{from_seq}` の型、専用のソケットとメッセージの型（送信の関門と別）、`SO_PEERCRED` で P1 の UID だけ、上限（回数・時間・大きさ。候補 1 時間に 60 回、1 回 10 秒）、停止中は読みと `ENVELOPE_CLOSE` だけ、確かめられなければ Run を始めない | E 41、E.Z46 | `src/agent_core_gateway/ledger_admin.py`、`src/agent_core/ports/ledger_admin.py`（P1 の側の port）、import-linter の契約（Agent・Tool・Model Gateway の module から作れない）、`tests/unit/test_g07_*.py` | 0.8 | 3A の Safety Gate の 3 つ（Agent・Tool の経路から送れない、確かめられない時に Run が始まらない、上限）、Technical Gate の 4 つ（条件付きの追記、冪等性、応答の消失、再試行）。UNIX socket の試験は、両 UID で走る範囲（root を要さない）に限る | G02 と同じ |
| **G08** | SAG の検査と `live_smoke`：認証情報の pattern、登録したハッシュ（HMAC）、canary、エントロピー、保存先とラベルの照合（C2 4.2）、要求の記録を保存する順序の判定（C2 4.3）、拒否の監査に本文を入れない、`live_smoke` での `synthetic: true` の要求と本文の blob の拒否（E 36） | C2 4.1〜4.5、E 36、E.Z40 | `src/agent_core/safety/sag_checks.py`（既存の `sag.py` は変えない）、`tests/unit/test_g08_*.py` | 0.8 | C2 14.2 の canary の行（保存された件数 0、本文が見つかった件数 0）、エラーメッセージに入力の一部が入らない | G02 と同じ |
| **G09** | 失効の 2 段階と証人の照合：`REVOCATION_RECORDED` → `REVOCATION_ENFORCED` の判定（ack、停止の確認、遮断の確認のどれか。Lease の期限だけでは不可）、`ENFORCED` までは新しい Permit を出さない判定、証人の port と Fake（`cost_checkpoint`・`envelope_state`・`policy_version` など、単調な `seq`）、復元の関門の判定（R3・R6・R7・R11 の範囲、証人に届かなければ止める） | E 3.3、21.3、21.4、30.1、E.Z28・E.Z29 | `src/agent_core/safety/revocation.py`、`src/agent_core/ports/witness.py`、`src/agent_core/runtime/restore_gate.py`（どれも新しい）、`tests/unit/test_g09_*.py` | 1.0 | E 24 の「使用済みの予算の復活」「古い承認と Permit の復活」を Fake の証人で（証人の値で直される 100%、使えた件数 0） | G02 と同じ。配線は後（8 章の取り込みの時の変更） |

- 合計の見込み：7.1（WP の 1.0 を単位として）【推測】。
- 各 G は指示ごとに 1 つずつ進める。各 G の後に証拠の枝（`claude/g<番号>-evidence`）を作る。

### 6.3 各 G に共通の試験と受入のやり方

引き継ぎ文（`HANDOFF.md` 6 章）の進め方に合わせる。

1. 始める前に、`dev/pre-3a`・A・B（と ④ の枝があればそれ）の先頭を `git ls-remote` で確かめる。
2. 試験を先に書き、赤を記録する（新しいファイルなので、実装の前は import の失敗か assert の失敗になる。どちらで赤かを記録する）。
3. 両 UID（`nonroot.sh`・`root.sh`、印の既定の除外、`-W error::ResourceWarning`）で通す。
4. 変異の試験（`mutate.py`）を両 UID で。生き残りは試験を足して殺す。等価の変異は理由を書く。`len(MUTS)` と `KILLED` の数を数えて合わせる（引き継ぎ文 5 章の 7）。
5. A の既定の集合（`set_wt-a.txt`）と `tests/` の全体を両 UID で回し、新しい失敗が 0 であること。
6. 静的な検査（ruff、mypy、`PYTHONPATH=src` の lint-imports）、守るクラスの AST（11 SAME）、`tests/support/e6_*.py` と `tests/prototypes/c6_foundation/` の差分なし、5.1 の一覧の既存のファイルの差分なし。
7. 秘密の検査（`tools/secret_scan.py --mode index` と `--mode commit`）を commit の前後に。
8. 費用 $0。network を使う試験を書かない（偽の transport だけ）。印 privileged の試験を書かない。CI を起動しない。

## 7. 判断が要る点

### 7.1 オーナーの判断が要る点

1. **LiveProvider の L1 を pre-3a で書いてよいか。** A の I10 の今の文言は「LiveProvider に到達する経路（コード…）が存在しない」で、E 31.3 は「承認までは、より厳しい側として守る」とする【確認】。D1 の補足の書き換え、D5、I10 の書き換え（E 31.3 の文案）の承認が無い限り、pre-3a でも L1 のコードを書かない、と計画した。
2. **暗号の依存の追加**（0.2-2）。AEAD（XChaCha20-Poly1305 か AES-256-GCM）と Ed25519 は標準ライブラリに無い【確認：依存は pydantic だけ】。C2 6.1 は「独自の方式は作らない」。候補（libsodium の系統か OpenSSL を使うもの）、その版、ADR の更新の承認が要る。
3. **外部の仕様の確認**（ROADMAP 3A のオーナーの承認）：A-P3（プロバイダーの支出の上限）、A-P4（冪等性と課金）、Anthropic のデータの扱いの方針（C2 5.1 の `data_policy` を `verified` にするのはオーナーだけ）。G05 の `data_policy` は、確認まで `unverified` を既定にする。
4. **独立した台帳の保存先（E 34.3、EXT）と、証人の置き場所（E 17.2）。** 条件付きの追記ができる外部の保存先があるかは未確認。pre-3a は port と Fake だけで作る。外部のサービスの契約は 3A の後（費用が出る場合は $0 の範囲の外）。
5. **予算の管理のタイムゾーン**（E 39.1）と、月の境の余裕（30 分、PROVISIONAL）。G04 は引数にする。
6. **評価の側の環境（別のホストか VM）**（0.2-9、3A-g）。外部の VM は今は禁止。3C の前に要る。
7. 3A の Safety Gate の OS の試験（3A-d・3A-e）を、どの環境で、印 privileged・e6 のどれで走らせるか（E-6 の VM と同じ場所か）。

### 7.2 設計担当が決めてよい技術の点

1. **新しいコードの置き場所**：`src/` の新しいファイル（取り込みが cherry-pick で済む）か、`tests/prototypes/pre3a/`（C6-A と同じ試作の扱い）か。計画は前者で書いた。
2. **Gateway の package の名前と層**：`agent_core_gateway` を `agent_core_broker` と同じ「別のプロセスの package」として、import-linter で `agent_core.types` だけを使う形にするか。
3. **Spend Ledger の記録の「P1 の鍵で署名」（E 34.1）**を、暗号の依存の承認までは HMAC-SHA-256（P1 だけが持つ鍵、Permit の MAC と同じ扱い）で代えてよいか。代える場合、検証する側が鍵を偽造できる限界（C2 6.1 の署名の理由）を文書に書く。
4. **新しい型の置き場**：既存の `types/cost.py`・`types/ledger.py`・`types/safety.py` に足さず、新しいファイルに置く（5.1）。取り込みの時に寄せるかは後で決める。
5. **偽の transport の形**：0 バイト、一部、`EAGAIN`、書いた後の切断を注入する port。実の socket の adapter は 3A の後（L1 と同時）。
6. **送信の関門の時計**：単調な時計（`CLOCK_BOOTTIME` の候補、E 30.1「確かめていない」）を注入の port にし、pre-3a では偽の時計だけで試す。
7. **取り込みの時の変更の一覧**（各 G の文書に書く）：既存の enum への値の追加（例：`ReservationState` に Spend Ledger の状態を写すか）、pipeline の `BUDGET_RESERVED` の前の `ALLOCATE`、recovery の R9・R11 の配線、P2 の broker と G07 の IPC の共通化。

## 8. この session の作業の記録

### 8.1 環境の確認【確認】

- 引き継ぎ文 `194ef3b` の `handoff/scripts/setup_env.sh` で作った：`ok: wt-a 68d2f72 wt-b 1f80e3a ulimit -n 20000`、Python 3.12.3（両木）。
- 走らせた A の先頭：`68d2f7299d163306e0b7a5215ceab843673a0bec`（引き継ぎ文の `c15d399` の後に D119 の 2 commit：`5e794ec`、`68d2f72`）。B の先頭は `1f80e3a5a59a25938958daf13e469f1048685c9d`（引き継ぎ文の `1c0304a` の後）。
- 試験の結果は 8.2（報告と証拠に、数と rc を写す）。

### 8.2 A の試験（両 UID）

【確認】A `68d2f72`、引き継ぎ文の runner（`nonroot.sh`・`root.sh`、`-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning -p euidplug -s`、既定の fd の上限）。記録は証拠の枝 `claude/g01-evidence` の `reglogs/`。

| 対象 | UID 1000 | UID 0 |
|---|---|---|
| 既定の集合（`set_wt-a.txt`、68 ファイル） | **2539 passed**、rc=0 | **2539 passed**、rc=0 |
| `tests/` の全体 | 6240 passed、17 failed、141 deselected、rc=1 | 6243 passed、14 failed、141 deselected、rc=1 |
| `test_secret_scan.py` の素の実行（plugin と `-s` なし） | — | **59 passed**、rc=0 |

- 全体の失敗は、両 UID とも**すべて `tests/unit/test_secret_scan.py`**（UID 0 は 14、UID 1000 は 17）。引き継ぎ文 5 章の 2 の、環境による失敗と同じ数と同じファイル（runner の plugin が標準出力に行を足す 14、UID 1000 ではほかに git の dubious ownership の 3）。UID 1000 の記録に `detected dubious ownership in repository at '/home/user/wt-a'` がある。素の実行では 59 passed。新しい失敗は無い。

### 8.3 変えたもの

- `docs/reviews/G01_PHASE3A_ADVANCE_PLAN.md`（この文書）を 1 つ足しただけ。コード、試験、`docs/STATUS.md`、`OWNER_DECISIONS.md`、`pyproject.toml` は変えていない。
