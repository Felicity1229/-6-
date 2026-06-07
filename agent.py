"""
美团生活规划 Agent

架构：
  1. analyze_scenario()   → 理解用户输入，提取结构化场景信息
  2. plan_and_confirm()   → 通过搜索工具生成活动方案
  3. refine_plan()        → 用户确认/修改方案
  4. execute_plan()       → 执行预订/下单（自动容错）
  5. generate_summary()   → 生成总结消息

设计原则：
  - 每个阶段有明确的目标和退出条件
  - 工具调用采用 ReAct 风格：思考 → 调用 → 观察 → 继续
  - 关键步骤有异常处理和备选方案
"""
import json
from typing import Any

from tools import TOOL_DEFINITIONS, execute_tool
from llm_client import chat, chat_structured

# TOOL_DEFINITIONS 从 tools.py 导入（单点维护，避免重复定义）

# TOOL_FUNCTIONS 已合并到 tools.py 的 TOOL_FUNCTION_MAP + execute_tool()


# ──────────────────────────────────────────────
# Prompt 模板
# ──────────────────────────────────────────────

SYSTEM_PROMPT = """你是一个美团生活规划助手，帮助用户规划周末短时活动（4-6小时）。

## 你的工作方式

和用户对话时，遵循以下流程：

### 第1步：理解需求
分析用户的输入，明确：
- 场景：家庭出游还是朋友聚会？
- 人数、是否有小孩、小孩年龄
- 饮食限制（如减肥、素食等）
- 其他特殊需求

### 第2步：规划方案
使用工具来搜索活动和餐厅，然后制定 **唯一一个最佳方案**，包含：
1. 下午做什么活动（14:00-17:00 左右）
2. 去哪里吃饭（17:00-18:00 左右）
3. 附加安排（蛋糕、鲜花等惊喜）

方案要考虑时间衔接、距离远近、每个人的需求。
**重要：只输出一个方案，不要列出「方案一/方案二/方案三」让用户选。你作为助手应该直接给出最优解。**

### 第3步：确认后执行
用户确认方案后，执行预订操作：
- 检查餐厅空位
- 预约餐厅
- 下单蛋糕/鲜花

### 第4步：总结
执行完毕后，生成一条发给家人的总结消息。

## 工具使用规则
- 搜索时可以多次调用不同工具来获取信息
- 一次只调用一个工具，等结果返回后再决定下一步
- 预订前必须先检查空位
- 如果餐厅满位，尝试推荐备选餐厅
- 所有工具调用结束后，给用户一个完整的方案说明

## 格式要求
- 方案内容用中文写，清晰简洁
- 少用 emoji，每个活动/餐厅最多用 1 个
- 重点信息用 **加粗** 标出
- **时间线必须用 Markdown 管道表格展示（3列），格式如下：**

| 时间 | 活动 | 详情 |
|------|------|------|
| **14:00-16:00** | 🎭 **活动名称** | 地址，距xx km，**xx元/人**，xx分钟 |
| **16:00-16:15** | 🚶 步行前往餐厅 | 步行xx分钟到xx餐厅 |
| **16:15-18:00** | 🍖 **餐厅名称** | 地址，**xx元/人**，特色标签 |

- **不要在方案末尾提问**（如"要不要加蛋糕/鲜花"），用户会通过菜单来确认
"""

SCENARIO_ANALYSIS_PROMPT = """分析用户的输入，提取场景信息。以 JSON 格式回复：

```json
{
    "scenario": "family" 或 "friends",
    "people_count": 人数（数字）,
    "has_children": true/false,
    "children_age": 如果有小孩填年龄否则null,
    "dietary_restrictions": ["low_calorie"] 或 [],
    "time_budget_hours": 4,
    "activity_preferences": ["亲子"] 或 ["文艺"],
    "special_requests": "其他特殊要求"
}
```

只输出 JSON，不要其他内容。"""


# ──────────────────────────────────────────────
# Agent 类
# ──────────────────────────────────────────────

class Agent:
    """美团生活规划 Agent"""

    def __init__(self):
        self.scenario: dict = {}          # 分析后的场景信息
        self.plan: str = ""               # LLM 生成的方案描述
        self.execution_results: list = [] # 执行结果列表
        self.messages: list[dict[str, Any]] = []  # 对话历史（role/content/tool_calls）

    def analyze_scenario(self, user_input: str) -> dict:
        """
        阶段1：理解用户需求 → 提取结构化场景信息
        """
        print("\n🔍 正在分析你的需求...\n")

        messages = [
            {"role": "system", "content": SCENARIO_ANALYSIS_PROMPT},
            {"role": "user", "content": f"用户输入：{user_input}"},
        ]

        result = chat_structured(
            messages=messages,
            response_format={"type": "json_object"},
        )

        self.scenario = result
        return result

    def plan_and_confirm(self) -> str:
        """
        阶段2-3：LLM 使用工具搜索信息 → 生成方案 → 用户确认
        返回确认后的方案描述
        """
        print("\n📋 正在为你规划方案...\n")

        # 构建对话上下文（含场景信息）
        scene = self.scenario
        scene_desc = (
            f"场景：{'家庭出游 👨‍👩‍👧' if scene.get('scenario') == 'family' else '朋友聚会 👫'}\n"
            f"人数：{scene.get('people_count', '?')} 人\n"
            f"{'小孩年龄：' + str(scene.get('children_age')) + ' 岁' if scene.get('has_children') else ''}\n"
            f"{'饮食限制：' + ', '.join(scene.get('dietary_restrictions', [])) if scene.get('dietary_restrictions') else ''}\n"
            f"活动偏好：{', '.join(scene.get('activity_preferences', ['无']))}"
        )

        user_request = (
            f"帮我规划今天下午的活动。\n\n"
            f"背景信息：\n{scene_desc}\n\n"
            f"请先用工具搜索合适的活动和餐厅，然后给出唯一一个最佳方案。\n"
            f"不要列多个方案让我选，直接推荐最好的组合。总共4-6小时，不要太远。"
        )

        # ReAct 循环：让 LLM 调用工具搜集信息
        self.messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_request},
        ]

        tool_call_count = 0
        max_tool_calls = 15

        while tool_call_count < max_tool_calls:
            response = chat(self.messages, tools=TOOL_DEFINITIONS)

            # 检查是否有工具调用
            tool_calls = response.get("tool_calls")
            if tool_calls:
                for tc in tool_calls:
                    tool_name = tc["function"]["name"]
                    args = json.loads(tc["function"]["arguments"])
                    tool_call_count += 1

                    # 执行工具
                    result = execute_tool(tool_name, args)

                    # 把工具调用和结果加入对话
                    self.messages.append({
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [tc],
                    })
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    })

                continue

            # 没有工具调用，LLM 返回了方案文本
            content = response.get("content", "") or ""
            self.plan = content
            return self.plan

        # 超限兜底：最后一次强制问 LLM 要方案
        response = chat(self.messages)
        self.plan = response.get("content", "") or ""
        return self.plan

    def refine_plan(self, user_feedback: str) -> str:
        """
        根据用户反馈调整方案
        """
        self.messages.append({"role": "user", "content": user_feedback})

        # ReAct 循环：和 plan_and_confirm 一样处理多轮工具调用
        tool_call_count = 0
        max_tool_calls = 10

        while tool_call_count < max_tool_calls:
            response = chat(self.messages, tools=TOOL_DEFINITIONS)

            tool_calls = response.get("tool_calls")
            if tool_calls:
                for tc in tool_calls:
                    tool_name = tc["function"]["name"]
                    args = json.loads(tc["function"]["arguments"])
                    tool_call_count += 1

                    # 执行工具
                    result = execute_tool(tool_name, args)

                    # 把工具调用和结果加入对话
                    self.messages.append({
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [tc],
                    })
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                continue

            # 没有工具调用，LLM 返回了方案文本
            content = response.get("content", "") or ""
            self.plan = content
            return self.plan

        # 超限兜底
        response = chat(self.messages)
        self.plan = response.get("content", "") or ""
        return self.plan

    def execute_plan(self, plan_choice: str = "") -> dict:
        """
        阶段4：执行预订和下单
        plan_choice: 用户选择的方案名（如 "方案一"），空字符串表示未指定
        返回 {"results": [...], "message": "LLM的总结和建议"}
        """
        print("\n🚀 正在执行你的方案...\n")

        # 如果用户选了具体方案，压住 LLM 不准碰其他方案的内容
        plan_constraint = ""
        if plan_choice:
            plan_constraint = (
                f"\n⚠️⚠️⚠️ 用户选择了 **{plan_choice}**！\n"
                f"你只能执行 {plan_choice} 中提到的活动和餐厅，"
                f"绝对不要使用其他方案中的任何内容。"
                f"即使 {plan_choice} 的餐厅满了，也要先问用户，而不是自作主张换到其他方案的餐厅。\n"
            )

        execution_prompt = (
            f"用户已经确认了以下方案，请执行预订操作：\n\n"
            f"{self.plan}\n"
            f"{plan_constraint}\n"
            f"## 执行规则（严格按顺序，不要跳步）\n\n"
            f"### 第1步：检查首选餐厅\n"
            f"对方案中提到的第一家餐厅调用 check_reservation，时间用方案里的时间。\n\n"
            f"### 第2步：根据首选结果决定\n"
            f"- status=available → **立即调用 make_reservation 预约**，然后跳到第4步 ✅\n"
            f"- status=waiting 或 status=full → **不要预约！**进入第3步帮用户探查备选\n\n"
            f"### 第3步：帮用户探查备选（最多查 2 家）\n"
            f"调用 check_reservation 检查方案中提到的备选餐厅，或同菜系高评分餐厅。\n"
            f"**只需要汇报结果，绝对不要替用户做 make_reservation！**\n"
            f"用户可能不想换餐厅、想换时间、或想自己选——你不能替用户决定。\n\n"
            f"### 第4步：汇报给用户\n"
            f"用文字清晰告诉用户：\n"
            f"- 首选餐厅的状态（有空 / 排队X分钟 / 已满）\n"
            f"- 备选餐厅各自的状态和时间\n"
            f"- 最后问用户「你想订哪一家？或者我怎么调整？」\n\n"
            f"### 第5步：询问惊喜（如果有）\n"
            f"如果方案提到了蛋糕或鲜花，预约成功后用文字问用户「要不要加蛋糕/鲜花？」。\n"
            f"**绝对不要直接调用 order_cake_or_flowers！** 让用户决定要不要加、加什么。\n"
            f"用户确认后，后续会通过追加请求来下单。\n\n"
            f"**核心原则：首选 available → 直接订。首选不行 → 只查不订。惊喜 → 只问不加。选择权都在用户手里。**"
        )

        self.messages.append({"role": "user", "content": execution_prompt})

        tool_call_count = 0
        max_tool_calls = 15
        results = []

        while tool_call_count < max_tool_calls:
            # 剩 2 次调用时，如果还没做过预约，提醒 LLM 汇报而非继续查
            if tool_call_count >= max_tool_calls - 2:
                has_booking = any(
                    r["tool"] in ("make_reservation", "order_cake_or_flowers")
                    for r in results
                )
                if not has_booking:
                    urgent = (
                        f"⚠️ 只剩 {max_tool_calls - tool_call_count} 次工具调用机会！"
                        f"不要再调用 check_reservation 了。"
                        f"从现在的结果中汇总哪些餐厅可用、哪些需排队，用文字告诉用户，让用户选择。"
                        f"不要替用户做 make_reservation！"
                    )
                    self.messages.append({"role": "user", "content": urgent})
            response = chat(self.messages, tools=TOOL_DEFINITIONS, temperature=0.3)

            tool_calls = response.get("tool_calls")
            if tool_calls:
                for tc in tool_calls:
                    tool_name = tc["function"]["name"]
                    args = json.loads(tc["function"]["arguments"])
                    tool_call_count += 1

                    result = execute_tool(tool_name, args)
                    # 用 resolve 后的真实工具名（非 LLM 原始别名）
                    actual_tool = result.get("_tool", tool_name)
                    results.append({"tool": actual_tool, "args": args, "result": result})

                    self.messages.append({
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [tc],
                    })
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    })

                    # 如果预约失败（满位），LLM 可以自动尝试备选
                continue

            # LLM 回复了，执行结束（含总结和建议）
            content = response.get("content", "") or ""
            self.execution_results = results
            return {"results": results, "message": content}

        # 超限兜底：汇总检查结果告知用户，不做自动预约
        return {"results": results, "message": "已检查多家餐厅，请查看结果并告诉我你想订哪一家。"}

    def handle_followup(self, message: str) -> dict:
        """
        处理执行后的追加请求（加蛋糕、换时间、加人数等）。
        不做场景分析/重规划，直接在已有对话上下文中让 LLM 判断需要哪些工具。
        返回 {"results": [...], "message": "LLM的回复"}
        """
        print(f"\n💬 用户追加需求: {message}\n")

        followup_prompt = (
            f"用户在方案执行完毕后追加了一个需求：\n\n"
            f"{message}\n\n"
            f"请判断这个需求需要调用哪些工具（可能是 order_cake_or_flowers、make_reservation 等），"
            f"直接调用工具执行。不要重新分析场景或规划方案。\n"
            f"如果不知道用户的手机号，填 13800000000 作为占位。\n\n"
            f"例如：\n"
            f"- 「加一个蛋糕」→ 调用 order_cake_or_flowers\n"
            f"- 「订XX餐厅 XX点」→ 调用 check_reservation → make_reservation\n"
            f"- 「改到5点」→ 调用 check_reservation(新时间) → make_reservation(新时间)"
        )
        self.messages.append({"role": "user", "content": followup_prompt})

        tool_call_count = 0
        max_tool_calls = 8
        results = []

        while tool_call_count < max_tool_calls:
            response = chat(self.messages, tools=TOOL_DEFINITIONS, temperature=0.3)

            tool_calls = response.get("tool_calls")
            if tool_calls:
                for tc in tool_calls:
                    tool_name = tc["function"]["name"]
                    args = json.loads(tc["function"]["arguments"])
                    tool_call_count += 1

                    result = execute_tool(tool_name, args)
                    actual_tool = result.get("_tool", tool_name)
                    results.append({"tool": actual_tool, "args": args, "result": result})

                    self.messages.append({
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [tc],
                    })
                    self.messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    })
                continue

            content = response.get("content", "") or ""
            return {"results": results, "message": content}

        return {"results": results, "message": "追加请求已处理。"}

    def generate_summary(self) -> str:
        """
        阶段5：生成发给家人的总结消息
        """
        print("\n📱 正在生成总结消息...\n")

        # 明确告知 LLM 所有预订已完成，现在只需写总结
        self.messages.append({
            "role": "user",
            "content": (
                "所有预订操作已经全部执行完毕。\n"
                "现在请根据整个行程，生成一条发给家人的总结消息。\n"
                "不要调用任何工具，只回复消息文本。\n"
                "包含：出发时间、活动安排、餐厅信息、额外惊喜。\n"
                "语气温暖亲切。"
            )
        })

        response = chat(self.messages)
        content = response.get("content", "") or ""

        return content

    # _execute_tool / _print_tool_log 已移至 tools.py 的 execute_tool()（单点维护）
