# config.py
import os
import json
from logger import log

# Public GitHub Pages dashboard URL surfaced in the email digest. Overridable so
# forks can point the "View Live Dashboard" link at their own deployment.
DASHBOARD_URL = os.environ.get(
    "DASHBOARD_URL", "https://karthik7899.github.io/india-policy-tracker/"
)

# Minimal seed used ONLY as a fallback when watchlist.json is missing or
# corrupt. Deliberately restricted to fields that do not go stale
# (ticker, name, catalyst) — prices, ratings, and fundamentals are always
# fetched live by the pipeline. Do not add market data snapshots here.
STOCK_WATCHLIST = {
    "aerospace_defence": [
        {
            "ticker": "HAL",
            "name": "Hindustan Aeronautics",
            "catalyst": "State aerospace major, expanding local fighter jet assembly and benefiting from custom duty exemptions.",
        },
        {
            "ticker": "BEL",
            "name": "Bharat Electronics",
            "catalyst": "Defence electronics leader, securing major naval and surveillance command radar orders.",
        },
        {
            "ticker": "ASTRAMICRO",
            "name": "Astra Microwave",
            "catalyst": "High-end microwave sub-systems maker, critical supplier of radars and satellite payloads.",
        },
    ],
    "auto_ev_components": [
        {
            "ticker": "M&M",
            "name": "Mahindra & Mahindra",
            "catalyst": "Leading SUV, tractor, and domestic electric passenger vehicle maker positioned under the Automobile PLI scheme.",
        },
        {
            "ticker": "TVSMOTOR",
            "name": "TVS Motor Company",
            "catalyst": "Scaling electric two-wheeler volumes alongside export-oriented ICE and mobility platforms.",
        },
        {
            "ticker": "MOTHERSON",
            "name": "Samvardhana Motherson International",
            "catalyst": "Global automotive wiring-harness, polymer, and EV module supplier expanding localization in India.",
        },
        {
            "ticker": "EXIDEIND",
            "name": "Exide Industries",
            "catalyst": "Domestic battery leader investing in lithium-ion cell manufacturing aligned with ACC Battery PLI demand.",
        },
        {
            "ticker": "SONACOMS",
            "name": "Sona BLW Precision Forgings",
            "catalyst": "Precision drivetrain and traction-motor components supplier geared to global and Indian EV platforms.",
        },
    ],
    "banking_financials": [
        {
            "ticker": "HDFCBANK",
            "name": "HDFC Bank",
            "catalyst": "Largest private lender; post-merger deposit repricing and a direct read on retail credit demand.",
        },
        {
            "ticker": "ICICIBANK",
            "name": "ICICI Bank",
            "catalyst": "Retail-led credit growth with sector-leading asset quality and digital lending scale.",
        },
        {
            "ticker": "SBIN",
            "name": "State Bank of India",
            "catalyst": "Primary financing channel for government infrastructure and PLI-linked capex lending.",
        },
    ],
    "big_cap_industries": [
        {
            "ticker": "LT",
            "name": "Larsen & Toubro (L&T)",
            "catalyst": "Heavy infrastructure leader, direct beneficiary of the government's ₹11.11 Lakh Cr CAPEX budget.",
        },
        {
            "ticker": "RELIANCE",
            "name": "Reliance Industries",
            "catalyst": "Consolidating 5G market share, scaling retail stores, and commissioning green energy gigafactories.",
        },
    ],
    "capital_markets_insurance": [
        {
            "ticker": "BSE",
            "name": "BSE",
            "catalyst": "Stock exchange benefiting from rising retail equity participation, derivatives turnover, and mutual fund distribution.",
        },
        {
            "ticker": "CDSL",
            "name": "Central Depository Services (India)",
            "catalyst": "Market depository leveraged to structural growth in demat accounts and capital-market activity.",
        },
        {
            "ticker": "CAMS",
            "name": "Computer Age Management Services",
            "catalyst": "Largest mutual fund registrar and transfer agent compounding alongside domestic SIP and AUM growth.",
        },
        {
            "ticker": "HDFCAMC",
            "name": "HDFC Asset Management Company",
            "catalyst": "Leading asset manager capturing equity-led mutual fund inflows with operating leverage.",
        },
        {
            "ticker": "HDFCLIFE",
            "name": "HDFC Life Insurance Company",
            "catalyst": "Private life insurer exposed to long-term protection, annuity, and financial-savings penetration.",
        },
    ],
    "clean_energy": [
        {
            "ticker": "TATAPOWER",
            "name": "Tata Power",
            "catalyst": "Massive scaling in solar generation, microgrids, and leading India's EV charging network grid.",
        },
        {
            "ticker": "SUZLON",
            "name": "Suzlon Energy",
            "catalyst": "Turnaround story, completely debt-free, dominating wind turbine supply with a record order book.",
        },
        {
            "ticker": "ADANIGREEN",
            "name": "Adani Green Energy",
            "catalyst": "Developing the world's largest renewable energy park in Khavda, Gujarat (30 GW capacity target).",
        },
    ],
    "consumer_retail_platforms": [
        {
            "ticker": "TITAN",
            "name": "Titan Company",
            "catalyst": "Organised jewellery, watches, and eyewear leader gaining share from unorganised retail.",
        },
        {
            "ticker": "TRENT",
            "name": "Trent",
            "catalyst": "Value-fashion and apparel retailer expanding Zudio and Westside store footprints nationally.",
        },
        {
            "ticker": "ETERNAL",
            "name": "ETERNAL",
            "catalyst": "Food-delivery and quick-commerce platform compounding urban convenience and dark-store density.",
        },
        {
            "ticker": "DMART",
            "name": "Avenue Supermarts",
            "catalyst": "Everyday-low-price grocery and general-merchandise supermarket chain expanding across Indian towns.",
        },
        {
            "ticker": "NYKAA",
            "name": "FSN E-Commerce Ventures",
            "catalyst": "Omnichannel beauty and fashion marketplace benefiting from premiumization and online adoption.",
        },
    ],
    "cybersecurity": [
        {
            "ticker": "TCS",
            "name": "Tata Consultancy Services",
            "catalyst": "Expanding sovereign cloud and secure cyber command centers globally for enterprise clients.",
        },
        {
            "ticker": "QUICKHEAL",
            "name": "Quick Heal Technologies",
            "catalyst": "Surging enterprise adoption of their 'Seqrite' cybersecurity platform and government IT contracts.",
        },
    ],
    "data_center_support": [
        {
            "ticker": "SCHNEIDER",
            "name": "Schneider Electric Infra",
            "catalyst": "Critical supplier of electrical distribution, smart grids, and high-efficiency cooling for data centers.",
        },
        {
            "ticker": "STLTECH",
            "name": "Sterlite Technologies (STL)",
            "catalyst": "Expanding optical fiber and cable capacities to meet hyper-scale data center interconnect demands.",
        },
        {
            "ticker": "ANANTRAJ",
            "name": "Anant Raj Ltd",
            "catalyst": "Real-estate developer transitioning commercial properties into major data center hubs in NCR.",
        },
    ],
    "fmcg": [
        {
            "ticker": "VBL",
            "name": "Varun Beverages (PepsiCo)",
            "catalyst": "PepsiCo's dominant bottler, expanding into newer territories and scaling dairy/juice products.",
        },
        {
            "ticker": "TATACONSUM",
            "name": "Tata Consumer Products",
            "catalyst": "Premiumization strategy in foods & beverages, high-growth acquisitions (Capital Foods, Organic India).",
        },
        {
            "ticker": "ITC",
            "name": "ITC Ltd",
            "catalyst": "Resilient cigarette margins funding rapid expansion of high-margin FMCG brands, direct rural boost play.",
        },
    ],
    "healthcare_hospitals": [
        {
            "ticker": "APOLLOHOSP",
            "name": "Apollo Hospitals Enterprise",
            "catalyst": "Largest hospital network; bed-capacity expansion and the Heal-in-India medical tourism push.",
        },
        {
            "ticker": "MAXHEALTH",
            "name": "Max Healthcare Institute",
            "catalyst": "Metro-focused hospital operator adding beds at high occupancy and rising revenue per bed.",
        },
        {
            "ticker": "FORTIS",
            "name": "Fortis Healthcare",
            "catalyst": "Hospital and diagnostics network benefiting from insurance penetration and Ayushman Bharat volumes.",
        },
    ],
    "hospitality_travel": [
        {
            "ticker": "INDHOTEL",
            "name": "Indian Hotels Company",
            "catalyst": "Taj operator scaling asset-light management contracts against record domestic travel demand.",
        },
        {
            "ticker": "CHALET",
            "name": "Chalet Hotels",
            "catalyst": "Business-hotel portfolio near airports and office hubs, geared to corporate travel recovery.",
        },
        {
            "ticker": "LEMONTREE",
            "name": "Lemon Tree Hotels",
            "catalyst": "Mid-market chain expanding into tier-2 cities as UDAN air connectivity widens the travel base.",
        },
    ],
    "industrial_manufacturing": [
        {
            "ticker": "SIEMENS",
            "name": "Siemens Ltd",
            "catalyst": "Diversified capital-goods major, expanding local factory automation and grid equipment manufacturing.",
        },
        {
            "ticker": "THERMAX",
            "name": "Thermax Ltd",
            "catalyst": "Industrial energy & environment engineering leader, scaling green hydrogen and boiler manufacturing capacity.",
        },
        {
            "ticker": "KIRLOSENG",
            "name": "Kirloskar Oil Engines",
            "catalyst": "Legacy engineering major pivoting to power generation and farm equipment manufacturing under 'Make in India'.",
        },
        {
            "ticker": "ELGIEQUIP",
            "name": "Elgi Equipments",
            "catalyst": "Global air compressor manufacturer, expanding export-oriented capacity from Indian plants.",
        },
    ],
    "logistics_heavy_capital": [
        {
            "ticker": "CONCOR",
            "name": "Container Corporation of India",
            "catalyst": "Dominant railway container carrier, major beneficiary of the ₹10,000 crore container manufacturing scheme.",
        },
        {
            "ticker": "BHEL",
            "name": "Bharat Heavy Electricals",
            "catalyst": "State-owned heavy power equipment giant, expanding local container manufacturing and green energy grids.",
        },
        {
            "ticker": "CUMMINSIND",
            "name": "Cummins India",
            "catalyst": "Leading heavy engine maker, supplying power backups and engines for logistics and railway expansion.",
        },
    ],
    "macro_indicators": [
        {
            "ticker": "MAKEINDIA",
            "name": "Mirae Asset Nifty India Manufacturing ETF",
            "catalyst": "Passive index fund tracking the Nifty India Manufacturing Index. Captures the Make in India and PLI momentum.",
        },
    ],
    "manufacturing_electronics": [
        {
            "ticker": "DIXON",
            "name": "Dixon Technologies",
            "catalyst": "Leader in electronic assembly (mobile, laptop, LED TV), heavily subsidized under manufacturing PLI.",
        },
        {
            "ticker": "KAYNES",
            "name": "Kaynes Technology",
            "catalyst": "High-end electronics and PCBA manufacturing, setting up a state-of-the-art semiconductor OSAT plant.",
        },
        {
            "ticker": "CGPOWER",
            "name": "CG Power & Industrial",
            "catalyst": "Partnering on a $1B semiconductor fab, strong order pipeline in railways and power grid equipment.",
        },
    ],
    "midcap_it": [
        {
            "ticker": "PERSISTENT",
            "name": "Persistent Systems",
            "catalyst": "High-growth digital engineering and enterprise AI services provider, consistently outpacing large-cap IT growth rates.",
        },
        {
            "ticker": "COFORGE",
            "name": "Coforge Ltd",
            "catalyst": "Mid-tier IT services firm with large deal wins in BFSI and travel verticals, expanding margins via GenAI offerings.",
        },
        {
            "ticker": "MPHASIS",
            "name": "Mphasis Ltd",
            "catalyst": "Direct-core BFS-focused IT services player, key beneficiary of enterprise cloud and cost-takeout deals.",
        },
        {
            "ticker": "LTTS",
            "name": "L&T Technology Services",
            "catalyst": "Engineering R&D services leader, scaling embedded software and semiconductor design-services wins.",
        },
    ],
    "pharma_cdmo_apis": [
        {
            "ticker": "SUNPHARMA",
            "name": "Sun Pharmaceutical Industries",
            "catalyst": "India's largest specialty and generic pharma leader scaling global specialty dermatology and oncology franchises.",
        },
        {
            "ticker": "DIVISLAB",
            "name": "Divi's Laboratories",
            "catalyst": "Global API and custom-synthesis leader positioned for China+1 outsourcing and Bulk Drugs PLI tailwinds.",
        },
        {
            "ticker": "SYNGENE",
            "name": "Syngene International",
            "catalyst": "Integrated CRO and CDMO platform capturing global biopharma drug-discovery and manufacturing shifts.",
        },
        {
            "ticker": "LAURUSLABS",
            "name": "Laurus Labs",
            "catalyst": "API, formulation, and CDMO manufacturer expanding synthesis capacity under pharmaceutical supply-chain localization.",
        },
        {
            "ticker": "POLYMED",
            "name": "Poly Medicure",
            "catalyst": "Domestic medical-devices manufacturer expanding consumables and export reach under the Medical Devices PLI scheme.",
        },
    ],
    "power_grid_transmission": [
        {
            "ticker": "POWERGRID",
            "name": "Power Grid Corporation of India",
            "catalyst": "Central transmission utility executing interstate renewable evacuation corridors and TBCB grid additions.",
        },
        {
            "ticker": "POWERINDIA",
            "name": "Hitachi Energy India",
            "catalyst": "HVDC, grid automation, and high-voltage transformer leader serving renewable integration and data-center loads.",
        },
        {
            "ticker": "APARINDS",
            "name": "Apar Industries",
            "catalyst": "Global supplier of conductors, transformer oils, and specialty cables geared to grid modernization.",
        },
        {
            "ticker": "TARIL",
            "name": "Transformers And Rectifiers (India)",
            "catalyst": "Power and distribution transformer manufacturer benefiting from domestic utility and industrial capex cycles.",
        },
        {
            "ticker": "GENUSPOWER",
            "name": "Genus Power Infrastructures",
            "catalyst": "Smart-meter manufacturer and AMISP executing multi-year RDSS smart-metering rollouts across states.",
        },
    ],
    "railways_metro_infra": [
        {
            "ticker": "TITAGARH",
            "name": "TITAGARH RAIL SYSTEMS",
            "catalyst": "Freight-wagon, metro-coach, and Vande Bharat passenger rolling-stock manufacturer expanding domestic capacity.",
        },
        {
            "ticker": "RVNL",
            "name": "Rail Vikas Nigam",
            "catalyst": "Railway EPC PSU executing electrification, track doubling, metro, and civil infrastructure orders.",
        },
        {
            "ticker": "HBLENGINE",
            "name": "HBL Engineering",
            "catalyst": "Rail signaling electronics and Kavach train-collision-avoidance supplier alongside industrial and defence batteries.",
        },
        {
            "ticker": "JWL",
            "name": "Jupiter Wagons",
            "catalyst": "Integrated rolling-stock maker expanding freight wagons, brake systems, and commercial mobility products.",
        },
        {
            "ticker": "BEML",
            "name": "BEML",
            "catalyst": "PSU manufacturing metro coaches, rail cars, mining equipment, and defence mobility vehicles.",
        },
    ],
    "rare_earth_critical_minerals": [
        {
            "ticker": "GMDCLTD",
            "name": "Gujarat Mineral Development Corporation",
            "catalyst": "State mining PSU expanding into multi-mineral and rare-earth exploration blocks alongside lignite operations.",
        },
        {
            "ticker": "NATIONALUM",
            "name": "National Aluminium Company",
            "catalyst": "Integrated alumina/aluminium PSU and co-promoter of KABIL overseas lithium and cobalt sourcing JV.",
        },
        {
            "ticker": "HINDCOPPER",
            "name": "Hindustan Copper",
            "catalyst": "India's only vertically integrated copper producer and KABIL co-promoter supplying EV, grid, and data-centre electrification demand.",
        },
        {
            "ticker": "MIDHANI",
            "name": "Mishra Dhatu Nigam",
            "catalyst": "Defence PSU producing titanium, superalloys, and specialty magnetic alloys downstream of critical minerals.",
        },
        {
            "ticker": "MOIL",
            "name": "MOIL",
            "catalyst": "Largest domestic manganese ore producer leveraged to steel demand and battery-grade manganese processing.",
        },
    ],
    "semiconductors_equipment": [
        {
            "ticker": "ASMTEC",
            "name": "ASM Technologies",
            "catalyst": "Engineering design services for semiconductor equipment makers under India Semiconductor Mission (ISM) 2.0.",
        },
        {
            "ticker": "RIR",
            "name": "RIR Power Electronics",
            "catalyst": "Power semiconductor device supplier, building new SiC fab facility under semiconductor PLI.",
        },
    ],
    "specialty_chemicals": [
        {
            "ticker": "SRF",
            "name": "SRF",
            "catalyst": "Fluorochemicals, specialty intermediates, and technical textiles leader leveraged to global chemical diversification.",
        },
        {
            "ticker": "PIIND",
            "name": "PI Industries",
            "catalyst": "Custom-synthesis agrochemical and emerging pharma CSM leader serving global innovator pipelines.",
        },
        {
            "ticker": "NAVINFLUOR",
            "name": "Navin Fluorine International",
            "catalyst": "Specialty fluorochemical and CDMO manufacturer scaling high-value fluorinated intermediates.",
        },
        {
            "ticker": "DEEPAKNTR",
            "name": "Deepak Nitrite",
            "catalyst": "Domestic chemical intermediates and phenolics producer substituting imported chemical feedstocks.",
        },
        {
            "ticker": "FLUOROCHEM",
            "name": "Gujarat Fluorochemicals",
            "catalyst": "Fluoropolymer manufacturer supplying EV battery materials, semiconductors, and clean-energy applications.",
        },
    ],
    "specialty_steel_metals": [
        {
            "ticker": "APLAPOLLO",
            "name": "APL Apollo Tubes",
            "catalyst": "Structural steel tubes market leader expanding capacity for urban infrastructure and pre-engineered buildings.",
        },
        {
            "ticker": "RATNAMANI",
            "name": "Ratnamani Metals & Tubes",
            "catalyst": "Stainless and carbon steel pipes/tubes specialist supplying energy, oil & gas, and industrial capex.",
        },
        {
            "ticker": "JSL",
            "name": "Jindal Stainless",
            "catalyst": "India's largest stainless steel producer supplying railways, architecture, and process-industry demand.",
        },
        {
            "ticker": "WELCORP",
            "name": "Welspun Corp",
            "catalyst": "Large-diameter line-pipe and specialty steel manufacturer exposed to global water and energy pipelines.",
        },
        {
            "ticker": "JINDALSTEL",
            "name": "JINDAL STEEL",
            "catalyst": "Integrated steel producer investing in value-added flat and structural steel grades aligned with Specialty Steel PLI.",
        },
    ],
    "sports_athleisure": [
        {
            "ticker": "METROBRAND",
            "name": "Metro Brands Ltd",
            "catalyst": "Exclusive retail rights for Fila and Foot Locker in India, expanding athleisure footprint rapidly.",
        },
        {
            "ticker": "CAMPUS",
            "name": "Campus Activewear",
            "catalyst": "Dominant direct-to-consumer sports footwear brand in tier-2/3 cities, major beneficiary of fitness trends.",
        },
        {
            "ticker": "PAGEIND",
            "name": "Page Industries",
            "catalyst": "Jockey master franchise holder, expanding sports shorts, tees, and athleisure wear into rural hubs.",
        },
        {
            "ticker": "RELAXO",
            "name": "Relaxo Footwears Limited",
            "catalyst": "Auto-discovered via media radar. Catalyst: Relaxo Footwears Ltd (RELAXO) Share Price",
        },
    ],
    "surveillance_security": [
        {
            "ticker": "CPPLUS",
            "name": "Aditya Infotech (CP PLUS)",
            "catalyst": "CCTV market leader (35%+ share) newly listed, scaling domestic camera manufacturing under PLI.",
        },
        {
            "ticker": "ADSL",
            "name": "Allied Digital Services",
            "catalyst": "System integrator winning smart/safe city surveillance projects, managing master command centers.",
        },
        {
            "ticker": "IDEAFORGE",
            "name": "IdeaForge Technology",
            "catalyst": "Pioneer in tactical and mapping drone systems, primary supplier for Indian Army and police borders.",
        },
        {
            "ticker": "ZENTEC",
            "name": "Zen Technologies",
            "catalyst": "Anti-drone systems and combat training simulators, winning repeat Ministry of Defence counter-drone orders.",
        },
    ],
    "telecom_spacetech": [
        {
            "ticker": "BHARTIARTL",
            "name": "Bharti Airtel",
            "catalyst": "Leading telecom operator monetizing 5G rollout, ARPU expansion, and enterprise connectivity.",
        },
        {
            "ticker": "INDUSTOWER",
            "name": "Indus Towers",
            "catalyst": "Telecom tower infrastructure operator leveraged to 5G densification and rural tower additions.",
        },
        {
            "ticker": "TEJASNET",
            "name": "Tejas Networks",
            "catalyst": "Domestic telecom equipment maker supplying 4G/5G RAN and optical gear under Telecom PLI and BharatNet.",
        },
        {
            "ticker": "TATACOMM",
            "name": "Tata Communications",
            "catalyst": "Global digital-fabric, subsea-cable, and enterprise cloud-connectivity provider.",
        },
        {
            "ticker": "PARAS",
            "name": "Paras Defence and Space Technologies",
            "catalyst": "Space optics, deployable antennas, and defence engineering supplier benefiting from India's private space opening.",
        },
    ],
    "textiles_apparel": [
        {
            "ticker": "WELSPUNLIV",
            "name": "Welspun Living",
            "catalyst": "Major beneficiary of textile PLI, expanding home textiles capacity and global export market share.",
        },
        {
            "ticker": "GOKEX",
            "name": "Gokaldas Exports",
            "catalyst": "Top apparel manufacturer, setting up new fabrics processing mill under textile PLI approval.",
        },
        {
            "ticker": "ARVIND",
            "name": "Arvind Ltd",
            "catalyst": "Leading denim manufacturer, investing in technical textiles under recent government schemes.",
        },
    ],
}


# Core five strategic themes inspired by the JPMorgan SIG / hard-industry thesis.
# Sectors outside these five carry honest descriptive tags rather than being
# forced into an unrelated bucket.
COMBS_THEMES = {
    "frontier_tech": "Frontier Tech",
    "defense_tech": "Defense Tech",
    "re_industrialization": "Re-Industrialization",
    "energy": "Energy",
    "biopharma_chain": "Biopharma & Healthcare Chain",
}

SECTOR_METADATA = {
    "aerospace_defence": {
        "desc": "Local aircraft assembly, BCD exemptions, " "and defense systems.",
        "icon": "✈️",
        "label": "Aerospace & Defence",
        "theme_tag": "defense_tech",
    },
    "auto_ev_components": {
        "desc": "EV OEMs, powertrains, wiring harnesses, batteries, and Automobile PLI.",
        "icon": "🚗",
        "label": "Auto, EV & Components",
        "theme_tag": "re_industrialization",
    },
    "banking_financials": {
        "desc": "Credit growth, RBI policy transmission, and "
        "infrastructure project financing.",
        "icon": "🏦",
        "label": "Banking & Financials",
        "theme_tag": "financials",
    },
    "big_cap_industries": {
        "desc": "Nation-building conglomerates, heavy "
        "engineering, and infrastructure giants.",
        "icon": "🏛️",
        "label": "Big Cap Industries",
        "theme_tag": "re_industrialization",
    },
    "capital_markets_insurance": {
        "desc": "Exchanges, depositories, RTAs, AMCs, and insurance financialization.",
        "icon": "📈",
        "label": "Capital Markets & Insurance",
        "theme_tag": "financials",
    },
    "clean_energy": {
        "desc": "Solar, Wind, Green Hydrogen, and Grid " "Transmission initiatives.",
        "icon": "⚡",
        "label": "Clean Energy",
        "theme_tag": "energy",
    },
    "consumer_retail_platforms": {
        "desc": "Organised retail, jewellery, value fashion, and quick-commerce platforms.",
        "icon": "🛍️",
        "label": "Consumer Retail & Platforms",
        "theme_tag": "consumer",
    },
    "cybersecurity": {
        "desc": "Data protection, software defense systems, "
        "and network security policies.",
        "icon": "🛡️",
        "label": "Cybersecurity",
        "theme_tag": "frontier_tech",
    },
    "data_center_support": {
        "desc": "Power cooling, high-speed fiber "
        "cables, and server space "
        "infrastructure.",
        "icon": "🖥️",
        "label": "Data Center Support",
        "theme_tag": "frontier_tech",
    },
    "fmcg": {
        "desc": "Rural disposable income, food processing, and "
        "consumer product growth.",
        "icon": "🛒",
        "label": "FMCG & Consumption",
        "theme_tag": "consumer",
    },
    "healthcare_hospitals": {
        "desc": "Hospital bed capacity, insurance penetration, "
        "and medical tourism policy.",
        "icon": "🏥",
        "label": "Healthcare & Hospitals",
        "theme_tag": "biopharma_chain",
    },
    "hospitality_travel": {
        "desc": "Hotel occupancy, room rates, and tourism "
        "and air-connectivity infrastructure.",
        "icon": "🏨",
        "label": "Hospitality & Travel",
        "theme_tag": "consumer",
    },
    "industrial_manufacturing": {
        "desc": "Capital goods, factory automation, and "
        "industrial engineering manufacturers.",
        "icon": "⚙️",
        "label": "Industrial Manufacturing",
        "theme_tag": "re_industrialization",
    },
    "logistics_heavy_capital": {
        "desc": "Container manufacturing scheme, "
        "heavy machinery, and freight "
        "logistics.",
        "icon": "📦",
        "label": "Logistics & Capital Goods",
        "theme_tag": "re_industrialization",
    },
    "macro_indicators": {
        "desc": "Passive index funds and ETFs tracking " "sector GVA growth.",
        "icon": "📊",
        "label": "Macro Indicators",
        "theme_tag": "macro",
    },
    "manufacturing_electronics": {
        "desc": "PLI programs, semiconductor "
        "fabrications, and local contract "
        "assembly.",
        "icon": "🏭",
        "label": "Manufacturing & Electronics",
        "theme_tag": "re_industrialization",
    },
    "midcap_it": {
        "desc": "Mid-tier IT services and engineering " "R&D outsourcing firms.",
        "icon": "💻",
        "label": "Midcap IT",
        "theme_tag": "it_services",
    },
    "pharma_cdmo_apis": {
        "desc": "Bulk Drugs, Pharmaceuticals & Medical Devices PLI, APIs, CDMOs, and MedTech.",
        "icon": "💊",
        "label": "Pharma, CDMO & MedTech",
        "theme_tag": "biopharma_chain",
    },
    "power_grid_transmission": {
        "desc": "HVDC, transformers, conductors, smart meters, and interstate grid capex.",
        "icon": "🔌",
        "label": "Power Grid & Transmission",
        "theme_tag": "energy",
    },
    "railways_metro_infra": {
        "desc": "Rolling stock, freight wagons, metro coaches, EPC, and Kavach signaling.",
        "icon": "🚆",
        "label": "Railways & Metro Infra",
        "theme_tag": "re_industrialization",
    },
    "rare_earth_critical_minerals": {
        "desc": "Rare earth corridors, permanent magnet PLI, KABIL overseas "
        "lithium/cobalt sourcing, and domestic critical-mineral mining.",
        "icon": "⛏️",
        "label": "Rare Earth & Critical Minerals",
        "theme_tag": "re_industrialization",
    },
    # Added 24 Oct, on the owner's decision, for Godrej Properties: filed
    # under Data Center Support, where no developer without a data-centre
    # business fits, and refused by every other sector.
    "real_estate": {
        "desc": "Housing and commercial developers riding urban demand, "
        "RERA and affordable-housing policy.",
        "icon": "🏙️",
        "label": "Real Estate",
        "theme_tag": "real_estate",
    },
    "semiconductors_equipment": {
        "desc": "India Semiconductor Mission (ISM) "
        "2.0, silicon fabs, and OSAT "
        "plants.",
        "icon": "💾",
        "label": "Semiconductors & Equipment",
        "theme_tag": "frontier_tech",
    },
    "specialty_chemicals": {
        "desc": "Fluorochemicals, battery materials, agro-CSM, and China+1 chemical intermediates.",
        "icon": "🧪",
        "label": "Specialty Chemicals",
        "theme_tag": "re_industrialization",
    },
    "specialty_steel_metals": {
        "desc": "Specialty Steel PLI, stainless steel, structural tubes, and line pipes.",
        "icon": "🔩",
        "label": "Specialty Steel & Alloys",
        "theme_tag": "re_industrialization",
    },
    "sports_athleisure": {
        "desc": "Active footwear, fitness apparel, and " "sports licensing brands.",
        "icon": "👟",
        "label": "Sports & Athleisure",
        "theme_tag": "consumer",
    },
    "surveillance_security": {
        "desc": "Smart City CCTVs, border security "
        "systems, and commercial surveillance "
        "cameras.",
        "icon": "📷",
        "label": "Surveillance & CCTV",
        "theme_tag": "defense_tech",
    },
    "telecom_spacetech": {
        "desc": "5G telecom gear, towers, subsea connectivity, and private space systems.",
        "icon": "📡",
        "label": "Telecom & SpaceTech",
        "theme_tag": "frontier_tech",
    },
    "textiles_apparel": {
        "desc": "Textile PLI programs, technical textiles, " "and global export hubs.",
        "icon": "👕",
        "label": "Textiles & Apparel",
        "theme_tag": "re_industrialization",
    },
}

# Global market-event queries — deliberately entity-free vocabulary; the
# anchor-company query is assembled at runtime from entity_graph.json so the
# code never hard-codes a company name (design rule zero).
GLOBAL_EVENT_QUERIES = [
    '"supply chain" AND (semiconductor OR electronics OR "rare earth") '
    'AND (shortage OR disruption OR "export restriction" OR "export curb")',
    "(semiconductor OR smartphone OR electronics) AND "
    '("joint venture" OR partnership OR "multiyear commitment" OR "billion deal")',
    '("raw material" OR copper OR lithium OR "freight rates") AND '
    "(surge OR spike OR shortage) AND (manufacturing OR electronics OR energy)",
]

SECTOR_QUERIES = {
    "aerospace_defence": [
        'site:pib.gov.in "defence custom duty" OR ' '"defence aerospace"',
        "India defense manufacturing offset policies HAL " "BEL",
        '"Hindustan Aeronautics" OR "Bharat Electronics" '
        'OR "Astra Microwave" defence',
    ],
    "auto_ev_components": [
        'site:pib.gov.in "automobile PLI" OR "electric vehicle" OR "PM E-DRIVE"',
        "India EV auto components battery localization policy sales",
        '"Mahindra" OR "TVS Motor" OR "Motherson" OR "Exide" OR "Sona BLW" EV',
    ],
    "banking_financials": [
        'site:pib.gov.in "banking" OR "credit growth" OR ' '"financial inclusion"',
        "India bank credit growth RBI policy deposit rates asset quality",
        '"HDFC Bank" OR "ICICI Bank" OR "State Bank of ' 'India" results credit',
    ],
    "big_cap_industries": [
        'site:pib.gov.in "infrastructure" OR "capital ' 'expenditure" OR "Gati Shakti"',
        "India infra capex budget Larsen Toubro Reliance " "industries",
        "L&T order book Reliance green energy",
    ],
    "capital_markets_insurance": [
        'site:pib.gov.in "SEBI" OR "IRDAI" OR "capital markets" OR "insurance"',
        "India stock exchanges depositories mutual fund AUM insurance growth",
        '"BSE" OR "CDSL" OR "CAMS" OR "HDFC AMC" OR "HDFC Life"',
    ],
    "clean_energy": [
        'site:pib.gov.in "solar" OR "renewable" OR "green ' 'hydrogen"',
        "India clean energy policy ministry power",
        '"Adani Green" OR "Tata Power" OR "Suzlon" energy ' "order",
    ],
    "consumer_retail_platforms": [
        'site:pib.gov.in "retail" OR "e-commerce" OR "consumer affairs" OR "hallmarking"',
        "India organised retail quick commerce jewellery apparel demand",
        '"Titan" OR "Trent" OR "Eternal" OR "DMart" OR "Nykaa"',
    ],
    "cybersecurity": [
        'site:pib.gov.in "cyber security" OR "cybersecurity" ' 'OR "CERT-In"',
        "India cyber security policy enterprise network " "protection",
        "TCS Quick Heal cyber contracts",
    ],
    "data_center_support": [
        'site:pib.gov.in "data center" OR "digital ' 'infrastructure"',
        "India data center policy expansion investments",
        '"Anant Raj" OR "Schneider" OR "Netweb" data ' "center",
    ],
    "fmcg": [
        'site:pib.gov.in "agriculture" OR "rural development" OR "food ' 'processing"',
        "India FMCG consumption rural demand inflation",
        "Varun Beverages ITC results shares",
    ],
    "healthcare_hospitals": [
        'site:pib.gov.in "Ayushman Bharat" OR "health '
        'infrastructure" OR "medical tourism"',
        "India hospital bed capacity expansion health insurance penetration",
        '"Apollo Hospitals" OR "Max Healthcare" OR "Fortis ' 'Healthcare" results',
    ],
    "hospitality_travel": [
        'site:pib.gov.in "tourism" OR "UDAN" OR "hospitality ' 'infrastructure"',
        "India hotel occupancy average room rate tourism demand",
        '"Indian Hotels" OR "Chalet Hotels" OR "Lemon Tree" ' "hotels expansion",
    ],
    "industrial_manufacturing": [
        'site:pib.gov.in "capital goods" OR "industrial '
        'manufacturing" OR "factory automation"',
        "India industrial manufacturing capital goods engineering order book",
        '"Siemens" OR "Thermax" OR "Kirloskar" OR "Elgi ' 'Equipments" manufacturing',
    ],
    "logistics_heavy_capital": [
        'site:pib.gov.in "Container Scheme" OR ' '"heavy logistics"',
        "India container manufacturing capital " "goods railway capex",
        '"CONCOR" OR "BHEL" OR "Cummins" logistics ' "order",
    ],
    "macro_indicators": [
        'site:pib.gov.in "manufacturing GVA" OR ' '"industrial production"',
        "India manufacturing growth index PMI index",
        "Nifty India Manufacturing ETF shares",
    ],
    "manufacturing_electronics": [
        'site:pib.gov.in "PLI" electronics OR ' '"semiconductor" OR "OSAT"',
        "India electronics manufacturing PLI " "scheme semiconductor fab",
        "Dixon Kaynes semiconductor factory",
    ],
    "midcap_it": [
        'site:pib.gov.in "IT services" OR "digital ' 'engineering" OR "GCC"',
        "India midcap IT services growth deal wins GenAI",
        '"Persistent Systems" OR "Coforge" OR "Mphasis" OR ' '"LTTS" IT services',
    ],
    "pharma_cdmo_apis": [
        'site:pib.gov.in "bulk drugs" OR "pharmaceutical" OR "medical devices"',
        "India pharma PLI CDMO API exports USFDA approval medtech",
        '"Sun Pharma" OR "Divi\'s Lab" OR "Syngene" OR "Laurus Labs" OR "Poly Medicure"',
    ],
    "power_grid_transmission": [
        'site:pib.gov.in "power transmission" OR "RDSS" OR "smart meter"',
        "India power grid transformer HVDC transmission tender capex",
        '"Power Grid" OR "Hitachi Energy" OR "Apar Industries" OR "Genus Power"',
    ],
    "railways_metro_infra": [
        'site:pib.gov.in "Kavach" OR "Vande Bharat" OR "Indian Railways" OR "metro rail"',
        "India railway capex wagon tender metro rail order book",
        '"Titagarh" OR "RVNL" OR "HBL Engineering" OR "Jupiter Wagons" OR "BEML"',
    ],
    "rare_earth_critical_minerals": [
        'site:pib.gov.in "critical minerals" OR "rare earth" OR "permanent magnet"',
        "India rare earth corridor National Critical Mineral Mission KABIL",
        '"GMDC" OR "NALCO" OR "Hindustan Copper" OR "Midhani" OR "MOIL" '
        "critical minerals",
    ],
    "real_estate": [
        'site:pib.gov.in "PMAY" OR "affordable housing" OR ' '"real estate"',
        "India housing sales real estate demand launches RERA",
        '"Godrej Properties" OR "DLF" OR "Lodha" OR "Prestige Estates" ' "real estate",
    ],
    "semiconductors_equipment": [
        'site:pib.gov.in "semiconductor PLI" OR ' '"ISM 2.0" OR "OSAT"',
        "India semiconductor fab equipment OSAT " "packaging plants",
        '"ASM Technologies" OR "RIR Power" OR ' '"SPEL Semiconductor"',
    ],
    "specialty_chemicals": [
        'site:pib.gov.in "chemicals" OR "petrochemicals" OR "PCPIR" OR "anti-dumping"',
        "India specialty chemicals fluorochemicals CDMO agrochemical exports",
        '"SRF" OR "PI Industries" OR "Navin Fluorine" OR "Deepak Nitrite" OR "Gujarat Fluorochemicals"',
    ],
    "specialty_steel_metals": [
        'site:pib.gov.in "specialty steel" OR "steel PLI" OR "safeguard duty"',
        "India specialty steel stainless pipes import duty capex",
        '"APL Apollo" OR "Ratnamani" OR "Jindal Stainless" OR "Welspun Corp" OR "Jindal Steel"',
    ],
    "sports_athleisure": [
        'site:pib.gov.in "sports" OR "Khelo India" OR ' '"footwear PLI"',
        "India sports brand athleisure market growth " "campus footwear",
        "Metro Brands Campus Activewear shares",
    ],
    "surveillance_security": [
        'site:pib.gov.in "CCTV" OR "safe city" OR ' '"surveillance"',
        "India smart city CCTV cameras border defense " "drones",
        '"CP Plus" OR "Aditya Infotech" OR "Allied '
        'Digital" OR "IdeaForge" surveillance',
    ],
    "telecom_spacetech": [
        'site:pib.gov.in "BharatNet" OR "telecom PLI" OR "IN-SPACe" OR "satellite"',
        "India 5G telecom spectrum equipment satellite space startups",
        '"Bharti Airtel" OR "Indus Towers" OR "Tejas Networks" OR "Tata Communications" OR "Paras Defence"',
    ],
    "textiles_apparel": [
        'site:pib.gov.in "textile PLI" OR "apparel ' 'manufacturing"',
        "India textiles export incentives technical " "textiles",
        '"Welspun" OR "Gokaldas" OR "Arvind" textiles',
    ],
}

# State-government policy. The PIB queries above only see the Centre, but
# land, power tariffs, capital subsidies and EV/electronics/data-centre
# incentives are largely state policy, and they decide where plants go.
#
# Simple searches, several per state. The first version sent one long query
# per state — three quoted names ORed, then policy words, then sector words —
# and Google News answered with mostly old articles: on 29 September 508
# results were older than 14 days and five states returned nothing recent.
# Which of these headlines is a measure, and which sector it touches, is the
# LLM reader's job (analysis/policy_impact.py), not the query's.
STATE_POLICY_QUERIES = {
    "Gujarat": ['"Gujarat government"', '"Gujarat cabinet"'],
    "Maharashtra": ['"Maharashtra government"', '"Maharashtra cabinet"'],
    "Tamil Nadu": ['"Tamil Nadu government"', '"TN govt"'],
    "Karnataka": ['"Karnataka government"', '"Karnataka cabinet"'],
    "Uttar Pradesh": ['"UP government"', '"Uttar Pradesh government"'],
    "Telangana": ['"Telangana government"', '"Telangana cabinet"'],
    "Andhra Pradesh": ['"Andhra Pradesh government"', '"AP government"'],
    "Odisha": ['"Odisha government"', '"Odisha cabinet"'],
    "Rajasthan": ['"Rajasthan government"', '"Rajasthan cabinet"'],
}

# Industrial policy where it is decided. The searches above return a state's
# whole news day, where a day of cabinet politics can take all of a state's
# slots. These look for the semiconductor, data-centre and industrial
# incentives that decide where a plant goes, and fill slots of their own.
# Words unquoted, so "data center" is found as well as "data centre". Started
# with the five states that compete hardest for those plants.
STATE_INDUSTRY_QUERIES = {
    state: [
        f'"{state}" semiconductor policy',
        f'"{state}" data centre policy',
        f'"{state}" industrial policy',
    ]
    for state in ("Gujarat", "Maharashtra", "Tamil Nadu", "Karnataka", "Telangana")
}

# The PLI schemes, the words a PIB release names each by, and the watchlist
# sectors whose companies compete for it. A beneficiary is an emerging
# competitor only under a scheme some holding works in: on 25 September PIB
# named eighteen pharmaceutical, bulk-drug and medical-device companies, and
# no holding makes any of those. Longer words are tried first, so "active
# pharmaceutical ingredient" is a bulk drug, not a pharmaceutical.
PLI_SCHEMES = [
    (
        "Mobile Phones",
        ("mobile phone", "mobile manufacturing", "smartphone", "mobile"),
        ("manufacturing_electronics", "surveillance_security"),
    ),
    (
        "Electronic Components",
        ("electronic component", "electronics component", "ecms"),
        ("manufacturing_electronics", "semiconductors_equipment"),
    ),
    (
        "IT Hardware",
        ("it hardware", "laptop", "tablet pc", "personal computer", "server"),
        ("manufacturing_electronics", "surveillance_security"),
    ),
    (
        "Telecom",
        ("telecom", "networking product"),
        (
            "telecom_spacetech",
            "data_center_support",
            "surveillance_security",
            "manufacturing_electronics",
        ),
    ),
    (
        "White Goods",
        ("white goods", "air conditioner", "led light"),
        ("manufacturing_electronics",),
    ),
    (
        "Semiconductors",
        ("semiconductor", "osat", "display fab"),
        ("semiconductors_equipment", "manufacturing_electronics"),
    ),
    (
        "Solar PV",
        ("solar", "pv module"),
        ("clean_energy", "semiconductors_equipment"),
    ),
    (
        "ACC Battery",
        ("advanced chemistry cell", "acc battery", "battery", "batteries"),
        ("auto_ev_components", "clean_energy", "big_cap_industries"),
    ),
    (
        "Automobile",
        ("automobile", "auto component", "automotive"),
        ("auto_ev_components", "logistics_heavy_capital", "industrial_manufacturing"),
    ),
    (
        "Drones",
        ("drone",),
        ("aerospace_defence", "surveillance_security"),
    ),
    (
        "Textiles",
        ("textile", "man-made fibre", "man made fibre", "apparel"),
        ("textiles_apparel", "sports_athleisure"),
    ),
    ("Footwear", ("footwear", "leather"), ("sports_athleisure",)),
    (
        "Food Processing",
        ("food processing", "food product", "processed food"),
        ("fmcg",),
    ),
    (
        "Rare Earth & Critical Minerals",
        (
            "rare earth",
            "permanent magnet",
            "critical mineral",
            "lithium",
            "cobalt",
            "graphite",
        ),
        ("rare_earth_critical_minerals",),
    ),
    (
        "Specialty Steel",
        ("specialty steel", "speciality steel"),
        ("specialty_steel_metals",),
    ),
    (
        "Bulk Drugs",
        (
            "bulk drug",
            "active pharmaceutical ingredient",
            "key starting material",
            "drug intermediate",
            "api",
        ),
        ("pharma_cdmo_apis",),
    ),
    ("Medical Devices", ("medical device", "medtech"), ("pharma_cdmo_apis",)),
    ("Pharmaceuticals", ("pharmaceutical", "pharma"), ("pharma_cdmo_apis",)),
]


def _normalize_watchlist(watchlist):
    """Canonicalize every stock record's typed fields on load (see
    models/stock.py). Well-formed records round-trip unchanged; drifted
    ones ("1,840.00", a float where a string belongs) are repaired here,
    at the boundary, instead of surprising a parser mid-pipeline. A record
    that can't be normalized is kept raw — normalization must never be the
    reason the watchlist fails to load."""
    from models.stock import normalize_stock_record

    if not isinstance(watchlist, dict):
        return watchlist
    for sector, stocks in watchlist.items():
        if not isinstance(stocks, list):
            continue
        for i, stock in enumerate(stocks):
            if not isinstance(stock, dict):
                continue
            try:
                stocks[i] = normalize_stock_record(stock)
            except Exception as e:
                log.warning(
                    f"Could not normalize stock record in {sector} "
                    f"(kept raw): {type(e).__name__}: {str(e)[:120]}"
                )
    return watchlist


def load_watchlist():
    watchlist_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "watchlist.json"
    )
    try:
        with open(watchlist_path, "r", encoding="utf-8") as f:
            return _normalize_watchlist(json.load(f))
    except FileNotFoundError:
        log.error(
            "watchlist.json not found — falling back to the minimal seed "
            "watchlist (tickers only, no market data). The briefing will "
            "rebuild prices and fundamentals from live sources this run."
        )
        return STOCK_WATCHLIST
    except json.JSONDecodeError:
        log.error(
            "watchlist.json is corrupt — falling back to the minimal seed "
            "watchlist (tickers only, no market data). The briefing will "
            "rebuild prices and fundamentals from live sources this run."
        )
        return STOCK_WATCHLIST
    except Exception as e:
        log.error(f"Unexpected error loading watchlist.json: {e}")
        return STOCK_WATCHLIST


def save_watchlist(watchlist):
    watchlist_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "watchlist.json"
    )
    try:
        from utils import atomic_write_json

        atomic_write_json(watchlist, watchlist_path)
        return True
    except OSError:
        return False
