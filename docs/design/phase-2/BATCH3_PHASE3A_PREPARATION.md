# Batch 3・4 と Phase 3A の準備の覚え書き（提案）

> 文書の状態：**DRAFT**（提案。オーナーの承認なし）　作成：2026-12-01　根拠：W18（並行の開発の sprint）、`docs/design/phase-0/ROADMAP.md`、`docs/design/phase-2/PHASE_2_IMPLEMENTATION_PLAN.md`
>
> **承認された ROADMAP と受入の条件は変えない。** この文書は順序の提案と設計の覚え書きだけで、実装・承認・Gate の判定をしない。Phase 3 の製品の機能は実装しない。実のモデルの API は呼ばない。
>
> 状態（変えない）：E-5 は正式に受入済み。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない。D70 は提出済みで独立に受け入れられていない（D71 を待つ）。

## 1. 残る WP と依存（`PHASE_2_IMPLEMENTATION_PLAN.md` から）

| WP | 内容 | 依存（計画どおり） | SG-1 | E-6 |
|---|---|---|---|---|
| WP2-09 | Sandbox のツールと Tool Selection | WP2-04、**SG-1**、信頼しないコードの実行の承認 | 必須 | SG-1 を通じて（Sandbox の安全の確認の一部） |
| WP2-10 | Verification と修正のループ | WP2-09 | 間接 | 間接 |
| WP2-12 | Benchmark Runner と客観的な採点 | WP2-10、11、07、08 | 間接 | 間接 |
| WP2-13 | Baseline A・B と Fake のモデルの方針 | WP2-05、06、09、10、12、Baseline B の独立審査 | 間接 | — |
| WP2-14 | FeatureComparator と契約テスト | WP2-13 | — | — |
| WP2-15 | 最終統合試験と Gate | WP2-01〜14、CI の承認、Phase 2 の完了の承認 | 必須 | 必須（Safety Gate の Sandbox の試験） |

Batch 3（WP2-09 → 10 → 12 → 13）は **SG-1 の合格とオーナーの承認の後**にだけ始める（計画の 2.5 節）。SG-1 は E-5・E-6 の環境での Sandbox の試験と独立した確認を含み、E-6 は受け入れられていない。したがって Batch 3 の実装は今は始めない。

## 2. 待たずに進められるもの・待つもの

| 区分 | 項目 | 理由 |
|---|---|---|
| 今進められる（計画を変えない範囲の準備） | E-6 の環境に依らない部品（W13〜W17：DIAG-01 の結び付き、起動の部品と収集の主体の試作、adapter の解析器、準備の雛形） | SG-1・E-6 のための準備で、信頼しないコードを実行しない |
| 今進められる（設計の覚え書きだけ） | WP2-09 のツールのマニフェストの形、WP2-12 の TrialRecord・ScoreRecord の分類の規則の試験の一覧、WP2-13 の ConfigSpec の形と「安全の必須の機能を外す構成の拒否」の試験の一覧、WP2-14 の `MemoryPort` の契約の一覧 | 実装は依存の後。覚え書きは計画の順序を変えない |
| 待つ（SG-1 の合格と承認） | WP2-09 の実装、Sandbox の中のシェルの実行、WP2-10 の Sandbox の中の検証、WP2-12 の Sandbox の中の採点 | 信頼しないコードの実行 |
| 待つ（独立審査） | WP2-13 の Baseline B の構成の確定 | O-11：設計の段階と実装の後の二回の独立審査 |
| 待つ（正式な受入） | WP2-15、Phase 2 の完了、Phase 3A の開始 | Phase 2 の Technical Gate・Safety Gate と承認 |

## 3. 各 WP の入力・出力・必要な試験（計画の要約。変更なし）

| WP | 入力 | 出力 | 必要な試験（計画から） |
|---|---|---|---|
| WP2-09 | ツールのマニフェスト、RunGrant、Sandbox | `sandboxed_command` などのツール、`ToolSelector.select`（提案だけ） | 権限のない操作の拒否、Permit の経路、出力の上限、Sandbox の時間の上限、ホストでの実行の経路がない |
| WP2-10 | `VerificationPlan`、Sandbox のテスト | 検証の結果、修正の上限（暫定 3 回）、上限で FAILED | 自己申告で完了にならない、修正の上限、テストの結果の検証 |
| WP2-12 | ExperimentSpec、Task Catalog、統計、費用の台帳 | TrialRecord、ScoreRecord、集計 | 再現性、分類の規則（Agent の障害を INVALID_ENV にしない等）、ホームの連鎖、実験の上限が増えない |
| WP2-13 | ConfigSpec、Fake のモデルの方針 | Baseline A・B の構成 | 安全の必須の機能が全構成で有効、そろえる条件の照合、`condition_deviations` |
| WP2-14 | Baseline の構成 | FeatureComparator、`MemoryPort`、FakeMemory | 契約テスト、一つの機能だけが違う構成 |
| WP2-15 | WP2-01〜14 | Gate の証拠 | 全試験の連続 2 回、一般の利用者・特権・Sandbox・ネットワークなしの環境 |

## 4. 提案する開発の順序

1. **D71 の独立の審査**（A と B）。指摘があれば先に訂正。
2. 並行の開発のブランチ（W13〜W17）の取り込みの判断：D71 の後、オーナーの指示で、共通の部分（W13 の DIAG-01 の識別と封じ込め）を A へ、B の部分を B へ（cherry-pick の提案。マージしない）。
3. **環境の段階**：準備の承認 → 配置の承認 → 適格の確認（PF-01〜15）。実の adapter を W16 の部品の上に作る（各段階は別の承認）。
4. **E-6 の実行と受入**（信頼された起動の部品が必要。オーナーの判断）。
5. **SG-1**：独立した確認とオーナーの承認（信頼しないコードの実行の開始）。
6. Batch 3：WP2-09 → 10 → 12 →（Baseline B の設計の段階の独立審査）→ 13。
7. Batch 4：Baseline B の実装の後の独立審査 → WP2-14 → WP2-15 → Phase 2 の完了の承認。
8. Phase 3A。

## 5. Phase 3A の設計の覚え書き（実装しない）

ROADMAP の Phase 3A：実 API に接続する前の Technical Gate と Safety Gate（$0）。L1 だけ（実装と偽の通信の経路での試験）、L2〜L4 は 3B。

| 主題 | 覚え書き | 根拠（既存の設計） | 開いた問い |
|---|---|---|---|
| モデルの提供者の接続口 | 既存の `ModelPort` と Fake・Replay の Provider の契約に LiveProvider の L1 を合わせる。送信していない・確定した失敗・結果不明の区別、トークンと費用の状態の分離（WP-05 の契約）を保つ。偽の通信の経路で試す | ROADMAP 3A、E の 31 章、WP-05 | 実の提供者の仕様（A-P3、A-P4）は外部の確認が要る |
| 承認と取り消し | SpendApproval と RunPlanBinding の強制、`revocation_gen`、古い権限・予算・承認の復活の防止 | ROADMAP の 3A の表（E の 4.5・30.2・21.3） | D5 の文言（E の 31.3）の承認 |
| API の支出の制御 | 実の費用は Phase 3A まで $0（D1）。3B 以後は Run ごとの承認、見積もり、最大の費用、月額の上限、承認の外の予約 0 件、照合の説明のつかない差額で停止 | AGENTS.md 3.4、ROADMAP 3B | 照合の許容誤差（A-P5） |
| 認証情報の隔離 | 3A では認証情報を注入しない（L3 は 3B）。リポジトリ・プロンプト・証拠に鍵を置かない。注入は別の経路で、Agent や Tool の経路から読めない | AGENTS.md 3.6、ROADMAP 3A・3B | 鍵の保管の方式（オーナーの判断） |
| ネットワークの制御 | Egress Gateway（封をしたリクエスト、送信の関門、送信の Lease）。DNS・接続・TLS は認可の前に始まらない（E2-P05）。ack がないときの停止（E2-P01）。管理用の通信は Agent・Tool の経路から送れない（AUDIT-04） | ROADMAP 3A の Safety Gate | 実の網の構成 |
| 偽の提供者での評価 | Fake・Replay の Provider と記録した応答で、L1 の振る舞い（失敗の分類、結果不明、費用の状態）を契約テストで確かめる。実の API の品質は主張しない | ROADMAP 3A、WP-05・WP-06 | — |

## 6. Phase 3A の統合の前提

- Phase 2 の完了（WP2-15 の Gate と承認）。
- 評価の対象の構成のハッシュの固定（3A の Technical Gate）。
- OS のレベルの隔離（C2 の 5.5、rootless の Docker）と評価の側の環境（別のホストか VM）。W17 の準備の雛形はこの環境の準備にも使える見込み（未確認）。
- 外部の仕様の確認（A-P3、A-P4、データの扱いの方針）と、D1 の補足・D5・I10 の書き換えの承認。
