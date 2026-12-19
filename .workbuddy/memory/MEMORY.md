# 拾光剪影 — 项目长期记忆
> 深水区 `topics/`（neural-models · packaging · gguf-quant · agent-blueprint · canvas-bridge · team-collab）；日志 `memory/YYYY-MM-DD.md`；工作法 `~/.workbuddy/skills/`。机制：本文件是项目记忆唯一真相源，在 git 里（`.workbuddy` 被 gitignore ⇒ 新文件须 `git add -f`）；跨项目档案在账号级 MEMORY.md（不在本仓库）；**云端 profile 服务端自动学习，本地改不了**，别许诺「已同步云端」。入口表见 `AGENTS.md`。

## 〇、规模与定位
- 生产代码 **≈29.3 万行**：`app/` 下 core+modules+plugins 222,006 行/503 文件；画布 `canvas-core/src` 61,588 行/206 文件；测试 45,049 行。
- 画布包 2026-11-04 由 `libtv` 改名 **`canvas-core`**，旧路径全失效。
- 🔴 **定位（2026-10-28 用户纠正）**：**通用创意生产工具/创意工作台，不是「短剧剪辑工具」**。输入想法/素材 → 输出 图·视频·3D·成片；画布是工作台不是流水线。对标 Figma/Miro/Canva/ComfyUI/Runway/剪映；禁拿「短剧」「懂短剧连续性」当定位与护城河；S0-S5 只是内置范式之一。

## 一、核心不变量
1. 时间线真相源 `EditorModule._clips`；跨线程整段替换带 `_clips_lock`；序列化用 `_clips_snapshot()`，禁把 `_clips` 交 `json.dump`。
2. 插件两套：`ExtensionsRegistry`(extension_base.py:332) + `PluginManager`(plugin_manager.py:13)；真家 `app/plugins/`；注册表 id 是 `extensions`（非 `plugins`）。
3. 冻结区 9 zone（锁数动态，以守卫输出为准；2026-11-20 重锁 121，T5 +5 前端文件）：改 zone 同步 4 处 —— `docs/knowledge/frozen_zones.json`（**字符串手术**，禁 json.dump / `sorted()`，HEAD 原顺序尾部追加）· `现行技术文档.md §5` · `.cursor/rules/frozen-zones.mdc` · 重锁；新文件须登记。`app/core/neural/` 不在冻结区。
4. 两套独立版本号：`app/version.py`（主）与 `canvasVersion.ts`→`package.json`→CHANGELOG（画布）；禁内联版本字符串。
5. `agent_capability_catalog.py` 加行即注册，`verify_catalog_consistency()` 双向守卫；`CapabilityResult` 字段是 `success` 不是 `ok`。
6. 音画纠偏 ~280ms（冻结区），勿压回 80ms。
7. 主题真相源 `theme_tokens.py`（三表 57 keys）；内联 `setStyleSheet` = 主题盲区，须回 `set_theme()`；`setObjectName` 后 grep `#x` 确认 QSS 有规则。
8. 静默 except：UI 绘制 pass 可；状态机/资源路径须 `logger.debug(..., exc_info=True)`。沙箱 wmic 黑名单：import app 链触发，验证脚本 subprocess 包一层。

## 二、用户偏好
简体中文；指令极简；**先结论后展开**；小白模式（比喻+表格）；拒绝随机效果；要证据（文件+行号）；被纠正直接认错重查不辩解。🔴「迭代设计文档」≠把数字改对，要设计增量。🔴 他问「够不够用」时先按现有流程逐段找缺口，别答「该加什么新功能」。🔴 **下判断前先分清字段是「手工写死」还是「动态推导」**。

## 三、持久约束（血泪）
### Qt / 启动 / 界面
- 🔴 **2026-11-16 起唯一 Qt 绑定为 PySide6 6.10.2**（Essentials / Addons / shiboken6 同版），不保留 PyQt6 双绑定兼容层；`pyqtSignal/pyqtSlot/pyqtProperty` 对应 `Signal/Slot/Property`。PySide6 的 `QMetaObject.invokeMethod` 目标必须注册 `@Slot`；不支持直接 `Q_ARG(np.ndarray/object)`。WebEngine 仍须早于 `QApplication` 导入、非空 argv、`--no-sandbox` 先置；失败继续回退系统浏览器。绑定切换不代表已消除 torch / sentencepiece / OTIO 原生冲突，既有子进程与打包隔离继续保留。
- 🔴 **启动必须优先 `.venv312`**（`C:\Python314` 有 PyQt6 无 torch ⇒ 本地模型全 `available:false`）。正式入口 `.venv312\Scripts\python.exe -m app.main_qt6`（根目录 bat / `docs/接手速查卡.md` 口径）；起进程用 python `subprocess` + `CREATE_NEW_CONSOLE|CREATE_NEW_PROCESS_GROUP`，**禁用 DETACHED_PROCESS + stdout 重定向**（应用 ~60s 后因 window-CLOSE 自杀）。判存活认内存大的子进程，cmdline 含 `app.main_qt6`。🔴 **WorkBuddy Bash 会话里 Popen 起的子进程会在命令结束时被沙箱清掉**（实测 PID 起来后复查零进程、零日志）⇒ 必须用「前台保活」：应用作为 `run_in_background` 任务的主进程跑，stdout**重定向到文件**（不是管道，避 window-CLOSE 自杀）。验活三件套：ctypes `EnumWindows` 查窗口标题 / psutil 查 747MB 级真进程 / 日志尾部「应用启动成功」。启动后桥与静态服三端口全 closed 是**正常按需启动**，不是失败判据。
- 🔴 **Qt6.11 WebEngine 必须给 QApplication 非空 argv**（`QApplication([])` ⇒ 渲染进程 `0xC0000409`）；白屏另查 `QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox"`，CSS 别用 `body:has(...)`。**PyQt6 别对 Qt 枚举 `int()`**（TypeError 被 `except: pass` 吞 ⇒ console 零输出，用 `str(level)`）。
- 🔴 **QtWebEngine 里禁用 `QMenu.exec()` / 长期存活 `popup()` 做右键菜单**（嵌套事件循环 ⇒ `0xc0000005`；popup 不消失 ⇒ 黑块堆叠 + AppHang）。现 Qt 菜单默认关（`SHIGUANG_QT_CTX_MENU=1` 才开），右键统一走前端 React 菜单。
- 🔴 **QtWebEngine 原生 `<select>` 弹层是白块**（OS 级弹层不走网页合成器；2026-11-21 实测）⇒ 下拉统一用前端渲染 `SgSelect.tsx`（options/value/onChange 与原生同构，`AgentPanel.tsx`:1173 / `StudioPages.tsx`:445 已换）；画布仍有其他原生 select 残留，复现白块按同法替换。与上条 QMenu.exec 禁令同源：原生弹层在 WebEngine 里不可靠。
- 🔴 **清空 Qt 布局先 `hide()` 再 `setParent(None)`**（可见控件脱离父级变顶层窗口，一次搜索实测 +583 个小窗）。
- 🔴 **Qt 页面验收两条腿**：`QT_QPA_PLATFORM=offscreen` 验结构、真实窗口 `QTimer.singleShot` 后 `grab()` 验像素。**QLabel 默认 PlainText ⇒ `**x**` 原样画到界面**；QGroupBox 标题深底偏暗需显式给色。
- 🔴 **不要整文件 read→write**（单次读取有上限会静默截断，App.tsx 1860→1175 行）；大文件用 edit / 行号 splice，改完核行数 + `git diff --stat`。
- 🔴 **WebEngine localStorage 不持久且 `setItem` 不报错** ⇒ 跨重启状态必须写服务端（`data/compliance_acceptance.json` + `/host/compliance/*`）。
- 帮助页正文真源 `docs/help/<id>.md`：加话题 = `topics` 加一行 + `_xxx()` 三行 + 落 md；`_render_markdown` 只认 `#/##/###`、`- `、`> `、`|表格|`、`---`。
- 模块懒加载：`_on_module_selected` → `_perform_module_load` → `widget_class()` → `set_module_widget` → `_activate_module`；`on_activated()` 是死钩子。`switch_to_module()` 对 `nav_hidden` 静默无效 ⇒ 走 `_perform_module_load`。

### 画布 / 前后端桥
- 🔴 **生成任务 `done` 必须过产物真实性校验**（2026-12-13）：上游 `ok=True` 只是「模型说成功」。`canvas_gen_jobs.assess_artifact()` 在置 done 前校验本地路径存在且非空，媒体类无产物判 failed；`canvas_server._fn_with_ledger` 记账同口径。新增生成链路时**别绕过它**，否则又会出现「显示成功但没有文件」。只校验存在与非空，不校验内容质量（黑帧仍会通过）。
- 🔴 **PyAV 取帧两个坑（2026-12-13 实测）**：① 新版 PyAV 已移除 `VideoFrame.index` ⇒ 用 `getattr(frame,"index",None)`，缺失时按 `pts×average_rate` 换算，否则整条取帧链路恒抛异常且只留 warning（静默失败）；② `container.seek()` 默认落**关键帧**，seek 后直接取首帧会让同一 GOP 内所有时间点画面完全相同 ⇒ 必须解码前进到 `pts>=目标 pts`。一致性基准用 `_verify/check_preview_export_parity.py`（含错位自检，防阈值过宽）。
- 🔴 **Agent 检查点「存不上/读不出」必须可查询**（2026-12-13）：`agent_session.save_checkpoint` 失败原先只有一条 warning，调用方查不到 ⇒ 新增 `save_health()`（ok/连续失败次数/最后错误）。`load_checkpoint` 返回结构新增 `reason`（missing/corrupted）+ `message`（含可执行处理路径），`missing` 不算故障、不告警。新增持久化落点时照此给「失败可观测 + 损坏可指引」，别只 `logger.warning` 就算完。
- 🔴 **搬方法位置必须同步 `_verify` 的源码解析守卫**（2026-12-13）：`check_ingest_gate.py` / `check_timeline_revision.py` 是按文本在 `editor_module.py` 里 `find("def agent_replace_timeline_clips")` 再切片的，方法迁到 mixin 后守卫会假失败。正确做法是加 `WRITE_REL` 指向新落点、**断言口径一条不放宽**；禁止改成「找不到就跳过」。宿主受体积基线约束时，标准解法 = 删方法 + 一行 import + 基类追加 mixin（本次 9717→9668）。
- 🔴 **画布静态服务有 SPA 兜底**：缺文件改写 `/index.html` ⇒ 200 + HTML，前端 ESM import 报 `Unexpected token '<'`。排查看 body 不看状态码。
- 🔴 **Qt ↔ 画布唤起用「探测全局函数」不用 `dispatchEvent`**（后者页面未加载也返成功）：画布挂 `window.__sgTeamOpen`，PyQt 侧 `runJavaScript` 拿 'ok'/'pending' 轮询。
- 🔴 **浮动面板一律 `createPortal(..., document.body)`**：`backdrop-filter`（及 filter/transform）祖先会成为 `position:fixed` 后代的包含块（团队面板挂 `.ic-nav` 后 420px 只剩 46px 窄缝）。
- 🔴 **入口位置由能力归属层级决定，不由体积守卫有没有空位决定**：工作区级能力挂常驻 `AppNav`（团队入口曾塞画布第二顶栏被 `showWorkspace` 挡住，另 8 个界面全看不见）。
- 🔴 **Vitest node 环境用 `renderToStaticMarkup()` 测 Zustand 组件时，store 默认读 `getInitialState()` 而非刚 `setState()` 的当前态** ⇒ 空面板会同时制造可生成项假失败、不可生成项假阳性；只 mock React `useSyncExternalStore` 的服务端读取为当前 `getSnapshot()`，真实 store / 节点工厂 / 组件不动，并断言非生成面板确实渲染。回归样例：`src/novice/generateEntry.test.ts`。
- 🔴 **`SkeletonUtils.clone` 后先 `updateMatrixWorld(true)` 再测包围盒**（脏矩阵量出 1/33 假尺寸）；SkinnedMesh 用 `setFromObject(obj, true)`；尺寸自检必须进 `tick()` 渲染循环（挂 actors effect = 死代码）；画布里 `tick` 是高频函数名，新函数别用。
- **两条单通道（禁造第二套）**：3D 产物入轨 = `stage3dArtifacts.ts::sendArtifactToTimeline()` → `POST /ingest_path`；角色库→导演台 = store `requestStage3dCast` → `stage3dCastSeq` → `useStage3dCast()`。生成模型选择唯一真源 `generationModels.ts`；图像生成走 `localImage.ts::generateImageUnified`，Agent「模型」页是唯一可见入口。
- **体积守卫**（`_verify/check_file_size.py`，阈值 2000+容差 30，基线 12 文件）：顶格 `CanvasShell.tsx`、`riggedHumanoid.ts`；`Stage3D.tsx`/`settings_module.py`/`editor_module.py` 余 1~2 行 ⇒ **新逻辑必须另开文件**。以脚本数字为准；`bridge.ts` 已不在基线。
- **`tsc` 棘轮**：`cd vendor/packages/canvas-core && node node_modules/typescript/bin/tsc --noEmit --pretty false`，基线 **37**。测试里 `.catch(e => e as Error & {code})` 会 +9 TS2339 ⇒ 写 `rejection(p)` helper。
- 🔴 **vitest include 仅 `*.test.ts`**（不含 `.test.tsx`）⇒ 组件测试须用 `React.createElement`（无 JSX），写成 `.test.tsx` 会静默不被跑。回归样例：`src/PanoramaViewer3D.test.ts`。
- 🔴 **画布整文件锁的冻结文件（`nodes.tsx`/`mediaExtraNodes.tsx`）常被并行会话重构** ⇒ 编辑前必重读真实内容 + `git status`，禁凭旧会话记忆接线（2026-11-20 实测 VideoNode export / EditableText 签名已变）。
- 🔴 **顶格零加行 ⇒ 路由另开 mixin 先例**（2026-11-20 T5）：往 `canvas_routes_post.py` 加路由顶破 2000 体积守卫 ⇒ 按 dub/roughcut 先例新建 `canvas_routes_scene3d.py` mixin + `canvas_server.py`（明写非冻结）import/继承接线。今后加路由先查目标文件行数，顶格就另开 mixin，不硬加。
- 🔴 **Agent 策略链必须 fail closed**：`CapabilityDispatcher` 的会话预算、`agent_policy.decide()`、审批判断任一环节自身异常，都必须返回失败且不得调用 handler；禁止只记日志后继续执行写能力。回归：`app/tests/test_agent_policy.py::test_dispatcher_policy_exception_fails_closed`。
- **孤儿端点差集法四扫描面**：画布 src 非注释行 / `canvas_server.py` JS 字面量 / `app/**/*.py` URL 拼接 / Rust `src-tauri/src/lib.rs`。
- 🔴 **套接字错误码先查 `app/core/team_discovery.py`**（全库唯一碰 UDP/sendto/recvfrom，`lan_ip` 自带兜底）；错误码必须翻人话（`friendly_socket_error` / `teamClient.netError`）；`hostCall` 的 `authHeaders()` 放 `try` 外面。

### 模型 / 生成
- 🔴 **本地模型细节全在 `topics/neural-models.md`**。秒记：① `verification=VERIFIED` 是**手工写死**，`_probe_local_video` 只管权重在不在盘、**不参与** verification；② `kernel_evidence.json` 是内核 vs stock 等价性，wan 缺画质数据不能登记；③ **Ollama 只服务文本模型，拉不了扩散模型**；④ `is_downloaded` 是 **Engine 静态方法**、无模块级同名函数，`_probe_local_video` 禁止 `_guess_model_kind(族名)`（恒 True），防回归须 AST 断言；⑤ 入口 `scripts/check_models.py`（`--all` 看 9 族全景、`--missing` 看缺什么）；⑥ 五族下载源在 `local_family_catalog.py`：**整仓体积 ≠ 下载量**、hunyuan 非 diffusers 不能拉、minimax_h3 无开放权重、落盘目录名须命中 `MODEL_KEYWORD_MAP`。
- 🔴 **「吃不吃图」真源 = `video_gen.available_models()` 的 `modes`，挂模型 id 不挂族名**：`wan21-t2v-1.3b` 只有 t2v，同族 `wan22-ti2v-5b` 是 t2v+i2v ⇒ 按族名推必错。判定只许在 `canvas_routes_local_video._model_modes()` 一处。auto 通道 `localModel` 三处调用方都不传 ⇒ 固定跳 SVD。
- 🔴 **SVD 图生视频输出尺寸必须随输入比例走**（硬编码 1024×576 ⇒ 人脸横向胖 1.78×），已加 `video_gen.fit_output_size`；**只有方形慢**（1024×576 9.5s/帧、576×1024 6.5s/帧、768×768 27.7s/帧，原因未定论）；**特写人脸第 10 帧畸变**，首帧完好。
- 🔴 **「让用户去社区自己挑」≠「程序自动抓」**（2026-11-15 用户纠正）：界面每行给**可点入口**（`neural/model_sources.py` → 行内 `sources`），下载交给人；链接只写核实过 200 的，查不到返空列表，**别编搜索页充数**。⚠️ `available_models()` 体积字段叫 **`download_gb`**（写 `size_gb` ⇒ 整列静默变空、不抛异常）。
- **内核族 `caps.verified` 是机器可核对承诺**：改 `VERIFIED` 须 `docs/knowledge/kernel_evidence.json` 该族 `passed=true`；与 `model_family` 的「族能跑通」是两个 verified，别混。
- YuE 全曲跑不动 ⇒ 执行端不可用必须诚实失败，绝不假音频。**人话 vs 假指标**：自检 `cpu=/gpu=` 曾写成 `(x @ x.T).sum()` 被当性能证据；凡「像指标」的输出要么有量纲真测量，要么同 seed 双端比 `max|Δ|`；「没测出来」≠「测出来了」，后端空串前端原样保留、禁填默认值；非法数值落 0 不猜；带 quality/tier/mode/level 的字段先核前端语义。

- **外部选型参考 `docs/_reports/2026-11-19-无界工作台工作流与模型参考清单.md`**（无界工作台 v0.24.3，2026-11-19 整理，只参考不接入）：H3 系列权重在 ModelScope 有 Comfy-Org/MiniMax-H3 重打包（**MiniMax H3 Community License，条款未读**；旧记「minimax_h3 无开放权重」指官方渠道，社区重打包≠官方开放）；YuE2 CC-BY-NC-4.0、4x-UltraSharp/AnimeSharp NC-SA ⇒ 商用排除；GPL 节点（ComfyUI/KJNodes/Goohaitools/hyperflow/Idol）只走 HTTP 不随包；TE_MAN/TE-Speed/SelfLift 授权链不完整不随包；优先池 Apache/BSD/MIT（Qwen3.5 GGUF、SeedVR2、RealESRGAN、Idol 权重、Florence-2 PromptGen）。

- 🔴 **RIFE v4.9 神经补帧已接线但权重须自取**（`neural/rife_engine.py`+`rife_net.py`+`video_interpolate_job.py`，MIT 署名 vendor）：`rife49.pth` 放 `thirdparty/models/`（或 env `SHIGUANG_RIFE_PATH/DIR`），**绝不自动下载**；缺失⇒`ok:false`+guidance 诚实提示，运行时异常⇒降级光流 `degraded=True`。许可证据+资源地址见 `docs/现行技术文档.md §40.30`，实现见 §40.31。
- 🔴 **四项优化权重全自取 + guidance 单一真源**（2026-11-20 T1–T5，§40.32）：realesrgan/lama/SD15-inpaint/Lightning-LoRA/depth-small 均 env+`thirdparty/models` 自取，绝不自动下载（`tool_weights.py` 登记）。**H3 条件放行用户已确认**：UI 常驻署名 "MiniMax H3"（`gateway_scene3d.H3_ATTRIBUTION`），地域中国大陆/营收≤2000万美元用户自担，输出禁训他模；副本 `license/third_party/MINIMAX-H3-Community-License.txt` 尾部 ~1KB 截断（**再分发前从权威 HF URL 补全**），NOTICE 第 3 条传导 5 条件；网关默认关。

### 打包 / 门禁 / 提交 / 沙箱
- 🔴 **打包细节 `topics/packaging.md`**：① 目录扫描型加载的 `app/plugins`、`app/skills`、`app/core/video_processing` **必须进 `build_release.SYNC_APP_SUBPKGS`**（进 PYZ 等于没进，缺了**静默返回 0**）；② 整目录拷包必须排 `.git`（只读 pack ⇒ `PermissionError [WinError 5]`）；③ `opentimelineio`/`mediapipe` 在冻结进程加载即崩；④ **NSIS 装不下**（makensis 32 位 ~1.8GB 上限，6.35GB ⇒ 无 Setup.exe）；`.nsi` 无 BOM ⇒ 中文乱码且退出码 0。
- 🔴 **CRT 必须随包**（2026-11-19 干净机弹「找不到 MSVCP140.dll」实测）：PyInstaller 不收系统 VC++ redist 的 CRT，构建机有 redist ⇒ 自检全过但干净机启动即弹窗。`build_release.ensure_vc_runtime()` 把 msvcp140/_1/_2、vcruntime140/_1、concrt140 从 System32 补到 **exe 根 + `_internal` 双份**（app-local，loader 优先搜 exe 目录），接线在补包后、自检前；契约测试钉死（`test_installer_contract.py` 21/21）。2026-11-20 重建版起目标机无需另装 redist。
- 🔴 **Inno 缺 `[Languages]` = 英文向导**（编译不报错、装完才发现；2026-11-21 实测）：`installer.iss`:48-53 必须显式 `Name: "chinesesimplified"; MessagesFile: "{#ROOT_DIR}\scripts\ChineseSimplified.isl"`；isl 为官方 6.5.0+ 翻译（LanguageID=$0804）**随仓库携带**（出包机 Inno Languages 目录实测无中文），契约 `test_inno_wizard_language_is_chinese` 钉死（26/26）。只配一种语言 ⇒ 不弹语言选择框，卸载器跟随中文。🔴 同 AppId 冒烟安装会覆盖本机真实安装的卸载注册表 ⇒ 测前 reg export 快照、测后 reg import 恢复（本轮快照 C:\SGSetup\reg_snapshot_lang.reg）。
- 🔴 **Inno 安装器/卸载器启动方式**（2026-11-22 实测）：GUI 子系统 ⇒ PS `&` 不等待（后续验证跑在安装前）；python `subprocess.run` 破坏二阶段 /SL5 句柄握手 ⇒ exit1 无日志；**必须 `Start-Process -Wait -PassThru`** 取 ExitCode。🔴 **主窗口无框自绘标题栏** ⇒ EnumWindows/GetWindowText 取不到「拾光剪影」标题；GUI 验活 = 进程存活 + **截屏**（CopyFromScreen）双判。🔴 **Lite `[Files]` 禁带 createallsubdirs**（为被排除 runtime\* 建空目录 ⇒ ensure_runtime_path 只判 isdir 假报 AI 可用；全量行保留）。🔴 **冻结引导器忽略 PYTHONIOENCODING**：GBK emoji print 崩在 MainWindow 前 = 双击静默退出根因；根 main_qt6.py:10-19 代码 reconfigure(utf-8, errors=replace)；冻结入口 = 根 main_qt6.py（非 app/main_qt6.py）。
- **Trae 沙箱写权限口径（2026-11-22，与下条 WorkBuddy Bash 口径不同，别混）**：python 子进程写文件仅限工作区（TEMP / C:\SGSetup 均 PermissionError，`dangerouslyDisableSandbox` 不改变该限制）；PS cmdlet 与 Start-Process 起的安装器/应用可写 C 盘 ⇒ 冒烟 stdout 用 `Start-Process -RedirectStandardOutput` 到 TEMP。
- 🔴 **稳定性门禁豁免逐行 + 必写理由**（`# stability-gate: allow-print（理由）` / `allow-swallow（理由）`）；合规只有 CLI stdout、结构性正常分支两类；**能真改就别豁免**，禁 `--update` 把违规写进基线。`run_all_checks.py` **不含**稳定性门禁 ⇒ 另跑 `scripts/stability_gate.py`。
- 🔴 **静态门禁全绿 ≠ 运行时没崩** ⇒ 自绘控件交付标准 = 真机启动 + paintEvent 真跑；**哈希 ≠ 不变量**（新不变量须 AST 断言 + 反例验证）；**门禁项本身也可能是摆设**。
- 🔴 **`--selftest` 的 stdout 是文本报告（非 JSON）**（2026-11-21 冒烟实测）：直接 `ConvertFrom-Json` 报「无效 JSON 基元」；结构化报告另写 `%TEMP%\shiguang_selftest.json`（`passed/total/warned/hard_failed/ok`），取判定读它。GUI 存活测试末尾 `taskkill /F /IM` 在 `/T` 已杀净后返 exit128（无匹配进程）属预期，非失败。
- 🔴 **禁 `git add -A`** ⇒ 精确 pathspec；`.cursor/` 需 `git add -f`；提交用原生 bash（`.sh` + `git commit -F`），永不裸 commit；版本号提交前最后一步写；`git status --porcelain --cached` 非法 ⇒ `git diff --cached --name-only`；提交后核 `git show --name-only HEAD`。🔴 **提交门禁不许绕过**（2026-11-13 误用 `--no-verify` 被体积守卫抓出两处超标）；体积守卫扫工作树，并行会话未提交改动也算。
- 🔴 **A/B 对照必须逐轮换序**（A/B/A/B 让内核恒定第二、吃降频，偏慢 3~5%）。`frozen_zones.json --update` 必须是最后一次动冻结文件之后；`precommit_gates.sh` 口径不一（ruff 按已暂存、冻结区按工作区全量）。`git stash push -- <path>` 会捎进暂存区 ⇒ pop 冲突，解法 `git checkout HEAD -- <冲突文件>`。
- **行尾**：画布 `src/*.ts(x)`、`docs/*.md`、`frozen_zones.json`、`memory/*` = LF；`app/` 多数 `.py`、`version.py`、`.mdc` = CRLF ⇒ 写入前判 `'\r\n' in raw`。ruff 用 `C:/Python314/python.exe -m ruff`；回归优先 `.venv312`；Node22 直调 `22.22.2-6/node.exe`；本机 locale=utf-8 ⇒ `open()` 必带 encoding。
- **远程** origin=`git@github.com:1949King/wang1.git`（私有）；filter-repo 剥 3 个 >100MB 后强推，**本地 main 仍是旧历史**；2026-11-12 实测 GitHub 不可达（SSH 22 refused / 代理 `127.0.0.1:7897` 无监听）⇒ 别把「推不上去」误判成凭据问题，处方 `memory/2026-11-12.md`。
- **沙箱**：模拟鼠标点击打不进去（`mouse_event` 无效），GUI 只能让用户点；截图用 PIL `PrintWindow(hwnd, mem, 2)`；起进程只能用 python `subprocess`（`Start-Process`/`cmd start`/`.NET Process.Start` 全被拦）；tempfile 回退 cwd ⇒ 三入口钉 `.workbuddy/tmp`；🔴 该 tempdir 含中文（`d:\拾光剪影\.workbuddy\tmp`）⇒ `cv2.imread/imwrite` 静默失败，须 `np.fromfile+cv2.imdecode` / `cv2.imencode+tofile`；**Bash 偶发 `SandboxError(0xFFFFF826)`** ⇒ 换 `PowerShell` + `dangerouslyDisableSandbox: true`。
- 🔴 **三个「不报错就坏掉」高频形态**（`docs/现行技术文档.md §40.21`）：① **闭包读+写同一变量必须 `nonlocal`**（否则 `UnboundLocalError` 被 `except` 吞 ⇒ 任务 100% 失败、界面 100% 说成功）；② **dict 重复键静默覆盖**（F601 只看值不同那部分）；③ **未入库但被 import 的文件** ⇒ 只有本机跑得动，`git ls-files` 才是判据。⚠️ 修完先查**调用方是否为零**；改文本别用 ast 的 `col_offset`（UTF-16 偏移遇 emoji 写坏文件）；**测试触到 `render_manager` 必须 stub**（真实现 import `cpp_engine` 让 pytest access violation 硬崩）。
- 🔴 **`editor_agent_panel_mixin.py` 规模棘轮已顶格**（基线 2270 / 容差 30）⇒ Agent 面板新逻辑一律放 `editor_agent_runtime_mixin.py`（运行时/编排）或 `editor_agent_dock_mixin.py`（线程与设置辅助）；`editor_module.py`（9.7k 行）同样禁止加行。2026-11-18 多轮闭环即按此落位。
- 🔴 **`AgentLoop` 此前是「已建未接」**（`app/` 内零调用点，2026-11-18 核验）⇒ 桌面面板已于当日接入（`EditorAgentLoopWorker` + `_AgentLoopToolBridge` 主线程往返）；判断 Agent 能力「有没有」不能只看 core 有没有模块，要看 UI 是否真调用。


## 四、团队协作现状（2026-11-12 复核，画布 0.3.52）
> 细节全在 `topics/team-collab.md`。**路线别改**：Figma 之外不做实时共编；视频项目强耦合 ⇒ CRDT 是负资产，「锁 + 冲突检测 + 服务端 diff」正确。
- 🔴 **三个致命空洞已全补（旧记忆作废）**：`role` 三级 + `_need()` 守卫（`POST /team/join` 曾可伪造 owner，编辑权只来自配对码）；批注落 `comment` 表不产生 rev；presence 靠 `member.last_seen` + 90 秒窗口 + 12 秒心跳。
- **仍存隐患**：版本全量快照膨胀、`claim` TTL 600 无续约、`diff` 只比结构不比素材。

## 五、收尾纪律（用户要求）
每完成一个任务立刻更新：① `docs/现行技术文档.md`（问题→根因→修复→验证，§40.x）；② `memory/YYYY-MM-DD.md`；③ 有长期价值的坑写进本文件。标准：下个会话只读文档即可复现结论、不用问人。

## 六、主题只有一套机制（2026-11-27 加，血泪：4.47.0 设置页「浅底浅字」）

- 🔴 **主题只由 `ThemeManager.apply_theme` 驱动**：它应用全局 QSS + repolish 后，回调各顶层窗口的 `refresh_module_themes(theme)` → 各模块 `set_theme(theme)`。任何切换入口（标题栏按钮 / 设置页下拉框 / 按时间切换 / 画布设置页）一律只调 `apply_theme`，**不要**自己 `setProperty("theme", …)`、不要绕过它改内联样式。
- 🔴 **`set_theme` = 纯视图刷新**：只负责把自己（含子控件）的内联样式画成指定主题。禁止在里面发主题事件、写持久化、决定主题状态。带内联样式的新控件 ⇒ 在自己类里重写 `set_theme`。
- **懒加载模块的坑**：模块创建于全局主题之后，新控件没有 `theme` 属性 ⇒ 在 `set_theme` 里调 `ThemeManager._apply_theme_property(self, theme)` 补（别裸 setProperty：只写属性不 repolish 等于没换）。
- **回调顺序**：`ThemeManager` 先落定 `_current_theme/_theme_preference` 再回调，否则回调方读到旧偏好。
- **内联颜色映射必须逐声明、可逆**（`SettingsModule._map_declarations`）：整段子串替换会污染（`#333333` 既是文字色又是边框键），切回深色回不去。
- **旧记忆修正**：原先写「内联 setStyleSheet = 主题盲区，须回 set_theme()」——现在 `set_theme` 会由 ThemeManager 统一回调，不必再手动逐个调用；但**没重写 `set_theme` 的带内联样式控件仍是盲区**（未审计）。
- 回归测试：`tests/unit/test_theme_single_mechanism.py`（对比度 ≥4.5 + 深浅往返样式一致）。详见 `docs/现行技术文档.md` §40.36。

## 七、推 GitHub 与门禁（2026-11-28 血泪）
- 🔴 **推送必须走 443**：本机网络 SSH 22 被拒。本仓库已设 `core.sshCommand = ssh -o HostName=ssh.github.com -p 443`，换机器 / 重新 clone 要重设。
- 🔴 **GitHub 单文件上限 100MB**：历史里曾有发布版 zip（743MB）、素材 mp4（723MB×8）、`avfilter-11.dll`（104MB），导致 main 345 个提交一直推不上去（GH001）。已用 `git filter-repo --strip-blobs-bigger-than 99M` 重写全部历史并 `--force-with-lease`。**新克隆缺 `app/core/video_processing/cpp_engine/avfilter-11.dll`，须手动补**（本机副本在 `.workbuddy/tmp/keep_big/`）。素材视频、安装包、zip 一律不进库。
- 🔴 **改目录名必须 grep 门禁脚本里的路径字面量**：画布包 `libtv`→`canvas-core` 后 `scripts/precommit_gates.sh` 的暂存过滤仍指旧路径 ⇒ 前端三卡点静默跳过数月，一修路径就暴露超限。当前基线 fnOver300=15 / cycloOver60=8 / dupNames=10（用户 2026-11-28 拍板，原因见脚本行内注释）；脚本按「到下一个函数起点」估长度，会误报，调线前先量真实行数。
- 远端 `main` 原是 1 个无祖先的整仓快照（2026-10-24）；别再往那个方向「合并」，本地历史才是真的。
- **沙箱联网**：沙箱内直连 github 被拒，凡 `git fetch/push`、`gh`、pip 都用 `Start-Process -Wait -PassThru` 起进程并把输出重定向到文件再读；pip 用清华源（默认源挂起无输出）。`Start-Process -RedirectStandardInput` 不能用 `NUL`，给一个空文件。
- **gh 登录**：设备码方式 `gh auth login --web`；用户浏览器是 **Edge** 不是 Chrome；`type_text` 在 Edge 上会因抢不到前台失败，用 `set_value` 逐格填验证码可行；「授权」按钮那一步必须让用户确认。
- **安装包冒烟**：真实安装的卸载项在 **HKLM** 不是 HKCU；测前 `reg export` 测后 `reg import`。用户自己开的两个「拾光剪影」进程绝不能杀，只杀测试实例 PID。
- 🔴 **仓库改公开前必须先扫全部历史**：`API Keys.env`（真实 DASHSCOPE key）自首提交入库，2026-09-22 只「停止跟踪」没清历史，2026-11-28 仓库转公开后暴露。已用 `git filter-repo --force --invert-paths --path "API Keys.env"` 清除并强推。扫描命令：`git grep -I -n -E '<密钥正则>' (git rev-list --all)`（提交多时分批）。真正止损是作废 key。
- `git filter-repo` 跑完会**移除 origin 远端配置**：之后要 `git remote add origin …` 再 `fetch`，用 `--force-with-lease=main:<远端当前提交>` 推送；`core.sshCommand`（443）是本地配置，会保留。
- 🔴 **3D 动作轨迹（`riggedHumanoid.ts` 的 `MOTION_*`）写关键帧时头必须反向抵消躯干**：头是 spine 子节点，世界俯仰 ≈ `abdomenX+spineX+headX`、侧倾 ≈ `abdomenZ+spineZ+headZ`；顺着写就是「脖子带头乱晃」。该文件在冻结区 `stage3d-core` 且受体积守卫（只改数值、不加行）。回归测试 `riggedHumanoidMotion.test.ts`。🔴 **改 3D 动作必须在真模型上量**（加载 bodykun.glb + `applyPoseToGLBResolved` 等价变换，量头部朝向 / 手的位置）：2026-12-03 一修只验关节数值，用户看了说「还是不对」；且「头强行掰平」「靠上臂内旋摆手」两种修法观感都不自然。校准：右臂 `rShoulderZ` ≈ -110° + 肘 80° 时手在头部高度。
- **只改前端时给已安装软件打补丁，不用重新出包**：安装版从 `C:\Program Files\拾光剪影\_internal\vendor\shiguang-canvas\dist` 直接读画布界面。做法：确认软件没在运行 → 把该文件夹原地改名备份（不删）→ 拷入新的 `vendor\shiguang-canvas\dist` → 用 `canvas_runtime.dist_integrity_problem(路径)` 校验返回 `None`。程序本体（Python）改了才必须重新出包。2026-12-03 实操通过，旧文件留在 `dist.bak_20261203`。

## 八、2026-12-13 补齐清单审计的持久结论
- 🔴 **后端普遍超前前端 1~2 个版本**：`/host/canvas-cache`（`canvas_node_cache.py` 指纹已沿上游传播）、
  `/host/asset-node`（`gen_task_registry` 血缘完整）、`AssetMaster`（`asset_master.py` 四类母版）、
  `module_scheduler`（P0–P4 优先级 DAG）、`audio_processor` ducking —— 全部「后端有、前端零调用」。
  ⇒ 评估工作量时先查有没有已实现的后端能力，别急着重写。
- 🔴 **冻结区 + 规模顶格决定落点**：`CanvasShell.tsx` 3281/3281、`store.ts` 2544/2544（一行都不能加）、
  `App.tsx` 1972/2000、`editor_module.py` 8759（禁加行）⇒ 新逻辑必须新建文件，
  需要改冻结文件时必须先拿到「解冻 <zone-id>」授权。
- 🔴 **别把 `module_scheduler.py` 接进生成链**：它是模块级 DAG，与「一次生成任务」不同层，
  接错会产生两套优先级。生成侧要加优先级就改 `canvas_gen_jobs.py`。
- 17 项补齐清单与排期见 `docs/现行技术文档.md` §40.44（2026-12-13）。

## 九、状态机与解冻（2026-12-13）
- 9 态状态机真源在 `canvas-core/src/nodeStatus.ts`（纯函数，19 单测）；`NodeStatus` 类型 = `NodeRunStatus | "generating"`
  （generating 是历史值，读取用 `fromLegacyStatus` 归一）。新增状态时 `nodes.tsx` 的 `STATUS_LABELS` 是穷举 Record，
  **漏一个 tsc 直接报错** —— 这是故意的护栏。
- 🔴 **`frozen_zone_guard.py --update` 是全量重写**：重锁那一刻所有冻结文件的当前状态都会入库，
  包含其他会话未提交的改动（本次就锁进了 `novice/*` 三文件）。若撞上并行会话，必须在 commit message 与
  技术文档里写明是哪几个文件、当时谁在改。
- 取消生成必须落 `cancelled`，不得折叠成 `idle`（可追溯底线）。

## 十、跨线契约变更纪律（2026-12-13）
- 改 `LINK_KEYS` = 改**跨线字段集合** ⇒ `GLUE_SCHEMA_VERSION` 必须 +1，并在 `docs/现行技术文档.md`
  写一行 `GLUE_SCHEMA_VERSION = N`（守卫会用正则核对登记值）。
- 两个守卫 `_verify/check_glue_contract.py` / `check_clip_lineage.py` 都是**从常量推导**同值与版本，
  正常情况下**不需要改守卫**；若守卫要手改，说明出现了第二份真源。
- 契约版本不符时 `validate_canvas_payload` 只给 **WARN**（不是 ERROR）⇒ 老载荷不会被拒，
  但也意味着**没人会被自动提醒**，升版本必须在文档里写清兼容策略。
- 数值型身份字段（如 `shot_number`）落 clip 必须是 int；脏值一律丢弃，**绝不落 0 冒充「第 0 镜」**。

## 十一、轨道状态（2026-12-13）
- 轨道状态的**唯一逻辑入口**是 `app/modules/lego/timeline_track_state.py`；`timeline_widget._tracks` 只是内存容器。
- 拦截片段编辑要落在 **editor_module 的 4 个修改入口**（trim 提交 / 按 ID 删 / 切分 / 多选删除），
  **不要**指望 `track["locked"]` 自己生效 —— 它历史上只被轨道拖拽排序消费。
- 轨道状态进工程用白名单 `TRACK_PERSIST_KEYS`，读回**只改字段、不新建/不删除轨道**，坏项逐项跳过。
- 静音/独奏的「不该出声」判定用 `muted_track_indices()`；导出侧还没接线（导出收集器目前只看轨道类型）。

## 十二、GPU 独占（2026-12-13）
- `app/core/gpu_gate.py` 是进程级单飞闸，**默认关闭**（`SG_GPU_EXCLUSIVE=1` 才生效）；关闭时全 no-op。
- 独占开启后拿不到锁**必须诚实失败**（返回 ok=False + 原因），绝不静默等 5 分钟。
- `local_video_infer.generate_video_local` 只是**壳**，真实现叫 `_generate_video_local_impl`；
  改生成逻辑改 impl，别在壳里加业务。
- 未做真机 A/B 前**不要**把 `SG_GPU_EXCLUSIVE` 设成默认 1 —— 串行化可能把并行的图片生成一起堵住。

## 十三、生成队列（2026-12-13）
- `canvas_gen_jobs._QUEUE` 是 **PriorityQueue**，元素固定为 `(-priority, seq, job_id)`；
  停机哨兵是 `(-10**9, -1, "")` —— **不要**再往队列里塞 `None`（堆比较会直接抛 TypeError）。
- 同优先级靠 `itertools.count()` 的 seq 保证 FIFO；改排序逻辑时别引入新的比较键，否则稳定性没了。
- 优先级由调用方给（`submit(priority=)` / HTTP body `priority`），内核**不猜**意图；脏值夹取到 [-1000,1000]。
- 🔴 **按 kind 的并发配额本轮刻意没做**：当前是「每个 worker 自己从队列取」，
  在 worker 内部等配额会把线程占死、反而降吞吐；要做必须先拆「调度器 + 执行池」。

## 十四、任务中心（2026-12-13）
- 画布侧任务中心 = `taskCenter.ts`（纯函数）+ `TaskCenterPanel.tsx`（浮动面板）+ `taskCenter.css`；
  挂载点在 App.tsx 兄弟位置（CanvasShell 冻结，不能往里塞）。
- `listGenerationJobs()` 一直存在但零消费 —— 判断「某能力有没有 UI」不能只 grep 后端，要 grep 前端调用点。
- 面板三条不编造：进度只认上游真值、耗时 0 显示空、**队列读不到要明说失败**（不能显示空列表假装没任务）。

## 十五、部分暂存（hunk 级提交）的硬规矩（2026-12-13 血泪）
- 🔴 **`git apply --cached` 返回 0 不等于 hunk 真的进去了**：同文件被多人修改时会出现**静默丢弃**。
  本次实测：`canvas_gen_jobs.py` 的 `_QUEUE` 定义块没进 index，但 `_SEQ`/`_STOP` 的**使用处**进去了，
  ⇒ 提交出去的模块一 `submit()` 就 `NameError`，而 `--stat` 显示"40 insertions"看不出问题。
- 🔴 **hunk 级部分暂存后，必须对「index 版本」做运行期自检**：
  `git show :path > tmp` → importlib 加载 → 跑最小真实路径（不是只看语法）。
  Python 的 `ast.parse` 只能证明语法对，**证明不了名字齐全**。
- 🔴 提交门禁（19 道）**不做 import 级自检**，所以「门禁全绿」不代表模块能跑。
  改动核心模块（队列/调度/任务表）后，必须自己跑一次最小运行路径。
- 文件正被别的会话修改时的优先顺序：① 等对方提交；② 只改自己能独占的文件；
  ③ 部分暂存（最后手段，且必须带运行期自检；`-U0` 补丁容易错位，优先 `-U3`）。
- 修复手法（不改工作区）：`git show HEAD:path` → 改文本 → `git hash-object -w --stdin` →
  `git update-index --cacheinfo 100644,<sha>,<path>`。

## 十六、3D 导演台模型库（2026-12-18）
- 3D 导演台模型库 = `vendor/packages/canvas-core/src/stage3dModelLibrary.tsx`（新文件，不在冻结区）：40 个程序化 Three.js 模型、零外部 GLB/网络；含用户点名的基础矩形 `cube/cuboid/plane/panel/beam/column_square`，目录稳定 id 见 `MODEL_CATALOG`，后端对应 `app/core/ai/stage3d_model_catalog.py::MODEL_CATALOG_ROWS`，**改目录必须两边同步**（`test_stage3d_model_library.py` 校验 id/分类/尺寸/名称）。
- `Stage3D.tsx` 是冻结区，本次因用户直接要求改 3D 导演台而**有限解冻仅接线**：`StageActor.kind` 增 `"model"` + `modelId?`；`makeProp(kind,color,modelId)` 分派 `makeLibraryModel`；模型随 actors 持久化；模型 scale 0.1–6、人模仍 0.35–2.2；行数顶格 **4653/4653**（基线 4623+30），以后再加逻辑必须先抽新模块/删空行，不能直接塞 Stage3D。改完 `frozen_zone_guard.py --update` 重锁 121 项（漂移仅 Stage3D.tsx）。
- AI 通道不走冻结 `store.ts`：`stage3dModelLibrary.tsx` 内 `requestStage3dModelScene` + `setStage3dModelHandler` 队列；3D 台未挂载先排队、打开自动消费；`clear:true` 只清 `kind==="model"`，绝不动人模/机位/旧几何体；`pos` 米、`rot` 绕 Y **度**、`scale 0.1–6`、每次 ≤160，未知模型逐条报错。
- Agent 动作 `stage3dModelScene`（safe/canvas_write/免费）登记在 `agent_action_registry._CANVAS_ACTION_ROWS`；prompt 由 `agent_policy.canvas_tools_prompt_block` 附上紧凑 40 模型目录；`AgentPanel.tsx` case 调 `requestStage3dModelScene`。能力名自动派生 `canvas.stage3d_model_scene`。
- 模型库只做白模预演/构图，没有碰撞/布尔/GLB 导入；不要把它宣传成完整 Blender。新测试：vitest 13 项 + Python 5 项；全量 vitest 946 passed，tsc 37=基线，canvas build 通过。

## 十七、SceneSpec v0.1 与场景双向通道（2026-12-18）
- 中立场景协议 = `vendor/packages/canvas-core/src/sceneSpec.ts`（v0.1）：`SceneSpec` 实体 `assetId` 命名 `model:<id>` / `humanoid:<variant>:<hairStyle>` / `prop:<legacy>`；基础矩形 `size:[w,h,d]`（0.05–30m）。**写入必须先 `normalizeSceneSpec`；有 errors 整包不改**。
- `stageStateToSceneSpec` ↔ `sceneSpecToStageState`；`diffSceneSpec(before, after)` 只发变化实体；`applyScenePatch(base, patch, expectedRevision)` 原子应用并 revision+1，冲突返回 `REVISION_CONFLICT`；`stage3dSceneIO.tsx` 模块队列 `requestStage3dSceneExport / ExportPatch / Apply`，3D 未挂载 apply 排队（内存，刷新丢）、export 明确失败。
- `Stage3D` 接线走 `useStage3dSceneIO`（保存基线快照、apply 时 pushUndo+写 setters）；`staleProp` 判定必须包含 `userData.kind/modelId/dimsKey/color`，否则 patch 改尺寸/改色/换模型不会重建 Three 对象。
- `makeProp` 旧几何已抽到 `stage3dPropFactory.ts`，Stage3D 4590/4653（上限）；以后新增接线先看行数，不要再往 Stage3D 塞大块逻辑。本次有限解冻仅接线，已重锁 121 项。
- Agent 动作：`stage3dSceneExport` / `stage3dSceneExportPatch`（read/免费）、`stage3dSceneApply`（safe/canvas_write/免费，scene|patch + expectedRevision + dry_run）。`stage3dModelScene` 保留但只追加/清模型库实例，不等同整场景替换。
- 未做：actor.route 未入 SceneSpec；envEquirect 不替换；碰撞仅 warning。SceneSpec v0.1 是后续 Code2Video 适配器/资产包/版本记忆的共同契约，改动必须升版本并更新 `test_stage3d_model_library.py`/前端测试。
- 真实界面点击验收（2026-12-19 通过）：`app/temp/_ui_verify_6_inproc.py` 单进程（线程静态服务指向 `vendor/shiguang-canvas/dist` + Playwright 无头），25 项全 PASS、EXIT=0；截图 `app/temp/_ui_3d_{initial,library,applied,swapped,final}.png`。**验收必踩三坑**：① 首屏 `ComplianceGate`（`.sg-cg-mask`）挡点击 → 先滚 `.sg-cg-body` 到底再点 `.sg-cg-foot button.primary`；② 模型库标题被 CSS `text-transform: uppercase` 成 `BLENDER`，断言别写 `Blender`；③ 应用场景后等 ~1s 再截图（rAF 同步前拍到旧材质，会误判 color 未生效）。console `ERR_CONNECTION_REFUSED` 是独立验证未起 18765 桥，不算失败。detached 子进程/后台任务会被会话沙箱与会话重启杀掉 → 静态服务必须内嵌单进程。

## 十八、SceneSpec JSON 代码适配器 + 代码成片节点场景模式（2026-12-18）
- `vendor/packages/canvas-core/src/sceneCodeAdapter.ts`：JSON-first 适配器（`extractJsonCandidates` / `parseSceneCodeInput` / `looksLikeSceneSpec` / `sceneSpecToCanonicalCode` / `summarizeSceneForHuman`）。只接受 SceneSpec JSON（代码围栏/裸 JSON/说明文字夹带），**不执行 JS**；遇到 JS/TS 代码块只提示。
- 现有 `codeVideoNode.tsx`（非冻结）已扩展示场景模式：按钮「🧭 应用到 3D 场景」调 `requestStage3dSceneApply({scene: parsed.spec, source:"code2video"})`；按钮「↙ 读取 3D 场景」调 `requestStage3dSceneExport` 写回节点 textarea。不新增 node kind，避免动冻结的 store.ts/nodes.tsx/node-factory/CanvasShell/NodePalette/registerBuiltinNodes。
- T1.2 任意 Three.js/JS 沙箱仍**未做**，需先定威胁模型并复用 code_video 的 security/render_worker 隔离；不要把当前 JSON 适配器说成安全 JS 沙箱。
- 验证：新增 `sceneCodeAdapter.test.ts` 7 passed；全量 vitest 970 passed / 85 files；tsc 37=基线；pnpm build 通过；质量棘轮与 size/frozen 守卫均过。

## 十九、资产元数据 + 角色稳定 assetId + 换资产（T1.5，2026-12-18）
- 角色投递 `stage3dCast.castActorFromCharacter` 现在写 `assetId="character:<id>"`（无 id 才退回 `humanoid:<variant>:<hairStyle>`）；`sceneSpec.assetIdForActor` 优先保留 actor.assetId；`parseAssetId("character:...")` 返回 `{kind:"actor",characterId}`；同一 variant/hairStyle 的不同角色靠 character id 区分，patch 才能只命中目标。
- `stage3dModelLibrary.getModelAssetManifest(modelId)`：`assetId=model:<id>`、version 默认 1.0.0、slots 默认 ["color"]、anchor ground、license builtin-procedural、parametric（基础矩形）。`MODEL_ASSET_VERSION` 真源在此；SceneSpec 模型实体带 `assetVersion`，默认 1.0.0，非法格式 warning 回退默认。
- `normalizeSceneSpec(...,{knownCharacterIds})`：传入已知角色表时未知 character 报 `UNKNOWN_CHARACTER`；`stage3dSceneIO` 自动取 store.characters（空表=只做结构校验，离线可用）。
- 换资产：`Stage3D.swapLibraryModel` 保留位置/旋转/缩放（基础矩形之间保留 dims；非基础矩形清 dims），模型库面板由 `selectedModel`/`onSwap` 显示「换资产：当前选中…」模式；`staleProp` 触发重建。仅 kind=model 支持。
- 本次改到冻结的 Stage3D.tsx / stage3dCast.tsx / stage3dCast.test.ts，按用户 T1.5 要求有限解冻并重锁 121 locks；Stage3D 4619/4653。测试：vitest 974 passed / 85 files；tsc 37=基线；build 成功。
