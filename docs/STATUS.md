# 進捗状況（進捗の正本）

> 文書の状態：**DRAFT**　最終更新：2026-12-05（D108 の追加：Codex の D106 会計表（凍結 D105 で C6-A の会計の中断の 624 条件、違反 32、指摘 D106A-01・D106A-02）を記録。D106A-02（LOW、24 条件：取得が attempt を記録した後の中断が外から分からない）に対し、lifecycle の記録から導く `acquisition_unresolved` を `completion()` に出すようにした。acquire の一回の中断の掃引で隠れた点は凍結 D107 の行 32・命令 182 から 0。掃除の二重の占有（16 条件）は案 A の確認として掃引し、凍結 D107 の行 12・命令 76 から 0（UNCONFIRMED の後でも 0）。D106A-01 の内容はこの session に無い（未確認の項目）。D108：P107-01（案 A）・P107-02（案 R1）・lock の出口（案 L1）。P107-01：`_dispose` の失敗の処理で `abandon` の実際の量を記録から決める（源が戻ったら 1、NOT_ATTEMPTED なら 0、それ以外は None）。予算に余裕が無いときの源の取り残しが一回の中断の掃引で行 12・命令 76 点から 0、実際の signal で 186（UID 0）・188（UID 1000）から 0。P107-02：`rescan` が呼び出し元の鍵を必須で取り、二つの消費と同じ `try` の中で一つの代入で `_Life` に記録する。同じ鍵のやり直しは記録から答える。二重の消費 0・誤った拒否 0。L1：19 の `with self._lock:` の入口の隙間 0・出口の窓に eval breaker 0 を `dis` で静的に試験（CPython 3.12.3 の通常の実行だけを主張）。記録は `docs/reviews/D108_P107_CLEANUP_RESCAN_LOCKEXIT.md`。以前の更新：D107 の続き：P106-01・P106-02 の訂正（D105 の内部の事前点検の 2 件）。P106-01 は凍結 D107 で先に再現した（源が自分の `except` の中で投げた `StopIteration` を、呼び出し元が別の例外を処理中に受け取ると、`_exclusive` の明示の `raise` の暗黙の連鎖で `__context__` が呼び出し元の例外に置き換わる。108 行の連鎖の表で凍結 D101 と 20 行違う、両 UID で同一）。訂正：運んだ `StopIteration` を終わった invocation の generator に `throw` する（走る frame が無いので interpreter が例外をそのまま上げる）。連鎖の表は凍結 D101 とバイト単位で同一になった。P106-02：同一性・型・args・`__cause__`・`__context__`・`__suppress_context__` を凍結 D101 と比べる試験と伝播の経路の試験 192 を足した（凍結 D107 で 44 failed）。M5x（`except BaseException`）は訂正の後は連鎖について等価になり、伝播の経路（traceback）の試験だけが検出する（詳細は `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md` 16 章）。D107：C4-N1 の訂正（検証の枠の二重の消費）。Codex の C05（C02 の夜間の監査の独立の照合）が確認した C4-N1 を、凍結した D105（A `f01a86f`・B `0f492af`）で先に振る舞いで再現した（`submit_for_verification(5, 10)` の二つの消費の後、VERIFICATION_PENDING への遷移の直前で一度中断すると RETAINED・失敗の記録は空のまま、やり直しが成功して 5/10 → 10/20。両方の例外・両 UID で同一）。遷移を失敗の処理の内側に移し、中断は検証の失敗として記録し、やり直しは拒否し、`dispose` で回復する。詳細は `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md`。D105 は 2026-12-05 14:49Z に A・B へ通常 push 済み（A `f01a86f`・B `0f492af`、CI は自動で起動しなかった）。B のコミット：A の実装の `cherry-pick -x`（`7eeacbe`、patch-id は A と一致）の後に文書。その後に P106 の実装の `cherry-pick -x`（`9826cf7`、patch-id は A と一致）と文書。push は、すべての確認が通った後に D107 の続きの指示の許可で A・B へ通常 push する（結果は報告に記す）。CI は起動しない）
>
> D42指摘対応：指定Progressの受理・DONEを実行で再現し、履歴から求める未解消キーの一致検査を修正。検査結果と元ZIP未取得の詳細は `docs/reviews/D42_REVIEW_FIXES.md`。
>
> この文書は、**進捗の正本**である（CP-6）。次のセッションでは、まずこの文書を読む。
> - 予定の正本は `docs/design/phase-0/ROADMAP.md`。
> - 資料が食い違うときに、どれを正本とするかの決まりは、`E_INTEGRATION.md` の28章。
> - 以前の版にあった、各資料の残存課題の一覧は、`RESOLUTION_MATRIX.md` の8章（最終の一覧）にまとめた。各資料の本文にも残っている。

## 1. 現在の段階（次のセッションへの申し送り）

| 項目 | 内容 |
|---|---|
| 今の段階 | **Phase 2：D108（P107-01・P107-02・lock の出口の訂正。C6-A は未受入、C1〜C5 は受入のまま）。変更は `tests/prototypes/c6_foundation/` の中だけ（`foundation.py` の `SyntheticOwner._dispose`・`rescan`・`_rescan`、`_Life` の `rescans`、新しい試験 `test_d108_c6_cleanup_rescan_lockexit.py`（98）、既存の試験 6 ファイルで `rescan` に鍵を足すだけ）。`Budget`・`_Ledger`・`OwnershipRegistry`・`_Claims`・`_Gate`・`_running`・`_exclusive`・`_invocation` は AST で D107 と同一。P107-01・P107-02・lock の出口は **D108 で対応（合同の最終審査待ち）**。D106A-02 と掃除の二重の占有も **D108 で対応（合同の最終審査待ち）**（`docs/reviews/D108_P107_CLEANUP_RESCAN_LOCKEXIT.md` 17・18 章、追加の実装 A `3021794`・B `b719af4`）。Codex の D106 会計表：凍結 D105 で 624 条件、違反 32、指摘 D106A-01（内容はこの session に無い、未確認の項目）・D106A-02。残る限界：`acquire` の中断は READ_BYTES・WRITE_COPY_BYTES を UNRESOLVED に残す（変えていない）。案 A の処理の中の二回目の中断は範囲外。L1 は CPython の版に依存し（3.12 以外では試験が失敗する）、free-threaded・3.13 以後・トレーサーは主張しない。D108 の後、有効 UID 1000 と 0 の両方で（既定の fd の上限、`-W error::ResourceWarning`、UID 0 の basetemp は root 所有の場所）：A の D107 の集合 1893 passed・B 2016 passed・D80 2 passed（34 deselected）・C6-A の全試験 939 passed（両 branch）。変異は D108 の 6 と D97〜D107・P106 の集合で生き残り 0。D105 の 30 の組の表と P106 の連鎖の表は凍結 D101 と同一、D107 の C4-N1 の掃引は違反 0。 実装した agent 自身の確認は独立の審査ではない。C6-A は合同の最終審査まで未受入のまま。Phase 2 は 9/15 のまま。** （D107 の記録：C05 の C4-N1 の訂正と、その続きの P106-01・P106-02 の訂正。C6-A は未受入、C1〜C5 は受入のまま）。C4-N1 は凍結した D105 で先に振る舞いで再現した（中断の直後 5/10・RETAINED・失敗の記録は空・claim は同じ token で HELD、やり直しの後 10/20）。変更は `tests/prototypes/c6_foundation/` の中だけ（`foundation.py` の `SyntheticOwner._submit`、P106-01 の `_exclusive` の一か所（この訂正に限り指示で許可）と新しい試験二つ）。製品のコード、C1〜C5、`Budget`・`_Ledger`、`OwnershipRegistry`・`_Claims`、門（`_Gate`・`_running`）と `_invocation` は D105 と同一。P106-01 は凍結 D107 で先に再現した（源が自分の `except` の中で投げた `StopIteration` を、呼び出し元が別の例外を処理中に受け取ると、`_exclusive` の明示の `raise` の暗黙の連鎖で `__context__` が呼び出し元の例外に置き換わる。108 行の連鎖の表で凍結 D101 と 20 行違う、両 UID で同一）。訂正：運んだ `StopIteration` を終わった invocation の generator に `throw` する（走る frame が無いので interpreter が例外をそのまま上げる）。連鎖の表は凍結 D101 とバイト単位で同一になった。P106-02：同一性・型・args・`__cause__`・`__context__`・`__suppress_context__` を凍結 D101 と比べる試験と伝播の経路の試験 192 を足した（凍結 D107 で 44 failed）。M5x（`except BaseException`）は訂正の後は連鎖について等価になり、伝播の経路（traceback）の試験だけが検出する（詳細は `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md` 16 章）。C6-A：方式 (b)。VERIFICATION_PENDING への遷移を `try` の内側に移し、submission の中の中断は記録された検証の失敗（FAILED）になり、やり直しは予算に触れる前に拒否され、`dispose` が回復する。中断の後に RETAINED なら何も消費していない。六つの公開の操作の一覧（中断→やり直し→処分の会計の比較）で、`submit` の超過（行 14 点・命令 37 点）は 0 になった。`rescan` の仕事の後の中断のやり直し（約束では呼ぶたびに消費）と、`dispose` の begin と UNCONFIRMED の記録の間の中断（最初の掃除の走査が UNRESOLVED で残る、失敗は記録される）は直さずに一覧に残した。新しい試験 10（凍結した D105 で 8 failed）、submission の掃引（行 422 点・owner の命令 3290 点×2 例外×両 UID）の違反は D105 の 14・94 点から 0、D105 の 30 の組は凍結した D101 と同一、D107 の変異 N1〜N6 と D105 の M1〜M6・既存の変異の結果は `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md` 10 章。新しい発見（範囲外、変えていない）：`Budget` の命令の掃引で、`with self._lock:` の正常な出口の `__exit__` の前の 18 点で lock が保持されたまま残り、`consume` の点では owner の `abandon` が停止する（CPython の一般的な隙間。`docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md` 8 章）。実装した agent 自身の挑戦は独立の審査ではない。F5 は開示のまま。D104 の 40 の会計の条件の表は未確認の項目（文書 6 章の確定点の一覧は開発者の側の一覧で、その代わりではない）。主張は一回の中断についてで、二度目の中断・C の水準の非同期の中断・interpreter の侵害・プロセスの終了・free-threaded の CPython は主張しない。開発者の試験は独立の受け入れではない。C6-A は合同の審査待ちの合成の試作、C6-B〜G は未実装。** C1〜C5、製品のコード、supervisor、依存関係、CI、gate、W45 は変えていない。OD-87 と S-C6-16〜20 の状態は変えていない。E-5 はその範囲（`893f4e6`・run `46296763971`・artifact `15323849764`）で受入済みのまま（実行も拡張もしていない）。C1〜C5 は部品の範囲の独立の受入のまま。SG-1 は未受入のまま。Phase 2 は 9/15 のまま。E-6 は未受入のまま。Phase 3A の正式な実装は未許可。最初の実の provider は Anthropic Claude API。許可された支出は $0。P106 の訂正の後、有効 UID 1000 と 0 の両方で（`ulimit -n 1024`、UID 0 の basetemp は root 所有の場所）：A 1893 passed・B 2016 passed・D80 2 passed（34 deselected）・C6-A の全試験 841 passed（両 branch）、すべて `-m "not privileged and not sandbox and not simulation and not e5 and not e6" -W error::ResourceWarning`。ruff format・ruff・mypy・lint-imports（10 kept）・secret scan は両 branch で通過（集合の定義と命令の全文は `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md` 10.2・16.6） |
| 次の作業 | D105・D107・D108（追加の D106A-02・掃除の二重の占有を含む）の合同の最終審査（`docs/reviews/D108_P107_CLEANUP_RESCAN_LOCKEXIT.md` 15 章と `docs/reviews/D107_C4N1_VERIFICATION_ALLOWANCE.md` 14 章の要件の提案）。C6-B は始めない。merge はしない。Codex の C05 で、C02 の夜間の監査の指摘のうち製品と試作に残存するものが確認された（未解決として追跡、中身の修正はしていない）：T03-F1、T04-F1、T04-F2、T08-F2、T01-F1、T08-F1、T07-F1、T07-F2、T11-F1、T11-F5、C2-N1、T23-F1、T13-F1〜F4、C3-N1、T12-F1、T14-F1、T14-F2、T17-F1〜F4、T18-F1、T18-F2、C5-N1、C5-N2、T01-F2、T02-F1、T10-F1、T15-F1、T22-F1、T20-F1、T21-F1、T21-F2。P107-02（`rescan` の尾のやり直し：予算に余裕があれば二重の消費、無ければ誤った拒否）：**D108 で対応（合同の最終審査待ち）**、案 R1。P107-01（`dispose` の掃除の走査の未精算：予算に余裕が無いと源が永久に処分されない。D107 の「安全側の振る舞い」は誤り）：**D108 で対応（合同の最終審査待ち）**、案 A。lock の出口（P106-03（16 点）・D107（18 点））：**D108 で対応（合同の最終審査待ち）**、案 L1（CPython 3.12.3 の通常の実行では signal も非同期の例外も窓に届かないことを静的に試験。計測でだけ届く。コードは変えていない）。`tests/test_wp2_02_broker_process.py::test_a_peer_of_another_uid_is_refused_by_p2` が凍結 W43 でも失敗する（W46 の内部の点検で確認、原因は未調査）。D104 の 40 の会計の条件の独立の再実行は未確認の項目。オーナーの判断を待つもの：`docs/reviews/D99_D98_INTERRUPTION_SAFE_ACCOUNTING_AND_OWNERSHIP.md` 13 章（S-C6-16〜20 の候補、OD-87 の候補、UID の配置）と D95 9 章の OD-87-1〜14 の候補。DR-1・DR-2・HT-SQL-1・本番の権威・全体の資源の強制・実の launcher と本番の資格は未解決のまま追跡。E-6 の正式の受入は宣言しない |
| Phase 1 の開始の条件 | **満たした**。Codex の監査（CONDITIONAL_PASS のまま）と、修正の後の ChatGPT の審査を、オーナーが受け入れた。承認の時点の設計の SHA は `0d930d6` |
| 作業ブランチ | 設計：`docs/phase-0-design`（Draft PR #1。マージしない）。Phase 1 の実装：`impl/phase-1-foundation`（Phase 1 の完了の時点は `92c18c4`。変えない）。**Phase 2：`impl/phase-2-evaluation`（`cfb31bf` から作成、2026-11-28、D15。WP2-01・02 を実装、D16。B1A の修正と WP2-03・04 を実装、D17）**。タグ `phase-1-complete`（注釈付き、`92c18c4`）：手元で作成済み。**リモートへの Push はセッションの proxy に HTTP 403 で拒否された（再試行していない）。オーナーによる Push か作成が要る**。`main` は `d0b8635`（変えていない） |
| 禁止事項（変わらない） | Batch 3 以後の実装（WP2-09・10・12〜15）、資産・Template・Workflow の製品の実装、dev タスクの正式な固定、SG-1 の合格の宣言、統計の合格の基準の緩和とシードの選別、不合格の記録の削除、E-5・E-6、CI の実行と設定の変更、信頼しないコードの実行、Deadline Supervisor の無断の実装と新しい OS の権限の追加、P1 から Docker を操作すること、承認されていない依存関係、有料 API と有料のサービス、実モデルと実データ、validation と holdout への接続、サブエージェント、`OWNER_DECISIONS.md` を無断で変えること、`main` への直接の Push、Force Push、マージ（全文は `AGENTS.md`） |
| 参照する資料 | `AGENTS.md`、`docs/decisions/OWNER_DECISIONS.md`、`docs/decisions/PHASE_1_APPROVAL.md`、`ROADMAP.md`、`E_INTEGRATION.md`、`RESOLUTION_MATRIX.md`、`PHASE_1_IMPLEMENTATION_PLAN.md`、`docs/adr/`、`docs/reviews/PHASE_0_REVIEW.md`、`docs/reviews/FINAL_AUDIT_CHECKLIST.md`、`docs/reviews/CODEX_PHASE_0_AUDIT.md` |

## 2. 作業単位の進捗

> この章の各行は、記録した時点の状態を残している（「CI が未実行」「レビュー待ち」などは当時の記述）。現在の状態は1章と `docs/reviews/PHASE_1_ACCEPTANCE.md`（1章、8章、11章）を正とする。

| 単位 | 範囲 | 状態 | 文書 |
|---|---|---|---|
| A | アーキテクチャ・Runtime・障害復旧 | 設計段階で合格（98/100） | `docs/design/phase-0/A_RUNTIME.md` |
| B1 | Context Engine | 設計段階として条件付き合格（95/100） | `docs/design/phase-0/B1_CONTEXT.md` |
| B2 | Memory Engine | 設計段階として条件付き合格（96/100） | `docs/design/phase-0/B2_MEMORY.md` |
| C1 | 権限・ツールの実行・Sandbox・外部通信 | 設計段階として条件付き合格（95/100） | `docs/design/phase-0/C1_SAFETY.md` |
| C2 | 機密・暗号化・削除・監査・評価環境 | 設計段階として条件付き合格（94/100） | `docs/design/phase-0/C2_DATA_SECURITY.md` |
| D | 評価・統計・Cost Engine | 設計段階として条件付き合格（95/100） | `docs/design/phase-0/D_EVALUATION_COST.md` |
| E1 | 課題の棚卸しと、共通のアーキテクチャ | 統合の準備として条件付き合格（92/100） | `E_INTEGRATION.md` の第1部 |
| E2 | 実行の経路・Safety・Cost・共通の接続口 | 設計段階として条件付き合格（94/100） | `E_INTEGRATION.md` の第1部 |
| E3 | 保存・削除・バックアップ・鍵・復元 | 設計段階として条件付き合格（92/100） | `E_INTEGRATION.md` の第2部 |
| E4 | ロードマップ・残存課題の解決・最終の整合 | 89/100（Phase 0 の全体は 94/100）。条件付き合格 | `E_INTEGRATION.md` の第3部、`ROADMAP.md`、`PHASE_1_IMPLEMENTATION_PLAN.md`、`docs/reviews/FINAL_AUDIT_CHECKLIST.md`、`RESOLUTION_MATRIX.md` の7〜9章 |

| 最終修正 | F01〜F07（`RESOLUTION_MATRIX.md` の10章） | Codex の監査で CONDITIONAL_PASS | `E_INTEGRATION.md` の第4部、`ROADMAP.md` の0.1・0.2、`PHASE_1_IMPLEMENTATION_PLAN.md`、`docs/adr/`、`AGENTS.md` |
| **Codex の監査への対応** | AUDIT-01〜04（`RESOLUTION_MATRIX.md` の11章） | **DRAFT。確認を待っている** | `E_INTEGRATION.md` の第5部（38〜42章）、`docs/reviews/CODEX_PHASE_0_AUDIT.md` |

- 合格は、どれも設計段階についてのものである。実装、実 API への接続、マージを承認したものではない。
- 「実装による検証待ち」の課題は、実装して試験するまでは、解決したとは言わない。

### 2.1 Phase 1 の進捗

| WP | 状態 | 確かめたこと | 確かめていないこと |
|---|---|---|---|
| WP-01 プロジェクトの構成と CI | 手元での実装は合格（修正の後、96/100）。**CI が未実行のため、完了の条件をすべて満たしたとは記録しない**（記録の当時の状態。**現在：**初回の CI は `71208ad` で実施済み（run `46031933145`、2138 件成功）。それ以後の製品のコード（`aae033a`、2340 件）は CI で未検証） | 手元の環境（Ubuntu 24.04、Python 3.12.3、uv 0.11.32、SQLite 3.45.1）で、8種類の検査が、すべて成功した。2026-11-27：一般ユーザー（`nobody` が所有する clone）で、特権の要る5件を除く 2129 件と、秘密情報・lock・ruff・mypy・import-linter の検査が成功。特権の5件（`privileged` の印）は root で別に成功。CI の手順を一般ユーザーと root に分けた（`WP-13_INTEGRATION.md` の5・9章） | **GitHub Actions の上での CI の実行**（手動の実行だけで動く設定。まだ動かしていない）。GitHub Actions の無料の枠と、課金を防ぐ条件。Action の正式なコミットの SHA。OS のレベルのネットワークの隔離。`workflow_dispatch` と既定のブランチ（空の `main`）の関係、runner の `sudo` |
| WP-02 共通の型と Ports | レビューは 95/100 の条件付き合格。WP02-R01〜R03 を修正した。記録は `docs/design/phase-1/WP-02_COMMON_TYPES.md` | JSON の重複したキーなどの拒否、検証エラーで入力を漏らさないこと、型付きの ID の検査し直しを、試験で確かめた | Task と Step の状態と種類は、WP-04 で確定した |
| WP-03 SQLite の Journal | レビューは 94/100 の条件付き合格。WP03-R01〜R04 を修正した。記録は `docs/design/phase-1/WP-03_JOURNAL.md`（11章） | 開くときの全体の検証、読み取りの前後の連鎖の確認、致命的なエラーの後の停止、ハードリンクと入れ替えの拒否を、試験で確かめた | 電源が落ちた場合の耐久性、実際の I/O のエラー、連鎖の全体の書き換えと、DB を古い版に戻すことの検出（独立した証人が必要。E の21章）。信頼できないディレクトリでの競合（Safety Gate まで） |
| WP-04 状態機械 | 92/100 の条件付き合格の後、WP04-R01〜R06 を修正した。記録は `docs/design/phase-1/WP-04_STATE_MACHINE.md`（12・13章） | 期待する head の照合、古い Runtime の拒否、復元の整合、未解決の操作がある Task の再開の拒否、キャンセルの意図の保持、版 2 の廃止と版 3、命令の再入の拒否を、試験で確かめた | 本物の認可（WP-09）がないため、本体だけでは認可された状態へ進めない（意図したとおり）。期限と照合は WP-12 |
| WP-05 Fake Provider と ModelPort | 95/100 の条件付き合格の後、WP05-R01〜R03 を修正した。記録は `docs/design/phase-1/WP-05_FAKE_PROVIDER.md`（12章） | 送信していない・確定した失敗・結果不明の区別、トークンと費用の状態の分離、ツールの ID と結果の整合、厳密な JSON の検査を、試験で確かめた | 実際のプロバイダーの仕様、本物のトークンの数え方。ハッシュは合成のデータだけ（実データでは C2 の6.2 の HMAC が必要。WP-14） |
| WP-07 Tool Registry | 95/100 の条件付き合格の後、WP07-R01・R02 を修正した。記録は `docs/design/phase-1/WP-07_TOOL_REGISTRY.md`（10章） | 信頼する登録の情報との照合、`builtin` だけ、上書きの禁止、改ざんの検出、入力と出力の検証、提案は Permit でないこと、解析の前の大きさの制限、権限と資源の整合、一覧とマニフェストの再検証を、試験で確かめた | 実際に動くコードと `artifact_hash` の照合（WP-08、WP-09） |
| WP-11 構造化ログ | 92/100 の条件付き合格の後、WP11-R01〜R04 を修正した。記録は `docs/design/phase-1/WP-11_OBSERVABILITY.md`（10章） | 決まった項目だけの記録、合成の秘密の値が漏れないこと、Sink の失敗と上限、書き手を1つに限ること、ファイルの変化と部分的な書き込みでの停止、不完全な末尾への追記の拒否、監査の大きさの上限と漏れないエラー、単調な時計、監査の再帰の拒否を、試験で確かめた | 本格的な監査の記録（WP-09 の必須の監査は DB の表）、ログの保存の期間、協調しない外部のプロセスによる書き換え（見つけて止まるだけ）、`fsync` による耐久性 |
| WP-06 Replay Provider | 93/100 の条件付き合格の後、WP06-R01〜R04 を修正した。記録は `docs/design/phase-1/WP-06_REPLAY.md`（13章） | 合成の記録だけ。固定した一覧との照合、3つのハッシュの再計算、今の入力（メッセージ、ツール、生成の設定）と記録の結び付け（記録の形式の版 2）、本文を読む直前ごとのアクセスの確認、最後の確認の後だけの公開、再使用と同時の呼び出しと想定外の例外での停止、Replay の費用は確定した 0 で記録元と分けること、を試験で確かめた | ハッシュは合成のデータだけ（実データでは HMAC。WP-14）。RFC 8785 への適合は未確認。一覧の署名と独立した証人は後の段階。本格的な失効の仕組みとの原子性、渡した情報の回収はできない |
| WP-09 Safety・Cost・Permit | 88/100 の条件付き合格の後、WP09-R01〜R07 を修正した。記録は `docs/design/phase-1/WP-09_SAFETY_COST.md`（14章） | 予約、発行、消費の3つの時点で、信頼する見積もりの根拠（Manifest、オーナーの合成の価格表）を使うこと。Task の予算と上限の強制。費用と調整の額の分離。予算の範囲と対象の資源を、信頼する状態と引数から導くこと。同じプロセスの中の実行ゲート（Receipt の1回の使用、開始の確定）。ゲートの MAC 付きの未実行と結果の報告。キャンセルでの Run の停止。上限を下げたときの失効。すべての時点での期限の確認。時計の高水位。オーナーの操作の再送の拒否。開くときの Journal と台帳の整合の検査（再レビューで、監査の記録にだけ現れる停止の範囲と、Task の予算と上限の照合を加えた。14.12。**R07 の再レビューに合格した**）。以上を、試験で確かめた。8種類の検査が、すべて成功した。試験は 1490 件（限定修正で 60 件、再レビューの修正で 5 件を追加）。`uv.lock` は変えていない | 外部への送信の関門、OS の隔離、別のプロセスの PEP と Lease、停止の状態のファイルと署名、監査の署名と証人、本格的な鍵の管理、ScopedApproval と SpendApproval、DB の記録と実際の操作の原子性（主張しない）、トークンの実際の計測（WP-14）、パスの安全な解決（WP-08）（文書の13章、14.11） |
| WP-08 基本のファイル操作 | 第1回は 94/100。第2回は3段階（`264655b`、`4b67629`、`e493df0`）で 95/100 の条件付き合格の後、WP08-R06〜R09 を修正した（`2a6656f`）。記録は `docs/design/phase-1/WP-08_FILE_OPS.md`（9章）、ADR-0008 | 第1回：目録の MAC と結び付け、`WriteChange`、実行券、S19。第2回：管理領域から1つずつの `dir_fd` の解決、ルートの fd からの目録の読み取り、管理された作業領域の生成、`flock` による単一の書き込み元、`O_PATH` で見てからの安全な読み取り（特殊なファイルの拒否、大きさの上限、出力のスキーマ）、実行券と作業ツリーと実行物（`artifact_hash`）の結び付け、一時ファイルと `link`・`rename` による CREATE と REPLACE、確定の前後の失敗の区別（NONE と UNKNOWN）、一時ファイルの回収、結果不明のときに再実行しないこと。例外の注入と、実際のプロセスの停止（SIGKILL、8件）を分けて試験した。8種類の検査が、すべて成功した。試験は 1685 件（第2回で 133 件を追加）。`uv.lock` は変えていない | `openat2` と同等の安全性、同じファイルシステムのバインドマウントの検出、同じ利用者で協調しないプロセスと root からの変更、REPLACE の照合と置き換えの間のほかの書き込み元との競合、電源の断の後の永続性、DB とファイルの原子性は、主張しない。一般の利用者での試験、実際のマウントの境界の試験は未検証。外部の作業領域への反映と複数のファイルの変更は範囲の外（文書の 9.6、9.7） |
| WP-14 最小の Context Engine | 92/100 の条件付き合格の後、WP14-R01〜R05 を修正した（`9f1c41f`）。記録は `docs/design/phase-1/WP-14_CONTEXT.md`（15章） | Context IR と Manifest、経路・出どころ・派生元による階層（自己申告と格上げの拒否）、Journal と合成の文面から導く ProtectedFact（モデルによる変更の拒否、Runtime の証拠による解決だけ）、B1 3.3 の決まった順序、データの区画のエスケープ、合成の推定器による予算（出力の予約の維持、整数の余裕）、任意の項目の決定的な除外と `CONTEXT_BUDGET_EXCEEDED`、変換後の再検証、3つのハッシュ（WP-06 の形式）と改変の検出、WP-06 の Replay との往復、WP-09 の上限との関係、import の契約。試験は 1789 件（WP-14 で 89 件を追加）。8種類の検査が、すべて成功した。`uv.lock` は変えていない | Windows での決定性、実際のトークン数、プロンプトインジェクションの完全な防止、system の役割（Phase 1 の型にない）、鍵付きのハッシュ（C2 の6.2）、事実の一部の分類の導出、WP-15 との接続は、未検証か範囲の外（文書の13章） |
| WP-15 エージェントのループ（単純な Task） | 91/100 の条件付き合格の後、WP15-R01〜R05 を修正した。WP15-R06（WP-10 の段階1）、WP15-R07（基準ごとの検証の証拠。`01cc522`、**レビュー待ち**（当時。その後の独立のレビューの記録は `docs/reviews/PHASE_1_ACCEPTANCE.md` の1章））も修正した。記録は `docs/design/phase-1/WP-15_AGENT_LOOP.md`（15〜17章） | モデルとツールの各呼び出しが、それぞれの Step と Attempt として、決定、承認、予約、Intent、Permit、Receipt、実行のゲートを通ること（ファイルは `execute_file` だけ）。検証した Context と送る要求の一致。未登録のツールと範囲の外のパスの拒否。自動の承認をしないこと、停止を承認より優先すること。ファイルの実際の内容での完了の判定（モデルの主張を使わない）。修復と上限（修復、モデル、ツール、反復、経過時間、予算）。結果不明の作業を再実行せず、保留を解放せず、完了しないこと。Context の予算の不足でモデルを呼ばないこと。決定性。費用の整合。統合のシナリオ S1〜S9 で確かめた。限定修正で、再起動と再入の拒否、承認待ちの間の停止、確認の読み取りと判定の直前の再確認、単調時計と各操作の前の上限、障害の後の状態を加えた。試験は 1896 件（WP-15 で 107 件を追加）。8種類の検査が、すべて成功した。`uv.lock` は変えていない | 会話の記録の永続化と別のプロセスでの再開、事実の解決、Context の予算の不足と `PAUSED_BUDGET` からの再開、承認が要るモデルの呼び出し、実モデル、実際のトークン数、Windows、OS の隔離（文書の13章） |
| WP-10 最小の CLI | 94/100 の条件付き合格の後、WP10-R01〜R04 を修正した（`b23b0ac`）。記録は `docs/design/phase-1/WP-10_CLI.md` | `agent_core` の外の合成の根（`src/agent_core_cli`）。合成のホームの作成、状態の確認、1つのプロセスの対話のセッション（合成のデモの開始、状態、Step と Attempt、予算・使用済み・未確定の保留、承認画面、ExactApproval、Run・テナント・全体の停止、明示的な解除、安全な終了）。オーナーの署名付きの経路だけを使い、CLI の独自の認可がないこと。承認は表示した action_hash だけで、別の操作・期限切れ・再使用を拒否すること。停止が承認より優先し、再起動で初期化されないこと。鍵・ファイルの本文・プロンプトを出力しないこと、端末の制御文字を無害化すること。OS のロックで Runtime が1つであること、古い Run を再開しないこと、Ctrl+C・EOF・異常終了の扱い、終了コード、import の契約。実際の子プロセスの試験を含む。試験は 1937 件（WP-10 で 41 件を追加）。8種類の検査が、すべて成功した。`uv.lock` は変えていない | 別のプロセスからの操作、永続のセッション、遠隔操作、本格的な鍵の管理、独立した証拠の検証器、Windows・macOS、SIGTERM の扱い（文書の12章） |
| WP-12 障害からの復旧 | 90/100 の条件付き合格の後、WP12-R01〜R05 を修正した（`01cc522`。**レビュー待ち**（当時。その後の独立のレビューの記録は `docs/reviews/PHASE_1_ACCEPTANCE.md` の1章））。記録は `docs/design/phase-1/WP-12_RECOVERY.md`（14章） | 所有権の取得・Rebuild・評価・復旧・照合・ProjectionRepair の分離。全 Attempt の状態の復旧の表（未実行の証明、Permit と Receipt、予約、結果不明の保持、Step）。オーナーの明示的で冪等な復旧。Journal の記録による未実行の証明（失効した Receipt だけでは判断しない）。ゲートの署名付きの実行報告による照合と、不正な証拠の拒否。`UNRESOLVED_EXTERNAL_EFFECT`。RECOVERING と CANCELLING の期限、時計の逆行。費用の整合（保留の維持、二重の解放・計上の拒否、Task の予算の維持）。停止・失効・古い承認。投影（`rt_*`）だけの修復と、正本の破損の隔離。WP08-R07 の一時ファイルの回収との接続。CLI の確認と明示的な操作。例外の注入と実際の SIGKILL の試験。試験は 2038 件（段階1〜3で 101 件を追加）。限定修正で、復旧の対象と生きているセッションの区別・再入の拒否、台帳で検査する原子的な照合（`ReconcileOutcome`）、0 で未確定の費用・ID_ALLOCATED の予約・終了した Run の照合、台帳の高水位の時刻と状態に入った時刻、Journal から導く投影の修復を加えた（2068 件）。8種類の検査が、すべて成功した。`uv.lock` は変えていない | 実行報告の永続化（ブローカーの rename の後・記録の前の停止は WP-13 の I5 で確かめた）、実プロバイダーの照会、期限と上限の運用の値、独立した証拠の検証器、Windows・macOS（文書の13章） |
| WP-13 最終統合試験 | **独立品質レビュー（FAIL、4件）の指摘を修正して提出（再レビュー待ち）。**（当時。再レビューは CONDITIONAL_PASS、最終独立品質レビュー（`aae033a`）も CONDITIONAL_PASS。`PHASE_1_ACCEPTANCE.md` の1章） 記録は `docs/design/phase-1/WP-13_INTEGRATION.md`、`docs/reviews/PHASE_1_IMPLEMENTATION_REPORT.md` | 実際の構成での I1〜I10（通常の作業、修復のループ、権限、費用、異常終了と復旧、Rebuild と Replay、Context の安全性、情報の保護、ファイルの操作、終了と再起動）。新しい試験 11 件はすべて特性確認（赤は確かめていない）。ファイルの確定の後・Journal の保存の前、予約の直後、ProjectionRepair の最中の SIGKILL。不変条件の対応表（PASS・PARTIAL・NOT_TESTED・DEFERRED）。連続2回、クリーンな別の作業ツリー、ネットワークのない環境（`unshare -n`）での全試験の成功。試験は 2079 件。独立品質レビューの修正で、結果不明の費用だけの照合の拒否、tenant と追加した正本の表の開くときの照合、Journal による書き込みと検証の順序の証明を加えた（47 件を追加、2126 件）。8種類の検査が、すべて成功した。`uv.lock` は変えていない | GitHub Actions の CI（実行していない。当時。初回の CI は `71208ad` で実施済み）、CLI の統合試験の全体を一般ユーザーで実行すること、A.I11・D.V19・E.Z1・Z5 の個別の照合（文書の6章） |

- 依存関係の版とライセンスは、`docs/adr/0006-toolchain.md` に記録した。
- WP-01 のレビューの指摘への対応：
  - WP01-R01：秘密情報の検査に、ステージした内容（`--mode index`。コミットの前）、コミットの内容（`--mode commit`。CI）、作業ツリー（`--mode worktree`）の3つの方式を設けた。読めないときは失敗とする。
  - WP01-R02：シンボリックリンクはたどらずに拒否する。gitlink、バイナリ、UTF-8 でないファイル、特殊なファイルも拒否する。許可の一覧は、Phase 1 では設けない。
  - WP01-R03：CI は手動の実行だけにした。依存関係を取得した後は `uv run --locked --offline` を使う。権限は `contents: read`、`persist-credentials: false` のまま。**Action をコミットの SHA に固定することは、未解決**（外部での確認が認められていないため。推測では設定しない）。
  - WP01-R04：試験の中で、TCP、UDP、IPv6、名前解決、`sendto`、`bind` なども拒否するようにした。import-linter の契約に `_socket`、`asyncio`、`multiprocessing`、`ctypes` などを加えた。`os.system`、`os.exec*`、`eval`、動的な import などを使わないことを、静的に検査する。
- WP-01 から引き継いだ、残っている課題（ChatGPT のレビューで維持とされたもの）：
  - WP01-R03：Action を、正式なコミットの SHA に固定すること。
  - CI を初めて実行する前に、無料の枠と、課金を防ぐ条件を確かめること。
  - Phase 1 を完了する前に、CI を実行すること。
  - 信頼しない作業ツリーを扱う前に、親のディレクトリを入れ替える競合への対策をすること。
  - OS のレベルのネットワークの隔離。
  - 静的な検査と、秘密情報の検査の限界。
- **今の検査が保証できる範囲**（詳しくは `README.md`）：
  - `UV_OFFLINE` と `--offline` は、uv の通信だけを止める。
  - 試験の中の遮断は、pytest のプロセスの中の、Python の `socket` を通る通信だけを止める。子プロセスは対象外。
  - import-linter と静的な検査は、`agent_core` のコードの中身を調べるだけで、実行時の通信は止めない。
  - **どれも、単独でも合わせても、OS の全体の通信の遮断は保証しない。** OS のレベルの隔離は Phase 3A で確かめる。
  - 手元の環境（root）では `unshare -rn` が動いた。しかし、GitHub Actions の上で使えるかは確かめていないため、CI には入れていない（未確認）。
- AUDIT-01：WP-09 で、Phase 1 の合成の範囲での実装と試験を記録した（`WP-09_SAFETY_COST.md` の8章）。WP-09 の限定修正で、必要額の入力が信頼できることも含めて、再検証した（14.8）。実 API での検証は含まない。AUDIT-02・04（Phase 3A まで）、AUDIT-03（削除の機能の前）、A-P6 は、それぞれの必須の条件のまま残っている。

### 2.2 Phase 2 の進捗

| WP | 状態 | 確かめたこと | 確かめていないこと |
|---|---|---|---|
| WP2-01 型・契約・評価の記録・Journal v4 | 実装と試験を完了（`9578626`、レビュー待ち）。記録は `docs/design/phase-2/WP2-01_TYPES_AND_V4.md` | 費用の確定の状態と有効性を別の属性にした記録（4つの区分は派生、二重の計上なし）、後からの照合、安全の違反を集計から消さないこと、客観的な成功と安全な完了の区別。Registry の凍結と変更の拒否、dev のタスクだけ、ハッシュの連鎖。Journal v4：Phase 1 の実際の Journal（`92c18c4`）の同一性、v3 と v4 の混在、版の逆行の拒否、未知の版の拒否、**実際の Phase 1 のプログラムによる v4 の拒否**、評価の Run の必須の provenance の欠けの拒否、Recovery、読み取りだけの状態の確認 | provenance の値を Agent のループが渡す経路（WP2-12）。複数のホームの台帳の操作（WP2-08） |
| WP2-02 P2 Broker と SandboxPort（偽の Sandbox） | 実装と試験を完了（`dd332c8`、レビュー待ち）。記録は `docs/design/phase-2/WP2-02_BROKER.md` | 型付きの IPC（MAC、大きさ、種類、ID の照合）、`SO_PEERCRED`、Receipt ごとに1回の `start`（回収・再起動・応答の消失の後も）、P2 の実行の記録（実行の前に同期）、owner_epoch の高水位、記録が使えないときの拒否、停止の要求と確認の区別、P2 の期限による停止、別のプロセスと SIGKILL と再起動、Phase 1 のゲートの経路（Permit、Receipt、報告）、import の契約（S-5） | **P1 と P2 を別の OS 利用者で動かす試験（未実行、E-2 の後）**。Docker、実際のコンテナ、実際の時間の計測 |
| B1A 残存の修正 | 完了（`b0094a5`、審査待ち）。記録は `docs/design/phase-2/B1A_FIXES.md` | 実行の記録の耐久性（独立の head、MAC、record_id、途中の行の切り捨て）、記録の排他（読む前の flock）、停止と副作用の区別（閉じ込めの証拠）、承認の内容と実行の内容の結び付け、監視の遅延の上限、起動の時間の比較（+5〜14%） | 記録と head の一貫した巻き戻しと鍵を持つ者の変更は見つけない（主張しない） |
| WP2-03 Docker の Sandbox | 実装と試験を完了（`b9c0552`、審査待ち）。記録は `docs/design/phase-2/WP2-03_DOCKER_SANDBOX.md` | 固定のプロファイル、自己診断の9項目（この環境では MAC が不合格）、コンテナごとの設定の照合、固定の診断のプログラム、資源の制限、入力の安全な写し、停止、回収、異常終了の後の引き取り。別の OS 利用者の試験 11件 | MAC のある環境（E-5・E-6）、cgroup v2、OOM の実際の発生、P1 から P2 への入力の受け渡し、作業ツリーへの反映 |
| WP2-04 P-5 | 実装と試験を完了（`f73bdf5`、審査待ち）。記録は `docs/design/phase-2/WP2-04_P5.md` | P-5 の18項目（偽と実を区分）。P1 の期限の監視、P2 の時間の上限、補助の監督（保護の根拠にしない）、生存の記録、停止の要求と確認、回収 | P2 が止まったときのコンテナの停止（実測で止まらない、HIGH）、P2 の再起動の後の壁時計の巻き戻し、生存の記録の置き場所の差異 |
| S-R01〜S-R05 Sandbox の残存の問題 | `37d4d6d`（審査待ち）。記録は `docs/design/phase-2/SANDBOX_REMAINING_ISSUES.md` | S-R02：boot ID と CLOCK_BOOTTIME による期限（壁時計の巻き戻しで延びない、別の boot と時計なしで直ちに停止、時計なしで開始の拒否）。S-R03：生存の記録の条件（古い epoch、別の監視、別の Broker、未来、期限切れ、書き込みの失敗、破損、所有者と権限）を Permit の発行と Sandbox の開始に適用。試験 14 件 | S-R01 は設計だけ（案 B：P3 の期限の監督。実装は別の承認）。S-R04 は未実装。P-5 の全受入条件は満たしていない（S-R05） |
| WP2-05 Context Engine v1 | 実装と試験（`aa5d75e`、審査待ち）。記録は `docs/design/phase-2/WP2-05_CONTEXT_V1.md` | ST1・ST2、選択（指示と最新の入力は落とさない、ツールの組を崩さない）、handle の再取得、構造化した要約の検査（常に D4）、引き継ぎと再構成、`compaction_hash`。試験 14 件 | 要約の品質（実モデル）、B1.ST3、閾値は暫定 |
| WP2-06 Planning v1 | 実装と試験（`9610dcb`、審査待ち）。記録は `docs/design/phase-2/WP2-06_PLANNING_V1.md` | 難易度、simple と complex、DAG の検査、上限付きの修正、進捗、失敗の時の停止、実行の権限なし（import の契約）。試験 11 件 | Agent のループへの組み込み、実モデルの計画 |
| WP2-07 統計 | **修正の後、受入の条件を満たした**（修正と事前登録 `2a22082`、結果 `bbbd77e`、審査待ち）。記録は `docs/design/phase-2/WP2-07_STATISTICS.md`（1〜4章は元の不合格の記録のまま、5章が再検証）と `WP2-07_PREREGISTRATION.md` | 元の不合格の原因を解析で特定した（百分位のブートストラップの偏り。予測 0.0301、実測 0.0301）。案 A：クラスタの t（CR1、自由度 C−1）と、30 未満のクラスタは符号の反転の逆転（D 8.2）。D 9.2 の手順の全体（交わりと和、Holm、固定の順番）、分散 0 の安全側、欠けの最悪の場合、費用と時間の 0。シミュレーションは正式の分析と同じ経路で、乱数を分けた。正式な再検証の 34 件はすべて合格（15 の状況、旧シナリオ、元のデータでの比較、元の不合格の再現） | 分散 0 の扱いのオーナーの判断、`time_block` の共変量、17〜29 クラスタのシミュレーション、混合効果のモデル |
| WP2-08 Cost Engine | 実装と試験（`717c3e2`、審査待ち）。記録は `docs/design/phase-2/WP2-08_COST_ENGINE.md` | 各ホームの台帳が強制する：EXPERIMENT の XTU の上限と、必須の作業単位の上限（締めたホームは 0 XTU の試行も拒否）。ホームの連鎖（MAC、UNIQUE、flock、0600）、後継の固定、元のホームの ID のままの保留の引き継ぎ、1回だけの解決、連鎖からの絶対の値、異常終了の4つの地点、改ざんと連鎖の外の変更の拒否、台帳から計算し直す照合と Results Store の写しの比較。試験 27 件。保存の形式の版は 8 のまま | 連鎖の記録の削除と巻き戻し、新しいホームでの新しい連鎖（独立の証人は Phase 3A）、Runner への組み込み |
| WP2-11 Task Catalog（dev） | 実装と試験（`e15afeb`、審査待ち）。記録は `docs/design/phase-2/WP2-11_TASK_CATALOG.md` | 型、始めの作業ツリー、版、採点の参照、汚染の記録、指紋だけでの分割の重複の確認、オーナーの MAC での固定と書き換えの拒否、DEV だけの読み込み。合成のタスクの候補 30 件（10 の種類 × S・M・L、6つの合成のリポジトリ）。試験 13 件 | 固定（別の承認）、dev の隠しテストと採点のプログラム、タスクの実行 |
| S-R03 の admission の必須化 | 実装と試験（`8a057b1`、審査待ち） | `run_sandbox_operation` と `BrokerClient` で必須（既定の値なし）。クライアントは送る前に確かめ、拒否は実行されていない扱い | — |
| Deadline Supervisor（S-R01）・S-R04・SG-1 の計画 | 設計と計画だけ（`f23259b`）。記録は `DEADLINE_SUPERVISOR_DESIGN.md`、`SG1_AND_SR04_PLAN.md` | 権限の境界、cgroup v2 での実現の可否、登録の寿命、異常終了、記録の破損、systemd がない場合、受入の条件、Phase 3A への引き継ぎ。S-R04 の入力と反映の経路。CI、環境、独立の審査の計画 | 実装（別の承認）。cgroup v2 と systemd の確認（この環境は v1、systemd なし） |
| **D20：Deadline Supervisor（A1）** | 実装と契約の試験（`c4e820a`、審査待ち）。記録は `DEADLINE_SUPERVISOR_DESIGN.md` の 11章、`deploy/deadline-supervisor/` | 開始の前の登録と確認（開始の窓、別の boot、既存の対象は拒否）、登録からの期限（boot の時計）、停止の要求と確認の区別、KILL_UNCONFIRMED と FAIL_SAFE、記録の耐久性、P2 の OS 利用者だけの IPC、systemd と cgroup v2 がなければサービスは動かない、権限の import の契約。P2 は DS なしでは開始しない。試験 22 件（Fake） | 本物の cgroup v2・systemd・別の OS 利用者での確認、Docker との接続。**安全の条件は未達成** |
| **D20：S-R04** | 実装と試験（`c4c48d7`、審査待ち）。記録は `SG1_AND_SR04_PLAN.md` の 1.5 | 完了した WP-08 の読み取りだけからの入力の束と、`workspace_ref` との照合。P2 の束の確認。P2 と P1 の取り出しの上限。信頼しない出力（D4）。WP-08 の書き込みの提案だけで、承認、内容の一致、REPLACE の照合、途中の障害は OUTCOME_UNKNOWN と保留。試験 24 件 | Docker への受け渡しと取り出し |
| **D20：S-R02・S-R03 の統合、採点の仕様、E-5・E-6** | 試験（`7c51a46` ほか）と文書 | 心拍、BrokerClient、Broker、DS の全経路の試験 4 件。30 件の採点の仕様、フィクスチャの設計、見つけた点。E-5 の承認の案、E-6 の条件 | — |
| **D21：DS-01〜05、Docker と DS の接続** | 実装と試験（`160d5c7`、`53afc32`、審査待ち）。記録は `DEADLINE_SUPERVISOR_DESIGN.md` の 12章 | 明示の初期化と記録の欠損の FAIL_SAFE、独立の head・flock・ファイルの検査・壊れた記録の後も期限を強制、開始を証明できないものは監視を続ける（EXPIRED_UNSEEN など）、作成と開始の分離、コンテナの ID と Receipt のラベルと /proc の cgroup の照合（NOT_A_MEMBER で停止） | 本物の cgroup v2・systemd・別の OS 利用者。**A1 の配置（DS-05）は未解決**。記録の一貫した巻き戻しと root の改ざんは主張しない |
| **D21：S-R04 の Docker の入出力** | 実装と試験（`d592aec`、審査待ち）。記録は `SG1_AND_SR04_PLAN.md` の 1.6 | P1 の inbox への1回の書き込み、P2 の確かめ直し、読みだけの `/in`、標準の出力の `AGENTCORE-OUT` の行からの限られた取り出し（ログは 1 MiB）、反映は WP-08 の経路だけ | 別の OS 利用者（`agentcore-ipc`）での受け渡し、cgroup v2 と MAC の下での同じ経路（E-5） |
| **D21：E-5 の準備** | 試験の区分と計画（`a001b26`）。記録は `E5_E6_EXECUTION_PLAN.md` の4章 | `e5` の 16 件。適合しない環境では選ばず E5_NOT_RUN と理由を表示（この環境では 16 件が未実行） | E-5 の実行（未承認）。CI は変えていない |
| **D21：資産・Template・Workflow** | 設計とロードマップ（`4d08f0a`）。記録は `docs/design/core-extensions/ASSET_TEMPLATE_WORKFLOW_DESIGN.md`、`ROADMAP.md` の 0.3 | 5.1〜5.7 の設計、AW.N1〜N7（案）、Phase 4〜8 への位置付け、21 の WP の案 | 実装（Phase 4〜8、各 Phase の承認） |
| **D22：E-5 の準備** | 実装と試験（`b79c6f2`、`865cd22`、`6fa914d`、`86a0a29`、審査待ち）。記録は `E5_E6_EXECUTION_PLAN.md` の5章、`SG1_AND_SR04_PLAN.md` の 1.7 | Docker の入出力の残り（回帰の試験 16 件）。E-5 の試験 31 件（A1 の8件を含む）。CI の定義の試験、判定の試験。setup は runner の外で拒否 | E-5 の実行（未承認）。A1 の配置（E-5 の結果で判断）。Supervisor 付きの Docker の試験（今の配置では失敗の見込み） |
| **D23：E-5 の実行** | run `46166454491`（1回）。記録は `docs/reviews/E5_RUN_46166454491.md` | A1 FEASIBLE（E-5 の仮説の配置）。MAC の強制（実際のコンテナ）、OS の分離、DS の停止と復旧（4件）、自己診断の9項目、ネットワークの隔離、S-R04 の入出力（開発のモード）が runner の上で成功 | Supervisor 付きの Docker（未達成）。本番の A1 の配置。CI の判定の手順の不具合 |
| **D24：A1 の正式な実装と E-5 の残りの修正** | 実装と試験（`7b96680`〜`6d72983`、審査待ち）。記録は `DEADLINE_SUPERVISOR_DESIGN.md` の13章、`E5_E6_EXECUTION_PLAN.md` の6章 | 所属の判定（16）、A1 の契約（14）、Docker の CgroupParent（3、sandbox）、配置と MAC（7）、判定と CI の定義（31）。この環境の全試験は成功 | cgroup v2・systemd・MAC の下での A1 の製品の動作、独立の停止、DS の再起動の扱い（次の E-5） |
| **D27：E-5 の2回目** | run `46186806052`（1回）。記録は `docs/reviews/E5_RUN_46186806052.md` | A1 FEASIBLE、配置と所属の判定（NOT_A_MEMBER は再発せず）、MAC と閉じ込め、OS の分離、P2 の停止とコンテナの中の時間切れの区別、DS の異常終了の後の停止（systemd）、既存の試験の再実行 10、証拠の完全さ | 独立の停止（試験の不具合）、自然な終了（同）、DS の再起動の4件（probe の不具合で未確認） |
| **D28：E-5 の試験の不具合の修正** | 試験・probe・証拠の収集の修正（審査待ち）。記録は `docs/reviews/D28_E5_TEST_FIXES.md` | 判定の関数（`e5_judge.py`）と回帰の試験 43 件（手元で成功）。固定の 39 件と基準は変えていない | 修正の後の E-5 の 39 件（未実行。3回目の実行の承認が要る） |
| **D29：E-5 の3回目** | run `46190511330`（1回）。記録は `docs/reviews/E5_RUN_46190511330.md` | 39/39 成功。A1 FEASIBLE、Supervisor 付きの Docker と独立の停止 ACHIEVED、再起動と期限の復元、自然な終了、証拠の完全さ | 主プロセスだけの異常終了の後のコンテナの停止（未観測）。E-6（SG-1） |
| **D31：D30 の指摘への対応** | 修正（`2cc5baf`〜`ba9e5e8`、審査待ち）。記録は `docs/reviews/D31_D30_FIXES.md` | D30-01〜05 の修正と回帰の試験 63 件（開発の環境）、E-6 の計画の整理 | 修正の後の E-5、候補の 2 件、別の UID の inbox の受け渡し、Codex の再審査 |
| **D32：残る条件と E-5 の拡張の準備** | 修正（`1bec442`、`2084a91`、審査待ち）。記録は `docs/reviews/D32_D31_RESIDUAL_AND_E5_41.md` | 停止の確認の期間の受付の拒否（7件）、41件の一覧と 19 項目の必須の証拠（18件）、開発の環境の全試験 | 修正の後の E-5（41件）、Codex の再審査、D30 の原文との照合 |
| **D33：E-5 の実行の前の最終の確認** | 判定と証拠の型の強化（`6ae2a84`、審査待ち）。記録は `docs/reviews/D33_E5_FINAL_CHECK.md` | 異常終了の判定の強制（44件）、証拠 19 項目の型（51件）、8 種類の検査 | 実環境の 41 件、主プロセスだけの異常終了の製品の不具合の候補 |
| **D34：異常終了の時の停止の保証（D33-R01）** | unit の停止の設定（`bbeb26b`、審査待ち）。記録は `docs/reviews/D34_D33_R01_FIX.md` | 設定の静的な検査、E-5 の準備の確認、記録の SIGKILL の試験（7件） | 実際の systemd の環境の動き、journal の記録の有無、E-5 の 41 件 |
| **D35：E-5 の4回目** | run `46272039292`（1回）。記録は `docs/reviews/E5_RUN_46272039292.md` | 40/41 成功。A1 FEASIBLE、独立の停止 ACHIEVED、再起動と期限の復元、自然な終了、unit 全体の停止（B）、証拠の完全さ | 主プロセスだけの異常終了（A：停止の主体を証明できず不合格）、D33-R01 の判定上の解消、有効な RestartSec・WatchdogSec |
| **D36：停止の主体の証拠（D35-R01）** | 試験の側の観測と証拠（`55a0f65`、審査待ち）。記録は `docs/reviews/D36_D35_R01_STOP_SENDER.md` | 送り手の判定と回帰の試験（30件）、有効な設定の 7 項目の収集 | runner での tracefs の利用の可否、E-5 の 41 件 |
| **D37：停止の主体の証拠の最終確認** | 完全性・識別・再利用・対応・後処理の修正と回帰の試験（審査待ち）。記録は `docs/reviews/D37_STOP_SENDER_EVIDENCE.md` | 回帰の試験 73 件、8 種類の検査 | runner での tracefs の利用の可否と挙動、E-5 の 41 件 |
| **D38：E-5 の5回目** | run `46278579653`（`cc9c2e6`）、41/41 合格、A・B とも停止の主体を証明（審査待ち）。記録は `docs/reviews/E5_RUN_46278579653.md` | 成果物 `15316418985` の digest と manifest の照合 | Codex の独立の再審査、オーナーの受入 |
| **D39・D40：独立の再審査の指摘への対応** | D39-R01〜R03 の修正（`b26b850`、審査待ち）。記録は `docs/reviews/D40_D39_FIXES.md` | 回帰の試験 70 件、全試験 2 回（3 348 件ずつ）、行列の 10 種類 | 修正の後の E-5、Codex の再審査と D38 の成果物の独立の検証、D39 の資料の受領 |
| **D41：D39-R02 の残る安全の条件** | 識別に結び付けた操作、開始の不明、記録していないプロセス（`c968fc7`、審査待ち）。記録は `docs/reviews/D41_D39_R02_RESIDUAL.md` | 回帰の試験 24 件、全試験 2 回（3 372 件ずつ）、行列の 10 種類 | 修正の後の E-5、Codex の再審査 |
| **D42：E-5 の6回目** | run `46296763971`（`893f4e6`）、41/41 合格、A・B とも停止の主体を証明、CPU の完全性を再計算で確認（審査待ち）。記録は `docs/reviews/E5_RUN_46296763971.md` | 成果物 `15323849764` の digest と manifest の照合 | Codex の独立の再審査、E-6 の確認の事項（消失・入れ替え・拒否の経路） |
| **D43〜D51：独立の審査と証拠の受け渡し** | D42 の指摘の修正（`bfd9b44`：Planner の一致の検査と、停止の確認の経路の断定の訂正）、元の ZIP の非公開の保管（D48、`agent-core-evidence` の `d341b91`）、独立の照合（D49・D50）、修正の同期（D51） | D43・D45・D49・D50 の審査が PASS | E-5 の正式な受入 |
| **D52：E-5 の受入の判断の資料** | 審査の結論の受入の記録と、受入の判断の資料（文書だけ）。記録は `docs/reviews/D52_E5_ACCEPTANCE_PREPARATION.md` | 文書の検査、秘密情報の検査 | オーナーの E-5 の受入、E-6 の計画の承認 |
| **D53：E-5 の正式な受入と E-6 の計画** | E-5 の正式な受入の記録（承認した範囲に限る）と、E-6 の実装と実行の計画（文書だけ）。記録は `docs/reviews/D53_E6_PLAN.md` | 文書の検査、秘密情報の検査 | E-6 の計画の独立の審査、オーナーの E-6 の判断 |
| **D54〜D55-B：E-6 の計画の訂正** | D54 の独立の審査の指摘 R01〜R07 の受入（D55-B）。D55-A：この session では元の資料がなく受け渡しを止めた。D55-A3：別の環境から非公開の証拠のリポジトリへ受け渡し（`e46f42f`）。D55-B：文書だけの訂正の案と、過去の資料の照合。記録は `docs/reviews/D55_E6_PLAN_REVISION.md` | 証拠のハッシュの照合、文書の検査、秘密情報の検査 | Codex の限定の再審査、オーナーの判断 |
| **D56〜D57：E-6 の計画の最後の限定の訂正** | D56 の独立の審査（D54-R07 は RESOLVED、R01〜R06 は一部の解消、必須の指摘 D56-01〜05）。D57：オーナーが D56 を受け入れ、DL-1 は案 A、SC-1・SC-2 は延期。文書だけの訂正の案。記録は `docs/reviews/D57_E6_PLAN_FINAL_CORRECTIONS.md` | 文書の検査、秘密情報の検査 | Codex の限定の再審査、オーナーの判断 |
| **D58〜D59：E-6 の限定の実装** | D58 の条件つきの受入。D59：I-1（`c9f6449`）と I-2 の実装。記録は `docs/reviews/D59_E6_IMPLEMENTATION.md` | 偽の部品・合成のデータの試験、ruff・mypy・import-linter、秘密情報の検査 | R-1 の独立の審査、オーナーの判断 |
| **D60〜D61：D60 の指摘の訂正** | D60 の独立の審査（FAIL、R01〜R11）。D61-A（`06f7df4`）と D61-B の訂正と I-2 の残りの実装。記録は `docs/reviews/D61_D60_CORRECTIONS.md` | 修正の前の反例の再構成、偽の部品と合成のデータの試験、ruff・mypy・import-linter、秘密情報の検査 | D62 の独立の再審査、オーナーの判断 |
| **D62〜D63：D62 の指摘の訂正** | D62 の独立の審査（FAIL、D62-01〜11）。D63-A（`89b54d0`）と D63-B の訂正と、環境に依存しない I-2 の完成。記録は `docs/reviews/D63_D62_CORRECTIONS.md` | 修正の前の反例の再現、偽の部品と合成のデータの試験（影響のある 74 ファイルで 1610 成功）、ruff・mypy・import-linter、秘密情報の検査 | D64 の限定の独立の審査、オーナーの判断 |
| **D64〜D65：D64 の指摘の訂正** | D64 の独立の審査（FAIL、D64-01〜07）。D65-A（`82d7be5`）と D65-B の訂正と、環境に依存しない I-2 の完成。記録は `docs/reviews/D65_D64_CORRECTIONS.md` | 修正の前の反例の再現（`a54bdce`）、偽の部品と合成のデータの試験、ruff・mypy・import-linter、秘密情報の検査 | 独立の審査、環境の準備の承認、オーナーの判断 |
| **D66〜D67：D66 の指摘の訂正** | D66 の独立の審査（D65 の製品は CONDITIONAL_PASS、証拠の判定器は FAIL、W1〜W12 は FAIL）。D67-A（`7d06860`・`5d69ffd`・`1a3ef61`）：D66-01〜04 の共通の部分。D67-B は別のブランチ。記録は `docs/reviews/D67_D66_CORRECTIONS.md` | 修正の前の反例の再現（`0bf3778`）、偽の部品と合成のデータの試験（対象の組で 352 件成功）、ruff・mypy・import-linter、秘密情報の検査 | 独立の再審査、環境の準備の承認、オーナーの判断 |
| **D68：環境に依存しない統合（母集団の三つの区分）** | オーナーの判断（D68）の母集団の区分、動的な割り当て、共通の受入の照合、run と終了処理の上限、CPU の証拠の契約。D68-A（`7dc71b3`・`15eaa73`）。D68-B は別のブランチ。記録は `docs/reviews/D68_POPULATION_INTEGRATION.md` | 偽の部品と合成のデータの試験（対象の組で 476 件成功）、ruff・mypy・import-linter、秘密情報の検査 | D67 と D68 の合同の独立の再審査、オーナーの判断 |

## 3. オーナーの方針（2026-11-26）

1. Agent Core は、オーナー自身が使うための、専用の AI の基盤である。
2. 優先する順は、品質、安全性、信頼性、検証可能性、性能、費用の効率、自律性、拡張性。
3. 商用化、課金の仕組み、一般への販売、企業向けの大規模な仕組みは、必須の目標ではない。
4. 初期は、単一のホスト、単一のオーナー、単一のエージェント、モジュラーモノリスにする。ただし、安全のためのプロセスの分離と、独立した評価の環境は保つ。
5. スマートフォンからの状態の確認、承認、停止と、長時間の稼働を重視する。最小限の遠隔操作は、Phase 4 で先に入れる。認証、権限、通信の保護が前提。
6. Service Harness は、本体が完成した後の、独立したサブ機能とする。本体の完成の条件には含めない。

## 4. オーナーの承認を待っている、主な事項

| 時期 | 事項 |
|---|---|
| Phase 1 を始める前 | **承認済み**（`docs/decisions/PHASE_1_APPROVAL.md`）。ADR-0003・0004 と、Docker、FastAPI、Next.js は、承認されていない |
| Phase 1 の正式な完了の前 | **Phase 1 は正式に完了（2026-11-28、D12〜D14）。以下はそれ以前の記録：** **承認済み（2026-11-27、D6〜D11）**：CI の設定だけの `main` への追加、初回の CI（1回、追加の課金なし）、安全性の確認、A.I6・A.I12・A.I17 の条件付きの延期。**承認待ち：** Phase 1 の Technical Gate と Safety Gate の合格（F07 の 1・3 の扱い）、包括的なセキュリティ監査の範囲と時期、P-7 の結果の受入と、残る原因の改善（M4 など）、P-2 の制限の値、P-3、P-4 の設計、Phase 1 の正式な完了、Phase 2 の開始（P-6 の互換性の修正、P-2 の仕組み、M1・M2・M5 は指示により実装済み） |
| 実 API を使う前 | 次の事項。<br>- 予算の管理に使うタイムゾーン（AUDIT-02）<br>- D1 の補足の書き換え（循環を解く。文案は `E_INTEGRATION.md` の31.3）<br>- D5（Run ごとの承認と、月額の上限。文案は同じ）<br>- I10 の書き換え<br>- LiveProvider を有効にする条件<br>- 費用の照合の許容誤差<br>- Anthropic のデータの扱いの方針の確認<br>- 評価の基準と、候補の値<br>- 評価の側の環境 |
| Memory を実装する前 | バックアップの保存の期間、RPO、RTO、独立した複製と証人の置き場所、暗号のライブラリ |

- 全体の一覧は、`RESOLUTION_MATRIX.md` の9章にある。

## 5. 元資料の状況

- 初回 Phase 0 報告書の**全文は、Claude Code の側では受け取っていない。** 使ったのは、独立審査者が伝えた部分だけ。具体的には次のとおり。
  - Context と Memory の章の要約
  - 評価の環境の方針
  - 第7章の Engine の一覧
  - Planning、Model Gateway、Improvement、Orchestration の方針
  - Run ごとの承認と、月額の上限についての、オーナーの決定
- **全文との照合は、行っていない**（A-P6。未完了。延期をオーナーが承認した）。

## 6. リポジトリの状況

- `main`：`d0b8635`（空の初期コミット `aa089ae` に、オーナーの例外の承認で `.github/workflows/ci.yml` の1ファイルだけを加えた。2026-11-27）。GitHub の既定のブランチ。
- `docs/phase-0-design`：設計資料の作業ブランチ。Draft PR #1 で、`main` への変更として提案している。マージはしない。
- `impl/phase-1-foundation`：Phase 1 の実装のブランチ。Phase 1 の承認の記録を含む、設計のコミットから作る。Phase 1 の正式な完了の時点は `92c18c4`。
- `impl/phase-2-evaluation`：Phase 2 のブランチ（`cfb31bf` から作成、2026-11-28）。Phase 2 の変更はこのブランチだけに入れる。WP2-01（`9578626`）、WP2-02（`dd332c8`）、B1A の修正（`b0094a5`）、WP2-03（`b9c0552`）、WP2-04（`f73bdf5`）、S-R02・S-R03（`37d4d6d`）、WP2-05（`aa5d75e`）、WP2-06（`9610dcb`）、WP2-07（`9b2663c`、元の不合格。修正 `2a22082`、結果 `bbbd77e`）、WP2-08（`717c3e2`）、WP2-11（`e15afeb`）、S-R03 の必須化（`8a057b1`）、設計と計画（`f23259b`）、D20 の Deadline Supervisor（`c4e820a`）、S-R04（`c4c48d7`）、統合の試験（`7c51a46`）を実装した。
- タグ `phase-1-complete`：注釈付き、`92c18c4` を指す。手元だけ（リモートへの Push は proxy の HTTP 403 で拒否）。
- holdout のリポジトリ `ken1700-mizui/agent-core-holdout`：作っておらず、接続もしていない。
