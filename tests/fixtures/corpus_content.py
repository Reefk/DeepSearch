"""Content of the synthetic English test corpus (``tests/fixtures/corpus/en/``).

Everything here was written from scratch for DeepSearch, so there are no licensing issues.
Topics are distinct, so a paraphrase query has one clearly right answer, with a few deliberate
near-neighbours (two coffee documents, two cycling documents, two budgets, three "learning"
documents) so that ranking is actually tested.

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

# ----------------------------------------------------------------------------- all documents

DOCUMENTS: list[TextDoc | DocxDoc | PdfDoc] = [
    # TXT
    TextDoc("meeting-notes-q3-planning.txt", MEETING_NOTES),
    TextDoc("recipe-sourdough-bread.txt", SOURDOUGH),
    TextDoc("bike-maintenance-checklist.txt", BIKE_MAINTENANCE),
    TextDoc("cafe-review.txt", CAFE_REVIEW, encoding="cp1252"),
    TextDoc("server-incident-report.txt", INCIDENT_REPORT),
    TextDoc("packing-list-iceland.txt", ICELAND_PACKING, encoding="utf-8-sig"),
    # MD
    TextDoc("python-virtual-environments.md", PYTHON_VENV),
    TextDoc("habit-tracking.md", HABITS),
    TextDoc("kyoto-itinerary.md", KYOTO),
    TextDoc("git-cheatsheet.md", GIT_CHEATSHEET),
    TextDoc("growing-tomatoes.md", TOMATOES),
    TextDoc("linear-algebra-study-plan.md", LINEAR_ALGEBRA),
    # DOCX
    DocxDoc(
        "invoice-INV-2024-11.docx",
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
        "apartment-lease-summary.docx",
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
        "job-offer-letter.docx",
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
        "lab-report-photosynthesis.docx",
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
        "solar-panel-project-proposal.docx",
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
        "conference-agenda.docx",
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
    # PDF
    PdfDoc(
        "lecture-neural-networks.pdf",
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
        "coffee-grinder-manual.pdf",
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
        "annual-budget-report-2025.pdf",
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
        "car-insurance-policy.pdf",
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
        "sleep-and-memory-review.pdf",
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
        "city-council-minutes-bike-lanes.pdf",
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
]
