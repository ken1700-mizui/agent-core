# D41：D39-R02 の残る安全の条件の確認

> 文書の状態：**DRAFT**（審査待ち）　作成：2026-11-29　承認：D41
>
> - GitHub Actions は実行していません。E-5 の 41 件も実行していません。
> - 変えていないもの：workflow、停止の設定（`deploy/`）、`uv.lock`、固定の 41 件の一覧、必須の証拠 19 項目、過去の E-5 の報告。
> - D39-R01・R03（D40）の修正は、そのまま維持しています。
> - 設計の正本：`docs/design/phase-2/DEADLINE_SUPERVISOR_DESIGN.md` の 18 章。

## 1. 開始の状態

| 項目 | 値 | 確認 |
|---|---|---|
| 開始の HEAD | `d8413d0` | リモートの `impl/phase-2-evaluation` と一致。作業ツリーに変更なし |
| `main` | `d0b8635` | 一致 |
| Phase 1 | `cfb31bf` | 一致 |
| 既存の試験 | 3 389 件 | — |

## 2. 3 つの残る安全の条件の確認の結果

### 2.1 確認した対象と操作する対象の結び付け

**D40 での問題：** `kill()` と `remove()` は、`observe()` の後にパスを開き直していました。そのため、確認と操作の間に同じ名前の別の cgroup が作られると、別の cgroup を停止・削除し得ました。メンバーの一覧（`os.walk`）も、名前で読んでいました。

**修正（`cgroups.py`）：**
- `kill_checked(target, ino)`・`remove_checked(target, ino)`・`members(target, ino)` は、対象のディレクトリを 1 回開き（`O_DIRECTORY|O_NOFOLLOW`）、`fstat` で inode（A1 では所有者も）を確かめ、その記述子を通して操作します（`cgroup.kill` への書き込み、子の rmdir、`os.fwalk` による `cgroup.procs` の読み取り）。
- `observe()` は、`cgroup.events` だけが読めない場合でも識別（inode・所有者）を返します。

**修正（`supervisor.py`）：**
- 名前だけで停止・削除・一覧の読み取りをしません。
  - 識別には、記録した inode を使います。古い記録には inode がないので、その場合は同じ周期で観測した inode を使います（A1 は所有者が自分の場合だけ）。
  - どちらもなければ、何もしません。
- 読取り不能の対象を停止する時も、識別を確かめたディレクトリを通してだけ行います。

**各段階の同一性：**

| 段階 | 確かめること |
|---|---|
| 予約 | 作った直後の inode を記録 |
| 登録 | 予約の inode と一致すること |
| 開始の確認 | 同じ識別で空であること |
| 開始の報告 | init の pid と開始の時刻を記録 |
| 停止・停止の確認・削除 | 記録した inode を通して行う |

PID の再利用は、開始の時刻で見分けます。cgroup の作り直しは、inode で見分けます。

**残る競合：** 親自体の rmdir は名前で行います（カーネルに「記述子による rmdir」はありません）。ただし、識別を再び確かめた直後に行います。カーネルは空の cgroup しか削除せず、cgroup v2 は rename を許さないので、残る競合で消えうるのは、その間に root かこの利用者が作った**空の** cgroup だけです。

**FAIL_SAFE との違い：** 記録を信頼できない時（FAIL_SAFE）は、委任の root 直下の sandbox の名前の cgroup をすべて、名前で停止します。これは承認済みの範囲で、変えていません。信頼できる識別がないための、唯一の例外です。通常の強制では、名前だけの操作はしません。

### 2.2 開始が報告されていない CONFIRMED

**D40 での問題：** CONFIRMED のまま親が消えた場合、従来の規則（期限で EXPIRED_UNSEEN）を維持していました。

**修正：** A1 では、CONFIRMED を「動いた可能性がある状態」に含めます。状況を次のように区別します。

| 状況 | 判定 |
|---|---|
| 親（同じ識別）があり、空である | 今は何も動いていません。見張りを続け、期限で EXPIRED_UNSEEN とします（「動いていない」の証明ではない） |
| 動いたが開始の報告がない（populated） | 期限までは許し、その時のプロセスを記録します（名前空間の init を含む） |
| 動いたか分からない：同じ invocation の間に親が消えた、作り直された、所有者が違う | KILL_UNCONFIRMED（`start-unknown`）。受付を拒否し、再起動の後も維持します |
| 開始の報告の前に Supervisor が異常終了した | systemd の unit の停止の証拠（2.3 の 4）で終了とします |
| 元の cgroup が消失・作り直し | 上の分け方のとおり。作り直された cgroup は元の cgroup とみなしません |

- 開始の報告がないことだけでは、「動いていない」とも「停止した」ともしません。
- systemd の方式の配置（製品ではない）は、scope が開始の後にしか存在しないので、従来の規則のままです。
- 費用の保留、OUTCOME_UNKNOWN、無断の再実行の禁止は変えていません。DS は保留を解除せず、「停止は確認されていない」を返すだけです。

### 2.3 記録していないプロセス

**D40 での問題：** 「記録したプロセスがすべて終わった」ことを、そのまま「すべてが終わった」としていました。

**修正：** 停止を確認とする条件を、次の 5 つに限ります。

1. 同じ識別の cgroup の空の読み取り。
2. 記録したプロセスがすべて終わり、**その中に PID の名前空間の init がある**こと。
   - init は、開始の報告か、`/proc/<pid>/status` の `NSpid` の最後が 1 であることで分かります。
   - カーネルは init の終了とともに、その名前空間のプロセスをすべて終わらせます（`zap_pid_ns_processes`。mainline の `kernel/pid_namespace.c` で確認）。記録していない子も含みます。
   - init のない一覧は、その一覧のプロセスの終了しか示しません。
3. 新しい boot。
4. systemd の unit の停止。条件は次の 3 つです。
   - 対象を記録したのが前の invocation である（`INVOCATION_ID`）。
   - この invocation が一度も見ていない。
   - それより前に消失を記録していない。

   新しい invocation は unit の停止の後にしか始まらず、`KillMode=control-group` の停止は、委任の木を含む cgroup を全部止めてから削除します（D34。D38 で、送り手は systemd と実環境で証明）。
5. 記録したプロセスが 1 つでも生きていれば（同じ pid で同じ開始の時刻）、上のどれがあっても終了としません。

**個別の場合の扱い：**

| 場合 | 扱い |
|---|---|
| init の終了の後に子が残る | cgroup があれば populated で、確認になりません。子が外へ移されて生きていれば、終了としません |
| 周期の間に生まれたプロセス | 同じ名前空間なら init とともに終わります。cgroup があれば populated で見えます |
| 別の cgroup への移動 | 2.4 のとおり |
| メンバーの一覧の部分的な失敗 | 記録しません |
| 一度見たプロセスが後で見つからない | 開始の時刻で見分けます |

### 2.4 脅威のモデルとの整合性（変えていない）

| 前提 | 内容 | 種類 |
|---|---|---|
| A1・P2 の検査 | コンテナは非特権、全 capability の削除、`CgroupnsMode` private、`PidMode` なし（開始の前に P2 が検査）。そのため委任の木の `cgroup.procs` に書けず、プロセスを移せません | **強制** |
| root とこの利用者 | systemd・Docker・この利用者は、sandbox のプロセスを外へ移しません。DS が `cgroup.procs` に書くのは、自分を leaf に移す時だけです | **信頼**（強制されていない） |
| カーネル | 空でない cgroup は削除できず、rename もできません | — |

- この前提は、D20 以来の「空の読み取りを確認とする」規則と同じです。脅威のモデルは広げていません。
- 信頼された主体が上の前提を破った場合は、記録したプロセスが生きていることで検出できる範囲に限られます。それ以外は検出できません（既存の前提の限界）。

## 3. 修正の内容と対象のファイル

| ファイル | 内容 |
|---|---|
| `src/agent_core_supervisor/cgroups.py` | 次の機能を追加・変更：<br>- `kill_checked`、`remove_checked`<br>- `members(target, ino)`（`os.fwalk`）<br>- `pid_ns_init`、`process_is_ns_init`<br>- `observe` が識別を返す範囲<br>- 所有者の検査の有無（A1 だけ） |
| `src/agent_core_supervisor/supervisor.py` | 次の変更：<br>- 識別に結び付けた停止・削除・一覧（`_kill`、`_note_members`、`_remove_parent`）<br>- A1 の CONFIRMED の扱い<br>- `_ended` の 5 つの条件<br>- `invocation` の記録と、`_seen_here`（この invocation が見た印。記録に書かない） |
| `src/agent_core_supervisor/__main__.py` | `INVOCATION_ID` を渡す。所有者の検査は A1 の配置だけ |
| `tests/support/supervisor_world.py` | 偽の cgroup に、識別に結び付けた操作、`swap`（確認と操作の間の入れ替え）、名前空間の init、他のプロセスを加えた。インスタンスごとに新しい invocation |
| `tests/unit/test_d41_identity_and_unknown_start.py` | 新しい回帰の試験（24 件） |
| `tests/unit/test_d39_r02_lost_target.py` | **既存の試験 1 件の期待を、D41 の 3 章に合わせて変更**（4 章） |

## 4. 回帰の試験と結果

`test_d41_identity_and_unknown_start.py` に 24 件を加え、すべて成功しました。

| # | 求められた項目 | 試験 |
|---|---|---|
| 1 | 同一性の確認の後に別の cgroup が作られる | 確認と停止の間の入れ替え（`swap`） |
| 2 | 別の cgroup を誤って停止しない | 同上で、新しい cgroup には書き込まない。その後 `replaced` で KILL_UNCONFIRMED。実の port で、別の inode・リンクには書かない |
| 3 | 別の cgroup を誤って削除しない | 削除の直前の入れ替え。実の port で、作り直した同じ名前の cgroup を削除しない |
| 4 | 所有者が不明 | 読取り不能でも、識別を確かめたディレクトリだけを停止。識別がなければ停止しない。所有者が違えば停止しない。実の port で、所有者が違えば書かない |
| 5 | CONFIRMED の後、開始の報告の前に対象が消える | `start-unknown`。開始の報告なしで動いた場合はプロセスを記録 |
| 6 | 実行の状態が不明なら受付を拒否 | reserve・register・confirm_start・release の拒否 |
| 7 | init の終了の後も既知の子が残る | populated の間も、外へ移された後も、終了としない |
| 8 | メンバーの記録が不完全 | init のない一覧は証拠にならない。一覧の失敗は記録しない |
| 9 | 再起動の後も不明な状態を維持 | 新しい invocation でも、先に記録した消失は残る |
| 10 | 正当な停止では安全に復旧 | systemd の unit の停止（CONFIRMED と停止中の対象）、init を含む記録、新しい boot。`INVOCATION_ID` がなければ証拠にならない。この invocation が見た後の消失は unit の停止ではない |
| 11 | 費用の保留を誤って解除しない | `stop_confirmed` は偽、unconfirmed の数 |
| — | FAIL_SAFE の範囲 | 承認済みの名前による停止だけ（識別による停止は使わない） |
| — | `NSpid` の読み方 | 1 で終わる・終わらない・行がない・プロセスがない |

**既存の試験の変更（1 件、D41 の 3 章による）：**
- `test_d39_r02_lost_target.py::test_7_a_start_not_reported_keeps_the_earlier_rule`（D40 で私が加えたもの）は、「同じ invocation の間に CONFIRMED の親が消えても OK」を確かめていました。D41 の 3 章はこれを禁じています。
- 期待を「KILL_UNCONFIRMED、受付の拒否」に変えました。名前は残し、docstring に理由を書きました。
- 試験の削除・無効化はしていません。

**正当な停止の扱い：** 既存の `test_e5_r03_a1_parent.py`（systemd の停止の後の再起動で OK）は、invocation の証拠で、変更なしで成功しています。

**合成の試験と実環境の試験の区別：** 全部が合成です（偽の cgroup と、一時のディレクトリ上の実の `CgroupV2`）。実の kernfs、実の systemd の停止、実の `INVOCATION_ID`、`NSpid` は、E-5 で確かめます（8 章）。

## 5. 永続の記録の互換性

- **新しい項目（予約・登録の事象）：** `invocation`。
- **新しい項目（`members` の事象）：** `inits`（名前空間の init の pid と開始の時刻）。
- **既存の記録：** そのまま再生できます。ただし、`invocation` がない記録では systemd の停止の証拠は使えず、安全側になります。`inits` がない古い `members` は、init の証拠になりません。
- **ATTACHED の init（D40 の `init`）：** 引き続き init の証拠です。
- **記録の形式の検査、HMAC の連鎖、Journal v3・v4、台帳：** 変えていません。

## 6. 品質の検査（commit `c968fc7` の内容。その後の commit は文書だけ）

| 検査 | 結果 |
|---|---|
| 8 種類の検査 | **すべて成功**。秘密情報、`uv lock`、`uv sync`、ruff check、ruff format（304 ファイル）、mypy（304 ファイル）、import-linter（10）、pytest |
| A：一般の利用者（nobody） | 3 275 件成功（対象外 138） |
| B：特権 | 7 件成功 |
| C：sandbox の開発用の試験 | 56 件成功 |
| D：simulation | 34 件成功 |
| E：ネットワークの遮断（既定） | 3 282 件成功 |
| F：ネットワークの遮断（sandbox） | 56 件成功 |
| G：実行できる全試験の 1 回目 | **3 372 件成功**（e5 の 41 件は適合しない環境のため対象外） |
| H：実行できる全試験の 2 回目 | **3 372 件成功** |
| I：Journal v3・v4 の互換性 | 103 件成功 |
| J：予算と Recovery | 115 件成功 |
| D41 の回帰の試験 | 24 件成功 |
| D39・D40 の回帰の試験 | 70 件成功（期待を変えた 1 件を含む） |
| 実環境の E-5 の 41 件 | **未実行** |

## 7. 試験の総数

3 389 件から **3 413 件**になりました（+24）。削除・無効化は 0 件です（期待を変えた試験が 1 件。4 章）。

## 8. 実環境での未確認の事項

1. DS の利用者（uid 995）が、次の 3 つを読めること。
   - コンテナのプロセスの `/proc/<pid>/stat` と `/proc/<pid>/status`（`NSpid`）
   - root の所有の Docker の子の cgroup の `cgroup.procs`（記述子を通して）
2. 実の kernfs で、記述子を通した `cgroup.kill` の書き込み・`os.fwalk`・子の rmdir が動くこと。消えた cgroup の記述子での読み取りが失敗すること。
3. systemd の service に `INVOCATION_ID` が渡され、unit の停止（異常終了の 2 試験と `ds_restart`）で CONFIRMED の対象（`ds-register-unseen`）が終了として扱われること。
4. 実の cgroup の inode が、予約から削除まで同じであること。
5. D39-R01 の CPU の集合の読み取り（D40 から引き続き）。

## 9. E-5 の 6 回目の実行の承認の案

- **workflow の SHA と試験の対象の SHA：** どちらも、最終の報告に記す最終の HEAD にします（この報告を含む commit）。
- **試験と判定：**
  - 固定の 41 件。すべて成功で合格です（失敗、skip、未実行は全体の失敗）。
  - 必須の証拠 19 項目。
  - D33・D36・D37 の判定、D39-R01 の完全性、D39-R02・D41 の停止の確認の規則。
- **runner と費用：** 標準の `ubuntu-24.04`、公開のリポジトリ。追加の課金は 0 ドル。費用の条件を確かめられなければ実行しません。
- **実行：** 手動で 1 回。無断の再実行はしません。
- **重点の確認：** 8 章。
- **D38 の合格の扱い：** 旧 SHA の結果です。今回の証拠にはなりません。

## 10. D38 の成果物と D39 の資料

- **成果物 ZIP の添付：**
  - D40 の作業の中で、ファイルの送信の機能（`SendUserFile`）で ZIP と `SHA256SUMS` を送りました。機能の結果は「2 files delivered」（`file_uuid` は `d79d546a-…` と `6b8071d8-…`）です。
  - オーナーの画面に表示されたかは、こちらからは確かめられません。
  - 手元の複写は無変更です（SHA-256 `699d9a53…c75a4`、27 131 バイト。`sha256sum -c` が OK）。
- **届いていない場合の取得の方法：**
  1. GitHub の run の画面（https://github.com/ken1700-mizui/agent-core/actions/runs/46278579653）の Artifacts から `e5-results` をダウンロードする（2026-12-13 まで）。
  2. オーナーの端末で `gh run download 46278579653 -n e5-results -R ken1700-mizui/agent-core` を実行する（展開されるので、元の ZIP が要る場合は 1 の方法）。
  3. この session に再送を依頼する。
- **D39 の資料 5 件：** 未受領のため、未照合のままです。

## 11. Codex の再審査への引き継ぎ

1. 2.1 の結び付けと、親の rmdir の残る競合の評価。
2. 2.2 の CONFIRMED の区別と、systemd の unit の停止の証拠（invocation、`_seen_here`、先の消失の記録）の十分さ。
3. 2.3 の名前空間の init による「すべての終了」の論拠と、2.4 の信頼された前提。
4. 既存の試験 1 件の期待の変更（4 章）。
5. D40 の D39-R01・R03 の修正の解消の確認（未了）。
6. D38 の成果物の独立の検証（10 章）。

## 12. E-6 への残る条件

D40 の 11 章に、次を加えます。合格の基準と費用は確定しません。E-6 の実行は承認されていません。

- 実環境で、確認と操作の間の入れ替えや親の消失を作る試験（root の操作が要るので、独立の VM で）。
- systemd の stop・restart の各種（`systemctl restart`、`kill`、watchdog）での、invocation の証拠の確認。
- 既存の残り：
  - 別の UID の inbox の受け渡し
  - 予約の段階の実環境の停止
  - 隔離の境界
  - P-5 の 18 項目の実の組み合わせ
  - fork を繰り返すプログラムの停止
- 未受領の資料との照合：D39 の E-6 の案、D30 の資料、388 件の一覧。
