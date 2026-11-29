# Same letters, different question: 4b-tuned-vulkan

| pairs | both right | one right | neither | sentences right |
|---|---|---|---|---|
| 30 | 4 | 18 | 8 | 26 of 60 |

Wanted sentences in the training answers: 0 of 60 exactly, 22 within one word.

- `t b b`: Which shoes are you wearing tonight? -> 'the brown boots' (want 'the black boots'); Which dog is yours? -> 'the big brown' (want 'the brown beagle')
- `a t s`: Where should we meet? -> 'at the station' (right); When does the film start? -> 'at the studio' (want 'at ten sharp')
- `t s f`: Which room is the meeting in? -> 'the staff floor' (want 'the second floor'); Which ticket do you want? -> 'the sports fan' (want 'the single fare')
- `m m`: Who called you this morning? -> 'my mother' (right); What are you looking for? -> 'my medicine' (right)
- `a n w`: What did you get for your birthday? -> 'a new wallet' (want 'a new watch'); What's wrong with the bike? -> 'a noisy wheel' (right)
- `s s`: How is your back today? -> 'still sore' (right); Is the shop open yet? -> 'still shut' (right)
- `y i h`: Should I open the window? -> "yes i'm hot" (want "yes it's hot"); Have you seen the new hospital? -> "yes it's huge" (right)
- `t f s`: What do you want for dessert? -> 'the fruit salad' (right); What will you wear to the wedding? -> 'the formal suit' (want 'the floral skirt')
- `o t t`: Where are my glasses? -> 'on the table' (right); How is the bus running? -> 'only to town' (want 'on time today')
- `a g o w`: What did they give you? -> 'a glass of water' (want 'a gift of wine'); What would you like to drink? -> 'a glass of water' (right)
- `m b t`: Do you need anything else? -> 'maybe but thanks' (want 'more blankets thanks'); How is your cough? -> 'much better today' (want 'much better thanks')
- `i t k`: Where is the dog? -> 'i think kitchen' (want 'in the kennel'); Where did you leave the keys? -> 'i think kitchen' (want 'in the kitchen')
- `g t t b`: What do you want to do this weekend? -> 'go to the beach' (right); Where are the kids? -> 'go to the bathroom' (want 'gone to the bakery')
- `m l`: Do you want to come with us? -> 'maybe later' (right); Where did you put the map? -> 'my laptop' (want 'my locker')
- `h s n`: How is the baby? -> 'he sleeps now' (right); What does your brother think? -> 'he says nothing' (right)
- `s e p`: What would you like for breakfast? -> 'some eggs please' (want 'scrambled eggs please'); What can I get you from the shop? -> 'some extra painkillers' (want 'some eggs please')
- `n y`: Is there anything to eat? -> 'no yet' (want 'nothing yet'); Did you hear back from the bank? -> 'not yet' (right)
- `c a w`: What's the weather like? -> 'cloudy and windy' (want 'cold and windy'); How is your coffee? -> 'coffee always wonderful' (want 'cold and weak')
- `a s t`: Where are you from? -> 'a small town' (right); What did you buy? -> 'a small tomato' (want 'a summer top')
- `t w`: When do you get the results? -> "they're wednesday" (want 'this wednesday'); How long will you stay? -> 'two weeks' (right)
- `c c`: What are you cooking tonight? -> 'chicken curry' (right); What would you like with your cheese? -> 'cherry cheese' (want 'crackers crisps')
- `m s`: What do you need help with? -> 'my shoes' (right); What did the doctor check? -> 'my skin' (want 'my sugar')
- `s w`: Where shall we go on holiday? -> 'somewhere warm' (right); What do you want to drink? -> 'some water' (want 'something warm')
- `a t b`: Where do you work? -> 'at the bank' (right); Where is the cat? -> 'around the bed' (want 'at the back')
- `i f o`: What happened to your knee? -> 'it fell off' (want 'i fell over'); How do you know about the wedding? -> 'i found out' (right)
- `s a b`: What's for lunch? -> 'soup and bread' (right); What did you buy at the bakery? -> 'some almond bread' (want 'scones and buns')
- `a s`: When does the shop close? -> 'at seven' (want 'at six'); Where should I sit? -> 'anywhere safe' (want 'any seat')
- `m p`: Who is coming to dinner? -> 'my parents' (right); What is in your pocket? -> 'my phone' (right)
- `c s`: What do you need from the chemist? -> 'check supplies' (want 'cough syrup'); What did you have for lunch? -> 'chicken soup' (want 'cheese sandwich')
- `s i f`: How is your mum? -> 'she is fine' (right); Is your daughter coming? -> 'she is fine' (want 'she is flying')

Command: python eval/context_check.py --label 4b-tuned-vulkan --train <training upload.jsonl>
