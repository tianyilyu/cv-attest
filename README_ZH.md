# cv-attest（简体中文）

[![CI](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml/badge.svg)](https://github.com/tianyilyu/cv-attest/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](pyproject.toml)

**[English](README.md) | [简体中文](README_ZH.md)**

**锚定简历原件、自带口径门禁、保存后强制回读校验的官网简历同步与预投递辅助引擎。**

绝大多数自动填表工具都在做“AI 自由改写 + 盲填表单”，却忽略了国内大厂网申系统（飞书招聘、MokaHR、Element UI、Fusion Design、Brick UI）最致命的工程问题：
1. **口径悄悄漂移**：衍生文案把 `50+` 改写成 `50余`，甚至把 `Contributor` 越界吹成 `主导` / `一作`；
2. **前端假写入与“解析并覆盖”陷阱**：React 受控框不触发事件冒泡导致保存无效；上传 PDF 后误点 `解析并覆盖` / `是，覆盖掉` / `解析填充并覆盖` 清空精修时间线甚至删掉身份证与城市；
3. **只写不验与盲目提交**：表单表面填进去了，重载查看页却仍是旧附件；或不同厂的“单流程锁”被误触提交锁死。

**`cv-attest` 的三条硬原则：**
- **不加东西（`lint`）**：用 SHA-256 锁定 `resume.tex` 与原 PDF，由确定性门禁自动拦截无源数字、禁用越界词和字数超限；
- **不丢东西（`sync`）**：通过本地持久化浏览器驱动受控表单并显式隔离危险覆盖按钮；
- **有证据（`readback` & `apply`）**：保存后强制重载查看页逐项回读验证；岗位投递（`apply`）强制停在提交前人工确认门，观察到真实回执才记为 `submitted`。

---

## 架构设计：引擎与私有工作区双仓库解耦

`cv-attest` 仓库本身**零个人隐私**。任何人 clone 之后，运行 `cv-attest init` 即可在本地生成完全属于自己的私有工作区（例如 `my_job_search/`），保存简历指针、事实配置、脱敏账号提示与投递台账：

```mermaid
flowchart LR
  A["权威简历原件<br/>(resume.tex + PDF, SHA-256)"] --> B["facts.yaml + 口径门禁<br/>(cv-attest lint)"]
  B --> C["指纹锁定填写包<br/>(cv-attest packet)"]
  D["ATS 站点适配器<br/>(builtin_adapters/*.yaml)"] --> E["更新差异计划<br/>(cv-attest plan)"]
  C --> E
  E --> F["Playwright 执行器<br/>(人工登录 & 保存门禁)"]
  F --> G["重载查看页<br/>(自动化回读断言)"]
  C --> H["预投递填表门禁<br/>(cv-attest apply)"]
  I["岗位与投递台账<br/>(data/*.json)"] --> J["离线静态看板<br/>(cv-attest dashboard)"]
```

```text
你的个人目录/
├── cv-attest/          # 本开源引擎（MIT，零个人隐私数据）
└── my_job_search/      # 运行 `cv-attest init` 生成的私有工作区（private/ 已配置 gitignore）
    ├── profile/        # resume_source.json (SHA-256)、facts.yaml、preferences.json、apply_answers.yaml
    ├── data/           # opportunities.json、company_sources.json、applications.json、portal_maintenance.json
    ├── portal_adapters/# 可覆盖或扩展的本地站点适配器
    └── private/        # 本机生成填写包、脱敏账号提示与持久化浏览器配置（永不入库）
```

---

## 其他人 Clone 后的完整本地使用流程

### 第一步：安装 `cv-attest`

```bash
git clone https://github.com/tianyilyu/cv-attest.git
cd cv-attest
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/playwright install chromium
```

### 第二步：一键初始化个人私有工作区

将个人求职数据放在 `cv-attest` 之外的独立目录中：

```bash
.venv/bin/cv-attest init ../my_job_search
cd ../my_job_search
```

### 第三步：接入你自己的简历与事实约束

1. 计算你的权威 PDF（及可选的 `resume.tex`）SHA-256 指纹并填入 `profile/resume_source.json`：
   ```bash
   shasum -a 256 /path/to/your_cv.pdf /path/to/your_resume.tex
   ```
2. 编辑 `profile/facts.yaml`：填写教育、实习/工作多版本描述（如针对腾讯 1000 字限制的短版与全量版）以及禁用红线词（`global_forbidden_phrases`）。
3. 编辑 `profile/preferences.json`（毕业届次、城市偏好、实习时长约束）与 `profile/apply_answers.yaml`（到岗日、内推码等网申常见回答）。

### 第四步：校验、生成计划、同步与跟踪

```bash
# 1. 运行指纹校验 + 数字溯源 + 红线词 + 站点字数预算门禁
/path/to/cv-attest/.venv/bin/cv-attest --workspace . lint

# 2. 生成锁定源指纹的私有填写包 private/portal_packet.json
/path/to/cv-attest/.venv/bin/cv-attest --workspace . packet

# 3. 零联网预览指定官网的字段级同步计划
/path/to/cv-attest/.venv/bin/cv-attest --workspace . plan bytedance_campus

# 4. 启动本地持久化浏览器：人工登录 -> 自动填表避险 -> 人工确认保存 -> 重载回读验收
/path/to/cv-attest/.venv/bin/cv-attest --workspace . sync bytedance_campus

# 5. 辅助填写具体岗位申请表（默认停在提交前人工确认门，不自动提交）
/path/to/cv-attest/.venv/bin/cv-attest --workspace . apply deepseek \
  --job-url "https://app.mokahr.com/social-recruitment/high-flyer/140576#/job/<uuid>" \
  --job-id "<uuid>"

# 6. 校验岗位台账（保留 Moka #/job/<uuid> 片段）并生成离线看板 dashboard.html
/path/to/cv-attest/.venv/bin/cv-attest --workspace . dashboard
```

---

## 已实测沉淀的官网适配器矩阵

| 招聘门户 / ATS 体系 | 适配器 ID | 状态 | 实测关键坑点与约束 |
|---|---|---|---|
| 字节跳动校园招聘（飞书 ATSX） | `bytedance_campus` | `readback_verified` | `#formily-item-internship_list`、React 受控框、屏蔽 `[data-test="parseResume"]`、无独立技能栏 |
| 腾讯校园招聘（自研 Element UI） | `tencent_campus` | `readback_verified` | 实习描述硬上限 `1000` 字、补充信息 `500` 字、日期精确到 `YYYY-MM-DD`、全局单流程锁、屏蔽 `解析并填写` |
| MiniMax 校园招聘（飞书 ATSX） | `minimax_campus` | `readback_verified` | 独立飞书租户、登录默认 `+852` 区号、无自评/技能栏、屏蔽 `[data-test="parseResume"]` |
| 阿里巴巴校园招聘（Fusion Design） | `alibaba_campus` | `readback_verified` | 拒绝弹窗 `是，覆盖掉`、硕士必填 `* 实验室` 与 `* 导师`、分板块 `保存` |
| 百度校园招聘（Brick UI） | `baidu_campus` | `readback_verified` | 屏蔽 `.tip-btn__w2mhX`（`解析填充并覆盖`）、实习生简历须填 `工作经历*` 与 `项目经验*` |
| DeepSeek（MokaHR） | `deepseek` | `selectors_verified` | 实核无独立“我的简历”中心，仅在岗位投递流程中填写；保留 `#/job/<uuid>` |
| 小红书招聘（自研） | `xiaohongshu` | `selectors_verified` | 实核无独立“我的简历”中心，仅在岗位投递流程中填写 |
| MokaHR 通用模板 | `mokahr_template` | `unverified` | 保留 `#/job/<uuid>` 片段与 AntD 日期控件提示的通用模板 |

贡献新站点适配器请参见 [docs/ADAPTERS.md](docs/ADAPTERS.md)。

---

## 隐私与安全保障

- **零凭据存储**：密码、短信验证码、Cookie 与 Token 绝不写入任何仓库文件；`private/browser_profile/` 与 `private/accounts.json`（仅脱敏账号提示）严格受 `.gitignore` 保护。
- **源指纹强锁定（Fail-Closed）**：一旦原 PDF 或 `resume.tex` 发生变更，`lint`、`packet`、`plan`、`sync`、`apply` 均会拒绝运行，直到你核对更新 `facts.yaml` 与 `resume_source.json`。
- **禁止未授权提交**：`cv-attest apply` 默认在点击提交前停机并仅记录 `draft`，只有人工确认放行且捕获到真实回执才记为 `submitted`。
- **离线看板隔离**：`cv-attest dashboard` 永不读取 `private/`，并对内嵌 JSON 做安全转义。

## 测试范围与真实性说明

```bash
.venv/bin/pytest -v
```

- **自动化测试（CI）**：覆盖指纹锁定、LaTeX 文本剥离、数字/红线/日期/`field_bank` 一致性门禁、`cv-attest init` 脚手架、`cv-attest apply` 提交前人工门禁，以及基于 **本地 Mock ATS HTML 表单** 的 Playwright 多段实习写入、覆盖弹窗避险与回读端到端测试。
- **真实官网验证说明**：内置适配器（`builtin_adapters/*.yaml`）中的选择器、字数上限（如 `1000` / `500` / `3000`）与覆盖弹窗控件均经过真实已登录浏览器会话实测与回读确认；在真实官网使用 `cv-attest sync` 时，请保持人工登录与保存前复核门禁。

## 开源许可

MIT
