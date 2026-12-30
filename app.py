
import hashlib
import json
import math
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pandas as pd
import pymupdf
import streamlit as st

from ai_extractor import extract_supplier_details


# ==========================================
# PAGE CONFIGURATION
# ==========================================

st.set_page_config(
    page_title="SupplySelect AI",
    page_icon="🌍",
    layout="wide"
)

CURRENCIES = [
    "EUR", "INR", "CNY", "TRY",
    "GBP", "USD", "JPY", "CHF"
]


# ==========================================
# RESPONSIVE LAYOUT AND FIXED FOOTER
# ==========================================

st.markdown("""
<style>
.block-container {
    max-width: 1250px;
    padding-bottom: 2rem;
}

@media (max-width: 700px) {
    .block-container {
        padding-left: 0.8rem;
        padding-right: 0.8rem;
        padding-bottom: 1.5rem;
    }
}
</style>
""", unsafe_allow_html=True)


# ==========================================
# HELPER FUNCTIONS
# ==========================================

def text_value(value):
    return "" if value is None else str(value)


def amount(value, label, positive=False, optional=False):

    raw = text_value(value).strip().replace(",", "")

    if raw == "" and optional:
        return None

    try:
        result = float(raw)

    except (TypeError, ValueError):
        raise ValueError(
            f"{label} must be a number."
        )

    if (
        not math.isfinite(result)
        or result < 0
        or (positive and result == 0)
    ):
        condition = (
            "positive"
            if positive
            else "zero or greater"
        )

        raise ValueError(
            f"{label} must be {condition}."
        )

    return result


# ==========================================
# AUTOMATIC EXCHANGE RATES
# ==========================================

@st.cache_data(
    ttl=21600,
    show_spinner=False
)
def fx_reference(currency):

    if currency == "EUR":
        return 1.0, "N/A", "EUR"

    query = urlencode({
        "base": currency,
        "symbols": "EUR"
    })

    request = Request(
        "https://api.frankfurter.dev/v1/latest?"
        + query,
        headers={
            "User-Agent": "SupplySelect-AI-Capstone/2.6"
        }
    )

    with urlopen(request, timeout=8) as response:
        data = json.load(response)

    rate = float(
        data["rates"]["EUR"]
    )

    if not math.isfinite(rate) or rate <= 0:
        raise ValueError(
            "Exchange-rate provider returned an invalid rate."
        )

    return (
        rate,
        data["date"],
        "Frankfurter reference rate"
    )


def convert_to_eur(
    original,
    currency,
    method,
    manual_rate
):

    if currency == "EUR":
        return original, 1.0, "EUR", "No conversion"

    if method == "Manual":

        rate = amount(
            manual_rate,
            f"{currency}/EUR exchange rate",
            positive=True
        )

        return (
            original * rate,
            rate,
            "User supplied",
            "Manual rate"
        )

    try:

        rate, date, source = fx_reference(currency)

    except Exception as exc:

        raise ValueError(
            f"Could not retrieve {currency}/EUR. "
            "Switch to Manual and enter a "
            "documented EUR-per-unit rate."
        ) from exc

    return (
        original * rate,
        rate,
        date,
        source
    )


# ==========================================
# CURRENCY INPUTS
# ==========================================

def fx_inputs(
    prefix,
    detected_currency="EUR",
    shipping_default=None,
    other_default="EUR"
):

    initial = (
        detected_currency
        if detected_currency in CURRENCIES
        else "EUR"
    )

    ship_initial = (
        shipping_default
        if shipping_default in CURRENCIES
        else initial
    )

    a, b, c = st.columns(3)

    with a:

        unit_currency = st.selectbox(
            "Unit currency",
            CURRENCIES,
            index=CURRENCIES.index(initial),
            key=prefix + "_uc"
        )

    with b:

        shipping_currency = st.selectbox(
            "Shipping currency",
            CURRENCIES,
            index=CURRENCIES.index(ship_initial),
            key=prefix + "_sc"
        )

    with c:

        other_currency = st.selectbox(
            "Other-cost currency",
            CURRENCIES,
            index=CURRENCIES.index(other_default),
            key=prefix + "_oc"
        )

    method = st.radio(
        "Exchange-rate source",
        ["Automatic", "Manual"],
        horizontal=True,
        key=prefix + "_method"
    )

    manual = {}

    if method == "Manual":

        st.caption(
            "Enter EUR received for 1 unit "
            "of each foreign currency."
        )

        currencies_used = {
            unit_currency,
            shipping_currency,
            other_currency
        } - {"EUR"}

        for cur in sorted(currencies_used):

            manual[cur] = st.text_input(
                f"EUR per 1 {cur}",
                key=prefix + "_rate_" + cur,
                placeholder="Documented conversion rate"
            )

    return (
        (
            unit_currency,
            shipping_currency,
            other_currency
        ),
        method,
        manual
    )


# ==========================================
# CREATE VERIFIED SUPPLIER RECORD
# ==========================================

def make_record(
    name,
    country,
    unit,
    shipping,
    other,
    days,
    reliability,
    moq,
    incoterm,
    duty,
    insurance,
    shipping_basis,
    currencies,
    method,
    manual
):

    if not name.strip() or not country.strip():
        raise ValueError(
            "Supplier name and country are required."
        )

    unit = amount(
        unit, "Unit price", positive=True
    )

    shipping = amount(
        shipping, "Shipping cost"
    )

    other = amount(
        other, "Other costs"
    )

    days = amount(
        days, "Delivery days", positive=True
    )

    moq = amount(
        moq,
        "MOQ",
        positive=True,
        optional=True
    )

    converted = []
    audits = []

    labels = [
        "Unit",
        "Shipping",
        "Other"
    ]

    original_values = [
        unit,
        shipping,
        other
    ]

    for label, raw, currency in zip(
        labels,
        original_values,
        currencies
    ):

        eur, rate, date, source = convert_to_eur(
            raw,
            currency,
            method,
            manual.get(currency, "")
        )

        converted.append(eur)

        audits.append(
            f"{label}: {raw:,.2f} {currency} "
            f"→ €{eur:,.2f} "
            f"(1 {currency} = €{rate:.8g}; "
            f"{source}; {date})"
        )

    return {
        "Supplier": name.strip(),
        "Country": country.strip(),
        "Unit (€)": converted[0],
        "Shipping (€)": converted[1],
        "Other (€)": converted[2],
        "Days": days,
        "Reliability": int(reliability),
        "MOQ": moq,
        "Incoterm": incoterm.strip(),
        "Duties": duty,
        "Insurance": insurance,
        "Shipping basis": shipping_basis,

        "Original unit": unit,
        "Unit currency": currencies[0],

        "Original shipping": shipping,
        "Shipping currency": currencies[1],

        "Original other": other,
        "Other currency": currencies[2],

        "FX audit": audits
    }


# ==========================================
# SUPPLIER RANKING ENGINE
# ==========================================

def rank_records(
    records,
    quantity,
    weights,
    shipping_increase=0
):

    df = pd.DataFrame(records).copy()

    df["Product total (€)"] = (
        df["Unit (€)"] * quantity
    )

    df["Scenario shipping (€)"] = (
        df["Shipping (€)"]
        * (1 + shipping_increase / 100)
    )

    df["Known total (€)"] = (
        df["Product total (€)"]
        + df["Scenario shipping (€)"]
        + df["Other (€)"]
    )

    minimum_cost = df["Known total (€)"].min()
    minimum_days = df["Days"].min()

    def cost_score(value):

        if value == 0 and minimum_cost == 0:
            return 100.0

        if value == 0:
            return 0.0

        return 100 * minimum_cost / value

    df["Cost score"] = (
        df["Known total (€)"].apply(cost_score)
    )

    df["Delivery score"] = (
        100 * minimum_days / df["Days"]
    )

    df["Reliability score"] = (
        10 * df["Reliability"]
    )

    total = sum(weights)

    if total <= 0:
        raise ValueError(
            "Select at least one priority."
        )

    wc, wd, wr = [
        w / total
        for w in weights
    ]

    df["Score"] = (
        wc * df["Cost score"]
        + wd * df["Delivery score"]
        + wr * df["Reliability score"]
    )

    df = df.sort_values(
        ["Score", "Known total (€)"],
        ascending=[False, True]
    ).reset_index(drop=True)

    df.insert(
        0,
        "Rank",
        range(1, len(df) + 1)
    )

    return df


# ==========================================
# SIDEBAR
# ==========================================

with st.sidebar:

    st.title("🌍 SupplySelect AI")

    st.caption(
        "International supplier decision support"
    )

    st.divider()

    product = st.text_input(
        "Product",
        "Cotton T-Shirts"
    )

    quantity = st.number_input(
        "Order quantity (units)",
        min_value=1,
        value=1000,
        step=100
    )

    st.divider()

    st.subheader("Business priorities")

    wc = st.slider(
        "Cost", 0, 100, 50, 5
    )

    wd = st.slider(
        "Delivery", 0, 100, 30, 5
    )

    wr = st.slider(
        "Reliability", 0, 100, 20, 5
    )

    st.caption(
        "Weights are normalised automatically."
    )

    st.info(
        "Switch Light/Dark through "
        "the Streamlit ⋮ menu → Settings."
    )


# ==========================================
# MAIN DASHBOARD
# ==========================================

st.title("Supplier Decision Dashboard")

st.caption(
    f"{product} · {quantity:,} units · "
    "Reporting currency EUR (€)"
)

st.header("1 · Quotations")

mode = st.radio(
    "Entry method",
    [
        "AI quotation upload",
        "Manual entry"
    ],
    horizontal=True
)

records = []


# ==========================================
# AI QUOTATION UPLOAD
# ==========================================

if mode == "AI quotation upload":

    st.info(
        "Upload up to three text-based quotations. "
        "Gemini receives the extracted PDF text. "
        "Use fictional or authorised files only."
    )

    for i in range(3):

        st.subheader(
            f"Supplier {i + 1}"
        )

        upload = st.file_uploader(
            f"PDF quotation {i + 1}",
            type="pdf",
            key=f"pdf_{i}"
        )

        if upload is None:

            for key in (
                f"hash_{i}",
                f"ai_{i}",
                f"saved_{i}",
                f"edit_{i}"
            ):

                st.session_state.pop(
                    key, None
                )

            continue

        digest = hashlib.sha256(
            upload.getvalue()
        ).hexdigest()

        if (
            st.session_state.get(f"hash_{i}")
            != digest
        ):

            st.session_state[f"hash_{i}"] = digest

            for key in (
                f"ai_{i}",
                f"saved_{i}",
                f"edit_{i}"
            ):

                st.session_state.pop(
                    key, None
                )

        if upload.size > 10 * 1024 * 1024:

            st.error(
                "Maximum upload size is 10 MB."
            )

            continue

        saved = st.session_state.get(
            f"saved_{i}"
        )

        # Close the review form after saving.

        if saved and not st.session_state.get(
            f"edit_{i}", False
        ):

            st.success(
                f"✅ {saved['Supplier']} "
                "saved and form closed."
            )

            if st.button(
                "Edit saved supplier",
                key=f"edit_button_{i}"
            ):

                st.session_state[
                    f"edit_{i}"
                ] = True

                st.rerun()

        else:

            with st.expander(
                "Extract and verify details",
                expanded=True
            ):

                if st.button(
                    "Extract with Gemini",
                    key=f"extract_{i}"
                ):

                    try:

                        with st.spinner(
                            "Reading quotation..."
                        ):

                            with pymupdf.open(
                                stream=upload.getvalue(),
                                filetype="pdf"
                            ) as pdf:

                                content = "\n".join(
                                    page.get_text()
                                    for page in pdf
                                )

                            if not content.strip():

                                raise ValueError(
                                    "No selectable text found. "
                                    "Scanned PDFs are not supported."
                                )

                            extracted = extract_supplier_details(
                                content[:20000]
                            )

                            if not isinstance(
                                extracted, dict
                            ):

                                raise ValueError(
                                    "Gemini returned an invalid object."
                                )

                            st.session_state[
                                f"ai_{i}"
                            ] = extracted

                            st.session_state.pop(
                                f"saved_{i}", None
                            )

                            st.success(
                                "Information extracted. "
                                "Verify before saving."
                            )

                    except Exception as exc:

                        st.error(
                            f"Extraction failed: {exc}"
                        )

                details = st.session_state.get(
                    f"ai_{i}"
                )

                if details:

                    st.caption(
                        "AI-extracted details:"
                    )

                    st.json(details)

                    st.warning(
                        "Verify against the PDF. "
                        "Unknown shipping charges "
                        "must not be entered as zero."
                    )

                    with st.form(
                        f"verify_{i}_{digest[:10]}"
                    ):

                        name = st.text_input(
                            "Supplier",
                            text_value(
                                details.get("supplier_name")
                            )
                        )

                        country = st.text_input(
                            "Country",
                            text_value(
                                details.get("country")
                            )
                        )

                        quoted_product = st.text_input(
                            "Product on quotation",
                            text_value(
                                details.get("product")
                            )
                        )

                        unit = st.text_input(
                            "Unit price (original)",
                            text_value(
                                details.get("unit_price")
                            )
                        )

                        shipping = st.text_input(
                            "Shipping (original)",
                            text_value(
                                details.get("shipping_cost")
                            )
                        )

                        other = st.text_input(
                            "Other known costs (original)",
                            "0"
                        )

                        days = st.text_input(
                            "Delivery days",
                            text_value(
                                details.get("delivery_days")
                            )
                        )

                        moq = st.text_input(
                            "MOQ (leave blank if unknown)",
                            text_value(
                                details.get(
                                    "minimum_order_quantity"
                                )
                            )
                        )

                        incoterm = st.text_input(
                            "Incoterm",
                            text_value(
                                details.get("incoterm")
                            )
                        )

                        detected = (
                            text_value(
                                details.get("currency")
                            ).upper()
                            or "EUR"
                        )

                        currencies, fx_method, manual = fx_inputs(
                            f"ai_fx_{i}_{digest[:8]}",
                            detected
                        )

                        shipping_basis = st.selectbox(
                            "Shipping amount basis",
                            [
                                "Quotation states amount",
                                "Documented estimate",
                                "Confirmed no additional shipping charge"
                            ]
                        )

                        other_checked = st.checkbox(
                            "I checked the other costs "
                            "(0 means none included "
                            "in this estimate)."
                        )

                        duty = st.selectbox(
                            "Duties/taxes",
                            [
                                "Not established",
                                "Included in entered costs",
                                "Excluded",
                                "Confirmed not applicable"
                            ]
                        )

                        insurance = st.selectbox(
                            "Insurance/handling",
                            [
                                "Not established",
                                "Included in entered costs",
                                "Excluded",
                                "Confirmed not applicable"
                            ]
                        )

                        reliability = st.slider(
                            "Assessed reliability (1–10)",
                            1, 10, 7
                        )

                        confirmed = st.checkbox(
                            "I verified fields and "
                            "identified any estimates."
                        )

                        submit = st.form_submit_button(
                            "Save verified supplier"
                        )

                    if submit:

                        try:

                            if not confirmed or not other_checked:

                                raise ValueError(
                                    "Confirm verification and "
                                    "other-cost check before saving."
                                )

                            if not quoted_product.strip():

                                raise ValueError(
                                    "Quoted product is required."
                                )

                            shipping_amount = amount(
                                shipping,
                                "Shipping"
                            )

                            if (
                                shipping_amount == 0
                                and shipping_basis
                                != "Confirmed no additional shipping charge"
                            ):

                                raise ValueError(
                                    "Zero shipping must be "
                                    "explicitly confirmed."
                                )

                            if (
                                shipping_amount > 0
                                and shipping_basis
                                == "Confirmed no additional shipping charge"
                            ):

                                raise ValueError(
                                    "Shipping amount contradicts its basis."
                                )

                            record = make_record(
                                name,
                                country,
                                unit,
                                shipping,
                                other,
                                days,
                                reliability,
                                moq,
                                incoterm,
                                duty,
                                insurance,
                                shipping_basis,
                                currencies,
                                fx_method,
                                manual
                            )

                            if (
                                record["MOQ"] is not None
                                and quantity < record["MOQ"]
                            ):

                                raise ValueError(
                                    "Order quantity is below supplier MOQ."
                                )

                            st.session_state[
                                f"saved_{i}"
                            ] = record

                            st.session_state[
                                f"edit_{i}"
                            ] = False

                            st.rerun()

                        except ValueError as exc:

                            st.error(
                                str(exc)
                            )

        # Add verified records to comparison.

        record = st.session_state.get(
            f"saved_{i}"
        )

        if record is not None:

            if (
                record["MOQ"] is not None
                and quantity < record["MOQ"]
            ):

                st.warning(
                    f"{record['Supplier']} excluded: "
                    "quantity below MOQ."
                )

            elif not st.session_state.get(
                f"edit_{i}", False
            ):

                records.append(record)


# ==========================================
# MANUAL ENTRY MODE
# ==========================================

else:

    st.caption(
        "Manual mode uses fictional starting values. "
        "Replace them with verified information."
    )

    defaults = [
        (
            "Sample India", "India",
            "450", "INR",
            "850", "EUR",
            "430", "EUR",
            28, 8
        ),
        (
            "Sample China", "China",
            "38", "CNY",
            "1300", "EUR",
            "480", "EUR",
            38, 7
        ),
        (
            "Sample Turkey", "Turkey",
            "210", "TRY",
            "550", "EUR",
            "300", "EUR",
            14, 9
        )
    ]

    for i, (
        n, c, u, uc,
        s, sc, o, oc,
        d, r
    ) in enumerate(defaults):

        with st.expander(
            f"Supplier {i + 1} · Manual entry",
            expanded=(i == 0)
        ):

            name = st.text_input(
                "Name",
                n,
                key=f"man_name_{i}"
            )

            country = st.text_input(
                "Country",
                c,
                key=f"man_country_{i}"
            )

            a, b = st.columns(2)

            with a:

                unit = st.text_input(
                    "Unit price",
                    u,
                    key=f"man_unit_{i}"
                )

                shipping = st.text_input(
                    "Shipping",
                    s,
                    key=f"man_ship_{i}"
                )

                other = st.text_input(
                    "Other costs",
                    o,
                    key=f"man_other_{i}"
                )

            with b:

                days = st.number_input(
                    "Delivery days",
                    min_value=1,
                    value=d,
                    key=f"man_days_{i}"
                )

                reliability = st.slider(
                    "Reliability",
                    1,
                    10,
                    r,
                    key=f"man_rel_{i}"
                )

            currencies, fx_method, manual = fx_inputs(
                f"man_fx_{i}",
                uc,
                sc,
                oc
            )

            try:

                record = make_record(
                    name,
                    country,
                    unit,
                    shipping,
                    other,
                    days,
                    reliability,
                    "",
                    "Not provided",
                    "Not established",
                    "Not established",
                    "Manual estimate",
                    currencies,
                    fx_method,
                    manual
                )

                records.append(record)

                st.caption(
                    " | ".join(
                        record["FX audit"]
                    )
                )

            except ValueError as exc:

                st.warning(
                    f"Not included in ranking: {exc}"
                )


# ==========================================
# SUPPLIER COMPARISON
# ==========================================

st.header("2 · Supplier comparison")

if sum((wc, wd, wr)) == 0:

    st.error(
        "Set at least one priority above zero."
    )

elif len(records) < 2:

    st.info(
        "Add at least two eligible suppliers "
        "to compare them."
    )

else:

    df = rank_records(
        records,
        quantity,
        (wc, wd, wr)
    )

    top = df.iloc[0]

    cheapest = df.loc[
        df["Known total (€)"].idxmin()
    ]

    fastest = df.loc[
        df["Days"].idxmin()
    ]

    metrics = st.columns(4)

    metrics[0].metric(
        "Top ranked",
        top["Supplier"]
    )

    metrics[1].metric(
        "Decision score",
        f"{top['Score']:.1f}/100"
    )

    metrics[2].metric(
        "Lowest known cost",
        f"€{cheapest['Known total (€)']:,.2f}"
    )

    metrics[3].metric(
        "Fastest delivery",
        f"{fastest['Days']:g} days"
    )

    st.dataframe(
        df[
            [
                "Rank",
                "Supplier",
                "Country",
                "Known total (€)",
                "Days",
                "Reliability",
                "Score"
            ]
        ],
        hide_index=True,
        use_container_width=True,
        column_config={
            "Known total (€)":
                st.column_config.NumberColumn(
                    format="€%.2f"
                ),

            "Score":
                st.column_config.NumberColumn(
                    format="%.1f"
                )
        }
    )

    left, right = st.columns(2)

    with left:

        st.subheader(
            "Decision scores"
        )

        st.bar_chart(
            df.set_index("Supplier")["Score"]
        )

    with right:

        st.subheader(
            "Known costs (€)"
        )

        st.bar_chart(
            df.set_index("Supplier")[
                "Known total (€)"
            ]
        )

    st.success(
        f"{top['Supplier']} ranks first "
        "under your selected priorities. "
        "This is not a verified purchase recommendation."
    )


    # ======================================
    # DETAILED COST BREAKDOWN
    # ======================================

    st.header(
        "3 · Cost breakdown and currency audit"
    )

    for _, row in df.iterrows():

        with st.expander(
            f"{row['Supplier']} · breakdown"
        ):

            st.write(
                f"**Order quantity:** "
                f"{quantity:,} units"
            )

            original_product_total = (
                row["Original unit"] * quantity
            )

            st.write(
                f"**Original unit price:** "
                f"{row['Original unit']:,.2f} "
                f"{row['Unit currency']}"
            )

            st.write(
                f"**Original product total:** "
                f"{original_product_total:,.2f} "
                f"{row['Unit currency']}"
            )

            st.write(
                f"**Converted product total:** "
                f"€{row['Product total (€)']:,.2f}"
            )

            st.write(
                f"**Converted shipping:** "
                f"€{row['Shipping (€)']:,.2f} "
                f"(original "
                f"{row['Original shipping']:,.2f} "
                f"{row['Shipping currency']})"
            )

            st.write(
                f"**Converted other costs:** "
                f"€{row['Other (€)']:,.2f} "
                f"(original "
                f"{row['Original other']:,.2f} "
                f"{row['Other currency']})"
            )

            st.metric(
                "Total known purchasing cost",
                f"€{row['Known total (€)']:,.2f}"
            )

            st.caption(
                "Exchange rates and sources:"
            )

            for info in row["FX audit"]:

                st.write(
                    "• " + info
                )

            st.caption(
                "These are entered costs, "
                "not necessarily fully landed import costs."
            )


    # ======================================
    # INTERNATIONAL TRADE CHECKS
    # ======================================

    st.header(
        "4 · International trade checks"
    )

    for record in records:

        warnings = []

        if record["Duties"] in (
            "Not established",
            "Excluded"
        ):

            warnings.append(
                "Duties/taxes may not be included"
            )

        if record["Insurance"] in (
            "Not established",
            "Excluded"
        ):

            warnings.append(
                "Insurance/handling may not be included"
            )

        if record["Shipping basis"] in (
            "Manual estimate",
            "Documented estimate"
        ):

            warnings.append(
                "Shipping is estimated"
            )

        if (
            not record["Incoterm"]
            or record["Incoterm"] == "Not provided"
        ):

            warnings.append(
                "Incoterm not confirmed"
            )

        with st.expander(
            f"{record['Supplier']} · review warnings"
        ):

            if warnings:

                for warning in warnings:

                    st.warning(
                        warning
                    )

            else:

                st.info(
                    "All tracked fields have a stated "
                    "status; costs are not independently verified."
                )

            st.caption(
                "Reliability scores are subjective. "
                "Verify supplier credentials and quality."
            )


    # ======================================
    # SHIPPING COST SCENARIO
    # ======================================

    st.header(
        "5 · Shipping cost scenario"
    )

    increase = st.slider(
        "Increase shipping costs by (%)",
        0, 100, 20, 5
    )

    scenario = rank_records(
        records,
        quantity,
        (wc, wd, wr),
        increase
    )

    scenario["Previous rank"] = (
        scenario["Supplier"].map(
            {
                row["Supplier"]: int(row["Rank"])
                for _, row in df.iterrows()
            }
        )
    )

    st.dataframe(
        scenario[
            [
                "Rank",
                "Previous rank",
                "Supplier",
                "Scenario shipping (€)",
                "Known total (€)",
                "Score"
            ]
        ],
        hide_index=True,
        use_container_width=True
    )

    st.info(
        f"Under this scenario, "
        f"{scenario.iloc[0]['Supplier']} "
        "ranks first."
    )


    # ======================================
    # EXPORT
    # ======================================

    st.header("6 · Export")

    st.download_button(
        "Download supplier comparison (CSV)",
        data=df.to_csv(
            index=False
        ).encode("utf-8"),
        file_name="SupplySelect_EUR_Comparison.csv",
        mime="text/csv"
    )


# ==========================================
# FIXED FOOTER
# ==========================================

st.divider()

st.markdown(
    """
    <div style="
        text-align: center;
        padding: 10px 0 16px 0;
        font-size: 12px;
        opacity: 0.7;
    ">
        © 2027 SupplySelect AI |
        International Business Management Capstone
        · Estimates only. Verify costs before decisions.
    </div>
    """,
    unsafe_allow_html=True
)

