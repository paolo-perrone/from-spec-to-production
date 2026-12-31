# 120 failures other people published, and how many are one of our 5 moments

Do the 5 moments of [Part 8's issue](../docs/six-bad-moments.md#the-issues-5-moments-and-our-6) show up outside our own code? On 2026-12-30 we drew 120 public failures at random and had each one sorted: one of the 5, none of them, or can't tell.

**25 of the 120 are one of the 5: 18 of 60 outages and 7 of 60 bugs.** So the 5 moments are a part of what goes wrong, and not most of it.

| Main cause | 60 outages | 60 bugs in AI apps | All 120 |
|---|---|---|---|
| It stops halfway | 1 | 3 | 4 |
| It answers late, and you ask again | 8 | 1 | 9 |
| The caller leaves | 0 | 0 | 0 |
| You pay, and no log says so | 1 | 1 | 2 |
| Every test passes, and the next start fails | 8 | 2 | 10 |
| **One of the 5** | **18** | **7** | **25** |
| None of the 5 | 39 | 50 | 89 |
| Can't tell | 3 | 3 | 6 |

Among the outages, a late answer and a failed start are 16 of the 18, and the other 3 moments are 2. To count it again from the top folder, for $0:

```
python3 -c "import collections, csv; [print(n, *k, sep=' | ') for k, n in sorted(collections.Counter((r['list'], r['main moment']) for r in csv.DictReader(open('failures-count/cases.csv', encoding='utf-8'))).items())]"
```

## How it was done

- **The 2 lists.** Outages: 60 of the 240 entries in [Dan Luu's list of postmortems](https://github.com/danluu/post-mortems). Bugs: 60 closed bug reports of 2026, 12 from each of 5 open-source AI apps: Open WebUI, Dify, LangChain, LiteLLM and LlamaIndex.
- **The draw.** [draw.py](draw.py) picked them with the random seed 20261230. Nobody picked a case by hand, and none was replaced.
- **The rules came first.** [rules.txt](rules.txt) says what makes a case one of the 5. It was written before the draw, and [sealed.txt](sealed.txt) has its hash and the time. That it came first is our word.
- **Agents did the sorting.** 2 of them read each case without seeing the other's answer. They agreed on 114 of 120, 55 of the outages and 59 of the bugs. A third settled the other 6. No person sorted the cases again.
- **[cases.csv](cases.csv) has all 120,** a row each: the public link, what each agent said, and what failed in a sentence an agent wrote.

## How far to trust it

- **Several are close calls,** most of all under "the next start fails". In A44, a routing change passed its checks and took 19 data centers down once it was live. One agent called that a failed start and the other none of the 5. Sort them your way and the counts move.
- **9 of the 60 outage pages didn't open,** or held too little text. Those were judged on what the list itself says of them.
- **What we think it means:** a late answer and a failed start are loud. The site goes down, and somebody writes it up. A half answer, a caller who left and a cost that isn't logged raise no error, so maybe nobody notices them. The count can't tell rare from unnoticed.
- **What it can't show:** how often any of these happens. People publish what they choose to. It also can't show that these 5 are the right list for your system.

## Draw it again

[draw.py](draw.py) reads one file that isn't here, because it is another project's text: the list's README, as it was on 2026-12-30. This saves it under the name the script looks for:

```
curl -sL https://raw.githubusercontent.com/danluu/post-mortems/630562e55281ff28961704e8042a7dc9569a96e7/README.md -o failures-count/post-mortems-readme-2026-12-30.md
```

Its SHA-1 is `d946c852aa36e40e0aac05cedf3e633c12e41856`. Then `python3 failures-count/draw.py` needs `curl` and GitHub's `gh`, signed in. It writes each case's page to `failures-count/cases/`, which we left out for the same reason. The outages come out the same. The bugs can differ,
because the script asks GitHub for today's closed reports: there were 5,173 on the day of the draw.
