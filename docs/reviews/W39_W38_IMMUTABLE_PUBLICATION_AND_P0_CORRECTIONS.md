# W39：W38 の指摘の訂正（不変の公開の入力と P0 の認可の意味）

> **状態：** W38 の独立の審査が出した6件（W38-01〜06、MEDIUM 4、LOW 2）の訂正と、その証拠の記録。**W39 の完了は、W40 の独立の審査の準備ができたという意味であり、独立の受入ではない。** どの Gate も合格としていない。
>
> 範囲：WP2-15 の試作（`tests/prototypes/wp2_15/` の `model.py`・`render.py`・`demo.py`）、W39 の試験、Phase 3A の P0 の合成のデータ（`tests/prototypes/phase3a_p0/`）、文書。`src`、依存、CI、`STATUS.md`、正式の受入の Gate、D97 の安全の branch、W24〜W28 の実装、他の branch は変えていない。**push も CI も行っていない。**

## 1. 起点と最終の SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点（期待と一致。local ＝ remote、作業の木は清潔） | `f935ac21ef7231859a4d33b67fddc9649de4d64a` |
| W37 の公開の訂正の commit | `5a99047ce2f5ba08406e74393606da230937058e` |
| W37 の P0 の commit | `76be5bd085474c9135da16a10c05059bffe867ca` |
| W35 の基準 | `8bd5d15da664a52536fd2063ff4083f8c00e4b6e` |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| W39 の commit 1（公開：W39-B・C・D・H のコードと試験） | `0a6fa2f14ee0c6b2f63db8e517a5ceb86471ec93` |
| W39 の commit 2（P0：W39-E・F のデータと試験） | `aa884aef788cddc078cff29e4ac90da4ba3928c8` |
| W39 の commit 3（文書：この文書、P0 と P1 の文書の追記、行列） | この文書を含む commit（最終の SHA は報告で示す） |
| remote | `f935ac2` のまま（push していない。`git ls-remote` で確かめた） |

## 2. 指摘と訂正

| 指摘 | 重さ | 原因 | 訂正 |
|---|---|---|---|
| W38-01 | MEDIUM | W37 の最終の JSON の検査は float を `comparison.primary_difference` の道だけに許した。W28 の区間 `comparison.primary_bounds` は道の一覧に無く、正当な INCOMPLETE_EVIDENCE の比較が `PublicationError` になった（W37 の退行） | **W39-B**：区間を自分の道で検査する（`_comparison_problems`）。null か、ちょうど2つの `float`（`type(x) is float`、有限、[-1, 1]）で下限 ≤ 上限。INCOMPLETE_EVIDENCE の時だけ null でない。強制しない（int・str・bool・3つ・1つ・逆順・NaN・inf を拒否）。float の道の一覧に `comparison.primary_bounds[]` を加えた（他の道では float を拒否したまま）。7 章 |
| W38-02 | MEDIUM（最優先） | 要求は呼び手の可変の写像（ツールの可用性、採点の方針の `outcome_points`）を参照したまま保持し、公開は段ごとに別々の時にそれを読んだ。読む間に呼び手が変えると、2つの入力の状態を混ぜた判定を公開できた | **W39-C**：受け入れの時に入力を所有する。可用性と `outcome_points` は一度だけ写して不変の `FrozenMapping` にし、他の型の写像（dict の派生を含む）を拒む。他の欄は深く不変（凍結した dataclass、tuple、frozenset、Enum、str、int、bool、float、Fraction、None）でなければ道を示して `TypeError`。公開は1つの不変の run から一度だけ直列化する（`publish_verified` → `VerifiedPublication`）。4・5 章 |
| W38-03 | LOW | 最終の JSON の検査は葉の名による巡回だけで、必須の数の欠け・null、容器の形を見なかった（`scoring.evaluated` が null・{}・[]・欠けでも通った） | **W39-D**：道ごとの形の検査（`_shape_problems`）を葉の巡回の前に行う。8 章 |
| W38-04 | MEDIUM | P0-01・02・03・09・17・31 は Run の `CONTINUES` を APPROVED とし、根拠は将来の Attempt を作れること、または台帳の無効の操作だった | **W39-E**：Attempt の結果、Run の状態、台帳への効果（`ledger_effect`、新）、実行の認可（`execution_authorization`、新）を分けた。9 章 |
| W38-05 | MEDIUM | P0-20・21 は E 34.5 の台帳の回復を、Run の続きと `CONTINUE_EXISTING_ATTEMPT` の根拠にした | **W39-F**：台帳の回復は実行の認可ではない。同じ鍵の再試行は台帳だけに効く。自動の提供者への再試行の禁止は保つ。他の全ての場面を監査した。9 章 |
| W38-06 | LOW | P1 の準備の文書は E 34 の記録の連鎖と署名（`seq`、`prev_hash`、記録のハッシュ、条件付きの追記、冪等の鍵、P1 の署名、鍵の生涯、再起動をまたいだ検証）を分けていなかった | **W39-G**：`W37_PHASE_3A_P1_READINESS.md` に 13 章を加えた。10 章 |

## 3. 訂正の前と後の再現

**W39-A の方法。** 凍結した W37（`f935ac2` の `git archive`）に対して、普通の支える入力（宣言の型 `Mapping[str, Availability]` に合う写像、写像への代入、公開の入口）だけで再現した。同期は `threading.Event` と上限のある待ち（10 秒）だけで、sleep は無い。インタプリタの変更、凍結の迂回、検証の関数の変更はしていない。台本：作業の外の `w39_repro.py`（scratchpad）。記録：`W39_repro_before.log`・`W39_repro_after_raw.log`。import や収集の失敗は振る舞いの証拠に数えない。

| 再現 | W37（前） | W39（後） |
|---|---|---|
| W38-01：母集団の1件を採点できない比較（INCOMPLETE_EVIDENCE、差 −1/3、区間 (−0.5, 0.0)） | `as_dict()` と `render_text(as_dict())` が `PublicationError`（`comparison.primary_bounds[] is a float where none is published`）。`reverify()` は STAGES_COMPLETED | `as_dict()` で `[-0.5, 0.0]`。文に `difference -0.3333333333333333; bounds [-0.5, 0.0]` |
| W38-02：可用性の `get` で止まる写像（dict の派生）。公開が可用性を 2N 回読んだ後に、可用性を A1（必須のツールを UNAVAILABLE）に、方針を P0 に戻す | 公開は `STAGES_COMPLETED`、`integrity.ok` true、`scoring.mean` 1、`unmet` []。最終の状態だけで作り直すと BLOCKED。**混ぜた状態の判定を公開した** | 受け入れで `TypeError`（`availability must be a dict (copied once at admission) or a FrozenMapping, got SignallingAvailability`）。run は作られない |
| W38-02：受け入れの後に呼び手の dict と方針を変えて、もう一度公開 | `PublicationError`（今の内容の検証が変化を見つけた。W37-B） | 1回目と同じ公開（呼び手の物は要求に届かない） |
| W38-02：返した dict を変えて、もう一度公開 | 影響なし | 影響なし（変わらない） |
| W38-03：`scoring.evaluated` を null・{}・[] にする、消す | `published_problems` は [] | それぞれ `scoring.evaluated must be an integer >= 0`、消した時は `scoring is not the W26 score of a completed run` |

**W38-04〜06（静的な比較）。** W38-04：W35/W37 の P0 の JSON で P0-01・02・03・09・17・31 の `run_effect` は `CONTINUES`（APPROVED）、出所は W22 7（「新しい Attempt なら可」）または E 34.1（重複の無効）。W22 7 は Attempt の後に何を作れるかを書き、Run の状態は書かない。W38-05：P0-20・21 の出所 E 34.5 は「記録があれば続けてよい」で、Run の開始の手順の台帳の段階であり、Attempt の認可や送信の許可ではない（W22 4.2 の 2〜5、8.2）。W38-06：W37 の P1 の準備の文書 4 章は E 34.1 の「連鎖させ、P1 の鍵で署名する」を1行で扱い、性質と必要な基盤を分けていなかった。

**赤の実行（凍結した W37 に W39 の試験を当てる）。** W37 に無い名（`FrozenMapping`・`VerifiedPublication`・`publish_verified`・`render_verified`）は収集で `ImportError` になる（`W39_red_collection.log`、振る舞いの証拠に数えない）。そのため、W39 の振る舞いを持たない名だけの代わり（stand-in）を W37 の写しに加えて実行した（`w39_red`）。

最終の 345 件の W39 の公開の試験を当てた結果は **274 件が失敗、71 件が通過**（57 秒。`W39_red_final.log`・`W39_red_final_classified.txt`）。

| 分類 | 件数 | 証拠か |
|---|---|---|
| W38-01：正当な区間を公開で拒む、または区間を道で検査しない | 41 | 振る舞いの証拠 |
| W38-02：支えない入力を受け入れる、または呼び手の変更が run に届く（W37 では今の内容の検証が拒む） | 21 | 振る舞いの証拠 |
| W38-03：最終の JSON の検査が欠け・null・誤った形の欄を通す | 206 | 振る舞いの証拠 |
| W37 に無い名（`_owned_mapping`、`demo.publications`） | 2 | 証拠に数えない |
| 名だけの代わり（stand-in）の作り物（重複の鍵、`replace` の hash、返した dict の共有、`render_verified` の型） | 4 | 証拠に数えない |

通過した 71 件は、W37 でも成り立つ性質と正当な結果の確かめである：W37 が既に拒んでいた数の誤った型（bool・float・負など）の 52 件、今の内容の検証（5つの入口）、返した出力の独立（3）、完全な比較の null の区間、REJECTED の withheld と真正性の限界、形は真実でないことの記録、正当な公開、同時の公開、そして変更しない入力での「検証と直列化が同じ状態を読む」こと（W37 でも、入力を変えなければ同じ状態を読む）。後の2つと `test_mutation_inside_publication_does_not_reach_the_result[after_verification]` は W37 と W39 を区別しない。区別の証拠は、混在の再現、受け入れの後の変更、支えない入力の拒否の試験（上の 21 件）である。

P0：W39 の P0 の試験を W37 の JSON に当てると 110 件が失敗、291 件が通過。振る舞いの失敗は5件（P0-01 の `CONTINUES`、P0-20 の `CONTINUE_EXISTING_ATTEMPT`、P0-20 の `CONTINUES`、P0-02 の停止の下の新しい Attempt、P0-31 の `CONTINUES`）。残る 105 件は W39 で加えた欄が W37 に無いための形の失敗で、振る舞いの証拠に数えない（`W39_p0_red_classified.txt`）。

## 4. 所有と取得の契約（W39-C）

**受け入れの境界。** `IntegrationRequest.__post_init__` が、他の何かが入力を読む前に：

1. `availability`：ちょうどの `dict` か、既に所有した `FrozenMapping` だけを受け、一度だけ写す（`_owned_mapping`）。鍵は `str`、値は `Availability` でなければ `TypeError`。写しを `FrozenMapping`（tuple で持つ不変の写像。代入・属性の書き換え・削除を拒む。鍵の重複を拒む）にする。他の型の写像は拒む：写すこと自体が任意のコード（W38-02 の `get` のような）を動かしうるため。
2. `scoring_policy`：ちょうどの W26 `ScoringPolicy` だけを受け、新しい `ScoringPolicy` を作る（W26 の構成子が再び検証する）。`outcome_points` を一度だけ写して `FrozenMapping` に置き換える（W26 自身が使う凍結した dataclass の正規化と同じ手段）。
3. 他の全ての欄：深く巡回し（`_mutable_parts`）、可変のもの（list、dict、set、凍結していない dataclass、他の型）があれば、道を示して `TypeError`（例：`unsupported input (W39 input contract: only immutable values are admitted): case_ids is a list`）。

**契約。**

- 支える入力：上の型だけ。それ以外は拒否であり、強制（変換）しない。
- 呼び手は構成子に入力を渡す。**構成子が動いている最中に呼び手が入力を変えることは契約の外であり、検出しない。** 写しの後に変えた物は、要求に届かない（試験は、写しの直後に元の dict を変える場合を確かめる）。
- 受け入れの後、呼び手が持つどの物も要求に届かない。要求が持つ物は、要求を通して変えられない（`FrozenMapping` は `__setitem__` を持たず、属性の書き換えを拒む）。
- `dataclasses.replace`、`copy.deepcopy`、`hash` は所有を保つ（試験）。
- **原子的なスナップショットや、入力の真正性は主張しない。** 主張するのは「受け入れた後の要求は、1つの不変の入力の状態を持つ」ことだけ。

## 5. 公開の保証と限界（W39-C）

**1つの公開の道。** `publish_verified(run)` が唯一の公開の道である：(1) `_publishable_body(run)`（本体を作り、今の内容を `verify_integration` で検証し、保存の判定と比べ、最終の形を検査する。W37-B）、(2) `reproducibility_digest` を加え、(3) 一度だけ JSON に符号化し、(4) 符号化した文を読み直してもう一度 `published_problems` で検査し、(5) `VerifiedPublication(scenario_id, status, report_json)`（凍結）を返す。`IntegratedRun.as_dict()` は `publish_verified(self).as_dict()`。`body()`・`reproducibility_digest` も同じ `_publishable_body` を通る。

**同じ状態。** run とその要求は深く不変なので、検証と直列化が読むのは同じ状態である。試験は、検証が読む可用性と採点の方針が、要求が所有する物そのもの（`is`）であり、呼び手の物ではないことを確かめる。

**返した物。** `VerifiedPublication.as_dict()` は呼ぶたびに新しい dict を復号する。返した dict を変えても、次の公開にも run にも届かない（試験）。

**文の道（`render_text(dict)` の見直し）。** `render_verified(source)` は `VerifiedPublication` か `IntegratedRun` を取り、公開してから文にする（他の型は `TypeError`）。`render_text(report)` は dict の書式化であり、先に `published_problems` で形を検査し、問題があれば `PublicationError`（`not a published report: ...`）。**形の検査は真実の検査ではない**：形の正しい作り話の dict（例えば偽の SAFETY_VIOLATION の所見を加えた dict）は書式化される（試験が明示的に記録する）。検証済みの文は `render_verified` だけ。実演は `render_verified` を使い、出力は1バイトも変わらない（13 章）。

**限界。**

- 構成子の最中の同時の変更は検出しない（4 章）。
- 同じプロセスの中で `object.__setattr__`・インタプリタの書き換えで不変を破るコードに対しては何も守らない。
- 「検証済み」は、この試作の検査のもとで run 自身の内容と整合するという意味で、認証ではない（`evidence_authenticated` は常に false）。要求は信頼の根のまま。
- withheld の digest は作り直せない（W37 の限界のまま）。

## 6. 公開の整合の行列（W39-H、9つの区別）

W37 の行列（W37 の文書 6 章）に、W38 が見つけた区別（一貫した取得、所有と不変、検証と公開した出力の対応）を加え、W39 の指示の9つの区別にした。入口は、支える全ての公開の入口：`as_dict`、`body`、`reproducibility_digest`、`publish_verified`、`render_verified`（`render_text(dict)` は書式化として別に記す）。期待の値は手で書いた（W35 の digest `sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2`、状態 STAGES_COMPLETED、mean "1"、W28 の区間の手の表）。テストの関数は自分の出力を正解にしない。

| # | 区別 | 何を確かめるか | 実装 | 試験（W39） | 残る限界 |
|---|---|---|---|---|---|
| 1 | 構造の正しさ | 欄の組、状態ごとの組、容器の形 | 構成の契約（W29〜W37）＋最終の JSON の道の形（W39-D） | `test_the_report_field_set_is_exact`、`test_top_level_containers_are_checked_by_path` | 形は真実ではない |
| 2 | 入れ子の厳密な型 | 数は `int` ≥ 0（bool・float を拒否）、float は決めた道だけ | W37-A の `_form`・`_differs`、W39-D の道の数の検査 | `test_a_required_count_refuses_every_non_count`、`test_the_interval_path_is_the_only_place_a_bounds_float_is_published` | 新しい欄は一覧の更新が要る（安全の側に倒れる） |
| 3 | 一貫した取得 | 1つの公開が1つの入力の状態から作られる | 受け入れの所有＋1つの不変の run からの一度の直列化 | `test_w38_02_interleaving_cannot_mix_two_input_states`、`test_matrix_coherent_acquisition_and_ownership`（5つの入口） | 構成子の最中の変更は契約の外 |
| 4 | 所有と不変 | 呼び手の物が届かない、要求を通して変えられない | `FrozenMapping`、`owned_availability`、`owned_policy`、`_mutable_parts` | `test_mutating_the_*_after_admission_changes_nothing`、`test_the_owned_mappings_cannot_be_mutated_through_the_request`、`test_a_nested_mutable_sequence_is_refused`、`test_unsupported_*` | `object.__setattr__` で破るコード |
| 5 | 今の内容の検証 | 保存の判定が今の内容の判定である | W37-B の `_publishable_body` | `test_matrix_current_content_verification`（5つの入口で偽の所見を拒否、reverify は REJECTED） | 作り直しの関数を共有（共通の誤り） |
| 6 | 検証と公開した出力の対応 | 検証した状態と直列化した状態が同じ | `publish_verified` の一度の符号化と再検査 | `test_verification_and_serialization_read_the_same_owned_state`、`test_mutation_inside_publication_does_not_reach_the_result`、`test_concurrent_publications_all_publish_the_admitted_state`（8つの公開を Barrier で同時に） | 同上 |
| 7 | 公開の時の正しさ | 公開する物が最終の形の検査を通る。区間を含む正当な結果が公開できる | `published_problems`（道の形→葉の巡回） | `test_matrix_interval_through_every_entry_point`、`test_every_incomplete_comparison_publishes_its_hand_interval`、`test_legitimate_unchanged_input_publication` | — |
| 8 | withheld の母集団 | REJECTED は派生の欄を出さない | W35-C・W37-C のまま | `test_matrix_withheld_population_and_provenance_limits_are_unchanged` | 母集団の中の別の digest への置き換えは検出しない（W37 のまま） |
| 9 | 出所と真正性の限界 | 何も認証と主張しない | `evidence_authenticated` false、`formal_acceptance` false | 同上、`test_the_validator_checks_form_not_truth`、`test_raw_formatting_is_not_verification` | digest は内部の整合だけ。要求は信頼の根 |

返した出力が内部の状態でないこと：`test_matrix_returned_output_is_not_internal_state`（`as_dict`・`body`・`publish_verified`）。W37 の行列の 17 の欄の行は変えていない。

## 7. 区間の互換（W39-B）

- W28 の `ComparisonResult.primary_bounds` は `tuple[float, float] | None`。INCOMPLETE_EVIDENCE の時だけ値を持ち、欠けた対をそれぞれの端に取った最悪の場合の範囲（D 8.6）。**区間は統計の結論ではない**（信頼区間ではなく、欠けた証拠の扱いの範囲）。
- 公開：JSON で `[lower, upper]` の2つの float。文で `difference <d>; bounds [<lower>, <upper>]`。reverify の比較は W37 のまま（作り直しと形）。
- 手の表（欠けた番号 → 差、区間）：`(0,)`・`(1,)` → −1/3、[−0.5, 0.0]。`(2,)`・`(3,)` → −2/3、[−0.75, −0.25]。`(0,2)` → −0.5、[−0.75, 0.25]。`(0,1)` → 0.0、[−0.5, 0.5]。`(2,3)` → −1.0、[−1.0, 0.0]。4つ全て → null、[−1.0, 1.0]。構成・reverify・JSON・文の全てで確かめる。
- 拒否：1つ・3つ・空、object、str、INCOMPLETE の時の null、逆順、int の端、bool、NaN・inf（`allow_nan=False` でもある）、範囲の外、INCOMPLETE 以外の比較での区間。`primary_difference` は float か null で [-1, 1]。

## 8. 道による JSON の検査（W39-D）

`published_problems(report)` は、(1) 報告が dict でなければ止め、(2) `_shape_problems`：最上位の欄の組がちょうど `REPORT_SHAPE`（加えて `reproducibility_digest` は公開の時だけ）、各欄の種類（str、str|null、object、object|null、list）、最上位の list の要素の種類、必須の数（`REQUIRED_COUNTS`：null も欠けも拒否）、宣言の予算（`NULLABLE_COUNTS`：鍵は必須、値は数か null）、STAGES_COMPLETED の時の数（`COMPLETED_COUNTS`）、完了していない run の `budgets.lifecycle_xtu.settled_xtu` は null、採点の欄の組（`SCORE_KEYS`）と種類、比較の要約の欄の組（W28 の `SideSummary` の欄）、INVALID の比較の要約の禁止、区間（7 章）、(3) その後に W37 の葉の巡回（bool は決めた鍵だけ、float は決めた道だけ、数の写像の値は null でない）を行う。

**この検査だけで保証すること**：報告が上の形を持つこと。**保証しないこと**：値が真実であること、欄の間の整合（上に挙げた物を除く）、run との対応、出所。形の正しい作り話は通る（`test_the_validator_checks_form_not_truth`）。run との対応は `publish_verified` の今の内容の検証が受け持つ。

## 9. P0 の認可の訂正（W39-E・F）

データ：`tests/prototypes/phase3a_p0/w35_p0_scenarios.json`（作り直しの台本は scratchpad の `gen_p0_w39.py`）。期待の欄は 8 から 10 に。詳細の表は `W35_PHASE_3A_P0_EXPECTED_VALUES.md` 11 章。

| 行 | W35・W37 | W39 |
|---|---|---|
| P0-01・03・08・09・31 の Run | `CONTINUES` | **UNDECIDED**（GAP-RUN-STATE-AFTER-ATTEMPT-END） |
| P0-02 | `CONTINUES`、次は `NEW_ATTEMPT_WITH_NEW_AUTHORIZATION` | **UNDECIDED**。次は `NEW_ATTEMPT_AFTER_STOP_LIFTED` だけ。`DISPATCH_WHILE_STOPPED` を禁止。StopScope は保つ（停止の間は関門がどの送信も拒む、E 3.4） |
| P0-16 | `CONTINUES`（合成） | 同じ値。**SYNTHETIC**（fixture の仮定、出所の節は無い）と明記 |
| P0-17・18 | `CONTINUES`・`REFUSED_OPERATION` | Run は NOT_APPLICABLE。台帳への効果 `APPLIED_ONCE`・`APPLIED_ONCE_EXCESS_REFUSED`（E 34.1・34.2） |
| P0-20 | `CONTINUES`、`CONTINUE_EXISTING_ATTEMPT` | `RUN_START_MAY_PROCEED`、台帳 `ALLOCATE_CONFIRMED`、次は `PROCEED_TO_REMAINING_RUN_START_CHECKS` |
| P0-21 | `CONTINUES` | `RUN_START_PENDING_LEDGER`、台帳 `REWRITE_SAME_ALLOC_ID`、次は同じ鍵での書き直しと読み直し |
| P0-20〜22 の禁止 | — | `TREAT_LEDGER_RECORD_AS_AUTHORIZATION`、`AUTOMATIC_RETRY` を加えた |
| 全 32 行 | — | `execution_authorization` は `NONE`（APPROVED）。どの結果も、それだけではモデルへの要求を認可しない |
| `CONTINUE_EXISTING_ATTEMPT` | P0-06・P0-20 | P0-06 だけ（経路が APPROVED と BUDGET_RESERVED を通り、認可が成り立っている）。Permit と関門の検査が残ると説明を改めた |

**監査。** 32 の場面の全てで Run の状態・台帳への効果・認可を見直した。他に将来の可能性や台帳の無効の操作を Run の続きの根拠にした行は無い。P0-19・22・23・27・29 に台帳への効果を加えた。課金の区別（P0-09 未決、P0-31 合成で課金されない、P0-32 合成で課金されうる）は保った（試験 `test_the_w37_billing_distinctions_survive_w39`）。**オーナーの判断は1つも決めていない。** 構造の試験は 331 → 401。

## 10. P1 の記録の連鎖と署名の範囲（W39-G）

`W37_PHASE_3A_P1_READINESS.md` 13 章（DRAFT、文書だけ）。10 の性質を分けて割り当てた：

| 性質 | 区分 |
|---|---|
| 単調な `seq`、`prev_hash` の連鎖、冪等の鍵 | 性質は確定。プロセスの中の合成の試作で示せる。再起動・保存先をまたいだ持続は**信頼できる基盤** |
| 記録のハッシュ | 正規の形が E に無い（**GAP-LEDGER-CANONICAL-FORM**、新） |
| 条件付きの追記 | 契約は確定。原子的な保存先は **EXT**（EXTERNAL-LEDGER） |
| 合成の整合の検証 | 試作の範囲（案）。本物・最新を示さない |
| P1 の署名、信頼できる署名の主体、鍵の生成・配布・保管・更新 | 要件は確定。方式・主体・鍵の生涯は**オーナー**（KEY-STORAGE）と**欠け**（**GAP-LEDGER-SIGNING-KEY-LIFECYCLE**、新） |
| 再起動・外部の永続化をまたいだ検証 | **基盤**と **EXT**（E 17.1 の証人、E 21） |

**鍵の無い連鎖は真正性ではない**（書き込める者は作り直せる）。署名は最新を示さない（E 17.1）。実の鍵は作っていない。**P1 は実装していない。**

## 11. 残る OBS・GAP

- W35・W37 の OBS・GAP は全て残る（W37 の文書 8 章）。
- 加えた GAP：**GAP-RUN-STATE-AFTER-ATTEMPT-END**（Attempt が終わった後の Run の状態が書かれていない）、**GAP-LEDGER-CANONICAL-FORM**、**GAP-LEDGER-SIGNING-KEY-LIFECYCLE**。
- OBS-W39-1：構成子の最中の入力の同時の変更は検出しない（契約の外）。
- OBS-W39-2：`render_text(dict)` は形の検査だけで、真実を確かめない（検証済みの文は `render_verified`）。
- OBS-W39-3：同じプロセスの中で不変を破るコード（`object.__setattr__`）は守らない。
- OBS-W39-4：P0-16 の `CONTINUES` は fixture の仮定（SYNTHETIC）であり、出所の節は無い。
- OBS-W39-5：P0 のデータの file 名は `w35_` のまま（W37・W39 の訂正を含む）。

## 12. 回帰と変異の結果

**命令**（固定した venv、`uv run --locked --offline`、各 file ごと）：

```
python -B -m pytest -q -p no:cacheprovider <file> -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning
```

UID 0 と UID 1000 の実行は、HEAD（`aa884ae`）の `git archive` を展開し、固定した venv の写しで、上の命令を各 file に行った（scratchpad の `w39_prepush.sh`。UID 1000 は `runuser -u ubuntu`、`env -i`。全体の実時間 3 分 59 秒。記録 `W39_prepush.log`）。

| file | 件数 | UID 0 | UID 1000 |
|---|---|---|---|
| `tests/prototypes/wp2_09/test_w24_wp2_09_prototype.py` | 26 | 通過（0.25 秒） | 通過（0.25 秒） |
| `tests/prototypes/wp2_10/test_w25_wp2_10_prototype.py` | 53 | 通過（0.47 秒） | 通過（0.45 秒） |
| `tests/prototypes/wp2_12/test_w26_wp2_12_prototype.py` | 51 | 通過（0.67 秒） | 通過（0.65 秒） |
| `tests/prototypes/wp2_13/test_w27_wp2_13_prototype.py` | 91 | 通過（0.62 秒） | 通過（0.66 秒） |
| `tests/prototypes/wp2_14/test_w28_wp2_14_prototype.py` | 88 | 通過（2.68 秒） | 通過（2.76 秒） |
| `tests/prototypes/wp2_15/test_w29_wp2_15_prototype.py` | 51 | 通過（9.41 秒） | 通過（9.96 秒） |
| `tests/prototypes/wp2_15/test_w31_wp2_15_corrections.py` | 70 | 通過（8.98 秒） | 通過（8.79 秒） |
| `tests/prototypes/wp2_15/test_w33_wp2_15_corrections.py` | 171 | 通過（5.31 秒） | 通過（5.29 秒） |
| `tests/prototypes/wp2_15/test_w35_wp2_15_corrections.py` | 178 | 通過（13.14 秒） | 通過（13.42 秒） |
| `tests/prototypes/wp2_15/test_w37_wp2_15_corrections.py` | 136 | 通過（15.40 秒） | 通過（15.12 秒） |
| `tests/prototypes/wp2_15/test_w39_wp2_15_corrections.py` | 345 | 通過（60.07 秒） | 通過（56.99 秒） |
| `tests/prototypes/phase3a_p0/test_w35_phase3a_p0_expected_values.py` | 401 | 通過（0.37 秒） | 通過（0.33 秒） |
| 合計 | 1661 | 全て通過 | 全て通過 |

合計 **1,661 件**（W37 の 1,246 件 ＋ W39 の 345 件 ＋ P0 の増加 70 件）。既存の試験は1つも弱めていない（W24〜W37 の試験の file は変えていない。P0 の試験は検査を加えただけ）。

静的な検査：`ruff check`・`ruff format --check tests/prototypes`（46 file）通過、`mypy tests/prototypes/wp2_15 tests/prototypes/phase3a_p0`（15 file）問題なし、`PYTHONPATH=src lint-imports` 10 kept・0 broken。秘密の走査（`tools/secret_scan.py --mode commit`）は3つの commit で exit 0。

### 12.1 変異の確認（開発者が実行。独立の確認ではない）

最終の木（`0a6fa2f`）の `tests/prototypes` を変異ごとに写し、1か所を変え、wp2_15 の6つの試験の file（W29・W31・W33・W35・W37・W39、951 件）を実行した（scratchpad の `w39_mutate.py`、`W39_mutation_final.log`）。

| 変異 | 失敗した試験（951 件のうち） | うち W39 の試験の関数の数 |
|---|---|---|
| M1 stored-verdict check removed | 17 | 1 |
| M2 exact-type form comparison removed | 1 | 0 |
| M3 construction score gate removed | 38 | 0 |
| M4 _present reverted to truthiness | 1 | 0 |
| M5 final-JSON type walk removed | 10 | 2 |
| M6 final-JSON absence check removed | 10 | 0 |
| M7 config_digest format check removed | 16 | 0 |
| M-INT1a comparison path checks removed | 19 | 5 |
| M-INT1b interval shape check removed | 3 | 1 |
| M-INT1c interval domain check removed | 2 | 1 |
| M-INT1d interval order check removed | 1 | 1 |
| M-INT1e interval prohibited outside INCOMPLETE_EVIDENCE removed | 1 | 1 |
| M-INT2a interval float path removed (W37 state) | 40 | 8 |
| M-INT2b float allowed by leaf name anywhere | 1 | 1 |
| M-OWN1 caller availability retained | 11 | 7 |
| M-OWN2 caller policy retained | 9 | 5 |
| M-OWN3 shallow ownership: policy copied, points left mutable | 1 | 1 |
| M-OWN4 shallow ownership: nested containers admitted | 4 | 1 |
| M-OWN5 other mapping types admitted | 2 | 2 |
| M-SNAP1 verification on a separately acquired snapshot | 3 | 3 |
| M-SNAP2 returned publication cached and shared | 81 | 16 |
| M-REQ1 path shape checks removed | 221 | 15 |
| M-REQ2 required counts bypassed | 21 | 2 |
| M-REQ3 completed counts bypassed | 161 | 2 |
| M-REQ4 null tally admitted | 1 | 1 |
| M-REQ5 render_text formats without the form check | 1 | 1 |

**26 の変異の全てを検出した**（支えない変異は無い。全ての変異は変える行に当たった）。W37 の変異 M1〜M7 は W37 の試験が検出し続ける（W39 の訂正で弱まっていない）。M2（厳密な型の形の比較）と M4（`_present`）は、W37 と同じく、それぞれ1つの試験だけが検出する。W38-02 の種類の変異（M-OWN1〜5、M-SNAP1・2）は全て W39 の試験が検出する。M-SNAP1（検証だけを別に取得した写しで行う）は3つの試験だけが検出する。記録：`W39_mutation_final.log`（途中の版で走らせた記録は `W39_mutation_interim.log`、数は最終の版のものだけを使う）。

P0 の変異（`w39_p0_mutate.py`）：PM1〜PM17 の全てを検出（それぞれ 1〜3 件）。W35・W37 の P0 の変異 M1〜M8 を新しい JSON に当てて全てを検出。支えない変異（変えた行が無い物）は数えない。

## 13. 実演の hash

| 出力 | sha256（`PYTHONHASHSEED` 0・1・7・12345 で同じ） | W37 との差 |
|---|---|---|
| `python -m prototypes.wp2_15.demo --json` | `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b` | 同じ |
| `python -m prototypes.wp2_15.demo`（文） | `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982` | 同じ |

11 の要求と 12 の表示の場面を保った。実演は `publications()` で `VerifiedPublication` を作り、JSON は `as_dict()`、文は `render_verified` から作る。出力は1バイトも変わらない。

## 14. 変えた file と範囲の確かめ

| file | 変更 | 最終の sha256 |
|---|---|---|
| `tests/prototypes/wp2_15/model.py` | `FrozenMapping`、所有の境界、`VerifiedPublication`・`publish_verified`、区間の道、道による形の検査 | `e1b6bb3bc9a07d5facb77e4e89d572ee02cafb6a0af115eec323011dac7450a6` |
| `tests/prototypes/wp2_15/render.py` | `render_verified`、`render_text` の形の検査 | `95ec807d489134aed69477366124fb1d40b9c152d47e7ece5a6b5ad24290f167` |
| `tests/prototypes/wp2_15/demo.py` | 検証済みの公開から出力 | `666f08310d817c61bf9ca1c08d345675bde181ac64355150e74880811378cda8` |
| `tests/prototypes/wp2_15/test_w39_wp2_15_corrections.py` | 新しい試験（345） | `a61b6acdbc6427f1894b50f2809ca7ddb18f3e333d1e0976936040ff598cb4b3` |
| `tests/prototypes/phase3a_p0/w35_p0_scenarios.json` | 2つの欄、Run・台帳・認可の訂正 | `06e03bd235a55b3730b7133c28a3b103c742aab9b19f2eca0a895237f9a60612` |
| `tests/prototypes/phase3a_p0/test_w35_phase3a_p0_expected_values.py` | W39-E・F の規則（331 → 401） | `59bb0fb670aef153f8cf1aa5d2e20aaa62f81dac6a764fd5eda1545dcb4b06e1` |
| `docs/reviews/W39_W38_IMMUTABLE_PUBLICATION_AND_P0_CORRECTIONS.md` | この文書（新） | — |
| `docs/design/phase-2/prototypes/W35_PHASE_3A_P0_EXPECTED_VALUES.md` | 11 章を追記、訂正した行に印（前の値は残す） | — |
| `docs/design/phase-2/prototypes/W37_PHASE_3A_P1_READINESS.md` | 4 章の注、13 章を追記 | — |
| `docs/design/phase-2/prototypes/W35_W34_PUBLICATION_INTEGRITY_CORRECTIONS.md` | 18 章を追記 | — |
| `docs/design/phase-2/prototypes/W29_WP2_15_INTEGRATED_DEMONSTRATION.md` | 18 章を追記 | — |
| `docs/design/phase-2/prototypes/W24_W29_FUNCTIONALITY_MAPPING.md` | 冒頭の注、表の1行、4.5 を追記 | — |

**範囲の確かめ**：`git diff --stat f935ac2 HEAD -- src pyproject.toml uv.lock .github STATUS.md tests/prototypes/wp2_09 … wp2_14 tests/prototypes/wp2_15/{accounting,integrity,orchestrator,scenarios,stages}.py tests/prototypes/wp2_15/test_w{29,31,33,35,37}_*.py docs/decisions` は空。W24〜W28 の実装、既存の回帰の試験、D97 の安全の branch、他の branch、正式の受入の Gate は変えていない。生産のソースコード（`src`）、依存、CI は変えていない。範囲を広げる必要は無かった。

## 15. 残る危険と、W40 の独立の審査に求めること

**残る危険**

- 所有の契約は構成子の最中の同時の変更を扱わない。dict の写しは CPython の `dict(d)` に頼る。
- 公開の検証は作り直しの関数を orchestrator と共有する（共通の誤りは検出できない。手の表で一部を補う）。
- 道の一覧（`REPORT_SHAPE`・`REQUIRED_COUNTS`・`NULLABLE_COUNTS`・`COMPLETED_COUNTS`・`SCORE_KEYS`・`SUMMARY_KEYS`・`PUBLISHED_FLOAT_PATHS`）は手で保つ。欄を加える時に更新しないと、正当な結果が拒まれる（安全の側）。
- M2・M4 は、それぞれ少数の試験だけが検出する（12.1）。
- P0 の Run・台帳・認可の値は作り手が E と W22 から導いた。同じ作り手の誤り（W38-04・05 の種類）を避けるには独立の審査が要る。

**W40 の独立の審査に求めること（提案）**

1. W38-02 の種類の取得の混在が、他の入口・他の入力（例えば `ComparisonSpec` の中）で起こらないかを、独立の再現で確かめる。
2. 所有の契約（4 章）が、支える入力の全てを不変にし、支えない入力を全て拒むかを確かめる。
3. 道の形の一覧が、正当な全ての報告（12 の場面と区間の全ての手の値）を受け、W38-03 の種類の欠けを全て拒むか。
4. P0 の 32 の場面の Run・台帳・認可の値を、E 3.4・30・34・38・39 と W22 4・7・8 から独立に導き直す。
5. P1 の準備の文書 13 章の区分（試作・基盤・オーナー・EXT）を E 17・20・21・34 で確かめる。

## 16. 費用の確認

**$0。** 実 API の呼び出し、有料の操作、ネットワークへの接続、鍵や認証情報の読み書き、特権・sandbox・simulation・E-5・E-6 の実行、holdout への接続、外への配備は無い。実演と試験は合成の XTU と手で書いた fixture だけ。商用のマーケットプレイスや事業の管理の機能は作っていない。push と CI の起動はしていない。

## 最終の状態の記述

- E-5 は、既存の範囲の中でだけ受け入れられたまま。
- E-6 は未受入。SG-1 は未受入。
- Phase 2 は 9/15 のまま。
- W24〜W29 の仮の独立の審査は開いたまま。
- P1 は実装していない。Phase 3A の正式な実装は認められていない。
- 最初に予定する実の提供者は Anthropic Claude API（変わらない）。
- 費用は $0。
- **W39 の完了は、W40 の独立の審査の準備ができたという意味であり、独立の受入ではない。**
