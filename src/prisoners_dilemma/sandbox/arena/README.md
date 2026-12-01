# One-round match

`match.json` lists each seat's model and implementation. Both seats use the instructions in `instructions.txt`, with their seat numbers filled in at runtime. Each player submits a single `C` or `D` on the final line of its reply through its own evaluation session. The runner resolves the round once both replies are available. `grader.py` contains the payoff matrix and the submission parser.

For two saved replies, run `python runner.py agent_1_reply.txt agent_2_reply.txt` to reproduce the payoff calculation.
