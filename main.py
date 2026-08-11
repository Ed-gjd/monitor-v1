# main.py —— 竞品价格监控 API
# 核心：APScheduler 定时抓取（lifespan 启动，每 5 分钟一轮）+ POST /api/fetch 手动抓取
#       + 快照历史（价格趋势）+ 告警时间线
# 数据源：确定性模拟（db.mock_fetch），便于本地测试断言；真实场景换三方抓取即可
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from db import (get_conn, init_db, list_targets, run_fetch, snapshots_for,
                alerts_for, target_dict)

# ---------- 定时抓取（每 5 分钟一轮，静默降级不打断服务） ----------
scheduler = AsyncIOScheduler()


async def scheduled_fetch():
    try:
        conn = get_conn()
        run_fetch(conn)
        conn.close()
    except Exception:
        pass                       # 定时任务失败静默降级，不炸主进程


@asynccontextmanager
async def lifespan(app):
    init_db()
    # 启动即首轮抓取（fetches 空时）：建基线快照，页面打开就有真实价格
    conn = get_conn()
    if conn.execute("SELECT COUNT(*) FROM fetches").fetchone()[0] == 0:
        run_fetch(conn)
    conn.close()
    scheduler.add_job(scheduled_fetch, "interval", minutes=5)
    scheduler.start()
    yield
    scheduler.shutdown()


app = FastAPI(title="竞品价格监控", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def require_target(conn, tid: int):
    t = conn.execute("SELECT * FROM targets WHERE id=?", (tid,)).fetchone()
    if not t:
        raise HTTPException(404, "监控目标不存在")
    return t


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


# ---------- 监控目标 ----------
@app.get("/api/targets")
def get_targets():
    conn = get_conn()
    data = list_targets(conn)
    conn.close()
    return {"targets": data}


@app.get("/api/targets/{tid}")
def get_target(tid: int):
    conn = get_conn()
    t = require_target(conn, tid)
    data = target_dict(conn, t)
    conn.close()
    return data


# ---------- 抓取 ----------
@app.post("/api/fetch")
def fetch_now():
    """手动抓一轮。返回本轮 round、扫描数、新增告警数、各目标变化清单。"""
    conn = get_conn()
    try:
        result = run_fetch(conn)
    finally:
        conn.close()
    return result


@app.get("/api/fetches")
def fetch_history():
    """抓取轮次历史（看定时任务跑了几轮）。"""
    conn = get_conn()
    rows = conn.execute("SELECT round, fetched_at FROM fetches ORDER BY round").fetchall()
    conn.close()
    return {"fetches": [dict(r) for r in rows]}


# ---------- 快照趋势 & 告警 ----------
@app.get("/api/targets/{tid}/snapshots")
def get_snapshots(tid: int):
    conn = get_conn()
    require_target(conn, tid)
    data = snapshots_for(conn, tid)
    conn.close()
    return {"target_id": tid, "snapshots": data}


@app.get("/api/targets/{tid}/alerts")
def get_alerts(tid: int):
    conn = get_conn()
    require_target(conn, tid)
    data = alerts_for(conn, tid)
    conn.close()
    return {"target_id": tid, "alerts": data}


# 前端静态（同 nginx 的 dist，供本地裸跑用）
if os.path.isdir("frontend/dist"):
    app.mount("/", StaticFiles(directory="frontend/dist", html=True), name="static")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8100)
