# The picker's topic icons - plan (PROBLEMS.md §894)

> **Current (PROBLEMS.md §895):** the tints per tab below are gone. A drawing has
> no box: grey (#CFC8DE) until picked, then stroked in the FAM gradient
> (#F2C46B, #E88FA8, #9F8CF0, top left to bottom right). Team logos and the
> Sports tab's circles keep their colours in both states.

The owner, over a screenshot of "Pick what you care about" (News tab):
"This still doesn't feel like a finished product. It looks like a place
holder for something that's more polished." Picked from ten options: **1**
(a picture of its own for every topic, covering all topics, logically),
**3** (one consistent set), **5** (a tint per section), **6** (the + in one
column), **7** (the + as a real three-state button) and **9** (drop the
repeated section label). Not 4 (bigger tinted circles), not 8 (the arrow
stays, and only on a topic with subtopics), not 10 (tray).

## Why every row looked the same

`iconFor(label, world)` tried a list of word patterns and fell back to the
tab's icon. Nothing on the News tab matched a pattern ("Africa", "Asia",
"Diplomacy & foreign policy"...), so every row drew `news`. Two patterns
also matched inside words: `/cat/` drew a paw for "Education", `/rate/` a
chart for "Corporate news", `/pet/` a paw for "Competition".

## The plan

1. **The server picks the icon** (`subject_icons.py`), once, for every node
   of the tree it serves (`/api/follow/tree` gains `icon` on each entry;
   old clients ignore it). Both clients drew from their own copies of the
   word list; now they draw what the server names and keep their word list
   only for a typed topic the tree does not hold.
2. **How a node's icon is chosen**, first that answers:
   1. its own name in `NAMED` - every heading of both vocabularies (the
      seed tree and the owner's handoff tree, `docs/fam-categories-handoff/`)
      is listed by hand, so the choice is deliberate, not a pattern's;
   2. a word pattern over its name, whole words only. On the Sports tab only
      the sports patterns: "Carolina Hurricanes" is a hockey team, not a
      storm, "Houston Rockets" is not a launch;
   3. **its parent's icon**, walking up: a company draws its industry
      (Boeing draws Airlines' plane), a country its continent (France draws
      Europe), a city its state's pin, a team its league's ball;
   4. the tab's own icon.
   So a node the tree grows tomorrow is covered on the day it appears, by
   the same steps. `tests/test_subject_icons_894.py` walks both vocabularies
   and the additions file and fails if any heading falls through to step 4,
   or names a drawing a client cannot draw.
3. **One set** (option 3): new drawings are Lucide's (ISC licence, notice
   kept beside `CAT_ICONS`), on the same 24 grid, drawn at the same 1.6
   stroke with round caps as FAM's own. No set has the regions, so each is
   a circular lens on the map: Natural Earth's coastlines (public domain,
   via `world-atlas`) in an orthographic projection centred on the region,
   simplified. (Hand-traced outlines were tried first and read as
   scribbles at 18 px.) The iPhone's
   `SubjectIcons.swift` is generated from the same table
   (`tools/ios_icons.py`).
4. **A tint per tab** (option 5): the icon's square keeps its size; its
   ground and line take the tab's colour, quietly (`--ob-tint-*`): News
   copper, Sports green, Tech blue, Markets/Money teal, Culture rose,
   Business amber, Health red, Science violet. On "For You" each row takes
   its own tab's tint, so a mixed list still says where each thing lives.
5. **The + in one column** (option 6): in a list where some rows open
   (a ›) and some do not, a row that does not keeps an empty slot of the
   arrow's width, so every + lines up. The arrow is drawn only on a topic
   with subtopics, as before.
6. **The + is a real button** (option 7): unpicked, a ring in the text's
   muted colour with a + (stronger than before); picked, the ring fills
   copper and draws a tick, and the circle pops (0.85 -> 1.08 -> 1, 180 ms,
   the door's `codePop`); with reduced motion, no pop. The whole row stays
   the target (at least 54 pt tall).
7. **No repeated label** (option 9): on a tab, every row's small label was
   the tab's own name ("NEWS & POLITICS" eight times). Rows on a tab draw
   none; the label is kept where it tells something - "For You" and search,
   whose rows come from every tab.

Both clients: web (`static/index.html`) and iPhone (`ios/FAM/FAM/Views/Door.swift`).

## The table

Written from the code by `python tools/subject_icons_table.py` below the
line; the code is the source.

<!-- table -->

### The seed tree

| Tab | Subject | Drawing | Under it |
|---|---|---|---|
| sports | Trade Deadline | `swap` |  |
| sports | Salary Cap | `coin` |  |
| sports | World Record | `timer` |  |
| sports | American Football | `football` | football: College Football, Super Bowl, Quarterback Play, NFL, Cincinnati Bengals, Pittsburgh Steelers +22 |
| sports | Basketball | `basketball` | basketball: Playoff Basketball, Draft Prospects, NBA, WNBA, Euroleague, Atlanta Hawks +23 |
| sports | Soccer | `ball` | ball: Transfer Window, Champions League, World Cup, Premier League, Bundesliga, Major League Soccer +5 |
| sports | Baseball | `baseball` | baseball: MLB, World Series, Arizona Diamondbacks, Atlanta Braves, Baltimore Orioles, Boston Red Sox +19 |
| sports | Ice Hockey | `hockey` | hockey: NHL, Stanley Cup, Anaheim Ducks, Boston Bruins, Buffalo Sabres, Chicago Blackhawks +17 |
| sports | Golf | `golf` | golf: Major Championship |
| sports | Tennis | `tennis` | tennis: Australian Open, French Open |
| sports | Motorsport | `car` | car: Formula One, NASCAR, IndyCar |
| sports | Combat Sports | `boxing` | boxing: Boxing, Mixed Martial Arts, UFC, Professional Wrestling |
| sports | Olympic Sport | `rings` | rings: Summer Olympics, Winter Olympics, Paralympics |
| sports | Athletic Training | `dumbbell` | pulse: Injury Recovery |
| sports | Team Ownership | `briefcase` | briefcase: Stadium Funding, Sports Stadiums, Player Contracts, Sports Franchise |
| sports | High School Sports | `whistle` |  |
| sports | Cricket | `cricket` | cricket: Test Cricket, Indian Premier League |
| sports | Rugby | `rugby` | rugby: Rugby Union, Rugby League, Six Nations |
| sports | Cycling | `bike` | bike: Tour de France |
| sports | Track And Field | `shoe` | shoe: Marathons |
| sports | Winter Sports | `snow` | snow: Skiing, Figure Skating, Snowboarding |
| sports | Swimming | `swim` |  |
| sports | Horse Racing | `horse` | horse: Kentucky Derby |
| sports | College Sports | `cap` | basketball: College Basketball, March Madness; cap: NCAA |
| sports | Sports Betting | `dice` | trophy: Fantasy Sports |
| sports | Sports Media | `mic` | mic: Sports Broadcasting |
| sports | Pickleball | `paddle` |  |
| sports | Volleyball | `volleyball` |  |
| tech | Artificial Intelligence | `sparkles` | sparkles: Language Models, Machine Learning, Image Generation; car: Autonomous Vehicles; gavel: Tech Regulation; chat: Chatbots; eye: Deepfakes; apps: Data Centers |
| tech | Semiconductors | `chip` | chip: Semiconductor Manufacturing, Chip Manufacturing, Chip Export Controls |
| tech | Consumer Hardware | `phone` | phone: Smartphones; goggles: Wearables, Virtual Reality; laptop: Laptops; home: Smart Home |
| tech | Software Business | `code` | cloud: Cloud Computing; lock: Cybersecurity, Ransomware, Data Breaches, Hacking; code: Open Source, Programming |
| tech | Social Platforms | `chat` | chat: Content Moderation, Creator Economy |
| tech | Crypto | `bitcoin` | bitcoin: Digital Currency |
| tech | Space Technology | `rocket` | rocket: Reusable Rockets; satellite: Satellite Internet |
| tech | Quantum Computing | `atom` |  |
| tech | Robotics | `robot` | robot: Drones |
| tech | Big Tech | `apps` | gavel: Tech Antitrust; chart: Tech Earnings |
| tech | Data Privacy | `eye` | eye: Surveillance Technology |
| tech | Biotechnology | `dna` | dna: Gene Editing |
| tech | Telecommunications | `signal` | signal: Mobile Networks, Broadband |
| tech | Search Engines | `search` |  |
| money | Central Banks | `landmark` | landmark: Federal Reserve; percent: Interest Rates, Inflation |
| money | Markets | `chart` | chart: Stock Market, Market Volatility, Earnings Season, IPOs; receipt: Bond Market; pie: Index Funds |
| money | Housing Market | `home` | home: House Prices, Mortgage Rates, Rental Market |
| money | Commodity Prices | `gem` | fuel: Oil Price; gem: Gold Price; wheat: Food Prices |
| money | Personal Finance | `wallet` | wallet: Retirement Saving, Budgeting; card: Household Debt, Credit Scores; pie: Investing; cap: Student Loans |
| money | Taxation | `receipt` |  |
| money | Currency Markets | `coin` |  |
| money | Economy | `trend` | trend: Recession, Economic Growth; briefcase: Jobs Report, Unemployment; bag: Consumer Spending; receipt: National Debt |
| money | Banking | `card` | card: Bank Failures, Digital Banking, Credit Cards |
| money | Wealth Inequality | `scales` | gem: Billionaires |
| business | Startups | `rocket` | rocket: Venture Capital, Founder Stories |
| business | Corporate Strategy | `target` | handshake: Mergers Acquisitions; tag: Pricing Strategy; briefcase: Corporate Layoffs |
| business | Retail Business | `bag` | bag: Ecommerce; gem: Luxury Goods |
| business | Energy Business | `bolt` | fuel: Oil Companies; sun: Renewable Energy; plug: Electricity Grids |
| business | Airlines | `plane` | luggage: Air Travel; plane: Flights, Aviation Safety |
| business | Automotive Industry | `car` | plug: Electric Vehicles; alert: Car Recalls |
| business | Advertising | `megaphone` | megaphone: Marketing |
| business | Labour Market | `briefcase` | laptop: Remote Work; megaphone: Labor Unions, Labor Strikes; coin: Minimum Wage |
| business | Streaming Business | `tv` |  |
| business | Local Business | `pin` |  |
| business | Corporate Governance | `users` | coin: Executive Pay; alert: Corporate Scandals; users: Shareholder Activism |
| business | Pharmaceutical Industry | `pill` | pill: Drug Pricing |
| business | Manufacturing | `factory` | factory: Factory Jobs |
| business | Logistics | `truck` | ship: Shipping Industry; truck: Trucking |
| business | Agriculture | `wheat` | wheat: Farming, Farm Subsidies |
| business | Commercial Real Estate | `building` | building: Office Space |
| business | Tourism Industry | `luggage` | luggage: Hotels; ship: Cruise Industry |
| business | Insurance Industry | `umbrella` |  |
| business | Defense Industry | `shield` | shield: Defense Contractors |
| business | Food Industry | `utensils` | utensils: Fast Food, Restaurant Chains |
| business | Small Business | `shop` |  |
| business | Nonprofit Sector | `care` | care: Philanthropy, Charity Fundraising |
| culture | Film | `film` | film: Hollywood, Box Office, Film Franchises, Documentaries, Animation, Horror Films +3; trophy: Awards Season |
| culture | Television | `tv` | tv: Streaming Shows, Reality Television, Sitcoms, Late Night Television, Anime |
| culture | Music Industry | `note` | note: Pop Music, Live Touring, Rock Music, Classical Music, Jazz Music, K-pop +1; mic: Hip Hop; guitar: Country Music |
| culture | Celebrity | `star` | star: Celebrity Comeback, Celebrity Scandals; crown: Royal Family |
| culture | Books | `book` | book: Publishing, Novels, Poetry, Comics, Children's books, Science Fiction +2 |
| culture | Food Culture | `utensils` | utensils: Restaurants, Fine Dining, Local Restaurants; chef: Food Scene, Cooking, Baking, Recipes; coffee: Wine, Coffee, Craft Beer |
| culture | Local Events | `calendar` |  |
| culture | Fashion | `shirt` | shirt: Streetwear; beauty: Beauty Industry, Skincare |
| culture | Video Games | `gamepad` | gamepad: Esports, Indie Games, Game Consoles |
| culture | Internet Trends | `hash` | hash: Short Video, Memes, Influencers, Conspiracy Theories |
| culture | Art World | `palette` | palette: Museums, Architecture, Street Art, Graphic Design; camera: Photography |
| culture | Magic | `wand` |  |
| culture | Performing Arts | `mask` | mask: Theatre, Dance, Opera, Circus, Broadway, Ballet; smile: Comedy |
| culture | History | `scroll` | shovel: Ancient History; medal: Military History; swords: World War; scroll: American History |
| culture | Religion | `pray` | church: Christianity, Catholic Church; pray: Islam, Judaism, Buddhism, Hinduism |
| culture | Philosophy | `bulb` | bulb: Ethics |
| culture | Mythology | `castle` | castle: Folklore |
| culture | True Crime | `fingerprint` |  |
| culture | Podcasts | `headphones` |  |
| culture | News Media | `news` | news: Journalism, Local Newspapers; megaphone: Press Freedom |
| culture | Relationships | `hearts` | hearts: Dating Apps, Marriage, Weddings, Friendship |
| culture | Family Life | `family` | family: Parenting, Childcare, Screen Time |
| culture | Home And Garden | `flower` | flower: Gardening; palette: Interior Design; home: Home Improvement |
| culture | Pets | `paw` | paw: Pet Care |
| culture | Travel | `luggage` | luggage: Travel Destinations, Budget Travel, Theme Parks |
| culture | Hobbies | `puzzle` | gamepad: Board Games; puzzle: Chess, Crossword Puzzles, Collecting |
| culture | Outdoor Recreation | `tent` | tent: Hiking, Camping, Fishing, Rock Climbing |
| culture | Unexplained Mysteries | `ghost` | ghost: UFOs, Paranormal |
| culture | Languages | `chat` | chat: Linguistics |
| health | Nutrition | `apple` | apple: Weight Loss, Protein Intake; chef: Ultra Processed Food |
| health | Mental Health | `brain` | brain: Anxiety, Burnout, Focus And Attention, Depression, ADHD, Therapy +3 |
| health | Sleep Quality | `moon` | moon: Sleep Research |
| health | Exercise Science | `dumbbell` | dumbbell: Strength Training, Endurance Training, Yoga |
| health | Medicine | `stethoscope` | syringe: Vaccines, Infectious Disease, Pandemics, Flu Season, Covid, Measles +1; ribbon: Cancer Research; users: Public Health; hospital: Hospitals, Emergency Rooms; stethoscope: Chronic Disease, Dental Health, Diabetes, Heart Disease, Dementia, Obesity; chef: Food Safety |
| health | Ageing | `hourglass` | hourglass: Longevity Research |
| health | Habit Formation | `repeat` |  |
| health | Women's health | `venus` | venus: Menopause, Pregnancy, Fertility |
| health | Men's health | `mars` | mars: Testosterone |
| health | Child Health | `baby` | baby: Pediatrics |
| health | Medical Research | `microscope` | microscope: Clinical Trials |
| health | Healthcare System | `hospital` | umbrella: Health Insurance; stethoscope: Health Policy; hospital: Medicare, Medicaid, Nursing |
| health | Prescription Drugs | `pill` | pill: Weight Loss Drugs, Antibiotics, Drug Approvals |
| health | Addiction | `sprout` | sprout: Opioids, Alcohol, Vaping, Gambling Addiction |
| health | Disability | `access` | access: Accessibility |
| science | Space Science | `orbit` | orbit: Mars Missions, Black Holes, Moon Missions, Asteroids, Exoplanets; telescope: Telescopes; sun: Solar System |
| science | Climate Science | `thermo` | tornado: Extreme Weather, Heat Waves; thermo: Carbon Removal, Climate Change; leaf: Deforestation; storm: Tropical Storms, Winter Storms |
| science | Biology | `dna` | dna: Genetics, Microbiome, Virology, Evolutionary Biology, Human Origins; brain: Neuroscience |
| science | Physics | `atom` | atom: Particle Physics, Quantum Physics; bolt: Fusion Power |
| science | Earth Science | `mountain` | mountain: Earthquakes, Volcanoes, Geology; wave: Ocean Science |
| science | Materials Science | `flask` |  |
| science | Archaeology | `shovel` | shovel: Ancient Egypt |
| science | Psychology | `brain` | brain: Human Behavior, Cognitive Biases, Memory Research |
| science | Wildlife | `paw` | paw: Endangered Species, Animal Behavior, Insects, Bird Migration; wave: Marine Life |
| science | Paleontology | `bone` | bone: Dinosaurs |
| science | Environmental Protection | `leaf` | leaf: Conservation, Pollution, Recycling, Plastic Pollution |
| science | Mathematics | `sigma` |  |
| science | Nobel Prizes | `medal` |  |
| science | Research Funding | `microscope` |  |
| world | Geopolitical Conflict | `swords` | mideast: Middle East, Israel, Gaza, Iran, Lebanon, Tel Aviv +1; swords: Ukraine; asia: Taiwan |
| world | Elections And Politics | `vote` | vote: Presidential Election, Polling, National Elections; users: Political Parties; landmark: Congress, Government Shutdown, State Politics, Parliament; flag: White House; gavel: Supreme Court |
| world | Trade Policy | `ship` | ship: Tariffs, Sanctions |
| world | Immigration | `passport` | passport: Border Security, Asylum Seekers, Deportations |
| world | Energy Security | `bolt` | fuel: Oil Supply; plug: Power Grid |
| world | Urban Policy | `building` | home: Urban Housing, Homelessness; bridge: Public Transport |
| world | Food Supply | `wheat` |  |
| world | Local News | `pin` | landmark: Town Council; pencil: Local Schools, School Board; vote: Local Elections; building: Zoning; plug: Power Outage |
| world | International Law | `gavel` | scales: War Crimes |
| world | Global Development | `sprout` | care: Global Poverty, Foreign Aid, Humanitarian Aid |
| world | Crime And Justice | `siren` | siren: Policing, Prisons; target: Gun Violence; fingerprint: Organized Crime, Fraud; hand: Sexual Abuse; lock: Cybercrime; gavel: Criminal Trials |
| world | Education | `school` | school: Education Policy; cap: Higher Education; pencil: Teachers, School Safety, Standardized Testing |
| world | Human Rights | `hand` | passport: Refugees; hand: Civil Rights, LGBTQ rights, Women's rights; megaphone: Free Speech |
| world | Military | `medal` | shield: NATO; radiation: Nuclear Weapons; medal: Defense Spending |
| world | Terrorism | `shield` |  |
| world | Diplomacy | `handshake` | handshake: Foreign Policy; globe: United Nations |
| world | Social Policy | `users` | pulse: Abortion Policy; target: Gun Control; care: Welfare Programs; pill: Drug Policy |
| world | Climate Policy | `thermo` | thermo: Climate Agreements, Carbon Emissions |
| world | Natural Disasters | `storm` | flame: Wildfires; drop: Floods; care: Disaster Relief |
| world | Infrastructure | `bridge` | bridge: Roads And Bridges; drop: Water Systems |
| world | Protests | `megaphone` |  |

### The handoff tree

| Tab | Subject | Drawing | Under it |
|---|---|---|---|
| world | Top stories | `news` |  |
| world | US politics | `flag` | flag: Trump & the White House; landmark: Congress, State politics; gavel: Supreme Court & the courts; vote: Elections; users: Political parties |
| world | Issues | `megaphone` | passport: Immigration; pulse: Abortion; target: Guns; hand: Civil rights & liberties; home: Housing & homelessness; care: Welfare & benefits; bridge: Infrastructure & transit |
| world | Crime & justice | `siren` | gavel: Trials & sentencing; siren: Policing & prisons; fingerprint: Fraud & organized crime, True crime |
| world | Education | `school` | pencil: K-12 schools; cap: Higher education |
| world | Weather & disasters | `storm` | storm: Weather & storms; flame: Wildfires; mountain: Earthquakes & volcanoes |
| world | Local news | `pin` | pin: California, Florida, Illinois, New York, Texas, Washington State +1 |
| world | Wars & conflicts | `swords` |  |
| world | Diplomacy & foreign policy | `handshake` |  |
| world | Military & defense | `medal` |  |
| world | Security & terrorism | `shield` |  |
| world | Global development & human rights | `care` |  |
| world | Europe | `europe` | europe: United Kingdom, France, Spain, Russia, Germany, Italy; swords: Ukraine war |
| world | Middle East | `mideast` | mideast: Israel & Gaza, Iran |
| world | Asia | `asia` | asia: China & Taiwan, India, Japan, South Korea |
| world | Americas | `americas` | americas: Canada, Latin America, Brazil, Mexico |
| world | Africa | `africa` |  |
| world | Australia & Pacific | `oceania` |  |
| business | Corporate news | `building` | users: Leadership & governance; handshake: Mergers & acquisitions; briefcase: Layoffs & restructuring; chart: Earnings Reports |
| business | Startups & venture capital | `rocket` | chart: IPOs |
| business | Small business | `shop` |  |
| business | Work & labor | `briefcase` | megaphone: Unions & strikes; laptop: Workplace trends |
| business | Consumer protection & recalls | `alert` |  |
| business | Nonprofits & philanthropy | `care` |  |
| business | Industries | `factory` | megaphone: Advertising & marketing, Dentsu, Havas, Omnicom, Publicis, WPP; wheat: Agriculture & food supply, ADM, Bunge, Cargill, John Deere, Tyson Foods; plane: Airlines & aviation, Airbus, American Airlines, Boeing, Delta Air Lines, United Airlines; car: Autos, Self-driving cars, Ford, General Motors, Hyundai, Toyota +5; shield: Defense industry, Anduril, BAE Systems, General Dynamics, Lockheed Martin, Northrop Grumman +1; bolt: Energy, Constellation Energy, Dominion Energy, Duke Energy, NextEra Energy; utensils: Food & restaurant industry, Chipotle, McDonald's, Restaurant Brands International, Starbucks, Yum! Brands; umbrella: Insurance, Allstate, GEICO, Liberty Mutual, Progressive Insurance, State Farm; factory: Manufacturing, 3M, Caterpillar, GE Aerospace, Honeywell, Siemens; news: Media & journalism, Comcast, Disney, Paramount Skydance, The New York Times, Warner Bros Discovery; pickaxe: Mining & critical minerals, BHP, Freeport-McMoRan, Glencore, MP Materials, Rio Tinto; pill: Pharma & biotech, Eli Lilly, Johnson & Johnson, Merck, Novo Nordisk, Pfizer; bag: Retail & e-commerce, Costco, Shein, Target, Walmart; ship: Shipping & supply chains, DHL, FedEx, Maersk, MSC, UPS; rocket: Space Industry, Axiom Space, Blue Origin, Firefly Aerospace, Rocket Lab, SpaceX; plug: Electric vehicles, Power grid & utilities, BYD, Geely, Lucid, Rivian +3; fuel: Oil & gas, BP, Chevron, ExxonMobil, Saudi Aramco, Shell; sun: Renewable energy, Enphase, First Solar, Ørsted, Sunrun, Vestas; radiation: Nuclear energy, Cameco, NuScale, Oklo, Westinghouse; home: Home Depot; sparkles: Pony.ai |
| money | Markets | `chart` | chart: Stock market, Dow Jones, Nasdaq, Russell 2000, S&P 500, VIX; coin: Global markets & currencies; receipt: Bonds & credit; gem: Commodities; bitcoin: Crypto; dice: Prediction markets |
| money | Investing | `pie` | pie: BlackRock, Charles Schwab, Fidelity Investments, State Street, Vanguard |
| money | Economy | `trend` | percent: Inflation & prices; briefcase: Jobs & wages; landmark: The Fed & interest rates; receipt: Federal budget & debt; ship: Trade & tariffs |
| money | Banking & fintech | `card` | card: Bank of America, Citigroup, Goldman Sachs, JPMorgan Chase, Wells Fargo |
| money | Personal finance | `wallet` | wallet: Retirement & Social Security; card: Credit & debt |
| money | Real estate & housing | `home` | home: Housing market, Mortgage rates; building: Commercial real estate |
| money | Taxes | `receipt` |  |
| money | Wealth & inequality | `scales` |  |
| tech | Artificial intelligence | `sparkles` | chat: AI models & chatbots; apps: AI data centers; sparkles: AI Companies, Anthropic, DeepSeek, Google DeepMind, Mistral AI, OpenAI |
| tech | Big Tech | `apps` | apps: Apple, Google, Microsoft, Meta, Amazon, Nvidia +1 |
| tech | Semiconductors | `chip` | chip: AMD, ASML, Broadcom, Intel, TSMC |
| tech | Cybersecurity | `lock` | lock: Cloudflare, CrowdStrike, Fortinet, Palo Alto Networks, Zscaler |
| tech | Privacy & surveillance | `eye` |  |
| tech | Gadgets | `phone` | phone: Smartphones; laptop: Computers; home: Smart home; goggles: Wearables & VR |
| tech | Software | `code` | cloud: Cloud computing; code: Programming & developer tools |
| tech | Social media | `chat` | chat: Discord, Reddit, Snapchat, TikTok, X (Twitter) |
| tech | Tech policy & regulation | `gavel` |  |
| tech | Robotics & automation | `robot` |  |
| tech | Quantum computing | `atom` | atom: D-Wave, IBM, IonQ, Quantinuum, Rigetti |
| tech | Telecom & internet | `signal` | signal: AT&T, Charter Spectrum, Starlink, T-Mobile, Verizon |
| science | Space | `orbit` | rocket: Missions & launches, Space Agencies, Major Missions, CNSA, ESA, ISRO +7; telescope: Astronomy |
| science | Biology | `dna` | dna: Genetics & evolution; brain: Neuroscience |
| science | Animals & wildlife | `paw` |  |
| science | Climate & environment | `leaf` | thermo: Climate change; leaf: Environment & conservation |
| science | Earth & oceans | `wave` |  |
| science | Physics | `atom` |  |
| science | Chemistry & materials | `flask` |  |
| science | Mathematics | `sigma` |  |
| science | Dinosaurs & fossils | `bone` |  |
| science | Psychology | `brain` |  |
| health | Conditions & diseases | `stethoscope` | heart: Heart health; ribbon: Cancer; brain: Dementia & brain health; drop: Diabetes & obesity; syringe: Infectious diseases & vaccines; shield: Autoimmune conditions |
| health | Mental health | `brain` | brain: Anxiety, depression & stress, ADHD & focus; sprout: Addiction & recovery |
| health | Wellness | `heart` | apple: Nutrition & diet; dumbbell: Fitness & exercise, Equinox, Garmin, Peloton, Planet Fitness, Strava; moon: Sleep; hourglass: Aging & longevity |
| health | Women's health | `venus` |  |
| health | Men's health | `mars` |  |
| health | Children's health | `baby` |  |
| health | Healthcare & policy | `hospital` | hospital: Medicare & Medicaid; umbrella: Health insurance & costs; users: Public health |
| health | Medical research & treatments | `microscope` |  |
| sports | NFL | `football` | football: Arizona Cardinals, Atlanta Falcons, Baltimore Ravens, Buffalo Bills, Carolina Panthers, Chicago Bears +26 |
| sports | NBA | `basketball` | basketball: Atlanta Hawks, Boston Celtics, Brooklyn Nets, Charlotte Hornets, Chicago Bulls, Cleveland Cavaliers +24 |
| sports | WNBA | `basketball` | basketball: Atlanta Dream, Chicago Sky, Connecticut Sun, Dallas Wings, Golden State Valkyries, Indiana Fever +9 |
| sports | MLB | `baseball` | baseball: Arizona Diamondbacks, Athletics, Atlanta Braves, Baltimore Orioles, Boston Red Sox, Chicago Cubs +24 |
| sports | NHL | `hockey` | hockey: Anaheim Ducks, Boston Bruins, Buffalo Sabres, Calgary Flames, Carolina Hurricanes, Chicago Blackhawks +26 |
| sports | College sports | `cap` | football: College football; basketball: College basketball; cap: UCLA Bruins, Cal Golden Bears, Conferences, ACC, Big 12, Big East +2 |
| sports | Soccer | `ball` | ball: Premier League, Champions League, MLS, European leagues, World Cup & international, Women's soccer +18 |
| sports | Golf | `golf` | golf: PGA Tour |
| sports | Tennis | `tennis` |  |
| sports | Motorsport | `car` | car: Formula 1, NASCAR, IndyCar, Alpine, Aston Martin, Audi +8 |
| sports | Combat sports | `boxing` | boxing: Boxing, MMA & UFC, Pro wrestling |
| sports | Olympics | `rings` |  |
| sports | Winter sports | `snow` | snow: Skiing & snowboarding, Figure skating |
| sports | Track & field | `shoe` |  |
| sports | Cricket | `cricket` |  |
| sports | Rugby | `rugby` |  |
| sports | Cycling | `bike` |  |
| sports | Horse racing | `horse` |  |
| sports | Pickleball | `paddle` |  |
| sports | Sports betting | `dice` |  |
| sports | Fantasy sports | `trophy` |  |
| sports | Sports business | `briefcase` |  |
| culture | Movies | `film` |  |
| culture | TV & streaming | `tv` | tv: Disney+, HBO Max, Netflix, Prime Video, YouTube |
| culture | Music | `note` | mic: Pop & K-pop, Hip-hop, Ariana Grande, Bruno Mars, Justin Bieber, Taylor Swift +6; guitar: Rock & metal, Country, Foo Fighters, Linkin Park, Metallica, Chris Stapleton +4; note: Classical & jazz, Latin, Bad Bunny, Feid, Karol G, Peso Pluma +1 |
| culture | Celebrities | `star` | star: Jenna Ortega, Kim Kardashian, Sydney Sweeney, Timothée Chalamet, Zendaya |
| culture | Royals | `crown` |  |
| culture | Video games | `gamepad` | gamepad: Epic Games, Nintendo, PlayStation, Roblox, Xbox |
| culture | Anime & comics | `anime` |  |
| culture | Comedy | `smile` | smile: Kevin Hart, Matt Rife, Nate Bargatze, Sebastian Maniscalco, Shane Gillis |
| culture | Podcasts | `headphones` |  |
| culture | Pop culture & trends | `hash` |  |
| culture | Awards shows | `trophy` |  |
| culture | Food & drink | `utensils` | chef: Cooking & recipes; utensils: Restaurants & dining; coffee: Wine, beer & coffee |
| culture | Travel | `luggage` | mountain: National parks; luggage: Hotels & cruises, Theme Parks |
| culture | Home & garden | `flower` | flower: Gardening; home: Home improvement & design |
| culture | Family & parenting | `family` |  |
| culture | Relationships | `hearts` | hearts: Dating Weddings |
| culture | Fashion & beauty | `shirt` |  |
| culture | Pets | `paw` |  |
| culture | Hobbies & games | `puzzle` |  |
| culture | Outdoors | `tent` |  |
| culture | Cars & driving | `car` |  |
| culture | Shopping & deals | `tag` |  |
| culture | Holidays & traditions | `gift` |  |
| culture | Art & design | `palette` | palette: Architecture |
| culture | Books | `book` |  |
| culture | Theater & dance | `mask` |  |
| culture | History | `scroll` | scroll: American history, African History, Asian History, European History, Exploration Explorers, History of Science Technology +6; medal: World wars & military history; shovel: Ancient history & archaeology; swords: Civil War, Cold War, Vietnam War, World War I, World War II |
| culture | Religion | `pray` | church: Christianity, Catholic Church & the Pope; pray: Islam, Judaism, Hinduism, Buddhism |
| culture | Philosophy | `bulb` |  |
| culture | Myths & mysteries | `wand` |  |
| culture | Indigenous cultures | `feather` |  |
