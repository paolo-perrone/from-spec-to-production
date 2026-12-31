import os
if "JUDGE_SLOW" in os.environ:
    exec(compile(open(os.environ["JUDGE_SLOW"]).read(), os.environ["JUDGE_SLOW"], "exec"), {"__name__": "judge_slow"})
