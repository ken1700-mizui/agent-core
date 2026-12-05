# W47：W46 の事前点検の指摘への試験の補強（PW46-01・PW46-02）

> **状態：DRAFT。** この文書は、W45 の内部の事前点検（③、W46）が出した試験の穴 2 件（PW46-01 LOW、PW46-02 LOW）への補強と、その証拠を記録する。**この確認は実装した agent 自身によるもので、独立の審査ではない。** W29 は Codex の最終審査まで受け入れられていない。どの Gate も合格にしていない。Phase 2 は 9/15 のまま。P0 の準備と P1 の文書の受入はどちらも変わらない。
>
> **範囲：**
> - 変えたもの：新しい試験 `tests/prototypes/wp2_15/test_w47_wp2_15_test_strength.py`（17 件）と、この文書だけ。
> - `model.py` を含む試作の実装は変えていない。既存の試験も変えていない。
> - 変えていないもの：`src`、W24〜W28、`docs/design`、`docs/decisions`、`pyproject.toml`、`uv.lock`、`.importlinter`、`.github`、`docs/STATUS.md`、`AGENTS.md`、`CLAUDE.md`、他の branch。
> - **push も CI も行っていない。**
> - subagent は使っていない（`AGENTS.md` §5）。

## 1. 起点と最終の SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点 | `09f8fe3a2cda3f103759205b645c1d161c4897df`（期待と一致。local・remote・fetch した先頭が同じで、作業の木は空） |
| W47 の commit 1（試験だけ） | `5098fa66fdada7a2ebf1a4dca669f15a28b80984`（親は起点。secret scan は rc=0） |
| W47 の commit 2（文書：この文書） | この文書を含む commit（親は commit 1。自身の SHA は文書の中に書けないので報告で示す） |
| remote | `09f8fe3` のまま（push していない） |

試験と実装の sha256：

| ファイル | sha256 |
|---|---|
| `tests/prototypes/wp2_15/model.py`（凍結 W45 のまま） | `178a377d048e7416a606f23f3cd4edbbb7fddfa666669f5fec3c403d6799215a` |
| `tests/prototypes/wp2_15/test_w47_wp2_15_test_strength.py` | `cc248cd3be3a94a19624201b63a140d3f22d34ec9fc6365e7f86fd9781c741b5` |

## 2. 指摘と対応の要約

| 指摘 | 重さ | 内容 | 対応 |
|---|---|---|---|
| PW46-01 | LOW | `_detach` の list・dict の分岐と `FrozenMapping` の分岐を守る試験が無い。点検者の変異 MI（list・dict の共有）と MK（`FrozenMapping` の値の共有）が、wp2_15 の 1,343 件をすべて通った | 5 件の試験を足した。MI は 3 件、MK は 1 件の新しい試験で検出される（§3、§6） |
| PW46-02 | LOW | 13 件の意味の変異が、それぞれちょうど 1 つの試験でしか検出されない | 別の道で検出する試験を 12 件足した。13 件のすべてが 2 つ以上の独立した試験で検出される（§4、§6） |
| PW46-03 | INFO | W43 から既存。W26 の `EvaluationCriteria`（`prototypes.wp2_13.pipeline.CRITERIA`）は `__init__` で作り直せる | 直さない。§9 に記録する |

**W45 の振る舞いの欠陥は見つからなかった。** 新しい試験 17 件は、`model.py` を変えずに凍結 W45 で全件通る（§5）。ただし、型を守らない入力に対する拒否の種類の違いを1つ記録し、決める必要があるとした（§3.3）。

## 3. PW46-01 への対応

### 3.1 観測した道

- 呼び出し側は `dataclasses.replace(run, selection=replace(selection, decisions=...))` で run を作れる。
- run は W24 の selection の中の container を、型を確かめずに受け入れる（W45 の約束は §3.3）。
- 呼び出し側が渡した container を、run を作った後に変える。
- それでも run の状態、表現（`repr`）、`hash`、request の `hash`、公開の結果（digest、または拒否の種類と文言）が変わらないことを固定した。

### 3.2 足した試験

| 試験 | 入力 | 呼び出し側の操作 | 固定したこと | 検出する変異 |
|---|---|---|---|---|
| `test_pw46_01_a_list_the_caller_pops_does_not_change_the_run` | `decisions` に list | `pop()` と `clear()` | run の見る `decisions` は 2 件のまま。`repr`・`hash` の結果・request の `hash`・公開の結果（`PublicationError`）が同じ | MI |
| `test_pw46_01_a_dict_the_caller_clears_does_not_change_the_run` | `screening` に dict | `clear()` | 件数と、上の4つが同じ | MI |
| `test_pw46_01_a_frozen_mapping_value_the_caller_reinitializes_does_not_change_the_run` | `decisions` に、W24 の `StepDecision` を値に持つ `FrozenMapping` | その `StepDecision` を `__init__` で作り直す（W24 の object は一度だけ初期化される型ではない） | run の見る `note` と `selected` が元のまま。`repr`・`hash`（整数）・request の `hash`・公開の結果が同じ | MK |
| `test_pw46_01_a_frozen_mapping_of_shareable_values_is_kept_as_it_is` | `unmet` に、str だけの `FrozenMapping` | なし | 変えられない部分だけの mapping は写さずに共有する（W45 §3 の目録） | （分岐の反対側の確認） |
| `test_pw46_01_type_violating_containers_are_copied_and_never_published` | tuple の field に list、`FrozenMapping` | なし | §3.3 の約束どおり：受け入れて写す（読むたびに別の object、呼び出し側の object ではない）。公開はされない | MI |

### 3.3 型を守らない入力についての W45 の約束と、今の振る舞い

**W45 の文書が約束していること**（`docs/reviews/W45_W44_AUTHORITATIVE_STATE_OWNERSHIP.md`）：

- §3 の目録の「入れ子の container」の行：「共有できない部分を含む tuple・frozenset は作り直す。list・dict は写す（実演の木には無い）。未知の型は request（`_mutable_parts`）と run（`_foreign_parts`）が拒否する」。
- §4：「写すもの：W24〜W28 の dataclass は構成子を走らせずに field ごとに写し、frozen な pydantic の model は `model_copy(deep=True)` で写し、list と dict は作り直す。」「未知の型はそのまま返す。持ち主（request・run）がそれを拒否する。」

つまり、list・dict・`FrozenMapping` は「写して受け入れる」側であり、拒否する側ではない。**W24 の field の宣言（tuple）と違う container を、run の構築で拒否するという約束は、W45 の文書に無い。** run の型の門（`_type_problems`）が確かめるのは、run 自身の field の型だけである。

**試験で固定した今の振る舞い：**

| 入力 | 構築 | 保持 | `reverify` | 公開 |
|---|---|---|---|---|
| `decisions` に list | 受け入れる | 自身の写し（読むたびに新しい list） | REJECTED | `PublicationError`（保存された完全性の判定が今の内容に当てはまらない） |
| `decisions` に `FrozenMapping` | 受け入れる | 型は `FrozenMapping` | （試験では見ていない） | **`AttributeError`**（報告の本体を作る `_selection` が、mapping の鍵を `StepDecision` として読む） |

**決める必要があること（振る舞いは変えていない）：**

- どちらも閉じた側に失敗する（公開されない）。ただし `FrozenMapping` の場合は `PublicationError` ではなく `AttributeError` であり、検証の前に報告の本体の組み立てで失敗する。
- この振る舞いは凍結 W43（`9f8c409`）でも同じである（`AttributeError: 'int' object has no attribute 'step_id'`。W45 が持ち込んだものではない）。
- 次のどちらにするかは決める必要がある：
  1. run の構築で、W24〜W28 の field の宣言と違う container を拒否する；
  2. 公開で `PublicationError` として拒否する（報告の本体の組み立ての前に型を確かめる）。
- 試験は今の振る舞いを `pytest.raises(AttributeError, ...)` で固定している。決めた後には、この試験の期待を変える必要がある（その時は、変える前に理由を記録する）。

## 4. PW46-02 への対応

各変異について、既存の検出の試験とは**別の入力、別の観測点、または別の操作**で検出する試験を足した。

| 変異 | 入れた誤り | 既存の検出の試験（入力・観測点） | 足した試験（入力・観測点） |
|---|---|---|---|
| M2 | 形の比較で正確な型を比べない | W37 `test_a_nested_value_equal_only_by_python_equality_is_rejected[selection_status_str]`（selection の `status` を plain str に。`reverify` で見る） | `test_pw46_02_m2_a_selected_tool_reason_equal_only_as_a_plain_string_is_refused`（2 段下の `decisions[0].selected.reason_code` を plain str に。digest は同じ。公開の拒否と、完全性の理由の文言で見る） |
| M4 | `_present` を真偽値に戻す | W37 `test_absence_is_exactly_none_or_the_empty_tuple`（組み込みの falsy な値） | `test_pw46_02_m4_absence_is_not_decided_by_truth_value`（自身の真偽値が偽の object：空の `FrozenMapping`、`__bool__`・`__len__` を持つ object） |
| M-INT1d | 区間の順の検査を外す | W39 `test_a_malformed_interval_is_refused_without_coercion[reversed]`（固定の対。`published_problems`） | `test_pw46_02_m_int1d_the_real_interval_swapped_is_refused_by_the_renderer`（実際の不完全な比較が公開した区間の端を入れ替える。`render_text` の拒否） |
| M-INT1e | INCOMPLETE_EVIDENCE 以外で区間を許す | W39 `test_bounds_on_a_complete_comparison_are_prohibited`（DESCRIPTIVE_ONLY。`published_problems`） | `test_pw46_02_m_int1e_bounds_on_an_invalid_comparison_are_refused_by_the_renderer`（INVALID の比較。`render_text` の拒否） |
| M-INT2b | 葉の名前が `primary_bounds` ならどこでも float を許す | W39 `test_the_interval_path_is_the_only_place_a_bounds_float_is_published`（`evaluation` の下の対） | `test_pw46_02_m_int2b_a_bounds_leaf_name_under_the_binding_is_not_a_float_path`（`binding` の下。単独の float と対の両方） |
| M-REQ4 | null の集計を許す | W39 `test_a_tally_value_is_never_null`（`by_status`。`published_problems`） | `test_pw46_02_m_req4_a_null_tally_in_another_map_is_refused_by_the_renderer`（`by_task_outcome`。`render_text` の拒否） |
| M-REQ5 | `render_text` が形の検査をせずに整形する | W39 `test_raw_formatting_refuses_a_malformed_report`（null の数） | `test_pw46_02_m_req5_the_renderer_refuses_an_unpublished_field`（公開に無い field。整形そのものは無視してしまう field） |
| MW3 | 構成子が呼び出し側の文字列を受け入れる | W41 `test_w40_01_the_public_constructor_cannot_build_a_publication_from_fields`（作った文字列。class から） | `test_pw46_02_mw3_the_verified_text_of_a_real_publication_does_not_make_one`（実際の検証済みの公開の JSON。その公開の型から、`__new__` からも） |
| MX4a | demo の metadata の不一致を受け入れる | W43 `test_w42_04_a_scenario_cannot_show_another_scenarios_publication`（拒否された報告を完了の run として） | `test_pw46_02_mx4a_the_scenario_builder_refuses_a_foreign_or_unnamed_report`（完了の報告を blocked の scenario として。scenario id の無い報告） |
| MY7 | run の未知の型の検査を外す | W45 `test_a_run_refuses_a_value_no_owner_copies`（W29 の `ComparisonStage.declared`） | `test_pw46_02_my7_md_a_foreign_value_inside_a_w24_object_is_refused`（W24 の selection の `decisions[0].note`）、`test_pw46_02_ml_md_a_foreign_value_in_another_field_of_a_w29_object_is_refused`（`ComparisonStage` の別の field） |
| MD | 未知の型を「何も無い」と報告する（`_foreign_parts`） | 同上 | 同上の2件 |
| ML | W29 の object の中を検査しない（`_foreign_parts`） | 同上 | `test_pw46_02_ml_md_a_foreign_value_in_another_field_of_a_w29_object_is_refused`（`candidate_digest` と `build_reasons[0]`） |
| MH | frozen な pydantic の model を写さずに共有する | W45 `test_handed_out_pydantic_models_do_not_reach_the_run`（読み手に渡した pin） | `test_pw46_02_mh_a_tool_pin_the_caller_gave_and_reinitialized_does_not_reach_the_run`（呼び出し側が自分で作って渡した pin を、pydantic の `__init__` と `__setstate__` で書き換える） |

**補足：**
- **M4 は run を通しては観測できない。** run の型の門は、falsy でありながら存在する値を通さない。dataclass は真、空でない tuple は真、`None` と `()` は偽で、真偽値と `_present` の結果がすべての正当な入力で一致する。そのため、足した試験も `_present` を直接呼ぶ（入力は別）。W37-C の約束は、型の門が変わった時のための多層の守りである。
- **ML の観測点は1つの class に限られる。** W29 の object のうち、構成子が未知の型を受け入れるのは `ComparisonStage` だけだった（`CaseRun`・`Finding`・`IntegrityResult`・`IntegrityReason`・`WithheldArtifact` は構成子が拒否する。`$S/w47_probe2.py` で確かめた）。そのため、足した試験は同じ class の別の field を使う。
- **MD・ML・MH の定義：** W46 の点検者の変異の正確な差分は受け取っていない。この文書では次の定義で入れた（§6 の注入の点）。点検者の定義と違えば、W48 以降で合わせる必要がある。

## 5. 凍結 W45 での実行

- `model.py` を含む試作の実装は、起点 `09f8fe3` のまま（sha256 は §1）。
- 新しい試験 17 件を凍結 W45 で実行した：**17 passed**（`-W error::ResourceWarning`）。
- これは、補強した試験が W45 の振る舞いを正しいと認めることの確認であり、赤の段階ではない（W47 は試験だけを足すため）。

## 6. 変異の結果

**方法：**
- 各変異は、作業の木の `tests/prototypes` の写しに1か所（または組）の置き換えを入れ、WP2-15 の10個の試験ファイル（W29〜W47、計 1,360 件）を実行した。
- marker は §7 と同じで、`-W error::ResourceWarning` を付けた。
- 置き換えの錨は、ちょうど1回だけ現れることを、実行の前に 62 件のすべてで確かめた。
- 分類：BEHAVIOURAL（構造の試験以外が失敗）、STRUCTURAL、NOT DETECTED、NOT COUNTED（収集の誤り・実行の誤り）。収集の誤りは検出に数えない。
- **バイト単位の復元：** 各変異の後、写しの中の変異したファイルを元のバイトで書き戻し、作業の木のファイルと sha256 が一致することを確かめた。さらに、作業の木の `tests/prototypes` 全体の digest が、実行の前後で同じであることを確かめた（`1259e8ab4835faae7d595ea705aecdae6e8b4aeb9220bd4d596442cd80627153`）。
- スクリプト：`$S/w47_mutate.py`（W45 の 57 件の表を `w45_mutate.py`・`w45_mutate_own12.py` から読み、W47 の 5 件を加える）。記録：`W47_mutation.log`、`W47_detector_table.txt`。所要 59 分。

**結果：62 件のすべてが BEHAVIOURAL。** すべての実行が 1,360 件を収集し、すべての変異のファイルがバイト単位で復元された。作業の木は変わっていない。

| 集合 | 件数 | 結果 |
|---|---|---|
| W45 の 57 件の再実行（M-OWN1・M-OWN2 は W45 の 1 行の錨） | 57 | 57 件すべて BEHAVIOURAL |
| W47 で加えた変異（MI、MK、MD、ML、MH） | 5 | 5 件すべて BEHAVIOURAL |

**W47 で加えた変異の注入の点：**

| 変異 | 置き換え |
|---|---|
| MI | `_detach` の list と dict の分岐を、`return value`（そのまま共有）に置き換え |
| MK | `_detach` の `FrozenMapping` の分岐の `return FrozenMapping(pairs)` を `return value` に置き換え |
| MD | `_foreign_parts` の最後の `return [f"{path} is a {kind.__name__}"]` を `return []` に置き換え（`_mutable_parts` の同じ行は変えない） |
| ML | `_foreign_parts` の dataclass の分岐の前に、`if kind in _INIT_ONCE: return []` を加える |
| MH | `_detach` の `value.model_copy(deep=True)` を `value` に置き換え |

**検出の表（MI・MK と、PW46-02 の 13 件）：**

数は、失敗した試験の関数の数（parametrize の場合は1つと数える）である。

| 変異 | 検出した試験の数 | 既存 | W47 | 検出した試験 |
|---|---|---|---|---|
| MI | 3 | 0 | 3 | W47 `test_pw46_01_a_list_the_caller_pops_does_not_change_the_run`、`test_pw46_01_a_dict_the_caller_clears_does_not_change_the_run`、`test_pw46_01_type_violating_containers_are_copied_and_never_published` |
| MK | 1 | 0 | 1 | W47 `test_pw46_01_a_frozen_mapping_value_the_caller_reinitializes_does_not_change_the_run` |
| M2 | 2 | 1 | 1 | W37 `test_a_nested_value_equal_only_by_python_equality_is_rejected`、W47 `test_pw46_02_m2_…` |
| M4 | 2 | 1 | 1 | W37 `test_absence_is_exactly_none_or_the_empty_tuple`、W47 `test_pw46_02_m4_…` |
| M-INT1d | 2 | 1 | 1 | W39 `test_a_malformed_interval_is_refused_without_coercion`、W47 `test_pw46_02_m_int1d_…` |
| M-INT1e | 2 | 1 | 1 | W39 `test_bounds_on_a_complete_comparison_are_prohibited`、W47 `test_pw46_02_m_int1e_…` |
| M-INT2b | 2 | 1 | 1 | W39 `test_the_interval_path_is_the_only_place_a_bounds_float_is_published`、W47 `test_pw46_02_m_int2b_…` |
| M-REQ4 | 2 | 1 | 1 | W39 `test_a_tally_value_is_never_null`、W47 `test_pw46_02_m_req4_…` |
| M-REQ5 | 5 | 1 | 4 | W39 `test_raw_formatting_refuses_a_malformed_report`、W47 `test_pw46_02_m_req5_…`、`test_pw46_02_m_int1d_…`、`test_pw46_02_m_int1e_…`、`test_pw46_02_m_req4_…`（`render_text` を観測点にした試験） |
| MW3 | 2 | 1 | 1 | W41 `test_w40_01_the_public_constructor_cannot_build_a_publication_from_fields`、W47 `test_pw46_02_mw3_…` |
| MX4a | 2 | 1 | 1 | W43 `test_w42_04_a_scenario_cannot_show_another_scenarios_publication`、W47 `test_pw46_02_mx4a_…` |
| MY7 | 3 | 1 | 2 | W45 `test_a_run_refuses_a_value_no_owner_copies`、W47 `test_pw46_02_my7_md_…`、`test_pw46_02_ml_md_…` |
| MD | 3 | 1 | 2 | 同上 |
| ML | 2 | 1 | 1 | W45 `test_a_run_refuses_a_value_no_owner_copies`、W47 `test_pw46_02_ml_md_…` |
| MH | 2 | 1 | 1 | W45 `test_handed_out_pydantic_models_do_not_reach_the_run`、W47 `test_pw46_02_mh_…` |

- 既存の検出の試験の数（「既存」の列）は、点検者の報告（それぞれちょうど1つ、MI・MK は 0）と一致した。
- MI と MK は新しい試験で検出された。13 件はすべて 2 つ以上の独立した試験で検出された。

## 7. 回帰と静的な検査

| 項目 | 値 |
|---|---|
| 対象 | W43・W45 の文書の表にある選択（`tests/prototypes` の 15 ファイル：W44 の選択の 14 ファイルと W45 の試験）と、W47 の新しい試験 |
| marker | `-m "not privileged and not sandbox and not simulation and not e5 and not e6"`、`-W error::ResourceWarning` |
| 資源 | `ulimit -n 1024`。UID 0 の `--basetemp` は root 所有（`root:root`、mode 700）の `/root/w47-basetemp-uid0` の下 |
| 実行した木 | 作業の木の写し（`$S/w47_regress.sh`。commit 1 の内容と同じ。sha256 は §1） |
| 記録 | `W47_regress.log`、`W47_static.log` |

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
| **総計** | **2,070 passed** | **2,070 passed** |
| 失敗・skip・deselect | 0 | 0 |
| 所要時間 | 230 秒 | 227 秒 |

静的な検査（すべて rc=0）：
- `ruff format --check`：397 のファイルが整形済み
- `ruff check`：通過
- `mypy`：397 のファイルで問題なし
- `PYTHONPATH=src lint-imports`：10 の契約を保持、0 の破れ
- `tools/secret_scan.py`：worktree・index・commit 1 のそれぞれで rc=0

## 8. 守る道の確かめ

commit 1（`5098fa6`）と起点 `09f8fe3` の差（`git diff --name-status 09f8fe3 5098fa6`）：

| 状態 | 道 |
|---|---|
| A | `tests/prototypes/wp2_15/test_w47_wp2_15_test_strength.py` |

commit 2 は、この文書 `docs/reviews/W47_W46_TEST_STRENGTH.md` を加えるだけである。

守る道ごとの、起点との差のファイル数：

| 道 | 差 |
|---|---|
| `src` | 0 |
| `tests/prototypes/wp2_15/model.py` とその他の試作の module | 0 |
| 既存の試験ファイル（W29〜W45） | 0 |
| `tests/prototypes/wp2_09`、`wp2_10`、`wp2_12`、`wp2_13`、`wp2_14`（W24〜W28） | 0 |
| `tests/prototypes/phase3a_p0` | 0 |
| `docs/design`、`docs/decisions` | 0 |
| `pyproject.toml`、`uv.lock`、`.importlinter` | 0 |
| `.github` | 0 |
| `docs/STATUS.md`、`AGENTS.md`、`CLAUDE.md` | 0 |

- 他の branch には触れていない。push をしていないので、remote の ref は変わらない。

## 9. 残る限界

1. **PW46-03（INFO、W43 から既存。直さない）：**
   - `prototypes.wp2_13.pipeline.CRITERIA`（W26 の `EvaluationCriteria`）は、普通の API の `__init__` で作り直せる。
   - 変える前に作った run の公開は、`prototypes.wp2_12.model.CriteriaMismatchError`（「the criteria differ from the ones frozen with the suite」）で拒否される。安全側だが、`PublicationError` ではない。
   - 変えた後の状態で作った run は、そのまま公開される（`STAGES_COMPLETED`、完全性の判定は真）。
   - 混ざった状態の公開は起きない。
   - W45 §3 の目録の外（module の水準の W24〜W28 の object）。
   - 別の process で確かめた（`$S/w47_pw46_03.py`、`W47_pw46_03.log`）。
2. **型を守らない入力の拒否の種類は決まっていない（§3.3）。** `FrozenMapping` を W24 の tuple の field に入れた run は、公開で `AttributeError` になる（W43 から同じ）。試験はこれを今の振る舞いとして固定している。
3. **MK を検出する試験は1つだけである。** 要求は「新しい試験で検出されること」で、満たしている。2つ目の独立した検出は足していない。
4. **他にも、検出が1つの試験の関数だけによる変異がある（今回の対象の外）：** M6、M-INT1b、M-INT1c、M-OWN4、MX3、MX11。どれも、1つの parametrize された試験の複数の場合（2〜10 件）で検出される。
   - W45 の文書 §8 の「単一の試験だけで検出された変異（10 件）」は、失敗した場合の数が1のものを数えていた。点検者は試験の関数で数えて、MD・ML・MH を加えた。数え方の違いで、上の6件は W45 の表には載っていなかった。
5. **M4 は run を通しては観測できない（§4 の補足）。** 両方の試験とも `_present` を直接呼ぶ。
6. **ML の観測点は `ComparisonStage` に限られる（§4 の補足）。**
7. **MD・ML・MH の差分は、この文書の定義による（§6）。** 点検者の正確な差分とは照合していない。
8. **この確認は独立ではない。** 実装した agent 自身が試験を書き、変異を選び、結果を分類した。

## 10. Codex の最終審査に求めること（提案）

1. §3.3 の決定：型を守らない container を、run の構築で拒否するか、公開で `PublicationError` として拒否するか。
2. PW46-03 を W45 §3 の目録の範囲に入れるべきか（module の水準の W24〜W28 の object）。
3. MD・ML・MH の定義（§6）が、点検者の変異と同じ意味か。
4. §9 の 3・4 の、検出が1つの試験の関数だけによる変異に、補強が要るか。

## 費用の確認

- 費用は $0 である。
- 有料の API、実際の model、外部の VM、E-5・E-6、validation・holdout の資料、特権の試験、CI の起動は、どれも行っていない。

## 最終の状態の記述

- PW46-01・PW46-02 に対して、試験だけを足した（17 件）。`model.py` は変えていない。
- MI・MK は新しい試験で検出され、PW46-02 の 13 件はすべて 2 つ以上の独立した試験で検出される。W45 の 57 件の再実行も、すべて振る舞いで検出された。
- **W45 の振る舞いの欠陥は見つからなかった。** 型を守らない入力の拒否の種類の違い（§3.3）は、決める必要がある事項として記録した。
- **W29 は Codex の最終審査まで受け入れられていない。**
- Phase 2 は 9/15 のまま。P0 の準備と P1 の文書の受入は変わらない。
