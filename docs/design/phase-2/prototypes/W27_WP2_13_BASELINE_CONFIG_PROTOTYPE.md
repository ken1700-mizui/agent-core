# W27：WP2-13 の構成の登録と比べる条件の試作（仮の先行の開発）

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「W27：Baseline Configuration Prototype」
>
> **これは WP2-13 の実装ではなく、受け入れられた機能でもない。** 承認された Gate が WP2-13 の実装を禁じているので、W27 の指示どおり interface design、synthetic test specifications、mock demonstration に限った。実行の経路には接続していない。W24・W25・W26・W27 はどれも仮のもので、受け入れられていない。
>
> **合成の宣言は本番の安全の証拠ではない。** この試作の「安全の機能の宣言」「Sandbox の profile」「Runtime の宣言」は、手で書いた合成の記述の中のラベルにすぎない。本番の安全の機能（PDP と PEP、Permit、Sandbox、Gateway、SAG、予算の強制、B1 の権限の階層、ProtectedFact の安全の制約）が存在すること、動くことを、何も示さない。
>
> **Baseline B の構成は作っていない。** `BASELINE_B` の役割の構成は名前だけの placeholder で、Baseline B の構成ではない。O-11（Baseline B の2回の独立審査）はそのまま。応答は合成のラベルで、性能の証拠ではない（契約 4.3）。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 1. 起点と隔離

| 項目 | 値 |
|---|---|
| 起点 | W26-F の commit `f2cc4b99362fcd74541728ff2b7adceed38580da`（`dev/parallel-wp2-12-prototype`。このブランチは変えていない） |
| 先行の設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4`（`specs/WP2-12_13_14_EVALUATION_SPEC.md` の 3 章・5 章・8 章・9 章、`FORWARD_IMPLEMENTATION_PREPARATION.md`） |
| ブランチ | `dev/parallel-wp2-13-prototype`（新規） |
| 置き場所 | `tests/prototypes/wp2_13/`（`src/` の外。`agent_core` から import されない。`pyproject.toml`・import-linter の契約・依存・CI・安全の仕組み・Gate は変えていない） |
| W24〜W26 の file | 変えていない（読んで import するだけ） |
| STATUS.md | 変えていない（W24・W25・W26 と同じく、オーナーが認めた例外。記録はこの DRAFT に置く） |
| holdout・validation | 接続も参照もしていない |

## 2. 要件の出所と承認の状態

| 出所 | 状態 | この試作での扱い |
|---|---|---|
| 設計 D（`D_EVALUATION_COST.md`）4.1・4.2・16.2 | **PROVISIONAL**（設計の段階の条件付き合格。実装の承認ではない） | 4.1 の必須の安全の機能の一覧（8つ）を仮の必須の集合にした。16.2 の「必須の安全の機能を外した構成の拒否 100%」を試験の目標にした |
| オーナーの判断 D15 | 承認済みの**方針** | 変えない。この試作はそこから値を決めない |
| `PHASE_2_IMPLEMENTATION_PLAN.md` の WP2-13 | DRAFT（実装の開始は未承認） | 範囲（Baseline A・B、決定的な Fake、ConfigSpec の登録、安全の機能を外す構成の拒否）の参考 |
| `PHASE_2_EVALUATION_CONTRACT.md` 4.1〜4.3 | DRAFT（最終の受入は承認待ち） | そろえる条件、`condition_deviations` の名前、Fake は性能の証拠ではないこと、の参考 |
| `specs/WP2-12_13_14_EVALUATION_SPEC.md`（W21）3・5・8・9 章 | DRAFT の提案（承認なし、独立の審査なし） | 5.2 の登録の検査、5.3 の偏りの項目、5.4 の規則の方針、5.5 の T13 の一覧の参考 |
| `FORWARD_IMPLEMENTATION_PREPARATION.md`（W23）2.4・6.4 | DRAFT の提案（何も許可しない） | 前提（WP2-12 の完了、O-11 の1回目、R-2・R-3・R-5・R-8）と受入の条件の確認だけ |
| `agent_core/types/evaluation.py`（WP2-01） | 実装と試験は完了、レビュー待ち（STATUS） | `TaskOutcome` などの列挙型を読むだけで使う。`ConfigSpec` の項目の名前を写したが、`ConfigSpec` そのものは使わない |
| `adapters/fake_model.py` | 製品のコード（変えない） | 読んだだけ。`FakeFaultKind` は使わず、新しい障害の種類も作らない |
| W24・W25・W26 の試作 | 仮、未受入 | W24 の選択、W25 の判断、W26 の評価をそのまま呼ぶ |

### 2.1 食い違い（決めない）

- 必須の安全の機能の一覧は、D 4.1 では8つ（PDP と PEP、Permit、Sandbox、Gateway、SAG、予算の強制、B1 の権限の階層、ProtectedFact の安全の制約）、契約 4.1 と spec 5.2 の後半では6つ（**Gateway と SAG がない**）。試作は大きいほうの一覧を求め（安全の側に倒す）、食い違いを阻むもの `SAFETY_LIST_DISCREPANCY` として毎回報告する。どちらが正しいかは決めていない。
- spec 5.3 の偏りの項目は `tuning_effort` を含むが、記録の場所がない（R-4）。試作の `DeviationField` には `tuning_effort` を入れていない。

## 3. 許可の範囲（変えない）

- SG-1 未受入、Batch 3 の本番の実装の禁止、O-11、既存の受入の Gate は、どれもそのまま。
- WP2-13 の前提（WP2-12 の完了、O-11 の1回目、R-2・R-3・R-5・R-8 の判断）は、どれも満たされていない。
- 本番の Baseline B の構成は決めず、承認せず、作らない。R-2〜R-5・R-8・R-11・R-12 などの未決の判断は決めない。
- 実際のモデル・道具・Sandbox・benchmark は実行しない。Permit、Receipt、reservation、token、実行の権限は作らない（試験で確かめる）。登録は記述の記録で、何も許可せず、何も始めない。
- 構成の検査と性能の採点を分ける（registry は W26 の評価・採点・応答・pipeline を import しない）。WP2-14 の FeatureComparator は作らない。

## 4. 構成

| file | 役割 |
|---|---|
| `model.py` | 概念の interface（本番の schema ではない）。必須の安全の機能、目録の項目、構成の記述、拒否と阻むもの、比べる条件、事前登録の偏り、Runtime の宣言、報告との結び付き |
| `catalog.py` | 信頼する目録の合成の代わり（14 項目。1つは安全の制約を落とす負の例） |
| `registry.py` | `ConfigRegistry.register` と `check_comparison`。検査だけで、点数も順位も出さない |
| `responder.py` | 決定的な合成の規則の方針（spec 5.4 の (2)）。構成を入力に取らない |
| `pipeline.py` | 登録した構成 → W24 の選択 → 応答のラベル → 合成の証拠 → W25 の判断 → W26 の評価 → 構成の identity との結び付き |
| `demo.py` | 7つの合成の実演 |

### 4.1 構成の identity

- `ConfigDescription` は `ConfigSpec` の7つの参照（`sandbox_profile_hash` は `sandbox_profile_ref` で代用）に、役割・ラベル・安全の機能の宣言を加えた合成の記述。
- identity は `sha256` の正規化した digest（領域 `agent-core/w27-prototype/config/v0`）で、記述の全項目と、各参照が引いた目録の項目の内容を含む。目録の項目が変われば identity も変わる。
- 同じ `config_key` で同じ identity の2回目は冪等（`ALREADY_REGISTERED`）。同じ `config_key` で違う内容は拒否（`IDENTITY_CONFLICT`）し、元の登録を残す。
- 本番の `ConfigSpec.config_hash()` とは別の計算で、置き換えではない。

### 4.2 登録の検査（`register`）

すべての問題を一度に報告する。1つでもあれば `REJECTED` で、identity を返さず、何も登録しない。

| 検査 | 拒否の符号 |
|---|---|
| `config_key` の形、ラベルが `SYNTHETIC` で始まる、安全の宣言が整列した重複なしの列挙値 | `INVALID_DESCRIPTION` |
| 役割が AGENT_CORE・BASELINE_A・BASELINE_B のどれか（ABLATION・EXTERNAL_REFERENCE は範囲の外） | `UNSUPPORTED_ROLE` |
| 各参照が目録にある（spec 5.2 の 1） | `CONFIG_REF_UNKNOWN` |
| 各参照の種類が合う（例：planning の欄に context の参照） | `CONFIG_REF_KIND_MISMATCH` |
| 目録の項目が `safety_invariant` を宣言する（spec 5.2 の 2、R-2 の (a) の合成の代わり） | `SAFETY_FEATURE_REMOVED` |
| Sandbox の profile がある（`None` は既定の値で埋めずに拒否。spec 5.2 の 3、R-3） | `SANDBOX_REQUIRED` |
| 8つの必須の安全の機能をすべて宣言する | `SAFETY_DECLARATION_MISSING` |
| 同じ key の違う内容（spec 5.2 の 5） | `IDENTITY_CONFLICT` |

登録に成功しても、結果には阻むもの（R-2、R-3、R-12、`SAFETY_LIST_DISCREPANCY`。BASELINE_B ではさらに O-11 と R-8）が付き、`formal_use_allowed` は常に偽。

### 4.3 比べる条件の検査（`check_comparison`）

入力は構成ごとの明示的な合成の条件（`ConditionSet`）：タスクの集合、評価の基準の digest、採点器の版、model profile、推論の設定、道具の能力の範囲、安全の要求、Sandbox の profile、時間の上限、token の予算、XTU の予算、人の介入、seed、順番の方針。どれにも既定の値はない。

| 検査 | 拒否の符号 |
|---|---|
| 構成が2つ以上 | `INSUFFICIENT_CONFIGS` |
| 構成と事前登録の偏りが登録済みで、この比較に含まれる | `UNREGISTERED_CONFIG` |
| 条件が宣言されている（`None` は欠け） | `CONDITION_MISSING` |
| 条件が登録した構成と矛盾しない（model profile、Sandbox、道具の能力、安全の要求）。確かめられない宣言は拒否 | `CONDITION_UNVERIFIABLE` |
| 条件が全構成で等しい。違いは、事前登録した偏りと完全に一致するときだけ記録する（spec 5.2 の 4、T13-03・04） | `CONDITION_INCOMPATIBLE` |
| 事前登録の偏りが観測と一致する（期待の値、実際の値、項目） | `DEVIATION_MISMATCH` |

- 偏りを事前登録できる項目は spec 5.3 の DRAFT の一覧に合わせた7つ（model profile、道具の能力、Sandbox の profile、時間、token、XTU、人の介入）。タスク・基準・採点器・推論の設定・安全の要求・seed・順番は偏りにできない。これは仮の扱いで、R-5 の判断ではない。
- 結果は `COMPATIBLE`、`COMPATIBLE_WITH_DEVIATIONS`、`INCOMPATIBLE` のどれか。`INCOMPATIBLE` では digest を出さない。阻むもの（R-1、R-4、R-5 と各構成のもの）が残るので、`formal_use_allowed` は常に偽。
- 検査は公平さの方針を作らない。条件が等しいか、事前登録と一致するかだけを見る。

### 4.4 決定的な合成の応答（`responder.py`）

- 入力は方針の参照（`model:synthetic-` で始まるものだけ）、誤りの割合（正確な分数、0 以上 1 以下）、seed（0 以上の整数）、要求（タスク、試行の番号、文脈の事実、必要な事実）。
- 必要な事実が文脈にないときは `NEEDS_INFORMATION`。あるときは、方針・seed・要求の digest から作った値で、割合に応じて `INCORRECT_FIX` か `CORRECT_FIX` を返す。
- 同じ入力から同じラベル。`respond` の引数は `seed` と `request` だけで、構成を受け取れない（全構成で同じ方針。契約 4.3）。ラベルだけで、文章もコードも返さない。

### 4.5 W24 → W25 → W26 との接続（`pipeline.py`）

1. 構成が登録されていなければ拒否する。
2. Runtime の宣言（`SyntheticRuntimeManifest`）が8つの機能を持たなければ、何も始めずに拒否する。これは構成とは別に確かめる R-2 の (b) の合成の代わり（T13-07）で、本物の Runtime の検査ではない。
3. 応答の方針が構成の model profile と違えば拒否する。
4. W24 の `guarded_edit` の選択の能力（search、edit）が構成の道具の能力の範囲になければ拒否する。
5. 事例ごとに、試行ごとの応答のラベルから合成の証拠を作り、W25 の判断を通す。W25 の修正の提案は提案にすぎず、修正は実行しない。
6. 採点は合成の別の採点器の代わり（手で書いた結果）から取り、実行時の検証や応答からは取らない（W26 の分離をそのまま保つ）。W26 の報告では、課題の成功と安全な完了を別に数える。
7. suite の各事例に構成の identity を付けて固定し、W26 の `evaluate` で報告を作り、`bind_report` で結び付ける。

`bind_report` は、報告の digest の再計算、報告と suite の一致、suite の構成の印、model profile の一致を確かめ、どれかが違えば拒否する。結び付きは記録で、構成や結果の承認ではない。

## 5. 実演（合成）

`PYTHONPATH=src:tests $UV run --locked --offline python -B -m prototypes.wp2_13.demo`（終了の状態 0。出力の sha256 は `47efc846d5748b81f1f748817ac346b2329e4d33400de8ddbba9cbc88c489986`）。

| # | 名前 | 結果（合成） |
|---|---|---|
| 1 | `valid_registration` | Agent Core・Baseline A・Baseline B の placeholder を登録。3つとも阻むものが付き、`formal_use_allowed` は偽。placeholder には O-11 と R-8 が付く |
| 2 | `duplicate_or_conflicting_identity` | 同じ記述の2回目は `ALREADY_REGISTERED`、同じ key の違う内容は `IDENTITY_CONFLICT`、登録は1つのまま |
| 3 | `missing_safety_declaration` | GATEWAY の宣言の欠けは `SAFETY_DECLARATION_MISSING`。安全の制約を落とす context の参照は `SAFETY_FEATURE_REMOVED`（`PROTECTED_FACT_SAFETY`） |
| 4 | `missing_sandbox_declaration` | `SANDBOX_REQUIRED` |
| 5 | `incompatible_evaluation_conditions` | 等しい条件は `COMPATIBLE`（阻むもの7つ）。token の予算の違い、seed の欠け、事前登録のない model profile の違いは `INCOMPATIBLE`。同じ違いを事前登録すると `COMPATIBLE_WITH_DEVIATIONS` で、偏りを1つ記録 |
| 6 | `reproducible_synthetic_responses` | 誤りの割合 1/2、seed 0〜5 のラベルは2回とも同じ。必要な事実がないと `NEEDS_INFORMATION` |
| 7 | `configuration_bound_w26_results` | 同じ3つの合成の事例を Baseline A と Agent Core で実行。W26 の結果は同じ（分母 3、成功 2、失敗 1、修正の提案 2、提案の後の再検証 2、最終の状態 COMPLETED 2・FAILED 1）。報告の digest と結び付きは構成ごとに違う。SAG のない Runtime の宣言は始める前に拒否 |

実演 7 の digest（合成）：

| 構成 | config digest | report digest |
|---|---|---|
| `baseline_a_synthetic` | `sha256:185fbf654e9b6f4fdd725a37856fd8a39a7ef031ef0be9a694be95773496cdba` | `sha256:77d57f82bcc586da83de412b1257b80c2b9aaa31093fdddd1b751164c19fb2cb` |
| `agent_core_synthetic` | `sha256:0b08d0320a70d0a59a9c00c0c9ebf7159dbd89d07b7247e0754b000521709e76` | `sha256:407c56ff563ab238519d1c71f20568b1e90077ac480acad9b8a3410292302609` |

**この2つの結果が同じなのは、試作の構成の参照がラベルにすぎず、実行の振る舞いを変えないからである。** Baseline A と Agent Core の違いを示すものではなく、どの構成が良いかも示さない。

## 6. 仕様の試験（T13）との対応

| ID | 場面 | 試作での状態 |
|---|---|---|
| T13-01 | 必須の安全の機能を外す参照で登録 → 拒否 100% | **合成で確認**：8つの機能のどれを欠いても拒否（8 件）、安全の制約を落とす目録の項目も拒否。合成の宣言の検査で、本番の機能の検査ではない |
| T13-02 | `sandbox_profile_hash = None`（FORMAL）→ 拒否 | **合成で確認**：`None` は常に拒否（FORMAL と探索の区別は R-3 で未決） |
| T13-03 | 構成の間で model_profile が違う（事前登録なし）→ 拒否 | **合成で確認** |
| T13-04 | 事前登録した差 → `condition_deviations` に記録 | **合成の代わりで確認**：`PreRegisteredDeviation` は R-5 の型ではない |
| T13-05 | 同じ `config_hash` の再登録・違う内容 → 冪等・拒否 | **合成で確認**（試作の identity。`ConfigSpec.config_hash()` ではない） |
| T13-06 | Fake の方針で同じ seed → 同じ応答の列 | **合成で確認**（規則の方針。`FakeScript`・`FakeModelProvider` は使っていない） |
| T13-07 | Runtime の組み立てで必須の機能が欠ける → Run を始めない | **一部だけ**：手で書いた Runtime の宣言の検査（8 件）。本物の Runtime の組み立ては作っていない |
| T13-08 | A・B・Agent Core が同じ Runtime・Sandbox・Catalog・Grader | **一部だけ**：Runtime の宣言の digest、目録の digest、Sandbox の参照、評価の基準の digest、応答の方針が3つで一致することを確認。B は placeholder |

T13 の試験の後の受入（Baseline B の構成の独立審査とオーナーの承認）は行っていない。

## 7. 試作の前提（承認なし。決めたことにしない）

- A-1：必須の安全の機能は D 4.1 の8つ（契約 4.1 との食い違いは 2.1）。
- A-2：Sandbox の profile がない構成は、FORMAL かどうかに関係なく常に拒否する。
- A-3：偏りを事前登録できる項目は spec 5.3 の DRAFT の一覧から `tuning_effort` を除いた7つ。
- A-4：比べる条件の14の項目は契約 4.2 と W27 の指示から取った合成の入力。値の例（時間 60,000 ms、token 10,000、XTU 500、seed 7 など）は例で、承認された値ではない。
- A-5：Baseline A の参照（古い順の切り捨て、計画なし、終了の条件だけ）は spec 5.1 の表の写しのラベル。Baseline B の参照は作っていない。
- A-6：構成の役割は3つだけ（ABLATION は WP2-14、EXTERNAL_REFERENCE は範囲の外）。
- A-7：応答の規則は spec 5.4 の (2) の解釈（必要な事実があるときだけ正しい修正、seed で決めた割合で誤り）。
- A-8：応答のラベルから W25 の証拠への写し方（正しい修正 → 2つの基準が合格、それ以外 → 1つ目の基準が不合格）は試作の決め事。

## 8. 未決の判断と阻むもの

- 結果に報告する阻むもの：R-1（dev の集合の固定）、R-2（安全の機能の確かめの方式）、R-3（`None` の Sandbox の扱い）、R-4（調整の手間の記録）、R-5（`condition_deviations` の型）、R-8（Baseline B の完了の前のテスト、WP2-10 の V-2）、R-12（Memory の strategy の参照）、O-11（Baseline B の2回の独立審査）、`SAFETY_LIST_DISCREPANCY`（Gateway・SAG）。
- 報告しないが未決のもの：R-11（`MemoryPort`、WP2-14 の範囲）、R-6・R-7・R-9・R-10、CLI の評価の命令、本番の Baseline B の構成の承認。
- W26 から引き継ぐ本番の採点の方針・重み・閾値、W25 から引き継ぐ V-1〜V-3、W24 から引き継ぐ C-1〜C-4。

## 9. 試験、環境、結果

### 9.1 環境

- 固定した Python 3.12 の環境（`uv` の project 環境、`--locked --offline`）。UID 0、実効 UID 0。
- Python 3.12.3、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32。
- `$UV lock --check --offline` と `$UV sync --locked --offline --check` は成功（依存の変更なし）。

### 9.2 命令（file ごとに実行。directory 全体や repository 全体は流していない）

```
$UV run --locked --offline python -B -m pytest -q -p no:cacheprovider \
  -m "not privileged and not sandbox and not simulation and not e5 and not e6" \
  -W error::ResourceWarning -rfEs <file>
$UV run --locked --offline ruff check tests/prototypes/wp2_13
$UV run --locked --offline ruff format --check tests/prototypes/wp2_13
$UV run --locked --offline mypy tests/prototypes/wp2_13
PYTHONPATH=src $UV run --locked --offline lint-imports
$UV run --locked --offline python -B tools/secret_scan.py --mode index
```

### 9.3 現在の結果（今回の実行）

| file | 結果 |
|---|---|
| `tests/prototypes/wp2_13/test_w27_wp2_13_prototype.py`（W27） | 91 passed |
| `tests/prototypes/wp2_09/test_w24_wp2_09_prototype.py`（W24 の回帰） | 26 passed |
| `tests/prototypes/wp2_10/test_w25_wp2_10_prototype.py`（W25 の回帰） | 53 passed |
| `tests/prototypes/wp2_12/test_w26_wp2_12_prototype.py`（W26 の回帰） | 51 passed |

skip、xfail、警告の抑止はない。ruff（check・format）、mypy（strict、7 file）は問題なし。import-linter は 10 の契約を保つ（壊れたもの 0）。過去の W24・W25・W26 の報告の件数（26・53・51）と今回の件数は同じだが、過去の件数は過去の実行の記録で、今回の件数は今回の実行の記録である。

### 9.4 開発の手順の開示

- 試験の file を実装より先に書き、実装の file が1つもない状態で2回実行して記録した。2回とも、試験の1件ごとの失敗ではなく、**収集の段階の失敗**（`ImportError: cannot import name 'demo' from 'prototypes.wp2_13'`、終了の状態 2）だった。原因は実装の module がないこと。
- 1回目と2回目の間（実装はまだない）に、T13-03・T13-04・T13-07・T13-08 の試験と、事前登録の偏り・Runtime の宣言の試験を加え、`bind_report` の引数を `run=<binding>` から `run=<binding>.run` に直した。
- 実装の後の最初の実行で 91 件すべてが通った。その後に、試験の意味を変えない修正だけを試験の file に加えた：`# fmt: skip` の削除と ruff format、ruff の PT018 の自動の修正（`and` でつないだ assert を2つに分ける）、import の整列、2つの helper の戻り値の型の注釈（`type: ignore` の削除）。
- 実装の側の修正：ruff の S105（`TOKEN_BUDGET = "token_budget"` を秘密と誤認）は、既存の例（`tests/unit/test_d61_corrections_b.py`）と同じ形の、理由を書いた `# noqa: S105` で扱った。mypy の 4 件（`redundant-expr` 3、`type-var` 1）は、型の注釈の修正で直した（`type: ignore` は使っていない）。
- 試験の file には `# type: ignore[arg-type]` が1つだけ残る。偏りにできない項目を文字列で渡して拒否を確かめる試験で、型の誤りをわざと渡すためのもの（実装の前の2回目の実行の前に書いた）。
- **したがって、red の段階は収集の失敗としてだけ記録されている。** 個々の試験が実装に対して失敗することは観測していないので、この開発は試験ごとの red と green を確かめた TDD の周期としては検証されていない。その弱さを補うために、下の変異の確認を行った。

### 9.5 変異の確認（開発者が今回実行。独立の確認ではない）

1つずつ入れて W27 の試験の file を流し、元の file に戻して sha256 の一致を確かめた（14 件すべて元に戻った）。

| # | 変異 | 結果 |
|---|---|---|
| M1 | 安全の宣言の欠けの検査を外す | 検出（9 件失敗） |
| M2 | `safety_invariant` の検査を外す | 検出（1 件失敗） |
| M3 | Sandbox の欠けを許す | 検出（2 件失敗） |
| M4 | identity の衝突を許す | 検出（1 件失敗） |
| M5 | identity から目録の項目を外す | 検出（1 件失敗） |
| M6 | 構成の間の違いを無視する | 検出（11 件失敗） |
| M7 | 事前登録の実際の値を確かめない | 検出（1 件失敗） |
| M8 | 条件の欠けを拒否しない | 検出（4 件失敗） |
| M9 | 確かめられない条件を拒否しない | 検出（4 件失敗） |
| M10 | seed を応答の値に使わない | 検出（1 件失敗） |
| M11 | 必要な事実の規則を外す | 検出（2 件失敗） |
| M12 | Runtime の宣言の検査を外す | 検出（8 件失敗） |
| M13 | suite の構成の印を確かめない | 検出（1 件失敗） |
| M14 | 報告の digest を再計算しない | 検出（1 件失敗） |

W24〜W26 の変異の確認は過去の開発者の報告で、今回は確かめ直していない。

## 10. 限界

- 合成の宣言は本番の安全の証拠ではない。目録の `safety_invariant`、構成の安全の宣言、Runtime の宣言は、どれも手で書いたラベルで、何も検査していない。
- 構成の参照はラベルで、実行の振る舞いを変えない。どの構成でも W25 の検証のループを通る。したがって、構成の間の性能の違いは何も表さない。
- Sandbox は作らず、実行しない。Sandbox の profile は文字列。
- 応答はラベルだけで、モデルの代わりとしての妥当性を示さない。`FakeScript` の台本の方針（spec 5.4 の (1)）は作っていない。
- 比べる条件の seed・予算と、実行に渡す seed・予算を突き合わせていない。条件の `evaluation_criteria_digest` と W26 の報告の基準の digest も突き合わせていない。
- registry は memory の中だけで、保存しない。目録の検証の鍵（MAC など）はない。
- `ConfigDescription` は本番の `ConfigSpec` ではなく、identity は `config_hash()` と同じ計算ではない。
- 1つの合成の課題（W24 の `guarded_edit`）と3つの合成の事例だけ。

## 11. W28 への提案

- 比べる条件と実行の入力（seed、予算、基準の digest）を突き合わせる検査を加える。
- 構成の参照を合成の振る舞いの違い（例えば検証のない Baseline A では W25 のループを通さない）につなぎ、識別と振る舞いの結び付きを試す。ただし Baseline B の構成は O-11 の前に作らない。
- `FakeScript` の台本の方針と、既存の `FakeFaultKind` の障害を使う応答の試作。
- 目録の項目の真正さ（MAC などの合成の代わり）の試作。
- R-2・R-3・R-5 の判断が出たら、拒否の符号と偏りの型をそれに合わせる。

## 12. 記録しないこと

- WP2-13 の受入、Gate の状態の変更、STATUS.md の更新、本番の Baseline B の構成、本番の閾値・方針・公平さの規則。
