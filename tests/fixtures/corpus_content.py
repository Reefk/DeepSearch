"""Content of the synthetic English test corpus (``tests/fixtures/corpus/en/``).

Everything here was written from scratch for DeepSearch, so there are no licensing issues.
Topics are distinct, so a paraphrase query has one clearly right answer, with a few deliberate
near-neighbours (two coffee documents, two cycling documents, two budgets, three "learning"
documents) so that ranking is actually tested.

Files live in folders (``work/``, ``study/``, ``home/``, ``personal/``, ``travel/``, ``tech/``,
``community/``) like a real person's files: a file's first chunk carries its folder names.

Edit the content here, then regenerate the files:

    uv run python tests/fixtures/generate_corpus.py
"""

from dataclasses import dataclass

Table = list[list[str]]
"""A table: the first row is the header."""


@dataclass(frozen=True)
class TextDoc:
    """A TXT or MD file, written verbatim."""

    name: str
    """Path under ``corpus/en/``, with forward slashes."""
    text: str
    encoding: str = "utf-8"
    """``utf-8-sig`` adds a BOM; ``cp1252`` is a legacy Windows encoding."""


@dataclass(frozen=True)
class DocxDoc:
    """A Word document: a title, then paragraphs and tables in order."""

    name: str
    title: str
    blocks: list[str | Table]


@dataclass(frozen=True)
class PdfDoc:
    """A PDF: a title on page 1, then the paragraphs of each page."""

    name: str
    title: str
    pages: list[list[str]]
    reversed_hebrew: bool = False
    """Draw Hebrew in reading order, left to right, so it shows and extracts reversed."""


# ----------------------------------------------------------------------------- TXT

MEETING_NOTES = """Q3 Planning Meeting - Notes
Date: 2025-07-02
Attendees: Dana, Marcus, Priya, Tom

1. Roadmap review
Marcus walked through the Q3 roadmap. The mobile app redesign slips from August to September because the design system is not finished. Everyone agreed to keep the web checkout project on schedule.

2. Hiring
Priya has two open backend positions. Interviews start next week; the target is to have offers out by July 25.

3. Budget
Tom reported that cloud spending was 18 percent over plan in Q2, mostly from idle staging servers. He will turn off the staging environments outside working hours.

Action items
- Marcus: share the updated roadmap by Friday.
- Priya: book interview panels for the backend roles.
- Tom: schedule automatic shutdown of the staging servers (ticket OPS-2291).
- Dana: send these notes to the wider team.
"""

SOURDOUGH = """Simple Sourdough Bread

Makes one loaf. Plan for about 24 hours from start to finish, most of it waiting.

Ingredients
500 g bread flour
375 g water (75 percent hydration)
100 g active sourdough starter
10 g salt

Method
1. Mix the flour and 350 g of the water until no dry flour remains. Rest for 45 minutes. This rest is called the autolyse.
2. Add the starter, the salt and the remaining 25 g of water. Squeeze the dough with wet hands until everything is combined.
3. Bulk fermentation: leave the dough at room temperature for 4 to 5 hours. Every 30 minutes for the first 2 hours, do a set of stretch and folds.
4. Shape the dough into a tight ball and place it seam side up in a floured basket.
5. Cover and refrigerate overnight, 12 to 16 hours. The cold slows the yeast and develops a more sour flavor.
6. Preheat the oven to 250 C with a Dutch oven inside. Bake covered for 20 minutes, then uncovered at 230 C for another 25 minutes, until the crust is deep brown.
7. Let the loaf cool for at least one hour before cutting it.
"""

BIKE_MAINTENANCE = """Monthly Bike Maintenance Checklist

Tires
Check the pressure before every ride. Road tires: 80 to 100 psi. Hybrid tires: 50 to 70 psi. Look for cuts or glass stuck in the tread.

Chain
Wipe the chain with a rag, then apply one drop of lubricant to each link while turning the pedals backwards. Wipe off the excess after a minute; extra oil only attracts dirt. Measure chain wear with a chain checker and replace the chain at 0.5 percent stretch on 11 and 12 speed drivetrains, or at 0.75 percent on older ones.

Brakes
Squeeze both levers. They should feel firm and never touch the handlebar. Rim brake pads with worn-out grooves must be replaced. On disc brakes, check that the pads are thicker than 1.5 mm.

Bolts
Check that the stem, handlebar and seat post bolts are tight. Use a torque wrench on carbon parts; the usual limit is 5 Nm.
"""

CAFE_REVIEW = """Review: Le Petit Café, Rue des Lilas

We stopped at Le Petit Café on a rainy Sunday morning. The room is small, eight tables, with old posters on the walls and a counter full of pastries.

The café au lait was excellent: strong coffee and hot milk, served in a wide bowl the way it is done in Lyon. The croissants were flaky and clearly baked that morning. My friend ordered the crème brûlée, which had a perfect thin crust of caramel.

Service was friendly if a little slow; the owner seemed to be the only waiter. Prices are fair: about 4.50 euros for a coffee and 3 euros for a croissant.

My naïve expectation was a tourist trap, but this is a real neighborhood place. Four stars out of five. Cash only, closed on Mondays.
"""

INCIDENT_REPORT = """Incident Report INC-4471

Summary
On 2025-03-14 between 09:12 and 09:47 UTC, about 30 percent of requests to the public API returned HTTP 502 errors. Customers in the EU region were affected the most.

Timeline (UTC)
09:12 Error rate alert fires for api-gateway.
09:18 The on-call engineer confirms that two of five load balancer targets are failing health checks.
09:25 The failing targets are traced to a configuration push that lowered the connection pool size from 200 to 20.
09:41 The configuration change is rolled back.
09:47 The error rate returns to normal.

Root cause
A typo in the configuration file for release 2.18.3 set max_connections to 20 instead of 200. It was not caught because the staging environment receives too little traffic to exhaust a pool of 20 connections.

Follow-up actions
- Add a validation rule that rejects connection pool sizes below 50 (owner: platform team).
- Run a load test in staging before every configuration release.
- Show the pool size on the deployment dashboard.
"""

ICELAND_PACKING = """Packing List - Iceland Road Trip, 10 days in September

Clothes
- Waterproof jacket and rain pants
- Two warm fleece layers
- Thermal base layers
- Wool hat, gloves and a buff
- Hiking boots, already broken in
- Swimsuit for the hot springs

Gear
- Headlamp (it gets dark around 8 pm in late September)
- Power bank and a car charger
- Reusable water bottle; the tap water is excellent everywhere
- Paper map as a backup, since mobile coverage is weak in the highlands

Documents
- Passport
- Driving licence and the rental confirmation (booking RX-55812)
- Travel insurance details

Reminder: check road.is every morning for closed roads and wind warnings before driving.
"""

MEETING_NOTES_Q4 = """Q4 Planning Meeting - Notes
Date: 2025-10-06
Attendees: Dana, Marcus, Priya, Tom

1. Mobile app
Marcus reported that the redesigned mobile app launched on 22 September. The rollout went smoothly, but the support inbox and the issue tracker have filled up: there are 140 open bug reports, most of them minor layout problems on older phones. The team agreed that the backlog needs an owner before any new features are planned.

2. Release calendar
Dana confirmed the code freeze: no feature merges from 15 December to 5 January. Only security fixes and critical bug fixes may be released during that window. Teams should plan their year-end work so that nothing risky is left for the last week.

3. Hiring
Priya explained that there is a hiring freeze until Q1. The single exception is one backend role, because the payments service has only two maintainers. She will keep that job post open and pause the other open positions.

4. Budget
Tom reported that after the staging shutdown the cloud bill is back within 2 percent of plan. The automatic shutdown of the staging servers outside working hours now saves money every month, and he will review the numbers again in December.

Action items
- Marcus: triage the bug backlog and group the 140 reports by severity (ticket OPS-2310).
- Priya: finalize the job description for the one backend role.
- Tom: send the December cloud cost review.
- Dana: publish the code freeze dates to the wider team.
"""

ONE_ON_ONE_PRIYA = """One-on-one notes: Priya and Dana
Date: 2025-08-14

Priya said she wants to lead the backend team within a year, and asked what she should work on to get there. Dana suggested that Priya takes over the onboarding of new hires, because it shows that she can teach and organize people at the same time. Agreed: Priya will run the new-hire onboarding from the next intake onward.

Training: a budget of 1,200 GBP for a Kubernetes certification course was approved. Priya will choose a course provider and book it before the end of the quarter.

Dana will also ask the platform team whether Priya can shadow one on-call week, so that she sees how incidents are handled from the inside.

Next 1:1 in four weeks.
"""

RECEIPT_CHAIRS = """Oakline Office Supply - Receipt

Order: ORD-55812
Date: 2025-02-18
Delivery: Manchester office, ground floor

Items
4 x Ergonomic office chair, model Lumbar Pro - 299.00 EUR each - 1,196.00 EUR

Subtotal: 1,196.00 EUR
Delivery: free
Total paid: 1,196.00 EUR
Payment method: card

Warranty: 5-year warranty on the gas lift of each chair. Keep this receipt as proof of purchase. Returns are accepted within 30 days if the chairs are unused and still in their original boxes.

Thank you for shopping with Oakline Office Supply.
"""

INCIDENT_4502 = """Incident INC-4502 - Post-incident summary

What happened
On 3 June 2025 the primary database stopped accepting writes. The outage lasted from 04:40 to 05:15 UTC, 35 minutes in total. During that time the application could still read data, but every attempt to save an order, a profile change or a new account failed, and users saw an error page when they tried to check out.

Cause
The disk of the primary database server was full. Log rotation had been misconfigured after an operating system upgrade a few weeks earlier, so old log files were never compressed or deleted. The logs grew to 380 GB and used up all of the remaining space.

How it was found
A customer support agent noticed a spike in failed checkouts at 04:46 and paged the on-call engineer. The engineer saw a "no space left on device" message in the database log at 04:52.

Fix
Old logs were archived to cheap storage and removed, which freed more than 300 GB. The log rotation rules were restored and tested. Writes resumed at 05:15 after the database had been checked for corruption.

Prevention
- A disk alert at 80 percent usage was added for all database servers.
- The OS upgrade checklist now has a step to verify the log rotation configuration.
- The on-call runbook has a new section on full disks.
"""

REMOTE_WORK_REQUEST = """Subject: Request to work remotely from Lisbon

Hi Sara,

I would like to ask whether I can work remotely from Lisbon for six weeks, from 2 June to 11 July 2025. For personal reasons I want to spend a longer period there, and I would rather not take all of it as holiday.

I would keep UK working hours, so my day would be the same as now, and I would stay available on chat and video calls. I would also keep joining the Tuesday team meeting, and I would be online for any release or on-call duty that falls in that period. My current projects are on track, and I will hand over the office-only tasks before I leave.

Could we talk about it in our next one-to-one? I am happy to adjust the dates if needed.

Thanks,
Alex Morgan
"""

BANANA_BREAD = """Banana Bread

Makes one loaf (about 10 slices). Active time 15 minutes, baking time 60 minutes.

Ingredients
3 ripe bananas
250 g plain flour
100 g butter, melted and slightly cooled
150 g brown sugar
2 eggs
1 tsp baking soda
a pinch of salt
a handful of chopped walnuts (optional)

Method
1. Heat the oven to 175 degrees C. Grease a loaf tin and line it with baking paper.
2. Mash the bananas in a large bowl with a fork until almost smooth.
3. Stir in the melted butter, then the brown sugar and the eggs, one at a time.
4. Mix the flour, baking soda and salt, and fold them into the wet mixture until just combined. Do not over-mix, or the bread turns dense. Fold in the walnuts if you use them.
5. Pour the batter into the tin and bake for 60 minutes. A skewer pushed into the middle should come out clean. If the top browns too fast, cover it loosely with foil.
6. Cool in the tin for 10 minutes, then lift it out onto a rack.

Tip: use very ripe bananas, the kind with black skins. They are sweeter and easier to mash, and they give the loaf a stronger banana flavor. Overripe bananas can be frozen and thawed when you are ready to bake.
"""

VEGAN_CHILI = """Vegan Chili

Serves 6. Ready in about 6 hours in a slow cooker, or 45 minutes on the stove.

Ingredients
2 tbsp olive oil
1 large onion and 4 cloves of garlic, chopped
1 red pepper, diced
1 can black beans, drained
1 can kidney beans, drained
150 g dried brown lentils, rinsed
1 can chopped tomatoes (400 g) and 300 ml vegetable stock
2 tsp smoked paprika
1 tsp ground cumin
1 tbsp cocoa powder (it adds depth and a dark color)
salt, pepper and chili flakes to taste

Method
1. Soften the onion, garlic and pepper in the oil for 5 minutes.
2. Add the spices and the cocoa powder and stir for one minute until fragrant.
3. Add the beans, lentils, tomatoes and stock.
4. Slow cooker: cook on low for 6 hours. Stove: simmer gently, covered, for 45 minutes, stirring now and then and adding water if it gets too thick.
5. Taste and adjust the salt and the heat.

Serving and storage
Serve with rice, avocado and a squeeze of lime. The chili tastes even better the next day. It freezes well for 3 months; thaw it overnight in the fridge.
"""

WASHER_ERRORS = """AquaLine WM-8 washing machine - error codes

If the display shows an error code, stop the program and read the entry below before calling service.

E10 - Water supply problem. The machine is not filling. Check that the tap is open and that the inlet hose is not kinked, then clean the small filter at the end of the hose.

E18 - Drain pump blocked. The water is not leaving the drum. Switch the machine off, wait ten minutes, and clean the pump filter behind the bottom-right flap. Keep a towel and a shallow tray ready, because some water will run out.

E21 - Door lock fault. The door is not closing properly or the lock does not respond. Open and close the door firmly, and check that no clothes are caught in the seal.

E35 - Overheating. The heating element or the electronics are too hot. Turn the machine off, leave it for 30 minutes and start a cold rinse program. If the code returns, call service.

E40 - Unbalanced load. The drum cannot spin because the laundry is lumped on one side. Pause the program, spread the clothes evenly, and add a few more items if the load is very small.

Notes
Never open the door by force while the drum is turning. Unplug the machine before cleaning any filter.
"""

ELECTRICITY_BILL = """Electricity bill - January 2025

Account number: 448-1932-07
Service address: 88 Elm Avenue, unit 3B
Billing period: 1 January to 31 January 2025

Usage: 412 kWh
Rate: 0.31 USD per kWh
Energy charge: 127.72 USD
Standing charge: 12.40 USD
Total amount due: 140.12 USD

Due date: 20 February 2025
Payment method: direct debit. The amount will be collected automatically from your bank account on the due date, so no action is needed.

Your usage was 8 percent lower than in December. Tip: switching off standby devices overnight can save up to 5 percent.
"""

HOUSEPLANTS = """Houseplant watering schedule

Monstera: water once a week.
Snake plant: every three weeks. It stores water in its leaves and rots easily if the soil stays wet.
Peace lily: twice a week in summer. It droops when it is thirsty, which is a good signal.
Fiddle-leaf fig: water when the top 3 cm of soil is dry. Test it with a finger.
Cactus: once a month.

Rule: water less in winter. Plants grow slowly in the cold and dark months and use much less water, so cut the amounts roughly in half and let the soil dry a bit more between waterings. Always use a pot with drainage holes and empty the saucer after half an hour.
"""

TAX_CHECKLIST = """Self-assessment tax return checklist - tax year 2024-25

Documents to collect
- P60 from my employer (shows total pay and tax for the year)
- Invoices for freelance work and the matching expenses, such as software, travel and a share of home internet
- Bank interest statements from every savings account
- Pension contributions: statements for personal contributions
- Charity donations made through gift aid, with the amounts and dates

Steps
1. Log in to the online tax account and check my personal details.
2. Enter employment income from the P60, then freelance income and expenses.
3. Add the interest and, if relevant, the pension and charity amounts.
4. Review the calculated tax, then submit.

Deadlines
- The online filing deadline is 31 January 2026.
- The payment on account is due the same day, 31 January 2026. Put some money aside every month so it is not a shock.

Records
Keep all documents and records for 5 years after the filing deadline, in case the tax office asks questions. Store the scans in a folder named by tax year.
"""

BOOK_REVIEW = """Book review: The Quiet Hours by Miriam Holt

The Quiet Hours is a non-fiction book about doing focused work without distractions. Miriam Holt, a former software team lead, argues that deep concentration is a skill that can be trained, and that most of us lose it not through lack of discipline but through a bad environment.

Her main advice is practical. Put the phone in another room while you work, not just face down on the desk. Work in blocks of 90 minutes with a clear goal for each block, and take a real break between them. Finish the week with a short weekly review: what did I finish, what pulled me away, and what will I protect next week?

I tried the phone trick and the 90-minute blocks for two weeks. The difference was surprising: I finished a report that had been waiting for a month. The weekly review took only 15 minutes and was the habit that stuck.

Criticism: the middle chapters are repetitive. The same research studies are retold several times, and the book would be better at two thirds of its length. The final chapter on shared offices was thin.

Rating: 4 out of 5. Recommended for anyone who works at a screen all day.
"""

TRATTORIA_REVIEW = """Review: Trattoria Bellavista, Via Roma 12, Bologna

We booked a table for Saturday night after a friend's recommendation, and it was a good thing we did: the little dining room was full by eight o'clock.

The tagliatelle al ragù was the best I have had outside of a family kitchen. The pasta is made fresh every morning, rolled thin and cut by hand, and the ragù had cooked slowly for hours. For dessert we shared a tiramisù, light and not too sweet, with real mascarpone. After dinner we had a caffè at the bar, and the owner brought us a small glass of something strong "on the house". The house wine, a simple red from the hills near Bologna, was very good for the price. Their motto, painted above the kitchen door, is "qualità prima di tutto".

The only problem was the service. On a Saturday night the two waiters were clearly overwhelmed, and we waited almost forty minutes between the starter and the pasta. They were friendly and apologized, but it was still slow.

Prices are fair: about 28 euros per person with wine. Cash and cards are accepted.

Verdict: 4 stars. Booking is recommended, especially on weekends. Perché no? Go hungry, and be patient.
"""

DENTIST = """Dentist appointment moved to 14 March at 09:30 with Dr. Okafor.
"""

BEACH_PACKING = """Packing List - Beach Holiday, one week in Crete in July

Sun and sea
- Sunscreen SPF 50
- After-sun lotion
- Sun hat
- Snorkel mask
- Rash guard
- Two swimsuits
- Waterproof phone pouch

Clothes and shoes
- Sandals
- Light shorts and t-shirts
- One long-sleeve shirt for the evenings

Other
- Beach towel and a small dry bag
- Reusable water bottle
- Passport and travel insurance details

Reminder: July in Crete is hot, so plan beach time for the morning and the late afternoon, and rest in the shade at midday.
"""

HOTEL_KYOTO = """Reservation confirmation - Ryokan Hanami, Kyoto

Confirmation number: RK-20417
Guest: Ms. L. Weber, 2 adults

Check-in: 8 April 2025, from 15:00
Check-out: 11 April 2025, by 10:00
Length of stay: 3 nights

Room: Japanese-style room with a tatami floor and futon bedding. Breakfast and dinner are included each day. Dinner is served in the room at 18:30 and the menu changes with the season.

Payment: a 30 percent deposit has been paid. The remaining balance is due at check-out. Cancellation is free until 25 March 2025.

Please tell the ryokan in advance if you have food allergies. Guests take off their shoes at the entrance.
"""

CAMPING_GEAR = """Camping gear list - 3 nights in the Lake District

Shelter and sleep
- 2-person tent with a footprint sheet
- Sleeping bag rated to 0 degrees C
- Inflatable mat and a small pump

Cooking and water
- Gas stove and two canisters
- Pot, spork and a mug
- Water filter

Safety and clothing
- Head torch with spare batteries
- First-aid kit
- Waterproof jacket
- Warm hat for the nights

Notes: the weather in the Lakes changes fast, so keep the waterproofs on top in the bag. Check the forecast the evening before and tell someone the planned route.
"""

PORTUGAL_JOURNAL = """Travel Journal - Portugal, 9 days in May 2025

Day 1
We landed in Lisbon a little before noon, and the first thing I noticed was the light. Everything looked washed in gold, even the airport car park. We took the metro into the city, dragged our suitcases up a hill that I will not forget, and reached our small apartment in the Alfama at about two o'clock. The owner, a cheerful woman called Teresa, showed us the balcony, which looks over a jumble of orange roofs and a sliver of the river.

We were too hungry to unpack. A tiny restaurant around the corner served grilled sardines with boiled potatoes and a salad of tomatoes, and we ate at a table on the pavement while an old man argued happily with the waiter. In the evening we just wandered. The streets are so narrow that laundry hangs across them like flags, and from somewhere above us someone was playing a guitar. I fell asleep early, completely happy and slightly worried about my legs.

Day 2
Today was for tram 28. Everyone says to board it at the first stop to get a seat, so we were at the terminus before nine o'clock. The old yellow tram rattled and screeched up the hills, so close to the walls that I could have touched the shutters. A man with a small dog squeezed in beside us at the third stop and nobody minded.

We got off near the cathedral and spent the rest of the morning getting lost in the Alfama on purpose. Every corner has tiles, a tiny shrine or a cat asleep on a windowsill. In the afternoon we climbed to a viewpoint where the whole city lies below you, red roofs down to the wide river. We stayed there until the sun went low, with a cold drink each and not much to say. Dinner was a simple plate of salted cod, which I decided I like.

Before bed I wrote three postcards and then could not find the stamps, so they went into my bag for tomorrow. The woman at the next table in the restaurant, who turned out to be from Canada, gave me a tip for the morning: go early, because by ten o'clock every street is full of tour groups with colored flags.

Day 3
We took the train to Belem. The famous bakery there had a long line out of the door, but it moved fast, and the custard tarts were worth every minute. They arrive warm, with a crisp flaky shell and a creamy middle, and you shake cinnamon over the top. I ate three before I could be stopped.

After that we walked along the river to the tower and then to the huge monastery next door. The stone carving inside the cloister is so detailed that I stood in one corner for twenty minutes just looking at it. In the evening we went to a small place in the Bairro Alto where a woman sang fado. I did not understand a word, but the room went completely silent, and I think I understood everything anyway.

On the way home we stopped at a small shop that sells only canned fish in colorful paper wrappers. The shopkeeper explained, with great patience, the difference between the sardines, the mackerel and the tuna, and I left with a bag full of presents for people who will not understand why I am so excited about tins.

Day 4
A day trip to Sintra, only forty minutes from Lisbon by train. The town sits in green hills that are often wrapped in cloud, and today the cloud was thick. We took the bus up to the colorful palace on the hilltop, and it looked like something from a children's book, painted yellow and red against the gray sky.

The paths in the park are steep and slippery, and my shoes were soaked by noon. Still, the Moorish castle walls were my favorite part: you walk along the top and see forest in every direction, with the sea hiding somewhere in the mist. We ate lunch in the old town and bought two jars of local jam to take home. Back in Lisbon in the evening, we packed, because tomorrow we leave for the north.

Day 5
We took the fast train to Porto, three hours with a coffee and a lot of green countryside. Our hotel is in the center, in a narrow building with an iron balcony, and the owner gave us a map covered in pencil marks. Porto feels different from Lisbon: darker stone, more granite, houses covered in blue and white tiles, and a river that is full of boats.

In the afternoon we crossed the big iron bridge on foot. The view from the top deck is dizzying, with the old town piled up on one side and the wine cellars lined up on the other. We had a late dinner with a francesinha, the local sandwich with melted cheese and a spicy sauce. It is the heaviest meal of the whole trip, and I regret nothing.

After dinner we went down to the river once more. The lights of the old town were coming on, one by one, and a street musician played an accordion under the iron bridge. We stood there for a long time, not talking, and I thought that this is what I wanted from this trip: nothing in particular, only time.

Day 6
This was the day of the bicycles. We rented two from a shop near the river and rode west along the water, past old fishermen and tiny cafes. The route is flat and the wind was kind to us. In the afternoon we crossed to Vila Nova de Gaia to visit the port wine cellars. We chose a small family cellar over the big brands. The guide poured three different ports for us, a white, a ruby and a tawny, and explained how the wine ages in huge oak barrels in the cool dark. The tawny was my favorite, with a taste of nuts and dried fruit.

On the way back along the Ribeira, the old riverside quarter, I got a flat tire. A long nail was stuck in the back wheel. We pushed the bike for ten minutes, a bit annoyed, until we found the shop again. The owner did not even ask questions. He swapped the bike for another one, apologized twice and gave us two free coffees. It was one of the nicest bad moments of my life.

In the evening we ate at a tiny restaurant that the shop owner had recommended, with only six tables and a menu that was written on a blackboard in two languages. I had rice with duck, which came to the table in a clay dish with a crisp top, and my partner had grilled octopus. The owner's daughter brought the wine and explained which village each bottle came from. We went to bed early, because we had to be at the pier at eight o'clock.

Day 7
The Douro valley boat trip was the highlight of the whole holiday. It cost 65 EUR per person, which included lunch and a tasting, and I would pay it again. We left the pier early in the morning and slowly moved upriver. The hills on both sides are covered with terraces of grapevines, cut into the slopes like green stairs, and every few kilometers there is a white farmhouse with a red roof.

The water was perfectly still, and we sat on the top deck with blankets over our knees. Around midday the boat stopped at a village for lunch, with grilled fish and a very light green wine. On the way back the sun came out and the whole valley turned golden. I took too many photos and then put the camera away to just look. A very good day.

On the bus back from the pier a man sitting next to us told us that he had worked in the vineyards for forty years, and that harvest time, in September, is the best time of the year, when the whole village comes together to tread the grapes. He showed us a photo on his phone of his grandchildren standing in a stone tank, purple up to their knees. I wrote his advice down in my notebook: come back in September.

Day 8
A slow day, which we needed. In the morning we went to the famous bookshop with the red staircase. There was a long queue outside, almost an hour, and we nearly gave up, but the inside is so beautiful, with carved wooden shelves and a stained-glass ceiling, that I was glad we stayed. It is also quite crowded, so we did not stay long. I bought a small book of poems by a Portuguese author, even though I can only read half of it.

In the afternoon we visited a church covered in blue tiles and had a long lunch with cheese and bread. The last evening was a walk along the river with an ice cream. I felt that I had already begun to miss the place. We sat on a bench by the water until the light turned pink, and we made a list of the things we want to do next time: the north of the country, the beaches in the south, and a night train across the border.

Day 9
Time to go home. We woke up early, finished the last of the jam and checked out. The metro took us to the airport in half an hour, and everything went smoothly. On the plane I wrote my list of favorite things: the custard tarts, the cloud over Sintra, the singer in the fado house, the Douro valley in the afternoon sun. And the flat tire, the free coffees and the kindness of that bicycle shop owner.

We landed in the evening, tired, sunburned and very happy. Next time I want to stay longer, maybe a whole month.
"""

ASSOCIATION_AGENDA = """Elm Avenue Neighborhood Association
Meeting: 3 April 2025, 19:00, at the community center

Agenda
1. Welcome and apologies for absence.
2. Street cleanup day on 26 April. Volunteers meet at 09:00 at the corner of Elm Avenue and 2nd Street. The city provides gloves and bags, and the association will bring drinks and snacks.
3. Speeding on Elm Avenue. Residents report cars driving well above the limit near the playground. Proposal: write to the city and request a 20 mph limit, with speed bumps near the school crossing.
4. Treasurer's report. The current balance is 2,340 USD. The treasurer will present the spending for the cleanup day.
5. New members. A welcome for three households that joined this spring.
6. Any other business.
"""

# ----------------------------------------------------------------------------- MD

PYTHON_VENV = r"""# Python virtual environments

A virtual environment is an isolated folder with its own Python interpreter and installed packages. It keeps the dependencies of one project from breaking another.

## Creating one

```bash
python -m venv .venv
```

Activate it on Linux or macOS with `source .venv/bin/activate`, and on Windows with `.venv\Scripts\activate`.

## Why bother

- Two projects can need different versions of the same library.
- You can delete the folder and start over without touching the system Python.
- `pip freeze > requirements.txt` records exactly what the project uses.

## Common mistakes

1. Forgetting to activate the environment and installing packages globally.
2. Committing the `.venv` folder to git. Add it to `.gitignore` instead.
3. Moving the folder. Virtual environments contain absolute paths and break when moved, so recreate it instead.
"""

HABITS = """# Notes on building habits

My own notes after a month of trying to build a daily reading habit.

## What worked

- **Make it small.** "Read one page" is easy to start; most days I read twenty.
- **Attach it to something I already do.** I read right after my morning coffee, so the coffee became the trigger.
- **Track it visibly.** A paper calendar on the fridge with an X for every day. After a week, not breaking the chain was its own motivation.

## What did not work

- Reading at night. I was too tired and kept skipping it.
- A goal of one book per week. Missing it once made me want to quit.

## Numbers after 30 days

| Week | Days read | Pages |
|------|-----------|-------|
| 1    | 5         | 64    |
| 2    | 6         | 110   |
| 3    | 7         | 152   |
| 4    | 7         | 171   |

Next month I want to add ten minutes of stretching after reading, using the same trick.
"""

KYOTO = """# Kyoto itinerary, 4 days in April

## Day 1 - Eastern Kyoto
- Morning: Kiyomizu-dera temple. Arrive before 8:00 to avoid the crowds.
- Walk down the Sannenzaka and Ninenzaka streets.
- Afternoon: Yasaka Shrine and Maruyama Park for the cherry blossoms.
- Evening: dinner in Gion.

## Day 2 - Arashiyama
- The bamboo grove, early in the morning.
- Tenryu-ji garden (entry 500 yen).
- Rent a rowing boat on the Hozu river.

## Day 3 - Fushimi Inari and Nara
- Fushimi Inari shrine: the full hike to the summit takes 2 to 3 hours.
- Train to Nara (45 minutes) for the deer park and Todai-ji.

## Day 4 - Northern Kyoto
- Kinkaku-ji, the Golden Pavilion.
- The Ryoan-ji rock garden.
- Last evening: Nishiki Market for street food.

**Transport:** a prepaid IC card works on buses and trains. Hotel confirmation: KY-20250412.
"""

GIT_CHEATSHEET = """# Git cheat sheet

## Everyday commands

| Command | What it does |
|---|---|
| `git status` | Show changed and staged files |
| `git add -p` | Stage changes hunk by hunk |
| `git commit -m "message"` | Record the staged changes |
| `git log --oneline --graph` | Compact history with branches |
| `git diff --staged` | Show what is about to be committed |

## Undoing things

- Unstage a file: `git restore --staged file.txt`
- Discard local changes to a file: `git restore file.txt`
- Change the last commit message (before pushing): `git commit --amend`
- Undo a pushed commit safely: `git revert <sha>` creates a new commit that reverses it.

## Branches

```bash
git switch -c feature/login   # create a branch and switch to it
git rebase main               # replay your commits on top of main
git push -u origin feature/login
```

Never force-push a shared branch: other people's history would no longer match yours.
"""

TOMATOES = """# Growing tomatoes on a balcony

## Containers and soil
Use pots of at least 20 liters per plant, with drainage holes. Fill them with a peat-free potting mix and add a handful of compost.

## Sun and water
Tomatoes need 6 to 8 hours of direct sun. Water deeply in the morning, at the base of the plant, never on the leaves. Irregular watering causes split fruit.

## Problems I ran into
- **Blossom end rot:** dark, sunken patches at the bottom of the fruit. It is caused by too little calcium reaching the fruit, usually because of uneven watering. Steady watering fixed it.
- **Yellow lower leaves:** normal late in the season. Remove them to improve air flow.
- **Aphids:** a strong spray of water every few days was enough.

## Harvest
The cherry tomatoes ripened about 60 days after planting. Pick them when fully colored; they keep ripening indoors if a storm is coming.
"""

LINEAR_ALGEBRA = """# Study plan: linear algebra exam

Exam date: June 18. Six weeks, about 8 hours per week.

## Week by week
1. Vectors, the dot product, linear combinations and span.
2. Matrices and matrix multiplication, systems of linear equations, Gaussian elimination.
3. Determinants and inverse matrices.
4. Vector spaces, basis, dimension and rank.
5. Eigenvalues and eigenvectors, diagonalization.
6. Review: past exams from 2022, 2023 and 2024, under timed conditions.

## Resources
- Lecture notes, chapters 1 to 7.
- Practice problems from the course website.
- Office hours on Tuesdays at 14:00.

## Things I keep getting wrong
- Forgetting that matrix multiplication is not commutative.
- Mixing up the null space and the column space.
- Sign errors when expanding a 3x3 determinant along a row.
"""

RETRO_CHECKOUT = r"""# Retrospective: web checkout launch

The new web checkout went live on 1 September 2025. We met a week later to look back at the launch. Present: the checkout squad, product, and one person from support.

## What went well

- The launch was on time, with no date slip after the plan was agreed in July.
- No data loss: every order placed during the cutover was found in the database and matched to a payment.
- The feature flags let us switch customers over in three steps, so we never had everybody on the new flow at once.
- Support had a short guide before the launch and used it.

## What went badly

- The payment provider timed out repeatedly during the first weekend. Many customers saw a spinner and then an error.
- 2.1 percent of carts were abandoned at the payment step, roughly double the usual rate.
- Alerting was missing: we found out about the timeouts from customer emails, not from our dashboards.
- Nobody owned the payment provider relationship during the weekend, so the first call to them came late.

## Actions

| Action | Owner | Due |
|---|---|---|
| Retry payment calls with backoff | Marcus | 19 September |
| Add an alert for payment timeouts | Tom | 12 September |
| Load test before every launch | Priya | next release |
| Name a weekend contact for the payment provider | Dana | 15 September |

## Notes

The team agreed that a launch is only finished when the dashboards and alerts are in place, not when the code is deployed.
"""

POSTMORTEM_DNS = r"""# Postmortem: partial DNS outage on 2025-08-21

## Summary

On 21 August 2025 part of our traffic could not reach the website for about 2 hours. The cause was a DNS record that was deleted by mistake while we were moving to a new DNS provider. No data was lost, but some users saw "site not found" until the record was restored.

## Timeline

- 09:30 The migration of our zone to the new provider starts, record by record.
- 10:05 The A record for the main site is removed from the old provider before the new one is checked.
- 10:12 Monitoring shows failing lookups from two regions.
- 10:40 The missing record is found and re-created on the new provider.
- 12:05 Most users are back. A few resolvers kept the old answer until their cache expired.

## Why recovery was slow

The record had a TTL of 24 hours. Resolvers that had cached the deleted answer kept using it, so some users stayed offline long after the fix. Changing the record helped only the users whose cache had already expired.

## What went well

- The monitoring alerted within seven minutes.
- The engineer on call knew where the zone export was stored.

## Lessons and actions

1. Lower the TTL to 300 seconds a few days before every DNS migration, and raise it again afterwards.
2. Require a two-person review for every DNS change, including deletions.
3. Compare the full list of records between the old and the new provider before switching anything.
4. Add a checklist for migrations to the operations wiki.
"""

DOCKER_COMPOSE = r"""# Docker Compose notes

Docker Compose describes a group of containers in one file, `compose.yaml`, so that a whole application starts with one command.

## Services

Each entry under `services:` is one container: an image or a build context, ports, environment, and a command. Services reach each other by service name, for example `db:5432`, because Compose creates a private network for the project.

## Volumes

Database data must live in a volume, or it disappears with the container.

```yaml
services:
  db:
    image: postgres:16
    volumes:
      - dbdata:/var/lib/postgresql/data
volumes:
  dbdata:
```

## Environment files

Keep settings out of the main file with `env_file: .env` and add `.env` to `.gitignore`. Use a committed `.env.example` to show which variables exist.

## depends_on and health checks

`depends_on` only controls the start order. To wait until a service is really ready, add a `healthcheck` and use `condition: service_healthy`:

```yaml
  api:
    depends_on:
      db:
        condition: service_healthy
```

## Commands I use every day

- `docker compose up -d` starts everything in the background.
- `docker compose logs -f` follows the logs of all services.
- `docker compose ps` shows what is running.
- `docker compose down` stops and removes the containers.

**Warning:** `docker compose down -v` also deletes the volumes, so the database data is gone. Never run it on a machine that holds data you care about.
"""

SQL_WINDOW = r"""# SQL window functions

A window function computes a value for every row using a set of related rows, without collapsing them like GROUP BY does. The set is defined by `OVER (...)`.

## Example table

```sql
-- sales(region, month, amount)
```

## Ranking

- `ROW_NUMBER()` gives every row a unique number: 1, 2, 3, 4.
- `RANK()` gives equal values the same rank and then skips numbers: 1, 2, 2, 4.
- `DENSE_RANK()` gives equal values the same rank without gaps: 1, 2, 2, 3.

```sql
SELECT region, month, amount,
       RANK() OVER (PARTITION BY region ORDER BY amount DESC) AS rnk
FROM sales;
```

`PARTITION BY` restarts the calculation for each region.

## Running totals

```sql
SELECT month, amount,
       SUM(amount) OVER (ORDER BY month) AS running_total
FROM sales
WHERE region = 'North';
```

## LAG and LEAD

`LAG(amount)` reads the previous row and `LEAD(amount)` reads the next row. They are the easiest way to get month-over-month change:

```sql
SELECT month, amount,
       amount - LAG(amount) OVER (ORDER BY month) AS change
FROM sales
WHERE region = 'North';
```

The first row has no previous month, so its change is NULL.

## Mistakes to avoid

- Window functions run after WHERE, so you cannot filter on them directly. Put the query in a subquery or a CTE first.
- Without `ORDER BY` inside `OVER`, the "running" total is the same for all rows.
"""

REGEX_CHEATSHEET = r"""# Regex cheat sheet

## Character classes

- `\d` a digit, `\w` a letter, digit or underscore, `\s` whitespace.
- `[abc]` one of a, b or c. `[a-z]` a lowercase letter. `[^0-9]` anything but a digit.
- `.` any character except a newline.

## Quantifiers

- `*` zero or more, `+` one or more, `?` zero or one.
- `{3}` exactly three, `{2,5}` between two and five.

## Greedy versus lazy

Quantifiers are greedy by default: they match as much as they can. Adding `?` makes them lazy. On the text `<b>one</b><b>two</b>`, the pattern `<b>.*</b>` matches the whole line, but `<b>.*?</b>` matches only `<b>one</b>`.

## Anchors

- `^` start of the line, `$` end of the line.
- `\b` a word boundary.

## Groups

- `(abc)` a capturing group, `(?:abc)` a group that does not capture.
- Named groups: `(?P<year>\d{4})` in Python, and then `match.group("year")`.

## Lookahead

`foo(?=bar)` matches "foo" only when "bar" follows. `foo(?!bar)` matches "foo" when "bar" does not follow.

## Examples

- An ISO date such as 2025-03-14: `\d{4}-\d{2}-\d{2}`
- An email-like address such as name@example.com: `[\w.+-]+@[\w-]+\.[\w.]+`

Both are only approximations. Real emails and real dates have rules that a short pattern cannot check, for example that month 13 does not exist.
"""

SSH_KEYS = r"""# Setting up SSH keys

SSH keys let you log in to a server without typing a login secret every time. A key is a pair: a private part that never leaves your computer, and a public part that you copy to the server.

## 1. Generate a key

```bash
ssh-keygen -t ed25519 -C "laptop 2025"
```

The ed25519 type is short and fast and is a good default. When asked, accept the default file name and choose a passphrase, which protects the private file if someone copies it.

## 2. Add it to ssh-agent

The agent keeps the unlocked key in memory so you type the passphrase only once per session.

```bash
eval "$(ssh-agent -s)"
ssh-add ~/.ssh/id_ed25519
```

## 3. Copy the public key to the server

Only the public file, the one that ends in `.pub`, is ever shared.

```bash
ssh-copy-id -i ~/.ssh/id_ed25519.pub user@server.example.com
```

After this, `ssh user@server.example.com` should log you in directly.

## 4. Host aliases in ~/.ssh/config

```text
Host build
    HostName server.example.com
    User deploy
    IdentityFile ~/.ssh/id_ed25519
```

Now `ssh build` is enough.

## Rules of thumb

- Never send the private file by email or chat, and never commit it to git.
- Use a separate key for each computer, so that one lost laptop can be removed from the servers without affecting the others.
- Set the permissions of the `~/.ssh` folder so that only you can read it.
"""

BASH_NOTES = r"""# Bash scripting notes

## The first lines

```bash
#!/usr/bin/env bash
set -euo pipefail
```

The shebang chooses the interpreter. `set -euo pipefail` makes the script safer: `-e` stops at the first failing command, `-u` treats unset variables as errors, and `pipefail` makes a pipeline fail if any part of it fails.

## Variables and quoting

```bash
name="data backup"
echo "Starting $name"
```

Always put double quotes around variables. Without quotes, a value with spaces is split into several words. Single quotes print the text exactly, without expanding anything.

## if and for

```bash
if [[ -d "$dir" ]]; then
  echo "found"
fi

for file in *.csv; do
  echo "processing $file"
done
```

## Functions and exit codes

```bash
log() {
  echo "[$(date +%H:%M:%S)] $*"
}
```

Every command returns an exit code: 0 means success and anything else means failure. `$?` holds the code of the last command, and `exit 1` ends the script with an error.

## Example: a dated backup

```bash
#!/usr/bin/env bash
set -euo pipefail

src="$HOME/projects"
dest="$HOME/backups"
stamp=$(date +%Y-%m-%d)

mkdir -p "$dest"
cp -r "$src" "$dest/projects-$stamp"
echo "Backup written to $dest/projects-$stamp"
```

Running the script twice on the same day copies into the same folder, so a real script should check first whether the target already exists.
"""

EXAM_GRADIENT = r"""# Exam notes: gradient descent

## The idea

Training a model means making the loss small. Gradient descent looks at the slope of the loss and takes a step downhill. The step length is set by the learning rate.

## Three flavors

- **Batch**: uses the whole dataset for every step. The direction is exact, but each step is slow and memory-hungry.
- **Stochastic (SGD)**: uses one example per step. Very fast steps, but noisy, so the loss zigzags.
- **Mini-batch**: uses a small group, such as 32 or 128 examples. The best compromise, and what almost everyone uses.

## Momentum

Momentum keeps part of the previous step, like a ball that has speed. It smooths out the zigzags and helps to roll through flat areas. A typical factor is 0.9.

## Learning-rate schedules

Start with a large step and make it smaller as training goes on.

- **Step decay**: cut the rate by a fixed factor every few epochs.
- **Cosine**: lower the rate smoothly along a half cosine curve until it is close to zero.

## Adam in words

Adam remembers two things for every weight: a running average of its recent gradients (the direction) and a running average of their squares (the size). Weights with large, jumpy gradients get smaller steps, and weights with small gradients get larger ones. It works well with little tuning.

## Vanishing gradients

In a deep network the gradient is multiplied layer after layer. If the factors are below 1, the signal shrinks toward zero and the early layers barely learn. Remedies: ReLU activations, careful weight initialization, normalization layers and skip connections.

## Exam reminder

Be able to say why mini-batch is preferred and what happens when the learning rate is too high (the loss jumps or grows).
"""

TRANSFORMERS_NOTES = r"""# Reading notes: transformer models

## Self-attention

Every word (or word piece) in the input is turned into three vectors: a query, a key and a value. The query of one position is compared with the keys of all positions. The comparison scores are normalized with a softmax, and the result is used to take a weighted average of the values. In this way each position collects information from the other positions that matter for it.

## Multi-head attention

Instead of one attention calculation, the model runs several in parallel, called heads, each with its own smaller queries, keys and values. Different heads can specialize: one might follow grammar, another might link a pronoun to its noun. The outputs are joined and mixed by a final linear layer.

## Positional encoding

Attention by itself does not know the order of the words, because it only compares vectors. A positional encoding is added to the input so the model can tell the first word from the last. The original paper used fixed sine and cosine waves, and many newer models learn the positions or rotate the vectors.

## Encoder-only and decoder-only

- **Encoder-only (BERT):** reads the whole text in both directions. Good for understanding tasks such as classification and search embeddings.
- **Decoder-only (GPT):** reads from left to right and predicts the next word. Good for generating text.
- A third family has both parts and is used for translation.

## The cost of attention

Every position is compared with every other position, so a sequence of length n needs n times n comparisons. The cost grows with the square of the sequence length: doubling the text makes attention four times as expensive. This is why long inputs are hard, and why many papers try to make attention cheaper.
"""

PROBABILITY_SHEET = r"""# Probability cheat sheet

## Conditional probability

P(A | B) = P(A and B) / P(B). It reads: the probability of A when we already know that B happened. Two events are independent if P(A | B) = P(A).

## Bayes' theorem

P(A | B) = P(B | A) * P(A) / P(B)

### Medical test example

A disease has a prevalence of 1 percent. A test has a sensitivity of 95 percent (it finds 95 percent of sick people) and a false positive rate of 5 percent.

Out of 10,000 people, 100 are sick and 95 of them test positive. Of the 9,900 healthy people, 5 percent, which is 495, also test positive. So 95 out of 590 positive results are real:

P(sick | positive) = 95 / 590, about 16 percent.

Even with a good test, most positive results are false when the disease is rare.

## Expectation and variance

- E[X] is the long-run average: the sum of each value times its probability.
- Var(X) = E[X^2] - (E[X])^2. The standard deviation is its square root.
- For independent variables, variances add up.

## Two key distributions

- **Binomial**: the number of successes in n independent tries with success probability p. Mean n*p, variance n*p*(1-p).
- **Normal**: the bell curve with mean mu and standard deviation sigma. About 68 percent of values lie within one sigma, 95 percent within two.

## Law of large numbers

The average of many independent trials gets closer to the expected value as the number of trials grows. It does not mean that a coin "owes" you a head after a run of tails.
"""

CELL_BIOLOGY = r"""# Cell biology summary

## Parts of an animal cell

- **Cell membrane**: a thin layer that controls what goes in and out of the cell.
- **Nucleus**: holds the DNA, the instructions of the cell, and controls its activity.
- **Mitochondria**: the power stations. They release energy from food and store it as ATP.
- **Ribosomes**: small machines that build proteins by reading instructions copied from the DNA. This is protein synthesis.
- **Endoplasmic reticulum (ER)**: a network of membranes. The rough ER, covered with ribosomes, makes proteins; the smooth ER makes fats and handles chemicals.
- **Golgi apparatus**: sorts, packs and ships proteins in small bubbles called vesicles to where they are needed.
- **Cytoplasm**: the jelly in which everything floats, where many reactions take place.

## What plant cells add

- **Chloroplasts**: contain chlorophyll and carry out photosynthesis.
- **Cell wall**: a stiff layer outside the membrane, made of cellulose, that gives the cell its shape.
- **Large vacuole**: a store of water and nutrients that keeps the cell firm.

## How they work together

A protein starts as an instruction in the nucleus. A ribosome builds it, the ER folds it, the Golgi apparatus packs it, and the membrane lets it out. All of this needs energy, which comes from the mitochondria.

## To remember

Both plant and animal cells have mitochondria. Only plant cells have chloroplasts and a cell wall.
"""

RECIPE_TOMATO_SOUP = r"""# Roasted tomato soup with basil

Serves 4. About 1 hour 15 minutes, most of it in the oven.

## Ingredients

- 1 kg ripe tomatoes, halved
- 1 onion, in wedges
- 4 cloves of garlic, unpeeled
- 3 tbsp olive oil
- 600 ml vegetable stock
- a large handful of fresh basil
- 3 tbsp cream (optional)
- salt and pepper

## Method

1. Heat the oven to 200 degrees C.
2. Put the tomatoes, onion and garlic on a baking tray, pour the olive oil over them and add salt and pepper. Roast for 40 minutes, until the edges are caramelized.
3. Squeeze the garlic out of its skins and move everything into a pot with the hot vegetable stock.
4. Simmer for 10 minutes, then blend with a stick blender until smooth.
5. Stir in the basil and a little cream. Taste, and add a pinch of sugar if the tomatoes were sour.

## Serving

Serve with grilled cheese sandwiches for dipping. Leftover soup keeps for three days in the fridge and tastes even better the next day. It also freezes well, but without the cream.
"""

MEAL_PLAN = r"""# Meal plan - week 12

| Day | Lunch | Dinner |
|---|---|---|
| Monday | Leftover pasta | Omelette with salad |
| Tuesday | Lentil salad | Baked salmon with rice |
| Wednesday | Sandwiches | Vegan chili |
| Thursday | Vegan chili (leftovers) | Stir-fried vegetables with noodles |
| Friday | Cheese toast | Roasted tomato soup |
| Saturday | Brunch at home | Pizza night |
| Sunday | Soup from the freezer | Roast chicken with potatoes |

## Shopping list

- Beans (black and kidney), lentils, canned tomatoes
- 1 kg fresh tomatoes and a bunch of basil for the soup
- Salmon, chicken, eggs
- Rice, noodles, pasta
- Bread and cheese for the grilled sandwiches
"""

MOVING_CHECKLIST = r"""# Moving house checklist

## Eight weeks before

- Give 60 days' notice to the landlord in writing, and keep a copy or a delivery receipt.
- Start going through your things. Sell, give away or recycle what you will not take.
- Compare moving companies and ask for written quotes.

## Four weeks before

- Book a moving van, or a company, and fix the date and the parking permit for the street.
- Collect boxes and packing tape. Pack the rooms you use least first and label every box by room.
- Tell the internet provider the date of the move so the connection is ready in the new home.

## One week before

- Change your address with the bank and with your employer, and tell the doctor, the insurance company and the tax office.
- Redirect your post for 3 months with the postal service.
- Defrost the freezer and clean the fridge.

## Moving day

- Take meter readings for electricity, gas and water, and photograph them with the date visible. This protects you from bills for the next tenant's usage.
- Walk through every room before you hand back the keys.
- Keep a bag with documents, chargers, keys and a few basics with you, not in the van.

## After the move

- Deep clean the old apartment to get the deposit back. Ask the landlord for a written handover protocol.
- Register at the new address where it is required.
- Check that your post arrives at the new address.
"""

KITCHEN_LOG = r"""# Kitchen renovation log - 7 Willow Lane

A weekly log of the kitchen renovation at our house at 7 Willow Lane. The builder is Hartley Builders. The original budget was 18,000 GBP, and the plan was to finish in ten weeks. This is the house we own, not the rented apartment.

## Week 1

The old kitchen came out. The crew from Hartley Builders arrived at eight o'clock on Monday, covered the hallway floor with thick paper and started with the wall cabinets. By Wednesday the base units were gone, and the room looked much bigger than I had ever imagined. We found a layer of old linoleum under the carpet tiles, and under that a concrete floor in decent shape. Hannah, the site manager, walked through the plan with me again and wrote down a start date for the electrician. I set up a temporary kitchen in the dining room with a kettle, a microwave and a camping stove. Takeaway for the first week was the only reasonable plan.

The skip arrived on Tuesday and filled up faster than I thought possible. Our neighbors were kind about the noise, and I left a box of biscuits on their doorstep as an apology. The children found the whole thing exciting and were disappointed that they were not allowed to help with the hammers.

## Week 2

The electrician came for two days. New sockets, a separate circuit for the oven, and spotlights for the ceiling. We chose the positions of the sockets with a pencil on the wall, which was fun. Dust is everywhere, even in the bedroom, in spite of the plastic sheets over the door. Our budget file is already open on my laptop: so far everything is on track and the electrician's bill is exactly the estimate. The plumber looked at the old pipes and said all was fine, which I will think about again in a few weeks.

On Friday we had our first weekly meeting on site. Hannah brought a printed schedule with the next ten weeks on it, and we agreed that I would send her a message every Friday with my questions for the week. That small routine turned out to be the most useful thing of the whole project.

## Week 3

Plastering. The walls were in worse shape than expected, with cracks behind where the old cabinets stood, so the plasterer did two layers instead of one. It added a day but not a cost, because Hartley Builders had included a margin for this in the quote. The room has to dry for a week before painting. In the meantime I spent the evenings comparing paint colors. I narrowed it down to a warm white and a pale green, and in the end I chose the green for one wall. The plasterer was a quiet man who hummed old songs all day, and he left the walls so smooth that I was almost sorry to cover them with paint.

## Week 4

Quiet week while the plaster dried. We used it to order the cabinets from the supplier, with a delivery date in Week 6. The oven and the hob were already in the shed, delivered early by mistake. I measured the space for the extractor hood again and again, because it is the one thing that cannot be changed later. Painting started on Friday. Two coats, and the pale green on the long wall looks really nice in the afternoon light. The smell of paint filled the house for days, so we slept with the windows open, and the children were sent to my sister for the weekend. At the end of the week we were still on schedule for ten weeks.

## Week 5

A bad surprise. When the plumber came to disconnect the old sink, he found an old water pipe behind the sink leaking. It had been dripping slowly for what must have been years, and the wall behind the cabinets was damp. Hannah stopped the work in that corner immediately. The leaking section had to be cut out and replaced, the wall dried with a machine, and a small part of the plaster redone. The repair cost 1,150 GBP, which was not in the budget. I was upset for an evening, but better to find it now than after the new cabinets were fitted. The insurance did not cover it, because slow leaks are excluded, so it came out of our own pocket.

Hannah was calm about it and offered to move the cabinet delivery by a few days at no charge. We sat down on the Friday and rebuilt the schedule on one sheet of paper. The new finish date was two weeks later than planned. I decided to stop being upset and to buy a better kettle for the temporary kitchen.

## Week 6

The cabinets arrived and the delivery filled our hallway completely. Because of the leak repair, we lost four days, so the fitting started on Thursday. The first run of base units went in well. The fitters were fast and tidy, and they cleaned up every evening. I spent a long time looking at the handles. In the end we picked plain steel ones that match the tap. The fitters also found that the wall behind the old fridge was not straight, so they shimmed the whole run of units with thin wooden strips and the result is perfectly level. I had never thought that the invisible part of a kitchen takes so much skill.

## Week 7

The rest of the units were fitted, and the worktop was measured by a specialist. The worktop is made to measure in a workshop, so we had to wait ten days for it. In the meantime the sink was not connected, so we still washed the dishes in the bathroom. It is not glamorous. Still, the room is starting to look like a real kitchen, and the family comes into the room just to look at it. I used the waiting time to order the stools for the breakfast bar, and I spent far too long on a website comparing seat heights. The result is a set of three plain wooden stools in a light oak color, which were delivered the next day.

## Week 8

The tiles. The floor tiles we picked, a beautiful sand-colored stone effect, were discontinued by the manufacturer, and the shop called us on Monday to say that there was no more stock anywhere. We had a stressful day looking for alternatives. In the end we chose grey porcelain tiles, which are cheaper per square meter and in fact easier to clean. The change cost us two days. I was not sure about the grey at first, but with the green wall it works surprisingly well. The tiler started on Friday.

## Week 9

Tiling and grouting, and the worktop arrived. It was fitted on Wednesday, and the sink and tap were connected the same day, so I washed up in my own kitchen for the first time in nine weeks. I almost cried over a cup. The splashback tiles went up on Thursday, white and glossy. Hartley Builders are working evenings to catch up on the lost days, and I appreciate it. On Saturday I painted the last wall myself, with music on, while the grout dried on the floor. It is the only part of the project that I did with my own hands, and I am proud of it, even though there is a visible brush mark near the window.

## Week 10

Appliances. The oven, hob and extractor hood were installed, and the electrician came back to test everything and sign off the new circuit. The extractor hood fits exactly, thank goodness. The dishwasher is the best purchase of the whole project. We also fitted the shelves and the lighting under the wall cabinets, which was an extra I had not planned but is very nice in the evenings. The lights are on a dimmer, and we spent a happy half hour just switching them up and down. The oven's first test was a tray of cinnamon rolls, and the whole house smelled of baking for the first time in two months.

## Week 11

Snagging. We walked through the room with Hannah and a list: a door that did not close fully, a chipped corner on one cabinet, a gap along the wall and uneven silicone around the sink. All of it was fixed within three days. A final clean, and the dust is finally gone. We moved the plates, glasses and pans back from the dining room. Putting everything into its new place took a whole evening, and we changed our minds about the drawers three times. In the end the pans live next to the oven and the glasses near the sink, which seems obvious now.

## Week 12

Done. The last payment went to Hartley Builders, and the final cost came to 21,700 GBP, which is 3,700 GBP more than the original budget of 18,000 GBP. The leak repair of 1,150 GBP was about a third of the increase, and the rest was the better worktop and the under-cabinet lights. It took twelve weeks instead of ten. Still, I am very happy: the kitchen is bright, easy to clean, and finally big enough for the whole family to cook together. We had a dinner for friends on Saturday to celebrate, and nobody wanted to leave the kitchen. I wrote a thank-you note to the crew of Hartley Builders and left a box of chocolates for Hannah, who had kept her patience through the leak, the delay and the tile drama.

## Lessons

- Keep at least 10 percent of the budget for surprises, especially in an old house.
- Check hidden pipes before the cabinets are ordered.
- Choose the tiles last, but order them first.
"""

COMPOSTING = r"""# Composting at home

Composting turns kitchen and garden waste into dark, crumbly soil that you can mix into beds and pots. It needs air, moisture and the right mix of ingredients.

## Greens and browns

- **Greens** are wet and rich in nitrogen: vegetable scraps, coffee grounds, tea leaves, fresh grass cuttings.
- **Browns** are dry and rich in carbon: dry leaves, cardboard, straw, egg boxes, paper without ink.

Aim for about 1 part greens to 3 parts browns by volume. Too many greens make the pile wet and smelly. Too many browns make it slow.

## How to build the pile

1. Start with a layer of coarse twigs at the bottom for air flow.
2. Add greens and browns in alternating layers. Chop the big pieces first, because small pieces rot faster.
3. Keep the pile as damp as a wrung-out sponge. If it is dry, add water. If it is soggy, add more browns.
4. Cover it loosely to keep out heavy rain.

## Turning

Turn the pile every two weeks with a fork. This brings in air and mixes the outside with the warm middle. A healthy pile feels warm in the center.

## When is it ready?

In 3 to 6 months the material is dark, smells like forest soil and no longer shows the original scraps. Sieve it and use it in the beds.

## What not to add

No meat, fish or dairy, because they attract rats and smell bad. Also avoid cooked food, diseased plants, and weeds with seeds.
"""

RUNNING_PLAN = r"""# 8-week plan for a 10 km race

Race day: Sunday 19 October 2025. Three runs per week (an easy run, one interval session and a long run). The other four days are rest days or a gentle walk. Run the easy runs slowly enough to be able to talk.

### Week 1

| Run | Session |
|---|---|
| Easy | 4 km |
| Intervals | 5 x 2 min fast, 2 min walk |
| Long | 5 km |

### Week 2

| Run | Session |
|---|---|
| Easy | 4 km |
| Intervals | 6 x 2 min fast, 2 min walk |
| Long | 6 km |

### Week 3

| Run | Session |
|---|---|
| Easy | 5 km |
| Intervals | 5 x 400 m, 90 s rest |
| Long | 7 km |

### Week 4

| Run | Session |
|---|---|
| Easy | 5 km |
| Intervals | 6 x 400 m, 90 s rest |
| Long | 8 km |

### Week 5

| Run | Session |
|---|---|
| Easy | 5 km |
| Intervals | 5 x 600 m, 2 min rest |
| Long | 9 km |

### Week 6

| Run | Session |
|---|---|
| Easy | 6 km |
| Intervals | 4 x 800 m, 2 min rest |
| Long | 10 km |

### Week 7

| Run | Session |
|---|---|
| Easy | 6 km |
| Intervals | 4 x 800 m, 2 min rest |
| Long | 11 km |

### Week 8 (race week)

| Run | Session |
|---|---|
| Easy | 4 km |
| Intervals | 3 x 400 m, relaxed |
| Race | 10 km on Sunday 19 October |

Eat well, sleep well and do not try anything new on race day.
"""

MORTGAGE = r"""# Mortgage comparison

I need a loan of 240,000 GBP over 25 years. These are the three offers I received.

| Offer | Rate | Type | Fee | Monthly payment |
|---|---|---|---|---|
| Bank A | 4.1 percent | Fixed for 5 years | none | 1,280.10 GBP |
| Bank B | 3.9 percent | Fixed for 2 years | 999 GBP | 1,253.59 GBP |
| Bank C | 4.6 percent | Variable | none | 1,347.66 GBP |

The monthly payments are calculated as if the rate stayed the same for the whole 25 years. After the fixed period ends, the rate of Bank A and Bank B will change.

## Thoughts

- **Bank B** has the lowest payment, about 26 GBP a month less than Bank A. Over the 2 years that saves roughly 630 GBP, but the 999 GBP fee cancels that out. After two years I would have to find a new deal, with unknown rates and probably more fees.
- **Bank C** is the most expensive from the first day, and the variable rate can move at any time. That is a risk I do not want.
- **Bank A** costs a little more per month than Bank B, but the payment is fixed for 5 years and there is no fee.

## Decision

Bank A, for stability. I can plan the monthly budget for five years and do not have to remortgage in two years. I will check again in year four to see which rates are available.
"""

NEW_YEAR_GOALS = r"""# New year goals 2025

1. Read 20 books. About one every two and a half weeks, and not only non-fiction.
2. Run a 10 km race. Start in spring with three short runs a week.
3. Save 15 percent of my income every month, automatically on payday.
4. Learn basic Japanese before the Kyoto trip in April: greetings, numbers, ordering food and reading the two syllable alphabets.
5. Call my parents every Sunday, even if it is only for ten minutes.

I will check my progress on the first Sunday of every month and write one line for each goal.
"""

LISBON_WEEKEND = r"""# Lisbon weekend itinerary - 3 days in March

## Day 1 - Baixa and Chiado

- Arrive and drop the bags at the hotel near Rossio square.
- Walk through the grid of streets of the Baixa down to the big riverside square, Praca do Comercio.
- Climb up to Chiado for the bookshops, the old cafes and a pastry for the afternoon.
- Dinner in a small tasca with grilled fish.

## Day 2 - Belem

- Take the tram or train to Belem in the morning.
- Visit the Belem tower, the monastery with its cloister, and the monument to the explorers.
- Have the famous custard tarts at the old bakery, early to avoid the queue.
- Walk back along the river in the afternoon. In the evening, see a fado performance in the Alfama.

## Day 3 - LX Factory and sunset

- Spend the morning at LX Factory, a former factory with shops, cafes and a huge bookstore.
- Lunch at one of the food stalls in the market hall.
- Sunset at a miradouro, one of the many viewpoints over the city. A good choice is the one in the Graca district, with a clear view over the roofs and the river.
- Fly home the next morning.

## Tips

- Buy a rechargeable transport card on arrival. It works on the metro, trams, buses and ferries, and it is much cheaper than single tickets.
- Bring comfortable shoes with a good sole. The hills are steep and the stone pavements are slippery when wet.
- March can be rainy, so pack a light rain jacket.
"""

ICELAND_ROAD_TRIP = r"""# Iceland Ring Road itinerary - 10 days in September

We drive the full Ring Road in a 4x4 rental car, anticlockwise from Reykjavik. About 1,400 km in total, so no more than three hours of driving on most days.

## Route

1. **Reykjavik**: pick up the car and spend the day in the city.
2. **Golden Circle**: Thingvellir National Park, the Geysir area and the Gullfoss waterfall.
3. **South coast**: the waterfalls Seljalandsfoss and Skogafoss, then **Vik** with its black sand beach and basalt columns.
4. **Skaftafell**: a hike toward the glacier tongue.
5. **Jokulsarlon glacier lagoon**: icebergs floating to the sea, and the diamond beach with pieces of ice on black sand.
6. **Eastfjords**: a winding coastal road through small fishing villages.
7. **Myvatn**: volcanic craters, the lava fields of Dimmuborgir, and the hot spring baths.
8. **Akureyri**: the small northern capital, and a whale watching tour from nearby Husavik.
9. **Snaefellsnes peninsula**: Kirkjufell mountain, the black church at Budir, and the lava coast.
10. **Back to Reykjavik**: return the car, last dinner, and a swim in a geothermal pool.

## Practical notes

- Rent a 4x4 car with insurance for gravel and ash. Some highland roads are only open with such a vehicle.
- Book the guesthouses early. September is still busy.
- Fuel stations can be far apart in the east, so fill up when you can.
- Check the weather and road conditions every morning.
"""

JAPAN_RAIL_PASS = r"""# Japan Rail Pass notes

- The pass is for 7 days of travel. It must be bought before arriving in Japan, and the exchange order is turned into the real pass at a station office in the country.
- It is valid on most Shinkansen (bullet trains) and on JR local lines, except the Nozomi and Mizuho trains. Take the Hikari or Kodama trains instead, which only add a little to the journey time.
- Seat reservations are made at ticket offices, and they are free with the pass. In the busy seasons it is wise to reserve a seat a day ahead.
- Tokyo to Kyoto takes about 2 hours 15 minutes by Hikari.
- Check whether the pass pays off: for one return journey from Tokyo to Kyoto, single tickets can be cheaper.
- Show the pass at the manned gate instead of using the ticket machines.
"""

LIBRARY_EVENTS = r"""# Greenfield Library - events, spring 2026

Everything is free and takes place at the main library on Park Street unless it says otherwise. No booking is needed, except for the workshop.

## Every week

**Children's story hour**, every Saturday at 10:00. The new children's librarian reads picture books and leads songs and games. It is for children aged 3 to 7, and parents are welcome to stay.

## March

**E-book workshop for seniors**, Thursday 12 March at 14:00. Learn how to borrow e-books and audiobooks with a tablet or a phone. Bring your own device and your library card, and the volunteers will help you set it up. Places are limited to 12 people, so please register at the front desk.

## April

**Local history talk**, Thursday 2 April at 18:30. A local historian tells the story of the old mill and the families who worked there, with photographs from the library's archive. Tea and biscuits afterwards.

**Book swap**, Saturday 25 April from 10:00 to 15:00. Bring up to five books you have read and take home others. Books that nobody wants will go to the charity shop on Church Road.

## Opening hours

The library is open Monday to Friday from 9:00 to 19:00 and on Saturday from 9:00 to 16:00. It is closed on Sundays.
"""

# ----------------------------------------------------------------------------- all documents

DOCUMENTS: list[TextDoc | DocxDoc | PdfDoc] = [
    # TXT
    TextDoc("work/meetings/meeting-notes-q3-planning.txt", MEETING_NOTES),
    TextDoc("home/recipes/recipe-sourdough-bread.txt", SOURDOUGH),
    TextDoc("home/bike/bike-maintenance-checklist.txt", BIKE_MAINTENANCE),
    TextDoc("personal/reviews/cafe-review.txt", CAFE_REVIEW, encoding="cp1252"),
    TextDoc("work/incidents/server-incident-report.txt", INCIDENT_REPORT),
    TextDoc("travel/packing-list-iceland.txt", ICELAND_PACKING, encoding="utf-8-sig"),
    TextDoc("work/meetings/meeting-notes-q4-planning.txt", MEETING_NOTES_Q4),
    TextDoc("work/meetings/one-on-one-notes-priya.txt", ONE_ON_ONE_PRIYA),
    TextDoc("work/invoices/receipt-office-chairs.txt", RECEIPT_CHAIRS),
    TextDoc("work/incidents/incident-report-INC-4502.txt", INCIDENT_4502),
    TextDoc("work/hr/remote-work-request.txt", REMOTE_WORK_REQUEST),
    TextDoc("home/recipes/recipe-banana-bread.txt", BANANA_BREAD),
    TextDoc("home/recipes/recipe-vegan-chili.txt", VEGAN_CHILI),
    TextDoc("home/manuals/washing-machine-error-codes.txt", WASHER_ERRORS),
    TextDoc("home/apartment/utility-bill-electricity-2025-01.txt", ELECTRICITY_BILL),
    TextDoc("home/garden/houseplant-watering-schedule.txt", HOUSEPLANTS),
    TextDoc("personal/finance/tax-return-checklist-2025.txt", TAX_CHECKLIST),
    TextDoc("personal/reviews/book-review-the-quiet-hours.txt", BOOK_REVIEW),
    TextDoc(
        "personal/reviews/restaurant-review-trattoria.txt", TRATTORIA_REVIEW, encoding="cp1252"
    ),
    TextDoc("personal/notes/dentist-appointment.txt", DENTIST),
    TextDoc("travel/packing-list-beach-holiday.txt", BEACH_PACKING, encoding="utf-8-sig"),
    TextDoc("travel/hotel-reservation-kyoto.txt", HOTEL_KYOTO),
    TextDoc("travel/camping-gear-list.txt", CAMPING_GEAR),
    TextDoc("travel/travel-journal-portugal.txt", PORTUGAL_JOURNAL),
    TextDoc("community/neighborhood-association-agenda.txt", ASSOCIATION_AGENDA),
    # MD
    TextDoc("tech/python-virtual-environments.md", PYTHON_VENV),
    TextDoc("personal/habit-tracking.md", HABITS),
    TextDoc("travel/kyoto-itinerary.md", KYOTO),
    TextDoc("tech/git-cheatsheet.md", GIT_CHEATSHEET),
    TextDoc("home/garden/growing-tomatoes.md", TOMATOES),
    TextDoc("study/math/linear-algebra-study-plan.md", LINEAR_ALGEBRA),
    TextDoc("work/meetings/retrospective-checkout-launch.md", RETRO_CHECKOUT),
    TextDoc("work/incidents/postmortem-dns-outage.md", POSTMORTEM_DNS),
    TextDoc("tech/docker-compose-notes.md", DOCKER_COMPOSE),
    TextDoc("tech/sql-window-functions.md", SQL_WINDOW),
    TextDoc("tech/regex-cheatsheet.md", REGEX_CHEATSHEET),
    TextDoc("tech/ssh-keys-setup.md", SSH_KEYS),
    TextDoc("tech/bash-scripting-notes.md", BASH_NOTES),
    TextDoc("study/ml/exam-notes-gradient-descent.md", EXAM_GRADIENT),
    TextDoc("study/ml/transformers-reading-notes.md", TRANSFORMERS_NOTES),
    TextDoc("study/math/probability-cheat-sheet.md", PROBABILITY_SHEET),
    TextDoc("study/biology/cell-biology-summary.md", CELL_BIOLOGY),
    TextDoc("home/recipes/recipe-tomato-soup.md", RECIPE_TOMATO_SOUP),
    TextDoc("home/recipes/meal-plan-week-12.md", MEAL_PLAN),
    TextDoc("home/apartment/moving-checklist.md", MOVING_CHECKLIST),
    TextDoc("home/apartment/kitchen-renovation-log.md", KITCHEN_LOG),
    TextDoc("home/garden/composting-guide.md", COMPOSTING),
    TextDoc("personal/health/running-training-plan-10k.md", RUNNING_PLAN),
    TextDoc("personal/finance/mortgage-comparison.md", MORTGAGE),
    TextDoc("personal/new-year-goals-2025.md", NEW_YEAR_GOALS),
    TextDoc("travel/lisbon-weekend-itinerary.md", LISBON_WEEKEND),
    TextDoc("travel/iceland-road-trip-itinerary.md", ICELAND_ROAD_TRIP),
    TextDoc("travel/japan-rail-pass-notes.md", JAPAN_RAIL_PASS),
    TextDoc("community/library-events-spring-2026.md", LIBRARY_EVENTS),
    # DOCX
    DocxDoc(
        "work/invoices/invoice-INV-2024-11.docx",
        "Invoice INV-2024-11",
        [
            "Northwind Design Studio, 14 Harbor Street, Bristol.",
            "Billed to: Riverside Bakery Ltd.",
            "Invoice date: 30 November 2024. Payment due: 30 December 2024.",
            [
                ["Description", "Hours", "Rate (EUR)", "Amount (EUR)"],
                ["Logo redesign", "12", "65.00", "780.00"],
                ["Menu layout, 4 pages", "6", "65.00", "390.00"],
                ["Printing coordination", "2", "57.25", "114.50"],
                ["Total", "", "", "1,284.50"],
            ],
            "Please pay by bank transfer within 30 days and use the invoice number INV-2024-11 as the payment reference.",
        ],
    ),
    DocxDoc(
        "home/apartment/apartment-lease-summary.docx",
        "Apartment lease - key terms",
        [
            "Property: two-bedroom apartment on the third floor, 88 Elm Avenue, unit 3B.",
            "Tenant: J. Rivera. Landlord: Elm Avenue Properties LLC.",
            [
                ["Term", "Value"],
                ["Monthly rent", "1,450 USD, due on the 1st"],
                ["Security deposit", "2,900 USD (two months)"],
                ["Lease period", "1 March 2025 to 28 February 2026"],
                ["Notice to leave", "60 days, in writing"],
                ["Pets", "One cat allowed, 300 USD pet deposit"],
                ["Late fee", "50 USD after the 5th of the month"],
            ],
            "The landlord is responsible for repairs to heating, plumbing and appliances. The tenant replaces light bulbs and smoke alarm batteries. Subletting is not allowed without written permission.",
        ],
    ),
    DocxDoc(
        "work/hr/job-offer-letter.docx",
        "Offer of employment",
        [
            "Dear Alex Morgan,",
            "We are pleased to offer you the position of Data Engineer in our Analytics team, reporting to Sara Kim, Head of Data.",
            "Your start date is 3 February 2025. The role is hybrid, with two days per week in the Manchester office.",
            [
                ["Item", "Details"],
                ["Base salary", "62,000 GBP per year"],
                ["Annual bonus", "Up to 10 percent, based on company results"],
                ["Holiday", "27 days plus public holidays"],
                ["Pension", "5 percent employer contribution"],
                ["Probation", "3 months"],
            ],
            "Please confirm your acceptance by signing and returning this letter by 20 December 2024.",
            "We look forward to working with you.",
        ],
    ),
    DocxDoc(
        "study/biology/lab-report-photosynthesis.docx",
        "Lab report: light intensity and the rate of photosynthesis",
        [
            "Aim: to measure how light intensity affects the rate of photosynthesis in the pondweed Elodea.",
            "Method: a sprig of Elodea was placed in a test tube of water with 1 percent sodium bicarbonate. A lamp was moved to different distances from the tube, and the oxygen bubbles released in one minute were counted. Each distance was repeated three times.",
            [
                [
                    "Distance from lamp (cm)",
                    "Trial 1",
                    "Trial 2",
                    "Trial 3",
                    "Mean bubbles per minute",
                ],
                ["10", "42", "45", "43", "43.3"],
                ["20", "30", "28", "31", "29.7"],
                ["30", "18", "20", "19", "19.0"],
                ["40", "11", "10", "12", "11.0"],
                ["50", "6", "7", "6", "6.3"],
            ],
            "Conclusion: the rate of photosynthesis increased as the lamp moved closer, roughly following an inverse square relationship with distance. At 10 cm the rate may have been limited by carbon dioxide rather than by light.",
            "Limitations: the lamp also warmed the water, which could have increased the rate independently of the light.",
        ],
    ),
    DocxDoc(
        "community/solar-panel-project-proposal.docx",
        "Proposal: rooftop solar panels for the community center",
        [
            "The community center spends about 9,800 EUR per year on electricity. This proposal is to install a 30 kWp rooftop solar system to cut that cost and reduce emissions.",
            "The expected yield is 33,000 kWh per year, covering roughly 70 percent of the building's consumption.",
            [
                ["Budget item", "Cost (EUR)"],
                ["Panels (72 units)", "16,200"],
                ["Inverter and wiring", "5,400"],
                ["Mounting and installation", "7,900"],
                ["Permits and grid connection", "1,500"],
                ["Total", "31,000"],
            ],
            "At current electricity prices the payback period is about 4.5 years.",
            "Two local grants could cover up to 40 percent of the cost. Applications close on 31 March.",
        ],
    ),
    DocxDoc(
        "work/events/conference-agenda.docx",
        "DataOps Summit 2025 - Day 1 agenda",
        [
            "Venue: Lakeside Convention Center, Hall B. Date: 9 October 2025.",
            [
                ["Time", "Session", "Speaker"],
                ["09:00", "Opening keynote: the state of data pipelines", "Laura Chen"],
                ["10:00", "Testing data pipelines like software", "Omar Haddad"],
                ["11:00", "Coffee break", ""],
                ["11:30", "Streaming versus batch: when to choose which", "Ingrid Larsen"],
                ["12:30", "Lunch", ""],
                ["13:30", "Panel: data quality in practice", "Various"],
                ["15:00", "Workshop: building a lakehouse with open table formats", "Ravi Patel"],
                ["17:00", "Closing remarks", "Laura Chen"],
            ],
            "Slides will be shared with all attendees after the event.",
        ],
    ),
    DocxDoc(
        "work/meetings/board-meeting-minutes-2025-03.docx",
        "Brightpath Analytics - Board meeting minutes, 18 March 2025",
        [
            "Present: the three founders, two investor directors and the head of finance. Apologies: none. The meeting opened at 10:00 and closed at 12:10.",
            "Finance. The head of finance reported that the cash runway is 14 months at the current spending rate. Revenue grew in line with the plan, and no unexpected costs were reported. The board asked for a monthly runway update until the funding round is complete.",
            "Funding. After a long discussion the board decided to start raising a Series A round of 8 million USD in Q3 2025. The money would be used to double the engineering team and to open an office in Berlin. A shortlist of five investors will be prepared during the summer.",
            "Compliance. The board appointed Elena Marsh as the new data protection officer. She will report directly to the board twice a year and will review the data processing agreements with our customers.",
            [
                ["Decision", "Owner", "Due date"],
                [
                    "Prepare the Series A pitch deck and the data room",
                    "Chief executive",
                    "30 June 2025",
                ],
                [
                    "Shortlist five investors for first meetings",
                    "Chair of the board",
                    "31 July 2025",
                ],
                [
                    "Publish the data protection officer's contact details",
                    "Elena Marsh",
                    "11 April 2025",
                ],
                [
                    "Send a monthly runway report to the board",
                    "Head of finance",
                    "Monthly, from April 2025",
                ],
            ],
            "Any other business: the next board meeting will take place on 17 June 2025. The minutes were approved by all directors present.",
        ],
    ),
    DocxDoc(
        "work/invoices/invoice-INV-2024-12.docx",
        "Invoice INV-2024-12",
        [
            "Northwind Design Studio, 14 Harbor Street, Bristol.",
            "Billed to: Harbor Fitness Club.",
            "Invoice date: 15 December 2024. Payment due: 15 January 2025.",
            [
                ["Item", "Quantity", "Amount (EUR)"],
                ["Website banner set", "1", "900.00"],
                ["Social media templates", "10", "750.00"],
                ["Photo retouching", "1", "390.00"],
                ["Total", "", "2,040.00"],
            ],
            "Project description: the banner set contains five web banners in different sizes for the home page and for the seasonal campaign of the club. The ten social media templates cover posts, stories and event announcements, and are delivered as editable files. The photo retouching covers 24 photographs of the new gym and its equipment, with color correction and the removal of distracting objects.",
            "Payment is by bank transfer. Please quote the payment reference INV-2024-12 so that we can match your transfer to this invoice. Questions about the invoice can be sent to the studio office during working hours. A late payment fee of 5 percent applies if the invoice is paid more than 30 days after the due date.",
        ],
    ),
    DocxDoc(
        "work/finance/expense-report-berlin-trip.docx",
        "Expense report - client visit in Berlin",
        [
            "Employee: Alex Morgan. Purpose: client visit in Berlin, 4-6 November 2025. Currency: EUR.",
            [
                ["Expense", "Details", "Amount (EUR)"],
                ["Train tickets", "Return journey, second class", "186.00"],
                ["Hotel", "3 nights, arriving the evening before the first meeting", "417.00"],
                ["Meals", "Dinners and one working lunch", "96.50"],
                ["Local transport", "Metro and tram day passes", "24.00"],
                ["Total", "", "723.50"],
            ],
            "Purpose of the trip: two days of workshops with the client's data team about the migration of their reporting pipelines, and a half day for the review of the project plan. The train was chosen instead of a flight because the journey time is similar and the cost is lower. The hotel was within walking distance of the client's office.",
            "All receipts are attached to this report. No alcohol or personal items are included. Meals above 25 EUR per person are explained in the details column.",
            "Approved by: Sara Kim, Head of Data. The amount will be reimbursed with the November salary.",
        ],
    ),
    DocxDoc(
        "work/hr/performance-review-2025.docx",
        "Annual performance review 2025 - Alex Morgan",
        [
            "Role: Data Engineer, Analytics team. Reviewer: Sara Kim. Review period: January to December 2025.",
            "Summary: Alex had a very strong year. The nightly ETL now runs on the new orchestrator, pipeline failures were cut sharply, and Alex has become a reliable person for the team to ask about data quality.",
            [
                ["Goal", "Status", "Comment"],
                [
                    "Migrate the nightly ETL to the new orchestrator",
                    "Done",
                    "Finished two weeks early with no missed runs",
                ],
                [
                    "Cut pipeline failures by half",
                    "Done",
                    "Failures fell from 12 to 5 per month",
                ],
                [
                    "Mentor a junior engineer",
                    "In progress",
                    "Weekly sessions continue into next year",
                ],
            ],
            "Overall rating: exceeds expectations.",
            "Compensation: a salary increase of 6 percent applies from 1 January 2026.",
            "Strengths: Alex communicates clearly during incidents, writes documentation that others actually use, and is patient when explaining things to colleagues. Area to develop: Alex sometimes takes on too much and should say no earlier when the plan is already full.",
            "Next year's focus: data contracts for the three most critical sources, and a talk at an internal meetup.",
        ],
    ),
    DocxDoc(
        "work/contracts/freelance-contract-web-design.docx",
        "Freelance agreement - website design",
        [
            "This agreement is made between Mira Kowalski Web Design (the designer) and Riverside Bakery Ltd. (the client), dated 10 March 2025.",
            "Scope. The designer will create a new website for the client with 5 pages: home, menu, about us, contact and a page for events. The site includes an online ordering form for pre-orders of cakes and bread.",
            [
                ["Term", "Agreed"],
                ["Fee", "4,800 EUR in total"],
                ["Payment", "50 percent upfront, 50 percent on launch"],
                ["Revisions", "Two rounds of revisions are included"],
                ["Delivery", "Launch within ten weeks of the first payment"],
            ],
            "Copyright. The copyright in the finished design transfers to the client on receipt of the final payment. Until then, the designer keeps all rights.",
            "Termination. Either party may end this agreement with 14 days' written notice. Work done until then is paid in proportion.",
            "Materials. The client supplies the text, the photographs and the logo. The designer chooses fonts and colors that fit the brand of the client, and delivers the site on the hosting account of the client.",
            "Signed by both parties on the date above.",
        ],
    ),
    DocxDoc(
        "tech/api-design-guidelines.docx",
        "Internal REST API design guidelines",
        [
            "These guidelines apply to every new internal HTTP service. They keep our interfaces predictable, so that a developer who knows one service can guess how another one works.",
            "Resources. Use plural nouns in URLs, for example /v1/customers and /v1/customers/42/orders. Do not put verbs in the path; the HTTP method describes the action.",
            "Versioning. Put the version in the path, starting with /v1/. A breaking change needs a new version, and the old version stays available for at least six months.",
            "Pagination. List endpoints use cursor-based pagination. The default page size is 50 and the maximum is 200. The response contains a next cursor, and the client sends it back to get the following page.",
            "Errors. Return errors as JSON with a code and a message, for example a machine-readable code like order_not_found and a short human-readable text. Never return a stack trace.",
            "Time. All timestamps are in ISO 8601 and in UTC, for example 2025-06-03T04:40:00Z.",
            [
                ["Status code", "Use it when"],
                ["200 OK", "A request succeeded and returns data"],
                ["201 Created", "A new resource was created"],
                ["204 No Content", "A request succeeded and there is nothing to return"],
                ["400 Bad Request", "The request is malformed or fails validation"],
                ["401 Unauthorized", "The caller is not authenticated"],
                ["403 Forbidden", "The caller is known but not allowed"],
                ["404 Not Found", "The resource does not exist"],
                ["409 Conflict", "The request clashes with the current state"],
                ["429 Too Many Requests", "The caller exceeded the rate limit"],
                ["500 Internal Server Error", "Something unexpected broke on our side"],
            ],
        ],
    ),
    DocxDoc(
        "study/math/calculus-homework-3.docx",
        "Calculus homework 3 - integration by parts",
        [
            "Use the rule: the integral of u dv equals u v minus the integral of v du. Write all integrals in plain text, and add the constant C.",
            [
                ["Problem", "Integral", "Answer"],
                ["1", "integral of x e^x dx", "x e^x - e^x + C"],
                ["2", "integral of x sin x dx", "-x cos x + sin x + C"],
                ["3", "integral of ln x dx", "x ln x - x + C"],
                ["4", "integral of x^2 e^x dx", "x^2 e^x - 2x e^x + 2 e^x + C"],
            ],
            "Note: problem 4 needs integration by parts twice. After the first step you get 2 times the integral of x e^x dx, which is problem 1.",
            "For problem 3, write ln x as 1 times ln x, with u = ln x and dv = dx.",
            "Check each answer by taking the derivative; it must give back the original function.",
        ],
    ),
    DocxDoc(
        "study/biology/lab-report-enzyme-activity.docx",
        "Lab report: temperature and the activity of catalase",
        [
            "Question: how does temperature change the speed at which the enzyme catalase breaks down hydrogen peroxide?",
            "Procedure: catalase was taken from fresh potato, by crushing a piece of potato in a little water. Equal amounts of the extract and of hydrogen peroxide solution were mixed in test tubes that had been kept in water baths for ten minutes. The oxygen released made a foam, and its height in millimeters was measured after one minute.",
            [
                ["Temperature (degrees C)", "Foam height (mm)"],
                ["10", "12"],
                ["20", "25"],
                ["30", "38"],
                ["37", "52"],
                ["45", "30"],
                ["60", "3"],
            ],
            "Result: the foam grew with the temperature until 37 degrees C, where activity was highest. At 45 degrees C the foam was smaller, and at 60 degrees C it was almost zero.",
            "Explanation: heat makes molecules move faster, so the enzyme and its substrate meet more often. Above the optimum, the enzyme loses its shape. This is denaturation, and the active site no longer fits the substrate, so the reaction nearly stops at 60 degrees C.",
            "Possible errors: the potato pieces were not of identical size, and the tubes cooled slightly while they were carried to the table.",
        ],
    ),
    DocxDoc(
        "study/thesis/thesis-proposal-data-pipelines.docx",
        "Testing data pipelines like software: a study of failure causes",
        [
            "MSc thesis proposal. Author: Alex Morgan. Programme: MSc in Data Engineering. Supervisor: Dr. Helen Brandt. Planned submission: June 2026.",
            "1. Background",
            "Data pipelines move raw data from many sources into warehouses, dashboards and models. When a pipeline fails or silently produces wrong numbers, the cost can be large: a wrong dashboard drives a wrong decision, and a late report can block a business process. Despite this, the way pipelines are tested is far less mature than the way application code is tested. Software teams routinely run unit tests, integration tests and continuous integration. Many data teams still rely on manual checks, on a few row-count alerts, or on users who notice that something looks odd.",
            "The topic of this proposal was inspired by the talk 'Testing data pipelines like software' given by Omar Haddad at the DataOps Summit 2025. The talk argued that most pipeline failures are not exotic, and that a small set of software engineering practices could prevent many of them. This thesis tries to test that claim with data instead of opinion.",
            "Three ideas are important for the work. First, a data contract is an explicit agreement between the owner of a data source and its consumers: which columns exist, which types they have, which values are allowed and how fresh the data must be. Second, a pipeline unit test checks one transformation on a small, hand-made input, without reading from real systems. Third, a failure cause is the underlying reason for an incident, as opposed to its visible symptom. For example, the symptom may be an empty report, and the cause may be a renamed column in a source table.",
            "Existing research on this topic is thin. Studies of software bugs are plentiful, but studies of data pipeline incidents are mostly blog posts and conference talks. Surveys of practitioners report that schema changes, late data and unclear ownership are common problems, but they rarely count how often each cause appears in real incidents or whether a specific practice would have prevented it.",
            "The practical motivation comes from my own work as a data engineer. In my team, the same kinds of incidents come back again and again: a source team renames a column without telling anybody, a file arrives late and the job runs on yesterday's data, or a join silently drops rows because a key has changed its format. Each time, the team writes a post-incident review, adds a note to the wiki and moves on. After a year, nobody can say which of these problems cost the most time, or which small change would have prevented the most pain. A study that counts causes across several companies can make such decisions less dependent on intuition.",
            "There is also a gap in tooling. Testing frameworks for data exist, and several open-source projects can check column types, null rates or value ranges. However, teams adopt them unevenly, and there is little evidence on which checks give the most value for the effort. A thesis cannot settle this question for the whole field, but it can provide a first evidence-based ranking from a well-defined sample, and it can describe the method clearly enough that others can repeat it with their own incident archives.",
            "2. Research questions",
            "RQ1. What are the most frequent root causes of failures in production data pipelines, based on written incident reports?",
            "RQ2. For each frequent cause, which testing or validation practice (unit tests, data contracts, monitoring checks) could have detected it before it reached the consumers?",
            "RQ3. In a real pipeline, how many of the failures that happened in the past would a combination of data contracts and unit tests have caught, and at what cost in development effort?",
            "The answers to these questions should give data teams a priority list: which practice to adopt first, and what to expect from it.",
            "The questions are ordered on purpose. RQ1 describes the problem, RQ2 links problems to remedies on paper, and RQ3 checks the link in practice. If RQ1 shows that most failures come from causes that no testing practice can reach, such as hardware faults in a provider's data center, then the thesis will say so, and the conclusion will be that testing is only one part of reliability. A negative result of this kind would still be a useful result.",
            "Scope. The study looks at batch and micro-batch pipelines that load data into an analytical warehouse. Real-time streaming systems, machine-learning training pipelines and manual spreadsheet workflows are outside the scope, because their failure modes and their tooling are very different. The study also does not try to measure the financial cost of incidents, since the reports rarely contain reliable numbers.",
            "3. Method",
            "The study has two phases.",
            "Phase one is an analysis of 200 incident reports from 4 companies. The companies have agreed to share anonymized post-incident reviews written between 2022 and 2025. Each report will be coded by two raters. The coding scheme has three parts: the root cause (for example schema change, late arrival, logic bug, infrastructure failure, human error in configuration), the stage where the failure appeared (extraction, transformation, loading or serving), and the way in which it was detected (automatic alert, failed job, consumer complaint). The agreement between the raters will be measured with Cohen's kappa, and disagreements will be settled in a short discussion. Reports that lack enough detail will be dropped, and their number will be reported.",
            "Phase two is a case study. One of the four companies has offered a pipeline of medium size for an experiment. The study team will first record the failure history of the pipeline for the last 18 months. Then it will add data contracts for the five most important sources and unit tests for the main transformations. Finally, the team will replay the historical failures against the new checks to see how many would have been caught. The effort for writing the contracts and tests will be tracked in hours.",
            "Analysis. For phase one, the main results will be a frequency table of root causes, a cross-table of causes against pipeline stages, and a comparison of the detection methods. Each cause will be linked to the practices that could have caught it: a data contract for schema changes, a unit test for logic bugs, a freshness check for late data. Where several practices would help, the report will list all of them. The numbers will be given with confidence intervals, because the sample is small, and no claim will be made about companies outside the sample.",
            "For phase two, the main outcome is the share of historical failures that the new contracts and tests would have caught, and the second outcome is the effort in hours. A third, softer outcome is the experience of the team, collected with two short interviews with the engineers at the beginning and at the end of the case study. The interviews will follow a fixed list of questions and will be recorded only with permission.",
            "All the data from companies will be anonymized. Names of people, customers and internal systems are removed before the reports leave the company, and the raw reports are stored on an encrypted disk. The thesis will describe results only in aggregate.",
            "4. The case study company",
            "The company in the case study is a logistics software provider. Its pipeline collects shipment events from scanners, trucks and partner systems and loads them into a warehouse that feeds customer dashboards. The case-study company processes 2 million events per day, with peaks on Monday mornings and before holidays. The pipeline has 14 transformation steps and 9 upstream sources, three of them owned by external partners. A team of six people maintains it, and there is an on-call rotation.",
            "This pipeline is suitable for the experiment for three reasons. It is large enough that failures happen regularly, it is small enough that the team knows every step, and the company has kept a clear record of incidents for 18 months. In addition, the team is open to changing how they test, which is not always the case.",
            "Part of the data contracts in the case study will be written with an open-source contract format, so that they can be reused after the project. The unit tests will use small, synthetic input tables and will run in the continuous integration system of the company in less than two minutes, because a test that takes too long will not be run by the engineers.",
            "5. Timeline",
            [
                ["Period", "Activity"],
                [
                    "October 2025",
                    "Literature review and ethics approval; contracts with the companies",
                ],
                [
                    "November - December 2025",
                    "Collect the 200 incident reports and design the coding scheme",
                ],
                ["January - February 2026", "Coding of the reports and the inter-rater check"],
                ["March 2026", "Analysis of phase one and first draft of the results chapter"],
                ["April 2026", "Case study: contracts and unit tests for the pipeline"],
                ["May 2026", "Replay of past failures and the effort analysis"],
                ["June 2026", "Writing, revision and submission"],
            ],
            "6. Risks",
            "Access to data. The reports are confidential. If a company withdraws, the sample could fall below 200. Mitigation: five further companies have already been contacted as a reserve, and the minimum acceptable sample is set at 150 reports.",
            "Quality of the reports. Incident reports are written by engineers under pressure, and many describe the symptom instead of the cause. Mitigation: a detail threshold in the coding scheme, and an extra category for reports where the cause is not clear.",
            "Bias in the case study. Replaying old failures is easier than predicting new ones, because we know in advance what went wrong. The tests may therefore look better than they would be in reality. Mitigation: the thesis will say so openly, and the contracts will be written by a person who did not read the incident history in detail.",
            "Time. The coding of 200 reports is slow work. Mitigation: a pilot with 20 reports in November will give a realistic estimate of the time, and the scheme can be simplified if needed.",
            "Ethics and confidentiality. Before any report is shared, each company will sign an agreement that sets out what will be published. The university's ethics committee will be asked to review the interview part of the study. Raw material will be deleted at the end of the project, and the coding sheets, which contain no company names, will be kept for the examiners.",
            "7. Expected contribution",
            "The thesis should provide a first quantitative picture of why pipelines fail, an estimate of how much of that can be prevented by two inexpensive practices, and a reusable coding scheme for incident reports. The results will be shared with the participating companies and with the community of the DataOps Summit.",
            "For practitioners, the most useful outcome will be a short list of checks, in order of priority, that a team with limited time can add first. For researchers, the outcome will be an open question list: which causes could not be assigned to any practice, and which of them might be addressed by better tools in the future. I also plan to publish a short article for practitioners after the defense, written in plain language and with the coding scheme attached.",
            "References (plain text, invented for this proposal)",
            "[1] J. Aldridge and P. Ness, Failure Patterns in Batch Data Systems, Journal of Data Operations, 2023.",
            "[2] M. Okonkwo, Data Contracts in Practice: A Practitioner Survey, Proceedings of the Data Engineering Workshop, 2024.",
            "[3] L. Sorensen, Unit Testing for Analytical Transformations, Software Quality Review, 2022.",
            "[4] H. Brandt, Quality Assurance for Data-Intensive Systems, technical report, 2021.",
        ],
    ),
    DocxDoc(
        "home/insurance/travel-insurance-certificate.docx",
        "Annual multi-trip travel insurance - certificate",
        [
            "Certificate number: TI-5521-2025. The policy covers unlimited trips during the period of cover. Period of cover: 1 May 2025 to 30 April 2026.",
            [
                ["Benefit", "Limit", "Notes"],
                [
                    "Emergency medical expenses",
                    "Up to 5,000,000 GBP",
                    "Includes treatment and return home",
                ],
                ["Trip cancellation", "Up to 3,000 GBP", "For illness or other insured reasons"],
                ["Lost baggage", "Up to 1,500 GBP", "Claim within 30 days of returning"],
            ],
            "Excess: you pay the first 100 GBP of every claim.",
            "Not covered: winter sports, and any single trip longer than 31 days. Claims caused by drinking alcohol to excess are also excluded.",
            "Who is covered: the named policyholder, and a spouse or partner who lives at the same address and travels together with the policyholder. Trips inside the home country are covered if they include at least two nights in paid accommodation.",
            "In an emergency, call the assistance line on the back of your card before you accept any treatment. Keep all receipts and, for lost baggage, the report from the airline or the police.",
        ],
    ),
    DocxDoc(
        "home/bike/e-bike-comparison.docx",
        "Comparing three e-bikes for commuting",
        [
            "I want an electric bike for a daily commute of 18 km each way. These are the three models on my shortlist (the names are fictional).",
            [
                ["Model", "Price", "Range", "Weight", "Notes"],
                ["VoltCity 2", "1,890 EUR", "70 km", "22 kg", "Chain drive, good lights"],
                ["UrbanGlide S", "2,350 EUR", "110 km", "24 kg", "Belt drive, no oiling needed"],
                ["Pacer Fold", "1,490 EUR", "45 km", "18 kg", "Folding frame, small wheels"],
            ],
            "VoltCity 2 is a solid all-rounder, but its range is only just enough for two days of commuting. Pacer Fold is the lightest and the cheapest, and it fits on a train, but with a range of 45 km I would have to charge it every day and the small wheels feel nervous on bad roads.",
            "Choice: UrbanGlide S, for the belt drive and the range. A belt does not need oil and does not get my trousers dirty, and the 110 km range means charging only once or twice a week. It is 460 EUR more than the VoltCity 2, but it should save time and maintenance over several years.",
        ],
    ),
    DocxDoc(
        "personal/finance/personal-budget-2026.docx",
        "Monthly budget 2026",
        [
            "Net income per month: 3,900 GBP. All amounts are in GBP per month.",
            [
                ["Category", "Amount (GBP)", "Share of income"],
                ["Rent", "1,250", "32 percent"],
                ["Groceries", "380", "10 percent"],
                ["Transport", "140", "4 percent"],
                ["Utilities", "210", "5 percent"],
                ["Savings", "600", "15 percent"],
                ["Fun and eating out", "300", "8 percent"],
                ["Insurance", "140", "4 percent"],
                ["Phone and internet", "65", "2 percent"],
                ["Health and sport", "90", "2 percent"],
                ["Clothing", "150", "4 percent"],
                ["Gifts", "100", "3 percent"],
                ["Buffer for other costs", "475", "12 percent"],
                ["Total", "3,900", "100 percent"],
            ],
            "Goal: build an emergency fund of 6 months of expenses by December 2026. Monthly spending without savings is about 3,300 GBP, so the fund target is close to 19,800 GBP. Savings go into a separate account on payday, before anything else is spent.",
            "Review the budget on the first Sunday of each month and move any unused part of the buffer into savings. If the rent rises during the year, the increase will be taken from the buffer first and from the fun category second, but never from savings.",
        ],
    ),
    DocxDoc(
        "personal/letters/complaint-letter-lost-luggage.docx",
        "Complaint about lost luggage",
        [
            "Skyward Air, Customer Relations, 10 Runway Road, Crawley, West Sussex.",
            "25 July 2025",
            "Dear Customer Relations team,",
            "I am writing about my suitcase, which was lost on flight SW 2481 from Lisbon to London on 11 July 2025. I reported the problem at the airport the same evening, and the property irregularity report number is LISSW10442.",
            "The bag was returned to my home 9 days later. During that time I had to buy clothes, toiletries and a charger. I still have all of the receipts, and they add up to 245 GBP. I enclose copies with this letter.",
            "I ask you to refund the 245 GBP I spent on essentials, and to pay appropriate compensation for the inconvenience of nine days without my belongings. I would also like to know why the bag did not reach the plane.",
            "I would be grateful for a reply within 14 days. If I do not hear from you, I will take the matter further.",
            "Yours sincerely,",
            "Jordan Ellis",
        ],
    ),
    DocxDoc(
        "travel/visa-application-checklist.docx",
        "Tourist visa application checklist",
        [
            "Use this list to prepare a tourist visa application. Check every item before the appointment at the visa center.",
            [
                ["Document", "Requirement", "Done"],
                ["Passport", "Valid for 6 months beyond the end of the trip", "No"],
                ["Photos", "Two photos, 35 x 45 mm, taken in the last six months", "No"],
                ["Bank statements", "The last 3 months", "No"],
                ["Flight", "Return flight booking", "No"],
                ["Accommodation", "Hotel bookings for the whole stay", "No"],
                ["Insurance", "Travel insurance with medical cover of at least 30,000 EUR", "No"],
            ],
            "Apply at least 15 days before travel. Applications received later may not be ready in time.",
            "The visa fee is 90 EUR, payable by card at the visa center. The fee is not refunded if the application is refused.",
            "Tips: book the appointment as early as possible, because the visa center is busy in the summer. Bring the originals and a set of copies to the appointment, and check that the name on the bookings is spelled exactly as in the passport.",
            "Copy every document and keep the copies in a folder together with the receipt of the fee.",
        ],
    ),
    DocxDoc(
        "community/school-newsletter-october.docx",
        "Oakfield Primary School - October 2025 newsletter",
        [
            "Dear parents and carers, welcome to the October newsletter. The autumn term is well under way, and the children have settled into their new classes.",
            "Parents' evening. It takes place on 16 October. Each family can book a ten-minute meeting with the class teacher in the school hall. The booking list is at the front office.",
            "Sports day. This year's sports day has been moved indoors because of the weather forecast and the wet field. The races will take place in the gym, class by class, and families are welcome to watch from the gallery.",
            "Coding club. A new after-school coding club starts on Thursdays, from 15:30 to 16:30, for children in years 4 to 6. Places are limited, and a permission slip is required.",
            "Half-term. The school is closed for half-term from 27 to 31 October. Lessons start again on Monday 3 November.",
            "Lost property. The box in the hall is overflowing with coats, water bottles and single shoes. Please label everything with your child's name, and look through the box before the break. Unclaimed items will be given to charity after half-term.",
        ],
    ),
    DocxDoc(
        "community/volunteer-schedule-food-bank.docx",
        "Riverton Food Bank - volunteer schedule, November 2025",
        [
            "The food bank depends on volunteers. Please arrive ten minutes before your shift and wear closed shoes. The volunteer coordinator is Nadia Haddad.",
            [
                ["Day", "Time", "Task", "Volunteers needed"],
                ["Tuesday", "14:00-17:00", "Deliveries to housebound clients", "4"],
                ["Thursday", "10:00-13:00", "Packing food parcels", "5"],
                ["Saturday", "09:00-12:00", "Sorting donations", "6"],
                ["Saturday", "13:00-15:00", "Cleaning and stock check", "2"],
            ],
            "Christmas collection drive. The collection drive starts on 1 December. In the last week of November we need extra helpers to prepare boxes, collection points and posters. If you can offer an extra hour, please tell Nadia.",
            "Training: new volunteers receive a short introduction on their first shift, with a tour of the storeroom and the rules for food safety. Please wash your hands, tie back long hair, and tell us if you are unwell, so that we can find a replacement.",
            "To sign up for a shift or to change a shift, call the food bank office or tell Nadia in person on a shift day.",
        ],
    ),
    # PDF
    PdfDoc(
        "study/ml/lecture-neural-networks.pdf",
        "Lecture 7: Introduction to Neural Networks",
        [
            [
                "This lecture introduces artificial neural networks, starting from a single neuron and building up to networks with many layers.",
                "A perceptron computes a weighted sum of its inputs, adds a bias, and passes the result through an activation function. The original perceptron used a step function; modern networks use smooth functions such as the sigmoid, tanh or ReLU.",
                "A single perceptron can only separate classes with a straight line. The XOR problem is the classic example it cannot solve, which motivated networks with hidden layers.",
            ],
            [
                "Training means finding the weights that minimize a loss function, such as mean squared error for regression or cross-entropy for classification.",
                "Backpropagation computes the gradient of the loss with respect to every weight by applying the chain rule from the output layer back to the input layer. Gradient descent then moves each weight a small step against its gradient. The size of that step is the learning rate.",
                "If the learning rate is too large, training diverges; if it is too small, training is very slow. In practice, optimizers such as Adam adapt the step size for each weight.",
            ],
            [
                "A network with many parameters can memorize the training data instead of learning general patterns. This is called overfitting: the training loss keeps falling while the validation loss starts to rise.",
                "Common remedies are more training data, early stopping, weight decay, and dropout, which randomly disables a fraction of the neurons during training.",
                "Next lecture: convolutional neural networks for images.",
            ],
        ],
    ),
    PdfDoc(
        "home/manuals/coffee-grinder-manual.pdf",
        "BurrMaster 300 Coffee Grinder - User Manual",
        [
            [
                "Thank you for choosing the BurrMaster 300. Read this manual before first use and keep it for future reference.",
                "Setup: place the grinder on a dry, flat surface. Insert the bean hopper and turn it clockwise until it clicks. The grinder will not start unless the hopper is locked.",
                "Grind settings: the dial has 40 settings. Use settings 1 to 8 for espresso, 12 to 20 for filter coffee and pour-over, and 30 to 40 for French press and cold brew. Change the setting only while the motor is running.",
            ],
            [
                "Cleaning: unplug the grinder. Remove the hopper and the upper burr by turning it counterclockwise. Brush away the coffee grounds with the included brush. Do not use water on the burrs. Clean every two weeks, or weekly if you use oily dark roasts.",
                "Troubleshooting: if the motor runs but no coffee comes out, beans may be stuck in the hopper; shake it gently. If the grind is uneven, clean the burrs. If the grinder stops during use, the thermal protection has switched it off; wait 30 minutes.",
                "Warranty: 2 years from the date of purchase. Model number BM-300; serial numbers start with SN-7.",
            ],
        ],
    ),
    PdfDoc(
        "community/annual-budget-report-2025.pdf",
        "Greenfield Library - Annual Budget Report 2025",
        [
            [
                "This report summarizes the library's spending in the 2025 financial year and the plan for 2026.",
                "Total spending in 2025 was 412,000 USD, 3 percent below the approved budget of 425,000 USD. Staff costs were 268,000 USD, the collection budget for books and digital subscriptions was 74,000 USD, and building maintenance was 46,000 USD. Programs and events cost 24,000 USD.",
            ],
            [
                "The largest saving came from switching the building to LED lighting, which reduced the electricity bill by 9,000 USD.",
                "For 2026 the board requests a budget of 438,000 USD. The increase covers a new part-time children's librarian and a larger e-book collection, since digital loans grew by 35 percent in 2025.",
                "Risk: the city grant, which funds 60 percent of the budget, will only be confirmed in March 2026.",
            ],
        ],
    ),
    PdfDoc(
        "home/insurance/car-insurance-policy.pdf",
        "Comprehensive Car Insurance - Policy Summary",
        [
            [
                "Policy number: CI-8830-2025. Insured vehicle: a 2019 hatchback.",
                "Coverage: damage to your own vehicle from accidents, fire, theft and storms; damage you cause to other people's property, up to 1,000,000 GBP; and windscreen repair or replacement.",
                "Excess: you pay the first 500 GBP of every claim. The excess for windscreen claims is 75 GBP.",
            ],
            [
                "How to make a claim: call the claims line within 48 hours of the incident. Have your policy number, photos of the damage and the other driver's details ready. Do not admit fault at the scene.",
                "Not covered: driving under the influence, using the car for paid deliveries, normal wear and tear, and tire damage caused by braking or punctures.",
                "Renewal: the policy renews automatically on 15 August each year unless you cancel at least 14 days before.",
            ],
        ],
    ),
    PdfDoc(
        "study/papers/sleep-and-memory-review.pdf",
        "Sleep and Memory Consolidation: A Short Review",
        [
            [
                "Abstract: this review summarizes the evidence that sleep strengthens newly formed memories. We focus on declarative memory, the memory of facts and events.",
                "During slow-wave sleep, the hippocampus replays patterns of activity recorded during the day. This replay is thought to move memories gradually to the neocortex for long-term storage.",
                "In a typical experiment, participants learn word pairs in the evening and are tested the next morning. Groups that slept recall 15 to 20 percent more pairs than groups that stayed awake for the same amount of time.",
            ],
            [
                "REM sleep appears to play a different role, supporting emotional memory and the integration of new information with existing knowledge.",
                "Sleep deprivation has the opposite effect: after one night without sleep, the ability to form new memories drops by up to 40 percent in some studies.",
                "Limitations: most studies use small samples of young adults, and laboratory word lists are far from real-world learning. Larger and more varied studies are needed.",
            ],
        ],
    ),
    PdfDoc(
        "community/city-council-minutes-bike-lanes.pdf",
        "Riverton City Council - Minutes of the Meeting of 12 May 2025",
        [
            [
                "Present: Mayor Collins and six council members. Quorum confirmed at 18:05.",
                "Item 1: protected bike lanes on Main Street. The transport department presented a plan to replace 40 parking spaces with a protected two-way bike lane along 1.2 km of Main Street. Traffic counts show 1,100 cyclists on an average weekday, up from 600 three years ago.",
                "Local shop owners raised concerns about losing parking. The department proposed a new 60-space car park on Mill Road, 300 meters away.",
            ],
            [
                "Vote: the plan was approved by 5 votes to 2. Construction will start in September and is expected to take ten weeks. The budget is 850,000 USD, of which 500,000 USD comes from a regional cycling grant.",
                "Item 2: summer opening hours of the public pools were extended to 21:00 from June to August. Approved unanimously.",
                "The meeting closed at 20:40. Next meeting: 9 June 2025.",
            ],
        ],
    ),
    PdfDoc(
        "work/invoices/invoice-INV-2025-03.pdf",
        "Invoice INV-2025-03",
        [
            [
                "Northwind Design Studio, 14 Harbor Street, Bristol.",
                "Billed to: Riverside Bakery Ltd. Invoice date: 31 March 2025. Payment due: 30 April 2025.",
                "Work performed: a set of packaging labels for the three bread types of the bakery (a white loaf, a rye loaf and a seeded loaf), and a price board for the shop counter. The labels were delivered as print-ready files, and the price board as a layout for a chalkboard-style panel.",
                "Packaging labels for 3 bread types: 3 designs at 180.00 EUR each, 540.00 EUR. Price board design: 420.00 EUR. Total amount: 960.00 EUR.",
            ],
            [
                "Payment terms: please transfer the total of 960.00 EUR by 30 April 2025 and quote INV-2025-03 as the payment reference.",
                "Both the labels and the board may be printed in any quantity. The studio keeps the working files for two years and can make changes on request, at the usual hourly rate.",
                "Thank you for your continued business.",
            ],
        ],
    ),
    PdfDoc(
        "work/reports/quarterly-sales-report-q2-2025.pdf",
        "Brightpath Analytics - Quarterly Sales Report, Q2 2025",
        [
            [
                "Summary: revenue for the second quarter of 2025 reached 3.2 million USD, up 9 percent compared with the same quarter last year. Growth was driven by renewals and by a strong quarter in Europe.",
                "Regions. EMEA grew 12 percent and was the best region of the quarter. North America grew 7 percent, helped by two large upgrades. APAC was flat: new deals were offset by the loss of one mid-sized customer.",
            ],
            [
                "Customers. The churn rate was 4.1 percent in the quarter. Most customers who left were small accounts that moved to cheaper tools. The biggest new customer of the quarter is a regional hospital group, which signed a three-year contract for the analytics platform.",
                "Outlook. The pipeline for the third quarter is healthy, and the sales team expects growth to stay in single digits. The main risks are a slower decision cycle in the public sector and a stronger dollar, which makes our prices in Europe look higher.",
                "Priorities: improve onboarding to reduce churn among small accounts, and open a second sales team for the APAC region.",
            ],
        ],
    ),
    PdfDoc(
        "work/reports/customer-survey-results-2025.pdf",
        "Customer Survey Results 2025",
        [
            [
                "Participation: 1,240 customers answered the 2025 survey, about a third of all customers who were invited.",
                "Satisfaction. The Net Promoter Score is 41, up from 33 last year. The improvement came mainly from the redesigned dashboard and the faster onboarding process. Customers who use the product daily are the most positive.",
            ],
            [
                "Top complaints. 38 percent of the complaints are about slow responses from support, 24 percent are about pricing, and 17 percent are about missing integrations with other tools. The remaining complaints are spread across many small topics.",
                "Comments. Many customers said the staff are friendly and know the product, but they wait too long for an answer, in particular outside European office hours.",
                "Recommendation: hire two more support staff, one of them in a time zone that covers the Americas. Support response time should be the top priority for the next two quarters, followed by a review of the pricing tiers.",
            ],
        ],
    ),
    PdfDoc(
        "work/hr/employee-handbook.pdf",
        "Brightpath Analytics - Employee Handbook 2025",
        [
            [
                "Welcome to Brightpath Analytics. This handbook explains how we work together, what you can expect from us, and what we expect from you. It is not a contract, but it describes the way we normally do things. Please read it during your first week and ask your manager if anything is unclear.",
                "Who we are. Brightpath Analytics builds analytics software that helps organizations in healthcare, logistics and retail understand their data. We are a company of about 120 people in six countries, and we grew from a team of three founders in a small office to the company we are today. Our customers trust us with sensitive information, and we take that trust seriously.",
                "Our values. We have four values, and we use them when we make decisions. The first is curiosity: we ask why before we decide how, and we like to learn from mistakes. The second is care: we care about customers, colleagues and the quality of our work. The third is openness: we share information early, give honest feedback and admit when we are wrong. The fourth is ownership: if you see a problem, you are the right person to start solving it, even if it is not on your job description.",
                "Your first weeks. In the first week you will get your laptop, access to the systems you need, and a buddy from your team who answers the small questions. In the first month you will meet the leaders of the other departments, and in the first three months you and your manager will agree on goals for the year. Our onboarding sessions run every first Monday of the month, and we encourage new colleagues to join even if they started a little earlier.",
                "Where to find help. Your manager is the first person to ask about any question. The people team can help with contracts, payroll and benefits. The IT desk helps with equipment and access. For anything you do not feel comfortable raising with your manager, you can talk to the people team in confidence.",
            ],
            [
                "Working hours. The standard working week is 40 hours. We do not count hours, we count results, but we expect that you are generally available during our core hours, which are 10:00 to 16:00 on working days. Outside of the core hours you are free to arrange your day, for example to go to an appointment or to start early and finish early.",
                "Flexible scheduling. Agree your usual schedule with your manager and your team, and tell colleagues if you will be unavailable during core hours. Meetings should be planned inside the core hours so that everybody can attend. If you work with colleagues in another time zone, a short overlap each day is normally enough.",
                "Overtime. Overtime should be the exception. If a project needs extra hours, your manager will agree this with you in advance. For hourly roles, approved overtime is paid or given back as time off, in line with local law. Salaried colleagues are not paid for extra hours, but they should not work extra for several weeks in a row, and managers must watch for this.",
                "Breaks. Take a proper lunch break and short breaks during the day. Nobody is expected to answer messages during lunch. In some countries the law requires a minimum rest between two working days, usually 11 hours. We follow these rules everywhere, and we count them as a minimum.",
                "Public holidays. You follow the public holidays of the country where you work. If you are in a team with colleagues in other countries, you are asked to plan important deadlines so that they do not fall on a local holiday.",
            ],
            [
                "Hybrid work. We work in a hybrid model. You are expected to be in the office at least 2 days per week, and these days should be agreed within your team so that colleagues meet each other. Many teams choose the same two days for workshops and planning. The other days can be spent at home.",
                "Working from home. Your home workplace must be safe and suitable for work. We give every employee a monitor, a keyboard and a one-time budget for a chair. Please use a private, safe network. If you need a quiet room for a call with a customer, you can book a room at the office.",
                "Working from abroad. Working from another country is possible for up to 30 days per year, with the approval of your manager. Please ask at least four weeks in advance. Working from abroad can have effects on tax, social security and insurance, and the people team will check them before they approve. Working from abroad for longer periods is only possible in exceptional cases, and it needs a written agreement.",
                "Rules for remote work. Stay reachable during core hours, join your team meetings with camera on whenever possible, and keep your calendar up to date. Do not work in public places with open screens when you handle customer data.",
                "Equipment. Company equipment may only be used for work. If something breaks, tell the IT desk, and they will send a replacement. Before you travel abroad with company equipment, check with the IT desk whether there are any restrictions in the country that you visit.",
            ],
            [
                "Annual holiday. Every full-time employee has 27 days of paid holiday per year, plus public holidays. Part-time employees get a proportional amount. In your first year, holiday builds up month by month, and you may take it from the first day.",
                "Booking holiday. Request your holiday in the people system and agree the dates with your manager. Please make requests for longer periods, such as more than two weeks, at least six weeks in advance. Managers should answer within five working days. Please plan so that at least one person in the team can always cover urgent matters.",
                "Carry over. You can carry over up to 5 days of unused holiday into the next year. Carried-over days must be taken by the end of March. Days beyond this limit expire, unless local law says otherwise or unless you could not take them because of illness or a business reason that your manager confirmed in writing.",
                "Public holidays and religious holidays. Public holidays are in addition to your 27 days. If you celebrate a religious holiday that is not a public holiday in your country, you can use a holiday day for it, and your manager will make sure that you can take it.",
                "Unpaid leave and sabbaticals. After three years with the company you can ask for an unpaid sabbatical of up to three months. Please talk to your manager at least six months before you plan to leave. Approval depends on the business situation, and your job is kept for you.",
                "Leaving the company. When you leave, unused holiday is paid out, and holiday that you have taken but not yet earned is deducted from your final payment, as far as the law allows.",
            ],
            [
                "Sick leave. If you are ill, please stay at home and recover. Your health comes first, and we would rather have you back healthy than at work and sick. Colleagues who feel unwell should not come to the office, and they are not expected to work from home either, unless they feel able to.",
                "How to report. Tell your manager as early as possible on the first day of your illness, preferably before 10:00, by phone or by message. You do not need to give details about your diagnosis. Also tell your team, so that they can plan the work and cover your meetings. If your absence will be long, update your manager every few days.",
                "Medical notes. For absences of up to three days, you do not need a note. From the fourth day, you need a medical certificate from your doctor, which you send to the people team. Please keep the original.",
                "Sick pay. During the first 26 weeks of illness you receive your normal pay, in line with local law and the benefits offered in your country. After that, sick pay is paid by the state or by insurance, depending on where you live.",
                "Returning to work. A short conversation with your manager after a longer illness helps to find out if you need any support, such as a slower start. We can make gradual returns possible, for example by working half days for a week.",
                "Mental health. Stress and mental health problems are real health problems. We offer a confidential support line for all employees and their families. The number is on the intranet.",
                "Caring for family. If a child or a close relative is ill, you can take up to five days of paid leave per year to care for them. Please talk to your manager as early as possible.",
            ],
            [
                "Parental leave. We want parents to have time with their new child, without worrying about money. The primary carer receives 20 weeks of leave at full pay. The second parent receives 6 weeks at full pay. This applies to birth parents and adoptive parents, and to all family forms. The leave is available from the first day of employment.",
                "How to plan. Please tell your manager and the people team as early as you can, and at least 15 weeks before the expected date. You do not have to decide everything immediately, but early information helps us to plan the work and to find cover. Dates can be changed later when the situation changes.",
                "Taking the leave. The leave can be taken in one block, or in two blocks within the first 12 months. The primary carer usually starts a few weeks before the expected date of birth, but it is your decision. The second parent may take the six weeks in one block or split them into parts of at least one week.",
                "Pay and benefits. During the leave your salary, pension contributions and benefits continue as normal. Holiday continues to build up. Bonuses are paid in proportion to the time worked.",
                "Returning to work. Before your return, we invite you to a short conversation to talk about your workload and your schedule. For the first three months after your return, you may reduce your hours without a change in your position, and we will talk about the pay for those months with you. Your job, or a role of the same level and salary, is guaranteed.",
                "Other leave. We also offer paid leave for the first day at a new school for a child, three days for a funeral of a close relative, and one day to move house.",
            ],
            [
                "Business expenses. We pay for costs that you have as a part of your work, when they are reasonable and approved. This includes travel, accommodation, meals while travelling and equipment that your manager approves in advance.",
                "Submitting expenses. Submit your expense report within 30 days of the date of the expense, using the expense tool. Reports that are sent later may be rejected. Add a short description for each item, the project or the cost center, and the currency. Foreign currency amounts are converted at the rate on the day of the purchase.",
                "Receipts. A receipt is needed for each expense above 25 GBP, or the equivalent in your currency. For smaller amounts, a note in the report is enough. A photo of the receipt is accepted, and you must keep the original for three months. A card statement alone is not a receipt.",
                "Travel. Book trains and flights through the travel tool, in economy class. For flights longer than six hours, you can book premium economy. Use a hotel in the range in the travel policy. If a booking is above the limit, ask your manager first.",
                "Meals and entertainment. When you travel, meals are paid up to a daily limit. Alcohol is not reimbursed. If you invite clients, record the names and the reason in the expense report.",
                "Reimbursement. Approved expenses are paid with the next salary. Your manager approves the report, and the finance team checks it. If something is missing, finance will contact you.",
                "Company cards. Employees who travel often can receive a company card. The card may only be used for business costs. Lost cards must be reported to finance right away.",
            ],
            [
                "Why IT security matters. Our customers give us access to sensitive data, and a single mistake could hurt them and the company. Everyone who works at Brightpath Analytics is responsible for security, not only the IT team.",
                "Laptops and encryption. All company laptops use full-disk encryption, and it must not be turned off. The disk is encrypted so that nobody can read the data if a laptop is lost or stolen. Lock your screen every time you leave your desk, even at home. Install updates when the IT desk asks you to, and restart your device at least once a week.",
                "Lost or stolen devices. Report a lost or stolen laptop or phone within 24 hours to the IT desk, even if you think that you will find it soon. The IT team can then lock the device and remove its access. You will not be blamed for losing a device, but you may be asked to explain if you delay the report.",
                "Passwords. A password manager is required for all work accounts. Use it to create long, unique passwords, and never reuse a password from a private account. Turn on two-step verification wherever it is available. Do not share your credentials with anybody, including colleagues and the IT desk.",
                "Phishing. Be careful with emails and messages that ask you to click on a link, open an attachment, or pay a bill in a hurry. Check the address of the sender. If you are not sure, use the report button in the mail program, which sends the message to the security team.",
                "Customer data. Customer data is only used for the purpose it was collected for. Do not copy it to private devices, personal cloud storage or chat tools. Use the approved systems and share data only with people who need it.",
                "Reporting. If you suspect a security problem, tell the security team immediately. Early reports are always welcome, and nobody is punished for raising an alarm that turns out to be false.",
            ],
        ],
    ),
    PdfDoc(
        "work/contracts/mutual-nda.pdf",
        "Mutual Non-Disclosure Agreement",
        [
            [
                "This mutual non-disclosure agreement is made on 2 June 2025 between Brightpath Analytics and Corvane Systems. Each company may receive confidential information from the other, in order to assess a possible business relationship.",
                "1. Confidential information. Confidential information means all technical and business information that one party discloses to the other, in writing, orally or by demonstration. This includes software, data, product plans, prices, customer lists and financial figures.",
                "2. Obligations. The receiving party will keep the information secret, use it only to assess the possible cooperation, and share it only with employees and advisers who need it and who are bound by similar duties.",
            ],
            [
                "3. Exclusions. The duties above do not apply to information that is public without a breach of this agreement, information that the receiving party already knew before it was disclosed, or information that the receiving party developed independently.",
                "4. Duration. This agreement lasts 3 years from the date above. Duties to protect confidential information continue for the same period.",
                "5. Return of information. On written request, each party will return or destroy the confidential information of the other party.",
                "6. Governing law. This agreement is governed by the laws of England and Wales, and the courts of England and Wales have jurisdiction over any dispute.",
                "Signed for Brightpath Analytics and for Corvane Systems on the date above.",
            ],
        ],
    ),
    PdfDoc(
        "tech/data-pipeline-runbook.pdf",
        "Brightpath Analytics - Nightly ETL Pipeline Runbook",
        [
            [
                "Overview. The nightly ETL pipeline is the main data job at Brightpath Analytics. It starts every day at 02:00 UTC and loads 5 sources into the central warehouse: the billing system, the product event stream, the customer relationship tool, the support ticket system and a set of partner files that arrive by file transfer. The result feeds the dashboards that the sales and support teams open at the start of the working day.",
                "Stages. The pipeline has four stages. In the extract stage, each source is copied into a staging area, unchanged. In the contract check, the staged data is compared with the data contract for each source: columns, types, allowed values and freshness. In the transform stage, the data is cleaned and joined into the warehouse tables. In the publish stage, the dashboards' views are refreshed and a summary message is sent to the data channel.",
                "Normal runtime. A normal run takes about 90 minutes and finishes before 04:00 UTC. The longest stage is the transform stage, which takes about 50 minutes. If the run is not finished by 05:00 UTC, the monitoring system raises a warning.",
                "Ownership. The data engineering team owns the pipeline. One engineer is on call each week, and the rota is on the team calendar. The owners of the source systems are listed in the data contracts and should be contacted when a problem starts in their system.",
                "Where to look. The orchestrator shows each run as a graph of tasks with a color for the status. Logs for each task can be opened from the graph. The warehouse has a table called run_history with one row per run and per stage.",
                "Dependencies. The run needs the orchestrator, the staging storage, the warehouse and network access to the five sources. If several sources fail at the same time, suspect a shared cause such as a network problem or an expired credential of the pipeline, before you look at each source one by one.",
                "Access. Engineers on the rota have read access to the logs and the right to rerun single tasks. Changes to the schedule, to the contracts and to the warehouse tables go through the normal review process, even during an incident.",
            ],
            [
                "Monitoring. We monitor three things: whether a run started, whether it finished in time, and whether the data looks right. The first two are checked by the orchestrator. The data check compares the number of rows of each table with the average of the last 14 days and warns if it differs by more than 30 percent.",
                "Alerts. A warning is sent to the data channel and does not wake anybody. A critical alert pages the on-call engineer. The critical alerts are: a run that did not start by 02:30 UTC, a failed contract check, and a failed publish stage. All alerts link to the failing task and to this runbook.",
                "Dashboards. The pipeline dashboard shows the last 30 runs, the runtime per stage, and the row counts per table. It is the first place to look when a user says that a number looks wrong. Compare today's numbers with yesterday's, and check if all five sources delivered data.",
                "Checking freshness. The freshness panel shows the time of the last record from each source. If a source is more than six hours older than normal, the data of that source is stale, and the dashboards should show a note to the users.",
                "Silencing alerts. Alerts may only be silenced by the on-call engineer, for a limited time, and with a note in the data channel that gives the reason.",
                "Weekly review. Every Monday the team looks at the alerts of the previous week. Alerts that fired without a real problem are tuned or removed, because an alert that people ignore is worse than no alert. Alerts that came too late are moved to an earlier check. The result of the review is written in the team notes.",
                "Capacity. The warehouse and the staging storage are checked once a month. If the storage use is above 75 percent, the team plans a cleanup of old staging data. Staging data older than 30 days can be deleted after the backfill window has passed.",
            ],
            [
                "Failure: source API rate limit. Symptom: the extract task for one source fails with an HTTP 429 error, or with a message that the rate limit was exceeded. This happens now and then when the source system is busy at night or when another job uses the same API key at the same time.",
                "What to do. Do not restart the whole pipeline. Wait for the time that the error message gives, usually 15 to 60 minutes, and rerun the extract step for that source only. When the extract step succeeds, the orchestrator continues with the later stages by itself.",
                "Check. After the rerun, open the pipeline dashboard and confirm that the row count of the source is normal. If the rate limit is exceeded again, look at who else uses the API at that time, and ask the owner of the source to raise the limit.",
                "Prevention. The extract step uses retries with growing waiting times. If a source regularly runs into the limit, move its extract to a quieter time or ask for a higher quota. Record each case in the incident log, even if it was solved by a rerun.",
                "Do not do. Do not run the extract of the same source twice at the same time. Two parallel runs make the rate limit worse and can create duplicate rows in the staging area.",
            ],
            [
                "Failure: schema change in a source. Symptom: the pipeline stops at the contract check, and a critical alert names the source and the column that changed. A column was renamed, removed, or changed to another type, or a new value appeared that the contract does not allow.",
                "Why the pipeline stops. The contract check is designed to stop the pipeline before bad data reaches the warehouse. It is better that a dashboard is late than that it shows wrong numbers. The staged data is kept, so no data is lost.",
                "What to do. First, find out if the change is intended. Ask the owner of the source system in the data channel. If the change was a mistake, ask the owner to revert it, and rerun the pipeline. If the change is intended, update the data contract for the source and the affected transformation. Both changes need a review by a second engineer.",
                "After the fix. Once the contract and the transformation are updated, the data that was not loaded must be filled in. Run a backfill for the days that were missing, as described in the next section. Then check the row counts and tell the consumers of the dashboards that the data is complete again.",
                "Communication. Post a short message to the data channel as soon as the pipeline stops: which source, what changed, and when the dashboards will be ready. Update the message when the situation changes.",
                "Examples. Typical schema changes are a column that is renamed from customer_id to client_id, a date column that now arrives as text, and a status field with a new value such as paused. All three are caught by the contract check, and none of them should be fixed by loosening the contract without talking to the owner of the source.",
            ],
            [
                "Backfill. A backfill loads data again for a past period. Use it after a long outage, after a fix to a transformation, or after a schema change in a source. A backfill always runs for whole days, and it replaces the data of those days in the warehouse tables.",
                "Command. To backfill a date range, run the command etl backfill --from 2025-01-01 --to 2025-01-07 from the operations host. Both dates are included, so this example loads seven days: from 1 January to 7 January 2025. The tool asks for confirmation and shows the tables that will be changed.",
                "Dry run. Add the option --dry-run to see what would happen without changing any data. Use it whenever you are not sure about the range.",
                "Size of the range. For ranges longer than 14 days, split the backfill into several runs of one week each, and run them one after another. Long runs put a lot of load on the source systems and may trigger the rate limit.",
                "Checks. After the backfill, compare the row counts for each day in the range with the counts in the staging area. Check the dashboard for the period. Make a note in the incident log: the range, the reason, the engineer, and the time it took.",
                "Do not do. Do not run a backfill while the nightly run is going, which is between 02:00 and 04:00 UTC. Both jobs write to the same tables.",
            ],
            [
                "Escalation. If the pipeline fails, the on-call data engineer works through this runbook. The rule for escalation is simple: page the on-call data engineer after 2 failed reruns. This means that the first two reruns are done by whoever sees the alert, for example a colleague in the data channel, and from the third failure the person on call decides.",
                "Escalation steps. First, the on-call data engineer looks at the logs and decides whether the problem is in the pipeline or in a source. Second, if the problem is in a source, they contact the owner of that source system. Third, if the pipeline will not be ready by 07:00 UTC, they tell the head of data and the support team, so that the customer-facing teams know that numbers may be late.",
                "Severity. A failure is severe if the dashboards for customers are affected, or if wrong data could have been shown. In that case, open an incident, name an incident lead, and use the incident process of the company.",
                "After the incident. Write a short post-incident review within five working days. Include the timeline, the cause, the fix, and what we will change so that it does not happen again. Where a check or a contract could have caught the problem, add it.",
                "Contacts. The on-call phone number and the contacts of the owners of the sources are in the on-call tool. Keep this runbook up to date: if you find a missing step during an incident, fix the runbook the same week.",
                "Handover. At the end of the week the engineer on call writes a short handover note for the next person: which alerts fired, which reruns were needed, and which problems are still open. A good handover note saves the next engineer an hour on the first morning.",
            ],
        ],
    ),
    PdfDoc(
        "study/ml/lecture-convolutional-networks.pdf",
        "Lecture 8: Convolutional Neural Networks",
        [
            [
                "Convolutional neural networks are designed for data with a grid structure, such as images. Instead of connecting every input pixel to every neuron, a convolutional layer slides a small filter over the image and computes a weighted sum at every position.",
                "A filter is a small matrix of weights, for example 3 by 3. The same filter is applied at every position, so one filter looks for one pattern, such as a vertical edge, wherever it appears. The result of applying one filter to the whole image is called a feature map. A layer has many filters and so produces many feature maps.",
            ],
            [
                "Stride and padding. The stride is the number of pixels that the filter moves at each step. A stride of 2 halves the output. Padding adds a border of zeros around the image so that the filter can also be placed at the edges.",
                "Pooling. Max pooling takes a small window, for example 2 by 2, and keeps only the largest value. It makes the maps smaller and the network less sensitive to small shifts of the object.",
                "Why fewer parameters. In a fully connected layer, every input is connected to every output. A filter of 3 by 3 has only 9 weights, no matter how large the image is, because it is shared across all positions. This greatly reduces the number of parameters.",
            ],
            [
                "Early layers detect simple patterns such as edges, and later layers combine them into parts of objects and whole objects.",
                "ResNet. A residual network adds skip connections: the input of a block is added to its output. The block only has to learn the change, and the gradient flows directly through the skip, so networks with more than a hundred layers can be trained.",
                "Data augmentation. To fight overfitting, we create more training examples by changing existing images without changing their meaning: flips, random crops and small rotations.",
                "Next lecture: recurrent networks and sequences.",
            ],
        ],
    ),
    PdfDoc(
        "study/ml/lecture-decision-trees.pdf",
        "Lecture 5: Decision Trees and Random Forests",
        [
            [
                "A decision tree classifies an example by asking a series of simple questions about its features. Each internal node asks one question, such as whether the income is above a threshold. Each branch is an answer, and each leaf gives a prediction.",
                "Splitting. The tree is built from the top. At each node, the algorithm tries many possible questions and chooses the one that separates the classes best. Two common measures of how mixed a node is are the Gini impurity and the entropy. A node with only one class has an impurity of zero. The best split is the one that reduces the impurity the most.",
            ],
            [
                "Overfitting. A tree that grows until every leaf is pure will memorize the training data, including its noise. Such a deep tree is very accurate on the training set and poor on new data.",
                "Pruning and maximum depth. To control this, we limit the maximum depth of the tree, set a minimum number of examples per leaf, or prune branches afterwards if they do not help on validation data.",
                "Random forests. A single tree is unstable: a small change in the data can change the whole tree. A random forest trains many trees, each on a bootstrap sample, which is a random sample of the training data drawn with replacement. At each split, only a random subset of the features is considered. The predictions of all trees are averaged or put to a vote, and the errors of individual trees tend to cancel out.",
                "Feature importance. A forest can estimate how useful each feature is, by measuring how much the splits that use it reduce the impurity, averaged over all trees. This helps to explain the model and to select features.",
            ],
        ],
    ),
    PdfDoc(
        "study/math/linear-algebra-exam-2024.pdf",
        "Linear Algebra - Final Exam, June 2024",
        [
            [
                "Duration: 120 minutes. No calculators are allowed. Answer all five questions. Show your work: a correct answer without a derivation receives no more than half of the points.",
                "Question 1 (20 points). Solve the following system of three equations in three unknowns using Gaussian elimination. Write the augmented matrix and every row operation: x + 2y + z = 4, 2x + y - z = 1, x - y + 2z = 3.",
                "Question 2 (20 points). Find the eigenvalues of the 2 by 2 matrix with rows (4, 1) and (2, 3), and find an eigenvector for each eigenvalue.",
            ],
            [
                "Question 3 (20 points). Compute the determinant of the 3 by 3 matrix with rows (2, 0, 1), (1, 3, 2) and (0, 5, 1). Is the matrix invertible? Explain.",
                "Question 4 (20 points). Decide if the vectors (1, 2, 3), (2, 4, 6) and (0, 1, 1) are linearly independent. If they are not, write one of them as a combination of the others.",
                "Question 5 (20 points). Find the orthogonal projection of the vector (3, 4) onto the line spanned by the vector (1, 1), and compute the distance between the vector and the line.",
                "Good luck.",
            ],
        ],
    ),
    PdfDoc(
        "study/papers/caffeine-and-attention-review.pdf",
        "Caffeine and Sustained Attention: A Short Review",
        [
            [
                "Abstract: this short review summarizes the effects of caffeine on attention and alertness, and the limits of those effects.",
                "Mechanism. Caffeine blocks adenosine receptors in the brain. Adenosine is a chemical that builds up while we are awake and makes us feel sleepy. When caffeine occupies its receptors, the signal of tiredness is weaker, and we feel more alert.",
                "Effects on performance. In placebo-controlled studies, a dose of 100 to 200 mg, about one to two cups of coffee, improves reaction time and vigilance, especially in people who are tired. In rested people the effect on simple tasks is small, and for complex tasks it is mixed.",
            ],
            [
                "Tolerance. Regular drinkers develop tolerance. After some days or weeks, the same dose has a smaller effect, and much of what looks like a benefit is the reversal of withdrawal symptoms, such as headache and slowness, that appear when the usual dose is missing.",
                "Sleep. Caffeine has a half-life of around five to six hours. Caffeine taken within 6 hours of bedtime reduces the amount of deep sleep, even if the person falls asleep without problems and does not notice the difference. Less deep sleep may lead to more tiredness the next day, and a cycle of using more caffeine.",
                "Limitations. Many studies use young adults and short tasks in a laboratory. Individual differences in genes and in body weight change how strongly people react. More research is needed on long-term use.",
            ],
        ],
    ),
    PdfDoc(
        "study/papers/exercise-and-memory-study.pdf",
        "Aerobic Exercise and Memory in Older Adults",
        [
            [
                "Abstract: we studied whether regular aerobic exercise can protect memory in older adults. A total of 120 adults aged 60 to 75, who were not active before the study, were divided at random into two groups.",
                "Method. The first group took part in a walking program: brisk walking three times a week, building up from 15 minutes to 40 minutes per session, for one year. The second group, which served as the control, did stretching and toning exercises at the same frequency, with no increase in heart rate. Both groups met in groups, so that social contact was equal.",
            ],
            [
                "Results. The hippocampus, a part of the brain that is important for forming new memories, was measured by magnetic resonance imaging at the beginning and at the end. In the walking group, the volume of the hippocampus grew by about 2 percent. In the stretching group, it shrank by a similar amount, as is normal at this age. Spatial memory, measured with a computer task in which participants find hidden locations, improved in the walking group.",
                "Discussion. The results suggest that aerobic exercise may not only slow down the loss of brain tissue, but may reverse it a little. A possible reason is that exercise increases blood flow and the release of a growth factor that supports brain cells.",
                "Limitations. The study has a small sample, and participants knew which group they were in. The effect on everyday memory, such as remembering names, was not measured. Larger and longer studies are needed.",
            ],
        ],
    ),
    PdfDoc(
        "home/manuals/espresso-machine-manual.pdf",
        "CremaPro EM-500 Espresso Machine - User Manual",
        [
            [
                "Thank you for buying the CremaPro EM-500. Please read this manual before first use.",
                "Pump and pressure. The machine has a 15-bar pump. The pressure that reaches the coffee during brewing is regulated to about 9 bar, which is the pressure that gives the best flavor and a thick layer of crema.",
                "Brewing. Fill the water tank, switch the machine on and wait until the ready light is steady. Fill the portafilter with finely ground coffee, press it flat with the tamper and lock it into the group head. Press the one-cup or two-cup button.",
                "Milk. Use the steam wand to heat and froth milk. Hold the jug so that the tip of the wand is just under the surface of the milk, and open the steam valve. After each use, wipe the wand with a damp cloth and release a short burst of steam to clear it.",
            ],
            [
                "Descaling. Descale the machine every 2 months, and more often if you live in an area with hard water. Use the descaling program: fill the tank with descaling solution mixed as on the package, press and hold the program button for three seconds, and let the cycle finish. Then rinse the tank and run two tanks of clean water through the machine.",
                "Daily care. Empty the drip tray, rinse the portafilter and clean the group head with the brush.",
                "Warranty. The warranty is 1 year from the date of purchase. It does not cover damage from missing descaling.",
                "Troubleshooting. If the error light blinks red, the water tank is empty or not in place. Fill the tank and push it down firmly until it clicks. If the light keeps blinking, switch the machine off and on again.",
            ],
        ],
    ),
    PdfDoc(
        "home/manuals/robot-vacuum-quick-start.pdf",
        "Dustly R3 Robot Vacuum - Quick Start",
        [
            [
                "Welcome to the Dustly R3. This guide gets you cleaning in a few minutes.",
                "1. Charge. Place the charging dock against a wall, with space on both sides, and put the robot on it. Charge for 4 hours before the first use. The light on top turns white when the battery is full.",
                "2. Connect. Install the app and create an account. Pair the robot with the app over 2.4 GHz Wi-Fi. The robot does not support 5 GHz networks, so if your router combines the two, create a separate 2.4 GHz network for the pairing.",
                "3. Map your home. Start the first cleaning run with the doors open and the floor clear of cables. The robot builds a map. After the run, you can name the rooms and set no-go zones in the app, for example around a pet bowl.",
            ],
            [
                "4. Daily use. Press the button on top or start a run from the app. Empty the bin after each run, so the suction stays strong. Wash the filter once a month.",
                "Error codes. E3 means that the main brush is stuck: turn the robot over and remove hair and threads from the brush. E5 means that a cliff sensor is dirty: wipe the sensors on the underside of the robot with a dry cloth.",
                "Tips. Pick up socks and cables before a run. Use no-go zones around stairs. If the robot gets lost, restart it on the dock.",
            ],
        ],
    ),
    PdfDoc(
        "home/insurance/home-insurance-policy.pdf",
        "Home Insurance - Policy Summary HI-4410-2025",
        [
            [
                "Policy number: HI-4410-2025. Insured property: the house at 7 Willow Lane. This policy insures the buildings and the contents.",
                "What is covered. The policy covers fire, storm, escape of water, for example burst pipes, and theft. Contents are covered against the same events, including your furniture, appliances and clothing, up to the sum insured.",
                "Excess. You pay the first 250 GBP of every claim. For claims caused by subsidence, the excess is 1,000 GBP.",
            ],
            [
                "What is not covered. The policy does not cover damage from gradual leaks, which build up slowly over time, and it does not cover wear and tear or poor maintenance. Damage that you cause on purpose is not covered either.",
                "How to claim. Report the damage as soon as possible. Take photographs, and keep damaged items until the insurer has seen them. For burst pipes, turn off the water at the stopcock. Do not throw away receipts for emergency repairs.",
                "Renewal. The policy renews on 1 February each year. We will write to you about 21 days before the renewal date with the new premium.",
            ],
        ],
    ),
    PdfDoc(
        "personal/health/blood-test-results-2025.pdf",
        "Blood Test Results - 10 September 2025",
        [
            [
                "Patient: R. Levin (fictional). Date of test: 10 September 2025.",
                "Total cholesterol: 5.8 mmol/L. The reference limit is below 5.0 mmol/L, so the value is slightly high.",
                "Vitamin D: 38 nmol/L. The desired level is above 50 nmol/L, so the value is low.",
                "Iron: normal. Blood sugar: normal.",
            ],
            [
                "Doctor's note: the low vitamin D is common in the autumn and winter months. Please take a vitamin D supplement over winter, as recommended in the discussion. The cholesterol is only slightly raised. Recommend a diet with less saturated fat, regular exercise, and a recheck of the cholesterol in 6 months.",
                "Please book the follow-up appointment at the front desk. Contact the surgery earlier if you develop new symptoms.",
                "Reference ranges are given for adults. Values slightly outside the range are common and are not always a sign of illness. The result of the vitamin D test may change with the season, and the recheck in six months will show whether the supplement is enough.",
            ],
        ],
    ),
    PdfDoc(
        "travel/flight-booking-confirmation.pdf",
        "Skyward Air - Booking Confirmation",
        [
            [
                "Booking reference: QX7PLM.",
                "Outbound: flight SW 2480, London Gatwick to Lisbon, on 2 June 2025. Departure 07:10.",
                "Return: flight SW 2481, Lisbon to London, on 11 July 2025. Departure 18:45.",
                "Seat: 14A. Baggage: one checked bag of 23 kg and one cabin bag.",
                "Please check in online from 24 hours before departure. Arrive at the airport at least two hours before the flight, and bring a valid passport.",
                "Changes and cancellations: the booking can be changed up to 48 hours before departure for a fee. Extra baggage can be added at the airport at a higher price.",
            ],
        ],
    ),
    PdfDoc(
        "community/city-council-minutes-parking.pdf",
        "Riverton City Council - Minutes of the Meeting of 9 June 2025",
        [
            [
                "Present: Mayor Collins and six council members. The meeting opened at 18:00.",
                "Item 1: Mill Road car park. The council awarded the contract for the new 60-space car park on Mill Road to a local builder for 420,000 USD. The car park is expected to open in November.",
                "Item 2: parking fees. New parking fees in the town center will start on 1 August, at 1.50 USD per hour. Residents' permits are not affected.",
            ],
            [
                "Item 3: Main Street bike lane. The construction of the protected bike lane on Main Street is still planned to start in September, as approved in May. The transport department will inform shop owners about the schedule.",
                "Item 4: public comments. Two residents asked for more bike parking near the library. The matter was passed to the transport department.",
                "The meeting closed at 20:15. Next meeting: 14 July 2025.",
            ],
        ],
    ),
    PdfDoc(
        "community/solar-grant-application.pdf",
        "Grant Application - North Valley Energy Fund",
        [
            [
                "Applicant: the community center. Project: a 30 kWp rooftop solar system on the main building. Submitted on 20 March.",
                "Project cost. The total cost of the project is 31,000 EUR, including panels, inverter, installation and the grid connection.",
                "Funding request. We ask the North Valley Energy Fund for a grant of 12,400 EUR, which is 40 percent of the total cost. The remaining 18,600 EUR will come from the center's reserve and from a second local grant.",
            ],
            [
                "Expected results. The system is expected to produce 33,000 kWh per year, which covers about 70 percent of the electricity used by the building. The CO2 saving is about 12 tonnes per year.",
                "Benefit for the community. The money saved on electricity will be used for programs for children and seniors. The center will show the live production on a screen in the entrance hall, and it will offer a workshop on solar energy for local schools.",
                "Timeline. Installation is planned for the summer, and we ask for a decision on the grant by the end of May.",
            ],
        ],
    ),
]
