"""Accounts and transactions: three feeds (core ledger, card platform, wires) into one ledger."""

from __future__ import annotations

import polars as pl

from aml_investigations import paths
from aml_investigations.utils import normalize as n
from transforms import expectations as E
from transforms.api import (
    Check,
    Input,
    LightweightContext,
    LightweightInput,
    LightweightOutput,
    Output,
    incremental,
    transform,
)

CHANNELS = {
    "CASH_DEP": "CASH",
    "CASH_WD": "CASH",
    "ACH_CR": "ACH",
    "ACH_DR": "ACH",
    "XFER_IN": "TRANSFER",
    "XFER_OUT": "TRANSFER",
    "DEBIT_CARD": "CARD",
    "CHECK": "CHECK",
}
TXN_COLUMNS = [
    "txn_id",
    "source_feed",
    "account_id",
    "posted_at",
    "direction",
    "amount",
    "currency",
    "original_amount",
    "channel",
    "tran_code",
    "counterparty_name",
    "counterparty_account",
    "counterparty_country",
    "branch_code",
    "memo",
]


@transform.using(
    out=Output(
        paths.CLEAN_ACCOUNTS,
        checks=[
            Check(E.primary_key("account_id"), "account pk"),
            Check(E.col("owner_record_id").non_null(), "every account has an owning record"),
        ],
    ),
    core=Input(paths.RAW_CORE_ACCOUNTS),
    card=Input(paths.RAW_CARD_ACCOUNTS),
)
def clean_accounts(core: LightweightInput, card: LightweightInput, out: LightweightOutput) -> None:
    """Deposit, treasury and card accounts with the source record that owns each one."""
    deposit = core.polars(lazy=True).select(
        pl.col("account_no").alias("account_id"),
        pl.col("product"),
        pl.col("owner_system").alias("owner_system"),
        pl.col("owner_ref").alias("owner_record_id"),
        n.parse_date(pl.col("opened_date"), "%Y-%m-%d").alias("opened_date"),
        pl.col("status"),
        n.blank_to_null(pl.col("branch_code")).alias("branch_code"),
    )
    cards = card.polars(lazy=True).select(
        pl.col("card_account_id").alias("account_id"),
        pl.lit("CARD").alias("product"),
        pl.lit("CARD").alias("owner_system"),
        pl.col("holder_id").alias("owner_record_id"),
        n.parse_date(pl.col("opened"), "%Y-%m-%d").alias("opened_date"),
        pl.lit("OPEN").alias("status"),
        pl.lit(None, pl.String).alias("branch_code"),
    )
    out.write_table(pl.concat([deposit, cards]).sort("account_id"))


@incremental(semantic_version=1)
@transform.using(
    out=Output(
        paths.CLEAN_CORE_TXN_LOG,
        checks=[
            Check(E.col("posted_at").non_null(), "posting time parsed"),
            Check(E.col("amount").gt(0), "amounts positive after sign split"),
        ],
    ),
    raw=Input(paths.RAW_CORE_TRANSACTIONS),
)
def clean_core_transaction_log(ctx: LightweightContext, raw: LightweightInput, out: LightweightOutput) -> None:
    """Typed core-ledger postings, appended batch by batch.

    Incremental: each build reads only the daily batches committed since the last build. Mixed
    timestamp formats and thousands separators are normalized here; re-sent duplicates are
    removed downstream, where all batches are visible.
    """
    amount = pl.col("amount").str.replace_all(",", "").cast(pl.Float64)
    df = raw.polars(lazy=True).select(
        pl.col("txn_id"),
        pl.lit("CORE").alias("source_feed"),
        pl.col("account_no").alias("account_id"),
        n.parse_timestamp(pl.col("post_date")).alias("posted_at"),
        pl.when(amount >= 0).then(pl.lit("CR")).otherwise(pl.lit("DR")).alias("direction"),
        amount.abs().alias("amount"),
        pl.lit("USD").alias("currency"),
        amount.abs().alias("original_amount"),
        pl.col("tran_code").replace_strict(CHANNELS, default="OTHER").alias("channel"),
        pl.col("tran_code"),
        n.blank_to_null(pl.col("counterparty_name")).alias("counterparty_name"),
        n.blank_to_null(pl.col("counterparty_acct")).alias("counterparty_account"),
        pl.lit("US").alias("counterparty_country"),
        n.blank_to_null(pl.col("branch")).alias("branch_code"),
        n.blank_to_null(pl.col("memo")).alias("memo"),
    )
    out.set_mode("modify" if ctx.is_incremental else "replace")
    out.write_table(df)


@transform.using(
    out=Output(
        paths.CLEAN_TRANSACTIONS,
        checks=[
            Check(E.primary_key("txn_id"), "one row per transaction"),
            Check(E.col("direction").is_in("CR", "DR"), "direction conformed"),
            Check(E.col("account_id").non_null(), "account present"),
            Check(E.col("amount").gt(0), "positive amounts"),
        ],
    ),
    core=Input(paths.CLEAN_CORE_TXN_LOG),
    card=Input(paths.RAW_CARD_TRANSACTIONS),
    wires=Input(paths.RAW_WIRE_TRANSFERS),
    accounts=Input(paths.CLEAN_ACCOUNTS),
)
def clean_transactions(
    core: LightweightInput,
    card: LightweightInput,
    wires: LightweightInput,
    accounts: LightweightInput,
    out: LightweightOutput,
) -> None:
    """One ledger across feeds, with internal counterparties resolved to the bank's own accounts.

    * core: duplicates re-sent by the nightly job are dropped (same posting id).
    * wires: amendments supersede earlier versions; cancelled wires are excluded; foreign-currency
      wires carry the USD amount used for monitoring and the original amount.
    * card: amounts arrive in cents.
    """
    core_df = core.polars(lazy=True).unique(subset="txn_id", keep="first", maintain_order=True)
    card_df = card.polars(lazy=True).select(
        pl.col("auth_id").alias("txn_id"),
        pl.lit("CARD").alias("source_feed"),
        pl.col("card_account_id").alias("account_id"),
        n.parse_timestamp(pl.col("txn_ts")).alias("posted_at"),
        pl.when(pl.col("txn_type") == "PAYMENT").then(pl.lit("CR")).otherwise(pl.lit("DR")).alias("direction"),
        (pl.col("amount_cents").cast(pl.Int64) / 100).alias("amount"),
        pl.lit("USD").alias("currency"),
        (pl.col("amount_cents").cast(pl.Int64) / 100).alias("original_amount"),
        pl.when(pl.col("txn_type") == "PAYMENT").then(pl.lit("TRANSFER")).otherwise(pl.lit("CARD")).alias("channel"),
        pl.col("txn_type").alias("tran_code"),
        n.blank_to_null(pl.col("merchant_name")).alias("counterparty_name"),
        n.blank_to_null(pl.col("funding_account")).alias("counterparty_account"),
        n.blank_to_null(pl.col("merchant_country")).alias("counterparty_country"),
        pl.lit(None, pl.String).alias("branch_code"),
        pl.lit(None, pl.String).alias("memo"),
    )
    outgoing = pl.col("direction") == "OUT"
    wire_df = (
        wires.polars(lazy=True)
        .with_columns(pl.col("version").cast(pl.Int64))
        .sort("version", descending=True, maintain_order=True)
        .unique(subset="wire_ref", keep="first", maintain_order=True)
        .filter(pl.col("status") != "CANCELLED")
        .select(
            pl.col("wire_ref").alias("txn_id"),
            pl.lit("WIRE").alias("source_feed"),
            pl.col("account_no").alias("account_id"),
            pl.concat_str(["value_date", "value_time"], separator=" ")
            .str.strptime(pl.Datetime("us"), "%Y%m%d %H:%M:%S")
            .alias("posted_at"),
            pl.when(outgoing).then(pl.lit("DR")).otherwise(pl.lit("CR")).alias("direction"),
            pl.col("usd_amount").cast(pl.Float64).alias("amount"),
            pl.col("currency"),
            pl.col("amount").cast(pl.Float64).alias("original_amount"),
            pl.lit("WIRE").alias("channel"),
            pl.when(outgoing).then(pl.lit("WIRE_OUT")).otherwise(pl.lit("WIRE_IN")).alias("tran_code"),
            pl.when(outgoing)
            .then(pl.col("beneficiary_name"))
            .otherwise(pl.col("originator_name"))
            .alias("counterparty_name"),
            n.blank_to_null(pl.col("counterparty_account")).alias("counterparty_account"),
            pl.when(outgoing)
            .then(pl.col("beneficiary_country"))
            .otherwise(pl.col("originator_country"))
            .alias("counterparty_country"),
            pl.lit(None, pl.String).alias("branch_code"),
            n.blank_to_null(pl.col("purpose")).alias("memo"),
        )
    )
    ledger = pl.concat(
        [core_df.select(TXN_COLUMNS), card_df.select(TXN_COLUMNS), wire_df.select(TXN_COLUMNS)], how="vertical_relaxed"
    )
    internal = accounts.polars(lazy=True).select(
        pl.col("account_id").alias("counterparty_account"), pl.lit(True).alias("counterparty_internal")
    )
    ledger = (
        ledger.join(internal, on="counterparty_account", how="left")
        .with_columns(
            pl.col("counterparty_internal").fill_null(False),
            pl.col("amount").round(2),
            pl.col("posted_at").dt.date().alias("posted_date"),
        )
        .sort("posted_at", "txn_id")
    )
    out.write_table(ledger)
