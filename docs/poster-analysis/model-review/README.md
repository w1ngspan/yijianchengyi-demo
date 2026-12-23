# C 单页海报文案处理与复验

分支 `fix/model-poster-content`，基线 `127af0036b0fd1b1e68211d04da4688205258138`，被测代码提交 `fc7a0ab232039c181e8494250e2fb090d719e3f3`。本报告与输出单独提交，未部署。

代码提交仅修改 `backend/app/providers/chat_completions.py` 与 `backend/tests/` 下的 `test_poster_labels.py`、`test_poster_brief.py`、`test_poster_summary.py`、`manual_poster_real.py`。沿用已有字段解析与原稿校验。未修改 Mock、多页、账号或前端。

## 本机真实复验

Apple M1、16 GB，Ollama `qwen3.5:2b-q4_K_M`，CPU 精简请求开启，单页与规划重试均为 0，关闭 Mock 回退。隔离数据库，单页不选模板、不指定风格。耗时含本机 API 和任务轮询，单次记录。五项均为 `real`，无错误码。输出见 [real.jsonl](real.jsonl)。

|输入|秒|结果|
|---|---:|---|
|无标签|8.12|秋日读书会，保留图书馆一楼交流区、11月4号5点14分，未虚构主办方|
|A|8.15|标题、副标题、三条要点与行动号召，未混入视觉或格式指令|
|B|9.10|正文与行动号召逐字保留|
|D|7.09|224 字精简为 42 字，保留 2027年5月12日14:00、科创楼201室、示例企业运营部、30元、王小明|
|六页|7.04|校园科学讲座，HTTP 200，6 页，时间、地点、主办方保留，待确认|

无标签输入为“请做一张秋日读书会海报。交流阅读经验。在图书馆一楼交流区。11月4号5点14分开始。” A、B、D 为 `docs/poster-analysis/samples/` 同名文件，六页输入为 `scripts/verify_2b_real.py` 的 COMPLETE。

四个单页重新读取后 rawText 逐字一致，均未自动确认，未选模板时为 needs_input。无标签样例的事实列表还包含规则提取的短地点“图书馆一楼”，展示地点完整。六页仅核验规划。

## 模拟与回退

- 修复前新增的 19 项请求与结果测试中 17 项失败。A 的用户消息包含设计要求，D 未选模板时正文被锁死。修复后 A 的序列化用户消息字符数从 1643 降至 1082（精简）、4998 降至 4364（常规）。字符数不代表 token 或速度。
- D 在仅解除锁定时曾被模型截断，触发 MODEL_OUTPUT_INVALID，原稿仍在。最终仅在请求中合并连续重复句，模型按原序摘取完整句子。只在正文超出所选模板或所有候选容量时启用，人工编辑字段不参与精简。已选模板的普通自由文案沿用既有润色规则。
- 模拟上游覆盖改名、漏金额、虚构、超量、未确定信息、联系方式、手工编辑、超时、权限拒绝、重开原稿及旧任务失效。关闭回退时超时和权限拒绝为 MODEL_UNAVAILABLE，非法精简提示人工核对或换模板。另用模拟超时开启回退，核对 analysisMode=mock 和显式回退提示。
- 专项 185 项通过，Ruff 与 Git 差异检查通过。本机缺少 Playwright 指定的 Chromium 1248，默认渲染失败。使用项目支持的 Chrome 无头模式重跑后端全套，632 项通过，耗时 232.95 秒，1 条 Starlette 测试客户端弃用警告。补丁已在基线副本试装并逐文件比对。

## 复现

在本 PR 分支的仓库根目录运行以下命令。使用 Python 3.12 和现有 Ollama 模型。

```bash
cd backend
uv run --frozen pytest -q -s tests/test_cpu_compact.py tests/test_provider_context.py tests/test_analysis_provider.py tests/test_analysis_fallback.py tests/test_poster*.py tests/test_studio.py::test_old_running_analysis_never_overwrites_new_draft tests/test_fact_preservation.py tests/test_cpu_compact_edges.py tests/test_fallback_policy.py
PYTHONPATH=.:../scripts uv run --frozen python tests/manual_poster_real.py
YCY_BROWSER_CHANNEL=chrome uv run --frozen pytest -q
```

## 边界

精简采用保守摘句，不能安全缩短时需人工处理。仅验证本机文字链路，未验公网、真实配图、风格分析、素材分类或浏览器人工采纳流程，不能据此关闭 M01。请 06 核对首次分析时“修改前”字段为空的情况，确保能从原文恢复。现有服务将分析建议写入未确认草稿并更新 revision，若要求采纳后才更新版本，需服务端与前端另行对齐。
