"""Shared /team checkpoints. Only standalone "cast" may launch a model."""
import argparse
from contextlib import closing
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import signal

import sys
import tempfile

import agy_session
import team_cast
import team_review

ROOT = Path.home() / ".local/state/team"
SCHEMA = 2
# role: (provider, model, option key, level)
ROLES = {
    "gpt": ("codex", "gpt-6.3-astra", "reasoningEffort", "high"),       # 实施、独立规划
    "deep": ("codex", "gpt-6.3-astra", "reasoningEffort", "xhigh"),     # 敏感文件审查
    "sol": ("codex", "gpt-6.2-sol", "reasoningEffort", "high"),         # 常规代码审查
    "neon": ("antigravity", "gemini-4-neon", "thought_level", "high"),  # 前端实施与返工、第二方案、文案、观感
    "polish": ("antigravity", "gemini-4-neon", "thought_level", "medium"),  # 汇报润色
    "opus": ("antigravity", "claude-opus-5-5", "thought_level", "high"),    # 仅凭用户许可
}
TIERS = ("small", "medium", "large")
MAX_ROUNDS = 2
OPUS_QUESTION = {
    "title": "本次是大型任务，要邀请 Claude Opus 5.5 一起出方案吗？",
    "options": ["A．常规模式，GPT 6.3 和 Gemini 4 Neon 各出一份方案",
                "B．加强模式，再邀请 Claude Opus 5.5 独立出一份方案（仅限本次）"],
}
# Steps that never move the main flow.
SIDE = ("note", "closeout", "cast-failed", "advice", "reserve-opus", "plan-opus", "opinion", "opus-failed")
# Required roles for both transports.
ACTORS = {"plan-gpt": ("gpt",), "plan-neon": ("neon",), "plan-opus": ("opus",), "opinion": ("opus",),
          "review-pass": ("sol", "deep"),
          "review-reject": ("sol", "deep"), "advice": ("neon", "polish")}


def target(name):
    p, model, key, value = ROLES[name]
    return dict(providerInstanceId=p, model=model, options={key: value})


def backend():
    return "t3" if os.getenv("T3CODE_THREAD_ID") else "agent-cast"


def plans(data):
    return ("plan-neon", "plan-gpt") if data.get("lead") == "neon" else ("plan-gpt", "plan-neon")


def current_model():
    # Only inspect this invocation. A window default or a previous run can be stale.
    thread = os.getenv("T3CODE_THREAD_ID")
    if thread:
        db = Path.home() / ".t3/userdata/statev2.sqlite"
        query = """SELECT json_extract(payload_json, '$.modelSelection.model'),
                          json_extract(payload_json, '$.modelSelection.instanceId')
                   FROM orchestration_v2_projection_runs
                   WHERE thread_id = ? AND status = 'running' LIMIT 2"""
    elif os.getenv("ANTIGRAVITY_CONVERSATION_ID") or os.getenv("ANTIGRAVITY_AGENT"):
        # Never treat an inherited Codex thread or an agy global default as this session.
        if os.getenv("CODEX_THREAD_ID"):
            return None
        return agy_session.current_model()
    else:
        # Standalone Codex has no T3 run. Use its own thread, never the global default.
        thread = os.getenv("CODEX_THREAD_ID")
        if not thread:
            return None
        db = Path.home() / ".codex/state_5.sqlite"
        query = "SELECT model FROM threads WHERE id = ? AND archived = 0 LIMIT 2"
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1)) as conn:
            rows = conn.execute(query, (thread,)).fetchall()
    except sqlite3.Error:
        return None
    if len(rows) != 1:
        return None
    model = rows[0][0]
    provider = rows[0][1] if len(rows[0]) == 2 else "codex"
    if provider == "antigravity" and isinstance(model, str) and re.fullmatch(
            r"gemini-4-neon(?:-(?:low|medium|high|xhigh))?", model):
        return ROLES["neon"][1]
    if provider not in ("codex", None) or model == ROLES["neon"][1]:
        return None
    return model


def check_main_model():
    if os.environ.get("AGENT_CAST_ACTIVE"):
        raise ValueError("子会话不得启动或继续 /team")
    model = current_model()
    if model in (ROLES["gpt"][1], ROLES["neon"][1]):
        return model
    if isinstance(model, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,100}", model):
        name = "GPT 6.2 Sol" if model == ROLES["sol"][1] else model
        reason = f"当前窗口使用的是 {name}。请切换到 GPT 6.3 Astra 或 Gemini Neon（建议 High）"
    else:
        reason = "无法确认当前窗口的模型。请确认已选择 GPT 6.3 Astra 或 Gemini Neon（建议 High）。独立反重力请核对当前会话标识和 team-model 钩子"
    raise ValueError(f"⚠️ /team 已暂停。{reason}后重试。\n"
                     "请向用户转达以上提醒，停止本次流程，不要派发子任务。")


def pending_opus(events):
    for event in reversed(events):
        if event["step"] in ("plan-opus", "opinion", "opus-failed"):
            return None
        if event["step"] == "reserve-opus":
            return event
    return None


def phase(events):
    start = max((i for i, e in enumerate(events) if e["step"] == "upgrade"), default=0)
    return [e["step"] for e in events[start:] if e["step"] not in SIDE]


def planning_choice(events):
    return next((e for e in reversed(events) if e["step"] == "opus-choice"), None)


def round_limit(events):
    return MAX_ROUNDS + sum(e["step"] == "extend" for e in events)


def next_steps(data):
    events = data["events"]
    pending = pending_opus(events)
    if pending and pending["purpose"] == "opinion":
        return {"opinion", "opus-failed"}
    steps = phase(events)
    if not set(steps) & {"facts", "upgrade"}:
        return {"facts"}
    if data["tier"] == "large" and "decision" not in steps:
        choice = planning_choice(events)
        own, peer = plans(data)
        if own not in steps:
            return {own} if choice else {"opus-choice"}
        # Older tasks already in planning keep their existing receipts and sequence.
        if choice and choice["choice"] == "B" and not pending:
            outcome = next(e["step"] for e in reversed(events)
                           if e["step"] in ("opus-choice", "plan-opus", "opus-failed"))
            if outcome == "opus-choice":
                return {"reserve-opus"}
            if outcome == "opus-failed":
                return {"opus-choice"}
        opus = {"plan-opus", "opus-failed"} if pending else set()
        if peer not in steps:
            return {peer} | opus
        return opus or {"decision"}
    if "approval" not in steps:
        return {"approval"}
    last = steps[-1]
    starts = sum(e["step"] == "start" for e in events)
    if last in ("approval", "extend", "reject", "review-reject", "changed"):
        return {"start"} if starts < round_limit(events) else {"extend"}
    if last == "start":
        return {"backend-done" if last_start(events).get("scope") == "mixed" else "built"}
    if last == "backend-done":
        return {"built"}
    if last == "built":
        return {"pass", "reject"} if data["tier"] == "small" else {"review-pass", "review-reject"}
    if last == "review-pass":
        return {"pass", "reject"}
    return set()


def status(data):
    events = data["events"]
    if data.get("schema") != SCHEMA:
        return dict(id=data["id"], cwd=data["cwd"], state="legacy-read-only", next=[])
    choices = sorted(next_steps(data))
    tier = data["tier"]
    if not choices:
        state = "accepted"  # only a recorded pass closes the flow
    elif choices == ["approval"]:
        state = "awaiting-approval"
    elif choices in (["extend"], ["opus-choice"]):
        state = "needs-user"
    else:
        state = "active"
    pending = pending_opus(events)
    result = dict(id=data["id"], cwd=data["cwd"], next=choices, state=state, tier=tier, risk=data.get("risk"),
                reviewer=None if tier in (None, "small") else "sol (deep for sensitive files)",
                rounds=sum(e["step"] == "start" for e in events), roundLimit=round_limit(events),
                opusReservations=sum(e["step"] == "reserve-opus" for e in events),
                pendingOpus=pending and pending["requestId"])
    if data.get("risk") == "high":
        result["reviewer"] = "deep (high-risk required)"
    result["backend"] = data.get("backend", "t3")
    result["lead"] = data.get("lead", "gpt")
    result["ownPlan"], result["peerPlan"] = plans(data)
    if set(choices) & IMPLEMENTATION:
        result["implementation"] = implementation(data, choices[0])
    if "review-pass" in choices:
        built = last_built(events)
        result["reviewMode"] = team_review.mode(events)
        if built.get("brief"):
            result["reviewRequestId"] = built["brief"]["clientRequestId"]
    if data.get("inFlight"):
        result.update(inFlight=data["inFlight"], state="dispatching")
    if data.get("result"):
        result["pendingResult"] = data["result"]["taskId"]
    if state == "accepted":
        result["closeout"] = "done" if any(e["step"] == "closeout" for e in events) else "neat-freak"
    if choices == ["opus-choice"]:
        result.update(question=OPUS_QUESTION, instruction="请在聊天里询问用户，等待明确选择后再继续。")
    elif choices == ["reserve-opus"]:
        result["consentRef"] = planning_choice(events)["reply"]
    return result


def require(ok, message):
    if not ok:
        raise ValueError(message)


def receipt(body, roles):
    # Validate the supplied T3 fields. This is not authentication of their origin.
    try:
        r = json.loads(body)
    except json.JSONDecodeError:
        raise ValueError("expected T3 result JSON")
    require(isinstance(r, dict), "expected T3 result object")
    opts = r.get("options")
    if isinstance(opts, list):
        opts = {x.get("id"): x.get("value") for x in opts if isinstance(x, dict)}
    matched = None
    for name in roles:
        p, model, key, level = ROLES[name]
        executed = {model, model + "-" + level} if p == "antigravity" else {model}
        if (r.get("providerInstanceId") == p and r.get("model") == model and
                r.get("executedModel") in executed and isinstance(opts, dict) and
                opts.get(key) == level):
            matched = name
            break
    if matched is None:
        raise ValueError("unexpected provider, model or effort; expected " + "/".join(roles))
    require(r.get("status") == "completed" and not r.get("hasPendingChildRuns") and
            all(isinstance(r.get(k), str) and r[k].strip() for k in ("taskId", "summary")),
            "missing completed task id or summary")
    return dict(role=matched, taskId=r["taskId"], executedModel=r["executedModel"],
                effort=ROLES[matched][3], text=r["summary"].strip())


IMPLEMENTATION = {"backend-done", "built"}


def last_start(events):
    return next(e for e in reversed(events) if e["step"] == "start")


def implementation(data, step):
    start = last_start(data["events"])
    scope = start.get("scope")
    if not scope:
        return None  # Legacy, in-progress work must be reclassified before dispatch.
    part = "frontend" if scope == "frontend" or (scope == "mixed" and step == "built") else "backend"
    role = "neon" if part == "frontend" else "gpt"
    route = target(role) if data.get("backend", "t3") == "t3" else team_cast.route(ROLES[role])
    small = (part == "backend" and bool(start.get("smallBackend"))
             and data.get("risk") != "high" and data.get("lead") == "neon")
    return dict(scope=scope, part=part, role=role, target=route, record=step,
                selfAllowed=small or data.get("lead", "gpt") == role, smallBackend=small)


def last_built(events):
    return next((e for e in reversed(events) if e["step"] == "built"), None)


def record(data, args, body, local=None):
    step = args.step
    events = data["events"]
    body = body.strip()
    require(body, "empty record")
    s = status(data)
    pending = pending_opus(events)
    steps = phase(events)
    event = dict(step=step, time=dt.datetime.now().astimezone().isoformat())
    consent = (args.consent or "").strip()
    choice = planning_choice(events)
    own, peer = plans(data)
    # Preserve the other planner's in-flight result when Opus failed.
    late_peer = (step == peer and s["next"] == ["opus-choice"]
                 and own in steps and peer not in steps)
    if s["next"] == ["opus-choice"] and step not in ("opus-choice", "note") and not late_peer:
        raise ValueError("请先询问用户并等待回复：" + json.dumps(OPUS_QUESTION, ensure_ascii=False))
    if step == "opus-choice":
        reply = (args.reply or "").strip()
        require(args.choice and reply, "请用 --choice A 或 B 和 --reply 用户回复标识记录明确选择")
        require(not any(reply in (e.get("reply"), e.get("consent")) for e in events),
                "需要新的用户回复，不能复用之前的选择或许可")
        event.update(choice=args.choice, reply=reply)
    if step in ("reserve-opus", "extend"):
        require(consent and not any(e.get("consent") == consent for e in events),
                "requires a new explicit user approval reference (--consent)")
        if any(e.get("reply") == consent for e in events):
            require(step == "reserve-opus" and s["next"] == ["reserve-opus"]
                    and choice["reply"] == consent, "模式选择仅可授权本次加强模式出方案")
        event["consent"] = consent
    if step == "reserve-opus":
        require(data["tier"] and not pending and s["next"] and s["state"] != "needs-user",
                "classify first, or closed / pending Opus request")
        planning = data["tier"] == "large" and "decision" not in steps
        require(not planning or own in steps, "record your own plan before asking Opus")
        if planning and choice:
            require(s["next"] == ["reserve-opus"] and consent == choice["reply"],
                    "只有本次选择 B 的回复可以授权一次 Opus 规划")
        event.update(purpose="plan" if planning else "opinion",
                     requestId="team-" + data["id"] + "-" + secrets.token_hex(6))
    elif step in ("plan-opus", "opinion", "opus-failed"):
        require(pending and pending["requestId"] == args.request_id, "wrong Opus reservation")
        require(step == "opus-failed" or pending["purpose"] == step.replace("plan-opus", "plan"),
                "reservation purpose mismatch")
        require(step != "plan-opus" or own in steps, "record your own plan first")
        event["requestId"] = args.request_id
    elif step == "upgrade":
        require(not pending and set(s["next"]) & {"approval", "start"} and args.tier,
                "只能在待审批或允许开工时指定 --tier 升级")
        raise_risk = (args.tier == data["tier"] and args.tier != "small"
                      and args.risk == "high" and data.get("risk") != "high")
        require(TIERS.index(args.tier) > TIERS.index(data["tier"]) or raise_risk,
                "请提升任务等级，或为同级 medium、large 任务首次补标 --risk high")
    elif step == "changed":
        unfinished = bool(IMPLEMENTATION.intersection(s["next"])) and (
            data.get("result", {}).get("step") == "work" or not s.get("implementation")
            or s["implementation"].get("smallBackend") or steps[-1] == "backend-done")
        require(not pending and (unfinished or (last_built(events) and
                set(s["next"]) & {"review-pass", "pass"})), "只能作废本轮待核对的实施或已构建版本")
        if data.get("result"):
            event["discardedResult"] = data.pop("result")
    elif step == "closeout":
        require(s.get("closeout") == "neat-freak", "验收通过后只收尾一次")
    elif step not in ("note", "advice") and not late_peer:
        require(step in s["next"], "unexpected step: " + step + " " + json.dumps(s))
    if step == "start":
        require(args.scope, "请声明本轮 --scope frontend、backend 或 mixed，前端只能由 Gemini Neon 实施")
        event["scope"] = args.scope
        if args.small_backend:
            require(data.get("risk") != "high", "高风险后端必须交 GPT 实施")
            require(data.get("lead") == "neon", "仅 Neon 主控小块后端使用，GPT 主控默认可直接 --self")
            require(args.scope != "frontend", "前端本来由 Neon 实施，无需 --small-backend")
            event["smallBackend"] = True
        if args.small_backend or data.get("backend") == "agent-cast":
            event["base"] = team_cast.head(Path.cwd())
            require(not args.small_backend or event["base"] not in ("directory", "unborn"),
                    "小块后端需要已提交的 Git 仓库，请先建立基线提交或交 GPT 实施")
    if step in ("facts", "upgrade"):
        require(args.tier, "missing --tier")
        tier = "large" if data["full"] else args.tier
        risk = args.risk or data.get("risk", "normal")
        require(data.get("risk") != "high" or risk == "high", "不能将高风险任务降级为 normal")
        require(risk != "high" or tier != "small",
                "高风险任务涉及资金、权限与登录、删除或迁移数据、对外发送、写入外部/生产数据或部署配置，至少按 medium 处理")
        data.update(tier=tier, risk=risk)
        event.update(tier=tier, risk=risk)
    if step == "advice":
        require(args.purpose, "missing --purpose")
        event["purpose"] = args.purpose
    roles = ACTORS.get(step)
    if step in IMPLEMENTATION:
        work = s.get("implementation")
        require(work, "旧任务缺少范围，请核对原委派，记录 changed 后重新分工")
        event["part"] = work["part"]
        roles = (work["role"],)
        require(not args.self_built or work["selfAllowed"],
                "前端只能由 Gemini Neon 实施，后端由 GPT 实施，请提供对应的委派回执")
        if args.self_built and work["smallBackend"]:
            team_cast.check_small_backend_limit(Path.cwd(), last_start(events)["base"])
    if step == own:
        event["role"] = s["lead"]
    report = None
    if step in team_review.STEPS:
        if data.get("risk") == "high":
            roles = ("deep",)
        build = last_built(events)
        report = team_review.assessment(body)
        if s["backend"] == "t3":
            # Tasks already built before this upgrade may have an outstanding native review.
            require(build.get("brief") or "reviewMode" not in build, "请先用 review-brief 生成本轮审查任务书")
            body = json.dumps(report.get("receipt"))
    if roles and step != own and not (step in IMPLEMENTATION and args.self_built):
        if data.get("backend") == "agent-cast":
            if local is None:
                local = data.get("result")
                require(local and args.result == local["taskId"], "请使用本次 T cast 生成的 --result")
                require(local["step"] == ("work" if step in IMPLEMENTATION else "review")
                        and (step in IMPLEMENTATION or step in team_review.STEPS), "回执阶段不符")
                if local["step"] == "review":
                    require(local["revision"] == args.revision, "回执版本不符")
                event["assessment"] = body
                data.pop("result")
            require(local["role"] in roles, "回执角色不符")
            event.update({k: v for k, v in local.items() if k not in ("step", "revision")})
        else:
            event.update(receipt(body, roles))
        require(not any(e.get("taskId") == event["taskId"] for e in events),
                "cannot reuse a task receipt")
    else:
        event["text"] = body
        if step in IMPLEMENTATION:
            event.update(role=s["lead"], selfBuilt=True)
    if step in ("built", "review-pass", "review-reject", "pass", "reject"):
        require(args.revision and args.revision.strip(), "missing --revision")
        event["revision"] = args.revision.strip()
        if step == "built" and data["tier"] != "small":
            event["reviewMode"] = team_review.mode(events)
        if step == "built" and (data.get("backend") == "agent-cast" or (Path.cwd() / ".git").exists()):
            event["fingerprint"] = team_cast.fingerprint(Path.cwd())
        if step != "built":
            built = last_built(events)
            if step in ("pass", *team_review.STEPS) and built.get("fingerprint"):
                check_files(built)
            require(built["revision"] == event["revision"], "reviewed revision does not match build")
        if step in ("pass", "reject"):
            require(args.evidence and args.evidence.strip(), "missing --evidence")
            event["evidence"] = args.evidence.strip()
        if step in team_review.STEPS:
            if built.get("brief"):
                require(event["role"] == built["brief"]["role"], "回执模型与本轮审查任务书不符")
            team_review.decide(event, report)
            event["reviewMode"] = team_review.mode(events)
            require(event["taskId"] != built.get("taskId"), "reviewer must be a separate session")
    events.append(event)
    result = status(data)
    if step == "reserve-opus":
        result.update(target=target("opus") if result["backend"] == "t3" else team_cast.route(ROLES["opus"]),
                      clientRequestId=event["requestId"])
    return result


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=ROOT,
                                     delete=False) as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=2)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def check_files(built):
    if built.get("fingerprint"):
        require(team_cast.fingerprint(Path.cwd()) == built["fingerprint"],
                "产物已改变，不能复用旧审查。记录 changed 后重新构建和审查")


def review_prompt(data, revision, body):
    require(body.strip(), "请提供脱敏需求、验收项、本轮变更范围与上轮处理说明")
    events = data["events"]
    base = next((e.get("base") for e in reversed(events) if e["step"] == "start"), None)
    if base and re.fullmatch(r"[0-9a-f]{40,64}", base):
        paths = [name for _, name in team_cast.changes(Path.cwd())]
        body += (f"\n请按任务范围核实 git diff {base} 和新增文件。工作区路径（仅供定位，"
                 "不读取密钥和无关数据）：" + json.dumps(paths, ensure_ascii=False))
    else:
        body += "\n根据提供的任务基线和改动清单逐项核实，缺少证据要明确报告。"
    return team_review.prompt(team_cast.load_cast(), Path.cwd(), events, body, revision)


def native_brief(path, data, args, body):
    require(backend() == "t3", "独立入口使用 cast review 自动生成任务书")
    require("review-pass" in next_steps(data), "当前阶段不需要独立审查")
    built = last_built(data["events"])
    require(args.revision == built["revision"], "审查版本不符")
    check_files(built)
    role = team_review.role(data, args.deep)
    if "brief" not in built:
        task = review_prompt(data, args.revision, body)
        built["brief"] = dict(role=role, task=task, clientRequestId="team-review-" + secrets.token_hex(12))
        save(path, data)
    brief = built["brief"]
    require(brief["role"] == role, "本轮已选定审查模型，请先核对原委派")
    return dict(task=brief["task"], target=target(role), clientRequestId=brief["clientRequestId"],
                reviewMode=team_review.mode(data["events"]))



def prepare_job(data, args):
    step = args.step
    state = status(data)
    require(state["backend"] == "agent-cast", "T3 任务只允许 T3 原生委派")
    require(step in team_cast.SCENES, "未识别的协作阶段")
    require(not data.get("result"), "已有结果等待主控核对")
    require(not args.deep or step == "review", "--deep 仅用于审查")
    require(not args.workdir or step == "work", "--workdir 仅用于实施")
    require(not args.purpose or step == "advice", "--purpose 仅用于咨询")
    folder = Path.cwd()
    if step == "advice":
        require(args.purpose and data["tier"] and state["state"] != "needs-user"
                and not state["pendingOpus"], "请先完成分级、模式选择和待处理授权")
        role = "polish" if args.purpose in ("brief", "report") else "neon"
    else:
        if step == "work":
            work = state.get("implementation")
            require(work, "尚未按范围开工或实施已完成，请核对 status")
            require(args.part == work["part"] or (not args.part and work["scope"] != "mixed"),
                    "请按当前分工指定 --part " + work["part"])
            expected = work["record"]
        else:
            expected = "review-pass" if step == "review" else step
        require(expected in state["next"], "该阶段尚未授权或已完成，请查看 status")
        if step == "review":
            built = last_built(data["events"])
            require(args.revision == built["revision"], "审查版本不符")
            check_files(built)
            role = team_review.role(data, args.deep)
        elif step == "work":
            folder = team_cast.work_folder(folder, args.workdir)
            role = work["role"]
        elif step in ("opinion", "plan-opus"):
            require(state["pendingOpus"] and args.request_id == state["pendingOpus"],
                    "需要本次 Opus 许可对应的 request-id")
            role = "opus"
        else:
            require(step == state["peerPlan"], "主控方案由主窗口记录，不能委派给自己")
            role = ACTORS[step][0]
    return dict(step=step, role=role, folder=str(folder), requestId=args.request_id,
                purpose=args.purpose, revision=args.revision, id=secrets.token_hex(12),
                **team_cast.route(ROLES[role]))


def failed_job(data, reason):
    job = data.pop("inFlight")
    event = dict(step="opus-failed" if job["role"] == "opus" else "cast-failed",
                 job=job, text=reason, time=dt.datetime.now().astimezone().isoformat())
    if job["role"] == "opus":
        event["requestId"] = job["requestId"]
    data["events"].append(event)


def dispatch(path, data, args, body):
    require(body.strip(), "需要脱敏任务说明")
    job = prepare_job(data, args)
    folder = Path(job["folder"])
    prompt = review_prompt(data, args.revision, body.strip()) if args.step == "review" else None
    before = team_cast.fingerprint(folder)
    base = team_cast.head(folder)
    data["inFlight"] = job
    save(path, data)  # Persist before launch. A killed process must never auto-resend.
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop)
    try:
        try:
            reply = team_cast.invoke(job, body.strip(), review_prompt=prompt)
        finally:
            require(team_cast.head(folder) == base, "委派期间 HEAD 变化，请检查目录")
            if args.step != "work":
                require(team_cast.fingerprint(folder) == before,
                        "只读协作期间项目有变化，请检查文件，不能沿用结果")
        require(not any(e.get("taskId") == reply["taskId"] for e in data["events"]),
                "重复会话，需新会话完成本次委派")
        host = ("antigravity:" + os.environ["ANTIGRAVITY_CONVERSATION_ID"]
                if data.get("lead") == "neon" else "codex:" + os.environ["CODEX_THREAD_ID"])
        require(reply["taskId"] != host, "不能复用主会话")
        if args.step in ("review", "work"):
            data["result"] = dict(reply, step=args.step, revision=args.revision, folder=str(folder))
        else:
            record(data, args, reply["text"], local=reply)
    except (Exception, KeyboardInterrupt) as exc:
        # Restore the last durable state, not a partly applied transition.
        data = json.loads(path.read_text())
        failed_job(data, "调用中断或回执未通过校验，核实后再继续")
        save(path, data)
        if isinstance(exc, KeyboardInterrupt):
            raise ValueError("委派已中断，未自动重试") from exc
        raise
    del data["inFlight"]
    save(path, data)
    return dict(status=status(data), receipt=reply)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("cmd", choices=["new", "add", "show", "status", "list", "targets", "check", "cast", "interrupted", "inventory", "doctor", "review-brief"])
    a.add_argument("id", nargs="?")
    a.add_argument("step", nargs="?")
    a.add_argument("--full", action="store_true")
    a.add_argument("--tier", choices=TIERS)
    a.add_argument("--risk", choices=("normal", "high"))
    a.add_argument("--small-backend", action="store_true")
    a.add_argument("--revision")
    a.add_argument("--evidence")
    a.add_argument("--request-id")
    a.add_argument("--consent")
    a.add_argument("--choice", choices=("A", "B"))
    a.add_argument("--reply")
    a.add_argument("--purpose", choices=["copy", "visual", "brief", "report"])
    a.add_argument("--self", dest="self_built", action="store_true")
    a.add_argument("--deep", action="store_true")
    a.add_argument("--scope", choices=["frontend", "backend", "mixed"])
    a.add_argument("--part", choices=["frontend", "backend"])
    a.add_argument("--workdir")
    a.add_argument("--result")
    args = a.parse_args()
    if args.risk and (args.cmd != "add" or args.step not in ("facts", "upgrade")):
        a.error("--risk 仅用于 add ID facts 或 upgrade")
    if args.small_backend and (args.cmd, args.step) != ("add", "start"):
        a.error("--small-backend 仅用于 add ID start")
    if args.scope and (args.cmd, args.step) != ("add", "start"):
        a.error("--scope 仅用于 add ID start")
    if args.part and (args.cmd, args.step) != ("cast", "work"):
        a.error("--part 仅用于 cast ID work")
    if args.cmd == "add" and not args.step:
        a.error("missing step")
    if args.cmd == "doctor":
        team_cast.preflight()
        for name in ("leader/SKILL.md", "neat-freak/SKILL.md", "neat-freak/scripts/audit-inventory.sh"):
            require((team_cast.SKILLS / name).is_file(), "缺少 " + name)
        return dict(backend=backend(), skills=["leader", "agent-cast", "neat-freak"],
                    standaloneRoutes={k: team_cast.route(v) for k, v in ROLES.items() if k != "opus"},
                    opus="explicit-consent-only", modelCalls=0)
    if args.cmd == "targets":
        if backend() == "agent-cast":
            return {k: team_cast.route(v) for k, v in ROLES.items() if k != "opus"}
        return {k: target(k) for k in ROLES if k != "opus"}
    if args.cmd in ("check", "new", "add", "cast", "interrupted", "inventory", "review-brief"):
        model = check_main_model()
        lead = "neon" if model == ROLES["neon"][1] else "gpt"
        if args.cmd == "check":
            return dict(model=model, backend=backend(), lead=lead)
        if backend() == "agent-cast":
            require(Path.cwd() not in (Path.home(), Path("/"), Path.home() / "Projects"),
                    "请在具体项目目录运行，避免把其他项目交给模型")
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if ROOT.is_symlink() or ROOT.stat().st_uid != os.getuid() or ROOT.stat().st_mode & 0o077:
        raise ValueError("expected private state directory (0700)")
    if args.cmd == "list":
        return [status(json.loads(p.read_text())) for p in sorted(ROOT.glob("*.json"), reverse=True)]
    new = args.cmd == "new"
    ident = dt.datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(4) if new else args.id
    if not ident or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{8}", ident):
        a.error("expected task id")
    path = ROOT / (ident + ".json")
    body = sys.stdin.read() if args.cmd in ("new", "add", "cast", "interrupted", "review-brief") else ""
    if args.cmd in ("show", "status"):
        data = json.loads(path.read_text())
        return data if args.cmd == "show" else status(data)
    with (ROOT / ("." + ident + ".lock")).open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("已在处理，请用 status 核实，勿重复发起")
        if new:
            if path.exists():
                raise ValueError("id collision")
            require(body.strip(), "empty request")
            full = args.full or bool(re.match(r"^[/$]team\s+full(?:\s|$)", body.strip()))
            data = dict(schema=SCHEMA, backend=backend(), lead=lead, id=ident, cwd=str(Path.cwd()), tier=None, full=full,
                        events=[dict(step="request", text=body.strip(),
                                     time=dt.datetime.now().astimezone().isoformat())])
            save(path, data)
            return status(data)
        data = json.loads(path.read_text())
        require(data.get("schema") == SCHEMA, "legacy record: inspect with show before resuming")
        require(str(Path.cwd()) == data["cwd"], "wrong workspace")
        require(data.get("backend", "t3") == backend(), "请在原运行环境恢复任务，禁止切换调度渠道")
        original = data.get("lead", "gpt")
        require(original == lead, f"当前模型 {model} 与任务主控不符，请用 {ROLES[original][1]} 继续，原记录保留")
        if args.cmd == "interrupted":
            require(data.get("inFlight") and data["inFlight"]["id"] == args.request_id and body.strip(),
                    "请确认旧进程已结束，提供 inFlight.id 和核查说明")
            failed_job(data, body.strip())
            save(path, data)
            return status(data)
        require(not data.get("inFlight"), "待核实在途委派，请勿重派")
        if args.cmd == "review-brief":
            return native_brief(path, data, args, body.strip())
        if args.cmd == "cast":
            return dispatch(path, data, args, body)
        if args.cmd == "inventory":
            script = team_cast.SKILLS / "neat-freak/scripts/audit-inventory.sh"
            subprocess.run(["/bin/bash", str(script), str(Path.cwd())], check=True)
            return None
        if data.get("result") and args.step not in ("note", "changed"):
            require(args.result == data["result"]["taskId"] and not args.self_built and
                    (args.step in IMPLEMENTATION or args.step in team_review.STEPS), "请先核对 pendingResult")
        result = record(data, args, body)
        save(path, data)
        return result


if __name__ == "__main__":
    try:
        result = main()
        if result is not None:
            print(json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, subprocess.CalledProcessError) as err:
        sys.exit(str(err))
