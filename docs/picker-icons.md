# The picker's topic icons - plan (PROBLEMS.md §896)

> **Current (PROBLEMS.md §897):** the tints per tab below are gone. A drawing has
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
   the same steps. `tests/test_subject_icons_896.py` walks both vocabularies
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
| sports | Salary Cap | `coins` |  |
| sports | World Record | `timer` |  |
| sports | American Football | `football` | football: College Football, NFL, Cincinnati Bengals, Pittsburgh Steelers, Baltimore Ravens, Cleveland Browns +20; trophy: Super Bowl; target: Quarterback Play |
| sports | Basketball | `basketball` | trophy: Playoff Basketball; user-search: Draft Prospects; basketball: NBA, WNBA, Euroleague, Atlanta Hawks, Boston Celtics, Brooklyn Nets +21 |
| sports | Soccer | `ball` | swap: Transfer Window; ball: Champions League, Premier League, Bundesliga, Major League Soccer, Womens Football; trophy: World Cup; europe: Spanish Football; globe: International Football; clipboard: Football Managers; ticket: World Cup Qualifiers |
| sports | Baseball | `baseball` | baseball: MLB, World Series, Arizona Diamondbacks, Atlanta Braves, Baltimore Orioles, Boston Red Sox +19 |
| sports | Ice Hockey | `hockey` | hockey: NHL, Stanley Cup, Anaheim Ducks, Boston Bruins, Buffalo Sabres, Chicago Blackhawks +17 |
| sports | Golf | `golf` | golf: Major Championship |
| sports | Tennis | `tennis` | tennis: Australian Open, French Open |
| sports | Motorsport | `car` | car: Formula One, NASCAR, IndyCar |
| sports | Combat Sports | `boxing` | boxing: Boxing, UFC; hand-fist: Mixed Martial Arts; user-round: Professional Wrestling |
| sports | Olympic Sport | `rings` | sun: Summer Olympics; snow: Winter Olympics; access: Paralympics |
| sports | Athletic Training | `dumbbell` | pulse: Injury Recovery |
| sports | Team Ownership | `briefcase` | coins: Stadium Funding; building: Sports Stadiums; file-signature: Player Contracts; briefcase: Sports Franchise |
| sports | High School Sports | `whistle` |  |
| sports | Cricket | `cricket` | cricket: Test Cricket, Indian Premier League |
| sports | Rugby | `rugby` | rugby: Rugby Union, Rugby League; flag: Six Nations |
| sports | Cycling | `bike` | bike: Tour de France |
| sports | Track And Field | `shoe` | shoe: Marathons |
| sports | Winter Sports | `snow` | mountain-snow: Skiing; snowflake: Figure Skating; snow: Snowboarding |
| sports | Swimming | `swim` |  |
| sports | Horse Racing | `horse` | horse: Kentucky Derby |
| sports | College Sports | `cap` | basketball: College Basketball, March Madness; cap: NCAA |
| sports | Sports Betting | `dice` | trophy: Fantasy Sports |
| sports | Sports Media | `mic` | mic: Sports Broadcasting |
| sports | Pickleball | `paddle` |  |
| sports | Volleyball | `volleyball` |  |
| tech | Artificial Intelligence | `sparkles` | bot-message-square: Language Models; brain-circuit: Machine Learning; navigation: Autonomous Vehicles; gavel: Tech Regulation; chat: Chatbots; eye: Deepfakes; server: Data Centers; image: Image Generation |
| tech | Semiconductors | `chip` | factory: Semiconductor Manufacturing, Chip Manufacturing; ship-cargo: Chip Export Controls |
| tech | Consumer Hardware | `phone` | phone: Smartphones; watch: Wearables; laptop: Laptops; goggles: Virtual Reality; home: Smart Home |
| tech | Software Business | `code` | cloud: Cloud Computing; lock: Cybersecurity; git-branch: Open Source; code: Programming; file-lock: Ransomware; shield-alert: Data Breaches; bug: Hacking |
| tech | Social Platforms | `chat` | shield-check: Content Moderation; video: Creator Economy |
| tech | Crypto | `bitcoin` | coins: Digital Currency |
| tech | Space Technology | `satellite` | rocket: Reusable Rockets; satellite: Satellite Internet |
| tech | Quantum Computing | `atom` |  |
| tech | Robotics | `robot` | drone: Drones |
| tech | Big Tech | `monitor-smartphone` | gavel: Tech Antitrust; chart: Tech Earnings |
| tech | Data Privacy | `eye` | cctv: Surveillance Technology |
| tech | Biotechnology | `dna` | scissors: Gene Editing |
| tech | Telecommunications | `signal` | signal: Mobile Networks; wifi: Broadband |
| tech | Search Engines | `search` |  |
| money | Central Banks | `landmark` | landmark: Federal Reserve; percent: Interest Rates; tag: Inflation |
| money | Markets | `chart` | candlestick-chart: Stock Market; receipt: Bond Market; activity: Market Volatility; pie: Index Funds; calendar: Earnings Season; bell: IPOs |
| money | Housing Market | `home` | house-plus: House Prices; percent: Mortgage Rates; key: Rental Market |
| money | Commodity Prices | `package` | fuel: Oil Price; gem: Gold Price; wheat: Food Prices |
| money | Personal Finance | `wallet` | piggy-bank: Retirement Saving; receipt: Household Debt; calculator: Budgeting; pie: Investing; cap: Student Loans; gauge: Credit Scores |
| money | Taxation | `receipt` |  |
| money | Currency Markets | `banknote` |  |
| money | Economy | `trend` | trending-down: Recession; clipboard-list: Jobs Report; briefcase: Unemployment; bag: Consumer Spending; receipt: National Debt; trend: Economic Growth |
| money | Banking | `card` | alert: Bank Failures; phone: Digital Banking; card: Credit Cards |
| money | Wealth Inequality | `scales` | crown: Billionaires |
| business | Startups | `rocket` | hand-coins: Venture Capital; bulb: Founder Stories |
| business | Corporate Strategy | `target` | handshake: Mergers Acquisitions; tag: Pricing Strategy; user-minus: Corporate Layoffs |
| business | Retail Business | `bag` | shopping-cart: Ecommerce; gem: Luxury Goods |
| business | Energy Business | `bolt` | fuel: Oil Companies; sun: Renewable Energy; plug: Electricity Grids |
| business | Airlines | `plane` | luggage: Air Travel; plane: Flights; shield-check: Aviation Safety |
| business | Automotive Industry | `car` | battery-charging: Electric Vehicles; alert: Car Recalls |
| business | Advertising | `megaphone` | presentation: Marketing |
| business | Labour Market | `briefcase` | laptop: Remote Work; users: Labor Unions; coins: Minimum Wage; megaphone: Labor Strikes |
| business | Streaming Business | `tv` |  |
| business | Local Business | `pin` |  |
| business | Corporate Governance | `users` | coins: Executive Pay; alert: Corporate Scandals; megaphone: Shareholder Activism |
| business | Pharmaceutical Industry | `pill` | tag: Drug Pricing |
| business | Manufacturing | `cog` | factory: Factory Jobs |
| business | Logistics | `truck` | ship: Shipping Industry; truck: Trucking |
| business | Agriculture | `wheat` | tractor: Farming; coins: Farm Subsidies |
| business | Commercial Real Estate | `building` | building: Office Space |
| business | Tourism Industry | `luggage` | bed: Hotels; ship: Cruise Industry |
| business | Insurance Industry | `umbrella` |  |
| business | Defense Industry | `shield` | crosshair: Defense Contractors |
| business | Food Industry | `utensils` | hamburger: Fast Food; shop: Restaurant Chains |
| business | Small Business | `shop` |  |
| business | Nonprofit Sector | `care` | care: Philanthropy; gift: Charity Fundraising |
| culture | Film | `film` | star: Hollywood; ticket: Box Office; trophy: Awards Season; layers: Film Franchises; camera: Documentaries; clapperboard: Animation; ghost: Horror Films; shield: Superhero Films; award: Film Festivals; video: Independent Film |
| culture | Television | `tv` | tv-minimal-play: Streaming Shows; camera: Reality Television; smile: Sitcoms; moon: Late Night Television; anime: Anime |
| culture | Music Industry | `note` | mic-vocal: Pop Music; ticket: Live Touring; mic: Hip Hop; guitar: Country Music; guitar-electric: Rock Music; piano: Classical Music; music-3: Jazz Music; music-2: K-pop; headphones: Music Streaming |
| culture | Celebrity | `star` | trend: Celebrity Comeback; alert: Celebrity Scandals; crown: Royal Family |
| culture | Books | `book` | printer: Publishing; book: Novels; feather: Poetry; anime: Comics; baby: Children's books; rocket: Science Fiction; wand: Fantasy Novels; book-open-text: Literary Fiction |
| culture | Food Culture | `utensils` | shop: Restaurants; concierge-bell: Fine Dining; flame: Food Scene; pin: Local Restaurants; chef: Cooking; wine: Wine; coffee: Coffee; beer: Craft Beer; croissant: Baking; book: Recipes |
| culture | Local Events | `calendar` |  |
| culture | Fashion | `shirt` | shirt: Streetwear; beauty: Beauty Industry; drop: Skincare |
| culture | Video Games | `gamepad` | joystick: Esports; puzzle: Indie Games; monitor: Game Consoles |
| culture | Internet Trends | `hash` | video: Short Video; meme: Memes; user-star: Influencers; eye: Conspiracy Theories |
| culture | Art World | `palette` | image: Museums; camera: Photography; building: Architecture; spray-can: Street Art; design: Graphic Design |
| culture | Magic | `wand` |  |
| culture | Performing Arts | `mask` | mask: Theatre; smile: Comedy; disco: Dance; mic-vocal: Opera; tent-tree: Circus; theater: Broadway; footprints: Ballet |
| culture | History | `scroll` | shovel: Ancient History; medal: Military History; swords: World War; flag: American History |
| culture | Religion | `pray` | cross: Christianity; moon: Islam; star: Judaism; flower: Buddhism; flame: Hinduism; church: Catholic Church |
| culture | Philosophy | `bulb` | scales: Ethics |
| culture | Mythology | `castle` | book: Folklore |
| culture | True Crime | `search` |  |
| culture | Podcasts | `podcast` |  |
| culture | News Media | `newspaper` | pen-line: Journalism; megaphone: Press Freedom; newspaper: Local Newspapers |
| culture | Relationships | `hearts` | phone: Dating Apps; gem: Marriage; cake: Weddings; users: Friendship |
| culture | Family Life | `family` | family: Parenting; baby: Childcare; phone: Screen Time |
| culture | Home And Garden | `flower` | sprout: Gardening; sofa: Interior Design; home: Home Improvement |
| culture | Pets | `paw` | bone: Pet Care |
| culture | Travel | `luggage` | map: Travel Destinations; tag: Budget Travel; ferris-wheel: Theme Parks |
| culture | Hobbies | `puzzle` | dice: Board Games; crown: Chess; puzzle: Crossword Puzzles; gem: Collecting |
| culture | Outdoor Recreation | `tent` | mountain: Hiking; tent: Camping; fishing-rod: Fishing; mountain-snow: Rock Climbing |
| culture | Unexplained Mysteries | `ghost` | orbit: UFOs; ghost: Paranormal |
| culture | Languages | `languages` | chat: Linguistics |
| health | Nutrition | `apple` | salad: Weight Loss; beef: Protein Intake; chef: Ultra Processed Food |
| health | Mental Health | `brain` | frown: Anxiety; battery-low: Burnout; target: Focus And Attention; cloud-rain: Depression; bolt: ADHD; chat: Therapy; user: Loneliness; apple: Eating Disorders; pill: Psychedelic Therapy |
| health | Sleep Quality | `moon` | bed: Sleep Research |
| health | Exercise Science | `dumbbell` | dumbbell: Strength Training; timer: Endurance Training; person-standing: Yoga |
| health | Medicine | `stethoscope` | syringe: Vaccines; ribbon: Cancer Research; users: Public Health; hospital: Hospitals; bug: Infectious Disease; stethoscope: Chronic Disease; smile: Dental Health; chef: Food Safety; siren: Emergency Rooms; globe: Pandemics; thermo: Flu Season; biohazard: Covid; shield-plus: Measles; bird: Bird Flu; drop: Diabetes; heart: Heart Disease; brain: Dementia; scales: Obesity |
| health | Ageing | `hourglass` | microscope: Longevity Research |
| health | Habit Formation | `repeat` |  |
| health | Women's health | `venus` | thermo: Menopause; baby: Pregnancy; egg: Fertility |
| health | Men's health | `mars` | mars: Testosterone |
| health | Child Health | `baby` | stethoscope: Pediatrics |
| health | Medical Research | `microscope` | flask: Clinical Trials |
| health | Healthcare System | `hospital` | umbrella: Health Insurance; gavel: Health Policy; passport: Medicare, Medicaid; syringe: Nursing |
| health | Prescription Drugs | `pill` | syringe: Weight Loss Drugs; pill-bottle: Antibiotics; badge-check: Drug Approvals |
| health | Addiction | `sprout` | pill: Opioids; wine: Alcohol; cloud: Vaping; dice: Gambling Addiction |
| health | Disability | `access` | access: Accessibility |
| science | Space Science | `orbit` | rocket: Mars Missions; telescope: Telescopes; circle-dashed: Black Holes; moon: Moon Missions; circle-dot: Asteroids; globe: Exoplanets; sun: Solar System |
| science | Climate Science | `thermo` | tornado: Extreme Weather; leaf: Carbon Removal; thermo: Climate Change; axe: Deforestation; storm: Tropical Storms; sun: Heat Waves; snow: Winter Storms |
| science | Biology | `dna` | dna: Genetics; brain: Neuroscience; microscope: Microbiome; bug: Virology; bird: Evolutionary Biology; bone: Human Origins |
| science | Physics | `atom` | atom: Particle Physics; bolt: Fusion Power; wave: Quantum Physics |
| science | Earth Science | `mountain` | activity: Earthquakes; wave: Ocean Science; flame: Volcanoes; pickaxe: Geology |
| science | Materials Science | `flask` |  |
| science | Archaeology | `shovel` | pyramid: Ancient Egypt |
| science | Psychology | `brain` | users: Human Behavior; bulb: Cognitive Biases; history: Memory Research |
| science | Wildlife | `paw` | rabbit: Endangered Species; paw: Animal Behavior; wave: Marine Life; bug: Insects; bird: Bird Migration |
| science | Paleontology | `bone` | bone: Dinosaurs |
| science | Environmental Protection | `leaf` | leaf: Conservation; factory: Pollution; repeat: Recycling; milk: Plastic Pollution |
| science | Mathematics | `sigma` |  |
| science | Nobel Prizes | `medal` |  |
| science | Research Funding | `microscope` |  |
| world | Geopolitical Conflict | `swords` | mideast: Middle East, Israel, Gaza, Iran, Lebanon, Tel Aviv +1; swords: Ukraine; asia: Taiwan |
| world | Elections And Politics | `vote` | vote: Presidential Election, National Elections; chart-bar: Polling; users: Political Parties; landmark: Congress; house: White House; gavel: Supreme Court; lock-keyhole: Government Shutdown; map: State Politics; building: Parliament |
| world | Trade Policy | `ship` | percent: Tariffs; ban: Sanctions |
| world | Immigration | `passport` | fence: Border Security; hand: Asylum Seekers; plane: Deportations |
| world | Energy Security | `bolt` | fuel: Oil Supply; plug: Power Grid |
| world | Urban Policy | `building` | home: Urban Housing; bridge: Public Transport; care: Homelessness |
| world | Food Supply | `wheat` |  |
| world | Local News | `pin` | landmark: Town Council; school: Local Schools; users: School Board; vote: Local Elections; building: Zoning; plug: Power Outage |
| world | International Law | `gavel` | scales: War Crimes |
| world | Global Development | `sprout` | hand-helping: Global Poverty; hand-coins: Foreign Aid; care: Humanitarian Aid |
| world | Crime And Justice | `siren` | badge: Policing; target: Gun Violence; door-closed: Prisons; skull: Organized Crime; hand: Sexual Abuse; fingerprint: Fraud; lock: Cybercrime; gavel: Criminal Trials |
| world | Education | `school` | gavel: Education Policy; cap: Higher Education; pencil: Teachers; shield-check: School Safety; clipboard-check: Standardized Testing |
| world | Human Rights | `hand` | tent: Refugees; scales: Civil Rights; megaphone: Free Speech; rainbow: LGBTQ rights; venus: Women's rights |
| world | Military | `medal` | shield: NATO; radiation: Nuclear Weapons; coins: Defense Spending |
| world | Terrorism | `shield` |  |
| world | Diplomacy | `handshake` | compass: Foreign Policy; globe: United Nations |
| world | Social Policy | `users` | pulse: Abortion Policy; target: Gun Control; care: Welfare Programs; pill: Drug Policy |
| world | Climate Policy | `thermo` | handshake: Climate Agreements; thermo: Carbon Emissions |
| world | Natural Disasters | `storm` | flame: Wildfires; drop: Floods; care: Disaster Relief |
| world | Infrastructure | `bridge` | bridge: Roads And Bridges; drop: Water Systems |
| world | Protests | `megaphone` |  |

### The handoff tree

| Tab | Subject | Drawing | Under it |
|---|---|---|---|
| world | Top stories | `newspaper` |  |
| world | US politics | `flag` | house: Trump & the White House; landmark: Congress; gavel: Supreme Court & the courts; vote: Elections; users: Political parties; map: State politics |
| world | Issues | `megaphone` | passport: Immigration; pulse: Abortion; target: Guns; hand: Civil rights & liberties; home: Housing & homelessness; care: Welfare & benefits; bridge: Infrastructure & transit |
| world | Crime & justice | `siren` | scales: Trials & sentencing; badge: Policing & prisons; fingerprint: Fraud & organized crime; search: True crime |
| world | Education | `school` | pencil: K-12 schools; cap: Higher education |
| world | Weather & disasters | `storm` | cloud-rain: Weather & storms; flame: Wildfires; mountain: Earthquakes & volcanoes |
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
| business | Corporate news | `building` | users: Leadership & governance; handshake: Mergers & acquisitions; user-minus: Layoffs & restructuring; chart: Earnings Reports |
| business | Startups & venture capital | `rocket` | bell: IPOs |
| business | Small business | `shop` |  |
| business | Work & labor | `briefcase` | megaphone: Unions & strikes; laptop: Workplace trends |
| business | Consumer protection & recalls | `alert` |  |
| business | Nonprofits & philanthropy | `care` |  |
| business | Industries | `factory` | megaphone: Advertising & marketing, Dentsu, Havas, Omnicom, Publicis, WPP; wheat: Agriculture & food supply, ADM, Bunge, Cargill, John Deere, Tyson Foods; plane: Airlines & aviation, Airbus, American Airlines, Boeing, Delta Air Lines, United Airlines; car: Autos, Ford, General Motors, Hyundai, Toyota, Volkswagen; shield: Defense industry, Anduril, BAE Systems, General Dynamics, Lockheed Martin, Northrop Grumman +1; bolt: Energy, Constellation Energy, Dominion Energy, Duke Energy, NextEra Energy; utensils: Food & restaurant industry, Chipotle, McDonald's, Restaurant Brands International, Starbucks, Yum! Brands; umbrella: Insurance, Allstate, GEICO, Liberty Mutual, Progressive Insurance, State Farm; cog: Manufacturing, 3M, Caterpillar, GE Aerospace, Honeywell, Siemens; newspaper: Media & journalism, Comcast, Disney, Paramount Skydance, The New York Times, Warner Bros Discovery; pickaxe: Mining & critical minerals, BHP, Freeport-McMoRan, Glencore, MP Materials, Rio Tinto; pill: Pharma & biotech, Eli Lilly, Johnson & Johnson, Merck, Novo Nordisk, Pfizer; bag: Retail & e-commerce, Costco, Shein, Target, Walmart; ship: Shipping & supply chains, DHL, FedEx, Maersk, MSC, UPS; rocket: Space Industry, Axiom Space, Blue Origin, Firefly Aerospace, Rocket Lab, SpaceX; battery-charging: Electric vehicles, BYD, Geely, Lucid, Rivian, Xiaomi; navigation: Self-driving cars, Baidu Apollo Go, Waymo, WeRide, Zoox; fuel: Oil & gas, BP, Chevron, ExxonMobil, Saudi Aramco, Shell; sun: Renewable energy, Enphase, First Solar, Ørsted, Sunrun, Vestas; radiation: Nuclear energy, Cameco, NuScale, Oklo, Westinghouse; plug: Power grid & utilities, PG&E, Southern Company; home: Home Depot; sparkles: Pony.ai |
| money | Markets | `chart` | candlestick-chart: Stock market; banknote: Global markets & currencies; receipt: Bonds & credit; package: Commodities; bitcoin: Crypto; dice: Prediction markets; chart: Dow Jones, Nasdaq, Russell 2000, S&P 500; activity: VIX |
| money | Investing | `pie` | pie: BlackRock, Charles Schwab, Fidelity Investments, State Street, Vanguard |
| money | Economy | `trend` | percent: Inflation & prices; briefcase: Jobs & wages; landmark: The Fed & interest rates; receipt: Federal budget & debt; ship: Trade & tariffs |
| money | Banking & fintech | `card` | card: Bank of America, Citigroup, Goldman Sachs, JPMorgan Chase, Wells Fargo |
| money | Personal finance | `wallet` | piggy-bank: Retirement & Social Security; card: Credit & debt |
| money | Real estate & housing | `home` | home: Housing market; percent: Mortgage rates; building: Commercial real estate |
| money | Taxes | `receipt` |  |
| money | Wealth & inequality | `scales` |  |
| tech | Artificial intelligence | `sparkles` | chat: AI models & chatbots; server: AI data centers; building: AI Companies, Anthropic, DeepSeek, Google DeepMind, OpenAI; sparkles: Mistral AI |
| tech | Big Tech | `monitor-smartphone` | monitor-smartphone: Apple, Google, Microsoft, Meta, Amazon, Nvidia +1 |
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
| science | Space | `orbit` | rocket: Missions & launches, NASA, International Space Station, James Webb Space Telescope, Roman Space Telescope; telescope: Astronomy; satellite-dish: Space Agencies, CNSA, ESA, ISRO, JAXA; flag: Major Missions, Artemis, Mars Exploration |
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
| health | Mental health | `brain` | cloud-rain: Anxiety, depression & stress; bolt: ADHD & focus; sprout: Addiction & recovery |
| health | Wellness | `heart` | apple: Nutrition & diet; dumbbell: Fitness & exercise, Equinox, Garmin, Peloton, Planet Fitness, Strava; moon: Sleep; hourglass: Aging & longevity |
| health | Women's health | `venus` |  |
| health | Men's health | `mars` |  |
| health | Children's health | `baby` |  |
| health | Healthcare & policy | `landmark` | hospital: Medicare & Medicaid; umbrella: Health insurance & costs; users: Public health |
| health | Medical research & treatments | `microscope` |  |
| sports | NFL | `football` | football: Arizona Cardinals, Atlanta Falcons, Baltimore Ravens, Buffalo Bills, Carolina Panthers, Chicago Bears +26 |
| sports | NBA | `basketball` | basketball: Atlanta Hawks, Boston Celtics, Brooklyn Nets, Charlotte Hornets, Chicago Bulls, Cleveland Cavaliers +24 |
| sports | WNBA | `basketball` | basketball: Atlanta Dream, Chicago Sky, Connecticut Sun, Dallas Wings, Golden State Valkyries, Indiana Fever +9 |
| sports | MLB | `baseball` | baseball: Arizona Diamondbacks, Athletics, Atlanta Braves, Baltimore Orioles, Boston Red Sox, Chicago Cubs +24 |
| sports | NHL | `hockey` | hockey: Anaheim Ducks, Boston Bruins, Buffalo Sabres, Calgary Flames, Carolina Hurricanes, Chicago Blackhawks +26 |
| sports | College sports | `cap` | football: College football; basketball: College basketball; cap: UCLA Bruins, Cal Golden Bears; network: Conferences, ACC, Big 12, Big East, Big Ten, SEC |
| sports | Soccer | `ball` | ball: Premier League, Champions League, MLS, Women's soccer, Arsenal, Chelsea +16; europe: European leagues; globe: World Cup & international |
| sports | Golf | `golf` | golf: PGA Tour |
| sports | Tennis | `tennis` |  |
| sports | Motorsport | `car` | car: Formula 1, NASCAR, IndyCar, Alpine, Aston Martin, Audi +8 |
| sports | Combat sports | `boxing` | boxing: Boxing; hand-fist: MMA & UFC; user-round: Pro wrestling |
| sports | Olympics | `rings` |  |
| sports | Winter sports | `snow` | mountain-snow: Skiing & snowboarding; snowflake: Figure skating |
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
| culture | Music | `note` | mic-vocal: Pop & K-pop, Ariana Grande, Bruno Mars, Justin Bieber, Taylor Swift, The Weeknd; guitar-electric: Rock & metal, Foo Fighters, Linkin Park, Metallica; guitar: Country, Chris Stapleton, Ella Langley, Luke Combs, Morgan Wallen, Zach Bryan; mic: Hip-hop, Drake, Future (rapper), Kendrick Lamar, Travis Scott, Tyler the Creator; piano: Classical & jazz; drum: Latin, Bad Bunny, Feid, Karol G, Peso Pluma, Shakira |
| culture | Celebrities | `star` | star: Jenna Ortega, Kim Kardashian, Sydney Sweeney, Timothée Chalamet, Zendaya |
| culture | Royals | `crown` |  |
| culture | Video games | `gamepad` | gamepad: Epic Games, Nintendo, PlayStation, Roblox, Xbox |
| culture | Anime & comics | `anime` |  |
| culture | Comedy | `smile` | smile: Kevin Hart, Matt Rife, Nate Bargatze, Sebastian Maniscalco, Shane Gillis |
| culture | Podcasts | `podcast` |  |
| culture | Pop culture & trends | `hash` |  |
| culture | Awards shows | `trophy` |  |
| culture | Food & drink | `chef` | book: Cooking & recipes; utensils: Restaurants & dining; coffee: Wine, beer & coffee |
| culture | Travel | `luggage` | mountain: National parks; bed: Hotels & cruises; ferris-wheel: Theme Parks |
| culture | Home & garden | `flower` | sprout: Gardening; home: Home improvement & design |
| culture | Family & parenting | `family` |  |
| culture | Relationships | `hearts` | gem: Dating Weddings |
| culture | Fashion & beauty | `shirt` |  |
| culture | Pets | `paw` |  |
| culture | Hobbies & games | `puzzle` |  |
| culture | Outdoors | `tent` |  |
| culture | Cars & driving | `car` |  |
| culture | Shopping & deals | `tag` |  |
| culture | Holidays & traditions | `gift` |  |
| culture | Art & design | `pen-tool` | building: Architecture |
| culture | Books | `book` |  |
| culture | Theater & dance | `mask` |  |
| culture | History | `scroll` | flag: American history; medal: World wars & military history; shovel: Ancient history & archaeology; africa: African History; asia: Asian History; europe: European History; compass: Exploration Explorers; atom: History of Science Technology; americas: Latin American History; castle: Medieval History; palette: Renaissance Early Modern; hand: Civil Rights Movement; swords: Civil War; file-signature: Founding Revolution; landmark: Presidents; radiation: Cold War; helicopter: Vietnam War; bomb: World War I; plane: World War II |
| culture | Religion | `pray` | cross: Christianity; church: Catholic Church & the Pope; moon: Islam; star: Judaism; flame: Hinduism; flower: Buddhism |
| culture | Philosophy | `bulb` |  |
| culture | Myths & mysteries | `wand` |  |
| culture | Indigenous cultures | `feather` |  |
