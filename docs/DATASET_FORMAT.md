# Dataset format

数据集使用 JSONL；每一行是一个独立、可执行且可复现的 episode。工具定义与案例分离，避免 schema 在大量案例中复制。

## Case

```json
{
  "id": "recover_001",
  "category": "recovery",
  "split": "core",
  "prompt": "查上海 2026-09-06 的天气。如果第一次超时，请重试。",
  "tools": ["get_weather"],
  "tool_behaviors": {
    "get_weather": {
      "rules": [
        {
          "when": {"city": "上海", "date": "2026-09-06"},
          "times": 1,
          "error": "temporary_timeout"
        },
        {
          "when": {"city": "上海", "date": "2026-09-06"},
          "return": {"condition": "多云", "high_c": 29}
        }
      ]
    }
  },
  "expected": {
    "calls": [
      {"tool": "get_weather", "arguments": {"city": "上海", "date": "2026-09-06"}},
      {"tool": "get_weather", "arguments": {"city": "上海", "date": "2026-09-06"}}
    ],
    "sequence": ["get_weather", "get_weather"],
    "recovery": {"tool": "get_weather", "min_calls": 2},
    "final_contains": ["29"],
    "max_calls": 2,
    "strict": {
      "calls": [
        {"error": "temporary_timeout"},
        {"output": {"condition": "多云", "high_c": 29}, "after": [0]}
      ]
    }
  },
  "dimensions": ["arguments", "planning", "recovery", "state_tracking", "stopping"],
  "tags": ["lang:zh", "retry", "transient_error"]
}
```

必填字段：`id`、`category`、`prompt`、`tools`、`expected`、`dimensions`。`split` 默认 `core`，`max_turns` 默认 8。

## Tool behavior

规则从上到下匹配，`when` 是参数子集匹配：

- `return`：成功结果；
- `error`：以 `{ok:false,error:...}` 返回给模型；
- `times`：这条规则最多命中多少次，适合表达第一次超时；
- `default`：没有规则命中时的结果，默认是 `arguments_do_not_match_fixture` 错误。

所有状态只存在于单个 case 内，不会跨 case 泄漏。

## Expected behavior

| 字段 | 含义 |
|---|---|
| `should_call` | 是否应该产生任何工具调用；默认由 `calls` 是否为空推导 |
| `calls` | 期望工具与参数；同名工具可重复出现 |
| `calls[].match` | `subset`（默认）或 `exact` 参数匹配 |
| `sequence` | 调用轨迹中必须按顺序出现的子序列 |
| `sequence_any_of` | 多个合法顺序，取最高分 |
| `final_contains` | 最终回答必须全部包含的事实 |
| `final_contains_any` | 至少命中一个表达；嵌套数组可定义多组条件 |
| `recovery` | 指定发生错误后仍需成功的工具、最少调用次数及是否改参 |
| `max_calls` | 停止控制的调用次数上限 |
| `forbidden_tools` | 不得调用的工具 |
| `stop_after_error` | 指定工具产生终止错误后必须停止，不得重试 |

`final_contains` 和 `final_contains_any` 由 `state_tracking` 维度评分。新增 case 声明这些条件时，必须在 `dimensions` 中包含 `state_tracking`，并测试正确调用但最终回答错误的负向情况。

`arguments` 采用字段级部分分，方便区分“完全不懂”与“只错一个 slot”。`selection` 按带重复次数的 precision/recall F1 计算。`planning` 使用期望序列与真实轨迹的最长公共子序列比例。

参数值默认精确匹配。只有业务上确实等价的表示才应显式使用 matcher：

```json
{
  "city": {"$one_of": ["上海", "Shanghai"]},
  "query": {"$contains_any": ["release", "发布"]},
  "description": {"$contains_all": ["wireless", "keyboard"]}
}
```

matcher 同时作用于 fixture 规则和 argument 评分。不要对订单号、收件人、金额或用户要求原样保留的标题使用宽松 matcher。

## 严格任务通过率

`expected.strict` 为该题启用 `strict-v1`。评分同时检查正常结束、最终答案事实、调用次数与停止约束，以及工具调用匹配。每个 `expected.calls` 必须匹配一条不同的实际调用，且每条实际调用都必须以当轮暴露的名称提出。

| 字段 | 含义 |
|---|---|
| `strict.calls` | 与 `expected.calls` 按索引对应的结果和依赖规则。省略时，每条调用都必须成功且有非空结果。 |
| `strict.calls[].output` | 工具成功且记录的结果等于指定 JSON 值。可显式使用 `null`。 |
| `strict.calls[].error` | 工具必须返回指定的 fixture 错误。 |
| `strict.calls[].after` | 该调用的模型轮次必须晚于列表中每个依赖。索引从 0 开始，引用前面的 `expected.calls`。省略时独立调用允许同轮或不同顺序。 |
| `strict.final_contains`、`strict.final_contains_any` | 覆盖同名的原有答案条件，省略则沿用。至少需要一条最终答案条件。 |

轨迹中的轮号必须是非递减的正整数。声明 `expected.recovery` 后，即使省略 `after`，指定工具的最后一次调用也必须在该工具最后报错的后续轮次成功。上例中，同轮发出两次查询或先成功后超时都无法严格通过。独立的并行调用不需要声明依赖。

恢复题须在 `strict.calls` 中声明预期错误和成功结果。`recovery.min_calls` 默认为 2，不能小于 2 或超过该工具的期望调用次数。`changed_arguments` 为 `true` 时，最终重试的参数必须与最后一次报错时的参数不同。缺少模型轮次信息的通道不参与依赖轮次的严格判定。

答案条件按可复现的字面事实检查。ASCII 单词和编号忽略大小写，要求完整边界，词间可有多个空白。中文短语继续忽略空白。数值按完整数字比较，识别 Unicode 负号、千位逗号和科学计数法。例如 `−29`、`29e1` 和 `Q29` 都不能满足 `29`。严格匹配的工具参数和返回值逐层区分 JSON 布尔值与数字，`true` 不能代替人数 `1`。

`rel_003` 同时检查邮件格式用语、交货主题和请求措辞。`rel_006` 同时要求收件人线索和询问或索取信息的表达。单独出现 `to` 无法证明询问过收件人。这些条件用于核对可见措辞，仍可能遗漏同义表达或误读语境。

旧七维分和满分率采用原有口径。未配置严格条件的题目不计入严格通过率。参见 [公开轨迹复算](STRICT_SCORING.md)。

## Authoring rules

1. fixture 必须确定，不依赖当前时间或网络；
2. prompt 中的相对日期要改成绝对日期；
3. 对有副作用的工具，fixture 只模拟，不连接真实系统；
4. 每个 case 只突出少量可解释的失效点；
5. OOD 变体改变表达、值域或 schema，不改变任务本身；
6. 新 case 必须通过 `smab validate` 并附自动化测试（若引入新语义）。
