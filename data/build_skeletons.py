"""Build training conversation *skeletons*.

Every tool call in a skeleton is correct by construction. Tool results are real
wherever practical (calculator, Python, web search, page fetches) and simulated
in the exact output shape of agent/tools.py otherwise (weather, clock, files,
memory). Final assistant answers are left as placeholders
({"role": "assistant", "distill": true}) that distill.py fills in with the base
model, so the answers stay natural and grounded in the tool results.

Usage: python data/build_skeletons.py  -> data/skeletons.jsonl
"""
from __future__ import annotations

import datetime as dt
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from agent import tools  # noqa: E402

R = random.Random(1234)
OUT = ROOT / "data" / "skeletons.jsonl"
SEARCH_CACHE = ROOT / "data" / "search_cache.json"


# ------------------------------------------------------------------ helpers
def call(name, **args):
    return {"type": "function", "function": {"name": name, "arguments": args}}


def act(*calls):
    return {"role": "assistant", "content": "", "tool_calls": list(calls)}


def res(obj):
    return {"role": "tool", "content": obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)}


def user(text):
    return {"role": "user", "content": text}


def answer(*must_contain):
    return {"role": "assistant", "distill": True, "must_contain": [str(m) for m in must_contain]}


def real(name, **args):
    """Run the real tool and return a tool-result message."""
    return res(tools.execute(name, args))


def pick(xs):
    return R.choice(xs)


def money(x):
    return f"{x:,.2f}".rstrip("0").rstrip(".")


def fmt(v):
    return f"{v:,}" if isinstance(v, int) else f"{v:,.4f}".rstrip("0").rstrip(".")


CITIES = {"Tokyo": "Asia/Tokyo", "London": "Europe/London", "New York": "America/New_York",
          "Sydney": "Australia/Sydney", "Paris": "Europe/Paris", "Dubai": "Asia/Dubai",
          "Los Angeles": "America/Los_Angeles", "Mumbai": "Asia/Kolkata", "Berlin": "Europe/Berlin",
          "Sao Paulo": "America/Sao_Paulo", "Singapore": "Asia/Singapore", "Toronto": "America/Toronto",
          "Chicago": "America/Chicago", "Mexico City": "America/Mexico_City", "Cairo": "Africa/Cairo",
          "Seoul": "Asia/Seoul", "Karachi": "Asia/Karachi", "Lagos": "Africa/Lagos", "Istanbul": "Europe/Istanbul",
          "Bangkok": "Asia/Bangkok", "Madrid": "Europe/Madrid", "Nairobi": "Africa/Nairobi",
          "Vancouver": "America/Vancouver", "Auckland": "Pacific/Auckland", "Rome": "Europe/Rome",
          "Amsterdam": "Europe/Amsterdam", "Lahore": "Asia/Karachi", "Jakarta": "Asia/Jakarta",
          "Buenos Aires": "America/Argentina/Buenos_Aires", "Denver": "America/Denver"}
CITY_REGION = {"Tokyo": "Tokyo, Japan", "London": "England, United Kingdom", "New York": "New York, United States",
               "Sydney": "New South Wales, Australia", "Paris": "Ile-de-France, France", "Dubai": "Dubai, United Arab Emirates",
               "Los Angeles": "California, United States", "Mumbai": "Maharashtra, India", "Berlin": "Land Berlin, Germany",
               "Sao Paulo": "Sao Paulo, Brazil", "Singapore": "Singapore", "Toronto": "Ontario, Canada",
               "Chicago": "Illinois, United States", "Mexico City": "Mexico City, Mexico", "Cairo": "Cairo, Egypt",
               "Seoul": "Seoul, South Korea", "Karachi": "Sindh, Pakistan", "Lagos": "Lagos, Nigeria",
               "Istanbul": "Istanbul, Turkey", "Bangkok": "Bangkok, Thailand", "Madrid": "Madrid, Spain",
               "Nairobi": "Nairobi County, Kenya", "Vancouver": "British Columbia, Canada",
               "Auckland": "Auckland, New Zealand", "Rome": "Lazio, Italy", "Amsterdam": "North Holland, Netherlands",
               "Lahore": "Punjab, Pakistan", "Jakarta": "Jakarta, Indonesia", "Buenos Aires": "Buenos Aires, Argentina",
               "Denver": "Colorado, United States"}
NAMES = ["Sam", "Priya", "Diego", "Aisha", "Liam", "Mei", "Omar", "Sofia", "Kenji", "Zara", "Noah", "Fatima",
         "Lucas", "Amara", "Ethan", "Hana", "Yusuf", "Elena", "Raj", "Chloe"]


def rand_date(start_year=2024, end_year=2027):
    start = dt.date(start_year, 1, 1)
    return start + dt.timedelta(days=R.randrange((dt.date(end_year, 12, 31) - start).days))


def rand_now(tz=None):
    d = rand_date()
    t = dt.datetime.combine(d, dt.time(R.randrange(24), R.randrange(60), R.randrange(60)))
    return {"datetime": t.strftime("%Y-%m-%d %H:%M:%S"), "weekday": t.strftime("%A"),
            "timezone": tz or pick(["America/New_York", "Europe/London", "Asia/Karachi", "America/Chicago"])}


CONDITIONS = ["clear sky", "mainly clear", "partly cloudy", "overcast", "fog", "light drizzle", "light rain",
              "rain", "heavy rain", "light snow", "snow", "rain showers", "thunderstorm"]


def sim_weather(city):
    base = R.uniform(-8, 34)
    cond = pick(CONDITIONS)
    if base < 1 and "rain" in cond:
        cond = pick(["light snow", "snow", "overcast"])
    if base > 5 and "snow" in cond:
        cond = pick(["rain", "light rain", "partly cloudy"])
    day0 = rand_date()
    fc = []
    for i in range(3):
        hi = round(base + R.uniform(0, 5), 1)
        c = cond if i == 0 else pick(CONDITIONS[:8] if base > 2 else ["clear sky", "overcast", "light snow", "snow"])
        wet = any(w in c for w in ("rain", "drizzle", "snow", "thunder", "showers"))
        fc.append({"date": str(day0 + dt.timedelta(days=i)), "high_c": hi, "low_c": round(hi - R.uniform(4, 11), 1),
                   "precip_chance_pct": R.randrange(55, 100) if wet else R.randrange(0, 30), "conditions": c})
    temp = round(base, 1)
    return {"location": f"{city}, {CITY_REGION.get(city, city)}",
            "current": {"temperature_c": temp, "feels_like_c": round(temp - R.uniform(0, 4), 1),
                        "humidity_pct": R.randrange(25, 98), "wind_kmh": round(R.uniform(2, 35), 1),
                        "conditions": cond}, "forecast": fc}


# ------------------------------------------------------------------ scenarios
def s_calculator():
    a, b, c = R.randint(12, 9999), R.randint(3, 999), R.randint(2, 500)
    p, x = pick([5, 7.5, 12, 15, 18, 20, 22, 25, 33, 40, 65]), round(R.uniform(10, 2500), 2)
    n = R.randint(2, 12)
    options = [
        (f"What's {a} times {b}?", f"{a} * {b}"),
        (f"what is {a}*{b}", f"{a} * {b}"),
        (f"Calculate {a} + {b} - {c} for me", f"{a} + {b} - {c}"),
        (f"What is {p}% of {money(x)}?", f"{x} * {p} / 100"),
        (f"Our dinner bill came to ${money(x)}. How much is a {p}% tip?", f"{x} * {p} / 100"),
        (f"Split ${money(x)} evenly between {n} people. How much does each pay?", f"{x} / {n}"),
        (f"Square root of {a}?", f"sqrt({a})"),
        (f"What's {n} to the power of {R.randint(5, 20)}?", None),
        (f"If I invest ${a} at {pick([3, 4.5, 5, 6, 7, 8])}% annual interest compounded yearly for {n} years, "
         f"how much will I have?", None),
        (f"A ${money(x)} jacket is {p}% off. What's the sale price?", f"{x} * (1 - {p} / 100)"),
        (f"Convert {b} miles to kilometers", f"{b} * 1.609344"),
        (f"How many pounds is {b} kg?", f"{b} * 2.20462"),
        (f"What is {b} degrees Fahrenheit in Celsius?", f"({b} - 32) * 5 / 9"),
        (f"What's the average of {a}, {b}, {c} and {n}?", f"({a} + {b} + {c} + {n}) / 4"),
        (f"({a} + {b}) / {c} = ?", f"({a} + {b}) / {c}"),
        (f"I drove {b} km and used {round(b / R.uniform(9, 18), 1)} liters of fuel. What's my fuel economy in km per liter?", None),
        (f"How many seconds are in {n} weeks?", f"{n} * 7 * 24 * 60 * 60"),
        (f"{a} divided by {c}, rounded to 2 decimals?", f"round({a} / {c}, 2)"),
        (f"What's {p}% more than {a}?", f"{a} * (1 + {p} / 100)"),
        (f"quick: {a} - {b} * {n}", f"{a} - {b} * {n}"),
    ]
    q, expr = pick(options)
    if expr is None:  # derive expression for templates whose numbers are inside the question
        import re
        nums = re.findall(r"\d+(?:\.\d+)?", q.replace(",", ""))
        if "power" in q:
            expr = f"{nums[0]} ** {nums[1]}"
        elif "invest" in q:
            expr = f"{nums[0]} * (1 + {nums[1]} / 100) ** {nums[2]}"
        else:
            expr = f"{nums[0]} / {nums[1]}"
    r = tools.calculator(expr)["result"]
    return [user(q), act(call("calculator", expression=expr)), res({"expression": expr, "result": r}),
            answer(fmt(r) if isinstance(r, int) else "")]


PY_TASKS = [
    (lambda n: f"List the first {n} prime numbers.",
     lambda n: f"primes = []\nk = 2\nwhile len(primes) < {n}:\n    if all(k % p for p in primes if p * p <= k):\n        primes.append(k)\n    k += 1\nprint(primes)",
     lambda: R.randint(10, 40)),
    (lambda n: f"What is the {n}th Fibonacci number?",
     lambda n: f"a, b = 0, 1\nfor _ in range({n}):\n    a, b = b, a + b\nprint(a)", lambda: R.randint(30, 300)),
    (lambda n: f"How many prime numbers are there below {n:,}?",
     lambda n: f"n = {n}\nsieve = bytearray([1]) * n\nsieve[0:2] = b'\\x00\\x00'\nfor i in range(2, int(n ** 0.5) + 1):\n    if sieve[i]:\n        sieve[i*i::i] = bytearray(len(sieve[i*i::i]))\nprint(sum(sieve))",
     lambda: pick([1000, 10000, 50000, 100000, 1000000, 250000])),
    (lambda n: f"Is {n} a prime number?",
     lambda n: f"n = {n}\nis_prime = n > 1 and all(n % d for d in range(2, int(n ** 0.5) + 1))\nprint(is_prime)",
     lambda: R.randint(1000, 999999) | 1),
    (lambda n: f"How many digits does {n}! have?",
     lambda n: f"import math\nprint(len(str(math.factorial({n}))))", lambda: R.randint(50, 2000)),
    (lambda n: f"Simulate rolling two dice {n:,} times. What fraction of rolls sum to 7?",
     lambda n: f"import random\nrandom.seed(0)\nhits = sum(random.randint(1, 6) + random.randint(1, 6) == 7 for _ in range({n}))\nprint(hits / {n})",
     lambda: pick([10000, 50000, 100000])),
    (lambda n: f"What's the sum of all multiples of 3 or 5 below {n}?",
     lambda n: f"print(sum(k for k in range({n}) if k % 3 == 0 or k % 5 == 0))", lambda: pick([1000, 5000, 12345, 100000])),
    (lambda n: f"How many steps does the Collatz sequence take to reach 1 starting from {n}?",
     lambda n: f"n, steps = {n}, 0\nwhile n != 1:\n    n = n // 2 if n % 2 == 0 else 3 * n + 1\n    steps += 1\nprint(steps)",
     lambda: R.randint(27, 99999)),
    (lambda n: f"Generate a random secure password with {n} characters.",
     lambda n: f"import secrets, string\nalphabet = string.ascii_letters + string.digits + '!@#$%^&*'\nprint(''.join(secrets.choice(alphabet) for _ in range({n})))",
     lambda: pick([12, 16, 20, 24])),
]
WORDS = ["strawberry", "mississippi", "bookkeeper", "programming", "parallelogram", "assessment", "committee",
         "occurrence", "banana", "possession", "independence", "raspberry", "referrer", "abracadabra"]


def s_python():
    kind = R.random()
    if kind < 0.55:
        qf, cf, argf = pick(PY_TASKS)
        n = argf()
        q, code = qf(n), cf(n)
    elif kind < 0.7:
        w = pick(WORDS)
        ch = pick(sorted(set(w)))
        q = pick([f"How many times does the letter '{ch}' appear in '{w}'?", f"count the {ch}'s in {w}",
                  f"How many '{ch}' are in the word {w}?"])
        code = f"print('{w}'.count('{ch}'))"
    elif kind < 0.85:
        nums = [R.randint(1, 500) for _ in range(R.randint(8, 15))]
        q = pick([f"Give me the mean, median and standard deviation of {nums}",
                  f"Sort these and tell me the median: {', '.join(map(str, nums))}"])
        code = f"import statistics as s\ndata = {nums}\nprint('sorted:', sorted(data))\nprint('mean:', round(s.mean(data), 3))\nprint('median:', s.median(data))\nprint('stdev:', round(s.stdev(data), 3))"
    else:
        d1, d2 = sorted([rand_date(2000, 2030), rand_date(2000, 2030)])
        q = pick([f"How many days are there between {d1:%B %d, %Y} and {d2:%B %d, %Y}?",
                  f"days between {d1} and {d2}?", f"What day of the week was {d1:%B %d, %Y}?"])
        code = (f"import datetime as dt\nprint(dt.date({d1.year}, {d1.month}, {d1.day}).strftime('%A'))" if "week" in q else
                f"import datetime as dt\nprint((dt.date({d2.year}, {d2.month}, {d2.day}) - dt.date({d1.year}, {d1.month}, {d1.day})).days)")
    out = tools.run_python(code)
    first = out["stdout"].strip().splitlines()[-1] if out["stdout"].strip() else ""
    must = first if len(first) < 40 and "password" not in q else ""
    return [user(q), act(call("run_python", code=code)), res(out), answer(must)]


HOLIDAYS = [("Christmas", 12, 25), ("New Year's Day", 1, 1), ("Halloween", 10, 31), ("Valentine's Day", 2, 14),
            ("the Fourth of July", 7, 4)]


def s_datetime():
    r = R.random()
    if r < 0.45:
        city = pick(list(CITIES))
        q = pick([f"What time is it in {city} right now?", f"time in {city}?", f"What's the current time in {city}?",
                  f"Is it nighttime in {city} right now?", f"What day is it in {city}?"])
        now = rand_now(CITIES[city])
        return [user(q), act(call("get_current_datetime", timezone=CITIES[city])), res(now), answer()]
    if r < 0.7:
        q = pick(["What's today's date?", "what time is it", "What day of the week is it today?", "what's the date today?",
                  "Tell me the current date and time.", "Is today a weekend?", "what year is it?"])
        return [user(q), act(call("get_current_datetime")), res(rand_now()), answer()]
    # chain: clock -> python date arithmetic
    now = rand_now()
    today = dt.date.fromisoformat(now["datetime"][:10])
    if R.random() < 0.5:
        name, m, d = pick(HOLIDAYS)
        q = pick([f"How many days until {name}?", f"how long until {name}?", f"Days left until {name}?"])
        code = (f"import datetime as dt\ntoday = dt.date({today.year}, {today.month}, {today.day})\n"
                f"target = dt.date(today.year, {m}, {d})\nif target < today:\n    target = dt.date(today.year + 1, {m}, {d})\n"
                f"print((target - today).days, target)")
    else:
        k = pick([10, 30, 45, 90, 100, 180, 365, 1000])
        q = pick([f"What will the date be {k} days from now?", f"What date is {k} days from today?"])
        code = (f"import datetime as dt\nd = dt.date({today.year}, {today.month}, {today.day}) + dt.timedelta(days={k})\n"
                f"print(d, d.strftime('%A'))")
    out = tools.run_python(code)
    return [user(q), act(call("get_current_datetime")), res(now), act(call("run_python", code=code)), res(out),
            answer(out["stdout"].split()[0] if out["stdout"] else "")]


def s_weather():
    city = pick(list(CITIES))
    r = R.random()
    if r < 0.6:
        q = pick([f"What's the weather like in {city}?", f"weather {city}", f"Do I need an umbrella in {city} tomorrow?",
                  f"Is it cold in {city} right now?", f"What's the forecast for {city} this weekend?",
                  f"Should I wear a jacket in {city} today?", f"How hot is it in {city}?",
                  f"What's the temperature in {city} in Fahrenheit?", f"Will it rain in {city} in the next few days?"])
        return [user(q), act(call("get_weather", location=city)), res(sim_weather(city)), answer()]
    if r < 0.85:  # parallel calls
        c2 = pick([c for c in CITIES if c != city])
        q = pick([f"Is it warmer in {city} or {c2} right now?", f"Compare the weather in {city} and {c2}.",
                  f"Weather in {city} and {c2}?"])
        return [user(q), act(call("get_weather", location=city), call("get_weather", location=c2)),
                res(sim_weather(city)), res(sim_weather(c2)), answer()]
    # multi-turn follow-up
    c2 = pick([c for c in CITIES if c != city])
    return [user(f"What's the weather in {city}?"), act(call("get_weather", location=city)), res(sim_weather(city)),
            answer(), user(pick([f"And in {c2}?", f"what about {c2}?", f"How about {c2}?"])),
            act(call("get_weather", location=c2)), res(sim_weather(c2)), answer()]


SEARCH_QUERIES = [
    "latest news on artificial intelligence", "who won the most recent Super Bowl", "current price of bitcoin",
    "latest iPhone model", "who is the current UN Secretary-General", "latest SpaceX launch",
    "current inflation rate in the United States", "who won the last FIFA World Cup", "latest Python version release",
    "newest Nvidia GPU", "current population of Pakistan", "latest Mars rover news", "who won the latest Ballon d'Or",
    "latest version of Windows", "current exchange rate USD to EUR", "recent earthquake news",
    "who is the CEO of OpenAI", "who is the CEO of Microsoft", "latest Claude model from Anthropic",
    "who won the last Cricket World Cup", "current interest rate Federal Reserve", "latest Linux kernel version",
    "most popular programming languages this year", "who won the Nobel Prize in Physics most recently",
    "next total solar eclipse", "latest Tesla model announced", "current world chess champion",
    "who won the last Formula 1 championship", "highest grossing movie this year", "latest Olympics host city",
    "price of gold today", "latest James Webb telescope discovery", "who won the latest Wimbledon men's title",
    "latest Android version", "upcoming video game releases", "who is the prime minister of the United Kingdom",
    "latest Qwen model release", "current tallest building in the world", "latest Rust programming language release",
    "recent climate change report", "best budget laptops this year", "latest news about the James Webb telescope",
    "what is the newest PlayStation", "who won the most recent NBA championship", "latest Llama model release",
    "current price of crude oil", "who is the richest person in the world", "latest news on fusion energy",
    "who won the Oscar for best picture most recently", "latest Node.js LTS version",
]
SEARCH_PHRASING = ["{}", "Can you look up {}?", "Search the web: {}", "What's the {}?", "I need info on {}",
                   "Find out {}", "Any update on {}?", "look up {} for me"]


def load_search_cache():
    cache = json.loads(SEARCH_CACHE.read_text(encoding="utf-8")) if SEARCH_CACHE.exists() else {}
    missing = [q for q in SEARCH_QUERIES if q not in cache]
    for i, q in enumerate(missing):
        out = json.loads(tools.execute("web_search", {"query": q, "max_results": 4}))
        if "results" in out and out["results"]:
            page = json.loads(tools.execute("fetch_url", {"url": out["results"][0]["url"]}))
            cache[q] = {"search": out, "page": page if "text" in page else None}
        print(f"  search {i + 1}/{len(missing)}: {q} -> {'ok' if q in cache else 'fail'}", flush=True)
        SEARCH_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    return cache


def s_search(cache):
    q = pick(list(cache))
    item = cache[q]
    phr = pick(SEARCH_PHRASING)
    text = phr.format(q)
    text = text[0].upper() + text[1:]
    msgs = [user(text), act(call("web_search", query=q)), res(item["search"])]
    if item["page"] and R.random() < 0.45:
        page = dict(item["page"])
        page["text"], page["truncated"] = page["text"][:2500], True
        msgs += [act(call("fetch_url", url=page["url"])), res(page)]
    return msgs + [answer()]


DOCS = {
    "notes.txt": "Meeting notes - project kickoff\n- Launch target: end of Q2\n- Maria owns the backend API\n- Tom handles design mockups by Friday\n- Budget approved: $45,000\n- Next sync: Tuesday 10am",
    "todo.md": "# TODO\n- [x] Buy groceries\n- [ ] Call the dentist\n- [ ] Finish the quarterly report\n- [ ] Renew car insurance (due on the 28th)\n- [x] Book flights to Lisbon",
    "recipe.txt": "Banana bread\n3 ripe bananas, 1/3 cup melted butter, 3/4 cup sugar, 1 egg, 1 tsp vanilla, 1 tsp baking soda, pinch of salt, 1.5 cups flour.\nMash bananas, mix in butter, then sugar, egg, vanilla. Add soda, salt, flour. Bake at 175C for 60 minutes.",
    "expenses.csv": "date,category,amount\n2026-03-01,rent,1200\n2026-03-03,groceries,86.40\n2026-03-07,transport,45\n2026-03-12,groceries,102.15\n2026-03-15,utilities,140.20\n2026-03-21,dining,64.80",
    "ideas.txt": "App ideas:\n1. Plant watering reminder that uses local weather\n2. Habit tracker with streak sharing\n3. Recipe generator from fridge photos\n4. Budget app that splits bills with roommates",
    "bug_report.md": "## Bug: login fails on Safari\nSteps: open login page in Safari 17, enter valid credentials, click Sign in.\nExpected: dashboard loads. Actual: page reloads with no error.\nSuspect: SameSite cookie attribute.",
    "poem.txt": "The kettle hums a morning song,\nthe light comes slow, the shadows long,\nand in the steam a quiet thought:\nthe day is more than what we sought.",
}


def s_files():
    r = R.random()
    if r < 0.3:
        files = R.sample(list(DOCS), R.randint(2, 6))
        listing = {"path": ".", "entries": [{"name": f, "bytes": len(DOCS[f])} for f in sorted(files)]}
        q = pick(["What files do I have?", "list my files", "What's in my workspace?", "show me the files in the workspace"])
        return [user(q), act(call("list_files")), res(listing), answer()]
    if r < 0.65:
        f = pick(list(DOCS))
        q = pick([f"Read {f} and summarize it.", f"What's in {f}?", f"Can you open {f} and give me the key points?",
                  f"summarize {f}"])
        if f == "expenses.csv":
            q = pick([q, "How much did I spend on groceries according to expenses.csv?"])
        msgs = [user(q), act(call("read_file", path=f)), res({"path": f, "content": DOCS[f], "truncated": False})]
        if "groceries" in q:
            code = ("import csv\nrows = list(csv.DictReader(open('expenses.csv')))\n"
                    "print(round(sum(float(r['amount']) for r in rows if r['category'] == 'groceries'), 2))")
            msgs += [act(call("run_python", code=code)), res({"stdout": "188.55\n", "stderr": "", "exit_code": 0})]
            return msgs + [answer("188.55")]
        return msgs + [answer()]
    if r < 0.85:
        f, content = pick([("shopping.txt", "milk\neggs\nbread\ncoffee\napples"),
                           ("meeting.md", "# Team meeting\n- Date: Thursday 3pm\n- Agenda: roadmap, hiring, Q&A"),
                           ("hello.py", "def main():\n    print('Hello, world!')\n\n\nif __name__ == '__main__':\n    main()\n"),
                           ("contacts.csv", "name,phone\nAlice,555-0101\nBob,555-0102"),
                           ("reminder.txt", "Pick up the package from the post office before 5pm."),
                           ("goals.md", "# 2027 goals\n1. Run a half marathon\n2. Read 24 books\n3. Learn Spanish")])
        human = {"shopping.txt": "Make a shopping list file with milk, eggs, bread, coffee and apples.",
                 "meeting.md": "Create meeting.md with a note: team meeting Thursday 3pm, agenda is roadmap, hiring and Q&A.",
                 "hello.py": "Write a hello world Python script and save it as hello.py",
                 "contacts.csv": "Save a contacts.csv with Alice 555-0101 and Bob 555-0102.",
                 "reminder.txt": "Save a reminder in reminder.txt: pick up the package from the post office before 5pm.",
                 "goals.md": "Write my 2027 goals to goals.md: run a half marathon, read 24 books, learn Spanish."}[f]
        return [user(human), act(call("write_file", path=f, content=content)),
                res({"path": f, "bytes_written": len(content.encode())}), answer(f)]
    # error recovery: file not found -> list -> read
    f = pick(list(DOCS))
    wrong = f.replace(".", "s.") if R.random() < 0.5 else f.split(".")[0] + ".doc"
    return [user(f"Open {wrong}"), act(call("read_file", path=wrong)),
            res({"error": f"FileNotFoundError: [Errno 2] No such file or directory: '{wrong}'"}),
            act(call("list_files")), res({"path": ".", "entries": [{"name": n, "bytes": len(DOCS[n])} for n in sorted(DOCS)]}),
            act(call("read_file", path=f)), res({"path": f, "content": DOCS[f], "truncated": False}), answer()]


FACTS = [("My name is {n}.", "User's name is {n}", "name", "What's my name?"),
         ("I'm allergic to peanuts.", "User is allergic to peanuts", "allergy allergic", "Do I have any allergies?"),
         ("My favorite color is {c}.", "User's favorite color is {c}", "favorite color", "What's my favorite color?"),
         ("I live in {city}.", "User lives in {city}", "live city", "Where do I live?"),
         ("My dog's name is {pet}.", "User's dog is named {pet}", "dog pet", "What's my dog called?"),
         ("I work as a {job}.", "User works as a {job}", "job work", "What do I do for work?"),
         ("My birthday is {bday}.", "User's birthday is {bday}", "birthday", "When is my birthday?"),
         ("I'm vegetarian.", "User is vegetarian", "diet vegetarian food", "What are my dietary preferences?"),
         ("I prefer metric units.", "User prefers metric units", "units metric", "Which units do I prefer?"),
         ("I'm learning Spanish.", "User is learning Spanish", "learning language", "What language am I learning?")]


def s_memory():
    fill = {"n": pick(NAMES), "c": pick(["blue", "green", "purple", "red", "teal", "orange"]), "city": pick(list(CITIES)),
            "pet": pick(["Biscuit", "Luna", "Max", "Coco", "Rocky", "Pepper"]),
            "job": pick(["nurse", "software engineer", "teacher", "graphic designer", "accountant", "electrician"]),
            "bday": f"{pick(['March', 'July', 'October', 'January', 'May'])} {R.randint(1, 28)}"}
    say, fact, key, ask = (s.format(**fill) for s in pick(FACTS))
    r = R.random()
    if r < 0.4:
        lead = pick(["", "Remember this: ", "Please remember that ", "FYI, ", "Just so you know, "])
        text = lead + (say[0].lower() + say[1:] if lead else say)
        return [user(text), act(call("save_memory", fact=fact)), res({"saved": fact, "total_facts": R.randint(1, 12)}), answer()]
    if r < 0.8:
        others = [f.format(**fill) for _, f, _, _ in R.sample(FACTS, 2)]
        facts = list(dict.fromkeys([fact] + others))
        return [user(pick([ask, ask.replace("?", " again?"), "Do you remember " + ask[0].lower() + ask[1:]])),
                act(call("recall_memory", query=key)), res({"query": key, "facts": facts}), answer()]
    if r < 0.9:  # nothing saved yet
        return [user(ask), act(call("recall_memory", query=key)), res({"query": key, "facts": []}), answer()]
    # save, then use it later in the same chat
    return [user(say), act(call("save_memory", fact=fact)), res({"saved": fact, "total_facts": 1}), answer(),
            user(ask), answer()]   # fact is in context now, no tool needed


def s_errors():
    r = R.random()
    if r < 0.4:
        city = pick(list(CITIES))
        typo = city[:-1] + city[-1] * 2 if R.random() < 0.5 else city.replace("o", "0", 1) if "o" in city else city + "x"
        return [user(f"weather in {typo}"), act(call("get_weather", location=typo)),
                res({"error": f"ValueError: location not found: {typo}"}),
                act(call("get_weather", location=city)), res(sim_weather(city)), answer()]
    if r < 0.7:
        n = R.randint(5, 30)
        bad = f"nums = list(range(1, {n + 1}))\nprint(sum(x ** 2 for x in num))"
        good = f"nums = list(range(1, {n + 1}))\nprint(sum(x ** 2 for x in nums))"
        q = f"What's the sum of the squares of the integers from 1 to {n}?"
        return [user(q), act(call("run_python", code=bad)), real("run_python", code=bad),
                act(call("run_python", code=good)), real("run_python", code=good),
                answer(sum(x * x for x in range(1, n + 1)))]
    n = R.randint(20, 60)
    bad = f"comb({n}, {n // 3})"
    code = f"import math\nprint(math.comb({n}, {n // 3}))"
    out = tools.run_python(code)
    return [user(f"How many ways can I choose {n // 3} items from {n}?"), act(call("calculator", expression=bad)),
            real("calculator", expression=bad), act(call("run_python", code=code)), res(out),
            answer(out["stdout"].strip())]


def s_chain_mixed():
    """Requests that need two different tools."""
    city = pick(list(CITIES))
    r = R.random()
    if r < 0.4:
        w = sim_weather(city)
        f = round(w["current"]["temperature_c"] * 9 / 5 + 32, 2)
        return [user(f"What's the temperature in {city} in Fahrenheit? Use the calculator for the conversion."),
                act(call("get_weather", location=city)), res(w),
                act(call("calculator", expression=f"{w['current']['temperature_c']} * 9 / 5 + 32")),
                res({"expression": f"{w['current']['temperature_c']} * 9 / 5 + 32", "result": f}), answer()]
    if r < 0.7:
        return [user(f"What's the time and weather in {city}?"),
                act(call("get_current_datetime", timezone=CITIES[city]), call("get_weather", location=city)),
                res(rand_now(CITIES[city])), res(sim_weather(city)), answer()]
    w = sim_weather(city)
    note = (f"Weather for {city} ({w['forecast'][0]['date']}): {w['current']['conditions']}, "
            f"{w['current']['temperature_c']}C\n")
    return [user(f"Check the weather in {city} and save a short note about it to weather.txt"),
            act(call("get_weather", location=city)), res(w),
            act(call("write_file", path="weather.txt", content=note)),
            res({"path": "weather.txt", "bytes_written": len(note)}), answer()]


NO_TOOL = [
    "hi", "Hello!", "hey there", "Good morning!", "thanks!", "Thank you so much, that helped.", "How are you?",
    "What can you do?", "Who are you?", "lol", "ok cool", "bye!",
    "Write a haiku about autumn.", "Write a short poem about the ocean.", "Tell me a joke about programmers.",
    "Write a limerick about a cat.", "Give me a motivational quote.", "Write a two-sentence horror story.",
    "Explain how photosynthesis works.", "What is a black hole?", "Explain recursion like I'm five.",
    "What's the difference between a virus and bacteria?", "How does a neural network learn?",
    "What is the capital of France?", "What's the capital of Japan?", "Who wrote Romeo and Juliet?",
    "What is the boiling point of water at sea level?", "How many continents are there?",
    "What does DNA stand for?", "Who painted the Mona Lisa?", "What is the speed of light?",
    "Explain the difference between TCP and UDP.", "What is a REST API?", "What's the difference between a list and a tuple in Python?",
    "How do I reverse a string in JavaScript?", "Write a Python function that checks if a string is a palindrome.",
    "What is Big O notation?", "Explain git rebase vs merge.", "What is the difference between SQL and NoSQL databases?",
    "Translate 'good morning, how are you?' to Spanish.", "How do you say 'thank you' in Japanese?",
    "Translate 'where is the train station' into French.",
    "Give me 5 tips for better sleep.", "How can I be more productive when working from home?",
    "Suggest a name for my new coffee shop.", "Help me write a polite email declining a meeting.",
    "What are some good books for learning to think clearly?", "Give me ideas for a 10 year old's birthday party.",
    "How do I make a good cup of tea?", "What should I consider when buying a used car?",
    "Summarize the plot of Hamlet in three sentences.", "What's the meaning of the word 'ephemeral'?",
    "Rewrite this to sound more professional: hey, can't make it tomorrow, sorry", "What's 2 + 2?",
    "What is 10 times 10?", "Is a tomato a fruit or a vegetable?", "Why is the sky blue?",
    "How do vaccines work?", "Explain inflation in simple terms.", "What is the Pythagorean theorem?",
    "What are the primary colors?", "What's a good stretching routine for desk workers?",
    "Give me a simple recipe for pancakes.", "Explain the rules of chess briefly.", "What causes the seasons on Earth?",
    "Write a short bedtime story about a brave little robot.", "Can you help me brainstorm names for a fantasy dragon?",
    "What is machine learning?", "Explain what an LLM is.", "What is the difference between weather and climate?",
    "How many legs does a spider have?", "What's the largest planet in our solar system?",
    "Write a SQL query to find the top 5 customers by total order amount.", "What does HTTP status 404 mean?",
    "Convert this to a list: apples oranges bananas", "Give me a fun fact about octopuses.",
    "What's a good way to learn a new language?", "Explain compound interest.", "What is a prime number?",
]


def s_no_tool():
    msgs = [user(pick(NO_TOOL)), answer()]
    if R.random() < 0.15:   # follow-up chit-chat
        msgs += [user(pick(["thanks!", "nice, thank you", "great", "Can you make it shorter?", "Explain that more simply."])),
                 answer()]
    return msgs


def main():
    cache = load_search_cache()
    plan = [(s_calculator, 300), (s_python, 320), (s_datetime, 200), (s_weather, 230), (lambda: s_search(cache), 260),
            (s_files, 190), (s_memory, 220), (s_errors, 110), (s_chain_mixed, 120), (s_no_tool, 480)]
    rows = []
    for fn, n in plan:
        for _ in range(n):
            rows.append({"source": getattr(fn, "__name__", "s_search").replace("<lambda>", "s_search"),
                         "messages": fn()})
    R.shuffle(rows)
    with OUT.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"wrote {len(rows)} skeletons -> {OUT}")


if __name__ == "__main__":
    main()
