# NativeReplayCam — 开发文档 / Developer guide

本目录（`dev/`）存放**本地调试工具**，不属于集成运行时的一部分，也不会被打包进
HACS。日常开发流程如下。

## 快速开始：VS Code Dev Container（推荐，Windows + 中文路径）

不用在 Windows 上装 Python / Home Assistant，直接用官方镜像在容器里跑整套环境：

1. 安装 [VS Code](https://code.visualstudio.com/)、[Docker Desktop](https://www.docker.com/products/docker-desktop/) 和 VS Code 的 **Dev Containers** 扩展。
2. 用 VS Code 打开本仓库，右下角弹窗选 **Reopen in Container**（或 `F1` → *Dev Containers: Reopen in Container*）。
3. 首次构建需几分钟（下载镜像 + `uv pip install homeassistant`）。完成后：
   - `F1` → **Tasks: Run Task** → **Run Home Assistant**，浏览器打开 <http://localhost:8123> 完成初始化；
   - 需要 WebRTC 直播 / 对讲回传时，再跑任务 **Run go2rtc**。
4. 在 HA 的「设置 → 设备与服务」里添加 NativeReplayCam（主机填摄像机的内网 IP，不是 localhost）。

说明：
- 仓库的 `config/` 被挂载为容器的 `/config`（已在 `.gitignore` 中，不会提交）；
  HA 的数据库、`.storage`、日志都写在这里，`configuration.yaml` 首次启动时自动生成。
- 容器内已装好 ruff / pytest：用任务 **Pytest** / **Ruff check**，或直接终端
  `python -m pytest -q`。
- 摄像机设备仍在你的局域网里，容器默认桥接网络即可通过内网 IP 访问。

## 1. 准备环境（本地 venv 方式，可选）

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows；Linux/macOS 用 source .venv/bin/activate
pip install -r requirements_dev.txt
```

`requirements_dev.txt` 只包含 `pytest` 与 `ruff`。单元测试不依赖 Home Assistant，
也不依赖 `onvif-zeep-async`（这些在 `onvif/` 客户端中惰性导入）。

## 2. 代码检查与测试

```bash
ruff check .                  # 代码检查
pytest                        # 单元测试
```

单跑某个文件或某条用例：

```bash
pytest tests/test_tplink_talk.py -q
pytest tests/test_sdk.py::test_tplink_tapo_stream_urls -q
```

## 3. 目录结构

```text
dev/
├── README.md                  本文件
├── verify_tplink_talk.js      TypeScript 参考实现（来自 homebridge-camera-ffmpeg）
├── verify_tplink_talk.py      Python 移植的交叉校验脚本
└── tplink_talk_probe.py       真机调试工具（连接摄像机、推流试音）
```

## 4. TP-Link 双向对讲协议

TP-Link 摄像机没有 ONVIF 音频回传通道，而是用两套私有协议做对讲（均承载
G.711 A-law / PCMA 音频）：

| 协议 | 端口 | 固件 | 说明 |
|------|------|------|------|
| MULTITRANS | 554 | 较新（Tapo） | RTSP 风格握手，随后在通道 1 上交错发送 RTP 载荷类型 8 |
| streamd | 8800 | 较老（如 TL-IPC43AN） | Digest 签名的 HTTP multipart 流，每 20 ms 帧打成 MPEG-TS |

协议字节参考自
[homebridge-camera-ffmpeg](https://github.com/homebridge-plugins/homebridge-camera-ffmpeg)
的 `src/talkback/tplink.ts`（MULTITRANS / streamd）、`src/talkback/mpegts.ts`
（MPEG-TS 封装）与 `src/talkback/rtp.ts`（RTP / 交错帧）。实现位于
`custom_components/nativereplaycam/sdk/tplink_talk.py`。

## 5. 交叉校验协议字节

`verify_tplink_talk.js` 是 TypeScript 参考实现的逐行复刻，`verify_tplink_talk.py`
用相同输入调用 Python 移植。二者应输出**完全一致**的 JSON：

```bash
node dev/verify_tplink_talk.js > /tmp/js.json
python dev/verify_tplink_talk.py > /tmp/py.json
diff /tmp/js.json /tmp/py.json   # 无差异即通过
```

> 需要 Node.js（≥ 18）。Windows 下请把 `/tmp/...` 换成临时目录路径。

## 6. 真机调试（对讲试音）

`tplink_talk_probe.py` 直接连摄像机推流，用于验证协议在真实硬件上的表现：

```bash
# 先干跑，只做封装、不连网（安全，不会误触发摄像机）
python dev/tplink_talk_probe.py --host 192.168.1.20 --username admin --password pass --dry-run

# 连接摄像机，自动选择 MULTITRANS(554) / streamd(8800)，推 440 Hz 提示音 5 秒
python dev/tplink_talk_probe.py --host 192.168.1.20 --username admin --password pass --duration 5

# 强制指定协议端口
python dev/tplink_talk_probe.py --host 192.168.1.20 --username admin --password pass --port 8800
```

注意：部分型号（尤其是电池机）首次对讲会话可能只唤醒扬声器而不出声，需要连续两次
会话；个别固件发送非法报文后可能锁死到断电。调试前建议先用 `--dry-run`。

## 7. 常见开发任务

- **新增品牌**：在 `sdk/` 新建适配器（继承 `sdk.base.BrandAdapter`），用
  `@register_adapter` 注册，并实现 `can_handle` 与所需的媒体/对讲/回放方法。
- **新增服务**：在 `const.py` 增加服务名，在 `services.py` 加处理器与 schema，
  并在 `services.yaml` 与 `strings.json`/`translations/` 补描述。
- **修改 RTSP/快照 URL**：直接改对应品牌适配器的 `get_stream_url` /
  `get_snapshot_url`，并同步更新 `tests/test_sdk.py`。

## 8. 前端卡片（`nativereplaycam-card`）

自定义 Lovelace 卡片位于
[`custom_components/nativereplaycam/frontend/nativereplaycam-card.js`](../custom_components/nativereplaycam/frontend/nativereplaycam-card.js)，
零依赖 ES 模块，不打包。后端通过
[`api.py`](../custom_components/nativereplaycam/api.py) 暴露三条 WebSocket 命令：

| 命令 | 用途 |
|------|------|
| `nativereplaycam/talk_audio` | 推送一段浏览器麦克风音频（16-bit PCM/8kHz，base64）到摄像机扬声器 |
| `nativereplaycam/replay_search` | 查询时间段内的录像片段（时间轴用） |
| `nativereplaycam/replay_play` | 注册回放流到 go2rtc 并返回 HLS 地址 |

静态资源由 [`frontend.py`](../custom_components/nativereplaycam/frontend.py) 挂载到
`/nativereplaycam/`，在 `async_setup` 时注册。使用前需在 Lovelace 添加模块资源
`/nativereplaycam/nativereplaycam-card.js`。

卡片自带**可视化配置编辑器**（`getConfigElement()`，零依赖），在仪表盘卡片选择器里
添加后可直接用表单配置标题、摄像机列表、开关/按钮实体与 `hls_js_url`，编辑时通过
标准 `config-changed` 事件回传，无需手写 YAML。

本地调试卡片（无需真机）：

```bash
# 语法检查
node --check custom_components/nativereplaycam/frontend/nativereplaycam-card.js
```

改完卡片后在浏览器刷新仪表盘即可（按 `Ctrl+Shift+R` 强刷，避免缓存）。真机联调时
把卡片加到仪表盘：直播页看画面/按住对讲，回放页搜索时间段并点时间轴片段播放。

> 后端 WebSocket 命令的纯函数（`recording_to_dict` / `recording_from_dict` /
> `decode_pcm_base64`）在 `tests/test_api.py` 中有单测，改命令时同步更新。

