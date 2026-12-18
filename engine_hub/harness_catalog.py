"""Catalog of agent tools for Engine Hub: harnesses (coding and general agents), skill systems, hook systems, connectors (MCP servers)
and plugin systems. No Qt. Reusable module.

Every item: id, name, kind, short, how, why, best, when, api ('openai' | 'anthropic' | 'either' | 'none'), needs (what the engine and model
must do: chat, stream, tools, longctx, anthropic), link, platforms.
Honest status: every recipe below comes from the tool's public documentation as far as known; none has been run with a real model through the
Hub yet unless 'tested' says so. recipe(id, ctx) builds the set-up text for the running engine.
ctx = {'root': gateway address like http://127.0.0.1:11500, 'base': root + '/v1', 'model': loaded model name, 'key': any text}"""

KINDS = [("harness", "Agent tools"), ("skill", "Skills"), ("hook", "Hooks"), ("connector", "Connectors (MCP)"), ("plugin", "Plugins")]
ALL = "all"
NOTE_UNTESTED = " Set-up text is from the tool's public documentation. Not run with a real model through Engine Hub yet."


def _h(id_, name, short, how, why, best, when, api, needs, link, platforms=ALL, tested=False):
    return dict(id=id_, name=name, kind="harness", short=short, how=how + NOTE_UNTESTED, why=why, best=best, when=when, api=api,
                needs=needs, link=link, platforms=platforms, tested=tested)


def _x(kind, id_, name, short, how, why, best, when, needs, link, api="none", platforms=ALL):
    return dict(id=id_, name=name, kind=kind, short=short, how=how, why=why, best=best, when=when, api=api, needs=needs, link=link,
                platforms=platforms, tested=False)


CODING = ["chat", "stream", "tools", "longctx"]

ITEMS = [
    # ---------------------------------------------------------------- terminal coding agents
    _h("claude_code", "Claude Code", "Anthropic's coding agent for the terminal. Talks the Anthropic style, so it needs the Hub gateway.",
       "You run it in a project folder. It reads files, edits them and runs commands, asking you first. Engine Hub sets three environment values so it talks to the gateway instead of the cloud.",
       "The most complete agent loop: plans, edits, tests, skills, hooks, plugins and MCP connectors.",
       "Big code changes on a model with good tool calling.", "Pick it when the loaded model follows tool instructions well.",
       "anthropic", CODING + ["anthropic"], "https://github.com/anthropics/claude-code"),
    _h("opencode", "OpenCode", "Open-source terminal coding agent that works with any OpenAI-style engine.",
       "A terminal screen with chat and file tools. Provider and model are set in an opencode.json file; Engine Hub writes one for you.",
       "No account needed and it supports many providers, so it is a good first test of a local engine.",
       "General coding with local models.", "A safe first agent to try.", "openai", CODING, "https://opencode.ai"),
    _h("codex_cli", "Codex CLI", "OpenAI's terminal coding agent. Can point at another OpenAI-style address.",
       "Set in a config.toml file: a provider name, the address and the model. Newer versions may ask for the Responses style, which the gateway does not translate yet.",
       "Familiar to many people and scriptable.", "Quick edits in a repo.", "Try it after OpenCode.", "openai", CODING, "https://github.com/openai/codex"),
    _h("aider", "Aider", "Pair-programming tool in the terminal that edits files and makes git commits. Works without native tool calling.",
       "You add files to the chat and describe the change. Aider writes edits as text patches, so it works even with models that cannot call tools.",
       "The best choice when the model or engine has weak tool calling.", "Smaller local models.", "Pick it when other agents fail the tool test.",
       "openai", ["chat", "stream"], "https://aider.chat"),
    _h("goose", "Goose", "Open-source local agent from Block with extensions (MCP).",
       "Runs on your machine, uses extensions for tools. Set the OpenAI-compatible host and key in its settings.",
       "Strong MCP support.", "Agents that use many connectors.", "When you want connectors.", "openai", CODING, "https://github.com/block/goose"),
    _h("qwen_code", "Qwen Code", "Terminal coding agent tuned for Qwen models. Uses OpenAI-style settings.",
       "Reads the address, key and model from environment values.", "Made for Qwen's tool format, which many local engines serve.",
       "Qwen models.", "Pick it with a Qwen model.", "openai", CODING, "https://github.com/QwenLM/qwen-code"),
    _h("crush", "Crush", "Terminal coding agent from Charm with a clean screen and MCP support.",
       "Providers are set in a crush.json file with a type, an address and a model list.", "Nice terminal screen and works with local engines.",
       "People who like polished terminal tools.", "Optional.", "openai", CODING, "https://github.com/charmbracelet/crush"),
    _h("hermes_agent", "Hermes agent", "Open agent from Nous Research that uses tools and skills.",
       "Point its model setting at an OpenAI-style address.", "Built around open models with tool calling.", "Hermes-style models.", "Optional.",
       "openai", CODING, "https://github.com/NousResearch/hermes-agent"),
    _h("pi_agent", "Pi coding agent", "Small, hackable terminal coding agent.", "Choose a custom OpenAI-style provider in its settings.",
       "Very light, easy to change.", "Tinkerers.", "Optional.", "openai", CODING, "https://github.com/badlogic/pi-mono"),
    _h("openclaw", "OpenClaw", "Open personal agent that runs on your computer and talks through chat apps.",
       "Set a custom OpenAI-style provider in its configuration.", "An always-on assistant, not only a coding tool.", "Personal automation.",
       "Use a model with solid tool calling.", "openai", CODING, "https://github.com/openclaw/openclaw"),
    _h("linger", "Linger", "Open personal agent for your PC. It can run its own model through PolyStrata, or use another engine.",
       "Choose an OpenAI-style custom provider in Settings.", "Everyday tasks on your own computer.", "Home use.",
       "Optional.", "openai", CODING, "https://github.com/simplexai-labs/linger"),
    _h("open_interpreter", "Open Interpreter", "Lets a model run Python and shell code on your computer from a chat.",
       "Start it with the address, model and key on the command line.", "Quick scripting and data tasks.", "One-off jobs.",
       "Careful: it runs code. Use the safe sandbox.", "openai", ["chat", "stream", "tools"], "https://github.com/openinterpreter/open-interpreter"),
    _h("openhands", "OpenHands", "Full software-engineer agent in a browser, runs in Docker.",
       "Set the model as openai/<model> with a custom address in its settings page.", "Tackles whole issues, with a sandbox built in.",
       "Bigger tasks.", "When you have Docker and a strong model.", "openai", CODING, "https://github.com/All-Hands-AI/OpenHands"),
    # ---------------------------------------------------------------- editor agents
    _h("cline", "Cline", "VS Code agent that edits files and runs commands with your approval.",
       "In its settings choose the provider OpenAI Compatible, then type the address, key and model.", "Popular and easy.", "People who live in VS Code.",
       "Needs tool calling.", "openai", CODING, "https://github.com/cline/cline"),
    _h("roo_code", "Roo Code", "VS Code agent with modes (code, architect, debug).", "Same as Cline: provider OpenAI Compatible.",
       "More control over modes.", "VS Code users.", "Optional.", "openai", CODING, "https://github.com/RooCodeInc/Roo-Code"),
    _h("kilo_code", "Kilo Code", "VS Code and JetBrains agent that grew from Cline and Roo.", "Same: OpenAI Compatible provider.", "Works in two editors.",
       "Mixed editors.", "Optional.", "openai", CODING, "https://github.com/Kilo-Org/kilocode"),
    _h("continue_dev", "Continue", "Open-source assistant for VS Code and JetBrains: chat, edit, autocomplete.",
       "Models are set in config.yaml with provider openai and an apiBase.", "Also does autocomplete.", "Everyday coding help.", "Optional.",
       "openai", ["chat", "stream"], "https://github.com/continuedev/continue"),
    _h("zed_agent", "Zed editor agent", "The agent panel in the Zed editor.", "Add an OpenAI-compatible provider in Zed's settings.json.",
       "Fast editor.", "Zed users.", "Optional.", "openai", CODING, "https://zed.dev"),
    # ---------------------------------------------------------------- skills, hooks, plugins, connectors
    _x("skill", "agent_skills", "Agent Skills (SKILL.md folders)", "A skill is a folder with a SKILL.md file that teaches an agent one job.",
       "The agent reads each skill's short description and loads the full text only when the job matches. Engine Hub keeps your skill folders in one place and shows which agent tools read them.",
       "Teach agents your routines without retyping them.", "Repeated jobs such as reviews, releases or write-ups.", "When an agent keeps forgetting a routine.",
       ["chat", "tools"], "https://docs.claude.com/en/docs/claude-code/skills"),
    _x("skill", "project_rules", "Project rule files (AGENTS.md, CLAUDE.md)", "Plain text files in a project that every agent reads first.",
       "Put build commands, style rules and do-not-touch lists in one file. Most agent tools read AGENTS.md or their own name for it.",
       "Cheapest way to make every agent behave.", "Every project.", "Always.", ["chat"], "https://agents.md"),
    _x("hook", "claude_hooks", "Hooks (run a command at a moment)", "A hook runs your command when something happens, such as before a tool is used or after a file is edited.",
       "Used for formatting after edits, blocking dangerous commands, or logging. Set in the agent tool's settings file.",
       "Safety and automation without asking the model.", "Guard rails.", "When you want a rule the model cannot ignore.", [],
       "https://docs.claude.com/en/docs/claude-code/hooks"),
    _x("hook", "git_hooks", "Git hooks for agent edits", "Normal git hooks (pre-commit, pre-push) also catch what an agent changes.",
       "Run tests and format checks before an agent's commit goes through.", "Works with every agent tool.", "Any repo.", "Always.", [],
       "https://git-scm.com/docs/githooks"),
    _x("connector", "mcp_filesystem", "MCP: Filesystem", "Lets an agent read and write inside folders you name.",
       "Runs with npx. You list the allowed folders; nothing else is reachable.", "Safe file access with a clear boundary.", "Agents without their own file tools.",
       "Needs Node.js.", ["tools"], "https://github.com/modelcontextprotocol/servers"),
    _x("connector", "mcp_fetch", "MCP: Fetch", "Lets an agent download a web page and read it as text.", "Runs with uvx.", "Docs lookups.", "Research tasks.",
       "Needs uv (Python).", ["tools"], "https://github.com/modelcontextprotocol/servers"),
    _x("connector", "mcp_git", "MCP: Git", "Lets an agent read git history, diffs and make commits in one repository.", "Runs with uvx.", "History-aware edits.",
       "Reviews.", "Needs uv.", ["tools"], "https://github.com/modelcontextprotocol/servers"),
    _x("connector", "mcp_memory", "MCP: Memory", "A small knowledge graph the agent can save facts into and read back.", "Runs with npx.", "Remembers across chats.",
       "Long projects.", "Needs Node.js.", ["tools"], "https://github.com/modelcontextprotocol/servers"),
    _x("connector", "mcp_sequential", "MCP: Sequential thinking", "A tool that helps a model break a problem into steps.", "Runs with npx.", "Helps smaller models plan.",
       "Hard problems.", "Needs Node.js.", ["tools"], "https://github.com/modelcontextprotocol/servers"),
    _x("connector", "mcp_time", "MCP: Time", "Gives the agent the current time and time zones.", "Runs with uvx.", "Models do not know the date.", "Scheduling talk.",
       "Needs uv.", ["tools"], "https://github.com/modelcontextprotocol/servers"),
    _x("connector", "mcp_playwright", "MCP: Playwright browser", "Lets an agent drive a real browser to test web pages.", "Runs with npx.", "Testing your own sites.",
       "Web projects.", "Needs Node.js. Use only on sites you own.", ["tools"], "https://github.com/microsoft/playwright-mcp"),
    _x("connector", "mcp_context7", "MCP: Context7 docs", "Looks up current library documentation for the agent.", "Runs with npx.", "Fewer made-up function names.",
       "Any coding task.", "Needs Node.js and internet.", ["tools"], "https://github.com/upstash/context7"),
    _x("plugin", "claude_plugins", "Claude Code plugins", "A plugin bundles skills, commands, hooks and connectors into one install.",
       "Installed from a marketplace or a GitHub repo inside Claude Code.", "Share a whole setup in one step.", "Teams.", "When you reuse a setup.",
       ["tools"], "https://docs.claude.com/en/docs/claude-code/plugins"),
    _x("plugin", "opencode_plugins", "OpenCode plugins", "Small scripts that add tools or react to events in OpenCode.", "Listed in opencode.json.", "Extend a light agent.",
       "OpenCode users.", "Optional.", ["tools"], "https://opencode.ai/docs/plugins"),
    _x("plugin", "vscode_extensions", "VS Code agent extensions", "Cline, Roo Code, Kilo Code and Continue are installed as extensions.", "Install from the VS Code marketplace.",
       "One-click install.", "VS Code users.", "Optional.", [], "https://marketplace.visualstudio.com"),
]

BY_ID = {i["id"]: i for i in ITEMS}


def by_kind(kind=None):
    return [i for i in ITEMS if kind in (None, "all") or i["kind"] == kind]


# ------------------------------------------------------------------ set-up text
def _mcp(cmd, args):
    import json
    return {"kind": "mcp", "title": "Add to the agent tool's MCP settings", "file": "mcp_server.json",
            "text": json.dumps({"mcpServers": {"<name>": {"command": cmd, "args": args}}}, indent=2).replace("<name>", "server")}


def recipe(id_, ctx):
    """Returns {kind: env|json|toml|yaml|manual|mcp, title, text, file, env, run}. Never writes anything."""
    root, base, model, key = ctx["root"], ctx["base"], ctx["model"] or "your-model", ctx.get("key") or "enginehub"
    if id_ == "claude_code":
        return {"kind": "env", "title": "Start Claude Code against Engine Hub", "env": {
            "ANTHROPIC_BASE_URL": root, "ANTHROPIC_AUTH_TOKEN": key, "ANTHROPIC_MODEL": model, "ANTHROPIC_SMALL_FAST_MODEL": model,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}, "run": "claude"}
    if id_ == "opencode":
        import json
        return {"kind": "json", "title": "opencode.json (put it in your project folder or ~/.config/opencode/)", "file": "opencode.json",
                "text": json.dumps({"$schema": "https://opencode.ai/config.json", "provider": {"enginehub": {
                    "npm": "@ai-sdk/openai-compatible", "name": "Engine Hub", "options": {"baseURL": base, "apiKey": key},
                    "models": {model: {"name": model}}}}, "model": "enginehub/" + model}, indent=2), "run": "opencode"}
    if id_ == "codex_cli":
        t = ('model = "%s"\nmodel_provider = "enginehub"\n\n[model_providers.enginehub]\nname = "Engine Hub"\nbase_url = "%s"\n'
             'env_key = "ENGINEHUB_KEY"\nwire_api = "chat"\n' % (model, base))
        return {"kind": "toml", "title": "config.toml (merge into ~/.codex/config.toml)", "file": "config.toml", "text": t,
                "env": {"ENGINEHUB_KEY": key}, "run": "codex"}
    if id_ == "aider":
        return {"kind": "env", "title": "Start Aider against Engine Hub", "env": {"OPENAI_API_BASE": base, "OPENAI_API_KEY": key},
                "run": "aider --model openai/" + model}
    if id_ == "goose":
        return {"kind": "env", "title": "Start Goose with an OpenAI-compatible host", "env": {
            "GOOSE_PROVIDER": "openai", "OPENAI_HOST": root, "OPENAI_BASE_PATH": "v1/chat/completions", "OPENAI_API_KEY": key, "GOOSE_MODEL": model},
            "run": "goose session"}
    if id_ == "qwen_code":
        return {"kind": "env", "title": "Start Qwen Code", "env": {"OPENAI_BASE_URL": base, "OPENAI_API_KEY": key, "OPENAI_MODEL": model}, "run": "qwen"}
    if id_ == "crush":
        import json
        return {"kind": "json", "title": "crush.json (project folder or ~/.config/crush/)", "file": "crush.json", "run": "crush",
                "text": json.dumps({"$schema": "https://charm.land/crush.json", "providers": {"enginehub": {
                    "name": "Engine Hub", "type": "openai", "base_url": base, "api_key": key,
                    "models": [{"id": model, "name": model, "context_window": 32768, "default_max_tokens": 4096}]}}}, indent=2)}
    if id_ == "open_interpreter":
        return {"kind": "env", "title": "Start Open Interpreter", "env": {}, "run": 'interpreter --api_base %s --api_key %s --model openai/%s' % (base, key, model)}
    if id_ == "continue_dev":
        t = ("name: Engine Hub\nversion: 1.0.0\nschema: v1\nmodels:\n  - name: Engine Hub model\n    provider: openai\n    model: %s\n"
             "    apiBase: %s\n    apiKey: %s\n    roles: [chat, edit, apply]\n" % (model, base, key))
        return {"kind": "yaml", "title": "config.yaml for Continue", "file": "config.yaml", "text": t}
    if id_ == "zed_agent":
        import json
        return {"kind": "json", "title": "Add to Zed settings.json", "file": "zed_settings_snippet.json", "text": json.dumps({"language_models": {"openai_compatible": {
            "Engine Hub": {"api_url": base, "available_models": [{"name": model, "max_tokens": 32768}]}}}}, indent=2)}
    if id_ in ("cline", "roo_code", "kilo_code"):
        return {"kind": "manual", "title": "Type these into the extension's settings", "text":
                "API Provider:  OpenAI Compatible\nBase URL:      %s\nAPI Key:       %s\nModel ID:      %s\n" % (base, key, model)}
    if id_ in ("openhands",):
        return {"kind": "manual", "title": "Type these into OpenHands > Settings > LLM (Advanced)", "text":
                "Custom model:  openai/%s\nBase URL:      %s\nAPI key:       %s\n" % (model, base, key)}
    if id_ in ("hermes_agent", "pi_agent", "openclaw", "linger"):
        return {"kind": "manual", "title": "In its provider settings choose a custom OpenAI-compatible provider", "text":
                "Base URL:  %s\nAPI key:   %s\nModel:     %s\n" % (base, key, model)}
    if id_ == "mcp_filesystem":
        return _mcp("npx", ["-y", "@modelcontextprotocol/server-filesystem", "<folder you allow>"])
    if id_ == "mcp_fetch":
        return _mcp("uvx", ["mcp-server-fetch"])
    if id_ == "mcp_git":
        return _mcp("uvx", ["mcp-server-git", "--repository", "<path to repo>"])
    if id_ == "mcp_memory":
        return _mcp("npx", ["-y", "@modelcontextprotocol/server-memory"])
    if id_ == "mcp_sequential":
        return _mcp("npx", ["-y", "@modelcontextprotocol/server-sequential-thinking"])
    if id_ == "mcp_time":
        return _mcp("uvx", ["mcp-server-time"])
    if id_ == "mcp_playwright":
        return _mcp("npx", ["@playwright/mcp@latest"])
    if id_ == "mcp_context7":
        return _mcp("npx", ["-y", "@upstash/context7-mcp"])
    if id_ == "agent_skills":
        return {"kind": "manual", "title": "Skill folder layout", "text":
                "my-skill/\n  SKILL.md      (starts with a block holding name: and description:, then the steps)\n\nPut the folder where your agent tool reads skills,\n"
                "for example ~/.claude/skills/ for Claude Code. Keep the description short and specific so the agent knows when to use it."}
    if id_ == "project_rules":
        return {"kind": "manual", "title": "AGENTS.md starter", "file": "AGENTS.md", "text":
                "# Project rules\n\n- Build: <command>\n- Test: <command>\n- Style: <rules>\n- Never touch: <folders>\n"}
    if id_ == "claude_hooks":
        import json
        return {"kind": "json", "title": "Example hook: run a formatter after every file edit (settings.json)", "file": "hooks_example.json", "text": json.dumps({"hooks": {
            "PostToolUse": [{"matcher": "Edit|Write", "hooks": [{"type": "command", "command": "echo edited"}]}]}}, indent=2)}
    if id_ == "git_hooks":
        return {"kind": "manual", "title": "A pre-commit hook (save as .git/hooks/pre-commit and make it executable)", "file": "pre-commit",
                "text": "#!/bin/sh\n# stop the commit if the tests fail\n<your test command> || exit 1\n"}
    return {"kind": "manual", "title": "Install", "text": "See the project page: " + BY_ID.get(id_, {}).get("link", "")}
