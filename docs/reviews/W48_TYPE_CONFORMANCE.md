# W48：型の合わない入力を run の構築の時点で拒否する

> **状態：DRAFT。** この文書は、W47 の文書 §3.3 で「決める必要がある事項」とした、型を守らない container の扱いについての設計の持ち主の決定（run の構築で拒否する）と、その実装と証拠を記録する。**この確認は実装した agent 自身によるもので、独立の審査ではない。** W29 は内部の最終点検まで受け入れられていない。どの Gate も合格にしていない。Phase 2 は 9/15 のまま。P0 の準備と P1 の文書の受入はどちらも変わらない。
>
> **範囲：**
> - 変えたもの：`tests/prototypes/wp2_15/` の下だけ。
>   - `model.py`（W48 の検査）
>   - 新しい試験 `test_w48_wp2_15_type_conformance.py`（13 件）
>   - W47 の試験 `test_w47_wp2_15_test_strength.py`（5 件の期待を変えた。§5.3）
>   - W45 の試験 `test_w45_wp2_15_corrections.py`（型の注記 1 行だけ。§5.4）
>   - この文書
> - 変えていないもの：`src`、W24〜W28、`docs/design`、`docs/decisions`、`pyproject.toml`、`uv.lock`、`.importlinter`、`.github`、`docs/STATUS.md`、`AGENTS.md`、`CLAUDE.md`、他の branch。
> - push は、すべての確かめが通った後に、許可された branch へ普通の push だけで行う（force push・他の branch・PR・merge・CI の起動はしない）。
> - subagent は使っていない（`AGENTS.md` §5）。

## 1. 起点と SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点 | `a28dfd35ffa12ee1254f998d4aa3a21df439ba63`（期待と一致。local・remote の先頭が同じで、作業の木は空） |
| W48 の commit 1（実装と試験） | `0dbe5ab6b605c7e38e03fa4c2bf4496cbab1b797`（親は起点。secret scan は rc=0） |
| W48 の commit 2（文書：この文書） | この文書を含む commit（親は commit 1。自身の SHA は文書の中に書けないので報告で示す） |

ファイルの sha256（commit 1 の内容）：

| ファイル | sha256 |
|---|---|
| `tests/prototypes/wp2_15/model.py` | `1c66d6fa2356d94101782b2cf0c4d7d6707ecdb9241c91ff5892612d9dc214a1` |
| `tests/prototypes/wp2_15/test_w48_wp2_15_type_conformance.py` | `07d2c87393f2111f8e0782e4f6b7a123fa9cfce6701cda3d97854b23aef05a85` |
| `tests/prototypes/wp2_15/test_w47_wp2_15_test_strength.py` | `2531443f923c1bbb8823e9eec4beed351d28e268218ea3869f0c167b0002ff0a` |
| `tests/prototypes/wp2_15/test_w45_wp2_15_corrections.py` | `1ad05286a320684e4a7bb19b0f646414c02d8733f73e2565ecdf85bb2a821bcf` |

## 2. 決定とその理由

**決定（設計の持ち主、W48）：** 宣言と違う種類の container（tuple の field に list・dict・`FrozenMapping`・frozenset、frozenset の field に tuple、W28 の `DeclaredRun` の位置に container など）は、run（と request）の構築の時点で拒否する。例外は、W45 の run の未知の型の拒否と同じ種類（`ValueError`、文言の始まりも同じ「unsupported value in a run: 」）にする。

**理由（W47 §3.3 の観測から）：**

1. **凍結 W47 では、そのような run が作れてしまっていた。** 失敗はもっと後の公開で起きた。
   - list の場合は `PublicationError`。
   - `FrozenMapping` の場合は報告の本体の組み立てでの `AttributeError`（W43 から同じ）。
   
   どちらも閉じた側の失敗だが、失敗の種類と場所が入力によって違った。
2. **構築で拒否すれば、そのような run は存在しない。**
   - 公開・再検証・表示のどの段階も、宣言どおりの形だけを前提にできる。
   - 失敗は一か所・一種類（`ValueError`）になる。
3. **W45 の未知の型の拒否と同じ場所・同じ種類にした。** 持ち主（run・request）が「受け入れられない値」を拒否する道を一つにそろえるためである。
4. **公開での `PublicationError` による拒否（W47 §3.3 の選択肢 2）は選ばなかった。** run が作れたままでは、公開以外の段階（`reverify`、表示、比較）が型を守らない状態を読む道が残るからである。

**W45 の約束との関係：**

- W45 の写しの約束は変わらない。W29 の部品（例：`ComparisonStage`）は、単独では今も与えられた list・dict・`FrozenMapping` を受け取り、自身の写しを持つ（W45 §4）。
- 変わったのは持ち主の側である。
  - W45 では、持ち主は「写せる値」をすべて受け入れ、未知の型だけを拒否した。
  - W48 では、持ち主は加えて、**宣言と違う種類の container** を拒否する。
- W45 の文書 §3 の「入れ子の container」の行（「list・dict は写す（実演の木には無い）」）は、W48 の後では次のように読む。
  - 部品の中では写す。
  - その部品が run（または request）に入るとき、field の宣言と合わなければ拒否される。

## 3. 受け入れと拒否の表

検査の順（どれも構築の時点。最初に当たった検査の例外になる）：

| 持ち主 | 1 | 2 | 3 |
|---|---|---|---|
| request（`IntegrationRequest`） | 所有する field の受け入れの規則（W45 `_OwnedField`：`availability`、`scoring_policy`） | W39 の入力の契約（`_mutable_parts`）：list・dict・set・`FrozenMapping`・未知の型は **`TypeError`** | **W48：** 宣言との一致 → **`ValueError`**「unsupported value in a request: …」 |
| run（`IntegratedRun`） | 公開の契約（`publication_problems`、`ValueError`「publication contract …」） | W45 の未知の型（`_foreign_parts`）→ `ValueError`「unsupported value in a run: …」 | **W48：** 宣言との一致 → `ValueError`「unsupported value in a run: …」（`request` の field は除く。§4） |
| W29 の部品の単独（`ComparisonStage` など） | 型の門は持たない（W45 のまま） | — | — |

field の宣言ごとの、持ち主が受け入れるものと拒否するもの（`W48_matrix.log` で確かめた。どれも今の木での観測）：

| field の宣言 | 受け入れる | 拒否する（W48 の `ValueError`） | 例（観測した文言） |
|---|---|---|---|
| `tuple[X, ...]`（W24〜W29 のほとんどの field） | tuple（要素の中の container も、その位置の宣言と合うこと。container でない要素の型は確かめない。§9 の 2） | list、dict、`FrozenMapping`、frozenset | run：`selection.decisions is a list where tuple is declared`。dict・`FrozenMapping`・frozenset（`selection.unmet`）も同じ形の文言 |
| `frozenset[X]`（例：W28 `DeclaredRun.tool_availability`、W27 `SyntheticRuntimeManifest.mechanisms`） | frozenset | tuple、list、dict、`FrozenMapping` | run：`comparison_stage.declared[0].tool_availability is a tuple where frozenset is declared`。request：`runtime.mechanisms is a tuple where frozenset is declared` |
| W24〜W28 の dataclass（例：`ComparisonStage.declared` の要素の W28 `DeclaredRun`） | dataclass（中の container を再帰して確かめる。別の種類の dataclass が来ても W48 では拒否しない。§9 の 2） | container（list・tuple・dict・`FrozenMapping`・frozenset） | run：`comparison_stage.declared[0] is a list where DeclaredRun is declared` |
| `Mapping[K, V]`（`IntegrationRequest.availability`、`OwnedScoringPolicy.outcome_points`） | `FrozenMapping`、dict（dict は W45 の受け入れの規則が W48 の検査の前に一度だけ写して `FrozenMapping` にする。そのため W48 の検査が見るのは `FrozenMapping` だけである。§6 の MT6） | tuple、list など（`availability` の tuple の対は W45 の受け入れの規則が先に **`TypeError`** で拒否する。W45 のまま） | request：dict と `FrozenMapping` のどちらも受け入れ、保持は `FrozenMapping` |
| `Any` | 何でも（W48 の検査の対象外） | — | W48 の後、W29 の field に `Any` は残っていない（§4） |
| `X \| None`、`Union[...]` | その腕のどれかが受け入れるもの | どの腕も受け入れないもの | `None` は container ではないので、検査の対象外 |

request に特有のこと：

| 入力 | 結果 | どの検査か |
|---|---|---|
| `case_ids` に tuple | 受け入れる | — |
| `case_ids` に list・dict・set・`FrozenMapping` | **`TypeError`**「unsupported input (W39 input contract …): case_ids is a list」 | W39（先に当たる。変えていない） |
| `case_ids` に frozenset | **`ValueError`**「unsupported value in a request: case_ids is a frozenset where tuple is declared」 | W48（frozenset は W39 では不変の値として受け入れていた） |
| `task.criteria` に frozenset | `ValueError`「… task.criteria is a frozenset where tuple is declared」 | W48 |
| `runtime.mechanisms` に tuple | `ValueError`「… runtime.mechanisms is a tuple where frozenset is declared」 | W48 |

つまり request では、W39 の `TypeError`（可変の container）が先に当たり、W48 の `ValueError` は「不変だが種類が違う container」（tuple と frozenset の取り違え）を拒否する。W39 の `TypeError` を `ValueError` に変えることはしなかった。W39 の試験と文書が固定している契約だからである。

run に特有のこと：

- set のように `_detach` が写さない値は、W45 の未知の型の検査が先に当たる（`selection.unmet is a set`）。W48 の文言にはならない。
- list・dict・`FrozenMapping` は W45 では写せる値だったので、W48 が初めて拒否する。

## 4. 実装（`model.py`、+112 行）

- **`_nonconforming_parts(value, declared, path)`：** `value` の下の container のうち、その位置の宣言（`typing.get_type_hints` で解いた型）と種類が合わないものの道の一覧を返す。
  - 確かめるのは container（tuple・frozenset・list・dict・set・`FrozenMapping`）の種類だけである。
  - 中を再帰する：
    - tuple の要素（可変長 `tuple[X, ...]` と固定長の両方）
    - frozenset・list・set の要素
    - dict・`FrozenMapping` の鍵と値
    - dataclass の field（frozen な pydantic の model の中は除く）
- **`_accepted_containers(declared)`：** 宣言が受け入れる container の種類を返す。
  - `Any` は `None`（何でも）。
  - `Mapping` は `{FrozenMapping, dict}`。
  - union は腕の和。
  - container でない宣言は空集合。
- **`IntegrationRequest.__post_init__`：** W39 の検査（`TypeError`）の後に、すべての field を確かめ、合わなければ `ValueError("unsupported value in a request: …")`。
- **`IntegratedRun.__post_init__`：** W45 の未知の型の検査の後に、`request` 以外のすべての field を確かめ、合わなければ `ValueError("unsupported value in a run: …")`（W45 と同じ文言の始まり）。
  - `request` を除くのは、request が自身の構築で同じ検査を通っており、その後は変えられない（W43・W45）からである。
- **`ComparisonStage.declared` の注記：** `tuple[Any, ...]` から `tuple[DeclaredRun, ...]` に絞った。`Any` のままでは、要素の位置に何の container が来ても受け入れてしまうからである。
  - これは W29 の型の注記の変更で、W28 の型は変えていない。
  - 実演のすべての値はこの宣言に合う（`W48_inventory.txt`）。
- **持ち主の検査だけを足した。** `_OwnedField`・`_detach`・`_foreign_parts`・`_mutable_parts` は変えていない。W45 の持ち主の性質（自身の写しを持ち、読むたびに新しい写しを返す）と W47 の性質は、そのまま残る（§6 の 62 件の再実行）。

## 5. 試験

### 5.1 新しい試験 `test_w48_wp2_15_type_conformance.py`（13 件）

| 試験 | 何を確かめるか |
|---|---|
| `test_a_run_refuses_a_list_where_a_tuple_is_declared` | `selection.decisions` に list → `ValueError`、公開の段階に届かない |
| `test_a_run_refuses_a_frozen_mapping_where_a_tuple_is_declared` | 同じ field に `FrozenMapping`（W47 では公開で `AttributeError` だった入力） |
| `test_a_run_refuses_a_dict_where_a_tuple_is_declared` | `selection.screening` に dict |
| `test_a_run_refuses_a_frozenset_where_a_tuple_is_declared` | `selection.unmet` に frozenset |
| `test_a_run_refuses_a_wrong_container_further_down` | `selection.decisions[0].rejected` に list（入れ子の dataclass の中） |
| `test_a_run_refuses_a_tuple_where_a_frozenset_is_declared` | `comparison_stage.declared[0].tool_availability`（W28 の object の中）に tuple |
| `test_a_run_refuses_a_container_where_a_declared_run_is_declared` | `comparison_stage.declared[0]` に list（`DeclaredRun` の位置） |
| `test_the_refusal_is_the_same_kind_as_the_unknown_type_refusal` | 未知の型（bytearray）の拒否と W48 の拒否が、同じ型 `ValueError`・同じ文言の始まり |
| `test_a_request_refuses_a_frozenset_where_a_tuple_is_declared` | request の `case_ids` に frozenset |
| `test_a_request_refuses_a_wrong_container_inside_its_parts` | request の `task.criteria` に frozenset、`runtime.mechanisms` に tuple |
| `test_a_request_keeps_refusing_mutable_containers_as_before` | request の list は W39 の `TypeError` のまま |
| `test_inputs_of_the_declared_types_are_admitted_as_before` | 実演のすべての request と run が受け入れられ、公開の結果も変わらない（完全に成功する run の digest `sha256:2f0f34f6…80e2`、手で書いた値） |
| `test_mappings_where_a_mapping_is_declared_are_admitted` | `availability` に dict → 受け入れ、保持は `FrozenMapping` |

- 「公開に進まない」ことは `sys.setprofile` で観測する。拒否のあいだに、公開の段階の関数（`publish_verified`、`_verified_json`、`_publishable_body`、`_report_body`、`reverify`）が一つも呼ばれないことを確かめる。
- 例外は `type(e) is ValueError`（部分型ではない）と文言の全体で確かめる。

### 5.2 赤の段階（凍結 W47 での実行）

- 実装を入れる前の木（`a28dfd3`、`model.py` は凍結のまま）で新しい試験を実行した。
- 結果：**10 failed, 3 passed**（`W48_red.log`、`W48_red.xml`）。
  - 失敗した 10 件は、どれも「DID NOT RAISE ValueError」で失敗した（凍結 W47 では、その run と request が作れていた）。
  - 通った 3 件は、変えてはいけない振る舞いを確かめるもの：
    - W39 の `TypeError`
    - 宣言どおりの入力の受け入れ
    - `Mapping` への dict
- 実装の後：13 passed。

### 5.3 期待を変えた W47 の試験（5 件）

W47 の 5 件は、型を守らない container を入れた run を作り、その run を W45 の写しの観測点にしていた。W48 の決定では、そのような run は作れない。変える前に衝突の理由を記録した（`W48_test_conflict.md`）。

| W47 の元の名前 | 新しい名前 | 元の内容 | 変えた理由 | 新しい内容（守るものは同じ） |
|---|---|---|---|---|
| `test_pw46_01_a_list_the_caller_pops_does_not_change_the_run` | `…_does_not_change_the_part` | `selection.decisions` に list を入れた run を作り、呼んだ側が list を pop しても run は変わらない | その run が作れない | 同じ操作（pop）を単独の `ComparisonStage`（構築子が list を受け入れる）に行い、部品の状態・表現・hash が変わらないことを確かめる。加えて、その部品を入れた run が `ValueError` で拒否されることを確かめる |
| `test_pw46_01_a_dict_the_caller_clears_does_not_change_the_run` | `…_does_not_change_the_part` | `selection.screening` に dict、clear | 同上 | 単独の `ComparisonStage` に dict、clear。run は拒否 |
| `test_pw46_01_a_frozen_mapping_value_the_caller_reinitializes_does_not_change_the_run` | `…_does_not_change_the_part` | `FrozenMapping` の値の W28 の object を `__init__` で作り直す | 同上 | 単独の `ComparisonStage` に `FrozenMapping`。その値の W28 `DeclaredRun` を `__init__` で作り直しても部品は変わらない。run は拒否 |
| `test_pw46_01_a_frozen_mapping_of_shareable_values_is_kept_as_it_is` | （同じ名前） | `selection.unmet` に共有できる値だけの `FrozenMapping` を入れた run | 同上 | 単独の `ComparisonStage` で、その `FrozenMapping` がそのまま保持されることを確かめる |
| `test_pw46_01_type_violating_containers_are_copied_and_never_published` | `test_pw46_01_type_violating_containers_are_refused_when_the_run_is_made` | 古い振る舞い（公開で list は `PublicationError`、`FrozenMapping` は `AttributeError`）を固定していた | W48 の決定が置き換える振る舞いそのもの | list と `FrozenMapping` のどちらも、run の構築で `ValueError` になり、公開の段階の関数は呼ばれない |

- MI（list・dict を写さずに共有する）と MK（`FrozenMapping` の値を作り直さずに共有する）は、変えた試験でも検出される（§6）。W45 の写しの約束を、run ではなく部品の上で観測し続けている。
- W47 の残りの 12 件（PW46-02）は変えていない。

### 5.4 W45 の試験の 1 行

- `test_w45_wp2_15_corrections.py` の `test_a_run_refuses_a_value_no_owner_copies` で、`ComparisonStage` の引数 `(bytearray(b"x"),)` に `# type: ignore[arg-type]` を足した。引数の並びは整形で 1 行から 4 行に分かれた。
- 理由：`ComparisonStage.declared` の注記を `tuple[DeclaredRun, ...]` に絞ったので、mypy がこの意図的な型違反を指摘するようになった。
- 試験の振る舞いは変えていない（同じ入力、同じ期待）。

## 6. 変異の結果

- 道具：`$S/w48_mutate.py`。W47 の `w47_mutate.py` と同じ方法である。
  - 各変異を一つずつ、`tests/prototypes` の写しに当てる。
  - wp2_15 の試験 11 ファイル（W29〜W48）を実行し、失敗したすべての試験を記録する。
  - 実行の後、写しのファイルを書き戻し、元と byte が同じであることを sha256 で確かめる。
- 記録：`W48_mutation.log`。
- 変異の起点は、実行の前に 73 件すべてが一度だけ見つかることを確かめた（`W48_anchor_check.log`）。
  - W48 の実装は、W45・W47 の 62 件の起点を一つも壊していない。
  - MT2d の起点は `_foreign_parts` と同じ行を含んでいたので、次の行まで広げて一意にした。

**全体：**

| 項目 | 結果 |
|---|---|
| 変異の数 | 73（W45・W47 の 62 件 + W48 の 11 件） |
| 集めた試験の数 | 1,373（各実行で同じ。W47 の 1,360 + W48 の 13） |
| 振る舞いで検出（BEHAVIOURAL） | **72** |
| 生き残り | **1（MT6。W48 で足した追加の変異。下の説明）** |
| 構造の試験だけによる検出（STRUCTURAL） | 0 |
| byte が同じに書き戻せた | 73 / 73 |
| 元の木の `tests/prototypes` の digest | 始めと終わりで同じ（`f3a726e6…54ce`） |

**W45・W47 の 62 件の再実行：** 62 件すべてが振る舞いで検出された。**生き残りは 0。** W47 では検出に使っていた PW46-01 の試験を §5.3 で変えたが、MI・MK は変えた試験でも検出される。

**W48 の変異（11 件）：**

| 変異 | 意味 | 求められた種類 | 結果 | 検出した試験の数 |
|---|---|---|---|---|
| MT1 | run の W48 の検査を消す | 型の検査を消す | BEHAVIOURAL | 13（W48 の 8、W47 の 5） |
| MT1r | request の W48 の検査を消す | 型の検査を消す | BEHAVIOURAL | 2 |
| MT2 | list だけを検査する（他の container の種類の違いを通す） | 一部の container だけ検査する | BEHAVIOURAL | 10 |
| MT2b | `FrozenMapping` を検査しない | 一部の container だけ検査する | BEHAVIOURAL | 4 |
| MT2c | frozenset を検査しない | 一部の container だけ検査する | BEHAVIOURAL | 3 |
| MT2d | container の要素の中を検査しない | 一部の container だけ検査する | BEHAVIOURAL | 3 |
| MT3 | run の拒否を `TypeError` にする | 例外の種類を変える | BEHAVIOURAL | 13 |
| MT3r | request の拒否を `TypeError` にする | 例外の種類を変える | BEHAVIOURAL | 2 |
| MT4 | dataclass の中を検査しない | （追加） | BEHAVIOURAL | 14 |
| MT5 | `ComparisonStage.declared` の注記を `tuple[Any, ...]` に戻す | （追加） | BEHAVIOURAL | 1 |
| MT6 | `Mapping` の宣言が `FrozenMapping` だけを受け入れる（dict を受け入れない） | （追加） | **生き残り** | 0 |

- 求められた 3 つの種類（型の検査を消す・一部の container だけ検査する・例外の種類を変える）は、どれも振る舞いで検出された。
- MT5 を検出する試験は 1 つだけである（`test_a_run_refuses_a_container_where_a_declared_run_is_declared`）。MT1r・MT3r は 2 つである。

**MT6 について（生き残り）：**

- 道具の記録では MT6 は「NOT COUNTED (collection or run error)」と書かれている。
  - これは道具の分類の誤りである。道具の正規表現は要約の行に「failed」がある場合だけを読む。
  - 実際の要約の行は「1373 passed」で、集めた試験は 1,373、エラーは無い。
  - 正しくは「検出されなかった」（生き残り）である。
- **持ち主の受け入れの規則があるので、W48 の範囲（container の種類）の入力では観測できない。**
  - `Mapping` を宣言する field は `IntegrationRequest.availability` と `OwnedScoringPolicy.outcome_points` だけである（`W48_inventory.txt`）。
  - どちらの dict も、W45 の受け入れの規則（`owned_availability`、`owned_policy`）が `__post_init__` の前に `FrozenMapping` に変える。
  - そのため、W48 の検査の時点で `Mapping` の位置に dict がある実演の値は無い（`w48_mt6_probe.py`）。
- **ただし厳密には同値ではない。** `outcome_points` を dict で持つ W26 の素の `ScoringPolicy` を、別の型が宣言された位置に入れると、W48 の検査がその dict に届く。例：`selection.decisions`（`tuple[StepDecision, ...]`）。
  - 今の実装では、その run は作れてしまう（下の §9 の 2）。
  - MT6 の下では「… outcome_points is a dict where Mapping is declared」で拒否される。
  - この違いは、W48 の範囲の外の「要素の型の違い」を通してしか現れない（`W48_mt6_route.log`）。
- MT6 を検出する試験は足さなかった。足すなら「W26 の object を `StepDecision` の位置に入れた run が受け入れられる」ことを固定することになり、それは守るべき振る舞いではないからである。§9 の 2 の決定を待つ。

## 7. 回帰・静的な検査・実演の hash

| 項目 | 値 |
|---|---|
| 対象 | W43・W45 の文書の表にある選択（`tests/prototypes` の 15 ファイル）、W47・W48 の試験、そして `tests/prototypes/wp2_15` の directory の全体 |
| marker | `-m "not privileged and not sandbox and not simulation and not e5 and not e6"`、`-W error::ResourceWarning` |
| 資源 | **fd の上限は既定のまま**（`ulimit` で変えていない）。記録した値は、UID 0 が soft 20000・hard 20000、UID 1000 が soft 1024・hard 20000 |
| UID 0 の `--basetemp` | root 所有（`root:root`、mode 700）の `/root/w48-basetemp-uid0` の下 |
| 実行した木 | 作業の木の写し（`$S/w48_regress.sh`。commit 1 の内容と同じ。sha256 は §1） |
| 記録 | `W48_regress.log` |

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
| W45 `test_w45_wp2_15_corrections.py` | 89 passed | 89 passed |
| **15 ファイルの計** | **2,053 passed** | **2,053 passed** |
| W47 `test_w47_wp2_15_test_strength.py` | 17 passed | 17 passed |
| W48 `test_w48_wp2_15_type_conformance.py` | 13 passed | 13 passed |
| **17 ファイルの総計** | **2,083 passed** | **2,083 passed** |
| `tests/prototypes/wp2_15`（directory の全体） | **1,373 passed** | **1,373 passed** |
| 失敗・skip・deselect | 0 | 0 |
| 所要時間（ファイル／directory） | 300 秒／300 秒 | 305 秒／295 秒 |

静的な検査（`W48_static.log`。すべて rc=0）：

- `ruff format --check`：398 のファイルが整形済み
- `ruff check`：通過
- `mypy`：398 のファイルで問題なし
- `PYTHONPATH=src lint-imports`：10 の契約を保持、0 の破れ
- `tools/secret_scan.py`：worktree・index（commit 1 の前）・commit 1 のそれぞれで rc=0。commit 2 の前後でも実行する

実演の hash（`W48_demo_hashes.log`。`PYTHONHASHSEED` 0・1・7・12345）：

| 項目 | W48 | W45 との比較 |
|---|---|---|
| JSON | `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b` | 同じ |
| text | `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982` | 同じ |
| request の数 | 11 | 同じ |
| scenario の数 | 12 | 同じ |

- 4 つの seed のすべてで同じである。
- 実演の値はどれも宣言に合うので、W48 の検査は実演の出力を変えない。

## 8. 守る道の確かめ

commit 1（`0dbe5ab`）と起点 `a28dfd3` の差（`git diff --name-status a28dfd3 0dbe5ab`）：

| 状態 | 道 |
|---|---|
| M | `tests/prototypes/wp2_15/model.py` |
| M | `tests/prototypes/wp2_15/test_w45_wp2_15_corrections.py` |
| M | `tests/prototypes/wp2_15/test_w47_wp2_15_test_strength.py` |
| A | `tests/prototypes/wp2_15/test_w48_wp2_15_type_conformance.py` |

commit 2 は、この文書 `docs/reviews/W48_TYPE_CONFORMANCE.md` を加えるだけである。

守る道ごとの、起点との差のファイル数（commit 1）：

| 道 | 差 |
|---|---|
| `tests/prototypes/wp2_15/` の外のすべて | 0 |
| `src` | 0 |
| `tests/prototypes/wp2_09`、`wp2_10`、`wp2_12`、`wp2_13`、`wp2_14`（W24〜W28） | 0 |
| `tests/prototypes/phase3a_p0` | 0 |
| `docs/design`、`docs/decisions` | 0 |
| `pyproject.toml`、`uv.lock`、`.importlinter` | 0 |
| `.github` | 0 |
| `docs/STATUS.md`、`AGENTS.md`、`CLAUDE.md` | 0 |

- 他の branch には触れていない。

## 9. 残る限界

1. **PW46-03（INFO、W43 から既存）は直していない。** `prototypes.wp2_13.pipeline.CRITERIA`（module の水準の W26 の object）を作り直した後の公開の扱いは、W47 §9 の 1 のまま。W48 の範囲（構築での container の種類）の外である。
2. **W48 が確かめるのは container の種類だけである。要素の型の違いは、構築で拒否されないことがある（W48 で観測。凍結 W47 から既存。直していない）。**
   - container でない値の型の違い（例：`str` の field に `int`、別の dataclass）は、W48 では確かめない。各構築子と run の型の門の範囲のままである。
   - 観測した例：`selection.decisions`（`tuple[StepDecision, ...]`）に W26 の `ScoringPolicy` を一つ入れた run は、構築で受け入れられる。
     - `reverify` の完全性の判定は偽である。
     - 公開は `AttributeError: 'ScoringPolicy' object has no attribute 'step_id'` で失敗する（閉じた側）。
     - これは W47 §3.3 で `FrozenMapping` について記録したのと同じ種類の失敗である（`PublicationError` ではない）。
   - 凍結 W47（`a28dfd3`）でも同じ結果である（`W48_wrong_element.log`）。W48 が持ち込んだものではない。
   - W48 の決定は container を対象にしている。要素の型まで構築で拒否するかどうかは、設計の持ち主が決める事項として残す（§10 の 1）。
   - これが §6 の MT6 が生き残る唯一の道である。
3. **W29 の部品は単独では、宣言と違う container を受け入れる。** 拒否は、その部品が run（または request）に入る時点で起きる。部品に型の門を足すことはしなかった。W45 の写しの約束（部品は自身の写しを持つ）を観測する W47 の試験が、この道を使っている。
4. **request の可変の container は、W48 の `ValueError` ではなく W39 の `TypeError` で拒否される。** 拒否の例外の種類は、run（`ValueError`）と request（list・dict・set・`FrozenMapping` は `TypeError`、種類の違う不変の container は `ValueError`）で一つではない。W39 の契約を変えないための選択である。
5. **run の検査の順：** 公開の契約（`publication_problems`）が先に走る。宣言と違う container がそこで別の `ValueError`（「publication contract …」）を起こす場合は、その文言になる。試験で使った入力では、どれも W48 の文言になった。
6. **費用：** `typing.get_type_hints` を構築のたびに呼ぶ。試作の大きさでは試験の所要時間に目立つ差は無かったが、測ってはいない。
7. **`Any` の field が増えれば、その下は確かめない。** 今は W29 に `Any` の field は無い（`W48_inventory.txt`）。
8. **この確認は独立ではない。** 実装した agent 自身が決定を実装し、試験を書き、変異を選び、結果を分類した。

## 10. 内部の最終点検に求めること（提案）

1. **§9 の 2 の決定：** 要素の型の違い（例：`StepDecision` の位置に W26 の `ScoringPolicy`）も run の構築で拒否するか。
   - 今は構築で受け入れられ、公開で `AttributeError` になる（W47 から既存）。
   - 拒否すると決めた場合は、§6 の MT6 を検出する試験も同時に足せる。
2. §3 の表が、W45 の写しの約束と W48 の決定を正しく合わせているか。特に、部品の単独では受け入れて run で拒否する、という二段の扱い。
3. request の例外の種類が二つ（W39 の `TypeError` と W48 の `ValueError`）あることを、このまま認めるか。
4. `ComparisonStage.declared` の注記の変更（`tuple[Any, ...]` → `tuple[DeclaredRun, ...]`）が妥当か。
5. §5.3 の W47 の試験の変更が、PW46-01 の意図（W45 の写しの list・dict・`FrozenMapping` の枝の試験）を保っているか。

## 費用の確認

- 費用は $0 である。
- 有料の API、実際の model、外部の VM、E-5・E-6、validation・holdout の資料、特権の試験、CI の起動は、どれも行っていない。

## 最終の状態の記述

- 宣言と違う種類の container を、run と request の構築で拒否するようにした（run は `ValueError`、W45 の未知の型の拒否と同じ種類）。
- 宣言どおりの入力は今までどおり受け入れられ、実演の hash は W45 と同じである。
- W45・W47 の持ち主の性質は保たれている（62 件の変異の再実行で、生き残り 0）。
- W48 の変異は 11 件のうち 10 件が振る舞いで検出された。求められた 3 つの種類はすべて検出された。生き残りの MT6 は、範囲の外の要素の型の違いを通してしか観測できない（§6）。
- 要素の型の違いは構築で拒否されないことがある（§9 の 2、W47 から既存）。決める必要がある事項として記録した。
- **W29 は内部の最終点検まで受け入れられていない。**
- Phase 2 は 9/15 のまま。P0 の準備と P1 の文書の受入は変わらない。
