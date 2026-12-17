# Universal Knowledge Platform (UKP)

[English](README.md) | **简体中文**

自托管 RAG（检索增强生成）工作台，支持知识生命周期治理与 MCP（Model Context Protocol，模型上下文协议）工具接入。

[![发布版本](https://img.shields.io/github/v/release/luyiming0610-cmyk/Universal-Knowledge-Platform)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/releases)
[![许可证](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![工程 CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/ci.yml)
[![容器 CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/container.yml/badge.svg?branch=main)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/container.yml)
[![模型基准测试](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/benchmark.yml/badge.svg?branch=main)](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/workflows/benchmark.yml)

**版本：**V1.2.0 — 提升检索可靠性，并公开基准实验依据。已发布的标签见 [Releases](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/releases)。Claim-level verification（声明级核验）尚未实现。

![V1.1.0 工作台（使用公开合成语料）](docs/screenshots/01-workbench.png)

*实际运行的 V1.1.0 工作台，使用隔离的演示知识库：20 篇合成文档、26 个已建立索引的分块。无需真实客户数据或 LLM 凭据。*

## 项目解决的问题

文档问答既需要精确查找标识符，也需要语义检索。用户还需要将检索得到的答案追溯到来源文本、审核提取出的知识，并管理文档变更带来的影响。

## 架构与设计方法

```mermaid
flowchart TD
    UI[Streamlit workbench] --> API[FastAPI]
    MCP[Read-only MCP tools] --> API
    API --> AUTH[Access policies and knowledge-base grants]
    AUTH --> R[Query-aware retrieval]
    R --> V[Dense vector search]
    R --> B[BM25 keyword search]
    V --> F[RRF and optional cross-encoder]
    B --> F
    F --> Q[Citation-checked Q&A]
    G --> W[Approved Wiki evidence]
    W --> F
    AUTH --> P[Scoped audit and privacy controls]
    P --> S
    V --> C[(ChromaDB)]
    AUTH --> G[Human-reviewed knowledge records]
    G --> S[(SQLite: revisions and dependencies)]
```

- **Query-Aware 混合检索与规则路由：**正则表达式识别标识符、电子邮件地址和较长数字，使其优先走关键词通道。短查询提高关键词权重，其他查询提高向量权重。稀疏关键词结果可触发一次有界的向量回退。Reciprocal Rank Fusion (RRF，倒数排名融合) 合并排名；Cross-Encoder（交叉编码器）重排为可选功能。这是规则驱动方案，并非学习型置信度模型。关键词通道使用 BM25（结合词频、逆文档频率 IDF 及文档长度归一化的相关性评分），语义通道使用 Dense Vector Retrieval（稠密向量检索）。界面与服务分别使用 Streamlit（Python 工作台框架）和 FastAPI（Python API 框架）；向量存储使用 ChromaDB（向量数据库）。
- **人工审核的知识生命周期管理：**知识记录关联来源，并提供人工审核、修订历史和依赖失效标记。已审核的 Wiki 证据在检索融合前映射回来源分块。
- **引用校验的 RAG 与 MCP：**生成过程受上下文约束，检查引用 ID；检索没有证据时拒答；面向外部应用提供限定权限的只读 MCP 工具。检索本身不需要生成式 LLM API。

## 外部评估 | V1.2.0

**MIRACL-zh 闭池基准：**240 条查询（120 条开发集 / 60 条验证集 / 60 条留出集）、55,129 个段落、五种生产检索模式，**1,200/1,200 条成功记录**，执行失败为零。共享候选池包含 train/dev 标注中的全部 15,243 个唯一文档 ID，以及固定抽样的 40,000 个背景段落，并经过去重。实验未调用生成式 LLM。

| 模式 | nDCG@10 | MRR@10 | Recall@100 | 平均耗时 ms | P95 ms |
|---|---:|---:|---:|---:|---:|
| Vector | 0.4673 | 0.4617 | 0.8917 | 285.49 | 299.22 |
| BM25 | 0.3072 | 0.3051 | 0.7691 | 31,605.49 | 32,049.58 |
| Hybrid RRF | 0.4509 | 0.4308 | 0.9589 | 31,673.96 | 32,222.35 |
| Hybrid + Rerank | 0.7470 | 0.7450 | 0.9589 | 35,757.00 | 36,892.23 |
| Query-Aware | 0.4499 | 0.4383 | 0.9497 | 31,817.61 | 32,435.58 |

nDCG@10（前 10 名归一化折损累计增益）衡量分级相关性的排序质量；MRR@10（前 10 名平均倒数排名）衡量首个相关结果的位置；Recall@100（前 100 名召回率）衡量相关文档覆盖。

![MIRACL-zh 检索质量对比](docs/screenshots/17-miracl-retrieval-quality.png)

![MIRACL-zh 预热查询 CPU 延迟](docs/screenshots/18-miracl-retrieval-latency.png)

![MIRACL-zh 检索质量与延迟权衡](docs/screenshots/19-miracl-quality-latency-tradeoff.png)

- **召回率与排名：**相对 Vector，Hybrid RRF 的 Recall@100 提高 +0.0672（配对 95% CI [+0.0327, +0.1028]）；nDCG@10 差值为 -0.0164，置信区间 [-0.0609, +0.0275] 跨越零。当前融合方案并非在前排结果上始终更好。
- **可选重排：**Hybrid + Rerank 的总体 nDCG@10 为 0.7470，留出集为 0.7572。相对 Hybrid RRF，平均端到端增量耗时为 4.083 s，并非单独测得的重排器耗时。重排保持按需启用。
- **已知瓶颈：**在这次 Windows CPU 运行中，BM25 平均耗时 31.6 s。词法过滤器在查询期间重新分词语料；下一版本计划在保持排名契约的前提下分析并优化此路径。实际运行时的路由分支计数未被记录。
- **实验边界：**留出集与其已标注文档共享候选池。一条成功的 BM25 查询返回 77 篇文档，而非 100 篇；结果列表按原样保留，没有补齐。这不是 MIRACL 官方全语料排行榜结果。单独的 393-query BM25 锚点仍未复现。本实验未测量最终答案正确性或声明级证据支持度。

**公开证据：**[归档与来源记录](benchmarks/results/v1.2.0-miracl-zh-p104r2/README.md) · [正式报告](benchmarks/results/v1.2.0-miracl-zh-p104r2/report.md) · [指标与置信区间](benchmarks/results/v1.2.0-miracl-zh-p104r2/metrics.json) · [全部 1,200 条排名](benchmarks/results/v1.2.0-miracl-zh-p104r2/per_case_results.jsonl) · [离线分析](benchmarks/results/v1.2.0-miracl-zh-p104r2/offline-analysis/report.md) · [复现说明与局限](docs/V1.2_EXTERNAL_BENCHMARK.md)。

```sh
python scripts/verify_miracl_publication.py
python scripts/plot_miracl_publication.py
```

两个命令仅处理已保存的公开结果，不需要推理或联网。历史冻结索引与私有运行环境不随仓库发布。延迟是在缓存预热、单进程条件下测得，受具体机器影响；已发布的排名与指标产物可以独立核验。


<details>
<summary>V1.1.0 历史内部评估（80 条合成问题）</summary>

## 可复现的内部评估

V1 的五问演示无法从其发布版本复现，因为语料未公开。V1.1.0 建立了独立的冻结内部基线：20 篇合成文档、26 个分块、80 条问题（40 条开发集 / 12 条验证集 / 28 条留出集），其中 13 条无法回答。检索质量计算排除这 13 条，延迟统计包含全部 80 条。语料与标签一起构建，没有独立盲审。所有模式检索同一语料。

**最终发布基准：**[`7d1dbcb`](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/commit/7d1dbcb967a4ea584b3059e3ad6e15a347a2c2f9)、[Linux CPU Model Benchmark #3](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49509613575)，锁定了 Python 依赖与模型修订版本。较早的 Windows 运行单独保留。本次 CI 实验没有运行生成式问答。

| 模式 | Recall@5 | 完整证据覆盖率@5 | MRR@5 | nDCG@5 | P95 ms |
|---|---:|---:|---:|---:|---:|
| Vector | 0.9627 | 0.9104 | 0.8368 | 0.8616 | 14.05 |
| BM25 | 0.9925 | 0.9851 | 0.9627 | 0.9652 | 10.76 |
| Hybrid RRF | 0.9925 | 0.9851 | 0.9403 | 0.9487 | 26.28 |
| Hybrid + Rerank | 1.0000 | 1.0000 | 0.9701 | 0.9736 | 1262.21 |
| Query-Aware | 0.9925 | 0.9851 | 0.9179 | 0.9326 | 33.49 |

![K=5 时的检索质量](docs/screenshots/14-retrieval-quality.png)

![对数刻度下的检索 P95 延迟](docs/screenshots/15-retrieval-latency.png)

### 工程权衡与失败分析

- **稀疏检索是强基线。**BM25 的 MRR@5（0.9627）高于 Hybrid RRF（0.9403）和 Query-Aware（0.9179）。相应的首位命中率（Hit@1）分别为 92.54%、88.06% 和 83.58%。合成语料包含大量标识符类产品规格与精确政策术语。一个可能的解释是，等权 RRF（k=60）引入了稠密通道候选，有时挤掉词法通道的首位结果。这只是推测，并非因果结论：V1.3 将使用开发集/验证集划分检验 RRF k、通道权重和候选数量，保留留出集。
- **质量与延迟的权衡。**Cross-Encoder 重排达到 100.00% Recall@5 与 100.00% 完整证据覆盖率@5，MRR@5 为 0.9701；其 P95 为 1262.21 ms，而 BM25 为 10.76 ms、Hybrid RRF 为 26.28 ms（约为后两者的 117 倍和 48 倍）。在留出集上，重排相对 BM25 或 Hybrid 未改善 MRR。应仅在需要其覆盖能力的查询或工作负载中按需启用 Cross-Encoder，而非普遍开启。

锁定环境的 Linux 实验和历史 Windows 实验复现了所报告的检索质量数值；延迟取决于机器，并且不包含索引构建或生成耗时。这些结果不支持“一律更优”或真实生产环境性能的主张。

### 拒答与引用的局限

历史 Windows 问答运行（`654533b`）使用同一冻结数据集和外部 LLM。留出集含 24 条可回答问题，仅有 4 条无法回答问题。下表是应用层拒答状态，不是答案的语义准确率。

| 模式 | 正确拒答（共 4 条） | 误拒答率（共 24 条） | 引用 ID 校验通过率 |
|---|---:|---:|---:|
| Vector | 1/4 (25%) | 0% | 100% |
| BM25 | 1/4 (25%) | 0% | 100% |
| Hybrid RRF | 1/4 (25%) | 0% | 100% |
| Hybrid + Rerank | 2/4 (50%) | 0% | 100% |
| Query-Aware | 0/4 (0%) | 0% | 100% |

![历史本地问答的正确拒答数量](docs/screenshots/16-refusal-evaluation.png)

有效的引用 ID 不代表来源在事实层面支持陈述。Query-Aware 对留出集的四条无法回答问题均未拒答；实验没有测量答案的语义准确率或无依据答案比例。V1.3 将在更多样的数据上研究证据充分性、声明级检查与校准。

**证据与复现：**[最终 CI 报告](benchmarks/results/v1.1.0-linux-ci/report.md) · [manifest](benchmarks/results/v1.1.0-linux-ci/manifest.json) · [指标与置信区间](benchmarks/results/v1.1.0-linux-ci/metrics.json) · [失败案例](benchmarks/results/v1.1.0-linux-ci/failed_cases.json) · [逐案例结果](benchmarks/results/v1.1.0-linux-ci/per_case_results.jsonl) · [模型锁定文件](benchmarks/model-lock.json) · [历史本地问答](benchmarks/results/p0-c-local/report.md) · [复现指南](benchmarks/README.md)。

```powershell
uv run --no-sync python scripts/reproduce_eval.py --suite all --model-lock benchmarks/model-lock.json
python scripts/plot_benchmark.py
```

绘图脚本读取两个已归档的 `metrics.json` 文件，不重新执行推理。检索复现命令使用真实模型，但不会启用付费的生成式问答。

</details>

## 工程验证

- V1.2 基线：归档前在本地通过 74 项回归测试与 7 项独立 P104 加固检查。此前 V1.1.0 发布版 CI 验证了 40 项回归测试。
- 已测试默认拒绝的路由策略、跨知识库限制与只读 MCP 限制、请求体大小限制、环检测和确定性排序。
- Docker 镜像构建、健康检查、容器重建后管理员账户持久化均已通过；这并非完整的灾难恢复测试。
- 在固定的模拟 Wiki fixture 中，批量证据查询保留了 10 条记录和 6 个映射分块，将 Collection 读取次数从 24 次降至 2 次（91.7%）。fixture 计时分别为 5.239 ms 与 5.373 ms；这不是实测的 ChromaDB 性能提升。
- 隐私数据清单、保留策略和显式离线清除流程见 [PRIVACY.md](docs/PRIVACY.md)。系统不会自动删除历史用户内容。

[Engineering CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49500454477) · [Container CI](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49500454442) · [Model Benchmark](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/actions/runs/49509613575) — 这些是历史 V1.1.0 发布依据，并非新的 V1.2 CI 运行。

## 当前局限

- 当前仅验证引用 ID；声明级核验计划在 V1.3 实现。有效的引用 ID 不能证明来源支持某项陈述。
- 规则路由与证据融合并非学习型置信度估计。即使查询无法回答，检索也可能返回不相关文本。
- 知识生命周期管理需要人工审核。SQLite 与 ChromaDB 不共享原子事务；故障情况下的索引一致性是后续工程重点。
- 系统是面向本地或自托管使用的单实例工程原型。尚无生产级安全审计，也未声称可泛化到完整语料。
- 如使用外部模型提供方，生成与知识提取会将配置的上下文发送给它。当前隐私控制及其局限见[数据清单、保留策略与离线清除说明](docs/PRIVACY.md)。

## 快速开始

需要 Python 3.12。首次使用 Embedding 模型需要下载，或者提供兼容的本地缓存。

```powershell
git clone --branch v1.2.0 https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform.git
cd Universal-Knowledge-Platform
python -m pip install uv==0.10.0
uv sync --locked
.\.venv\Scripts\Activate.ps1
python -m core.auth init-admin --username admin
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

项目不提供默认管理员密码。本地工作台运行在 `http://127.0.0.1:8501`，API 文档位于 `http://127.0.0.1:8000/docs`。使用 `status.ps1` 和 `stop.ps1` 查看与停止服务。Docker、持久化卷与离线备份说明见 [DEPLOYMENT.md](DEPLOYMENT.md)。

仅在需要生成能力时，才在进程环境中设置所配置的 LLM 提供方凭据。不要提交凭据、运行时数据库或私有知识文档。

## MCP 工具

先初始化管理员，再签发限定权限的服务凭据：

```powershell
python -m core.auth issue-service --username admin --knowledge-base default
```

启动服务前在环境中设置 `MCP_API_TOKEN`。MCP 工具为 `list_knowledge_bases` 和 `search_knowledge`。远程使用需要安全连接和适当的客户端配置。

## 测试

```powershell
python acceptance_v1_final.py
```

CI 测试应在隔离的 `UKP_DATA_DIR` 中运行，不要使用个人知识目录。准确命令及检查范围见工作流定义。离线回归测试集不等同于模型评估。

## 其他内置功能

项目还提供多格式文档导入、临时聊天附件、会话、人工审核的 Wiki、实体关系、版本历史、Knowledge Profiles、反馈、Obsidian 同步、后台任务以及离线备份与恢复。

<details>
<summary>V1.0 历史界面示例（不是 V1.1 基准证据）</summary>

[聊天与来源引用](docs/screenshots/04-intelligent-chat.png) · [知识图谱](docs/screenshots/06-knowledge-graph.png) · [知识治理](docs/screenshots/07-knowledge-governance.png)。

包含旧评估与 Docker 截图的完整原始截图集仍可在带版本标记的 [V1.0.0 tag](https://github.com/luyiming0610-cmyk/Universal-Knowledge-Platform/tree/v1.0.0/docs/screenshots) 中查看。这些历史截图不是当前性能或安全性的证据。

</details>

## 路线图

- **V1.1.0 — 已发布：**可复现评估、锁定依赖、CI、隐私与访问控制加固。
- **V1.2.0：**冻结的 MIRACL-zh 闭池检索基线、BM25 分页读取加固、离线指标与发布证据。全语料 BM25 锚点仍待完成。
- **V1.3 — 计划中：**检索可观测性与性能、受控的融合/路由消融实验、证据核验与拒答阈值评估。
- **V1.4 — 计划中：**自适应重排与候选深度、文档变更后的声明重新核验。
- **V2.0 — 计划中：**增量索引一致性、失效传播与故障恢复。

## 中文介绍

UKP 是支持知识生命周期治理与 MCP 工具接入的自托管 RAG 工作台。核心能力是基于查询特征的混合检索与规则路由、人工审核的知识版本与依赖管理、来源编号校验问答。V1.2 新增 55,129 段候选池、240 条 MIRACL 中文查询、五种检索策略的 1,200 条外部闭池实验记录；不是官方全语料排行榜。当前为单实例工程原型，引用检查只验证编号，不代表事实已经得到语义验证。

## 许可证

UKP 源代码采用 [Apache-2.0](LICENSE) 许可。外部模型和第三方软件包适用各自的许可证。另见 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [SECURITY.md](SECURITY.md)。
