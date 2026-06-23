import os
import glob
import pandas as pd

# =========================
# CONFIG
# =========================
INPUT_DIR = "out_case2_ilp"          # folder chứa allocation_case2_ilp_*.csv (có thể có subfolder)
BASELINE_FILE = "rooms_per_day.csv"  # baseline: DATE (dd/mm/yy), ROOMS_BEFORE

OUT_SUMMARY_BY_DAY = "case2_ilp_summary_by_day.csv"
OUT_TIMEOUTS_BY_SESSION = "timeouts_by_session.csv"
OUT_BEFORE_AFTER = "rooms_used_per_day_before_after_case2_ilp.csv"

TIMEOUT_THRESHOLD_SEC = 899  # >= 899s => timeout


# =========================
# HELPERS
# =========================
def find_allocation_files(root_dir: str):
    """
    Lấy tất cả file allocation_case2_ilp_*.csv trong root_dir và mọi subfolder.
    """
    pattern = os.path.join(root_dir, "**", "allocation_case2_ilp_*.csv")
    return glob.glob(pattern, recursive=True)


def safe_read_csv(path: str) -> pd.DataFrame:
    try:
        return pd.read_csv(path, encoding="utf-8-sig")
    except Exception:
        return pd.read_csv(path, encoding="utf-8")


def parse_date_to_iso_from_dayfirst(s: str) -> str:
    """
    Baseline DATE thường dạng dd/mm/yy hoặc dd/mm/yyyy.
    Trả về ISO YYYY-MM-DD.
    """
    dt = pd.to_datetime(str(s).strip(), dayfirst=True, errors="raise")
    return dt.strftime("%Y-%m-%d")


def load_baseline(path: str) -> pd.DataFrame:
    df = safe_read_csv(path)
    required = ["DATE", "ROOMS_BEFORE"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Baseline file missing {missing}. Found: {list(df.columns)}")

    out = df.copy()
    out["DATE"] = out["DATE"].apply(parse_date_to_iso_from_dayfirst)
    out["ROOMS_BEFORE"] = pd.to_numeric(out["ROOMS_BEFORE"], errors="coerce").fillna(0).astype(int)
    return out[["DATE", "ROOMS_BEFORE"]]


def main():
    files = find_allocation_files(INPUT_DIR)
    if not files:
        raise FileNotFoundError(
            f"Không tìm thấy file allocation_case2_ilp_*.csv trong '{INPUT_DIR}' (kể cả subfolder)."
        )

    dfs = []
    for f in files:
        df = safe_read_csv(f)

        required = ["DATE_ONLY", "TIME", "CAMPUS", "ROOM_ID", "SESSION_KEY", "RUNTIME_SEC"]
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise ValueError(
                f"File {os.path.basename(f)} thiếu cột {missing}. Hiện có: {list(df.columns)}"
            )

        df["DATE_ONLY"] = df["DATE_ONLY"].astype(str).str.strip()     # đã là ISO từ pipeline ILP
        df["TIME"] = df["TIME"].astype(str).str.strip()
        df["CAMPUS"] = df["CAMPUS"].astype(str).str.strip().str.upper()
        df["ROOM_ID"] = df["ROOM_ID"].astype(str).str.strip()
        df["SESSION_KEY"] = df["SESSION_KEY"].astype(str).str.strip()
        df["RUNTIME_SEC"] = pd.to_numeric(df["RUNTIME_SEC"], errors="coerce").fillna(0.0)

        dfs.append(df[required])

    all_alloc = pd.concat(dfs, ignore_index=True)

    # =========================
    # (A) Rooms used per day (AFTER): room-slots
    # =========================
    used = (
        all_alloc[["DATE_ONLY", "TIME", "CAMPUS", "ROOM_ID"]]
        .drop_duplicates()
        .groupby(["DATE_ONLY", "CAMPUS"], as_index=False)
        .size()
        .rename(columns={"size": "ROOM_SLOTS_USED"})
    )

    pivot = (
        used.pivot_table(index="DATE_ONLY", columns="CAMPUS", values="ROOM_SLOTS_USED", fill_value=0)
        .reset_index()
    )

    for c in ["CS1", "CS2"]:
        if c not in pivot.columns:
            pivot[c] = 0

    pivot["TOTAL_ROOM_SLOTS_USED"] = pivot["CS1"] + pivot["CS2"]
    pivot = pivot.sort_values("DATE_ONLY")

    # =========================
    # (B) Runtime & timeout per SESSION (unique)
    # Lưu ý: RUNTIME_SEC giống nhau cho mọi row trong session, nên drop_duplicates theo SESSION_KEY
    # =========================
    sess = (
        all_alloc[["DATE_ONLY", "TIME", "CAMPUS", "SESSION_KEY", "RUNTIME_SEC"]]
        .drop_duplicates(subset=["DATE_ONLY", "CAMPUS", "SESSION_KEY"])
        .copy()
    )
    sess["IS_TIMEOUT"] = sess["RUNTIME_SEC"] >= TIMEOUT_THRESHOLD_SEC

    # timeouts_by_session.csv
    timeouts = sess[sess["IS_TIMEOUT"]].copy()
    timeouts = timeouts.sort_values(["DATE_ONLY", "CAMPUS", "RUNTIME_SEC"], ascending=[True, True, False])
    timeouts.to_csv(OUT_TIMEOUTS_BY_SESSION, index=False, encoding="utf-8-sig")
    print(f"Saved: {OUT_TIMEOUTS_BY_SESSION}  (count={len(timeouts)})")

    # runtime aggregated per day
    runtime_day = (
        sess.groupby("DATE_ONLY", as_index=False)
        .agg(
            NUM_SESSIONS=("SESSION_KEY", "nunique"),
            TOTAL_RUNTIME_SEC=("RUNTIME_SEC", "sum"),
            MAX_SESSION_RUNTIME_SEC=("RUNTIME_SEC", "max"),
            NUM_TIMEOUT_SESSIONS=("IS_TIMEOUT", "sum"),
        )
    )
    runtime_day["ANY_TIMEOUT"] = runtime_day["NUM_TIMEOUT_SESSIONS"] > 0

    # =========================
    # (C) Summary by day
    # =========================
    summary = pivot.merge(runtime_day, on="DATE_ONLY", how="left")
    summary["NUM_SESSIONS"] = summary["NUM_SESSIONS"].fillna(0).astype(int)
    summary["TOTAL_RUNTIME_SEC"] = summary["TOTAL_RUNTIME_SEC"].fillna(0.0).round(3)
    summary["MAX_SESSION_RUNTIME_SEC"] = summary["MAX_SESSION_RUNTIME_SEC"].fillna(0.0).round(3)
    summary["NUM_TIMEOUT_SESSIONS"] = summary["NUM_TIMEOUT_SESSIONS"].fillna(0).astype(int)
    summary["ANY_TIMEOUT"] = summary["ANY_TIMEOUT"].fillna(False).astype(bool)

    summary.to_csv(OUT_SUMMARY_BY_DAY, index=False, encoding="utf-8-sig")
    print(f"Saved: {OUT_SUMMARY_BY_DAY}")

    # =========================
    # (D) BEFORE vs AFTER using rooms_per_day.csv baseline
    # baseline DATE is dd/mm/yy; convert to ISO, join on DATE
    # =========================
    baseline = load_baseline(BASELINE_FILE)

    after2 = summary.rename(
        columns={"DATE_ONLY": "DATE", "TOTAL_ROOM_SLOTS_USED": "ROOMS_AFTER"}
    )

    merged = baseline.merge(
        after2[["DATE", "ROOMS_AFTER", "CS1", "CS2", "ANY_TIMEOUT", "NUM_TIMEOUT_SESSIONS", "MAX_SESSION_RUNTIME_SEC"]],
        on="DATE",
        how="left"
    )

    merged["ROOMS_AFTER"] = merged["ROOMS_AFTER"].fillna(0).astype(int)
    merged["CS1"] = merged["CS1"].fillna(0).astype(int)
    merged["CS2"] = merged["CS2"].fillna(0).astype(int)
    merged["ANY_TIMEOUT"] = merged["ANY_TIMEOUT"].fillna(False).astype(bool)
    merged["NUM_TIMEOUT_SESSIONS"] = merged["NUM_TIMEOUT_SESSIONS"].fillna(0).astype(int)
    merged["MAX_SESSION_RUNTIME_SEC"] = merged["MAX_SESSION_RUNTIME_SEC"].fillna(0.0).round(3)

    merged["ROOMS_SAVED"] = merged["ROOMS_BEFORE"] - merged["ROOMS_AFTER"]
    merged["PCT_REDUCTION_%"] = (
        (merged["ROOMS_SAVED"] / merged["ROOMS_BEFORE"] * 100).where(merged["ROOMS_BEFORE"] > 0, 0.0)
    ).round(2)
    merged["PCT_AFTER_%"] = (
        (merged["ROOMS_AFTER"] / merged["ROOMS_BEFORE"] * 100).where(merged["ROOMS_BEFORE"] > 0, 0.0)
    ).round(2)

    merged = merged.sort_values("DATE")
    merged.to_csv(OUT_BEFORE_AFTER, index=False, encoding="utf-8-sig")
    print(f"Saved: {OUT_BEFORE_AFTER}")

    # Print quick view
    print("\n=== QUICK CHECK (first 10 rows) ===")
    print(merged.head(10).to_string(index=False))


if __name__ == "__main__":
    main()
