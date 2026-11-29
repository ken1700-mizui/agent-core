# D32：D31 の残る条件の修正と E-5 の拡張の準備

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-29　承認：D32
> **修正と実行の準備だけです。** GitHub Actions、E-6、外部の VM は使っていません。D30 の5件の解消は、Codex の再審査がまだ確かめていません。この文書は修正の内容と開発の環境の試験の結果を記録します。
> E-5 の 39 件の成功（run `46190511330`、`41d05e0`）は、修正の後のコードの証拠ではありません。過去の E-5 の結果は書き換えていません。**新しい 41 件は、実環境では未実行です。**

## 1. 開始の状態

開始の HEAD `7fdc7b8` は、リモートの `impl/phase-2-evaluation` と一致しました。作業ツリーに変更はありませんでした。`main` は `d0b8635`、Phase 1 は `cfb31bf` で、どちらも一致しました。既存の試験は 3 102 件です。

## 2. D30-01 の残る条件の修正（commit `1bec442`）

対象は `src/agent_core_supervisor/supervisor.py` の `_health()` です。停止を要求して確認していない状態（KILL_REQUESTED）がある間は、health を UNCONFIRMED_STOP にし、新しい reserve・register・confirm_start を拒否します。

| 項目 | 変更の前（D31） | 変更の後（D32） |
|---|---|---|
| 予約の親の KILL_REQUESTED（kill の失敗、kill は書けたがプロセスが残る、populated を読めない） | health OK（`confirm_ms` の 2 000 ms の間、受け付けた） | 最初の周期から拒否 |
| 登録済みの対象の KILL_REQUESTED | health OK | 拒否（整合を取った） |
| KILL_UNCONFIRMED | 拒否 | 変えない（状態の区別を保つ。`status.unconfirmed` は KILL_UNCONFIRMED だけを数える） |
| `confirm_ms` | 停止の確認の期限。受付の猶予にもなっていた | 停止の確認の期限だけ |
| 拒否の解除 | KILL_UNCONFIRMED の解消の時 | 停止の確認（KILLED：読み取りに成功し、プロセスがない）の時だけ。再起動や正常な周期だけでは解除しない |
| 空の親の削除待ち | `cleanup_pending`、受付は続ける | 変えない（停止の未確認と区別する） |

- **変更の理由：** 停止の要求から確認までの間に新しい作業を受けると、止まっていないプロセスがある間に新しい実行が始まりえます（D32 のオーナーの判定）。
- **期待値を変えた既存の試験（D32 で承認）：** `test_d30_01_reservation_kill.py::test_1_a_kill_that_cannot_be_written_becomes_unconfirmed`。
  - 変更の前：最初の周期の後の health を OK と期待していました。
  - 変更の後：UNCONFIRMED_STOP と期待します。

  ほかの既存の試験は、変えずに成功しました。
- **変えていないもの：** A1 の方式、権限の分離、期限、費用の保留。設計の記録は `DEADLINE_SUPERVISOR_DESIGN.md` の 14.1 にあります。

## 3. 停止の確認の期間の受付の拒否の試験（`tests/unit/test_d32_stop_window.py`、7 件）

| 試験 | 確かめること | 結果 |
|---|---|---|
| `test_new_work_is_refused_from_the_first_cycle_to_1999_ms`（kill の失敗、kill の効果なし、populated を読めない、の 3 件） | 異常を見つけた最初の周期、1 999 ms の時点、2 000 ms の後（KILL_UNCONFIRMED）の、どの時点でも reserve・register・confirm_start のすべてを拒否する。1 999 ms の時点で状態は KILL_REQUESTED のまま（区別を保つ） | 成功 |
| `test_only_a_confirmation_gives_new_work_back` | 正常な周期を 3 回まわしても拒否する。KILLED の後だけ受け付ける | 成功 |
| `test_a_restart_during_the_window_keeps_the_refusal` | 期間の途中で再起動しても、復元した KILL_REQUESTED で拒否する | 成功 |
| `test_a_registered_targets_requested_stop_refuses_new_work_until_confirmed` | 登録済みの対象も、期限の停止の要求から確認まで拒否する（`unconfirmed` は 0 のまま） | 成功 |
| `test_an_empty_parent_waiting_for_removal_refuses_nothing` | 空の親の削除の失敗は、受付を止めない | 成功 |

D31 のコードでは、この 7 件のうち 6 件が失敗することを確かめました。残る 1 件は空の親の場合で、意図どおり変わりません。

## 4. 39 件から 41 件への対応表（commit `2084a91`）

| 旧（39 件） | 新（41 件） |
|---|---|
| 39 件すべて | そのまま（名前とファイルは変えない。旧の 39 件の SHA-256 で照合する試験あり） |
| D31 の候補 `test_e5_candidate_supervisor_crash.py::test_e5_candidate_the_supervisors_main_process_alone_crashes_with_a_running_container`（固定の一覧の外） | `test_e5_supervisor_crash_cases.py::test_supervised_docker_the_main_process_alone_crashes_with_a_running_container`（A） |
| D31 の候補 `test_e5_candidate_supervisor_crash.py::test_e5_candidate_an_explicit_kill_of_the_whole_unit_with_a_running_container`（固定の一覧の外） | `test_e5_supervisor_crash_cases.py::test_supervised_docker_an_explicit_kill_of_the_whole_unit_with_a_running_container`（B） |

- **名前の変更：** 試験の中身は変えず、名前を `test_supervised_docker_` で始めました。Supervisor 付きの Docker の判定（`check_results.py` の `SUPERVISED`）に含めるためです（6 件から 8 件）。
- **区分：** 印は `e5` です。`e5_candidate` の区分は使う試験がなくなったので、`conftest.py` と `pyproject.toml` から取り除きました。
- **固定の一覧：** `tools/e5/expected_e5_tests.txt` は 41 件です。`-m e5` で集めた試験と一覧の一致を、既存の試験（`test_the_expected_list_is_exactly_the_e5_tests_of_this_commit`）で確かめました。
- **失敗の扱い：** 新しい 2 件のどちらかが失敗、skip、エラー、未実行の場合、全体は失敗し、Supervisor 付きの Docker は NOT_ACHIEVED になります（`test_d32_e5_41.py`、8 通りの組み合わせ）。
- **停止の原因：** 時刻の近さでは決めません。
  - 新しい 2 件は `judge_crash` で決めます。
  - 従来の unit 全体の停止の試験（`test_supervised_docker_a_supervisor_crash_never_leaves_it_unsupervised`）の `stopped_by` も、時刻の窓をやめ、journal と記録の証拠で決めます（`e5_judge.crash_stop_cause`）。この試験の合否の条件は変えていません。
  - この試験は unit 全体を止めるので、主プロセスだけの異常終了の証拠にはしません（試験の説明に明記）。

## 5. 必須の証拠の 19 項目

| # | 項目 | 区分 |
|---|---|---|
| 1 | `e5.xml` | 従来 |
| 2 | `pytest.log` | 従来 |
| 3 | `pytest-exit-code` | 従来 |
| 4 | `verdict.json` | 従来 |
| 5 | `evidence/runner.txt` | 従来 |
| 6 | `evidence/supervisor-unit.txt` | 従来 |
| 7 | `evidence/supervisor-process.txt` | 従来 |
| 8 | `evidence/supervisor-cgroup-tree.tsv` | 従来 |
| 9 | `evidence/supervisor-record-events.jsonl` | 従来 |
| 10 | `evidence/a1-ready.json` | 従来 |
| 11 | `evidence/a1-result.json` | 従来 |
| 12 | `evidence/placement.json` | 従来 |
| 13 | `evidence/independent_stop.json` | 従来 |
| 14 | `evidence/supervisor_crash.json` | 従来 |
| 15 | `evidence/collection-status.tsv` | 従来 |
| 16 | `evidence/ds_restart.json` | **D32 で追加**（形式：`verdict`、`events`） |
| 17 | `evidence/natural_exit.json` | **D32 で追加**（形式：`verdict`、`state`） |
| 18 | `evidence/supervisor_crash_main.json` | **D32 で追加**（形式：`verdict`、`journal_unit_lines`、`clocks_at_kill`） |
| 19 | `evidence/supervisor_crash_unit.json` | **D32 で追加**（形式：同上） |

- **整合：** 収集（`collect_evidence.sh` の写しの一覧に 18・19 を追加。16・17 は D28 から）、形式の検査（`stage_artifacts.py` の `VALIDATORS` に 18・19 を追加）、CI の必須の条件（`ci.yml` の staging の手順の `--required` に 16〜19 を追加）を揃えました。
- **変えていないもの：** manifest、公開の後のハッシュの照合、秘密情報の走査、D25・D26 の公開の制限。
- **workflow の変更：** `sandbox-e5` の staging の手順の `--required` の 4 項目だけです。`checks` のジョブは同じです（ハッシュを照合する既存の試験が成功）。
- **完全さと安全の条件の区別：** 証拠の完全さ（`evidence_complete`）は、形式が正しく集まったことだけを表します。安全の条件を満たしたかは、証拠の中の `verdict` と試験の結果で決まります。判定が失敗の証拠も、形式が正しければ完全と数えます（`test_d32_e5_41.py`）。
- **回帰の試験：** 必須の項目の欠損と、形式の誤り（`verdict` なし）は、それぞれ `missing` と `invalid` になり、完全ではなくなります（4 項目それぞれ）。

## 6. D30 の原文と 388 件

- **D30 の原文：** D32 の指示文に「別途渡す」とありますが、指示文にもリポジトリにもありません。この session では**受領していません**。保存も、`E6_EXECUTION_PLAN_DRAFT.md` との照合もしていません（**未照合**）。要約だけで照合が完了したとはしません。
- **388 件の一覧：** **受領していません。未照合**です。

## 7. 品質の検査の結果

### 7.1 8 種類の検査（commit `2084a91`）

**すべて成功しました。** 内訳：

- 秘密情報の走査
- `uv lock`（変更なし）、`uv sync`（変更なし）
- ruff check、ruff format（293 ファイル）、mypy（293 ファイル）
- import-linter（10 の契約）
- pytest：2 996 成功、131 は対象外（sandbox 56、simulation 34、e5 41）

`checks` のジョブの定義は変えていません（ハッシュの照合の試験が成功）。

### 7.2 試験の組み合わせ（commit `2084a91`）

| # | 組み合わせ | 結果 |
|---|---|---|
| A | 一般の利用者（`nobody` の所有する clone）、`-m "not privileged"` | **2 989 成功**、138 は対象外 |
| B | root、特権の試験 | **7 成功** |
| C | root、Sandbox の開発用の試験（Docker あり） | **56 成功** |
| D | simulation | **34 成功** |
| E | ネットワークの遮断（`unshare -n`）、既定の試験 | **2 996 成功** |
| F | ネットワークの遮断、Sandbox | **56 成功** |
| G | 実行できる全試験（1 回目） | **3 086 成功**、41 は対象外（e5：適合するホストでない） |
| H | 実行できる全試験（2 回目） | **3 086 成功**、同上 |
| I | Journal v3・v4 の互換 | **103 成功** |
| J | 予算と Recovery | **115 成功** |

- **失敗は 0 件です。**
- CI の失敗の判定と成果物の公開の拒否の回帰（`test_e5_result_checker.py`、`test_e5_d25_artifacts.py`、`test_e5_d26_public_output.py`、`test_ci_e5_definition.py`、`test_e5_d28_evidence.py`、`test_d32_e5_41.py`）は、A・E・G・H に含まれ、成功しました。
- **中断した 1 回目の組み合わせ（記録として残す）：** 1 回目は、A（2 989 成功）と B（7 成功）の後、C で 10 件が失敗し、36 件がエラーになりました。原因は、この環境の Docker の daemon が止まっていたことです。daemon の最後の記録は前日の 23:34 で、組み合わせの開始より前です。
  - daemon を起動し直すと、Sandbox の 56 件はすべて成功しました。
  - その後、組み合わせの全体を最初からやり直しました（上の表）。
  - 製品のコードの不具合ではありません。
- D28 の CLI の時間切れは再発していません。
- **未実行：**
  - 実環境の E-5 の 41 件（この環境は適合するホストではありません。GitHub Actions は実行していません）
  - 別の UID の P1・P2 による inbox の受け渡し

## 8. 試験の総数と増減

| 区分 | 件数 |
|---|---|
| 開始（D31 の後） | 3 102 |
| 追加：`test_d32_stop_window.py` | 7 |
| 追加：`test_d32_e5_41.py` | 18 |
| 候補の 2 件の移動（`e5_candidate` から `e5`、名前の変更） | 0（増減なし） |
| 削除・無効化 | 0 |
| **合計** | **3 127**（e5 は 41 件） |

既存の試験の期待値の変更は 1 件（2 章）です。

## 9. E-5 の 4 回目の実行の承認の案（D33 案）

- **ブランチ：** `impl/phase-2-evaluation`。
- **workflow の SHA と対象の SHA：** どちらも同じ commit にします。この報告を含むリモートの HEAD で、正確な値は最終の報告に記します。
  - 最後の製品・試験・workflow の変更は `2084a91` です。その後の commit は文書だけです。
  - 入力の `e5_sha` と `e5_workflow_sha` に、その値を指定します。
- **試験：** 固定の 41 件（`tools/e5/expected_e5_tests.txt`）。
- **合格の基準：** 41 件すべての成功です（失敗、skip、未実行は全体の失敗）。D22〜D32 の判定のまま、変えません。
- **必須の証拠：** 19 項目（5 章）。
- **runner：** GitHub の標準の `ubuntu-24.04`、公開のリポジトリです。larger runner と self-hosted は使いません。成果物の保存を含め、追加の課金はありません。確かめられなければ実行しません。
- **実行：** 手動で 1 回です。承認のない再実行はしません。
- **結果：** run、job、usage、成果物（staging の後だけ）を記録し、判定を報告して停止します。
- **独立に報告する判定：**
  - E-5 の全体
  - A1
  - Supervisor 付きの Docker
  - 独立の停止
  - 再起動と期限の復元
  - 自然な終了
  - 主プロセスだけの異常終了（A）
  - unit 全体の停止（B）
  - publishable
  - evidence_complete

## 10. Codex による再審査の対象

1. D30-01 の残る条件：`_health()` の変更、`test_d32_stop_window.py`、`test_1` の期待値の変更。
2. D30-01〜05 の D31 の修正（再審査は未実施）。
3. 41 件への変更：試験の名前の変更、`e5_candidate` の削除、固定の一覧、Supervisor 付きの Docker の判定。
4. 19 項目の必須化：`ci.yml`、`collect_evidence.sh`、`stage_artifacts.py` の整合。
5. 従来の異常終了の試験の `stopped_by` の判定の変更（`crash_stop_cause`）。

## 11. E-6 の残る条件

`docs/design/phase-2/E6_EXECUTION_PLAN_DRAFT.md`（D32 で更新）にまとめました。

1. Codex の再審査と、修正の後の E-5 の 4 回目（41 件）の実行。
2. E-6 の担当（開発者でない者）と、独立の VM の手配（費用は別の承認）。
3. E-6 の確認の一覧と合格の基準の固定（担当とオーナー）。
4. 未実装の試験：fork を繰り返すプログラムの停止、逃げ道の探索の手順、予約の段階の実環境の停止、別の UID の inbox の受け渡し。
5. D30 の原文、Codex の E-6 の案、388 件の一覧の受領と照合（いずれも未受領）。
6. WP2-01〜08・11 の審査の合格と、オーナーの受け入れ。
