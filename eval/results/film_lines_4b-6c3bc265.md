# Film lines through the app's engine, 4b-6c3bc265

Run at 2026-11-29 11:26 CET. `oneletter.engine.SuggestionEngine` built as the app builds it (config: greedy + 6 samples at 0.8 in one request, the fill, the app's budgets of 1.5 s per round and 2.0 s for alternatives), 5 runs per line, each with a fresh engine and an in-memory phrase store holding `store` sentences (the story so far). Raw rows: the .json of the same name.

| Line | Heard | Typed | Wanted | Wanted first | In three | First suggestion(s) | Stored sentences | Correction / buttons |
|---|---|---|---|---|---|---|---|---|
| L1-order | Good afternoon, are you ready to order? | w i t s o t d | what is the soup of the day | 5/5 | 5/5 | What is the soup of the day? | 0 |  |
| L1-stt-nopunct | good afternoon are you ready to order | w i t s o t d | what is the soup of the day | 4/5 | 4/5 | (none) / What is the soup of the day? | 0 |  |
| L2-size-buttons | Pumpkin and ginger. Small or large? | - | - | - | - | - | 1 | buttons: {"kind": "choice", "options": ["small", "large"]} |
| L3-drink-session | And what would you like to drink? | t c p | the coffee please | 4/5 | 4/5 | (none) / The coffee please. | 2 |  |
| L3-drink-empty | And what would you like to drink? | t c p | the coffee please | 5/5 | 5/5 | The coffee please. | 0 |  |
| L4-spoon-session | Here you go. Enjoy! | c i h a s | can i have a spoon | 0/5 | 0/5 | Can I have a sandwich? | 3 | 'spoon' first among alternatives 4/5; re-formed first 4/5; alternatives: some, so, see, soon, sorry, sleep / spoon, sugar, some, so, see, soon |
| L5-check-session | What else can I get you? | t c p | the check please | 5/5 | 5/5 | The check please. | 4 |  |
| L5-check-session-nopunct | what else can i get you | t c p | the check please | 5/5 | 5/5 | The check please. | 4 |  |
| L5-check-empty | What else can I get you? | t c p | the check please | 5/5 | 5/5 | The check please. | 0 |  |
| L6-pay-buttons | Sure. Cash or card? | - | - | - | - | - | 4 | buttons: {"kind": "choice", "options": ["cash", "card"]} |
| L7-bye-session | Thank you! Have a nice day. | y t | you too | 5/5 | 5/5 | You too. | 5 |  |
| L7-bye-comma | Thank you, have a nice day. | y t | you too | 5/5 | 5/5 | You too. | 5 |  |
| OWNER-stay | How long would you like to stay? | a c o h | a couple of hours | 0/5 | 5/5 | About century of happiness. | 0 |  |
| OWNER-leave | When do you want to leave? | i a h | in an hour | 0/5 | 0/5 | I am hungry. | 0 |  |
