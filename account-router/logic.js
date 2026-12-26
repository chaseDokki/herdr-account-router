export const labels = {
  auto: "自動",
  design: "規劃",
  build: "開發",
  review: "審查",
  double: "雙審",
  verify: "驗收",
  read: "讀檔",
  handoff: "交接",
}
export const names = { A: "Claude A", X: "Codex A", G: "Gemini" }
export const provider = (tag) => (tag.startsWith("G") ? "Gemini" : tag.startsWith("X") ? "Codex" : "Claude")
export const stateLabel = {
  paused: "已暫停",
  ready: "可用",
  setup: "未連結",
  unknown: "無法確認",
  provider: "非訂閱模式",
  missing: "未安裝",
}
export const isClaude = (tag) => tag.startsWith("A")
export function classify(text, mode) {
  let kind = mode
  if (mode === "auto") {
    if (/交接|接手|handoff/i.test(text)) kind = "handoff"
    else if (/雙審|双审|double review/i.test(text)) kind = "double"
    else if (/審[核查]|审[核查]|review|看.*diff/i.test(text)) kind = "review"
    else if (/驗收|验收|驗證|verify|^qa\b/i.test(text)) kind = "verify"
    else if (/規劃|設計|方案|plan\b|design/i.test(text)) kind = "design"
    else if (/開發|开发|修正|修復|實作|新增|改成|implement|build|fix\b/i.test(text)) kind = "build"
    else if (/分析|讀檔|摘要|整理.*log|summar|analy/i.test(text)) kind = "read"
    else kind = "design"
  }
  const risk =
    /計費|计费|帳單|權限|权限|資料庫遷移|迁移|發版|发布|billing|authz|permissions?|migration|release/i.test(
      text,
    )
  return { kind: risk && kind === "review" ? "double" : kind, risk }
}

export function left(row) {
  return row.windows.length ? Math.min(...row.windows.map((w) => w.left)) : null
}
export function available(row) {
  const q = left(row)
  return row.state === "ready" && (q === null ? isClaude(row.tag) : q >= (row.tag.startsWith("G") ? 5 : 1))
}
export function score(row, busy) {
  const remain = left(row)
  const weekly = row.windows.find((w) => w.label === "7d")?.left ?? remain
  return (remain === null ? 0 : 0.7 * remain + 0.3 * weekly) - 12 * (busy[row.tag] || 0)
}
export function route(rows, kind, busy = {}) {
  const eligible = rows.filter((r) => {
    if (!available(r)) return false
    if (kind === "review") return r.tag.startsWith("X") || r.tag.startsWith("G")
    if (kind === "read") return isClaude(r.tag) || r.tag.startsWith("G")
    return isClaude(r.tag)
  })
  const rank = (r) =>
    kind === "review" && r.tag.startsWith("G") ? -10000 : kind === "read" && r.tag.startsWith("G") ? 10000 : 0
  return eligible.sort((a, b) => rank(b) - rank(a) + score(b, busy) - score(a, busy))
}
export function busyCounts(agents) {
  const counts = {}
  for (const a of agents) {
    const id = /^\[([AXG][a-f0-9]{0,12})\] /.exec(a.tab_name || "")?.[1]
    if (id && a.status === "working") counts[id] = (counts[id] || 0) + 1
  }
  return counts
}
export function idleAgents(agents, minutes, now) {
  return agents
    .filter((a) => ["done", "idle"].includes(a.status) && a.since > 0 && now - a.since >= minutes * 60000)
    .sort((a, b) => a.since - b.since)
}
export function linked(terms) {
  const map = new Map()
  for (const t of terms) {
    if (t.state !== "live" || !t.address || t.address.includes("/")) continue
    for (const pid of [t.pid, t.foreground?.pid]) if (Number(pid) > 1) map.set(Number(pid), t.address)
  }
  return map
}
export function owner(proc, map) {
  for (const pid of proc.tree || []) if (map.has(pid)) return map.get(pid)
  return null
}
export function loadGate(snapshot, active, limit) {
  if (!snapshot || Date.now() / 1000 - snapshot.at > 90) return "請更新本機負載"
  if (snapshot.pressure >= 4) return "記憶體壓力嚴重，暫停新任務"
  if (snapshot.pressure !== 1 || snapshot.cpu >= 85 || active >= limit) return "busy"
  return ""
}

export const apiTypes = {
  "原生 API": ["openai", "anthropic", "gemini"],
  閘道: ["vercel"],
  雲端平台: ["byteplus", "vertex", "bedrock"],
}
export function groupProfiles(rows, by) {
  const buckets = new Map()
  for (const r of rows) {
    const group =
      by === "purpose"
        ? r.purpose || "未分類"
        : by === "state"
          ? r.state === "paused"
            ? "已暫停"
            : r.state !== "ready"
              ? "待連結或檢查"
              : left(r) === null
                ? "用量待更新"
                : available(r)
                  ? "可接任務"
                  : "額度不足"
          : provider(r.tag)
    if (!buckets.has(group)) buckets.set(group, [])
    buckets.get(group).push(r)
  }
  return [...buckets].sort(([a], [b]) => Number(a === "未分類") - Number(b === "未分類"))
}
export function matching(rows, purpose) {
  return purpose ? rows.filter((r) => (r.purpose || "未分類") === purpose) : rows
}

export const states = { blocked: "等你回覆", working: "工作中", done: "已完成", idle: "閒置" }
export function sessions(agents, filter, query) {
  const key = (query || "").trim().toLowerCase()
  const order = Object.keys(states)
  return agents
    .filter(
      (a) =>
        order.includes(a.status) &&
        (!filter || a.status === filter) &&
        [a.title, a.tab_name, a.space_name, a.app, a.program?.name, a.address, a.pane_name].some((t) =>
          String(t || "")
            .toLowerCase()
            .includes(key),
        ),
    )
    .sort(
      (a, b) =>
        order.indexOf(a.status) - order.indexOf(b.status) ||
        Number(b.pinned) - Number(a.pinned) ||
        (b.since || 0) - (a.since || 0),
    )
}
