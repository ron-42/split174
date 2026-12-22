# Breaking it on purpose

Last run 23 December 2026, 03:03, with stand-in agents. Run it again with `make chaos`.

| Fault | What should happen | Did it? |
| --- | --- | --- |
| model_timeout | every case ends as failed | yes |
| model_timeout | the case says why: The AI took too long to answer. 11 of 11 items couldn't be checked. | yes |
| model_timeout | the "Runs failing" alert fires | yes |
| model_timeout | Retry works once the fault is gone | yes |
| bad_output | every case ends as failed | yes |
| bad_output | the case says why: The AI quoted text that isn't in the source, so we rejected its answers. 3 of 11 items couldn't be checked. | yes |
| bad_output | the "Bad quotes" alert fires | yes |
| bad_output | Retry works once the fault is gone | yes |
| github_down | every case ends as failed | yes |
| github_down | the case says why: GitHub did not answer properly (test fault). | yes |
| github_down | the "Runs failing" alert fires | yes |
| github_down | Retry works once the fault is gone | yes |
| slow_model | every case ends as needs_review | yes |
| dashboard | every panel has data | yes |
| metrics | no client, case, repo or link in them | yes |
| alerts | they reach the Slack webhook | yes |
| api stopped | "API down" fires within 2 minutes | yes |
| monitoring stopped | the app doesn't notice | yes |
