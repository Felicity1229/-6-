# 美团生活短时活动规划 Agent — 设计文档

## 1. 整体架构


![流程图](./images/flow_chart.png)

---

## 2. Planning 策略

### 2.1 场景理解（Structured Extraction）—— 一次性提取

用户输入 → LLM 一次性输出 JSON，避免多轮追问和"幻觉漂移"：

```json
{
  "scenario": "family" | "friends",
  "people_count": 3,
  "has_children": true,      "children_age": 5,
  "dietary_restrictions": ["low_calorie"],
  "activity_preferences": ["亲子"]
}
```

- 采用 `response_format={"type": "json_object"}` 约束输出
- 若 API 不支持，降级为 `prompt 要求纯 JSON + 手动解析` 两步兜底

### 2.2 方案生成（ReAct + Top-down/Bottom-up）

**Top-down 先定框架，Bottom-up 通过工具验证**：

| 步骤 | 动作 | 说明 |
|------|------|------|
| 1 | 确定活动类型 | family→亲子/户外，friends→潮玩/文艺 |
| 2 | 确定餐饮方向 | family→轻食/低卡/中餐，friends→火锅/烧烤/日料 |
| 3 | 确定时间分配 | 活动 1.5-2h + 转移 0.5h + 用餐 1-1.5h |
| 4 | 工具验证 | 依次调用工具，用真实数据修正假设 |
| 5 | 生成方案 | LLM 综合工具结果，输出带时间线的人类可读方案 |

**为什么不用并行调用？** 当前 Prompt 约束"一次调用一个工具"，原因是：
- 后续工具的参数依赖前面工具的结果（如 `get_route_time` 需要具体的活动和餐厅名）
- 简化 ReAct 循环的状态管理，LLM 更容易做出正确决策

**多方案对比**：LLM 可能生成 2-3 个方案（方案一/二/三），用户确认前可选择。

---

## 3. 工具调用链路

### 3.1 工具清单

| 工具 | 用途 | 调用阶段 | 必需参数 |
|------|------|---------|---------|
| `search_activities` | 搜索游玩活动 | 规划 | activity_type |
| `search_restaurants` | 搜索餐厅 | 规划 | cuisine_type, people_count |
| `get_route_time` | 查询路线耗时 | 规划 | from_address, to_address |
| `check_reservation` | 检查餐厅空位 | 执行 | restaurant_name, datetime, people_count |
| `make_reservation` | 预约餐厅 | 执行 | restaurant_name, datetime, people_count, contact_phone |
| `order_cake_or_flowers` | 下单蛋糕/鲜花 | 执行 | item_type, restaurant_name, delivery_time, message |

### 3.2 家庭场景典型调用链

```
search_activities("亲子", family_friendly=true)
  → 返回 4 个亲子活动（按评分降序）
    → search_restaurants("轻食", people_count=3, low_calorie=true)
      → 返回 3 家低卡餐厅
        → get_route_time("乐乐亲子乐园", "轻食主义沙拉馆", "walking")
          → 返回步行 15 分钟

[用户确认方案]

          → check_reservation("轻食主义沙拉馆", "17:00", 3)
            → status: "available"
              → make_reservation("轻食主义沙拉馆", "17:00", 3, "138xxxx")
                → status: "success"
                  → order_cake_or_flowers("cake", "轻食主义沙拉馆", "16:30", "老婆辛苦啦")
                    → status: "success"
```

### 3.3 依赖约束

![流程图1](./images/chain.png)

- `check_reservation` **必须**在 `make_reservation` 之前（Prompt 约束）
- `order_cake_or_flowers` 依赖已预约的餐厅名
- 搜索工具在方案确认前完成（对话流程约束）

---

## 4. 异常处理机制

### 4.1 首选餐厅不可用（check_reservation → "full" / "waiting"）

```
触发：首选餐厅 status = "waiting"（排队>15分钟）或 "full"
核心原则：首选 available → 直接订；首选不行 → 只查不订，把选择权还给用户

流程：
  1. LLM 感知到首选不可用
  2. 探查 1-2 家备选餐厅（方案中提到的或同菜系高评分）
  3. 将探查结果汇报给用户："首选X需排队20分钟，备选Y 16:30有空位，Z已满。你想订哪一家？"
  4. 前端展示备选按钮，用户点击即预约
  5. 用户选择 → 走 followup 机制完成 make_reservation
```

与之前"自动订第一个可用的"对比：
- 之前：LLM 替用户做决定，可能在用户不知情时换了餐厅
- 现在：LLM 只做探查，最终选择权在用户手里

### 4.2 排队场景（短队可接受）

```
触发：首选餐厅 status = "waiting" 且等待 ≤ 15 分钟
流程：直接 make_reservation（短队可接受，不打扰用户）
```

### 4.3 LLM 幻觉容错（Tool Name / Arg Name 错误）

LLM Function Calling 时常编造工具名或参数名，`execute_tool()` 内置两层容错：

**工具名别名映射**（14 个常见错误 → 正确名称）：
```
check_restaurant_availability → check_reservation
search_restaurant             → search_restaurants
book_restaurant               → make_reservation
order_food                    → order_cake_or_flowers
calculate_route               → get_route_time
...（共 14 条映射）
```

**参数名自动修正**：
```
date + time           → datetime
phone                 → contact_phone
cuisine               → cuisine_type
type                  → activity_type / item_type
from / to             → from_address / to_address
```

### 4.4 工具执行异常

```
触发：TypeError（缺参数/多参数）或运行时 Exception
处理：
  1. 捕获异常，返回 {"error": "具体错误信息"}
  2. LLM 读取 error 后自动修正参数重试
  3. Agent 层限制总调用次数 ≤ 15 次（规划/执行）/ ≤ 8 次（followup）
  4. 执行阶段：剩 2 次调用时若无预约 → 强制提醒 LLM 汇报而非继续查
  5. 超限兜底：返回汇总结果 + "请告诉我你想订哪一家"，不做自动预约
```

### 4.5 执行后追加请求（handle_followup）—— 新增

```
触发：用户已执行/总结完毕，发送新的追加需求（加蛋糕、换餐厅等）
流程：
  1. webui.py 检测 session["stage"] ∈ ("executed", "done") + message 非空
     → 路由到 agent.handle_followup(message)
  2. handle_followup 将需求追加到对话上下文
  3. 做 mini ReAct 循环（最多 8 次工具调用）：LLM 判断需要哪些工具 → 直接执行
  4. 不重新分析场景、不重新规划方案
  5. 手机号未知时自动填 13800000000 占位

示例：
  用户: "帮我加一个水果蛋糕"
  → 路由到 handle_followup
  → LLM 判断：需要 order_cake_or_flowers
  → 🎂 order_cake_or_flowers(cake, 已预约的餐厅, preference="水果") → success
```

### 4.6 用户确认前修改

```
触发：用户查看方案后输入修改意见
流程：
  1. 用户反馈文本追加到对话上下文
  2. LLM 根据反馈重新调用工具/调整方案
  3. 输出更新后的方案，重新进入确认循环
```

