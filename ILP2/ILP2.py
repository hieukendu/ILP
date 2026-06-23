import os
import glob
import time
import pandas as pd
from typing import Optional, Tuple, Dict, List
import pulp

# =========================================================
# CONFIG
# =========================================================
EXAM_DIR = "exam_by_day"
ROOMS_FILE = "rooms_capacity_campus.csv"
BASELINE_FILE = "rooms_per_day.csv"

OUT_DIR = "out_case2_ilp"
OUT_ALLOC_ALL = os.path.join(OUT_DIR, "allocation_case2_ilp_all.csv")
OUT_ROOMS_DAY = os.path.join(OUT_DIR, "rooms_used_per_day_case2_ilp.csv")
OUT_BEFORE_AFTER = os.path.join(OUT_DIR, "rooms_used_per_day_before_after_case2_ilp.csv")
OUT_INFEASIBLE = os.path.join(OUT_DIR, "infeasible_sessions_case2_ilp.csv")

TIME_LIMIT_SEC = 15 * 60  # 15 minutes


# =========================================================
# Helpers
# =========================================================
def normalize_campus(x: str) -> str:
    if pd.isna(x):
        return ""
    s = str(x).strip().upper()
    if s in {"CS1", "CƠ SỞ 1", "CO SO 1", "1"}:
        return "CS1"
    if s in {"CS2", "CƠ SỞ 2", "CO SO 2", "2"}:
        return "CS2"
    return s


def parse_date_to_iso(val) -> str:
    """
    Accept Excel serial, dd/mm/yy, dd/mm/yyyy, or ISO yyyy-mm-dd.
    Return YYYY-MM-DD
    """
    if pd.isna(val):
        raise ValueError("DATE is NA")

    s = str(val).strip()

    # Excel serial?
    if s.isdigit():
        dt = pd.to_datetime(int(s), unit="D", origin="1899-12-30", errors="raise")
        return dt.strftime("%Y-%m-%d")

    # If already ISO-like, parse as ISO (no dayfirst)
    if "-" in s:
        dt = pd.to_datetime(s, format="%Y-%m-%d", errors="raise")
        return dt.strftime("%Y-%m-%d")

    # Otherwise dd/mm/yy or dd/mm/yyyy
    dt = pd.to_datetime(s, dayfirst=True, errors="raise")
    return dt.strftime("%Y-%m-%d")


def get_cbc_solver(msg: bool = True) -> pulp.LpSolver:
    cbc_path = os.environ.get("CBC_PATH", "").strip()
    if cbc_path:
        return pulp.PULP_CBC_CMD(path=cbc_path, msg=msg)
    return pulp.PULP_CBC_CMD(msg=msg)


def load_rooms(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    required = ["ROOM ID", "CAPACITY", "EXAM CAPACITY", "CAMPUS_NORM"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"rooms_capacity_campus.csv missing {missing}. Found: {list(df.columns)}")

    out = df.copy()

    if "CAMPUS_CONFLICT" in out.columns:
        out["CAMPUS_CONFLICT"] = out["CAMPUS_CONFLICT"].astype(str).str.upper().str.strip()
        out = out[out["CAMPUS_CONFLICT"] != "TRUE"].copy()

    out["ROOM_ID"] = out["ROOM ID"].astype(str).str.strip()
    out["CAMPUS"] = out["CAMPUS_NORM"].apply(normalize_campus)
    out["CAPACITY"] = pd.to_numeric(out["CAPACITY"], errors="coerce").fillna(0).astype(int)
    out["EXAM_CAPACITY"] = pd.to_numeric(out["EXAM CAPACITY"], errors="coerce").fillna(0).astype(int)

    out = out[(out["CAPACITY"] > 0) & (out["EXAM_CAPACITY"] > 0)].copy()
    return out[["ROOM_ID", "CAMPUS", "CAPACITY", "EXAM_CAPACITY"]]


def load_baseline(path: str) -> pd.DataFrame:
    df = pd.read_csv(path, encoding="utf-8-sig")
    required = ["DATE", "ROOMS_BEFORE"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"rooms_per_day.csv missing {missing}. Found: {list(df.columns)}")

    out = df.copy()
    # robust: ISO first, else dd/mm/yy
    out["DATE"] = out["DATE"].apply(parse_date_to_iso)

    out["ROOMS_BEFORE"] = pd.to_numeric(out["ROOMS_BEFORE"], errors="coerce").fillna(0).astype(int)
    return out[["DATE", "ROOMS_BEFORE"]]


EXAM_REQUIRED_COLS = ["F_MAMH", "NGAYTHI", "GIOTHI_BD", "COSO", "F_SOLUONG", "KEY_CA"]


def load_exam_one_day(path: str) -> Optional[pd.DataFrame]:
    """
    Return None if file is not an exam-day file (wrong schema), e.g. _index.csv
    """
    df = pd.read_csv(path, encoding="utf-8-sig")

    missing = [c for c in EXAM_REQUIRED_COLS if c not in df.columns]
    if missing:
        # Not an exam file -> skip
        return None

    out = df.copy()
    out["COURSE_ID"] = out["F_MAMH"].astype(str).str.strip()
    out["TIME"] = out["GIOTHI_BD"].astype(str).str.strip()
    out["CAMPUS"] = out["COSO"].apply(normalize_campus)
    out["GROUP_SIZE"] = pd.to_numeric(out["F_SOLUONG"], errors="coerce").fillna(0).astype(int)
    out["DATE_ONLY"] = out["NGAYTHI"].apply(parse_date_to_iso)
    out["SESSION_KEY"] = out["KEY_CA"].astype(str).str.strip()

    out = out.reset_index(drop=True)
    out["GROUP_ID"] = out.index.astype(str)

    out = out[out["GROUP_SIZE"] > 0].copy()

    return out[["GROUP_ID", "COURSE_ID", "GROUP_SIZE", "DATE_ONLY", "TIME", "CAMPUS", "SESSION_KEY"]]


# =========================================================
# ILP per session (Case 2) + runtime
# =========================================================
def solve_one_session_case2(
    groups: pd.DataFrame,
    rooms: pd.DataFrame,
    time_limit_sec: Optional[int] = None,
) -> Tuple[bool, pd.DataFrame, Dict[str, object]]:
    t0 = time.perf_counter()

    I = groups["GROUP_ID"].tolist()
    J = rooms["ROOM_ID"].tolist()

    s = dict(zip(groups["GROUP_ID"], groups["GROUP_SIZE"]))
    cap = dict(zip(rooms["ROOM_ID"], rooms["CAPACITY"]))
    examcap = dict(zip(rooms["ROOM_ID"], rooms["EXAM_CAPACITY"]))

    feasible = [(i, j) for i in I for j in J if s[i] <= cap[j] and s[i] <= examcap[j]]

    feasible_count = {i: 0 for i in I}
    for i, j in feasible:
        feasible_count[i] += 1
    bad = [i for i in I if feasible_count[i] == 0]
    if bad:
        return False, pd.DataFrame(), {
            "status": "Infeasible",
            "runtime_sec": time.perf_counter() - t0,
            "reason": f"{len(bad)} groups do not fit any room (cap/examcap)."
        }

    prob = pulp.LpProblem("Case2_Assign_From_Scratch", pulp.LpMinimize)
    x = pulp.LpVariable.dicts("x", feasible, 0, 1, cat=pulp.LpBinary)
    y = pulp.LpVariable.dicts("y", J, 0, 1, cat=pulp.LpBinary)
    prob += pulp.lpSum(y[j] for j in J)

    for i in I:
        prob += pulp.lpSum(x[(i, j)] for j in J if (i, j) in x) == 1

    for j in J:
        prob += pulp.lpSum(s[i] * x[(i, j)] for i in I if (i, j) in x) <= cap[j] * y[j]

    for (i, j) in feasible:
        prob += x[(i, j)] <= y[j]

    # no 2 groups of same course in same room
    course_to_groups = groups.groupby("COURSE_ID")["GROUP_ID"].apply(list).to_dict()
    for j in J:
        for _, ids in course_to_groups.items():
            terms = [x[(i, j)] for i in ids if (i, j) in x]
            if terms:
                prob += pulp.lpSum(terms) <= 1

    solver = get_cbc_solver(msg=True)
    if time_limit_sec is not None:
        solver.timeLimit = int(time_limit_sec)

    status = prob.solve(solver)
    status_name = pulp.LpStatus.get(status, str(status))
    runtime_sec = time.perf_counter() - t0

    if status_name not in ("Optimal", "Feasible"):
        return False, pd.DataFrame(), {
            "status": status_name,
            "runtime_sec": runtime_sec,
            "reason": f"Solver status = {status_name}"
        }

    alloc = []
    for i in I:
        assigned = None
        for j in J:
            if (i, j) in x and pulp.value(x[(i, j)]) is not None and pulp.value(x[(i, j)]) > 0.5:
                assigned = j
                break
        if assigned is None:
            return False, pd.DataFrame(), {
                "status": status_name,
                "runtime_sec": runtime_sec,
                "reason": "Solution extraction failed."
            }
        alloc.append({"GROUP_ID": i, "ROOM_ID": assigned})

    return True, pd.DataFrame(alloc), {"status": status_name, "runtime_sec": runtime_sec}


def rooms_used_per_day(alloc: pd.DataFrame) -> pd.DataFrame:
    if alloc.empty:
        return pd.DataFrame(columns=["DATE_ONLY", "CS1", "CS2", "TOTAL_ROOM_SLOTS_USED"])

    used = (
        alloc[["DATE_ONLY", "TIME", "CAMPUS", "ROOM_ID"]]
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
    return pivot.sort_values("DATE_ONLY")


# =========================================================
# Main
# =========================================================
def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    day_out_dir = os.path.join(OUT_DIR, "by_day")
    os.makedirs(day_out_dir, exist_ok=True)

    rooms_all = load_rooms(ROOMS_FILE)
    baseline = load_baseline(BASELINE_FILE)

    # Skip _index.csv and anything not *.csv exam schema
    day_files = sorted(
        f for f in glob.glob(os.path.join(EXAM_DIR, "*.csv"))
        if os.path.basename(f).lower() != "_index.csv"
    )
    if not day_files:
        raise ValueError(f"No usable exam CSV found in folder: {EXAM_DIR}")

    infeasible_rows: List[Dict[str, object]] = []
    alloc_all_days: List[pd.DataFrame] = []

    for f in day_files:
        day_exam = load_exam_one_day(f)
        if day_exam is None:
            print(f"Skip non-exam file: {os.path.basename(f)}")
            continue
        if day_exam.empty:
            continue

        day_label = str(day_exam["DATE_ONLY"].iloc[0])

        alloc_rows: List[pd.DataFrame] = []

        for (session_key, campus), g in day_exam.groupby(["SESSION_KEY", "CAMPUS"]):
            rooms = rooms_all[rooms_all["CAMPUS"] == campus].copy()
            if rooms.empty:
                infeasible_rows.append({
                    "DATE_ONLY": day_label,
                    "SESSION_KEY": str(session_key),
                    "CAMPUS": campus,
                    "SOLVER_STATUS": "NoRooms",
                    "RUNTIME_SEC": 0.0,
                    "reason": "No rooms available for this campus",
                })
                continue

            ok, alloc_df, info = solve_one_session_case2(
                groups=g[["GROUP_ID", "COURSE_ID", "GROUP_SIZE"]],
                rooms=rooms,
                time_limit_sec=TIME_LIMIT_SEC
            )

            if not ok:
                infeasible_rows.append({
                    "DATE_ONLY": day_label,
                    "SESSION_KEY": str(session_key),
                    "CAMPUS": campus,
                    "SOLVER_STATUS": str(info.get("status", "Unknown")),
                    "RUNTIME_SEC": float(info.get("runtime_sec", 0.0)),
                    "reason": str(info.get("reason", "infeasible")),
                })
                continue

            meta = g[["GROUP_ID", "DATE_ONLY", "TIME", "CAMPUS", "SESSION_KEY", "COURSE_ID", "GROUP_SIZE"]].copy()
            alloc_df = alloc_df.merge(meta, on="GROUP_ID", how="left")
            alloc_df = alloc_df.merge(
                rooms[["ROOM_ID", "CAPACITY", "EXAM_CAPACITY"]],
                on="ROOM_ID",
                how="left"
            )
            alloc_df["SOLVER_STATUS"] = str(info.get("status", ""))
            alloc_df["RUNTIME_SEC"] = float(info.get("runtime_sec", 0.0))

            alloc_rows.append(alloc_df)

        day_alloc = pd.concat(alloc_rows, ignore_index=True) if alloc_rows else pd.DataFrame()
        if not day_alloc.empty:
            day_alloc = day_alloc.sort_values(["DATE_ONLY", "TIME", "CAMPUS", "SESSION_KEY", "ROOM_ID", "COURSE_ID", "GROUP_ID"])

        out_day_file = os.path.join(day_out_dir, f"allocation_case2_ilp_{day_label}.csv")
        day_alloc.to_csv(out_day_file, index=False, encoding="utf-8-sig")
        print(f"[{day_label}] Saved: {out_day_file} (rows={len(day_alloc)})")

        if not day_alloc.empty:
            alloc_all_days.append(day_alloc)

    alloc_all = pd.concat(alloc_all_days, ignore_index=True) if alloc_all_days else pd.DataFrame()
    if not alloc_all.empty:
        alloc_all = alloc_all.sort_values(["DATE_ONLY", "TIME", "CAMPUS", "SESSION_KEY", "ROOM_ID", "COURSE_ID", "GROUP_ID"])
    alloc_all.to_csv(OUT_ALLOC_ALL, index=False, encoding="utf-8-sig")
    print(f"Saved: {OUT_ALLOC_ALL} (rows={len(alloc_all)})")

    after = rooms_used_per_day(alloc_all)
    after.to_csv(OUT_ROOMS_DAY, index=False, encoding="utf-8-sig")
    print(f"Saved: {OUT_ROOMS_DAY}")

    after2 = after.rename(columns={"DATE_ONLY": "DATE", "TOTAL_ROOM_SLOTS_USED": "ROOMS_AFTER"})
    merged = baseline.merge(after2[["DATE", "ROOMS_AFTER", "CS1", "CS2"]], on="DATE", how="left")
    merged["ROOMS_AFTER"] = merged["ROOMS_AFTER"].fillna(0).astype(int)
    merged["ROOMS_SAVED"] = merged["ROOMS_BEFORE"] - merged["ROOMS_AFTER"]
    merged["PCT_AFTER_%"] = (merged["ROOMS_AFTER"] / merged["ROOMS_BEFORE"] * 100).round(2)
    merged = merged.sort_values("DATE")
    merged.to_csv(OUT_BEFORE_AFTER, index=False, encoding="utf-8-sig")
    print(f"Saved: {OUT_BEFORE_AFTER}")

    if infeasible_rows:
        inf = pd.DataFrame(infeasible_rows).sort_values(["DATE_ONLY", "SESSION_KEY", "CAMPUS"])
        inf.to_csv(OUT_INFEASIBLE, index=False, encoding="utf-8-sig")
        print(f"Saved: {OUT_INFEASIBLE} (count={len(infeasible_rows)})")
    else:
        print("All sessions solved (no infeasible sessions).")

    print("Done.")


if __name__ == "__main__":
    main()
