"""
LLM API 客户端
封装对 DeepSeek API 的调用，支持 Tool Calling。
当没有 API Key 时自动降级为 Mock 模式。
"""
import json
from typing import Optional

from openai import OpenAI

import config


# ── Client 初始化 ──

_client: Optional[OpenAI] = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI(
            api_key=config.DEEPSEEK_API_KEY,
            base_url=config.DEEPSEEK_BASE_URL,
        )
    return _client


# ── Mock 数据（无 API Key 时使用） ──

def _detect_scenario(messages: list[dict]) -> str:
    """从对话消息中检测是家庭场景还是朋友场景"""
    for msg in messages:
        content = msg.get("content", "") or ""
        if "朋友" in content or "兄弟" in content or "姐妹" in content or "闺蜜" in content or "2男2女" in content:
            return "friends"
        if "老婆" in content or "孩子" in content or "亲子" in content or "家庭" in content or "儿子" in content or "女儿" in content:
            return "family"
    return "family"  # 默认家庭


_MOCK_FAMILY_SCENARIO = {
    "scenario": "family",
    "people_count": 3,
    "has_children": True,
    "children_age": 5,
    "dietary_restrictions": ["low_calorie"],
    "time_budget_hours": 4,
    "activity_preferences": ["亲子", "户外"],
}

_MOCK_FRIENDS_SCENARIO = {
    "scenario": "friends",
    "people_count": 4,
    "has_children": False,
    "children_age": None,
    "dietary_restrictions": [],
    "time_budget_hours": 4,
    "activity_preferences": ["潮玩", "文艺"],
}

_MOCK_FAMILY_PLAN = """
我为你规划了以下方案：

**下午 2:00 - 3:30** 🎡 乐乐亲子乐园
- 适合5岁小朋友，距离2.5km
- 预计游玩1.5-2小时

**下午 3:30 - 4:00** 🚶 前往餐厅
- 步行约15分钟

**下午 4:00 - 5:00** 🥗 轻食主义沙拉馆
- 有低卡菜单，适合老婆减肥
- 距离亲子乐园1km
- 已查到有空位

**下午 5:00 - 5:30** 🎂 蛋糕送达
- 已安排蛋糕送到餐厅
"""

_MOCK_FRIENDS_PLAN = """
我给大家规划了以下方案：

**下午 2:00 - 3:30** 🎯 X先生密室逃脱
- 4人刚好一队，组团解密超好玩！
- 距离2km，步行可达
- 预计60分钟，刺激又不过长

**下午 3:30 - 4:00** 🚶 溜达到餐厅
- 步行去火锅店约10分钟

**下午 4:00 - 5:30** 🍲 海底捞(朝阳店)
- 四人聚会吃火锅，气氛拉满！
- 评分4.8，服务超好
- 女生可以点番茄锅，男生吃辣锅

**下午 5:30 - 6:00** 🍦 再去旁边来份甜品
- 网红冰淇淋打卡收尾
"""

_MOCK_FAMILY_SUMMARY = """搞定了！下午的安排已经全部准备好 🎉

📋 行程总览：
1️⃣ 14:00-15:30 → 乐乐亲子乐园（儿童公园内）
2️⃣ 16:00-17:00 → 轻食主义沙拉馆（朝阳路123号）
3️⃣ 17:00-17:30 → 步行回家

🍰 已经给老婆订了水果蛋糕送到餐厅～
✅ 所有预约已完成，到点直接去就行！

需要我调整什么随时说！😊"""

_MOCK_FRIENDS_SUMMARY = """安排好了！下午的聚会行程请查收 🎉

📋 行程总览：
1️⃣ 14:00 集合 → X先生密室逃脱（市中心大厦）
2️⃣ 15:45 步行 → 海底捞火锅（朝阳北路）
3️⃣ 17:30 甜品收尾 → 旁边网红冰淇淋

🔥 密室4人开场，吃完火锅聊聊天，完美下午！
✅ 都已经预约好了，到点直接去就行～

有任何变动随时说！😊"""


# ── 核心调用函数 ──


def chat(messages: list[dict], tools: Optional[list[dict]] = None,
        temperature: float = 0.7) -> dict:
    """
    调用 LLM。返回统一格式的 dict。

    返回格式:
        {
            "content": str | None,          # LLM 回复文本
            "tool_calls": [                  # 工具调用列表，无则为 None
                {
                    "id": "call_xxx",
                    "type": "function",
                    "function": {
                        "name": "...",
                        "arguments": "{...}"
                    }
                }
            ] | None
        }
    """
    if config.USE_MOCK_LLM:
        return _mock_chat(messages, tools)

    client = _get_client()
    kwargs = dict(
        model=config.DEEPSEEK_MODEL,
        messages=messages,
        temperature=temperature,
    )
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = "auto"

    response = client.chat.completions.create(**kwargs)
    msg = response.choices[0].message

    # 统一为 dict 格式
    result: dict = {"content": msg.content, "tool_calls": None}
    if msg.tool_calls:
        result["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments,
                }
            }
            for tc in msg.tool_calls
        ]
    return result


def chat_structured(messages: list[dict], response_format: dict,
                    temperature: float = 0.3) -> dict:
    """
    调用 LLM 并返回结构化 JSON（通过 response_format 约束）。
    回退：通过 prompt 要求输出 JSON + 手动解析。
    """
    if config.USE_MOCK_LLM:
        return _mock_structured(messages, response_format)

    try:
        client = _get_client()
        response = client.chat.completions.create(
            model=config.DEEPSEEK_MODEL,
            messages=messages,
            temperature=temperature,
            response_format=response_format,
        )
        content = response.choices[0].message.content
        if content:
            return json.loads(content)
        return {}
    except Exception:
        # 如果 API 不支持 response_format，降级为 prompt 方式
        return _chat_json_fallback(messages, temperature)


def _chat_json_fallback(messages: list[dict], temperature: float) -> dict:
    """降级方案：通过 prompt 要求 LLM 输出 JSON"""
    client = _get_client()
    system_msg = {"role": "system",
                "content": "你输出 JSON，不要加 markdown 代码块，只输出纯 JSON。"}
    enhanced = [system_msg] + [m for m in messages if m["role"] != "system"]
    response = client.chat.completions.create(
        model=config.DEEPSEEK_MODEL,
        messages=enhanced,
        temperature=temperature,
    )
    content = response.choices[0].message.content or "{}"
    # 去掉可能的 markdown 代码块
    if "```" in content:
        content = content.split("```")[1]
        if content.startswith("json"):
            content = content[4:]
    return json.loads(content.strip())


# ── Mock 实现 ──

# Mock 状态：追踪已调用的工具，模拟多轮对话
_mock_tool_history: list[str] = []


def _mock_chat(messages: list[dict], tools: Optional[list[dict]] = None) -> dict:
    """Mock LLM 响应，模拟多轮工具调用 + 最终方案生成"""
    global _mock_tool_history

    # 检测场景
    scenario = _detect_scenario(messages)

    # 从 messages 中恢复已调用过的工具
    _mock_tool_history = []
    for msg in messages:
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            for tc in msg["tool_calls"]:
                _mock_tool_history.append(tc["function"]["name"])

    # 检查当前阶段
    recent_content = ""
    for msg in reversed(messages):
        if msg["role"] in ("user", "tool"):
            recent_content = msg.get("content", "") or ""
            break

    scenario_phase = "planning"
    for msg in messages:
        if "执行" in (msg.get("content", "") or "") and msg["role"] == "user":
            scenario_phase = "executing"
        if "总结" in (msg.get("content", "") or "") and msg["role"] == "user":
            scenario_phase = "summarizing"

    # ── 规划阶段：依次调用工具 ──
    if scenario_phase == "planning" and tools:
        plan_tool_sequence = ["search_activities", "search_restaurants", "get_route_time"]
        for tool_name in plan_tool_sequence:
            if tool_name not in _mock_tool_history:
                return _mock_tool_call_by_name(tool_name, scenario)

        # 所有工具已调用 → 生成方案文本
        _mock_tool_history = []
        plan = _MOCK_FRIENDS_PLAN if scenario == "friends" else _MOCK_FAMILY_PLAN
        return {"content": plan}

    # ── 执行阶段：依次调预约/下单工具 ──
    if scenario_phase == "executing" and tools:
        exec_tool_sequence = ["check_reservation", "make_reservation", "order_cake_or_flowers"]
        for tool_name in exec_tool_sequence:
            if tool_name not in _mock_tool_history:
                return _mock_tool_call_by_name(tool_name, scenario)

        _mock_tool_history = []
        return {"content": "所有预订已完成！"}

    # ── 总结阶段 ──
    if scenario_phase == "summarizing":
        summary = _MOCK_FRIENDS_SUMMARY if scenario == "friends" else _MOCK_FAMILY_SUMMARY
        return {"content": summary}

    # ── 调整方案 ──
    if "重新" in recent_content or "修改" in recent_content or "换" in recent_content:
        _mock_tool_history = []
        if tools:
            return _mock_tool_call_by_name("search_activities", scenario)

    # 兜底
    return {"content": "好的，我来帮你规划！"}

    # ── 总结阶段 ──
    if scenario_phase == "summarizing":
        return {"content": _MOCK_SUMMARY_RESPONSE}

    # ── 调整方案 ──
    if "重新" in recent_content or "修改" in recent_content or "换" in recent_content:
        _mock_tool_history = []
        # 重新走规划工具序列
        if tools:
            return _mock_tool_call_by_name("search_activities")

    # 兜底
    return {"content": "好的，我来帮你规划！"}


def _mock_tool_call_by_name(name: str, scenario: str = "family") -> dict:
    """根据工具名和场景生成 mock 工具调用"""
    # 家庭场景的 mock 参数
    family_args = {
        "search_activities": {"activity_type": "亲子", "family_friendly": True},
        "search_restaurants": {"cuisine_type": "轻食", "people_count": 3, "low_calorie": True},
        "get_route_time": {"from_address": "乐乐亲子乐园", "to_address": "轻食主义沙拉馆", "mode": "walking"},
        "check_reservation": {"restaurant_name": "轻食主义沙拉馆", "datetime": "16:00", "people_count": 3},
        "make_reservation": {"restaurant_name": "轻食主义沙拉馆", "datetime": "16:00", "people_count": 3, "contact_phone": "13800000000"},
        "order_cake_or_flowers": {"item_type": "cake", "restaurant_name": "轻食主义沙拉馆", "delivery_time": "16:30", "message": "老婆辛苦啦"},
    }
    # 朋友场景的 mock 参数
    friends_args = {
        "search_activities": {"activity_type": "潮玩", "family_friendly": False},
        "search_restaurants": {"cuisine_type": "火锅", "people_count": 4, "low_calorie": False},
        "get_route_time": {"from_address": "X先生密室逃脱", "to_address": "海底捞(朝阳店)", "mode": "walking"},
        "check_reservation": {"restaurant_name": "海底捞(朝阳店)", "datetime": "16:00", "people_count": 4},
        "make_reservation": {"restaurant_name": "海底捞(朝阳店)", "datetime": "16:00", "people_count": 4, "contact_phone": "13900000000"},
        "order_cake_or_flowers": {"item_type": "flowers", "restaurant_name": "海底捞(朝阳店)", "delivery_time": "16:30", "message": "朋友们聚在一起真开心！"},
    }

    args = friends_args.get(name, {}) if scenario == "friends" else family_args.get(name, {})

    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": f"call_mock_{name}",
            "type": "function",
            "function": {
                "name": name,
                "arguments": json.dumps(args, ensure_ascii=False),
            }
        }]
    }


def _mock_structured(messages: list[dict], response_format: dict) -> dict:
    """Mock 结构化输出，根据用户输入自动识别场景"""
    scenario = _detect_scenario(messages)
    if scenario == "friends":
        return _MOCK_FRIENDS_SCENARIO
    return _MOCK_FAMILY_SCENARIO
