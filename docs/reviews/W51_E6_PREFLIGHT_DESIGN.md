# W51：E-6 の壊さない事前点検の設計（W-C8。文書だけ）

> 文書の状態：**DRAFT（設計の案）**。オーナーの承認ではなく、独立の審査でもない。作成：2026-12-06
>
> - 起点：`dev/plan-c-sg1` の `6046b24ed0ef27bdd934a5d7bf52e9897ecd6f0b`（W50）。
> - W49 の計画書の 6.1 にある **W-C8** にあたる。前提の W-C7 は W50 で済んだ。
> - ③が W49 を P108 で点検している。点検で直しが出たら、後で合わせる。
>
> この文書で変えたもの：この 1 ファイルの追加だけ。既存のファイルは変えていない。
>
> していないこと：script の作成、VM の操作、課金、CI の起動、試験の実行。
>
> **命令とパスの例は、どれも実の VM で確かめていない。** 確かめたのは、リポジトリの文書とコード、C02 の保存の証拠の中身だけである。

> **W52 での変更（2026-12-06）**：③の P108、設計担当の決定、オーナーの判断（2026-12-06）に合わせた。設計の中身（14 項目、出力の形式、T18-F5 の直し）は変えていない。
>
> - 項目 6：利用者に harness を加えた（OD-87-2 の決定）。
> - W51-D2・D3・D7（判定器の弱点）は、W49 の W-C6 の対象に入った。
> - W51-D4（PF-12 の書き方）は W49 の 1.3・5.2・5.4 と W50 の 1.3・BC-1 に反映した。
> - W51-D8（host の識別）は W50 の BC-1・E1-1・E2-1 に反映した。
> - W51-D1・D5 は W49 5.4 に反映した。
> - 6 章の「W50 で後で合わせる点」は W52 で済んだ。7 章に W52 での扱いの列を加えた。
>
> **W52 追記2（P109 の反映。agent-core-evidence `claude/p109-evidence` `d7fbb7f`）**：
>
> - P109-14：root で読むのは root が要る項目（3 の ns、4、5、8、14）だけにした（1.1）。
> - P109-11：走らせなかった項目 10・14 を UNCONFIRMED として記録する（1.4）。
> - P109-08：項目 14 は点検用の DS の記録を使う。点検が書くものの一覧を 1.5 に加えた（DS の記録、Docker の状態とログ）。本番の記録は W50 2.2.1 で新しく作る。
> - P109-13・K-6：項目 2 に `NotifyAccess` と、権威と起動器の unit（`User=`、`RuntimeMaxSec`）の確かめを加えた。
> - P109-10：項目 5 は、先に `docker.service` の状態を読み、動いていなければ `docker info` を呼ばない。
> - P109-15（K-8）：項目 7・9 の「未決定」を除き、決定（OD-87-4 は案 A、OD-87-3 は案 A、OD-87-8 は deserialize）に合わせた。
> - P109-09：項目 10 に陽性の対照（許された経路から同じ受け手に届くこと）を加え、`EPERM`・`EACCES` は VM の外の規則の記録で確かめるまで `unknown` にした。
> - P109-12：出力の manifest を、出力を閉じた後の別のファイルにした（項目 12、3.3）。
> - P109-17：項目 14 の期待の根拠を正した（判定器は 1 以上だけを見る）。
> - K-5：3.2 の改ざんの検出が何に対して効くかを、guest の root を TCB とする前提で書き直した。
> - P109-16：判定器の弱点 W51-D9〜D13（D2-d、D2-f、D7-e、X1、X2）を 7 章に加えた。
>
> **W54 での変更（P111 の反映。agent-core-evidence `claude/p111-evidence` `5b139aa`）**：
>
> - P111 F1：`config_digest` の入力を「設定」だけにした（設計担当の決定）。`boot_id`、`InvocationID`、`MainPID` など、起動や呼び出しのたびに変わる値は入力から外し、記録だけにする。定義は新しい 3.1.1 の 1 か所に置き、6 章と W50 2.2.1 の NR-6 はそこを参照する。3.1 の `observed` を `config` と `volatile` に分けた。
> - P111 F3・I4：項目 13（PF-12、NV-1）を VM の事前点検から外し、非 VM の開発の環境で確かめる別の段にした（OD-W49-20 の決定）。1.1・1.4・項目 13・3.4・5 章・6 章・7 章を合わせた。3.4 の PF-12 の例の `euid` を非 root の値にした。
> - P111 F7：項目 6 の食い違いの文、5 章の PF-07 の行、7 章の W51-D2 の行の古い数を、決まった配置（root を除いて 6 つ：案 A ＋ harness）に直した。
> - P111 F8・F9：項目 2 の権威の unit の期待を、W50 1.1 の定義（`max_run_s` と `RuntimeMaxSec` の関係、二つの時計の始まり）の参照にした。`Restart=no` を読む欄・期待・止め方に加えた。
> - P111 F10：manifest は、W50 2.2.1 の NR-3 で点検用の DS の記録を移した後に作る（1.5、項目 12、3.3）。
> - 上のほかは、設計の中身（項目の中身、出力の形式の骨組み、T18-F5 の直し）を変えていない。
>
> **W55 での変更（P112 の結果と設計担当の決定の反映。agent-core-evidence `claude/p112-evidence` `adb77ce`）**：
>
> - 項目 5（PF-05）：AppArmor（`docker-default` の強制）と seccomp を必須にした。構造の不正は FAIL、形が不明なら UNCONFIRMED とし、二つを分けた（P112 I1）。`docker-default` の行を読むものに加えた。
> - 項目 6（PF-07）：p1 以外の役が docker group に入っていないこと・socket に届かないこと（**W56 で訂正**：役が逆だった。docker group に入るのは p2 だけ）、harness が権威と鍵の置き場を読めないことも判定する。事実の形（`groups`・`docker_group_gid`・`protected_stores`。`users` の項目は `{name, uid}` のまま）を書いた（P112 F3・I2）。
> - 項目 12・3.4（PF-11）：承認した仕様の値と VM の外の運用者の記録の両方と照らす。どちらかと食い違えば FAIL、記録が無ければ UNCONFIRMED（P112 I3）。3.4 に PF-12 の 4 桁の mode と sticky の規則（P112 F1）を加えた。
> - 1.5：`supervisor.py` の行番号を、今の A（`5252936`）に合わせた。
> - 5 章の PF-05・PF-07・PF-11 の行、7 章の W51-D9〜D13 の行を合わせた。

> **W56 での変更（設計担当が W55 の確認で見つけた誤りの訂正と、W55 の判断の反映）**：
>
> - 項目 6（PF-07）：`docker` group に入るのは **p2 だけ**。ds を含むほかの役は入らない（W55 は p2 を禁じ ds を判定しない、逆の決定だった）。入ってよい役は承認した値 `docker_socket_roles`（今は `["p2"]`）で決め、無ければ UNCONFIRMED。根拠の文書と行を書いた。harness の読みは r か x のまま（W55 の判断 3）とし、ACL の事実が無いか拡張の ACL があれば UNCONFIRMED。Docker の socket の mode は 4 桁に限る。
> - 項目 5：`SecurityOptions` の seccomp・AppArmor の正確な文字列は段階 3 で確かめる（W55 の判断 4）。権限の欄に、`docker` group は構築の時の p2 だけと書いた。
> - 項目 12・3.4（PF-11）：運用者の記録は E-6 の独立の担当が VM の外で書き、点検の出力とは別の入力として渡す（W55 の判断 5）。
> - 5 章の PF-07 の行、7 章の W51-D14（7.1 も）、8 章の文字列の行を合わせた。W55 の変更の一覧の項目 6 に訂正の注を付けた。

> **W57 での変更（③の P114 の結果の反映。agent-core-evidence `claude/p114-evidence` `ebd1644`）**：
>
> - 項目 6（PF-07）：`agentcore-ipc` の group（所属は p1・p2 だけ）と `agentcore-ds` の group（所属は ds と p2）を、読むもの・期待・止め方に加えた（P114 PL4）。docker・`agentcore-ipc`・`agentcore-ds` の 3 つの group の GID は互いに違う。
> - 項目 6：Docker の socket にも、権威の置き場と同じ ACL の規則を置いた（P114 J1）。拡張の ACL の事実の取り方の案（`getfacl`）を書いた。本物の出力の形は段階 3 で確かめる（W56 の判断 3）。
> - 項目 6：承認の値 `docker_socket_roles` を必須にし、`["p2"]` ちょうどに限った（P114 J2。W56 の判断 2）。承認の値に権威の置き場と anchor の鍵のパス（`authority_store_path`・`anchor_key_path`）を持たせ、事実と照らす（P114 J3）。
> - 5 章の PF-07 の行、7 章（W51-D15）、7.1、8 章を合わせた。判定器は W57 で直した（`dev/w-c6-judge`）。

> **W58 での変更（W57 の判断を仰ぐ点への設計担当の決定）**：
>
> - 項目 6（PF-07）：harness が権威の置き場か anchor の鍵に**書けるだけ**の配置も FAIL にする（決定 1。W50 BC-10 の「読めず、書けない」に合わせた。読めて書ける時は読みの理由を先に出す）。
> - 項目 6：`agentcore-ipc` と `agentcore-ds` の group に入ってよい役を、判定器の定数から承認の値 `ipc_group_roles`・`ds_group_roles` に移した（決定 2）。どちらも必須で、値は `["p1", "p2"]`・`["ds", "p2"]` ちょうど（list、この順）に限る。それ以外は承認の値を読む時点で拒む（`BoundsError`）。
> - 項目 6：置き場と鍵のパスが承認の値と違う時は FAIL のまま（決定 3）。
> - 項目 14：一時の container の image は、E-6 の作業の image と同じ、E-5 と同じ busybox を image の ID で固定したもの（決定 6）。ID は承認の値で、値そのものは段階 2 で決める。取得は W50 の BC-5（決定 7）。
> - 5 章の PF-07 の行、6 章、7 章（W51-D16）、7.1、8 章を合わせた。判定器は W58 で直した（`dev/w-c6-judge`）。DS の unit の `enable`（決定 4）と broker の記録・staging（決定 5）は W50 に書いた。

> **W59 での変更（③の P116 の結果への設計担当の決定。agent-core-evidence `claude/p116-evidence` `0edc10a`）**：
>
> - 項目 6（PF-07）：権威の置き場と anchor の鍵は、W50 BC-10 の配置そのものを判定する。group と other の bit がすべて 0 であること（ACL の規則はそのまま）。p1・p2・ds・collector・harness のどれかが mode で読める・書けるなら、その役を名指しして FAIL（harness を先に見る。harness だけを見ていた判定はこの判定に含めた）。役が届かなくても group か other の bit があれば FAIL（K1）。
> - 項目 6：所有者（authority）の bit に、鍵は r、置き場は rwx を求める。無ければ FAIL（I2）。
> - 項目 6：鍵は置き場の直下に限る（`dirname(anchor_key_path) == authority_store_path`）。承認の値を読む時点で拒み（`BoundsError`）、判定器が承認の値を使う時にも確かめる（K2）。
> - 項目 6：判定器は、承認の 5 つの値（`docker_socket_roles`・`ipc_group_roles`・`ds_group_roles`・`authority_store_path`・`anchor_key_path`）を、使う時にも承認の定数と形に照らし直す。照らして違えば `BoundsError`（I1）。
> - 項目 14（PF-06）：承認の値に E-6 の作業の image の ID（`work_image_id`。`sha256:` と 64 桁の 16 進）を加えた（必須）。一時の container の image の ID が承認の値と違えば、走らせずに FAIL（W58 の判断 2。【提案】を決定にした）。
> - 5 章の PF-06・PF-07 の行、7 章（W51-D17）、7.1、8 章を合わせた。判定器は W59 で直した（`dev/w-c6-judge`）。

> **W60 での変更（設計担当の W60 の指示（W59 の判断を仰ぐ点 1〜5 への決定））**：
>
> - 項目 6（PF-07）：権威の置き場と anchor の鍵は、setuid・setgid・sticky の bit（`0o7000`）もすべて 0。付いていれば FAIL（決定 1。group・other の bit の理由の後に出す）。
> - 項目 14（PF-06）：事実の `image_id` が `null` なら image が無い → UNCONFIRMED（取得しない。一時の container は走らないので、配置は判定しない）。`image_id` の欄が無いか形が違えば FAIL（形の不正。決定 2）。8 章の「点検の事実でどう表すか」はこれで決まった。
> - 決定 3：照らし直しで合わない承認は `BoundsError` のまま。決定 4：理由で名指す順は今のまま。決定 5：B の能力の検出が `image_id` を出すのは、①が判定器を取り込む時。
> - 5 章の PF-06・PF-07 の行、7 章（W51-D18）、7.1、8 章を合わせた。判定器は W60 で直した（`dev/w-c6-judge`）。

## 0. 前提

### 0.1 ラベル

| ラベル | 意味 |
|---|---|
| 【確認済み】 | 文書の節、またはファイルと行で確かめた。根拠を添える |
| 【提案】 | この文書の提案。承認ではない |
| 【推測】 | 確かめていない見込み。実の VM で確かめる |
| 【未確認】 | 見つからない、または調べられなかった |
| 【オーナー記入】 | オーナーが決める値（W50 6 章の一覧と同じ欄を指す） |

### 0.2 出どころ

| 記号 | 内容 |
|---|---|
| A | `impl/phase-2-evaluation` `a724ff30ba8dde02b9cad9533e61fc2046badb6d` |
| B | `dev/weekend-e6-development` `cdbe3deec522d40006aff12fd12fbe45ded78827` |
| R | 設計の参照 `39d929f7906b9afecfac653718cd5003ff2886f4`（`dev/parallel-infrastructure-development`）。雛形と `tests/support/e6_preparation.py`、`tools/e6/prepare_vm.sh` |
| C02 | agent-core-evidence の `claude/agent-core-overnight-audit-2tye3n` の archive（`audit/reports/T17.md`・`T18.md`、`audit/evidence/T18/`、`audit/FINDINGS_INDEX.md`）。監査の対象は凍結の A `099006f`・B `e97726b` |

- B の `tests/support/e6_capabilities.py`（blob `d66ce701403d5f4009139c5e38b3f414ddc5297e`）は、`e97726b` から `cdbe3de` まで変わっていない。【確認済み】`git diff --stat` の出力が空だった。
- だから、C02 の T18-F5 の行の番号は今の B にもそのまま当てはまる。

### 0.3 この点検の位置【確認済み＋提案】

- 区分：D55 12.1 の区分 5（破壊しない事前の確認）。段階 3（適格の確認）の最初に、オーナーの適格の承認の後だけ行う（W49 5.4、W50 2.2）。
- PF-13〜15 の fork・負荷・ディスクへの書き込みを伴う測定は、区分 6 に入る（D57 9 章）。**この点検には含めない**（5 章）。
- 点検の結果は、E-6 の判定器（`tests/support/e6_evidence.py` の `judge_preflight`・`judge_qualification`）への入力になる。
  - 判定器の側の直し（T17-F3 など）は W49 の W-C6 で行う。
  - この文書は、点検の側（何をどう読んで、何を出すか）だけを書く。

---

## 1. 共通の規則【提案】

### 1.1 誰が、どう走らせるか

- 始めるのは、試験の担当の管理用の root（D53 8.2、PF-07）。その使用は記録する。
- **root で読むのは、root が要る項目だけ**にする（W52 追記2。P109-14）：項目 3 の `/proc/1/ns/mnt`、項目 4、項目 5、項目 8、項目 14。
  - 他の項目（1、2、3 の残り、6、7、9、11、12）は、root から非 root の利用者に切り替えて読む（例：`runuser -u nobody --`。uid 65534。例。未確認）【提案】。利用者を新しく作らない（設定の変更を増やさないため）。
  - 非 root で読めないファイルがあれば、root で読み直さずに UNCONFIRMED にし、理由に権限を書く。読みの権限の多くは【推測】（8 章）なので、段階 3 の最初の点検で分かる。
  - 項目 10（通信）だけは、p1 の利用者として走らせる（2 章 項目 10）。
  - 項目 13 は VM の中では走らせない（W54。OD-W49-20 の決定。2 章 項目 13）。
  - 出力の `runner` には、項目ごとの `euid` を書く（3.1）。
- 点検の道具は、BC-2（W50 2.1.3）で入れた checkout と仮想環境に、あらかじめ含める。**点検の時に package を足さない。** 足りなければ UNCONFIRMED。
- Python は `-I` で走らせ、bytecode を書かない（`PYTHONDONTWRITEBYTECODE=1`）。

### 1.2 読み方

- ファイルは、記述子で一つずつたどって開く（`O_NOFOLLOW`・`O_NONBLOCK`・`O_CLOEXEC`）。開いた後に `fstat` で種類を確かめる。
- 許すシンボリックリンクは、4 章で決めたものだけにする。
- 読みは上限つきで、EOF まで繰り返す。1 回の `read` で全部が返るとは仮定しない【推測：procfs・securityfs・tracefs の seq_file は、大きいと 1 回で返らないことがありうる】。
- 文字は UTF-8 の厳密な解読で読む。解読できなければ UNCONFIRMED。
- 命令の出力（`systemctl show`、`docker info`）は、上限つきで受け取る。同じ鍵が二度出たら矛盾として UNCONFIRMED（今の `pf03` と同じ扱い。B の `e6_capabilities.py:159〜170`、重複の判定は 165〜166 行）。
- 読んだものは、項目ごとに「読んだもの」（パス、解決した先、大きさ、SHA-256、上限以下なら中身）として出力に残す（3 章）。

### 1.3 結果の種類（閉じた側）

| 結果 | 使う時 |
|---|---|
| PASS | 読めて、期待と一致した時だけ |
| FAIL | 読めたが、期待と矛盾した時 |
| UNCONFIRMED | 読めない、権限が無い、上限を超えた、形が違う、矛盾する、許さないリンク、期待の値が決まっていない（【オーナー記入】が空）時 |
| NOT_REQUIRED | 条件つきの項目（7・9）で、承認された判断がその項目を要しない時だけ。理由に判断の参照を書く。呼び出し側の旗では決めない |

- **欠けは PASS にしない。**
- 道具の例外は UNCONFIRMED に変え、例外の型と文を理由に残す。

### 1.4 順番と止め方

1. **読むだけの項目**（1〜9、11、12。項目 13 は VM の事前点検の外：W54）をすべて走らせ、結果を記録する。副作用が無いので、途中の FAIL・UNCONFIRMED でも最後まで読む。全体の像を一度で残すため。
2. 1 の全部が PASS（または NOT_REQUIRED）の時だけ、**項目 10**（通信の試み）を走らせる。
3. 2 が PASS の時だけ、**項目 14**（一時の container を作る）を走らせる。
4. 全体の結果は、どれか一つでも PASS（または NOT_REQUIRED）でなければ、その最も悪いもの（FAIL ＞ UNCONFIRMED）。
5. **走らせなかった項目**（W52 追記2。P109-11）：2・3 の条件で走らせなかった項目 10・14 も、出力の `items` に入れ、結果を UNCONFIRMED、理由を「前の項目が PASS でないので走らせなかった（項目の番号）」と書く。欠けた項目を出力から省かない。
6. **項目 13**（W54。P111 F3）：VM の事前点検の項目ではないので、VM の出力の `items` に入れない（UNCONFIRMED としても書かない）。PF-12 は、非 VM の段の出力から判定器へ渡す（2 章 項目 13）。

**W49 5.4 との違い**【明記】：

- W49 5.4 は「一つでも UNKNOWN か FAIL があれば、そこで止める」としている。
- この設計は、読むだけの項目は最後まで読み、副作用のある項目（10・14）の前で止める。
- 理由：
  - 読むだけの項目に副作用は無く、続けても危険は増えない。
  - 一度の点検で直すべき点を全部見つけられ、VM の稼働の時間（費用）を減らせる。
- 全体の結果を PASS にしない点は同じである。

### 1.5 壊さないことの共通の根拠

- 読むだけの項目は、ファイルを読むことと、状態を表示する命令（`systemctl show`、`systemctl --version`、`docker info`、`getent`）だけを使う。
  - 設定の変更、サービスの起動・停止、package の追加、tracefs への書き込み（`tracing_on` など）はしない。
- 点検が書くもの（W52 追記2。P109-08・P109-12 で一覧にした）：
  1. **出力のファイル**と、出力を閉じた後に作る **manifest のファイル**（3.3）。manifest は、W50 2.2.1 の NR-3 で点検用の DS の記録を証拠のディレクトリへ移した後に作る（W54。P111 F10。3.3）。置き場は、証拠のディレクトリ（W50 BC-9）の下の新しいファイル。既存のファイルは上書きしない（`O_CREAT|O_EXCL`）。
  2. 項目 14 による **DS の記録への書き込み**：予約と登録が DS の記録に行として残る【確認済み：A `5252936` の `src/agent_core_supervisor/supervisor.py` で、`reserve`（500 行）と `register`（970 行）が `_write`（390 行）を呼び（525 行と 1007 行）、`_write` が 401 行の `self._record.append` で記録に足す。P109-08。行番号は W55 で今の A に合わせた】。そのため、点検は **BC-6 で作った点検用の DS の記録**を使い、E-6 本番の記録は点検の後に W50 2.2.1 で新しく作る（設計担当の決定）。
  3. 項目 14 による **Docker の状態とログ**：container の作成と削除が、Docker の状態のディレクトリ（`/var/lib/docker` の下。userns-remap では remap 用の下の場所【推測】）と daemon のログ（journald）に残る。消さない。点検の証拠として記録する。
  4. 項目 10 による **ネットワークの packet**（VM の外の規則の記録に残りうる）。
- 設定の変更、package の追加はしない。詳しくは各項目に書く。

---

## 2. 14 項目の設計

番号は W49 5.4 の「順」。PF の対応は 5 章。

### 項目 1：OS とカーネル（PF-01 の一部、環境の要件 1）

| 欄 | 内容 |
|---|---|
| 読むもの | `/etc/os-release`。Ubuntu 24.04 では `../usr/lib/os-release` へのリンク【確認済み：C02 の `evidence/T18/repro_capabilities_proc_self.out`「/etc/os-release is a link: True -> ../usr/lib/os-release」。ただし監査の container での観測】。4 章の規則で解決する。<br>`/proc/sys/kernel/osrelease`（カーネルの版の文字列） |
| 期待 | `ID=ubuntu`、`VERSION_ID="24.04"`。カーネルの版の主と副が 5.14 以上（A の `docs/design/phase-2/SG1_AND_SR04_PLAN.md` 3 章 76 行、D53 259 行）。版の文字列は、構築の時の記録（W50 BC-1）と一致する |
| 止め方 | 読めない・リンクが許す形でない → UNCONFIRMED。ID・版・カーネルが違う → FAIL。BC-1 の記録が無い → UNCONFIRMED |
| 権限 | root は要らない【確認済み：C02 は `/etc/os-release` を uid 65534 で読んだ】。`/proc/sys/kernel/osrelease` も一般の利用者が読める【推測】 |
| 壊さない根拠 | 読むだけ |

### 項目 2：init と DS の unit（PF-03、環境の要件 2）

| 欄 | 内容 |
|---|---|
| 読むもの | `/proc/1/comm`。<br>`systemctl --version` の 1 行目（systemd の版）。<br>`systemctl show agentcore-deadline-supervisor.service -p KillMode -p KillSignal -p TimeoutStopUSec -p Restart -p RestartUSec -p WatchdogUSec -p Delegate -p NotifyAccess -p InvocationID`（例。未確認）。<br>権威と起動器の unit（W50 BC-10a）：`systemctl show <権威の unit> -p User -p RuntimeMaxUSec -p TimeoutStopUSec -p Restart -p LoadState -p ActiveState -p UnitFileState`（例。未確認。W52 追記2。K-6。`Restart`・`ActiveState`・`UnitFileState` は W54 で追加。P111 F8・F9）。<br>承認した環境の文書の写し（W50 BC-12）の `emergency_stop.max_run_s` と、停止の余裕（W50 1.1 の定義、6 章 #26） |
| 期待 | `/proc/1/comm` が `systemd`。<br>unit の設定が `REQUIRED_UNIT_SETTINGS` と一致：`KillMode=control-group`、`KillSignal=9`、`TimeoutStopUSec=2s`、`Restart=always`、`RestartUSec=1s`、`WatchdogUSec=5s`、`Delegate=yes`【確認済み：A の `tests/support/e6_evidence.py:862〜870`】。`NotifyAccess=main`【確認済み：A の `deploy/deadline-supervisor/agentcore-deadline-supervisor.service` 41 行。D55 の PF-03 にあるが判定器は読まない（P109 の X2）。W52 追記2。P109-13】。<br>`InvocationID` が空でない。<br>systemd の版は BC-1 の記録と一致。<br>権威の unit：`LoadState=loaded`、`User` が authority、`Restart=no`（W54。P111 F9）、`RuntimeMaxUSec` が `infinity` でなく 0 でない、`RuntimeMaxUSec` ＋ `TimeoutStopUSec` ＋ 余裕 ≤ `max_run_s`（K-7。関係と二つの時計の始まりの定義は W50 1.1 の 1 か所だけにあり、ここは参照する。W54。P111 F8）。権威の unit は実行ごとに起動する（W50 1.1）ので、点検の時は動いていない（`ActiveState` が `inactive`）。構築の時から有効にしない（`UnitFileState` が `enabled` でない）【提案】。`RuntimeMaxSec` の値そのものは B8 で固定するので、ここでは関係だけを見て値を記録する。B9 の前の読み直し（6 章）で、B8 で固定した値と比べる |
| 止め方 | 読めない・鍵の重複 → UNCONFIRMED。値が違う → FAIL。権威の unit が無い・`RuntimeMaxUSec` が `infinity` → FAIL。権威の unit の `Restart` が `no` でない・点検の時に動いている・`enabled` → FAIL（W54）。`max_run_s` か余裕が【オーナー記入】のまま → UNCONFIRMED |
| 権限 | root は要らない【推測】 |
| 壊さない根拠 | `systemctl show` と `--version` は状態の表示だけ。`start`・`stop`・`daemon-reload` は使わない |

**W49 5.4 との違い**【明記】：W49 5.4 の項目 2 は init だけだった。PF-03（unit の設定と `InvocationID`）を覆うため、unit の表示を加えた。W52 追記2 で、外側の期限（OD-87-11 の決定）を確かめるため、権威と起動器の unit を加えた（P109 の K-6）。

### 項目 3：cgroup（PF-02、環境の要件 3）

| 欄 | 内容 |
|---|---|
| 読むもの | `/proc/<点検のプロセスの pid>/mountinfo`（`/proc/self` はリンクなので、pid の数字のディレクトリで読む。4 章）。<br>`/proc/<pid>/ns/mnt` と `/proc/1/ns/mnt` のリンクの値（同じ mount namespace にいることの確認）。<br>`/sys/fs/cgroup/cgroup.controllers`。<br>委任の部分木 `/sys/fs/cgroup/system.slice/agentcore-deadline-supervisor.service`（W50 1.1）の `fstatat`（所有者）と、その下の `cgroup.kill` の `fstatat`（開かない。4 章） |
| 期待 | `/sys/fs/cgroup` の mount は一つだけで、種類は `cgroup2`。種類 `cgroup`（v1）の mount は無い。<br>二つの mount namespace が同じ。<br>`cgroup.kill` は通常のファイルで、所有者に書き込みの権限がある。<br>委任の部分木の所有者は DS の UID【推測：`Delegate=yes` での systemd の所有の移し方。E-5 の A1 の配置で観測した（D24、D57 9 章）が、E-6 の VM では未確認】 |
| 止め方 | mountinfo が読めない・namespace が違う → UNCONFIRMED。v1 がある・`cgroup2` でない・`cgroup.kill` が無い・所有者が違う → FAIL |
| 権限 | `/proc/1/ns/mnt` のリンクを読むには root が要る【推測】。他は要らない【推測】 |
| 壊さない根拠 | 読むだけ。`cgroup.kill` は開かない（書き込みの事故を構造で防ぐ） |

### 項目 4：MAC（PF-04、環境の要件 4）

| 欄 | 内容 |
|---|---|
| 読むもの | `/sys/module/apparmor/parameters/enabled`。<br>`/sys/kernel/security/apparmor/profiles` |
| 期待 | `enabled` が `Y`。<br>profiles の一覧に、承認した profile が `(enforce)` で一行だけある。承認した profile の案は `docker-default`（W50 1.1。E-5 で承認された `docker-default (enforce)`、A の `src/agent_core_broker/docker_backend.py:321`）【確認済み（E-5 の値）／オーナー記入（E-6 の確定）】 |
| 止め方 | 読めない → UNCONFIRMED。無効・complain・profile が無い → FAIL。profile が【オーナー記入】のまま → UNCONFIRMED |
| 権限 | profiles の一覧は root だけが読める【推測】 |
| 壊さない根拠 | 読むだけ。profile の読み込み・変更はしない |

実際の container が承認した profile で閉じ込められていることは、項目 14 で一時の container について確かめる。

### 項目 5：Docker（PF-05、環境の要件 5）

| 欄 | 内容 |
|---|---|
| 読むもの | **先に** `systemctl show docker.service -p ActiveState`（例。未確認）。`active` の時だけ、`docker info --format '{{json .}}'` の出力（例。未確認）。<br>`/etc/docker/daemon.json`。<br>`/sys/kernel/security/apparmor/profiles` の `docker-default` の行（項目 4 で読む行。PF-05 の事実 `docker_default_profile` に写す。W55） |
| 期待 | `ServerVersion` が承認した固定の版（【オーナー記入】、W50 1.1）。<br>`SecurityOptions` に `name=userns` を含む【確認済み：判定器の PF-05、A の `e6_evidence.py:923〜929`】。AppArmor と既定の seccomp を示す項目も含む【推測：Docker が出す文字列の正確な形は未確認】。**【決定（設計担当）。W56（W55 の判断 4）】正確な文字列は、段階 3 の最初の事前点検で実の出力から確かめる**。それまで、下の判定器が受ける形は【未確認】のままにする。<br>**【決定（設計担当）。W55】AppArmor と seccomp を必須にする**：`SecurityOptions` に `name=apparmor`（鍵は `name` だけ）と `name=seccomp,profile=<Docker の既定の profile>`（判定器は `builtin` と `default` を既定と数える）がある。AppArmor の `docker-default` が強制（`docker-default (enforce)`）。<br>`CgroupDriver` が `cgroupfs`。<br>`daemon.json` の値が A の `deploy/deadline-supervisor/daemon.json.example`（W50 5.4）と一致し、SHA-256 が W50 BC-5 の記録と一致 |
| 止め方 | `docker.service` が `active` でない → `docker info` を呼ばずに UNCONFIRMED（W52 追記2。P109-10：`docker info` は socket の起動で dockerd を起こしうる【推測】。それはサービスの起動にあたる）。出力が JSON でない・上限を超える → UNCONFIRMED。値が違う → FAIL。版が【オーナー記入】のまま → UNCONFIRMED。<br>**AppArmor・seccomp（W55。設計担当の決定）**：構造の不正（`SecurityOptions` が `name=...` の一覧でない、同じ鍵や名前が二度）、AppArmor か seccomp の項目が無い、seccomp が `unconfined`、`docker-default` が `complain`・`kill`・`unconfined`・`prompt`（強制でない）、`docker-default` の行が無い → **FAIL**。項目の形が分からない（AppArmor の項目に知らない鍵、seccomp に `profile` が無いか知らない鍵、知らない profile、profile の行の形や mode が分からない） → **UNCONFIRMED**。二つを分ける（P112 I1）。問題が複数ある時は FAIL を優先する |
| 権限 | Docker の socket を使うので root が要る（点検のために利用者を `docker` group に加えることは設定の変更なのでしない。`docker` group に入るのは、構築の時に加える p2 だけ（W50 BC-5。W56）） |
| 壊さない根拠 | `docker info` は表示だけ。container・image・network は作らない。dockerd が動いている時だけ呼ぶので、サービスを起こさない |

### 項目 6：利用者と権限（PF-07、環境の要件 7）

| 欄 | 内容 |
|---|---|
| 読むもの | `getent passwd` で、W50 1.1 の利用者（p1・p2・ds・collector・authority・harness。harness は W52 で追加）。<br>`getent group docker`（所属は p2 だけのはず。W56）。<br>**`getent group agentcore-ipc`（所属は p1・p2 だけのはず）と `getent group agentcore-ds`（所属は p2 だけのはず。ds は主の group として入る）。W57。P114 PL4。W50 1.1・BC-3**。<br>各役の主の group と所属の group の一覧（例：`id -g <利用者>` と `id -G <利用者>`。例。未確認。W55）。<br>権威の置き場と anchor の鍵の置き場の `fstatat`（パス、ディレクトリか、所有者、group、4 桁の mode。W55）と、拡張の ACL の有無（W56）。<br>動いている DS のプロセスの `/proc/<pid>/status` の `Uid` と `CapEff`（pid は `systemctl show -p MainPID`）。<br>Docker の socket（`/run/docker.sock` など）の `fstatat`（所有者、group、4 桁の mode。W56）と、拡張の ACL の有無（W57。P114 J1）。<br>**拡張の ACL の事実の取り方の案（W57）**：権威の置き場・anchor の鍵・Docker の socket の各パスで `getfacl --absolute-names --numeric <パス>`（例。未確認）を走らせ、注記の行（`#` で始まる行）と空の行を除いて、`user::`・`group::`・`other::` の 3 項目のほかの項目（名前つきの `user:<名前>:`・`group:<名前>:`、`mask::`、ディレクトリの `default:` の項目）が 1 つでもあれば `extended_acl` を真、3 項目だけなら偽とする。`getfacl` が無い・失敗した・出力の形が読めない時は、`extended_acl` を出さない（判定器は UNCONFIRMED にする）。**本物の出力の形（注記の行、項目の書き方、`default:` の出方）は、段階 3 の最初の事前点検で確かめる**（W56 の判断 3）。`ls -l` の mode の後の `+` の印も同じ事実の手がかりになるが、案は `getfacl` の項目で決める【提案】 |
| 期待 | UID がすべて違い、どれも 0 でない。harness の UID から、権威の置き場と anchor の鍵の置き場を読めない（W52 で追加。`fstatat` の所有者と mode で確かめる）。<br>DS の `CapEff` が `0000000000000000`【確認済み：判定器の PF-07、A の `e6_evidence.py:936〜943`】。<br>**【訂正（設計担当）。W56】`docker` group に入るのは p2 だけ。ds を含むほかの役（p1・ds・collector・authority・harness）は入らない**。W52 追記2 から W55 までの「p2 も入っていない」は誤りだった。根拠：A（`impl/phase-2-evaluation` の `d738f1b`）の `src/agent_core_broker/__main__.py:61`（`--docker-socket`）・`src/agent_core_broker/docker_api.py:30`（`DEFAULT_SOCKET`）、`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` 230 行（`agentcore-p2` だけ `docker` の群）・80 行（DS は docker の群になく、Docker のソケットに接続できない）、`docs/design/phase-2/DEADLINE_SUPERVISOR_DESIGN.md` 26 行（Docker API での停止は不採用。P2 だけが持つ）・172 行（DS は Docker API を持たない）【確認済み】。<br>socket は root と `docker` group の外から書けない。<br>**【決定（設計担当）。W55、W56 で訂正】** `docker` group に入ってよい役は、承認した値 `preflight_expected.docker_socket_roles`（今の承認は `["p2"]`）で決める。一覧の役は `docker` group に入っており、所有者・group・mode から socket に書ける。一覧の外の役（ds・p1・collector・authority・harness）は `docker` group に入っておらず、socket に書けない（W55 は p2 を禁じ、ds を判定しなかった。逆だった）。harness の UID と group から、権威の置き場（ディレクトリ。r か x で読めるとする。W55 の判断 3 でこのまま）と anchor の鍵（ファイル。r で読めるとする）を読めない。mode が読みを許さず、拡張の ACL が無い（`extended_acl` が false）ことで確かめる（W56）。<br>**W57（P114 J1）**：Docker の socket も拡張の ACL が無い（`extended_acl` が false）。<br>**W57（P114 J3）**：権威の置き場と anchor の鍵は、承認の値のパス（`authority_store_path`・`anchor_key_path`）にあり、置き場はディレクトリ、鍵はファイルで置き場の下にあり、どちらも所有者が authority。<br>**W57（P114 PL4）**：`agentcore-ipc` の group には p1・p2 だけが入り、ほかの役（ds・collector・authority・harness）は入らない。`agentcore-ds` の group には ds と p2 だけが入り、ほかの役（p1・collector・authority・harness）は入らない。docker・`agentcore-ipc`・`agentcore-ds` の 3 つの GID は互いに違う。**【決定（設計担当）。W58 の決定 2】入ってよい役は承認の値 `ipc_group_roles`（`["p1", "p2"]`）と `ds_group_roles`（`["ds", "p2"]`）で決める**（W57 の判定器の定数をやめた。根拠：A `1924851` の `tests/support/os_layout.py` 22〜23 行、`tools/e5/setup_host.sh` 84〜86 行、DS の unit の 13・54・55 行）。<br>**事実の形（W55）**：`users` の各項目は `{name, uid}` のまま（P112 I2）。別の欄に、`groups`（6 つの役ごとに `{"primary": <gid>, "gids": [...]}`。主の group を一覧に含む。空の一覧は「示されていない」。P112 F3）、`docker_group_gid`、`protected_stores`（`authority_store` と `anchor_key`。`path`・`is_dir`・`uid`・`gid`・4 桁の `mode`。W56 で任意の欄 `extended_acl`（真偽値）を加えた）。Docker の socket の `mode` は 4 桁の 8 進数に限る（PF-12 と置き場に合わせた。W56）。承認の側は `preflight_expected` の任意の欄 `docker_socket_roles`（承認した役の名前の一覧。空、重複、知らない役は拒む。W56）。<br>**事実の形（W57）**：Docker の socket の欄は `uid`・`gid`・`mode` と `extended_acl`（真偽値）だけ。ほかの鍵は形の不正（P114 J1）。`ipc_group_gid` と `ds_group_gid` を加えた（P114 PL4）。**承認の形（W57）**：`docker_socket_roles` は必須で、値は `["p2"]` ちょうど（list）に限る。それ以外（p1 を含む、全部の役、ds だけ、空、重複、list でない）は、承認の値を読む時点で拒む（判定器の `BoundsError`。P114 J2。W56 の判断 2）。`authority_store_path` と `anchor_key_path` は必須で、どちらも正規化した絶対のパス、鍵は置き場の下（P114 J3）。<br>**W58（決定 1）**：harness の UID と group から、権威の置き場と anchor の鍵に書けない（mode の w。置き場のディレクトリの w は中の項目を作れ・消せる、鍵のファイルの w は中身を変えられる）。読みと同じく、所有者・group・other の順の POSIX の規則と ACL の規則による。<br>**承認の形（W58。決定 2）**：`ipc_group_roles` と `ds_group_roles` を加えた。どちらも必須で、値は `["p1", "p2"]`・`["ds", "p2"]` ちょうど（list で、この順）に限る。それ以外（無い、順が違う、役が多い・少ない、重複、list でない、知らない役）は、承認の値を読む時点で拒む（判定器の `BoundsError`）<br>**【決定（設計担当）。W59。P116 K1・I2・K2】** 権威の置き場と anchor の鍵は、W50 BC-10 の配置そのものを満たす：所有者は authority、**group と other の bit（mode の `0o077`）がすべて 0**。そのため p1・p2・ds・collector・harness のどれも mode では読めず、書けない（ACL の規則はそのまま）。所有者の bit は、鍵に r、置き場に rwx（authority が使える）。鍵は置き場の**直下**（`dirname(anchor_key_path) == authority_store_path`）。set-ID と sticky の bit（`0o7000`）は見ない（W59 の判断を仰ぐ点 1）。<br>**承認の形（W59）**：承認の値の 5 つ（`docker_socket_roles`・`ipc_group_roles`・`ds_group_roles`・`authority_store_path`・`anchor_key_path`）は、判定器が使う時にも承認の定数と形に照らし直す（I1。`dataclasses.replace` などで作り直した承認も通さない） |
| 止め方 | 読めない → UNCONFIRMED。UID の重複・0・capability あり・p1 が socket に届く → FAIL。<br>W55・W56：承認した役の一覧の外の役（ds を含む）が `docker` group にいる・socket に届く、一覧の役（p2）が `docker` group にいない・socket に届かない（E-6 が動かない）、harness が権威の置き場か鍵を読める → FAIL。役の group、`docker` group、置き場が示されていない（形が違う）、socket の mode が 4 桁でない、`extended_acl` が真偽値でない → FAIL。<br>W57：承認の値 `docker_socket_roles` が無いか `["p2"]` ちょうどでない、`authority_store_path`・`anchor_key_path` が無いか鍵が置き場の下に無い → 承認の値を読む時点で拒む（判定はしない。W56 の「無い → UNCONFIRMED」を改めた。P114 J2・J3）。権威の置き場か鍵が承認のパスに無い、置き場がディレクトリでない、鍵がファイルでない、所有者が authority でない → FAIL（P114 J3）。Docker の socket の欄に余分な鍵がある、`extended_acl` が真偽値でない → FAIL。Docker の socket の ACL の事実が無い、または拡張の ACL がある → UNCONFIRMED（mode による FAIL が先。P114 J1）。`agentcore-ipc`・`agentcore-ds` の GID が示されていない → FAIL（示されていない）。3 つの GID のどれか 2 つが同じ、p1・p2 が `agentcore-ipc` に入っていない、ほかの役が入っている、p2 が `agentcore-ds` に入っていない、ds・p2 のほかの役が入っている → FAIL（P114 PL4）。<br>W58：harness が権威の置き場か鍵に書ける → FAIL（決定 1。読める時は読みの理由を先に出す）。承認の値 `ipc_group_roles`・`ds_group_roles` が無いか `["p1", "p2"]`・`["ds", "p2"]` ちょうどでない → 承認の値を読む時点で拒む（判定はしない。決定 2）。group の所属は承認の値の役と照らす（決定 2）。置き場か鍵が承認のパスに無い → FAIL のまま（決定 3）。<br>W56：harness の読みで、mode は読みを許さないが ACL の事実が無い、または拡張の ACL がある → UNCONFIRMED（mode が読みを許すなら ACL によらず FAIL）。問題が複数ある時は FAIL を優先する<br>**W59（K1・I2・K2・I1）**：置き場か鍵を mode で読める・書ける役がある → その役を名指しして FAIL（harness、所有者が authority でない、p1・p2・ds・collector の順）。役が届かなくても group か other の bit がある → FAIL（`the … gives its group or others a permission`）。authority が鍵を読めない、置き場に rwx が無い → FAIL。承認の鍵が置き場の直下に無い → 承認の値を読む時点で拒む。判定器に渡った承認の 5 つの値が承認の定数と形に合わない → `BoundsError`（判定はしない）<br>**W60（決定 1・3）**：置き場か鍵に setuid・setgid・sticky の bit（`0o7000`）がある → FAIL（`the … has a set-user-ID, set-group-ID or sticky bit`。group・other の bit の理由の後、所有者の bit の理由の前）。照らし直しで合わない承認は `BoundsError` のまま（決定 3） |
| 権限 | root は要らない【推測：`/proc/<pid>/status` は既定で一般の利用者が読める】 |
| 壊さない根拠 | 読むだけ |

**判定器との食い違い**【確認済み】：

- 今の判定器の PF-07 は、UID が**ちょうど 3 つ**であることを要求する（`len(set(f["uids"])) == 3`、A の `e6_evidence.py:939`）。
- 決まった配置（OD-87-2：案 A に harness の UID を加える。W49 4.2.3）は、管理の root を含めて 7 つ、root を除くと p1・p2・ds・collector・authority・harness の 6 つである（W50 1.1）。W54 で、ここにあった古い数（root を含めて 6 つ、root を除いて 5 つ）を直した（P111 F7）。
- 判定器は W-C6 で、root を除く 6 つの配置（役と UID の対応つき）に合わせる（W49 6.1）。7 章 W51-D2。
- W53 で 6 つの配置に、W55 で上の設計担当の決定（group、docker group、harness の読み）に合わせた（`dev/w-c6-judge` の draft。A・B には取り込んでいない）。
- W56 で、W55 の docker group の役の逆転を直した（承認した役 `docker_socket_roles` だけが入る。今は p2）。harness の読みの ACL と、socket の 4 桁の mode も加えた（`dev/w-c6-judge` の draft。7 章 W51-D14）。
- W58 で、harness の書きの FAIL（決定 1）と、group の役の承認の値 `ipc_group_roles`・`ds_group_roles`（決定 2）を加えた（`dev/w-c6-judge` の draft。7 章 W51-D16）。

### 項目 7：ptrace と dump（PF なし。OD-87-4 のための追加）

| 欄 | 内容 |
|---|---|
| 読むもの | `/proc/sys/kernel/yama/ptrace_scope`、`/proc/sys/kernel/core_pattern`、`/proc/sys/fs/suid_dumpable` |
| 期待 | OD-87-4 は案 A に決まった（W49 4.2.5。【決定（設計担当）】。W52 追記2。P109-15）。`ptrace_scope` が 1 以上、`suid_dumpable` が 0。`core_pattern` は記録する（期待の値は決めない）【提案】 |
| 止め方 | 読めない → UNCONFIRMED。`ptrace_scope` が 0、または `suid_dumpable` が 0 でない → FAIL。この項目は OD-87-4 の案 A の下で要るので、NOT_REQUIRED にしない |
| 権限 | root は要らない【推測】 |
| 壊さない根拠 | 読むだけ。`sysctl -w` はしない |

### 項目 8：trace の能力（PF-01 の一部、PF-14 の入力、環境の要件 12）

| 欄 | 内容 |
|---|---|
| 読むもの | `/sys/kernel/tracing/available_events`。<br>各 tracepoint の `/sys/kernel/tracing/events/<sys>/<event>/format` の全文：`cgroup/cgroup_rmdir`、`cgroup/cgroup_attach_task`、`sched/sched_process_fork`、`sched/sched_process_exit`、`signal/signal_generate`。<br>`/sys/kernel/tracing/trace_clock`。<br>instance（W50 1.1 の名前）の `/sys/kernel/tracing/instances/<名前>/options/record-tgid` |
| 期待 | 5 つの tracepoint がすべてある（B の `e6_capabilities.py:33〜39` の `TRACEPOINTS`）。<br>`format` の全文を出力に保存し、SHA-256 を W50 BC-8 の記録と照らす。<br>instance があり、`record-tgid` が 1 |
| 止め方 | 読めない → UNCONFIRMED。tracepoint が欠ける・`format` が BC-8 の記録と違う・instance が無い → FAIL |
| 権限 | tracefs は root だけが読める【推測】 |
| 壊さない根拠 | 読むだけ。`tracing_on`、`set_event`、`trace_clock`、instance の作成には書かない |

**判定器との食い違い**【確認済み】：

- 判定器の PF-01 が要求する tracepoint は 4 つで、`sched:sched_process_fork` を含まない（A の `e6_evidence.py:849〜859`）。
- 能力の検出の一覧は 5 つで、fork を含む（B の `e6_capabilities.py:33〜39`）。
- T18-F1・C5-N1 の直し（W-C6b）は fork の行の解析に依るので、この点検では 5 つを要求する。7 章 W51-D3。

`format` の全文を保存する理由：

- T18-F1・C5-N1・C5-N2 は、workload が制御する `comm` が `key=value` の欄を上書きする問題である。
- 直し（W-C6b）は、承認したカーネルの `format` に従う欄の位置で解析する。
- 欄の名前と順は、承認したカーネルで初めて分かる【未確認】（`docs/e6/ENVIRONMENT_REQUIREMENTS.md` 3 章、C02 の T18 の 7 章）。

### 項目 9：memfd と SQLite（PF なし。OD-87-3・OD-87-8 のための追加。memfd の部分は NOT_REQUIRED）

| 欄 | 内容 |
|---|---|
| 読むもの | 仮想環境の Python で、属性があるかだけを確かめる：`os.memfd_create`、`fcntl.F_ADD_SEALS`、`fcntl.F_GET_SEALS`、`sqlite3.sqlite_version`、`sqlite3.Connection.deserialize` |
| 期待 | OD-87-3 は案 A（プロセスの中の不変の bytes）に決まった（W49 4.2.4。W52 追記2。P109-15）。memfd の属性は要らない：memfd の部分は NOT_REQUIRED、理由に「OD-87-3 の案 A（W49 4.2.4）」と書く。属性の有無は記録だけする。<br>OD-87-8 は deserialize を受け入れると決まった（W49 4.2.1）。`sqlite3.Connection.deserialize` があり、`sqlite3.sqlite_version` を記録する |
| 止め方 | `deserialize` が無い → FAIL。読めない → UNCONFIRMED。memfd の部分は NOT_REQUIRED（判断の参照つき） |
| 権限 | root は要らない |
| 壊さない根拠 | 属性の有無を見るだけ。memfd を作らず、DB も開かない。bytecode を書かない（1.1） |

### 項目 10：通信の遮断（PF-08、環境の要件 8）

| 欄 | 内容 |
|---|---|
| 読むもの | p1 の利用者として、オーナーが決めた**試験用の宛先**（【オーナー記入】。公開のネットワークは使わない。D55 11 章 PF-08）へ接続を試みた結果。<br>例：VM の外の運用者の受け手への TCP 接続、名前の解決の試み。期限は【オーナー記入】 |
| 期待 | どの試みも `blocked`。**かつ陽性の対照**（W52 追記2。P109-09）：同じ時に、運用者が許された経路（VM の外の管理の側）から同じ受け手に届くことを確かめ、VM の外の作業の記録に書く |
| 分類 | `blocked`：期限切れ、`EHOSTUNREACH`、`ENETUNREACH`。ただし陽性の対照が届いた時だけ `blocked` と数える。<br>`EACCES`・`EPERM`：VM の中の規則（guest の firewall など）による拒否でもありうる。PF-08 は host の側の遮断を求めるので、VM の外の規則の記録（W50 E1-2／E2-2）で確かめるまで `unknown` にする。<br>`reachable`：接続の成立、`ECONNREFUSED`（相手まで届いて拒否された）、名前の解決の成功。<br>それ以外：`unknown` |
| 止め方 | `reachable` が一つでも → FAIL。陽性の対照が届かない（受け手が止まっている、宛先の誤り）→ UNCONFIRMED。`unknown` → UNCONFIRMED。宛先が【オーナー記入】のまま → UNCONFIRMED |
| 権限 | p1 として走らせるために、root から利用者を切り替える（例：`runuser -u <p1> --`。未確認）。試みそのものに root は要らない |
| 壊さない根拠 | packet を送るだけで、設定は変えない。宛先は試験用だけ。読むだけの項目がすべて PASS の後にだけ走らせる（1.4） |

E2 では、運用者が VM の外で host の側の規則（W50 E2-2）を記録し、この結果と照らす。E1 では、事業者の firewall の規則（W50 E1-2）を照らす。どちらも VM の外の作業で、この点検の出力とは別の記録にする。陽性の対照の結果も同じ記録に書く。点検の出力の項目 10 の結果は、その記録の参照（SHA-256）を `reads` に持つ。記録が無ければ、項目 10 は PASS にしない【提案】。

### 項目 11：上限（PF-09、環境の要件 9）

| 欄 | 内容 |
|---|---|
| 読むもの | `/sys/devices/system/cpu/online`（vCPU の数）、`/proc/meminfo` の `MemTotal`、委任の部分木の `pids.max`・`memory.max`、証拠のディレクトリのファイルシステムの `statvfs`（容量）。<br>承認した環境の文書の写し（W50 BC-12）の `limits` と `emergency_stop.max_run_s` |
| 期待 | vCPU・記憶・disk が承認した値と一致する（記憶は、カーネルの予約の分だけ少なく見える【推測】ので、許す差をオーナーが決める：【オーナー記入】）。<br>`max_run_s` が 1 以上【確認済み：判定器の `_pf09`、A の `e6_evidence.py:878〜885`】 |
| 止め方 | 読めない → UNCONFIRMED。値が違う → FAIL。承認した値が空 → UNCONFIRMED |
| 権限 | root は要らない【推測】 |
| 壊さない根拠 | 読むだけ。上限を変えない |

### 項目 12：保管と破棄の手順（PF-10・PF-11）

| 欄 | 内容 |
|---|---|
| 読むもの | VM の中に置いた、承認した環境の文書と準備の文書の写し（W50 BC-12）とその SHA-256。<br>その中の `destruction.procedure_sha256`、`emergency_stop.test_procedure_sha256`、`vm_lifetime.procedure_sha256`、`evidence.approval_ref` |
| 期待 | 文書の SHA-256 が、オーナーの承認の記録（段階 1）の値と一致する。<br>三つの手順の SHA-256 が 64 桁の 16 進数。R の `tests/support/e6_preparation.py:74` の `HEX` が 16 進数として確かめるのは、このうち `emergency_stop.test_procedure_sha256` と `destruction.procedure_sha256` の二つだけ【確認済み】。`vm_lifetime.procedure_sha256`（`environment.example.json`）も同じ形を要する【提案】。<br>出力の manifest は、この項目では読まない。出力を閉じ、W50 2.2.1 の NR-3 で点検用の DS の記録を移した後に、別のファイルとして作り（W54。P111 F10）、VM の外で照合する（3.3。W52 追記2。P109-12：出力の中の manifest は自分自身を指すので作れない） |
| 止め方 | 文書が無い・形が違う → UNCONFIRMED。SHA-256 が違う → FAIL。<br>**【決定（設計担当）。W55】PF-11 の判定**：三つの手順の digest を、承認した仕様の値（`preflight_expected.procedure_sha256`）と、VM の外の運用者の記録（`ledger` の `PF-11.procedure_sha256`）の**両方**と照らす。どちらかと食い違えば FAIL。記録が無い・形が違う（三つの鍵ちょうどでない、64 桁の 16 進数でない） → UNCONFIRMED。仕様との食い違いは、記録が無くても FAIL。<br>**【決定（設計担当）。W56（W55 の判断 5）】運用者の記録は、E-6 の独立の担当が VM の外で書き、点検の出力とは別の入力（判定器の `ledger`）として渡す**。VM の中の点検は、この記録を書かず、読まない |
| 権限 | root は要らない |
| 壊さない根拠 | 読むだけ。manifest のファイルは、1.5 の書き込みの一覧の 1 にある |

### 項目 13：非 VM の回帰の環境の適合（PF-12、NV-1）— VM の事前点検の外（W54）

**走らせる場所**（W54。P111 F3。設計担当の決定：OD-W49-20 は今の開発の環境（非 VM、$0）で確かめる）：

- この項目は、E-6 の VM の事前点検では走らせない。1.4 の順にも、VM の出力の `items` にも入れない。番号は W49 5.4 の順に合わせて残す。
- 非 VM の開発の環境で、実行の利用者（非 root）として、別の段として走らせる。出力は 3.4 の `PF-12` の欄の形で、別のファイルにする。1.2 の読み方と 1.3 の結果の種類はそのまま使う。
- 判定器の PF-12 は、この段の出力から受け取る。W49 6.1 の W-C11 の受入の基準には入れず、W-C11 の前提にする。

| 欄 | 内容 |
|---|---|
| 読むもの | 管理の場所（file broker が使う area。パスは【オーナー記入】）の `/` から各祖先と、area そのものの `fstat`：種類、所有者の UID、mode、sticky |
| 期待 | 各祖先が `_safe_ancestor` の規則を満たす：ディレクトリで、所有者が root か**実行の利用者**、group・other が書けない（sticky なら例外）【確認済み：A の `src/agent_core/adapters/file_broker.py:217〜221`】。<br>area そのものは private（所有者が実行の利用者、group・other の権限なし。`_private_dir`、同 208〜214 行） |
| 止め方 | 読めない → UNCONFIRMED。規則に合わない祖先がある → FAIL |
| 権限 | root は要らない。非 VM の開発の環境で、実行の利用者（非 root）として読む（W54） |
| 壊さない根拠 | 読むだけ |

**既存の定義との食い違い**【確認済み】：

- D57 8.4 は、D55 の PF-12 の記述「`/` と祖先が root の所有」を訂正している。「祖先がすべて root の所有」は十分条件の一つで、唯一の条件ではない。
- PF-12 は**非 VM の回帰の環境**（NV-1：通常の pytest の全件と 388 件を、識別ごとの JUnit で示す環境）の条件である（D55 466・503 行、D57 8 章）。
- しかし次の三つは、これを「E-6 の VM の中の、root の所有の確認」として書いている。
  - W49 5.4 の項目 13（「`/` と祖先の所有者 → root の所有」）
  - W50 の BC-1
  - W50 1.3 の 12 行
- この設計は D57 8.4 に従う。NV-1 の環境は、設計担当の決定（OD-W49-20）で、今の開発の環境（非 VM、$0）に決まった。そのため W54 で、この項目を VM の事前点検から外した（P111 F3）。
- W52 の追記：W49 の 5.4 の項目 13・5.2 の 12 行と、W50 の BC-1・1.3 の 12 行は、D57 8.4 の規則に直した。
- W54 の追記：W49 の 5.2 の 12 行・5.4 の項目 13・6.1 の W-C11 と、W50 の 1.3 の 12 行・4 章の 12 行・BC-1 も、非 VM の段に合わせた。
- 判定器の PF-12 は真偽値一つ（`ancestors_safe`）しか見ない（T17-F3）。3.4 の欄で中身を照合できるようにする。

### 項目 14：userns-remap と A1 の両立（PF-06。PF-04 の実際の閉じ込めを兼ねる）

| 欄 | 内容 |
|---|---|
| 読むもの | **点検用の DS の記録**（W50 BC-6。W52 追記2。P109-08）を使う DS に登録を予約させ、承認した image（**E-6 の作業の image と同じ、E-5 と同じ busybox を image の ID で固定したもの**。ID は承認の値で、値は段階 2 で決める。W50 の BC-5 であらかじめ取得したもの。W58 の決定 6・7）で、一時の container を作る（`HostConfig.CgroupParent` を予約した親に、通信なし、読み取り専用の root、短い sleep。例。未確認）。<br>container の init の `/proc/<pid>/cgroup`、親の cgroup のディレクトリの `fstatat`（所有者）、`/proc/<pid>/attr/current` |
| 期待 | container の cgroup が予約した親の下にある。親の所有者が DS の UID のまま。**点検は DS の UID（BC-3 の記録）と比べる**。判定器の PF-06 は所有者が 1 以上であることだけを見て、DS の UID とは比べない【確認済み：A の `e6_evidence.py:930〜935`、P109 の X1。W52 追記2。P109-17】。判定器の直しは W-C6（7 章 W51-D12）。<br>`attr/current` が承認した profile で `(enforce)`（E-5 の `test_container_runs_confined_by_the_approved_mac_profile` と同じ確かめ方。`E5_RUN_46166454491.md` 79 行）【確認済み（E-5 の確かめ方）】。<br>後始末の後、container が無く、親の cgroup が DS の予約の解放で消えている |
| 止め方 | image が無い → UNCONFIRMED（**取得しない**。取得は通信と package の追加にあたる）。image の ID が承認の値の ID と違う → 走らせずに FAIL【**決定（設計担当）。W59**。W58 の判断 2。もとは W58 の決定 6 による【提案】】。点検は一時の container の image の ID を事実 `image_id`（`sha256:` と 64 桁の 16 進。`docker image inspect --format '{{.Id}}'` の形。例。未確認）として出し、判定器（PF-06）は承認の値 `work_image_id` と照らす。違えば置き場の判定より先に FAIL。事実の `image_id` が `null` → image が無い：UNCONFIRMED（取得しない。一時の container は走らないので、配置は判定しない）。`image_id` の欄が無いか形が違えば FAIL（形の不正）【**決定（設計担当）。W60**。W59 の判断 2】。予約・作成に失敗 → UNCONFIRMED。位置・所有者・profile が違う → FAIL。後始末が確かめられない → FAIL として記録し、運用者に知らせ、点検の全体を止める。DS が本番の記録を使っている（点検用の記録でない）→ 走らせずに UNCONFIRMED |
| 権限 | root（Docker の socket）と、DS の socket への接続 |
| 壊さない根拠 | **読むだけではない。** 一時の container と cgroup を作り、消す。点検用の DS の記録に予約と登録の行が残り、Docker の状態とログに作成と削除が残る（1.5）。本番の DS の記録は、点検の後に新しく作る（W50 2.2.1）。設定の変更、package の追加、image の取得はしない。通信は無い。故障の注入はしない。D55 11 章は PF-06 を区分 5（破壊しない事前の確認）に入れている【確認済み】 |

---

## 3. 出力の形式

### 3.1 全体の欄【提案】

```text
{
  "schema": "agent-core/e6-preflight/v1",
  "environment_id": "<承認した環境の文書の environment_id>",
  "approvals": {"preparation_ref": "...", "deployment_ref": "...", "qualification_ref": "..."},
  "bound": {
    "environment_doc_sha256": "...",
    "preparation_doc_sha256": "...",
    "approved_procedure_sha256": {"destruction": "...", "stop_test": "...", "vm_lifetime": "..."}
  },
  "host": {
    "machine_id": "<sha256 of /etc/machine-id>",
    "product_uuid": "<sha256 of /sys/class/dmi/id/product_uuid>",
    "virtualization": "<systemd-detect-virt の出力>",
    "boot_id": "<from /proc/sys/kernel/random/boot_id>",
    "kernel_release": "...",
    "mnt_ns": {"self": "...", "pid1": "..."}
  },
  "expected_host": {"machine_id": "...", "product_uuid": "...", "source": "<構築の記録の参照>"},
  "tool": {"repo_commit": "...", "files": [{"path": "...", "sha256": "..."}], "python": "...", "argv": ["..."]},
  "runner": {"started_by": "<管理の root の名前>", "per_item_euid": {"1": 65534, "3": 0}},
  "clock": {"utc_start": "...", "utc_end": "...", "boottime_start_ns": 0, "boottime_end_ns": 0},
  "items": [
    {
      "seq": 1,
      "id": "P01",
      "euid": 65534,
      "pf": ["PF-01"],
      "reads": [
        {"kind": "file", "path": "/etc/os-release", "link": "../usr/lib/os-release",
         "resolved": "/usr/lib/os-release", "bytes": 0, "sha256": "...", "content": "..."}
      ],
      "observed": {"config": {}, "volatile": {}},
      "expected": {},
      "expected_source": "<環境の文書の欄の名前>",
      "result": "PASS | FAIL | UNCONFIRMED | NOT_REQUIRED",
      "reasons": ["..."],
      "prev": "<前の項目の digest。最初は bound と host の digest>",
      "digest": "<この項目の正準の JSON の SHA-256（digest を除く）>"
    }
  ],
  "summary": {"result": "...", "counts": {"PASS": 0, "FAIL": 0, "UNCONFIRMED": 0, "NOT_REQUIRED": 0}},
  "config_digest": "<SHA-256 of 3.1.1 の入力（設定だけ）の正準の JSON>",
  "record_digest": "<SHA-256 of 正準の記録の全体（record_digest と mac を除く）>",
  "mac": "<任意。3.2 の 3>"
}
```

- 正準の JSON：鍵の順を並べ、空白なし、UTF-8（`json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)` 相当）【提案】。
- `content` は 64 KiB 以下の時だけ入れる。超えたら SHA-256 と大きさだけにする。tracepoint の `format` は全文を入れる（項目 8）。
- machine-id と product_uuid は、値そのものではなく SHA-256 を残す。識別の照合には足り、値は出力に出さない【提案】。
- `observed` は、設定の値（`config`）と、起動や呼び出しのたびに変わる値（`volatile`）に分ける（W54。3.1.1）。

### 3.1.1 `config_digest` の入力（正の定義。W54。P111 F1）

【決定（設計担当）】（2026-12-06、P111 の後。W54 の指示）：`config_digest` の入力は「設定」だけにする。`boot_id`、`InvocationID`、`MainPID` など、起動や呼び出しのたびに変わる値は入力から外し、記録だけにする。**この節が唯一の定義である。** 6 章と W50 2.2.1 の NR-6 は、ここを参照する。

- **入力**（次の鍵だけを持つ一つの JSON を、3.1 の正準の形にして SHA-256 を取る。鍵の名前と形は【提案】）：
  - `environment_id`
  - `bound`（全体）
  - `host` のうち `machine_id`、`product_uuid`、`virtualization`、`kernel_release`
  - `items`：VM の読むだけの項目（1〜9、11、12）ごとの `{"id": ..., "config": <observed.config>}`。項目 10・14 は入れない（副作用があり、結果が実行ごとに変わる）。項目 13 は VM で走らせない（2 章 項目 13）。
- **入力から外し、記録だけにする値**（`host` か `items[*].observed.volatile` に残す）：
  - `host.boot_id`、`host.mnt_ns`（再起動で変わる）。
  - 項目 2：DS の unit の `InvocationID`（起動ごとに変わる。W50 NR-5 は変わることを求める）。権威の unit の `ActiveState`。
  - 項目 3：委任の部分木の inode（PF-02 の inode の安定は区分 6 か本番で見る。5 章）、mountinfo の mount の番号【推測：再起動で変わりうる】。
  - 項目 6：DS の `MainPID` と、その pid に結び付く `/proc/<pid>/status` の値。ただし `Uid` と `CapEff` は設定として `config` に置く。
  - 点検のプロセスの pid、空き容量、時刻と時計（`clock`）。
  - DS の記録の中身（点検用と本番で違う。W50 NR-6）。
- `reads[*]` は入力に入れない（`content` に変わる値が混ざりうるため）。比べるのは `observed.config` だけである。
- 迷う値は `volatile` に置き、記録には残す（入力を少なくする側に倒す）【提案】。ただし、2 章の「期待」で照らす設定の値は `config` に置く。`config` と `volatile` の分け方は、点検の道具の実装（W-C11）で、上の一覧に従って項目ごとに決める。

### 3.2 environment_id との結び付けと、改ざんが分かる設計（T18-F6 への対策）【提案】

T18-F6【確認済み：C02 `reports/T18.md` の T18-F6】の要点：

- R・B の `prepare_vm.sh` の確かめは、root、Ubuntu 24.04、承認の参照が空でないこと、PID 1 の systemd だけである。
- これは、オーナーの PC を含むどの Ubuntu 24.04 でも通る。
- 設定の `environment_id` と host を結び付けるもの（machine-id、仮想化の確認）が無い。

対策：

1. **host の識別の照合**：
   - 構築の時（W50 の E1-1／E2-1 と BC-1）に、運用者が VM の外から次を記録する：
     - E1：事業者のインスタンスの識別子。
     - E2：guest の定義の UUID。
     - 共通：VM の中の machine-id と product_uuid の SHA-256。
   - その記録を `expected_host` に入れ、`host` と照らす。
   - さらに `virtualization` が `none` でないことを要する。
   - 違えば、点検の全体を FAIL にする（項目より前に確かめる）。
2. **項目の連鎖**：各項目の `prev` に前の項目の `digest` を入れる。連鎖だけでは、全体を作り直せる者（guest の root）の書き換えは分からない。連鎖が効くのは、3 の台帳と組み合わせた時である（下の「効く範囲」）。
3. **VM の外への digest の保持**：
   - 点検が終わったら、運用者が `record_digest` と `config_digest` を、VM の外のオーナーの台帳へすぐに写す。書き出しの digest の保持と同じ考え方（W49 L6）。
   - 後で VM の中の出力が書き換えられても、台帳の digest と合わなくなる。
4. **鍵による認証（使える時）**：
   - W49 の起動器と収集の主体（W-C5）が用意できた後は、収集の主体が実行ごとの鍵で `mac` を付ける。T17-F3 の「最小の訂正」（信頼された収集の主体を通して事実を集める）に合わせる。
   - `mac` が防ぐのは、鍵を読めない非 root の UID（p1、p2、ds、harness など）による書き換えだけである。guest の root は鍵を読める（TCB。W50 BC-10）ので、`mac` を作り直せる。
   - それまでは `mac` を空にし、3 だけで改ざんの検出を担う。そのことを `summary` に書く。
**効く範囲**（W52 追記2。P109 の K-5。guest の root とカーネルは TCB：W49 4.2.2。オーナー承認済み（2026-12-06））【提案】：

| 誰の、いつの書き換え | 分かるか | 何で |
|---|---|---|
| digest を VM の外の台帳へ写した**後**の、誰か（guest の root を含む）による書き換え | 分かる | 3 の台帳との不一致（連鎖を作り直しても `record_digest` が合わない） |
| 非 root の UID（p1・p2・ds・harness など）による、写す前の書き換え | 分かる（`mac` がある時）。`mac` が無い時は、出力のファイルの所有者と mode（root の所有、他から書けない）に頼る | 4 の `mac`、ファイルの権限 |
| guest の root による、写す**前**の偽造（連鎖・digest・`mac` を全部作り直す） | **分からない** | TCB の前提の外にある。guest の root は信頼する（W49 1.3 の範囲の限定） |
| host の root・事業者による書き換え | 分からない | P8 の範囲の外（W49 1.3） |

- したがって、運用者は点検の終わりの直後に digest を写す（3）。写すまでの時間を短くし、写した時刻を記録する。

5. **判定器の側**：
   - `environment_id`・`expected_host`・`approvals` が承認の記録と一致することを確かめる。
   - `record_digest` を計算し直して台帳と照らす。
   - `config_digest` を 3.1.1 の定義で計算し直す。
   - これは W-C6 の範囲である。点検の出力は、そのための材料をすべて含む。

### 3.3 PF-10：中身で照合する欄（T17-F3 の点検の側の対策）【提案】

T17-F3【確認済み：C02 `reports/T17.md`】の要点：

- PF-10 の `export_manifest_sha256` と PF-11 の `cleanup_procedure_sha256` は、空でない文字列であれば通る（試験の fixture は `"0"*64`）。
- PF-12 は真偽値一つ。
- 事実は認証されず、出どころの確認は事実が自分で名乗るラベルの比較だけ。

**manifest は出力の外に置く**（W52 追記2。P109-12）：出力の中に、出力そのもののハッシュは入れられない（自己参照）。そこで、出力のファイルを閉じた後に、別のファイル（`<出力>.manifest.json`）を作り、出力と、項目 14 で残した点検用の DS の記録などの証拠を一覧にする。manifest のファイルの SHA-256 を、`record_digest` と一緒に VM の外の台帳へ写す。出力の中には、manifest の欄（下の `manifest`）を置かず、承認の参照だけを置く。

**manifest を作る時**（W54。P111 F10。P111 の案 1）：manifest は、出力を閉じた直後ではなく、W50 2.2.1 の NR-3 で点検用の DS の記録を証拠のディレクトリへ移した**後**に作る。manifest のパスは移した後のパスなので、W50 2.4 の D-1 で取り出す時のパスと一致する。`record_digest`・`config_digest` は点検の終わりの直後に台帳へ写し（3.2 の 3）、manifest のファイルの SHA-256 は NR-3 の後に作ってすぐ写す。

manifest のファイルの形：

```text
"PF-10": {
  "manifest": [{"path": "<出力のファイルなどの相対のパス>", "bytes": 0, "sha256": "..."}],
  "manifest_sha256": "<正準の manifest の SHA-256>",
  "storage_approval_ref": "<環境の文書の evidence.approval_ref>",
  "storage_approval_ref_source_sha256": "<環境の文書の SHA-256>"
}
```

- VM の外の運用者の記録（別のファイル）に、写した先で計算し直した manifest のファイルの SHA-256 と `manifest_sha256` を書く。
- 判定器は、二つが一致し、`storage_approval_ref` が承認の記録と一致する時だけ PASS にする。

### 3.4 PF-11・PF-12：中身で照合する欄【提案】

```text
"PF-11": {
  "approved_procedure_sha256": {"destruction": "...", "stop_test": "...", "vm_lifetime": "..."},
  "source": "<準備の文書の写しの SHA-256>"
}
```

- VM の外の運用者の記録に、承認した手順書の本文（W50 1.4 で取り出したもの）の SHA-256 を書く。
- 判定器は、本文の SHA-256 と `approved_procedure_sha256` が一致することを確かめる。点検の出力は自分で「一致した」とは言わない。
- **【決定（設計担当）。W55】** 判定器は `approved_procedure_sha256` を、承認した仕様の値と、VM の外の運用者の記録（`{"PF-11": {"procedure_sha256": {"destruction": ..., "stop_test": ..., "vm_lifetime": ...}}}`）の両方と照らす。どちらかと食い違えば FAIL、記録が無ければ UNCONFIRMED（項目 12）。
- **【決定（設計担当）。W56（W55 の判断 5）】** この記録は E-6 の独立の担当が VM の外で書き、点検の出力とは別の入力として判定器に渡す。VM の中で作られたものを、この記録として使わない。
- PF-12 の `mode` は 4 桁の 8 進数に限る。sticky は mode の bit から決め、`sticky` の欄は一致を確かめるためだけに使う（どちら向きの食い違いも FAIL。W55。P112 F1）。

```text
"PF-12": {
  "area": "<管理の場所のパス>",
  "euid": 1000,
  "ancestors": [{"path": "/", "is_dir": true, "uid": 0, "mode": "0755", "sticky": false}],
  "area_entry": {"path": "...", "is_dir": true, "uid": 1000, "mode": "0700", "dev": 0}
}
```

- この例は、非 VM の開発の環境の段の出力である（W54。2 章 項目 13）。`euid` は実行の利用者（非 root）の UID で、`1000` は例である（P111 I4）。area は private なので、`area_entry` の所有者も実行の利用者になる。

- 判定器は、`_safe_ancestor` と `_private_dir` の規則（A の `file_broker.py:208〜221`）を、この欄から計算し直す。
- 真偽値の `ancestors_safe` は使わない（残すなら、計算し直した結果と一致することだけを確かめる）。

---

## 4. 能力の検出の直しの設計（T18-F5）

### 4.1 問題の中身【確認済み：C02】

対象：B の `tests/support/e6_capabilities.py`（`cdbe3de` と `e97726b` で同じ）。

| 原因 | 場所 | C02 の観測 |
|---|---|---|
| `/etc/os-release` はリンク（`../usr/lib/os-release`）。`_open_beneath` はどの部品も `O_NOFOLLOW` で開くので、`ELOOP` で None になる | `e6_capabilities.py:57〜83`（`_open_beneath`）、`:116`（`os_release`） | 「/etc/os-release is a link: True -> ../usr/lib/os-release」「os_release(Path('/')) -> {}」「environment_facts … 'os_id': None, 'os_version': None」 |
| `/proc/self` はリンク。同じ理由で `mounts()` が空になり、PF-02 が None | `:125〜128`（`mounts`）、`:145〜154`（`pf02`） | 「/proc/self is a link: True」「mounts(Path('/')) -> 0 entries」「pf02(Path('/'), 'system.slice') -> None」「direct read of /proc/self/mountinfo -> 26 lines」 |
| `cgroup.kill` は書き込み専用（0200）。`_is_regular` は `O_RDONLY` で開くので、kernfs は root にも `EACCES` を返す見込み。`_open_beneath` は `EACCES` を None に変え、`cgroup_kill` は False になる | `:105〜112`（`_is_regular`）、`:154` | 静的な判断だけ（C02 の T18 の 7 章「No cgroup v2 was available here to verify it」）。【未確認】 |
| 試験の偽の木は、通常のファイルと通常の `proc/self` のディレクトリを使う | 試験の fixture | 「fake tree pf02 -> {'cgroup_fs': 'cgroup2', 'cgroup_kill': True, …}」「fake tree, proc/self -> 42 link: pf02 -> None」 |

C02 の確認の状態：T18-F5 は UNCONFIRMED（`FINDINGS_INDEX.md` 91 行）。重さは LOW（閉じた側に失敗し、適格の確認を止める）。

### 4.2 直しの方針【提案】

**全体の原則**：リンクを一律に辿らない規則（D67 の D66-09）は保つ。辿ってよいリンクを、名前と形で明示して限る。

1. **`/etc/os-release` のリンク**：
   - `etc` を記述子で開き、`os-release` を `fstatat(..., AT_SYMLINK_NOFOLLOW)` で調べる。
   - 通常のファイルなら、そのまま読む。
   - リンクなら、`readlinkat` で中身を読む。辿るのは次をすべて満たす時だけ：
     - 相対のパスである。
     - `etc` から字面で正規化した先が `root` の中にある。
     - 辿った先が `usr/lib/os-release` である。
     - 1 回だけ。
   - 先は今の `_open_beneath`（各部品を `O_NOFOLLOW`）で開く。
   - `etc/os-release` が無い時は、os-release(5) の決まりどおり `usr/lib/os-release` を読む【推測：os-release(5) の記述。対象の版の man page は未確認】。
   - 出力にはリンクの中身と、解決した先を残す（3.1 の `reads`）。
2. **`/proc/self` のリンク**：
   - `proc/self` を使わず、`proc/<pid>` を数字のディレクトリとして開く。pid は既定で `os.getpid()` にし、引数で与えられるようにする（偽の木の試験で使う）。
   - あわせて、`proc/<pid>/ns/mnt` と `proc/1/ns/mnt` のリンクの値を `readlinkat` で読んで比べる。同じでなければ UNCONFIRMED（点検が別の mount namespace にいる）。
   - `/proc/thread-self` もリンクなので使わない【確認済み：C02 の最小の訂正は `/proc/thread-self` か pid のパスを挙げている。この設計は pid のパスを選ぶ】。
3. **`cgroup.kill`**：
   - 開かない。親の記述子から `os.stat(name, dir_fd=fd, follow_symlinks=False)` で調べる。
   - 通常のファイルで、所有者に書き込みの権限があることを確かめる。
   - あわせて、委任の部分木の所有者を記録する（2 章 項目 3）。
   - `O_PATH` で開く方法も C02 は挙げている。`fstatat` は記述子を作らないので、こちらを選ぶ。
4. **読みの繰り返し**：`_read` を、EOF までの上限つきの繰り返しにする（1.2）。
5. **openat2 について**：
   - `RESOLVE_BENEATH` を使えば手作業の正規化は要らない。
   - しかし Python 3.12 の `os` に `openat2` は無い【推測：標準の `os` の関数の一覧。この session では確かめていない】。そのため手作業にした。

### 4.3 直しの試験の計画（W-C6 か、能力の検出の担当の作業で先に書く）【提案】

| # | 試験 | 期待 |
|---|---|---|
| T5-1 | 偽の木で `etc/os-release` → `../usr/lib/os-release` のリンク | ID・版が読める。解決した先が記録される |
| T5-2 | 偽の木で `etc/os-release` → `/usr/lib/os-release`（絶対）、`../../x`（外）、`usr/lib/other`（別の名前）、2 段のリンク | どれも None（UNCONFIRMED） |
| T5-3 | 偽の木で `etc` そのものが外へのリンク | None（今の D66-09 の性質を保つ） |
| T5-4 | 偽の木で `proc/self` をリンクにし、`proc/<pid>/mountinfo` を置く | mount の一覧が読める |
| T5-5 | 偽の木で `proc/<pid>/ns/mnt` と `proc/1/ns/mnt` が違う | UNCONFIRMED |
| T5-6 | `cgroup.kill` を mode 0200 の通常のファイルにし、開く関数を `EACCES` を返す差し替えにする | `cgroup_kill` が True（開かないので影響しない）。root は通常のファイルシステムで DAC を越えて開けるので、kernfs の `EACCES` は差し替えで再現する |
| T5-7 | `cgroup.kill` が FIFO・リンク・ディレクトリ | False |
| T5-8 | 1 回の `read` で一部しか返さない差し替え | 全部を読む。上限を超えたら None |
| T5-9 | C02 の `repro_capabilities_proc_self.py` を、直しの前（赤）と後で走らせる | 前：0 entries・None。後：mount が読め、ID・版が読める（実の Ubuntu 24.04 の container で。cgroup v2 が無い所では PF-02 の cgroup の部分は UNCONFIRMED のまま） |

---

## 5. 既存の PF-01〜15 との対応表

PF の定義：PF-01〜12 は D55 11 章（532〜543 行）、PF-13〜15 は D57 9 章（478〜480 行）。D57 11 章と 8.4 による上書きを含む。

| PF | 定義（要約） | この設計の項目 | 違いと理由 |
|---|---|---|---|
| PF-01 | OS・カーネルの版。tracepoint の有無と `format` | 1、8 | 一つの PF を二つの項目に分けた。OS とカーネルは root なしで読めるが、tracefs は root が要る【推測】。失敗の原因も違う。W49 5.4 と同じ分け方 |
| PF-02 | cgroup v2 だけ。委任の部分木、`cgroup.kill`、inode の安定 | 3 | inode の安定は、一度の点検では確かめられない。DS の再起動をまたぐ観測が要るので、区分 6 か E-6 の本番に回す。ここでは inode を記録だけする【提案】 |
| PF-03 | systemd の版と unit の有効な設定、`InvocationID` | 2 | W49 5.4 の項目 2 は init だけだった。PF-03 を覆うため unit の表示を加えた |
| PF-04 | AppArmor の enforcing と承認した profile | 4、14 | 実際の container の閉じ込め（`attr/current`）は container が要るので、項目 14 で兼ねる |
| PF-05 | Docker の固定の版と `daemon.json` の有効な値 | 5 | 判定器は版が空でないことしか見ない。この点検は承認した版と `daemon.json` の SHA-256 も出す（判定器の直しは W-C6）。AppArmor（`docker-default` の強制）と seccomp を必須にする（W55。設計担当の決定） |
| PF-06 | userns-remap と A1 の両立 | 14 | 読むだけではない（一時の container）。D55 は区分 5 としている。副作用があるので最後に置いた。W59：一時の container の image の ID（事実 `image_id`）を承認の値 `work_image_id` と照らし、違えば FAIL（W58 の判断 2）。W60：`image_id: null`（image が無い）は UNCONFIRMED、欄が無いか形が違えば FAIL（決定 2） |
| PF-07 | UID の分離と非 root、DS の capability なし、P1 から Docker の socket に届かない | 6 | 凍結の判定器は UID を 3 つと決めている。決まった配置（OD-87-2：案 A ＋ harness）は root を除いて 6 つ。判定器は W-C6 で合わせる（7 章 W51-D2。W54 で古い数を直した）。docker group と socket は承認した役（今は p2 だけ）だけが持ち、ds を含むほかの役は持たないことと、harness の読み（ACL を含む）も判定する（W55。W56 で役の逆転を訂正）。W57：Docker の socket の ACL、承認の値の `docker_socket_roles`（必須で `["p2"]` ちょうど）と権威の置き場・鍵のパス、`agentcore-ipc`・`agentcore-ds` の group の所属も判定する（P114 J1〜J3・PL4）。W58：harness の書きも FAIL（決定 1）、group の役は承認の値 `ipc_group_roles`・`ds_group_roles`（決定 2）、パスの食い違いは FAIL のまま（決定 3）。W59：置き場と鍵は BC-10 の配置そのもの（group・other の bit が 0、所有者の bit は鍵に r・置き場に rwx、鍵は置き場の直下）を判定し、承認の 5 つの値は判定器でも照らし直す（P116 K1・I2・K2・I1）。W60：setuid・setgid・sticky の bit（`0o7000`）も 0（決定 1） |
| PF-08 | ホストの側の外への通信の遮断。試験用の宛先だけ | 10 | packet を送るので、読むだけの項目の後に置いた |
| PF-09 | 資源の上限と時間の上限 | 11 | 記憶の見かけの差の許す幅を【オーナー記入】にした |
| PF-10 | 証拠の取り出しと、保管の場所の承認 | 12、3.3 | 点検の出力そのものを使って取り出しを示す。VM の外での計算し直しと照らす |
| PF-11 | 後始末の手順と、その確認 | 12、3.4 | 手順の本文の SHA-256 の照合は VM の外で行う。点検の出力は承認した digest を運ぶだけ。判定器は承認した仕様の値と VM の外の記録の両方と照らす（W55。設計担当の決定） |
| PF-12 | 非 VM の回帰の環境の適合（NV-1） | 13、3.4（VM の事前点検の外。非 VM の開発の環境の別の段。W54） | D57 8.4 の訂正（root か実行の利用者、group・other が書けない）に従う。確かめる場所は、OD-W49-20 の決定で非 VM の開発の環境（7 章 W51-D4） |
| PF-13 | 時間の適格の確認（Q・J・L・E） | 含めない | fork・負荷を伴う測定は区分 6（D57 9 章）。壊さない測定の部分も、事前に登録した測定の設計（OD-87-10）と一緒に別に書く |
| PF-14 | trace の時計と BOOTTIME の換算の誤差 | 含めない（項目 8 で `trace_clock` と `format` を記録） | 測定は trace を動かす（tracefs に書く）ので、読むだけにならない |
| PF-15 | 記録のディスクの fsync の遅れ | 含めない | ディスクに書く測定なので、壊さない読むだけの点検にならない |
| （なし） | — | 7（ptrace と dump） | OD-87-4 の前提を確かめるための追加（W49 5.4 と同じ） |
| （なし） | — | 9（memfd と SQLite） | OD-87-3・8 の前提を確かめるための追加（W49 5.4 と同じ） |
| （環境の要件） | `ENVIRONMENT_REQUIREMENTS.md` の 1・2 行（OS、PID 1）は PF ではなく環境の事実 | 1、2 | 判定器では `environment_facts`（B の `e6_capabilities.py:207`）にあたる |

---

## 6. W50 の手順書のどの段で走らせるか【提案】

| 時機 | W50 の段 | 走らせる項目 | 目的 |
|---|---|---|---|
| 構築の直後 | BC-12 の後。段階 3 の適格の承認の後 | 全部（1.4 の順） | 段階 3 の最初の事前点検（W50 2.2） |
| 停止の試験の前 | 2.3 の S-1 の前 | 上の結果が全体 PASS であることを確かめる | 停止の試験は、点検が PASS の VM でだけ行う |
| 停止の試験の後の起動 | 2.3 の S-8 の後 | 読むだけの項目（1〜9、11、12） | 停止と起動で設定が変わっていないことを、`config_digest`（3.1.1 の定義。再起動で変わる `boot_id`・`InvocationID` などは入力に無い）の比較で確かめる（W54。P111 F1） |
| 区分 6 の測定（PF-13〜15）の前 | — | 読むだけの項目（1〜9、11、12） | 同上 |
| 本番の DS の記録を作った後 | W50 2.2.1 の NR-6 | 読むだけの項目（1〜9、11、12） | 点検用の記録から本番の記録へ替えても、`config_digest`（3.1.1 の定義）が変わらないこと（W52 追記2。P109-08。W54。P111 F1） |
| 正式な実行（B9）の直前 | — | 読むだけの項目（1〜9、11、12） | 同上。違えば実行しない。項目 2 で、権威の unit の `RuntimeMaxSec` が B8 で固定した値と一致すること、`Restart=no`、W50 1.1 の関係（余裕を含む）も確かめる（K-6。W54。P111 F8・F9） |
| 破棄の前 | 2.4 の D-1／2.6 の R-1 の前 | 走らせない | 点検の出力は、D-1／R-1 で他の証拠と一緒に取り出す |
| VM の事前点検とは別（W50 の段の外） | 非 VM の開発の環境。W-C11 の前（W49 6.1） | 項目 13（PF-12）だけ | NV-1 の環境の適合（OD-W49-20 の決定。W54。P111 F3） |

E2 では、項目 10 の結果と、host の側の規則（W50 E2-2）の記録を、運用者が VM の外で照らす。E1 では、事業者の firewall の規則（W50 E1-2）と照らす。

**W50 で後で合わせる点**（W51 の時点では W50 を変えていない。**W52 で次の 4 つとも W50 に反映した**）【提案】：

- BC-1 に、machine-id と product_uuid の SHA-256 の記録を加える（3.2 の 1。`expected_host` の出どころ）。
- E1-1／E2-1 に、VM の外から見た識別子（インスタンスの識別子／guest の UUID）の記録を加える。
- BC-1 と 1.3 の 12 行の NV-1 の記述を、D57 8.4 に合わせる（7 章 W51-D4）。
- BC-2 に、項目 14 で使う最小の image の事前の取得と、その digest の記録を加える。（W57 で取得を BC-5 に移した。W58 の決定 6・7：項目 14 の image は E-6 の作業の image と同じ busybox を ID で固定し、取得は BC-5 のまま）

---

## 7. W49 や既存の PF の定義との食い違い

| ID | 食い違い | 根拠 | この設計での扱い |
|---|---|---|---|
| W51-D1 | W49 5.4 は「一つでも UNKNOWN か FAIL があれば止める」。この設計は、読むだけの項目は最後まで読み、副作用のある項目（10・14）の前で止める | W49 5.4 の共通の規則、この文書 1.4 | 理由は 1.4。全体を PASS にしない点は同じ |
| W51-D2 | 判定器の PF-07 は UID をちょうど 3 つと決めている。決まった配置（OD-87-2：案 A ＋ harness）は、管理の root を含めて 7 つ（root を除くと 6 つ）（W54 で古い数を直した。P111 F7） | A の `e6_evidence.py:936〜943`、W49 4.2.3、W50 1.1 | 点検は UID をすべて出す。判定器は W-C6 で、root を除く 6 つの配置に合わせる。P109 の D2-b（UID 5 つ）と D2-c（root を含む 6 つ）は決まった配置ではないので FAIL のまま（W49 6.1） |
| W51-D3 | 判定器の PF-01 が要る tracepoint は 4 つ（fork なし）。能力の検出は 5 つ（fork あり）。判定器はカーネルの版の形だけを見て、5.14 以上を比べない | A の `e6_evidence.py:849〜859`、B の `e6_capabilities.py:33〜39`、`SG1_AND_SR04_PLAN.md` 76 行 | 点検は 5 つと 5.14 以上を要求する。判定器の直しは W-C6 |
| W51-D4 | PF-12 は D57 8.4 で「非 VM の回帰の環境」の条件に訂正された（root か実行の利用者、group・other が書けない）。W49 5.4 の項目 13、W50 の BC-1・1.3 の 12 行は「E-6 の VM の中の、`/` と祖先の root の所有」として書いている | D55 466・503・543 行、D57 8.4・11 章、A の `file_broker.py:208〜221` | この設計は D57 8.4 に従う。NV-1 の環境は、設計担当の決定（OD-W49-20）で非 VM の開発の環境に決まった。項目 13 を VM の事前点検から外した（W54。P111 F3） |
| W51-D5 | W49 5.4 の項目 2 は init だけで、PF-03（unit の設定）が 14 項目のどこにも無かった | W49 5.4、D55 534 行 | 項目 2 に unit の表示を加えた |
| W51-D6 | PF-02 の「inode の安定」は、一度の点検では確かめられない | D55 533 行 | 記録だけにして、確かめは区分 6 か本番に回す |
| W51-D7 | 判定器の PF-05 は Docker の版が空でないことだけを見る。D55 の PF-05 は「固定の版」と `daemon.json` の有効な値（no-new-privileges、icc false、ログ）を求める | A の `e6_evidence.py:923〜929`、D55 536 行 | 点検は承認した版と `daemon.json` の中身を出す。判定器の直しは W-C6 |
| W51-D8 | W50 の構築の記録には、host の識別（machine-id・product_uuid・VM の外の識別子）が無い。T18-F6 の対策に要る | W50 2.1、C02 の T18-F6 | 6 章の「W50 で後で合わせる点」 |
| W51-D9 | 判定器の PF-07 は、同じ UID が二つの欄にあっても通る（集合で数える）（P109 の D2-d）。W52 追記2 で追加 | P109 3.2 の表 | 点検は欄ごとの UID を出し、重複を FAIL にする（項目 6）。判定器の直しは W-C6 |
| W51-D10 | 判定器の PF-07 は、p1 が Docker の socket に届くことを見ない（P109 の D2-f）。W52 追記2 で追加 | P109 3.2 の表 | 点検は socket の所有者と mode を出す。判定器の直しは W-C6 |
| W51-D11 | 判定器の PF-05 は、`security_options` が一つの文字列の時、部分の文字列の一致で通る（`"name=usernsXX"`）（P109 の D7-e）。W52 追記2 で追加 | P109 3.2 の表、A の `e6_evidence.py:923〜929` | 点検は項目ごとの列で出す。判定器の直しは W-C6（形を list に限り、項目ごとに完全な一致で比べる） |
| W51-D12 | 判定器の PF-06 は、親の cgroup の所有者が 1 以上であることだけを見て、DS の UID と比べない（P109 の X1）。W52 追記2 で追加 | P109 3.2 の表、A の `e6_evidence.py:930〜935` | 点検は DS の UID と比べる（項目 14）。判定器の直しは W-C6 |
| W51-D13 | 判定器の PF-03 は `NotifyAccess` を見ない。`NotifyAccess=all` でも通る（P109 の X2）。D55 の PF-03 は含む。W52 追記2 で追加 | P109 3.2 の表、A の unit の 41 行 | 点検は `main` を要する（項目 2）。判定器の直しは W-C6 |
| W51-D14 | W55 の PF-07 の決定は役が逆だった：p2 が `docker` group にいたら FAIL とし、ds を判定しなかった。正しい配置が FAIL になり、ds が `docker` group にいても PASS になる（開いた側の穴）。W56 で追加 | 設計担当の W55 の確認。A（`impl/phase-2-evaluation` の `d738f1b`）の `src/agent_core_broker/__main__.py:61`（`--docker-socket`）・`src/agent_core_broker/docker_api.py:30`（`DEFAULT_SOCKET`）、`docs/design/phase-2/E5_E6_EXECUTION_PLAN.md` 230 行（`agentcore-p2` だけ `docker` の群）・80 行（DS は docker の群になく、Docker のソケットに接続できない）、`docs/design/phase-2/DEADLINE_SUPERVISOR_DESIGN.md` 26 行（Docker API での停止は不採用。P2 だけが持つ）・172 行（DS は Docker API を持たない） | 項目 6 を「`docker` group は承認した役（今は p2 だけ）」に直した。判定器は W56 で直した（`dev/w-c6-judge`） |

| W51-D15 | P114：PF-07 が `agentcore-ipc`（p1・p2 だけ）と `agentcore-ds`（ds と p2）の group の所属を見ない（PL4）。Docker の socket に拡張の ACL があっても通る（J1）。承認の値 `docker_socket_roles` が無いか p1 を含んでも判定が進む（J2）。権威の置き場と鍵のパス・種類・所有者を承認の値と照らさない（J3）。W57 で追加 | agent-core-evidence `claude/p114-evidence` `ebd1644` の `reviews/p114/`、A `1924851` の `tests/support/os_layout.py` 22〜23・37 行、`tools/e5/setup_host.sh` 82〜86 行 | 項目 6 の読むもの・期待・止め方・事実の形を直した。判定器は W57 で直した（`dev/w-c6-judge`） |
| W51-D16 | W57 の判断を仰ぐ点：W50 BC-10 は harness から権威の置き場と鍵を「読めず、書けない」と書くが、判定器は読みだけを見ていた（W57 の変異 Y16 が生き残った）。`agentcore-ipc`・`agentcore-ds` の役は判定器の定数で、承認の値でなかった。W58 で追加 | W57 の報告の 6 章（agent-core-evidence `claude/w57-evidence`）、W50 BC-10 | 設計担当の決定 1・2・3（W58）：書けるだけでも FAIL、役は承認の値 `ipc_group_roles`・`ds_group_roles`（必須、ちょうど）、パスの食い違いは FAIL のまま。項目 6 を直した。判定器は W58 で直した（`dev/w-c6-judge`）。Y16 は試験で殺す |
| W51-D17 | P116：判定器は権威の置き場と鍵について harness しか見ず、p1・p2・ds・collector が読める・書ける配置も PASS にした（K1）。鍵が置き場の何段下でもよかった（K2）。`dataclasses.replace` で作り直した承認をそのまま使った（I1）。authority 自身が使えない mode（0000）も PASS にした（I2）。項目 14 の image の ID を判定していなかった（W58 の判断を仰ぐ点 2）。W59 で追加 | agent-core-evidence `claude/p116-evidence` `0edc10a` の `reviews/p116/REPORT.md`、W50 BC-10、W53 の文書の 15.7 | 設計担当の決定（W59）：BC-10 の配置そのもの（group・other の bit が 0、ACL の規則はそのまま）、所有者の bit は鍵に r・置き場に rwx、鍵は置き場の直下（承認を読む時と使う時）、承認の 5 つの値を判定器で照らし直す、image の ID は承認の値 `work_image_id` で違えば FAIL。項目 6・14 を直した。判定器は W59 で直した（`dev/w-c6-judge`） |
| W51-D18 | W59 の判断を仰ぐ点 1・2：判定器は置き場と鍵の setuid・setgid・sticky の bit を見ず（置き場 1700・2700 が PASS）、項目 14 で image が無いことを表す事実の形が決まっていなかった（`image_id` が無ければ FAIL）。W60 で追加 | W53 の文書の 16.8（W59 の判断を仰ぐ点）、W60 の指示 | 設計担当の決定（W60）：0o7000 もすべて 0、付いていれば FAIL（決定 1）。`image_id: null` は UNCONFIRMED、欄が無いか形が違えば FAIL（決定 2）。項目 6・14 を直した。判定器は W60 で直した（`dev/w-c6-judge`） |
---

### 7.1 W52 での扱い

| ID | W52 での扱い |
|---|---|
| W51-D1 | W49 5.4 の共通の規則を、この設計（読むだけの項目は最後まで読み、10・14 の前で止める）に直した |
| W51-D2 | W49 6.1 の W-C6 の対象に加えた。OD-87-2 は「案 A ＋ harness」に決まったので、判定器は 7 つ（root を除くと 6 つ）の配置に合わせる。W54：D2-b・D2-c は FAIL のまま残し、決まった配置を PASS にする陽性のケースを W-C6 に加えた（P111 F6） |
| W51-D3 | W49 6.1 の W-C6 の対象に加えた（カーネルの版の 5.14 以上の比較、`sched:sched_process_fork`） |
| W51-D4 | W49 の 1.3・5.2 の 12 行・5.4 の項目 13 と、W50 の 1.3 の 12 行・BC-1 を、D57 8.4 の規則に直した。NV-1 の環境の選択は W49 7.4 の OD-W49-20。W54：OD-W49-20 が非 VM の開発の環境に決まったので、項目 13 を VM の事前点検から外し、W49 の 5.2・5.4・W-C11 と W50 の 1.3・4 章・BC-1 を合わせた（P111 F3） |
| W51-D5 | W49 5.4 の項目 2 に PF-03 を加えた |
| W51-D6 | 変えていない（記録だけにして、確かめは区分 6 か本番） |
| W51-D7 | W49 6.1 の W-C6 の対象に加えた（承認した固定の版、no-new-privileges、icc、`daemon.json`） |
| W51-D8 | W50 の BC-1（machine-id・product_uuid の SHA-256）、E1-1（インスタンスの識別子）、E2-1（guest の UUID）に加えた |
| W51-D9〜D13 | W52 追記2 で、W49 6.1 の W-C6 の対象に加えた。W-C6 の受入の基準：P109 3.2 の表の全ケース（D2-a〜f、D3-a〜f、D7-a〜f、X1、X2）を、先に失敗で再現し、直した後に閉じた側になる。直した後も PASS のままの対照は D3-a だけ（D2-a・D7-a は FAIL か UNCONFIRMED が正しい。W55） |
| W51-D14 | W56：W49 6.1 の W-C6 の受入の基準と中身、W50 の 1.1・BC-3・BC-5、この文書の項目 6 と 5 章を直した |
| W51-D15 | W57：この文書の項目 6・5 章、W50 の 1.1・BC-3・BC-3a（P114 PL1）、W49 6.1 の W-C6 の中身を直した |
| W51-D16 | W58：この文書の項目 6・14・5 章、W50 の 0.3・1.1・BC-10・9.3、W49 6.1 の W-C6 の中身を直した |
| W51-D17 | W59：この文書の項目 6・14・5 章、W50 の 0.3・1.1・BC-5・BC-10・9.3、W49 6.1 の W-C6 の中身を直した |
| W51-D18 | W60：この文書の項目 6・14・5 章・8 章、W50 の 0.3・BC-10・9.3、W49 6.1 の W-C6 の中身を直した |

## 8. 確かめていないこと（推測しない）

- 各ファイルの読みの権限（root が要るか）。2 章で【推測】とした所。
- `docker info` の `SecurityOptions` の正確な文字列（段階 3 の最初の事前点検で確かめる。W55 の判断 4。W56）。
- `getfacl` の本物の出力の形（注記の行、項目の書き方、`default:` の出方）と、Docker の socket に ACL が付くか（段階 3 の最初の事前点検で確かめる。W56 の判断 3。W57）。
- 項目 14 の busybox の image の ID の値（段階 2 で決める。W58 の決定 6）と、userns-remap を有効にした後に取得した image が項目 14 の一時の container で使えるか（段階 2 で確かめる。W58 の決定 7）。
- （W60 で決まった）項目 14 で image が無い時は、事実 `image_id: null`（UNCONFIRMED）で表す。`image_id` の欄が無いか形が違えば FAIL（設計担当の決定 2）。点検の側が image の無いことをどう確かめるか（`docker image inspect` が見つけない時の出力の形）は、段階 3 の最初の事前点検で確かめる。
- kernfs の `cgroup.kill` の `EACCES`（C02 も静的な判断だけ）。
- 委任の部分木の所有者が、E-6 の VM の `Delegate=yes` で DS になるか。
- tracepoint の欄の名前と順。`format` の中身。
- Python 3.12 の `os` に `openat2` が無いこと。
- 事業者の VM で product_uuid と machine-id が、VM の外の識別子とどう対応するか。
- この文書の命令とパスの例は、どれも実の VM で確かめていない。
