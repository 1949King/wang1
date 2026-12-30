# 拾光剪影 Pro 19.9 元买断 · 授权链可执行方案

> 日期：2026-12-30  
> 状态：方案稿（本文只做盘点与设计，不改任何产品代码）  
> 适用：wang1「拾光剪影」v4.47.1  
> 一句话结论：做 **Free + Pro 两档**；Pro **19.9 元一次买断、爱发电专供**；用 **Ed25519 签名授权文件/授权串离线激活**；**不绑账号、不绑硬件**，建议 3 台设备内使用；Pro 只解锁 **批量任务、一键去水词/静音清理、专业时间线互操作** 三项效率权益；**核心剪辑、预览、项目保存、普通视频导出永久免费**，不加启动拦截、不弹窗骚扰。

---

## 0. 一页结论（给决策人）

| 决策项 | 结论 |
|---|---|
| 版本结构 | Free（免费）+ Pro（买断），不设订阅、不卖算力额度 |
| 价格 / 渠道 | ¥19.9 一次买断，仅爱发电售卖，App 内只放购买链接 |
| 授权载体 | `.sglic` 授权文件 + 可复制的授权串（同一份签名载荷） |
| 校验方式 | 本地 Ed25519 验签，不联网、不依赖服务端 |
| 设备策略 | 不绑账号/硬件；同一授权可在新机/重装后再次导入；**建议 3 台内**，软约束 |
| Pro 权益 | 批量任务队列、一键去水词/静音清理、OTIO/EDL/FCPXML 导入导出 |
| 永久免费 | 基础剪辑、时间线、预览、字幕手动编辑/导入导出、项目保存、MP4/MOV 导出、素材导入 |
| 激活入口 | 右上角头像面板「升级 Pro」+ 设置→关于「Pro 授权」；无启动弹窗 |
| 发码工具 | 卖家本地 CLI `scripts/pro_license_issue.py`，私钥离线保存，带发码台账 |
| 不碰 | 启动主流程、登录门槛、时间线真相源、渲染导出主链、冻结区 |

---

## 1. 现状盘点（代码是唯一事实源）

### 1.1 启动链：当前没有任何授权/登录门槛

| 事实 | 证据 |
|---|---|
| 开发入口 `app/main_qt6.py` 的 `_show_login()` 没有任何调用点 | `app/main_qt6.py:1017-1047` 只有定义；`run()` 在 `:1115-1168` 直接 `mw.show()` |
| 启动后只打印「未登录 - 请点击右上角 👤 头像按钮登录」 | `app/main_qt6.py:1190-1196` |
| 打包入口其实是根目录 `main_qt6.py`，不是 `app/main_qt6.py` | `app/ai_video_editor_local.spec:135-137`；根入口 `main_qt6.py:98-105` |
| 根入口更直接：`AIShortDramaEditorApp.__init__` 里写死「直接显示主窗口」 | `main_qt6.py:134-135`、`:156-159` |
| 登录窗口只在用户主动点击时出现，不是启动门槛 | `app/modules/lego/main_window.py:1517-1527` |

**结论：不要新增启动登录/授权门槛。** 现有「打开即主界面」是产品既定体验；Pro 只能做「用时才提示」的效率解锁，不能拦启动、不能拦保存/导出。

> ⚠️ 额外发现（影响实现落点）：开发态走 `python -m app.main_qt6`（`启动AI短剧编辑器.bat`），发布态走根目录 `main_qt6.py`。两套入口都最终 `MainWindow()`。因此 **Pro 状态与激活入口必须放在 `MainWindow` / 用户中心 / core 服务里**，不能只改某一个 main，否则两个入口行为会分叉。

### 1.2 授权：两套实现，真实使用的一套也不可信

| 模块 | 使用方 | 关键事实 |
|---|---|---|
| `app/modules/lego/license_manager.py` | 主程序 `ActivationWindow` 实际调用 | 4 档枚举（Free/个人/专业/企业）；Stripe 测试链接；8 个权限布尔；激活码要求 **20 位、5 段**；只比较「版本前缀 + 硬件 ID 前 4 位」；无签名；文件写到 `~/.ai_short_drama_editor/license.json` |
| `license/license_manager.py` | 根打包入口 `main_qt6.py:99` 初始化；`app/tests/test_license.py:12` 测试 | 与上面近乎复制，但 **没有总长度 20 检查**；同一套弱校验；也被打进发布包（spec `:53-54`） |

具体证据：

- 收款链接是三套 Stripe 测试链接：`app/modules/lego/license_manager.py:74-78`；代码自己承认「当前为测试环境购买链接，暂不支持真实付款」：`:400-405`；价格 299/599/1999：`:407-410`。根模块同样：`license/license_manager.py:64-68`。
- 权限映射有 8 个布尔（`basic_editing` / `ai_understanding` / `professional_editing` / `batch_processing` / `viral_prediction` / `smart_editing` / `cloud_api` / `commercial_use`）：`app/modules/lego/license_manager.py:81-122`。
- 但 `has_permission()` 在主程序里**没有任何调用点**（除自身 `__main__` 示例与根模块测试），即 8 个权限全是死配置。
- 激活码校验：`app/modules/lego/license_manager.py:204-276`。它先要求 `len == 20`（`:222`），再按 `-` 分 5 段（`:226-228`），只认 `PER/PRO/ENT` 前缀（`:231-243`），并比较 `code_parts[1] == hardware_id[:4]`（`:246`）。**没有密码学签名，凑对格式即可激活**；代码自己也如实写了「本地试用模式」：`:269-273`。
- 根模块的校验没有 20 位总长度检查：`license/license_manager.py:193-267`；测试用的 `PRO-0123-ABCD-EFGH-IJKL` 是 23 位，在根模块能过、在真实 UI 的 lego 模块过不了。**测试覆盖的是根模块，真实激活路径没有对应测试**。
- 硬件 ID 只是 `md5(platform.system + platform.node + platform.machine)[:16]`：`app/modules/lego/license_manager.py:145-156`；换机/改主机名就变，既不稳也不能防伪。
- 旧 `LicenseDialog` 的「购买」页不在主程序可达路径：lego 版只被自身 `__main__` 引用（`:517`），根版只被旧 `login_window.py:113` 引用；主程序用户中心走的是 `ActivationWindow`。
- `app/modules/lego/login_window.py:859-955` 的激活窗口：输入提示「20位激活码（5段）」（`:903`），提示「绑定当前设备，最多 3 台」（`:914`），但 UI 预检 `len(code) != 20`（`:928-929`）与「5 段 × 4 位」的自然格式（23 位）冲突。
- 激活成功后界面不会真的变成 Pro：`MainWindow._on_activation_success()` 只调 `_update_auth_status()`（`app/modules/lego/main_window.py:1543-1552`），而后者读的是 `AuthService.current_user.is_vip`（`:1554-1575`），不是 `LicenseManager`。换句话说，**激活写了 license.json，但状态栏/用户中心仍按登录用户的 VIP 字段显示**。
- `AuthService` 的 `is_vip` / `vip_expire` 字段（`app/modules/lego/auth.py:46-47`）在整个代码库里**没有任何路径置真**；设置页只是读它显示「VIP会员/普通用户」（`app/modules/lego/settings_module.py:857-860`）。
- 用户中心的「升级 VIP 权益」行只在已登录且非 VIP 时显示：`app/modules/lego/user_center_panel.py:252-256`、`:280-298`；未登录直接隐藏。**这与「Pro 无需登录」冲突，必须改。**

### 1.3 支付：没有真实收款链路

- 只有 Stripe 测试链接（`test_` 前缀），代码明确提示不会产生真实交易：`app/modules/lego/license_manager.py:400-405`。
- 没有爱发电（afdian）相关代码、配置或文档。
- 没有订单、发码、台账、补发、退款相关实现。

### 1.4 文档与既定产品策略（支持本方案）

- 产品定位是通用创意工作台，不是单一短剧工具；**本地优先，云端垫底**：`docs/项目约束清单.md:10-13`。
- 历史商业结论：**永久授权（获客门槛最低）+ 年度能力包自愿续费（不做强制校验）+ 服务包**；「买断制的正解」：`.workbuddy/memory/2026-11-04.md:182-190`。
- 同一份记录里的铁律：**绝不扣作品**，限的是「继续生成的能力」，不是「已经生成的东西」；更新通道比远程锁更强：`:192-195`。
- 因此 19.9 Pro 必须：**不锁已做工程、不降导出质量、不扣素材、不加启动拦截**；Pro 只卖「省时间」。

### 1.5 复用 / 弃用清单

| 资产 | 位置 | 决策 |
|---|---|---|
| 用户中心头像面板与信号 | `app/modules/lego/user_center_panel.py:108-119`、`:252-256` | **复用**：把 `upgrade_requested` 改成 Pro 入口；新增「授权管理 / Pro 已激活」行 |
| 激活按钮接线 | `app/modules/lego/main_window.py:1536-1552`、`:1740-1752` | **复用**：`_on_activate_clicked` 改为打开新的 Pro 激活对话框；`_on_activation_success` 改为刷新 Pro 状态 |
| 激活窗口壳 | `app/modules/lego/login_window.py:859-955` | **半复用**：保留类名/信号以兼容旧引用；内部改为新对话框，或直接由新模块替代，旧类标记 deprecated |
| 授权单例/文件路径模式 | `app/modules/lego/license_manager.py:124-156` | **复用模式**：单例、读写文件、feature 查询；**替换校验实现** |
| 可写用户目录回退 | `app/core/app_user_dirs.py:68-86` | **复用**：授权文件写入 `%APPDATA%` 时沿用同一套可写性兜底 |
| 批量任务 | `app/modules/lego/batch_task_manager.py`、`tasks_module.py:298-304`、`:589-592` | **复用为 Pro 权益 1** |
| 一键去水词/静音 | `app/modules/lego/editor_subtitle_panel.py:181-185`；`app/core/subtitle_generator.py` | **复用为 Pro 权益 2**；AI 字幕识别本身保持免费 |
| 时间线互操作 | `app/modules/lego/editor_export_panel.py:155-227`、`:420-457`；`app/core/interchange/__init__.py:1-4` | **复用为 Pro 权益 3** |
| 代理媒体 / RIFE / 超分 | `app/core/proxy_media.py`、`app/core/video_interpolate_job.py`、`app/core/generation_postprocess.py` | **候选但首版不做**（理由见 §2.2） |
| Stripe 299/599/1999 链接 | `app/modules/lego/license_manager.py:74-78`；`license/license_manager.py:64-68` | **弃用（功能层面）**：不再展示、不再作为售卖口径；常量可暂留避免破坏旧导入 |
| 4 档枚举（个人/专业/企业） | `app/modules/lego/license_manager.py:37-50` | **收敛为 Free/Pro**；旧枚举保留兼容，但新逻辑只认 `edition="pro"` |
| 20 位激活码 + 硬件前 4 位 | `app/modules/lego/license_manager.py:204-276`；`login_window.py:903-929` | **弃用**：不安全且格式自相矛盾；新流程改用签名授权文件/授权串 |
| 8 个权限布尔 | `app/modules/lego/license_manager.py:81-122` | **弃用**：无调用点；新逻辑用 3 个具体 feature key |
| 根目录重复授权模块 | `license/license_manager.py` | **弃用（逻辑）**：保留文件与导入兼容，避免破坏根入口启动；新逻辑不依赖它 |
| 主程序 `_show_login` | `app/main_qt6.py:1017-1047` | **保持死代码，不复活**；不引入登录门槛 |
| `AuthService` VIP 字段 | `app/modules/lego/auth.py:46-47` | **不作为 Pro 依据**；登录/VIP 与 Pro 解耦，避免「必须登录才有 Pro」 |
| 旧 `LicenseDialog` 购买页 | `app/modules/lego/license_manager.py:335-417` | **弃用**：不在可达 UI；新购买入口只跳爱发电 |

---

## 2. Pro 产品定义

### 2.1 命名、价格、边界

- 名称：**拾光剪影 Pro（买断版）**。不要叫「VIP」——现有 `VIP` 是登录账号字段，语义偏订阅/云端，容易混淆。
- 价格：**¥19.9 一次买断**，永久使用；不自动续费、不扣算力、不卖积分。
- 渠道：**爱发电专供**。App 内只放「去爱发电购买」链接，不接第二个支付渠道。
- 不含：云算力、模型文件、第三方素材、团队席位。用户本机跑，模型/硬件自备。
- Pro 的定位：**只卖效率，不卖内容，不扣作品**。

### 2.2 候选权益（5 个）与取舍

| # | 候选权益 | 现有实现 | 为什么算效率型 | 取舍理由 | 结论 |
|---|---|---|---|---|---|
| C1 | 批量任务队列（批量剪辑/导出/转码/AI 文案） | `tasks_module.py:298-304`、`:589-592`；`batch_task_manager.py` | 把重复劳动变成排队，直接省时间 | 免费版仍保留单任务，不锁普通导出；改造点集中、风险低 | **入选** |
| C2 | 一键去水词/静音清理 | `editor_subtitle_panel.py:181-185`；依赖 `subtitle_generator` + `filler_silence_detect` | 自动生成删除建议，逐条确认，省大量手动找停顿时间 | 手动字幕、AI 字幕识别保持免费；Pro 只卖「自动清理」这一步，不抢核心能力 | **入选** |
| C3 | 专业时间线互操作（OTIO/EDL/FCPXML） | `editor_export_panel.py:155-227`、`:420-457`；`app/core/interchange/` | 与外部剪辑软件交换工程，省重建时间 | 普通 MP4/MOV/MKV/AVI 导出永久免费；互操作是专业工作流，不是基础导出 | **入选** |
| C4 | 代理媒体 / 后台转码加速 | `app/core/proxy_media.py`；`editor_import_mixin.py:39-45` | 大文件预览更流畅 | 代理目前在导入时**自动生成**，若改成 Pro 会直接让低配机免费体验变差，属于「阉割基础体验」 | **首版不做** |
| C5 | RIFE 补帧 / 超分 | `app/core/video_interpolate_job.py`；`generation_postprocess.py` | 提升成片质量/流畅度 | 权重需用户自取（`MEMORY` 明确「绝不自动下载」），支持成本高；更像「画质能力包」而非效率 | **首版不做，留给后续 Pro+ 能力包** |

> 自动字幕识别（Whisper ASR）**保持免费**。它是产品的 AI 招牌，也是无障碍基础能力；把它锁进 19.9 会让免费版显得「AI 被砍」，与「不阉割基础体验」冲突。Pro 只卖「识别之后的自动清理」。

### 2.3 最终 Pro 权益（3 项）

#### 权益 1：批量任务队列

- 免费：任务模块仍可创建**单个**任务（单次剪辑/导出/转码）。
- Pro：解锁 4 张批量任务卡（批量剪辑、批量导出、批量转码、AI 批量文案），可一次排队多个任务。
- 入口：任务模块的批量卡片（`tasks_module.py:589-592`）。
- 兜底：免费用户可逐个重复单任务，不锁任何导出格式。
- 边界：不改变 `BatchTaskManager` 的线程模型；只在 UI/能力入口做 Pro 判断，避免影响后台调度稳定性。

#### 权益 2：一键去水词 / 静音清理

- 免费：字幕手动增删改、导入 SRT/ASS/VTT、导出、AI 字幕识别都保留。
- Pro：字幕面板「✂ 一键去水词」可用：基于字幕时间戳检测填充词与长静音，弹出勾选清单，确认后波纹删除，可 Ctrl+Z。
- 入口：`editor_subtitle_panel.py:181-185`。
- 兜底：免费用户可手动切割；不锁时间线编辑。
- 边界：仍然「先建议、后确认」，不默认静默删除；不改变去水词算法。

#### 权益 3：专业时间线互操作

- 免费：MP4/MOV/MKV/AVI 普通视频导出不变。
- Pro：OTIO / EDL / FCPXML 导入导出可用。
- 入口：`editor_export_panel.py:155-227`（导入/导出按钮）、`:420-457`（导出格式过滤与分流）。
- 兜底：未安装 `opentimelineio` 时，Pro 用户也如实提示「未安装，无法导出」（`:172-174`、`:250-252`），不假装成功。
- 边界：这是「文档交换」，不是渲染主链；不碰 RenderManager / FFmpeg 导出。

### 2.4 永久免费清单（明确不阉割）

以下能力**永远免费，不因未激活 Pro 而降级或加水印**：

- 导入素材、时间线剪辑、分割、复制、粘贴、撤销/重做、多选/框选、吸附。
- 预览、播放、音频、字幕手动编辑、字幕导入/导出、AI 字幕识别。
- 项目新建/打开/保存/自动保存、工程恢复。
- 普通视频导出：MP4/MOV/MKV/AVI，现有分辨率/码率/平台预设。
- 素材库、画布基础使用、本地 AI 生成的基础入口（不因 Pro 被锁）。
- 登录/注册/设备管理（保持现状，不作为 Pro 前置条件）。

### 2.5 明确不做

- 不加启动登录/授权拦截。
- 不锁已生成作品、不锁工程文件、不锁导出。
- 不加导出水印、不降分辨率、不限导出时长/次数。
- 不强制联网校验、不上传授权/使用数据。
- 不做硬件强绑定（19.9 的客服成本不划算）。
- 不弹定时广告/倒计时/反复提醒。

---

## 3. 授权载体与本地校验

### 3.1 为什么弃用「20 位激活码」

| 方案 | 问题 |
|---|---|
| 20 位短码 + 内置对称密钥 HMAC | 密钥在客户端，可被提取后伪造；只能防手滑，防不了分享/破解 |
| 20 位短码 + 服务端校验 | 违背「离线、不依赖服务端」约束 |
| 20 位短码 + 非对称签名 | 64 字节签名塞不进 20 位；截断签名不是标准验证，不能自创 |

**结论：改用「签名授权文件 + 可复制授权串」**。用户不需要手抄，复制粘贴即可；文件/串是同一份签名载荷，本地验签，不联网。

### 3.2 授权文件结构（`.sglic`）

文件是 UTF-8 JSON，示例：

```json
{
  "schema": 1,
  "kid": "k1",
  "payload": {
    "v": 1,
    "product": "shiguang-pro",
    "edition": "pro",
    "serial": "SGP-20261230-7K3M",
    "issued_at": 1798675200,
    "channel": "afdian",
    "order": "202612301234567890",
    "seats": 3
  },
  "sig": "base64url(Ed25519签名)"
}
```

字段说明：

| 字段 | 用途 | 是否必填 |
|---|---|---|
| `schema` | 外层结构版本；未知版本提示升级软件 | 是 |
| `kid` | 公钥编号，支持未来轮换 | 是 |
| `payload.v` | 载荷版本 | 是 |
| `payload.product` | 固定 `shiguang-pro`，防止拿别的产品授权来用 | 是 |
| `payload.edition` | 固定 `pro`；未来可扩展 | 是 |
| `payload.serial` | 唯一序列号，客服/台账用 | 是 |
| `payload.issued_at` | 签发时间，仅记录，不参与过期判断 | 是 |
| `payload.channel` | `afdian`，渠道标记 | 否 |
| `payload.order` | 爱发电订单号，补发/对账用 | 否 |
| `payload.seats` | 建议设备数，**仅提示，不强制** | 否 |
| `sig` | 对 `{"schema","kid","payload"}` 的 Ed25519 签名 | 是 |

**授权串** = `SGP1.` + base64url(整个 JSON 的 UTF-8 字节，去掉 padding)。用户从爱发电私信复制整段，粘贴到 App。文件导入与授权串粘贴走同一个校验函数。

### 3.3 本地校验（不依赖服务端）

签名消息的规范化字节：

```text
b"SHIGUANG-PRO-LICENSE-V1\n" +
json.dumps(
    {"schema": 1, "kid": "k1", "payload": {...}},
    ensure_ascii=False,
    sort_keys=True,
    separators=(",", ":"),
).encode("utf-8")
```

校验步骤：

1. 解析 JSON/授权串；失败 → `ERR_FORMAT`。
2. 检查 `schema == 1`；未知 → `ERR_SCHEMA`（提示升级软件）。
3. 检查 `kid` 在受信公钥表内；未知 → `ERR_KEY`（提示升级软件）。
4. 重新计算规范化字节，用内置 Ed25519 公钥验签；失败 → `ERR_SIGNATURE`。
5. 检查 `product == "shiguang-pro"` → 否则 `ERR_PRODUCT`。
6. 检查 `edition == "pro"` → 否则 `ERR_EDITION`。
7. 检查 `serial` 非空；通过 → `OK`。
8. 写入本地授权文件；写失败 → `ERR_IO`，不进入 Pro 状态。

实现约束：

- 公钥内置在 `app/core/pro_license.py`（`PUBLIC_KEYS = {"k1": "..."}`），**私钥绝不进仓库、不进安装包**。
- 使用 `cryptography` 的 Ed25519（项目 `app/requirements.txt:39-41` 已声明；`scripts/build_release.py:167` 的 `SYNC_PKGS` 含 `cryptography`，发布包已有该库）。
- 验签函数内 `import cryptography`，缺失时返回 `ERR_CRYPTO_MISSING`，不崩溃、不假装成功。
- 不比较硬件 ID、不读 MAC、不读磁盘序列号；授权与设备无关。
- 不联网、不读系统时间做有效期判断（本版本永久有效）。

### 3.4 本地存储与迁移

| 项 | 设计 |
|---|---|
| 主路径 | `%APPDATA%/AI短剧编辑器/license/pro.sglic`（沿用 `app/core/app_user_dirs.py` 的可写性兜底） |
| 写入方式 | 先写临时文件，再 `os.replace` 原子替换；POSIX 下权限 `0600` |
| 读取时机 | 懒加载：首次查询 Pro 状态时读取；未授权用户零额外启动开销 |
| 旧文件 | `~/.ai_short_drama_editor/license.json` **不自动信任、不迁移**；如检测到旧文件，可在授权页提示「旧版授权已停用，请使用爱发电发放的 Pro 授权」 |
| 备份 | 不额外备份；用户可重新导入。卸载/重装不主动删除 `%APPDATA%` 下的授权文件（验收时确认安装器行为） |
| 多实例 | 文件写入原子；极端并发下以最后一次成功写入为准，不影响校验正确性 |

### 3.5 多设备、重装、换机、丢失

| 场景 | 处理 |
|---|---|
| 同一台机器重装 | 若 `%APPDATA%` 保留，自动仍是 Pro；否则重新导入同一份授权文件/授权串 |
| 换新电脑 | 直接导入同一份授权，不需要解绑、不需要联网 |
| 多设备 | 不硬性计数；授权里 `seats: 3` 仅提示，界面写「建议 3 台内使用」 |
| 授权文件丢失 | 凭爱发电订单号联系卖家，用发码工具 `reissue` 补发同一序列号 |
| 系统重装且没有备份 | 同上，凭订单号补发 |
| 多人共用一份授权 | 离线无法可靠阻止；19.9 采用信任制，不扣作品；后续靠更新通道与服务做软约束 |

**为什么不做硬件强绑定**：离线强绑定必须让用户把「设备码」发给卖家换「设备专属码」，19.9 的客服成本会吃掉利润；换机/重装/虚拟机都会产生售后。当前阶段选择「不绑硬件 + 3 台建议 + 补发」，与历史结论「永久授权 + 不强制校验」一致（`.workbuddy/memory/2026-11-04.md:182-190`）。

### 3.6 安全边界（如实说明）

- 离线授权**无法防共享**：一份文件复制到多台机器都能用。19.9 的目标是「让愿意付费的人方便付费」，不是 DRM。
- 客户端校验**可被补丁绕过**：任何纯本地校验都如此；不为此过度混淆，保持可维护。
- **私钥泄露**是最严重风险：私钥只保存在卖家离线机器，加密存储，不进仓库/安装包/聊天记录；泄露则轮换 `kid`，在新版本内置新公钥，旧授权继续可用（离线无法远程吊销）。
- 不做「吊销列表」：离线无法实时同步；如未来需要，只能随版本更新下发。
- 日志只记录序列号后 4 位与结果码，**不打印完整授权串/私钥**。

---

## 4. 完整链路：爱发电购买 → 发码 → 激活 → Pro 生效

### 4.1 爱发电商品配置

在爱发电创建一个**一次性**档位/商品：

- 标题：`拾光剪影 Pro · ¥19.9 一次买断`
- 价格：19.9 元；不设连续包月。
- 描述模板见 §10.2。
- 发货说明：付款后凭订单号私信发送授权文件/授权串；承诺 24 小时内（MVP 人工）。
- 售后说明：虚拟商品，发货/激活后不支持退款；未发货可退；丢失可凭订单号补发。
- 不要求买家提供设备码、邮箱、账号；只需要订单号。

> 爱发电后台是否支持「自动发货/卡密」以当前账号实际能力为准。**MVP 不依赖自动发货**；若后台支持长文本卡密，可把预生成的授权串作为卡密上传，作为后续优化。

### 4.2 发码工具（卖家本地 CLI）

新增 `scripts/pro_license_issue.py`，**只给卖家使用，不打进安装包、不进仓库私钥**。

```bash
# 1) 一次性生成密钥对（私钥写到仓库外，加密保存）
python scripts/pro_license_issue.py init --kid k1 --key ~/.shiguang_pro/issuer_k1.pem

# 2) 单笔发码
python scripts/pro_license_issue.py issue \
  --key ~/.shiguang_pro/issuer_k1.pem \
  --order AFD202612300001 \
  --out issued/

# 3) 批量发码（爱发电订单导出 CSV）
python scripts/pro_license_issue.py batch \
  --key ~/.shiguang_pro/issuer_k1.pem \
  --csv orders.csv --out issued/

# 4) 补发（同一订单同一序列号，幂等）
python scripts/pro_license_issue.py reissue \
  --key ~/.shiguang_pro/issuer_k1.pem \
  --order AFD202612300001 --out issued/

# 5) 自检
python scripts/pro_license_issue.py verify --file issued/AFD202612300001.sglic
```

输出：

- `issued/AFD202612300001.sglic`：授权文件（可作附件）。
- `issued/AFD202612300001.txt`：授权串 + 激活步骤（可直接贴爱发电私信）。
- `issued/ledger.csv`：订单号、序列号、签发时间、文件 SHA256、备注；**补发/对账唯一依据**。
- 私钥默认路径 `~/.shiguang_pro/issuer_k1.pem`，加密口令交互输入；绝不写进仓库。
- `.gitignore` 增加 `issued/`、`*.pem`；发码工具在 `build_release` 中不收集。

### 4.3 发货与补发

1. 买家付款，爱发电生成订单。
2. 卖家导出订单 CSV（或逐单）→ `batch`/`issue` 生成授权文件与授权串。
3. 爱发电私信发送：
   - 优先附件 `.sglic`；
   - 若私信不支持附件，直接粘贴 `.txt` 里的整段授权串。
4. 买家按 §4.4 激活。
5. 丢文件/换机：买家提供订单号 → `reissue` → 重发同一序列号；台账记录补发次数。

### 4.4 用户激活（4 步）

1. 打开 App（无需登录）。
2. 右上角头像 →「👑 升级 Pro · ¥19.9 买断」。
3. 在对话框里粘贴授权串，或点「从文件导入」选择 `.sglic`。
4. 点「激活」→ 本地验签 → 成功提示 → 关闭对话框 → 立即生效（无需重启）。

### 4.5 链路时序

```text
买家                 爱发电                卖家发码 CLI              拾光剪影 App
 |                     |                       |                        |
 |-- 支付 19.9 ------->|                       |                        |
 |                     |-- 订单/通知 --------->|                        |
 |                     |                       |-- issue(order) ------->|
 |                     |                       |   生成 .sglic/.txt     |
 |                     |                       |   写 ledger.csv        |
 |                     |<-- 私信发授权 --------|                        |
 |<-- 收到授权 ---------|                       |                        |
 |                                                                      |
 |-- 头像 → 升级 Pro → 粘贴/导入 → 激活 -------------------------------->|
 |                                                                      |
 |                                          本地 Ed25519 验签（不联网）|
 |<------------------------ Pro 生效，立即解锁 3 项效率权益 ------------|
```

### 4.6 自动化边界

- **MVP 人工发货**：19.9 单价、初期量小，人工可承受；工具批量化后每单只差一次复制粘贴。
- **半自动**：若爱发电支持长文本卡密/自动发货，可预生成一批授权串上传；需在台账记录「卡密批次」，避免同一序列号重复发放。
- **不做**：自建服务器、订单 webhook、在线激活、云端吊销。与「本地校验、不依赖服务端」约束一致。

---

## 5. 激活入口与 UI 交互（不打断工作流）

### 5.1 入口（只放两处，不加导航按钮）

| 入口 | 位置 | 显示规则 |
|---|---|---|
| 用户中心 | 右上角头像面板 | **无论是否登录都显示**「👑 升级 Pro · ¥19.9 买断」；已 Pro 则显示「Pro 已激活 · 授权管理」 |
| 设置 → 关于 | `settings_module._create_about_tab`（`:2403`） | 显示「版本 / 授权状态 / 激活按钮」，不占导航栏 |
| 情境入口 | 批量任务卡、去水词按钮、OTIO 导出格式 | 用户点击 Pro 功能时弹一次轻量升级提示；不主动弹 |

> 现有「升级 VIP 权益」行只在登录且非 VIP 时显示（`user_center_panel.py:291`、`:298`），必须改为「Pro 入口与登录状态无关」。

### 5.2 激活/升级对话框

```text
┌──────────────────────────────────────────────┐
│  拾光剪影 Pro · ¥19.9 一次买断            [×] │
│  一次付费，永久使用；离线激活，不上传数据。   │
│                                              │
│  当前状态：Free · 核心功能永久免费            │
│  Pro 权益：批量任务 / 一键去水词 / 时间线互操作│
│                                              │
│  ┌ 粘贴授权串 ─────────────────────────────┐ │
│  │ SGP1.eyJzY2hlbWEiOjEsImtpZCI6ImsxIi...  │ │
│  └──────────────────────────────────────────┘ │
│  [ 从文件导入 .sglic ]                        │
│                                              │
│  [ 去爱发电购买 ¥19.9 ]   [ 激 活 ]           │
│                                              │
│  授权不绑定账号与设备；重装/换机可再次导入。  │
│  建议 3 台设备内使用。                        │
└──────────────────────────────────────────────┘
```

交互约束：

- `QDialog(self)` 绑定父窗口；ESC/关闭不改变状态；默认焦点在「以后再说/关闭」，避免误触购买。
- 激活按钮防重复点击：点击后禁用并显示「校验中…」，完成/失败后恢复。
- 粘贴框接受多行/空白/换行；自动去掉首尾空白；不要求手抄。
- 文件导入过滤器：`授权文件 (*.sglic *.txt *.json)`。
- 成功后：`QMessageBox.information(self, "激活成功", ...)`（父窗口绑定）→ 关闭对话框 → 刷新用户中心/关于页/状态栏；**不重启**。
- 购买按钮只打开爱发电链接（`webbrowser.open`），不在 App 内收集支付信息。

### 5.3 状态与提示文案

| 场景 | 提示 | 行为 |
|---|---|---|
| 未激活（入口） | 「Free · 核心功能永久免费」 | 静态展示，不弹窗 |
| 未激活点 Pro 功能 | 「「批量任务」是 Pro 效率权益。核心剪辑与导出永久免费。」 | 小对话框，带「去购买 / 以后再说」；本次点击不执行 |
| 授权串为空 | 「请粘贴爱发电私信中的完整授权串」 | 不关闭，输入框聚焦 |
| 格式错误 | 「授权串格式不正确，请确认复制完整（以 SGP1. 开头）」 | 内联红字，不弹大窗 |
| 验签失败/被篡改 | 「授权校验失败：文件损坏或被修改。请重新复制完整授权串。」 | 保持原状态；若已有有效 Pro，**不覆盖旧授权** |
| 产品/版本不符 | 「此授权不属于拾光剪影 Pro，或需要升级软件。」 | 保持原状态 |
| 公钥版本不支持 | 「授权密钥版本较新，请升级拾光剪影后再激活。」 | 保持原状态 |
| 重复激活（同序列号） | 「当前已是 Pro（序列号 …A1B2），无需重复激活。」 | 幂等，不重写文件 |
| 重复激活（不同序列号） | 「当前已激活序列号 …A1B2，是否替换为 …C3D4？」 | 用户确认后替换；取消则不变 |
| 旧版 20 位码 | 「旧版激活码已停用，请使用爱发电发放的 Pro 授权文件/授权串。」 | 不尝试旧校验 |
| 授权组件缺失 | 「授权校验组件缺失，请安装完整版本或联系支持。」 | 不崩溃，保持 Free |
| 写入失败 | 「无法写入授权文件，请检查目录权限后重试。」 | 不进入 Pro，避免假成功 |
| 已 Pro 点入口 | 「Pro 已激活 · 永久有效 · 序列号 …A1B2」 | 可查看/替换授权；不重复购买引导 |

### 5.4 「不打断工作流」的硬规则

1. **启动不弹**：启动路径不加任何 Pro 弹窗/倒计时/登录拦截。
2. **只在用户点击 Pro 功能时提示**：不主动扫描、不后台弹。
3. **同一功能同一会话只提示一次**：用户点「以后再说」后，本次运行不再重复弹；下次启动重置。
4. **提示可关闭、可 ESC、默认不购买**：不劫持焦点、不自动打开浏览器。
5. **取消后原操作安全退出**：不产生半成品文件、不改时间线、不入队。
6. **不扣作品**：任何未激活状态都不影响已保存工程、已生成素材、已有导出。

### 5.5 文案统一

- 免费版：`Free · 核心功能永久免费`
- 买断版：`Pro · 已激活（永久）`
- 购买按钮：`去爱发电购买 ¥19.9`
- 权益一句话：`批量任务 · 一键去水词 · 专业时间线互操作`
- 隐私一句话：`离线激活，不联网、不上传授权与使用数据。`
- 设备一句话：`不绑定账号与设备；重装/换机可再次导入，建议 3 台内使用。`

---

## 6. 实现拆分（可直接排期）

### 6.1 新增文件

| 文件 | 职责 | 预估规模 | 备注 |
|---|---|---|---|
| `app/core/pro_license.py` | 授权格式、Ed25519 验签、Pro 状态单例、feature key、存储、购买 URL | ~320 行 | **不 import Qt**；core 层唯一真相源 |
| `app/modules/lego/pro_activation_dialog.py` | 激活对话框、升级提示、`ensure_pro()` UI 助手 | ~260 行 | 绑定父窗口；统一文案/防重复点击 |
| `scripts/pro_license_issue.py` | 卖家发码 CLI：init/issue/batch/reissue/verify + 台账 | ~220 行 | 不打进安装包；私钥仓库外 |
| `app/tests/test_pro_license.py` | 验签、篡改、schema/kid/product、存储、幂等、旧码拒绝 | ~180 行 | 临时目录，不写真实用户目录 |

> 新文件必须零稳定性违规：发码 CLI 的 stdout 属产品输出，按项目惯例逐行标注 `# stability-gate: allow-print（CLI 工具，stdout 即产品输出）`；禁止裸 `except: pass`，禁止用 `stability_gate.py --update` 把违规写进基线。

### 6.2 修改文件（小增量）

| 文件 | 改动 | 控制 |
|---|---|---|
| `app/modules/lego/user_center_panel.py` | 「升级 VIP 权益」改为 Pro 入口；登录/未登录都显示；Pro 状态徽章/行 | +20 行左右 |
| `app/modules/lego/main_window.py` | `_on_activate_clicked` 改开新对话框；`_on_activation_success` 刷新 Pro；新增 `_refresh_pro_status` | **净增 ≤20 行**（当前 1974 行，逼近 2000 行守卫；逻辑放新模块） |
| `app/modules/lego/tasks_module.py` | 批量任务卡入口做 Pro 判断；免费保留单任务 | 小增量 |
| `app/modules/lego/editor_subtitle_panel.py` | 「一键去水词」入口做 Pro 判断；AI 字幕/手动字幕不变 | 小增量 |
| `app/modules/lego/editor_export_panel.py` | OTIO/EDL/FCPXML 导入/导出/格式过滤做 Pro 判断；普通视频导出不变 | 小增量 |
| `app/modules/lego/settings_module.py` | 关于页增加「Pro 授权」状态行/按钮 | +10 行左右（基线 2823，当前 2751，有余量） |
| `app/modules/lego/license_manager.py` | 旧校验改为兼容壳：新授权串委托 core；旧 20 位码返回「已停用」；Stripe 链接不再展示 | 保留类名/方法，避免破坏旧导入 |
| `app/tests/test_license.py` | 迁移/补充：旧模块行为标注 legacy；新逻辑测 `app/core/pro_license.py` | 不删除旧测试 |
| `app/core/capability_handlers.py` | `submit_batch_task`（`:1017`）、`suggest_cleanup`（`:734`）加 Pro 判断，返回结构化错误 | 防止免费用户绕过 UI 从 Agent 使用 |
| `docs/现行技术文档.md` | 追加 §40.x：问题/根因/修复/验证 | 收尾纪律 |
| `docs/项目约束清单.md` | 追加 Pro 授权不变量：核心永久免费、不绑账号/硬件、不发启动弹窗 | 防止后续漂移 |
| `.workbuddy/memory/MEMORY.md` + 当日日志 | 持久约束与实测数据 | 收尾纪律 |
| `docs/legal/用户服务协议.md` / `隐私政策.md` | 虚拟商品/退款/授权说明；购买由爱发电处理、软件不上传授权与使用数据 | 发布前建议 |

### 6.3 实施阶段

| 阶段 | 内容 | 完成标志 |
|---|---|---|
| P0 | 生成密钥对、内置公钥、`pro_license.py`、发码 CLI、单测 | 本地可签发/验签；篡改必失败；测试全绿 |
| P1 | 激活对话框、用户中心入口、关于页状态、MainWindow 刷新 | 手工导入授权后立即变 Pro；未登录也能激活 |
| P2 | 三个权益入口 + Agent 能力入口加门禁 | 免费点 Pro 功能只弹一次提示且不执行；Pro 正常 |
| P3 | 文案、法务、文档、打包验证、安装版冒烟 | 发布版可激活；核心功能回归全过；门禁全绿 |

### 6.4 关键接口（给开发对齐）

```python
# app/core/pro_license.py
class ProState:
    active: bool
    edition: str          # "free" / "pro"
    serial: str
    activated_at: float
    kid: str
    message: str

class ProEntitlement:
    def is_pro(self) -> bool: ...
    def state(self) -> ProState: ...
    def activate_text(self, text: str) -> tuple[bool, str]: ...
    def activate_file(self, path: str) -> tuple[bool, str]: ...
    def feature_enabled(self, feature_key: str) -> bool: ...

def get_pro_entitlement() -> ProEntitlement: ...

PRO_FEATURES = {
    "batch_tasks": "批量任务队列",
    "subtitle_cleanup": "一键去水词/静音清理",
    "timeline_interchange": "专业时间线互操作",
}
PURCHASE_URL = "https://afdian.net/..."
```

```python
# app/modules/lego/pro_activation_dialog.py
class ProActivationDialog(QDialog): ...
class ProUpsellDialog(QDialog): ...

def ensure_pro(parent, feature_key: str, feature_label: str) -> bool:
    """已 Pro 返回 True；否则弹一次提示并返回 False。"""
```

约束：

- core 不 import Qt；UI 不直接读授权文件。
- 所有 Pro 判断走 `feature_enabled()`，不在各模块散落 `if license...`。
- license 只签 `edition=pro`，**不把 feature 列表写进授权**；未来增减权益只改 App 映射，不重发授权。

### 6.5 不碰清单（硬约束）

- `app/main_qt6.py` 的启动序 / `_show_login`（保持死代码，不复活）。
- 根目录 `main_qt6.py` 入口（保持现状；Pro 逻辑放 MainWindow，两个入口都能用）。
- `app/modules/lego/auth.py` 的数据库 schema、VIP 字段、登录流程。
- 时间线真相源 `TimelineStore` / `EditorModule._clips`。
- `RenderManager` / FFmpeg / C++ 引擎 / 导出主链。
- `exit-media` 冻结区的 `closeEvent` / `_stop_all_media_on_exit`（`docs/knowledge/frozen_zones.json`）。
- `vendor/packages/canvas-core/**` 与 `canvas-magnetic-intent` 等冻结区。
- `license/third_party/**` 第三方许可文本。

> 本任务不涉及解冻：不得对 `frozen_zone_guard.py --update` 重锁，也不得用 `--no-verify` 绕过门禁；如遇他人未提交文件卡门禁，按 `AGENTS.md`「被卡住三步」处理。

### 6.6 主要风险与对策

| 风险 | 对策 |
|---|---|
| 两个入口行为分叉 | Pro 状态/入口全部放 `MainWindow` + core；验收同时跑开发入口与发布入口 |
| `main_window.py` 逼近 2000 行 | 新对话框/助手放新文件；`main_window` 净增 ≤20 行 |
| `cryptography` 未进发布包 | 已在 `app/requirements.txt` 与 `build_release.SYNC_PKGS`；安装版必须实测激活 |
| 旧 `license.json` 干扰 | 新路径 `pro.sglic`；旧文件不读、不迁移、只提示 |
| 免费用户从 Agent 绕过 | `capability_handlers.py` 的 `submit_batch_task` / `suggest_cleanup` 同步加门禁 |
| `opentimelineio` 缺失 | 保持现有诚实提示，不假装成功 |
| 导出半成品 | Pro 判断放在打开文件对话框前/写文件前；失败直接 return |
| 用户误以为「必须登录」 | 用户中心 Pro 入口未登录也显示；文案明确「无需登录」 |
| 私钥泄露 | 离线加密保存、仓库外、`.gitignore`、不进安装包；泄露则轮换 `kid` |

---

## 7. 验收标准（可直接当测试用例）

### 7.1 功能

| ID | 场景 | 预期 |
|---|---|---|
| AC-01 | 全新用户（无授权）启动 | 直接进主界面；无登录/授权弹窗；`is_pro=false`；核心功能可用 |
| AC-02 | 未登录点「升级 Pro」 | 对话框正常打开；可粘贴/导入；不要求登录 |
| AC-03 | 导入有效 `.sglic` | 提示成功；立即 `is_pro=true`；用户中心/关于页显示 Pro；无需重启 |
| AC-04 | 粘贴有效授权串 | 同 AC-03；多行/空白容错 |
| AC-05 | 重启程序 | 仍为 Pro；授权文件持久化 |
| AC-06 | 另一台机器/另一个 Windows 用户导入同一授权 | 直接 Pro；不要求解绑/联网 |
| AC-07 | 卸载重装后导入同一授权 | 直接 Pro；无设备数报错 |
| AC-08 | 同序列号重复激活 | 幂等提示「无需重复激活」；文件不被破坏 |
| AC-09 | 不同序列号覆盖激活 | 二次确认后替换；取消则保持原 Pro |
| AC-10 | 篡改 payload（如把 seats 改大 / edition 改 pro） | 验签失败；不进入 Pro；若已有有效 Pro，不被覆盖 |
| AC-11 | 旧 20 位激活码 | 明确提示「旧版已停用」；不崩溃、不误激活 |
| AC-12 | 未安装 `cryptography`（模拟） | 返回组件缺失提示；保持 Free；不崩溃 |
| AC-13 | 断网激活 | 成功；无任何网络请求 |
| AC-14 | 免费用户点批量任务卡 | 弹一次 Pro 提示；不入队、不产生半成品 |
| AC-15 | 免费用户点「一键去水词」 | 弹一次 Pro 提示；时间线不变 |
| AC-16 | 免费用户选 OTIO/EDL/FCPXML 导出 | 弹一次 Pro 提示；不产生文件；MP4 导出仍可用 |
| AC-17 | Pro 用户使用三项权益 | 批量任务可入队；去水词可勾选执行并可撤销；OTIO/EDL/FCPXML 可导入导出 |
| AC-18 | 免费用户手动字幕/导入 SRT/普通 MP4 导出/项目保存 | 全部正常，无降级、无加水印 |
| AC-19 | Agent 调用 `workflow.submit_batch` / `editor.suggest_cleanup`（Free） | 返回结构化「Pro 权益」错误；不静默执行 |
| AC-20 | 未安装 `opentimelineio`（Pro） | 导入/导出给出诚实提示；不崩溃 |

### 7.2 安全与隐私

| ID | 场景 | 预期 |
|---|---|---|
| SEC-01 | 安装包/仓库搜索私钥 | 无私钥；只有公钥 |
| SEC-02 | 日志搜索授权串 | 只出现序列号后 4 位；无完整授权串 |
| SEC-03 | 激活过程抓包 | 无网络请求；购买按钮除外（仅打开浏览器） |
| SEC-04 | 授权文件权限 | 用户目录内可读写；不写到程序安装目录 |
| SEC-05 | 伪造/随机授权串 | 100% 验签失败；无异常崩溃 |

### 7.3 性能与体验

| ID | 场景 | 预期 |
|---|---|---|
| PERF-01 | 未授权冷启动 10 次 | 相对基线无显著退化（不加载签名校验/公钥） |
| PERF-02 | 已授权冷启动 10 次 | 增量可接受（一次性验签 + `cryptography` 懒加载），不影响主界面显示 |
| UX-01 | 启动 | 无 Pro 弹窗、无倒计时、无登录拦截 |
| UX-02 | 点「以后再说」后再次点同一功能（同会话） | 不再重复弹提示 |
| UX-03 | 激活对话框 | 绑定父窗口；ESC 可关；默认不打开浏览器；按钮防重复点击 |

### 7.4 发布与打包

| ID | 场景 | 预期 |
|---|---|---|
| PKG-01 | `build_release.py` 全量出包 | 成功；`pro_license.py` 被收集；`cryptography` 在包内 |
| PKG-02 | 安装版（根入口 `main_qt6.py`）激活 | 正常；与开发入口行为一致 |
| PKG-03 | `拾光剪影.exe --selftest` | 26/26 通过（沿用现有自检口径） |
| PKG-04 | 安装版删除授权文件后点 Pro 功能 | 回到 Free 提示；不崩溃 |
| PKG-05 | 安装/卸载不删 `%APPDATA%/AI短剧编辑器/license` | 重装后仍 Pro（若安装器现状如此；如不符，记录并修正安装器策略） |

---

## 8. 回归清单

### 8.1 自动化

```bash
# 语法
python -m py_compile app/core/pro_license.py app/modules/lego/pro_activation_dialog.py scripts/pro_license_issue.py

# 新增单测
pytest app/tests/test_pro_license.py -q

# 旧授权测试（保持绿；标注 legacy）
pytest app/tests/test_license.py -q

# 稳定性 / 冻结区 / 体积
python scripts/stability_gate.py
python scripts/frozen_zone_guard.py
python _verify/check_file_size.py

# 全量门禁（按项目现有入口）
python _verify/run_all_checks.py
```

### 8.2 手工回归

- [ ] 免费版：导入素材 → 时间线剪辑/分割/撤销 → 预览 → 保存 → MP4 导出（含 9:16 / 16:9）。
- [ ] 免费版：手动加字幕、导入 SRT、AI 字幕识别、字幕导出。
- [ ] 免费版：任务模块单任务创建/执行。
- [ ] 免费版：点批量任务/去水词/OTIO 导出 → 提示一次 → 取消 → 原界面状态不变。
- [ ] 登录/注册/设备管理/用户中心登录退出不受影响。
- [ ] 用户中心未登录时仍能看到「升级 Pro」。
- [ ] 导入有效授权 → 立即 Pro → 三项权益可用 → 重启仍 Pro。
- [ ] 无效/篡改/旧码/重复/换码 → 提示符合 §5.3；不崩溃。
- [ ] 断网激活成功；抓包无请求。
- [ ] 换 Windows 用户/另一台机器导入同一授权 → Pro。
- [ ] 卸载重装 → 授权在则 Pro；不在则重新导入。
- [ ] 开发入口 `python -m app.main_qt6` 与发布入口 `main_qt6.py` 都验证一遍。
- [ ] 安装版自检 + 真实窗口启动 60 秒存活 + 截屏。
- [ ] 安装包/仓库无私钥；日志无完整授权串。
- [ ] `exit-media` 关闭程序无残留声音（冻结区未触）。

---

## 9. 待确认（已给默认建议）

| # | 问题 | 默认建议 | 影响 |
|---|---|---|---|
| 1 | 多设备是硬限制还是软约束？ | **软约束（建议 3 台）** | 硬限制需设备码换码，客服成本高，不适合 19.9 |
| 2 | 爱发电是否支持长文本自动发货/卡密？ | **MVP 人工私信发货**；支持则后续半自动 | 不影响链路成立，只影响发货效率 |
| 3 | 旧 299/599/1999 Stripe 入口是否保留？ | **功能层面弃用**，只留常量兼容旧导入 | 避免用户误以为还有三档在卖 |
| 4 | AI 字幕识别是否收费？ | **保持免费**，只收「一键去水词」 | 保护「AI 不被阉割」的感知 |
| 5 | 虚拟商品退款口径？ | **未发货可退；发货/激活后不退** | 需同步到爱发电描述与用户协议 |

---

## 10. 附录

### 10.1 授权文件样例（可直接给开发做 fixture）

```json
{
  "schema": 1,
  "kid": "k1",
  "payload": {
    "v": 1,
    "product": "shiguang-pro",
    "edition": "pro",
    "serial": "SGP-20261230-7K3M",
    "issued_at": 1798675200,
    "channel": "afdian",
    "order": "202612301234567890",
    "seats": 3
  },
  "sig": "REPLACE_WITH_BASE64URL_ED25519_SIGNATURE"
}
```

授权串样例：

```text
SGP1.eyJzY2hlbWEiOjEsImtpZCI6ImsxIiwicGF5bG9hZCI6eyJ2IjoxLCJwcm9kdWN0Ijoic2hpZ3VhbmctcHJvIiwiZWRpdGlvbiI6InBybyIsInNlcmlhbCI6IlNHUC0yMDI2MTIzMC03SzNNIiwiaXNzdWVkX2F0IjoxNzk4Njc1MjAwLCJjaGFubmVsIjoiYWZkaWFuIiwib3JkZXIiOiIyMDI2MTIzMDEyMzQ1Njc4OTAiLCJzZWF0cyI6M30sInNpZyI6IlJFUExBQ0VfV0lUSF9CQVNFNjRVUkxfRUQyNTUxOV9TSUdOQVRVUkUifQ
```

> 上例 `sig` 是占位符，实际必须由发码工具签名；开发测试请用临时密钥对生成真实 fixture。

### 10.2 爱发电商品描述模板

```text
【拾光剪影 Pro · ¥19.9 一次买断】

一次付费，永久使用；离线激活，不绑定账号与设备。
Pro 解锁 3 项效率权益：
1. 批量任务队列：批量剪辑 / 批量导出 / 批量转码 / AI 批量文案
2. 一键去水词 / 静音清理：自动生成删除建议，逐条确认，可撤销
3. 专业时间线互操作：OTIO / EDL / FCPXML 导入导出

核心剪辑、预览、字幕手动编辑、项目保存、MP4/MOV 导出永久免费。
不扣作品、不锁工程、不加导出水印。

发货方式：付款后凭订单号私信发送授权文件/授权串（24 小时内）。
售后：丢失可凭订单号补发；重装/换机可直接再次导入；建议 3 台设备内使用。
不含：云算力、模型文件、第三方素材；本地运行需自备硬件与模型。
虚拟商品说明：未发货可退；发货/激活后不支持退款。
```

### 10.3 客服话术

- **没收到授权**：请提供爱发电订单号，我们核对后立即补发；无需提供设备信息。
- **换电脑/重装**：直接把同一份授权文件/授权串导入即可，不需要解绑；建议 3 台内。
- **激活失败**：请确认复制的是完整授权串（以 `SGP1.` 开头），不要手抄；仍失败请发截图与订单号。
- **能不能多人共用**：授权不绑设备，技术上可以导入多台；我们建议 3 台内，感谢支持独立开发者。
- **旧版 299/599/1999**：那是早期测试链接，未产生真实交易；现在只有 19.9 Pro 买断。

### 10.4 发码工具与密钥管理检查表

- [ ] 私钥只存在于卖家离线机器，加密保存，路径不在仓库。
- [ ] `.gitignore` 含 `issued/`、`*.pem`、`ledger.csv`。
- [ ] 安装包不含 `scripts/pro_license_issue.py` 与私钥。
- [ ] 公钥已写入 `app/core/pro_license.py`，并有单测覆盖。
- [ ] 台账 `ledger.csv` 定期备份（订单号 / 序列号 / SHA256 / 补发次数）。
- [ ] 密钥轮换预案：新增 `kid=k2`，App 同时信任 k1/k2；旧授权不失效。
