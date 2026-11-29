# Deadline Supervisor の設定のテンプレート（A1。この環境では適用していない）

> 状態：**テンプレート**（D20、D24 で A1 の正式な配置に更新）。この開発の環境では適用していない（OS の利用者、systemd、cgroup、Docker の設定は変えない）。適合する環境（E-5 の runner、E-6）でだけ使う。
> A2（root の方式）は承認されていないので、テンプレートもない。

| ファイル | 内容 |
|---|---|
| `agentcore-deadline-supervisor.service` | DS の service。利用者は `agentcore-ds`（root でない）。能力なし、`NoNewPrivileges`、`Delegate=yes`、`KillMode=control-group`、`KillSignal=SIGKILL`・`TimeoutStopSec=2s`（D34：異常終了と停止の時、残るプロセスを直ちに止める。2 秒は DS の停止の確認の時間 `confirm_ms`）、`Restart=always`、`WatchdogSec=`。`--cgroup-root` は**この unit 自身の cgroup**、`--cgroup-layout a1-parent` |
| `daemon.json.example` | dockerd の例。**cgroupfs の driver**（systemd の driver では `CgroupParent` は slice でなければならず、service の委任の部分木に置けない）。userns-remap、no-new-privileges、ログの上限。`cgroup-parent` の既定は使わない（コンテナごとに `HostConfig.CgroupParent`） |

**A1 の配置（E5-R03、D24。E-5 の run 46166454491 で実現の可否を確かめた方式）：**

```
/sys/fs/cgroup/system.slice/agentcore-deadline-supervisor.service   (agentcore-ds が所有。systemd が委任)
├── supervisor/            DS 自身（起動の時に移る。cgroup v2 の「中のプロセスと制御器は同居しない」の決まり）
└── sandboxes/             DS の根（CgroupV2 の root）
    └── r-<32桁>/          登録ごとの親（reserve で DS が作る。DS が所有）
        └── <container id>/   Docker が作るコンテナの cgroup（root が所有）
```

- 期限：DS は親の `cgroup.kill` を書く（子も止まる）。親の `cgroup.events` の `populated 0` で停止を確かめる。
- 親が DS のものでない（例：再起動の後に root が作り直した）なら、強制できないので KILL_UNCONFIRMED とし、新しい作業を拒否する。
- 以前のテンプレートの `agentcore-sandbox.slice` は廃止した（D21 の DS-05 で、別の slice は委任されないことを確かめた）。

## 確かめていないこと（E-5 で確かめる）

1. DS の SIGKILL と再起動の時の systemd の扱い：`KillMode=control-group` で、委任の親の下のコンテナも止められるか。委任の部分木（`sandboxes/`、`r-*`）が消されるか残るか。
2. 再起動の後に、遅れて完了した Docker の開始が、root の所有の親を作り直した場合に、DS が KILL_UNCONFIRMED にすること（契約の試験は Fake で確かめた）。
3. `ProtectSystem=strict` の下で、`/sys/fs/cgroup` の委任の部分木に書けること（`ReadWritePaths=` を使わない）。
