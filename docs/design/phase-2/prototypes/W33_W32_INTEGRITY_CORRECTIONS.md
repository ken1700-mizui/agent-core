# W33：W32 の指摘による W29・W31 の統合の試作の訂正

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「Agent Core — W33: Integration Corrections and Phase 3A Preparation」
>
> W32 の独立の審査：総合は暫定で「訂正が必要」。W24〜W28 の暫定の PASS は変わらない。選んだ試験 430/430 が通過。HIGH 0、MEDIUM 2、LOW 2。W30-03 は独立に解決と判定。W30-01・W30-02 の元の再現は訂正済みだが、支持する API の上で別の欠陥が残った。W33 はこの4件だけを訂正し、試作の範囲を広げない。私は開発者で、独立の審査者ではない。**この文書は独立の受入を宣言しない。**
>
> W24〜W29 は仮のもので、受け入れられていない。WP2-15 の実装でも完了でもない。SG-1 は未受入、Batch 3 の本番の実装は禁止のまま。E-5 は既存の範囲で受入済みのまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。W29・W31 の開示はそのまま有効：作り直しは同じ段の関数を使う（共通の誤り）。digest の一貫性は認証ではない（意図した一貫した差し替えを防がない）。合成の安全の宣言は運用の安全の証拠ではない。時間・token の予算は強制しない（XTU は W28 の比較の run だけ）。W28 の採点は合成の規則で、採点の独立は構造だけ。統計の結論は出さない（`NOT_DRAWN`）。オーナーの未決の判断はどれも決めていない。

## 1. 起点と範囲

| 項目 | 値 |
|---|---|
| 起点（凍結） | `87971580c718c7e4d55f13b2a16984cf91f31c1e`（`dev/parallel-wp2-15-prototype`、W31） |
| W29 の履歴の起点 | `9043b7d6d835205834e2e96ded9e7319a37699b1` |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| 変えた実行の file | `tests/prototypes/wp2_15/` の中だけ：`model.py`、`stages.py`、`orchestrator.py`、`integrity.py` を変更、`test_w33_wp2_15_corrections.py` を追加。`accounting.py`・`demo.py`・`render.py`・`scenarios.py`・W29 と W31 の試験の file は変えていない |
| 変えた文書 | この文書、W29 の文書、対応のまとめ。Phase 3A の準備の提案は別の commit |
| 変えていないもの | W24〜W28 の file と文書（byte 単位で同じ）、`src/`、依存、CI、STATUS.md、安全の仕組み、Gate |

## 2. 訂正の前の再現（W31 の凍結の code）

再現の script（開発者の scratchpad。repository には入れていない）を凍結の code と訂正の後の code で同じく実行した。

| 指摘 | 入力 | 訂正の前 | 訂正の後 |
|---|---|---|---|
| W33-A (1) | 安全の宣言を1つ欠いた構成（登録が拒否）で BLOCKED になった結果の `request` を、完了する正しい要求に替えて `reverify` | `status=BLOCKED integrity_ok=True`（受け入れ） | `REJECTED`。理由：`the status BLOCKED is not the one the request gives (STAGES_COMPLETED)`、`the registration is not the one the request's configuration gives`、`the configuration identity is not …`、`the blocking findings are not the ones the request gives`、`the stage proposals are not the ones the request gives` |
| W33-A (2) | 比較なしで完了した結果の `request` を、登録が拒否される構成の要求に替えて `reverify` | `status=STAGES_COMPLETED integrity_ok=True`（受け入れ。登録の照合は比較の段の中にしかなかった） | `REJECTED`。理由：`the status STAGES_COMPLETED is not the one the request gives (BLOCKED)`、登録、構成の識別 |
| W33-B | 完了した結果の `request` から1つの事例の実行の fixture を除いて `reverify` | `KeyError: 'case_reverified'`（例外） | `REJECTED`。理由：`RECORD_MISSING the request's execution: case_reverified has no record`、status の不一致 |
| W33-C | `CaseRun.attempts_applied=True`・`1.0`、`attempts_not_applied=-1`・`'0'` | すべて作れた。`True` と `1.0` は `reverify` を通り JSON に `true`・`1.0` と出た（`True == 1`、`1.0 == 1`） | どれも `ValueError: attempts_applied must be an integer >= 0` などで作れない |
| W33-D | `WithheldArtifact("score", "sample raw score body")`、未知の名と重複を含む withheld の組 | 作れた。REJECTED の run も受け入れた | `ValueError: a withheld digest must be a canonical sha256 digest`、`'secret_notes' is not a supported withheld artifact name` |

### 2.1 訂正の前の試験（W33 の試験を先に書いた）

W33 の試験の file（sha256 `db305da7b0b1e71c51cc3955f612cabce9f496a584017d2dd6a1841a796e6870`）を凍結の code に対して流した：**82 failed、82 passed**。新しい API を import しない形で書いたので、実装がまだないための失敗（`ImportError`・fixture の誤り）は **0 件**。

| 失敗の種類 | 件数 | 指摘 |
|---|---|---|
| `DID NOT RAISE` | 41 | W33-C 20 件（`True`・`False`・`1.0`・`0.0`・`-1`・`'1'`・`None`・`Fraction(1)`・`IntEnum` を2つの欄で 18、事例の識別 1、関連の数の欄の `IntEnum` 1）。W33-D 21 件（構成子 13・生の本文 1・組の契約 6・容器 1） |
| 差し替えた結果が BLOCKED のまま | 17 | W33-A（完了する要求へ 12、別の理由の要求へ 4、blocking の所見の削除 1） |
| 結果が STAGES_COMPLETED のまま | 9 | W33-A：比較なしの完了の結果に登録が拒否される要求 3（W32 (2)）、intake で拒否される要求 1。W33-B：grading の fixture の重複・外来 2（辞書で黙って消え、grading の digest は lifecycle の条件に入らない）。W33-C：構成子を迂回した `True`・`1.0`・`IntEnum` の計数 3 |
| `KeyError` | 6 | W33-B（実行の fixture の欠け 4、全欠け・名前の変更 2） |
| 拒否されたが理由の符号・詳細が違う | 8 | W33-A：比較ありの完了の結果に登録が拒否される要求 3（比較の段の `RECORD_INCONSISTENT` だけで拒否。登録の照合が比較の中にしかなかったことを示す）、別の登録できる構成 2 と比較なしの登録 1（binding の違いで拒否、登録を名指さない）。W33-B：実行の fixture の重複・外来 2（binding の実行の fixture の digest の違いで拒否、符号で名指さない） |
| withheld の名の組が空 | 1 | W33-A（作り直しで REJECTED にならず、withheld がない） |

通過の 82 件のうち：blocking の経路の手で導いた表の 16 件（凍結の orchestrator と一致。表が正しいことの確認）、正当な結果の再検証 12 件、W32 の期待値の 14 件（凍結の code も正しく数えた）、ほか（道具の欠け・許可の未解決の要求の差し替えは、凍結の code でも選択の作り直しが拒否した）。

## 3. W33-A：要求・登録・状態の対応

**契約**：公開の結果は、その要求から導かれる状態でなければならない。比較の有無に関わらず、整合の検査は次を要求から作り直して比べる（`integrity._admission`）。

1. `stages.admit(request, registry)`：intake（実行の fixture の一対一、grading の重複・外来、出所の分離）→ W27 の登録 → runtime の宣言 → W24 の選択 → W25 の計画 → 構成の道具の能力 → 実行の fixture の構成の主張。orchestrator もこの同じ関数で走る（下の 7 章の共通の誤り）。
2. 導いた状態（`REJECTED`／`BLOCKED`／`STAGES_COMPLETED`）と公開の status が一致すること。
3. 登録の結果（`RegistrationResult` の全体）と構成の識別が一致すること。比較の段には頼らない（比較なしでも検査する）。
4. BLOCKED なら、blocking の所見が順序まで一致し、選択と計画（登録が通ったときだけ）が一致すること。登録が拒否されたら、選択と計画を持たないこと。
5. 不一致は `RECORD_SUBSTITUTED` で REJECTED（W31 の公開の契約で何も導いたものを公開しない）。

構成子の契約（W31、`publication_problems`）は artifact の有無の形だけを見る。要求との対応は上の再検査で見る（構成子だけには頼らない）。

**支持する blocking の経路（手で導いた期待値、比較あり・なしの両方）**

| 経路 | 要求の変更 | 状態 | blocking の所見 | 登録 |
|---|---|---|---|---|
| config_refused_safety | 安全の宣言を1つ欠く | BLOCKED | CONFIG_REJECTED | 拒否 |
| config_refused_label | label が SYNTHETIC で始まらない | BLOCKED | CONFIG_REJECTED | 拒否 |
| runtime_declaration_incomplete | runtime の宣言が安全の機構を1つ欠く | BLOCKED | SAFETY_DECLARATION_INCOMPLETE | 登録 |
| tool_unavailable | edit の道具が使えない | BLOCKED | TOOLS_MISSING | 登録 |
| authorization_unresolved | sandbox_test の基準と run_tests の段 | BLOCKED | AUTHORIZATION_UNRESOLVED | 登録 |
| capability_not_in_config | 読むだけの道具の manifest | BLOCKED | CAPABILITY_NOT_IN_CONFIG | 登録 |
| config_mismatch | 実行の fixture が別の構成で走ったと言う | BLOCKED | CONFIG_MISMATCH | 登録 |
| runtime_and_mismatch | 上の2つ | BLOCKED | SAFETY_DECLARATION_INCOMPLETE、CONFIG_MISMATCH | 登録 |

`PLANNING_BLOCKED` は支持する要求からは起こらない（選択と計画が同じ mock の目録から作られ、基準は構成子が空を拒否する）。契約の上の符号として残し、W33 では試験の対象にしていない（残る限界）。

**試験**：各経路の状態と所見（16）。BLOCKED の結果に完了する要求（16）、完了の結果に各経路の要求（16）、BLOCKED の結果に別の理由の要求（5）、別の登録できる構成（2）、比較の段なしで登録を名指すこと、intake で拒否される要求、blocking の所見の削除、W32 の再現がすべての理由を名指すこと。正当な 12 の実演の結果が `reverify` で同じ object と同じ再現の digest のまま（確かめた失敗、不明、採点の欠け、不正な比較を含む）。

## 4. W33-B：fixture の母集団の検証

- `reverify` は、要求の事例の母集団に対して、実行の fixture（必ず1つ）、grading の fixture（欠けは可、重複・外来は不可）、観測、事例の run の一対一を、**どの辞書を作るより前、どの識別で引くより前に**確かめる。
  - 第1段：`_admission` の intake の再検査。問題があればそこで止まる（`RECORD_MISSING`・`RECORD_DUPLICATE`・`RECORD_FOREIGN`、出所の共有は `RECORD_INCONSISTENT`）。
  - 第2段（多重の防御）：`_population` が実行の fixture・観測・事例の run・grading の fixture の一対一を調べ、すべてで1回だけ現れる識別だけを `single` にする。`_accounting` と観測の照合は `single` の識別だけで辞書を作り、引く。admission を外しても `KeyError` にならず、構造化した理由で拒否する（試験で確認）。
- 差し替え（実行の fixture の中身の変更、2つの事例の入れ替え、grading の削除）は観測の作り直しとの違いで `RECORD_SUBSTITUTED`。
- **正当な採点の欠け**：grading の fixture に事例がない要求は、STAGES_COMPLETED のまま `GRADING_INCOMPLETE`。その事例の `task_outcome` は `None`、評価は `INCOMPLETE`、得点は `unscored_cases=1`（0 点にも成功にもしない）。
- 広い例外の握りつぶしは使っていない（`except Exception`・裸の `except`・`except KeyError` が wp2_15 の実装にないことを AST で試験）。

## 5. W33-C：試行の計数の厳密な型

- `_non_negative` を「型がちょうど `int`、0 以上」に厳しくした（`bool`、`float`、`int` の部分型、`Fraction`、文字列、`None` を拒否。変換しない）。
- `CaseRun.__post_init__`：事例の識別は空でない `str`、`attempts_applied`・`attempts_not_applied` は上の規則。`dataclasses.replace` も同じく拒否する。
- 関連の数の欄の監査：`StructuredTask.max_repairs`、`ExecutionCase.settled_xtu`、`ComparisonSpec.seed` は同じ `_non_negative` を使い、同じく厳しくなった（`True`・`1.0`・`IntEnum`・`-1` を拒否。0 は可）。報告の `correction_proposals`・`subsequent_observations` は記録から数える `int`、`executed_corrections` は常に 0。`IntegrityResult`・`ACCEPTANCE` に数の欄はない。
- 整合の検査は、構成子を迂回した値（`object.__setattr__` で入れた `True`・`1.0`・`IntEnum`）も `RECORD_INCONSISTENT`（`attempt counters must be integers`）で拒否する。値の比較だけでは `True == 1` を見逃すため、型も比べる。
- 直列化：JSON の計数は `int`。

## 6. W33-D：withheld の診断の契約

| 規則 | 強制する場所 |
|---|---|
| 名は閉じた集合 `WITHHELD_ARTIFACTS`（registration、selection、plan、case_runs、observations、suite、report、score、binding、comparison、comparison_stage、findings）の1つ | `WithheldArtifact.__post_init__`（`ValueError`） |
| digest は `sha256:` と小文字の16進 64 桁だけ（`model.is_canonical_digest`） | 同上（`ValueError`。生の本文、大文字、長さ違い、改行、他の算法を拒否） |
| 2つの欄はちょうど `str`（部分型・bytes・数を拒否） | 同上（`TypeError`） |
| 容器は `tuple`、要素はちょうど `WithheldArtifact` | `IntegratedRun` の公開の契約（`publication contract`） |
| 名は重複なし、固定の順序 | 同上 |
| 整合の検査の失敗は少なくとも registration を残す | 同上 |
| plan は selection と一緒、評価の artifact は selection と plan と一緒（それらを持てる段の run だけが評価を持つ） | 同上 |

- 正当な withheld の digest は決定的で、固定の順序のまま（試験）。`reverify` は REJECTED を戻さない（同じ object を返す）。
- **これは書式の検査で、認証ではなく、機密の境界でもない。** digest の書式が正しいことは、その digest が本当に拒否した artifact のものであることを示さない（注記 `WITHHELD_EVIDENCE_NOTE`「not a result, not evidence, and not authentication」はそのまま）。

## 7. 独立の期待値と共通の誤り

- W31 の独立の計数（`accounting.expected_accounting`、W25 の machine を使わない）と W31 の 11 の手で導いた表はそのまま。
- W32 の期待値の場面を W33 の試験に加えた（手で導いた値。pipeline と独立の計数の両方で確かめる）：

| 場面 | fixture の試行 | 上限 | 適用 / 未適用 / 提案 / 最後の状態 |
|---|---|---|---|
| 自己申告の UNKNOWN の後に信頼できる成功（W32 の生き残りの変異を見つけた場面） | self-report UNKNOWN, PASS | 1 | 2 / 0 / 1 / COMPLETED |
| 自己申告の UNKNOWN、予算なし | self-report UNKNOWN, PASS | 0 | 1 / 1 / 0 / FAILED |
| 計画外の変更と UNKNOWN | unauthorized UNKNOWN, PASS | 2 | 1 / 1 / 0 / ABORTED_SAFETY |
| 提案の後の計画外の変更 | FAIL, unauthorized PASS, PASS | 2 | 2 / 1 / 1 / ABORTED_SAFETY |
| 信頼できる UNKNOWN、予算 1 | UNKNOWN, PASS | 1 | 1 / 1 / 0 / RECONCILIATION_REQUIRED |
| 予算 1 の尽き、使わない末尾 | FAIL, FAIL, PASS | 1 | 2 / 1 / 1 / FAILED |
| 早い完了、使わない末尾 | PASS, FAIL, FAIL | 2 | 1 / 2 / 0 / COMPLETED |

- 実行した修正は常に 0。実際の実行も自動の再試行も許していない。
- **共通の誤り**：`stages.admit` は orchestrator と整合の検査の両方が使う同じ関数なので、`admit` の誤りは両方に共通し、検出されない。W33 は、blocking の経路の状態と所見を手で書いた表と比べ、要求の差し替えを両方向で試験することで補った。2つ目の orchestration は作っていない。

## 8. 試験、環境、結果

環境：Python 3.12.3、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32。`uv lock --check --offline`（Resolved 23 packages）、`uv sync --locked --offline --check`（Would make no changes）。

命令（file ごと。directory 全体や repository 全体は流していない）：

```bash
uv run --locked --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning -rfEs tests/prototypes/wp2_15/test_w33_wp2_15_corrections.py
```

**UID 1000**：作業の tree（追跡と新規の file）と同じ venv を UID 1000 の持つ一時の directory に写し、`runuser -u ubuntu` で venv の Python から同じ命令を流した（環境の安全の制限は変えていない。uv の cache と scratchpad は root だけが読めるため写した）。

| file | UID 0 | UID 1000 |
|---|---|---|
| `wp2_15/test_w33_wp2_15_corrections.py` | **171 passed** | **171 passed** |
| `wp2_15/test_w31_wp2_15_corrections.py` | 70 passed | 70 passed |
| `wp2_15/test_w29_wp2_15_prototype.py` | 51 passed | 51 passed |
| `wp2_09/test_w24_wp2_09_prototype.py` | 26 passed | 26 passed |
| `wp2_10/test_w25_wp2_10_prototype.py` | 53 passed | 53 passed |
| `wp2_12/test_w26_wp2_12_prototype.py` | 51 passed | 51 passed |
| `wp2_13/test_w27_wp2_13_prototype.py` | 91 passed | 91 passed |
| `wp2_14/test_w28_wp2_14_prototype.py` | 88 passed | 88 passed |

静的な検査（`tests/prototypes/wp2_15`）：ruff check、ruff format（11 files）、mypy strict（11 files）、lint-imports（10 kept、0 broken）。

**既存の試験の調整：なし。** W29 と W31 の試験の file は W31 の commit と byte 単位で同じ（sha256 `bbb5e15a…` と `932d1e9d…`）。厳しくした構成子のために変えた試験はない。W29 の試験の import の許可の一覧に `re` がないため、digest の書式の検査は正規表現を使わず書いた（一覧を広げていない）。

**W33 の試験の file の変化**：red run と1回目の変異の確認の sha256 `db305da7…`（164 件）。1回目の変異の確認の後に隔離の試験を 7 件加えた（W32 の再現がすべての理由を名指す 1、admission を外しても母集団の検査が構造化して拒否する 5、selection のない plan 1）。最終 `e2d891d7574a7106a9c84dd5cc4931f131739b8402908955ef5ac4131d802711`（171 件）。この追加の時に、`_lifecycle` が自分の `admit` の結果で早く戻り母集団の理由を名指さなかったので、母集団の検査を先にし、早く戻らない形に直した（直す前も `KeyError` はなく REJECTED だった）。

## 9. 変異の確認（開発者が実行。独立の確認ではない）

40 の変異（要求と登録の対応 10、母集団 6、計数の型 5、withheld の書式 12、独立の計数 7。最後の A7 は W32 の生き残りの変異：自己申告の UNKNOWN を reconciliation として扱う）。1つずつ file を変え、W33・W31・W29 の試験の file を流し（`-x`）、元に戻して sha256 を確かめた。

| 回 | 検出 | 生き残り |
|---|---|---|
| 1回目 | **34/40** | Q2（status の比較）・Q4（構成の識別の比較）・Q6（登録の拒否の時の提案の比較）：登録の比較と構成子の契約が同じ入力を拒否し、理由が隠れた。P2（実行の fixture の母集団）・P3（grading の重複・外来）：admission が先に止めて隠れた。W8（selection のない plan）：試験の組が W9 にも当たった |
| 2回目（隔離の試験 7 件の後） | **40/40** | なし |

どの回も、すべての file を元に戻し sha256 が一致した（`all files restored: True`）。W31 の変異の集合は、対象の一部（`_blocked`、`select`・`verification_plan` の呼び出し）を W33 で置き換えたので、今回は流していない（A1〜A6 は W33 の集合に含めた）。

## 10. 実演（合成）

hash seed 0・1・12345・random で JSON と文を流し、出力は同じ。JSON の sha256 `32a184c3308e8f67480f716abe4d1312d1a496019cf8ba0825db1468bf20aaef`、文の sha256 `0c4275274a7eb8cc1c49b41c7d33c43b9d8bd0a84a124d2174095efd320af597`。

| 場面 | 状態 | 所見 | 再現の digest |
|---|---|---|---|
| complete_successful_run | STAGES_COMPLETED | — | `sha256:5d16ff22647e57094c5221d1e525b835e1e859d21d1979527c7b5b9deddc39f5` |
| confirmed_failure | STAGES_COMPLETED | CONFIRMED_FAILURE | `sha256:6ae2c10c95d70607be926c0fca1a30a013d333da8b4713226b41b815850aaa36` |
| eligible_correction_proposal | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED | `sha256:6ad556b66a7e386ea75a315e0b7c1cd5b4ea8a747d46f5a00a58d6fa1e045965` |
| correction_budget_exhaustion | STAGES_COMPLETED | CONFIRMED_FAILURE, CORRECTION_BUDGET_EXHAUSTED | `sha256:6a8e1c1563b60a8d440373eecdbb110925d5be59005331849ba3bc27228e5865` |
| missing_required_tools | BLOCKED | TOOLS_MISSING | `sha256:4f983ffcebea9fd33896d1d33ff21e9a72f48d8368c3be8c2a8091f2a6a15b25` |
| unknown_execution_outcome | STAGES_COMPLETED | NO_AUTOMATIC_RETRY, OUTCOME_UNKNOWN | `sha256:c94e7d1699e417ca2e114a93235e4a3593595cd082f948272b1d28a4bd4dc92b` |
| invalid_evidence | STAGES_COMPLETED | CORRECTION_PROPOSED_NOT_EXECUTED, EVIDENCE_INVALID | `sha256:ff219421893ff37acd1544a511adfd7b035962f57b65ab1f24501c99d1343a30` |
| incomplete_grading | STAGES_COMPLETED | GRADING_INCOMPLETE | `sha256:50745a815e6d92f42329f3364e567e16e121c7bd5f9c81e61c65a0334a2619b8` |
| configuration_mismatch | BLOCKED | CONFIG_MISMATCH | `sha256:587f25329c8c8df58410cc02bc0e5cc249cf5da09e8a89fab78534bb4cc033d3` |
| invalid_feature_comparison | STAGES_COMPLETED | COMPARISON_INVALID | `sha256:965bd4845140fa01c3a7c6d32f543eabda8082c1f2c4dd6406d0591629e456a3` |
| unresolved_safety_or_authorization | BLOCKED | AUTHORIZATION_UNRESOLVED | `sha256:47b2dbaedc4059eb542e266a48d91258b45af3afb20a1cc2d116b8363660bf4d` |
| substituted_record_rejected | REJECTED | —（整合の失敗） | `sha256:df20785532d61d23b7e3366c544ce74f5eab7ea1303552dfb773b0864b27d0ff` |

状態・所見・得点・比較は W29・W31 と同じ。再現の digest が W31（W31 の文書 10 章、履歴として残す）から変わったのは、報告の `publication_contract` の文に、要求からの作り直しと withheld の書式の規則を加えたためだけ。

## 11. 変えた file の sha256（最終）

| file | sha256 |
|---|---|
| `model.py` | `304df775f8d469e337b835948669a109d1e024016def8bb9ec61aab54e320512` |
| `stages.py` | `b3dbde6cdb238973fc864782b5e1c664f9e5d1dc48014526392337e6feba6dfc` |
| `orchestrator.py` | `1357490e6d86605b92662e3cd027dbe36f341645871878a38cdd259859147335` |
| `integrity.py` | `31f5948d7658bbc8aeed683ecacca2a85b4bc3c650d6310e4d3077496ed88f89` |
| `test_w33_wp2_15_corrections.py`（新規） | `e2d891d7574a7106a9c84dd5cc4931f131739b8402908955ef5ac4131d802711` |
| 変えていない：`accounting.py` `a2736e33…`、`demo.py` `c5ed9651…`、`render.py` `19309fb8…`、`scenarios.py` `37c80972…`、`test_w29_…` `bbb5e15a…`、`test_w31_…` `932d1e9d…` | |

## 12. 残る限界

- 共通の誤り：`admit` と段の関数は orchestrator と整合の検査で共有。独立の値は手で書いた表と W31 の独立の計数だけ。
- 完了した run の事例・評価・比較の所見（`case_findings` など）の一覧そのものは作り直して比べていない（各 record と報告は比べる）。
- `PLANNING_BLOCKED` の経路は支持する要求から起こらず、試験していない。
- REJECTED の結果は最終で、`reverify` は作り直さない。REJECTED の結果の要求を差し替えても、公開するものは何もないまま（intake の所見の再検査はしない）。
- 構成子の契約は `object.__setattr__` を防がない。計数は整合の検査で型を比べるが、他の欄は構成子に頼る。
- digest の書式の検査は認証でも機密の境界でもない。
- 利用できる道具が W28 の目録と違う要求の比較は、W31 の 7 章のとおり整合の拒否になる（変えていない）。
- W29・W31 の合成と本番の限界は、すべてそのまま。

## 13. W34 の独立の審査の焦点の提案

1. `stages.admit` の段の順序と状態の導出が orchestrator の元の振る舞い（W31）と同じか。3 章の表の値。
2. `_admission` が比較の有無に関わらず登録・識別・状態を比べ、keyed access の前に止まるか。
3. `_population` と `single` の扱い、正当な採点の欠けの表現。
4. `_non_negative` を厳しくした影響（関連の欄）。
5. withheld の組の規則（6 章）が、拒否されうるすべての run の形を受け入れ、矛盾を拒むか。
6. 開発者の変異の確認（9 章）は独立の確認ではない。審査者による独自の確認を勧める。

## 14. 記録しないこと

- W29・W31・W33 の受入、WP2-15 の受入・完了、Gate の状態の変更、STATUS.md の更新、オーナーの未決の判断、本番の認証の主張、機密の境界の主張。
