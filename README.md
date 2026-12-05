# 职筛 JobSieve（JD Triage）

面向在香港读一年制硕士、同时关注香港 graduate programme 和内地校招的学生。输入 JD 正文、求职者画像和截止日，输出 `apply / confirm / reject` 三分类、原文证据、给 HR 的问题，并对可投或需确认岗位做截止日排序，导出 CSV/ICS。

规则优先，LLM 只补充模糊表述；任何 `reject` 必须有原文证据，LLM 不能单独判 `reject`。系统只做初筛，不替学生做最终投递决定。不做爬虫、OCR、数据库、向量库或多 agent 框架。

详细实验数字、标注修订归因和局限见 [result.md](result.md)。

## 1. 环境与安装

建议使用 Python 3.11：

```bash
cd jd-triage
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

主要依赖：pandas、PyYAML、Streamlit、httpx、PyMuPDF、pytest。

## 2. 运行界面

```bash
streamlit run app.py
```

使用流程：

1. **录入**：粘贴一条 JD，或上传带文字层的 PDF；截止日填 `YYYY-MM-DD`，缺失时填 `not stated`。
2. **判定**：结合侧边栏画像输出三分类、L/E/G 代码、原文证据和 HR 问题。
3. **排期与导出**：`reject` 不进入日程；有有效截止日的岗位按日期排序并标记同日冲突；缺截止日的岗位进入“待补截止日”；可下载 ICS/CSV。

PDF 仅抽取文字层，扫描件会报错，请改为粘贴正文。界面录入内容写入本地 `data/jobs.csv`，判定结果写入 `data/verdicts.json`；这两个运行文件已被 `.gitignore` 排除，不属于实验数据。

没有 API key 时自动使用纯规则模式，界面显示 `rules-only mode`。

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

如密钥保存在本地 `.env`，需先由 shell 加载，再启动程序：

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

当前版本应通过 21 个测试；纯规则模式重复 5 次的字段代码与结论一致率应为 100%。关键结果应为：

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
app.py                 Streamlit：录入 → 判定 → 排期 → 导出
rules.yaml             L/E/G 词表、过滤标记和默认 persona
rules.py               规则匹配、否定/优先/豁免处理、证据与字段判定
extract.py             LLM 抽取、证据校验、规则与 LLM 合并
plan.py                截止日解析、排序、冲突检测、ICS 导出
eval.py                离线/LLM 评测、逐条 CSV、重复运行一致性
requirements.txt       Python 依赖
tests/                 规则与排期单元测试
data/                  三组规范数据 + 标注修订日志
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

## 8. 已知边界

- 系统每个字段最多输出一个代码，尤其无法完整表示多语言并存；L 字段结果是当前单值 schema 的表现，不应解释为完整的语言理解能力。
- analysis30 已参与错误分析，final10 也只有 10 条；这些结果不是大规模泛化或统计显著性证据。
- 截止日只做存在性判断、格式解析和排序；不推断正文中未写明的日期，也未实现滚动招聘三桶排期。
- 画像保存在当前会话，不做画像落盘、投递状态跟踪或人工改判留痕。
- 不抓取 JobsDB/LinkedIn，不处理扫描件，不做网申代投。

## 9. 分享给组员

复现所需的是代码、`requirements.txt`、规范 `data/`、当前 `results/`、`README.md` 和 `result.md`。建议通过 Git 分享，或打包时排除 `.env`、`archive/`、缓存、虚拟环境及本地运行文件；`.gitignore` 已覆盖这些项目。
