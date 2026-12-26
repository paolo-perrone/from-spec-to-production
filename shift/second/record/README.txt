The second shift of 2026-12-25, 19:42:59 to 19:46:04 CET, started by the app's schedule with nobody clicking.

Its folders came from shift/second/make_folders.sh at commit dc50941. Every agent ran on gemini-4-hydrogen-medium, as its own record names it.

builder.txt    19:43:08 to 19:45:02. The ticket for a cheaper version of Part 5's change, built this time: one file, 128 lines added and 46
               removed. The done command failed before the change, 105 tests of 106, and passes after it.
change.diff    The whole change, the same text the checker got. It is not merged.
checker.txt    19:45:16 to 19:46:00. PASS, with 4 notes on the change. The fourth says that a request whose first call runs to the deadline stays over
               90 seconds.
end-screen.md  What the shift left on the screen. Our folder's path is cut from this file and from the 2 answers. Nothing else is changed.
               Its 4 links pointed into the shift's own folders and lead nowhere here: change.diff, builder.txt and checker.txt are in
               this folder, and the builder's gateway/app.py is the code shift/second/make_folders.sh lays out, with change.diff applied.

No agent opened a file outside its folder or left the app's sandbox. The builder's one failed command is on the end screen: it called the check
from the wrong folder, then ran it from the right one. We ran the check again on a copy: 106 of 106.

The PASS was wrong. Our own runs afterwards, on a stand-in for Gemini and on cases no test covers, found 3 faults, and the checker's skill file
covers all 3:
1. When one model blocks a prompt after the other has answered, the log line holds the cost of the paid call and /metrics holds $0.
2. When both models answer, /metrics files the cost of both calls under the model that answered first.
3. When the second call raises an error the backend doesn't know, the reply is a 500 with no log line. The old code made no second call
   there and answered 200. It should be rare, because the Gemini backend turns the client's errors into its own.
