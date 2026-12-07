# D112：E-6 の前に直す残存不具合 8 件の訂正（W-C6c）

> 文書の状態：**DRAFT**（実装した agent の記録。独立の審査ではない。内部受入の前）
>
> 証拠の区別：【実験】＝この session で実行して確かめた。【静的】＝コードと文書を読んで確かめた。【提案】＝候補で、未承認。
>
> 出典：C02 の夜間の監査の指摘のうち、Codex の C05 が製品に残存すると確認した 8 件（T07-F1、T07-F2、T11-F1、C2-N1、T11-F5、T23-F1、T01-F1、T01-F2）。再現には C02 の再現の script（この session の作業場所に複写したもの）を使った。

---

## 1. 要約

- 8 件すべてを、凍結 `dfe1e09`（A）で **両 UID（0・1000）で先に再現した**（赤）【実験】。両 UID の結果は同一。
- 8 件すべてを直した。方向は指示の推奨どおり。ただし **T07-F2 だけは「終わった登録を消す」を「周回から外す（退役）」に変えた**（理由は 4.2。DS-03 と `view()`・重複の拒否の意味を保つため）。
- 新しい試験 3 本（90）。凍結 `dfe1e09` で **62 failed／28 passed**（両 UID 同一、残る 28 は正しい入力が通ることなどの番の試験）、訂正の後 **90 passed**【実験】。
- 回帰：既定の集合（D111 と同じ）と C6-A の全試験が、両 branch・両 UID で全部通った。静的な検査も両 branch で通った（10 章）。C02 の script は訂正の後、8 件すべてで直ったことを示した（8 章）【実験】。
- 変異 51 を加え、**51 すべてを試験が検出**した（生き残り 0）【実験】。途中で生き残った変異は、試験を足すか、到達しない分岐・冗長な行を消して解消した（7 章）。
- 外部の契約（IPC の形、拒否の符号、記録の形式、設定の書式、`view()`・`status()`、診断の記録）は **変えていない**【静的・実験】。型の検証を厳しくしたこと（T01）の読み戻しへの影響は 9 章。
- 守るクラス（`Budget`、`_Ledger`、`OwnershipRegistry`、`_Claims`、`_Gate`、`_running`、`_exclusive`、`_invocation`）と C6-A の試作は変えていない（AST で `dfe1e09` と同一、`tests/prototypes/` の差分なし）【実験】。
- E-5 の受入の結果（`893f4e6`）を変えた後のコードに広げない（オーナー承認済みの指示のとおり）。有料の API・実のモデル・外部の VM・E-5／E-6・validation／holdout・特権の試験・deploy は使っていない。Docker は偽物（C02 と同じ）で確かめた。
- 判断を仰ぐ点は 11 章（T11-F5 の出力の上限と枠の不一致、T11-F1 のやり直しの最悪の時間、T07-F2 の残る O(N)、型の厳格化の読み戻し）。

## 2. SHA

| | 出発点（push の前に remote と一致を確認） | 実装 | 文書 |
|---|---|---|---|
| A `impl/phase-2-evaluation` | `dfe1e09d34643672a565641fcc859c868fa8830d` | `7e2e6b40b00b747f2512a18b7443dc11a7f794a7`（patch-id `3f4ef5cc3a7ee222a9df78458404341d8c069ce9`） | この文書を含むコミット |
| B `dev/weekend-e6-development` | `cfe6781f0d556cfc084ebaaa28b79307ca92e149` | `5340c2448ab845b68748f6567fdaf1e0e2886115`（A の実装の `cherry-pick -x`、patch-id は A と一致） | A の文書の `cherry-pick -x`（STATUS は branch ごとに作り直す） |

## 3. 再現（凍結 `dfe1e09`、両 UID）【実験】

C02 の script を凍結の木（`dfe1e09` の複写）に対して UID 0 と UID 1000 で走らせた。両 UID の出力は同一（時間の値を除く）。

| 件 | 再現の script | 凍結 `dfe1e09` での結果 |
|---|---|---|
| T07-F1 | `t07_f1_wake_latency.py` | `confirm_start` の後に `_wake` が立たない。REGISTERED の間に計画した待ちが約 999 ms（B は 50 ms 先）。B から殺す周回の開始まで 8 試行すべて 950 ms（D57 6.3 の予算 1000 ms のほぼ全部） |
| T07-F2 | `t07_f2_cycle_scaling.py 500 1000 2000 4000` | 全て RELEASED の登録 N に対し 1 周が 5.8／19.1／65.6／334.7 ms（N の二乗で伸びる。`_ino_of` が N 回、毎回全走査）。再起動の後の 1 周 464.9 ms |
| T11-F1 | `t11_f1_transient_docker_error.py` | 一回の Docker の timeout／404 で watchdog の thread が `DockerError` で死ぬ（黙って）。要求の処理中なら `serve()` が終わる |
| C2-N1 | `t11_n_reap_docker_error.py` | REAP の中の一回の timeout で `serve()` が `DockerError` で終わり、socket が消える |
| T11-F5 | `t11_f5_collect_frame.py` | P2 の出力の上限の内（32 × 1024 B、非 ASCII の名前）でも COLLECT の返答が 64 KiB の枠を超え、`IpcFormatError: message too large` で `serve()` が終わる（ASCII の名前なら通る） |
| T23-F1 | `f1_broker_nonascii_mac.py` | 非 ASCII の `mac` で `hmac.compare_digest` が TypeError、`serve()` が終わる（送り手は P1 の UID だけで足りる） |
| T01-F1 | `repro_deny_patterns.py`、`repro_ledger_stop_deny.py` | `**`、`workspace/*`、`workspace/*.key`、`*/secret.key`、`workspace/**/secret.key` の deny が Policy でも owner の `DenyResource` でも受け付けられ、何にも一致せず、拒否が効かない（fail open） |
| T01-F2 | `repro_ledger_stop_deny.py` | `StopScope(GLOBAL, "all")`・`(GLOBAL, "GLOBAL")`・`(TENANT, "tenant-typo")` が受け付けられ STOPPED と記録されるが、新しい仕事は始まる（読み手は `global`・tenant・run の id だけを見る） |

新しい試験も凍結の木で先に走らせた（6 章）。

## 4. 訂正

### 4.1 T07-F1（Deadline Supervisor の起床）

- `confirm_start`（CONFIRMED に変えた後）と `started`（ATTACHED に変えた後）で、`register` と同じく lock の内で `_wake.set()` をする。CONFIRMED は走りうる状態なので、その B が次の起床を計画する。
- `next_wait_s` が REGISTERED を見ないのは変えていない（走れない状態）。

### 4.2 T07-F2（1 周の手間）— 方向を変えた

推奨は「終わった登録を消す。inode からの索引にして、1 周の手間を登録の数に比例させない」。索引はそのとおりにした。**「消す」は「周回から外す（退役）」に変えた。** 理由：

1. DS-03（`DEADLINE_SUPERVISOR_DESIGN.md` の 171 行・218 行）：RELEASED／KILLED／EXPIRED_UNSEEN の対象も見張り続ける。遅れた Docker の開始で root が親を作り直したら KILL_UNCONFIRMED にして新しい仕事を拒否する。登録を消すとこれが失われる。
2. `view()` は終わった受領も答え、`register`・`reserve` は同じ受領・同じ container の重複を拒否する。消すとこの意味（外部の契約）が変わる。
3. 記録（main record）から消すには記録の形式を変える必要がある（外部の契約）。

実装：

- 索引：target 名 → 受領（登録と予約）、container id → 受領。`_ino_of`・`_receipt_of`・重複の container の拒否は O(1)。
- 周回の集合 `_live`（`_targets` と同じ要素の物）。登録で加わる。
- 各周回の始めに委譲された根を **一度だけ列挙** し（既存の `CgroupPort.targets()`）、
  - 列挙に名前がある登録は周回に戻す（DS-03：作り直された親、また走った container）。
  - 閉じた状態（KILLED、RELEASED、EXPIRED_UNSEEN）で、名前が列挙に無く、A1 の KILLED／RELEASED は親の取り除きの結果 `absent_before` をこの instance がもう報告したもの、を周回から外す。
  - 列挙が失敗したら（`CgroupError`／`OSError`）全部の登録を周回に戻し、外さない（D112 の前と同じ、閉じた側）。失敗は `listing_error` に残す。
- 強制（`_enforce`）、期限の来た物の先行の処理（`_dispatch_due`）、閉じた対象の親の取り除き、`next_wait_s` は `_live` だけを回る。
- 外してよい根拠【静的】：閉じた状態で ABSENT なら `_enforce` は何もしない（`_may_have_run` が偽で、殺すことも状態の変化も無い。両方の配置で）。cgroup v2 では対象は委譲された根の directory としてしか存在できず、列挙がそれを示す。
- 「報告の後で外す」は、試験の途中で見つけた（凍結との差の調査、7 章）。外すのが早いと、新しい instance の最初の周回と release の次の周回の `closed_target` の `removal` の診断（D57 4.3）が出なくなり、E-6 の証拠の検査（`diagnostic: missing removal`）が落ちた。今は診断の記録も D112 の前と同じ。
- 退役した対象の状態が変わるのは release だけで、release は親を取り除く（A1）か scope が無い状態で終わるので、退役のままでよい（親が残れば列挙が周回に戻す）。そのため状態の変化で周回に戻す行は冗長として消した（7 章）。
- 変えていないもの：記録、`view()`、`status()`（`active` は KILLED・EXPIRED_UNSEEN を数えるので全体を数えたまま）、診断の記録。

残る O(N)（11 章の判断点）：再起動の後の再生と最初の周回、記憶、要求ごとの `status()` の `active` の数え上げと古い timing の排出の検査（`_old_format_open`）。

### 4.3 T11-F1・C2-N1（Docker の一時的なエラー）

- `BACKEND_ATTEMPTS = 3`。`observe`・`stop`・`reap` の呼び出しは `DockerError`・`OSError` で最大 3 回やり直す。失敗した各回は `backend_errors`（最後の 100）に残す。`StagingCleanupError` は従来の規則（D22：記録、拒否、次の reap でやり直し）のまま、やり直さない。
- やり直しても失敗が残ったら：
  - 要求の処理中（STATUS・STOP・COLLECT・REAP、START の重複の確認）は SANDBOX_FAILURE で答える（何も変えない）。REAP は `cleanup_error` に原因の型（`DockerError`）を記録する（D22 と同じ扱い）。
  - watchdog の tick は例外を上げない。期限が過ぎた実行は、観測できなくても止める（閉じた側）。止めるのも失敗したら、その tick は失敗。失敗した tick の後は `backend_unhealthy` が立ち、**新しい START は受け付けの前に DEADLINE_UNAVAILABLE で拒否**する。全部成功した tick で解ける。
- watchdog の thread は、他の予期しない例外も記録して（`errors`）続ける。その tick は失敗扱い（新しい START を拒否）。
- `serve_connection` は、他の予期しない例外も記録して（`connection_errors`）その接続を答え無しで閉じ、`serve()` は次の接続へ続く（P1 は STATUS で問う）。
- 拒否の符号は既存のもの（DEADLINE_UNAVAILABLE は P1 の `PRE_ACCEPTANCE_REFUSALS` に既に含まれる）。新しい符号は無い。

### 4.4 T11-F5（枠を超える返答）

- `_response` で署名した返答を符号化した後、`ipc.MAX_MESSAGE_BYTES`（64 KiB）を超えたら送らずに SANDBOX_FAILURE の拒否として作り直し、`response_errors` に「reply too large」を残す。何も複写しない。

### 4.5 T23-F1（mac の形）

- P2 の IPC（`types/broker_ipc.py` の `_verify`）：`mac` が 64 桁の小文字の 16 進でなければ認証の失敗（AUTHENTICATION）。比較の前に検査する。
- 同じ種類の点：Deadline Supervisor の IPC（`agent_core_supervisor/ipc.py` の `open_sealed`）も同じに直した。
- 他の非 ASCII の mac の箇所（T23-F3：heartbeat、P2 の記録、home の鎖）は 8 件の外。未対応として残す。

### 4.6 T01-F1（対応していない wildcard）

- `require_supported_deny_patterns`：deny の形は「完全な path」か「`dir/**`」だけ。それ以外の `*` を含むものは Policy と owner の `DenyResource` の検証の時点で拒否する（閉じた側）。`..` の拒否も同じ規則で `DenyResource` にも効く。
- 許可の側（PathScope の grant の read／write）の wildcard は変えていない（既に閉じた側：一致しなければ拒否）。
- 別の既知の項目（8 件の外）：`.` の区切り、`/**` の無い directory、`x/**` と `x` の関係。

### 4.7 T01-F2（知らない scope の id）

- `StopScope`・`ResumeScope` の検証：GLOBAL は `"global"` だけ、TENANT は tenant id、RUN は run id。読み手（PDP、ledger、loop）が見る id 以外は拒否する。推奨の二案のうち「拒否する」を選んだ（全体の停止を id に依らず効かせる案は、読み手の意味を変える）。

## 5. 試験の作り（D112 の 3 本）

- `tests/unit/test_d112_ds_wake_and_cycle_cost.py`（14）：偽の cgroup だけ（`/sys/fs/cgroup`・Docker・process に触らない）。起床（二つ）、実の enforcement の loop と実の時計での遅れ（500 ms 未満、凍結では約 950 ms）、1 周に登録の全走査が無いこと（`_targets` の走査を数える）、観測の回数が登録の生涯の数に依らないこと、索引と全走査の一致、`view()`・`status()`・重複の拒否が退役で変わらないこと、作り直された親（DS-03）、列挙の失敗、systemd の配置での再出現、再起動の後、まだ存在しない container の登録の強制、`removal` の診断が変わらないこと。
- `tests/unit/test_d112_broker_resilience.py`（42）：偽の sandbox（`FlakySandbox`：指定の回数だけ `DockerError`／`TimeoutError` を上げる）。接続は socket pair で `serve_connection` へ（試験の網の守りが AF_UNIX の bind／connect を拒否するため。守りは弱めていない）。予期しない例外は **sys.monitoring で注入**（`PY_START` で一度だけ上げる。コードは変えない）。
- `tests/unit/test_d112_policy_patterns_stop_scope.py`（34）：対応しない形（10）、対応する形（4）、受け付けた形は必ず何かに一致すること、GLOBAL・TENANT・RUN の id、JSON の経路。

## 6. 赤と緑【実験】

| 件 | 試験の数 | 凍結 `dfe1e09` で失敗（両 UID 同一） | 訂正の後 |
|---|---|---|---|
| T07-F1 | 3 | 3 | 3 passed |
| T07-F2 | 11 | 4（残る 7 は保つべき性質：索引の一致、`view()`・重複、DS-03、列挙の失敗、再出現、新しい登録、診断） | 11 passed |
| T11-F1（予期しない例外の接続を含む） | 19 | 19 | 19 passed |
| C2-N1 | 1 | 1 | 1 passed |
| T11-F5 | 2 | 2 | 2 passed |
| T23-F1 | 20 | 6（残る 14 は正しい形・ASCII の誤った mac が従来どおり拒否されること） | 20 passed |
| T01-F1 | 25 | 19（残る 6 は対応する形が通ること、`/**` は path の型が既に拒否） | 25 passed |
| T01-F2 | 9 | 8（残る 1 は正しい id が通ること） | 9 passed |
| 計 | 90 | **62 failed／28 passed／1 error**（watchdog の試験の後始末：死んだ thread） | **90 passed** |

凍結での失敗の理由は意図どおり（拒否が None、`DockerError` が漏れる、TypeError、`IpcFormatError: message too large`、`BACKEND_ATTEMPTS` の ImportError、952 ms、観測の回数 205／101／801、再起動の後 60、ValidationError が上がらない）。

mypy の修正の後の再実行：最初の実装のコミット（`82a78b2`／B `83983c9`、push していない）の後、mypy が D112 の試験の 3 本に型だけの誤り 13 件（`Any` の返り、狭めによる到達しない文、`**dict` の引数、`StopScopeType` の import 元など）を出した。試験の意味を変えずに型だけ直し、実装のコミットに含めて作り直した（`7e2e6b4`／B `5340c24`、`src/` は同一）。直した試験で、凍結 `dfe1e09` に対し両 UID で **62 failed／28 passed／1 error（失敗の集合は前と同一）**、訂正の後は A・B・両 UID で **90 passed** を確かめ直した【実験】。

## 7. 変異【実験】

`mutfull_x.py`（D108 の道具）で、変異ごとに元のファイルを書き換えて D112 の 3 本を走らせ、戻してバイト単位で一致を確かめた。変異は別の複写の木で走らせた（作業の木の回帰と衝突させないため）。

| 件 | 変異 | 検出 | 主な変異（検出した試験） |
|---|---|---|---|
| T01-F1 | 5 | 5 | wildcard の検査を消す・Policy を `_no_dotdot` だけに戻す・`*` を先に除く・`dir/**` 以外を検査しない・`DenyResource` の検証を消す |
| T01-F2 | 7 | 7 | StopScope／ResumeScope の検証を消す・GLOBAL を任意／大小無視に・TENANT／RUN を任意に・TENANT を run id で検査 |
| T23-F1 | 3 | 3 | mac の形の検査を消す（P2）・str の時だけ検査・Deadline Supervisor の IPC の検査を消す |
| T11-F1 | 15 | 15 | 1 回だけ・30 回・記録しない・やり直さず漏らす・要求で拒否に変えない・tick で観測／停止の失敗を上げる・期限切れで観測できない物を止めない・健康を記録しない／解かない・不健康でも START を受ける・watchdog／serve の受け止めを消す・記録しない |
| C2-N1 | 2 | 2 | `cleanup_error` を記録しない・`DockerError` を漏らす |
| T11-F5 | 3 | 3 | 枠の検査を消す・2 倍の枠で検査・記録しない |
| T07-F1 | 2 | 2 | `confirm_start`／`started` で起こさない |
| T07-F2 | 14 | 14 | 強制・親の取り除き・先行の処理・`next_wait_s` を全登録で回す・`_ino_of`／`_receipt_of` を全走査に戻す・列挙で戻さない（DS-03）・列挙の失敗で全部に戻さない・列挙を見ずに外す・外さない・報告の前に外す・登録を周回に入れない・container の索引を作らない・予約を索引しない |
| 計 | **51** | **51（生き残り 0）** | |

途中の生き残りとその扱い（隠さず記録する）：

- `not prefix`（空の接頭辞）の検査：`/**` は path の型（`^[A-Za-z0-9._*-]+(/…)*$`）が既に拒否し、到達しない分岐だった。分岐を消し、`/**` を番の試験として残した。
- transient な observe の試験が 1 回だけの変異を見逃した（期限切れの停止の代替で STOPPED になるため）。`backend_unhealthy is None`（やり直しが成功したら START は開いたまま）を足した。
- 状態の変化・members の事象で周回に戻す 2 行：その事象は周回にある対象か、release（終われば親が無い）からしか来ず、冗長だった。消した。
- `_health` を `_live` で回す変更：要求の経路は他の全走査（排出の検査）が残るので益が無く、試験も無かった。元に戻した。
- 新しい登録を周回に入れない・container の索引・`next_wait_s`・報告の前に外す：試験を足して検出させた。

mypy の修正（6 章の末尾）の後、型を直した試験で 51 の変異をすべて走らせ直し、**51 すべて検出**（生き残り 0）を確かめた【実験】。

## 8. C02 の script の訂正の後【実験】

同じ C02 の script を訂正の後の A（`7e2e6b4` と同じ `src/`）に対し UID 0 と UID 1000 で走らせた。両 UID の結果は同一（時間の値を除く）。T01 の 2 本の C02 の script は最初の拒否（`ValidationError`）で止まる（それ自体が訂正の効果）ので、全部の場合を見るため、同じ場合を並べて検証の拒否を報告する随伴の script（`c02_after_t01_patterns.py`・`c02_after_t01_ledger.py`、C02 の script は変えていない）も走らせた。

| 件 | 凍結 `dfe1e09` | 訂正の後 |
|---|---|---|
| T07-F1 | `confirm_start` の後に `_wake` が立たない。B から殺す周回まで 8 試行すべて 950 ms | `_wake` が立つ。B から殺す周回まで 2〜3 ms（8 試行） |
| T07-F2 | N＝500／1000／2000／4000 の 1 周 5.8／19.1／65.6／334.7 ms、再起動の後 464.9 ms | 0.4／0.4／0.9／1.6 ms、`_ino_of` の呼び出し 0、再起動の後 4.6 ms（再生 0.25 s、記憶の登録は 4000 のまま＝消していない） |
| T11-F1 | watchdog の thread が `DockerError` で死ぬ。要求の処理中なら `serve()` が終わる | 4 通り（無し・observe の timeout・observe の 404・stop の timeout）すべてで thread は生き、tick は進み（14→29）、期限で STOPPED。`status` は答え、`serve()` は生き socket も残る |
| C2-N1 | REAP の一回の timeout で `serve()` が終わり socket が消える | REAP は答え、`serve()` は生き socket も残る |
| T11-F5 | 非 ASCII の名前で COLLECT の返答が枠を超え `serve()` が終わる | ASCII（対照）は 32 file を集める。非 ASCII（BMP・astral）は SANDBOX_FAILURE で拒否し、`serve()` は生きる（集められないことは 11 章の 1） |
| T23-F1 | 非 ASCII の `mac` で TypeError が漏れ、`serve()` が終わり socket が消える | 非 ASCII の `mac` は AUTHENTICATION で拒否。`serve()` は生き socket も残り、次の接続にも答える（script の「次の client」は偽の mac を送るので AUTHENTICATION が正しい答え） |
| T01-F1 | `**`・`workspace/*`・`workspace/*.key`・`*/secret.key`・`workspace/**/secret.key` が Policy でも `DenyResource` でも受け付けられ、何も拒否しない | この 5 つは Policy でも `DenyResource` でも検証で拒否。owner の経路でも `workspace/*`・`workspace/*.txt`・`**` は検証で拒否、`workspace/a.txt`・`workspace/**` は従来どおり RESOURCE_DENIED |
| T01-F2 | `StopScope(GLOBAL,"all")`・`(GLOBAL,"GLOBAL")`・`(TENANT,"tenant-typo")` が STOPPED と記録され新しい仕事が始まる | この 3 つは検証で拒否（記録されない）。`(GLOBAL,"global")` は従来どおり STOPPED で新しい仕事を拒否 |

C02 の script にある 8 件の外の観察（変えていない、4.6 の別の項目）：`workspace/secret.key/**` は対応する形（`dir/**`）で、その directory の下を拒否するが `workspace/secret.key` という file そのものには一致しない。`workspace/secret`（完全な path）は下の file を拒否しない。`workspace/./secret/k.txt` の扱い。どれも対応する形の意味（指示により変えない）に関わるので、判断を仰ぐ点（11 章の 6）に含める。

## 9. 外部の契約

変えていない【静的・実験】：IPC の要求と返答の形、拒否の符号（既存の SANDBOX_FAILURE・DEADLINE_UNAVAILABLE・AUTHENTICATION だけを使う）、P2 の実行の記録・Deadline Supervisor の記録の形式、診断の記録（`removal` の報告の列が同じことを試験で固定）、`view()`・`status()`、設定の書式。

内部の属性（契約でない）を足した：`Broker.backend_errors`・`backend_unhealthy`・`response_errors`、`Supervisor.listing_error`。`status` には出していない（出すなら契約の変更、11 章）。

型の検証の厳格化（T01）は推奨の方向（検証の時点で拒否）どおり。

【D116 で訂正】当初ここに「以前に受け付けて記録された、対応しない deny や知らない scope の id の owner の操作は、読み戻しで検証に落ちる（閉じた側）」と書いたが、実際の振る舞いと違っていた（P113-F4、`t01_readback.py` で確認【実験】）。D112 の検証は書く時だけで、D112 より前の記録を開くと次のとおりだった：

- 記録の Policy（`deny_resources` に対応しない形）：journal は開けるが、以後の Policy の読み出しがすべて `STORED_FORMAT_UNSUPPORTED (POLICY)` で失敗し、owner の操作で戻す道が無い（閉じた側だが、何が悪いかを報告しない）。
- 記録の `DenyResource('**')`：検証されないまま残り、何にも当たらない（開いた側のまま）。
- `StopScope(GLOBAL, 'all')`・種類に合わない tenant の stop：STOPPED のまま残り、`ResumeScope` で名指しできない（報告なし）。

D116 からは、journal を開く時（`repair_projections` を含む）に記録の規則を調べ、上の 3 種があれば開かずに `StoredRuleUnsupportedError`（`STORED_RULE_UNSUPPORTED`、理由 `POLICY_DENY_PATTERN`・`DENY_LIST_PATTERN`・`STOP_SCOPE_ID`、決まった順）で拒否する。書き換え・移行はしない（閉じた側）。CLI は決まった符号だけを出し、記録の文字列は出さない。本番の記録はまだ無いので、該当する合成の home は初期化し直す（手順は `D116_Q01_P113_FIXES.md`）。

## 10. 回帰と静的な検査【実験】

条件：両 UID（実効 UID 1000 と 0）、`-W error::ResourceWarning`、fd の上限は既定（20000）。UID 0 の basetemp は root 所有の 0700 の親の下。wp10 も既定の上限で通ったので、`ulimit -n 1024` の単独の実行は要らなかった。走らせた `src/` は `7e2e6b4`（A）／`5340c24`（B）と同一（回帰は型の修正の前の試験で走らせ、型の修正の後の D112 の 3 本は 6 章で両 branch・両 UID で走らせ直した）。

| 集合 | A UID 1000 | A UID 0 | B UID 1000 | B UID 0 |
|---|---|---|---|---|
| 既定の試験の集合（D111 と同じ＋D112 の 3 本。A 54 file、B 64 file） | 1983 passed | 1983 passed | 2106 passed | 2106 passed |
| D80 の組（B） | — | — | 2 passed（34 deselected） | 2 passed（34 deselected） |
| C6-A の全試験（`tests/prototypes/c6_foundation`） | 1082 passed | 1082 passed | 1082 passed | 1082 passed |

既知の失敗 `test_wp2_02_broker_process.py::test_a_peer_of_another_uid_is_refused_by_p2` は既定の集合に含まれない。補いとして走らせた `tests/unit` の全体（下）では両 branch・両 UID で走り、**通った（出なかった）**。

補い（指示の外、参考）：`tests/unit` の全体。A は UID 0 で 14 failed／4612 passed、UID 1000 で 17 failed／4609 passed。B は UID 0 で 14 failed／5068 passed、UID 1000 で 17 failed／5065 passed（141 deselected は marker による）。**失敗はすべて `test_secret_scan.py` で、環境による**：

- 14 件（両 UID）：この回帰の runner の plugin（`-s` と各試験の EUID の表示）が、試験の捕らえる標準出力に行を足すため。plugin を外した素の実行では UID 0 で **59 passed**（A・B）。
- UID 1000 の残り 3 件（`test_this_repository_has_no_findings`）：root 所有の worktree に UID 1000 の git が「dubious ownership」で拒否し、scan が閉じた側（rc 2）で終わるため。UID 0 の scan は通る（下）。

静的な検査（A `7e2e6b4`、B `5340c24`）：

| 検査 | A | B |
|---|---|---|
| `ruff format --check` | 387 files already formatted | 434 files already formatted |
| `ruff check` | All checks passed | All checks passed |
| `mypy` | Success: no issues found in 387 source files | Success: no issues found in 434 source files |
| `PYTHONPATH=src lint-imports` | 10 kept, 0 broken | 10 kept, 0 broken |
| `tools/secret_scan.py`（commit HEAD・worktree） | ok | ok |

守る定義の AST（`Budget`、`_Ledger`、`OwnershipRegistry`、`_Claims`、`_Gate`、`_running`、`_exclusive`、`_invocation` ほか）は `dfe1e09` と同一（11 SAME）。`tests/prototypes/` の差分は無い【実験】。

## 11. 止めて判断を仰ぐ点

1. **T11-F5：P2 の出力の上限と 64 KiB の枠の不一致。** P2 の上限（`DEFAULT_LIMITS`）の内の出力でも、非 ASCII の名前（JSON で `\uXXXX` に膨らむ）なら COLLECT の返答が枠を超える。今は送る前に拒否する（SANDBOX_FAILURE）ので P2 は落ちないが、その出力は **集められない**。上限・枠・符号化のどれを変えるかは設計の判断（外部の契約）。変えていない。
2. **T11-F1：やり直しの最悪の時間。** Docker の呼び出しの timeout は 10 s（`DEFAULT_TIMEOUT_S`）で、やり直しの間に待ちは無い。tick の中の一つの受領で最悪 observe 3 回＋stop 3 回＝約 60 s かかり、その間は他の受領の期限の強制が遅れる。D112 の前は thread が死んでいた（強制が止まる）ので悪くはなっていないが、回数・待ち・tick 全体の予算は E-6 の前に決めてほしい。
3. **T07-F2：残る O(N)。** 生涯の登録の数に比例するのは、記憶、再起動の後の再生と最初の周回、要求ごとの `status()` の数え上げと排出の検査。1 周の強制は O(生きている登録＋根の directory の数) になった。生涯の数の上限や記録の圧縮は設計の判断（記録の形式）。
4. **T01：型の厳格化の読み戻し**（9 章）。既存の記録の扱いを決めてほしい。
5. **内部の健康の情報を `status` に出すか**（`backend_unhealthy` など）。出すなら IPC の契約の変更。
6. **8 件の外の残り**：T23-F3（他の非 ASCII の mac の箇所）、T01 の家族の別の既知の項目（4.6、8 章の末尾：`dir/**` が directory そのものに一致しないこと、完全な path が下を拒否しないこと、`.` の区切り）。

## 12. 未確認の項目

- 実の Docker・実の cgroup v2・実の systemd での振る舞い（偽物でだけ確かめた。E-5／E-6 は使っていない）。
- 既存の記録に、厳格化で落ちる owner の操作があるか（9 章）。
- C02 の夜間の監査の報告そのものの全文（この session では C05 の確認の範囲と再現の script だけを使った）。

## 13. 付録：道具（この session の作業場所、証拠の枝に保存）

- `c02run.sh <uid> <tree> <script>`：C02 の script を指定の木と UID で走らせる。
- `ast_protected.py <rev>`：守る定義の AST の比較。
- `mutfull_x.py` と変異の定義（`m_safety.py`・`m_ledger.py`・`m_bipc.py`・`m_dsipc.py`・`m_server.py`・`m_super.py`）。
- `runall112.sh`（D111 の集合＋D112 の 3 本、両 branch・両 UID、C6-A、D80 の組）。
- `repro_all.sh <uid> <tree>`：C02 の 8 本を凍結の時と同じ順で走らせる（8 章）。
- `c02_after_t01_patterns.py`・`c02_after_t01_ledger.py`：T01 の C02 の script と同じ場合を並べ、検証の拒否を場合ごとに報告する随伴（8 章）。
- `fullunit112.sh`：補いの `tests/unit` の全体（10 章）。

証拠（出力・道具・PROVENANCE・SHA256SUMS）は `agent-core-evidence` の枝 `claude/d112-evidence`（`main` の `cbf6b60` から）に保存する。
