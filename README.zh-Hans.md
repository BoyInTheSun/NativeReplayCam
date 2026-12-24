# NativeReplayCam

[English](README.md) | 简体中文

NativeReplayCam 是一个 Home Assistant 自定义集成（兼容 HACS），用于接入
**多品牌摄像机与门铃**，提供：

- **直播观看** — 通过 Home Assistant 的 RTSP/HLS，以及低延迟 WebRTC
  （基于 [go2rtc](https://github.com/AlexxIT/go2rtc)）
- **双向音频** — 对摄像机/门铃的扬声器进行对讲
- **录像回放** — 回放设备自身存储中的录像（ONVIF Replay / 品牌私有接口），
  或回放本地文件 / NVR 导出目录中的录像

> ⚠️ **警告**：此项目代码大部分由 AI 生成，未作充分测试，不保证可用性，请谨慎使用。

## 支持的设备

| 品牌 | 识别方式 | 直播 | 双向音频 | 回放 |
|------|----------|------|----------|------|
| 通用 ONVIF（多品牌） | 自动 | RTSP | — | ONVIF Replay |
| 海康威视 / 萤石（含 NVR） | 自动 | ISAPI RTSP | ISAPI TwoWayAudio | ISAPI ContentMgmt |
| 大华 / Amcrest / 乐橙（含 NVR） | 自动 | HTTP CGI RTSP | WebRTC 回传通道 | recordFinder CGI |
| TP-Link Tapo / Kasa / TL-IPC | 自动 | RTSP | MULTITRANS / streamd | ONVIF Replay |

品牌适配器采用插件式设计：参见 `custom_components/nativereplaycam/sdk/`。

### 已测试设备

以下设备经实际测试确认可用；空白表示尚未进行真机测试。

| 品牌 | 型号 | 功能 |
|------|------|------|


### 录像机与多通道设备

支持海康威视与大华的**网络录像机（NVR/DVR）**。集成检测到多个通道时，会
询问需要接入哪些通道，并为每个通道创建一个 `camera` 实体（例如
`camera.channel_3`）。按通道的服务（`snapshot`、`ptz`、`start_talk`、
`stop_talk`）支持可选的 `channel` 字段；未指定时，默认作用于所选摄像机实体
对应的通道。

> TP-Link Tapo / TL-IPC 摄像机需先在 Tapo App 中创建**摄像机账号**（Tapo App →
> 摄像机设置 → 高级设置 → 摄像机账号）后才能使用 RTSP。快照回退到 ONVIF。双向
> 对讲使用厂商私有协议：`MULTITRANS`（554 端口，较新固件）与 `streamd`
> （8800 端口，较老固件，如 TL-IPC43AN）。

## 架构

```
custom_components/nativereplaycam/
├── __init__.py        入口与生命周期
├── api.py             供自定义卡片调用的 WebSocket API
├── frontend.py        托管自定义卡片 JS
├── frontend/          nativereplaycam-card.js（Lovelace 卡片）
├── config_flow.py     UI 配置流程 + 选项流程
├── coordinator.py     运行时中枢（ONVIF + 品牌 SDK + go2rtc + 回放）
├── camera.py          摄像机实体（RTSP/HLS + WebRTC offer/answer）
├── select.py          回放来源选择实体
├── services.py        services.yaml 服务处理
├── diagnostics.py     脱敏诊断信息
├── onvif/             异步 ONVIF 客户端、回放、发现
├── sdk/               品牌适配器（base、registry、hikvision、dahua、tplink）
├── webrtc/            go2rtc REST 客户端
├── replay/            回放来源（onvif、local）
└── translations/      英文 + 简体中文
```

## 安装

### HACS（推荐）

1. 确保已安装 [HACS](https://hacs.xyz)。
2. 将本仓库添加为自定义仓库（类别：*Integration*）。
3. 安装 **NativeReplayCam** 并重启 Home Assistant。

### 手动安装

将 `custom_components/nativereplaycam` 复制到 `<config>/custom_components/`
目录下，然后重启 Home Assistant。

## 配置

1. 进入 **设置 → 设备与服务 → 添加集成 → NativeReplayCam**。
2. 输入设备的**主机/端口**以及 **ONVIF 用户名/密码**。品牌（海康威视 / 大华 /
   TP-Link / 通用 ONVIF）会自动识别，录像机会额外出现通道选择步骤。
3. 通过**选项**流程进行配置：
   - `go2rtc_url` — go2rtc REST API 的基础地址（默认
     `http://127.0.0.1:1984`）。WebRTC 直播与双向对讲必需。
   - `stream_profile` — `main`（高质量主码流）或 `sub`（低带宽子码流）。
   - `replay_source` — `auto`（优先摄像机存储，失败后回退到本地）、`onvif` 或
     `local`。
   - `recording_dir` — 回放来源为本地时扫描的录像目录。
   - `enable_webrtc` — 直播改用 WebRTC（否则使用 HLS）。

> 请将 go2rtc 作为独立的 Home Assistant 插件或容器运行，并确保 Home Assistant
> 能够访问其 API。

## 实体

- `camera.<device>_camera` — 直播（HLS 或 WebRTC）、快照。
- `select.<device>_replay_source` — 选择回放录像的读取来源。

## Lovelace 卡片

集成自带一张自定义卡片（`nativereplaycam-card`），含**直播**与**回放**两个板块：

- 直播：多路串流画面网格（WebRTC，HLS 兜底）、每路「按住对讲」按钮，以及可选的
  `switch` / `button` 实体（开关灯、开锁等）；
- 回放：选择摄像机与时间段，在时间轴上浏览录像片段，支持倍速播放（go2rtc HLS）。

启用方式：添加一个模块资源（类型选 *JavaScript 模块*）：

```
/nativereplaycam/nativereplaycam-card.js
```

然后在仪表盘卡片选择器里搜 *NativeReplayCam* 添加，用**可视化编辑器**配置即可，
无需手写 YAML。等价的 YAML 如下：

```yaml
type: custom:nativereplaycam-card
entities:
  - camera.front_door
  - camera.back_door
switches:
  - light.porch
buttons:
  - button.unlock
```

`switches`、`buttons` 可选。Chrome/Edge 回放需要 `hls.js`，默认从 jsDelivr 加载；
离线环境可用 `hls_js_url` 指向自建副本。

## 服务

| 服务 | 说明 |
|------|------|
| `nativereplaycam.snapshot` | 抓取一张 JPEG 快照。 |
| `nativereplaycam.ptz` | 转动 PTZ 摄像机（`left/right/up/down/zoom_in/zoom_out`）。 |
| `nativereplaycam.start_talk` | 开启双向对讲。 |
| `nativereplaycam.stop_talk` | 关闭双向对讲。 |
| `nativereplaycam.start_replay` | 按时间段查找并开始录像回放。 |
| `nativereplaycam.stop_replay` | 停止当前回放。 |

## 开发

```bash
python -m venv .venv
.venv\Scripts\activate      # Windows
pip install -r requirements_dev.txt
ruff check .                # 代码检查
pytest                      # 单元测试
```

本地调试工具（直连内网设备的综合连接测试、协议交叉校验脚本）和开发者指南见
[`dev/README.md`](dev/README.md)。

## 许可证

[MIT](LICENSE)
