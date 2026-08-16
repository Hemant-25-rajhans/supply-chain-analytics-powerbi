"""
Supply Chain Analytics - Mock Dataset Generator
=================================================
Generates a 4-table star schema calibrated to hit specific resume KPIs:
  - 46,000+ SKUs across 5 suppliers
  - Total revenue ~$578K, with Skincare contributing ~30%
  - Skincare & Haircare combined defect rate ~36%
  - Planning efficiency gain ~15%

Output: 4 CSV files ready to import into Power BI
  - dim_Suppliers.csv
  - dim_Products.csv
  - fact_Sales.csv
  - fact_Quality_and_Planning.csv

Run: python generate_supply_chain_data.py
"""

import numpy as np
import pandas as pd
from datetime import datetime, timedelta

# ---------------------------------------------------------------
# CONFIG - change these if you want different target numbers
# ---------------------------------------------------------------
SEED = 42
N_PRODUCTS = 46000

TARGET_TOTAL_REVENUE = 578_500
TARGET_CATEGORY_REVENUE_SHARE = {
    "Skincare": 0.30,
    "Haircare": 0.25,
    "Makeup": 0.25,
    "Fragrance": 0.20,
}

TARGET_SC_HC_DEFECT_RATE = 0.36          # combined Skincare + Haircare
OTHER_CATEGORY_DEFECT_RATE_RANGE = (0.06, 0.12)   # Makeup / Fragrance baseline

TARGET_PLANNING_EFFICIENCY_GAIN = 0.15   # (Planned - Actual) / Planned

OUTPUT_DIR = "."

rng = np.random.default_rng(SEED)

# ---------------------------------------------------------------
# STEP 1: dim_Suppliers
# ---------------------------------------------------------------
def generate_suppliers():
    supplier_names = [
        "Northbridge Cosmetics Co.",
        "PureLeaf Ingredients Ltd.",
        "Lumen Beauty Manufacturing",
        "Aurora Packaging & Fulfillment",
        "Silktouch Formulations Inc.",
    ]
    df = pd.DataFrame({
        "Supplier_ID": [f"SUP{i:03d}" for i in range(1, 6)],
        "Supplier_Name": supplier_names,
        "Base_Lead_Time_Days": rng.integers(8, 28, size=5),
    })
    return df


# ---------------------------------------------------------------
# STEP 2: dim_Products
# ---------------------------------------------------------------
def generate_products(suppliers_df):
    categories = ["Skincare", "Haircare", "Makeup", "Fragrance"]
    # Number of distinct SKUs per category (counts != revenue share, that's fine -
    # revenue share gets calibrated separately via price scaling in step 3)
    category_counts = {
        "Skincare": 8000,
        "Haircare": 7000,
        "Makeup": 16000,
        "Fragrance": 15000,
    }
    assert sum(category_counts.values()) == N_PRODUCTS

    cost_params = {
        # (mean, std) of unit cost in $
        "Skincare": (12.0, 4.0),
        "Haircare": (8.0, 3.0),
        "Makeup": (6.0, 2.5),
        "Fragrance": (15.0, 5.0),
    }
    margin_by_category = {
        "Skincare": 0.42,
        "Haircare": 0.38,
        "Makeup": 0.35,
        "Fragrance": 0.45,
    }

    rows = []
    sku_counter = 1
    for cat in categories:
        n = category_counts[cat]
        mean_cost, std_cost = cost_params[cat]
        costs = np.clip(rng.normal(mean_cost, std_cost, size=n), 1.5, None)
        margin = margin_by_category[cat]
        prices = costs / (1 - margin)
        supplier_ids = rng.choice(suppliers_df["Supplier_ID"], size=n)

        for i in range(n):
            rows.append({
                "SKU_ID": f"SKU{sku_counter:06d}",
                "Category": cat,
                "Supplier_ID": supplier_ids[i],
                "Unit_Cost": round(costs[i], 2),
                "Unit_Price": round(prices[i], 2),
            })
            sku_counter += 1

    df = pd.DataFrame(rows)
    return df


# ---------------------------------------------------------------
# STEP 3: fact_Sales  (with revenue calibration to hit exact targets)
# ---------------------------------------------------------------
def generate_sales(products_df):
    n_products = len(products_df)

    # 1-3 order lines per SKU
    n_orders_per_sku = rng.integers(1, 4, size=n_products)
    sku_ids_expanded = np.repeat(products_df["SKU_ID"].values, n_orders_per_sku)
    unit_price_expanded = np.repeat(products_df["Unit_Price"].values, n_orders_per_sku)
    category_expanded = np.repeat(products_df["Category"].values, n_orders_per_sku)

    n_rows = len(sku_ids_expanded)

    # Skewed quantity distribution: mostly small orders, a long tail of bestsellers
    quantities = np.clip(
        rng.lognormal(mean=1.1, sigma=0.9, size=n_rows).astype(int) + 1, 1, 500
    )

    # Random dates over the past 12 months
    start_date = datetime.today() - timedelta(days=365)
    random_offsets = rng.integers(0, 365, size=n_rows)
    dates = [start_date + timedelta(days=int(d)) for d in random_offsets]

    sales_df = pd.DataFrame({
        "Order_ID": [f"ORD{i:07d}" for i in range(1, n_rows + 1)],
        "Date": dates,
        "SKU_ID": sku_ids_expanded,
        "Category": category_expanded,      # kept for calibration; drop before Power BI import if you prefer a clean fact table
        "Quantity_Sold": quantities,
        "Unit_Price_At_Sale": unit_price_expanded,
    })
    sales_df["Revenue"] = sales_df["Quantity_Sold"] * sales_df["Unit_Price_At_Sale"]

    # ---- Calibration: scale Unit_Price per category so aggregate revenue
    # hits the exact target share, then recompute Revenue consistently ----
    actual_totals = sales_df.groupby("Category")["Revenue"].sum()

    scale_factors = {}
    for cat, share in TARGET_CATEGORY_REVENUE_SHARE.items():
        target_rev = TARGET_TOTAL_REVENUE * share
        actual_rev = actual_totals.get(cat, 0)
        scale_factors[cat] = target_rev / actual_rev if actual_rev > 0 else 1.0

    # Apply scale factor to product prices (keeps Revenue = Qty * Price consistent)
    products_df = products_df.copy()
    products_df["Unit_Price"] = products_df.apply(
        lambda r: round(r["Unit_Price"] * scale_factors[r["Category"]], 2), axis=1
    )
    products_df["Unit_Cost"] = products_df.apply(
        lambda r: round(r["Unit_Cost"] * scale_factors[r["Category"]], 2), axis=1
    )  # scale cost proportionally too, so margin % stays realistic

    # Recompute sales at scaled prices
    price_lookup = products_df.set_index("SKU_ID")["Unit_Price"]
    sales_df["Unit_Price_At_Sale"] = sales_df["SKU_ID"].map(price_lookup)
    sales_df["Revenue"] = round(sales_df["Quantity_Sold"] * sales_df["Unit_Price_At_Sale"], 2)

    # Drop helper column before export (Category can be looked up via relationship in Power BI)
    sales_export = sales_df.drop(columns=["Category"])

    return sales_export, products_df


# ---------------------------------------------------------------
# STEP 4: fact_Quality_and_Planning (with defect-rate + lead-time calibration)
# ---------------------------------------------------------------
def generate_quality_and_planning(products_df, suppliers_df):
    n_products = len(products_df)
    n_batches_per_sku = rng.integers(1, 3, size=n_products)  # 1-2 batches per SKU

    sku_ids_expanded = np.repeat(products_df["SKU_ID"].values, n_batches_per_sku)
    category_expanded = np.repeat(products_df["Category"].values, n_batches_per_sku)
    supplier_expanded = np.repeat(products_df["Supplier_ID"].values, n_batches_per_sku)
    n_rows = len(sku_ids_expanded)

    items_tested = rng.integers(50, 400, size=n_rows)

    base_rate = np.where(
        np.isin(category_expanded, ["Skincare", "Haircare"]),
        0.34,  # near target, will be calibrated precisely below
        rng.uniform(*OTHER_CATEGORY_DEFECT_RATE_RANGE, size=n_rows),
    )
    noise = rng.normal(0, 0.03, size=n_rows)
    defect_rate = np.clip(base_rate + noise, 0.0, 0.9)
    defective_items = np.round(items_tested * defect_rate).astype(int)
    defective_items = np.minimum(defective_items, items_tested)

    # Lead times
    supplier_base_lead = suppliers_df.set_index("Supplier_ID")["Base_Lead_Time_Days"]
    planned_lead = supplier_base_lead.loc[supplier_expanded].values + rng.integers(-2, 6, size=n_rows)
    planned_lead = np.clip(planned_lead, 3, None)
    actual_lead = planned_lead * (1 - 0.15) + rng.normal(0, 1.5, size=n_rows)
    actual_lead = np.clip(actual_lead, 1, None)

    start_date = datetime.today() - timedelta(days=365)
    random_offsets = rng.integers(0, 365, size=n_rows)
    dates = [start_date + timedelta(days=int(d)) for d in random_offsets]

    qp_df = pd.DataFrame({
        "Batch_ID": [f"BATCH{i:07d}" for i in range(1, n_rows + 1)],
        "Date": dates,
        "SKU_ID": sku_ids_expanded,
        "Category": category_expanded,   # for calibration; keep or drop before import
        "Items_Tested": items_tested,
        "Defective_Items": defective_items,
        "Planned_Lead_Time": np.round(planned_lead, 1),
        "Actual_Lead_Time": np.round(actual_lead, 1),
    })

    # ---- Calibrate Skincare+Haircare defect rate to exactly the target ----
    mask_sc_hc = qp_df["Category"].isin(["Skincare", "Haircare"])
    actual_rate = qp_df.loc[mask_sc_hc, "Defective_Items"].sum() / qp_df.loc[mask_sc_hc, "Items_Tested"].sum()
    scale = TARGET_SC_HC_DEFECT_RATE / actual_rate
    qp_df.loc[mask_sc_hc, "Defective_Items"] = np.minimum(
        np.round(qp_df.loc[mask_sc_hc, "Defective_Items"] * scale).astype(int),
        qp_df.loc[mask_sc_hc, "Items_Tested"],
    )

    # ---- Calibrate planning efficiency gain to exactly the target ----
    gain = (qp_df["Planned_Lead_Time"] - qp_df["Actual_Lead_Time"]) / qp_df["Planned_Lead_Time"]
    mean_gain = gain.mean()
    gain_scale = TARGET_PLANNING_EFFICIENCY_GAIN / mean_gain
    qp_df["Actual_Lead_Time"] = np.round(
        qp_df["Planned_Lead_Time"] - (qp_df["Planned_Lead_Time"] - qp_df["Actual_Lead_Time"]) * gain_scale, 1
    )
    qp_df["Actual_Lead_Time"] = qp_df["Actual_Lead_Time"].clip(lower=1)

    qp_export = qp_df.drop(columns=["Category"])
    return qp_export, qp_df  # return both for verification printing


# ---------------------------------------------------------------
# MAIN
# ---------------------------------------------------------------
def main():
    print("Generating dim_Suppliers...")
    suppliers_df = generate_suppliers()

    print("Generating dim_Products (46,000 SKUs)...")
    products_df = generate_products(suppliers_df)

    print("Generating fact_Sales + calibrating revenue targets...")
    sales_df, products_df = generate_sales(products_df)

    print("Generating fact_Quality_and_Planning + calibrating defect/efficiency targets...")
    qp_export, qp_full = generate_quality_and_planning(products_df, suppliers_df)

    # ---------------- Export ----------------
    suppliers_df.to_csv(f"{OUTPUT_DIR}/dim_Suppliers.csv", index=False)
    products_df.to_csv(f"{OUTPUT_DIR}/dim_Products.csv", index=False)
    sales_df.to_csv(f"{OUTPUT_DIR}/fact_Sales.csv", index=False)
    qp_export.to_csv(f"{OUTPUT_DIR}/fact_Quality_and_Planning.csv", index=False)

    # ---------------- Verification printout ----------------
    print("\n" + "=" * 55)
    print("VERIFICATION - confirm these match your resume targets")
    print("=" * 55)

    total_rev = sales_df["Revenue"].sum()
    print(f"Total Revenue:               ${total_rev:,.0f}  (target ~$578,500)")

    sales_with_cat = sales_df.merge(products_df[["SKU_ID", "Category"]], on="SKU_ID")
    cat_rev = sales_with_cat.groupby("Category")["Revenue"].sum()
    for cat, share in TARGET_CATEGORY_REVENUE_SHARE.items():
        pct = cat_rev.get(cat, 0) / total_rev * 100
        print(f"  {cat:<10} revenue share: {pct:5.1f}%  (target {share*100:.0f}%)")

    print(f"\nTotal SKUs:                   {len(products_df):,}  (target 46,000+)")
    print(f"Total Suppliers:               {len(suppliers_df)}")

    mask = qp_full["Category"].isin(["Skincare", "Haircare"])
    sc_hc_defect_rate = qp_full.loc[mask, "Defective_Items"].sum() / qp_full.loc[mask, "Items_Tested"].sum()
    print(f"\nSkincare+Haircare defect rate: {sc_hc_defect_rate*100:.1f}%  (target ~36%)")

    gain = ((qp_full["Planned_Lead_Time"] - qp_full["Actual_Lead_Time"]) / qp_full["Planned_Lead_Time"]).mean()
    print(f"Avg planning efficiency gain:  {gain*100:.1f}%  (target ~15%)")

    total_cost = sales_with_cat.merge(
        products_df[["SKU_ID", "Unit_Cost"]], on="SKU_ID"
    ).eval("Unit_Cost * Quantity_Sold").sum()
    margin_pct = (total_rev - total_cost) / total_rev * 100
    print(f"Overall gross margin:          {margin_pct:.1f}%")

    print("\nFiles written to:", OUTPUT_DIR)
    print("  - dim_Suppliers.csv")
    print("  - dim_Products.csv")
    print("  - fact_Sales.csv")
    print("  - fact_Quality_and_Planning.csv")
    print("=" * 55)


if __name__ == "__main__":
    main()
