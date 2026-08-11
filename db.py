# db.py —— 竞品价格监控数据层
# 四表：
#   targets   监控目标（name/url/base_price/step/off_at_round/source/symbol）
#   fetches   抓取轮次表（每抓一轮 +1，round 单调递增，驱动快照版本）
#   snapshots 快照历史（UNIQUE(target_id, round)，同轮同目标只存一次）
#   alerts    告警记录（price_up/price_down/new/removed/title_changed）
# 核心：
#   1) 双数据源（接口契约：入 target+round，出 {price,status,title}）：
#      - mock：确定性模拟源（price = base_price + step*(round-1)，round>=off_at_round
#        下架），便于测试精确断言
#      - real：CoinGecko 免费 API（加密币现价 CNY），真实涨跌；失败静默跳过该目标
#   2) diff 变化检测：本轮抓取 vs 目标最新快照，逐字段比对产出变化 + 告警。
#      首轮是基线（只存快照，不产生告警）。
import os
import sqlite3

import httpx

DB = os.path.join(os.path.dirname(__file__), "data", "monitor.db")


def get_conn():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db():
    conn = get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS targets (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        name          TEXT NOT NULL,               -- 竞品/商品名
        url           TEXT DEFAULT '',             -- 来源页（模拟）/ CoinGecko 接口
        base_price    INTEGER NOT NULL,            -- 基准价（第 1 轮的价格）
        step          INTEGER DEFAULT 0,           -- 每轮价格步进（仅 mock 用）
        off_at_round  INTEGER,                     -- 第几轮开始下架（仅 mock 用）
        source        TEXT NOT NULL DEFAULT 'mock',-- 数据源：mock=确定性模拟 real=CoinGecko
        symbol        TEXT DEFAULT '',             -- 仅 real 用：coin 标识（bitcoin 等）
        created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS fetches (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        round       INTEGER UNIQUE NOT NULL,       -- 轮次，从 1 起单调递增
        fetched_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    );
    CREATE TABLE IF NOT EXISTS snapshots (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        target_id   INTEGER NOT NULL REFERENCES targets(id),
        round       INTEGER NOT NULL,              -- 对应 fetches.round
        price       INTEGER NOT NULL,
        status      TEXT NOT NULL DEFAULT 'on',    -- on=在售 off=下架
        title       TEXT DEFAULT '',               -- 标题
        fetched_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
        UNIQUE(target_id, round)                   -- 幂等：同轮同目标只存一次
    );
    CREATE TABLE IF NOT EXISTS alerts (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        target_id   INTEGER NOT NULL REFERENCES targets(id),
        round       INTEGER NOT NULL,
        kind        TEXT NOT NULL,                 -- price_up/price_down/new/removed/title_changed
        old_val     TEXT DEFAULT '',               -- 变化前值（字符串化）
        new_val     TEXT DEFAULT '',               -- 变化后值
        created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
    );
    CREATE INDEX IF NOT EXISTS idx_snap_target ON snapshots(target_id, round);
    CREATE INDEX IF NOT EXISTS idx_alert_target ON alerts(target_id, id);
    """)
    conn.commit()
    seed(conn)
    conn.close()


# ---------- 数据源：mock（确定性模拟） ----------

def fetch_mock(target, round_no: int) -> dict:
    """确定性规则（round 唯一决定输出 → 测试可精确断言）：
    price = base_price + step*(round-1)；round >= off_at_round 时下架。"""
    price = target["base_price"] + target["step"] * (round_no - 1)
    status = "off" if (target["off_at_round"] and round_no >= target["off_at_round"]) else "on"
    return {"price": price, "status": status, "title": target["name"]}


# ---------- 数据源：real（国内可访问的真实行情） ----------
# 两通道按 symbol 前缀分发（都是真实数据，仅解析格式不同）：
#   hf_ 开头  → 新浪国际贵金属（24h 变动，随时可见真涨跌）
#   其余      → 腾讯 A 股（交易日 9:30-15:00 跳动，盘后静止是真实属性）

QT_URL = "https://qt.gtimg.cn/q={symbol}"          # 腾讯 A 股
SINA_URL = "https://hq.sinajs.cn/list={symbol}"    # 新浪国际


def fetch_tencent(symbol: str):
    """腾讯 A 股。响应：v_sh600519="1~贵州茅台~600519~1346.50~...";
    ~ 分隔：第 2 个=名称，第 4 个=当前价。"""
    r = httpx.get(QT_URL.format(symbol=symbol), timeout=6)
    r.raise_for_status()
    body = r.content.decode("gbk", errors="ignore").split("=", 1)[1].strip('"; \n')
    parts = body.split("~")
    return float(parts[3]), parts[1]


def fetch_sina(symbol: str):
    """新浪国际贵金属。响应：var hq_str_hf_XAU="4377.87,4390.250,...";
    逗号分隔：第 1 个=当前价，末字段=名称（GBK）。需 Referer 头。"""
    r = httpx.get(SINA_URL.format(symbol=symbol), timeout=6,
                  headers={"Referer": "https://finance.sina.com.cn"})
    r.raise_for_status()
    body = r.content.decode("gbk", errors="ignore").split("=", 1)[1].strip('"; \n')
    parts = [p for p in body.split(",") if p]
    return float(parts[0]), parts[-1]


def fetch_real(target, round_no: int):
    """真实抓取。失败返回 None → 本轮跳过该目标。
    ⚠️ 只换这一个函数 = 把 mock 源换成真实源，下游 diff/告警/快照/趋势全不用动。"""
    symbol = target["symbol"]
    try:
        price, name = fetch_sina(symbol) if symbol.startswith("hf_") else fetch_tencent(symbol)
        if price <= 0:                       # 停牌/无行情
            return None
        return {"price": int(round(price)), "status": "on", "title": name}
    except Exception:
        return None


def fetch_target(target, round_no: int):
    """统一抓取入口：按 source 分发。返回 dict 或 None（real 失败）。"""
    if target["source"] == "real":
        return fetch_real(target, round_no)
    return fetch_mock(target, round_no)


def latest_snapshot(conn, target_id: int):
    return conn.execute(
        "SELECT * FROM snapshots WHERE target_id=? ORDER BY round DESC LIMIT 1",
        (target_id,)).fetchone()


# ---------- 一轮抓取（核心：抓取 → 快照 → diff → 告警） ----------

def run_fetch(conn) -> dict:
    """抓一轮：取当前轮次 +1 → 对每个目标抓取 → 与最新快照 diff →
    存快照 + 按需产告警。返回本轮统计（round / 扫描数 / 新增告警数 / 变化清单）。
    首轮为基线：只建快照不产告警。real 源失败的目标本轮跳过（不计扫描数）。"""
    row = conn.execute("SELECT COALESCE(MAX(round),0) AS r FROM fetches").fetchone()
    round_no = row["r"] + 1
    conn.execute("INSERT INTO fetches (round) VALUES (?)", (round_no,))

    targets = conn.execute("SELECT * FROM targets ORDER BY id").fetchall()
    changes, new_alerts, scanned = [], 0, 0

    for t in targets:
        prev = latest_snapshot(conn, t["id"])
        cur = fetch_target(t, round_no)
        if cur is None:                        # real 源失败：本轮跳过，保前值
            continue
        scanned += 1
        delta = []

        if prev is None:                       # 首轮基线：只存快照
            conn.execute(
                "INSERT INTO snapshots (target_id, round, price, status, title) VALUES (?,?,?,?,?)",
                (t["id"], round_no, cur["price"], cur["status"], cur["title"]))
            continue

        if prev["status"] != cur["status"]:    # 上下架变化
            kind = "removed" if cur["status"] == "off" else "new"
            delta.append(kind)
            conn.execute(
                "INSERT INTO alerts (target_id, round, kind, old_val, new_val) VALUES (?,?,?,?,?)",
                (t["id"], round_no, kind, prev["status"], cur["status"]))
            new_alerts += 1
        if prev["title"] != cur["title"]:      # 标题变化
            delta.append("title_changed")
            conn.execute(
                "INSERT INTO alerts (target_id, round, kind, old_val, new_val) VALUES (?,?,?,?,?)",
                (t["id"], round_no, "title_changed", prev["title"], cur["title"]))
            new_alerts += 1
        if prev["price"] != cur["price"]:      # 价格涨跌
            kind = "price_up" if cur["price"] > prev["price"] else "price_down"
            delta.append(kind)
            conn.execute(
                "INSERT INTO alerts (target_id, round, kind, old_val, new_val) VALUES (?,?,?,?,?)",
                (t["id"], round_no, kind, str(prev["price"]), str(cur["price"])))
            new_alerts += 1

        conn.execute(
            "INSERT INTO snapshots (target_id, round, price, status, title) VALUES (?,?,?,?,?)",
            (t["id"], round_no, cur["price"], cur["status"], cur["title"]))
        if delta:
            changes.append({"target_id": t["id"], "name": t["name"],
                            "delta": delta, "price": cur["price"], "status": cur["status"]})

    conn.commit()
    return {"round": round_no, "targets_scanned": scanned,
            "new_alerts": new_alerts, "changes": changes}


# ---------- 查询 ----------

def target_dict(conn, t) -> dict:
    snap = latest_snapshot(conn, t["id"])
    alert = conn.execute(
        "SELECT kind FROM alerts WHERE target_id=? ORDER BY id DESC LIMIT 1",
        (t["id"],)).fetchone()
    return {
        "id": t["id"],
        "name": t["name"],
        "url": t["url"],
        "base_price": t["base_price"],
        "step": t["step"],
        "source": t["source"],
        "symbol": t["symbol"],
        "current_price": snap["price"] if snap else t["base_price"],
        "status": snap["status"] if snap else "on",
        "latest_round": snap["round"] if snap else None,
        "latest_change": alert["kind"] if alert else None,
    }


def list_targets(conn) -> list:
    return [target_dict(conn, t) for t in
            conn.execute("SELECT * FROM targets ORDER BY id").fetchall()]


def snapshots_for(conn, target_id: int) -> list:
    return [{"round": s["round"], "price": s["price"], "status": s["status"]}
            for s in conn.execute(
                "SELECT * FROM snapshots WHERE target_id=? ORDER BY round",
                (target_id,)).fetchall()]


def alerts_for(conn, target_id: int) -> list:
    return [{"id": a["id"], "round": a["round"], "kind": a["kind"],
             "old_val": a["old_val"], "new_val": a["new_val"], "created_at": a["created_at"]}
            for a in conn.execute(
                "SELECT * FROM alerts WHERE target_id=? ORDER BY id DESC",
                (target_id,)).fetchall()]


# ---------- 种子 ----------
# 全真实数据：A 股（腾讯）+ 国际黄金（新浪 24h 变动）。网站展示真实行情。
# （mock 确定性源 fetch_mock 保留在代码里做教学对比，不参与默认种子）

def seed(conn):
    if conn.execute("SELECT COUNT(*) FROM targets").fetchone()[0] > 0:
        return
    real = [
        ("贵州茅台",  "https://qt.gtimg.cn/q=sh600519", "sh600519"),
        ("五粮液",    "https://qt.gtimg.cn/q=sz000858", "sz000858"),
        ("中国平安",  "https://qt.gtimg.cn/q=sh601318", "sh601318"),
        ("伦敦金",    "https://hq.sinajs.cn/list=hf_XAU", "hf_XAU"),
    ]
    for name, url, symbol in real:
        conn.execute(
            "INSERT INTO targets (name, url, base_price, step, off_at_round, source, symbol) "
            "VALUES (?,?,0,0,NULL,'real',?)", (name, url, symbol))
    conn.commit()
