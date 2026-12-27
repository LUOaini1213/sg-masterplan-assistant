# Ask the Plan: product brief

**Problem.** A planner, a policy officer or an architect who wants to know "how much residential land in this
area is far from a station" needs GIS software and someone who can use it. Asking a chatbot is quicker, but the
number may be made up. URA tried GPT-4 on planning questions in 2023 and found that it was
[not yet a good source of information on the Master Plan](https://www.ura.gov.sg/news/articles/ai-gpt4-abilities-planning/).

**Idea.** Let words choose the query and let the plan data give the number. Show how the question was read, so
that the person can correct it, and say no when the data cannot answer.

**A first finding.** Circles of 800 m around the station exits cover 69% of the land for homes. Along streets and paths, only 46%
is within 800 m. About 3,300 ha look near on the map and are not. In Tanglin the share falls from 81% to 35%. Walks follow OpenStreetMap: missing covered
walkways make the true walk shorter, missing fences and gates make it longer.

**Users, assumed and not yet interviewed**

| Who | Wants | Has now |
|---|---|---|
| Policy officer, no GIS | One figure for a paper, with its source | Asks a colleague, waits |
| Planner | A first look at an area before the real study | GIS desktop software |
| Architect or consultant | Zoning around a site | URA SPACE, one parcel at a time |

**What it does**

| Must | Status |
|---|---|
| Answer in one sentence, with a map and a table | Done |
| Show the reading as fields that can be changed | Done |
| Refuse with a reason; name every word that was not used | Done |
| Show the query in SQL and the source of the data | Done |
| Work on a phone, without a login or an installation | Done |
| One page about a planning area, to print | Done |
| Walking distance as well as a straight line | Done |
| Compare two editions of the plan | Not yet |

**What it does not do.** Prices, homes, people, future changes, and what stands on the land today.

**How I would know that it works**

| Measure | Target | Now |
|---|---|---|
| Unseen questions answered rightly at the first try | 85% | 112 of 140 (80%), four sets |
| Questions it should refuse and does | 95% | 42 of 46 (91%) |
| A wrong answer comes with a warning | 100% | 8 of 8 on the last set; a review then found dozens of others without one, and the parser was rewritten |
| A wrong reading noticed by the user | 90% | Not measured: needs people |
| Time to a figure, against GIS software | Half | Not measured: needs people |

**First test with people.** Five officers, the eight tasks of the script each. In two of them (3 and 5) the tool needs their attention. Watch
whether they notice, and whether they can put it right without help. Script: [uat.md](uat.md).

**Risks.** See [ai-check.md](ai-check.md).
