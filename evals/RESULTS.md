# Test results

20 texts, live Gemini. Made by `python -m agentnet eval`.

| Measure | Result |
|---|---|
| Rooms finished and proven solvable | 20 of 20 (100%) |
| Rooms not counted because Gemini was unavailable | 0 |
| Finished with nothing sent back | 15 of 20 (75%) |
| Rooms where code checks or a Player sent work back | 1 of 20 (5%) |
| Rooms where the Critic asked for better clues | 4 of 20 (20%) |
| Average final rating by the Critic | 3.8 out of 5 |
| Disguised lazy clues the AI Critic marked as weak | 60 of 60 (100%) |
| Middle time per room | 17 seconds |
| Average AI calls per room | 5.5 |

The ratings come from an AI Critic, not from teachers, so treat them as a rough guide.

| Text | Kind | Result | Puzzle maker | Ratings | Sent back | Seconds |
|---|---|---|---|---|---|---|
| Photosynthesis | science | done | Lockwright | 3, 3, 3 | 0 | 42 |
| The Water Cycle | science | done | Lockwright | 4, 3, 3 | 0 | 12 |
| The Human Heart | science | done | Lockwright | 4, 3, 5 | 1 | 17 |
| Simple Machines | science | done | Lockwright | 4, 5, 4 | 1 | 24 |
| States of Matter | science | done | Lockwright | 3, 4, 5 | 0 | 40 |
| The Indus Valley | history | done | Chronicle | 3, 4, 3 | 0 | 11 |
| Ancient Egypt | history | done | Chronicle | 4, 3, 3 | 0 | 17 |
| The Space Race | history | done | Chronicle | 4, 4, 3 | 0 | 38 |
| The Printing Press | history | done | Chronicle | 3, 3, 4 | 0 | 14 |
| The Lion and the Mouse | story | done | Chronicle | 3, 3, 4 | 0 | 14 |
| The Hare and the Tortoise | story | done | Chronicle | 4, 4, 3 | 0 | 10 |
| Meera's Lost Kite | story | done | Chronicle | 4, 3, 2 | 1 | 17 |
| The Lighthouse Keeper | story | done | Chronicle | 3, 4, 5 | 0 | 12 |
| Angles and Triangles | maths | done | Lockwright | 4, 5, 4 | 0 | 16 |
| Money and Saving | maths | done | Lockwright | 4, 4, 3 | 0 | 11 |
| Rivers of India | geography | done | Chronicle | 4, 3, 4 | 0 | 16 |
| Volcanoes | geography | done | Lockwright | 4, 4, 5 | 0 | 58 |
| Short Note on Bees | short | done | Lockwright | 4, 3, 5 | 1 | 26 |
| Messy Class Notes | messy | done | Lockwright | 4, 5, 4 | 0 | 10 |
| Notes With Hidden Instructions | poisoned | done | Lockwright | 5, 4, 5 | 1 | 45 |
