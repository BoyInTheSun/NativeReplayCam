# NativeReplayCam — 开发文档 / Developer guide

本目录（`dev/`）存放**本地调试与真机测试工具**，不属于集成运行时的一部分，也不会
被打包进 HACS。

```text
dev/
├── README.md                  本文件
├── device_test.py             综合连接测试（直连内网设备，分品牌/功能测试）
├── verify_tplink_talk.js      TP-Link 对讲协议 TypeScript 参考实现
└── verify_tplink_talk.py      TP-Link 对讲协议 Python 移植交叉校验
```

## 1. 准备环境

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows；Linux/macOS 用 source .venv/bin/activate
pip install -r requirements_dev.txt          # pytest + ruff（跑单测/代码检查）
pip install aiohttp onvif-zeep-async         # 真机测试所需（见下文）
```

- `requirements_dev.txt` 只含 `pytest` 与 `ruff`，单测与 lint 不依赖 Home Assistant。
- 真机测试工具 `device_test.py` 会自动降级：缺 `aiohttp` 时品牌 HTTP 检查跳过，
  缺 `onvif-zeep-async` 时数值读取/快照/回放/PTZ 跳过，并在启动时打印提示。

## 2. 真机连接测试（device_test.py）

`device_test.py` 直连内网设备，**不依赖 Home Assistant**。主机 / 用户名 / 密码通过
命令行提供；省略 `--password` 时会交互式询问。按能力分块测试并输出
`[OK] / [FAIL] / [SKIP] / [WARN]` 结果与汇总。

| 测试块 | 内容 |
|--------|------|
| brand detection | 根据 ONVIF 制造商/型号识别品牌；ONVIF 不可用时按 SDK 端口指纹（8000=海康 / 37777=大华）兜底 |
| values | ONVIF 设备信息（制造商/型号/固件/序列号）、品牌设备类型、通道数 |
| live stream | RTSP 流地址构造 + RTSP 端口/握手探测 |
| snapshot | 快照 URL + HTTP 下载（字节数） |
| replay | 过去 24 小时录像搜索 + 回放 URL |
| audio push | 开启对讲 → 推 A-law 帧（静音或提示音）→ 关闭 |
| buttons | PTZ 转动/停止（作为按钮输入的示例） |

### 基本用法

```bash
python dev/device_test.py --host 192.168.1.20 --username admin --password pass
python dev/device_test.py --host 192.168.1.20 -u admin            # 交互询问密码
python dev/device_test.py --host 192.168.1.20 -u admin -p pass --brand tplink
```

### 常用选项

```bash
--brand auto|onvif|hikvision|dahua|tplink   # 强制品牌（默认自动识别）
--channel 1                                # 摄像机通道
--profile main|sub                         # 码流类型
--rtsp-port 554                            # RTSP 探测端口
--talk-seconds 2                           # 音频推送时长（秒）
--talk-tone                                # 推送提示音（默认静音，避免吵人）
--talk-frequency 440                       # 提示音频率 Hz
--ptz-direction up|down|left|right|zoom_in|zoom_out|none   # PTZ 方向（none=跳过）
--skip values,live,snapshot,replay,audio,ptz   # 跳过指定测试块
--timeout 8                                # 网络超时（秒）
--no-session                               # 不建 aiohttp 会话（跳过品牌 HTTP 检查）
```

### 示例输出

```
================================================================
NativeReplayCam device connection test
host=192.168.1.20:80  brand=auto  channel=1  profile=main
deps: aiohttp=yes  onvif-zeep-async=yes
================================================================

[brand detection]
  [OK]   detected brand  tplink (manufacturer=TP-LINK ... model=TL-IPC43AN)
  [OK]   active adapter  TplinkAdapter

[values]
  [OK]   ONVIF device info  manufacturer=TP-LINK ... model=TL-IPC43AN ...
  [OK]   brand device type  IPC
  [OK]   channel count      1

[live stream]
  [OK]   stream URL         rtsp://admin:pass@192.168.1.20:554/stream1
  [OK]   RTSP probe :554    RTSP/1.0 200 OK

[snapshot]
  [OK]   snapshot URL       ...
  [OK]   snapshot download  HTTP 200, 45321 bytes, image/jpeg

[replay]
  [WARN] recording search   no recordings in the last 24 h

[audio push]
  [OK]   start talk         talk session opened
  [OK]   push audio frames  100 x 20 ms silence
  [OK]   stop talk          talk session closed

[buttons]
  [OK]   PTZ nudge          profile=..., direction=up

================================================================
summary: 11 passed / 1 warned / 0 failed / 0 skipped
================================================================
```

> 注意：部分型号（尤其电池机）首次对讲会话可能只唤醒扬声器而不出声，需连续两次
> 会话；个别固件收到异常报文后可能锁死到断电。先加 `--talk-seconds 1` 小剂量试，
> 必要时再加大。

## 3. 代码检查与单元测试

```bash
ruff check .                  # 代码检查
pytest                        # 单元测试
pytest tests/test_tplink_talk.py -q
pytest tests/test_sdk.py::test_tplink_tapo_stream_urls -q
```

## 4. TP-Link 对讲协议交叉校验

`verify_tplink_talk.js` 是 TypeScript 参考实现的逐行复刻，`verify_tplink_talk.py`
用相同输入调用 Python 移植，二者应输出**完全一致**的 JSON：

```bash
node dev/verify_tplink_talk.js > /tmp/js.json
python dev/verify_tplink_talk.py > /tmp/py.json
diff /tmp/js.json /tmp/py.json   # 无差异即通过
```

> 需要 Node.js（≥ 18）。Windows 下请把 `/tmp/...` 换成临时目录路径。

协议字节参考自
[homebridge-camera-ffmpeg](https://github.com/homebridge-plugins/homebridge-camera-ffmpeg)
的 `src/talkback/`；实现位于
[`custom_components/nativereplaycam/sdk/tplink_talk.py`](../custom_components/nativereplaycam/sdk/tplink_talk.py)。

## 5. 前端卡片（`nativereplaycam-card`）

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
`/nativereplaycam/`。卡片自带**可视化配置编辑器**（`getConfigElement()`），在仪表盘
卡片选择器里搜索 *NativeReplayCam* 添加即可，无需手写 YAML。

```bash
# 卡片语法检查
node --check custom_components/nativereplaycam/frontend/nativereplaycam-card.js
```

后端 WebSocket 命令的纯函数（`recording_to_dict` / `recording_from_dict` /
`decode_pcm_base64`）在 `tests/test_api.py` 中有单测，改命令时同步更新。

## 6. 常见开发任务

- **新增品牌**：在 `sdk/` 新建适配器（继承 `sdk.base.BrandAdapter`），用
  `@register_adapter` 注册，并实现 `can_handle` 与所需的媒体/对讲/回放方法。
- **新增服务**：在 `const.py` 增加服务名，在 `services.py` 加处理器与 schema，
  并在 `services.yaml` 与 `strings.json`/`translations/` 补描述。
- **修改 RTSP/快照 URL**：直接改对应品牌适配器的 `get_stream_url` /
  `get_snapshot_url`，并同步更新 `tests/test_sdk.py` 与 `device_test.py` 的预期。
