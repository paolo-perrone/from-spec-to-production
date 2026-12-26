The shift of 2026-12-25, 17:22:44 to 17:26:02 CET, started by the app's schedule with nobody clicking.

Its folders came from shift/make_folders.sh at commit 4b015ce. Every agent ran on gemini-4-hydrogen-medium, as its own record names it.

planner.txt    17:22:53 to 17:23:24. A ticket for the failed requests, 62 of 661. The planner had not passed its test, so nobody works from it.
builder-1.txt  17:23:29 to 17:24:26. The failed requests, handed back with no file changed.
builder-2.txt  17:24:30 to 17:25:49. The cheaper change, handed back with no file changed.
end-screen.md  What the shift left on the screen. Only the links are shortened: they held a path on our Mac.

There is no diff and no checker's verdict, because neither builder changed a file. The checker never ran on this shift.
The 3 answers are the agents' own, word for word. No agent opened a file outside its folder, and each builder ran scripts/verify.sh once.
The end screen says no command failed. Builder 2's record holds 2 that did: rg, which this Mac does not have, and a short Python script with
an error in it. It went on with grep and a corrected script.
The corrected script found 0 rows, as 2 queries before it had, so builder 2 never saw a slow request. Its answer doesn't say so. The 661 log
lines its ticket names were in the planner's folder and in neither builder's: that fault is ours.
