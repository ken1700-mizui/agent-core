# W43：W42 の指摘の訂正（不変オブジェクトのライフサイクル）

> **状態：** W42 の独立の審査が出した4件（W42-01 MEDIUM、W42-02 MEDIUM、W42-03 LOW、W42-04 LOW）の訂正と、その証拠の記録。**W43 の完了は、W44 の独立の審査の準備ができたという意味であり、独立の受入ではない。** どの Gate も合格としていない。
>
> 範囲：WP2-15 の試作（`tests/prototypes/wp2_15/` の `model.py`・`demo.py`）、新しい試験 `test_w43_wp2_15_corrections.py`、この文書。既存の試験は1つも変えていない。P0 の準備の資料と P1 の準備の文書（ともに独立に受け入れられた）は1バイトも変えていない。`src`、W24〜W28、C1〜C5、D101/D102 などの安全の branch、依存、CI、`STATUS.md`、正式の受入の Gate は変えていない。**push も CI も行っていない。**

## 1. 起点と最終の SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点（期待と一致。local ＝ remote、作業の木は清潔） | `511efc65866953f70c56472774521a4e77a80f30` |
| W41 の実装 | `816dd3aabf5b3cccfa332e65fec2352a7d2ceecc`（起点の祖先） |
| W39 の基準 | `20c7028f0ba544f979bd44c4ac8f9c443a05e964`（起点の祖先） |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| W43 の commit 1（実装と試験） | `775eb52ee85cd4d87e3ae54f8963a9a8e21643ed` |
| W43 の commit 2（文書：この文書） | この文書を含む commit（最終の SHA は報告で示す） |
| remote | `511efc6` のまま（push していない） |

commit 1 の後のファイルの sha256：`model.py` `f1762aa728f09414fdc65c3a752cd5fe8c3924027c22355bbe7d9333f421ee42`、`demo.py` `ad32b400af485400ec28795c1923c868d3b829d88a186e31b00f2b04acba6129`、`test_w43_wp2_15_corrections.py` `f99cbb921cd851822f0d92be24a0131029570b496717d0ab5cd4e1b80103f85f`。

## 2. 元の再現と訂正後の再現（W43-A）

### 2.1 W42 の指摘

| 指摘 | 重さ | 場所（W41） | 内容 |
|---|---|---|---|
| W42-01 | MEDIUM | `model.py:280`（`FrozenMapping.__init__`）、`integrity.py:460`（`verify_integration`） | 受け入れた後の `FrozenMapping` は、普通の `__init__` の再呼び出しで中身を変えられた。検証が利用可能性を読んだ後、得点を読む前に状態を切り替えると、混ざった状態が検証を通った |
| W42-02 | MEDIUM | `model.py:1072`（`VerifiedPublication.__init__`）、`model.py:1105`（`__hash__`） | 作った公開に `pub.__init__(別の run)` を呼ぶと、本文・`scenario_id`・`status`・hash が変わった。copy は同じ object なので別名も変わり、辞書の鍵として引けなくなった |
| W42-03 | LOW | WP2-15 `model.py` の `REQUIRED_BOOLS`、WP2-13 `model.py:217`・`227` | 登録の記録があるときの `configuration.registration.formal_use_allowed` の欠け・null・{}・[] を、最終の JSON の検査が通した |
| W42-04 | LOW | `demo.py:243`（`demo.build(published=…)`） | 外から渡した REJECTED の公開を、成功の scenario の名前・説明・主張で包めた（標準の CLI には出ない） |

再現は公開の API だけで行った（構成子、`__init__`、`copy`、辞書、公開の検査、`demo.build`）。非公開の属性への書き込み、`object.__setattr__`、検証の関数の差し替えは使っていない。W42-01 の切り替えは `threading.Event` と `sys.setprofile`（呼び出しの境界を観察するだけで、走る内容は変えない）で置いた。スクリプト：`$S/w43_repro.py`（`$S` は開発者の手元の作業の場所で、repository の外。記録のファイルも同じ場所の `logs/` にある）。記録：`W43_repro_before.log`（凍結した W41、`511efc6` の `git archive`）、`W43_repro_after.log`（W43 の木）。

### 2.2 W42-01（FrozenMapping の再初期化）

| 段階 | 凍結した W41 | W43 |
|---|---|---|
| 受け入れた run の公開 | `('STAGES_COMPLETED', True, '1')` | 同じ |
| 状態 A だけ（道具は利用可能、得点は不整合：SUCCESS を 1/2） | `PublicationError`（the score is not the report's under the stated policy） | 状態 A に入れない：`availability.__init__` / `outcome_points.__init__` は `TypeError`（this FrozenMapping is initialized once …） |
| 状態 B だけ（編集の道具が利用不可、得点は戻す） | `PublicationError`（the status STAGES_COMPLETED is not the one the request gives (BLOCKED)） | 同上（入れない） |
| A で公開を始め、検証が W26 の `score` を呼んだ瞬間に別の thread が B へ切り替える | **`('STAGES_COMPLETED', True, '1')` を公開**（利用可能性の読み 32 回の後に得点の読みが始まった） | 切り替えの準備の段階で `TypeError`。中身は元のまま（`unchanged: True`） |

### 2.3 隣接する同じ種類の欠陥（W24〜W28 の object）

W42-01 の型は `FrozenMapping` に限らない。run が持つ W26 の `ScoreResult` は W26 の凍結した dataclass で、生成された `__init__` を外から再び呼べる。

| 段階 | 凍結した W41 | W43 |
|---|---|---|
| 得点を `'0'` に書き換えた状態だけ | `PublicationError` | 同じ |
| 書き換えた状態で公開を始め、`verify_integration` に入った瞬間に元へ戻す | **`('STAGES_COMPLETED', True, '0')` を公開**（W41 は検証の前に本文を作り、検証は戻した状態を読んだ） | `PublicationError`（公開は最初に取った1つの snapshot を検証し、同じ snapshot を直列化する） |
| request の W26 方針の `__init__(状態 A の点)` | 受け入れ、SUCCESS が 1/2 になった | `TypeError`（`OwnedScoringPolicy` は一度だけ初期化される） |

### 2.4 W42-02（VerifiedPublication の再初期化）

| 観察 | 凍結した W41 | W43 |
|---|---|---|
| `copy.copy(pub) is pub`、`copy.deepcopy(pub) is pub` | True、True | True、True（保つ） |
| `pub.__init__(substituted_record_rejected の run)` | 受け入れた。`('complete_successful_run', 'STAGES_COMPLETED', h1)` → `('substituted_record_rejected', 'REJECTED', h2)`、本文も変わった | `TypeError`。scenario・status・hash・本文は不変 |
| 先に取った別名 | 変わった | 不変 |
| `{pub: …}[pub]` | 引けない（NOT FOUND） | 引ける |
| `pub.__init__(object())`（失敗する再初期化） | `TypeError`（型の検査）。ただし直前の再初期化の結果が残っていた | `TypeError`。中身は元のまま |

### 2.5 W42-03（登録の真偽値）

| `configuration.registration.formal_use_allowed` | 凍結した W41 の `published_problems` | W43 |
|---|---|---|
| 欠け | `[]` | `… is missing` |
| null、{}、[] | `[]` | `… must be a boolean` |
| 0、1.0、'false' | 拒否（既存の葉の巡回） | 拒否（同じ文が2つ並ぶ。下の 10 節） |

### 2.6 W42-04（実演の対応）

凍結した W41：`demo.build(published=[("complete_successful_run", その説明, REJECTED の公開)])` は、外側に成功の scenario の名前・説明・主張（`case_reverified` の提案 1 など）、内側に `scenario_id: substituted_record_rejected`、`status: REJECTED`、`integrity.ok: false` を持つ報告を作った。W43：`build()` は引数を取らない（`TypeError: build() got an unexpected keyword argument 'published'`）。`_scenario` は別の scenario の報告を `ValueError` で拒む。

### 2.7 赤の段階（凍結した W41 で W43 の試験を実行）

`test_w43_wp2_15_corrections.py` を凍結した W41 の木に置いて実行：集めた 96 件のうち **67 件が失敗、29 件が通過**（`W43_red.log`、`W43_red.xml`、分類は `W43_red_classified.txt`）。名前の欠けによる失敗は証拠に数えない。

| 分類 | 件数 | 内容 |
|---|---|---|
| 振る舞い：W42 の指摘 | 24 | W42-01 が 6（再初期化の受け入れ、二状態の切り替え、copy、同じ中身での再初期化、辞書の鍵、並行の再初期化）、W42-02 が 4、W42-03 が 12（欠け・null・{}・[] × 2 scenario の 8、記録そのものの形 4）、W42-04 が 2 |
| 振る舞い：隣接する同じ種類 | 34 | `ScoreResult` の切り替え 1、model の dataclass 15 種の再初期化 15 とその copy 15、request 1、run 1、W26 の初期化子による方針の書き換え 1 |
| 数えない：名前の欠け | 2 | `OwnedScoringPolicy` が W41 にない（方針の書き換え自体は `W43_repro_before.log` で振る舞いとして示した） |
| 数えない：設計の違い | 2 | `__new__` で作った object（W41 は中身を `__init__` で書いたので空だった） |
| 数えない：診断だけ | 3 | W41 も拒んだが文が違う 2、重複の鍵で W41 は書く前に `ValueError` 1 |
| 数えない：構造 | 2 | 一覧の試験、`build` の引数の試験 |

通った 29 件は、W41 がすでに持っていた振る舞い（正当な公開、登録の記録がないこと、真偽値の登録、標準の実演の対応、並行の構築、W41 の描画の境界、単独の W42-01 の状態、`replace`、真偽値を registration に置いた場合）を確かめる。

## 3. 不変オブジェクトのライフサイクルの保証（W43-B）

### 3.1 設計：一度だけの初期化の約束

中身は作る時に一度だけ書く。もう一度の `__init__` に中身を書き換える道はない。

- **`FrozenMapping`**（`model.py:352`）と **`VerifiedPublication`**（`model.py:1215`）は中身を `__new__` で、まだ誰も持っていない新しい object に書く。`__init__` は中身を書かない（`_first_init`、`model.py:154`）：作った直後の1回だけ受け入れ、それ以降の呼び出しは `TypeError` で拒む。`VerifiedPublication.__new__` は W41 の型の検査（`type(run) is IntegratedRun`）と W41 の公開の道（`_verified_json`）をそのまま走らせる。
- **model の凍結した dataclass 15 種**（`StructuredTask`、`Attempt`、`ExecutionCase`、`ExecutionFixture`、`GradingCase`、`GradingFixture`、`ComparisonSpec`、`IntegrationRequest`、`Finding`、`IntegrityReason`、`IntegrityResult`、`CaseRun`、`ComparisonStage`、`WithheldArtifact`、`IntegratedRun`）は、生成された `__init__` を `_initialized_once`（`model.py:131`）で包む。field が1つでも設定済みの object では、何も書く前に `TypeError` で拒む。判定は中身そのもの（設定済みの slot）によるので、flag ではない。`copy.copy`・`copy.deepcopy`・pickle の複製も中身を持つので同じく拒まれる。
- **`OwnedScoringPolicy`**（`model.py:457`）：request が持つ W26 の方針。W26 の構成子で一度だけ検証し、結果を `__new__` で1つの slot に書く。field は読むだけの property なので、自分の `__init__`（`TypeError`）も、W26 の `ScoringPolicy.__init__` や `__post_init__` を直接呼ぶ場合（最初の書き込みで `AttributeError`）も、何も変えない。それ以外（field、`as_dict`、digest、所有された方針どうしの等しさ）は W26 の方針と同じ。
- **公開の snapshot**（`_snapshot`、`model.py:1325`。`_publishable_body` の最初、`model.py:1385`）：公開は run の私的な snapshot を1つ取り、検証と直列化はその同じ snapshot を読む。変えられないもの（不変の葉、部分がすべて共有される `FrozenMapping`・tuple・frozenset・一度だけ初期化される object）は共有し、それ以外（list と dict、作り直した部分を含む容器、W24〜W28 の dataclass、`agent_core.types` の凍結した本番のモデル）は作り直す。それ以外の型は拒む。

既存の試験の制約：W29 の試験は wp2_15 のモジュールの集合と import してよい標準ライブラリ（`copy`・`threading`・`functools` を含まない）を固定している。新しいモジュールや `copy.deepcopy` を使う最初の案はこの試験を壊したので、仕組みは `model.py` の中に置き、snapshot は `dataclasses` だけで作った。W39 の3つの試験は、検証が読む入力が request 自身の object である（`is`）ことを確かめる。最初の snapshot はすべてを作り直してこれを壊したので、変えられないものは共有する形にした。どちらの場合も、試験ではなく実装を直した。

### 3.2 求められた保証と、その仕組みと試験

| 保証 | 仕組み | 主な試験（`test_w43_wp2_15_corrections.py`） |
|---|---|---|
| 作った後の `FrozenMapping` の中身は、普通の API では変わらない | 中身は `__new__` だけで書く。`__init__` の再呼び出しは拒む | `test_w42_01_an_admitted_mapping_refuses_a_repeated_init`、`test_frozen_mapping_refuses_init_with_its_own_content_too` |
| 作った後の `VerifiedPublication` の中身は変わらない | 同上 | `test_w42_02_a_publication_refuses_a_repeated_init` |
| もう一度の初期化は、所有する中身を置き換えない | `_first_init`、`_initialized_once`、`OwnedScoringPolicy` | `test_a_model_dataclass_refuses_a_repeated_init`（15 種）、`test_a_request_cannot_be_reinitialized_with_another_scenario`、`test_a_run_cannot_be_reinitialized_with_another_scenario`、`test_the_owned_policy_cannot_be_rewritten_through_the_w26_initializer` |
| 既存の別名と copy の参照は安定 | 公開の copy は同じ object。`FrozenMapping` などの copy も中身を持ち、再初期化を拒む | `test_frozen_mapping_copies_keep_their_content_and_refuse_init`、`test_a_copied_model_dataclass_refuses_a_repeated_init`、`test_the_owned_policy_copies_and_replacements` |
| 等しさと hash は、定義されている所で安定 | 中身が変わらない | `test_w42_01_…`（hash）、`test_w42_02_…`（hash）、`test_a_request_cannot_be_reinitialized_with_another_scenario`（hash） |
| 辞書の鍵としての所属は有効のまま | 同上 | `test_frozen_mapping_keeps_its_dictionary_key_membership`、`test_w42_02_a_publication_refuses_a_repeated_init` |
| 拒まれた初期化は元の中身を変えない | 拒否は何かを書く前に起きる | `test_failed_publication_reinit_leaves_it_unchanged`（4 種）、`test_frozen_mapping_failed_reinit_leaves_it_unchanged` |
| 検証と直列化は同じ所有された入力の状態を読む | 公開の snapshot | `test_w42_01_adjacent_w26_objects_cannot_switch_between_serialization_and_verification`、W39 の `test_verification_and_serialization_read_the_same_owned_state`（変更なしで通る） |

並行：1つの受け入れた `FrozenMapping`、1つの公開に 8 thread が同時に `__init__` を呼ぶと、8 件すべてが拒まれ中身は変わらない。8 thread の同時の構築・同時の公開は独立の正しい object を作る（Barrier、有限の待ち、sleep なし）。`__new__` を直接呼んで作った object も、`__init__` を受け入れるのは1回だけで、中身は `__new__` が書いたまま。

型の検査はそのまま：`VerifiedPublication(dict)` は `TypeError`、`render_verified(publication)` は `TypeError`、`render_verified(run) == render_text(publish_verified(run).as_dict())`、`dataclasses.replace(publication)` は `TypeError`、属性の代入は `FrozenInstanceError`（W41 の試験 207 件は変更なしで通る）。

## 4. 隣接する所有の経路の点検

| object | 再初期化の道（W41） | W43 |
|---|---|---|
| `FrozenMapping`（request の利用可能性、方針の点） | あった（W42-01） | 閉じた（`__new__` で一度） |
| `VerifiedPublication` | あった（W42-02） | 閉じた（`__new__` で一度） |
| model の凍結した dataclass 15 種 | あった（生成された `__init__` を再び呼べた） | 閉じた（`_initialized_once`） |
| request の W26 方針 | あった（W26 の生成された `__init__`） | 閉じた（`OwnedScoringPolicy`、自分と W26 の初期化子の両方） |
| run が持つ W24〜W28 の dataclass（`ScoreResult`、`EvaluationReport`、`RegistrationResult`、W27 の `ConfigDescription` など） | あった | W24〜W28 は守る範囲で変えられない。**再初期化そのものは今も可能。** 公開は snapshot を取るので、公開の最中の再初期化は検証にも直列化にも届かない。公開と公開の間の再初期化は、次の公開の現在の中身の検証（W37-B）が拒む |
| `agent_core.types` の凍結した本番のモデル（`ToolPin` など） | pydantic の `__init__` を再び呼べる | `src` は守る範囲。公開の snapshot は `model_copy(deep=True)` で写す |
| `stages.Admission`、`accounting.ExpectedAccounting` | 生成された `__init__` | 検証の呼び出しの中で作られて捨てられる一時の object で、呼び出しの外の誰も持たない。変えていない |

## 5. 登録と実演の対応（W43-C）

**登録（W42-03）：** `REGISTRATION_BOOLS`（`model.py:1663`）と `_shape_problems` の検査（`model.py:1872`）。`configuration.registration` は、欠けなら `configuration.registration is missing`、オブジェクトでも null でもなければ `must be an object or null`、オブジェクトなら `formal_use_allowed` が正確な bool であること（欠け・null・{}・[]・0・1・0.0・1.0・文字列を拒む）。null（記録なし。REJECTED の run）は正当のまま。12 の scenario の正当な公開はすべて通る。記録そのものの形（[]・5・'x'・欠け）は局所の挑戦（7 節の C6）で見つけて加えた。これは形の検査だけで、W27 の登録の意味の正しさは確かめない。

**実演（W42-04）：** `demo.build()`（`demo.py:249`）は外から公開を受け取らない。表示する scenario はすべて自分の run（`runs()`）から作る。`_scenario`（`demo.py:200`）は、報告の `scenario_id` が表示する名前と違えば `ValueError` で拒む。最後の scenario の上位の `integrity` は、名前が `substituted_record_rejected` であることを確かめたうえで、その scenario 自身の公開から取る。標準の実演の出力は変わらない（8 節）。

## 6. 回帰と変異の結果

commit 1（`775eb52`）の `git archive` を、UID 0 と UID 1000（`runuser -u ubuntu`、`euid=1000`）で実行した（`$S/w43_prepush.sh`、記録 `W43_prepush.log`）。選択：`-m "not privileged and not sandbox and not simulation and not e5 and not e6"`、`-W error::ResourceWarning`、各ファイルに `timeout 1500` の上限。

| ファイル | 件数 | UID 0 | UID 1000 |
|---|---|---|---|
| W24 `test_w24_wp2_09_prototype.py` | 26 | 26 passed（0.26 s） | 26 passed（0.25 s） |
| W25 `test_w25_wp2_10_prototype.py` | 53 | 53 passed（0.46 s） | 53 passed（0.47 s） |
| W26 `test_w26_wp2_12_prototype.py` | 51 | 51 passed（0.66 s） | 51 passed（0.72 s） |
| W27 `test_w27_wp2_13_prototype.py` | 91 | 91 passed（0.62 s） | 91 passed（0.57 s） |
| W28 `test_w28_wp2_14_prototype.py` | 88 | 88 passed（2.58 s） | 88 passed（2.56 s） |
| W29 `test_w29_wp2_15_prototype.py` | 51 | 51 passed（9.36 s） | 51 passed（9.14 s） |
| W31 | 70 | 70 passed（8.89 s） | 70 passed（8.41 s） |
| W33 | 171 | 171 passed（5.29 s） | 171 passed（5.26 s） |
| W35 | 178 | 178 passed（12.69 s） | 178 passed（12.40 s） |
| W37 | 136 | 136 passed（14.78 s） | 136 passed（14.39 s） |
| W39 | 345 | 345 passed（57.40 s） | 345 passed（56.65 s） |
| W41 | 207 | 207 passed（14.00 s） | 207 passed（13.71 s） |
| **W43（新規）** | 96 | 96 passed（20.31 s） | 96 passed（20.15 s） |
| P0 `test_w35_phase3a_p0_expected_values.py` | 401 | 401 passed（0.33 s） | 401 passed（0.40 s） |
| **計** | **1,964** | **1,964 passed** | **1,964 passed** |

どちらの UID でも、集めた 1,964 件（既存の選択 1,868 件 ＋ W43 の 96 件）がすべて通り、失敗・skip・deselect は 0 件。全体の実時間は 5 分 12 秒。既存の 1,868 件は試験を1つも変えずに通る。静的の検査：`ruff check` と `ruff format --check`（wp2_15 の 16 ファイル）、`mypy tests/prototypes/wp2_15 tests/prototypes/phase3a_p0`（17 ファイル、問題なし）、`PYTHONPATH=src lint-imports`（10 kept、0 broken）、`tools/secret_scan.py --mode commit`（両 commit、rc=0）。

### 6.1 変異（開発者が実行。独立の確認ではない）

各変異を1つずつ、`tests/prototypes` の別の写しに入れ（`src` は変えない木）、W29〜W43 の wp2_15 の8つの試験のファイル（1,254 件）を実行した（`$S/w43_mutate.py`、記録 `W43_mutation.log`、`W43_mutation_own3.log`）。入れる場所の文が正確に1回見つからない変異は「注入点なし」として数えない。検出の分類：

- **振る舞い**：振る舞いを確かめる試験が失敗した。
- **構造**：名前・引数・一覧・import を確かめる試験だけが失敗した（W43 の一覧の試験、`build` の引数の試験、W29 の import の試験）。
- **診断だけ**：失敗がすべて、例外の文の照合の違いだった。
- **注入点なし**：入れる場所が見つからなかった。

対象は 50（W37 の M1〜M7、W39 の 19、W41 の MW1〜MW12、W43 の MX1〜MX11 の 12）。W41 の MW3 は、W43 で中身の書き込みが `__new__` に移ったので、同じ意味の注入点（`__new__` の型の検査と `text = _verified_json(run)`）に入れた。

| 変異 | 失敗した試験（1,254 件のうち） | 検出 | うち W43 の試験の関数の数 |
|---|---|---|---|
| M1 stored-verdict check removed | 21 | 振る舞い | 2 |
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
| M-INT2a interval float path removed (W37 state) | 41 | 振る舞い | 0 |
| M-INT2b float allowed by leaf name anywhere | 1 | 振る舞い | 0 |
| M-OWN1 caller availability retained | 16 | 振る舞い | 4 |
| M-OWN2 caller policy retained | 45 | 振る舞い | 19 |
| M-OWN3 shallow ownership: policy copied, points left mutable | — | 注入点なし（W43 で移った。下の再実行） | — |
| M-OWN4 shallow ownership: nested containers admitted | 4 | 振る舞い | 0 |
| M-OWN5 other mapping types admitted | 2 | 振る舞い | 0 |
| M-SNAP1 verification on a separately acquired snapshot | 3 | 振る舞い | 0 |
| M-SNAP2 returned publication cached and shared | 103 | 振る舞い | 0 |
| M-REQ1 path shape checks removed | 369 | 振る舞い | 2 |
| M-REQ2 required counts bypassed | 21 | 振る舞い | 0 |
| M-REQ3 completed counts bypassed | 161 | 振る舞い | 0 |
| M-REQ4 null tally admitted | 1 | 振る舞い | 0 |
| M-REQ5 render_text formats without the form check | 1 | 振る舞い | 0 |
| MW1 render_verified renders a publication object (W39 state) | 6 | 振る舞い | 1 |
| MW2 render_verified skips the current-content verification | 25 | 振る舞い | 1 |
| MW3 constructor accepts caller-supplied text | 1 | 振る舞い | 0 |
| MW4 publication content replaceable after verification | 2 | 振る舞い | 0 |
| MW5 metadata/body inconsistency (status not read from the body) | 1 | 振る舞い | 0 |
| MW6 integrity record unchecked (missing integrity fields accepted) | 23 | 振る舞い | 0 |
| MW7 integrity.ok nullable | 4 | 振る舞い | 0 |
| MW8 case records unchecked | 98 | 振る舞い | 0 |
| MW9 case count kind relaxed (bool, negative accepted) | 17 | 振る舞い | 0 |
| MW10 missing record fields accepted | 31 | 振る舞い | 0 |
| MW11 required booleans bypassed | 6 | 振る舞い | 0 |
| MW12 nested transitions unchecked | 6 | 振る舞い | 0 |
| MX1 FrozenMapping reinitialization restored | 9 | 振る舞い | 8 |
| MX2 VerifiedPublication reinitialization restored | 11 | 振る舞い | 4 |
| MX3 missing registration boolean accepted | 8 | 振る舞い | 1 |
| MX4a mismatched demo metadata accepted (_scenario) | 1 | 振る舞い | 1 |
| MX4b demo.build accepts outside publications again (W41 state) | 3 | 振る舞い | 3 |
| MX5 dataclass reinitialization restored | 32 | 振る舞い | 4 |
| MX6 publication snapshot removed | 1 | 振る舞い | 1 |
| MX7 snapshot shares objects it does not own | 1 | 振る舞い | 1 |
| MX8 request policy left a plain W26 policy | 9 | 振る舞い | 7 |
| MX10 owned policy reinitialization restored | 2 | 振る舞い | 2 |
| MX11 malformed registration record accepted | 3 | 振る舞い | 1 |
| MX9 repeated __init__ silently accepted (content kept) | 17 | 振る舞い | 14 |
| M-OWN3 shallow ownership (W43 injection point): owned policy keeps the W26 points dict | 6 | 振る舞い | 4 |

**結果：** 実行した 50 のうち 49 を振る舞いで検出した。構造だけ・診断だけ・未検出は 0。1つ（W39 の M-OWN3「方針は写すが点は可変のまま」）は、W43 で `owned_policy` の `object.__setattr__(owned, "outcome_points", FrozenMapping(…))` がなくなったので注入点なしになった。同じ意味の W43 の注入点（`OwnedScoringPolicy.__new__` が W26 の点の dict をそのまま持つ）で再実行し、振る舞いで検出した（W39 の2つと W43 の4つの試験が失敗）。**数えると 50 の意味のすべてを、振る舞いで検出した。**

指示どおりに加えた4つの変異：FrozenMapping の再初期化（MX1）、VerifiedPublication の再初期化（MX2）、欠けた登録の真偽値の受け入れ（MX3）、食い違う実演の対応の受け入れ（MX4a・MX4b）。どれも振る舞いで検出した。

高い危険の変異の検出は保った。M2 と M4 は今も W37 の試験1つずつで検出する（W43 の前と同じ）。W43 の MX4a・MX6・MX7 も、W43 の試験の関数1つずつ（それぞれ `test_w42_04_a_scenario_cannot_show_another_scenarios_publication` と、`test_w42_01_adjacent_w26_objects_cannot_switch_between_serialization_and_verification`）でしか検出しない。W44 で確かめる点として 11 節に挙げる。

## 7. 局所の独立の挑戦の結果

**サブエージェントは使えなかった。** `AGENTS.md` 5 節の現在の運用の制約「No subagents」は、所有者が解くまで有効であり、W43 の指示も解いていない（「使えるなら」と書く）。そこで指示どおり、この制約を限界として記録し、**独立性を主張しない**別の集中の点検を行った。これは W44（Codex）の代わりにならない。

点検の材料は、凍結した W41、W43 の実装の差分、所有と公開の契約、W42 の4件、関連する回帰の試験に限った。問いは、普通の公開の API でのライフサイクルの境界（再初期化、別名、別の型の初期化子、copy と pickle、置き換え、登録の記録の形）。主張する欠陥には実際の再現を求めた。スクリプト：`$S/w43_challenge.py`。記録：`W43_challenge_initial.txt`（最初の点検）、`W43_challenge.log`（訂正の後）。

| 試み | 最初の点検 | 訂正の後 |
|---|---|---|
| C1 W26 の `ScoringPolicy.__init__(所有された方針, 状態 A)` を直接呼ぶ | **受け入れ、SUCCESS が 1/2 に変わった**（次の公開は `PublicationError` で拒んだ） | `AttributeError`（読むだけの field）。`__post_init__` も同じ。中身・digest は不変 |
| C2 別の型の初期化子（`FrozenMapping.__init__(公開)`、`VerifiedPublication.__init__(mapping)`、`IntegratedRun.__init__(request)`、`IntegrationRequest.__init__(run)`） | すべて `TypeError`。request と run は不変 | 同じ |
| C3 `object.__init__(公開)`、`super(FrozenMapping, m).__init__()` | 何もしない。中身は不変 | 同じ |
| C4 `copy.copy(run).__init__(…)`、run の pickle の往復 | `TypeError`。往復した run は同じ本文を公開する | 同じ |
| C5 `dataclasses.replace(request)` の方針の型 | `OwnedScoringPolicy` のまま | 同じ |
| C6 `configuration.registration` を []・5・'x'・欠けにする | **すべて通った** | すべて拒む |
| C7 `demo.build()` を2回 | 等しい | 同じ |

C1 と C6 は実際に再現した欠陥なので訂正し、試験を加えた（`test_the_owned_policy_cannot_be_rewritten_through_the_w26_initializer`、`test_the_owned_policy_copies_and_replacements`、`test_the_registration_record_is_an_object_or_null`）。変異 MX10・MX11 がそれぞれを確かめる。任意の強化の提案に基づく、関係のない変更はしていない。

## 8. 実演の再現性

`PYTHONHASHSEED` を 0、1、7、12345 にして実行（`W43_demo_hashes.log`）。4 つすべてで JSON の SHA-256 `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b`、テキストの SHA-256 `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982`（期待と一致）。要求 11、表示する scenario 12。訂正を弱めてハッシュを保ったのではない：出力が変わらないのは、正当な scenario の中身が W43 の前後で同じだからである。比較の区間 [-0.5, 0.0]、小数の得点、BLOCKED、REJECTED の振る舞いは、W39・W41 の試験（変更なし）で保たれる。

## 9. 守る道の確かめ

`git diff --name-status 511efc6 <commit 1>` は次の3つだけ：`M tests/prototypes/wp2_15/demo.py`、`M tests/prototypes/wp2_15/model.py`、`A tests/prototypes/wp2_15/test_w43_wp2_15_corrections.py`。commit 2 はこの文書だけを加える。

| 守るもの | 確かめ方 | 結果 |
|---|---|---|
| 本番の `src`、W24〜W28（`tests/prototypes/wp2_09`・`wp2_10`・`wp2_12`・`wp2_13`・`wp2_14`） | `git diff --stat 511efc6 HEAD -- …` | 差分なし |
| P0 の準備の資料 | 同上。sha256：`w35_p0_scenarios.json` `06e03bd2…`、`test_w35_phase3a_p0_expected_values.py` `59bb0fb6…`、`W35_PHASE_3A_P0_EXPECTED_VALUES.md` `d5db0f76…` | 差分なし（1バイトも変えていない） |
| P1 の準備の文書（`W37_PHASE_3A_P1_READINESS.md`） | 同上。sha256 `6946529d…` | 差分なし |
| 依存（`pyproject.toml`、`uv.lock`）、CI（`.github`）、`docs/STATUS.md`、正式の Gate | 同上 | 差分なし |
| 既存の試験（W29〜W41 の7ファイル） | 同上 | 差分なし |
| C1〜C5、D101/D102、別の監査の campaign | 触れていない（この branch の外） | — |

remote の `dev/parallel-wp2-15-prototype` は `511efc65866953f70c56472774521a4e77a80f30` のまま。

## 10. 残る限界

- **脅威のモデルは普通の API に限る。** 非公開の状態への直接の書き込み（`object.__setattr__`）、メソッドの差し替え、インタプリタの変更、同じプロセスの敵対的なコードは範囲の外（W41 と同じ）。
- **W24〜W28 の dataclass と `agent_core.types` のモデルは、今も外から再初期化できる。** それらは守る範囲なので変えていない。公開の snapshot がそれらを公開の最中から切り離し、公開と公開の間の変更は次の公開の現在の中身の検証が拒む。run の object としての中身が変わらないことは、W43 の object（4 節の表）についてだけ保証する。
- **`cls.__new__` を直接呼んで作った dataclass を、2 つの thread から同時に初期化する**ことは普通の API の外とした（lock はない。W29 の試験が `threading` の import を許さない）。`FrozenMapping`・`VerifiedPublication`・`OwnedScoringPolicy` は中身を `__new__` で書くので、この場合も中身は変わらない。
- snapshot は公開ごとに run の木をたどる（試験の時間は増えたが、6 節の範囲に収まる）。
- `formal_use_allowed` に 0・1.0・'false' を置くと、同じ文が2つ並ぶ（W41 からの葉の巡回と W43 の検査）。`configuration.formal_use_allowed` も W41 から同じ。結果の拒否は正しい。
- 登録の検査は形だけ（`formal_use_allowed` が bool であること）。W27 の登録の意味（状態、遮るもの、`formal_use_allowed` の値の正しさ）は、公開の時の検証（W37-B）が確かめる。
- 局所の点検は独立ではない（7 節）。

## 11. W44 の独立の審査に求めること（提案）

1. 凍結した W41 で W42-01〜04 を自分で再現し、W43 の木で同じ手順が拒まれることを確かめてほしい（`$S/w43_repro.py` は参考。別の手順を推奨）。
2. 4 節の表の外に、`__init__` の再呼び出し・別の型の初期化子・copy・pickle・`dataclasses.replace` で中身を変えられる object がないかを探してほしい。
3. 公開の snapshot（`_snapshot`）が共有する object が、本当に普通の API で変えられないかを確かめてほしい（特に `OwnedScoringPolicy` と、一度だけ初期化される dataclass の入れ子）。
4. W24〜W28 の object を公開の最中・公開と公開の間に再初期化して、公開が混ざった状態を出さないことを確かめてほしい。
5. 登録の記録の形の検査と、`demo.build` の対応を確かめてほしい。
6. 変異の分類（振る舞い・構造・診断だけ・注入点なし）と、試験1つでしか検出しない変異（M2、M4、MX4a、MX6、MX7）の検出が十分かを確かめてほしい。
7. サブエージェントの制約の下で行った局所の点検の限界（7 節）を評価してほしい。

## 費用の確認

追加の支出は $0。本物のモデルの API、有料の操作、基盤の配備、holdout、特権の試験、E-5・E-6 は使っていない。

## 最終の状態の記述

- Phase 2 は 9/15 のまま。
- P0 の準備と P1 の準備の文書は、独立に受け入れられたまま（変えていない）。
- W29 の暫定の受入は保留のまま。
- P1 は実装していない。正式の Phase 3A は認可されていない。
- E-5 は既存の範囲の中でだけ受け入れられている。C1〜C5 は部品の水準の受入。E-6 と SG-1 は受け入れられていない。
- 最初の本物の提供者は Anthropic Claude API。
- W43 の完了は W44 の準備ができたことを示し、独立の受入ではない。
