"""目标声明、会话内资产定位和逐目标证据检查。"""

from pathlib import PurePosixPath
import re
import shlex

from .ai_command_policy import READ_GUIDE

SCOPE_RULES = """
纯知识解释用 finish_task(knowledge_only=true, answer=最终答复)。当前对象的状态、身份、占用、诊断、比较及计划先单独 set_investigation，
按原文逐项目声明，系统自动查询资产，query_assets 仅搜索定位，不授予执行范围。仅回顾已有报告、命令结果或追问上次依据用 history。
追问直接查看的依据声明 history，按主机与主题选择记录，用 read_readonly 读取，挂载历史须声明 object_type=mount 及挂载点。续页带相同 version 与 next_offset，引用本次读取的 call_id。
历史记录仅用于定位和回顾，询问实时情况必须重新查看。
同一主题沿用原集合及当前子集。targets 可使用 @current、@others、@all，分别引用当前范围、原集合差集和原集合。
忘记的对象停止引用。只用用户指定的资产，
不从工具输出扩展范围。forget 填用户明确要求遗忘的主题。补充按顺序生效，非关联需求 related=false，不另开任务。条件未知先查，
有证据再更新条件。verify 仅用户明确要求执行后实时复核时设真。只有明确修改请求声明 operation。
本轮巡检的 AI 报告直接交付，不另设分析或汇总目标。报告生成后只推进用户另行要求的独立目标，不重复分析巡检结果。
仅要求准备计划则 prepare_only=true。挂载问题 object_type=mount，mountpoint 填实际挂载点，逐台用 findmnt -M 挂载点 -o TARGET,SOURCE,FSTYPE 核对。
是否挂载、挂载源或指定 findmnt 查询用 current。“这个镜像是什么”用 identity，先用 findmnt，随后用 lsblk -n -o LABEL 实际设备 查卷标、或 ls -la 实际挂载点 查产品标识，不能只依据容量或巡检。
占用用 usage，优先用 lsof -nP +f -- 实际挂载点 查看进程，再核实配置。
“能否取消挂载/卸载”是在问当前能否安全卸载，声明 usage 和 mount，不得仅按 history 回顾巡检。用户指定两台但已有范围超过两台时，无法唯一定位就先 ask_user，禁止扩大到全部主机。
只读光盘使用率 100% 不能说明是否可卸载。未核实当前占用或配置依赖时，答复须明确暂无法判断，不得声称可以卸载。
已取得进程、PID 与引用路径后即可判断占用。只问是否在使用时不要追踪登录来源、父进程或完整进程列表。
lsof +f -- 的参数必须是挂载点，不能填设备路径。直接 grep 退出码 1 仅表示未匹配。分清进程引用、依赖配置和未知；卸载受限仍须完成允许的查看。非零退出、空输出、
权限不足均不能单独证明无人使用。遇到真实失败停止依赖动作，不能换名重试。逐项引用证据，
有可行下一步继续调查。声明目标、观察、准备计划分别单独调用。需要执行的计划自动等待独立批准。
""" + READ_GUIDE


def mentioned(term, text):
    return re.search(r"(?<![A-Za-z0-9_.-])" + re.escape(term) + r"(?![A-Za-z0-9_.-])", text, re.I) is not None


def resolve_scope(chat, context, declaration):
    if context.pending_input and not declaration.related:
        return {"unrelated": True}
    previous = [*context.topics, *([context.scope] if context.scope else [])]
    known = {host["id"]: host for topic in previous for host in topic["original"]
             if not any(g["subject"] in declaration.forget for g in topic["goals"])}
    if context.pending_input and any(g.kind in ("operation", "inspection") for g in declaration.goals):
        return {"unrelated": True}
    if context.scope and (context.ledger or context.plans) and not context.pending_input:
        old = context.scope["goals"]
        if len(old) != len(declaration.goals) or any(
                any(value != prior.get(key) for key, value in goal.model_dump(exclude={"condition"}).items())
                for prior, goal in zip(old, declaration.goals)):
            return {"clarify": "只允许根据已取得的证据更新条件"}
    selected = {}
    goals = []
    subjects = {goal.subject for goal in declaration.goals}
    latest = next((topic for topic in reversed(previous) if any(
        g["subject"] in subjects for g in topic["goals"])), previous[-1] if previous else None)
    original = latest["original"] if latest and not declaration.forget else []
    current = {host["id"] for host in latest["hosts"]} if latest and not declaration.forget else set()
    for goal in declaration.goals:
        ids = []
        targets = []
        for value in goal.targets if goal.kind != "history" else []:
            if value in ("@current", "@others", "@all"):
                members = [h["endpoint"] for h in original if value == "@all"
                           or (h["id"] in current) == (value == "@current")]
                if not members:
                    return {"clarify": value}
                targets.extend(members)
            else:
                targets.append(value)
        for target in targets:
            group = target.startswith("group:")
            term = target.removeprefix("group:").strip()
            if not term or (group and not mentioned(term, context.user_text)):
                return {"clarify": target}
            matches = {}
            result = chat.execute_tool(context.session_id, "query_assets", {"group" if group else "host": term}, matches, [])
            if "error" in result or not matches:
                return {"clarify": target}
            if not group:
                exact = {key: h for key, h in matches.items() if term in (h["name"], h["endpoint"], h["lan_ip"])}
                matches = exact or matches
                if len(matches) != 1:
                    return {"clarify": target}
            for key, host in matches.items():
                prior = known.get(key)
                replaced = any(h["endpoint"] == host["endpoint"] and h["instance"] != host["instance"]
                               for h in known.values())
                if (replaced or prior and prior["instance"] != host["instance"]) and not mentioned(term, context.confirmation):
                    return {"clarify": target, "changed": True}
                inherited = key in current or (target in {h["endpoint"] for h in original} and any(
                    value in ("@others", "@all") for value in goal.targets))
                if not mentioned(term, context.user_text) and not inherited:
                    return {"clarify": target}
                if key not in ids:
                    ids.append(key)
                selected[key] = host
        goals.append({**goal.model_dump(), "host_ids": ids})
    hosts = [{k: v for k, v in host.items() if k != "asset_snapshot"} for host in selected.values()]
    context.ledger.clear()
    context.ledger.update(selected)
    if declaration.forget or not set(selected).intersection(h["id"] for h in original):
        original = hosts
    else:
        original = list({h["id"]: h for h in [*original, *hosts]}.values())
    return {"scope": {"goals": goals, "hosts": hosts, "original": original, "constraints": declaration.constraints,
                      "forget": declaration.forget}}


def requires_approval(goals, index):
    return (not goals[index]["prepare_only"] or goals[index]["verify"] or any(
        goal["kind"] in ("operation", "inspection") and goal["condition"] != "unmet"
        for goal in goals[index + 1:]))


def plan_succeeded(context, plan):
    state = next((s for s in context.plan_states if s["id"] == plan["id"]), None)
    if not state or state["status"] != "confirmed":
        return False
    if state["kind"] == "operation":
        return (state["execution"] or {}).get("status") == "succeeded"
    return bool(state["task"] and state["task"]["status"] == "completed" and not state["task"]["failed_hosts"])


def next_plan(context):
    if not context.scope:
        return None
    done = set()
    for plan in context.plans:
        if not plan_succeeded(context, plan):
            return None
        goal = context.scope["goals"][plan["goal"]]
        if goal["verify"] and gaps(goal, [fact for fact in context.evidence if fact["after_plan"] == plan["id"]]):
            return None
        done.add(plan["goal"])
    for index, goal in enumerate(context.scope["goals"]):
        if index in done or goal["kind"] not in ("operation", "inspection") or goal["condition"] == "unmet":
            continue
        if goal["condition"] != "met":
            return None
        for dependency in goal["depends_on"]:
            required = context.scope["goals"][dependency]
            if required["condition"] != "met" or required["kind"] == "history" and not context.history_refs:
                return None
            if dependency not in done and (required["kind"] in ("operation", "inspection") or gaps(required, context.evidence)):
                return None
        return index
    return None


def permitted_tools(context):
    allowed = {"finish_task"}
    if context.finish_only:
        return allowed
    if context.pending_input:
        return {"set_investigation", "ask_user"}
    allowed.update({"read_operation", "read_inspection", "read_readonly", "download_inspection", "ask_user"})
    if context.scope and all(goal["kind"] == "history" for goal in context.scope["goals"]):
        if all(goal["object_type"] == "mount" for goal in context.scope["goals"]) and context.readonly_records:
            return {"finish_task", "ask_user", "read_readonly"}
        return allowed
    if not context.plans and not context.post_proposal and not context.ledger:
        allowed.add("query_assets")
    if (not context.plans and not context.post_proposal and (not context.scope or not context.ledger)
            or context.scope and any(g["condition"] == "unknown" for g in context.scope["goals"])):
        allowed.add("set_investigation")
    if not context.scope and not context.post_proposal:
        return {"finish_task", "ask_user", "query_assets", "set_investigation"}
    if not context.scope or not context.ledger:
        return allowed
    if context.plans and not plan_succeeded(context, context.plans[-1]):
        return {"finish_task", "read_operation", "read_inspection", "read_readonly"}
    index = next_plan(context)
    goals = context.scope["goals"]
    if all(g["object_type"] == "mount" and g["kind"] in ("current", "identity", "usage", "diagnosis") for g in goals):
        allowed.difference_update({"read_inspection", "download_inspection", "read_operation"})
    if index is not None:
        allowed.add("prepare_" + goals[index]["kind"])
        if len(goals) == 1 and not context.plans and goals[index]["kind"] == "inspection":
            return {"prepare_inspection", "ask_user", "finish_task"}
    if not context.plans or (context.post_proposal and goals[context.plans[-1]["goal"]]["verify"]):
        allowed.update({"execute_readonly", "observe_readonly"})
    return allowed


def command_evidence(commands, steps):
    names = set()
    mounts = {}
    labels = set()
    files = set()
    references = set()
    for command, step in zip(commands, steps):
        if step["status"] != "succeeded":
            continue
        args = shlex.split(command["command"])
        if PurePosixPath(args[0]).name == "sudo":
            args = args[3:] if args[2] == "--" else args[2:]
        name = PurePosixPath(args[0]).name
        names.add(name)
        if not step["stdout"].strip():
            continue
        if name == "findmnt":
            columns = args[args.index("-o") + 1].split(",") if "-o" in args else ["TARGET", "SOURCE"]
            if columns[:2] != ["TARGET", "SOURCE"]:
                continue
            for line in step["stdout"].splitlines():
                fields = line.split()
                if (len(fields) >= 2 and fields[0].startswith("/") and fields[1] != "-"
                        and (fields[0] in args or fields[1] in args)):
                    mounts[fields[0]] = fields[1]
        elif name == "lsblk" and args[1:-1] == ["-n", "-o", "LABEL"] and args[-1].startswith("/dev/"):
            lines = step["stdout"].splitlines()
            if len(lines) == 1 and lines[0].strip() != "-":
                labels.add(args[-1])
        elif name in ("ls", "cat", "head") and args[-1].startswith("/") and sum(a.startswith("/") for a in args[1:]) == 1:
            files.add(str(PurePosixPath(args[-1])))
        elif (name == "lsof" and "+f" in args and re.search(r"(?m)^\S+\s+[1-9]\d*\s", step["stdout"])) or (
                name == "fuser" and any("M" in a for a in args[1:-1])
                and any(pid.isdecimal() for pid in step["stdout"].split())):
            references.add(str(PurePosixPath(args[-1])))
    return {"programs": sorted(names), "mounts": mounts, "labels": sorted(labels),
            "files": sorted(files), "references": sorted(references)}


def mount_covered(goal, results):
    sources = {}
    for result in results:
        for path, source in result["mounts"].items():
            sources.setdefault(path, set()).add(source)
    path = goal.get("mountpoint")
    if not path and len(sources) == 1:
        path = next(iter(sources))
    if not path or len(sources.get(path, ())) != 1:
        return False
    if goal["kind"] == "usage":
        return any(path in result["references"] for result in results)
    if goal["kind"] == "identity":
        return any(sources[path].intersection(result["labels"]) or any(
            PurePosixPath(file).is_relative_to(path) for file in result["files"]) for result in results)
    return True


def gaps(goal, evidence):
    missing = []
    for host in goal["host_ids"]:
        results = [fact["results"][str(host)] for fact in evidence if goal["subject"] in fact["subjects"]
                   and str(host) in fact.get("results", {})]
        names = {name for result in results for name in result["programs"]}
        if not names or goal["object_type"] == "mount" and not mount_covered(goal, results):
            missing.append(host)
        elif goal["kind"] == "usage" and not names.intersection({"lsof", "fuser"}):
            missing.append(host)
    return missing


def unchecked_mounts(context, goal):
    if (goal["condition"] != "met" or goal["object_type"] != "mount" or not goal["mountpoint"]
            or goal["kind"] not in ("current", "identity", "usage", "diagnosis") or not context.ledger
            or goal["depends_on"] or "execute_readonly" not in permitted_tools(context)):
        return
    required = {"identity": {"lsblk", "ls", "cat", "head"}, "usage": {"lsof", "fuser"}}
    for host in gaps(goal, context.evidence):
        programs = {program for fact in context.evidence if goal["subject"] in fact["subjects"]
                    for program in fact.get("results", {}).get(str(host), {}).get("programs", [])}
        if "findmnt" not in programs or not programs.intersection(required.get(goal["kind"], {"findmnt"})):
            yield {"host_id": host, "subject": goal["subject"], "action": "在用户限制内用 execute_readonly 补查"}


def missing_evidence(context, finish):
    if context.finish_only:
        if finish.outcome in ("achieved", "pending") or finish.outcome != "rejected" and not finish.unresolved:
            return ["已有失败或拒绝，仅可根据现有证据部分结束，必须填写 unresolved"]
        return []
    if context.post_proposal and not context.scope:
        return []
    if not context.scope:
        return [] if finish.knowledge_only or finish.outcome != "achieved" else ["需要声明调查范围，纯知识问答请明确 knowledge_only"]
    achieved = finish.outcome == "achieved"
    cited = [item for item in context.evidence if item["call_id"] in finish.evidence_refs]
    missing = []
    if achieved:
        for entry in context.coverage:
            if entry.get("superseded") or entry["complete"]:
                continue
            intervals = entry["intervals"]
            offset = intervals[0][1] if intervals and intervals[0][0] == 0 else 0
            missing.append({"source": entry["source"], "version": entry["version"], "next_offset": offset})
    for index, goal in enumerate(context.scope["goals"]):
        if goal["condition"] == "unmet":
            continue
        if goal["kind"] == "history":
            mount = goal["object_type"] == "mount" and bool(context.readonly_records)
            refs = context.readonly_refs if mount else context.history_refs
            needs_read = mount or achieved or (context.readonly_records and not context.plan_states)
            if not refs and needs_read and goal["condition"] == "met":
                missing.append({"subject": goal["subject"], "action": "read_readonly" if mount else "读取对应历史记录"})
            elif achieved and (goal["condition"] == "unknown" or not refs.intersection(finish.evidence_refs)):
                missing.append(goal["subject"])
            continue
        if not achieved:
            missing.extend(unchecked_mounts(context, goal))
            continue
        if goal["condition"] == "unknown":
            missing.append(goal["subject"])
        elif goal["kind"] in ("operation", "inspection"):
            plan = next((p for p in context.plans if p["goal"] == index), None)
            if not plan:
                missing.append(goal["subject"])
            elif goal["verify"] and gaps(goal, [f for f in cited if f["after_plan"] == plan["id"]]):
                missing.append(goal["subject"])
        elif hosts := gaps(goal, cited):
            missing.append({"subject": goal["subject"], "host_ids": hosts})
    return missing
