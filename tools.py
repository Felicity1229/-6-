"""
美团生活规划 Agent — 工具定义 + Mock API + 执行引擎

本文件包含：
  1. 6 个工具的 OpenAI Function Calling 定义
  2. 完整的 Mock API 实现（模拟美团/高德等服务）
  3. 工具执行引擎（含别名映射、参数修正、异常处理）

可被 agent.py 直接 import 使用。
"""
import json
import random
from typing import Any, Optional

# ═══════════════════════════════════════════════════════════════
# Part 1: 工具定义（OpenAI Function Calling 格式）
# ═══════════════════════════════════════════════════════════════

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    # ── Tool 1: 搜索活动 ──
    {
        "type": "function",
        "function": {
            "name": "search_activities",
            "description": (
                "搜索游玩活动，按类型和家庭友好度筛选。"
                "用于规划阶段的第1步：根据场景确定下午做什么。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "activity_type": {
                        "type": "string",
                        "description": "活动类型：亲子（适合带小孩）、文艺（展览/手作）、户外（公园/骑行/漫步）、潮玩（密室/剧本杀/KTV/桌游）",
                    },
                    "family_friendly": {
                        "type": "boolean",
                        "description": "是否必须适合家庭（有小孩时传 true）",
                    },
                    "max_distance_km": {
                        "type": "number",
                        "description": "最大距离（公里），默认 5km。市中心区域建议 3km 以内",
                    },
                },
                "required": ["activity_type"],
            },
        },
    },
    # ── Tool 2: 搜索餐厅 ──
    {
        "type": "function",
        "function": {
            "name": "search_restaurants",
            "description": (
                "搜索符合条件的餐厅，按菜系、人数、低卡需求过滤。"
                "用于规划阶段的第2步：确定去哪里吃饭。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "cuisine_type": {
                        "type": "string",
                        "description": "菜系类型：中餐、西餐、轻食、火锅、烧烤、日料、小吃、融合菜、酒吧/小酒馆",
                    },
                    "people_count": {
                        "type": "integer",
                        "description": "用餐人数，影响餐厅推荐（太小坐不下，太大没位）",
                    },
                    "low_calorie": {
                        "type": "boolean",
                        "description": "是否要求低卡/健康菜单（减肥、素食场景传 true）",
                    },
                    "max_distance_km": {
                        "type": "number",
                        "description": "最大距离（公里），默认 5km",
                    },
                },
                "required": ["cuisine_type", "people_count"],
            },
        },
    },
    # ── Tool 3: 查询路线耗时 ──
    {
        "type": "function",
        "function": {
            "name": "get_route_time",
            "description": (
                "查询两点之间的路线和预计耗时。"
                "用于规划阶段第3步：验证活动→餐厅的时间衔接是否合理。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "from_address": {
                        "type": "string",
                        "description": "出发地（地址或地点名称，如「乐乐亲子乐园」）",
                    },
                    "to_address": {
                        "type": "string",
                        "description": "目的地（地址或地点名称，如「轻食主义沙拉馆」）",
                    },
                    "mode": {
                        "type": "string",
                        "description": "出行方式：driving（开车，约30km/h+停车）、walking（步行，约5km/h）、transit（公交/地铁，约20km/h+等车）",
                    },
                },
                "required": ["from_address", "to_address"],
            },
        },
    },
    # ── Tool 4: 检查空位 ──
    {
        "type": "function",
        "function": {
            "name": "check_reservation",
            "description": (
                "检查餐厅在指定时间是否有空位。返回 available / waiting / full。"
                "⚠️ 必须在 make_reservation 之前调用！"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "restaurant_name": {
                        "type": "string",
                        "description": "餐厅名称（需和 search_restaurants 返回的 name 一致）",
                    },
                    "datetime": {
                        "type": "string",
                        "description": "预计用餐时间，如「17:00」",
                    },
                    "people_count": {
                        "type": "integer",
                        "description": "用餐人数",
                    },
                },
                "required": ["restaurant_name", "datetime", "people_count"],
            },
        },
    },
    # ── Tool 5: 预约餐厅 ──
    {
        "type": "function",
        "function": {
            "name": "make_reservation",
            "description": (
                "完成餐厅预约（需先 check_reservation 确认有空位）。"
                "可附带特殊要求如儿童椅、少油等。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "restaurant_name": {
                        "type": "string",
                        "description": "餐厅名称",
                    },
                    "datetime": {
                        "type": "string",
                        "description": "用餐时间",
                    },
                    "people_count": {
                        "type": "integer",
                        "description": "用餐人数",
                    },
                    "contact_phone": {
                        "type": "string",
                        "description": "联系电话（11位手机号）",
                    },
                    "special_requests": {
                        "type": "string",
                        "description": "特殊要求，如「需要儿童椅」「少油少盐」「靠窗位置」",
                    },
                },
                "required": ["restaurant_name", "datetime", "people_count", "contact_phone"],
            },
        },
    },
    # ── Tool 6: 下单蛋糕/鲜花 ──
    {
        "type": "function",
        "function": {
            "name": "order_cake_or_flowers",
            "description": (
                "下单蛋糕或鲜花配送，送到指定餐厅。"
                "用于惊喜安排：家庭场景送蛋糕，朋友场景送鲜花。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "item_type": {
                        "type": "string",
                        "description": "物品类型：cake（蛋糕）或 flowers（鲜花）",
                    },
                    "restaurant_name": {
                        "type": "string",
                        "description": "配送地址（餐厅名称，需已预约的餐厅）",
                    },
                    "delivery_time": {
                        "type": "string",
                        "description": "期望送达时间，建议比用餐结束早 30 分钟",
                    },
                    "message": {
                        "type": "string",
                        "description": "卡片留言，如「老婆辛苦啦！」",
                    },
                    "preference": {
                        "type": "string",
                        "description": "偏好说明：蛋糕口味（水果/慕斯）或花材偏好",
                    },
                },
                "required": ["item_type", "restaurant_name", "delivery_time", "message"],
            },
        },
    },
]


# ═══════════════════════════════════════════════════════════════
# Part 2: Mock API 实现
# ═══════════════════════════════════════════════════════════════

# ── 2.1 餐厅数据 ──

_RESTAURANT_DB: dict[str, list[dict]] = {
    "中餐": [
        {"name": "川味观", "address": "人民路456号", "distance_km": 1.8, "avg_price": 75,
         "has_low_calorie_menu": False, "opening_hours": "11:00-23:00", "rating": 4.5,
         "tags": ["川菜", "聚餐"]},
        {"name": "粤港茶餐厅", "address": "中山路200号", "distance_km": 3.0, "avg_price": 80,
         "has_low_calorie_menu": True, "opening_hours": "10:00-22:00", "rating": 4.6,
         "tags": ["粤菜", "茶点", "清淡"]},
        {"name": "老北京炸酱面馆", "address": "鼓楼大街78号", "distance_km": 2.1, "avg_price": 45,
         "has_low_calorie_menu": False, "opening_hours": "09:00-22:00", "rating": 4.2,
         "tags": ["面食", "小吃"]},
    ],
    "西餐": [
        {"name": "牛排工坊", "address": "金融街C座2楼", "distance_km": 2.5, "avg_price": 150,
         "has_low_calorie_menu": False, "opening_hours": "11:30-22:00", "rating": 4.7,
         "tags": ["西餐", "牛排"]},
        {"name": "意面小馆", "address": "文艺路66号", "distance_km": 1.5, "avg_price": 68,
         "has_low_calorie_menu": False, "opening_hours": "11:00-21:30", "rating": 4.3,
         "tags": ["意面", "休闲"]},
    ],
    "轻食": [
        {"name": "轻食主义沙拉馆", "address": "朝阳路123号", "distance_km": 2.3, "avg_price": 68,
         "has_low_calorie_menu": True, "opening_hours": "10:00-21:00", "rating": 4.4,
         "tags": ["轻食", "沙拉", "健康"]},
        {"name": "绿野仙踪健康餐", "address": "幸福里888号", "distance_km": 3.1, "avg_price": 85,
         "has_low_calorie_menu": True, "opening_hours": "11:00-22:00", "rating": 4.5,
         "tags": ["健康餐", "低卡", "有机"]},
        {"name": "蔬食实验室", "address": "创意产业园9号", "distance_km": 4.0, "avg_price": 55,
         "has_low_calorie_menu": True, "opening_hours": "10:30-20:30", "rating": 4.1,
         "tags": ["素食", "创意"]},
    ],
    "火锅": [
        {"name": "海底捞(朝阳店)", "address": "朝阳北路77号", "distance_km": 3.5, "avg_price": 120,
         "has_low_calorie_menu": False, "opening_hours": "10:00-04:00", "rating": 4.8,
         "tags": ["火锅", "服务好"]},
        {"name": "重庆老灶火锅", "address": "南大街12号", "distance_km": 2.8, "avg_price": 95,
         "has_low_calorie_menu": False, "opening_hours": "11:00-23:00", "rating": 4.6,
         "tags": ["火锅", "辣"]},
    ],
    "烧烤": [
        {"name": "很久以前烤串", "address": "夜市街88号", "distance_km": 2.0, "avg_price": 90,
         "has_low_calorie_menu": False, "opening_hours": "16:00-02:00", "rating": 4.5,
         "tags": ["烧烤", "夜宵"]},
        {"name": "聚点烧烤工坊", "address": "学府路55号", "distance_km": 1.5, "avg_price": 85,
         "has_low_calorie_menu": False, "opening_hours": "17:00-01:00", "rating": 4.4,
         "tags": ["烧烤", "聚会", "精酿"]},
    ],
    "日料": [
        {"name": "鮨鲜日料", "address": "万象城B1层", "distance_km": 2.2, "avg_price": 130,
         "has_low_calorie_menu": True, "opening_hours": "11:30-21:30", "rating": 4.7,
         "tags": ["日料", "刺身", "精致"]},
        {"name": "一楽拉面", "address": "动漫城1楼", "distance_km": 1.0, "avg_price": 48,
         "has_low_calorie_menu": False, "opening_hours": "10:00-22:00", "rating": 4.3,
         "tags": ["拉面", "日式", "快餐"]},
    ],
    "融合菜": [
        {"name": "花厨创意餐厅", "address": "创意产业园10号", "distance_km": 2.5, "avg_price": 110,
         "has_low_calorie_menu": True, "opening_hours": "11:00-21:00", "rating": 4.6,
         "tags": ["融合菜", "网红", "约会"]},
        {"name": "半山私房菜", "address": "山顶路8号", "distance_km": 4.5, "avg_price": 150,
         "has_low_calorie_menu": False, "opening_hours": "11:00-20:30", "rating": 4.8,
         "tags": ["私房菜", "精致", "景观"]},
    ],
    "酒吧/小酒馆": [
        {"name": "巷里小酒馆", "address": "后街酒吧一条街", "distance_km": 2.0, "avg_price": 60,
         "has_low_calorie_menu": False, "opening_hours": "18:00-02:00", "rating": 4.5,
         "tags": ["小酒馆", "精酿", "聊天"]},
        {"name": "微醺清吧", "address": "滨江道88号", "distance_km": 3.2, "avg_price": 75,
         "has_low_calorie_menu": False, "opening_hours": "19:00-02:00", "rating": 4.3,
         "tags": ["清吧", "鸡尾酒", "驻唱"]},
    ],
    "小吃": [
        {"name": "城隍庙小吃街", "address": "城隍庙广场", "distance_km": 1.2, "avg_price": 35,
         "has_low_calorie_menu": False, "opening_hours": "10:00-22:00", "rating": 4.3,
         "tags": ["小吃", "多样", "实惠"]},
        {"name": "南锣鼓巷小吃集市", "address": "南锣鼓巷", "distance_km": 2.8, "avg_price": 40,
         "has_low_calorie_menu": False, "opening_hours": "09:00-23:00", "rating": 4.4,
         "tags": ["小吃", "文艺", "特色"]},
    ],
}

# ── 2.2 活动数据 ──

_ACTIVITY_DB: dict[str, list[dict]] = {
    "亲子": [
        {"name": "乐乐亲子乐园", "address": "儿童公园内", "duration_minutes": 120,
         "price_per_person": 80, "age_limit": "3-8岁", "distance_km": 2.5, "rating": 4.6,
         "tags": ["游乐", "亲子", "户外"]},
        {"name": "自然博物馆", "address": "文化路1号", "duration_minutes": 90,
         "price_per_person": 30, "age_limit": "全年龄段", "distance_km": 4.2, "rating": 4.7,
         "tags": ["科普", "室内", "亲子"]},
        {"name": "动物园", "address": "西郊路200号", "duration_minutes": 150,
         "price_per_person": 50, "age_limit": "全年龄段", "distance_km": 5.0, "rating": 4.5,
         "tags": ["动物", "户外", "亲子"]},
        {"name": "科技馆", "address": "市民中心B区", "duration_minutes": 120,
         "price_per_person": 40, "age_limit": "4岁以上", "distance_km": 3.5, "rating": 4.8,
         "tags": ["科普", "室内", "互动"]},
    ],
    "文艺": [
        {"name": "沉浸式艺术展", "address": "798艺术区", "duration_minutes": 90,
         "price_per_person": 120, "age_limit": "全年龄段", "distance_km": 3.8, "rating": 4.6,
         "tags": ["艺术", "展览", "拍照"]},
        {"name": "手作陶艺体验", "address": "创意市集3楼", "duration_minutes": 120,
         "price_per_person": 88, "age_limit": "12岁以上", "distance_km": 2.0, "rating": 4.4,
         "tags": ["手工", "体验", "文艺"]},
        {"name": "脱口秀开放麦", "address": "开心剧场", "duration_minutes": 90,
         "price_per_person": 69, "age_limit": "16岁以上", "distance_km": 2.8, "rating": 4.7,
         "tags": ["喜剧", "演出", "朋友"]},
        {"name": "猫咖/狗咖", "address": "小巷子15号", "duration_minutes": 60,
         "price_per_person": 45, "age_limit": "全年龄段", "distance_km": 1.5, "rating": 4.3,
         "tags": ["宠物", "休闲", "室内"]},
        {"name": "网红打卡咖啡厅", "address": "艺术区B座", "duration_minutes": 60,
         "price_per_person": 35, "age_limit": "全年龄段", "distance_km": 2.0, "rating": 4.4,
         "tags": ["网红", "拍照", "下午茶"]},
    ],
    "户外": [
        {"name": "滨江公园散步", "address": "滨江大道", "duration_minutes": 60,
         "price_per_person": 0, "age_limit": "全年龄段", "distance_km": 1.0, "rating": 4.5,
         "tags": ["免费", "散步", "风景"]},
        {"name": "城市骑行", "address": "共享单车沿江线", "duration_minutes": 90,
         "price_per_person": 15, "age_limit": "全年龄段", "distance_km": 0.5, "rating": 4.2,
         "tags": ["运动", "户外"]},
        {"name": "森林公园", "address": "北郊森林公园", "duration_minutes": 180,
         "price_per_person": 20, "age_limit": "全年龄段", "distance_km": 6.0, "rating": 4.7,
         "tags": ["自然", "徒步", "户外"]},
        {"name": "Citywalk城市漫步", "address": "老城区历史街道", "duration_minutes": 90,
         "price_per_person": 0, "age_limit": "全年龄段", "distance_km": 1.2, "rating": 4.6,
         "tags": ["免费", "文艺", "拍照"]},
    ],
    "潮玩": [
        {"name": "X先生密室逃脱", "address": "市中心大厦B2", "duration_minutes": 60,
         "price_per_person": 88, "age_limit": "12岁以上", "distance_km": 1.8, "rating": 4.8,
         "tags": ["密室", "烧脑", "组队"]},
        {"name": "戏精剧本杀推理馆", "address": "文化广场3楼", "duration_minutes": 120,
         "price_per_person": 78, "age_limit": "16岁以上", "distance_km": 2.5, "rating": 4.6,
         "tags": ["剧本杀", "角色扮演", "推理"]},
        {"name": "唱响KTV", "address": "购物中心5楼", "duration_minutes": 120,
         "price_per_person": 55, "age_limit": "全年龄段", "distance_km": 1.5, "rating": 4.3,
         "tags": ["KTV", "唱歌"]},
        {"name": "桌游根据地", "address": "大学城商业街2楼", "duration_minutes": 90,
         "price_per_person": 35, "age_limit": "全年龄段", "distance_km": 2.0, "rating": 4.5,
         "tags": ["桌游", "聚会", "休闲"]},
        {"name": "室内卡丁车", "address": "国际会展中心B1", "duration_minutes": 45,
         "price_per_person": 100, "age_limit": "14岁以上", "distance_km": 4.5, "rating": 4.7,
         "tags": ["竞速", "刺激", "运动"]},
    ],
}

# ── 2.3 蛋糕/鲜花商品数据 ──

_ITEM_DB: dict[str, list[dict]] = {
    "cake": [
        {"name": "8寸水果蛋糕", "price": 168},
        {"name": "6寸慕斯蛋糕", "price": 128},
        {"name": "杯子蛋糕礼盒(6个)", "price": 88},
    ],
    "flowers": [
        {"name": "混搭鲜花束", "price": 99},
        {"name": "玫瑰花束(11枝)", "price": 168},
        {"name": "向日葵花束", "price": 79},
    ],
}


# ── 2.4 Mock API 函数 ──

def search_restaurants(
    cuisine_type: str,
    people_count: int,
    low_calorie: Optional[bool] = None,
    max_distance_km: float = 5.0,
) -> dict:
    """
    搜索符合条件的餐厅。

    Args:
        cuisine_type: 菜系类型（支持中餐/西餐/轻食/火锅/烧烤/日料/小吃/融合菜/酒吧）
        people_count: 用餐人数
        low_calorie: 是否要求低卡菜单
        max_distance_km: 距离上限（公里）

    Returns:
        {"status": "success", "restaurants": [...], "total_found": N}

    设计说明：
        - 支持模糊匹配（如用户说「火锅店」，匹配到「火锅」分类）
        - 未匹配到分类时，兜底返回距离最近的 3 家
        - 结果按评分降序 + 距离过滤
    """
    # 模糊匹配菜系（双向包含）
    matched: list[dict] = []
    for key, restaurants in _RESTAURANT_DB.items():
        if cuisine_type in key or key in cuisine_type:
            matched.extend(restaurants)

    # 兜底：未匹配到时返回距离最近的 3 家
    if not matched:
        all_restaurants: list[dict] = []
        for r_list in _RESTAURANT_DB.values():
            all_restaurants.extend(r_list)
        all_restaurants.sort(key=lambda r: r["distance_km"])
        matched = all_restaurants[:3]

    # 过滤器：低卡
    if low_calorie:
        matched = [r for r in matched if r["has_low_calorie_menu"]]

    # 过滤器：距离
    matched = [r for r in matched if r["distance_km"] <= max_distance_km]

    # 按评分降序，返回 top 5
    matched.sort(key=lambda r: r["rating"], reverse=True)

    return {
        "status": "success",
        "restaurants": matched[:5],
        "total_found": len(matched),
    }


def search_activities(
    activity_type: str,
    family_friendly: Optional[bool] = None,
    max_distance_km: float = 5.0,
) -> dict:
    """
    搜索游玩活动。

    Args:
        activity_type: 活动类型（亲子/文艺/户外/潮玩）
        family_friendly: 是否适合家庭
        max_distance_km: 距离上限（公里）

    Returns:
        {"status": "success", "activities": [...], "total_found": N}

    设计说明：
        - family_friendly 时优先推荐「全年龄段」或「3-x 岁」的活动
        - 距离过滤 + 评分降序
        - 返回 top 4 供 LLM 选择
    """
    matched: list[dict] = []
    for key, activities in _ACTIVITY_DB.items():
        if activity_type in key or key in activity_type:
            matched.extend(activities)

    # 兜底
    if not matched:
        all_activities: list[dict] = []
        for a_list in _ACTIVITY_DB.values():
            all_activities.extend(a_list)
        all_activities.sort(key=lambda a: a["distance_km"])
        matched = all_activities[:3]

    # 过滤器：距离
    matched = [a for a in matched if a["distance_km"] <= max_distance_km]

    # 排序：family_friendly 优先
    if family_friendly:
        matched.sort(
            key=lambda a: 0
            if ("全年龄段" in a["age_limit"] or "3-" in a["age_limit"])
            else 1
        )

    # 按评分降序，返回 top 4
    matched.sort(key=lambda a: a["rating"], reverse=True)
    return {
        "status": "success",
        "activities": matched[:4],
        "total_found": len(matched),
    }


def get_route_time(
    from_address: str,
    to_address: str,
    mode: str = "driving",
) -> dict:
    """
    查询两点之间的路线和预计时间。

    Args:
        from_address: 出发地址/地点名称
        to_address: 目的地址/地点名称
        mode: 出行方式（driving / walking / transit）

    Returns:
        {"status": "success", "duration_minutes": N, "distance_km": X.X, "mode": "..."}

    设计说明：
        - 用地址 hash 模拟确定性随机（同一对地址永远返回相同结果）
        - driving ≈ 30km/h + 5min 停车；walking ≈ 5km/h；transit ≈ 20km/h + 10min 等车
    """
    seed = hash(from_address + to_address)
    rng = random.Random(seed)

    dist = round(rng.uniform(0.5, 6.0), 1)

    if mode == "walking":
        duration = int(dist / 5 * 60)          # ~5 km/h
    elif mode == "transit":
        duration = int(dist / 20 * 60 + 10)    # ~20 km/h + 等车
    else:  # driving
        duration = int(dist / 30 * 60 + 5)     # ~30 km/h + 停车

    return {
        "status": "success",
        "duration_minutes": max(duration, 5),
        "distance_km": dist,
        "mode": mode,
        "from": from_address,
        "to": to_address,
    }


def check_reservation(
    restaurant_name: str,
    datetime: str,
    people_count: int,
) -> dict:
    """
    检查餐厅指定时间是否有空位。

    Args:
        restaurant_name: 餐厅名称
        datetime: 用餐时间（如 "17:00"）
        people_count: 用餐人数

    Returns:
        三种状态：
        - {"status": "available", "available_slots": [...], "waiting_time_minutes": 0}
        - {"status": "waiting", "available_slots": [], "waiting_time_minutes": N, "queue_number": N}
        - {"status": "full", "available_slots": [], "waiting_time_minutes": 0, "message": "当日已满"}

    设计说明：
        - 轻食/沙拉/小吃/面馆类餐厅 80% 概率有空位（模拟真实场景）
        - 热门餐厅（火锅/烧烤等）30% 有空位 / 30% 需排队 / 40% 满位
        - 使用确定性随机（seed = 餐厅名+时间+人数），同参数永远返回相同结果
    """
    seed = hash(restaurant_name + datetime + str(people_count))
    rng = random.Random(seed)

    # 轻食/小吃类餐厅容易有空位
    easy_keywords = ["轻食", "沙拉", "小吃", "面馆"]
    is_easy = any(kw in restaurant_name for kw in easy_keywords)

    if is_easy:
        if rng.random() < 0.8:
            return {
                "status": "available",
                "available_slots": [f"{h}:00" for h in range(14, 21)][:3],
                "waiting_time_minutes": 0,
            }
        else:
            return {
                "status": "available",
                "available_slots": ["15:00", "15:30"],
                "waiting_time_minutes": 0,
            }

    # 热门餐厅：有空/排队/满位 的概率分布
    roll = rng.random()
    if roll < 0.3:
        return {"status": "available", "available_slots": ["14:00", "20:00"], "waiting_time_minutes": 0}
    elif roll < 0.6:
        return {
            "status": "waiting",
            "available_slots": [],
            "waiting_time_minutes": 20 + int(roll * 30),
            "queue_number": int(roll * 10) + 1,
        }
    else:
        return {"status": "full", "available_slots": [], "waiting_time_minutes": 0, "message": "当日已满"}


def make_reservation(
    restaurant_name: str,
    datetime: str,
    people_count: int,
    contact_phone: str,
    special_requests: Optional[str] = "",
) -> dict:
    """
    完成餐厅预约。

    Args:
        restaurant_name: 餐厅名称
        datetime: 用餐时间
        people_count: 用餐人数
        contact_phone: 联系电话
        special_requests: 特殊要求（儿童椅、少油等）

    Returns:
        {"status": "success", "reservation_id": "RES_XXXXXX", "message": "..."}

    设计说明：
        - 始终返回 success（假设 check_reservation 已通过）
        - reservation_id 由参数 hash 生成，同一请求幂等
        - cancel_deadline 为当天中午 12:00（模拟美团取消规则）
    """
    res_id = f"RES_{hash(restaurant_name + datetime + contact_phone) % 1000000:06d}"
    return {
        "status": "success",
        "reservation_id": res_id,
        "restaurant": restaurant_name,
        "datetime": datetime,
        "people_count": people_count,
        "message": f"已成功预约 {restaurant_name}，{datetime}，{people_count} 位",
        "cancel_deadline": "2026-05-31 12:00:00",
    }


def order_cake_or_flowers(
    item_type: str,
    restaurant_name: str,
    delivery_time: str,
    message: str,
    preference: Optional[str] = "",
) -> dict:
    """
    下单蛋糕或鲜花，配送到指定餐厅。

    Args:
        item_type: "cake" 或 "flowers"
        restaurant_name: 配送地址（餐厅名称）
        delivery_time: 期望送达时间
        message: 卡片留言
        preference: 口味或花材偏好

    Returns:
        {"status": "success", "order_id": "ORDER_XXXXXX", "item_name": "...", "price": N, ...}

    设计说明：
        - 优先选择偏好匹配的商品（preference 包含「水果」选水果蛋糕）
        - 如果未匹配，默认选第一个（8寸水果蛋糕 / 混搭鲜花束）
        - order_id 由参数 hash 生成，同一请求幂等
    """
    items = _ITEM_DB.get(item_type, _ITEM_DB["cake"])

    # 按偏好匹配
    chosen = items[0]
    if preference:
        for item in items:
            if preference in item["name"]:
                chosen = item
                break

    return {
        "status": "success",
        "order_id": f"ORDER_{hash(item_type + delivery_time + message) % 1000000:06d}",
        "item_name": chosen["name"],
        "price": chosen["price"],
        "delivery_address": restaurant_name,
        "estimated_delivery_time": delivery_time,
        "message_on_card": message,
        "status_text": f"已下单 {chosen['name']}，预计 {delivery_time} 送达 {restaurant_name}",
    }


# ═══════════════════════════════════════════════════════════════
# Part 3: 工具执行引擎
# ═══════════════════════════════════════════════════════════════

# ── 3.1 工具名 → 函数映射 ──

TOOL_FUNCTION_MAP: dict[str, Any] = {
    "search_restaurants": search_restaurants,
    "search_activities": search_activities,
    "get_route_time": get_route_time,
    "check_reservation": check_reservation,
    "make_reservation": make_reservation,
    "order_cake_or_flowers": order_cake_or_flowers,
}

# ── 3.2 LLM 幻觉别名映射 ──
# LLM 在 Function Calling 时偶尔会编造工具名或参数名。
# 此表将常见错误映射到正确名称，避免调用失败。

_TOOL_ALIASES: dict[str, str] = {
    # 工具名别名
    "check_restaurant_availability": "check_reservation",
    "search_restaurant": "search_restaurants",
    "search_place": "search_restaurants",
    "book_restaurant": "make_reservation",
    "reserve_restaurant": "make_reservation",
    "order_food": "order_cake_or_flowers",
    "order_cake": "order_cake_or_flowers",
    "order_flowers": "order_cake_or_flowers",
    "calculate_route": "get_route_time",
    "query_route": "get_route_time",
    "search_route": "get_route_time",
    "check_availability": "check_reservation",
    "search_event": "search_activities",
    "search_attractions": "search_activities",
}


def _normalize_params(name: str, args: dict) -> dict:
    """
    参数修正：LLM 有时传的参数名和工具定义不一致。
    例如传 date+time 而不是 datetime，传 phone 而不是 contact_phone。
    """
    # check_reservation / make_reservation: date + time → datetime
    if name in ("check_reservation", "make_reservation"):
        if "date" in args and "time" in args:
            args["datetime"] = f"{args.pop('date')} {args.pop('time')}"
        elif "date" in args and "datetime" not in args:
            args["datetime"] = args.pop("date")

    # make_reservation: phone → contact_phone
    if name == "make_reservation" and "phone" in args and "contact_phone" not in args:
        args["contact_phone"] = args.pop("phone")

    # search_restaurants: cuisine → cuisine_type
    if name == "search_restaurants" and "cuisine" in args and "cuisine_type" not in args:
        args["cuisine_type"] = args.pop("cuisine")

    # search_activities: type → activity_type
    if name == "search_activities" and "type" in args and "activity_type" not in args:
        args["activity_type"] = args.pop("type")

    # get_route_time: from + to → from_address + to_address
    if name == "get_route_time":
        if "from" in args and "from_address" not in args:
            args["from_address"] = args.pop("from")
        if "to" in args and "to_address" not in args:
            args["to_address"] = args.pop("to")

    # order_cake_or_flowers: type → item_type
    if name == "order_cake_or_flowers" and "type" in args and "item_type" not in args:
        args["item_type"] = args.pop("type")

    return args


def execute_tool(name: str, args: dict, verbose: bool = True) -> dict:
    """
    执行一个工具调用，包含完整的容错机制。

    容错策略（按优先级）：
        1. 工具名别名映射：LLM 编造的工具名 → 正确的工具名
        2. 参数名修正：date+time → datetime, phone → contact_phone 等
        3. 未知工具返回 error dict 而非抛异常
        4. 执行异常捕获后返回 error dict，不中断主循环

    Args:
        name: 工具名称（可能是 LLM 编造的别名）
        args: 工具参数（可能是非标准参数名）
        verbose: 是否打印执行日志到 stdout

    Returns:
        {"status": "success", ...} 或 {"error": "错误信息"}
    """
    # Step 1: 别名映射
    resolved_name = _TOOL_ALIASES.get(name, name)

    # Step 2: 参数修正
    args = _normalize_params(resolved_name, args)

    # Step 3: 查找函数
    func = TOOL_FUNCTION_MAP.get(resolved_name)
    if func is None:
        error_result = {"error": f"未知工具: {name}（解析为 {resolved_name}）"}
        if verbose:
            print(f"  ❌ {name} → 未知工具")
        return error_result

    # Step 4: 执行
    try:
        result = func(**args)
        # 把解析后的真实工具名注入 result，前端/Agent 可据此做精确匹配
        result["_tool"] = resolved_name
        if verbose:
            _log_execution(resolved_name, args, result)
        return result
    except TypeError as e:
        # 参数不匹配（例如缺 required 参数或多传了未定义参数）
        error_result = {"error": f"参数错误: {e}"}
        if verbose:
            print(f"  ❌ {resolved_name}(...) → 参数错误: {e}")
        return error_result
    except Exception as e:
        error_result = {"error": f"工具 {resolved_name} 执行失败: {e}"}
        if verbose:
            print(f"  ❌ {resolved_name}(...) → 异常: {e}")
        return error_result


def _log_execution(name: str, args: dict, result: dict) -> None:
    """打印工具调用日志（CLI 模式）"""
    emoji_map = {
        "search_restaurants": "🍽️ ",
        "search_activities": "🎯",
        "get_route_time": "🗺️ ",
        "check_reservation": "🔍",
        "make_reservation": "✅",
        "order_cake_or_flowers": "🎂",
    }
    emoji = emoji_map.get(name, "🔧")
    args_str = ", ".join(f"{k}={v}" for k, v in args.items())
    status = result.get("status", "ok")
    error = result.get("error", "")
    if error:
        print(f"  ❌ {emoji} {name}({args_str}) → {error}")
    else:
        print(f"  {emoji} {name}({args_str}) → {status}")


# ═══════════════════════════════════════════════════════════════
# Part 4: 工具调用依赖约束（供 Agent 参考）
# ═══════════════════════════════════════════════════════════════

# 工具调用的隐式依赖关系
# Agent 应在 Prompt 中遵守这些约束，execute_tool 不做强制校验
TOOL_DEPENDENCIES: dict[str, list[str]] = {
    # make_reservation 依赖 check_reservation 先确认有空位
    "make_reservation": ["check_reservation"],
    # order_cake_or_flowers 依赖 make_reservation 先确定餐厅
    "order_cake_or_flowers": ["make_reservation"],
}
