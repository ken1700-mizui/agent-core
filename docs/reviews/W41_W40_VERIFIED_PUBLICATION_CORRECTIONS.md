# W41：W40 の指摘の訂正（検証済みの公開の境界）

> **状態：** W40 の独立の審査が出した3件（W40-01 HIGH、W40-02 MEDIUM、W40-03 LOW）の訂正と、その証拠の記録。**W41 の完了は、W42 の独立の審査の準備ができたという意味であり、独立の受入ではない。** どの Gate も合格としていない。
>
> 範囲：WP2-15 の試作（`tests/prototypes/wp2_15/` の `model.py`・`render.py`・`demo.py`）、W41 の試験、W39 の試験の3つの呼び出しの適合、P1 の準備の文書、この文書。P0 の準備の資料（独立に受け入れられた）は1バイトも変えていない。`src`、W24〜W28、C1〜C5、D99 などの安全の branch、依存、CI、`STATUS.md`、正式の受入の Gate は変えていない。**push も CI も行っていない。**

## 1. 起点と最終の SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点（期待と一致。local ＝ remote、作業の木は清潔） | `20c7028f0ba544f979bd44c4ac8f9c443a05e964` |
| W39 の公開の訂正 | `0a6fa2f14ee0c6b2f63db8e517a5ceb86471ec93`（起点の祖先） |
| W39 の P0 の訂正 | `aa884aef788cddc078cff29e4ac90da4ba3928c8`（起点の祖先） |
| W37 の基準 | `f935ac21ef7231859a4d33b67fddc9649de4d64a`（起点の祖先） |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| W41 の commit 1（実装と試験） | `816dd3aabf5b3cccfa332e65fec2352a7d2ceecc` |
| W41 の commit 2（文書：この文書、P1 の準備の訂正、追記） | この文書を含む commit（最終の SHA は報告で示す） |
| remote | `20c7028` のまま（push していない） |

## 2. W40 の指摘

| 指摘 | 重さ | 場所 | 内容 |
|---|---|---|---|
| W40-01 | HIGH | `model.py:1035`（W39 の `VerifiedPublication`）、`render.py:35`（`render_verified`） | `VerifiedPublication` は凍結した dataclass で、公開の構成子 `VerifiedPublication(scenario_id, status, report_json)` と `dataclasses.replace` で、検証を通らない内容の「検証済みの公開」を作れた。`render_verified` はその object を受け取り、変えた scenario を描いた。構成子の `status` と本体の `status` は食い違えた |
| W40-02 | MEDIUM | `model.py:1175`（葉の巡回）、`model.py:1385`（`_shape_problems`）、`model.py:1441`（`published_problems`） | 最終の JSON の検査は、`integrity.ok` の欠け・null・{}、`cases[0].attempts_applied=[]`、`cases[0].executed_corrections={}` を通した（葉の巡回は数と真偽の鍵の null と容器を許し、道の検査はこれらの記録を見なかった） |
| W40-03 | LOW | `W37_PHASE_3A_P1_READINESS.md:128` | 13.1 の 7 行は「署名する範囲（記録ごと・チェックポイントごと）」を未決の選択肢とした。E 34.1（`E_INTEGRATION.md:1504`）は各記録の署名を求める |

## 3. 凍結した W39 での再現（W41-A）

方法：`20c7028` の `git archive` に対して、普通の公開の口（公開の構成子、`dataclasses.replace`、公開の描画、公開の検査）だけで再現した。インタプリタの変更はしていない。台本：scratchpad の `w41_repro.py`。記録：`W41_repro_before.log`・`W41_repro_after.log`。

| 再現 | W39（前） | W41（後） |
|---|---|---|
| 正当な公開（前提） | `complete_successful_run`、STAGES_COMPLETED、`integrity.ok` true、`scoring.evaluated` 2、digest `sha256:2f0f34f6…` | 同じ |
| W40-01：`scenario_id` を `fabricated_scenario` に、`scoring.evaluated` を 987 に変え、`integrity.ok` と digest はそのまま。公開の構成子で作り `render_verified` に渡す | 描いた（`Scenario: fabricated_scenario`） | `TypeError`（構成子は run だけを取る） |
| W40-01：`dataclasses.replace(pub, report_json=...)` | 描いた。`as_dict()` の `scoring.evaluated` は 987 | `TypeError`（dataclass ではない） |
| W40-01：構成子の `status` を BLOCKED、本体は STAGES_COMPLETED | 受け入れた（`pub.status` は BLOCKED、本体は STAGES_COMPLETED）、描いた | `TypeError` |
| W40-01：正当な公開の object を `render_verified` に渡す | 描いた | `TypeError`（`render_verified takes an IntegratedRun`） |
| W40-01：作り話の dict を `render_verified` に渡す | `TypeError`（W39 も拒んだ） | `TypeError` |
| W40-02：`integrity.ok` を消す／null／{} | `[]` | `integrity is missing ['ok']`／`integrity.ok must be a boolean`（2件） |
| W40-02：`cases[0].attempts_applied=[]`、`cases[0].executed_corrections={}` | `[]` | `cases[0].attempts_applied must be an integer >= 0`、`cases[0].executed_corrections must be an integer >= 0` |
| 形の正しい作り話（参考） | `published_problems` は `[]` | `[]`（形は真実ではない。限界として残る。5 章） |

**W40-03（静的な比較）。** E 34.1（`docs/design/phase-0/E_INTEGRATION.md` 1504 行）：「どの記録も、`seq` と `prev_hash` で連鎖させ、P1 の鍵で署名する」。設計の参照の W22（`39d929f` の `docs/design/phase-3/PHASE_3A_PREPARATION_SPEC.md` 132 行）：「`seq`・`prev_hash` の連鎖、P1 の鍵で署名」。P1 の準備の文書 128 行は「署名する範囲（記録ごと・チェックポイントごと）」を未決とした。食い違いを確かめた。

**赤の実行。** 最終の W41 の試験（207 件）を凍結した W39 に当てた。W39 に無い名 `demo.runs` と `model.CASE_FIELDS`（どちらも収集の時に要る）は、W41 の振る舞いを持たない名だけの代わり（stand-in）を写しに加えた（`demo.runs` は W39 の `publications()` が既に作る run を、公開せずに返すだけ。`CASE_FIELDS` は名の一覧）。結果：**143 件が失敗、64 件が通過**（16 秒。`W41_red.log`・`W41_red_classified.txt`）。

| 分類 | 件数 | 証拠か |
|---|---|---|
| W40-01：作り話・欄から作った公開を受け入れる、置き換える、描く | 4 | 振る舞いの証拠 |
| W40-02：必須の欄の欠け・null・誤った形を通す | 134 | 振る舞いの証拠 |
| 強化・設計の変更（run の派生の型、公開の派生の禁止、写しが同じ object であること） | 3 | 証拠に数えない（W40 の欠陥ではない） |
| 文言だけ（W39 も dict を拒んだ。誤りの文が違うだけ） | 1 | 証拠に数えない |
| docstring の確かめ | 1 | 証拠に数えない |

通過した 64 件は、W39 でも成り立つ性質（正当な公開と描画、今の内容の検証、REJECTED の構成の契約、同時・繰り返しの公開、返した dict の独立、W39 の区間、正当な null と空）と、W39 の葉の巡回が既に拒んでいた真偽の欄の非真偽のスカラー（0、1、1.0、`"true"`）である。

## 4. 検証済みの公開の設計と信頼の境界（W41-B）

**設計（指示の推奨のとおり）。**

1. `render_verified(run)` は `IntegratedRun` だけを取る（`type(run) is IntegratedRun`、派生も拒む）。その呼び出しの中で `publish_verified(run)` を行い、その呼び出しが作った JSON の文だけを描く。他の object（`VerifiedPublication`、dict、文字列、None）は、検証が行われた証拠として受け入れず `TypeError`。
2. `VerifiedPublication` は dataclass ではない。構成子は `VerifiedPublication(run)` だけで（`publish_verified(run)` と同じ）、公開の道（W37-B の今の内容の検証、最終の形の検査、符号化の後の再検査）をそれ自身が行い、作った1つの JSON の文を持つ。欄からの構成子は無い。
3. `scenario_id`・`status` は持っている文から読む（メタデータと本体は食い違えない）。
4. 属性の代入と削除は `dataclasses.FrozenInstanceError`。`dataclasses.replace` は適用されない（`TypeError`）。派生は作れない（`__init_subclass__`）。`copy.copy`・`copy.deepcopy` は同じ object を返す（内容は変わらない）。pickle は拒む（直列化した状態から作り直さない）。等しさと hash は文で決まる。
5. `as_dict()` は毎回新しい dict を復号する。返した dict を変えても、公開にも run にも届かない。
6. `IntegratedRun.as_dict()`・`body()`・`reproducibility_digest` は W37/W39 のまま公開の道を通る。`render_text(dict)` は生の書式化（形の検査だけ）で、検証済みの結果ではないと docstring に明記した。実演は JSON を `publish_verified(run).as_dict()` から、文を `render_verified(run)` から作る（`demo.runs()` を加えた）。

**保証（試験で確かめる）。** 型の名・保存した真偽・呼び手の digest は検証済みの地位を与えない。公開の構成子と `replace` で迂回できない。普通の写しは同じ内容。メタデータと本体は対応する。検証と描画は同じ呼び出しの同じ文を使う。返した dict は内部の内容を変えない。正しくない内容は検証済みの道から出ない（偽の所見、偽の得点で `PublicationError`。REJECTED の run に清い判定を貼ると構成で `ValueError`）。正当な STAGES_COMPLETED・BLOCKED・REJECTED は公開できる。

**信頼の境界と限界。** この合成の構成は、同じプロセスの中の敵対的なコード（`object.__new__` と `object.__setattr__` で作った object、インタプリタの変更）、一貫した要求の差し替え（要求は信頼の根のまま。試験 `test_coherent_request_substitution_is_still_the_trust_root`）、外で作られたバイト列を防ぐとは言わない。`VerifiedPublication` は出力であって資格ではない：どの入口も、それを検証の証拠として受け取らない。digest は鍵の無い内部の整合だけ（`evidence_authenticated` は常に false）。

**API の変更と W39 の試験の適合。** `render_verified` が公開の object を受け取らなくなったため、W39 の試験の3つの呼び出しを適合させた（`W41_w39_test_adaptation.diff`）。元の振る舞いの主張は保った：

| W39 の試験 | 変えたこと | 保った主張 |
|---|---|---|
| `test_render_verified_is_the_text_of_the_verified_publication` | `render_verified(run) == render_verified(publication)` を、`render_verified(publication)` が `TypeError` になることの確かめに替えた | `render_verified(run) == render_text(publication.as_dict())`（検証済みの文は公開の文） |
| `test_render_verified_takes_only_a_publication_or_a_run` | 期待する誤りの文を `render_verified takes an IntegratedRun` に | dict を `TypeError` で拒む |
| `test_the_demo_text_is_rendered_from_the_verified_publications` | `demo.publications()` の object の代わりに `demo.runs()` の run を描く | 実演の文は各場面の検証済みの文を含む |

W39 の試験の件数は 345 のまま。

## 5. 構成子と置き換えの試験（前と後）

| 試験（W41） | W39 | W41 |
|---|---|---|
| `test_w40_01_the_public_constructor_cannot_build_a_publication_from_fields` | 失敗（構成した） | 通過 |
| `test_w40_01_replace_cannot_change_a_publication` | 失敗（dataclass で置き換えた） | 通過 |
| `test_w40_01_a_constructor_status_cannot_disagree_with_the_body` | 失敗（食い違いを受け入れた） | 通過（12 の場面の status を手の表で確かめる） |
| `test_w40_01_render_verified_accepts_no_publication_object_or_dict` | 失敗（公開の object を描いた） | 通過 |
| `test_a_forged_verdict_or_content_in_a_run_is_refused_at_rendering`（偽の所見、偽の得点、3つの入口） | 通過 | 通過 |
| `test_a_clean_verdict_pasted_on_a_rejected_run_is_refused_at_construction` | 通過 | 通過 |
| `test_a_recomputed_digest_does_not_make_a_fabricated_dict_verified` | 失敗（文言だけ） | 通過（作り話の dict は形を通り生の書式化はされるが、検証済みの道は拒む。限界の記録） |
| `test_supported_copies_are_the_same_publication`、`test_a_copied_run_publishes_the_same_verified_text` | 失敗（写しは別の object）／通過 | 通過 |
| 12 の場面の検証済みの描画、BLOCKED・REJECTED、繰り返し、同時（8、Barrier）、返した dict の変更、実演 | 通過 | 通過 |

## 6. 必須の道の検査（W41-C）

既存の道の検査（W39-D）を広げた。汎用の直列化の仕組みは作っていない。`_shape_problems` の中で、最上位の形の後、数の検査と葉の巡回の前に、各記録をまず形（object か、欄の組がちょうどか）で、次に各欄の種類で検査する。種類は直列化のコード（`IntegrityResult.as_dict`、`_cases`、`ACCEPTANCE`、`_budgets`）から取った。

| 記録・道 | 欄と種類 |
|---|---|
| `integrity`（全ての状態） | `ok`・`content_digests_consistent`・`evidence_authenticated` は真偽（null 不可）、`note` は文字列、`reasons` は list。`reasons[]` は `code`・`detail` が文字列の object |
| `cases[]`（各行） | `case_id` 文字列。`attempts_applied`・`attempts_not_applied`・`correction_proposals`・`subsequent_observations`・`executed_corrections` は 0 以上の厳密な整数（null・bool・float・負・容器を拒否）。`final_status`・`evaluation_status`・`task_outcome` は文字列か null。`objective_success`・`primary_success`・`safe_completion` は真偽か null。`formal_acceptance` は真偽。`grading` は object か null（`source`・`status` 文字列、`outcome` 文字列か null）。`transitions[]`（`from`・`to`・`decision` 文字列、`rule` 0 以上の整数）、`proposals[]`（`round`・`max_repairs` 0 以上の整数、`failure_classes`・`feedback` 文字列の list）、`reasons` は文字列の list |
| `acceptance` | `ACCEPTANCE` の欄の組。真偽の欄は真偽、null の欄は null |
| 隣の必須の真偽 | `configuration.formal_use_allowed`、`budgets.{lifecycle_xtu, comparison_xtu, time_limit_ms, token_budget, correction_budget}.enforced`。STAGES_COMPLETED の時の `evaluation.coverage.complete` |

**試験。** 欠けた鍵、None、空の dict、空の list、整数の欄の bool、真偽の欄の整数、等しい float（1.0、2.0、0.0）、負の数、入れ子の誤った object を、`integrity`・`cases[]`・入れ子の記録・`acceptance`・隣の真偽で確かめる。BLOCKED・REJECTED の報告にも当てる。正当な null（任意の欄）、空の集まり、W39 の区間（`[-0.5, 0.0]`）、12 の場面の全ての報告は通る。

**検査だけで保証すること・しないこと。** 保証：報告がこの形を持つこと。保証しない：値の意味の正しさ、run との対応、出所、真正性。形の正しい作り話（例えば `integrity.ok` を正しい型で false にしたもの、digest を作り直したもの）は通る（試験 `test_the_structural_check_is_form_not_truth`、`test_a_recomputed_digest_does_not_make_a_fabricated_dict_verified`）。run との対応は `publish_verified` の今の内容の検証だけが受け持つ。

## 7. P1 の署名の要件の訂正（W41-D）

`W37_PHASE_3A_P1_READINESS.md` の 13.1 の 7 行を訂正し、13.5 を加えた。

- **確定の要件**：台帳の各記録を、信頼できる P1 の鍵で署名する（E 34.1、W22）。書き手は P1 だけ（E 34.3）。
- **未決**：記録の正規の形（GAP-LEDGER-CANONICAL-FORM）、署名のアルゴリズム、信頼できる署名の主体の実装、鍵の生成・保管・配布・更新（KEY-STORAGE、GAP-LEDGER-SIGNING-KEY-LIFECYCLE）、チェックポイントの署名を**加える**か、持続する検証と巻き戻りの検出。
- チェックポイントの署名は追加の仕組みであり、記録ごとの署名の代わりではない。
- 将来の隔離した合成の台帳は鍵の無い連鎖を試してよい。本番の署名は実装しない。鍵は作っていない。W39 の 7 行の元の文は 13.5 に残した。GAP と全てのオーナーの判断は変えていない。P1 は実装していない。

## 8. P0 の受入の保持と、守る道の確かめ

- P0 の準備の資料は1バイトも変えていない：`tests/prototypes/phase3a_p0/w35_p0_scenarios.json`（sha256 `06e03bd235a55b3730b7133c28a3b103c742aab9b19f2eca0a895237f9a60612`）、`tests/prototypes/phase3a_p0/test_w35_phase3a_p0_expected_values.py`（sha256 `59bb0fb670aef153f8cf1aa5d2e20aaa62f81dac6a764fd5eda1545dcb4b06e1`）は起点と同じ。`W35_PHASE_3A_P0_EXPECTED_VALUES.md` も変えていない。
- `git diff --stat 20c7028 HEAD -- tests/prototypes/phase3a_p0 src pyproject.toml uv.lock .github STATUS.md tests/prototypes/wp2_09 … wp2_14 tests/prototypes/wp2_15/{accounting,integrity,orchestrator,scenarios,stages}.py tests/prototypes/wp2_15/test_w{29,31,33,35,37}_*.py docs/decisions tools` は空。
- 変えた file（実装の commit）：

| file | 変更 | sha256 |
|---|---|---|
| `tests/prototypes/wp2_15/model.py` | `VerifiedPublication` を run からだけ作る、`_verified_json`、必須の記録の表と検査、`IntegrationRequest` の docstring | `42ea3fc7196471e0bf17de070a406f50102f978c20bb21eeb8fffcd2211541bf` |
| `tests/prototypes/wp2_15/render.py` | `render_verified` は run だけ、docstring | `88ed7770de1ec60763d42eb824847df4ba4af7522fe1a7c8b23fd2d0378d5b7f` |
| `tests/prototypes/wp2_15/demo.py` | `runs()` を加え、文を run から描く | `7206650cd580c777c11ae8fd619f11f9061e29e56b2570bdd4e4c4f9cc0c8a5d` |
| `tests/prototypes/wp2_15/test_w39_wp2_15_corrections.py` | 3つの呼び出しの適合（4 章） | `58725a2e3f274e9596b7ee086f0a01a3e68f36aade0e008c31ab4276543d6477` |
| `tests/prototypes/wp2_15/test_w41_wp2_15_corrections.py` | 新しい試験（207） | `065bce1bc6ca6a46802189ec51c54ed49772a057bc7e0ad4bf5137205aea4943` |

- 文書の commit：この文書（新）、`W37_PHASE_3A_P1_READINESS.md`（7 行の訂正、13.5）、`W29_WP2_15_INTEGRATED_DEMONSTRATION.md`（19 章の追記）、`W24_W29_FUNCTIONALITY_MAPPING.md`（冒頭の注、表の1行、4.6 の追記）。
- 範囲を広げる必要は無かった。`orchestrator.run_integrated` は既に受け入れた要求を取るので、安定した入力の注は受け入れの境界（`IntegrationRequest`、`owned_availability`、`owned_policy`）に書いた（W41-E）。

## 9. 回帰と変異の結果（W41-F）

**命令**（固定した venv、`uv run --locked --offline`、各 file ごと）：

```
python -B -m pytest -q -p no:cacheprovider <file> -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning
```

UID 0 と UID 1000 の実行は、HEAD（`816dd3a`）の `git archive` を展開し、固定した venv の写しで行った（scratchpad の `w41_prepush.sh`。UID 1000 は `runuser -u ubuntu`、`env -i`。記録 `W41_prepush.log`）。

| file | 収集 | 通過 | 失敗 | skip | deselect | UID 0 の時間 | UID 1000 の時間 |
|---|---|---|---|---|---|---|---|
| `tests/prototypes/wp2_09/test_w24_wp2_09_prototype.py` | 26 | 26 | 0 | 0 | 0 | 0.27 秒 | 0.23 秒 |
| `tests/prototypes/wp2_10/test_w25_wp2_10_prototype.py` | 53 | 53 | 0 | 0 | 0 | 0.48 秒 | 0.47 秒 |
| `tests/prototypes/wp2_12/test_w26_wp2_12_prototype.py` | 51 | 51 | 0 | 0 | 0 | 0.70 秒 | 0.70 秒 |
| `tests/prototypes/wp2_13/test_w27_wp2_13_prototype.py` | 91 | 91 | 0 | 0 | 0 | 0.64 秒 | 0.61 秒 |
| `tests/prototypes/wp2_14/test_w28_wp2_14_prototype.py` | 88 | 88 | 0 | 0 | 0 | 2.67 秒 | 2.73 秒 |
| `tests/prototypes/wp2_15/test_w29_wp2_15_prototype.py` | 51 | 51 | 0 | 0 | 0 | 9.73 秒 | 9.63 秒 |
| `tests/prototypes/wp2_15/test_w31_wp2_15_corrections.py` | 70 | 70 | 0 | 0 | 0 | 8.71 秒 | 8.64 秒 |
| `tests/prototypes/wp2_15/test_w33_wp2_15_corrections.py` | 171 | 171 | 0 | 0 | 0 | 5.47 秒 | 5.39 秒 |
| `tests/prototypes/wp2_15/test_w35_wp2_15_corrections.py` | 178 | 178 | 0 | 0 | 0 | 13.35 秒 | 13.02 秒 |
| `tests/prototypes/wp2_15/test_w37_wp2_15_corrections.py` | 136 | 136 | 0 | 0 | 0 | 14.82 秒 | 14.66 秒 |
| `tests/prototypes/wp2_15/test_w39_wp2_15_corrections.py` | 345 | 345 | 0 | 0 | 0 | 58.39 秒 | 59.03 秒 |
| `tests/prototypes/wp2_15/test_w41_wp2_15_corrections.py` | 207 | 207 | 0 | 0 | 0 | 13.94 秒 | 13.93 秒 |
| `tests/prototypes/phase3a_p0/test_w35_phase3a_p0_expected_values.py` | 401 | 401 | 0 | 0 | 0 | 0.33 秒 | 0.35 秒 |
| 合計 | 1868 | 1868 | 0 | 0 | 0 | — | — |

両方の UID で全て通過。全体の実時間 4 分 37 秒（変異の実行と並行）。pytest の要約の行は通過だけを示し、失敗・skip・deselect は0件（0件でない時に pytest はそれを要約に出す）。合計 **1868 件**＝W39 の後の 1,661 件（P0 の 401 件を含む）＋ W41 の 207 件。同じ実行を二重に数えていない（UID ごとに同じ 1868 件）。既存の試験の主張は弱めていない（W39 の試験の3つの呼び出しの適合は 4 章）。

静的な検査：`ruff check`・`ruff format --check tests/prototypes` 通過、`mypy tests/prototypes/wp2_15 tests/prototypes/phase3a_p0`（16 file）問題なし、`PYTHONPATH=src lint-imports` 10 kept・0 broken。秘密の走査（`tools/secret_scan.py --mode commit`）は2つの commit で exit 0。

### 9.1 変異（開発者が実行。独立の確認ではない）

最終の木（`816dd3a`）の `tests/prototypes` を変異ごとに写し、1か所（MW3 は2か所）を変え、wp2_15 の7つの試験の file（W29・W31・W33・W35・W37・W39・W41）を実行した（scratchpad の `w41_mutate.py`、記録 `W41_mutation.log`）。「振る舞い」は、少なくとも1つの失敗が振る舞いの主張（起きるべき誤りが起きない、値が違う、受け入れた）によること。「文言だけ」は全ての失敗が誤りの文の照合の食い違いであること。

| 変異 | 失敗した試験（1,158 件のうち） | 検出 | うち W41 の試験の関数の数 |
|---|---|---|---|
| M1 stored-verdict check removed | 19 | 振る舞い | 1 |
| M2 exact-type form comparison removed | 1 | 振る舞い | 0 |
| M3 construction score gate removed | 38 | 振る舞い | 0 |
| M4 _present reverted to truthiness | 1 | 振る舞い | 0 |
| M5 final-JSON type walk removed | 8 | 振る舞い | 0 |
| M6 final-JSON absence check removed | 10 | 振る舞い | 0 |
| M7 config_digest format check removed | 16 | 振る舞い | 0 |
| M-INT1a comparison path checks removed | 19 | 振る舞い | 0 |
| M-INT1b interval shape check removed | 3 | 振る舞い | 0 |
| M-INT1c interval domain check removed | 2 | 振る舞い | 0 |
| M-INT1d interval order check removed | 1 | 振る舞い | 0 |
| M-INT1e interval prohibited outside INCOMPLETE_EVIDENCE removed | 1 | 振る舞い | 0 |
| M-INT2a interval float path removed (W37 state) | 41 | 振る舞い | 1 |
| M-INT2b float allowed by leaf name anywhere | 1 | 振る舞い | 0 |
| M-OWN1 caller availability retained | 11 | 振る舞い | 0 |
| M-OWN2 caller policy retained | 9 | 振る舞い | 0 |
| M-OWN3 shallow ownership: policy copied, points left mutable | 1 | 振る舞い | 0 |
| M-OWN4 shallow ownership: nested containers admitted | 4 | 振る舞い | 0 |
| M-OWN5 other mapping types admitted | 2 | 振る舞い | 0 |
| M-SNAP1 verification on a separately acquired snapshot | 3 | 振る舞い | 0 |
| M-SNAP2 returned publication cached and shared | 91 | 振る舞い | 0 |
| M-REQ1 path shape checks removed | 357 | 振る舞い | 11 |
| M-REQ2 required counts bypassed | 21 | 振る舞い | 0 |
| M-REQ3 completed counts bypassed | 161 | 振る舞い | 0 |
| M-REQ4 null tally admitted | 1 | 振る舞い | 0 |
| M-REQ5 render_text formats without the form check | 1 | 振る舞い | 0 |
| MW1 render_verified renders a publication object (W39 state) | 5 | 振る舞い | 3 |
| MW2 render_verified skips the current-content verification | 24 | 振る舞い | 2 |
| MW3 constructor accepts caller-supplied text | 1 | 振る舞い | 1 |
| MW4 publication content replaceable after verification | 2 | 振る舞い | 1 |
| MW5 metadata/body inconsistency (status not read from the body) | 1 | 振る舞い | 1 |
| MW6 integrity record unchecked (missing integrity fields accepted) | 23 | 振る舞い | 5 |
| MW7 integrity.ok nullable | 4 | 振る舞い | 3 |
| MW8 case records unchecked | 98 | 振る舞い | 6 |
| MW9 case count kind relaxed (bool, negative accepted) | 17 | 振る舞い | 2 |
| MW10 missing record fields accepted | 31 | 振る舞い | 7 |
| MW11 required booleans bypassed | 6 | 振る舞い | 2 |
| MW12 nested transitions unchecked | 6 | 振る舞い | 2 |

**38 の変異の全てを、振る舞いで検出した**（文言だけの検出は0。支えない変異は0：全ての変異は変える行に当たった）。

- W37 の M1〜M7 と W39 の 19 の変異は、W41 の後も全て検出される（W41 の訂正で弱まっていない）。M2（厳密な型の形の比較）と M4（`_present`）は、W37・W39 と同じく、それぞれ1つの試験だけが検出する。
- W41 の変異のうち、MW1〜MW5 は W40-01 の種類（公開の object を描く、検証を飛ばして描く、呼び手の文を受け取る構成子、検証の後に内容を置き換えられる、メタデータと本体の食い違い）。MW6〜MW12 は W40-02 の種類（integrity の記録の検査を外す、`integrity.ok` を null 可に、case の記録の検査を外す、数の種類を緩める、欠けた欄を受け入れる、必須の真偽を飛ばす、入れ子の transitions を見ない）。
- MW3・MW5 はそれぞれ W41 の1つの試験だけが検出する。

## 10. 実演の再現性（W41-G）

| 出力 | sha256（`PYTHONHASHSEED` 0・1・7・12345 で同じ） | W39 との差 |
|---|---|---|
| `python -m prototypes.wp2_15.demo --json` | `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b` | 同じ |
| `python -m prototypes.wp2_15.demo`（文） | `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982` | 同じ |

11 の要求と 12 の表示の場面を保った（`demo.requests()` 11、`demo.runs()` 12）。文は `render_verified(run)` から、JSON は `publish_verified(run).as_dict()` から作り、出力は1バイトも変わらない。境界を弱めて hash を合わせたのではない：同じ run の同じ検証済みの文を描いている。

## 11. 残る限界

- 同じプロセスの中の敵対的なコード（`object.__new__`・`object.__setattr__`、インタプリタの変更）と、外で作られたバイト列は防がない。
- 要求は信頼の根のまま：一貫して書き換えた要求は公開される。
- digest は鍵の無い内部の整合だけで、真正性ではない。採点は合成。資源の制約（時間、token、lifecycle の XTU）は強制していない（`budgets.*.enforced` のとおり）。
- `render_text(dict)` は形の検査だけの生の書式化で、形の正しい作り話を書式化する。
- 構造の検査は意味の正しさ・出所・真正性を示さない。必須の道の表は手で保つ（欄を加える時は表の更新が要る。更新しないと正当な結果が拒まれ、安全の側に倒れる）。
- 受け入れの最中の入力の同時の変更は契約の外（W39 のまま。W41-E で docstring に明記）。
- withheld の digest は作り直せない（W37 のまま）。
- M2 と M4 は、W37・W39 と同じく、それぞれ少数の試験だけが検出する（9.1）。

## 12. W42 の独立の審査に求めること（提案）

1. `VerifiedPublication` の作り方と、それを受け取る入口を全て挙げ、普通の口（構成子、`replace`、写し、pickle、派生）で検証を迂回できないことを独立に確かめる。
2. `render_verified`・`publish_verified`・`as_dict`・`body`・`reproducibility_digest`・実演の全てで、描いた文と検証した文が同じ呼び出しの同じものであることを確かめる。
3. 必須の道の表（`INTEGRITY_FIELDS`・`CASE_FIELDS`・`TRANSITION_FIELDS`・`PROPOSAL_FIELDS`・`CASE_GRADING_FIELDS`・`ACCEPTANCE_FIELDS`・`REQUIRED_BOOLS`・`COMPLETED_BOOLS`）が直列化のコードと一致し、正当な報告を全て通し、W40-02 の種類を全て拒むかを確かめる。
4. P1 の準備の文書 13.1 の 7 行と 13.5 を E 34.1・W22 と照らす。
5. W39 の試験の3つの適合（4 章）が元の主張を弱めていないかを確かめる。

## 13. 費用の確認

**$0。** 実 API の呼び出し、有料の操作、ネットワークへの接続、鍵や認証情報の読み書き、特権・sandbox・simulation・E-5・E-6 の実行、holdout への接続、外への配備は無い。実演と試験は合成の XTU と手で書いた fixture だけ。desktop・mobile の UI、遠隔の接続、marketplace、事業の管理の機能は作っていない。push と CI の起動はしていない。

## 最終の状態の記述

- E-5 は、既存の範囲の中でだけ受け入れられたまま。C1〜C5 は既存の部品の水準の受入のまま。C6-A は D99 の別の作業。
- E-6 は未受入。SG-1 は未受入。
- Phase 2 は 9/15 のまま。
- P0 の準備は独立に受け入れられたまま（変えていない）。
- W29 の仮の受入は保留のまま。
- P1 は実装していない。Phase 3A の正式な実装は認められていない。
- 最初に予定する実の提供者は Anthropic Claude API（変わらない）。
- 費用は $0。
- **W41 の完了は、W42 の独立の審査の準備ができたという意味であり、独立の受入ではない。**
