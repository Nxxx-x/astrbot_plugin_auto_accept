# astrbot_plugin_auto_accept

AstrBot 插件：**载入即生效**，自动同意别人加机器人好友、以及别人把机器人拉进群的邀请。无需任何配置项。

## 功能

| 场景 | OneBot 事件 | 行为 |
| --- | --- | --- |
| 别人加机器人为好友 | `request.friend` | 调用 `set_friend_add_request` 同意 |
| 别人邀请机器人进群 | `request.group.invite` | 调用 `set_group_add_request`（`sub_type=invite`）同意 |

群成员的入群申请（`request.group.add`）**不会**被自动同意，避免机器人在自己管理的群里放机器人/小号进来。如有需要，见下方“扩展”。

## 安装

1. 将整个 `astrbot_plugin_auto_accept` 目录放到 AstrBot 的 `data/plugins/` 下。
2. 在 WebUI「插件管理」里刷新并启用插件（或重启 AstrBot）。

目录结构：

```text
data/plugins/astrbot_plugin_auto_accept/
├── main.py
├── metadata.yaml
└── README.md
```

## 实现说明

- 只支持 **aiocqhttp（OneBot v11）** 适配器。插件直接向适配器内部的 `CQHttp` 实例订阅 `request` 事件，因此不受消息流水线、会话锁影响，请求一到就处理。
- 插件在 `__init__` 中挂载监听，并通过 `on_astrbot_loaded` 钩子补挂一次；另有每 5 秒一次的轻量巡检，用于在 WebUI 热重载平台适配器后自动重新挂载。
- 调用 OneBot API 失败会重试一次；卸载插件时自动移除监听、停止巡检。
- 全程无第三方依赖。

## 前置条件

你的 OneBot 实现需要支持 `set_friend_add_request` 与 `set_group_add_request` 这两个 API（NapCat、Lagrange、go-cqhttp 等均支持）。若机器人所在账号开启了“加好友需要验证”，本插件会自动通过验证。

## 扩展：同时同意群邀请与入群申请

把 `main.py` 中 `_dispatch` 的这行：

```python
elif request_type == "group" and event.get("sub_type") == "invite":
```

改为：

```python
elif request_type == "group" and event.get("sub_type") in ("invite", "add"):
```

即可同时自动同意他人加入机器人所在群的申请。注意此时 `set_group_add_request` 的 `sub_type` 需要跟随事件类型传入（`invite` / `add`）。
