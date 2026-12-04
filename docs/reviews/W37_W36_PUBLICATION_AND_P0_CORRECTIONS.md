# W37：W36 の指摘の訂正（公開の整合と P0 の課金の意味）

> **状態：** W36 の独立の審査が出した4件（W36-01〜04）の訂正と、その証拠の記録。**W37 の完了は、W38 の独立の審査の準備ができたという意味であり、独立の受入ではない。** どの Gate も合格としていない。
>
> 範囲：WP2-15 の試作（`tests/prototypes/wp2_15/` の `model.py`・`integrity.py`）、W37 の試験、Phase 3A の P0 の合成のデータ（`tests/prototypes/phase3a_p0/`）、文書。`src`、依存、CI、`STATUS.md`、正式の受入の Gate、D95/D96 の安全の審査の対象、他の branch は変えていない。push も CI も行っていない。

## 1. 起点と最終の SHA

| 項目 | 値 |
|---|---|
| branch | `dev/parallel-wp2-15-prototype` |
| 起点（期待と一致。local ＝ remote、作業の木は清潔） | `8bd5d15da664a52536fd2063ff4083f8c00e4b6e` |
| W35 の訂正の commit | `fb7b5ddb5bb13d56cc6cdfadceaf21568eb02b47` |
| W33 の基準 | `1e5b82c274c79796401498c77a60680dd13c5ed7` |
| 設計の参照（読むだけ） | `39d929f7906b9afecfac653718cd5003ff2886f4` |
| W37 の commit 1（W37-A・B・C のコードと試験） | `5a99047`（`W37: strict published types, current-content publication and exact absence`） |
| W37 の commit 2（W37-D の P0 の課金の訂正） | `76be5bd085474c9135da16a10c05059bffe867ca` |
| W37 の commit 3（文書：この文書、行列、P1 の準備、追記） | この文書を含む commit（最終の SHA は報告で示す） |
| remote | `8bd5d15` のまま（push していない） |

## 2. 指摘と訂正

| 指摘 | 重さ | 原因 | 訂正 |
|---|---|---|---|
| W36-01 | MEDIUM | `ScoreResult`（wp2_12）の数の欄は構成の型の門の外にあった。reverify は Python の等しさ（`2.0 == 2`、`False == 0`）で比べ、JSON は値をそのまま写した | **W37-A**：(1) 構成の型の門に `_score_problems`（`evaluated`・`excluded_invalid`・`unscored_cases` は `type(v) is int` かつ 0 以上。bool も整数に等しい float も拒否。`mean`・`lower`・`upper` は `str` か None、`policy_digest`・`report_digest`・`label`・`notice` は `str`）。(2) reverify の比較を `_differs`（等しさに加え、入れ子の厳密な型の形 `_form` を比べる）に。(3) 最終の JSON の形を独立に検査する `published_problems`（bool は決めた鍵だけ、float は `comparison.primary_difference` だけ、数は 0 以上の厳密な整数）。強制しない（変換しない） |
| W36-02 | MEDIUM | 公開（`as_dict` とそれを使う文・実演）は保存した `integrity` の判定をそのまま写した。`dataclasses.replace` で内容を変えると、古い判定のまま公開できた | **W37-B**：公開の全ての入口（`as_dict`、`body`、`reproducibility_digest`、`render_text`（`as_dict` 経由）、実演）が、公開の時に今の内容を `verify_integration` で検証し、保存の判定と違えば `PublicationError` で拒む。迂回の引数は無い。5 章 |
| W36-03 | LOW | REJECTED の禁止の欄を「真偽」で確かめていたため、`config_digest=""` が「無い」と見なされた | **W37-C**：`config_digest` は正規の sha256 か None（構成の門）。禁止の欄の有無は `_present`（None と空の組だけが「無い」。`""`・0・False は「有る」）。最終の JSON で、禁止の欄はちょうど null、禁止の集まりはちょうど `[]` |
| W36-04 | MEDIUM | P0-09 は `RELEASED`・hold 0 を無条件の APPROVED とした。E 4.1 は BillingScheme が「課金されうる」とする時は `UNKNOWN`（上限の保留）とする | **W37-D**：課金の可能性を独立の期待の欄にし、P0-09 の課金・予約・保留を UNDECIDED に、条件ごとの合成の行 P0-31・P0-32 を加えた。P0-05 の4つの問いを分けた。7 章 |

## 3. 訂正の前と後の再現

再現の script：`w37_repro.py`（作業用。凍結した W35（`8bd5d15` の `git archive`）と W37 の木で同じ script を流した）。

| 再現 | 前（凍結した W35） | 後（W37） |
|---|---|---|
| W36-01 `score.evaluated=2.0` → reverify → JSON | `STAGES_COMPLETED`、`ok=True`、JSON `evaluated=2.0` | 構成で `ValueError: publication contract (STAGES_COMPLETED): score.evaluated must be an integer >= 0` |
| W36-01 `score.excluded_invalid=False` | `STAGES_COMPLETED`、`ok=True`、JSON `false` | 同じく `score.excluded_invalid must be an integer >= 0` |
| W36-01 `score.unscored_cases=0.0` | `STAGES_COMPLETED`、`ok=True`、JSON `0.0` | 同じく拒否 |
| W36-01 `score.evaluated=True` | `REJECTED`（既に検出） | 構成で拒否 |
| W36-02 偽の `SAFETY_VIOLATION` を `replace` で加えた run | 構成は通る（`ok=True` のまま） | 同じ（構成は通る。保存の判定は古い内容のもの） |
| W36-02 直接の `as_dict()` | 偽の所見を `integrity.ok=True` で公開 | `PublicationError: publication refused: the stored integrity verdict does not apply to the current content (the finding SAFETY_VIOLATION (execution, case_success) is not supported by the validated records); reverify the run to publish its current verdict` |
| W36-02 直接の `render_text()` | 偽の所見を表示 | 同じ `PublicationError` |
| W36-02 明示の reverify | `REJECTED` | `REJECTED`（所見も得点も比較も出さない） |
| W36-03 REJECTED に `config_digest=""` | 構成と reverify を通り、JSON `config_digest=''` | 構成で `config_digest must be a canonical sha256 digest or None` |

**W37 の試験の赤の確認**（凍結した W35 に W37 の試験を置いた）：

- そのままでは import の失敗（`ImportError: cannot import name 'PublicationError'`）で収集が止まる。**これは振る舞いの退行ではなく、W35 に無い名前の import の失敗**として別に記録した。
- 振る舞いを見るため、赤の写しだけで、無い2つの名前を代わりのもの（`PublicationError` は無関係の例外、`published_problems` は常に空）に置き換えた：**91 failed、45 passed**。通った 45 件は、正当な結果の公開（12 場面の digest、11 の要求）、W35 で既に構成で拒んでいた差し替え（状態・withheld の前提）、wp2_12 が自分で拒む ledger の float など、W35 で既に正しかった振る舞い。
- 落ちた 91 件：W36-01〜03 の再現 3、数の欄×不正な型 21、分数 12、文字 4、最終の JSON 10＋1、入れ子の厳密な型 4、差し替えの行列 7、構成の識別の書式 15、禁止の欄 13、`_present` 1。

## 4. 命令と結果

環境：Linux、Python 3.12.3、pytest 9.2.0、pydantic 2.14.4、uv 0.11.32、`uv lock --check --offline`（Resolved 23 packages）、固定の venv。ResourceWarning は誤り（`-W error::ResourceWarning`）。

各 file の命令（`M="not privileged and not sandbox and not simulation and not e5 and not e6"`）：

```
uv run --locked --offline python -B -m pytest -q -p no:cacheprovider <file> -m "$M" -W error::ResourceWarning
```

UID 0 と UID 1000 は、`git archive HEAD`（`76be5bd`、commit 2 の後）を `/tmp` に展開し、venv を写して流した（UID 1000 は `runuser -u ubuntu`、`env -i`）。

| file | 収集 | UID 0 | UID 1000 |
|---|---|---|---|
| `wp2_09/test_w24_wp2_09_prototype.py` | 26 | 26 passed | 26 passed |
| `wp2_10/test_w25_wp2_10_prototype.py` | 53 | 53 passed | 53 passed |
| `wp2_12/test_w26_wp2_12_prototype.py` | 51 | 51 passed | 51 passed |
| `wp2_13/test_w27_wp2_13_prototype.py` | 91 | 91 passed | 91 passed |
| `wp2_14/test_w28_wp2_14_prototype.py` | 88 | 88 passed | 88 passed |
| `wp2_15/test_w29_wp2_15_prototype.py` | 51 | 51 passed | 51 passed |
| `wp2_15/test_w31_wp2_15_corrections.py` | 70 | 70 passed | 70 passed |
| `wp2_15/test_w33_wp2_15_corrections.py` | 171 | 171 passed | 171 passed |
| `wp2_15/test_w35_wp2_15_corrections.py` | 178 | 178 passed | 178 passed |
| `wp2_15/test_w37_wp2_15_corrections.py`（新） | 136 | 136 passed | 136 passed |
| `phase3a_p0/test_w35_phase3a_p0_expected_values.py` | 331（W35 は 249） | 331 passed | 331 passed |
| 合計 | **1,246** | 1,246 passed | 1,246 passed |

- 除外：marker の式による deselect は 0 件。W24〜W35 の既存の試験の file は変えていない（P0 の試験の file だけ、W37-D の規則を加えて変えた）。
- W35 の時点の合計 1,028 ＝ 1,246 − 136（W37）− 82（P0 の増分）。
- 静的な検査：`ruff check tests/prototypes`（All checks passed）、`ruff format --check tests/prototypes`（45 files already formatted）、`mypy tests/prototypes/wp2_15 tests/prototypes/phase3a_p0`（Success: no issues found in 14 source files）、`PYTHONPATH=src lint-imports`（Contracts: 10 kept, 0 broken）、`tools/secret_scan.py --mode commit --rev 5a99047` と `--rev 76be5bd`（exit 0）。
- W29 の import の許可の一覧（`re` なし）と wp2_15 のモジュールの集合（8つ）は変えていない（W29 の試験が確かめる）。

### 4.1 変異の確認（開発者が実行。独立の確認ではない）

1つずつ入れ、W33・W35・W37 の wp2_15 の試験を流し、元に戻した（`git diff --stat` が同じことを確かめた）。

| 変異 | 結果 | 検出した W37 の試験 |
|---|---|---|
| M1 保存の判定の検査を外す（`if current != run.integrity` → `if False`） | 12 failed | W36-02 の再現、差し替えの行列、入れ子の厳密な型 |
| M2 厳密な型の形の比較を外す（`_differs` を `!=` だけに） | 1 failed | 入れ子の厳密な型（`SelectionStatus` を同じ値の `str` に）。float の差し替えは digest の再計算が既に変えるため、この変異では落ちない（限界として記録） |
| M3 構成の得点の型の門を外す | 38 failed | W36-01 の再現、数×型、分数、文字 |
| M4 `_present` を真偽に戻す | 1 failed | `_present` の単体の試験だけ。`""` は書式の門が先に拒むので、`_present` は二重の守り（限界として記録） |
| M5 最終の JSON の型の検査を外す | 11 failed | 最終の JSON の型の混同、比較の float と数 |
| M6 最終の JSON の禁止の欄の検査を外す | 10 failed | 禁止の欄がちょうど null |
| M7 `config_digest` の書式の検査を外す | 16 failed | W36-03 の再現、構成の識別の書式 |

P0 の変異：W37 のデータの P0-09 だけを W35 の値（`RELEASED`・0、APPROVED）に戻すと **3 failed**（課金の可能性に従う予約と保留、条件の無い確定の失敗、手の表）。W35 のデータ全体に W37 の試験を流すと 95 failed、216 passed（大半は新しい欄が無いことによる構造の失敗。振る舞いの証拠としては上の P0-09 の変異を使う）。

## 5. 公開の境界の設計と限界（W37-B）

**設計**

- 公開の入口は1つの関数 `_publishable_body(run)` を通る。順序：(1) 報告の本体を作る（本体自身の構造の拒否、例えば W31 の「one-to-one」を先に出す）、(2) `verify_integration(run)` で今の内容の判定を作り、保存の `run.integrity` と比べ、違えば `PublicationError`、(3) 最終の JSON の形の検査（`published_problems`）。
- `as_dict()` は本体に `reproducibility_digest` を加えた最終の形を、もう一度 `published_problems` で検査する。`body()` も同じ関数を通る。`render_text` は `as_dict()` の結果から作る。実演は `as_dict()` を使う。
- 迂回の引数は無い（`as_dict` と `body` の引数は `self` だけ。試験が確かめる）。
- **再帰しない**：整合の検査（`integrity.py`）は run の欄を読み、報告を作らない。`as_dict` と `body` を例外を投げる関数に置き換えても `verify_integration` と `reverify` が動くことを試験が確かめる。`model` から `integrity` への import は関数の中の遅延の import（`integrity` は `model` を import する）。
- 正当な結果は変わらない：12 の表示の場面の再現の digest は W35 と同じ、実演の出力は W35 と1バイトも違わない（11 章）。

**信頼の境界と限界**

- 公開の検証は「今の内容が、要求から作り直したものと一致し、保存の判定がその内容の判定である」ことだけを確かめる。**要求そのもの**は信頼の根であり、一貫して書き換えた要求とそれに合う run は検証を通る。digest は整合の確かめであって**暗号の真正性の証明ではない**（`evidence_authenticated` は常に false）。
- REJECTED の判定は最終である（`verify_integration` は保存の理由を返す）。REJECTED の run が持つものは構成の公開の契約が守る：禁止の欄は無い。ただし **withheld の digest と理由は作り直せない**。到達できる母集団の中の別の正規の digest に置き換えた REJECTED の run は公開できる（拒否の判定と診断だけで、成果物は出ない）。試験はこの限界を明示的に記録する。
- `dataclasses.replace` 以外の方法（`object.__setattr__` で凍結を破るなど）で構成の門を迂回した object は、公開の時の検証（判定の比較と最終の JSON の検査）が受け止める範囲だけを守る。
- 公開の時の検証は毎回作り直すので、公開の費用は検証1回分増える（合成の規模では問題にならない）。

## 6. 更新した行列（W37-E）

W35 の 17 の欄の行列（W35 の文書 6 章）に、7つの区別と、**直接の公開**（呼び手が reverify を呼ばない）と**明示の reverify** の2つの経路を加えた。「作り直し」は要求から同じ段の関数で作り直して比べること。「形」は W37 の入れ子の厳密な型の比較（`_form`）。「JSON」は最終の JSON の検査（`published_problems`）。

| 欄 | 構造の正しさ | 入れ子の厳密な型 | 要求との対応 | 今の内容の整合の検証 | 公開の時（直接の公開） | 明示の reverify | withheld の母集団 | 出所・真正性の限界 |
|---|---|---|---|---|---|---|---|---|
| `request` | 型の門、intake | 構成子の型 | 信頼の根（それ自体） | — | 常に公開 | 同じ | — | 一貫した書き換えは通る |
| `status` | 状態ごとの組を契約で強制 | `PipelineStatus` | admission の作り直し | 作り直し | 差し替えは構成で拒否（試験：3つの差し替え） | 同じ | — | admission は共有の関数 |
| `config_digest` | 正規の sha256 か None（W37-C） | `str` か None | 登録の作り直し | 作り直し | REJECTED と登録の拒否の BLOCKED で `""` などは構成で拒否。JSON で REJECTED はちょうど null | 同じ | — | digest は認証でない |
| `registration` | 型の門 | 形の比較 | admission の作り直し | 作り直し＋形 | 違えば `PublicationError` | REJECTED | 拒否の時は withheld | 共有の関数 |
| `selection` | digest を内容から再計算 | 形（`SelectionStatus` と同じ値の `str` を区別。W37） | task の識別、全体 | 作り直し＋形 | 違えば `PublicationError`（試験：BLOCKED の偽の selection） | REJECTED | 同上 | 共有の関数 |
| `planning` | plan の digest を再計算 | 形 | task と selection | 作り直し＋形 | 偽の blocker は `PublicationError` | REJECTED | 同上 | 共有の関数 |
| `case_runs` | 一対一の母集団 | 型の門 | 再生 | 母集団の検査 | 違えば `PublicationError` | REJECTED（試験の基準の拒否） | 同上 | 再生の関数は共有 |
| 試行の計数 | ちょうど `int`・0 以上 | 型の門＋JSON | 独立の計数（W31） | 独立 | JSON の数の検査 | 同じ | — | — |
| `observations` | 型の門 | wp2_12 の構成子（float の `settled_xtu` は ledger が拒否） | 再生 | 作り直し＋形 | 違えば `PublicationError` | REJECTED | 同上 | 共有の関数 |
| `findings` | 4つの欄、順序、多重度 | `Finding`・`FindingCode` の厳密な型 | 段の順の作り直しと手の表 | 作り直し＋形 | 偽の所見・消した所見は `PublicationError`（W36-02） | REJECTED（所見は出さない） | — | 共有の関数（表で補う） |
| `suite` | 型の門 | 形 | `freeze` の作り直し | 作り直し＋形 | 違えば `PublicationError` | REJECTED | 同上 | — |
| `report` | 型の門 | 形（`coverage.planned=2.0` と digest の再計算の差し替えを拒否） | `evaluate_suite` の作り直し | 作り直し＋形 | `PublicationError` | REJECTED | 同上 | 共有の関数 |
| `score` | **数は厳密な int ≥ 0、分数は str か None（W37-A）** | 構成の門＋形＋JSON | 方針による採点 | 作り直し＋形 | 正しい型の別の値は `PublicationError`。誤った型は構成で拒否 | REJECTED（`mean=None` の差し替え） | 同上 | 合成の規則 |
| `binding` | 型の門 | 形（`seed=7.0` と digest の再計算を拒否） | `bind` の作り直し | 作り直し＋形 | 別の catalog の binding は `PublicationError` | REJECTED | 同上 | — |
| `comparison`・`comparison_stage` | 求めた時だけ | 形（要約の `cases` の float を拒否）。JSON で `primary_difference` だけが float | `compare_stage` の作り直し | 作り直し＋形 | `PublicationError` | REJECTED | 同上 | W28 の採点は合成 |
| `integrity` | `ok` は理由が空の時だけ | `IntegrityResult`・`IntegrityReason` | — | **保存の判定と今の判定を比べる（W37-B）** | 違えば `PublicationError`。JSON で `ok` は bool | 今の判定で置き換える | — | 理由は作り直さない。`evidence_authenticated` は常に false |
| `withheld_evidence` | 閉じた名、正規の sha256、前提 | `WithheldArtifact` | 拒否の時の run の形 | 作り直せない | 母集団の外は構成で拒否。母集団の中の別の digest は公開できる（限界） | REJECTED は最終 | 到達できる母集団（W35-C） | 内容では確かめない |

**公開の時の正しさ（全体）**：直接の公開は、上のどの欄の差し替えでも、保存の判定が今の内容の判定でなければ拒む。reverify は今の判定（REJECTED）を作り、その結果は公開できる（禁止の欄は null）。試験は7つの差し替え（偽の所見、消した所見、得点、binding、plan、BLOCKED の selection、入れ子の report）で、直接の公開の拒否と reverify の REJECTED の両方を確かめる。

## 7. P0 の課金の訂正（W37-D）

**静的な食い違い（記録）**：E 4.1 の表は `FAILED_DEFINITE` → `RELEASED`、「ただし、BillingScheme が『この種類の失敗も課金されうる』としている場合は `UNKNOWN`」、hold は「0 か上限」とする。E 35.2 は送る前（(2) の前）の失敗を `FAILED_DEFINITE` とする。W35 の P0-09 は E 35.2 の分類（正しい）に加え、`RELEASED`・hold 0 を「W22 7 (確定); E 4.1 (no byte left, nothing billable)」として APPROVED とした。「バイトが出ていないから課金されない」は E 4.1 の条件を BillingScheme なしに決めたもので、**根拠の無い確定**だった。

**訂正**

| 軸 | P0-09（条件なし） | P0-31（合成の BillingScheme：課金されない） | P0-32（合成の BillingScheme：課金されうる） |
|---|---|---|---|
| 送信の結果（Port） | UNDECIDED（P-2） | UNDECIDED（P-2） | UNDECIDED（P-2） |
| Attempt の状態 | `FAILED_DEFINITE`（APPROVED、E 35.2） | 同じ | 同じ |
| 課金の可能性（新しい欄） | **UNDECIDED** | `NOT_BILLABLE`（SYNTHETIC） | `MAY_BE_BILLED`（SYNTHETIC） |
| 予約の状態 | **UNDECIDED**（W35：`RELEASED` APPROVED） | `RELEASED`（SYNTHETIC） | `UNKNOWN`（SYNTHETIC） |
| 保留の額 | **UNDECIDED**（W35：0 APPROVED） | 0（SYNTHETIC） | 100 ＝ 上限の見積もり（SYNTHETIC） |
| 費用の状態 | UNDECIDED | UNDECIDED | `UNKNOWN`（SYNTHETIC） |
| Run | CONTINUES（APPROVED、W22 7） | CONTINUES | UNDECIDED（保留が照合を待つ間の Run の続き方は書かれていない） |
| 次に許すもの | 新しい認可の新しい Attempt | 同じ | `RECONCILE` だけ |
| 自動で禁止 | 自動の再試行、Permit の再使用、**保留の解放**（加えた） | 自動の再試行、Permit の再使用 | 自動の再試行、Permit の再使用、保留の解放 |
| 判断 | P-2、A-P4、GAP-FAILED-DEFINITE-BILLING（新） | 同じ | 同じ |

- 合成の BillingScheme は `input_fixture.billing_scheme = {failed_definite_may_be_billed, approval: "SYNTHETIC_NOT_APPROVED"}` で、前提に「CONDITIONAL」と書く。**承認された方針ではない**（notice にも加えた）。
- 課金の可能性はすべての場面の期待の欄（8つ目）にした（`NOT_BILLABLE`・`MAY_BE_BILLED`・UNDECIDED・NOT_APPLICABLE）。既存の型にこの語は無いので、試験は語の一覧を手で書く。値と根拠：送っていないと生きた PEP が報告した中止（P0-01〜03・08）と有効化しなかった P0-05 は `NOT_BILLABLE`（E 4.1、38.1）。`OUTCOME_UNKNOWN`（P0-10〜13）、完了（P0-16）、未解決の復元（P0-23）、月をまたぐ呼び出し（P0-25）は `MAY_BE_BILLED`（E 4.1、4.2、34.2、39.3）。受け取った不正な応答（P0-14）は `MAY_BE_BILLED`（既存の型）。明示の拒否（P0-15）は UNDECIDED（P-3、A-P4）。台帳だけ・呼び出しの無い場面は NOT_APPLICABLE。
- 試験に加えた規則（E 4.1 から試験の中に独立に書いた）：`NOT_BILLABLE` なら予約は保留0の状態で hold 0。`MAY_BE_BILLED`（完了以外）なら保留0の状態でなく hold は正。UNDECIDED なら `RELEASED` でも 0 でもなく、保留の解放を禁止。`FAILED_DEFINITE` は BillingScheme が無ければ課金・予約・保留が UNDECIDED、合成の BillingScheme があれば3つとも SYNTHETIC で、条件どおりの値。

**P0-05 の明確化**（4つの問いを分けた）

1. 有効化の失敗：a-5 は `ABORTED_BEFORE_DISPATCH`、実行しない（E 38.1、確定）。
2. 予約の扱い：res-5 は失敗の時点で `ID_ALLOCATED`・hold 0。**その後**の状態は書かれていない（GAP-FAILED-ACTIVATION-DISPOSITION）。予約の状態の値は「失敗の時点の状態」であり、扱いの決定ではないと出所に書いた。
3. ID の生涯：res-5 は UNIQUE で a-5 に結ばれ、他の Attempt に使わない（E 38.3、確定。`REUSE_RESERVATION_ID` を禁止に加えた）。E 38.3 が `VOID` にするのは承認されない ID だけで、a-5 は承認済みなので期限は未決（GAP-ID-EXPIRY を加えた）。
4. 別の Attempt の認可：新しい Attempt・新しい `reservation_id`・新しい承認だけ（E 38.3）、自動ではない。次に許すものを `NEW_ATTEMPT_NEW_RESERVATION_ID_NEW_APPROVAL` に分けた。Run が続くかは UNDECIDED のまま。

**数**：場面 30 → **32**（P0-31・P0-32 を末尾に加え、番号は変えない）。F の参照は 19/22（F-19・F-20・F-21 は参照なし、W35 と同じ）、T の参照は 9/14（T3A-07・08・09・13・14 は触れない、W35 と同じ）。網羅は主張しない。どの値も実行時の振る舞いの主張ではない（実装は無い）。P0 の試験は 249 → 331（構造の検査であり、実装の振る舞いの試験ではない）。

## 8. 残る OBS・GAP

- W35 の P0 の文書 5 章の OBS と GAP はすべて残る（OBS-1 は「予約の解放（W22 7 の確定）は決まっている」とした部分だけを W37 で訂正：P0 の文書 10 章）。
- 加えた GAP：**GAP-FAILED-DEFINITE-BILLING**（送る前の失敗が課金されうるかを述べる承認された BillingScheme が無い）。
- OBS-W37-1：P0-32 の Run の続き方（保留が照合を待つ間）は書かれていない。
- OBS-W37-2：`NEW_ATTEMPT_WITH_NEW_AUTHORIZATION`（W22 4.3・7）と `NEW_ATTEMPT_NEW_RESERVATION_ID_NEW_APPROVAL`（E 38.3）の関係（後者は前者の特別の場合か）は、P2 の設計で確かめる。
- 公開の側（WP2-15）の残る限界は 5 章と 12 章。

## 9. P1 の準備と前提（W37-G）

`docs/design/phase-2/prototypes/W37_PHASE_3A_P1_READINESS.md`（DRAFT、文書だけ）。項目：予約の識別と Attempt の結び付け、条件付きの追記、冪等性、同時の残高の計算、費用の分からない保留、解放と確定の制約、承認と取り消しとの対応、不明の後の自動の再試行の禁止、残るオーナーの判断と提供者の振る舞い。前提（提案）：Phase 2 の完了と 3A の開始の正式な承認、W24〜W29 の仮の独立の審査の完了、P0 の表の独立の審査、D5 の承認、5つの軸（送信の結果・Attempt・課金の可能性・予約・保留）を分ける型の確認、合成の XTU とプロセスの中の偽の台帳だけで試すこと。**P1 は実装していない。Phase 3A を始めたとも承認されたとも言わない。**

## 10. 変えた file と範囲の確かめ

| file | 変更 | 最終の sha256 |
|---|---|---|
| `tests/prototypes/wp2_15/model.py` | 得点の型の門、`_present`、`config_digest` の書式、`_publishable_body`、`PublicationError`、`published_problems` | `f27fa4c5269395d7053cae4025c2aa8711b2b7506e364d87d7e8d37fffb37d54` |
| `tests/prototypes/wp2_15/integrity.py` | `_form`・`_differs` で厳密な型を比べる | `7952cc074ef016e829aa53e9f533454e3847b2562fcee6ae9cc1108e786fe011` |
| `tests/prototypes/wp2_15/test_w37_wp2_15_corrections.py` | 新しい試験（136） | `d447935aa1e7727386039cd6057134de9686369225af27d5dbdf078df628f304` |
| `tests/prototypes/phase3a_p0/w35_p0_scenarios.json` | 課金の可能性の欄、P0-05・P0-09、P0-31・P0-32 | `b14a192a62499de5eed9995e38d2283da6a278eb828fb7170118f4fd64399372` |
| `tests/prototypes/phase3a_p0/test_w35_phase3a_p0_expected_values.py` | W37-D の規則と手の表 | `876f75db8d2f8936d68d833560de9d242c7f2a6c84b54f2bdebaf17e491b47da` |
| `docs/reviews/W37_W36_PUBLICATION_AND_P0_CORRECTIONS.md` | この文書（新） | — |
| `docs/design/phase-2/prototypes/W37_PHASE_3A_P1_READINESS.md` | P1 の準備（新、DRAFT） | — |
| `docs/design/phase-2/prototypes/W35_PHASE_3A_P0_EXPECTED_VALUES.md` | 10 章を追記、訂正した行に印（W35 の値は残す） | — |
| `docs/design/phase-2/prototypes/W35_W34_PUBLICATION_INTEGRITY_CORRECTIONS.md` | 17 章を追記（行列の拡張への指し示し） | — |
| `docs/design/phase-2/prototypes/W29_WP2_15_INTEGRATED_DEMONSTRATION.md` | 17 章を追記 | — |
| `docs/design/phase-2/prototypes/W24_W29_FUNCTIONALITY_MAPPING.md` | 冒頭の注、表の1行、4.4 を追記 | — |

**範囲の確かめ**：`git diff --stat 8bd5d15 HEAD -- src pyproject.toml uv.lock .github STATUS.md tests/prototypes/wp2_09 … wp2_14 tests/prototypes/wp2_15/{accounting,demo,orchestrator,render,scenarios,stages}.py docs/decisions` は空。W24〜W28 の実装と既存の回帰の試験、D95/D96 の対象、他の branch、正式の受入の Gate は変えていない。生産のソースコード（`src`）は変えていない。

## 11. 実演の hash と再現性

| 出力 | sha256（`PYTHONHASHSEED` 0・3・99 で同じ） | W35 との差 |
|---|---|---|
| `python -m prototypes.wp2_15.demo --json` | `c941ff397a342b5c7304772f293b1ce1ede79a7c652350238fce703a9d60c79b` | 同じ |
| `python -m prototypes.wp2_15.demo`（文） | `53b759d02a460d8adb8b292d4b5d0dded99ae50ee513ccb8717b31b4706d8982` | 同じ |

- **意図した差は無い**。W37 は正当な結果を変えない訂正なので、公開の契約の文（`PUBLICATION_CONTRACT`）も変えず、出力は W35 と1バイトも違わない。新しい hash は無い。
- 11 の要求と 12 の表示の場面は保った。12 の場面の再現の digest（W35 の文書 12 章の値）は試験が手の表で確かめる（例：`complete_successful_run` は `sha256:2f0f34f69b4fb0be5ef729e4ad39fef89e7050a0775f660b808ba447f67480e2`、`substituted_record_rejected` は `sha256:754efeb00b19b9a29439eb5352f132fa94bb3dfbb968c0917ff454be5699a750`）。

## 12. 残る危険と、独立の審査に求めること

**残る危険**

- 公開の検証は作り直しの関数を orchestrator と共有する。共通の誤りは検出できない（手の表で一部を補う）。
- 要求は信頼の根。一貫した書き換え、withheld の digest の置き換え（母集団の中）は検出できない。認証は無い。
- M2 と M4 の変異は、それぞれ1つの試験だけが検出する（理由は 4.1）。
- 最終の JSON の検査は鍵の名で型を決める。新しい欄を加える時は一覧（`PUBLISHED_BOOL_KEYS`・`PUBLISHED_FLOAT_PATHS`・`PUBLISHED_COUNT_KEYS`・`PUBLISHED_COUNT_MAPS`）を更新しないと、正当な結果が拒まれる（安全の側に倒れる）。
- P0 の課金の可能性の値は、作り手が E から導いた。同じ作り手の誤り（W36-04 の種類）を避けるには独立の審査が要る。
- P0 のデータの file 名は `w35_` のまま（W37 の訂正を含む）。

**W38 の独立の審査に求めること（提案）**

1. 公開の入口を全部挙げ、迂回できる経路（`object.__setattr__`、別の写し方）が無いかを確かめる。
2. 最終の JSON の型の一覧が報告の全ての欄を正しく分けているか。
3. 行列（6 章）の各行を、差し替えの試験で独立に確かめる。
4. P0 の 32 の場面の課金の可能性の値を E 4.1・4.2・34・38・39 から独立に導き直す。
5. P1 の準備の文書の確定・案・未決の区分を W22 と E で確かめる。

## 13. 費用の確認

**$0。** 実 API の呼び出し、有料の操作、ネットワークへの接続、鍵や認証情報の読み書き、特権・E-5・E-6 の実行、holdout への接続、外への配備は無い。実演と試験は合成の XTU と手で書いた fixture だけ。商用のマーケットプレイスや事業の自動化の機能は作っていない。

## 最終の状態の記述

- E-5 は、既存の範囲の中でだけ受け入れられたまま。
- E-6 は未受入。SG-1 は未受入。
- Phase 2 は 9/15 のまま。
- Phase 3A の正式な実装は認められていない。
- W24〜W29 の仮の独立の審査は開いたまま。
- **W37 の完了は、W38 の独立の審査の準備ができたという意味であり、独立の受入ではない。**
