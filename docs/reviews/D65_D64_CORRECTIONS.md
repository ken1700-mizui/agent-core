# D65：D64 の指摘（D64-01〜07）の訂正と、環境に依存しない I-2 の完成

> 文書の状態：**DRAFT**（独立の審査を待つ）　作成：2026-12-01　根拠：D65（オーナーの指示）
>
> **主張しないこと：**
> - D64 の指摘が解消したとは、この文書では判定しません。独立の受入とオーナーの判断を待ちます。
> - 実環境での実行はしていません。合成の入力から実環境の確認を主張しません。
> - 今の事前の確認の出力を、環境の適格の確認とはみなしません。
>
> **資料：** D64 の指摘は D65 の指示文が直接定めます（別の添付はありません）。反例は記述と source から再構成し、修正の前の HEAD（`a54bdce`）で再現しました。
>
> **変わらないこと：**
> - E-5 の正式な受入。D60-R02・R05、D62-02・09・11 の解消（D64 が独立に確認）。
> - DL-1（厳密な B と H、B より前に通常の強制の終了をしない）、過去の期限の意味、即時の安全の停止、識別に結び付いた強制、永続の登録と開始の確認、未確認の終了の間の受付の拒否、OUTCOME_UNKNOWN と費用の保留。
> - SC-1・SC-2 は保留。SG-1 は受け入れていない。Phase 2 は 15 の WP のうち 9 が完了。E-6 は受け入れていない。承認された実行はない（承認の一覧は空）。
> - 受け入れた限界：最初の停止の試みを証明できなければ J2 は UNCONFIRMED のまま。証明の手段は足していません。

## 1. 開始と終了

| 項目 | 値 |
|---|---|
| 開始の HEAD | `a54bdce773c36738c4c6b2a51be34fe1e93d2386`（手元とリモートが一致、作業ツリーはきれい。親は `89b54d0`） |
| D65-A | `82d7be5`（D64-01・05・06。製品の変更） |
| D65-B | この報告のコミット（D64-02・03・04・07、I-2 の残り、文書） |

## 2. 指摘ごとの対処

| 指摘 | 修正の前（`a54bdce` で再現） | 対処 | 回帰試験 |
|---|---|---|---|
| D64-01 HIGH 過去のメンバーの欠け | 追記の失敗 → crash → 再起動 → 完全な今の一覧 → cgroup の消失 → 記録されないメンバーが生きたまま KILLED（名前空間の init の推論） | 再起動で復元した受付には、名前空間の init の推論を使わない（今の一覧の完全さは過去の連続を示さない）。同じ識別の EMPTY、新しい boot、unit の停止はそのまま。未確認の間の受付の拒否は続く | `test_d65_corrections_a.py` の `test_d64_01_*`（9 件） |
| D64-02 MEDIUM 閉じることと予約の再生 | 閉じる証拠のない RELEASED（認証した記録）が `expect=closure` で PASS | RELEASED・EXPIRED_UNSEEN の各事象を、その枝（C1・C2・C3）ごとに、識別・観測・時刻・推論で判定。予約だけの受付を母集団に入れ（`reservation_only`）、予約・登録・解放の関係を検査。止められた受付は閉じる場合ではない | `test_d65_corrections_b.py` の `test_d64_02_*` |
| D64-03 HIGH RunSpec と実行の識別 | 承認の後に receipts・cases を書き換えられ、入力の dict とも共有、digest はそのまま。実行の SHA は環境変数から | 承認の文書を深く凍結した写し（入力と共有しない）。`verify_unchanged` で再導出して照合。E（実行のコード）と V（承認のコミット）を分け、実際の checkout から検証（`e6_identity`）。環境・測定の出所・試行の数・負荷の範囲・不確かさ・事前の確認の項目・証拠の収集を仕様に結び付けた | `test_d64_03_*` |
| D64-04 MEDIUM 時間の予算 | 10 秒の保護、準備に 9 秒、実行に 10 秒、後始末に別の 30 秒 | 一つの絶対の期限（保護の終わり）。作業は後始末の予約の前まで。各呼び出しの前に残りを計算し、入らない作業は始めない。adapter には絶対の期限と出力の上限を渡し、遅れや超過は契約違反。腕の不明な状態は不明として扱う | `test_d64_04_*`（偽の時計） |
| D64-05 MEDIUM 診断の観測 | 負の時刻、空の結果で完全。一つの観測が二つの要求を満たす | 種類ごとの必須の欄、欄ごとの型と意味、時刻の順。要求の識別の重複・あいまいさを拒否。一つの観測は一つの要求だけ。補足の行も検査 | `test_d65_corrections_a.py` の `test_d64_05_*` |
| D64-06 MEDIUM 診断の時間切れ | 同期の writer で `flush(0.005)` が約 61 ms 後に戻る | `flush` は呼び出し側で書かない。thread のない writer は直ちに「未完了」を返す。`run_pending` は同期で時間の保証がないと明記 | `test_d64_06_*` |
| D64-07 MEDIUM 証拠とケース | 渡された PASS の Verdict や作った invocation の組で PASS。FC-08 は別々の実行。入口が統合されていない | ケースの評価は元の証拠だけを受け取り（`CaseExecution`）、判定は内部で導出：記録の位置に結び付いた受付の試み、観測された kill、検証する診断の出所、run・受付・boot に結び付いた trace の窓（signal の送り手の帰属、メンバーの移動）、P1 の journal の結果（同じ attempt）、unit の結果。FC-08 は一つの実行（本物の broker と A1 の supervisor）。入口は `accept_e6` 一つ。ケースの期待はケースの定義が決める（J2 のケースを closure に変えられない） | `test_d64_07_*` |

## 3. 修正の前の再現の詳細

| 指摘 | 結果 |
|---|---|
| D64-01 | 3 件が KILLED（期待：KILL_UNCONFIRMED） |
| D64-02 | 21 件の偽の閉じることがすべて PASS |
| D64-03 | 承認の後の `r-extra` と入力の共有の `r-alias` が仕様に入り、digest は同じ |
| D64-04 | `limits` が 9 秒、実行の timeout は 10 秒、後始末の期限は 39 秒 |
| D64-05・06 | 11 件が失敗（負の時刻、空の結果、重複の要求、補足の行、同期の flush） |
| D64-07 | 記録に何もない SV-02 が、渡された組と PASS で PASS。`accept_run` が渡された Verdict だけで PASS |

## 4. 変更した試験と置き換え

| ファイル | 変更 | 理由 |
|---|---|---|
| `test_sr01_deadline_supervisor.py` | 再起動の 2 件：KILLED の代わりに「期限の強制は続く、名前空間の init で確認しない、受付は拒否、新しい boot で確認」 | D64-01（古い systemd の配置では、再起動の後の停止は新しい boot まで未確認） |
| `test_d59_diagnostic_and_transition.py`、`test_d61_corrections_a.py`、`test_d63_corrections_a.py` | 診断の行を、完全で正しい removal に | D64-05（欄のない行は観測ではない） |
| `test_d59_e6_evidence.py`、`test_d61_corrections_b.py`、`test_d63_corrections_b.py` | 上限に `cleanup_reserve_s`。偽の adapter の新しい契約。manifest に `expect`。仕様の新しい形。ケースの評価を元の証拠で。`accept_run` を `accept_e6` に | D64-02・03・04・07 |
| `test_d61_corrections_b.py` | FC-01 は、確認された診断の収集がない偽の実行では UNCONFIRMED（以前は渡された PASS で PASS） | D64-07 |
| `test_d63_corrections_b.py` | FC-08 の別々の実行の試験を「結び付かない」試験に。一つの実行の FC-08 は `test_d65_corrections_b.py` | D64-07 |
| `test_d63_corrections_b.py` | 腕の例外は `ProtectionStateUnknownError`。期限は絶対の値 | D64-04 |
| `test_d61_corrections_b.py` | 遅い呼び出しの時刻を保護の内側（9 秒）に | D64-04 |
| `test_e6_real_env.py` | 5 件 → 3 件。事前の確認・母集団・診断の 3 件を、一つの入口（`accept_e6`）の 1 件に統合。識別は checkout から | D64-03・07 |

削除した性質はありません。統合した 3 件の性質は `accept_e6` が判定し、偽の実行では `test_d64_07_*` が確かめます。

## 5. 実行の種類の区別

| 区別 | 内容 |
|---|---|
| A. 偽の部品での製品の実行 | Supervisor（偽の cgroup）：FC-01〜09、RS-01、SV-01、受付の拒否、回復、繰り返しの fork、D64-01 の再起動。FC-08：本物の broker・P1 の journal・A1 の supervisor・FakeSandbox の一つの実行。閉じる各枝の本物の記録 |
| B. 合成の証拠の判定器の試験 | trace の窓（signal、メンバーの移動）、unit の結果、事前の確認の事実、外部の保護と adapter の契約、`accept_e6` の合成の実行 |
| C. 未実装の実行の harness | 実際の故障の注入、受付の試み、kill の観測、trace の採取、unit の結果の読み取り、P1 の journal の書き出しを行う harness |
| D. 環境に依存する adapter | 8 章 |
| E. 別の承認が要る実の実行 | E-6 の実行、DQ-8 v2、NV-1、実の時間の測定 |

## 6. 製品と証拠の限界

- D64-01 の保守的な規則：復元した受付は、名前空間の init で確認しない。A1 では同じ識別の EMPTY が残るが、古い systemd の配置では、再起動の後の停止は新しい boot（か unit の停止）まで未確認で、受付は拒否され続ける。
- 最初の試みを証明できない J2 は UNCONFIRMED（受け入れた限界）。
- E と V の検証は、git と interpreter を信頼する。V の権威はオーナーの記録で、署名はない。
- 受付の試みの結び付きは、試みの時の記録の位置（`record_seq`）。実の harness はこれを記録の head から読む必要がある。
- 偽の adapter が確かめるのは呼び出し側の契約だけ。時間・出力・プロセス・メモリーの実際の強制は、実の adapter と環境の適格の後でしか確かめられない。
- 時間の予算の検査は時計に依存する（遅れた呼び出しの検出は事後）。実の強制は adapter の責任。
- E-6 の時間のケースの一覧（J-01・C-01）は、合成の入口を確かめるための最小の定義で、承認された E-6 の計画の完全な一覧ではない。

## 7. 手元の確認（非 root。Docker・systemd・ネットワークなし）

| # | 命令（要旨） | 結果 |
|---|---|---|
| 1 | 修正の前の再現（`a54bdce` の worktree） | 3 章のとおり |
| 2 | D65-A の木だけで、影響のある 75 ファイル | 1638 成功、102 除外（sandbox 56、e5 41、e6 5） |
| 3 | `test_d65_corrections_a.py` | 28 成功 |
| 4 | `test_d65_corrections_b.py`、`test_d63_corrections_b.py`、`test_d61_corrections_b.py`、`test_d59_e6_evidence.py` | 271 成功 |
| 5 | 影響のある 76 ファイル（最終の木） | 1744 成功、100 除外（sandbox 56、e5 41、e6 3）。その後に型の注釈だけを直した 3 ファイルを再実行：223 成功 |
| 6 | `pytest -m e6 tests/unit/test_e6_real_env.py`（許可なし、識別なし） | 3 件とも門で失敗。skip なし |
| 7 | ruff check、ruff format --check | 合格 |
| 8 | mypy（325 ファイル） | 合格 |
| 9 | import-linter | 10 契約を維持 |
| 10 | 秘密情報の検査（index、コミット） | 0 件 |

**全件の pytest は実行していません。**

## 8. 環境に依存する adapter（未実装）

| adapter | 要る環境の情報 |
|---|---|
| 故障の注入 | VM の root、cgroup の木の位置、rmdir・chown・cgroup.procs・tmpfs の権限 |
| systemd | 単位の名前、`InvocationID`・`Result` の読み取り、restart・kill・watchdog |
| tracefs | カーネル、`options/record-tgid`、cgroup・sched・signal の tracepoint、CPU ごとの統計、cgroup の id と inode の対応 |
| 受付の試み | P2 と DS の socket、試みの時の主記録の位置 |
| 外部の緊急の停止 | VM の外の停止の手段（腕・解除・状態の照会）、期限 |
| 実行と後始末 | 時間・出力・プロセス・メモリーの強制、後始末の検証 |
| P1 の journal の書き出し | P1 の利用者、journal の位置 |
| 証拠の書き出しと保管 | 保管先、承認、秘密の鍵を書き出さない仕組み |

## 9. オーナーの判断が要る事項

- D65 の独立の審査。
- 環境の準備の承認（要件は `dev/weekend-e6-development` ブランチの `docs/reviews/WEEKEND_DEVELOPMENT_REPORT.md` と `docs/e6/ENVIRONMENT_REQUIREMENTS.md` に整理する）。
- D64-01 の保守的な規則による、古い systemd の配置での可用性の低下の受入。
- 承認する RunSpec（今は一覧は空）と、E と V の運用。

## 10. 最終の確認の記録

| 命令 | 結果 |
|---|---|
| `uv run --locked --offline ruff check src tests tools` | All checks passed |
| `uv run --locked --offline ruff format --check src tests tools` | 325 files already formatted |
| `uv run --locked --offline mypy` | Success: no issues found in 325 source files |
| `PYTHONPATH=src uv run --locked --offline lint-imports` | Contracts: 10 kept, 0 broken |
| `pytest -q -p no:cacheprovider`（影響のある 76 ファイル） | 1744 passed, 100 deselected |
| `python3 -I tools/secret_scan.py --mode index` / `--mode commit --rev HEAD` | 0 件（コミットで記録） |
