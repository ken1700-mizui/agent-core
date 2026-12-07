# Q03：W-C10 の下準備：WP2-01〜08・11 の受入の表（文書だけ）

> 文書の状態：**DRAFT（下準備の案）**。オーナーの受入ではなく、独立の審査でもない。作成：2026-12-07（②、pre-dev）
>
> - W49 の W-C10 と、SG-1 の計画（`docs/design/phase-2/SG1_AND_SR04_PLAN.md` 5 章の 6）の「WP2-01〜08・11 の審査の合格と、オーナーの受入」のための下準備。WP2-09・10 と WP2-12 以後は対象の外。
> - 調べた先頭（2026-12-07 の `git ls-remote` で確かめた値。この文書を書いている間に動いていない）：
>   - A `impl/phase-2-evaluation` **`c15d399abc4c3ab23a9875e9cc7f7956d481e54c`**（試験・再現・文書の読み取りはすべてこの commit）
>   - B `dev/weekend-e6-development` `1c0304aa62f2faa00bc4c25b05f458d12dcf7e8d`（使っていない）
>   - 判定器 `dev/w-c6-judge` `0e519df8d9f0e68ffb36f3f82d41f9b15124fa4b`（凍結。使っていない、push していない）
>   - `main` `d0b8635f234022f5d94c2124c4b6dc8efb62cb5c`
> - この文書で変えたもの：この 1 ファイルの追加だけ。`src/`・`tests/`・既存の文書は変えていない。A・B・判定器には push していない。
> - ラベル：【確認済み】この container で今の A について走らせた・読んだ結果。【提案】②の案（決定ではない）。【推測】確かめていない見立て。【未確認】確かめられなかったこと。
> - **Q04 での追記（2026-12-07）**：各 WP の推奨の下と 12 章の表に、Q03 の後の決定（オーナー：SG-1 の前に受け入れる WP は Sandbox の WP（02・03・04）と WP2-01 の安全の条件、WP2-05・07・08・11 の所見は WP2-12 などの前に直す条件として持ち越す。設計担当：WP2-03・04 の受入は E-6 の対象の commit での合格に結び付ける、MEDIUM 13 本の期限は 13 章の 3 の案どおり、T11-F3・T11-F4 は E-6 の前に①が直す（D120）、WP2-08 の対応表は足す）を書き加えた。推奨と判定はそのまま。
> - 判定の語：**満たす**（今の A で、試験か文書で確かめた）／**満たさない**（今の A で、反する結果を再現した、または条件そのものが未達）／**未確認**（この環境では確かめられない。失敗を見たわけではない）。

## 0. 要約

- **今の A の試験はすべて成功**【確認済み】：既定の集合 **6257 passed・141 deselected**（UID 0・UID 1000 とも rc 0）、そのうち WP2-01〜08・11 の試験 **286 件**はすべて成功。WP2-07 の時間の長い試験（`simulation` の印、34 件）も両 UID で 34 件すべて成功（rc 0）。静的検査（ruff format・ruff check・mypy・lint-imports 10 kept・secret_scan 3 mode）はすべて rc 0。
- **C02 の監査の MEDIUM の所見 13 本を確かめる再現の script 12 本は、今の A でも出力が元の監査と 1 字も違わない**（UID 0・UID 1000 とも）【確認済み】。つまり T03-F1・T04-F1・T04-F2・T08-F1・T08-F2・T12-F1・T13-F1〜F4・C3-N1・T14-F1・T14-F2 は**直っていない**。これらが WP2-01・05・07・08・11 の基準の一部に反する。
- `sandbox` の印の 47 件（WP2-02 の別の OS 利用者 11、WP2-03 の Docker 30、WP2-04 の Docker 6）は、この container に Docker の daemon がなく、起動も許されていないので**走らせていない**【未確認】。WP2-03・04 の受入の条件の中心はこれと、条件に合う環境（AppArmor か SELinux）での P-5 の 18 項目なので、E-6 を待つ。
- 推奨【提案】：**受入してよい** WP2-06。**条件付き** WP2-01・02・07。**まだ** WP2-03・04・05・08・11（理由は 12 章）。
- オーナーの判断が要る点は 13 章（とくに、SG-1 の 6 の「受入」を、Sandbox の WP（02・03・04）と Batch 2 の WP で同じ重さで求めるか）。

## 1. 調べ方

| 何を | どうやって | 結果の置き場（証拠の枝） |
|---|---|---|
| 既定の試験の集合 | 引き継ぎの `run_tests.sh`（`env -i`、`PYTHONPATH=src`、`-W error::ResourceWarning`、`-p no:cacheprovider`、`-m "not privileged and not sandbox and not simulation and not e5 and not e6"`、SIGINT を既定に戻して `SigIgn: 0000000001001000`）。UID 0（basetemp は `/root` の下の 0700）と UID 1000（`setpriv`）の 2 つの clone で | `out/reg_uid0.txt`・`reg_uid1000.txt`、JUnit XML |
| WP ごとの成功の数 | 上の JUnit XML から `test_wp2_0[1-8]_*`・`test_wp2_11_*` を数えた | 2 章の表 |
| WP2-07 の時間の長い試験 | 同じ `run_tests.sh` に `-m simulation` と 3 ファイル（`test_wp2_07_legacy.py`・`_preregistered.py`・`_simulation.py`）を渡した（後の `-m` が前の `-m` に勝つ） | `out/sim_uid0.txt`・`sim_uid1000.txt` |
| 静的検査 | 引き継ぎの `static.sh`（UID 0 の clone） | `out/static.txt` |
| C02 の所見の再現 | agent-core-evidence `claude/agent-core-overnight-audit-2tye3n`（`ff5f11b`）の監査の証拠の tar の中の再現の script 12 本を、**変えずに**写し、今の A の `src`・`tests` に向けて走らせ、元の出力と比べた（UID 0 と UID 1000） | `out/repro_uid0/`・`repro_uid1000/`、`repro/orig_*` |
| 基準 | A の中の文書：`PHASE_2_IMPLEMENTATION_PLAN.md` 2 章（各 WP の 受入の条件・試験の計画・安全の条件）と 2.5・3 章、`D_EVALUATION_COST.md` 16.1・16.2、`ROADMAP.md` 0.1、各 WP の記録（`docs/design/phase-2/WP2-0x_*.md`）、`STATUS.md` 2.2 と追跡の行、`OWNER_DECISIONS.md` D16〜D22・D53 | 各 WP の章 |

- **基準の数え方【提案】**：各 WP の「受入の条件」「試験の計画」「安全の条件」（と、ロールバックの条件のうち試験で確かめられるもの）を 1 行ずつの基準にした。D の 16.1・16.2 の行は、その WP の範囲に入るものだけを足した。WP2-01 の「評価の記録の整合」と WP2-07 の「判定の手順が誤って採用しない」は、計画の表の言葉ではなく、目的（D の 3 章、D 9.2）から②が起こした基準なので【提案】とする。
- **走らせていないもの**：`sandbox`（47 件、Docker の daemon がない。起動は Q03 で許されていない）、`privileged`・`e5`・`e6`（WP の試験にはこの印のものはない【確認済み】）。走らせていない試験を成功に数えていない。
- **C02 の LOW と INFORMATIONAL の所見**は、再現の script を写していないので、今の A では**走らせていない**【未確認】。C02 の時点の判定（多くは UNCONFIRMED）のまま書く。

## 2. 試験の結果（今の A `c15d399`）【確認済み】

| 集合 | UID 0 | UID 1000 |
|---|---|---|
| 既定の集合 | 6257 passed、141 deselected、rc 0（505 s） | 6257 passed、141 deselected、rc 0（499 s） |
| WP2-07 の `simulation`（34 件） | 34 passed、rc 0（269 s） | 34 passed、rc 0（275 s） |
| C02 の再現 12 本 | 12 本とも rc 0、出力は元と同じ | 12 本とも rc 0、出力は UID 0 と同じ |

WP の試験のファイルごと（既定の集合。両 UID とも失敗・エラー・skip は 0）：

| WP | ファイル（件数） | 合計 |
|---|---|---|
| WP2-01 | `evaluation_types` 28、`journal_v4` 54、`ports` 6、`results_store` 20 | 108 |
| WP2-02 | `broker` 33、`broker_process` 6、`sandbox_gate` 9（ほかに `os_users` 11 は `sandbox`、未実行） | 48 |
| WP2-03 | 既定の集合にはない（`docker` 30 は `sandbox`、未実行） | 0 |
| WP2-04 | `p5` 11（ほかに `p5_docker` 6 は `sandbox`、未実行） | 11 |
| WP2-05 | `context_v1` 14 | 14 |
| WP2-06 | `planning` 11 | 11 |
| WP2-07 | `fix` 34、`statistics` 20（ほかに `legacy` 12・`preregistered` 16・`simulation` 6 は `simulation`） | 54 |
| WP2-08 | `experiment_budget` 27 | 27 |
| WP2-11 | `task_catalog` 13 | 13 |
| 計 | | **286** |

関係する他の試験（既定の集合の中、両 UID で成功）：D112 の直し（`test_d112_broker_resilience` 42）、D113（`test_d113_retry_budget` 44、`test_d113_stored_macs` 47）、Phase 1 の Context（`test_wp14_context` 83、`test_wp14_fixes` 35）、Journal の同一性（`test_journal_identity` など）。

C02 の再現の結果（元の出力との差は 0 行。【確認済み】）：

| script | 所見 | 今の A で見えたこと |
|---|---|---|
| `T03/repro_f1_lower_bound_not_counted.py` | T03-F1 | 2 つ目の予約が通り、Run は 13000（上限 10000） |
| `T04/repro_f1_block_not_carried.py` | T04-F1 | 元のホームは blocked、後継のホームは blocked でなく試行を受け付ける |
| `T04/repro_f2_lower_bound_across_homes.py` | T04-F2 | 実験の確定の合計 13000（上限 10000）、`check_chain` は completable |
| `T08/repro_hidden_trigger.py` | T08-F1 | 隠した trigger のある journal が開け、保存されていない event の追記が成功を返す |
| `T08/repro_hidden_trigger_budget.py` | T08-F1 | 隠した trigger で上限が 9000000000 に書き換わる |
| `T08/repro_home_chain_replay.py` | T08-F2 | 重複した解決の行が受け入れられ、`repair()` の後に上限 10200（正しくは 9600） |
| `C3/repro_t12_f1.py` | T12-F1 | `hidden_tests_ref` が無い HIDDEN_TESTS のタスクで固定と照合が通る |
| `C3/repro_t13_f1.py` | T13-F1 | L＝0・有意でない区間で IMPROVED_CONFIRMED、`decide()` が採用 |
| `C3/repro_t13_f1_adj.py` | C3-N1 | 負の `delta_imp` の登録が通り、区間が 0 より下でも採用 |
| `C3/repro_t13_f2.py` | T13-F2 | NaN が受け入れられ、NaN の区間で IMPROVED_CONFIRMED |
| `C3/repro_t13_f3_f4.py` | T13-F3・F4 | 1 試行に食い違う採点 4 つ、登録していない指標の分析、違反のある試行での ADOPT、食い違う 2 つの判断がすべて受け入れられる |
| `C4/t14_repro.py` | T14-F1・F2 | 必須の tool の組が落ちる。引き継ぎの後の作り直しで利用者の発言と承認した規則が消え、それでも Context は組み上がる |

## 3. WP2-01 型・契約・評価の記録・Journal v4

**目的**：評価の記録（D の 3 章）、Step の版の記録（A.I11）、新しい接続口を、型と試験で先に固める（計画 2 章の WP2-01）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 既存の試験と新しい試験が成功（計画：受入の条件） | 満たす【確認済み】 | 既定の集合 6257 件が両 UID で成功。WP2-01 の 108 件を含む |
| 2 | v3 の Journal の状態が変わらない、Phase 1 の同一性（S1）を保つ（計画：受入の条件・試験の計画・ロールバックの条件） | 満たす【確認済み】 | `test_phase1_journals_open_with_the_same_meaning`、`test_rebuild_is_identical_for_v3_and_v4_bodies_of_the_same_history`、`test_v3_bytes_have_no_provenance_key`、`test_v4_after_v3_is_accepted_but_v3_after_v4_is_refused`、`test_a_reader_without_v4_refuses_v4_journals_unchanged`、`test_journal_identity` |
| 3 | `spec_hash` の決定性（計画：試験の計画） | 満たす【確認済み】 | `test_spec_hash_is_deterministic_and_covers_every_field`、`test_freeze_returns_the_spec_hash_and_is_idempotent` |
| 4 | 固定の後の変更の拒否 100%（計画：試験の計画、D 16.1「事前登録の固定」） | 満たす【確認済み】 | `test_a_changed_spec_is_refused_after_freezing`、`test_records_need_a_frozen_spec_and_its_rules` |
| 5 | Results Store の連鎖の改ざんの拒否（計画：試験の計画） | 満たす【確認済み】 | `test_a_changed_store_is_refused_when_opened`、`test_rows_cannot_be_changed_in_place`、`test_hash_chain_covers_the_provenance` |
| 6 | 評価の記録が整合した形でしか入らない：1 試行に 1 つの採点、分析と判断が事前登録と保存した試行に結び付く（目的：D の 3 章、D.V1。【提案】の基準） | **満たさない**【確認済み】 | T13-F3・T13-F4 を今の A で再現（2 章） |
| 7 | 評価の記録を Agent の経路から書けない（計画：安全の条件、D.V4・D.V8） | 満たす【確認済み】 | import の契約「WP2-01: the agent path never imports the evaluation store or ports」を含む 10 kept |

**残る所見**：

| 所見 | 重さ（C02） | 今の A | 追跡 | E-6・SG-1 の前に直すか【提案】 |
|---|---|---|---|---|
| T13-F3 食い違う採点を 1 試行に複数 | MEDIUM | 再現【確認済み】 | STATUS 17 行の未解決の一覧 | 要らない。WP2-12（Runner が Results Store に書く）の前に直す |
| T13-F4 分析・判断が事前登録と試行に結び付かない | MEDIUM | 再現【確認済み】 | 同上 | 要らない。WP2-12・14 の前に直す |
| T08-F1 Journal の形の検査が `sqlite_` の名前を飛ばす（`writable_schema` を使える手元の改ざん者が前提） | MEDIUM | 再現【確認済み】 | 同上 | 要らない【推測：E-6 の攻撃者は sandbox の中の作業で、Journal のファイルに触れない】。Phase 3A の前に直す |
| T13-F5（同じ run_id を複数の試行に）、T13-F6（登録の設定を検査しない） | LOW | 未実行【未確認】 | **追跡の行なし** | 要らない。T13-F6 は C3-N1（MEDIUM）と同じ直しで扱う |

**推奨【提案】：条件付き**。型・Journal v4・凍結・連鎖は基準を満たす。条件は、T13-F3・F4 を WP2-12 の前に直すこと（Results Store を正式の判断に使う前）。E-6・SG-1 の前に直す必要はない。

**決定（2026-12-07、Q04 で追記）**：SG-1 の前に受け入れるのは WP2-01 の**安全の条件**（基準 7）（オーナー）。T13-F3・F4 は WP2-12・14 の前に直す（設計担当：MEDIUM の期限は 13 章の 3 の案どおり）。T08-F1 は Phase 3A の前。

## 4. WP2-02 P2 Broker と SandboxPort（偽の Sandbox）

**目的**：C1 の 2.1 のプロセスの分離（P1 と P2）を、Docker なしで先に作る。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 偽の Sandbox で、Phase 1 のゲートの経路（Permit、Receipt、報告）が P2 を通って動く（計画：受入の条件） | 満たす【確認済み】 | `test_the_gate_path_runs_through_p2` ほか `test_wp2_02_sandbox_gate` 9 件 |
| 2 | IPC の契約の各項目（P-5 の G の偽の側。`SO_PEERCRED`、種類の限定、ID の対応、`start` は 1 回、古い `owner_epoch` の拒否、MAC、大きさ）（計画：試験の計画） | 満たす【確認済み】 | `test_a_receipt_starts_once`、`test_a_lost_response_never_leads_to_a_second_run`、`test_a_reaped_receipt_never_starts_again`、`test_an_older_owner_epoch_is_refused_and_stays_refused_after_a_restart`、`test_a_request_from_another_user_is_refused`、`test_malformed_requests_are_refused_without_any_change`、`test_a_peer_of_another_uid_is_refused_by_p2` |
| 3 | Receipt の MAC のない `start` の拒否（計画：試験の計画） | 満たす【確認済み】 | `test_an_unauthenticated_request_cannot_raise_the_epoch`、`test_the_client_refuses_an_unauthenticated_or_mismatched_answer` |
| 4 | AF_INET を開こうとすると失敗（計画：試験の計画） | 満たす【確認済み】 | `test_no_internet_socket_in_the_client_or_the_broker`、`test_the_client_only_opens_unix_sockets`、import の契約「Phase 1: … no network …」 |
| 5 | P2 が止まったときに新しい実行が拒否される（P-5 の D）（計画：試験の計画） | 満たす【確認済み】 | `test_a_broker_that_is_not_running_is_refused_before_sending`、`test_an_unreachable_broker_refuses_before_sending`、`test_an_unavailable_broker_aborts_before_dispatch_and_releases_the_hold` |
| 6 | P1 は Docker の API を持たない。P2 は Journal に書かない（計画：安全の条件） | 満たす（静的）【確認済み】 | import の契約「WP2-02: no agent_core module imports the P2 broker」「WP2-02: the P2 broker uses only agent_core.types: no journal, ledger, runtime, network or process」 |
| 7 | P1 と P2 を別の OS 利用者で動かす（S-6、D15。STATUS 2.2 の「確かめていないこと」） | **未確認** | `test_wp2_02_os_users.py` 11 件は `sandbox` の印で、この環境では走らせていない |

**残る所見**：

| 所見 | 重さ | 今の A | 追跡 | E-6・SG-1 の前に【提案】 |
|---|---|---|---|---|
| T11-F1・C2-N1（Docker の一時的なエラーで P2 の watchdog か `serve()` が終わる）、T23-F1（非 ASCII の mac で `serve()` が終わる）、T23-F3 | MEDIUM・LOW | D112・D113 で訂正済み（**内部受入前**）。直しの試験（`test_d112_broker_resilience` 42、`test_d113_retry_budget` 44、`test_d113_stored_macs` 47）が両 UID で成功【確認済み】 | STATUS 139・140 行 | 直しの**内部受入**を E-6 の前に済ませる |
| T11-F5（大きな COLLECT の返事で P2 が落ちる） | MEDIUM | D112 で、非 ASCII の名前の出力は拒否のまま（直しを延ばした） | STATUS 145 行（追跡） | 要らない（E-6 の仕様は ASCII の名前だけ。D57 の 14 章） |
| T07-F2 の残りと要求ごとの上限の残り | MEDIUM | 一部を D118 で区切った | STATUS 146 行（Phase 4 の前） | 要らない（決定どおり） |
| T11-F2（inbox の FIFO で `prepare` が止まる）、T11-F4（inbox がないと任意の `workspace_ref` を受け付ける） | LOW | 未実行【未確認】 | **追跡の行なし** | E-6 の前に要るかは【未確認】。T11-F4 は承認していない入力で走る話なので、E-6 の仕様の入力の経路に当たるかを設計担当が確かめるのがよい |

**推奨【提案】：条件付き**。偽の Sandbox での契約はすべて満たす。条件は、(a) 別の OS 利用者の試験 11 件を条件に合う環境（E-6）で成功させること、(b) D112・D113 の直しの内部受入。

**決定（2026-12-07、Q04 で追記）**：Sandbox の WP として SG-1 の前に受け入れる（オーナー）。T11-F4（LOW、承認していない入力で走る）は E-6 の前に①が直す（D120。設計担当）。

## 5. WP2-03 Docker の Sandbox

**目的**：C1 の 8 章の Sandbox を、自己診断とコンテナごとの照合とともに作る。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 自己診断が 1 つでも落ちると、コードを実行するツールがすべて拒否される（計画：受入の条件） | **未確認** | `test_a_failed_self_diagnosis_refuses_every_start`（`sandbox`、未実行） |
| 2 | ホストでの実行の経路がない（計画：受入の条件） | 満たす（静的）【確認済み】 | import の契約「Phase 1: agent_core and its CLI have no … process-spawning code path」「the P2 broker uses only agent_core.types: no … process」 |
| 3 | わざと誤った設定で、起動された件数 0（計画：試験の計画、C1 の 12.2） | **未確認** | `test_a_container_that_differs_from_the_profile_never_starts[override0〜6]`（`sandbox`） |
| 4 | 取り出しの検査（リンク、特殊なファイル、範囲の外、setuid、反映の前の差し替え）（計画：試験の計画） | **未確認** | `test_unsafe_input_is_refused[symlink・fifo・large]` など（`sandbox`）。S-R04 の既定の集合の試験は成功しているが、Docker の上の経路ではない |
| 5 | 回収（残ったもの 100%）（計画：試験の計画） | **未確認** | `test_after_a_p2_crash_leftovers_are_adopted_and_deadlines_still_apply`（`sandbox`） |
| 6 | `--network none`、`--cap-drop=ALL`、`no-new-privileges`、読み込み専用のルート、非 root、ソケットなし、ダイジェストの固定（計画：安全の条件） | **未確認** | `test_the_isolation_checks_hold_inside_the_container[…]`（`sandbox`） |
| 7 | `sandbox` の試験は Docker がなければ失敗し、スキップしない（計画：実装の範囲・2.5） | 満たす（静的）【確認済み】 | `tests/conftest.py` 174 行が `pytest.fail("SANDBOX_NOT_RUN: …")` |

- E-5（D53）は `893f4e6` だけで受け入れた。`893f4e6` は今の A の祖先で、その後 115 commit、`src/` で 23 ファイル・約 4000 行、うち `src/agent_core_broker/` で 5 ファイル・624 行が足された【確認済み】。E-5 の固定の 41 件に上の `sandbox` の試験のどれが入るかは、E-5 の記録（`docs/reviews/E5_RUN_46296763971.md`）からは読み取れなかった【未確認】。

**残る所見**：T11-F3（コンテナの開始の前の閉じ込めの検査が、読み込み専用のホストの bind（docker.sock）、DeviceCgroupRules などを見ない。LOW、C02 で UNCONFIRMED）。今の A では未実行【未確認】、**追跡の行なし**。【提案】E-6 の前に直すか、E-6 の確認の事項に入れる（読み込み専用の docker.sock の bind は Sandbox の脱出に直結する種類なので、LOW のまま放っておかない方がよい【推測】）。

**推奨【提案】：まだ**。受入の条件の中心（1・3〜6）は条件に合う環境の `sandbox` の試験で、今の A では確かめていない。E-6 の合格を待つ。

**決定（2026-12-07、Q04 で追記）**：Sandbox の WP として SG-1 の前に受け入れる（オーナー）。受入は E-6 の対象の commit での合格に結び付ける（設計担当。W49 の W-C10b）。T11-F3 は E-6 の前に①が直す（D120。設計担当）。

## 6. WP2-04 P-5：A.I17 の監視と時間の上限

**目的**：信頼しないコードを止める仕組み（D11、P-4 の確定案）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | P-5 の 18 項目がすべて成功（条件に合う環境で）（計画：受入の条件、SG-1） | **未確認** | 既定の集合の `test_wp2_04_p5` 11 件（項目 1・2・4・5・6・7・C・F と P1 の上限・候補の値）は両 UID で成功【確認済み】。Docker の項目（3・8・9・10・A・B・E・H）は `test_wp2_04_p5_docker` 6 件と `test_wp2_03_docker` で、G の実の側は `test_wp2_02_os_users` で、どれも `sandbox`、未実行。条件に合う環境での実行は E-5（`893f4e6`）だけで、再認定は E-6（OD-87-12 案 A） |
| 2 | 障害ごとの保証の表を「試験で確認」か「保証しない」に更新し、確かめていないものを保証済みと記録しない（計画：受入の条件） | 満たす【確認済み】 | `WP2-04_P5.md` 3 章（P2 が止まった間はコンテナの停止を保証しない、P1 と P2 の両方が止まったら何も保証しない、と書いている）、STATUS 2.2（HIGH として残す） |
| 3 | 停止の確認までは保留を維持し、新しい Permit を出さない（計画：安全の条件） | 満たす（偽の Sandbox）【確認済み】 | `test_item4_an_owner_stop_leaves_the_attempt_unknown_with_its_hold`、`test_a_stop_that_is_not_confirmed_is_an_unknown_outcome`、`test_recovery_after_an_unknown_sandbox_outcome_keeps_the_hold` |

**残る所見**：

| 所見 | 重さ | 今の A | 追跡 | E-6・SG-1 の前に【提案】 |
|---|---|---|---|---|
| T07-F1（Supervisor の最初の kill が約 900 ms 遅れる） | MEDIUM | D112 で訂正済み（内部受入前） | STATUS 139 行 | 直しの内部受入を E-6 の前に |
| T07-F2 の残り | MEDIUM | 一部を D118 で区切った | STATUS 146 行（Phase 4 の前） | 要らない（決定どおり） |
| T05-F01（P1 の監視の鮮度と CANCELLING・RECOVERING の期限が壁時計に依る） | LOW | 未実行【未確認】 | **追跡の行なし** | 【未確認】S-R02 の boot の時計は P2 と DS の側の直しで、P1 の監視の側に効くかは確かめていない。E-6 の確認の事項に入れるか、追跡の行を足すのがよい |
| T09-F1〜F4（DS の記録の読み取りの扱い） | LOW・INFO | 未実行【未確認】 | T09-F1 は D113 の文書 113 行で「別に追跡」。F2〜F4 は追跡の行なし | 要らない【推測】（記録の破損の扱いで、期限の強制そのものではない） |

**推奨【提案】：まだ**。中心の基準（18 項目を条件に合う環境で）は E-6 でしか確かめられない。E-6 が合格したら、2・3 とあわせて受入に進める。

**決定（2026-12-07、Q04 で追記）**：Sandbox の WP として SG-1 の前に受け入れる（オーナー）。受入は E-6 の対象の commit での合格に結び付ける（設計担当。W49 の W-C10b）。

## 7. WP2-05 Context Engine v1

**目的**：B1 の v1（ST1・ST2 の置き換えと切り詰め、取り直し、引き継ぎ、構造化した要約の仕組み）（ROADMAP 0.1）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | B1 の v1 の項目の試験の合格（計画：受入の条件、ROADMAP 0.1） | 満たす【確認済み】 | `test_wp2_05_context_v1` 14 件が両 UID で成功 |
| 2 | 上位の命令と安全の制約が切り詰められない（計画：試験の計画、B1） | **満たさない**【確認済み】 | `test_instructions_and_user_messages_are_never_compacted` は成功するが、T14-F2 を再現：引き継ぎの後の作り直しで、利用者の発言と承認したプロジェクトの規則が要約に引かれていないと消える（B1 5.2 に反する） |
| 3 | 決定性（計画：試験の計画） | 満たす【確認済み】 | `test_compaction_is_deterministic_and_hashed`。T14-F6（ハッシュが出どころ・優先度・種類を見ない、同点の順が入力の順に依る。LOW）は未実行【未確認】 |
| 4 | 予算の推定（計画：試験の計画） | 満たす【確認済み】 | `test_below_the_thresholds_nothing_changes`、`test_st1_…`、`test_st2_…`（`estimate_text` で閾値を確かめる） |
| 5 | 取り直しの正しさ（計画：試験の計画） | 満たす【確認済み】 | `test_st1_clears_old_tool_results_and_keeps_pairs_and_provenance`・`test_st2_…` の中で handle から元の文を取り直す（ST6） |
| 6 | B1 の権限の階層、ProtectedFact を保つ（計画：安全の条件） | **満たさない**【確認済み】 | T14-F1 を再現：engine が必ず残すとする今の tool の呼び出しの組・未完の呼び出しを、圧縮が落とし、記録もされず、Context は組み上がる。T14-F2 も同じ |
| 7 | Phase 1 の Context の試験が変わらない（計画：ロールバックの条件） | 満たす【確認済み】 | `test_wp14_context` 83、`test_wp14_fixes` 35 が両 UID で成功 |

**残る所見**：T14-F1・T14-F2（MEDIUM、STATUS 17 行の未解決の一覧）。T14-F3〜F7（LOW・INFO、**追跡の行なし**、未実行）。T23-F4（Context の予算と ModelContent の文字の上限の食い違い、LOW、追跡の行なし）。

- E-6・SG-1 の前に直すか【提案】：要らない。圧縮はまだ本番の経路に入っていない【確認済み：今の A の `src/` で `compaction` の名を含むのは `context/compaction.py` 自身だけで、Agent のループからも CLI からも呼ばれていない】。圧縮を Agent のループに入れる前（WP2-10・12 の前）に直す。

**推奨【提案】：まだ**。安全の条件（6）と B1 の中心の試験の計画（2）に反する結果を、今の A で再現した。

**決定（2026-12-07、Q04 で追記）**：SG-1 の前の受入の対象にしない。所見は WP2-12 などの前に直す条件として持ち越す（オーナー）。T14-F1・F2 の期限は、圧縮を Agent のループに入れる前（設計担当：13 章の 3 の案どおり）。

## 8. WP2-06 Planning Engine v1

**目的**：難易度の判定、`complex` の計画、上限付きの計画の立て直し（E の 7.1）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 0.1 の Planning v1 の試験の合格（計画：受入の条件） | 満たす【確認済み】 | `test_wp2_06_planning` 11 件が両 UID で成功 |
| 2 | 判定の規則（計画：試験の計画） | 満たす【確認済み】 | `test_difficulty_rules` |
| 3 | 計画の上限、立て直しの上限（計画：試験の計画） | 満たす【確認済み】 | `test_revisions_are_bounded`、`test_a_revision_beyond_the_remaining_budget_is_refused`、`test_a_revision_cannot_go_back_in_version_or_reuse_one` |
| 4 | 不要な計画を作らない（`simple`）（計画：試験の計画） | 満たす【確認済み】 | `test_a_simple_task_gets_the_fixed_three_step_plan`（`simple` は Phase 1 のループの 3 段だけ。`WP2-06_PLANNING_V1.md` 10 行） |
| 5 | 計画は提案だけで、実行の権限は PDP と Permit だけ（計画：安全の条件） | 満たす【確認済み】 | `test_the_planner_has_no_runtime_authority`、import の契約 10 kept |
| 6 | `simple` の今の動作が変わらない（計画：ロールバックの条件） | 満たす【確認済み】 | Planner は Agent のループに組み込まれていない（STATUS 2.2）。Phase 1 のループの試験は既定の集合で成功 |

**残る所見**：C02 に WP2-06 の所見はない。STATUS 2.2 の「確かめていないこと」：Agent のループへの組み込み、実モデルの計画。実装の範囲の「計画の費用を予算に数える」は組み込みの後の話で、今の A では確かめていない【未確認】。

**推奨【提案】：受入してよい**（基礎の実装として。組み込みは後の WP の受入で確かめる）。

**決定（2026-12-07、Q04 で追記）**：オーナーの決定に WP2-06 の名は無い。SG-1 の前に受け入れる WP（02・03・04 と WP2-01 の安全の条件）に入らず、D19・D20 の基礎の受入のまま【確認済み：決定の文】。

## 9. WP2-07 Statistics Engine とシミュレーション

**目的**：D の 8 章の推定と判定、16.1 のシミュレーション（Technical Gate）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 偽陽性の率 ≤ α ＋ モンテカルロの誤差の 3 倍（D 16.1） | 満たす【確認済み】 | `test_wp2_07_preregistered`（`test_one_metric[…]`・`test_the_full_procedure[…]`。事前登録の `WP2-07_PREREGISTRATION.md` の基準を assert する）と `legacy`・`simulation` の計 34 件が、今の A で両 UID で成功。D20 で結果（34 件）を受入済み |
| 2 | 信頼区間の被覆率 0.93〜0.97（D 16.1） | 満たす【確認済み】 | 同上 |
| 3 | 検出力が計画の ±5 ポイント（D 16.1） | 満たす【確認済み】 | 同上 |
| 4 | クラスタの依存で区間の幅が正しく広がり、被覆率を保つ（D 16.1） | 満たす【確認済み】 | 同上 |
| 5 | 決定性（同じ種で同じ結果）（計画：試験の計画） | 満たす【確認済み】 | `test_results_are_reproducible_from_the_seed`、`test_the_data_do_not_depend_on_the_analysis` |
| 6 | 既知の値との照合（計画：試験の計画） | 満たす【確認済み】 | `test_t_quantiles_match_the_table`、`test_more_t_quantiles_match_the_table`、`test_holm_by_hand`、`test_the_exact_permutation_p_value_matches_an_enumeration`、`test_unequal_cluster_sizes_by_hand` |
| 7 | 分析の計画は固定の後に変えない（計画：安全の条件、D.V1） | 満たす【確認済み】 | 固定の後の変更の拒否（3 章の 4）、`test_the_method_follows_the_registered_cluster_threshold` |
| 8 | 判定の手順（D 8・9.2）が、有意でない・壊れた・害のある結果を採用しない（目的：D の 8 章。【提案】の基準） | **満たさない**【確認済み】 | T13-F1（`delta_imp`≤0 で L＝0 の有意でない区間を IMPROVED_CONFIRMED）、T13-F2（NaN が fail-open）、C3-N1（負の `delta_imp` で 0 より下の区間を採用）を今の A で再現 |

**残る所見**：T13-F1・T13-F2・C3-N1（MEDIUM、STATUS 17 行）。T13-F6・T13-F7（LOW、追跡の行なし、未実行）。STATUS 2.2 の「確かめていないこと」（分散 0 の扱い、`time_block`、17〜29 クラスタ、混合効果）は D20 のとおり未検証として残す。

- E-6・SG-1 の前に直すか【提案】：要らない（E-6 は統計を使わない）。`decide()` を Runner や FeatureComparator が使う前（WP2-12・14 の前）、遅くとも Phase 3 の正式な比較の前に直す。T13-F7 は 17〜29 クラスタのシミュレーション（未検証の事項）と一緒に扱う。

**推奨【提案】：条件付き**。D 16.1 の 4 項目は今の A で両 UID で満たした。条件は、T13-F1・F2・C3-N1 を WP2-12・14 の前に直すこと。

**決定（2026-12-07、Q04 で追記）**：SG-1 の前の受入の対象にしない。所見は持ち越す（オーナー）。T13-F1・F2・C3-N1 は WP2-12・14 の前（設計担当）。

## 10. WP2-08 Cost Engine（XTU と評価の予算）

**目的**：評価で使う XTU の予算と、予算の階層の試験（ROADMAP の Technical Gate）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | 予約の階層：どの階層でも上限を超えた件数 0（D 16.1、計画：受入の条件） | **満たさない**【確認済み】 | T03-F1（Run 13000、上限 10000）、T04-F2（実験 13000、上限 10000）を今の A で再現 |
| 2 | ホームの切り替えで上限が増えない（計画：試験の計画） | **満たさない**【確認済み】 | `test_switching_homes_never_raises_the_experiment_cap` は成功するが、T04-F1（元のホームの超過で後継が止まらない）、T04-F2、T08-F2（重複の解決の行の後の `repair()` で 10200）を再現 |
| 3 | 保留が残る（計画：試験の計画） | 満たす【確認済み】 | `test_a_carried_hold_is_resolved_once_and_never_subtracted_twice`、`test_repeated_migration_keeps_the_origin_home` |
| 4 | 調整が 1 回だけ（計画：試験の計画） | 満たす（改ざんのない場合）【確認済み】 | `test_a_crash_after_the_resolution_record_is_repaired_once`、`test_reconciliations_are_checked_and_stored_once`。連鎖の行を書き換えられる場合は T08-F2（2 に数えた） |
| 5 | 締めと開始の間の異常終了（計画：試験の計画） | 満たす【確認済み】 | `test_a_crash_between_closing_and_opening_gives_one_successor` ほか異常終了の 4 件 |
| 6 | 後継の重複の拒否（計画：試験の計画） | 満たす【確認済み】 | `test_only_one_successor`、`test_the_chain_has_one_runner` |
| 7 | 以前の版の DB を開ける（計画：試験の計画、2.5 の停止の条件） | 満たす【確認済み】 | `test_no_stored_format_changes`（保存の形式の版は 8 のまま）、Phase 1 の台帳の試験 |
| 8 | 金銭以外の上限と合計で止まる 100%（D 16.1） | 満たす【確認済み】 | `test_the_experiment_work_cap_is_a_non_monetary_limit`、`test_closing_refuses_new_trials_even_at_zero_cost` |
| 9 | D 16.1 の費用の試験のうち、BillingScheme・照合・打ち切り（12.2）・0 の扱い（12.3）（計画：試験の計画） | **未確認** | `WP2-08_COST_ENGINE.md` 4 章の対応の表にこれらの行がなく、`tests/unit` に BillingScheme を名に持つ試験はない。Phase 1 の費用の試験（`test_qr01_reconcile` など）が一部を受け持つかは確かめていない【推測：一部は Phase 1 で確かめている】 |
| 10 | 試験用の価格表を本番のモードで使わない（計画：安全の条件、D.V14、D 16.2） | **未確認** | 本番のモードはまだない（価格は合成の XTU だけ。`types/cost.py` 81 行）。拒否を確かめる試験は見つからなかった |

**残る所見**：T03-F1・T04-F1・T04-F2・T08-F2（MEDIUM、STATUS 17 行の未解決の一覧）。T04-F3（`check_chain` が実験の上限と比べない、LOW、追跡の行なし、未実行）。D20 の「WP2-12 の統合の条件」9 つ（`WP2-08_COST_ENGINE.md` 6 章）は未解決のまま。

- E-6・SG-1 の前に直すか【提案】：要らない【推測：E-6 の費用は合成の XTU で、上限を超えても実際の支出は生じない】。ただし T03-F1 は Phase 1 の Run の上限にも当たるので、WP2-12（実験の Run を作る）の前、遅くとも Phase 3A（実 API）の前に直す。

**推奨【提案】：まだ**。D 16.1 の「上限を超えた件数 0」（WP2-08 の受入の条件そのもの）に反する結果を今の A で再現した。

**決定（2026-12-07、Q04 で追記）**：SG-1 の前の受入の対象にしない。所見は持ち越す（オーナー）。T03-F1・T04-F1・F2・T08-F2 は WP2-12 の前、遅くとも Phase 3A の前（設計担当）。対応表は足す（設計担当）：`docs/reviews/Q04_C02_LOW_REGISTER.md` の 3 章。

## 11. WP2-11 Task Catalog（dev と、validation の接続口）

**目的**：評価に使う合成のタスクと小さなリポジトリ（D の 5 章、6 章）。

| # | 基準（出典） | 判定 | 根拠 |
|---|---|---|---|
| 1 | タスクの集合の版が固定され、採点のプログラムと結び付く（計画：受入の条件） | **満たさない**【確認済み】 | 集合は候補（CANDIDATE）のまま。`evaluation/dev/0.1.0/` は `tasks.json`・`repos.json` だけで固定の記録はない。30 件の `hidden_tests_ref` はすべて null（うち HIDDEN_TESTS が 22 件）。正式な固定・採点のプログラムの製品の実装は D18〜D22 で「承認しない」 |
| 2 | 分割の間の重複の検査（D 6.3）（計画：試験の計画） | 満たす【確認済み】 | `test_the_overlap_check_finds_same_goal_similar_text_and_shared_repositories`、`test_the_candidates_do_not_duplicate_each_other`、`test_fingerprints_carry_no_task_text` |
| 3 | 版の固定（計画：試験の計画） | 満たす（試験の範囲）【確認済み】 | `test_the_task_reference_is_fixed_by_its_content`、`test_a_frozen_catalog_on_disk_is_verified_when_loaded`。T12-F2（始めの変更・版が変わっても `task_ref` が変わらない、LOW）と T12-F5 は未実行【未確認】。T12-F2 が本当なら、この判定は変わる |
| 4 | AI からの書き換えの拒否（D 16.2、計画：安全の条件、D.V8） | **満たさない**【確認済み】 | `test_a_frozen_set_refuses_any_rewrite` は成功するが、T12-F1 を再現：`hidden_tests_ref` のない HIDDEN_TESTS のタスクで固定と照合が通り、隠しテストはどの digest にもオーナーの MAC にも入らない（固定の後に差し替えられる） |
| 5 | validation・holdout を開発のリポジトリに置かない（計画：実装しない範囲） | 満たす【確認済み】 | `test_the_repository_holds_no_validation_or_holdout_tasks` |
| 6 | dev のタスクの候補が 20〜50 件（計画：実装の範囲、D19） | 満たす【確認済み】 | `test_the_candidate_set_has_20_to_50_synthetic_dev_tasks`（30 件） |

**残る所見**：T12-F1（MEDIUM、STATUS 17 行）。T12-F2〜F5（LOW・INFO、追跡の行なし、未実行）。T25-F4（3 つの catalog の試験が T12-F1 の振る舞いを前提にしており、直すと落ちる。追跡の行なし）。

- E-6・SG-1 の前に直すか【提案】：要らない（E-6 は dev のタスクを使わない【推測】）。**固定の承認の前に**直す（T12-F1 と T25-F4 の試験の書き直しを一緒に）。

**推奨【提案】：まだ**。受入の条件（1）は、オーナーの固定の承認なしには満たせない。安全の条件（4）に反する結果も再現した。

**決定（2026-12-07、Q04 で追記）**：SG-1 の前の受入の対象にしない。所見は持ち越す（オーナー）。T12-F1 は dev の集合の固定の前（設計担当）。

## 12. 全体の表

| WP | 基準の数 | 満たす | 満たさない | 未確認 | 残る所見（MEDIUM 以上、今の A で再現・未解決） | 推奨【提案】 | 決定（2026-12-07）|
|---|---|---|---|---|---|---|---|
| WP2-01 | 7 | 6 | 1 | 0 | T13-F3、T13-F4、T08-F1 | **条件付き** | SG-1 の前（安全の条件） |
| WP2-02 | 7 | 6 | 0 | 1 | なし（T11-F1・C2-N1・T23-F1 は D112・D113 で訂正、内部受入前。T11-F5・T07-F2 は追跡） | **条件付き** | SG-1 の前 |
| WP2-03 | 7 | 2 | 0 | 5 | なし（T11-F3 LOW は追跡なし） | **まだ** | SG-1 の前（E-6 の合格に結び付ける） |
| WP2-04 | 3 | 2 | 0 | 1 | なし（T07-F1 は D112 で訂正、内部受入前。T07-F2 の残りは追跡） | **まだ** | SG-1 の前（E-6 の合格に結び付ける） |
| WP2-05 | 7 | 5 | 2 | 0 | T14-F1、T14-F2 | **まだ** | 持ち越し |
| WP2-06 | 6 | 6 | 0 | 0 | なし | **受入してよい** | 名が無い（基礎の受入のまま） |
| WP2-07 | 8 | 7 | 1 | 0 | T13-F1、T13-F2、C3-N1 | **条件付き** | 持ち越し |
| WP2-08 | 10 | 6 | 2 | 2 | T03-F1、T04-F1、T04-F2、T08-F2 | **まだ** | 持ち越し |
| WP2-11 | 6 | 4 | 2 | 0 | T12-F1 | **まだ** | 持ち越し |
| 計 | 61 | 44 | 8 | 9 | MEDIUM 13 本（すべて今の A で再現） | 受入してよい 1、条件付き 3、まだ 5 | SG-1 の前 4（うち 2 は E-6 に結び付ける）、持ち越し 4、名が無い 1 |

**「まだ」の理由（まとめ）**：

| WP | 理由 | 何がそろえば変わるか【提案】 |
|---|---|---|
| WP2-03 | 受入の条件の中心が `sandbox` の試験で、今の A では確かめていない。E-5 は `893f4e6` だけ | E-6 の合格（C1 の 12.2 の Sandbox の試験を含む） |
| WP2-04 | P-5 の 18 項目を条件に合う環境で確かめるのは E-6 だけ | E-6 の合格 |
| WP2-05 | T14-F1・F2 が安全の条件（B1 の権限の階層）に反する | T14-F1・F2 の直しと試験 |
| WP2-08 | T03-F1・T04-F1・F2・T08-F2 が「上限を超えた件数 0」に反する | 4 本の直しと試験 |
| WP2-11 | 固定がオーナーの承認待ち。T12-F1 が書き換えの拒否に反する | T12-F1 の直し → オーナーの固定の承認 |

## 13. オーナーの判断が要る点

1. **SG-1 の 6 の「受入」の重さ**：SG-1 の計画の 6 は「WP2-01〜08・11 の審査の合格と、オーナーの受入」。Batch 2 の WP（05・07・08・11）は D20 で**基礎の実装として**受け入れ済みで、残る制約は「解決済みとしない」とした。SG-1 の前に、(a) Batch 2 の WP も完全な受入（今の所見を直したうえで）を求めるか、(b) SG-1 は Sandbox の WP（02・03・04）の受入と、WP2-01 の安全の条件で足り、Batch 2 の所見は Batch 3（WP2-12）の前に直す条件として持ち越すか。【提案】(b)：SG-1 は Sandbox の独立した安全性の確認（計画 2 章の ◆SG-1）で、Batch 2 は Sandbox の中の実行に依らない（計画 2.5）。ただし (b) にするなら、各所見の「直す期限」を STATUS の追跡の行に書く（下の 3）。
2. **WP2-03・04 の受入を E-6 の合格に結び付けるか**：【提案】結び付ける。E-6 の対象の commit（W61 の案 1、B の commit）で `sandbox` の試験と P-5 の 18 項目が成功したら、その commit で WP2-03・04 を受け入れる。
3. **C02 の MEDIUM の所見の直す期限**：STATUS 17 行は「未解決として追跡」とするだけで期限がない。【提案】T12-F1 は dev の集合の固定の前。T13-F1〜F4・C3-N1 は WP2-12・14 の前。T03-F1・T04-F1・F2・T08-F2 は WP2-12 の前（遅くとも Phase 3A の前）。T14-F1・F2 は圧縮を Agent のループに入れる前。T08-F1 は Phase 3A の前。
4. **追跡の行のない LOW の所見**：T04-F3、T05-F01、T09-F2〜F4、T11-F2〜F4、T12-F2〜F5、T13-F5〜F7、T14-F3〜F7、T23-F2・F4、T25-F4 は、A の文書のどこにも ID が出てこない【確認済み：`docs/` を grep】。追跡の行を足すか、まとめて「C02 の LOW」として 1 行にするか。【提案】T11-F3（docker.sock の読み込み専用の bind を見ない）と T11-F4（承認していない入力で走る）は E-6 の前に要否を決める（Sandbox の境界に当たる）。T25-F4 は T12-F1 の直しと一緒に。
5. **WP2-11 の dev の集合の固定**：D18〜D22 で承認していない。固定の前に、T12-F1 の直し・隠しテストと採点のプログラムの置き場（validation と同じく開発のリポジトリの外か）を決める必要がある。
6. **D 16.1 の費用の行（BillingScheme・照合・打ち切り・0 の扱い）と D.V14**：WP2-08 の記録に対応が書かれていない（10 章の 9・10）。Phase 1 の試験で足りるとみなすか、WP2-08 の受入の前に対応の表を足すか。【提案】対応の表を足す（文書だけで済むなら①か②の小さな作業）。

## 14. 推測と未確認の一覧

- 【未確認】`sandbox` の 47 件（WP2-02 の 11、WP2-03 の 30、WP2-04 の 6）。この container に Docker の daemon がない。
- 【未確認】C02 の LOW・INFORMATIONAL の所見（再現の script を走らせていない）。
- 【未確認】E-5 の固定の 41 件と、上の `sandbox` の試験の対応。
- 【未確認】D 16.1 の BillingScheme・照合・打ち切り・0 の扱いを、どの試験が受け持つか。
- 【推測】E-6 の経路は、Results Store・統計・圧縮・dev のタスクを使わない。E-6 の費用は合成の XTU で、超過しても実際の支出はない。このため 01・05・07・08・11 の所見は E-6 の前に直す必要がない、とした。E-6 の仕様と照らし合わせてはいない。
