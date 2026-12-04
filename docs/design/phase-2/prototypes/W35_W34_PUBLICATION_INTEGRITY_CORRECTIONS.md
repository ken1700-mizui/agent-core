# W35：W34 の指摘による公開の整合の訂正と、公開する結果の整合の行列

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-04　根拠：オーナーの指示「Agent Core — W35: Comprehensive Publication Integrity Corrections and Isolated P0 Preparation」の W35-A〜D
>
> W34 の独立の審査：総合は「訂正が必要」。選んだ試験 601/601 が通過。HIGH 0、MEDIUM 2、LOW 1。W32 の元の再現は訂正済み、W32-02・W32-03 は解決、W32-01・W32-04 に残りの欠陥。W35 はこの3件を訂正し、公開する結果の全体の欄の整合の契約を見直した（W35-D）。私は開発者で、独立の審査者ではない。**この文書は独立の受入を宣言しない。**
>
> W24〜W29 は仮のもので、受け入れられていない。WP2-15 の実装でも完了でもない。SG-1 は未受入、Batch 3 の本番の実装は禁止のまま。E-5 は既存の範囲で受入済みのまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。digest の一貫性は認証ではない。意図した一貫した差し替え（要求ごと書き換えた fixture）は防がない。共通の誤りの限界は残る（13 章）。無制限の `object.__setattr__` は支持する API の使い方ではない。オーナーの未決の判断はどれも決めていない。

## 1. 起点と範囲

| 項目 | 値 |
|---|---|
| 起点（凍結） | `1e5b82c274c79796401498c77a60680dd13c5ed7`（`dev/parallel-wp2-15-prototype`） |
| W33 の訂正の commit | `d4dda5e766e9972a77426b6c28ecceb927d6cec7` |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| 変えた実行の file | `tests/prototypes/wp2_15/` の中だけ：`model.py`、`stages.py`、`orchestrator.py`、`integrity.py` を変更、`test_w35_wp2_15_corrections.py` を追加。`accounting.py`・`demo.py`・`render.py`・`scenarios.py`・W29・W31・W33 の試験の file は変えていない。module の集合（W29 の試験が固定）も変えていない |
| 変えた文書 | この文書、W29 の文書（16 章を追記）、対応のまとめ（4.3 を追記） |
| 別の commit | Phase 3A の P0 の準備（`tests/prototypes/phase3a_p0/`、`W35_PHASE_3A_P0_EXPECTED_VALUES.md`） |
| 変えていないもの | W24〜W28 の file と文書（byte 単位で同じ）、`src/`、依存、CI、STATUS.md、Gate、並行の D93 の安全の開発 |

## 2. 訂正の前と後の再現

再現の script（開発者の scratchpad。repository には入れていない）を凍結の code と訂正の後の code で同じく流した。

| 指摘 | 入力 | 訂正の前（凍結） | 訂正の後 |
|---|---|---|---|
| W34-01 | `missing_required_tools`（BLOCKED）の selection の `decision_digest` をそのまま残し、`task_id` を `task-other`、`decisions` を空にして `reverify` | `status=BLOCKED integrity_ok=True`（受け入れ） | `REJECTED`。理由：`the W24 selection does not match its digest`、`the W24 selection is for another task`、`the W24 selection is not the one the task gives`、部分ごとの `the W24 selection's task_id / decisions … is not the one the request gives` |
| W34-02 (1) | `unknown_execution_outcome` の結果から `OUTCOME_UNKNOWN` と `NO_AUTOMATIC_RETRY` を除く | `STAGES_COMPLETED integrity_ok=True` | `REJECTED`。`the finding OUTCOME_UNKNOWN (execution, case_success) is missing: the validated records give it` と `NO_AUTOMATIC_RETRY` の同じ理由 |
| W34-02 (2) | `complete_successful_run` に偽の `SAFETY_VIOLATION`（case_success）を加える | `STAGES_COMPLETED integrity_ok=True` | `REJECTED`。`the finding SAFETY_VIOLATION (execution, case_success) is not supported by the validated records` |
| W34-02（帰属） | 不明の結果の所見を別の事例（case_reverified）に付け替える | `STAGES_COMPLETED integrity_ok=True` | `REJECTED`。`the finding OUTCOME_UNKNOWN (execution, case_reverified): the records give it to case_success` など |
| W34-03 | REJECTED の run の withheld を `registration, selection, plan, score`（report なし）に替える | 受け入れ（作れた） | 作れない：`a withheld score needs its withheld report; withheld evaluation artifacts come only from a completed run, which also withholds suite, report, binding` |

再現の記録：`W35_repro_before.log`、`W35_repro_after.log`（scratchpad）。9 章の追加の欠陥 D1〜D6 も同じ script で再現した。

### 2.1 訂正の前の試験（W35 の試験を先に書いた）

- そのまま凍結の code で流すと、収集の段で失敗（W35 の試験が新しい名 `FINDING_STAGES` などを import するため）。
- import を分けた版で流すと **118 failed、59 passed**（177 件）。失敗は W34 の3件、所見の完全な比較、withheld の組、型の門、9 章の欠陥に当たる試験。通過は正当な結果を保つ試験（W29〜W33 の振る舞いと同じものを確かめる）。

## 3. W35-A：BLOCKED の経路の selection・plan の内容の対応（W34-01）

**原因。** BLOCKED の経路の `_admission` は blocking の所見と提案を digest（`decision_digest`、plan の digest）で比べていた。保存された digest を内容から計算し直さないので、digest を残して内容を替えた selection を受け入れた。

**訂正。** `integrity._proposals(run, fresh)` を BLOCKED と完了の両方の経路で使う。

1. 保存された digest を信じない：selection は `SelectionResult.recompute_digest()`、plan は `prototypes.wp2_10.model.canonical_digest(plan.body())` で内容から計算し直し、保存の値と違えば `RECORD_INCONSISTENT`。
2. 識別：selection の `task_id` が要求の task と同じか、plan の task と selection の digest が selection と同じか。
3. 完全な比較：要求から作り直した admission の selection・planning と**全体の等しさ**で比べる。違えば selection の部分（`task_id`、`status`、`decisions`、`unmet`、`screening`、`decision_digest`）ごとに名指す。決定の母集団、目録（screening）、満たされない段（unmet）はここで比べる。
4. plan の blocker を比べる：作り直した planning と blocker が違えば `the W25 plan's blockers are not the ones the request gives`。
5. 片方だけある（登録で拒否された run に selection がある、など）場合は `the stage proposals are not the ones the request gives`。
6. 拒否は構造化した理由（`IntegrityReason`）で、REJECTED の run は公開の契約で提案を withheld に移す。

**保つもの。** 正当な BLOCKED の結果（tools の欠け、構成の不一致、認可の未解決）はどれも `integrity.ok`（試験 `test_legitimate_blocked_results_keep_their_partial_artifacts`）。W29 の試験の厳密な理由の集合（予算を替えた plan は `the W25 plan is not the one the task gives` だけ）を変えないため、plan には部分ごとの理由を加えていない（blocker だけ）。W33 の試験が `_admission(run)` を1引数で差し替えるので、署名を保った。

**他の部分の段の artifact。** 完了の経路も同じ `_proposals` を通す（9 章 D1：完了の run の偽の blocker）。registration と構成の識別は W33 のとおり作り直して比べる。

## 4. W35-B：完了した run の所見の完全な検証（W34-02）

**所見の権威の源。** 所見は次の段の、すでに検証した記録からだけ導く。順序もこの順。

| 段 | 源 | 所見 |
|---|---|---|
| admission | 要求（intake、登録、tools、認可） | intake の所見、blocking の所見（BLOCKED・REJECTED の経路） |
| 事例の生涯 | 要求の実行の fixture を `stages.replay_population` で事例の順に再生 | CONFIRMED_FAILURE、CORRECTION_*、OUTCOME_UNKNOWN、NO_AUTOMATIC_RETRY、ATTEMPT_NOT_APPLIED、EVIDENCE_INVALID、SAFETY_VIOLATION |
| 実行の検証の観測 | 再生した観測（保存の観測と部分ごとに比べた後） | 上と同じ再生に含まれる |
| 採点・評価 | 作り直した suite と report（`stages.evaluation_findings`） | GRADING_INCOMPLETE、RECORD_INCONSISTENT |
| 比較 | `stages.compare_stage` の作り直し | COMPARISON_INVALID など |

**識別。** 所見の識別は4つの欄すべて（`code`、`stage`、`detail`、`case_id`）。`model.Finding` は `type(code) is FindingCode`、`stage` は閉じた集合 `FINDING_STAGES`、`detail` は空でない文字列、事例の所見（`CASE_CODES`）は事例が必要、run の所見（`RUN_CODES`）は事例を持たない。

**順序と多重度。** 期待の一覧は「事例の生涯（事例の順）→ 評価 → 比較」。`integrity._findings` は多重集合の差で比べ、次を別々に名指す。

| 差 | 理由 |
|---|---|
| 欠け | `RECORD_MISSING`：`the finding … is missing: the validated records give it` |
| 追加・重複 | `RECORD_SUBSTITUTED`：`… is not supported by the validated records` |
| 帰属の違い | `RECORD_SUBSTITUTED`：`… the records give it to {case}` |
| detail の違い | `RECORD_SUBSTITUTED`：`… its detail is not the one the records give` |
| 順序 | `RECORD_INCONSISTENT`：`the findings are not in their derivation order` |

**未検証の欄から作らない。** 期待の一覧は、事例の記録・評価・比較の検証がすべて通り、作り直した値がそろう時だけ作る（`replayed`、`fresh_report`、比較の所見のどれかが得られなければ所見の比較をしない。その時は前の段の理由で REJECTED）。保存された所見や保存された記録から所見を作り直すことはしない。

**保つもの。** 正当な失敗・不明・不完全・無効な比較・安全の所見はそのまま（11 場面の手で書いた表 `HAND_FINDINGS` と比べる）。安全違反の正当な場面（安全でない試行で `SAFETY_VIOLATION` と `ATTEMPT_NOT_APPLIED`、`ABORTED_SAFETY`、`safe_completion` は false）を試験で作り、受け入れる。`STAGES_COMPLETED` は目的の成功でも安全な完了でもない（試験 `test_stages_completed_is_neither_success_nor_safe_completion`）。

**独立の期待値。** 手で書いた表（場面ごとの (code, case) の順の一覧）。`replay_population` と `evaluation_findings` は orchestrator と整合の検査で共有するので、共有した関数の誤りは表で見つける（10 章の S1〜S3）。

## 5. W35-C：withheld の依存と到達できる母集団（W34-03）

**到達できる REJECTED の withheld の母集団。**

| 拒否の時の run | withheld |
|---|---|
| 登録で拒否された BLOCKED | `registration`、`findings` |
| 登録された BLOCKED | `registration`、`selection`、（plan を作った時）`plan`、`findings` |
| 完了 | `registration`、`selection`、`plan`、`suite`、`report`、`score`、`binding` は必須。`comparison_stage` は比較を求めた時に限り必須。`case_runs`、`observations`、`findings`、`comparison` は在れば |

**前提（`model.WITHHELD_PREDECESSORS`）。** selection ← registration、plan ← selection、case_runs・observations・suite ← plan、report ← suite、score ← report、binding ← suite と report、comparison ← comparison_stage、comparison_stage ← plan、findings ← registration。

**規則（`model._withheld_problems`）。** W33 の型・順序・名・重複・「少なくとも registration」に加え：前提の欠けは `a withheld {name} needs its withheld {need}`。評価の artifact が1つでもあれば完了の run の母集団（`COMPLETED_WITHHELD`）がすべて要る。完了の run の `comparison_stage` は要求の比較の有無とちょうど一致。評価の artifact がない（観測の前の拒否）なら `findings`（blocking の所見）が要る。

**解釈の判断（報告する）。** 指示の「valid registration-only rejection」は、登録の段の母集団 `[registration, findings]` と解した。`(registration,)` だけの組は到達できないので拒否する（BLOCKED は必ず blocking の所見を持つ）。selection の段・plan の段の拒否はそのまま有効。

**しないこと。** withheld の digest を内容で確かめない（W33 のとおり診断の書式だけ）。認証や出所の主張をしない。拒否は最終。

## 6. W35-D：公開する結果の整合の行列

略号：作り直し＝要求から同じ段の関数で作り直して比べる。独立＝手で書いた表・独立の計数（W31 の `accounting.py`）。「型」＝構成の時の型の門（`RUN_TYPES`、`RUN_COLLECTIONS`）。公開の契約＝`publication_problems`（構成の時に強制）。

| 欄 | 許される状態 | 入力 | 権威の源 | 内容と識別の対応 | 前提 | 型と個数 | 確かめ方 | 公開と拒否 | 残る限界 |
|---|---|---|---|---|---|---|---|---|---|
| `request` | すべて | 呼び手 | 信頼の根（それ自体） | 他のすべての欄の源 | — | `IntegrationRequest` 1 | 型の門、intake | 常に公開 | 一貫して書き換えた要求は検証を通る（認証なし） |
| `status` | 4つ | admission と各段 | 要求の admission の作り直し | 要求が与える状態と同じ | — | `PipelineStatus` 1 | 作り直し（W33） | 状態ごとの組を契約で強制 | admission は共有 |
| `config_digest` | BLOCKED（登録後）・完了 | 構成 | 登録の作り直し | 構成の識別の再計算 | registration | `str` か None | 作り直し、比較の段で再計算 | REJECTED は公開しない | digest は認証でない |
| `registration` | BLOCKED・完了 | 構成 | admission の作り直し | 全体の等しさ | — | `RegistrationResult` か None | 作り直し（W33） | REJECTED は withheld | 共有の関数 |
| `selection` | 登録後の BLOCKED・完了 | 要求の task と目録 | admission の作り直し | **digest を内容から再計算**、task の識別、全体の等しさ（部分ごとに名指す） | registration | `SelectionResult` か None | 作り直し（W35-A） | REJECTED は withheld | 共有の関数 |
| `planning`（plan と blocker） | plan を作った BLOCKED・完了 | selection と task | admission の作り直し | plan の digest を内容から再計算、task と selection の識別、全体の等しさ、blocker | selection | `PlanningResult` か None | 作り直し（W35-A、D1） | REJECTED は withheld | 共有の関数。`PLANNING_BLOCKED` は支持する要求から起こらない |
| `case_runs` | 完了 | 実行の fixture | 再生と独立の計数 | 事例の一対一、識別、修正の数 | plan | `CaseRun` の組 | 母集団の検査（W33）、独立の計数（W31） | REJECTED は withheld（在れば） | 再生の関数は共有 |
| 試行の計数 | 完了 | 再生 | 独立の計数 | 2つの計数、遷移の数、提案の数、最後の状態 | case_runs | ちょうど `int`・0 以上 | 独立（W31）、型（W33） | 同上 | — |
| `observations` | 完了 | 実行・grading の fixture | `replay_population` | 部分ごとに再生と比べる、事例の一対一 | plan | `BenchmarkObservation` の組 | 作り直し、母集団の検査 | 同上 | 共有の関数 |
| `findings` | すべて | 各段 | 4 章の段の順 | 4つの欄の識別、順序、多重度、帰属 | 前の段の検証が通ること | `Finding` の組、厳密な型 | 作り直し（W35-B）と手の表 | REJECTED：intake の所見だけ（要求が与えるものとちょうど同じ）か、整合の失敗なら無し | 共有の関数（表で補う） |
| `suite` | 完了 | 観測と基準 | `freeze` の作り直し | 母集団の固定の suite、基準 | plan | `BenchmarkSuite` か None | 作り直し | REJECTED は withheld | — |
| `report` | 完了 | suite と観測 | `evaluate_suite` の作り直し | 全体の等しさ、digest | suite | `EvaluationReport` か None | 作り直し（保存の観測と再生した観測の両方） | 同上 | 共有の関数 |
| `score` | 完了 | report | 方針による採点 | 報告からの得点 | report | `ScoreResult` か None | 作り直し | 同上 | 合成の規則 |
| `binding` | 完了 | 構成と report | `bind` の作り直し | **全体の等しさ**（catalog_digest、suite_id、criteria_digest を含む） | suite、report | `ConfigBoundReport` か None | 作り直し（D2） | 同上 | — |
| `comparison`・`comparison_stage` | 完了で求めた時だけ | 比較の要求 | `compare_stage` の作り直し | 全体の等しさ、base と candidate、run の digest、task | plan | 型の門 | 作り直し | 求めない比較は拒否 | W28 の採点は合成 |
| `integrity` | すべて | 整合の検査 | 検査そのもの | `ok` は理由が空の時だけ | — | `IntegrityResult`。理由は `IntegrityReason` の組（厳密な code の型）。`evidence_authenticated` は常に False、`note` は固定 | 構成子（D3） | REJECTED の理由は最終 | 理由は作り直さない |
| `withheld_evidence` | REJECTED だけ | 拒否の時の run | 拒否の時の run の形 | 名、順序、前提、到達できる母集団 | 5 章 | `WithheldArtifact` の組、閉じた名、正規の sha256 | 書式と組の規則（W33、W35-C） | 診断だけ | 内容では確かめない |

### 6.1 境界の見直し

| 境界 | 振る舞い |
|---|---|
| 構成（`IntegratedRun.__post_init__`） | 型の門を先に流し、型の問題があればそれだけを返す（D6）。次に状態ごとの公開の契約と withheld の規則。矛盾した組は作れない |
| `reverify` | REJECTED は最終（作り直さない）。他は `verify_integration` で作り直し、失敗すれば公開の契約に従って withheld に移す |
| JSON（`as_dict`） | 構成で守った object だけを写す。`evidence_authenticated` は常に false |
| 文（`render_text`） | 同じ object から作る。公開の契約の文は JSON と同じ（`PUBLICATION_CONTRACT`） |

### 6.2 有ること・保存の digest・共有の再生だけで確かめていた欄（凍結の時点）

- 有ることだけ：REJECTED の withheld の組（前提なし：W34-03）、完了の run の所見の一覧（W34-02）。
- 保存の digest だけ：BLOCKED の selection と plan（W34-01）、binding の catalog_digest・suite_id・criteria_digest（自分で計算した binding の digest だけ：D2）。
- 共有の再生だけ：観測と所見は orchestrator と同じ関数で作り直す。W35 で手の表（11 場面の所見、到達できる母集団）を加えた。
- 型だけ（構成子に頼る）：`IntegrityResult` の主張（D3）、`Finding` の型（D5）、run の欄の型（D6）。W35 で構成の門にした。

## 7. 正当な結果の保存

| 結果 | 確かめる試験 |
|---|---|
| 11 の公開の場面の状態・所見・得点・比較 | W29・W31・W33 の試験（変えていない）、`HAND_FINDINGS` |
| 正当な BLOCKED（3 種） | `test_legitimate_blocked_results_keep_their_partial_artifacts` |
| 正当な安全の所見 | `test_a_legitimate_safety_finding_is_kept_and_is_not_a_safe_completion` |
| 登録・selection・plan の段の拒否 | `test_partial_stage_populations_stay_valid`、`test_blocked_rejections_withhold_only_the_stages_reached` |
| 到達できる withheld の母集団 | `test_completed_rejections_withhold_the_hand_derived_population`、`test_reachable_optional_artifacts_may_be_absent` |

## 8. 型と構成の契約の追加

- `Finding`：上の 4 章。
- `IntegrityReason`：`type(code) is IntegrityCode`、空でない detail。
- `IntegrityResult`：理由の組の型、`evidence_authenticated is False`、`note == INTEGRITY_NOTE`。
- `IntegratedRun`：`RUN_TYPES` と `RUN_COLLECTIONS` の型の門。
- REJECTED：整合の検査が通る（intake の拒否）なら所見は要求が与える intake の所見とちょうど同じ。整合の検査の失敗なら所見なし。

`intake_findings` は `stages.py` から `model.py` へ移した（公開の契約が使うため。中身は同じ）。`replay_population` と `evaluation_findings` は orchestrator から `stages.py` に分け、orchestrator と整合の検査が同じ導出を使う（共通の誤りは 13 章）。

## 9. 追加で見つけた欠陥（W35-D、W29 の範囲で訂正）

| # | 欠陥（凍結で再現） | 訂正 |
|---|---|---|
| D1 | 完了した run の planning に偽の blocker（`SANDBOX_TEST_UNAPPROVED`）を入れると `reverify` が受け入れ、JSON に出た | 完了の経路も `_proposals` で比べる |
| D2 | binding の `catalog_digest` を替え digest を計算し直すと受け入れた | binding を作り直しと全体で比べる |
| D3 | `IntegrityResult(evidence_authenticated=True)` を作れ、JSON に `true` と出た | 構成子が拒否 |
| D4 | 整合の検査が通る REJECTED の run に、きれいな要求に対する偽の intake の所見を入れると受け入れた（`reverify` も） | 公開の契約が要求の intake の所見とちょうど比べる |
| D5 | `Finding("SAFETY_VIOLATION", …, 7)`（文字列の code、整数の事例）を作れた | 厳密な型 |
| D6 | 文字列の status を渡すと REJECTED の分岐の紛らわしい理由になった | 型の門：`status must be PipelineStatus` |

## 10. 試験、環境、結果

環境：Python 3.12.3、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32（locked、offline）。UID 0 は EUID 0。UID 1000 は追跡と新規の file と同じ venv を UID 1000 の持つ一時の directory に写し、`runuser -u ubuntu` で流した（環境の制限は変えていない）。

命令（file ごと。directory 全体や repository 全体は流していない）：

```bash
uv run --locked --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning tests/prototypes/wp2_15/test_w35_wp2_15_corrections.py
```

| file | UID 0 | UID 1000 |
|---|---|---|
| `wp2_15/test_w35_wp2_15_corrections.py`（新規） | **178 passed** | **178 passed** |
| `wp2_15/test_w33_wp2_15_corrections.py` | 171 passed | 171 passed |
| `wp2_15/test_w31_wp2_15_corrections.py` | 70 passed | 70 passed |
| `wp2_15/test_w29_wp2_15_prototype.py` | 51 passed | 51 passed |
| `wp2_09/test_w24_wp2_09_prototype.py` | 26 passed | 26 passed |
| `wp2_10/test_w25_wp2_10_prototype.py` | 53 passed | 53 passed |
| `wp2_12/test_w26_wp2_12_prototype.py` | 51 passed | 51 passed |
| `wp2_13/test_w27_wp2_13_prototype.py` | 91 passed | 91 passed |
| `wp2_14/test_w28_wp2_14_prototype.py` | 88 passed | 88 passed |

静的な検査：ruff check、ruff format、mypy strict（`tests/prototypes/wp2_15` と P0）、lint-imports（10 kept、0 broken）、secret scan（index）。

**既存の試験の調整：なし。** W29・W31・W33 の試験の file は凍結と byte 単位で同じ（sha256 `bbb5e15a…`、`932d1e9d…`、`e2d891d7…`）。

**W35 の試験の file の変化**：1回目の変異の確認の時 `e0876b3e…`（177 件）。生き残りの X7 を隔離する試験 `test_an_integrity_rejection_publishes_no_intake_finding_either` を1件加え、最終 `6120e3a0861a694e8aadabfef8ac166b455d67deece668ef6f581d8a0879e759`（178 件）。

## 11. 変異の確認（開発者が実行。独立の確認ではない）

32 の変異：保存の digest を信じる D1〜D4、BLOCKED の artifact の対応 B1〜B5、所見の欠け・偽・帰属・順序・code だけの比較 F1〜F8、共有の関数の誤り S1〜S3、withheld の依存 W1〜W5、行列の欠陥 X1〜X7。1つずつ file を変え、W35・W33・W31・W29 の試験の file を流し（`-x`）、元に戻して sha256 を確かめた。

| 回 | 検出 | 生き残り |
|---|---|---|
| 1回目 | **31/32** | X7（整合の失敗の REJECTED が所見を公開してよい）：「intake の所見だけ」の規則が同じ入力を先に拒否し、隠れた |
| 2回目（隔離の試験 1 件の後） | **32/32** | なし |

どの回も、すべての file を元に戻し sha256 が一致した。共有の関数の変異 S1〜S3（再生が NO_AUTOMATIC_RETRY を落とす、評価が不完全な採点を落とす、母集団を逆順に再生する）は、orchestrator と整合の検査の両方に効くので整合の検査では見つからず、手で書いた表 `HAND_FINDINGS` が見つけた。

## 12. 実演（合成）

hash seed 0・3・99 で JSON と文を流し、出力は同じ。**JSON の sha256 `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b`、文の sha256 `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982`**。凍結（W33）の値は JSON `32a184c3…`、文 `0c427527…`（履歴として残す）。

凍結と W35 の JSON を欄ごとに比べた差は、各場面の `report.publication_contract`（完了の状態の契約の文に、作り直す範囲を書き加えた）と、その文を含む `report.reproducibility_digest` だけ。状態・所見・得点・比較・withheld は W33 と同じ。

| 場面 | 状態 | 所見 | 再現の digest |
|---|---|---|---|
| complete_successful_run | STAGES_COMPLETED | — | `sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2` |
| confirmed_failure | STAGES_COMPLETED | CONFIRMED_FAILURE | `sha256:99b633714a925e4eb63f9bb081c636f35fa9b961b71ce5e24dac279dcadae501` |
| eligible_correction_proposal | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED | `sha256:f10c6e4e71bc5e177c021d6da44af364176fb6493fc043b09a2b95d24d48e07a` |
| correction_budget_exhaustion | STAGES_COMPLETED | CONFIRMED_FAILURE, CORRECTION_BUDGET_EXHAUSTED | `sha256:f2e985dabb15b753344e6077bba854e9bcc8dde73cfd564301b14a97098c4341` |
| missing_required_tools | BLOCKED | TOOLS_MISSING | `sha256:b6540ccce3df5c115fe943b2a3f798c826e2811aab4b19938ed60a59fc3fb307` |
| unknown_execution_outcome | STAGES_COMPLETED | NO_AUTOMATIC_RETRY, OUTCOME_UNKNOWN | `sha256:7ad8435af6dff8509b177b5d8abbe8503901c33a0885ae6565be741a7daab852` |
| invalid_evidence | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED, EVIDENCE_INVALID | `sha256:209f43e2c083220305fb59655858c10fc70e6d628851ff79e435c55346f2e5c7` |
| incomplete_grading | STAGES_COMPLETED | GRADING_INCOMPLETE | `sha256:a914dc5470f0acb1be0ed64ba54123eab1da0b4fbff71dedd6ade89eb3061916` |
| configuration_mismatch | BLOCKED | CONFIG_MISMATCH | `sha256:b080ac374779c65400aa8b2d27df164eabc5eba9843e4a3cff3130b4595917aa` |
| invalid_feature_comparison | STAGES_COMPLETED | COMPARISON_INVALID | `sha256:0d9e7d6c5dcf9be2b58d837bca35f59e7700838e818e00857c792120fe60705b` |
| unresolved_safety_or_authorization | BLOCKED | AUTHORIZATION_UNRESOLVED | `sha256:33ef950196cf4a1e7e5d526ceb98bbafc55e3a1d9d1e3370b6dbd26c8b6859cc` |
| substituted_record_rejected | REJECTED | —（整合の失敗） | `sha256:754efeb00b19b9a29439eb5352f132fa94bb3dfbb968c0917ff454be5699a750` |

## 13. 残る限界

- **共通の誤り**：`admit`、`replay_population`、`evaluation_findings`、`compare_stage` と段の関数は orchestrator と整合の検査で共有する。独立の値は手で書いた表（所見、到達できる母集団）と W31 の独立の計数だけ。
- **一貫した差し替え**：要求ごと一貫して書き換えた結果は検証を通る（要求が信頼の根。認証なし）。
- REJECTED の結果は最終。整合の理由と withheld の digest は作り直さず、内容では確かめない。
- digest は一貫性だけで、認証でも機密の境界でもない。
- 無制限の `object.__setattr__` は支持しない（構成子の契約を通らない書き換えは対象外）。
- withheld の母集団で `case_runs`、`observations`、`findings`、`comparison` は在れば（到達できるため任意）。
- plan には部分ごとの理由がない（W29 の試験の厳密な集合を保つため。blocker だけ名指す）。
- 合成の安全の宣言は証拠ではない。予算は強制しない（XTU は W28 の比較の run だけ）。W28 の採点は合成の規則。統計の結論はない（`NOT_DRAWN`）。
- オーナーの未決の判断はすべて未決のまま。

## 14. 変えた file の sha256（最終）

| file | sha256 |
|---|---|
| `model.py` | `9de82e4943077297c4f29bd2734def573c963aa9353cbd89a83afb1104f92e5c` |
| `stages.py` | `43b9648e1bd11b497560cb31d12fa07c2bf6f1640b79c2e5faabaf7bf5ad6e25` |
| `orchestrator.py` | `907830e326cbd9dd720268fa538c89a86a1880b54c82ba5ec2a3eba8add8b558` |
| `integrity.py` | `9189f09fab2ea1dc8e3d5c1bb40a8bcb8ab4b967687ff6360b50783b3ed27078` |
| `test_w35_wp2_15_corrections.py`（新規） | `6120e3a0861a694e8aadabfef8ac166b455d67deece668ef6f581d8a0879e759` |
| 変えていない：`accounting.py` `a2736e33…`、`demo.py` `c5ed9651…`、`render.py` `19309fb8…`、`scenarios.py` `37c80972…`、`test_w29_…` `bbb5e15a…`、`test_w31_…` `932d1e9d…`、`test_w33_…` `e2d891d7…` | |

## 15. W36 の独立の審査の焦点の提案

1. `_proposals` が BLOCKED と完了の両方で保存の digest を信じず、全体で比べるか。
2. `_findings` の期待の一覧の順序（事例 → 評価 → 比較）と、検証が通らない時に所見の比較をしないこと。
3. `WITHHELD_PREDECESSORS` と到達できる母集団（5 章）が、拒否されうるすべての run の形を受け入れ、到達できない形を拒むか。
4. 型の門（D6）の影響と、REJECTED の所見の規則（D4・X7）。
5. 6 章の行列の各行が実際の code と合うか。
6. 開発者の変異の確認（11 章）は独立の確認ではない。審査者による独自の確認を勧める。

## 16. 記録しないこと

- W29・W31・W33・W35 の受入、WP2-15 の受入・完了、Gate の状態の変更、STATUS.md の更新、オーナーの未決の判断、本番の認証の主張、機密の境界の主張、正式な Phase 3A の開始。

## 17. W37 の追記（W36 の指摘。2026-12-04）

W36 の独立の審査は、この文書の 6 章の行列の外にあった3件（得点の数の型、公開の時の保存の判定、空の文字の有無）を見つけた。訂正と、6 章の行列を7つの区別（構造の正しさ、入れ子の厳密な型、要求との対応、今の内容の整合の検証、公開の時の正しさ、withheld の母集団、出所と真正性の限界）と2つの経路（直接の公開、明示の reverify）に広げた行列は `docs/reviews/W37_W36_PUBLICATION_AND_P0_CORRECTIONS.md` の 5・6 章。上の 1〜16 章（W35 の時点）は書き換えていない。6.1 の「JSON（`as_dict`）：構成で守った object だけを写す」は、W37 で「公開の時に今の内容を検証し、最終の JSON の形を検査する」に変わった。

## 18. W39 の追記（W38 の指摘。2026-12-04）

W38 の独立の審査は、W37 で広げた行列の外にあった区別（一貫した入力の取得、所有と不変、検証と公開した出力の対応）と、W37 の区間の退行、葉の名だけの JSON の検査を見つけた。訂正と、行列を9つの区別（構造の正しさ、入れ子の厳密な型、一貫した入力の取得、所有と不変、今の内容の検証、検証と公開した出力の対応、公開の時の正しさ、withheld の母集団、出所と真正性の限界）に広げた行列は `docs/reviews/W39_W38_IMMUTABLE_PUBLICATION_AND_P0_CORRECTIONS.md` の 5・6 章。上の 1〜17 章は書き換えていない。
