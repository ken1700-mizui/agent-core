# U06 固定した課題の集合に隠しテストを結び付ける（C02 T12-F1、T25-F4）

> 文書の状態：**DRAFT**（2026-12-08）。オーナーの受入ではなく、独立の審査でもない。
>
> - 書いた者：Claude Code ④（post-sg1）。枝 `dev/post-sg1`。凍結の木は U05 の後の `f62d40c`（課題の集合の code は `c15d399` から変わっていない）。
> - 出どころ：C02 の `audit/reports/T12.md`（T12-F1）・`T25.md`（T25-F4）・`C3.md`、`audit/evidence/T12/repro_catalog.py`・`C3/repro_t12_f1.py`。
> - ラベル：【確認済み】【実験】【推測】【未確認】【提案】は U01 と同じ。

## 1. 要約

- **T12-F1（固定した集合が隠しテストを結び付けない）**：
  - `freeze` は manifest の課題の定義（`tasks=`）と隠しテストの中身（`hidden_tests=`、課題の鍵ごとの bytes）を求める。
  - 次のどれでも拒む：定義が無い、定義が manifest と違う（数か、課題の鍵と定義のハッシュ）、HIDDEN_TESTS の課題が `hidden_tests_ref` を持たない、中身が無い、中身のハッシュが参照と違う、ほかの採点の方法の課題が参照を持つ。
  - `verify`・`experiment_task_refs`・`TaskCatalog.load` も `hidden_tests` を受け取り、固定の後に同じ検査をする（違えば `CatalogTamperedError`）。固定の後に中身を差し替えても、参照を書き換えても通らない。
- 参照（`hidden_tests_ref`）は前から `Grading` の欄で、採点の参照・`task_ref`・定義のハッシュに入る。だから manifest を通してオーナーの MAC の下にある【確認済み：参照を書き換えた定義は `verify` が「the definitions differ」で拒む】。**記録の形式は変えていない**（7 章）。
- `hidden_tests_digest(content)`：`"sha256:" + sha256(b"agent-core/task-catalog-hidden-tests/v1\x00" + content)`。領域の文字列は固定（試験で留めた）。bytes 以外は拒む。
- **API の変更（7 章）**：`freeze(manifest, key)` の 2 引数の形は拒むようになった。指示（T12-F1 の「中身の digest を freeze と MAC に入れる」）による、キーワードの追加。src・tools に `freeze` の呼び手はなく、試験だけ【確認済み：grep】。
- 合成の隠しテスト：`tests/support/catalog_world.py` の `with_hidden_tests(tasks)`。HIDDEN_TESTS の課題ごとに `synthetic hidden tests of <task_key>, test only\n` を作り、その digest を参照に書く。**本物の隠しテストの置き場はオーナーが決める**（8 章）。
- **0.1.0 のデータは今は固定できない**：HIDDEN_TESTS の 22 件の参照は None のまま（候補の段階）。オーナーが隠しテストを書き、digest を `tasks.json` に記録するまで、`freeze` は「does not name」で拒む【実験：試験 `test_a_set_whose_hidden_tests_are_unnamed_is_not_frozen`】。`evaluation/` のデータは変えていない。
- **T25-F4**：0.1.0 の候補をそのまま固定していた既存の 3 件を、合成の隠しテストで固定する形に書き換えた（2.3）。試験の基準は下げていない。
- code の commit `da145ae`。試験は新しく 12 件（`tests/unit/test_u06_hidden_tests.py`）、書き換え 3 件。変異は 14 件で、両 UID とも 14 件 KILLED。

## 2. 再現・訂正・試験・変異の表

| 所見 | 再現（凍結の `f62d40c`、両 UID） | 訂正 | 試験 | 変異 |
|---|---|---|---|---|
| T12-F1 | C3 の `repro_t12_f1.py`：HIDDEN_TESTS で参照 None の課題を `freeze`・`verify`・`experiment_task_refs` がすべて受け入れる（C02 の元の出力と同じ）。U06 の `repro_t12_f1_u06.py`：参照 None、中身なし、別の中身、固定の後の差し替え、をすべて受け入れる | `_check_hidden` を `freeze`（`CatalogError`、中身の食い違いは `CatalogTamperedError`）と `verify`（`CatalogTamperedError`）で。`freeze` が定義を manifest と突き合わせる | 参照なしで固定しない（0.1.0 のデータで）、定義なし・別の定義・少ない定義・空、中身なし・別の中身、固定の後の差し替え・中身なし、参照の書き換えは MAC の下、古い形で MAC した参照なしの集合を `verify` が拒む、`experiment_task_refs` と読み込みも中身を求める、ほかの方法の課題は中身なしで固定できる、digest の領域と bytes | H1〜H11、H14 |
| C3 の隣の観察 | `repro_t12_f1.py`：ANSWER_MATCH の課題が `hidden_tests_ref` を持っても manifest を作れる。U06 の script：そのまま固定できる | `_check_hidden`：HIDDEN_TESTS 以外の課題が参照を持てば拒む（何も結び付けない参照なので） | 固定と `verify` で拒む | H12、H13 |
| T25-F4 | （試験の側）既存の 3 件が参照 None の候補を固定する | 合成の隠しテストで固定する形に書き換え | 2.3 | — |

### 2.1 直した木での再現【実験】

- C3 の `repro_t12_f1.py`：`freeze(m, KEY)`（古い形）が `CatalogError: freeze needs the task definitions (their hidden tests)`（rc 1）。
- `repro_t12_f1_u06.py`（U06 の形で呼ぶ。凍結の木では古い形に戻す）：参照 None・中身なし・別の中身・固定の後の差し替え・中身なしの `verify`・ANSWER_MATCH の参照、をすべて拒む。正しい中身の固定と `verify`、参照なしの ANSWER_MATCH は受け入れる。参照の書き換えは前も今も「the definitions differ」で拒む。
- 両 UID の出力は同じ。C02 の `T12/repro_catalog.py` は `evaluation/` の木（環境変数 `TREE`）と書き込める作業の場所を使うので走らせていない。その H2（0.1.0 の 22 件を参照 None で固定）は、試験 `test_a_set_whose_hidden_tests_are_unnamed_is_not_frozen` が 0.1.0 のデータで同じことを確かめる。

### 2.2 凍結の木での新しい試験【実験】

`f62d40c` の clone に新しい試験と書き換えた試験（と `tests/support/catalog_world.py`）を写して両 UID で：14 failed、11 passed（両 UID で同じ）。

- 赤の 14 件：新しい 11 件と、書き換えた 3 件。凍結の木には `hidden_tests_digest` と `freeze` のキーワードが無いので、多くは `AttributeError`・`TypeError` で落ちる。振る舞いの赤（受け入れてしまうこと）は、2 章の `repro_t12_f1_u06.py` の凍結の木の出力で示した。
- 緑の 1 件（新しい試験の側）：`test_the_candidate_set_has_hidden_test_tasks_without_hidden_tests`（0.1.0 の 22 件の参照が None であることの確認）。ほかの緑の 10 件は `test_wp2_11_task_catalog.py` の変えていない試験。

### 2.3 既存の試験と fixture の変更（T25-F4）

`tests/unit/test_wp2_11_task_catalog.py` の 3 件。試験の基準は下げていない（同じ書き換えを同じ例外で拒むことを、隠しテストの中身を渡した上で確かめる）。

| 試験 | 前 | 後 |
|---|---|---|
| `test_a_frozen_set_refuses_any_rewrite` | 0.1.0 の候補（参照 None）を `freeze(manifest, KEY)` で固定 | `with_hidden_tests` で参照を書いた定義を、定義と中身を渡して固定。目的・条件・採点の版の書き換えと別の鍵を、中身を渡した `verify` が拒む |
| `test_a_candidate_set_gives_no_experiment_task_refs` | 同上の固定から `experiment_task_refs` | 同上の固定から、中身を渡して `experiment_task_refs`。期待する参照は参照を書いた定義の `task_ref` |
| `test_a_frozen_catalog_on_disk_is_verified_when_loaded` | 一時の木に `frozen.json` だけ書く | 一時の木の `tasks.json` を参照を書いた定義で書き直し（`dump_definitions`）、`frozen.json` を書く。読み込みに中身を渡す。目的の書き換えは前と同じく拒む |

- 途中の変更：変異の 1 回目で H6・H8 が両 UID で生き残った。試験が `match="definitions"` で、定義なしと数の違いを別の拒否の文言でも受け入れていた（H6 は定義なしを空にして数の検査で落ちる。H8 は `tasks[1:]` だと突き合わせで落ちる）。文言を分け（「needs the task definitions」と「names the manifest's task definitions」）、少ない定義（`tasks[:-1]`）と空を足して殺した。1 回目の記録は `out/mut/first_run_mut_uid*.txt` に残した。

## 3. 変異の試験【実験】

`mut/muts_u06.py` の 14 件を、`test_u06_hidden_tests.py` と `test_wp2_11_task_catalog.py` に対して両 UID で。**最終の回は、仕様 14 件、各 UID の KILLED 14 件**（突き合わせた）。

| 名 | 弱め方 | UID 0 | UID 1000 |
|---|---|---|---|
| H1 | 参照の無い HIDDEN_TESTS を受け入れる | KILLED | KILLED |
| H2 | 中身が無いのを受け入れる | KILLED | KILLED |
| H3 | 別の中身を受け入れる | KILLED | KILLED |
| H4 | `verify` が隠しテストを見ない | KILLED | KILLED |
| H5 | `freeze` が隠しテストを見ない | KILLED | KILLED |
| H6 | 定義なしの `freeze` を受け入れる | KILLED | KILLED |
| H7 | 定義のハッシュを manifest と比べない | KILLED | KILLED |
| H8 | 定義の数を比べない | KILLED | KILLED |
| H9 | digest に領域を入れない | KILLED | KILLED |
| H10 | digest が文字も受け取る | KILLED | KILLED |
| H11 | 読み込みが中身を渡さない（空の中身を渡す） | KILLED | KILLED |
| H12 | ほかの方法の課題にも中身を求める | KILLED | KILLED |
| H13 | ほかの方法の課題が参照を持てる | KILLED | KILLED |
| H14 | `freeze` が別の中身を改ざんでなく普通の誤りで拒む | KILLED | KILLED |

1 回目（12 件の時。H13・H14 は後で足した）：H6・H8 が両 UID で SURVIVED、ほかは KILLED（2.3）。

## 4. 回帰と静的な検査【実験】

- 木：`da145ae` の git clone 2 つ。`scripts/reg_all.sh` を `nohup setsid` で（U05 と同じ）。
- 結果：UID 0 は 6454 passed、141 deselected（488.09 s）、rc 0。UID 1000 は 6454 passed、141 deselected（481.09 s）、rc 0。JUnit は両 UID で tests 6454、failures 0、errors 0、`test_u06_hidden_tests` は 12 件。U05 の後の 6442 に 12 件を足した数と一致する（書き換えた 3 件は名を変えていない）。記録の先頭の `SigIgn` は `0000000001001001`（U05 と同じ）。
- 静的な検査（`da145ae` の clone）：ruff format --check（414 files already formatted）・ruff check・mypy（414 source files）・`PYTHONPATH=src lint-imports`（10 kept）・`secret_scan` の worktree・index・commit、すべて rc 0。
- 守るもの：守るクラスは 11 SAME。c6_foundation と tests/support の e6 の 7 file は `git diff c15d399` で差分なし【確認済み】。`tests/support/catalog_world.py` は新しい file で、7 file の外。

## 5. 範囲（直さなかったもの）

- **本物の隠しテストの置き場**：オーナーが決める（8 章の 1）。code は中身を bytes の対応（課題の鍵 → 中身）で受け取るだけで、置き場を読まない。
- **0.1.0 のデータの参照**：None のまま。隠しテストを書くのは固定の前のオーナーの手順（`WP2-11_TASK_CATALOG.md` の 3 章の 2）。
- 採点のプログラム（`pytest_hidden`）が、採点の時に中身を同じ digest で確かめること：WP2-12 の範囲。`verify` で確かめた中身と同じものを採点の Sandbox に入れる手順が要る（6 章）。
- T12 のほかの所見（F2 以降）は範囲の外。

## 6. 取り込みの章

①が A・B に取り込む時の追跡の項目【提案】：
1. `freeze` の呼び方が変わる（`tasks=`・`hidden_tests=` が要る）。A・B に `freeze` の呼び手があれば合わせる。
2. 採点（WP2-12）は、`verify` に渡した中身と同じ隠しテストを使い、使う前に `hidden_tests_digest` で参照と照らす。
3. 隠しテストの中身は `eval_secret`（C2 の 9 章）。`hidden_tests` の対応を記録や Journal に書かない。CatalogError の文言には課題の鍵だけを入れ、中身もハッシュも入れていない【確認済み】。

## 7. 外部の契約

- 記録の形式（`DevTask`・`Grading`・`ManifestEntry`・`CatalogManifest`・`FrozenCatalog`・`tasks.json`・`frozen.json`）は変えていない【確認済み】。
- API の変更（指示による。追加のキーワード）：
  - `catalog.freeze(manifest, key, *, tasks=None, hidden_tests=None)`：`tasks` を求める。**2 引数の形は拒む。**
  - `catalog.verify(..., *, hidden_tests=None)`、`catalog.experiment_task_refs(..., *, hidden_tests=None)`、`TaskCatalog.load(..., *, hidden_tests=None)`：キーワードの追加。HIDDEN_TESTS の課題を含む固定の集合は、中身なしでは拒む。
  - 足したもの：`catalog.hidden_tests_digest`。
- 変えた振る舞い：HIDDEN_TESTS の課題を含む集合を、前の形（参照なし）で MAC したものは、`verify` が拒む。そうした集合は合成の試験の一時のものだけで、リポジトリに `frozen.json` は無い【確認済み：`evaluation/dev/0.1.0` に `frozen.json` は無い】。

## 8. 判断を仰ぐ点

1. **本物の隠しテストの置き場**（オーナー）：dev の隠しテストを、このリポジトリ（公開）の外のどこに置き、`TaskCatalog.load` にどう渡すか。C2 の Test Vault か、オーナーだけが書ける別のリポジトリか。
2. **ほかの方法の課題が参照を持つのを拒む**のを足した（C3 の隣の観察）。0.1.0 の 8 件は参照を持たないので、今のデータに影響はない。
3. **2 引数の `freeze` を拒む**：後方互換を残さなかった（定義が無いと隠しテストを確かめられないため）。
