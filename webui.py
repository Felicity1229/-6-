"""
美团生活规划助手 - Web UI
FastAPI 后端，提供聊天 API + 静态页面
"""
import uuid
import json
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

from agent import Agent

app = FastAPI(title="美团生活规划助手")

# ── 会话存储（含阶段追踪） ──
sessions: dict[str, dict] = {}  # {session_id: {"agent": Agent, "stage": "new"|"plan"|"executed"|"done"}}


# ── API ──

@app.get("/", response_class=HTMLResponse)
async def index():
    """返回前端页面"""
    with open("templates/index.html", encoding="utf-8") as f:
        return f.read()


@app.post("/api/chat")
async def chat(request: Request):
    """
    聊天 API（两轮对话）

    第一轮：用户发需求 → 返回场景分析 + 方案
    第二轮：用户确认/修改 → 返回执行结果 + 总结
    """
    body = await request.json()
    session_id = body.get("session_id", "")
    message = body.get("message", "")
    action = body.get("action", "")       # "confirm" 或 "revise"
    feedback = body.get("feedback", "")   # 修改意见

    # 创建或恢复会话
    if not session_id or session_id not in sessions:
        session_id = str(uuid.uuid4())[:8]
        sessions[session_id] = {"agent": Agent(), "stage": "new"}

    session = sessions[session_id]
    agent: Agent = session["agent"]

    # ── 执行后追加请求（如加蛋糕、改时间）──
    if message and not action and session["stage"] in ("executed", "done"):
        result = agent.handle_followup(message)
        return {
            "session_id": session_id,
            "stage": "followup",
            "execution": result.get("results", []),
            "message": result.get("message", ""),
        }

    # ── 第一轮：用户发需求 → 分析 + 规划 ──
    if message and not action:
        scenario = agent.analyze_scenario(message)
        plan = agent.plan_and_confirm()
        session["stage"] = "plan"

        return {
            "session_id": session_id,
            "stage": "plan",
            "scenario": scenario,
            "plan": plan,
        }

    # ── 第二轮：用户确认 → 执行（不总结） ──
    if action == "confirm":
        plan_choice = body.get("plan_choice", "")
        if plan_choice:
            agent.messages.append({"role": "user", "content": f"我选择{plan_choice}，请按这个方案执行"})
        exec_result = agent.execute_plan(plan_choice)
        session["stage"] = "executed"
        return {
            "session_id": session_id,
            "stage": "executed",
            "execution": exec_result.get("results", []),
            "message": exec_result.get("message", ""),
        }

    # ── 用户修改方案 → 重新规划 ──
    if action == "revise" and feedback:
        plan = agent.refine_plan(feedback)
        session["stage"] = "plan"
        return {
            "session_id": session_id,
            "stage": "plan",
            "plan": plan,
        }

    # ── 用户点击"发送给朋友" → 生成总结 ──
    if action == "summarize":
        summary = agent.generate_summary()
        session["stage"] = "done"
        return {
            "session_id": session_id,
            "stage": "done",
            "summary": summary,
        }

    return {"error": "无效请求"}


if __name__ == "__main__":
    import sys, io, socket
    if sys.stdout.encoding and sys.stdout.encoding.lower() in ("gbk", "gb2312"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    def port_free(port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("0.0.0.0", port))
                return True
            except OSError:
                return False

    port = 8001
    for _ in range(5):
        if port_free(port):
            print(f"  Open browser: http://localhost:{port}")
            uvicorn.run(app, host="0.0.0.0", port=port)
            break
        print(f"  端口 {port} 被占用，尝试 {port + 1}...")
        port += 1
    else:
        print("  -- 无法找到可用端口，请手动关闭占用端口的进程")
