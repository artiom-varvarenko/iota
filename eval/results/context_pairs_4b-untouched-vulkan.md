# Same letters, different question: 4b-untouched-vulkan

| pairs | both right | one right | neither | sentences right |
|---|---|---|---|---|
| 30 | 2 | 7 | 21 | 11 of 60 |

Wanted sentences in the training answers: 0 of 60 exactly, 22 within one word.

- `t b b`: Which shoes are you wearing tonight? -> 'they both black' (want 'the black boots'); Which dog is yours? -> 'that big black' (want 'the brown beagle')
- `a t s`: Where should we meet? -> 'at the station' (right); When does the film start? -> 'at ts starts' (want 'at ten sharp')
- `t s f`: Which room is the meeting in? -> 'the staff first' (want 'the second floor'); Which ticket do you want? -> 'this staff first' (want 'the single fare')
- `m m`: Who called you this morning? -> 'my mom' (want 'my mother'); What are you looking for? -> 'mmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmm' (want 'my medicine')
- `a n w`: What did you get for your birthday? -> 'a new watch' (right); What's wrong with the bike? -> 'a new wheel' (want 'a noisy wheel')
- `s s`: How is your back today? -> 'so so' (want 'still sore'); Is the shop open yet? -> 'so sorry' (want 'still shut')
- `y i h`: Should I open the window? -> 'yes i have' (want "yes it's hot"); Have you seen the new hospital? -> 'yes i have' (want "yes it's huge")
- `t f s`: What do you want for dessert? -> 't f s' (want 'the fruit salad'); What will you wear to the wedding? -> 't f s' (want 'the floral skirt')
- `o t t`: Where are my glasses? -> 'oh thank that' (want 'on the table'); How is the bus running? -> "oh that's too" (want 'on time today')
- `a g o w`: What did they give you? -> 'a good one was' (want 'a gift of wine'); What would you like to drink? -> 'a glass of water' (right)
- `m b t`: Do you need anything else? -> "maybe but that's" (want 'more blankets thanks'); How is your cough? -> 'my bad to' (want 'much better thanks')
- `i t k`: Where is the dog? -> 'i think k' (want 'in the kennel'); Where did you leave the keys? -> 'i think keys' (want 'in the kitchen')
- `g t t b`: What do you want to do this weekend? -> 'go to the beach' (right); Where are the kids? -> 'go to the back' (want 'gone to the bakery')
- `m l`: Do you want to come with us? -> 'm l' (want 'maybe later'); Where did you put the map? -> 'm l' (want 'my locker')
- `h s n`: How is the baby? -> "he's so nice" (want 'he sleeps now'); What does your brother think? -> 'he said no' (want 'he says nothing')
- `s e p`: What would you like for breakfast? -> 'seeped eggs please' (want 'scrambled eggs please'); What can I get you from the shop? -> 'seeped etsys pee' (want 'some eggs please')
- `n y`: Is there anything to eat? -> 'no you' (want 'nothing yet'); Did you hear back from the bank? -> 'no you' (want 'not yet')
- `c a w`: What's the weather like? -> "can't a w" (want 'cold and windy'); How is your coffee? -> "can't answer well" (want 'cold and weak')
- `a s t`: Where are you from? -> 'asstamsterdamornewyorkorlondonorparisorberlinorlondonsouthafricaorcanadaoraustraliaorjapanorchinaorindiaor' (want 'a small town'); What did you buy? -> 'a set t' (want 'a summer top')
- `t w`: When do you get the results? -> 'tomorrow week' (want 'this wednesday'); How long will you stay? -> 'two weeks' (right)
- `c c`: What are you cooking tonight? -> "can't cook" (want 'chicken curry'); What would you like with your cheese? -> "can't cheese" (want 'crackers crisps')
- `m s`: What do you need help with? -> 'm s' (want 'my shoes'); What did the doctor check? -> 'my stomach' (want 'my sugar')
- `s w`: Where shall we go on holiday? -> 'shall we' (want 'somewhere warm'); What do you want to drink? -> 'sugar water' (want 'something warm')
- `a t b`: Where do you work? -> 'at the bank' (right); Where is the cat? -> 'at the back' (right)
- `i f o`: What happened to your knee? -> 'i fell off' (want 'i fell over'); How do you know about the wedding? -> 'i forgot of' (want 'i found out')
- `s a b`: What's for lunch? -> 'sauce and bread' (want 'soup and bread'); What did you buy at the bakery? -> 'saw a bag' (want 'scones and buns')
- `a s`: When does the shop close? -> 'at six' (right); Where should I sit? -> 'a seat' (want 'any seat')
- `m p`: Who is coming to dinner? -> 'my parents' (right); What is in your pocket? -> 'my phone' (right)
- `c s`: What do you need from the chemist? -> 'can see' (want 'cough syrup'); What did you have for lunch? -> "can't see" (want 'cheese sandwich')
- `s i f`: How is your mum? -> 'she is fine' (right); Is your daughter coming? -> 'she is fine' (want 'she is flying')

Command: python eval/context_check.py --lora-scale 0 --label 4b-untouched-vulkan --train <training upload.jsonl>
