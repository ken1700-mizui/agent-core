# D26：E-5 の実行の前の最終の修正

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-28　承認：D26
> **GitHub Actions は実行していない。** 製品のコード（Deadline Supervisor を含む）と、E-5 の 39 件の合格の基準は変えていない。E-5 の成功は SG-1 の合格ではない。SG-1 の合格、Phase 2 の正式な完了は宣言しない。

## 1. 公開のログの修正

`sandbox-e5` のジョブの全経路を確かめた。公開のログと Job Summary に出るのは、固定の文、手順の名前、終了の状態、件数、固定の符号だけにした。

| 経路 | 以前 | D26 |
|---|---|---|
| 承認の SHA の確認 | SHA（固定の形）を表示 | 変えていない |
| setup（`setup_host.sh`） | ホストの事実、利用者、`systemctl status`（DS の journal を含む）を `tee` で表示。失敗の文に命令の出力（イメージの ID など）を入れていた | 最初の確認の後、すべての出力を `e5-raw/setup.log` に送る（`exec`）。公開は固定の手順の名前（`host-facts`、`users`、`code`、`os-layout`、`docker`、`supervisor`、`done`）と、失敗の時の「`FAILED at step <名前> (exit <番号>)`」だけ。失敗の文は固定（変数を入れない） |
| 試験 | `tail -n 80 pytest.log` で未検査のログを表示 | **削除**。終了の状態だけを表示 |
| 証拠の収集（`collect_evidence.sh`） | 一部の命令のエラーが公開のログに出る可能性 | 最初の確認の後、すべての出力を `collect-errors.log`（raw）に送る。公開は件数（`collected=N failed=M`）だけ |
| 判定（`check_results.py`） | `verdict.txt`（試験の名前、pytest のログの行、例外の文を含みうる）を表示し Job Summary にも書いた | 公開の要約（`verdict-public.txt`）だけ：固定の鍵、固定の値（成否、A1 などの区分）、件数、固定の問題の符号。詳細は `verdict.json`（raw。検査の後に公開）。エラーの出力は `checker-errors.log`（raw）。台本の失敗は固定の文と例外の class の名前だけ |
| staging（`stage_artifacts.py`） | 拒否の文にファイルの名前を含めていた | 件数と固定の規則の名前だけ。例外は class の名前だけ。名前に秘密に似たものや安全でない文字があれば、名前を出さずに拒否 |
| 完全さの確認 | — | 固定の文と、必須の項目の名前（workflow の固定の一覧）と固定の理由の符号だけ |

`e5-raw` と `e5-publish` の分離は保った。**検査は秘密の完全な検出を保証しない**（`manifest.json` にも記した）。

## 2. 証拠の収集の成功の判定の修正

| 要件 | 実装 |
|---|---|
| 収集の命令の終了の状態の確認 | `tools/e5/evidence_lib.sh` の `ev_collect`：終了の状態が 0 でなければ `failed exit-<n>`。命令のエラーの出力は項目の file に入れず `collect-errors.log` に入れる（以前は `2>&1` で項目の file に入り、空でないので成功と扱われうた） |
| 存在だけで成功としない | 0 で終わっても空なら `failed empty`。写しの元がなければ `failed absent` |
| 必須の項目の形式と内容の検証 | `stage_artifacts.py` の `VALIDATORS`：JUnit（testcase がある）、終了の状態（整数）、判定（`success` と `problem_codes`）、収集の状態（3 欄、`collected` か `failed`）、runner の事実（決まった行）、DS の unit とプロセス（決まった鍵）、cgroup の木（3 欄）、DS の記録の事象（各行に `seq` と `event`）、A1 の probe の事実、配置、独立の停止（`deadline_check`）、異常終了（`stopped_by`） |
| 失敗・欠損・解析不能を成功に含めない | `missing`（ない）、`invalid`（`collection-failed:<理由>`、`no-collection-status`、`invalid-format-or-content`）。どれかがあれば `evidence_complete: false` |
| `collection-status.tsv` と `manifest.json` の整合 | 証拠の項目は、収集の状態が `collected` で、file があり、形式と内容が正しい時だけ有効。状態が `failed` なら file があっても無効。状態の記録がなければ無効 |
| 検査の後の成果物のハッシュと内容の対応 | 書いた後に `e5-publish` を読み返し、manifest の SHA-256 と比べる（違えば何も公開しない）。`--check-complete` も、各 file の SHA-256、欠け、manifest にない file を確かめる |
| 必須の証拠の不足で CI を失敗 | 最後の手順（`--check-complete`、`if: always()`）が失敗にする |

**3つの結果を区別する：**
- **公開できる（publishable）**：staging が通った。検査済みの診断の情報で、E-5 の合格を意味しない。
- **証拠が完全（evidence_complete）**：必須の証拠がそろい、収集に成功し、形式と内容が正しい。
- **E-5 の合格**：`check_results.py` の判定（39 件すべての成功など。基準は変えていない）。

秘密の検査と公開の拒否の条件は弱めていない（拒否の理由に、秘密に似たファイルの名前を加えた）。

## 3. 追加した回帰の試験

`tests/unit/test_e5_d26_public_output.py`（17 件）。実際の秘密は使わない（秘密に似た文字列は実行の時に組み立てる）。

- workflow：raw のログや証拠を表示しない、Job Summary は承認の SHA と公開の要約だけ、判定のエラーの出力は raw。
- setup：最初の確認の後はすべて raw、失敗の文は固定、`tee` なし。
- 証拠の収集：公開は件数だけ。`evidence_lib.sh` を無害な命令で動かし、成功、途中まで書いて失敗、空、写しの元なし、を区別すること、エラーの出力が項目に入らないこと。
- 判定：ログと JUnit に秘密に似た文字列、path、試験の名前を入れても、公開の要約に出ない。固定の符号だけ。台本の失敗は固定の文と class の名前だけで、Traceback を出さない。
- staging：完全で正しい証拠は publishable かつ complete。収集の失敗、壊れた JSON、鍵の欠けた runner の事実、整数でない終了の状態、状態の記録のない項目は、publishable だが complete でない。公開の後の改変と、manifest にない file を完全さの確認が見つける。秘密に似た名前と安全でない名前は、名前を出さずに何も公開しない。staging の失敗は例外の class の名前だけ。

既存の試験の変更：`test_e5_result_checker.py` の1件（台本の異常終了で `Traceback` が出ることを確かめていた。D26 の要件に合わせ、固定の文が出て Traceback が出ないことを確かめる形にした）。削除・無効化はない。

## 4. 品質の検査

製品のコードの変更はない（`src/`、`deploy/`、e5 の試験と固定の一覧は不変）。失敗は0件。

| 区分 | 結果 |
|---|---|
| 変更の箇所の回帰の試験（D26 17、D25 9、判定 23、CI の定義 10、配置 7） | すべて成功 |
| 8種類の検査（秘密の走査、lock、sync、ruff、format、mypy、import-linter（10 の契約）、pytest） | すべて成功。pytest 2867 passed（sandbox 56、simulation 34、e5 39 は選ばれない） |
| sandbox と特権 | 62 passed |
| 既存の試験の維持 | 全体 2996 件（2979 ＋ 17）。削除・無効化なし |
| E-5 の固定の 39 件 | 不変（`tools/e5/expected_e5_tests.txt` と収集の一致の試験が成功） |
| CI の失敗の判定の回帰 | 成功（判定の手順の台本を `bash -e` で 0・1・2 の終了の状態で動かす試験、`checks` のジョブのハッシュの試験） |

全試験の連続2回は、製品のコードの変更がないため、承認のとおり行っていない（D25 の `ab55444` で連続2回とも成功）。

## 5. 未実行の試験

e5 の 39 件（E5_NOT_RUN：適合しない環境）。適合する実環境で一度も実行していない試験を含む。

## 6. 残っている問題（承認の範囲の外。記録だけ）

| # | 内容 | 扱い |
|---|---|---|
| 1 | 既存の `checks` のジョブは、通常の試験の出力（pytest の全体）を公開のログに出す。合成のデータと公開のリポジトリの試験だけで、E-5 の raw の情報は含まないが、D26 の「未検査のログを出さない」の考え方とは揃っていない | `checks` は変えない（D22〜D26）。次の CI の見直しの時の候補 |
| 2 | `secret scan`、uv の導入の手順は、公開のリポジトリの内容とパッケージの情報を表示する | raw の情報ではない。変えていない |
| 3 | 公開する成果物の `collect-errors.log`、`setup.log`、`pytest.log` は、検査を通っても、秘密でない環境の詳細を含みうる | 検査は完全でない（主張しない）。必要なら次回、公開の対象から外すかを判断する |
| 4 | `upload-artifact` が自分の記録に file の件数と名前を出すか（debug の時）は確かめていない | 公開するのは検査済みの、安全な名前の file だけ |

## 7. E-5 の2回目の実行の承認の案

最終の報告に、このコミットの後の HEAD を書く。
