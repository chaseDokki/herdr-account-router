import { test } from "node:test"
import assert from "node:assert/strict"
import {
  classify,
  busyCounts,
  idleAgents,
  linked,
  owner,
  loadGate,
  available,
  route,
  sessions,
  matching,
  groupProfiles,
  apiTypes,
} from "../account-router/logic.js"

const ready = (tag, ...windows) => ({
  tag,
  state: "ready",
  windows: windows.map((left, i) => ({ left, label: i ? "7d" : "5h" })),
})
test("automatic tasks route by work, high risk review requires two reviewers", () => {
  for (const [task, kind] of [
    ["review permissions", "double"],
    ["審核權限", "double"],
    ["修正排版", "build"],
    ["分析", "read"],
    ["驗收", "verify"],
    ["交接", "handoff"],
    ["方案", "design"],
  ])
    assert.equal(classify(task, "auto").kind, kind)
  assert.equal(classify("驗收", "review").kind, "review")
})
test("review uses a subscribed Codex first, with a Gemini fallback", () => {
  const rows = [ready("A", 100), ready("X", 3), ready("Xcccc1234cccc", 80, 0), ready("G", 96)]
  assert.deepEqual(
    route(rows, "review").map((r) => r.tag),
    ["X", "G"],
  )
  assert.equal(route(rows, "read")[0].tag, "G")
  assert.equal(route(rows, "build")[0].tag, "A")
  assert.equal(route(rows.slice(2), "review")[0].tag, "G")
  for (const r of [
    ready("G", 4),
    ready("Xcccc1234cccc"),
    ready("A", 0),
    { ...ready("Aaaaa1234aaaa", 40), state: "setup" },
  ])
    assert.equal(available(r), false)
})
test("working jobs reduce rank, only marked tabs affect allocation", () => {
  const busy = busyCounts([
    { status: "working", tab_name: "[A] build" },
    { status: "idle", tab_name: "[Aaaaa1234aaaa] design" },
    { status: "working", tab_name: "title" },
  ])
  assert.deepEqual(busy, { A: 1 })
  assert.deepEqual(
    route([ready("A", 63), ready("Aaaaa1234aaaa", 59), ready("Abbbb1234bbbb")], "build", busy).map(
      (r) => r.tag,
    ),
    ["Aaaaa1234aaaa", "A", "Abbbb1234bbbb"],
  )
})
test("idle excludes agents waiting for input, running and unknown times", () => {
  const now = 6000000
  const list = ["idle", "working", "blocked", "done"].map((status, i) => ({ status, since: 100 + i }))
  list.push({ status: "idle", since: null }, { status: "done", since: now - 100 })
  assert.deepEqual(idleAgents(list, 30, now), [list[0], list[3]])
})
test("local live processes only and nearest matching ancestor wins", () => {
  const map = linked([
    { state: "live", address: "t4g", pid: 55 },
    { state: "finished", address: "t4h", pid: 90 },
    { state: "live", address: "host/t4g", pid: 77 },
    { state: "live", address: "t1", foreground: { pid: 43 } },
  ])
  assert.equal(owner({ tree: [13, 43, 55] }, map), "t1")
  assert.equal(owner({ tree: [90, 77] }, map), null)
})
test("pressure pauses launch, load asks for confirmation, old readings block", () => {
  const s = { at: Date.now() / 1000, cpu: 25, pressure: 1 }
  assert.equal(loadGate(s, 3, 4), "")
  for (const [change, n] of [
    [{}, 4],
    [{ cpu: 85 }, 1],
    [{ pressure: 2 }, 2],
    [{ pressure: 0 }, 0],
  ])
    assert.equal(loadGate({ ...s, ...change }, n, 4), "busy")
  assert.match(loadGate({ ...s, pressure: 4 }, 0, 4), /暫停/)
  assert.match(loadGate({ ...s, at: s.at - 91 }, 0, 4), /更新/)
})
test("dynamic accounts route only within their own service and respect pause", () => {
  const rows = [ready("Xccc123456789", 40), ready("Gbbb123456789", 20), ready("Aaaa123456789", 30)]
  assert.equal(route(rows, "review")[0].tag, rows[0].tag)
  assert.equal(route(rows, "read")[0].tag, rows[1].tag)
  assert.equal(route(rows, "build")[0].tag, rows[2].tag)
  rows[0].state = "paused"
  assert.equal(route(rows, "review")[0].tag, rows[1].tag)
  assert.equal(route(rows, "review").length, 1)
})
test("use an existing tab first, even when the title differs from its tab name", () => {
  const all = [
    { address: "t10", status: "done", title: "Release notes", since: 300 },
    { address: "t4g", status: "blocked", space_name: "Studio", tab_name: "Release", since: 100 },
    { address: "t9", status: "working", program: { name: "Claude" }, since: 200 },
    { address: "t8", status: "idle", since: 400 },
  ]
  assert.deepEqual(
    sessions(all, "", "").map((v) => v.address),
    ["t4g", "t9", "t10", "t8"],
  )
  assert.equal(sessions(all, "blocked", "release")[0].address, "t4g")
  assert.equal(sessions(all, "", "claude")[0].address, "t9")
  assert.equal(sessions(all, "", " studio ")[0].address, "t4g")
  assert.deepEqual(sessions(all, "idle", "release"), [])
})
test("grouping and dispatch respect selected purpose even when a different account has more quota", () => {
  const all = [
    { ...ready("A", 89), purpose: "個人" },
    { ...ready("A00000000000b", 8), purpose: "公司" },
    ready("X", 92),
    { ...ready("G", 8), state: "paused" },
  ]
  assert.deepEqual(
    groupProfiles(all, "provider").map(([n, rs]) => [n, rs.length]),
    [
      ["Claude", 2],
      ["Codex", 1],
      ["Gemini", 1],
    ],
  )
  assert.deepEqual(
    groupProfiles(all, "purpose").map(([n]) => n),
    ["個人", "公司", "未分類"],
  )
  assert.equal(route(matching(all, "公司"), "build")[0].tag, "A00000000000b")
  assert.deepEqual(route(matching(all, "公司"), "review"), [])
  assert.equal(groupProfiles(all, "state").length, 2)
  assert.equal(new Set(Object.values(apiTypes).flat()).size, 7)
})
