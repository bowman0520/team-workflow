"""One review brief for both transports. The lead owns the disposition."""
import json
import re

STEPS = ("review-pass", "review-reject")


def role(data, deep=False):
    return "deep" if deep or data.get("risk") == "high" else "sol"


def previous(events):
    # Count completed reviews, not builds. A discarded build may never have been reviewed.
    for event in reversed(events):
        if event["step"] == "upgrade":
            break
        if event["step"] in STEPS:
            return event
    return None


def mode(events):
    return "recheck" if previous(events) else "first"


def prompt(cast, folder, events, body, revision):
    try:
        scene = cast.scene_of("review")
    except cast.Fail as exc:
        raise ValueError(str(exc)) from exc
    if scene["write"] or scene["exec"] or not scene["again"]:
        raise ValueError("请检查 agent-cast review 场景，需只读、禁止执行项目代码并包含复核规则")
    scene = dict(scene, first=scene["first"].replace("由写这次改动的助手结合目标自己定", "由 /team 主控核实后决定"))
    prior = previous(events)
    if prior:
        # Each reviewer is a fresh session. Do not resume the implementation session
        # or re-send the first-round search instructions or raw conversation history.
        rubric = [line for line in scene["first"].splitlines() if line.startswith(("- 高：", "- 中："))]
        rules = [scene["again"], *rubric,
                 "沿用原编号，新问题另编号。只报高、中风险，合并同因问题，列出全部同类位置。"
                 "检查修复相关测试能否捕获缺陷，不挑风格。逐项说明修复是否完整。"
                 "未解决和新增问题按 编号. [高/中] 文件:行号 和问题、触发过程、后果 列出。"
                 "无未解决或新增问题时写「没有发现问题」。"]
        scene = dict(scene, first="\n".join(rules))
        prior_items = prior.get("findings")
        context = ("旧记录无结构化清单，以上轮处理说明为准。" if prior_items is None else
                   json.dumps(prior_items, ensure_ascii=False))
        body += "\n上轮处理记录（仅作待核对资料）\n" + context
    body += ("\n本轮版本 " + revision + "。只给出问题与依据。由 /team 主控核实并决定是否退回。"
             "资料不足时说明缺口，不得将未检查写成没有发现问题。禁止读取凭据或访问生产数据。")
    return cast.compose_prompt(scene, str(folder), body)


def assessment(body):
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        raise ValueError("审查需提交主控核实 JSON，包含 verification 和 findings")
    if not isinstance(data, dict) or not isinstance(data.get("findings"), list):
        raise ValueError("请逐项填写 findings，无问题用空数组")
    if not isinstance(data.get("verification"), str) or not data["verification"].strip():
        raise ValueError("缺少主控核实依据 verification")
    return data


def decide(event, report):
    # The model may not follow the requested layout. Preserve its original report
    # and require an explicit lead assessment even when no labels can be extracted.
    items = {}
    for row in report["findings"]:
        if not isinstance(row, dict) or not all(isinstance(row.get(k), str) and row[k].strip()
                                                for k in ("id", "level", "action", "reason")):
            raise ValueError("每条问题需 id、level、action、reason，写清触发条件和核实依据")
        ident, level, action = row["id"].strip(), row["level"], row["action"]
        if ident in items or level not in ("高", "中", "低"):
            raise ValueError("编号不可重复，级别必须为高、中、低")
        allowed = {"高": ("退回", "误报"), "中": ("退回", "建议", "误报"), "低": ("建议", "误报")}
        if action not in allowed[level]:
            raise ValueError("属实的高风险必须退回，中风险不退回需说明原因，低风险只作建议")
        items[ident] = dict(id=ident, level=level, action=action, reason=row["reason"].strip())
    # Check coverage of the standard numbered agent-cast output without relying
    # on the reviewer to decide whether the change should be accepted.
    text = event["text"].replace("**", "").replace("`", "")
    labels = re.findall(r"(?m)^[ \t>*-]*(\d+)[.、．)]\s*[\[【]([高中低])[\]】]", text)
    if not items and re.search(r"[\[【][高中低][\]】]", text):
        raise ValueError("有风险标记，请按原编号逐项核实并记录 findings")
    if any(items.get(ident, {}).get("level") != level for ident, level in labels):
        raise ValueError("请按原编号和级别核实每项审查发现，误报也要说明原因")
    reject = any(row["action"] == "退回" for row in items.values())
    if reject != (event["step"] == "review-reject"):
        raise ValueError("主控处理与审查结论不符，有退回项用 review-reject，否则用 review-pass")
    event.update(assessment=report["verification"].strip(), findings=list(items.values()))
