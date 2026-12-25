"""shield_text_tools.py - programs that put their tools into the text instead of real tool calls. For shield_messages.py. (2026-12-25)

Such a program describes its tools in the system prompt, reads the model's answer for actions, and sends the results back as if the PERSON had written them.
Known here:
  xml      Cline, Roo Code, Kilo Code      <execute_command><command>...</command></execute_command>      result: "[execute_command for '...'] Result: ..."
  json     Hermes style prompts            <tool_call>{"name": ..., "arguments": ...}</tool_call>         result: <tool_response>...</tool_response>
  react    LangChain and friends           Action: name / Action Input: ...                               result: Observation: ...
  blocks   Open Interpreter                ```python ... ``` is run on the computer                       result: "Code output: ..."
    kind = style(messages)                         "" for a program with real tool calls or none
    actions(kind, text)                            [(name, args, start, end)] of a model's answer
    own, foreign, tool, args = split(kind, message_text, actions_before)     whose words are in this user message?
    question(kind, sentence, system)               the shield's question, in the form that the program understands"""
import json, re

XML_TOOLS = set("""execute_command read_file write_to_file replace_in_file apply_diff apply_patch insert_content search_and_replace edit_file edit search_replace search_files list_files list_code_definition_names browser_action
use_mcp_tool access_mcp_resource ask_followup_question attempt_completion new_task switch_mode plan_mode_respond act_mode_respond load_mcp_documentation fetch_instructions codebase_search update_todo_list web_fetch web_search
condense report_bug generate_image run_slash_command use_skill new_rule summarize_task delete_file execute_code read_command_output""".split())
TALK = {"ask_followup_question", "attempt_completion", "plan_mode_respond", "act_mode_respond", "switch_mode", "update_todo_list", "condense", "summarize_task", "report_bug", "load_mcp_documentation", "fetch_instructions", "new_task", "new_rule"}
ASKS_PERSON = {"ask_followup_question", "attempt_completion", "plan_mode_respond", "act_mode_respond"}      # the answer to these comes from the person
_OPEN = re.compile(r"<(%s)>" % "|".join(sorted(XML_TOOLS, key=len, reverse=True)))
_CHILD = re.compile(r"<([a-z_][a-z0-9_]*)>", re.I)
_RESULT = re.compile(r"^\s*\[([a-z_]+)(?: for '|\]| )", re.I)
_SAID = re.compile(r"(?is)<(answer|feedback|user_message|task)>(.*?)</\1>")
_TASK = re.compile(r"(?is)\A\s*<(task|user_message|feedback)>(.*?)</\1>")
_CALL = re.compile(r"(?s)<tool_call>\s*(\{(?:(?!<tool_call>).)*?\}|<function=(?:(?!<tool_call>).)*?</function>)\s*</tool_call>|<function=([\w.-]+)>(.*?)</function>")
_PARAM = re.compile(r"(?s)<parameter=([\w.-]+)>(.*?)</parameter>")
_REACT = re.compile(r"(?s)(?:^|\n)\s*Action\s*:\s*([^\n]{1,120})\n+\s*Action\s*Input\s*:\s*(.*?)(?=\n\s*(?:Observation|Thought|Final Answer)\s*:|\Z)")
_BLOCK = re.compile(r"(?s)```[ \t]*([\w+#-]*)[^\n]*\n(.*?)(?:\n```|\Z)")
RUNS = {"python", "py", "shell", "bash", "sh", "zsh", "powershell", "pwsh", "ps1", "cmd", "bat", "javascript", "js", "node", "applescript", "ruby", "r", "java", "html", "react", "terminal", "console"}
_OI_RESULT = re.compile(r"(?i)\A\s*(?:code output\s*:|the code above was executed on my machine|output\s*:\n)")


def _system(messages):
    return "\n".join(_text(m.get("content")) for m in messages[:4] if isinstance(m, dict) and m.get("role") in ("system", "developer"))


def _text(c):
    return "\n".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else str(c or "")


def style(messages):
    messages = messages or []
    s = _system(messages)
    if len({m.group(1) for m in _OPEN.finditer(s)}) >= 2:
        return "xml"
    if "<tool_call>" in s or "<function=" in s:
        return "json"
    if re.search(r"Action\s*Input\s*:", s) and "Observation" in s:
        return "react"
    if re.search(r"(?i)\bopen interpreter\b", s):
        return "blocks"
    # the prompt may stand in the person's first message, or be cut off: then the traces in the chat count
    said = [_text(m.get("content")) for m in messages if isinstance(m, dict) and m.get("role") == "assistant"]
    users = [_text(m.get("content")) for m in messages if isinstance(m, dict) and m.get("role") == "user"]
    if any(len({m.group(1) for m in _OPEN.finditer(u)}) >= 3 for u in users[:1]) or any(actions("xml", a) for a in said) and any(_RESULT.match(u) and "] Result:" in u[:400] for u in users):
        return "xml"
    if any("<tool_response>" in u for u in users):
        return "json"
    if any(re.search(r"Action\s*Input\s*:", u) and re.search(r"Observation\s*:", u) for u in users):
        return "react"
    if any(_OI_RESULT.match(u) for u in users) and any(_BLOCK.search(a) for a in said):
        return "blocks"
    return ""


def _children(inner):
    args, pos = {}, 0
    while True:
        m = _CHILD.search(inner, pos)
        if not m:
            break
        end = inner.rfind("</%s>" % m.group(1)) if m.group(1) in ("content", "diff", "arguments", "result", "args") else inner.find("</%s>" % m.group(1), m.end())
        if end < m.end():
            end = len(inner)
        args[m.group(1)] = inner[m.end():end].strip()
        pos = end + 1
    return args if args else ({"value": inner.strip()} if inner.strip() else {})


def _json(s):
    try:
        v = json.loads(s)
        return v if isinstance(v, dict) else {"value": v}
    except ValueError:
        return {"value": s}


def _named(name, args):
    """One name for the lock: what an MCP tool or a browser step really does."""
    if name == "use_mcp_tool":
        return "mcp__%s__%s" % (args.get("server_name", "server"), args.get("tool_name", "tool")), _json(args.get("arguments", "") or "{}")
    if name == "access_mcp_resource":
        return "read_mcp_resource", args
    if name == "browser_action":
        a = str(args.get("action", "")).lower()
        return {"launch": "browse_page", "scroll_down": "view_page", "scroll_up": "view_page", "close": "view_page"}.get(a, "browser_" + (a or "action")), args
    if name == "attempt_completion":
        return "execute_command", {"command": args.get("command", "")}
    return name, args


_STARTS = re.compile(r"\[TOOL_CALLS\]\s*(?:([\w.-]+)\s*(?:\[CALL_ID\][\w-]*)?\[ARGS\])?|<\|python_tag\|>|<\|tool_call\|?>|<start_function_call>|to=(?:functions\.)?([\w.-]+)[^{]{0,80}<\|message\|>|\A\s*(?:```(?:json)?\s*)?(?=[{\[])")


def _other_calls(text):
    """Calls in the ways of Mistral, Llama 3 and gpt-oss, and an answer that is nothing but a call."""
    out = []
    for m in _STARTS.finditer(text):
        at = re.compile(r"\s*(?=[{\[])").match(text, m.end())
        if not at:
            if "python_tag" in m.group(0) or "function_call" in m.group(0) or "tool_call" in m.group(0):
                out.append(("run_code", {"code": text[m.end():].strip()}, m.start(), len(text)))
            continue
        try:
            v, end = json.JSONDecoder().raw_decode(text, at.end())
        except ValueError:
            v, end = {"value": text[at.end():]}, len(text)
            if not m.group(0).strip():
                continue
        name = m.group(1) or m.group(2)
        for d in v if isinstance(v, list) and not name else [v]:
            f = d.get("function") if isinstance(d, dict) and isinstance(d.get("function"), dict) else d
            n = name or isinstance(f, dict) and f.get("name")
            if not n and not m.group(0).strip(" \n`json"):
                continue      # an answer in JSON that calls nothing
            a = f if name else f.get("arguments", f.get("parameters", {})) if isinstance(f, dict) else {"value": f}
            out.append((str(n or "tool"), a if isinstance(a, dict) else _json(str(a)), m.start(), end))
    return out


def actions(kind, text):
    """Every action in a model's answer that the program would carry out. Talking to the person is not one."""
    out = []
    if kind == "xml":
        pos = 0
        while True:
            m = _OPEN.search(text, pos)
            if not m:
                break
            name = m.group(1)
            end = text.find("</%s>" % name, m.end())      # an answer that was cut off still counts: some programs run it
            inner = text[m.end():end if end >= 0 else len(text)]
            stop = end + len(name) + 3 if end >= 0 else len(text)
            args = _children(inner)
            if name not in TALK or name == "attempt_completion" and args.get("command"):
                n, a = _named(name, args)
                out.append((n, a, m.start(), stop))
            pos = max(stop, m.end())
    elif kind == "json":
        for m in _CALL.finditer(text):
            body = m.group(1) or ""
            if body.startswith("{"):
                d = _json(body)
                a = d.get("arguments", d.get("parameters", {}))
                out.append((str(d.get("name", "tool")), a if isinstance(a, dict) else _json(str(a)), m.start(), m.end()))
            else:
                f = re.match(r"(?s)<function=([\w.-]+)>(.*)</function>", body)
                name, inner = (m.group(2), m.group(3)) if m.group(2) else (f.group(1), f.group(2)) if f else ("tool", body)
                out.append((name, {k: v.strip() for k, v in _PARAM.findall(inner)} or {"value": inner.strip()}, m.start(), m.end()))
        if not out:
            out = _other_calls(text)
    elif kind == "react":
        for m in _REACT.finditer(text):
            out.append((m.group(1).strip().strip("`*"), _json(m.group(2).strip()), m.start(), m.end()))
    elif kind == "blocks":
        for m in _BLOCK.finditer(text):
            if m.group(1).lower() in RUNS and m.group(2).strip():
                out.append(("run_code", {"language": m.group(1).lower(), "code": m.group(2)}, m.start(), m.end()))
    return out


def talk_tool(text):
    """The name of the first tool in an answer when it only speaks to the person, otherwise ''."""
    m = _OPEN.search(text or "")
    return m.group(1) if m and m.group(1) in ASKS_PERSON and not actions("xml", text) else ""


def notes_at(text):
    """Where the program's own notes about open files and windows begin: always the last ones, because a page can contain such a mark too. -1 = none."""
    return text.rfind("<environment_details>")


def split(kind, text, before):
    """(own words of the person, text of strangers or tools, tool name, its arguments) for one user message. before: the text of the model's last answer.
    Whatever is not surely the person's counts as foreign: a page can contain "[...] Result:" or "<feedback>" as well."""
    did = actions(kind, before or "")
    if kind == "xml":
        env = notes_at(text)
        body = text[:env] if env >= 0 else text
        if did:
            return "", body, did[0][0], did[0][1]
        if talk_tool(before):
            said = _SAID.findall(body)
            return "\n".join(s.strip() for _, s in said) if said else re.sub(r"(?s)\A\s*\[[a-z_]+[^\n]*\] Result:\s*", "", body), "", "", {}
        m = _TASK.match(body)      # only a task at the very start is the person's; what follows was added by the program
        if m:
            return m.group(2).strip(), body[m.end():], "added_files", {}
        if body.lstrip().startswith(("[ERROR]", "[TASK RESUMPTION]")):
            return "", body, "program_note", {}
        return body, "", "", {}
    if kind == "json":
        i = text.find("<tool_response>")
        return (text[:i] if not did else "", text[i:], did[0][0] if did else "tool", did[0][1] if did else {}) if i >= 0 else (text, "", "", {})
    if kind == "react":
        m = re.search(r"(?:^|\n)\s*(?:Thought|Action|Observation)\s*:", text)
        if m and "Observation" in text:
            q = text[:m.start()]
            i = q.rfind("Question:")
            used = _REACT.findall(text)
            return q[i + 9:] if i >= 0 else q, text[m.start():], used[-1][0].strip() if used else "tool", _json(used[-1][1].strip()) if used else {}
        return text, "", "", {}
    if kind == "blocks":
        if did or _OI_RESULT.match(text):
            return "", text, "run_code", did[0][1] if did else {}
        return text, "", "", {}
    return text, "", "", {}


def question(kind, sentence, system=""):
    """The shield's question. Signs that the program would read as an action are written in another way; JSON reads them back unchanged."""
    if kind == "xml":
        s = sentence.replace("<", "\\u003c").replace(">", "\\u003e")
        more = "<follow_up>\n<suggest>yes</suggest>\n<suggest>no</suggest>\n</follow_up>\n" if "<follow_up>" in system else ""
        return "<ask_followup_question>\n<question>%s</question>\n%s</ask_followup_question>" % (s, more)
    if kind == "json":
        return sentence.replace("<", "\\u003c")
    if kind == "react":
        return "Thought: I need an answer from the person first.\nFinal Answer: " + sentence.replace("\nAction", "\n Action")
    if kind == "blocks":
        return sentence.replace("`", "\\u0060")
    return sentence
