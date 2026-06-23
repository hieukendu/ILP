import os
import pandas as pd

# =========================
# CONFIG
# =========================
INPUT_FILE = "exam_data.csv"          # your exam data
OUT_DIR = "exam_by_day"               # output folder
DATE_COL_CANDIDATES = ["DATE_ONLY", "NGAYTHI", "DATE"]  # try these columns in order


def parse_date_to_iso(series: pd.Series) -> pd.Series:
    """
    Convert a date-like series to ISO YYYY-MM-DD.
    Supports:
      - Excel serial (numbers)
      - dd/mm/yy or dd/mm/yyyy
      - ISO
    """
    s = series.astype(str).str.strip()

    # Try Excel serial first (only for digit-like)
    is_digit = s.str.fullmatch(r"\d+").fillna(False)
    out = pd.Series([pd.NA] * len(s), index=s.index, dtype="object")

    if is_digit.any():
        out.loc[is_digit] = pd.to_datetime(
            s.loc[is_digit].astype(int),
            unit="D",
            origin="1899-12-30",
            errors="coerce",
        ).dt.strftime("%Y-%m-%d")

    # For the rest, try parse with dayfirst=True (works for dd/mm/yy)
    rest = ~is_digit
    if rest.any():
        out.loc[rest] = pd.to_datetime(
            s.loc[rest],
            dayfirst=True,
            errors="coerce",
        ).dt.strftime("%Y-%m-%d")

    # If still NA, try generic parse (rare)
    na = out.isna()
    if na.any():
        out.loc[na] = pd.to_datetime(
            s.loc[na],
            errors="coerce",
        ).dt.strftime("%Y-%m-%d")

    return out


def pick_date_col(df: pd.DataFrame) -> str:
    for c in DATE_COL_CANDIDATES:
        if c in df.columns:
            return c
    raise ValueError(
        f"Cannot find date column. Tried {DATE_COL_CANDIDATES}. Available: {list(df.columns)}"
    )


def main():
    df = pd.read_csv(INPUT_FILE, encoding="utf-8-sig")

    date_col = pick_date_col(df)
    df = df.copy()

    # Create/overwrite DATE_ONLY as ISO yyyy-mm-dd
    df["DATE_ONLY"] = parse_date_to_iso(df[date_col])
    if df["DATE_ONLY"].isna().any():
        bad_rows = df[df["DATE_ONLY"].isna()].head(10)
        raise ValueError(
            f"Some rows have invalid dates in column '{date_col}'. Example rows:\n{bad_rows}"
        )

    # Make output folder
    os.makedirs(OUT_DIR, exist_ok=True)

    # Split and export
    exported = 0
    for date_val, g in df.groupby("DATE_ONLY", dropna=False):
        # safe filename
        fname = f"exam_{date_val}.csv"  # e.g., exam_2025-12-15.csv
        out_path = os.path.join(OUT_DIR, fname)
        g.to_csv(out_path, index=False, encoding="utf-8-sig")
        exported += 1

    # Optional: write an index file
    index_df = (
        df.groupby("DATE_ONLY", as_index=False)
          .size()
          .rename(columns={"size": "NUM_ROWS"})
          .sort_values("DATE_ONLY")
    )
    index_df.to_csv(os.path.join(OUT_DIR, "_index.csv"), index=False, encoding="utf-8-sig")

    print(f"Done. Exported {exported} daily files into: {OUT_DIR}/")
    print(f"Also saved: {OUT_DIR}/_index.csv")


if __name__ == "__main__":
    main()
