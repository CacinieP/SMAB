# Small Model Agent Bench（SMAB）

> v0.2.0：支持 `--repeats`，将重复实验的均值、标准差和每次完整轨迹一起保存，避免把一次运行误读为稳定能力；新增 `smab probe`，先测量推理框架/端点实际支持的能力，再解释分数。
>
> English version: [README_EN.md](README_EN.md)。

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

一个面向 **0.3B–7B 小模型**的可执行工具调用测试套件。它不只检查 JSON 是否合法，而是测量模型在任务熵升高时，能力从哪里开始断裂。

[Gemma 4 E4B / E2B 测评与优化记录](docs/GEMMA4.md)：固定本地推理条件、原始重复轨迹、core 开发实验及冻结提示后的确认结果；与 Kaggle 和代码修复成绩分开报告。

[E4B 真实仓库修复对照](docs/E4B_REPOSITORY_REPAIR.md)：7 个 Flask/pytest 任务，同预算优化前后均通过 1/7；保留补丁与独立评分证据。

[E4B 思考开关对照](docs/E4B_THINKING.md)：固定原提示 A 和预算，3 道旧题关闭思考通过 1/3、开启通过 0/3；仅为当前本地配置的开发诊断，未做 LoRA。

> 核心假设：边界由 **歧义程度 × 动作空间 × 任务长度 × 分布偏移**共同决定。小模型适合做可验证的 agent 器官；是否能承担整个控制环，需要逐维度、逐 horizon 实测。

## 测什么

| 维度 | 关键问题 | 典型失败 |
|---|---|---|
| relevance | 现在该不该调用工具？缺参时是否先追问？ | 过度调用、猜参数 |
| selection | 相似工具中选哪个？ | 天气预报/历史气候混淆 |
| arguments | 参数抽取、类型和规范化是否正确？ | 日期、负数、ISO code 错误 |
| planning | 调用顺序及数据依赖是否正确？ | 未取得 ID 就执行下一步 |
| state tracking | 是否真正使用了工具返回值？ | 最终答案丢失状态码 |
| recovery | 超时、空结果、售罄后能否调整？ | 机械重试或直接放弃 |
| stopping | 成功或不可恢复错误后是否停下？ | 重复发信、重复取消 |

首批内置 28 个中英双语 episode，覆盖 core/OOD、0/1/2/3+ 预期调用长度、相似工具干扰、并行调用、缺参追问、瞬时和终止错误。工具全部由本地 fixture 模拟，运行 benchmark **不会产生真实副作用**。另有 13 个补充回归 episode（`datasets/minicpm47_extra.jsonl`：缺参追问、12h→24h 归一化、h3 依赖链、终止错误不重试、一次性副作用），用 `--dataset datasets/minicpm47_extra.jsonl` 选用。

这不是 BFCL 的替代品。BFCL 适合完整、标准化的 function-calling 横评；SMAB 更偏向小模型微调迭代：案例短小可改、执行环境确定、维度归因明确，并能直接测试 schema 扰动。设计参考了 [Berkeley Function Calling Leaderboard](https://github.com/ShishirPatil/gorilla/tree/main/berkeley-function-call-leaderboard) 对 simple、multiple、parallel、relevance、multi-turn/multi-step 与格式敏感性的拆分。

## 快速开始

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'

# 先校验数据集
smab validate

# 测原生 function calling（vLLM、SGLang、llama.cpp 等兼容接口）
smab run \
  --model your-model \
  --base-url http://127.0.0.1:8000/v1 \
  --tool-format native \
  --output runs/your-model-native.json \
  --report runs/your-model-native.md
```

如果接口需要密钥，默认从 `SMAB_API_KEY` 读取；可用 `--api-key-env` 改成别的环境变量名。密钥不会写入结果文件。

### 先探测推理框架，再解释分数

同一个权重，在不同框架、chat template、tool parser 和约束解码后端下，分数可以相差十几到几十个百分点。`smab probe` 对端点做 12 项能力检查（native tools、`tool_choice` 各档位、多轮 tool round-trip、并行调用、`json_object`，以及各家结构化输出方言），输出三态判定（ok / unsupported / error）和推荐的 SMAB 调用方式：

```bash
smab probe --model your-model --base-url http://127.0.0.1:8000/v1 \
  --output runs/probe.json --report runs/probe.md
```

方法论、受控实验协议和权威信息源（vLLM / SGLang / llama.cpp 文档、BFCL、τ-bench）见 [`docs/FRAMEWORK_ADAPTATION.md`](docs/FRAMEWORK_ADAPTATION.md)。

推荐命令只采用已检查的协议配置，不会把天气探测 schema 注入正式测评。约束方言的示例用于解释能力；正式 JSON 约束必须允许 SMAB 的 `tool_calls` / `final` 对象。鉴权、限流、服务故障或协议检查不确定时，报告会提示修复或重试。

### 没有原生 function calling token 的模型

`json` 模式会把工具 schema 写进 system prompt，并要求模型只输出下面两种对象之一：

```json
{"tool_calls":[{"name":"get_weather","arguments":{"city":"上海","date":"2026-09-06"}}]}
```

### 重复运行与可比结论（v0.2.0）

单次分数适合调试，不适合模型选型。对同一模型、协议、schema 和 seed，至少执行三次：

```bash
smab run \
  --model your-model \
  --base-url http://127.0.0.1:8000/v1 \
  --tool-format json \
  --schema-variant original \
  --temperature 0 \
  --repeats 3 \
  --output runs/your-model-json-r3.json \
  --report runs/your-model-json-r3.md
```

重复模式保存每次的完整调用轨迹，并报告 overall 与 perfect-case rate 的均值和总体标准差，同时给出 **pass^k**：对每个 case 的 `n` 次重复、`c` 次完整成功，计算 `C(c,k) / C(n,k)`，再对 case 取均值（`c < k` 时为 0）。这是 τ-bench 的有限样本无偏估计，衡量 k 次都成功的可靠性；`pass^1` 等于 perfect-case rate，k 最大为重复次数。保持 seed 不变，才能将变化归因于模型或服务端采样，而不是 schema 随机化。

```json
{"final":"上海当天最高 29°C。"}
```

运行：

```bash
smab run \
  --model your-sft-model \
  --base-url http://127.0.0.1:8000/v1 \
  --tool-format json \
  --output runs/your-model-json.json
```

服务端若支持 JSON Schema/grammar 约束，可以通过 `--extra-body` 传入对应采样参数；这样能把格式容量和语义容量分开观察。

仅支持普通 chat、拒绝 `response_format` 的端点，可以用 `--extra-body '{"response_format":null}'` 省略该字段，依靠 system prompt 生成 JSON。此模式没有解码约束，需检查 `protocol_error`。

## 三组必须跑的对照

同一个模型至少跑下面三次：

```bash
smab run --model your-model --schema-variant original --output runs/original.json
smab run --model your-model --schema-variant shuffled --output runs/shuffled.json
smab run --model your-model --schema-variant aliased  --output runs/aliased.json
```

- `original`：原始工具名和顺序；
- `shuffled`：确定性打乱工具列表，测位置偏差；
- `aliased`：把工具名改成 `fn_01` 一类中性名称、保留描述，测模型是在读语义还是背工具名。

建议同时比较 `native` 与 `json` 两种格式。如果 JSON 约束后 arguments 明显提升，但 relevance/recovery 没提升，问题主要不在语法层。

## 只跑一个切片

```bash
# OOD recovery
smab run --model your-model --split ood --category recovery

# 单个案例，适合微调期间快速回归
smab run --model your-model --case-id recover_003

# 多次提供 --category 或 --case-id 可取并集
smab run --model your-model --category relevance --category stopping
```

## 结果怎么读

JSON 保存完整调用轨迹、工具输出、停止原因、endpoint usage 与逐维度分数；Markdown 报告展示：

- overall 和 perfect-case rate；
- 七项能力分数；
- core/OOD 差值；
- 按预期调用长度 0/1/2/3+ 的分数；
- 最低分案例。

overall 是该案例声明的维度均值，范围 0–1。`success` 只在所有受测维度满分时为真，因此它比宽松的平均分更能暴露长链条中的单点断裂。

**严格任务通过率**。报告保留 `legacy-v0.2.0` 七维分和满分率，另列 `strict-v1` 的 `summary.strict.task_success_rate`。例如 `recover_001` 必须先收到超时，再在后续轮次重试成功。同轮发出两次请求、先成功后超时都会使 `score.strict.success` 为假，即使旧口径仍给满分。可用 `smab rescore <轨迹文件>` [并列复算两份公开记录](docs/STRICT_SCORING.md)。

如果每步独立正确率为 `p`，长度为 `h` 的整条轨迹上限约为 `p^h`。所以请重点看 `by_horizon`，不要只比较单步 selection accuracy。

## Kaggle 排行榜与指标口径

[公开 Kaggle 排行榜](https://www.kaggle.com/benchmarks/cacinie/smab-small-model-agent-bench/leaderboard) 使用独立的 `kbench-native` 通道。Kaggle v1 的 `smab_overall` 是 **perfect-case rate**，不等于本仓库的部分得分 `overall`；平台综合分也不等于完整任务成功率。8 Tasks 指七维加完整成功率，底层仍是 28 个 episode。

当前榜单快照、协议差异、429 故障记录，以及自包含 Notebook 导出和重复运行说明见 [docs/KAGGLE.md](docs/KAGGLE.md)。新 `kbench-native-v2` 复用仓库评分器并保存重复轨迹/标准差/pass^k，已完成 Gemini 3.8 Flash 的 28 例单轮实测和逐例离线评分复核；三轮共 84 条案例执行及 pass^k 也已完成离线复算，不得覆盖或混入旧 v1 结果。

## 基线（2026-08-31 实测）

以下数字来自 **28 个 episode、temp=0 单遍、native 通道**，覆盖 AI Ping / ModelBest / OpenRouter 三平台共 52 个 run（2026-08-31）。`perfect` 为所有受测维度满分的案例比例，与结果文件中的 `success` 同义。

| # | 模型 | 平台 | overall | perfect | 输入/输出 ¥/Mtok | 平均延迟 |
|---|---|---|---|---|---|---|
| 1 | Qwen3.5-27B (2026) | AI Ping | **100.0%** | 100.0% | 0.6 / 4.8 | 9.0s |
| 2 | cohere/north-mini-code:free | OpenRouter | 99.6% | 96.4% | 免费 | 5.5s |
| 3 | Qwen3.8-27B (2026) | AI Ping | 98.3% | 92.9% | 3 / 12 | 5.4s |
| 4 | Step-3.5-Flash (2026) | AI Ping | 97.3% | 92.9% | 0.7 / 2.1 | 4.2s |
| 5 | MiniCPM5-2B-0822 | ModelBest | 96.9% | 92.9% | 面壁定价 | **1.9s** |
| 6 | Qwen3-30B-A3B | AI Ping | 96.7% | 89.3% | 0.75 / 3 | 2.3s |
| 7 | GLM-4.7-Flash / GLM-5.3-Flash | AI Ping | 95.6% | 85.7/82.1% | 0.5–1 / 1.5–3 | 2–18s |
| 8 | Qwen3.5-Flash (2026) | AI Ping | 95.2% | 92.9% | 0.2 / 2 | 3.3s |
| 9 | Qwen3-Coder-30B-A3B | AI Ping | 95.1% | 89.3% | 0.7–1 / 2.8–4 | 4.4s |
| 10 | Qwen3-VL-30B-A3B-Thinking | AI Ping | 94.3% | 89.3% | 0.75 / 2.8–7.5 | 11.1s |
| 11 | Qwen3-30B-A3B-Instruct-2507 | AI Ping | 92.9% | 85.7% | 0.75 / 3 | 1.9s |
| 12 | Qwen2.5-14B-Instruct | AI Ping | 91.3% | 75.0% | 0.99 / 0.99 | 4.2s |
| 13 | Qwen3.5-9B (2026) | AI Ping | 90.5% | 82.1% | 0.5 / 4 | 3.3s |
| 14 | Qwen3-8B | AI Ping | 90.2% | 82.1% | 0–0.5 / 0–2 | 2.9s |
| 15 | GLM-4-9B-0414（免费） | AI Ping | 88.3% | 71.4% | 免费 | 1.9s |
| 16 | Qwen3-14B | AI Ping | 87.8% | 71.4% | 0.5–5 / 1.6–5 | 11.2s |
| 17 | Qwen3.5-4B（免费，2026） | AI Ping | 85.1% | 71.4% | 免费 | 8.1s |
| 18 | Qwen3-4B（免费） | AI Ping | 82.2% | 67.9% | 免费 | 5.6s |
| 19 | Qwen2.5-7B-Instruct | AI Ping | 60.2% | 35.7% | 0.35 / 0.35 | 6.9s |

OpenRouter 免费小模型另测 9 款（native），其中 nemotron-3.5-lightning 94.4%、ling-3.0-flash-fin 92.0% 可用；多数免费款在 `json` 协议下几乎全趴（26.9–30.1%），只适合原生 FC 路径。带 `err` 的 run（免费端限流中断少量案例）分数受轻微低估。

三个读数建议：

- **世代 > 参数量**：2026 年的 2B（MiniCPM5-2B，96.9%）比 2024 年的 7B（Qwen2.5-7B，60.2%）高 **36.7pp**。选型先看训练世代，再看参数规模。
- **协议通道是独立变量**：Qwen3-4B native 82.2% → json 90.5%（+8.3pp，JSON 约束救参数抽取）；MiniCPM5-2B native 96.9% → json 83.1%（native 更强）。同一个模型两条通道能差出十几到五十个百分点，横评必须注明协议。
- **recovery 是普遍短板**：全表 recovery 维度普遍低于其他维度 10–30pp；`by_horizon` 的 h3+ 段普遍出现断崖（例：Qwen3.5-9B h2 92.4% → h3+ 43.8%）。

> 以上为单次 temp=0 观测；生产可用性请重复运行测 pass^k（v0.2.0 起支持 `--repeats`）。

## 本地端侧部署批次（2026-11-06，2026 年最新 ≤3B 模型）

> 与上方 API 榜单**不同口径**：本地 llama.cpp / MNN 运行时，28 例 core，temp=0，按协议分栏（A=json prompt-only，B=json+约束解码，C=native）。用于回答"2026 年最新 ≤3B 模型在端侧是什么水位"以及"量化是否影响分数"。证据与运行命令见 [`docs/evidence/local-edge-2026-11-06/`](docs/evidence/local-edge-2026-11-06/)。

| 模型（2026 世代，≤3B） | 精度 | A json | B 约束 | C native |
|---|---|---:|---:|---:|
| Qwen3.5-2B | Q8_0 / BF16 | 74.4 / 72.6 | 77.0 / 75.8 | 89.9 / 89.9 |
| MiniCPM5-2B | Q8_0 / F16 | 44.5 / 43.7 | 78.9 / 80.3 | **94.6** / **96.7** |
| LFM2.5-2.6B | Q8_0 / F16 | 29.3 / 29.3 | 29.3 / 29.3 | 91.6 / 93.5 |
| LFM2.5-1.2B-Instruct | Q8_0 / F16 | 37.3 / 37.3 | 39.9 / 39.9 | 81.0 / 81.2 |
| MiniCPM5-1B | Q8_0 / F16 | 35.3 / 35.8 | 34.7 / 36.2 | 83.8 / 84.7 |
| Qwen3.5-0.8B | Q8_0 / BF16 | 32.5 / 31.0 | 29.7 / 29.7 | 83.8 / 81.5 |
| LFM2.5-350M | Q8_0 / F16 | 30.3 / 29.9 | 43.1 / 41.5 | 72.6 / 73.5 |
| LFM2.5-230M | Q8_0 / F16 | 29.3 / 29.3 | 33.5 / 38.9 | 65.9 / 70.0 |
| MNN-Pocket-0.3B（MNN INT4 / GGUF Q8 / F16） | INT4 / Q8 / F16 | 29.2 / 30.1 / 30.4 | 不支持 / 28.1 / 28.4 | 不支持 |
| MiniCPM-V-4.7-1B（2026-10 基线） | Q8_0 / F16 | 35.8 / 35.1 | 40.9 / 40.9 | 86.4 / 83.8 |

读数建议：

- **协议通道 >> 精度**：同模型 native 比 prompt-only 高 40–60pp；Q8_0 与 F16/BF16 的差在 ±5pp 内（多数 ±2pp）。小模型选型先固定协议通道，再谈量化。
- **2026 世代在文本 JSON 协议的进步最大**：Qwen3.5-2B 的 A 通道 74.4%，远高于同代 MiniCPM5-2B 的 44.5%；但 native 仍是 MiniCPM5-2B 最高。
- **协议依赖可造成 60pp+ 假象**：LFM2.5-2.6B native 91.6% vs json prompt-only 29.3%；MNN-Pocket-0.3B 无 native parser，只能走文本协议。
- **0.3B 级仍不可承担控制环**：29–30%（0.3B）与 83–95%（1–2B native）之间存在断层。

## 本地端侧部署批次（2026-11-16，MiniCPM 两款 F16，repeats=3）

> 与上方 11-06 批次同口径（本地 llama.cpp、非 API 榜单），差异：llama.cpp **1.0.0 stable** + **`--repeats 3`**（均值 ± 标准差 + pass^k，仓库 v0.2.0 协议的落地批次），补充 extra 13 例回归集与端侧吞吐；硬件 M5 Max / 64GB。证据见 [`docs/evidence/minicpm-local-r3-2026-11-16/`](docs/evidence/minicpm-local-r3-2026-11-16/)。

| 模型 | 通道 | core（28 例） | extra（13 例） | 吞吐 |
|---|---|---|---|---|
| MiniCPM5-2B | native | **96.1% ± 0.8** | **97.6% ± 0.0** | ≈87 tok/s |
| MiniCPM5-2B | json | 87.3% ± 0.3 | 95.3% ± 0.0 | ≈87 tok/s |
| MiniCPM-V-4.7-1B | native | 85.8% ± 0.0 | 89.2% ± 0.0 | ≈161 tok/s |
| MiniCPM-V-4.7-1B | json | 40.9% ± 0.0 | 58.6% ± 0.0 | ≈161 tok/s |

读数建议：

- **MiniCPM5-2B native 无短板维度**（最低 selection 93.4%，recovery/planning/relevance 满分），与 11-06 批次 F16 单遍 96.7% 交叉一致；json 通道丢 state_tracking（46.7%）与 3+ 长任务（48.3%）。
- **MiniCPM-V-4.7-1B native 短板在 relevance（50%）/ recovery（62.5%）**：该不调用/该追问时倾向直接调用、可恢复错误后调整不足；json 通道崩塌（core 40.9%，与 11-06 B 通道完全一致）——未针对 SMAB json 协议训练，只反映协议适配性。
- **首个 repeats=3 + pass^k 本地批次**：temp 0 下三遍几乎全同（std ≤0.8pp），pass³ 等于 perfect-case rate（2B native 85.7%、1B native 75.0%），本地 F16 推理在该协议下高度确定。

## 同底座双路线（2026-11-16，书生-A1.5 vs MiniCPM-V 4.7 35B-A3B，Q4_K_M）

> 两枚模型**架构相同（`qwen35moe`）、底座相同（Qwen3.6-35B-A3B）、量化相同（Q4_K_M）、运行时相同**（llama.cpp 1.0.0 / M5 Max / 64GB，串行加载），因此差异基本只剩后训练与工具协议适配。协议：28+13 episode、temp=0、seed=0、`--repeats 3`、schema original、纯文本（两侧 mmproj 均未挂载），且**不加载各自官方推荐采样**。证据见 [`docs/evidence/sage-vs-minicpm-2026-11-16/`](docs/evidence/sage-vs-minicpm-2026-11-16/)。

| 模型 | 通道 | core（28 例） | extra（13 例） | 吞吐 |
|---|---|---|---|---|
| 书生-A1.5（原生，思考开） | native | **98.6% ± 0.0**（perfect 96.4%） | 90.8% ± 0.0（69.2%） | ≈116 tok/s |
| 书生-A1.5（原生，思考开） | json | **96.7% ± 0.1**（89.3%） | **96.1% ± 0.0**（84.6%） | ≈107 tok/s |
| 书生-A1.5（`enable_thinking:false`） | native | 88.9% ± 0.0（85.7%） | 81.4% ± 0.0（69.2%） | ≈107 tok/s |
| 书生-A1.5（`enable_thinking:false`） | json | 95.1% ± 0.4（92.9%） | 83.4% ± 1.1（59.0%） | ≈89 tok/s |
| MiniCPM-V 4.7 35B-A3B | native | 95.6% ± 0.0（89.3%） | **91.7% ± 0.0**（69.2%） | ≈104 tok/s |
| MiniCPM-V 4.7 35B-A3B | json | 91.3% ± 0.0（82.1%） | 82.0% ± 0.0（69.2%） | ≈91 tok/s |

读数建议：

- **core 上书生-A1.5 最高，断在「该不该动手」**：relevance 100%（MiniCPM 83.3%）、state_tracking 100%（93.3%）、stopping 98.8%（96.4%）；逐例只丢 `sel_001` 相似工具混淆一例。
- **extra 回归集 MiniCPM 略优且便宜一半**：91.7% vs 90.8%、`stopping` 满分，完成 token 只有对方的 44%。三家 perfect-case rate 同为 69.2%，但**不满分的具体例子不重合**，`m47_arg_101`（精确 ISO 时间）与 `m47_stop_101`（一次性副作用 + 回显 ID）**三家全挂**。
- **思考开关是独立强变量，且不是「公平性控制」**：给书生-A1.5 注入 `chat_template_kwargs:{"enable_thinking":false}` 后 core×native 掉 9.7pp、`relevance` 100%→66.7%、84 次运行出现 12 次 `max_turns` 打转、prompt token 从 93,330 涨到 148,851。MiniCPM 的 GGUF 模板里写着 `thinking hard-disabled for llama`，没有可比开关——所以「两边都关思考」并非公平口径，主表以出厂默认形态为准。
- **`max_tokens` 在工具轮次里不是瓶颈**：512 与 2048 两遍 core×native 完全同分（思考链平均约 280 token），只有开放题才会出现「思考吃光预算 → content 为空」。

## 数据集与扩展

- [`datasets/tools.json`](datasets/tools.json)：工具 catalog 与 JSON Schema；
- [`datasets/core.jsonl`](datasets/core.jsonl)：28 个可执行 episode（默认数据集）；
- [`datasets/minicpm47_extra.jsonl`](datasets/minicpm47_extra.jsonl)：13 个补充回归 episode（缺参追问、12h→24h 归一化、h3 依赖链、终止错误不重试、一次性副作用）；
- [`docs/DATASET_FORMAT.md`](docs/DATASET_FORMAT.md)：case、fixture、oracle 和评分字段说明；
- [`docs/EVALUATION_PROTOCOL.md`](docs/EVALUATION_PROTOCOL.md)：建议的实验矩阵与报告规则。
- [`docs/FRAMEWORK_ADAPTATION.md`](docs/FRAMEWORK_ADAPTATION.md)：推理框架适配测评方法论（含 `smab probe` 与权威信息源）。
- [`docs/BENCHMARK_METHODOLOGY_ZH.md`](docs/BENCHMARK_METHODOLOGY_ZH.md)：完整中文 benchmark 方法论说明。
- [`README_EN.md`](README_EN.md)：英文版 README。
- [`SMALL_MODELS.md`](SMALL_MODELS.md)：待确认的小模型候选名称列表。

先把自己的领域工具加入 catalog，再用 fixture 表达确定性返回、瞬时错误、空结果或权限错误。不要把线上 token、客户数据或真实副作用写进 benchmark。

## 开发

```bash
python -m pip install -e '.[dev]'
pytest
smab validate
```

项目本身不依赖 OpenAI Python SDK，运行时只使用 Python 标准库请求 OpenAI-compatible `/chat/completions`。这让它更容易塞进本地微调和推理镜像。

## 适用边界

SMAB 当前聚焦确定性 tool-use 控制环，不测开放网页搜索质量、长期记忆、视觉工具或事实知识覆盖；也不把模型生成的自然语言交给另一个大模型裁判。最终答案只通过明确的关键事实检查评分，避免 judge model 掩盖小模型的真实变化。

## 开源许可

本仓库中的源代码、文档和内置 benchmark 数据集采用 [Apache License 2.0](LICENSE) 开源，归属声明见 [NOTICE](NOTICE)。除非提交者另有明确声明，提交到本仓库的贡献按同一协议提供。

[`SMALL_MODELS.md`](SMALL_MODELS.md) 仅列出第三方模型标识。本仓库不分发这些模型的权重、代码、训练数据或服务；使用第三方模型时，应分别遵守对应项目的许可证和使用条款。
