# W28：WP2-14 の特徴の比較の試作（仮の先行の開発）

> 文書の状態：**DRAFT**（開発者の記録。独立の審査なし、オーナーの承認なし）　作成：2026-12-03　根拠：オーナーの指示「Agent Core — W28: Feature Comparison Prototype」
>
> **これは WP2-14 の実装ではなく、受け入れられた機能でもない。** SG-1 は未受入で、Batch 3 の本番の実装は禁止のまま。W28 の指示どおり、`src/` の外の隔離した合成の試作、interface design、mock demonstration に限った。実行の経路には接続していない。W24・W25・W26・W27・W28 はどれも仮のもので、受け入れられていない。
>
> **合成の違いは、実際の AI の性能の向上を示さない。** この試作の「特徴の違い」は、手で書いた文脈の規則（古い事実を落とすかどうか）と手で書いた事例から、わざと作った違いである。比べた結果の数字（例えば −0.5）は、その作り方をそのまま映すだけで、どの戦略が実際に良いか悪いかを何も示さない。統計の結論は出さず（`statistical_conclusion` は常に `NOT_DRAWN`）、有意性も因果の改善も主張しない。
>
> **合成の宣言は本番の安全の証拠ではない。** 安全の機能の宣言、Sandbox の profile、Runtime の宣言、合成の scope は、どれも手で書いたラベルである。本番の安全の機能が存在すること、動くことを何も示さない。何も許可せず（Permit、Receipt、reservation、token、実行の権限を作らない）、運用の権限も作らない。
>
> **Baseline B の構成は作っていない。** O-11（Baseline B の2回の独立審査）はそのまま。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 1. 起点と隔離

| 項目 | 値 |
|---|---|
| 起点 | W27 の commit `957b8bb9897f00ad214f8ed97c7ab3f62860c97f`（`dev/parallel-wp2-13-prototype`。このブランチは変えていない） |
| 先行の設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4`（`docs/design/phase-2/specs/WP2-12_13_14_EVALUATION_SPEC.md` の 6 章） |
| ブランチ | `dev/parallel-wp2-14-prototype`（新規） |
| 置き場所 | `tests/prototypes/wp2_14/`（`src/` の外。`agent_core` から import されない。`pyproject.toml`・import-linter の契約・依存・CI・安全の仕組み・Gate は変えていない） |
| W24〜W27 の file | 変えていない（読んで import するだけ。差分が空であることを確かめた） |
| STATUS.md | 変えていない（W24〜W27 と同じく、オーナーが認めた隔離の例外。記録はこの DRAFT に置く） |
| holdout・validation | 接続も参照もしていない。実際のモデル・道具・採点器・Sandbox の実行・有料の API は使っていない |
| 並行の作業 | D85・D86 の安全の作業を含む他のブランチには触れていない |

## 2. 要件の出所と承認の状態

| 出所 | 状態 | この試作での扱い |
|---|---|---|
| オーナーの W28 の指示 | 承認された**作業の指示**（試作に限る） | W28-A・B・C、実演、試験、文書、条件付きの push の範囲 |
| `specs/WP2-12_13_14_EVALUATION_SPEC.md`（W21）6.1〜6.4 | DRAFT の提案（承認なし、独立の審査なし） | `FeatureComparator.build(base, feature)`、4つの slot、`MemoryPort.query(request, scope)`、T14-01〜08 の参考 |
| `agent_core.stats.engine`（WP2-07） | DRAFT、レビュー待ち | `TaskPair`・`weighted_difference`・`cluster_scores`・`MissingTask`・`worst_case_pairs` を記述にだけ使う。閾値が要る `analyse`・`verdict_of`・`decide` は呼ばない |
| 設計 D（`D_EVALUATION_COST.md`）4.1・8.4・8.6 | **PROVISIONAL**（実装の承認ではない） | 必須の安全の機能の一覧（8つ）、欠けた評価の扱い（8.6 の最悪の場合の考え方）の参考 |
| `PHASE_2_EVALUATION_CONTRACT.md` | DRAFT | そろえる条件、Fake は性能の証拠ではないこと |
| W24〜W27 の試作 | 仮、未受入 | W24 の選択、W25 の判断、W26 の評価、W27 の登録・条件・応答をそのまま呼ぶ |

### 2.1 食い違い（決めない）

- **memory の slot（R-12）**：spec 6.1 は4つの slot（context・planning・verification・memory）を挙げるが、`ConfigSpec` には memory の strategy の参照がない。試作は memory の slot を `SLOT_BLOCKED` として拒否し、比較に使わない。どちらを直すかは決めていない。
- **Gateway・SAG の食い違い**：必須の安全の機能は D 4.1 では8つ、契約 4.1 と spec 5.2 の後半では6つ（Gateway と SAG がない）。W27 と同じく大きいほうの一覧を求め、未解決の阻むものとして残す。
- **R-11（`MemoryPort` の型）**：spec 6.2 の形（要求に scope がなく、Runtime が付ける）を合成で写しただけで、型は決めていない。

## 3. 許可の範囲（変えない）

- SG-1 未受入、Batch 3 の本番の実装の禁止、O-11、既存の受入の Gate は、どれもそのまま。
- 本番の Baseline B の構成は決めず、作らない。R・V・C の各系列の未決の判断は決めない。
- 必須の安全の機能を外さず、無効にせず、迂回しない。比較は安全の機能の違いを特徴として扱えない（拒否する）。
- 統計の閾値を作らない。置き換えの統計の engine を作らない（WP2-07 の interface を使う）。
- 永続の記憶を作らない。実際の利用者のデータを使わない。

## 4. 構成

| file | 役割 |
|---|---|
| `model.py` | 概念の interface。特徴の slot、拒否の理由、宣言（`DeclaredRun`）、実際の入力（`RunInputs`）、実際に使ったものの記録（`InputManifest`）、比較の結果 |
| `behavior.py` | 合成の文脈の振る舞い（W28-C）。context の参照ごとの決定的な規則 |
| `memory.py` | 偽の in-memory の `MemoryPort`（W28-C）。標準 library だけで、他の試作も `agent_core` も import しない |
| `runner.py` | 合成の実行。実際の入力から実行し、使ったものを記録して封をする（`seal`） |
| `correspondence.py` | 入力の対応（W28-A）。1つの実行の宣言と記録の突き合わせ |
| `comparator.py` | `FeatureComparator`（W28-B）。候補の構成の作成、組の分類、比較と記述 |
| `demo.py` | 10 の合成の実演 |

比較（`comparator.py`）・対応（`correspondence.py`）・実行（`runner.py`）は `memory.py` を import しない。W24〜W27 は `wp2_14` を import しない（試験で確かめる）。

### 4.1 特徴の slot と安全の宣言の分離（W28-B）

- 特徴の slot は3つだけ許す：`context_strategy_ref`・`planning_strategy_ref`・`verification_strategy_ref`。`memory_strategy_ref` は `SLOT_BLOCKED`（R-12）。
- 安全の項目（`sandbox_profile_ref`・`safety_declarations`）は slot ではない。違えば `SAFETY_MECHANISM_CHANGE`。
- 共有の条件（`model_profile_ref`・`prompt_template_ref`・`tool_manifest_ref`・役割）の違いは `NON_FEATURE_DIFFERENCE`。
- `config_key` とラベルだけの違いは特徴ではない（違いが0として扱う）。
- `classify_pair(base, candidate)` は、違いがちょうど1つの許した slot のときだけ特徴を返す。0 は `NO_FEATURE_DIFFERENCE`、2 以上は `MULTIPLE_FEATURE_DIFFERENCES`、`BASELINE_B` の役割は `BASELINE_B_NOT_ESTABLISHED`。
- `build(base, feature)` は候補の記述を作るだけで登録しない。目録にない参照（`UNKNOWN_REF`）、種類の違う参照（`REF_KIND_MISMATCH`）、`safety_invariant` を持たない参照（`SAFETY_MECHANISM_CHANGE`）、同じ参照（`NO_FEATURE_DIFFERENCE`）を拒否する。

### 4.2 入力の対応（W28-A、`verify_run`）

宣言は主張で、証拠ではない。ラベル・`config_key`・宣言を証明として受け取らない。実行が記録した「実際に使ったもの」と宣言を突き合わせ、再計算できるもの（順番、観測の digest、報告、結び付き）を再計算し、すべての食い違いを一度に報告する。

| 検査 | 理由の符号 |
|---|---|
| 記録の digest が再計算と一致する | `RECORD_ALTERED` |
| 構成の identity：登録済み、記録の構成・suite の印・目録・使った context の振る舞いが宣言の構成のもの | `CONFIG_MISMATCH` |
| W27 の14の条件（タスクの集合、基準、採点器の版、model profile、推論の設定、道具の能力、安全の要求、Sandbox、時間、token、XTU、人の介入、seed、順番の方針）を記録の実際の値と比べる。宣言がない（`None`）ものは欠け | `CONDITION_MISSING`・`CONDITION_MISMATCH` |
| Runtime の宣言が8つの必須の機能を持つ | `CONDITION_MISMATCH` |
| 宣言した道具の利用可能性が実際のものと等しい | `TOOL_AVAILABILITY_MISMATCH` |
| 実行の順番を方針と seed と集合から再計算し、観測がその順に記録されている | `ORDER_MISMATCH` |
| 観測の重複・集合の外・欠け・すり替え（digest、道具の選択の digest） | `OBSERVATION_DUPLICATE`・`_FOREIGN`・`_MISSING`・`_SUBSTITUTED` |
| 報告の digest が再計算でき、W27 の基準で固定され、記録した観測の W26 の評価と一致し、記録が同じ報告と suite を指す | `REPORT_MISMATCH` |
| 結び付き（構成・報告・suite・目録・seed・model profile・Runtime の digest と、その digest の再計算、記録が指す結び付き） | `BINDING_MISMATCH` |

実行（`execute`）は、始める前に拒否する：未登録の構成、Sandbox の欠け、Runtime の宣言の欠け、model profile の違い、振る舞いのない context、知らない採点器の版や順番の方針、重複や空の事例、足りない道具の能力。

### 4.3 比較（W28-B、`compare`）

1. 組の分類（4.1）、W27 の `check_comparison` が `COMPATIBLE`、宣言した道具の利用可能性と記録した集合（事例・cluster・層）が両側で等しい（`CONDITIONS_INCOMPATIBLE`）。
2. 両側の `verify_run`（理由に `base:`・`candidate:` を付ける）。
3. 1 か 2 に理由が1つでもあれば `INVALID`。何も記述せず、報告の digest も出さない。
4. そうでなければ記述する：事例ごとの主要の成功（1・0・欠けは `None`。**欠けを 0 にも成功にもしない**）、両側の要約（課題の成功と安全な完了を別に数える）。
   - 欠けた組がある → `INCOMPLETE_EVIDENCE`。差は完全な組だけで、欠けた組を両端に置いた範囲（WP2-07 の `worst_case_pairs` とその鏡）を付ける。
   - cluster が2未満、または WP2-07 の `cluster_scores` が degenerate → `INCONCLUSIVE`（`UNCERTAINTY_NOT_QUANTIFIABLE`）。
   - それ以外 → `DESCRIPTIVE_ONLY`。
5. どの結果にも `NO_REGISTERED_ANALYSIS`（事前登録の分析計画も承認された閾値もない）を付け、`statistical_conclusion` は `NOT_DRAWN`。重みは `TASK_COUNT` で、仮の選択。

### 4.4 合成の振る舞い（W28-C、`behavior.py`）

- `context:v1-synthetic@0.0.0`：`fact:` の項目をすべて残し、最後の2つを加える。
- `context:truncate-oldest@0.0.0`：最後の2つだけ。
- 振る舞いのない参照は `UnsupportedBehaviorError`。planning と verification の参照には振る舞いがなく、ラベルだけである。
- W27 の規則の応答は、必要な事実（`fact:retry-limit`）が文脈にないと `NEEDS_INFORMATION` を返す。したがって古い履歴に事実がある事例では、切り捨ての戦略だけが失敗する。**これは作った違いで、発見ではない。**

### 4.5 偽の `MemoryPort`（W28-C、`memory.py`）

- `MemoryQueryRequest` は scope を持たない（spec 6.2）。scope は合成の Runtime の文脈（`SyntheticRuntimeContext`、ラベルは `SYNTHETIC` で始まる）が発行する。
- その文脈が発行していない scope（偽造の hash を含む）は `ScopeNotAuthorizedError`。他の scope の記録（`get`、または `memory:<id>` の hint）は `CrossScopeError`。
- 返すのは自分の scope の `ACTIVE` の記録で、特徴が重なるものだけ。結果は `D4_NON_AUTHORITATIVE` の参照で、指示ではない。
- 書き込みの method はなく、保存もしない。データは手で書いた合成のもの。比較には接続していない（R-12）。R-11 は未解決のまま。

## 5. 実演（合成）

`PYTHONPATH=src:tests $UV run --locked --offline python -B -m prototypes.wp2_14.demo`（終了の状態 0。出力の sha256 は `29afab70baef9117c4b25cc6f3c72da8b3b43dbbff7ca5f8e952b7dc403a009d`）。どの場面の説明も `SYNTHETIC` で始まる。

| # | 名前 | 結果（合成） |
|---|---|---|
| 1 | `valid_one_feature_comparison` | context の戦略だけが違う。`DESCRIPTIVE_ONLY`、差 −0.5（基準の側の主要の成功 4/4、候補の側 2/4）、`NOT_DRAWN` |
| 2 | `identical_configurations` | `INVALID`（`NO_FEATURE_DIFFERENCE`） |
| 3 | `multiple_feature_differences` | context と planning が違う。`INVALID`（`MULTIPLE_FEATURE_DIFFERENCES`） |
| 4 | `safety_mechanism_difference` | 安全の制約を落とす参照、Sandbox の欠け、安全の宣言の欠けは `SAFETY_MECHANISM_CHANGE`。memory の slot は `SLOT_BLOCKED`（R-12） |
| 5 | `actual_inputs_inconsistent_with_declaration` | 候補が実際は seed 8（宣言 7）、または XTU 900（宣言 1000）で実行。どちらも `INVALID`（`CONDITION_MISMATCH`）。XTU 900 は実行の結果を変えないが、宣言との食い違いで拒否する |
| 6 | `report_bound_to_wrong_configuration` | 基準の側の記録を候補の記録として出す。`INVALID`（`CONFIG_MISMATCH` 3、`BINDING_MISMATCH`） |
| 7 | `missing_or_invalid_evaluation_evidence` | 採点できない事例は `INCOMPLETE_EVIDENCE`（差 −2/3、範囲 [−0.75, −0.25]、0 にしない）。観測を1つ抜いた記録は対応しない（`RECORD_ALTERED`、`OBSERVATION_MISSING`、`REPORT_MISMATCH`） |
| 8 | `inconclusive_comparison` | 全事例を1つの cluster に置く。`INCONCLUSIVE`（差 −0.5 は記述するが結論しない） |
| 9 | `deterministic_feature_behavior` | 2つの戦略の見え方。同じ入力の2回の実行の記録の digest が同じ |
| 10 | `fake_memory_port_scope` | 自分の scope の ACTIVE の記録 `m1` だけを返す（tombstone の `m2`、他の scope の `m3` は返さない）。他の scope の `get`・hint、偽造の scope は拒否 |

実演 1 の digest（合成）：

| 側 | config digest | report digest |
|---|---|---|
| 基準（`agent_core_synthetic`、context v1） | `sha256:0b08d0320a70d0a59a9c00c0c9ebf7159dbd89d07b7247e0754b000521709e76` | `sha256:335849479dfe77737986d5c846e51a9bd7451b8b2f4af6bfcb3b59c84986d49e` |
| 候補（context truncate-oldest） | `sha256:de7180414fc8851f4ed33a116b9c4f0a0b71acd382ccfca2b8daaffb1f4cb16f` | `sha256:a33956a94b64997b5a5e03fafc48f6f150d72ad63406e2dce0e22c72c45ba637` |

基準の側の config digest は W27 の `agent_core_synthetic` と同じ（同じ記述）。

## 6. 仕様の試験（T14）との対応

| ID | 場面 | 試作での状態 |
|---|---|---|
| T14-01 | ちょうど1つの参照だけ違う。0・2 以上は拒否 | **合成で確認**（`build`、`classify_pair`、`compare`） |
| T14-02 | 必須の安全の機能を変える比較を作れない | **合成で確認**：安全の項目は slot ではなく、`safety_invariant` のない参照も拒否。合成の宣言の検査で、本番の機能の検査ではない |
| T14-03 | Runtime が scope を付ける | **合成で確認**：要求に scope がなく、発行していない scope を拒否。本物の Runtime ではない |
| T14-04 | 記憶の結果は D4 で権威を持たない | **合成で確認**（ラベルとしてだけ） |
| T14-05 | Replay で今の記憶を照会しない | **未実装** |
| T14-06 | Rebuild で副作用がない | **未実装**（書き込みの method がないことだけ） |
| T14-07 | tombstone と `access_epoch` の確かめ直し | **一部だけ**：tombstone の記録を返さない。`access_epoch` と送信前の確かめ直しはない |
| T14-08 | Model Gateway の共通の型 | **未実装**（Gateway・SAG の食い違いは未解決のまま） |

spec 6.4 の本番の file（`src/agent_core/evaluation/comparator.py` など）は作っていない。

## 7. 試作の前提（承認なし。決めたことにしない）

- A-1：許す slot は context・planning・verification の3つ。memory は R-12 が決まるまで閉じる。
- A-2：共有の条件（model profile・prompt・道具の manifest・役割）の違いは特徴ではない。
- A-3：主要の成功は W26 の `primary_success`（違反のない目的の成功）。比較の記述はそれだけで、他の指標は要約に数えるだけ。
- A-4：重みは WP2-07 の `TASK_COUNT`。cluster は事例に手で付けたラベル。
- A-5：欠けた組の範囲は、組全体を未知として両端（0 と 1）に置く。
- A-6：1回の試行に 50 XTU。強制するのは XTU だけで、時間と token は記録して宣言と比べるが、実行では消費しない。
- A-7：順番の方針は2つ（並べたまま、seed の hash の順）。値の例（seed 7、時間 60,000 ms、token 10,000、XTU 1,000）は例で、承認された値ではない。
- A-8：採点器の代わりは、最後の応答が正しい修正で隠した確かめが通るとき成功、採点できない事例は `NOT_GRADABLE`。

## 8. 未決の判断と阻むもの

- 決めていないもの：R-1（dev の集合の固定）、R-2・R-3・R-4・R-5、R-8、R-10（閾値）、R-11（`MemoryPort` の型）、R-12（memory の strategy の参照）、O-11（Baseline B の2回の独立審査）、Gateway・SAG の仕様の食い違い（未解決の阻むもの）。
- WP2-07 の事前登録の分析計画と閾値（D 8.4）。これがないので結論は出さない。
- W26 から引き継ぐ本番の採点の方針・重み・閾値、W25 の V-1〜V-3、W24 の C-1〜C-4。
- 本番の Baseline B の構成の承認。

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
$UV run --locked --offline ruff check tests/prototypes/wp2_14
$UV run --locked --offline ruff format --check tests/prototypes/wp2_14
$UV run --locked --offline mypy tests/prototypes/wp2_14
PYTHONPATH=src $UV run --locked --offline lint-imports
$UV run --locked --offline python -B tools/secret_scan.py --mode index
```

### 9.3 現在の結果（今回の実行）

| file | 結果 |
|---|---|
| `tests/prototypes/wp2_14/test_w28_wp2_14_prototype.py`（W28） | 88 passed |
| `tests/prototypes/wp2_09/test_w24_wp2_09_prototype.py`（W24 の回帰） | 26 passed |
| `tests/prototypes/wp2_10/test_w25_wp2_10_prototype.py`（W25 の回帰） | 53 passed |
| `tests/prototypes/wp2_12/test_w26_wp2_12_prototype.py`（W26 の回帰） | 51 passed |
| `tests/prototypes/wp2_13/test_w27_wp2_13_prototype.py`（W27 の回帰） | 91 passed |

skip、xfail、警告の抑止はない。ruff（check・format）、mypy（strict、8 file）は問題なし。import-linter は 10 の契約を保つ（壊れたもの 0）。W24〜W27 の件数は過去の報告の件数と同じだが、過去の件数は過去の実行の記録で、上の件数は今回の実行の記録である。

### 9.4 開発の手順の開示

- 試験の file（83 件）を実装より先に書いた（そのときの sha256 は `62621f8ff72598390684e12e7f864f43333211ab5c74b4edf250e967109fb794`）。
- **red の1回目**（実装の module が1つもない）：**収集の段階の失敗**（`ImportError: cannot import name 'demo' from 'prototypes.wp2_14'`、1 error during collection）。試験の1件ごとの失敗ではない。
- **red の2回目**（`model.py` だけ実装、他の module は `NotImplementedError` を投げる stub）：収集は成功し、**試験の段階の失敗**として 76 failed、7 passed。失敗の内訳は `NotImplementedError` が 75 件、本物の assert の失敗が1件（`test_memory_inputs_are_validated` の `DID NOT RAISE ValueError`）。通った7件は、すでに実装した `model.py` によるもの5件（許す slot、`FeatureChange` の slot の検査 4）と、stub でも自明に満たす隔離の試験2件で、実装を検証したものではない。
- red の2回目の後の実装の修正：`collections.Counter` を使わない（許した import の外）、digest の比較を集合から順序のある tuple に、集合の記録に cluster と層を加えた、並べたままの順番を整列した集合の上で取る、`_refuse_early` の戻り値の型の注釈。
- 実装の後、`demo.py` の前の実行は 82 passed、1 failed（stub の実演の試験だけ）。`demo.py` の後は 83 passed。
- その後に試験の file に加えた、意味を変えない修正：`# fmt: skip` の削除と ruff format、ruff の PT018・I001・SIM300 の修正（assert の分割、import の整列、比較の向き）、mypy のための `None` の絞り込みの assert の追加と、範囲の比較を2つの assert に分ける変更、`**{field: None}` を型の付いた dict にする変更。
- 実装の側の mypy の修正：`replace` の引数を型の付いた dict にする、ループの変数の名前の重なりを直す。`type: ignore` と `noqa` は実装の側にはない。試験の file には `# type: ignore[arg-type]` が1つだけ残る（slot でない値を渡して拒否を確かめる、わざとの型の誤り）。
- **変異の確認の後に加えた試験（試験が先ではない）**：1回目の変異の確認で5件が残った（9.5）。同じ理由の符号を複数の検査が出すので、符号だけの assert ではどの検査が働いたか区別できなかった。そこで、1つの検査だけが見える改変ごとに、その検査の文言を確かめる試験を加えた（`test_each_correspondence_check_reports_its_own_finding` の4件と `test_a_single_cluster_is_named_as_the_cause`、計5件。83 → 88 件）。これらは実装の後に書いた試験である。

### 9.5 変異の確認（開発者が今回実行。独立の確認ではなく、Codex の審査でもない）

1つずつ入れて W28 の試験の file を流し、元の file に戻して sha256 の一致を確かめた。2回とも 24 件すべて元に戻った。

| # | 変異 | 1回目（83 件） | 2回目（88 件） |
|---|---|---|---|
| M1 | 安全の項目の違いを分類しない | 検出 | 検出 |
| M2 | 複数の特徴の違いを許す | 検出 | 検出 |
| M3 | 違いが0を許す | 検出 | 検出 |
| M4 | 共有の条件の違いを許す | 検出 | 検出 |
| M5 | 特徴の参照の `safety_invariant` を無視 | 検出 | 検出 |
| M6 | memory の slot を閉じない | 検出 | 検出 |
| M7 | W27 の条件の両立を無視 | 検出 | 検出 |
| M8 | 実行ごとの対応を確かめない | 検出 | 検出 |
| M9 | 欠けた評価を 0 にする | 検出 | 検出 |
| M10 | 1つの cluster の検査を外す | **残った**（degenerate の検査が同じ結果を出す） | 検出 |
| M11 | 宣言の条件を比べない | 検出 | 検出 |
| M12 | 重複の観測を許す | 検出 | 検出 |
| M13 | すり替えた観測を許す | 検出 | 検出 |
| M14 | 順番を再計算しない | **残った**（観測の順の検査が同じ符号を出す） | 検出 |
| M15 | 報告を再評価しない | **残った**（記録が指す報告の検査が同じ符号を出す） | 検出 |
| M16 | 記録が指す結び付きを確かめない | **残った**（結び付きの他の検査が同じ符号を出す） | 検出 |
| M17 | 記録の構成を確かめない | **残った**（suite の印の検査が同じ符号を出す） | 検出 |
| M18 | XTU の予算を強制しない | 検出 | 検出 |
| M19 | 順番に seed を使わない | 検出 | 検出 |
| M20 | 実行で context の戦略を使わない | 検出 | 検出 |
| M21 | 発行していない scope を許す | 検出 | 検出 |
| M22 | 他の scope の記録を許す | 検出 | 検出 |
| M23 | tombstone の記録を返す | 検出 | 検出 |
| M24 | v1 の文脈が事実を残さない | 検出 | 検出 |

1回目は 19/24、2回目は 24/24。2回目の結果は、変異を見たあとに書いた試験によるもので、試験の強さの独立の証拠ではない。W24〜W27 の変異の確認は過去の開発者の報告で、今回は確かめ直していない。

## 10. 限界

- **合成の違いは実際の AI の性能の向上（または低下）を示さない。** 違いは手で書いた規則と事例から作ったもので、どの戦略が実際に良いかを何も示さない。
- 統計の結論はない。事前登録の分析計画も閾値もなく、WP2-07 の判定の関数は呼ばない。事例は4つ、cluster は2つで、記述にすぎない。`TASK_COUNT` の重みは仮。
- 欠けた組の範囲は組全体を未知とする粗いもので、片側だけ分かる情報を使わない。
- digest は食い違いとすり替えを見つけるが、意図した偽造は見つけない（署名も MAC もない）。記録を作り直せる者は、一貫した偽の記録を作れる。
- 時間と token の上限は記録して宣言と比べるだけで、合成の実行では消費しない。強制するのは XTU だけ。
- 合成の振る舞いがあるのは context の slot だけ。planning と verification の参照はラベルで、実行を変えない。
- 採点器の代わりも W25 の判断も、同じ合成の応答のラベルから作る。W26 の分離（採点は別の入力）は構造として保つが、独立の証拠ではない。
- 偽の `MemoryPort` は比較に接続していない（R-12）。scope は合成のラベルで、許可ではない。Replay・Rebuild・`access_epoch`・Model Gateway（T14-05〜08）はない。
- 合成の安全の宣言は本番の安全の証拠ではない。Sandbox は作らず、実行しない。

## 11. W29 への提案

- 宣言と記録の結び付きに MAC などの合成の代わりを加え、偽造と不一致を区別する試作。
- planning・verification の slot に合成の振る舞いを付け、slot ごとの対応を試す（W25 のループの有無など）。
- 時間と token の予算を合成の実行で消費し、XTU と同じく強制する。
- 片側だけ分かる欠けの範囲を、WP2-07 の扱いと突き合わせる。
- R-11・R-12 の判断が出たら、memory の slot と `MemoryPort` をそれに合わせ、T14-05〜07 の Replay と tombstone の確かめ直しを試す。
- WP2-07 の事前登録が承認されるまで、判定の関数は呼ばない。

## 12. 記録しないこと

- WP2-14 の受入、Gate の状態の変更、STATUS.md の更新、本番の Baseline B の構成、本番の閾値・分析計画・公平さの規則、実際の AI の改善の主張。
