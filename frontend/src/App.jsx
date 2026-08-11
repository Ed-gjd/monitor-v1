import { useEffect, useState, useCallback } from 'react'

// 竞品价格监控前端
// 主视图：目标卡片网格（当前价/状态/最近变化 badge）+ 手动抓取按钮
// 详情视图：SVG 价格趋势折线 + 告警时间线

const KIND = {
  price_up:      { label: '价格 ↑', cls: 'bg-red-100 text-red-700' },
  price_down:    { label: '价格 ↓', cls: 'bg-emerald-100 text-emerald-700' },
  removed:       { label: '下架', cls: 'bg-slate-200 text-slate-700' },
  new:           { label: '上架', cls: 'bg-indigo-100 text-indigo-700' },
  title_changed: { label: '标题变更', cls: 'bg-amber-100 text-amber-700' },
}

export default function App() {
  const [targets, setTargets] = useState([])
  const [fetches, setFetches] = useState([])
  const [view, setView] = useState({ type: 'list' })   // {type:'list'} | {type:'detail', id}
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback(async () => {
    const [t, f] = await Promise.all([
      fetch('/api/targets').then(r => r.json()),
      fetch('/api/fetches').then(r => r.json()),
    ])
    setTargets(t.targets)
    setFetches(f.fetches)
  }, [])

  useEffect(() => { load() }, [load])

  const flash = (m) => { setMsg(m); setTimeout(() => setMsg(''), 4000) }

  // 手动抓一轮
  const doFetch = async () => {
    setBusy(true)
    const r = await fetch('/api/fetch', { method: 'POST' }).then(r => r.json())
    setBusy(false)
    if (r.round === undefined) { flash('抓取失败：' + (r.detail || '未知')); return }
    const n = r.new_alerts
    flash(`第 ${r.round} 轮抓取完成：扫描 ${r.targets_scanned} 个目标，${n ? `新增 ${n} 条告警` : '无变化'}`)
    load()
  }

  if (view.type === 'detail') {
    return <DetailView id={view.id} onBack={() => setView({ type: 'list' })} />
  }

  return (
    <div className="min-h-screen bg-slate-50 p-6">
      <div className="max-w-5xl mx-auto">
        {/* 顶栏 */}
        <div className="flex items-center justify-between mb-4">
          <div>
            <h1 className="text-2xl font-bold text-slate-800">📡 竞品价格监控</h1>
            <div className="text-xs text-slate-400 mt-1">定时抓取 {fetches.length ? `，已跑 ${fetches.length} 轮（最近第 ${fetches[fetches.length - 1].round} 轮 ${formatTime(fetches[fetches.length - 1].fetched_at)}）` : '，尚未抓取'}</div>
          </div>
          <button className="btn btn-primary" onClick={doFetch} disabled={busy}>
            {busy ? '抓取中…' : '⏱ 手动抓取一轮'}
          </button>
        </div>

        {msg && <div className="bg-indigo-50 text-indigo-700 text-sm px-3 py-2 rounded mb-3">{msg}</div>}

        {/* 目标卡片网格 */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {targets.map(t => (
            <div key={t.id} onClick={() => setView({ type: 'detail', id: t.id })}
              className="bg-white rounded-xl border border-slate-200 p-4 cursor-pointer hover:border-indigo-300 hover:shadow-sm transition">
              <div className="flex items-start justify-between">
                <div className="font-medium text-slate-800">{t.name}</div>
                <div className="flex items-center gap-1">
                  <SourceBadge source={t.source} />
                  <StatusBadge status={t.status} />
                </div>
              </div>
              <div className="text-xs text-slate-400 mt-1 truncate">{t.url}</div>
              <div className="flex items-end justify-between mt-3">
                <div>
                  {t.latest_round == null
                    ? <div className="text-lg font-bold text-slate-400">待首轮抓取</div>
                    : <div className="text-2xl font-bold text-slate-900">¥{t.current_price}</div>}
                  <div className="text-xs text-slate-400">{t.latest_round == null ? '启动后自动抓取' : `基准 ¥${t.base_price} · 步进 ${t.step > 0 ? '+' : ''}${t.step}/轮`}</div>
                </div>
                {t.latest_change && (
                  <span className={`text-xs px-2 py-1 rounded-full ${KIND[t.latest_change]?.cls || 'bg-slate-100 text-slate-600'}`}>
                    {KIND[t.latest_change]?.label || t.latest_change}
                  </span>
                )}
              </div>
              <div className="text-xs text-slate-300 mt-3">最近快照：第 {t.latest_round ?? '-'} 轮</div>
            </div>
          ))}
          {!targets.length && <div className="text-slate-300 text-center mt-10">暂无监控目标</div>}
        </div>
      </div>
    </div>
  )
}

// ---------- 详情视图 ----------
function DetailView({ id, onBack }) {
  const [detail, setDetail] = useState(null)

  useEffect(() => {
    Promise.all([
      fetch('/api/targets/' + id + '/snapshots').then(r => r.json()),
      fetch('/api/targets/' + id + '/alerts').then(r => r.json()),
    ]).then(([s, a]) => setDetail({ snapshots: s.snapshots, alerts: a.alerts }))
  }, [id])

  if (!detail) return <div className="min-h-screen bg-slate-50 p-6"><div className="max-w-5xl mx-auto">加载中…</div></div>

  const latest = detail.snapshots[detail.snapshots.length - 1]
  return (
    <div className="min-h-screen bg-slate-50 p-6">
      <div className="max-w-5xl mx-auto">
        <button className="btn mb-3" onClick={onBack}>← 返回列表</button>

        <div className="bg-white rounded-xl border p-5">
          <div className="flex items-center justify-between">
            <h1 className="text-xl font-bold text-slate-900">{latest ? `目标快照（第 ${latest.round} 轮）` : '目标快照'}</h1>
            {latest && <StatusBadge status={latest.status} />}
          </div>
          <div className="text-sm text-slate-500 mt-2">
            当前价 <span className="text-xl font-bold text-slate-900">¥{latest.price}</span>
            {' · 共 ' + detail.snapshots.length + ' 个快照点'}
          </div>
        </div>

        <div className="bg-white rounded-xl border p-5 mt-3">
          <div className="text-sm font-medium text-slate-700 mb-3">价格趋势</div>
          {detail.snapshots.length >= 2
            ? <TrendChart points={detail.snapshots} />
            : <div className="text-slate-300 text-sm">快照点不足，多抓几轮再看趋势（当前 {detail.snapshots.length} 点）</div>}
        </div>

        <div className="bg-white rounded-xl border p-5 mt-3">
          <div className="text-sm font-medium text-slate-700 mb-3">{detail.alerts.length} 条告警</div>
          {detail.alerts.length === 0
            ? <div className="text-slate-300 text-sm">暂无告警（首轮为基线，无变化不告警）</div>
            : <div className="space-y-2">
                {detail.alerts.map(a => (
                  <div key={a.id} className="flex items-center gap-3 text-sm border-b border-slate-50 pb-2 last:border-0">
                    <span className="text-xs text-slate-400">#第{a.round}轮</span>
                    <span className={`text-xs px-2 py-0.5 rounded-full ${KIND[a.kind]?.cls || 'bg-slate-100 text-slate-600'}`}>
                      {KIND[a.kind]?.label || a.kind}
                    </span>
                    <span className="text-slate-600 truncate">{a.old_val} → <b>{a.new_val}</b></span>
                    <span className="ml-auto text-xs text-slate-300">{formatTime(a.created_at)}</span>
                  </div>
                ))}
              </div>}
        </div>
      </div>
    </div>
  )
}

// ---------- SVG 价格趋势折线 ----------
function TrendChart({ points }) {
  const W = 720, H = 200, PAD = 30
  const prices = points.map(p => p.price)
  const lo = Math.min(...prices), hi = Math.max(...prices)
  const range = (hi - lo) || 1
  const n = points.length
  const x = (i) => PAD + (i * (W - PAD * 2)) / (n - 1)
  const y = (p) => H - PAD - ((p - lo) / range) * (H - PAD * 2)

  // 折线 + 下架段虚线
  const line = points.map((p, i) => `${x(i)},${y(p.price)}`).join(' ')
  const circles = points.map((p, i) => (
    <circle key={i} cx={x(i)} cy={y(p.price)} r={3}
      fill={p.status === 'off' ? '#94a3b8' : '#6366f1'} />
  ))
  const first = points[0], last = points[points.length - 1]
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
        <line x1={PAD} y1={y(hi)} x2={W - PAD} y2={y(hi)} stroke="#e2e8f0" strokeDasharray="4 4" />
        <line x1={PAD} y1={y(lo)} x2={W - PAD} y2={y(lo)} stroke="#e2e8f0" strokeDasharray="4 4" />
        <polyline points={line} fill="none" stroke="#6366f1" strokeWidth="2" strokeLinejoin="round" />
        {circles}
        <text x={x(0)} y={H - 8} fontSize="10" fill="#94a3b8">第{first.round}轮 ¥{first.price}</text>
        <text x={W - PAD} y={H - 8} fontSize="10" fill="#94a3b8" textAnchor="end">第{last.round}轮 ¥{last.price}</text>
        <text x={PAD} y={y(hi) - 6} fontSize="10" fill="#cbd5e1">高 ¥{hi}</text>
        <text x={PAD} y={y(lo) + 14} fontSize="10" fill="#cbd5e1">低 ¥{lo}</text>
      </svg>
      <div className="text-xs text-slate-400 mt-1">灰点 = 已下架（off）· 蓝点 = 在售（on）· 每个点对应一轮抓取快照</div>
    </div>
  )
}

function StatusBadge({ status }) {
  return status === 'off'
    ? <span className="text-xs px-2 py-0.5 rounded-full bg-slate-200 text-slate-700">已下架</span>
    : <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700">在售</span>
}

function SourceBadge({ source }) {
  return source === 'real'
    ? <span className="text-xs px-2 py-0.5 rounded-full bg-purple-100 text-purple-700">真实</span>
    : <span className="text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-500">模拟</span>
}

function formatTime(s) {
  if (!s) return ''
  const d = new Date(String(s).replace(' ', 'T'))
  return isNaN(d) ? '' : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}
