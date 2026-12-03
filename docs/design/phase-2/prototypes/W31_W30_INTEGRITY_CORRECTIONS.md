# W31：W30 の指摘による W29 の統合の試作の訂正

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「Agent Core — W31: Integrated Prototype Integrity Corrections」
>
> W30 の独立の審査は、W24〜W28 を合成の範囲で暫定の PASS とし、W29 に訂正を求めた（HIGH 0、MEDIUM 2、LOW 1。独立に選んだ試験 360/360 が通過）。W31 はその3件だけを訂正する。試作の範囲を広げない。私は開発者で、独立の審査者ではない。**この文書は独立の受入を宣言しない。**
>
> W24〜W29 は仮のもので、受け入れられていない。WP2-15 の実装でも完了でもない。SG-1 は未受入、Batch 3 の本番の実装は禁止のまま。E-5 は既存の範囲で受入済みのまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。合成の安全の宣言は運用の安全の証拠ではない。digest の一貫性は認証ではない（意図した一貫した差し替えを防がない）。時間・token の予算は強制しない。採点の独立は構造だけ。統計の結論は出さない（`NOT_DRAWN`）。これらの W29 の開示はそのまま有効。

## 1. 起点と範囲

| 項目 | 値 |
|---|---|
| 起点（凍結） | `9043b7d6d835205834e2e96ded9e7319a37699b1`（`dev/parallel-wp2-15-prototype`、W29） |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| 変えた file | `tests/prototypes/wp2_15/` の中だけ（`accounting.py` と `test_w31_wp2_15_corrections.py` を追加、`model.py`・`integrity.py`・`orchestrator.py`・`demo.py`・`scenarios.py`・`render.py`・`test_w29_wp2_15_prototype.py` を変更。`stages.py` は変えていない）と、この文書、W29 の文書、対応のまとめ |
| 変えていないもの | W24〜W28 の file と文書（byte 単位で同じことを `git diff` で確認）、`src/`、依存、CI、STATUS.md、安全の仕組み、Gate |

## 2. 訂正の前の再現（W29 の凍結の code）

再現の script（開発者の scratchpad。repository には入れていない）を、凍結の code（作業の変更を stash した状態）と訂正の後の code で同じく実行した。

| 指摘 | 訂正の前 | 訂正の後 |
|---|---|---|
| W30-01 (1)：完了の run の status を BLOCKED に替えて `reverify` | `status=BLOCKED integrity_ok=True report_public=True json_evaluation_public=True json_scoring_public=True`（受け入れられ、評価が公開のまま） | `ValueError: publication contract (BLOCKED): a BLOCKED run carries case_runs; … observations; … suite; … report; …`（作ること自体を拒否） |
| W30-01 (2)：正しく REJECTED になった差し替えの run | `json_evaluation=None` だが `obj.report_public=True obj.score_public=True obj.binding_public=True obj.comparison_public=True comparison_records=2`（返す object に評価が残る） | `obj.report_public=False obj.score_public=False obj.binding_public=False obj.comparison_public=False comparison_records=0` |
| W30-02：`attempts_not_applied` を 0 → 99 | `status=STAGES_COMPLETED integrity_ok=True`、JSON に 99 | `status=REJECTED integrity_ok=False`、事例は公開しない |
| W30-02：`case_runs` の全体を重複 | `status=STAGES_COMPLETED integrity_ok=True case_runs=4 json_cases=2`（辞書にする時に重複が黙って消える） | `status=REJECTED integrity_ok=False case_runs=0` |
| W30-03：成功の場面の説明 | `'one case verified first time, one corrected once and re-verified; …'`（提案 1、後の観測 1、実行した修正 0 なのに「修正した」と読める） | `'one case verified on its first attempt; for the other, the first attempt failed verification and gave one correction proposal, and a supplied synthetic observation was then re-verified (0 executed corrections: …)'` |

### 2.1 訂正の前の試験（W31 の試験を先に書いた）

W31 の試験の file（sha256 `5335807c8ccbce2d467d10349ef6981d68871cca88a7b29681ea40cd37ba0d62`）を凍結の code に対して流した：**44 failed、19 passed**。

| 分類 | 件数 | 内容 |
|---|---|---|
| 意味のある失敗 | **31** | `DID NOT RAISE ValueError` 15（矛盾した status と artifact の組を受け入れた：W30-01）。REJECTED でなく STAGES_COMPLETED 7（`attempts_not_applied` 99・1、`case_runs` の全体の重複・1つの重複・外来、公開の試験の not_applied_99・case_runs_duplicated：W30-02）。REJECTED の object が `config_digest` などを公開 4（差し替えの3種と orchestrator の拒否：W30-01）。`RECORD_MISSING` を報告しない 2、`RECORD_FOREIGN` を報告しない 1（W30-02）。拒否した artifact を診断として分けていない 1（W30-01）。説明に `corrected` 1（W30-03） |
| 実装がまだない | 13 | `ModuleNotFoundError: prototypes.wp2_15.accounting` 11、`FileNotFoundError: accounting.py` 1、`KeyError: 'claims'` 1 |
| 通過 | 19 | 手で導いた計数の 11 件（正しい run の計数は元から正しかった）、正当な完了の結果が公開のままの 5 件、`attempts_applied` の差し替え 2 件（W29 の検査が既に拒否）、他の事例の実行の記録 1 件 |

## 3. W31-A（W30-01）：状態に依る公開の契約

`model.publication_problems(run)` を1つの契約とし、`IntegratedRun.__post_init__` で強制する。矛盾した組は object を作れない（`ValueError: publication contract (...)`）。表示の側の filter に頼らない（返す object、property、JSON、文のどれも同じ object から作る）。

| status | 公開してよいもの | 禁止 |
|---|---|---|
| `STAGES_COMPLETED` | 登録、構成の識別（登録の digest と一致）、選択、検証の計画、事例の run、観測、suite、報告、得点、binding、比較の段（比較を求めたときだけ、そのときは必ず） | blocking・intake の所見、失敗した整合の検査、withheld の証拠 |
| `BLOCKED` | 登録。登録が通ったときだけ、構成の識別・選択・計画 | 事例の run、観測、suite、報告、得点、binding、比較、比較の段、intake の所見、失敗した整合の検査。blocking の所見が1つ以上必要 |
| `REJECTED` | 要求（入力）、intake の所見、整合の結果、withheld の証拠（digest だけ） | 構成の識別、登録、選択、計画、事例の run、観測、suite、報告、得点、binding、比較、比較の段、intake 以外の所見。intake の所見か失敗した整合の検査が必要 |

- 整合の検査が失敗した run は `model.withhold` で REJECTED として公開する。元の artifact は値を持たず、`withheld_evidence`（artifact の名と、順序と hash seed に依らない内容の digest）としてだけ残す。JSON では `withheld_evidence` と `withheld_evidence_note`（「診断だけ。結果ではなく、証拠でも認証でもない」）、文では「Withheld evidence (diagnostics only; not results)」の節。
- **拒否は最終**：`reverify(REJECTED)` は同じ object を返し、`verify_integration(REJECTED)` は元の理由を返す。
- BLOCKED の run の選択と計画は、要求から作り直して比べる（差し替えは REJECTED）。
- 報告に `publication_contract`（その status の契約の文）を加えた。
- `STAGES_COMPLETED` は段を通ったことだけで、課題の成功・安全な完了・正しい比較・受入ではない。失敗・不明・採点の欠け・不正な比較の結果は公開のまま（試験で確認）。

## 4. W31-B（W30-02）：事例の母集団と試行の計数

- **一対一**：要求の事例の母集団に対し、観測と事例の run のそれぞれで、重複（`RECORD_DUPLICATE`）、外来（`RECORD_FOREIGN`）、欠け（`RECORD_MISSING`）を報告する（`model.one_to_one_problems`）。観測の実行の記録の事例の識別が観測と違えば `RECORD_SUBSTITUTED`。
- **辞書にする前に拒否**：報告を作る `_cases` は、一対一でない観測・事例の run を辞書にせず `ValueError` にする（以前は事例の識別で辞書にして重複を黙って消していた）。
- **独立の計数**（`accounting.expected_accounting`）：W25 の machine も W29 の段の関数も呼ばず、fixture の入力と修正の上限から、適用する試行の数、適用しない数、修正の提案の数、提案の後に与えられた観測の数、最後の状態を導く。整合の検査は、事例の run の2つの計数、記録の中の証拠の遷移の数と遷移の総数、提案の数と最後の状態を、この値と比べる（`RECORD_INCONSISTENT`）。
- **不変の条件**：閉じた run（COMPLETED、FAILED、RECONCILIATION_REQUIRED、ABORTED_SAFETY）の後の試行は適用しない。適用した数＋適用しない数＝fixture の試行の数。遷移の数＝適用した数の2倍。修正の提案は実行された修正ではない（`executed_corrections` は常に 0）。

### 4.1 独立の期待値の試験（手で導いた値。段の関数を呼ばない）

| 場面 | fixture の試行 | 上限 | 適用 / 未適用 / 提案 / 提案の後の観測 / 最後の状態 |
|---|---|---|---|
| 最初の試行で成功 | PASS | 2 | 1 / 0 / 0 / 0 / COMPLETED |
| 提案の後に再検証 | FAIL, PASS | 2 | 2 / 0 / 1 / 1 / COMPLETED |
| 確かめた失敗（予算なし） | FAIL | 0 | 1 / 0 / 0 / 0 / FAILED |
| 提案だけ、後の観測なし | FAIL | 2 | 1 / 0 / 1 / 0 / RUNNING |
| 予算の尽き | FAIL, FAIL | 1 | 2 / 0 / 1 / 1 / FAILED |
| 早い終わり、使わない末尾の fixture | FAIL, FAIL, FAIL, PASS | 2 | 3 / 1 / 2 / 2 / FAILED |
| 不明、再試行しない | UNKNOWN, PASS | 2 | 1 / 1 / 0 / 0 / RECONCILIATION_REQUIRED |
| 提案の後に不明 | FAIL, UNKNOWN, PASS | 2 | 2 / 1 / 1 / 1 / RECONCILIATION_REQUIRED |
| 成功、使わない末尾の fixture | PASS, PASS | 2 | 1 / 1 / 0 / 0 / COMPLETED |
| 自己申告の後に信頼できる証拠 | self-report, PASS | 2 | 2 / 0 / 1 / 1 / COMPLETED |
| 計画外の変更で中止 | unauthorized, PASS | 2 | 1 / 1 / 0 / 0 / ABORTED_SAFETY |

各場面で、公開の object（`case_runs`）、JSON の事例、遷移の数、`executed_corrections=0`、不明のときの `NO_AUTOMATIC_RETRY` を確かめ、`accounting.expected_accounting` もこの表と一致することを別に確かめる。`accounting.py` が W25 の machine と段の関数を import しないことも試験する。

## 5. W31-C（W30-03）：修正の報告の正確さ

- 成功の場面の説明を「最初の試行で検証、もう1つの事例は最初の試行で検証に失敗して修正の提案が1つ、その後に与えられた合成の観測を再検証（実行した修正 0）」に替えた。
- 事例の識別 `case_corrected` を `case_reverified` に改名した（識別も修正を実行したと読めたため）。予算の尽きの場面の説明も「修正の提案の予算 1」とした。
- 各場面の説明が述べる計数を `demo.CLAIMS` に手で書き、JSON の場面に `claims` として出す。試験は、すべての場面で `claims` が JSON の事例の計数と、文の報告の行と一致し、`executed_corrections` が 0 であることを確かめる。

## 6. 共通の誤り（common mode）の限界

整合の検査の作り直しは、orchestrator と同じ段の関数を使う。両方に共通する誤りは見つからず、完全な正しさを独立に示せない。W31 は W30 の3件に限って独立の不変の条件を加えた（公開の契約、一対一の母集団、W25 の machine を使わない計数）。2つ目の orchestration は作っていない。`accounting.py` の W25 の優先順位の書き直しと W25 が同じく誤れば、両方が一致してしまう。本番の認証は加えておらず、内容の digest は意図した一貫した差し替えを防がない。

## 7. 試験の file を後から変えたこと（開示）

- **W29 の試験の file**（凍結の sha256 `f26f3604f6d884091e8eecb247c4eb10b5e2b610fc55feb815b82cd2e3781274` → `bbb5e15ab583a9927a13976bafa4f4cfd1745165aba9e1f64705051b657bd3fe`）：
  1. `case_corrected` → `case_reverified`（3 か所）。
  2. `test_a_substituted_report_selection_or_comparison_is_rejected`：別の選択を、REJECTED の run（W24 が search の代わりの道具を選び、比較の段が別の選択で走るため REJECTED）から取っていた。これは W30-01 の漏れに頼っていた。比較なしの要求で完了する run から取るように替えた。
  3. `test_a_stopped_run_must_not_carry_observations`：BLOCKED の run に観測を持たせると、整合の理由ではなく、契約により object を作れない（`ValueError`）ことを確かめるように替えた。
  4. import の許可と module の集合に `accounting` を加えた。
- **W31 の試験の file**（red run の sha256 `5335807c…ba0d62` → 最終 `932d1e9d9e1c573411583a1d4779470b1d7b08332cbd1ad747778c3c923e0262`）：
  - 型と書式だけ：mypy のための `_changed` と `TAMPERING` の型の注記、ruff の PT018 による assert の分割。
  - 訂正と一緒に加えた（red run の後）：完了の run の識別が登録と一致すること、BLOCKED の選択と計画の作り直し、hash seed に依らない実演の出力（subprocess で seed 0 と 1）。
  - 1回目の変異の確認の後に加えた（隔離の試験）：全 status の契約の規則、拒否は最終、独立の計数と事例の識別が差し替えを名指すこと、拒否の文の報告。
- **自分で入れて直した不具合**：最初の訂正は withheld の digest に frozenset を含む `repr()` を使い、hash seed で順序が変わった。指示どおり実演を2回流して出力の違いで見つけ、順序に依らない直列化（`_stable`）に替えた。commit の前で、push していない。
- **既存の振る舞いの観察（変えていない）**：利用できる道具が W28 の runner の目録と違う要求は、比較の段が別の選択で走るので「the comparison ran another task's selection」として REJECTED になる（不正な比較ではなく整合の拒否）。W29 からの振る舞いで、範囲を広げないため変えていない。

## 8. 試験、環境、結果

環境：Python 3.12.3（`uv run --locked --offline`）、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32、UID/EUID 0。`uv lock --check --offline`（Resolved 23 packages）、`uv sync --locked --offline --check`（Would make no changes）。

命令（file ごと。directory 全体や repository 全体は流していない）：

```bash
uv run --locked --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning -rfEs tests/prototypes/wp2_15/test_w31_wp2_15_corrections.py
```

同じ命令で `test_w29_wp2_15_prototype.py` と W24〜W28 の5つの file。

| file | 結果 |
|---|---|
| `wp2_15/test_w31_wp2_15_corrections.py` | **70 passed**（連続2回） |
| `wp2_15/test_w29_wp2_15_prototype.py` | **51 passed**（連続2回） |
| `wp2_09/test_w24_wp2_09_prototype.py` | 26 passed |
| `wp2_10/test_w25_wp2_10_prototype.py` | 53 passed |
| `wp2_12/test_w26_wp2_12_prototype.py` | 51 passed |
| `wp2_13/test_w27_wp2_13_prototype.py` | 91 passed |
| `wp2_14/test_w28_wp2_14_prototype.py` | 88 passed |

静的な検査（`tests/prototypes/wp2_15`）：ruff check（All checks passed）、ruff format（10 files already formatted）、mypy strict（no issues in 10 source files）、lint-imports（10 kept、0 broken）。

## 9. 変異の確認（開発者が実行。独立の確認ではない）

41 の変異（`model.py` 19、`accounting.py` 6、`integrity.py` 12、`demo.py` 2、`render.py` 2）。1つずつ file を変え、W31 と W29 の試験の file を流し（`-x`）、元に戻して sha256 を確かめた。

| 回 | 検出 | 生き残り |
|---|---|---|
| 1回目 | **33/41** | N8（REJECTED の intake 以外の所見）、N18（失敗した整合の検査を持つ完了・BLOCKED）、I2・I3（独立の計数の記録の検査。再演の `RECORD_SUBSTITUTED` に隠れた）、I6（実行の記録の事例の識別。同じく隠れた）、I7（`verify_integration` での拒否の最終）、R1・R2（拒否の文の表示） |
| 2回目（隔離の試験 4 件を加えた後） | **41/41** | なし |

どの回も、すべての file を元に戻し sha256 が一致した（`all files restored: True`）。W29 の変異の集合（W29 の文書 9.6）は、対象の一部（`_stopped_run`、`usable` など）を W31 で置き換えたので、今回は流していない。

## 10. 実演（合成）の更新

JSON と文をそれぞれ2回流し、出力は同じ（hash seed 0・1・12345・random でも同じ）。JSON の sha256 `776eb50fbcba5ce5de0176a7031947ba064d52614adda408225e3c3ec90c9dfb`、文の sha256 `4b75d65a0191e9d2f4b3afe75d6c48a112837428c1f23da2e4cbc9a6af7ad61b`。

| 場面 | 状態 | 所見 | 得点 | 比較 | 再現の digest |
|---|---|---|---|---|---|
| complete_successful_run | STAGES_COMPLETED | — | 1 | DESCRIPTIVE_ONLY | `sha256:bcdf40d828a17aa2255066b761e24c95c1f06bc6e0236074a1c793be2e6928ac` |
| confirmed_failure | STAGES_COMPLETED | CONFIRMED_FAILURE | 0 | 実行せず | `sha256:6a82a4f3f359c9b70cd361aa7b78cb60ec0bb638935ddb04532e4c3927a31c5e` |
| eligible_correction_proposal | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED | 0 | 実行せず | `sha256:7e5662b5cde1727c703991a444a28dcaf7174846237932a152311c326629245b` |
| correction_budget_exhaustion | STAGES_COMPLETED | CONFIRMED_FAILURE, CORRECTION_BUDGET_EXHAUSTED | 0 | 実行せず | `sha256:a0f9ef6bc453f6359ee65da8043ec5dde2bfb8e077a934d93eab2442c190a374` |
| missing_required_tools | BLOCKED | TOOLS_MISSING | — | — | `sha256:af9f85c7a2f6b019aa5a9ab2385a144a53fb8a35e87ebd989c5a717626fceb25` |
| unknown_execution_outcome | STAGES_COMPLETED | NO_AUTOMATIC_RETRY, OUTCOME_UNKNOWN | 1 | 実行せず | `sha256:eb943eeefc20001437a83a36bba647d906ded9ab0ff67bca5f852fbce633215d` |
| invalid_evidence | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED, EVIDENCE_INVALID | 1 | 実行せず | `sha256:69038038c1d73d202639742d1ef4a27c794aa66ef1cc944951a4db3103ef39f1` |
| incomplete_grading | STAGES_COMPLETED | GRADING_INCOMPLETE | なし（範囲 0〜1） | 実行せず | `sha256:f2bca5295a1ce1ea85128fc294fcbb324dd7c226bead14f7fc6cdfc1498b08e9` |
| configuration_mismatch | BLOCKED | CONFIG_MISMATCH | — | — | `sha256:d67c36c6edc6e197e8caf564fca2361c747aa832347874f990270176e1cb7adc` |
| invalid_feature_comparison | STAGES_COMPLETED | COMPARISON_INVALID | 1 | INVALID | `sha256:4863396c100a7637fe9d66fe434e55939687550fcb3b5091725b2257e056addf` |
| unresolved_safety_or_authorization | BLOCKED | AUTHORIZATION_UNRESOLVED | — | — | `sha256:de288f5b54f68b168565ff3d0c5fb2040db9d17efba81696cfe23ba11a533ebd` |
| substituted_record_rejected | REJECTED | —（整合：RECORD_SUBSTITUTED 2 件） | 公開しない | 公開しない | `sha256:1e3a6703db42ca2843b04b5578043057942390e6bc53d8060ed768fff392c2be` |

すべての再現の digest が W29（W29 の文書 5 章、履歴として残す）から変わった。報告に `withheld_evidence`・`withheld_evidence_note`・`publication_contract` を加え、事例の識別を改名し、説明を替えたためで、場面の状態・所見・得点・比較の結果は W29 と同じ。REJECTED の場面は、JSON・文・object のどれでも、評価・得点・binding・比較・事例・選択・計画を公開しない。

## 11. 変えた file の sha256（最終）

| file | sha256 |
|---|---|
| `accounting.py`（新規） | `a2736e33de919805e8776d89df4d89053be96c378c7f1c558b920ffe5bb6832f` |
| `demo.py` | `c5ed9651c87370f874385edd4ca0c6bb8e24704cc316448d7bf70762cc0e3aca` |
| `integrity.py` | `aa960252c150e90d458e70c9991629615409d8874ae5bae3fae5bbaf259cd810` |
| `model.py` | `14834558610ca87e365e2b3ca204dc0e1b7c1d45c483f9d3929265bfcd2ad0f0` |
| `orchestrator.py` | `d261ba3c95eb58de8c64b6d8eb5c3224d4df8a200617fa90e5e3931c74b1f089` |
| `render.py` | `19309fb83b7dd3c42afc824d74b43b35f5dc9ec19f652265a42fc1b994e7cc39` |
| `scenarios.py` | `37c809722725d4b955e0358e9cdab830803fdd03d6e6a5def8bf51aee47bcd7c` |
| `stages.py`（変更なし） | `de9666227bd6677bd73701590b1f71891b3c282a414dc4d10042936a3d4b3c13` |
| `test_w29_wp2_15_prototype.py` | `bbb5e15ab583a9927a13976bafa4f4cfd1745165aba9e1f64705051b657bd3fe` |
| `test_w31_wp2_15_corrections.py`（新規） | `932d1e9d9e1c573411583a1d4779470b1d7b08332cbd1ad747778c3c923e0262` |

## 12. 残る限界

- 共通の誤りの限界（6 章）。独立の不変の条件は3件の指摘の範囲だけ。
- 契約は `IntegratedRun` を作る時に強制する。Python の `object.__setattr__` で凍結の dataclass を書き換えることは防がない（試作の範囲。本番の保証ではない）。
- `withheld_evidence` の digest は診断で、証拠でも認証でもない。
- BLOCKED の run の整合は、選択と計画の作り直しだけ（登録の結果は契約の形だけを確かめる）。
- 比較の段が W28 の runner の目録の可用性で走るため、可用性の違う要求は整合の拒否になる（7 章）。
- W29 の文書 11 章の合成と本番の限界は、すべてそのまま。

## 13. W32 の独立の審査の焦点の提案

1. `model.publication_problems` の表（3 章）が、すべての status と artifact の組を覆うか。`withhold` と `reverify` の経路。
2. `accounting.expected_accounting` の W25 の優先順位の書き直しが正しいか（W25 の `machine.py` との独立の照合）。4.1 の表の値。
3. 一対一の検査と、`_cases` が辞書にする前に拒否すること。
4. `claims` と説明、計数の対応。
5. 開発者の変異の確認（9 章）は独立の確認ではない。審査者による独自の確認を勧める。

## 14. 記録しないこと

- W29・W31 の受入、WP2-15 の受入・完了、Gate の状態の変更、STATUS.md の更新、オーナーの未決の判断、本番の認証の主張。
