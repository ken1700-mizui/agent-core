# D79-F：D79 の残りの訂正（B のみ）

> 文書の状態：**DRAFT**（訂正の記録。独立の受入ではない）　作成：2026-12-03
>
> 対象：D79 の予備審査（A は PASS、B は CONDITIONAL_PASS。HIGH 0、MEDIUM 0、LOW 1（必須））。E-5 は受入済みのまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。

## 1. 起点と担当

| 項目 | 値 |
|---|---|
| B の起点 | `dev/weekend-e6-development` @ `5b2a2f097a5bdcd8c4e04f4edb58f904206695f2`（リモートと一致を確認） |
| A | `impl/phase-2-evaluation` @ `04799c3559d6f6205f3039740b0021c2f491d704`（変更しない） |
| 参照 | `39d929f7906b9afecfac653718cd5003ff2886f4`（変更しない） |
| 結果 | B のローカルのコミット 1 つ（実装と文書）。push・merge はしていない |
| 担当 | オーナーの指示（D79-F）により、D79 の審査者（Claude Code B）が実装した。**この訂正は審査者自身の作業なので、D79 の審査者はこれを受け入れない。D80 の独立の審査が要る** |

## 2. D79-01（LOW、必須）：元の失敗の情報を保つ

- 場所：`tests/support/e6_coordinator.py` の `_run_one`、収集の後の finalization の経路。
- 根本原因：
  - `collect_case_execution` は、drive の**前**の失敗（例：fault の適用の失敗）を捕まえて、problems に入れ、普通に戻る。そのため、動的な操作の finalization（`flush`）は drive の中では走らず、収集の後に `_run_one` で走る。
  - D78 では、この `flush()` がどの例外の扱いの中にもなかった。そこで finalization も失敗すると、その例外が `_run_one` から出て、収集の結果（元の失敗を含む problems）を捨てた。報告には二次の失敗だけが残った。
- 訂正：
  - 収集の後の `flush()` の失敗（`Exception`）は捕まえて、収集の problems の**後に別の項目**として記録する：「the dynamic operation's finalization failed: <型>: <文>」。元の失敗の項目は変えずに先頭に残る。
  - 単回は変えていない。`flush` は `holder["flushed"]` で一度だけ試み、認可を最初に閉じる。drive が走った経路では、収集の後の `flush()` は何もしない。
  - fail-closed は変えていない。操作が観測されなければ、収集は不完全（`execution=None`、「the dynamic operation … was not observed」）。seal の `unobserved` に残り、受入は FAIL（「reserved invocations were never observed」）。
  - 後片付けは変えていない。走行の finish は一度だけ走り、世界（P1 の journal を含む）を解放する。
- 範囲：`_run_one` の 1 か所だけ。他の設計は変えていない。

## 3. 加えた回帰テスト

`tests/unit/test_d79f_b_predrive.py`（3 件、合成の FC-08 の単独の走行）。drive の前の失敗は FC-08 の fault adapter の `apply` の失敗。finalization の失敗は、作られた receipt の解決（この経路では finalization の中でだけ呼ばれる）の失敗。

| テスト | 確認すること |
|---|---|
| `test_d79_01_valid_run_finalizes_the_operation_once` | 有効な走行は PASS。操作の認可の close は 1 回、finish は 1 回、未観測なし、認可は閉じ、接続は残らない |
| `test_d79_01_a_pre_drive_failure_alone_is_reported_and_finalized_once` | 単一の失敗。先頭の理由が元の失敗と一致し、finalization の失敗の項目はない。PASS にならない。close 1 回、解決 1 回、finish 1 回、接続は残らない |
| `test_d79_01_pre_drive_and_finalization_failures_are_both_kept_separately` | 組み合わせの失敗（D79-01 の反例）。元の失敗が先頭に変わらずに残り、二次の失敗が別の項目として後に残る。「not observed」、受入は FAIL、seal の `unobserved` は `inv-s-fc08`。close 1 回、解決 1 回、finish 1 回、認可は閉じ、接続は残らない |

訂正の前：3 件のうち、組み合わせの 1 件が失敗した（理由は `['RuntimeError: synthetic: the created receipt could not be resolved']` だけ）。他の 2 件は通過した。訂正の後：3 件とも通過。

## 4. finalization の順序の契約（提案、D80 の確認を待つ）

- 今の証拠の形式での**提案の明示の契約**として、次の順序を保つ：final の P1 outcome は、それに対応する最終の読み取りの完了の記録（`final_reading` の lifecycle）の**前**に記録される。今の生成側（`_finalize`）は、常にこの順で記録する。
- これは **D78 で加えた設計上の判断**（D77-01 の訂正の 3 番目の規則）であり、承認された契約（D76、D75C-05：最終の読み取りが finalization の中にあること）には明記されていなかった。**D80 で確認を受けるまで、提案のまま**とする。
- 保つ要求：時刻の包含（最終の読み取りと final の outcome は `[finalization.started_ns, completed_ns]` の中、finalization はすべての case・judged の終わりの後に始まる）と、認証された記録の順序（`seq`：すべての case・judged の記録の後、finalization の完了の記録の前）。D79-F ではこの検査（`e6_lifecycle._finalization_order`）を変えていない。

## 5. 実行したコマンドと結果

環境：既存の、ロックされた Python 3.12 の環境（Python 3.12.3、実効 UID 0、uv 0.11.32、pytest 9.2.0、pydantic 2.14.4）。`uv lock --check --offline`：Resolved 23 packages。`uv sync --locked --offline --check`：Would make no changes。

実行の前に、選んだ 5 ファイルが存在して空でないこと、`--strict-markers` と `filterwarnings = ["error"]` が有効なことを確かめた。

共通の引数：`uv run --locked --offline python -B -m pytest -q -p no:cacheprovider -m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning -rfEs`

| 対象 | 結果 |
|---|---|
| 訂正の前：`test_d79f_b_predrive.py` | 1 failed、2 passed |
| 訂正の後：`test_d79f_b_predrive.py`、`test_d78_b_corrections.py`、`test_d78_a_shared.py`、`test_d76_b_corrections.py`、`test_d76_a_shared.py` | 93 passed |

静的な検査（変えたファイル）：`ruff check`、`ruff format --check`、`mypy` は合格。ディレクトリ全体と全体の試験は実行していない。警告は抑えていない。

## 6. 後片付けの確認

- 回帰テストは `support.sqlite_tracking`（強い参照で接続を持ち、`select 1` で直接判定する）で、接続が残らないことを確かめる。
- これとは別に、scratchpad にだけ置いた、コミットしない診断用のプラグインで、上の 5 ファイルの各テストの後に開いている接続を数えた：**0 件**。
- 認可は、どの場合も走行の後に閉じている（`monitor.active is None`）。

## 7. 延期した要求と、別に追跡する項目

- **DR-1**（証拠の照合と利用の一貫性、verification-to-use）：**未解決**。実の authority の有効化と、正式の E-6 の受入を阻む。D79-F では実装していない（`D78_D77_CORRECTIONS.md` 6 章）。
- **DR-2**（DIAG-01 の再配置の隙）：**未解決**。正式の E-6 の受入を阻む。D79-F では実装していない（同 6 章）。
- **HT-SQL-1**（古いテストの SQLite の後片付け。E-6 とは別）：E-6 と関係のない古いテスト（`test_b1a_record_and_binding.py`、`test_d30_02_trial_slots.py`、`test_journal_identity.py`、`test_p2_capacity.py`、`test_p6_synthetic_only.py`、`test_p7_rebuild_builder.py`）に、閉じていない接続があると開発者が申告した（D78 5 章）。D79 と D79-F では実行も確認もしていない。E-6 の受入の条件とは分けて追跡する。Python 3.13 への移行の前に解消する。

**独立の PASS は宣言しない**。
