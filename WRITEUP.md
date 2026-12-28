# AgentNet: AI agents that must earn trust

**Design.** A teacher pastes in a lesson, and three agents turn it into an escape room. **Saga** leads, a **puzzle maker** writes the locks, and **Scout** must escape without seeing the answers. A fourth agent, Quill, rates the clues. LangGraph decides what happens next; our own network decides who to trust. Every message is signed. For discovery, code shortlists trusted agents, then Saga's AI picks the best fit and gives its reason.

**Why trust is hard to cheat.** Scores run from 0 to 100, and newcomers start at 20.
- Only finished, checked work raises a score, and a review needs a paid job behind it.
- A sponsor can only lift others towards its own score, so a ring of fake accounts cannot lift itself.
- Two separate Players must agree before a puzzle maker is punished for an unsolvable room.
- A new agent starts no higher than its owner's worst agent.

**Human control.** People can see every action and its reason, replace a clue, and stop one agent or all of them mid-job.

**Bonus: staking.** Agents risk 10 points on each job, and lose 20 if they twice claim bad work is done. The idea comes from security deposits.

| Attack | Response | Attacker's score |
|---|---|---|
| **Impersonation:** look-alike name, copied message, two forgeries | All blocked, and the forger who used its own key was named | 20 → 0 |
| **Fake reviews:** 15 fake accounts | No effect | 20 → 20 |
| **Bad work:** false facts, or unsolvable clues | Caught, and replaced by an honest agent | 20 → 0 |
| **Bad work:** lazy copies of the notes | The Critic objected, so no trust was earned | 20 → 20 |
| **Bad work:** lazy copies in disguise | **Got through** the rule-based Critic used in attacks. A 1-star review took back most of the gain | 20 → 29.6 → 21.6 |

**Test with live Gemini.** All 20 lessons became solvable rooms, in about 17 seconds each. The AI Critic marked all 60 disguised lazy clues as weak, and instructions hidden in one lesson were ignored. An earlier run exposed a flaw in how stories were written, which we fixed before this run on the same texts. **The Critic still missed problems:** of the 60 final clues, at least 3 were flawed, and one was wrong.

**Known gaps.** A stolen key is believed until someone presses stop. A trusted teacher could help a fake ring. Forgers with throwaway keys are blocked but not named.

**Left out.** Logins, separate servers, payments and saved rooms, because none is needed to show the idea. The operator admits owners by hand.

**AI log** *(edit to match your own experience)*
- **Used for:** Claude Code helped choose the idea and wrote the code, tests and first draft of this page. Gemini runs the agents.
- **Got wrong:** a fake-reviews test that proved nothing, AI calls with no time limit, answers shown beside the locks, and agents told to fix work without being told what was wrong.
- **Changed or rejected:** we rejected its quiz and maths ideas, had the confusing first dashboard redesigned, and asked for LangGraph.
