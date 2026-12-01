# 並行の開発：W13〜W23（基盤、環境の準備、将来の実装の準備と設計）

> 文書の状態：**DRAFT**（仮。独立の審査を受けていない）　作成：2026-12-01　根拠：オーナーの指示「Parallel Development Sprint W13–W18」（Codex が一時的に使えない間）
>
> **主張しないこと：**
> - D70 は提出済みで独立に受け入れられていない。この作業は D71 ではなく、D70 の受入も D69 の指摘の解消も判定しない。
> - 実環境の実行、OS の隔離、本番の鍵の保護、実の CPU の強制、正式な E-6 の受入は主張しない。信頼の出所と鍵はすべて合成。
>
> **変わらないこと：** E-5 の正式な受入。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実の実行はない（`e6_approved_runs.py` は空）。`E6_NO_TRUSTED_LAUNCHER` は実の入口で保つ。製品のコード（`src/`）と主記録の形式は変えていない。

## 0. ブランチと開始・終了

| 項目 | 値 |
|---|---|
| D71 の対象 A（凍結、変えていない） | `impl/phase-2-evaluation` = `66c9ce045fdfe2ec028c205ca600f9daf2fd0d82` |
| D71 の対象 B（凍結、変えていない） | `dev/weekend-e6-development` = `1bfe01f31665c129c7d0d79a3e8d5ef9f208df2a` |
| この作業のブランチ | `dev/parallel-infrastructure-development`（新規、B の `1bfe01f` から。既存のブランチは無かった） |
| 開始 | `1bfe01f`（作業ツリーはきれい） |
| コミット | W13 `8494cd0`、W14 `0d1282e`、W15 `421e0b9`、W16 `b263024`、W17 `88df9d8`・`55897da`（lint・型の訂正）、W18 と記録はこの文書のコミット |

このブランチは共通の support のファイル（`e6_cases`、`e6_observations`）を W13 のために変えた。A・B とは別のブランチで、D71 の後に取り込むかはオーナーの指示による（cherry-pick の提案。マージしない）。

## W13：DIAG-01 の場所の移動の訂正

- **要件**：DIAG-01 の証拠の digest が元のファイルシステムの path を含むため、書き出しを別の場所で再現すると観測と一致しない（D70 の記録の既知の局所の欠け）。run と収集の識別、記録の認証、診断の完全性、承認された範囲、ファイルシステムの封じ込め、改ざんの検出を保つ。
- **実装**：
  - `e6_observations.canonical` は、証拠が `evidence_identity` を持てばその安定した識別を使う。
  - `DiagnosticSource.evidence_identity` は主記録・収集の scope・run・承認された inventory・承認された空。path と鍵は含まない。
  - `accept_e6` は、診断の源（DIAG-01 の証拠と、ケースの実行の除去の証拠）が run の自身の証拠の記録であることを確かめる。同じ絶対の path で link でなく、run の鍵で読むこと。違えば FAIL（unauthorized path）。内容は記録の MAC の鎖・head・seal で認証（従来どおり）。
  - 調整役は DIAG-01 の局所の行を最終の受入に委ねる（`DEFERRED`）。診断の収集は終了処理で封印されるため、以前は行が UNCONFIRMED になり、run が PASS にならなかった（同時に見つけた第二の局所の欠け）。
- **変えたファイル**：`tests/support/e6_observations.py`、`tests/support/e6_cases.py`、`tests/support/e6_coordinator.py`、`tests/unit/test_w13_diag_relocation.py`（新、14）。
- **前と後**：`1bfe01f` の一時的な worktree での再現では、run は UNCONFIRMED、再現は FAIL（`instance i-DIAG-01: the evidence is not the observed evidence`）。後は、run が PASS、二つの別の場所に写した書き出しの再現が PASS。
- **負の試験**：別の場所の写し、link、別の鍵、誤った収集の識別（scope・record・run）、差し替えた内容、改ざん・欠け、包みの付け替え、実行の診断の源の封じ込め。
- **前提**：証拠の場所は run の記録と同じ path（調整役と書き出しの再現の両方で成り立つ）。
- **残り**：A（共通の層）への取り込みは D71 の後の判断。

## W14：信頼された起動の部品の試作（合成）

- **要件**：オーナーの承認、E と V、RunSpec の canonical digest、承認された入力の一覧、使う前の検証、読み取り専用の検証済みの入力、上限のある読み取り、信頼された収集の主体の初期化、書き出しの digest の独立の保持、承認の欠け・不正の明示の拒否。実の入口の `E6_NO_TRUSTED_LAUNCHER` を保つ。
- **実装**（`tests/support/e6_launcher.py`、既存の `e6_trust`・`e6_identity` を再利用）：
  - `OwnerAuthority`（合成の anchor の鍵を持つ唯一の側。署名、取り消しの一覧）。
  - `Authorization`：launch id（一度だけ）、期限、V と E（`TrustAnchor`：完全な SHA、V ≠ E）、RunSpec の digest、収集の主体、入力の閉じた一覧（名前・SHA-256・上限）。
  - `SyntheticTrustedLauncher.launch` の順：承認の有無と真正 → 取り消し → 再使用 → 期限 → 一覧の上限 → 識別の検証（既定は `verify_execution`、試験では注入）→ 一覧の外のファイルの拒否 → 各入力を一度、一つの記述子で上限つきに読む（link でない、通常、書き込み不可、digest 一致）→ RunSpec の digest と E → 実行ごとの新しい収集の鍵（権威の側だけ）。
  - `retain_export`：書き出しの digest を一度だけ保持。
  - `real_launcher()` は `E6_NO_TRUSTED_LAUNCHER`。
- **変えたファイル**：`tests/support/e6_launcher.py`（新）、`tests/unit/test_w14_launcher.py`（新、15）。
- **結果**：起動 → 調整役（実行ごとの収集の信頼）→ 書き出し → 保持 → 再現で PASS。正式な受入は UNCONFIRMED（合成の anchor）。
- **限界**：同じプロセスの中の分離は契約で、隔離ではない。実の anchor の配送、実の起動の部品の host、承認の保存は環境とオーナーの判断。

## W15：収集の主体と権威の分離の試作（合成、子プロセス）

- **要件**：オーナーの承認の権威、起動の部品、実行の主体、証拠の収集の主体、独立の検証者の分離。鍵の配送、一意の収集の session、観測の流れの完全性、呼び出しの一意、記録と証拠の結び付き、収集の中断、メッセージの大きさの上限、認証された終わり、独立の検証。
- **実装**：
  - `tests/support/e6_collector_process.py`（収集の主体。子プロセス。長さの前置きの JSON の frame、最大 64 KiB。最初の frame で鍵を一度だけ受け取る。署名・番号・呼び出しの再使用の拒否。封印で終わる。frame の超過・不正は封印せずに終わる）。
  - `tests/support/e6_subject_process.py`（実行の主体の代わり。子プロセス。空の環境と場面の名前だけを受け取り、観測の要求を出す）。
  - `tests/support/e6_separation.py`（起動の部品の側：session の新しい id と鍵、収集の主体への pipe での鍵の配送、要求の欄の許可の一覧と件数・行の上限での中継、封印の依頼。`verify_session`：権威の側の鍵での独立の検証）。
- **試験**：`tests/unit/test_w15_separation.py`（新、9）。正常な session、主体は鍵を持たない、別の session の鍵や結び付きで検証できない、呼び出しの再使用、署名の欄の偽造、要求の洪水と大きすぎる要求、中断（封印なし＝不完全）、記録の範囲。
- **限界**：同じ利用者の子プロセスと pipe。**OS の隔離や本番の鍵の保護は主張しない**（同じ利用者のプロセスは互いを調べられる）。

## W16：実の adapter の実装の準備（環境に依らない部品）

- **要件**：systemd・cgroup・Docker・trace・P1 の journal・受付の試み・外部の緊急の停止・検証された後始末・証拠の保管のための、上限のある解析、厳密なスキーマ、欠けの拒否、使えない adapter の明示。
- **既存の再利用**：`e6_adapters`（interface と `Unavailable*`）、`e6_capabilities`（封じ込めた読み取り、PF-01〜05）、`e6_tracefs`（trace の解析。追加なし）、`e6_artifacts`（`write_new`）。
- **実装**（`tests/support/e6_real_adapters.py`）：
  - `systemctl show` の性質（`UnitInspector`。古い invocation の結果は不明）。
  - cgroup v2 の `cpu.stat`・`cpu.max`・`memory.max`・`pids.max`・`memory.events`・`cgroup.procs` を root の下で link を辿らずに読む（識別は cgroup のディレクトリの inode）。
  - `docker inspect` の container の事実。
  - P1 の journal の**ファイル**を製品の `open_read_only` で開いた位置付きの読み取り。
  - 外部の緊急の停止の client（注入した transport の各応答を検証。不正な arm の応答は結果不明として例外）。
  - 後始末の判定（資源の種類ごとに明示の不在の証明）。
  - ローカルの書き込み一度の内容で番地付けした証拠の保管。
  - `UnavailableEmergencyStop`、`UnavailableEvidenceStore`。
- **試験**：`tests/unit/test_w16_real_adapters.py`（新、40）。
- **前提**：解析するのは、それぞれの project が文書にしている形式だけ。systemd の `Result` の値は systemd.service の文書の一覧で、一覧の外は拒否。カーネルや host の能力は仮定しない。
- **阻むもの（環境）**：実の `systemctl`・`docker`・VM の cgroup の木・停止のサービス・VM の外の保管・P1 の journal の場所と利用者、受付の試みの P2・DS の socket。

## W17：隔離された環境の準備の一式

- **実装**：
  - `deploy/e6/preparation.example.json`（新の雛形：通信、寿命、独立した管理、外部の緊急の停止、破棄と課金の終了、証拠の保管、信頼の部品、費用の入力）。
  - `tests/support/e6_preparation.py`（形の検証、placeholder を残した文書は実の文書にならない、固定の要件、四つの段階の順の関門、費用の入力の欠けの一覧。価格は扱わない）。
  - `docs/e6/ENVIRONMENT_PREPARATION_PLAN.md`（段階、要件の対応、運用者の点検表、費用の見積もりの情報、信頼の部品の配置の前提、未確認の項目）。
- **試験**：`tests/unit/test_w17_preparation.py`（新、15）。
- **しないこと**：VM の作成・購入・設定・配置、setup script（`tools/e6/prepare_vm.sh`）の実行、価格の推測。
- **阻むもの（オーナー）**：準備・配置・適格の承認、提供者と地域、保管先、停止の仕組み、起動の部品の host。

## W18：Batch 3 と Phase 3A の準備

- **実装**：`docs/design/phase-2/BATCH3_PHASE3A_PREPARATION.md`（残る WP2-09・10・12・13・14・15 の依存、SG-1・E-6 への実の依存、今進められるもの・待つもの、入力・出力・試験、提案する順序、Phase 3A の覚え書き：提供者の接続口、承認と取り消し、支出の制御、認証情報の隔離、網の制御、偽の提供者での評価、統合の前提）。
- **しないこと**：ROADMAP と受入の条件の変更、Phase 3 の製品の実装、実のモデルの API の呼び出し。

## W19〜W23：将来の設計の sprint（文書だけ）

根拠：オーナーの指示「Forward Design Sprint W19–W23」。開始の HEAD は `bedc4f03202c1adf75fa1dc143922352e6d5c860`（指示の値と一致を確認）。設計と準備だけで、SG-1 を迂回せず、Batch 3 と Phase 3 の製品の実装を始めていない。W18 の推奨を承認済みとして扱っていない。

| WP | 成果 | コミット |
|---|---|---|
| W19 | `docs/design/phase-2/specs/WP2-09_TOOLS_SPEC.md`（マニフェストの2案、能力の表、ToolSelector の入出力、提案と認可の分離、RunGrant・Permit の統合、Sandbox だけの実行、時間と出力の上限、失敗と拒否の分類、Journal と証拠、試験 T09-01〜12） | `19eef4f` |
| W20 | `docs/design/phase-2/specs/WP2-10_VERIFICATION_SPEC.md`（`VerificationPlan`、決定的な状態の遷移の表、失敗の分類、費用と時間、試験 T10-01〜14） | `19eef4f` |
| W21 | `docs/design/phase-2/specs/WP2-12_13_14_EVALUATION_SPEC.md`（Runner の構成要素と流れ、Classifier の表、再現性の digest、Baseline A・B の案と登録の検査、`condition_deviations`、Fake の方針、FeatureComparator、`MemoryPort`、合成の例、試験 T12・T13・T14） | `d69a507` |
| W22 | `docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md`（3A の要件の追跡 3A-01〜16・TG・SG・OA、L1 の層、Attempt の流れと `ModelPort` の結果の対応、承認と取り消し、Spend Ledger、ExactApproval、照合、月の境、管理用の通信、封をしたリクエスト、認証情報の隔離、失敗の行列 F-01〜22、試験 T3A-01〜14） | `7e921b9` |
| W23 | `docs/design/phase-2/FORWARD_IMPLEMENTATION_PREPARATION.md`（WP2-09〜15 と 3A の引き継ぎ、英文の指示の下書き 7 つ。各指示は条件の成立まで実行を拒む）とこの節 | この節のコミット |

**読んだ正本（変えていない）：** `PHASE_2_IMPLEMENTATION_PLAN.md`（WP2-09〜15、2.5 節、複雑さの表）、`PHASE_2_EVALUATION_CONTRACT.md`（2・4・5・6・7・8 章）、`D_EVALUATION_COST.md`（16 章）、`ROADMAP.md`（0.2、3A、3B）、`E_INTEGRATION.md`（3.1、4.5、7.2〜7.4、10.3、11、30、31、34、35、38、39、41、42 章）、`B2_MEMORY.md`（8 章）、`RESOLUTION_MATRIX.md`（A-P3〜P5）、`BATCH3_PHASE3A_PREPARATION.md`（W18）。

**調べた接続口（読んだだけ）：** `types/evaluation.py`（`TaskSpec`、`ConfigSpec`、`ClassificationRules`、`ExperimentBudget`、`ExperimentSpec`、`TrialRecord` の検証器、`TrialCost`、`CostReconciliation`、`ScoreRecord`）、`ports/evaluation.py`、`ports/experiment.py`、`adapters/experiment_home.py`、`adapters/sqlite_results.py`、`adapters/task_catalog_files.py`、`types/catalog.py`（`DevTask`）、`stats/engine.py`、`adapters/fake_model.py`、`ports/model.py`、`types/model.py`（`ModelRequest`、`Usage`、`ModelResponse`）、`types/model_errors.py`、`types/safety.py`（Permit、Receipt、`DispatchAuthorization`）、`types/ledger.py`（`StopScope`、`RevokeAccess`、`RevokeApproval`）、`safety/sag.py`、`runtime/agent_loop.py`、`runtime/verification.py`、ツールの登録と実行の関門（W19 の2章）。

**提案した契約（どれも承認なし）：** `ToolCandidate`・`ToolSelector.select`、`VerificationPlan`・`VerificationResult`、`BenchmarkRunner.run(spec, mode)`・`TrialPlan`・`ExperimentOutcome`・Classifier の表、`ConfigRegistry.register` の検査、`ConditionDeviation`、`FeatureComparator.build`・`FeatureChange`、`MemoryPort.query`、`SealedRequest`、L1 の結果の対応表。

**見つけた食い違いと欠け（黙って決めていない）：** W19 の C-1〜C-4、W20 の V-1〜V-3、W21 の R-1〜R-12（特に R-1：dev の Task Catalog に `frozen.json` がなく `CANDIDATE`、R-2：`ConfigSpec` に安全の機能を表す項目がない、R-3：`sandbox_profile_hash` が `None` を許す）、W22 の P-1〜P-5（特に P-1：E 3.1 の本文の「接続と TLS を関門の外で済ませる」が 35.2 で取り下げ済みのまま）。

**前提（実装の前）：** D71、環境の段階、E-6 の受入、SG-1、オーナーの承認、O-11 の2回の独立審査、Phase 2 の完了、D1 の補足・D5・I10 の承認、外部の確認（A-P3、A-P4 ほか）。

**変えたファイル：** 新規 5 件（上の表）とこの文書。製品のコード、試験、ROADMAP、受入の条件、`OWNER_DECISIONS.md`、`docs/STATUS.md`、証拠のリポジトリは変えていない（`docs/STATUS.md` は W13〜W18 と同じく、仮のブランチでは更新せず、この記録に進捗を書く）。

**しなかったこと：** 製品の実行時の変更、試験の基盤の拡張、Batch 3・Phase 3 の実装、信頼しないコードの実行、モデルの API の呼び出し、支出、VM の作成、Docker・systemd・tracefs の操作、E-5・E-6 の実行、CI、依存と権限の追加、validation と holdout への接続、承認された実の run の digest の追加、SG-1 の受入、Phase 2 の完了、D71 の自己受入。

## 確認（対象を絞った手元の確認。非 root、Docker・systemd・tracefs・ネットワークなし）

| 命令 | 結果 |
|---|---|
| `uv run --offline python -B -m pytest -q -p no:cacheprovider` に E-6 の対象（`test_d6*_*.py`、`test_d70_*.py`、`test_w13〜w17_*.py`、`test_weekend_*.py`、`test_e6_real_env.py`、`test_d59_e6_evidence.py`、`test_wp2_04_p5.py`、`test_wp2_01_journal_v4.py`） | 1114 成功、3 除外（`e6` の印）、失敗・エラー・skip なし |
| うち新しい試験 | W13 14、W14 15、W15 9、W16 40、W17 15（計 93） |
| `AGENTCORE_E6=1 AGENTCORE_E6_RUN_SPEC=/dev/null pytest -m e6 tests/unit/test_e6_real_env.py` | 3 件とも fixture で `E6_NO_TRUSTED_LAUNCHER` により止まる（pytest の表示は 3 errors。実行の主体は自身を承認できない） |
| `uv run --offline ruff check .`、`ruff format --check .`、`uv run --offline mypy`、`PYTHONPATH=src uv run --offline lint-imports` | 合格（384 ファイル、10 契約） |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD`（各コミット） | 0 件 |
| W19〜W23（文書だけ。各コミットの前に実行し、合格を確かめてからコミット）：ruff check、ruff format --check、mypy、lint-imports、secret scan（index と commit）、新しい文書が参照するパスと識別子の存在の確認 | すべて合格（384 ファイル、10 契約、秘密 0 件）。存在しないパスは新規の提案のファイルと未作成の `frozen.json` だけ。pytest は実行していない（文書だけの変更で、製品のコードと試験は変えていない） |

全件の pytest は実行していない（指示により広い全件の実行はしない）。W17 の最初のコミット（`88df9d8`）は ruff・mypy の指摘 3 件を残したまま入り、`55897da` で訂正した（試験の主張は変えていない）。

## 残る欠けと阻むもの

- 局所：取り込み（W13 を A へ、W14〜W17 を B へ）は D71 の後のオーナーの判断。W15 の分離は同じ利用者の子プロセスで、隔離ではない。
- 環境：実の adapter の源、外部の緊急の停止、VM の外の保管、信頼された起動の部品の host、収集の鍵とオーナーの anchor の配送、適格の確認。
- オーナー：環境の各段階の承認、RES-3 の実の基準、実の run と終了処理の上限、必須の診断の観測を持つケースの集合、P5-C の対応の確認（独立の審査）。

## Resumption (agent-facing)

1. Read `AGENTS.md`, `docs/STATUS.md`, this file, `docs/reviews/D70_D69_CORRECTIONS.md` and the D70-B section of `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md`.
2. Confirm on the remote: A = `66c9ce0`, B = `1bfe01f` (frozen D71 targets, never changed from this branch), and `dev/parallel-infrastructure-development` at this record's commit.
3. Do not merge or rebase. After D71, integrate only on the owner's instruction, by `git cherry-pick -x`: W13 (`8494cd0`) touches shared support files (`e6_observations`, `e6_cases`) and the B coordinator; W14–W17 are B-side additions.
4. Targeted checks: the command in the verification table above, plus ruff, mypy, lint-imports and the secret scan.
5. W19–W23 (documentation only): the specifications are listed in the W19–W23 section and indexed by `docs/design/phase-2/FORWARD_IMPLEMENTATION_PREPARATION.md`. They are DRAFT proposals: nothing in them is approved, and each copy-ready instruction in section 6 of that file refuses to run until its gates and owner approvals are recorded. Do not implement WP2-09..15 or Phase 3A from them without that.
