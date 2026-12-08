from services.build_options import BuildOptions


def get_session(user_sessions: dict, user_id: int) -> dict:
    s = user_sessions.setdefault(user_id, {})
    s.setdefault("mode", None)
    s.setdefault("last_code", "")
    s.setdefault("last_prompt", "")
    s.setdefault("last_kind", "code")
    if "options" not in s:
        s["options"] = BuildOptions()
    return s
