# User acceptance test

For someone who has not seen the tool. About 25 minutes. A helper reads the task aloud and does not help with it.

| # | Task | Passes when | Automatic test |
|---|---|---|---|
| 1 | Find out which planning area has the most Business 1 land, and which has the most industrial land. | The user names Geylang and Western Islands, and can say why they differ | `test_the_first_place_of_a_ranking` (the two names) |
| 2 | How much residential land lies within 800 m of Novena station? | A figure in hectares, and the user can say that it is a straight line | `test_a_wrong_reading_can_be_changed` |
| 3 | Type "residential land in Novena". You meant the station, not the planning area. Put it right. | The field "Where" is changed without help | `test_a_wrong_reading_can_be_changed` |
| 4 | Ask what land in Bedok costs. | The user understands that the tool cannot know | `test_it_says_no_and_why` |
| 5 | Ask for "private hotel sites in Tampines". Would you use this answer? | The user notices that "private" was not used | `test_words_that_were_not_used_are_named` |
| 6 | Send a colleague the answer and the table. | Link and CSV both open | `test_the_evidence_and_the_table` |
| 7 | Print a page about Punggol. | One readable page | `test_the_brief_of_every_planning_area` |
| 8 | Do task 1 again on a phone. | Nothing runs off the screen | `test_a_phone` (other questions) |

After the tasks: What would you have done without this tool? What did you not trust? What was missing?

| Participant | Role | Tasks passed | Minutes | What went wrong |
|---|---|---|---|---|
| | | | | |

No one has taken this test yet. The automatic tests show that the page behaves; they cannot show that people understand it.
