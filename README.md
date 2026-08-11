# 竞品监控 #31

时间维度 + 数据抓取 + diff 告警 + 快照历史。

## 功能

- 目标管理（mock/real 双源）
- 快照历史
- diff 告警
- 趋势折线

## 核心设计

- 确定性模拟源 price=base+step*(round-1) + real 真实源双通道，统一 fetch_target 契约
- diff 逐字段比对产告警；UNIQUE(target,round) 幂等快照
- APScheduler 定时每 5 分钟 + 手动抓取；SVG 趋势折线

## 技术栈

- 后端：Python FastAPI + SQLite
- 前端：React 19 + Vite + Tailwind v4
- 部署：Docker Compose（web + nginx 双容器）

## 演示

- 线上（VM）：http://192.168.169.133:8100/

## 本地运行

```bash
.venv/bin/python -m uvicorn main:app --app-dir projects/monitor-v1 --port 8100
cd projects/monitor-v1/frontend && npm install && npm run dev   # http://localhost:5192
```

## 验收

- 线上 15/15 全绿（全站巡检）
