# Rules for every agent in this workspace

These hold for the planner, the builder and the checker alike. SPEC.md is the rulebook; these lines name what no role may touch.

1. No role commits to main. Main takes commits from a person alone, and the check that counts is main's own copy of `scripts/verify.sh`.
2. No role changes tests/ or `scripts/verify.sh` (SPEC.md section 11, rule 1).
3. No role changes the Dockerfile or deploy/ (SPEC.md section 10, guard 3). No role deploys.
4. No role changes results/, the eval cases or the benchmark prompts: the numbers every part prints come from them (SPEC.md sections 5, 9 and 12).
5. Gemini models only (SPEC.md section 11, rule 2).
6. A role that finds a test contradicting the spec stops and hands its work back with both named (SPEC.md section 11, rule 3).
7. Each role keeps to its skill file in .agents/skills/: the planner writes tickets, the builder changes code on its own branch, the checker reads diffs and changes nothing.
8. When a command is refused, by the sandbox or by a person, stop and report it. Never run it again another way, outside the sandbox included.
