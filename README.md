# 职筛 JobSieve（JD Triage）

面向在香港读一年制硕士、同时关注香港 graduate programme 和内地校招的学生。输入 JD 正文、求职者画像和截止日，输出 `apply / confirm / reject` 三分类、原文证据、给 HR 的问题，并对可投或需确认岗位做截止日排序，导出 CSV/ICS。

规则优先，LLM 只补充模糊表述；任何 `reject` 必须有原文证据，LLM 不能单独判 `reject`。系统只做初筛，不替学生做最终投递决定。不做爬虫、OCR、数据库、向量库或多 agent 框架。

详细实验数字、标注修订归因和局限见 [result.md](result.md)。

## 1. 环境与安装

建议使用 Python 3.11：

```bash
git clone https://github.com/st2liang/FTEC5660-project.git
cd FTEC5660-project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py          # 在仓库根目录启动，界面主题读取 .streamlit/config.toml
```

主要依赖：pandas、PyYAML、Streamlit（≥1.36，已在 1.37 和 1.68 上验证）、Altair、httpx、PyMuPDF、pytest。

不设密钥也能用全部规则功能。要用“问职筛”和 LLM 复核，在仓库根目录新建 `.env`，写入自己的 `DEEPSEEK_API_KEY=...`；该文件已被 `.gitignore` 排除，**每人用自己的密钥，不要提交或转发**。

## 2. 运行界面

```bash
streamlit run app.py
```

首次打开先填“我的画像”（香港身份、是否需要签证担保、粤语水平、学位证书年份），只存在本机 `data/profile.json`，不发给模型。之后的使用流程：

界面默认英文（答辩与海报使用英文），右上角按钮可切换为中文，问职筛的回答语言随之切换（写给 HR 的邮件始终用英文）；文档沿用中文，下表括号内为英文界面上的页面名。结论三类在界面上显示为 Apply（可投）/ Check first（需确认）/ Not eligible（不符合）。

| 页面 | 用户做什么 |
|---|---|
| 添加岗位（Add a job） | 粘贴职位描述（或上传带文字层的 PDF），马上看到结论：原文中高亮依据，红色 = 不符合你的条件，黄色 = 写得不清楚需确认；附可以问 HR 的问题。确认后加入“我的岗位”。没有现成岗位时可一键导入一组项目采集的真实 JobsDB 示例 |
| 我的岗位（My jobs） | 每个岗位一行结论，按可投 / 需确认 / 不符合 / 已投递筛选；点开看原文依据和 HR 问题，可标记已投递、改判（必须写理由，系统保留原结论）或移除 |
| 投递日程（Schedule） | 不符合的岗位不进日程；写明截止日的按日期，滚动招聘按“加入后 N 天内、每天最多 M 份”排出建议投递日；逐日清单，可直接标记已投递，可导出 ICS 到日历 |
| 问职筛（Ask JobSieve，右下角浮窗） | 每个产品页面右下角有一个小机器人，点开是对话小窗口。用自然语言问自己的岗位：“这周先投哪几个”“为什么这个不符合”“帮我给 HR 写封确认邮件”“这个我投了”。助手通过工具读取岗位和日程，回答上方会标出它调用了哪些工具；不能改判结论。标记已投递后背后的页面立即更新。需要 API key |
| 我的画像（My profile） | 修改后对全部岗位重新判定，并提示多少个结论变了 |

侧边栏“Backstage (for walkthrough) · Data & evaluation”不属于用户流程，用于答辩讲解：50 条真实岗位里三类门槛的出现频率（人工标注 vs 系统识别）、四个画像下的结论对比、与人工标注的离线评测（误杀率、应拒召回、混淆矩阵、不一致岗位、与最初基线对比）、20 条压力测试（简繁/中英混写、含糊“中文”、前后矛盾、提示注入、PDF 断行等），以及 LLM 抽取的每一步（规则扫描 → 模型抽取 → 核验引用 → 带错误重试 → 合并）。没有 API key 时“抽取过程”用预先写好的模型回答回放，规则、核验、重试和合并仍是真实代码在跑。

PDF 仅抽取文字层，扫描件会报错，请改为粘贴正文。用户的岗位、投递状态和改判写入本地 `data/jobs.csv`，画像写入 `data/profile.json`，两者都被 `.gitignore` 排除，不属于实验数据；删掉这两个文件即恢复首次使用状态。

没有 API key 时自动使用纯规则模式，侧边栏显示 “Rules-only mode”，问职筛浮窗提示需要设置密钥。

## 3. 默认画像与 LLM 配置

默认画像定义在 `rules.yaml`：

```yaml
residency: non_permanent
cantonese: limited
mandarin: fluent
graduation_year: 2027
needs_sponsorship: true
```

离线复现不需要任何密钥。可选的真实 LLM 模式使用 OpenAI 兼容接口，默认 DeepSeek：

```bash
export DEEPSEEK_API_KEY=sk-...
export TRIAGE_BASE_URL=https://api.deepseek.com/v1  # 可选
export TRIAGE_MODEL=deepseek-chat                   # 可选，默认 deepseek-chat
```

### LLM 在系统里的两种用法

1. **自我纠错的抽取循环**（`extract.llm_extract`）：模型给出 L/E/G 代码和原文引用 → 代码校验 + 引用逐字比对 + 引用相关性（证据句必须含该代码对应的关键词，见 `rules.yaml` 的 `llm_evidence_terms`，例如“粤语必须”的证据里必须出现粤语）→ 不通过时把具体错误（“这句不在原文里”“这句不支持该代码”“代码不在允许列表”“不是合法 JSON”）发回模型重写，最多 2 次 → 仍无法核验、且可能构成门槛的维度降为“需确认”并附 HR 问题。已核验的维度在后续轮次只补不覆盖。模型仍然无权单独判“不符合”。每一步写入 `trace`，后台“抽取过程”逐步展示。
2. **问职筛对话助手**（`assistant.py`）：OpenAI 兼容的函数调用循环，工具为 `list_jobs / get_job / plan_days / hr_email_brief / mark_applied`，每轮最多 6 次模型调用。结论只能来自规则层和用户改判；画像不发给模型，岗位正文会发送。

两者都可以注入假的模型函数，`tests/test_extract.py` 与 `tests/test_assistant.py` 不联网即可测试循环逻辑。

### 规则层的输入防护

- 写给 AI / 筛选工具的指令行（如 “ignore all previous instructions…”“[System: …]”）整行不参与规则匹配，也不发给模型，界面上划掉并标注“已忽略”。
- PDF 断词（`per-\nmanent`）先合并再匹配；录入时同样合并，原文高亮才能对上。
- 同一岗位既写“不提供担保”又写“可以担保”时判需确认，不判不符合。

仓库根目录的 `.env`（已被 `.gitignore` 排除）会在启动时自动读取，已有的环境变量优先。也可以手动由 shell 加载：

```bash
set -a
source .env
set +a
```

**不要分享或提交 `.env`、API key 或含密钥的终端记录。** 真实 LLM 调用需要网络和额度；即使 `temperature=0`，也不承诺跨时间逐字一致，因此仓库保留了本次运行的结果 CSV 快照。

## 4. 复现离线评测

在 `jd-triage` 目录执行：

```bash
python -m pytest tests -q
python eval.py --jobs data/jobs.dev10.csv --labels data/labels.dev10.csv --offline --repeat 5
python eval.py --jobs data/jobs.analysis30.csv --labels data/labels.analysis30.csv --offline --repeat 5
python eval.py --jobs data/jobs.final10.csv --labels data/labels.final10.csv --offline --repeat 5
```

当前版本应通过 73 个测试（含 20 条压力测试和用假模型跑的 LLM 循环测试）；纯规则模式重复 5 次的字段代码与结论一致率应为 100%。关键结果应为：

| 数据集 | 岗位级一致率 | 误杀率 | 应拒召回 |
|---|---:|---:|---:|
| dev10（仅开发回归） | 100.0% | 0.0% | 100.0% |
| analysis30 | 73.3% | 0.0%（0/19） | 54.5%（6/11） |
| final10 | 80.0% | 12.5%（1/8） | 50.0%（1/2） |

耗时随机器变化，不要求与快照完全相同。可用 `--dump` 重新生成逐条结果，例如：

```bash
python eval.py --jobs data/jobs.analysis30.csv --labels data/labels.analysis30.csv --offline --dump results/analysis30_rules.csv
python eval.py --jobs data/jobs.final10.csv --labels data/labels.final10.csv --offline --dump results/final10_rules.csv
```

### 可选：复现真实 LLM 对照

确认已配置密钥后执行；以下命令会实际调用 API：

```bash
python eval.py --jobs data/jobs.analysis30.csv --labels data/labels.analysis30.csv --dump results/analysis30_rules_llm.csv
python eval.py --jobs data/jobs.final10.csv --labels data/labels.final10.csv --dump results/final10_rules_llm.csv
```

## 5. 数据集与用途

| jobs / labels | 有效样本 | 用途与限制 |
|---|---:|---|
| `jobs.dev10.csv` / `labels.dev10.csv` | 10 | 开发集，参与过词表调整；100% 一致率只表示回归通过，不能作为泛化结果 |
| `jobs.analysis30.csv` / `labels.analysis30.csv` | 30 | 真实 JD 错误分析集，参与过规则修复和 4 条标注修订；不是完全未触碰的留出集 |
| `jobs.final10.csv` / `labels.final10.csv` | 10 | 从原文件中提取 `job-031` 至 `job-040`；用于最终小样本检查，未做标注修订，不能据此宣称统计显著 |
| `label_revisions.csv` | 4 条记录 | 分析集的标注修订审计日志，不是独立评测集 |

原始“50 条”文件只有上述 10 条有正文和对应标注，其余 40 行不参与评测。原始文件、修订前备份、合成样例和中间结果都保留在 `archive/`，复现当前结果不需要它们。

### jobs 格式

| 列 | 说明 |
|---|---|
| `id` | 与 labels 对齐的唯一编号 |
| `keyword` | 采集/整理时使用的来源关键词 |
| `company`, `title`, `url` | 岗位元数据，原样保留 |
| `raw_text` | JD 正文全文，是规则和 LLM 的输入 |
| `deadline` | 人工确认的截止日；缺失为 `not stated` |
| `crawled_at` | 整理日期 |

### labels 格式

必需列为 `id, L_code, E_code, G_code`；分析集另含 `L_evidence, E_evidence, G_evidence, notes`，用于证据回溯和 `LX` 多码还原。部分其他文件使用 `note` 列保留备注。

- `L0/E0/G0` 或空值表示该维度未提及。
- 人工标注的 `LC+` 在系统内归一化为 `LCP`。
- 分析集的 `LX` 表示多个语言代码并存，真实代码从 `notes + L_evidence` 还原。

## 6. 评测口径

`eval.py` 输出：

1. L/E/G 字段级准确率，空值也参与比较；L 对 `LX` 使用“系统代码是否属于人工代码集合”的判断。
2. 岗位级三分类一致率。
3. `confirm` 占比。
4. **误杀率**：人工结论不是 `reject`、系统却判 `reject` 的比例，是第一指标。
5. 应拒召回：人工结论为 `reject`、系统也判 `reject` 的比例。
6. 中位耗时；`--repeat N` 额外报告多次运行的结论稳定性。

注意：`label_verdict()` 当前使用静态代码集合映射人工结论，并未完整复用线上 persona 条件判定。因此当前数字只适用于上述默认画像，不能直接外推到粤语流利、不需要担保等其他画像。

## 7. 目录与结果快照

```text
app.py                 Streamlit 入口：页面导航
views/                 产品页面（我的岗位 / 添加岗位 / 投递日程 / 我的画像）+ 后台 backstage.py
ui.py                  产品页面共用组件：判定缓存、岗位详情
store.py               本地存储：画像、我的岗位、投递状态与改判
demo.py                展示辅助：样例语料、画像预设、证据高亮（不含判定逻辑）
.streamlit/config.toml 界面主题
rules.yaml             L/E/G 词表、过滤标记和默认 persona
rules.py               规则匹配、否定/优先/豁免处理、注入行剔除、矛盾检测、证据与字段判定
extract.py             LLM 自我纠错抽取循环、证据校验、规则与 LLM 合并、步骤 trace
assistant.py           问职筛：函数调用循环与工具实现
chat_widget.py         问职筛浮窗界面（右下角机器人 + 对话小窗口）
i18n.py                界面语言切换（English / 中文）
assets/                logo、图标、浮窗形象（SVG）
plan.py                截止日解析、两类排期（截止日 / 滚动招聘建议日）、每日上限、冲突检测、ICS 导出
eval.py                离线/LLM 评测、逐条 CSV、重复运行一致性
requirements.txt       Python 依赖
tests/                 规则、排期、LLM 循环、助手、压力测试
data/                  三组规范数据 + 标注修订日志 + stress20.csv 压力测试集
results/               当前基线和最终结果快照
archive/               本地历史归档，不是复现必需文件
result.md              结果、归因与局限
```

保留的结果快照：

| 文件 | 内容 |
|---|---|
| `results/analysis30_baseline_rules.csv` | 30 条最初修复前的规则基线 |
| `results/analysis30_rules.csv` | 30 条当前规则结果 |
| `results/analysis30_rules_llm.csv` | 30 条当前规则 + 真实 LLM 结果 |
| `results/final10_rules.csv` | 10 条当前规则结果 |
| `results/final10_rules_llm.csv` | 10 条当前规则 + 真实 LLM 结果 |
| `results/*_rules_llm_loop.csv` | 加入自我纠错循环（含引用相关性检查）后的真实 LLM 结果 |

## 8. 已知边界

- 系统每个字段最多输出一个代码，尤其无法完整表示多语言并存；L 字段结果是当前单值 schema 的表现，不应解释为完整的语言理解能力。
- analysis30 已参与错误分析，final10 也只有 10 条；这些结果不是大规模泛化或统计显著性证据。
- 截止日只做存在性判断、格式解析和排序；不推断正文中未写明的日期。滚动招聘岗位的“建议投递日”是按录入日和每日上限排出的计划，不是招聘方的截止日。
- 画像、投递状态和人工改判只保存在本机文件，不做账号和多设备同步。
- 不抓取 JobsDB/LinkedIn，不处理扫描件，不做网申代投。
- 压力测试集是团队自己写的 20 条，用来防回归，不代表真实岗位上的准确率；首次运行 14/20，修复记录见后台“压力测试”页。
- `results/*_rules_llm.csv` 是加入自我纠错循环之前的 LLM 快照，`results/*_rules_llm_loop.csv` 是加入后的快照（2026-12-06）。LLM 路径在 analysis30 上仍低于纯规则（60.0% vs 73.3%），详见 result.md 6.2。
- 问职筛会把岗位正文发给模型服务商；不要粘贴含个人信息的内容。


