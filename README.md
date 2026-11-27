# Companion Parent · 陪伴

An Android companion for a mother to talk with her son's AI twin, with real-time voice, authorized memories, and separately labeled transcripts and original audio stored on a family computer.

本项目用于新加坡的私人家庭陪伴，母亲位于新加坡。后台仍运行在用户指定的电脑；实际主机所在地、外网入口与供应商账户资格需要分别核验。

首个开发版本包含原生 Android 客户端、Python 本机后台、本机管理页面、官方 GPT-Live 媒体转发、OpenAI 文字设计近似声音与本人录音复刻流程、本机试听标定，以及断线后的档案补传。

**开发状态：** 代码和模拟测试不代表真实声音或新加坡网络已验收。文字设计模式可先创建近似候选并通过 GPT-Live 试听；录音复刻模式仍需要项目资格、本人授权录音与样本。两种模式均须试听评价，近似声音不能宣称本人克隆。首次配置以前，应用会明确显示服务未就绪。

## 在电脑上启动

需要 Python 3.11+。

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
.venv/bin/pip install -e . --no-deps
./run.sh --open
```

启动器打开本机管理页面并完成本次管理登录。地址默认为 `http://127.0.0.1:8765/admin`，仅允许本机访问；管理口令保存在 `.local/admin-token`，不应发送到聊天或提交到 Git。

1. 在“语音服务设置”的 **OpenAI API Key** 输入框中填写自己的密钥，保存后测试连接。完整密钥不会回显，保存成功不等于语音和自定义声音已验证。
2. 填写真实称呼和与母亲交谈的习惯。开发联调可明确启用内置声，它不能作为本人声音验收结果。
3. 选择“文字设计的近似声音”：编辑描述、可选上传本人参考录音、创建候选、生成 GPT-Live 试听并回听；保存评价、选用并发布。参考音频只在本机分析，不上传 OpenAI。具体方法见[声音标定](docs/voice-calibration.md)。有录音权限时，也可选择本人录音复刻并按官方授权流程创建。
4. 首次帮助母亲在 Android 的“连接与显示设置”填写后台 HTTPS 地址。手机自动申请连接后，在本机管理页点击“允许这部手机”；无需生成、复制、输入或扫描配对码。手机不填写 API 密钥。
5. 历史文件只有经本人明确授权后才进入检索。母亲与 AI 的已有聊天可在同一已获允许的设备的会话范围内检索，标明其来源是 APP 交流。

管理页还可发布有有效期限的本人近况；过期或撤回后不再作为当前事实使用。

声音创建超时或更换同一项目的密钥后，可用“核对已有声音”填写平台中的声音 ID 与授权记录 ID。后台通过短暂的官方语音连接核对绑定，仍需试听后发布；不会自动重复创建，也不会把已存在的文字生成声当成本人录音声音。

如果 OpenAI 明确拒绝组织访问录音声音接口，须先解决组织权限；普通模型鉴权成功不代表声音创建已开通。明确的权限或录音参数拒绝会保留可重试状态；授权已登记而声音创建被拒绝时，相同密钥版本、授权录音、名称及语言的重试会复用该授权记录。超时、服务端故障等结果不确定的情况仍先核对，避免重复创建。

手机获准后自动显示可开始聊天，仍需主动点击开始；授权在 APP 和后台重启后保留，换机或重装重新申请。管理页可以停用设备并终止其活动连接。待审批请求最多 8 个，24 小时过期；未批准设备不能读取私人记录。

APP 设备授权不要求手机号或短信验证码。供应商申请表中的联系电话及 OpenAI 自身的账户验证属于独立流程。

首次从 GitHub 克隆时 `memory` 是空目录。应用运行时创建文件；不会从 GitHub 下载你的私人历史。历史内容和本地排除策略需由部署者在本机单独配置。当前家庭工程会优先使用相邻 Harness 的排除规则；其他部署可在 `.local/memory-exclusions.json` 设置相同结构的私有规则。缺少或损坏规则时检索拒绝执行，应用不会扫描其他目录补齐记忆。

## Android 构建与安装

采用 Java 17、Gradle 8.10.2、Android Gradle Plugin 8.8.2，compile/target SDK 35；最低 Android 8.0（API 26）。

```bash
cd android
./gradlew :app:assembleDebug
```

APK 位于 `android/app/build/outputs/apk/debug/app-debug.apk`。Debug APK 供试用；正式分发前需要你自己的签名和设备验收。模拟器连接本机时可使用 `http://10.0.2.2:8765`；真实远程手机必须使用 HTTPS/WSS。没有服务器连接、声音配置或可用记录管道时，手机不开始录音。

手机开始聊天后保存双方文本和原音，支持静音、打断、慢语速、字幕大小、减少动画、查看自己的记录及分轨回听。记录页可更正母亲转写、逐条或整段忘记、导出完整 ZIP，以及明确确认后删除源会话；原音不随转写更正而改写。离开应用会结束收音；本版本不在后台持续监听。设备尚未确认保存的记录留在应用私有目录，重连后补传；已结束语音不会因补传而重新发送给模型。

## 部署边界

第一阶段仅在电脑开机、后台运行及两段网络可用时使用。`deploy/Caddyfile.example` 是只开放客户端接口的 HTTPS 反向代理模板；域名、路由器、公网入口与供应商地区适用性需要另行配置和核验。此代码不会修改网络、购买服务或承诺全天在线。文件权限保护已经实现；操作系统磁盘加密、备份和数据保留周期由部署者配置。

## 私人资料与 GitHub

- `memory/**` 中的真实文件、历史、索引、转写、原始音频全部排除；仓库只保留五个零字节 `.gitkeep`，用于表示空目录。
- API 密钥、设备访问凭据、人物设置、录音授权、声音样本、管理口令和数据库全部在 `.local/`，不提交。
- `.env*`、历史导入检查点、本机 SDK 路径、构建产物与录音格式也被排除。
- 本机已有的 `tools/memory_import` 不属于本次公开源码，原有资料不移动、不上传。
- 提交和推送前分别运行 `python3 tools/check_publish.py --staged` 和 `python3 tools/check_publish.py --history`。检查实际 Git 内容，不仅依赖 `.gitignore`。

## 验证

```bash
.venv/bin/pytest -q
python3 tools/check_publish.py --staged
python3 tools/check_publish.py --history
```

测试使用虚构身份、合成音频和模拟供应商，不需要真实密钥。真实 API、声音效果、母亲实际 Android 设备、长时间回声/打断表现与新加坡网络分别验收；文字声音创建和 GPT-Live 有声试听的当前证据见验收记录。详细实现、协议和待验证项见 [架构](docs/architecture.md)、[通信与归档](docs/protocol.md)、[验收记录](docs/validation.md)。

官方接入依据：[GPT-Live WebSockets](https://developers.openai.com/api/docs/guides/voice-websockets?api=live)、[会话管理](https://developers.openai.com/api/docs/guides/live-conversations)、[委派](https://developers.openai.com/api/docs/guides/live-delegation)、[自定义声音](https://developers.openai.com/api/docs/guides/custom-voices)。
