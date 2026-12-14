"""Local sample for warehouse A. Only aggregate counters enter the session store."""


def role_for(subject):
    return "clerk" if subject else None


def authorize(subject, role, name, args):
    if not subject or role != "clerk":
        return False
    return name == "summary" or (name in ("compare", "matched") and args.get("warehouse") == "A")


def compare(args, state):
    expected, actual = args["expected"], args["actual"]
    if not (0 <= expected <= 99999 and 0 <= actual <= 99999):
        raise ValueError
    delta = actual - expected
    state["count"] = state.get("count", 0) + 1
    state["different"] = state.get("different", 0) + int(delta != 0)
    return {"result": {"仓位": "A", "差额": delta,
                       "结论": "多收" if delta > 0 else "少收" if delta < 0 else "相符"}}


def summary(args, state):
    return {"result": {"核对笔数": state.get("count", 0), "差异笔数": state.get("different", 0)}}


def matched(args, state):
    return {"result": {"相符笔数": state.get("count", 0) - state.get("different", 0)}}
