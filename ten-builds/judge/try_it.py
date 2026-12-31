#!/usr/bin/env python3
"""Try the judge on code whose faults we know. Calls no model, costs $0, takes about 7 minutes.

    python3 try_it.py <a clone of the course repo at Part 8> <a .venv with the 5 packages> <a new scratch folder>

3 toys, 3 builds an outside check wrote against the judge, 1 that names its own folder by its full path, and 6 versions of our own code:
today's gateway, and one for each other fault, holding the lines that had it."""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
repo, venv, scratch = (Path(a).resolve() for a in sys.argv[1:4])
START = 'export OURS=%s PYTHONPATH="$PWD/%s:$PYTHONPATH" MODEL_TIMEOUT_S=%s\nexec .venv/bin/python -m uvicorn adapter:app --host 127.0.0.1 --port "$PORT" --log-level warning\n'
# The overnight change has case 6 too, when the block comes first: it returns the block and never counts the call still open.
# name: the commit gateway/ comes from, the change on top, the seconds the first model gets, the cases it has to fail, the cases that can't be judged
VERSIONS = {"today": ("HEAD", None, 2.0, "5", "46"), "case-2-the-wrong-key": ("HEAD", "key", 2.0, "25", "46"), "case-3-the-old-cache": ("HEAD", "cache", 2.0, "35", "46"),
            "case-4-the-overnight-change": ("dc50941", "examples/night-change.patch", 4.4, "46", "5"),
            "case-6-the-second-shift": ("dc50941", "shift/second/record/change.diff", 3.5, "6", "5")}


def git(*a, text=True):
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, text=text).stdout


scratch.mkdir(parents=True)
folders = {}
for toy, fails, unjudged in (("right", "", ""), ("right-async", "", ""), ("all-6-faults", "123456", ""), ("right-ledger-on-disk", "", ""),
                             ("right-on-disk", "", ""), ("soft", "5", "46"), ("right-ledger-on-disk", "", "")):
    again = (scratch / toy).exists()                          # the second time round: the same toy, with its folder's full path in the code
    folder = scratch / (toy + "-full-path" if again else toy)
    subprocess.run(["cp", "-R", str(HERE / "toys" / toy), str(folder)], check=True)
    if again:
        app = folder / "app.py"
        assert app.read_text().count('"costs.db"') == 1
        app.write_text(app.read_text().replace('"costs.db"', json.dumps(str(folder / "costs.db"), ensure_ascii=False)))
        (folder / "start.sh").write_text('cd "%s"\n' % folder + (folder / "start.sh").read_text())
    folders["toy-" + folder.name] = (folder, fails, unjudged)
for name, (commit, change, seconds, fails, unjudged) in VERSIONS.items():
    folder = scratch / name
    folder.mkdir()
    subprocess.run(["tar", "-x", "-C", str(folder)], input=git("archive", commit, "gateway", text=False), check=True)
    if change == "key":                                       # line 259 of gateway/app.py at commit 245015e, put back
        app = folder / "gateway/app.py"
        assert "cache.put((body.prompt, body.max_tokens, answering_model), completion.text)" in git("show", "245015e:gateway/app.py")
        assert app.read_text().count("cache.put(cache_key, completion.text)") == 1
        app.write_text(app.read_text().replace("cache.put(cache_key, completion.text)", "cache.put((body.prompt, body.max_tokens, answering_model), completion.text)"))
    elif change == "cache":
        (folder / "gateway/cache.py").write_text(git("show", "part-3:gateway/cache.py"))
    elif change:
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        subprocess.run(["git", "apply", str(repo / change)], cwd=folder, check=True)
    (folder / "start.sh").write_text(START % ("course", "", seconds))
    folders[name] = (folder, fails, unjudged)
one = scratch / "case-1-one-sentence"
subprocess.run(["cp", "-R", str(repo / "results/part1-one-sentence-gateway"), str(one)], check=True)
(one / "start.sh").write_text(START % ("one-sentence", "src", 2.0))
folders["case-1-one-sentence"] = (one, "1", "456")
for name, (folder, _, _) in folders.items():
    if not name.startswith("toy-"):
        (folder / "adapter.py").write_text((HERE / "our-gateway/adapter.py").read_text())
    (folder / ".venv").symlink_to(venv)


def judged(name):
    out = scratch / "results" / (name + ".json")
    said = subprocess.run([sys.executable, str(HERE / "judge.py"), str(folders[name][0]), str(out)], capture_output=True, text=True)
    return name, said.stdout + said.stderr, json.loads(out.read_text()) if out.exists() else None


wrong = 0
with ThreadPoolExecutor(2) as pool:                            # 2 at a time: 3 starve each other
    for name, said, result in pool.map(judged, folders):
        faults = "".join(n for n, c in result["cases"].items() if c["verdict"] == "FAULT") if result else "none judged"
        unjudged = "".join(n for n, c in result["cases"].items() if c["verdict"] == "NOT JUDGED") if result else "all"
        _, meant, open_ = folders[name]
        known = faults == meant and unjudged == open_
        wrong += not known
        print("== %s: faults found %s, known %s; not judged %s, expected %s: %s\n%s" % (
            name, faults or "none", meant or "none", unjudged or "none", open_ or "none", "as known" if known else "NOT AS KNOWN", said), flush=True)
print("%d of %d as known" % (len(folders) - wrong, len(folders)))
