# W45：W44 の指摘の訂正（権威ある状態の所有と、一貫した公開）

> **状態：DRAFT。** この文書は、W44 の独立の審査が出した3件（W44-01 MEDIUM、W44-02 MEDIUM、W44-03 LOW）の訂正と、その証拠を記録する。**W45 の完了は、W46 の独立の審査を受ける準備ができたという意味であって、独立の受入ではない。** W29 は W46 まで受け入れられていない。どの Gate も合格にしていない。Phase 2 は 9/15 のまま。P0 の準備と P1 の文書の受入はどちらも変わらない。
>
> **範囲：**
> - 変えたもの：WP2-15 の試作の `tests/prototypes/wp2_15/model.py`、新しい試験 `test_w45_wp2_15_corrections.py`、この文書。
> - 既存の試験の変更は 1 件だけ：`test_w43_wp2_15_corrections.py` の 1 つの試験。訂正後の所有の約束と正面から矛盾するので、変える前に理由を記録してから適合させた（§7.3）。
> - 変えていないもの：`src`、W24〜W28、P0 の資料、P1 の文書、依存、CI、`STATUS.md`、`AGENTS.md`、`CLAUDE.md`、正式の受入の Gate、安全の branch と D105 の作業。
> - **push も CI も行っていない。**

## 1. 起点と最終の SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点 | `9f8c409790764d6e8189f1088be8ded9c5035457`（期待と一致。local と remote が同じで、作業の木は清潔） |
| W43 の実装 | `775eb52ee85cd4d87e3ae54f8963a9a8e21643ed`（起点の祖先） |
| W41 の基準 | `511efc65866953f70c56472774521a4e77a80f30`（起点の祖先） |
| W39 の基準 | `20c7028f0ba544f979bd44c4ac8f9c443a05e964`（起点の祖先） |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| W45 の commit 1（実装と試験） | `7c7ef7742a90c811e195ee5bc70e728c2b147841`（親は起点。secret scan は rc=0） |
| W45 の commit 2（文書：この文書） | この文書を含む commit（親は commit 1。自身の SHA は文書の中に書けないので報告で示す） |
| remote | `9f8c409` のまま（push していない） |

## 2. 元の再現（W45-A）

**再現の方法：**
- 実装を変える前に、凍結した W43（起点 `9f8c409`）で3件とも再現した。訂正後の木でも同じスクリプトを走らせた。
- 使ったのは普通の操作だけである：
  - W24・W26・W29 の初期化子と復元の method；
  - `dataclasses.replace`、`copy`、`pickle`；
  - 辞書の参照と `publish_verified`。
- 非公開の属性への書き込み、`object.__setattr__`、検証の関数の差し替えは使っていない。
- W44-01 の切り替えの点は、`threading.Event` と `sys.setprofile` で決定的に置いた。`sys.setprofile` は呼び出しの境界を観察するだけで、走る内容は変えない。

**ファイル（`$S` は開発者の手元の作業の場所で、repository の外。記録は `$S/logs/` にある）：**
- スクリプト：`$S/w45_repro.py`
- 記録：`W45_repro_before.log`（凍結した W43）、`W45_repro_after.log`（W45 の木）

### 2.1 W44 の指摘

| 指摘 | 重さ | 場所（W43） | 内容 |
|---|---|---|---|
| W44-01 | MEDIUM | `model.py:1355`・`1356`・`1385`（`_snapshot` と `_publishable_body`） | 公開の時点の写しが、外から変えられる W24・W26 の object を1つずつ順に写していた。そのため、どの瞬間にも存在しなかった状態を公開できた |
| W44-02 | MEDIUM | `model.py:540`（`IntegrationRequest` と `__post_init__`） | 受入は frozen dataclass をそのまま共有していた。受入の後に、呼び出し側が持つ `TaskInput` を再初期化すると、request・run・次の公開が変わった |
| W44-03 | LOW | `model.py:131`・`145`・`149`・`1357` | 既存の object に生成された `__setstate__` を使うと、守られた `__init__` を迂回して中身を差し替えられた。`__wrapped__` は生成された初期化子を `inspect.unwrap` に晒していた |

### 2.2 W44-01（混ざった状態の公開）

完了した正当な run を使った。2つの状態は次のとおり。

| | `selection.task_id` | `score` の mean・lower・upper |
|---|---|---|
| 状態 A | 正しい | すべて `"0"`（誤り） |
| 状態 B | `"another-task"`（誤り） | 元の正しい値 |

状態は、run が渡した object に W24・W26 の `__init__` を呼んで作った。

| 段階 | 凍結した W43 | W45 |
|---|---|---|
| 基準の公開 | `('STAGES_COMPLETED', True, '1')` | 同じ |
| 状態 A だけ | `PublicationError`（the score is not the report's …） | run は状態 A にならない。渡された object は run 自身の写しなので、`('STAGES_COMPLETED', True, '1')` |
| 状態 B だけ | `PublicationError`（the W24 selection does not match …） | 同様に run は変わらない |
| 状態 A で公開を始め、得点の取得のときに B へ切り替える（selection を誤りに → 得点を正しく。両方が正しい瞬間はない） | **`('STAGES_COMPLETED', True, '1')`**（W44 と同じ結果を再現した）。公開の前の run は `task_id` が正しく mean が `0`、公開の後の run は `task_id` が `another-task` で mean が `1` | 公開の前・最中・後のどれも、run 自身の状態の公開と同じ。外の object は確かに A と B を通った（試験で確認） |
| 対照：正当な run を、写しを取った後（`verify_integration` の開始）で状態 A にする | `('STAGES_COMPLETED', True, '1')`（写しは正しく隔離されていた）。その後の run は `PublicationError` | `('STAGES_COMPLETED', True, '1')`。その後の run も変わらない |

W45 では、run が状態 A を持つ唯一の方法は、その状態を持つ run を作ることである（`dataclasses.replace(run, score=…)`）。そうして作った run は、公開の最中に呼び出し側が自分の object を正しい値に戻しても、どの境界でも拒まれる（§7）。

### 2.3 W44-02（受入の所有の欠け）

手順：
1. 呼び出し側が持つ `TaskInput` を、`dataclasses.replace` で受け入れた。受入が戻るまで入力は変えていない。
2. 受入の後で、元の `TaskInput.__init__` を目標（goal）だけ変えて呼んだ。

| 確かめた点 | 凍結した W43 | W45 |
|---|---|---|
| request が呼び出し側の object を持つか | `True` | `False` |
| run が呼び出し側の object を持つか | `True` | `False` |
| 再初期化の後の request の goal | 変わった | 変わらない |
| 再初期化の後の run の goal | 変わった | 変わらない |
| 次の公開 | `('STAGES_COMPLETED', True, '1')`。検証を通り、`task.input.goal` に新しい goal が出て、`reproducibility_digest` が変わった | 元のまま。新しい goal はどこにも出ず、digest も同じ |

並行性は使っていない。

### 2.4 W44-03（既存の object への復元）

| 確かめた点 | 凍結した W43 | W45 |
|---|---|---|
| 成功の `IntegrityResult` に、正当な REJECTED の `IntegrityResult` の状態を `__setstate__` で適用する | 受け入れた。`ok` が `False` になり、別名も同じものを見て、hash が変わり、元の鍵で辞書を引けなくなった。その run の公開は `PublicationError` | `TypeError`（this IntegrityResult is initialized once …）。中身・別名・hash・辞書の鍵は変わらない |
| `inspect.unwrap(IntegrityResult.__init__)` | 生成された初期化子が返り、既存の object を書き換えられた | 守られた `__init__` 自身が返り、`TypeError` になる |
| 新しい object への正当な復元（`copy.copy`、`copy.deepcopy`、`pickle`、`cls.__new__` の後の `__setstate__`） | 等しい新しい object | 同じ（保たれている） |

既存の object を書き換えることと、新しく作った object に復元することは区別して試験した（§6、§7）。

## 3. 所有の目録（W45-B）

実装の前に、W29 の request と run の object の木を目録にした。

**方法：**
- 12 の実演の run から、公開の属性で届くすべての object を辿った（`$S/w45_inventory.py`）。
- frozen dataclass だから不変だ、とは仮定していない。
- W24〜W28 の frozen dataclass はすべて slotted である。生成された `__init__` と `__setstate__` を既存の object に何度でも呼べる。
- W26 の `ScoringPolicy` は slotted ではないが、`__init__` を再び呼べる。
- frozen な pydantic の model（`ToolPin`）も、`__init__` と `__setstate__` で書き換えられる。
- したがって、これらは「再初期化・復元ができる」側に分類した。

**用語：**
- 「共有」：同じ object を保持し、そのまま渡す。
- 「写し」：書き込み時に自分の写しを作り、読み出しごとに新しい写しを渡す（W45 の `_OwnedField`）。
- 「境界」：その object が request または run の状態になる時点。

| 対象 | 元の所有者 | 受入・構築の境界 | 共有・写し・独立の表現 | 支持される変更・復元の操作 | 公開の accessor で露出するか | 公開が権威として読むか |
|---|---|---|---|---|---|---|
| `TaskInput`（W24、`TaskStep` の tuple、enum の frozenset） | 呼び出し側（例：`scenarios.TASK`） | `StructuredTask` の構築 | 写し。W43 では共有だった | W24 の `__init__`・`__setstate__`（どの instance にも効く） | `request.task.task` は毎回新しい写し | 読む（`task.input`、suite の凍結、selection の再導出） |
| `CriterionRef`（W25） | 呼び出し側 | `StructuredTask` の構築 | 写し | 同上 | `request.task.criteria[i]` は新しい写し | 読む |
| `StructuredTask` | 呼び出し側 | 自身の構築 | 共有（W29 の一度だけ初期化される object） | `__init__`・`__setstate__` は既存の object では拒否 | 同じ object | 読む |
| `ConfigDescription`（W27。`request.config` と比較の候補） | 呼び出し側 | request または `ComparisonSpec` の構築 | 写し | W27 の `__init__`・`__setstate__` | 新しい写し | 読む（登録の再導出、比較） |
| `SyntheticRuntimeManifest`（W27） | 呼び出し側 | request の構築 | 写し | 同上 | 新しい写し | 読む |
| 道具の利用可能性 | 呼び出し側の `dict` | request の受入（W39） | 独立の表現（`FrozenMapping`。鍵は str、値は enum） | なし（`__init__` は拒否。復元の method はない） | 同じ object | 読む |
| 採点の方針 | 呼び出し側の W26 `ScoringPolicy` | request の受入（W39・W43） | 独立の表現（`OwnedScoringPolicy`。得点は `FrozenMapping`） | なし（自身の `__init__` は拒否。W26 の `__init__` は「setter がない」で失敗。`__setstate__` はない） | 同じ object | 読む |
| 実行・採点の fixture（`ExecutionFixture`・`ExecutionCase`・`Attempt`・`GradingFixture`・`GradingCase`） | 呼び出し側 | 自身の構築 | 共有（中身は enum・str・int・tuple） | 既存の object では拒否 | 同じ object | 読む |
| `ComparisonSpec` と `FeatureChange`・`FeatureCase`（W28） | 呼び出し側 | spec の構築 | spec は共有。W28 の部分は写し | W28 の `__init__`・`__setstate__` | W28 の部分は新しい写し | 読む |
| 登録（`RegistrationResult`、`Blocker`。W27） | 段階の関数（`stages.admit`） | run の構築 | 写し | W27 の `__init__`・`__setstate__` | 新しい写し | 読む（再導出して比べる） |
| 構成の同一性 `config_digest` | 段階の関数 | run の構築 | 共有（str） | なし | 同じ値 | 読む |
| 選択（`SelectionResult`・`StepDecision`・`ToolCandidate`・`Rejection`・`ToolScreen`（W24）と `ToolPin`（pydantic）） | 段階の関数 | run の構築 | 写し（`ToolPin` は `model_copy(deep=True)`） | W24 の `__init__`・`__setstate__`、pydantic の `__init__`・`__setstate__` | 新しい写し | 読む |
| 検証の計画（`PlanningResult`・`VerificationPlan`・`CorrectionBudget`・`PlanBlocker`。W25） | 段階の関数 | run の構築 | 写し | W25 の操作 | 新しい写し | 読む |
| case の記録 `case_runs`（`CaseRun`） | 段階の関数 | run の構築 | 共有（W29） | 既存の object では拒否 | 同じ object | 読む |
| 観察（`BenchmarkObservation`（W26）。中に `ExecutionRecord` → 遷移（`TransitionOutcome`）・`VerificationDecision`・提案（`CorrectionProposal`）・`LoopState`・`Escalation`・`ReconciliationRequirement`（W25）と、`GradingObservation`・`LedgerObservation`・`SafetyObservation`） | 段階の関数 | run の構築 | 写し | W25・W26 の操作 | 新しい写し | 読む |
| 評価（`BenchmarkSuite`・`BenchmarkCase`・`EvaluationReport`・`CaseEvaluation`・各 totals・`ScoreResult`（W26）、`ConfigBoundReport`・`RunConditions`（W27）） | 段階の関数 | run の構築 | 写し | W26・W27 の操作 | 新しい写し | 読む |
| 比較の結果（`FeatureComparisonResult`・`SideSummary`・`Reason`。W28） | 段階の関数 | run の構築 | 写し | W28 の操作 | 新しい写し | 読む |
| 比較の段階（`ComparisonStage`（W29）。中に `Reason`・`DeclaredRun`（`ConditionSet`・frozenset）・`RunRecord`（`InputManifest`、suite・report・観察・binding）） | 段階の関数 | `ComparisonStage` と run の構築 | stage は共有。中の W28 の部分は写し | W28 の操作 | W28 の部分は新しい写し | 読む |
| 発見事項（`Finding`）、`IntegrityResult`・`IntegrityReason`、`WithheldArtifact` | 段階の関数・検証 | 自身の構築 | 共有（W29。中身は enum と str） | 既存の object では拒否（W44-03 の訂正） | 同じ object | 読む |
| `IntegrationRequest`、`IntegratedRun` | 呼び出し側・orchestrator | 自身の構築 | 共有（W29） | 既存の object では拒否 | 同じ object | 公開そのもの |
| `VerifiedPublication` | 公開の経路 | `__new__` | 独立の表現（JSON の文字列） | なし（`__init__` は拒否、`__reduce__` は拒否、copy は同じ object、`__setstate__` はない） | `as_dict` は毎回新しい dict | 出力 |
| 一時の値（`stages.Admission`、`accounting.ExpectedAccounting`、W27 の `ConfigRegistry`） | 段階の関数 | run に入らない | 作るたびに新しい。生まれた値は run の構築で写される | 該当しない | run からは届かない | 読まない |
| 入れ子の container | — | 持ち主の境界 | 共有できない部分を含む tuple・frozenset は作り直す。list・dict は写す（実演の木には無い）。未知の型は request（`_mutable_parts`）と run（`_foreign_parts`）が拒否する | — | — | — |

**辿った結果の数：**
- 12 の run で 4,234 の節点を辿った。
- うち 2,174 は共有できない object だった。すべての読み出しで別の object が返った（§9）。

**選んだ所有の境界（実装の前に決めたもの）：** W29 の15個の frozen dataclass の各 field を、それ自身の状態の持ち主とする。
- W24〜W28 の object と pydantic の model は、その field に書かれるときに写す。
- 読まれるたびに、新しい写しを渡す。
- 一度だけ初期化される W29 の object、`FrozenMapping`、`OwnedScoringPolicy`、不変の葉は共有する。
- 境界は、request の受入（構成子と `dataclasses.replace`）、W29 の部品の構築、run の構築である。

## 4. 選んだ設計と、退けた代案（W45-C）

**選んだもの：** 私的な権威ある状態と、切り離された公開の view（`model.py`）。

- **`_OwnedField`**（`model.py:218`）：
  - W29 の15個の frozen dataclass の各 slot を、この descriptor で包む。
  - `__set__` は値を `_detach` して保持する。request の利用可能性と採点の方針だけは、W39 の受入の規則を使う。
  - `__get__` は、保持した値を毎回 `_detach` して渡す。
  - `__delete__` は拒否する。
- **`_detach`**（`model.py:151`）：W43 の公開時の写しを置き換えたもの。
  - 共有するもの：不変の葉、enum、一度だけ初期化される W29 の object、共有できる部分だけからなる tuple・frozenset・`FrozenMapping`。
  - 写すもの：W24〜W28 の dataclass は構成子を走らせずに field ごとに写し、frozen な pydantic の model は `model_copy(deep=True)` で写し、list と dict は作り直す。
  - 未知の型はそのまま返す。持ち主（request・run）がそれを拒否する。
- **`_publishable_body`**（`model.py:1478`）：
  - 写しを取らずに run 自身を読む。run の状態は作った時に固定されているので、外の object を順に標本化することがない。
  - 検証も直列化も、同じ私的な状態から読む。
- **`IntegratedRun.__post_init__`**（`model.py:1330`）：
  - 公開の約束の検査の後に、`_foreign_parts` で run の状態のすべての部分が写せるか共有できる型かを確かめる。
  - そうでない値（例：`bytearray`）を含む run は `ValueError` になる。
- **`_initialized_once`**（`model.py:247`）：
  - 生成された `__init__` と `__setstate__` の両方を、「どの field もまだ書かれていない object でだけ走る」ように包む（`refuse_if_made`、`model.py:265`・`273`）。
  - 包んだ関数は `__wrapped__` を持たない。

**退けた代案：**

| 代案 | 退けた理由 |
|---|---|
| 公開の時点で写すだけ（W43 の方式） | W44-01 そのもの。独立に変えられる object を順に写すと、存在しなかった状態を作り得る |
| 2回写して等しければ一貫とみなす | A→B→A の切り替えで等しくなり得る。等しさは一貫を証明しない |
| lock | 外の書き手は lock を取らない（W24〜W28 の `__init__` は lock を知らない） |
| 成功した公開の cache | 不正な置き換えのデータに古い成功を使い回す（変異 MY6 で検出を確かめた） |
| W24〜W28 の約50の型ごとに所有の部分 class を作る（`OwnedScoringPolicy` と同じ方式） | W24〜W28 と検証の正確な型の比較（`type(x) is ScoreResult`）、dataclass の `__eq__`（同じ class を要求する）、再導出した値との比較がすべて崩れる。変更が大きく、最小ではない |
| tuple の木などの不変の符号化だけを保持し、読むたびに組み立て直す | 効果は同じだが、W24〜W28 の object を私的に保持して読むたびに写す方が小さい |
| W24〜W28 の class の descriptor を W29 から書き換える | W24〜W28 を変えることになり、禁止されている |
| slot の descriptor 自身で「一度だけの書き込み」を強制する | 生成された `__init__`・`__setstate__` の書き込みと、範囲外の `object.__setattr__` を区別できない。範囲外の私的な書き込みを道具として使う既存の試験（W33 の `test_a_counter_forced_past_the_constructor_is_rejected_by_reverify`。構成子を迂回して数を偽る）を壊す。そこで、守りは `__init__` と `__setstate__` の経路に置いた |

## 5. 受入と run の構築の約束

1. **受入（`IntegrationRequest` の構成子、`dataclasses.replace`）：**
   - 呼び出し側は、渡した入力を構成子が戻るまで変えてはならない（W41-E と同じ）。構成中の変更は検出しない。
   - 戻った後は、呼び出し側が持つものは request に届かない。W45 では、入力の中の W24〜W28 の object（`TaskInput`、criteria、構成、runtime manifest、比較の feature・母集団・候補）も含む。
2. **W29 の部品（`StructuredTask`、`ComparisonSpec`、`ComparisonStage` など）：** それぞれ自身の構築の時に写しを作る。呼び出し側は元の object を持ち続け、変えてよい。
3. **run の構築（`run_integrated`、または呼び出し側の `dataclasses.replace(run, …)`）：**
   - 渡した W24〜W28 の object は構築の時に写される。
   - 安定を求めるのはその構築の呼び出しの間だけである。**できた run の後の公開まで、呼び出し側に安定を求めることはない。**
4. **読み出し：** 毎回新しい写しである。読み手は自分の写しを自由に変えてよく、それは run に届かない。
5. **新しい run・置き換えた run：** 自身の内容で検証される。公開の cache はない。不正な置き換えは `PublicationError` になり、検証し直すと REJECTED になる。前に作った公開は変わらない。

## 6. 公開の一貫性の保証と限界

**保証：**
- 公開（`publish_verified`・`as_dict`・`render_verified`・demo）は、run の私的な状態だけを読む。外の object は標本化しない。
- 検証（`verify_integration`）と直列化（`_report_body`）は、同じ run を受け取り、同じ固定された内容を読む。各々が読む object は、その段階だけが持つ写しである。
- 一貫性は、run の状態を普通の操作で変えられないことから来る。公開の時点で写すことから来るのではない。

**試験した切り替えの境界：**
- 得点の取得、selection の取得、検証の開始、直列化の開始、最終の形の検査（最終の形の検査は、検証を通る正当な run だけが届く）。
- 次の3つの方向で確かめた：
  - 状態 A を持つ run で、呼び出し側が自分の object を正しい値に戻す（A→正当）；
  - 状態 B を持つ run の逆の切り替え；
  - 正当な run で、渡された object を不正にする（正当→A かつ B）。

**限界：**
- 構築の最中の入力の変更は検出しない。約束の範囲外である。
- 範囲外の私的な書き込み（`object.__setattr__`、`type(run).__dict__[name].__set__`、slot の descriptor、包んだ関数の closure）は、既存の object の field を置き換えられる。ただし descriptor の `__set__` を経由する限り、渡した object も写すので、呼び出し側の object を run に入れることはできない（§9 の C-F）。
- 読むたびに写すので、その分の費用がかかる。全体の試験の時間は §7 のとおり。

## 7. 初期化と復元の保証、赤の段階、回帰（W45-D と結果）

### 7.1 初期化と復元の保証

| 保証 | 仕組み | 試験 |
|---|---|---|
| 既存の object の再初期化を拒否する | `refuse_if_made` を `__init__` に（W43 からの引き継ぎ） | W43 の試験（15個のすべて）と W45 の `inspect.unwrap` の試験 |
| 既存の object への状態の復元を拒否する | `refuse_if_made` を生成された `__setstate__` に | `test_every_model_dataclass_refuses_restoration_into_an_existing_object`（15個）、`test_w44_03_an_existing_integrity_result_refuses_restoration` |
| 晒された守られない初期化子の経路を無くす | 包んだ関数に `__wrapped__` を付けない | `test_every_model_dataclass_guards_its_unwrapped_initializer`（15個）、`test_w44_03_the_unwrapped_initializer_is_guarded` |
| 新しい object への正当な復元を保つ | `cls.__new__` の後の object は field が空なので通る | `test_restoration_into_new_objects_still_works`（15個。copy、deepcopy、pickle、`cls.__new__` と `__setstate__`） |
| 中身・別名・hash・辞書の鍵の安定 | 上の拒否は、何かを書く前に起きる | 上の各試験 |
| 所有の型 | `OwnedScoringPolicy`・`FrozenMapping`・`VerifiedPublication` には `__setstate__` が無く、`__reduce__` で作り直すか、作り直しを拒む | `test_the_other_owned_types_expose_no_restoration_method` |
| 復元した run も自身の写しを持つ | `__setstate__` も `_OwnedField` を通して書く | `test_a_restored_run_owns_its_state` |

信頼できないデータの pickle の読み込み口は、新しく加えていない。

### 7.2 赤の段階（凍結した W43 で W45 の試験を実行）

| 項目 | 値 |
|---|---|
| 実行した木 | `9f8c409` の `git archive` に `test_w45_wp2_15_corrections.py` だけを加えたもの |
| 結果 | 89 件のうち、失敗 84、成功 5 |
| 分類 | 振る舞いの失敗 83、構造の失敗 1、診断だけの失敗 0、収集・互換の失敗 0 |
| 記録 | `W45_red.log`、`W45_red.xml`、`W45_red_classified.txt` |

- **構造の失敗 1：** `test_verification_and_serialization_read_the_same_owned_content`。W43 の写しは1つの object を2つの段階で共有していたので、内容は同じでも同一性の検査が失敗する。
- **凍結した W43 でも通る 5 件：** 状態 A・B をそれぞれ単独で拒否すること、不正な置き換えが古い公開を使い回さないこと、BLOCKED・REJECTED の保持、正当な構築と置き換え、所有の型に復元の method が無いこと。どれも保たれるべき振る舞いの試験である。
- **並べ方：** 同一性の検査は、各試験の振る舞いの検査の後に置いた。凍結した W43 での失敗が、振る舞いの違いで起きるようにするためである。

### 7.3 既存の試験との矛盾と、その適合（変える前に記録した）

**対象の試験：** `test_w43_wp2_15_corrections.py::test_w42_01_adjacent_w26_objects_cannot_switch_between_serialization_and_verification`

**矛盾の内容：**
- この試験は `score = run.score` に `score.__init__(得点 0)` を呼び、その後の `publish_verified(run)` が `PublicationError` になることを求めていた。
- `_switched` の公開（検証の開始で元に戻す）も `PublicationError` になることを求めていた。
- つまり「公開の accessor から得た object の再初期化が、run の公開する状態を変える」ことを前提にしている。
- W45-C の要件2（露出した可変の子孫は、支持される普通の操作で run の権威ある状態を変えられない）と正面から矛盾する。
- W45 の木では、この試験だけが失敗した。他の既存の試験はすべて通った。

**適合の内容：**
- 守る保証（W26 の object を直列化と検証の間で切り替えられない）は保ち、むしろ強めた。
- 状態 A は、run 自身の得点を書き換えた新しい run として作る。この run は単独で拒否される。
- 検証の開始で呼び出し側の object を元の値に戻す（元の試験と同じ切り替え）。それでも拒否される。
- run が渡した object の再初期化では、run は元の内容（`"1"`）を公開し続ける。
- 混ざった状態を公開しないこと、正当な run が `"1"` を公開することの検査は残した。

**記録：** `$S/logs/W45_test_conflict.md`（試験を変える前に書いた）。

### 7.4 全体の回帰

| 項目 | 値 |
|---|---|
| 対象 | W44 の選択（14 ファイル、1,964 件）と W45 の新しい試験（89 件）。marker で `not privileged and not sandbox and not simulation and not e5 and not e6` を選び、`-W error::ResourceWarning` を付けた |
| 実行した木 | 作業の木の写し（`$S/w45_regress.sh`。commit 1 の内容と同じ。`model.py` の sha256 は `178a377d048e7416a606f23f3cd4edbbb7fddfa666669f5fec3c403d6799215a`） |
| 記録 | `W45_regress.log` |

| ファイル | UID 0 | UID 1000 |
|---|---|---|
| W24 `test_w24_wp2_09_prototype.py` | 26 passed | 26 passed |
| W25 `test_w25_wp2_10_prototype.py` | 53 passed | 53 passed |
| W26 `test_w26_wp2_12_prototype.py` | 51 passed | 51 passed |
| W27 `test_w27_wp2_13_prototype.py` | 91 passed | 91 passed |
| W28 `test_w28_wp2_14_prototype.py` | 88 passed | 88 passed |
| W29 `test_w29_wp2_15_prototype.py` | 51 passed | 51 passed |
| W31 | 70 passed | 70 passed |
| W33 | 171 passed | 171 passed |
| W35 | 178 passed | 178 passed |
| W37 | 136 passed | 136 passed |
| W39 | 345 passed | 345 passed |
| W41 | 207 passed | 207 passed |
| W43 | 96 passed | 96 passed |
| P0 `test_w35_phase3a_p0_expected_values.py` | 401 passed | 401 passed |
| **W44 の選択の計** | **1,964 passed** | **1,964 passed** |
| W45 `test_w45_wp2_15_corrections.py` | 89 passed | 89 passed |
| **総計** | **2,053 passed** | **2,053 passed** |
| 失敗・skip・deselect | 0 | 0 |
| 所要時間 | 216 秒 | 214 秒 |

静的な検査：
- `ruff check`：通過
- `ruff format --check`：通過
- `mypy`：396 のファイルで問題なし
- `lint-imports`：10 の契約を保持
- W29 の試験が固定する、module の集合と許される標準 library の import：変えていない（`copy`、`threading`、`functools` は使っていない）

## 8. 振る舞いの変異の結果

**方法：**
- 各変異は、作業の木の `tests/prototypes` の写しに1か所（または組）の置き換えを入れ、WP2-15 の9つの試験ファイル（W29〜W45、計 1,343 件）を実行した。
- marker は §7.4 と同じで、`-W error::ResourceWarning` を付けた。
- 置き換えの錨は、ちょうど1回だけ現れることを確かめた。現れなければ UNSUPPORTED として数えない。
- 分類：
  - **BEHAVIOURAL**：構造の試験以外が失敗した；
  - **STRUCTURAL**：失敗が構造の試験（目録・import・build の引数）だけ；
  - **DIAGNOSTIC-ONLY**：失敗が文言の照合だけ；
  - **NOT DETECTED**：失敗 0。
- 収集の誤り（collection error）は失敗の行を作らないので、検出には数えない。今回の 57 の実行はすべて 1,343 件を収集した（失敗 + 通過 = 1,343）。
- 実行した木の sha256：`model.py` は `178a377d048e7416a606f23f3cd4edbbb7fddfa666669f5fec3c403d6799215a`、W45 の試験は `986da4a98f4c936862b29b06d39ab5dbf7085bde1413558db5c38984bd786a7f`（§7.4 と同じ。commit 1 の内容と同じ）。
- 記録：`W45_mutation.log`（57 件。所要 49 分）と `W45_mutation_own12.log`（M-OWN1・M-OWN2 の補いの実行）。
- スクリプト：`$S/w45_mutate.py`、`$S/w45_mutate_own12.py`。

**結果：57 の意味のすべてが BEHAVIOURAL で検出された。** STRUCTURAL・DIAGNOSTIC-ONLY・NOT DETECTED は 0 である。

**W45 が求めた6つの変異：**

| W45 の要求 | 変異 | 入れた誤り | 失敗 | 失敗したファイル |
|---|---|---|---|---|
| TaskInput の共有 | MY1 | 受入で呼び出し側の `TaskInput` をそのまま保持 | 3 | W45 |
| 順の混ざった取得 | MY2 | field の書き込みと読み出しの両方で写さない（外の object を順に読む） | 38 | W43、W45 |
| 子孫の共有 | MY3 | 書き込みで写さない（呼び出し側の object を保持し、読み出しだけ写す） | 19 | W43、W45 |
| setstate による復元 | MY4 | 既存の object への `__setstate__` を受け入れる | 31 | W45 |
| 守りの無い init | MY5 | `__wrapped__` を戻し、`inspect.unwrap` で生成された `__init__` に届く | 16 | W45 |
| 古い公開の使い回し | MY6 | `_publishable_body` が scenario_id ごとに cache する | 398 | W29〜W45 の9ファイルすべて |
| （追加）未知の型の run | MY7 | run の `_foreign_parts` の検査を外す | 1 | W45 |

**保つよう求められた変異：**

| 変異 | 入れた誤り | 失敗 | 注 |
|---|---|---|---|
| M2 | 形の比較で正確な型を比べない | 1 | 点は変えていない |
| M4 | `_present` を真偽値に戻す | 1 | 点は変えていない |
| M-OWN3 | 所有した policy が W26 の点の dict を保持（浅い所有） | 5 | W43 の点のまま（変えていない） |
| MX4a | demo の metadata の不一致を受け入れる（`_scenario`） | 1 | 点は変えていない |
| MX6 | 公開が、途中で変わりうる状態を読む | 24 | **点を移した**（下を参照） |
| MX7 | 所有した状態が、所有していない object を共有する | 38 | **点を移した**（下を参照） |

**移した注入の点：**

W45 では守りの場所が変わった（W43 の `_snapshot` と `_refuse_reinitialization` は無くなった）。そのため、次の変異は同じ意味を W45 の点に入れた：

| 変異 | W43 の点 | W45 の点 |
|---|---|---|
| MX5（再初期化の復活） | `_refuse_reinitialization` | 包んだ `__init__` の `refuse_if_made(self)` を外す |
| MX6（変わりうる状態の読み出し） | `_snapshot` を通さずに run を読む | `_OwnedField.__get__` が保持した object をそのまま返す |
| MX7（所有していない object の共有） | `_snapshot` が W24〜W28 の object を写さない | `_detach` が W24〜W28 の dataclass をそのまま返す |
| M-OWN1（呼び出し側の availability の保持） | `IntegrationRequest.__post_init__` の `object.__setattr__` | 受入の規則 `availability=owned_availability` を恒等に置き換え |
| M-OWN2（呼び出し側の policy の保持） | 同上 | 受入の規則 `scoring_policy=owned_policy` を恒等に置き換え |

- M-OWN1・M-OWN2 は、最初の実行では UNSUPPORTED だった。ruff の整形で、錨にした `_initialized_once(IntegrationRequest, ...)` の呼び出しが1行に結合されたからである。
- 1行の錨で補いの実行をし、M-OWN1 は 23 件（W39、W43）、M-OWN2 は 19 件（W39、W43、W45）の失敗で検出された。
- 錨の外れは検出に数えていない。57 の内訳は、最初の実行の 55 と補いの 2 である。

**その他の変異（W37〜W43 から引き継いだもの）：** M1、M3、M5〜M7、M-INT1a〜e、M-INT2a・b、M-OWN4・5、M-SNAP1・2、M-REQ1〜5、MW1〜MW12、MX1〜MX3、MX4b、MX8〜MX11。すべて BEHAVIOURAL（失敗の数は記録を参照。最小は1、最大は M-REQ1 の 369）。

**単一の試験だけで検出された変異（10 件）：**

| 変異 | 検出した試験のファイル |
|---|---|
| M2、M4 | W37 |
| M-INT1d、M-INT1e、M-INT2b、M-REQ4、M-REQ5 | W39 |
| MW3 | W41 |
| MX4a | W43 |
| MY7 | W45（`test_a_run_refuses_a_value_no_owner_copies`） |

- これらは検出されているが、その1つの試験が消えれば検出も消える。
- W46 で補強の要否を見てほしい（§13）。

## 9. 所有の局所の挑戦の結果

**この挑戦は実装した agent 自身が行ったものであり、独立ではない。**
- `AGENTS.md` §5「No subagents」に従い、subagent は使っていない。
- `AGENTS.md`・`CLAUDE.md` は変えていない。

**スクリプトと記録：** `$S/w45_challenge.py`、`W45_challenge.log`。

| 検査 | 内容 | 結果 |
|---|---|---|
| C-A 忘れた可変の子孫、共有の参照 | 12 の run の、公開の属性（dataclass の field、公開の property、mapping の値、tuple の要素）で届く 4,234 の節点を辿った。共有できない 2,174 の object のすべてで、同じ道を2回読むと別の object が返ることを確かめた | 2,174/2,174 が別の object。共有の参照は 0 |
| C-B 渡された object の書き換え | 共有できない各 object を書き換えた（生成された `__init__` 1,230、`__setstate__` 604、pydantic の `__init__` 21。残りの 319 は書き換えの method を持たない tuple）。その後、`repr(run)`・公開の文字列・`hash(request)` が変わらないことを確かめた | 変化 0 |
| C-C 公開の属性 | W29 の15個の class の各 field が `_OwnedField` であることを確かめた。それ以外の公開の属性は、field から計算する property だけである（`comparison_records`、`reproducibility_digest`、`ok`、`content_digests_consistent`、`task_ref`）。`OwnedScoringPolicy` は読むだけの property と `_content` を持つ | 欠け 0 |
| C-D 初期化・復元の迂回 | run・request・`IntegrityResult`・`Finding` に、`__init__`、`inspect.unwrap(__init__)`、`__setstate__`、`object.__delattr__`（範囲外）を試した | すべて拒否。変化 0 |
| C-E 古い公開の使い回し | 試作の module に、module の水準の cache（`lru_cache`、空の dict の大域変数、`setdefault`、`global`）が無いことを確かめた | 0 |
| C-F 範囲外の書き込み | descriptor の `__set__` を直接呼んで、呼び出し側の object を run に入れようとした（範囲外の私的な書き込み） | 写しが入った（呼び出し側の object は届かない）。field は置き換わる（§12 の限界） |
| C-G 振る舞いを試さずに通る試験 | 切り替えの試験は、切り替えの点に届いたこと（`reached`）と、外の object が実際に変わったことを検査する。各所有の誤りは、それぞれ専用の変異で検出を確かめた（§8） | §8 を参照 |

挑戦で新しく見つかった欠陥は無い。

一方、実装の途中で次のことが分かり、設計を変えた：
- slot の descriptor で一度だけの書き込みを強制すると、既存の試験の範囲外の道具（`object.__setattr__` による偽造）と、W35・W37 の型の誤りの試験（未知の型を `ValueError` として報告すること）を壊すと分かった。
- そこで次の3つを変えた：
  - 守りを `__init__` と `__setstate__` に移した；
  - 未知の型は持ち主の検査に任せた；
  - run に `_foreign_parts` を加えた。

## 10. 実演の再現性

| 項目 | 値 |
|---|---|
| `PYTHONHASHSEED` | 0、1、7、12345 |
| JSON の SHA-256（4 つとも） | `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b` |
| 文章の SHA-256（4 つとも） | `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982` |
| request の数 | 11 |
| 表示した scenario の数 | 12（run は 12。置き換えた記録の run を含む） |
| 期待との比較 | 一致（`W45_demo_hashes.log`。W43 の記録と同じ） |

## 11. 守る道の確かめ

commit 1（`7c7ef77`）と起点 `9f8c409` の差（`git diff --name-status 9f8c409 7c7ef77`）：

| 状態 | 道 |
|---|---|
| M | `tests/prototypes/wp2_15/model.py` |
| M | `tests/prototypes/wp2_15/test_w43_wp2_15_corrections.py`（1 つの試験だけ。§7.3） |
| A | `tests/prototypes/wp2_15/test_w45_wp2_15_corrections.py` |

commit 2 は、この文書 `docs/reviews/W45_W44_AUTHORITATIVE_STATE_OWNERSHIP.md` を加えるだけである。

守る道ごとの、起点との差のファイル数：

| 道 | 差 |
|---|---|
| `src`（production の source） | 0 |
| `tests/prototypes/wp2_09`、`wp2_10`、`wp2_12`、`wp2_13`、`wp2_14`（W24〜W28） | 0 |
| `tests/prototypes/phase3a_p0`（P0 の資料） | 0 |
| `docs/design`（P1 の文書を含む設計の文書）、`docs/decisions` | 0 |
| `pyproject.toml`、`uv.lock`（依存）、`.importlinter` | 0 |
| `.github`（CI） | 0 |
| `docs/STATUS.md`、`AGENTS.md`、`CLAUDE.md` | 0 |

- 安全の branch と D105 の作業：この作業では他の branch に触れていない。push をしていないので、remote の ref は変わらない。
- remote の `dev/parallel-wp2-15-prototype` は `9f8c409790764d6e8189f1088be8ded9c5035457` のまま（`git ls-remote` で確かめた）。
- 正式の受入の Gate、holdout の資料：触れていない。

## 12. 残る限界

1. **脅威の model は変えていない。**
   - 範囲外のもの：非公開の状態への直接の書き込み（`object.__setattr__`、`type(obj).__dict__[name].__set__`、slot の descriptor、包んだ関数の closure の中身）、method の差し替え、interpreter。
   - これらは既存の object の field を置き換えられる。
   - ただし descriptor を経由する書き込みも写すので、呼び出し側の object が run に入ることはない。
2. **W24〜W28 の object 自身は、今も再初期化・復元できる（変えていない）。**
   - W45 が保証するのは、request・run がそれらを誰とも共有しないことである。
   - 読み手に渡した写しは、読み手が変えられる（設計どおり）。
3. **構築の最中の入力の安定は約束であり、検出しない。**
   - 受入、W29 の部品の構築、run の構築のそれぞれが該当する。
   - `cls.__new__` で作った1つの object を2つの thread から同時に初期化する場合も、普通の API の外である（W43 から変わらない）。
4. **`_detach` は未知の型をそのまま返す。**
   - request（`_mutable_parts`）と run（`_foreign_parts`）はそれを拒否する。
   - ただし、run や request に入る前の単独の W29 の部品は、未知の型の値を保持できる。例：`bytearray` を持つ `ComparisonStage`。
5. **`FrozenMapping` を直接作れば、共有できない値も入れられる。**
   - `_detach` はそれを作り直す。受入の利用可能性は enum だけを許す。
6. **`__wrapped__` を外した。**
   - そのため、W29 の class の `inspect.signature` は `(*args, **kwargs)` を示す（見た目だけの変化）。
   - field は `dataclasses.fields` で得られる。
7. **読むたびに写す費用がある。**
   - 性能の主張はしない。所要時間は §7.4 のとおりである。
8. **既存の試験を1つ適合させた（§7.3）。**
9. **局所の挑戦は独立ではない（§9）。**
10. **試験の helper の重複は整理していない。**
    - W45 の試験の helper の一部（`_instances` など）は、W43 の試験の helper と同じ内容を自前で持つ。
    - 既存の試験を変えないため、共通の module には移していない。
11. **変異の検出が単一の試験だけによるもの：** §8 に記録する。

## 13. W46 の独立の審査に求めること（提案）

1. **目録（§3）の完全さ。** 公開の属性・property・method から、W24〜W28 の object や pydantic の model がそのまま届く道が無いか。特に次の3つを見てほしい：
   - `comparison_stage.records` の中の深い object；
   - W28 の `per_case`；
   - pydantic の model が他の pydantic の model を持つ場合。
2. **`_detach` が共有するものの安全さ。** 一度だけ初期化される W29 の object、`FrozenMapping`、`OwnedScoringPolicy` を共有してよいのか。普通の API に、それらを変える道（今回の `__init__`・`__setstate__`・`inspect.unwrap` 以外）が残っていないか。
3. **W44-01 の種類の欠陥が、別の入口で再び起きないか。** 公開の経路（`publish_verified`、`render_verified`、`demo`、`reverify`、`withhold`）のどこかが、run の外の object を読んでいないか。
4. **範囲外として扱った経路の線引きの妥当さ。** descriptor の `__set__` を直接呼ぶこと、closure の中身を使うことは、私的な状態への直接の書き込みとして範囲外にした。これが妥当か。
5. **§7.3 の適合の妥当さ。** W43 の試験を1つ適合させたことが、元の保証を弱めていないか。
6. **変異の検出が単一の試験だけによるものに、補強が要るか（§8）。**
7. **新しい object への復元が引き続き使えるか。** pickle の round trip で、新しい object への復元が使えることと、未知の型の拒否（`_foreign_parts`）が正当な run を拒まないこと。

## 費用の確認

- 費用は $0 である。
- 実際の model の呼び出し、有料の操作、特権の試験、E-5、E-6、配備、holdout の資料への接触はどれも行っていない。

## 最終の状態の記述

- W44 の3件（W44-01、W44-02、W44-03）を、所有の構造で訂正した。
  - request と run は、作った時から自身の状態を持つ。
  - 公開は、外の object を順に標本化しない。
  - 既存の object への初期化・復元は拒否する。
- **W29 は W46 の独立の審査まで受け入れられていない。**
- Phase 2 は 9/15 のまま。
- P0 の準備と P1 の文書の受入は変わらない。
- P1 の実装と、正式の Phase 3A は始めていない。
