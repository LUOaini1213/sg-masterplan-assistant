# Risk check

Along the four dimensions of IMDA's [Model AI Governance Framework for Agentic AI](https://www.imda.gov.sg/-/media/imda/files/about/emerging-tech-and-research/artificial-intelligence/mgf-for-agentic-ai.pdf)
(2026). The public page uses no AI model. Two other things do, both on a local machine: the option `--llm` of the command line, which is off unless
it is asked for, and the second reader, an experiment that no user can reach. The check is written for all of them.

| Dimension | What can go wrong | What is done | Left open |
|---|---|---|---|
| Assess and bound the risks | A made-up figure in a paper | The model never sees the data and never writes an answer. It fills in a form with fixed choices, and the data give the number | A wrong reading still gives a true figure for the wrong question |
| | Someone tries to change the plan or run code through the text | There is no way to write. The query is built from a list of allowed parts, and the database session in the tests is read-only | |
| Make people accountable | "The tool said so" | Every answer shows its reading, its SQL, its source and its limits; the person who uses the figure stays responsible for it | An agency would have to name an owner |
| Technical controls | Two readers make the same mistake | Five unseen question sets, each asked once, and each mistake kept in `results/`; two rounds of everyday questions; three reviews that tried to break it. The `--llm` reader got 14 of 20 on the held-out set, with wrong places and wrong land uses among its misses, so it is not the default. Tried, not in use: comparing rules and model. Where they agreed on 58 of 100 questions, all 58 were right; but the two share the lists of places and words, and the model's instructions were written after the mistakes of the rules on these questions were known | The unseen questions were written by a model, not by planners |
| | The model changes when it is updated | The model name is stored with every result; the settings are in the code. The page does not depend on it | |
| Help users to be responsible | Straight-line distance taken for a walk; the plan taken for what is built | The answer says which distance it used; both can be asked for; the evidence and the brief say what the plan does not show | Not tested with people |

**Personal data.** None. The question stays in the browser, unless it is sent before the page has finished loading; then the web host sees it in the address. The base map comes from OneMap, which sees the part of the map that is looked at.
