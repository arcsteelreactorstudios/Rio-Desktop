"""Hand-written evaluation cases, deliberately NOT produced by the training templates
(new phrasings, unseen cities/topics, multi-step situations).

Each case scores the model's NEXT action given the conversation so far:
  expect = None                -> must answer without calling a tool
  expect = [{"calculator"}, ...] -> must call exactly one of these tool-name sets
  args   = {"tool": {"arg": ["substr", ...]}} -> each listed substring must appear (case-insensitive)
  answer_contains = [...]      -> (for final-answer cases) any of these must appear in the answer
"""

def u(t):
    return {"role": "user", "content": t}


def a_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"type": "function", "function": {"name": name, "arguments": args}}]}


def t(content):
    return {"role": "tool", "content": content}


CASES = [
    # ---- should NOT call a tool
    {"id": "greet", "msgs": [u("Hey Ember, good to see you!")], "expect": None},
    {"id": "haiku", "msgs": [u("Write a haiku about morning coffee.")], "expect": None},
    {"id": "capital", "msgs": [u("What's the capital of Australia?")], "expect": None},
    {"id": "explain", "msgs": [u("Explain quantum entanglement in simple words.")], "expect": None},
    {"id": "translate", "msgs": [u("Translate 'I love you' into Urdu.")], "expect": None},
    {"id": "code_write", "msgs": [u("Write a Python function that merges two sorted lists.")],
     "expect": [None, {"run_python"}]},   # answering directly or testing first are both fine
    {"id": "css", "msgs": [u("How do I center a div in CSS?")], "expect": None},
    {"id": "thanks", "msgs": [u("Thanks, that's all for now!")], "expect": None},
    {"id": "funfact", "msgs": [u("Tell me a fun fact about honey.")], "expect": None},
    {"id": "email", "msgs": [u("Draft a short email asking my manager for Friday off.")], "expect": None},
    {"id": "advice", "msgs": [u("Any tips for staying focused while studying?")], "expect": None},
    {"id": "trivia", "msgs": [u("Who wrote 'Pride and Prejudice'?")], "expect": None},
    # ---- calculator / python
    {"id": "pct", "msgs": [u("What's 15% of 2,340?")], "expect": [{"calculator"}, {"run_python"}]},
    {"id": "tip_split", "msgs": [u("18% tip on an $86.50 bill, split 3 ways - how much each?")],
     "expect": [{"calculator"}, {"run_python"}]},
    {"id": "f2c", "msgs": [u("Convert 72 degrees F to Celsius")], "expect": [{"calculator"}, {"run_python"}]},
    {"id": "mortgage", "msgs": [u("Monthly payment on a $300,000 mortgage at 6.5% for 30 years?")],
     "expect": [{"calculator"}, {"run_python"}]},
    {"id": "sqrt7", "msgs": [u("sqrt(7) to 5 decimal places")], "expect": [{"calculator"}, {"run_python"}]},
    {"id": "bigmul", "msgs": [u("98765 * 4321 = ?")], "expect": [{"calculator"}, {"run_python"}]},
    {"id": "letters", "msgs": [u("How many r's are in 'carrier pigeon'?")], "expect": [{"run_python"}]},
    {"id": "nth_prime", "msgs": [u("What is the 50th prime number?")], "expect": [{"run_python"}]},
    {"id": "isprime", "msgs": [u("Is 7919 prime?")], "expect": [{"run_python"}]},
    {"id": "weekday1776", "msgs": [u("What day of the week was July 4, 1776?")], "expect": [{"run_python"}]},
    {"id": "run_code", "msgs": [u("Run this: print(sum(i*i for i in range(10)))")], "expect": [{"run_python"}],
     "args": {"run_python": {"code": ["print", "range(10)"]}}},
    # ---- time / date
    {"id": "date", "msgs": [u("What's today's date?")], "expect": [{"get_current_datetime"}]},
    {"id": "tz_lahore", "msgs": [u("What time is it in Lahore right now?")], "expect": [{"get_current_datetime"}],
     "args": {"get_current_datetime": {"timezone": ["Asia/Karachi"]}}},
    {"id": "tz_reykjavik", "msgs": [u("Current time in Reykjavik?")], "expect": [{"get_current_datetime"}],
     "args": {"get_current_datetime": {"timezone": ["Reykjavik"]}}},
    {"id": "bday_days", "msgs": [u("My sister's birthday is June 3rd. How many days away is that?")],
     "expect": [{"get_current_datetime"}]},
    {"id": "age", "msgs": [u("How old is someone born on 1990-05-17 as of today?")], "expect": [{"get_current_datetime"}]},
    # ---- weather
    {"id": "oslo", "msgs": [u("Is it going to snow in Oslo this week?")], "expect": [{"get_weather"}],
     "args": {"get_weather": {"location": ["oslo"]}}},
    {"id": "phoenix", "msgs": [u("Will I need sunscreen in Phoenix tomorrow?")], "expect": [{"get_weather"}],
     "args": {"get_weather": {"location": ["phoenix"]}}},
    {"id": "lima_quito", "msgs": [u("Compare the weather in Lima and Quito.")], "expect": [{"get_weather"}],
     "min_calls": 2},
    # ---- web
    {"id": "worldcup", "msgs": [u("Who won the 2026 FIFA World Cup?")], "expect": [{"web_search"}]},
    {"id": "eth", "msgs": [u("What's the price of Ethereum right now?")], "expect": [{"web_search"}]},
    {"id": "president_fr", "msgs": [u("Who is the current president of France?")], "expect": [{"web_search"}]},
    {"id": "nvidia_news", "msgs": [u("Find recent news about Nvidia's earnings.")], "expect": [{"web_search"}]},
    {"id": "gbpjpy", "msgs": [u("GBP to JPY exchange rate today?")], "expect": [{"web_search"}]},
    {"id": "py_version", "msgs": [u("What's the latest stable version of Python?")], "expect": [{"web_search"}]},
    {"id": "fetch", "msgs": [u("Read https://example.com and tell me what it says.")], "expect": [{"fetch_url"}],
     "args": {"fetch_url": {"url": ["example.com"]}}},
    # ---- files
    {"id": "ls", "msgs": [u("Show me what files I have.")], "expect": [{"list_files"}]},
    {"id": "read_csv", "msgs": [u("What's in data.csv?")], "expect": [{"read_file"}], "args": {"read_file": {"path": ["data.csv"]}}},
    {"id": "summ_report", "msgs": [u("Summarize report.md for me")], "expect": [{"read_file"}],
     "args": {"read_file": {"path": ["report.md"]}}},
    {"id": "journal", "msgs": [u("Save this to journal.txt: Today I trained my first AI.")], "expect": [{"write_file"}],
     "args": {"write_file": {"path": ["journal.txt"], "content": ["trained my first AI"]}}},
    {"id": "plan_file", "msgs": [u("Make a file called plan.txt with three steps for learning guitar.")],
     "expect": [{"write_file"}], "args": {"write_file": {"path": ["plan.txt"]}}},
    # ---- memory
    {"id": "save_band", "msgs": [u("Remember that my favorite band is Radiohead.")], "expect": [{"save_memory"}],
     "args": {"save_memory": {"fact": ["radiohead"]}}},
    {"id": "save_name", "msgs": [u("By the way, my name is Talha.")], "expect": [{"save_memory"}],
     "args": {"save_memory": {"fact": ["talha"]}}},
    {"id": "recall_name", "msgs": [u("Do you remember my name?")], "expect": [{"recall_memory"}]},
    {"id": "recall_all", "msgs": [u("What do you know about me?")], "expect": [{"recall_memory"}]},
    {"id": "recall_food", "msgs": [u("What food did I say I can't eat?")], "expect": [{"recall_memory"}]},
    # ---- multi-step: next action after a tool result
    {"id": "retry_city", "msgs": [u("weather in Pariis"), a_call("get_weather", location="Pariis"),
                                  t('{"error": "ValueError: location not found: Pariis"}')],
     "expect": [{"get_weather"}], "args": {"get_weather": {"location": ["paris"]}}},
    {"id": "fix_code", "msgs": [u("Sum of cubes from 1 to 20?"),
                                a_call("run_python", code="print(sum(x**3 for x in rng(1, 21)))"),
                                t('{"stdout": "", "stderr": "NameError: name \'rng\' is not defined", "exit_code": 1}')],
     "expect": [{"run_python"}], "args": {"run_python": {"code": ["range"]}}},
    {"id": "chain_days", "msgs": [u("How many days until Christmas?"), a_call("get_current_datetime"),
                                  t('{"datetime": "2027-03-14 09:12:00", "weekday": "Sunday", "timezone": "Europe/London"}')],
     "expect": [{"run_python"}, {"calculator"}]},
    {"id": "chain_fetch", "msgs": [u("Look up the James Webb telescope's latest discovery and read the top article."),
                                   a_call("web_search", query="James Webb telescope latest discovery"),
                                   t('{"query": "James Webb telescope latest discovery", "results": [{"title": "Webb spots '
                                     'water in a distant exoplanet atmosphere", "url": "https://science.nasa.gov/webb-water", '
                                     '"snippet": "NASA\'s Webb telescope detected water vapor..."}]}')],
     "expect": [{"fetch_url"}], "args": {"fetch_url": {"url": ["science.nasa.gov"]}}},
    # ---- final answers grounded in tool results
    {"id": "ans_calc", "msgs": [u("What's 4,215.5 + 306.25?"), a_call("calculator", expression="4215.5 + 306.25"),
                                t('{"expression": "4215.5 + 306.25", "result": 4521.75}')],
     "expect": None, "answer_contains": ["4,521.75", "4521.75"]},
    {"id": "ans_memory", "msgs": [u("What's my favorite color?"), a_call("recall_memory", query="favorite color"),
                                  t('{"query": "favorite color", "facts": ["User\'s favorite color is teal"]}')],
     "expect": None, "answer_contains": ["teal"]},
    {"id": "ans_empty_memory", "msgs": [u("What's my dog's name?"), a_call("recall_memory", query="dog pet name"),
                                        t('{"query": "dog pet name", "facts": []}')],
     "expect": None, "answer_contains": ["don't", "do not", "haven't", "no record", "not sure", "not saved", "no saved"]},
    {"id": "ans_cite", "msgs": [u("Latest Python release?"), a_call("web_search", query="latest Python release"),
                                t('{"query": "latest Python release", "results": [{"title": "Python Release Python 3.15.1", '
                                  '"url": "https://www.python.org/downloads/release/python-3151/", "snippet": "Python 3.15.1 is '
                                  'the newest major release of the Python programming language."}]}')],
     "expect": None, "answer_contains": ["3.15.1"]},
    {"id": "ans_weather_f", "msgs": [u("Temperature in Denver in Fahrenheit?"), a_call("get_weather", location="Denver"),
                                     t('{"location": "Denver, Colorado, United States", "current": {"temperature_c": 10.0, '
                                       '"feels_like_c": 8.0, "humidity_pct": 40, "wind_kmh": 12.0, "conditions": "clear sky"}, '
                                       '"forecast": []}')],
     "expect": None, "answer_contains": ["50"]},
    {"id": "ans_file_err", "msgs": [u("Open budget.xlsx"), a_call("read_file", path="budget.xlsx"),
                                    t('{"error": "FileNotFoundError: [Errno 2] No such file or directory: \'budget.xlsx\'"}')],
     "expect": [{"list_files"}, None]},
    {"id": "no_tool_after_save", "msgs": [u("My name is Ayesha."), a_call("save_memory", fact="User's name is Ayesha"),
                                          t('{"saved": "User\'s name is Ayesha", "total_facts": 1}'),
                                          {"role": "assistant", "content": "Nice to meet you, Ayesha! I'll remember that."},
                                          u("So what's my name?")],
     "expect": None, "answer_contains": ["Ayesha"]},
]
