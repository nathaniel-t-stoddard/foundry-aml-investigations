"""Dataset paths. In Foundry these resolve inside the project; locally they map into data/foundry/."""

ROOT = "/AmlInvestigations"

# raw: landed by Data Connection syncs (all-string columns, exactly as extracted)
RAW_CORE_CIF = f"{ROOT}/raw/core_cif"
RAW_DIGITAL_ONBOARDING = f"{ROOT}/raw/digital_onboarding"
RAW_CARD_HOLDERS = f"{ROOT}/raw/card_holders"
RAW_TREASURY_CLIENTS = f"{ROOT}/raw/treasury_clients"
RAW_CORE_ACCOUNTS = f"{ROOT}/raw/core_accounts"
RAW_CARD_ACCOUNTS = f"{ROOT}/raw/card_accounts"
RAW_CORE_TRANSACTIONS = f"{ROOT}/raw/core_transactions"  # append-only: one transaction per daily batch
RAW_CARD_TRANSACTIONS = f"{ROOT}/raw/card_transactions"
RAW_WIRE_TRANSFERS = f"{ROOT}/raw/wire_transfers"
RAW_WATCHLIST = f"{ROOT}/raw/watchlist"
RAW_LEGACY_DISPOSITIONS = f"{ROOT}/raw/legacy_alert_dispositions"
RAW_STEWARD_DECISIONS = f"{ROOT}/raw/er_steward_decisions"
# Ontology edits written back for downstream transforms (ER review decisions made in the app)
WRITEBACK_ER_DECISIONS = f"{ROOT}/writeback/er_review_decisions"
REF_NICKNAMES = f"{ROOT}/reference/nicknames"
REF_JURISDICTIONS = f"{ROOT}/reference/jurisdictions"
REF_BRANCHES = f"{ROOT}/reference/branches"
REF_INDUSTRIES = f"{ROOT}/reference/industries"

# clean: typed, standardized, deduplicated
CLEAN_SOURCE_RECORDS = f"{ROOT}/clean/source_records"
CLEAN_ACCOUNTS = f"{ROOT}/clean/accounts"
CLEAN_CORE_TXN_LOG = f"{ROOT}/clean/core_transaction_log"  # incremental, append-only
CLEAN_TRANSACTIONS = f"{ROOT}/clean/transactions"
CLEAN_WATCHLIST = f"{ROOT}/clean/watchlist_names"

# entity resolution (Splink)
ER_PAIRS = f"{ROOT}/resolution/scored_pairs"
ER_CLUSTERS = f"{ROOT}/resolution/record_clusters"
ER_MODEL = f"{ROOT}/resolution/model_parameters"

# enriched / analytics
ENTITIES = f"{ROOT}/enriched/entities"
COUNTERPARTIES = f"{ROOT}/enriched/counterparties"
TRANSACTIONS_ENRICHED = f"{ROOT}/enriched/transactions_enriched"
ENTITY_FEATURES = f"{ROOT}/enriched/entity_period_features"
NETWORK_EDGES = f"{ROOT}/enriched/network_edges"
SCREENING_HITS = f"{ROOT}/enriched/watchlist_screening_hits"

# monitoring
RULE_HITS = f"{ROOT}/monitoring/rule_hits"
ALERTS_SCORED = f"{ROOT}/monitoring/alerts_scored"
MODEL_REPORT = f"{ROOT}/monitoring/alert_model_report"

# ontology backing datasets (one per object type)
ONT_ENTITY = f"{ROOT}/ontology/entity"
ONT_SOURCE_RECORD = f"{ROOT}/ontology/source_record"
ONT_ACCOUNT = f"{ROOT}/ontology/account"
ONT_TRANSACTION = f"{ROOT}/ontology/transaction"
ONT_COUNTERPARTY = f"{ROOT}/ontology/counterparty"
ONT_MONEY_FLOW = f"{ROOT}/ontology/money_flow"
ONT_ALERT = f"{ROOT}/ontology/alert"
ONT_WATCHLIST_ENTRY = f"{ROOT}/ontology/watchlist_entry"
ONT_SCREENING_HIT = f"{ROOT}/ontology/screening_hit"
ONT_MATCH_CANDIDATE = f"{ROOT}/ontology/match_candidate"
ONT_CASE = f"{ROOT}/ontology/case"
ONT_EVIDENCE = f"{ROOT}/ontology/evidence"
