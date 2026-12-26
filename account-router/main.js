import { View, div } from "gpui-kit"
import { h_flex, v_flex, InputState, Input } from "gpui-base"
import {
  agents,
  terminals,
  layout,
  window,
  spaces,
  focused,
  panes,
  props,
  appHome,
  home,
  theme,
  exec,
  checking,
  nextCommand,
  run,
  openOverlay,
  closeOverlay,
  pickFolder,
  writeTextFile,
} from "herdr"
import {
  labels,
  names,
  provider,
  isClaude,
  stateLabel,
  classify,
  route,
  left,
  busyCounts,
  idleAgents,
  linked,
  owner,
  loadGate,
  apiTypes,
  groupProfiles,
  matching,
  sessions,
  states,
} from "./logic.js"

const row = () => h_flex().items_center().gap(8).w_full()
const stack = () => v_flex().w_full().gap(9)
const text = (s, c, size = 13) =>
  div()
    .text_size(size)
    .text_color(c || theme().foreground)
    .child(String(s))
const small = (s) => text(s, theme().muted, 12)
const line = (s, c) => text(s, c).flex_1().truncate()
const section = () => stack().bg(theme().surface).border_1().border_color(theme().border).rounded(10).p(13)
const button = (id, name, action, on = false) => {
  const t = theme()
  const el = h_flex()
    .id(id)
    .h(31)
    .items_center()
    .justify_center()
    .rounded(7)
    .px(10)
    .text_size(12.5)
    .font_medium()
    .border_1()
    .border_color(on ? t.solid : t.input)
    .bg(on ? t.solid : t.raised)
    .text_color(on ? t.solid_foreground : t.foreground)
    .child(name)
  return action
    ? el
        .cursor_pointer()
        .hover((s) => s.opacity(0.82))
        .on_click((e, cx) => action(cx))
    : el.opacity(0.48)
}
const age = (seconds) =>
  seconds < 60
    ? "<1 分"
    : seconds < 3600
      ? Math.floor(seconds / 60) + " 分"
      : Math.floor(seconds / 3600) + " 小時"
const mb = (n) => (n >= 1024 ? (n / 1024).toFixed(1) + " GB" : Math.round(n) + " MB")
const pad = (n) => String(n).padStart(2, "0")
const clock = (epoch) => {
  const d = new Date(epoch * 1000)
  return d.getMonth() + 1 + "/" + d.getDate() + " " + pad(d.getHours()) + ":" + pad(d.getMinutes())
}
const script = () => appHome() + "/mods/account-router/router.py"
const python = () => ["/usr/bin/python3", "-B", script()]
const local = (a) => !a.address.includes("/")
const maxActive = 4
const sources = {
  byteplus: "BytePlus ModelArk",
  vercel: "Vercel AI Gateway",
  vertex: "GCP Vertex AI",
  bedrock: "AWS Bedrock",
  openai: "OpenAI",
  anthropic: "Anthropic",
  gemini: "Google Gemini",
}
const funds = { unknown: "待確認", grant: "贈額待驗證", paid: "按量付費" }
const toolName = (a) => a.program?.name || a.app || "Agent"
const summary = (r) => {
  if (r.state !== "ready") return stateLabel[r.state] || "待確認"
  if (!r.windows.length) return "已登入 · 用量待更新"
  return r.windows.map((w) => w.label + " 剩 " + w.left + "%").join("    ")
}
function openPanel(page) {
  openOverlay({ kind: "dialog", mod: "account-router", props: { page }, width: 800, height: 0.84 })
}
export default class Router extends View {
  init(_p, cx) {
    this.page = props()?.page || "overview"
    this.dock = !!props()?.dock
    this.idleByMemory = false
    this.by = "provider"
    this.purpose = ""
    this.fold = new Set()
    this.mode = "auto"
    this.picked = null
    this.skip = false
    this.released = false
    this.filter = "memory"
    this.limit = 30
    this.offset = 0
    this.rows = []
    this.text = ""
    this.space = focused()?.space
    this.folder = focused()?.cwd || spaces().find((s) => s.id === this.space)?.folder
    this.errors = {}
    this.busy = {}
    this.working = false
    if (this.dock) {
      if (!checking())
        cx.spawn(async (c) => {
          for (;;) {
            const page = await nextCommand()
            if (
              ["overview", "job", "accounts", "kids", "idle", "services", "plans", "add", "api"].includes(
                page,
              )
            )
              openPanel(page)
            c.notify()
          }
        })
      return
    }
    this.plans = []
    this.fields = {}
    this.query = ""
    this.status = ""
    this.search = InputState.new({ placeholder: "搜尋既有對話、工作區、分頁或工具" })
    this.search.on("change", (_e, c) => {
      this.query = this.search.value()
      this.offset = 0
      c.notify()
    })
    for (const [key, placeholder] of Object.entries({
      label: "本機顯示名稱，最多 18 字",
      purpose: "例如公司、個人、測試，留空表示未分類",
      model: "供應商提供的模型 ID",
      region: "服務所在區域",
      billing: "例如開發團隊，請勿輸入金鑰",
    })) {
      const input = InputState.new({ placeholder })
      input.on("change", (_e, c) => {
        this.formError = ""
        c.notify()
      })
      this.fields[key] = input
    }
    if (this.page === "add" || this.page === "api") {
      const api = this.page === "api"
      this.page = api ? "plans" : "accounts"
      this.editProfile(null, cx, api)
    }
    this.input = InputState.new({ placeholder: "例如：修正搜尋排序，補上跨頁測試" })
    this.input.on("change", (_e, c) => {
      this.text = this.input.value()
      this.skip = false
      this.released = false
      this.approval = null
      c.notify()
    })
    if (checking()) return
    this.refresh(cx)
    cx.timer.every(30000, (c) => {
      if (!window()?.visible) return
      if (["overview", "kids", "idle", "services"].includes(this.page)) this.read("monitor", c)
      c.notify()
    })
  }
  read(name, cx) {
    if (this.busy[name] || checking()) return
    this.approval = null
    this.skip = false
    this.busy[name] = true
    this.errors[name] = ""
    cx.spawn(async (c) => {
      try {
        const [cmd, ...args] = python()
        const result = await exec(cmd, [...args, name], { timeout: 35000 })
        if (result.code !== 0) throw Error("probe")
        const data = JSON.parse(result.stdout)
        if (name === "monitor") this.snap = data
        else if (name === "plans") this.plans = data.plans
        else {
          this.rows = data.rows
          this.updated = data.at
          for (const r of data.rows) names[r.tag] = r.label
        }
      } catch {
        if (name === "monitor") this.snap = null
        else if (name === "plans") this.plans = []
        else {
          this.updated = 0
          this.rows = this.rows.map((r) => ({ ...r, state: "unknown", windows: [] }))
        }
        this.errors[name] =
          (name === "monitor" ? "負載" : name === "plans" ? "API 草稿" : "帳戶") + " 讀取失敗，請重試"
      } finally {
        this.busy[name] = false
        c.notify()
      }
    })
  }
  refresh(cx) {
    this.approval = null
    this.read("monitor", cx)
    if (["job", "accounts"].includes(this.page)) this.read("accounts", cx)
    if (this.page === "plans") this.read("plans", cx)
    cx.notify()
  }
  change(page, c) {
    this.page = page
    this.skip = false
    this.form = null
    this.formError = ""
    this.note = ""
    this.offset = 0
    this.approval = null
    this.error = ""
    if (["job", "accounts"].includes(page) && (!this.updated || Date.now() / 1000 - this.updated > 90))
      this.read("accounts", c)
    if (page === "plans") this.read("plans", c)
    if (!this.snap || Date.now() / 1000 - this.snap.at > 30) this.read("monitor", c)
    c.notify()
  }
  dismiss() {
    if (props()?.overlay) closeOverlay(props().overlay)
  }
  validSpace() {
    return spaces().some((s) => s.id === this.space && !s.machine) && focused()?.space === this.space
  }
  login(tag) {
    if (!this.validSpace()) return
    run("tab.new", {
      space: this.space,
      folder: home(),
      name: "登入 " + names[tag],
      argv: [...python(), "login", tag],
    })
    this.dismiss()
  }
  go(address) {
    const p = panes().find((v) => v.terminal === address)
    if (!p) return
    this.dismiss()
    run("pane.focus", { terminal: address })
  }
  focusButton(id, address) {
    if (!address || !panes().some((v) => v.terminal === address)) return small("未配對")
    return button("jump-" + id, "回分頁", () => this.go(address))
  }
  header(all, cx) {
    const t = theme(),
      s = this.snap
    const busy = all.filter((a) => a.status === "working").length
    const pressure = { 1: "正常", 2: "警告", 4: "嚴重" }[s?.pressure] || "未知"
    const hd = stack().child(
      row()
        .child(text("Account Router", null, 18).font_semibold())
        .child(
          line(
            "本機  ·  " +
              busy +
              " 工作中    " +
              all.filter((a) => a.status === "blocked").length +
              " 等你決定",
            t.muted,
          ),
        )
        .child(
          button("refresh", Object.values(this.busy).some(Boolean) ? "更新中…" : "更新", (c) =>
            this.refresh(c),
          ),
        )
        .child(button("close", "關閉", () => this.dismiss())),
    )
    if (s)
      hd.child(
        row()
          .child(
            line(
              "使用者 CPU " + s.cpu + "%     記憶體壓力 " + pressure + "     " + clock(s.at) + " 取樣",
              s.pressure >= 2 ? t.ansi3 : t.muted,
            ),
          )
          .child(small(s.warnings.join("  "))),
      )
    const ls = [
      ["overview", "我的工作"],
      ["job", "新任務"],
      ["accounts", "帳戶"],
      ["plans", "API"],
      [
        "kids",
        "子任務 " +
          ((s?.kids.length || 0) +
            terminals().filter((q) => q.parent && q.state === "live" && local(q)).length),
      ],
      ["idle", "閒置 " + idleAgents(all, this.limit, Date.now()).length],
      ["services", "背景服務"],
    ]
    hd.child(
      row().children(
        ls.map(([id, title]) => button("page-" + id, title, (c) => this.change(id, c), this.page === id)),
      ),
    )
    for (const message of [this.errors.monitor, this.errors.accounts, this.errors.plans, this.error])
      if (message) hd.child(text(message, t.ansi3))
    return hd
  }
  editProfile(r, c, api = false) {
    this.form = {
      tag: r?.tag,
      tool: r?.tool || "claude",
      api,
      source: r?.source || "byteplus",
      funding: r?.funding || "unknown",
    }
    for (const [key, input] of Object.entries(this.fields)) input.set_value(r?.[key] || "")
    this.formError = ""
    this.note = ""
    this.fields.label.focus()
    c.notify()
  }
  saveProfile(change, cx) {
    if (this.saving || this.busy.accounts || this.busy.plans) return
    if (
      ["label", "purpose", "billing", "region", "model"].some((k) =>
        /(:\/\/|^sk-|^AIza|^AKIA|^vck_|[a-z0-9]{32,})/i.test((change[k] || "").trim()),
      )
    ) {
      this.formError = "這裡只填別名和模型代號，請移除網址或金鑰。"
      cx.notify()
      return
    }
    this.saving = true
    this.formError = ""
    this.note = ""
    cx.notify()
    cx.spawn(async (c) => {
      try {
        const id = Date.now().toString(36) + Math.random().toString(36).slice(2, 12)
        await writeTextFile(
          home() + "/.config/herdr-account-router/jobs/" + id + ".json",
          JSON.stringify(change),
          null,
        )
        const [cmd, ...args] = python()
        const res = await exec(cmd, [...args, "profile", id], { timeout: 8000 })
        if (res.code !== 0) throw Error("profile")
        const info = JSON.parse(res.stdout)
        if (info.error) {
          this.formError = info.error
          return
        }
        this.fold.clear()
        this.highlight = info.tag
        this.form = null
        this.picked = null
        this.approval = null
        this.note =
          change.op === "api"
            ? "草稿已儲存，未連線或計費。"
            : change.op === "add"
              ? "已新增，請按「登入」連結訂閱。"
              : change.op === "rename"
                ? "名稱與分類已儲存。"
                : change.paused
                  ? "已暫停接新任務，原本的工作會繼續。"
                  : "已恢復接任務。"
        this.read(change.op === "api" ? "plans" : "accounts", c)
      } catch {
        this.formError = "儲存失敗，請先更新清單後再試。"
      } finally {
        this.saving = false
        c.notify()
      }
    })
  }
  profileForm() {
    const box = section(),
      f = this.form,
      t = theme()
    const cancel = (c) => {
      this.form = null
      this.formError = ""
      c.notify()
    }
    const choose = (key, items) =>
      row().children(
        items.map(([id, name]) =>
          button(
            "opt-" + id,
            name,
            this.saving
              ? null
              : (c) => {
                  f[key] = id
                  this.formError = ""
                  c.notify()
                },
            f[key] === id,
          ),
        ),
      )
    const input = (key, title) =>
      row()
        .child(text(title).w(96))
        .child(
          Input.new(this.fields[key])
            .flex_1()
            .h(36)
            .px(10)
            .rounded(7)
            .border_1()
            .border_color(t.input)
            .bg(t.background)
            .text_size(14)
            .text_color(t.foreground),
        )
    const heading = f.api
      ? f.tag
        ? "編輯 API 草稿"
        : "設定 API 來源"
      : f.tag
        ? "改名與分類"
        : "新增訂閱帳戶"
    box.child(
      row()
        .child(line(heading).font_semibold())
        .child(button("cancel", "取消", this.saving ? null : cancel)),
    )
    if (f.api) {
      for (const [name, keys] of Object.entries(apiTypes)) {
        box.child(
          row()
            .child(text(name).w(96))
            .child(
              choose(
                "source",
                keys.map((id) => [id, sources[id]]),
              ),
            ),
        )
      }
    } else if (!f.tag)
      box.child(
        choose("tool", [
          ["claude", "Claude Code"],
          ["codex", "Codex"],
          ["agy", "Gemini"],
        ]),
      )
    box.child(input("label", "名稱"))
    const label = this.fields.label.value().trim()
    const change = { op: f.api ? "api" : f.tag ? "rename" : "add", tag: f.tag, label, tool: f.tool }
    if (!f.api) {
      box.child(input("purpose", "用途分類"))
      change.purpose = this.fields.purpose.value().trim()
      const choices = [
        ...new Set([...this.rows.map((r) => r.purpose).filter(Boolean), "公司", "個人", "測試"]),
      ].slice(0, 4)
      box.child(
        row()
          .child(small("快速選擇").w(96))
          .children(
            [...choices, "未分類"].map((v, i) =>
              button(
                "quick-" + i,
                v,
                (c) => {
                  this.fields.purpose.set_value(v === "未分類" ? "" : v)
                  c.notify()
                },
                (change.purpose || "未分類") === v,
              ),
            ),
          ),
      )
    }
    const regional = ["bedrock", "vertex", "byteplus"].includes(f.source)
    if (f.api) {
      box
        .child(input("billing", f.source === "vertex" ? "專案別名" : "帳單別名"))
        .child(input("model", f.source === "byteplus" ? "模型或端點" : "模型代號"))
      if (regional) box.child(input("region", "區域"))
      box
        .child(choose("funding", Object.entries(funds)))
        .child(small("只存別名，請勿貼上金鑰。贈額要由供應商確認，同一帳單上的贈額只算一次。"))
      Object.assign(change, {
        source: f.source,
        funding: f.funding,
        model: this.fields.model.value().trim(),
        billing: this.fields.billing.value().trim(),
        region: regional ? this.fields.region.value().trim() : "",
      })
    } else
      box.child(
        small(
          f.tag
            ? "只改本機名稱和用途，登入和既有分頁不變。"
            : f.tool === "agy"
              ? "使用獨立的 Antigravity 主目錄，既有設定不會自動帶入。"
              : "先建本機設定，再開啟官方登入。名稱最多 18 字，不用填信箱或密碼。",
        ),
      )
    const valid =
      label.length > 0 &&
      label.length <= 18 &&
      (!f.api || (change.model && change.billing && (!regional || change.region)))
    const enabled = valid && !this.saving && !this.busy.accounts && !this.busy.plans
    const title = this.saving ? "儲存中…" : f.api ? "儲存草稿" : f.tag ? "儲存" : "建立帳戶"
    return box.child(
      row()
        .child(line(this.formError || (label.length > 18 ? "名稱最多 18 字。" : ""), t.ansi3))
        .child(button("save", title, enabled ? (c) => this.saveProfile(change, c) : null, enabled)),
    )
  }
  accounts(api = false) {
    const t = theme(),
      box = stack()
    const pending = this.saving || this.busy.accounts || this.busy.plans
    const title = api
      ? "API 來源"
      : "我的訂閱    " + this.rows.filter((r) => r.state === "ready").length + " 個已連結"
    if (this.form) box.child(this.profileForm())
    else
      box.child(
        row()
          .child(line(title).font_semibold())
          .child(
            button(
              "add-profile",
              api ? "新增 API 來源" : "新增帳戶",
              pending ? null : (c) => this.editProfile(null, c, api),
              true,
            ),
          ),
      )
    if (this.busy[api ? "plans" : "accounts"]) box.child(small(api ? "讀取設定…" : "正在確認登入和剩餘額度…"))
    if (!this.form && this.formError) box.child(text(this.formError, t.ansi3))
    if (this.note) box.child(text(this.note, t.accent))
    const rows = api ? this.plans : this.rows
    if (this.form) return box
    let groups
    if (api) {
      box.child(small("只儲存設定草稿，不會連線或計費。贈額跟著帳單，訂閱用完會停下。"))
      groups = Object.entries(apiTypes).map(([name, keys]) => [
        name,
        rows.filter((r) => keys.includes(r.source)),
      ])
    } else {
      box.child(
        row()
          .children(
            [
              ["provider", "依服務"],
              ["purpose", "依用途"],
              ["state", "依狀態"],
            ].map(([id, n]) =>
              button(
                "by-" + id,
                n,
                (c) => {
                  this.by = id
                  this.fold.clear()
                  c.notify()
                },
                this.by === id,
              ),
            ),
          )
          .child(line(""))
          .child(small("暫停只影響新任務，不會登出。")),
      )
      groups = groupProfiles(rows, this.by)
    }
    for (const [name, items] of groups) {
      const key = (api ? "api-" : this.by + "-") + name,
        closed = this.fold.has(key)
      const heading = row()
        .py(4)
        .child(text(name).font_semibold())
        .child(line(String(items.length) + (api ? " 份草稿" : " 個帳戶"), t.muted))
      if (api)
        heading.child(
          button(
            "add-" + key,
            "新增",
            pending
              ? null
              : (c) => {
                  this.editProfile(null, c, true)
                  this.form.source = apiTypes[name][0]
                  c.notify()
                },
          ),
        )
      if (items.length)
        heading.child(
          button("fold-" + key, closed ? "展開" : "收起", (c) => {
            if (closed) this.fold.delete(key)
            else this.fold.add(key)
            c.notify()
          }),
        )
      box.child(heading)
      if (closed) continue
      if (api && !items.length) box.child(small(apiTypes[name].map((k) => sources[k]).join("    ")))
      for (const r of items) {
        const info = row().child(line(r.label).font_semibold())
        const card = stack().pb(8).border_b_1().border_color(t.border)
        if (api) {
          info
            .child(small(sources[r.source]))
            .child(text("草稿", t.ansi3))
            .child(button("plan-" + r.tag, "編輯", pending ? null : (c) => this.editProfile(r, c, true)))
          box.child(
            card
              .child(info)
              .child(
                line(r.billing + "  /  " + r.model + "   " + r.region + "   " + funds[r.funding], t.muted),
              ),
          )
          continue
        }
        const paused = r.state === "paused"
        const details = [
          this.by === "provider" ? "" : provider(r.tag),
          r.plan,
          this.by === "purpose" ? "" : r.purpose,
        ].filter(Boolean)
        if (details.length) info.child(small(details.join("  ")).truncate())
        info.child(text(summary(r), r.state === "ready" ? t.foreground : t.muted, 12))
        if (r.state === "setup")
          info.child(
            button(
              "login-" + r.tag,
              "登入",
              !pending && this.validSpace() ? () => this.login(r.tag) : null,
              true,
            ),
          )
        info.child(button("edit-" + r.tag, "改名與分類", pending ? null : (c) => this.editProfile(r, c)))
        info.child(
          button(
            "pause-" + r.tag,
            paused ? "恢復接任務" : "暫停接新任務",
            pending ? null : (c) => this.saveProfile({ op: "pause", tag: r.tag, paused: !paused }, c),
          ),
        )
        card.child(info)
        const resets = r.windows.filter((w) => w.reset).map((w) => w.label + " " + clock(w.reset))
        if (resets.length) card.child(small("重置    " + resets.join("    ")))
        if (r.state === "ready" && !r.windows.length)
          card.child(small(isClaude(r.tag) ? "尚無新用量，請手動選用。" : "請確認訂閱與額度，再按更新。"))
        if (r.state === "setup" && !this.validSpace()) card.child(small("請在本機工作區登入。"))
        box.child(card)
      }
    }
    if (!api) box.child(small("登入後請回來按「更新」。選「改名與分類」可指定公司、個人或自訂用途。"))
    return box
  }
  overview(all, map) {
    const t = theme(),
      list = sessions(all, this.status, this.query)
    const box = stack().child(
      row()
        .child(
          Input.new(this.search)
            .flex_1()
            .h(36)
            .px(11)
            .rounded(7)
            .border_1()
            .border_color(t.input)
            .bg(t.background)
            .text_size(14)
            .text_color(t.foreground),
        )
        .child(
          button(
            "clear-search",
            "清除",
            this.query
              ? (c) => {
                  this.search.set_value("")
                  this.query = ""
                  this.offset = 0
                  c.notify()
                }
              : null,
          ),
        )
        .child(button("create-task", "新任務", (c) => this.change("job", c), true)),
    )
    const scope = sessions(all, "", this.query)
    box.child(
      row().children(
        [["", "全部"], ...Object.entries(states)].map(([k, title]) =>
          button(
            "state-" + k,
            title + " " + scope.filter((a) => !k || a.status === k).length,
            (c) => {
              this.status = k
              this.offset = 0
              c.notify()
            },
            this.status === k,
          ),
        ),
      ),
    )
    const usage = new Map()
    for (const p of this.snap?.services || []) {
      const address = owner(p, map)
      if (address) usage.set(address, Math.max(usage.get(address) || 0, p.mb))
    }
    const now = Date.now()
    if (!list.length)
      return box.child(
        small(this.query ? "找不到相符分頁，請清除搜尋或切換狀態。" : "目前沒有這個狀態的工作。"),
      )
    return this.paged(box, list, (a, i) => {
      const time = a.since ? age(Math.max(0, now - a.since) / 1000) : "時間未知"
      const name = a.pane_name || a.title || a.tab_name || a.address
      const label = [a.space_name, a.tab_name !== name ? a.tab_name : "", toolName(a), a.address]
        .filter(Boolean)
        .join("  /  ")
      const entry = row()
        .child(text(states[a.status], t[a.status] || t.foreground, 12).w(62))
        .child(line(name).font_semibold())
        .child(small(time))
        .child(this.focusButton("session-" + i, a.address))
      return stack()
        .pb(8)
        .border_b_1()
        .border_color(t.border)
        .child(entry)
        .child(
          row()
            .child(line(label, t.muted))
            .child(small(usage.has(a.address) ? "最大程序 " + mb(usage.get(a.address)) : "")),
        )
    })
  }

  plan(all) {
    const result = classify(this.text, this.mode)
    const ordered = route(matching(this.rows, this.purpose), result.kind, busyCounts(all))
    const selected =
      ordered.find((r) => r.tag === this.picked) ||
      (!this.picked ? ordered.find((r) => left(r) !== null) : null)
    const gate = loadGate(this.snap, all.filter((a) => a.status === "working").length, maxActive)
    const reason = !this.validSpace()
      ? "請從本機工作區重新開啟"
      : !this.folder
        ? "選擇工作目錄"
        : this.busy.accounts || this.busy.monitor
          ? "更新中…"
          : !this.updated || Date.now() / 1000 - this.updated > 90
            ? "請按更新核對帳戶"
            : !this.text.trim()
              ? "先輸入要做的事"
              : this.text.length > 4000
                ? "任務上限 4000 字"
                : !selected
                  ? "選擇可用帳戶"
                  : result.kind === "handoff" && !this.released
                    ? "先確認原任務已停止寫入"
                    : gate === "busy"
                      ? this.skip
                        ? ""
                        : "先確認負載"
                      : gate
    return { ...result, ordered, selected, gate, reason }
  }
  launch(cx) {
    const p = this.plan(agents().filter(local))
    if (this.working || this.saving || p.reason || this.page !== "job") return
    const tag = p.selected.tag,
      folder = this.folder
    const payload = JSON.stringify({
      tag,
      kind: p.kind,
      folder,
      text: this.text.trim(),
      released: this.released,
      manual: !!this.picked,
      override: this.skip,
      purpose: p.selected.purpose || "",
    })
    if (this.approval !== payload) {
      this.approval = payload
      cx.notify()
      return
    }
    this.working = true
    this.error = ""
    cx.notify()
    cx.spawn(async (c) => {
      const id = Date.now().toString(36) + Math.random().toString(36).slice(2, 12)
      try {
        await writeTextFile(home() + "/.config/herdr-account-router/jobs/" + id + ".json", payload, null)
        if (!this.validSpace() || this.approval !== payload || folder !== this.folder) throw Error("changed")
        run("tab.new", {
          space: this.space,
          folder,
          name: "[" + tag + "] " + names[tag] + " " + labels[p.kind] + " · " + id.slice(-5),
          argv: [...python(), "launch", id],
        })
        this.dismiss()
      } catch {
        this.error = "未送出，請確認本機工作區與資料夾後重試。"
        this.working = false
        this.approval = null
        c.notify()
      }
    })
  }
  job(all) {
    const p = this.plan(all),
      t = theme(),
      busy = busyCounts(all)
    const change = (key, val, c) => {
      this[key] = val
      this.approval = null
      if (key !== "skip") this.skip = false
      c.notify()
    }
    const box = stack()
      .child(
        row()
          .child(line(this.folder || "無本機目錄", t.muted))
          .child(
            button("folder", "選擇資料夾", (c) =>
              c.spawn(async (x) => {
                try {
                  const path = await pickFolder({ prompt: "工作目錄" })
                  if (path) {
                    this.released = false
                    change("folder", path, x)
                  }
                } catch {
                  this.error = "無法選擇資料夾"
                  x.notify()
                }
              }),
            ),
          ),
      )
      .child(
        Input.new(this.input)
          .h(42)
          .px(11)
          .rounded(8)
          .border_1()
          .border_color(t.input)
          .bg(t.background)
          .text_size(14)
          .text_color(t.foreground),
      )
      .child(
        row().children(
          Object.keys(labels).map((k) =>
            button(
              "kind-" + k,
              labels[k],
              (c) => {
                this.picked = null
                this.released = false
                change("mode", k, c)
              },
              this.mode === k,
            ),
          ),
        ),
      )
    const tips = {
      design: "Claude 規劃，先不改檔",
      build: "Claude 在新 Git 工作目錄開發",
      verify: "Claude 驗收，保留測試結果",
      review: "Codex 唯讀審查，額度不足時推薦 Gemini",
      double: "由 Claude 協調 Codex 與 Gemini 雙審，缺一份就回報",
      read: "Gemini 優先，請在說明列出要讀的檔案",
      handoff: "開啟新對話，只交接你填寫的摘要",
    }
    box.child(
      text(tips[p.kind] + (p.risk && p.kind !== "double" ? " · 涉及高風險，交付前需雙審" : ""), t.foreground),
    )
    const list = section().child(
      row()
        .child(line("選擇帳戶"))
        .child(button("auto", "恢復推薦", (c) => change("picked", null, c)))
        .child(button("accounts", "管理帳戶", (c) => this.change("accounts", c))),
    )
    const purposes = [...new Set(this.rows.map((r) => r.purpose || "未分類"))]
    if (purposes.length > 1 || this.purpose) {
      const options = ["", ...purposes]
      for (let i = 0; i < options.length; i += 4)
        list.child(
          row()
            .child(small(i ? "" : "用途").w(42))
            .children(
              options.slice(i, i + 4).map((title, n) =>
                button(
                  "use-" + (i + n),
                  title || "全部",
                  (c) => {
                    this.picked = null
                    change("purpose", title, c)
                  },
                  this.purpose === title,
                ),
              ),
            ),
        )
      if (this.purpose && !p.ordered.length)
        list.child(small("目前用途下沒有合適的帳戶。請改選用途或調整任務，不會跨組選用。"))
    }
    if (!p.ordered.length && !this.purpose)
      list.child(
        small(this.busy.accounts ? "正在檢查可用帳戶…" : "沒有可用帳戶，請到「管理帳戶」登入或恢復接任務。"),
      )
    for (const r of p.ordered) {
      list.child(
        row()
          .child(
            button(
              "pick-" + r.tag,
              names[r.tag],
              (c) => change("picked", r.tag, c),
              r.tag === p.selected?.tag,
            ),
          )
          .child(line((r.purpose ? r.purpose + "    " : "") + summary(r)))
          .child(small("執行中 " + (busy[r.tag] || 0)))
          .child(text(r.tag === p.selected?.tag ? (this.picked ? "已指定" : "推薦") : "", t.accent)),
      )
    }
    box.child(list)
    if (p.kind === "handoff")
      box.child(
        button(
          "release",
          this.released ? "✓ 原任務已暫停" : "確認原任務已停止寫入、帳戶有權限",
          (c) => change("released", !this.released, c),
          this.released,
        ),
      )
    if (p.gate === "busy")
      box.child(
        row()
          .child(line("達到工作上限、負載高或壓力未知。", t.ansi3))
          .child(button("reduce-load", "先看負載", (c) => this.change("services", c)))
          .child(
            button(
              "override",
              this.skip ? "已確認" : "仍要開新任務",
              (c) => change("skip", !this.skip, c),
              this.skip,
            ),
          ),
      )
    const enabled = !p.reason && !this.working && !this.saving
    const ask = this.approval ? "確認開新分頁" : "查看安排"
    if (this.approval)
      box.child(
        text(
          "將在所選資料夾開啟新分頁，交給 " +
            provider(p.selected?.tag || "A") +
            " 的「" +
            names[p.selected?.tag] +
            "」。",
          t.accent,
        ),
      )
    return box.child(
      row()
        .child(line(p.reason || "不自動換帳戶或改走付費 API。請勿輸入密碼或機密。", t.muted))
        .child(
          button("launch", this.working ? "啟動中…" : ask, enabled ? (c) => this.launch(c) : null, enabled),
        ),
    )
  }

  paged(box, items, draw) {
    const start = this.offset >= items.length ? 0 : this.offset
    if (!items.length)
      return box.child(section().child(small(this.busy.monitor ? "正在讀取…" : "目前沒有符合的項目")))
    const move = (n, c) => {
      this.offset = n
      c.notify()
    }
    if (items.length > 10)
      box.child(
        row()
          .child(line(start + 1 + "–" + Math.min(start + 10, items.length) + " / " + items.length))
          .child(button("prev", "上一頁", start ? (c) => move(start - 10, c) : null))
          .child(button("next", "下一頁", start + 10 < items.length ? (c) => move(start + 10, c) : null)),
      )
    return box.children(items.slice(start, start + 10).map(draw))
  }
  tab(address, all) {
    const a = all.find((v) => v.address === address)
    return a ? [a.space_name, a.tab_name || a.title || a.address].join(" / ") : address || "來源未確認"
  }
  kids(all, terms, map) {
    const direct = terms.filter((q) => q.parent && q.state === "live" && local(q))
    const indexed = this.snap?.kids || []
    const old = indexed.filter((k) => k.age >= 900).length
    const box = stack()
      .child(
        text(
          "Herdr 子分頁 " +
            direct.length +
            "    未結案記錄 " +
            indexed.length +
            "    其中 " +
            old +
            " 筆超過 15 分鐘沒更新",
        ),
      )
      .child(small("另有 " + (this.snap?.older || 0) + " 筆 Codex 記錄超過 24 小時未更新，未列入本頁。"))
      .child(small("Claude 限存活的主程序，Codex 限近 24 小時有更新的開放記錄。未結案不代表正在執行。"))
    return this.paged(box, [...direct, ...indexed], (k, i) => {
      if (k.address)
        return section()
          .child(
            row()
              .child(line(toolName(k) + "  " + k.address + "  ·  " + (k.status || k.state)))
              .child(
                button("peek-" + i, "查看子任務", () => {
                  this.dismiss()
                  run("terminal.peek", { terminal: k.address })
                }),
              ),
          )
          .child(small("上層  " + this.tab(k.parent, all)).truncate())
      const addr = owner(k, map)
      return section()
        .child(
          row()
            .child(
              line((names[k.account] || k.label || provider(k.account)) + "  ·  " + k.role + "  #" + k.ref),
            )
            .child(text(age(k.age) + " 前更新", k.age >= 900 ? theme().ansi3 : theme().muted))
            .child(this.focusButton("child-" + i, addr)),
        )
        .child(
          small(
            (k.owner ? "主程序 " + k.owner : "上層 #" + k.thread) + "    " + this.tab(addr, all),
          ).truncate(),
        )
    })
  }
  idle(all, map) {
    const now = Date.now(),
      idle = idleAgents(all, this.limit, now)
    const usage = new Map()
    for (const proc of this.snap?.services || []) {
      const addr = owner(proc, map)
      if (addr) usage.set(addr, Math.max(usage.get(addr) || 0, proc.mb))
    }
    if (this.idleByMemory) idle.sort((a, b) => (usage.get(b.address) || 0) - (usage.get(a.address) || 0))
    const box = stack()
      .child(
        row()
          .child(line("排序"))
          .child(
            button(
              "duration",
              "最久",
              (c) => {
                this.idleByMemory = false
                this.offset = 0
                c.notify()
              },
              !this.idleByMemory,
            ),
          )
          .child(
            button(
              "ram",
              "最大單一程序",
              (c) => {
                this.idleByMemory = true
                this.offset = 0
                c.notify()
              },
              this.idleByMemory,
            ),
          )
          .children(
            [15, 30, 60, 240].map((n) =>
              button(
                "min-" + n,
                n >= 60 ? n / 60 + " 小時" : n + " 分",
                (c) => {
                  this.limit = n
                  this.offset = 0
                  c.notify()
                },
                this.limit === n,
              ),
            ),
          ),
      )
      .child(small("只列已完成或閒置的 Agent。工作中、等待回覆和時間未知的分頁會保留在原清單。"))
    return this.paged(box, idle, (a, i) =>
      section()
        .child(
          row()
            .child(line(this.tab(a.address, all)))
            .child(
              text((a.status === "done" ? "已完成 " : "閒置 ") + age((now - a.since) / 1000), theme().accent),
            )
            .child(this.focusButton("idle-" + i, a.address)),
        )
        .child(
          small(
            toolName(a) +
              "  ·  " +
              a.address +
              (usage.has(a.address) ? "   最大程序 " + mb(usage.get(a.address)) : "") +
              (a.pinned ? "  ·  已釘選" : ""),
          ),
        ),
    )
  }
  services(all, map) {
    const services = this.snap?.services || []
    const listening = services.filter((p) => p.ports.length)
    const rows =
      this.filter === "ports"
        ? listening
        : this.filter === "cpu"
          ? [...services].sort((a, b) => b.cpu - a.cpu)
          : services
    const linkedCount = services.filter((p) => owner(p, map)).length
    const box = stack()
      .child(
        row()
          .child(line("開發與監聽程序 " + services.length + "  ·  配對 " + linkedCount))
          .children(
            [
              ["memory", "記憶體"],
              ["cpu", "CPU"],
              ["ports", "監聽 " + listening.length],
            ].map(([id, n]) =>
              button(
                "sort-" + id,
                n,
                (c) => {
                  this.filter = id
                  this.offset = 0
                  c.notify()
                },
                this.filter === id,
              ),
            ),
          ),
      )
      .child(small("每個核心最多 100%。記憶體可能共用，不能加總當作可釋放量。未配對也可能是正常服務。"))
    return this.paged(box, rows, (p, i) => {
      const addr = owner(p, map)
      return section()
        .child(
          row()
            .child(line(p.name + "   #" + p.pid))
            .child(text(mb(p.mb), p.mb >= 1024 ? theme().ansi3 : theme().foreground))
            .child(text("   CPU " + p.cpu + "%   ", p.cpu >= 80 ? theme().ansi3 : theme().muted))
            .child(this.focusButton("proc-" + i, addr)),
        )
        .child(
          row()
            .child(line(this.tab(addr, all), theme().muted))
            .child(
              small(
                (p.ports.length ? "監聽 " + p.ports.slice(0, 4).join(", ") + "    " : "") + "已執行 " + p.age,
              ),
            ),
        )
    })
  }
  render(cx) {
    const t = theme(),
      all = agents().filter(local)
    if (this.dock) {
      const width = layout()?.children?.find((el) => el.id === "sidebar")?.size?.px || 268
      const bar = row().h(44).px(6).justify_center()
      if (width < 220) return bar.child(button("router", "工作", () => openPanel("overview"), true))
      return bar
        .child(button("add", "我的工作", () => openPanel("overview"), true))
        .child(button("watch", "監看", () => openPanel("services")))
        .child(button("profiles", "帳戶", () => openPanel("accounts")))
    }
    const terms = terminals(),
      map = linked(terms)
    const page =
      this.page === "overview"
        ? this.overview(all, map)
        : this.page === "kids"
          ? this.kids(all, terms, map)
          : this.page === "idle"
            ? this.idle(all, map)
            : this.page === "services"
              ? this.services(all, map)
              : this.page === "accounts" || this.page === "plans"
                ? this.accounts(this.page === "plans")
                : this.job(all)
    return v_flex()
      .size_full()
      .bg(t.popover)
      .p(16)
      .gap(14)
      .child(this.header(all, cx))
      .child(
        v_flex()
          .id("router-" + this.page + "-" + this.offset)
          .flex_1()
          .min_h(0)
          .overflow_y_scrollbar()
          .child(page),
      )
  }
}
