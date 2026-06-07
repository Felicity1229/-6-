"""
美团生活规划助手 - CLI 入口

运行方式：
  python main.py                        # 标准 CLI 交互
  python main.py --mock                 # 强制使用 Mock LLM（无需 API Key）
"""
import sys
import io
import re

# Windows GBK 编码兼容：支持 emoji 输出和中文输入
if sys.stdout.encoding and sys.stdout.encoding.lower() in ("gbk", "gb2312"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")

import json

import config
from agent import Agent


def print_banner():
    """打印启动横幅"""
    print("=" * 58)
    print(f"  {config.APP_NAME} v{config.VERSION}")
    print("  输入你的需求，我来安排整个下午的吃喝玩乐！")
    if config.USE_MOCK_LLM:
        print("  🟡 Mock 模式（未检测到 API Key，使用模拟 LLM）")
    else:
        print("  🟢 已连接 DeepSeek API")
    print("=" * 58)


def print_scenario_info(scenario: dict):
    """打印场景分析结果"""
    scene_map = {"family": "家庭出游 👨‍👩‍👧", "friends": "朋友聚会 👫"}
    scene_name = scene_map.get(scenario.get("scenario", ""), scenario.get("scenario", "未知"))

    print(f"\n📌 场景分析结果：")
    print(f"   场景：{scene_name}")
    print(f"   人数：{scenario.get('people_count', '?')} 人")
    if scenario.get("has_children"):
        print(f"   小孩：{scenario.get('children_age', '?')} 岁")
    if scenario.get("dietary_restrictions"):
        print(f"   饮食限制：{', '.join(scenario['dietary_restrictions'])}")
    if scenario.get("activity_preferences"):
        print(f"   活动偏好：{', '.join(scenario['activity_preferences'])}")


def print_plan(plan_text: str):
    """打印方案"""
    print(f"\n{'─' * 50}")
    print("  📋 初步方案")
    print(f"{'─' * 50}\n")
    print(plan_text)
    print(f"\n{'─' * 50}")


def print_execution_results(results: list[dict]):
    """打印执行结果"""
    print(f"\n{'─' * 50}")
    print("  ✅ 执行结果汇总")
    print(f"{'─' * 50}\n")

    for r in results:
        tool = r["tool"]
        result = r["result"]
        status = result.get("status", "?")
        status_emoji = "✅" if status == "success" else "⚠️"

        if tool == "make_reservation":
            print(f"  {status_emoji} 预约：{result.get('message', '未知')}")
        elif tool == "order_cake_or_flowers":
            print(f"  {status_emoji} 配送：{result.get('status_text', '已下单')}")
        elif tool == "check_reservation":
            status_text = result.get("status", "?")
            if status_text == "available":
                print(f"  ✅ 空位检查：有空位")
            elif status_text == "waiting":
                print(f"  ⏳ 空位检查：需排队 {result.get('waiting_time_minutes', '?')} 分钟")
            else:
                print(f"  ❌ 空位检查：已满")
        else:
            print(f"  {status_emoji} {tool} → {status}")


def print_summary(summary: str):
    """打印总结消息"""
    print(f"\n{'─' * 50}")
    print("  📱 发送给家人的消息")
    print(f"{'─' * 50}\n")
    print(summary)
    print()


def main():
    print_banner()

    # 检查 Mock 模式
    if "--mock" in sys.argv:
        config.USE_MOCK_LLM = True
        print("  🟡 已强制启用 Mock 模式\n")

    # 获取用户输入
    if len(sys.argv) > 1 and not sys.argv[1].startswith("--"):
        user_input = " ".join(arg for arg in sys.argv[1:] if not arg.startswith("--"))
    else:
        user_input = input("\n💬 请输入你的需求：\n> ").strip()

    if not user_input:
        print("❌ 输入不能为空")
        return

    # 初始化 Agent
    agent = Agent()

    # ── 阶段1：场景分析 ──
    print("\n" + "─" * 50)
    print("  阶段 1/5：理解需求")
    print("─" * 50)
    scenario = agent.analyze_scenario(user_input)
    print_scenario_info(scenario)

    # ── 阶段2：规划方案 ──
    print("\n" + "─" * 50)
    print("  阶段 2/5：规划方案")
    print("─" * 50)
    plan = agent.plan_and_confirm()
    print_plan(plan)

    # ── 阶段3：方案选择 + 确认 ──
    print("\n" + "─" * 50)
    print("  阶段 3/5：方案确认")
    print("─" * 50)

    def detect_plans(text):
        """检测方案文本中的方案一/二/三"""
        names = []
        for m in re.finditer(r"方案[一二三]", text):
            name = m.group()
            if name not in names:
                names.append(name)
        return names

    def show_confirm_menu():
        """显示确认菜单，返回 True=确认执行 / False=需要重新展示方案"""
        while True:
            choice = input("\n  [1] ✅ 确认执行\n"
                           "  [2] ✏️  提出修改意见\n"
                           "  [3] 🔄 重新规划\n"
                           "> ").strip()
            if choice == "1":
                print("  ✅ 方案已确认，开始执行！")
                return True
            elif choice == "2":
                feedback = input("  请告诉我们想怎么修改：\n  > ").strip()
                if feedback:
                    return feedback
            elif choice == "3":
                return "重新规划"
            print("  请输入 1、2 或 3")

    # 主确认循环
    confirmed = False
    while not confirmed:
        # 检测多方案 → 先选方案
        plan_names = detect_plans(plan)
        if len(plan_names) >= 2:
            print("\n📌 有多个方案，请选择一项：")
            for i, name in enumerate(plan_names):
                print(f"  [{i+1}] {name}")
            print(f"  [{len(plan_names)+1}] ✏️  我自己描述")

            choice = input("\n  选择 > ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(plan_names):
                chosen = plan_names[int(choice) - 1]
                print(f"  ✅ 已选择 {chosen}")
                agent.messages.append({"role": "user", "content": f"我选择{chosen}，请按这个方案执行"})
            elif choice.isdigit() and int(choice) == len(plan_names) + 1:
                feedback = input("  请告诉我们想怎么修改：\n  > ").strip()
                plan = agent.refine_plan(feedback)
                print_plan(plan)
                continue
            else:
                print(f"  请输入 1-{len(plan_names)+1}")
                continue

        # 显示确认菜单
        result = show_confirm_menu()
        if result is True:
            confirmed = True
        elif result == "重新规划":
            print("  🔄 重新规划中...")
            plan = agent.refine_plan("请重新规划一个完全不同的方案")
            print_plan(plan)
        else:  # 修改意见
            plan = agent.refine_plan(result)
            print_plan(plan)

    # ── 阶段4：执行 ──
    print("\n" + "─" * 50)
    print("  阶段 4/5：执行预订")
    print("─" * 50)
    results = agent.execute_plan()
    print_execution_results(results)

    # ── 阶段5：总结 ──
    print("\n" + "─" * 50)
    print("  阶段 5/5：生成总结")
    print("─" * 50)
    summary = agent.generate_summary()
    print_summary(summary)

    # 结束
    print("=" * 58)
    print("  🎉 安排完成！祝你们玩得开心！")
    print("=" * 58)


if __name__ == "__main__":
    main()
