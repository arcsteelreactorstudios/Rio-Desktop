"""How much RioFlow was used: messages, replies, words and tools for each day and model, counted from the saved chats."""
from __future__ import annotations

import datetime as dt
from collections import Counter

from desktop import chats, config

_counted: dict[str, tuple[int, list]] = {}     # chat id -> (its file's time, its rows)


def _rows(cid: str) -> list[tuple]:
    """[(day, model, messages, replies, words, tools)] of one chat."""
    stamp = chats.saved_at(cid)
    if _counted.get(cid, (0,))[0] == stamp:
        return _counted[cid][1]
    chat, rows = chats.load_chat(cid), Counter()
    own = f"{chat['provider']}|{chat['model']}"
    for m in chat["messages"]:
        if not m.get("ts") or chat.get("came_from"):
            continue
        day = str(dt.date.fromtimestamp(m["ts"]))
        if m["role"] == "user" and not m.get("from"):
            rows[day, own, "messages"] += 1
        elif m["role"] == "assistant":
            by = m.get("by") or own            # older replies don't say which model wrote them
            rows[day, by, "replies"] += bool(m.get("content"))
            rows[day, by, "words"] += len(str(m.get("content") or "").split())
            rows[day, by, "tools"] += len(m.get("tool_calls") or [])
    _counted[cid] = stamp, list(rows.items())
    return _counted[cid][1]


def look(days: int = 30) -> dict:
    today = dt.date.today()
    span = [str(today - dt.timedelta(days=n)) for n in range(days - 1, -1, -1)]
    by_day, by_model, total = {d: Counter() for d in span}, {}, Counter()
    for c in chats.list_saved():
        try:
            rows = _rows(c["id"])
        except (OSError, ValueError, KeyError):
            continue
        for (day, model, what), n in rows:
            if day in by_day:
                by_day[day][what] += n
                by_model.setdefault(model, Counter())[what] += n
                total[what] += n
    names = config.load()["models"]
    label = lambda key: (names.get(key) or {}).get("name") or key.split("|", 1)[-1] or "?"
    pack = lambda c: {k: c[k] for k in ("messages", "replies", "words", "tools")}
    return {"days": [{"day": d, **pack(c)} for d, c in by_day.items()], "total": pack(total),
            "models": sorted(({"name": label(k), **pack(c)} for k, c in by_model.items()), key=lambda m: -m["words"])}
