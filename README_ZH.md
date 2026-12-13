# cv-attest

[English](README.md) · [简体中文](README_ZH.md) · [适配器指南](docs/ADAPTERS.md) · [参与贡献](CONTRIBUTING.md)

[![CI](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml/badge.svg)](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB)
[![MIT 许可证](https://img.shields.io/badge/license-MIT-287745)](LICENSE)

**让多家招聘官网上的简历与自己审核过的版本保持一致。** cv-attest 会检查简历源文件，列出每个字段准备填写的内容，填好受支持的表单，并在保存后重新加载页面，核对网站实际保留的内容。工具基于 Python 和 Playwright 在本地运行，无需模型或 API 密钥。

自检和填写计划都可以离线完成。简历、申请答案、截图和投递记录保存在独立的私有工作区。11 个内置适配器均默认关闭岗位申请操作。

```mermaid
flowchart LR
    A[私有简历和事实] --> B[离线自检]
    B --> C[逐字段填写计划]
    C --> D[检查表单并填写]
    D --> E[确认保存]
    E --> F[重新加载并核对]
    D --> G[复核申请预览]
    G --> H[确认投递]
    H --> I[核对回执并记录尝试]
```

## 先离线试用

需要 Python 3.10 或更高版本。在仓库根目录运行以下命令，适用于 macOS 和 Linux。请在仓库之外选择一个新目录作为私有工作区。

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e .
WS=../career_workspace
cv-attest init "$WS"
cv-attest --workspace "$WS" validate
cv-attest --workspace "$WS" doctor
```

`validate` 检查示例偏好和岗位台账。**第一次运行 `doctor` 预计返回退出码 1**，因为模板中的简历路径仍是占位符。它会报告简历来源问题、适配器状态、岗位数量、待核实回执和投递开关，不打印个人履历，也不写入工作区。`playwright_installed` 只表示能否找到 Python 包，无法判断浏览器能否启动。

1. 在 `profile/resume_source.json` 填入 `pdf_path` 和对应的 `sha256`。路径可以相对于工作区。使用 TeX 时一并填写 `tex_path` 和 `tex_sha256`，否则删掉这两个键。macOS 可运行 `shasum -a 256 path/to/resume.pdf` 查看文件摘要。
2. 把 `profile/facts.yaml` 的示例替换成自己核实过的经历和不同长度的文案。检查日期、联系方式、求职偏好和 `profile/apply_answers.yaml` 里的申请答案。
3. 重新自检。若文件摘要不一致，先确认简历版本并逐项核对事实，再决定是否更新摘要。工具不会自动接受变更。

```bash
cv-attest --workspace "$WS" doctor
cv-attest --workspace "$WS" lint
cv-attest --workspace "$WS" plan bytedance_campus
```

`lint` 检查日期、数字依据、禁用措辞和字数限制。`plan` 把选用的文案、长度、警告和错误写入 `private/<portal_id>_update_plan.json`。请在打开浏览器之前检查计划。某些超长文案在通用检查里只会触发警告，但会阻止对应网站的 `sync`。可在私有适配器里选用有事实依据的短版。

### 其他离线命令

| 接在 `cv-attest --workspace "$WS"` 后的命令 | 用途 |
| --- | --- |
| `packet` | 将已校验的填写数据写入 `private/portal_packet.json`。 |
| `leads path/to/search.json` | 预览本地 [job_radar](https://github.com/lijiaqi-AI-Product-Manager/job_radar) 导出，不改动台账。 |
| `dashboard` | 校验跟踪记录，生成私有 HTML 看板。 |

`leads` 读取带 `results` 数组的 JSON 对象，每条需要 `company`、`title` 和 HTTPS `url`。预览保留快照时间和过期标记，提示与台账完全相同的网址，只折叠完全一致的记录。所有线索都标为 `third_party_lead` / `unverified`。多个岗位可能共用招聘入口，请在官网核对职位和官方岗位 ID。

## 内置适配器

状态来自[公开 YAML 文件](adapters/)。`readback_verified` 代表曾完成保存后回读。账号、招聘批次或网站改版都可能改变表单，实际使用前请核对当前页面。

| 使用范围 | 记录状态 | 适配器 ID |
| --- | --- | --- |
| 简历维护 · 字节跳动、MiniMax、腾讯、阿里巴巴 | `readback_verified` | `bytedance_campus`, `minimax_campus`, `tencent_campus`, `alibaba_campus` |
| 简历维护 · 百度、美团、商汤、小米 | `readback_verified` | `baidu_campus`, `meituan_campus`, `sensetime_campus`, `xiaomi_campus` |
| 只读 · DeepSeek、小红书 | `selectors_verified` | `deepseek`, `xiaohongshu` |
| MokaHR 起始模板 | `unverified` | `mokahr_template` |

## 填写前先看表单

安装浏览器扩展依赖。交互模式默认启动本机 Chrome，等待你自行登录。无界面测试使用 Playwright 安装的 Chromium。

```bash
python -m pip install -e '.[browser]'
python -m playwright install chromium
```

下面使用虚构网址。请替换为你确认可信且有权使用的简历**编辑页**链接。等表单加载完整后再确认探测。

```bash
cv-attest --workspace "$WS" inspect example_profile \
  --url 'https://jobs.example.invalid/profile/edit' --mode sync
cv-attest --workspace "$WS" adapter generate example_profile \
  --schema "$WS/private/forms/example_profile.json"
cv-attest --workspace "$WS" adapter validate example_profile \
  --schema "$WS/private/forms/example_profile.json" --strict
```

生成的草稿位于 `portal_adapters/`，状态为 `unverified`。请按[适配器指南](docs/ADAPTERS.md)检查字段映射、保存按钮、危险操作和回读规则。已有私有适配器时，可用 `--out` 指定一个新文件，比较两版差异。

- 新生成的同步适配器会记住表单结构，检测到变化就停止。默认策略为 `auto` 的旧适配器在首次成功保存并通过回读后才建立私有基线。遇到变化时，重新探测并对照新旧表单，核实后再接受新指纹。
- 不同岗位的申请问题会变动，所以新生成的申请适配器遇到结构变化会警告。单个控件的选择器匹配多处时，工具会停止该操作。多段经历按明确的序号填写。

> [!WARNING]
> `sync` 和 `apply` 会在上传前再次核对 PDF。填写过程就可能上传附件或触发网站自动保存。拒绝最终确认无法撤回已发送的数据。请妥善保管填写计划、探测结果、截图、浏览器配置和命令输出。详见[隐私与问题报告](SECURITY.md)。

### 保存官网简历

审核适配器后，运行 `cv-attest --workspace "$WS" sync example_profile`。必填项失败会阻止保存。默认交互流程会在点击保存前征求确认。只有执行了保存并通过已配置的回读检查，结果才会是 `verified`。`incomplete` 和 `blocked` 都不能证明保存成功。主动拒绝保存且无错误时，命令也可能返回 0。无界面模式未指定 `--auto-save` 时返回 1。

### 准备岗位申请

用 `--mode apply` 探测官方岗位链接，为申请流程生成**独立的私有适配器**。保留网址中的 `#/job/<id>` 片段。逐项检查问题、附件、提交按钮和回执选择器。开始填写需要 `scope: maintenance_and_apply`、`application_actions_enabled: true` 和 `apply` 配置。

```bash
cv-attest --workspace "$WS" apply example_apply \
  --job-url 'https://jobs.example.invalid/#/job/synthetic-job' \
  --job-id synthetic-job --program routine
```

**升级提醒**　最终提交需要在 `profile/preferences.json` 里显式设置 JSON 布尔值 `"application_submission_enabled": true`。缺失、字符串和数字都不会启用提交。新工作区默认值为 `false`。

请核对截图、岗位 ID、简历摘要、已填字段和警告。点击提交前，程序会再次核对页面与表单状态、已加载的适配器、申请类型和 PDF。若有变化，请重新准备草稿。`--confirm-submit` 表示明确要求提交，会跳过交互提问。

`submitted` 需要新出现、可见且非空的回执。若结果是 `submission_unknown`，先到官网查询申请记录，再决定是否重试。`data/applications.json` 按公司和官方岗位 ID 记录每次尝试。已提交、结果待核实、面试和录用状态默认阻止重复投递。

## 开发与贡献

[贡献指南](CONTRIBUTING.md) 说明了离线测试和本地 Chromium 测试的运行方式。[适配器参考](docs/ADAPTERS.md) 包含控件与回读规则。[更新记录](CHANGELOG.md) 列出了兼容性变化。CI 只使用模拟招聘网站。
