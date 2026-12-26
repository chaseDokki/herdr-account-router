# Herdr Account Router

A native Herdr Desktop mod for macOS. Name your Claude Code, Codex and Antigravity (Gemini) profiles, choose a subscription for each new task, and trace busy processes back to the tabs that started them. The interface is in Traditional Chinese.

**Preview 0.1** · [繁體中文操作流程與產品規劃](WORKFLOW.zh-TW.md) · [MIT](LICENSE)

## Try it

You need Herdr Desktop with the `herdr-app` command on PATH, macOS with `/usr/bin/python3` (3.9 or later), and at least one supported CLI (`claude`, `codex`, `agy`). Open Herdr once. Quit any unsaved settings edits before switching layouts.

```sh
git clone https://github.com/chaseDokki/herdr-account-router.git
cd herdr-account-router
python3 -B install.py
```

Follow the printed command to switch to a **copy** of the current layout. The installer checks the mod first, leaves the source layout alone and refuses to replace conflicting files. To choose a source layout, use `--base main`. If the layout has no sidebar column, use `--mod-only` and open **我的工作與監看 · Account Router** from the palette. Direct page commands require the sidebar copy.

1. **我的工作** opens existing sessions first. Search by space, tool or title and return to a tab. Pending decisions are listed first.
2. **帳戶** opens Accounts. The three default entries use the existing local CLIs. Use **改名與分類** to change a local label and assign a purpose, such as work or personal. Group the list by provider, purpose or state. Use **新增帳戶**, choose a service, name the profile, then choose **登入** to sign in with the provider in a new local tab. Return and press **更新**. Use distinct accounts that you are authorized to use.
3. **新任務** opens a new task. Choose a purpose to limit suggestions to that group. Check the folder, describe the task and check the suggested account. Preview, then confirm. Planning and development prefer Claude, review prefers Codex with Gemini as an alternative, and reading prefers Gemini. A double review asks a Claude coordinator for two independent reviews. Check the actual reports. The router cannot certify their completion.
4. **監看** opens Monitor. Inspect CPU, memory or listening ports and **回分頁** to return to a matched tab. **子任務** lists reported children and recent unfinished records. **閒置** filters completed and idle agents by age. Decide whether to stop work in the original tab. The monitor never kills processes or removes working directories.
5. **API** stores local planning drafts for seven providers. There is no live API connection, key entry, spend tracking, credit claim or paid fallback in this preview.

## How it works

- A profile has a permanent local ID. Renaming it keeps its directory. Pausing prevents new dispatches and leaves running tabs alone. Existing tab captions may still show the previous name. Nothing switches accounts mid-conversation.
- Added Claude profiles use `CLAUDE_CONFIG_DIR`. Added Codex profiles use `CODEX_HOME` with ChatGPT sign-in and file-based CLI auth in a private user directory. Added Gemini profiles use independent HOME and XDG directories with Antigravity in embedded mode. This is experimental. It changes which configuration and tools the embedded CLI can see. Check the account in the provider before sending real work. Other installations of Gemini CLI are not used.
- Claude usage comes from the status line of router-launched sessions. The default status line is overridden for those launches only. Readings older than 15 minutes are ignored. Unknown Claude quota requires a manual choice. Codex uses the CLI app server's rate-limit method. Gemini uses `agy usage`. Unreadable Codex/Gemini quota prevents dispatch. Zero remaining capacity blocks a profile. Gemini reserves 5%. The router does not buy credits. Provider-side settings, extra usage, agents, hooks, tools and account policies may still incur costs.
- The router asks for an extra confirmation at four local working agents, user CPU at 85% of machine capacity, or elevated/unknown memory pressure. Critical memory pressure stops new router launches. It does not throttle other applications. The process view samples on demand and every 30 seconds while a monitor page is visible. No extra daemon is installed.
- Process association uses known local terminal PIDs and their ancestry. Resident memory can include shared pages. An unpaired process might be a shared service. Metadata may outlive tasks. Claude inspection is limited to live CLI indexes, child metadata and modification times. Codex checks open relationships in the local read-only v5 state index for the past 24 hours. Versions and metadata formats can change. No transcript text is read by the monitor.

## Local data and limits

The mod lives under the Herdr app home in `mods/account-router`. Settings, separate profiles and short-lived task files live in `~/.config/herdr-account-router`. Keep this directory private and out of version control. The mod never asks you to paste credentials. Provider CLIs handle sign-in and may store login data locally. Do not put secrets into tasks or labels. A task file is consumed once, expires after 90 seconds, and abandoned requests older than two minutes are swept at the next accounts refresh. Confirmed tasks reach provider CLIs as arguments and may appear in process listings, provider history or terminal scrollback.

Optional local `config.json` keys include `executables` (an object mapping CLI names to absolute paths), `existingClaudeMeter` (reuse a compatible primary usage log), and opt-in adapters `codexReviewer`, `geminiReader`, `shareClaudeRules`. Leave the latter disabled unless you own and have reviewed those local tools and rules. The mod does not include or require private adapters.

Tested with Herdr Desktop 0.1.21 on macOS. Tests use temporary profiles and stub CLIs. New account sign-in, subscription access and billing depend on the actual provider. For rollback, switch to your original layout. Back up any local edits before replacing the mod. Removing the layout or mod does not sign you out or remove profiles.

## Development

Node 22+ is useful for the standalone routing tests. No packages to install.

```sh
node --test tests/*.test.mjs
python3 -B -m unittest discover -s tests
python3 -B tests/native_check.py
```

Independent project. No affiliation with Herdr or the model providers.
