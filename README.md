# Examination Room Usage Optimization with ILP

This repository contains two Integer Linear Programming (ILP) experiments for reducing the number of examination room-slots used in a Vietnamese university exam schedule.

The optimization is solved independently for each exam day, session, and campus. Each exam group is assigned to exactly one room while respecting room capacity, exam capacity, campus, and same-course conflict constraints. The objective is to minimize the number of rooms opened for each session.

## Project Overview

The project compares two room assignment scenarios:

| Folder | Scenario | Description |
| --- | --- | --- |
| `ILP1/` | Case 1: reuse existing rooms | Reassigns groups only within the rooms that were already used in the original schedule for the same session and campus. This is a conservative room-merging approach. |
| `ILP2/` | Case 2: assign from all campus rooms | Reassigns groups from scratch using all valid rooms available on the same campus. This gives the solver more flexibility and can reduce room usage further. |

Both cases use the same core ILP structure and the CBC solver through PuLP.

## Optimization Model

For each session and campus:

- `x[i, j] = 1` if exam group `i` is assigned to room `j`
- `y[j] = 1` if room `j` is used

Objective:

```text
minimize sum(y[j])
```

Main constraints:

- Each exam group must be assigned to exactly one feasible room.
- A group can only be assigned to a room if its size fits both `CAPACITY` and `EXAM CAPACITY`.
- The total number of students assigned to a room cannot exceed the room capacity.
- No two groups from the same course can be placed in the same room.
- Rooms are selected only from the matching campus.
- Case 1 restricts candidate rooms to the original rooms already used in that session.
- Case 2 allows candidate rooms from all available rooms in the same campus.

## Repository Structure

```text
.
|-- Data/
|   `-- exam_data.csv
|-- ILP1/
|   |-- ILP1.py
|   |-- ilp1_analysis.py
|   |-- split_exam_by_day.py
|   |-- exam_data.csv
|   |-- rooms_capacity_campus.csv
|   |-- rooms_per_day.csv
|   |-- exam_by_day/
|   `-- out_case1_ilp/
|-- ILP2/
|   |-- ILP2.py
|   |-- ilp2_analysis.py
|   |-- split_exam_by_day.py
|   |-- exam_data.csv
|   |-- rooms_capacity_campus.csv
|   |-- rooms_per_day.csv
|   |-- exam_by_day/
|   `-- out_case2_ilp/
`-- README.md
```

## Input Data

The main exam dataset is expected to contain columns such as:

| Column | Meaning |
| --- | --- |
| `F_MAMH` | Course ID |
| `F_TENPHMOI` | Original room ID |
| `NGAYTHI` | Exam date |
| `GIOTHI_BD` | Start time |
| `COSO` | Campus |
| `F_SOLUONG` | Number of students in the group |
| `SUC_THI` | Exam capacity fallback |
| `SUC_CHUA` | Physical capacity fallback |
| `KEY_CA` | Session key |

Room capacity data is stored in `rooms_capacity_campus.csv` and should include:

| Column | Meaning |
| --- | --- |
| `ROOM ID` | Room identifier |
| `CAPACITY` | Physical room capacity |
| `EXAM CAPACITY` | Exam seating capacity |
| `CAMPUS_NORM` | Normalized campus label |
| `CAMPUS_CONFLICT` | Optional flag for rooms that should be excluded |

The baseline comparison file `rooms_per_day.csv` contains:

| Column | Meaning |
| --- | --- |
| `DATE` | Exam date |
| `ROOMS_BEFORE` | Number of room-slots used before optimization |

## Requirements

Install the Python dependencies:

```bash
pip install pandas pulp
```

PuLP normally ships with CBC support. If CBC is installed separately, you can point the scripts to it with:

```bash
set CBC_PATH=C:\path\to\cbc.exe
```

On macOS or Linux:

```bash
export CBC_PATH=/path/to/cbc
```

## How to Run

Run each case from inside its own folder because the scripts use relative paths.

### Case 1

```bash
cd ILP1
python split_exam_by_day.py
python ILP1.py
python ilp1_analysis.py
```

### Case 2

```bash
cd ILP2
python split_exam_by_day.py
python ILP2.py
python ilp2_analysis.py
```

## Output Files

Each case writes daily and aggregate allocation results.

Important outputs:

| File | Description |
| --- | --- |
| `exam_by_day/exam_YYYY-MM-DD.csv` | Daily exam input after splitting the full dataset |
| `out_case*_ilp/by_day/allocation_case*_ilp_YYYY-MM-DD.csv` | Optimized room assignments for one day |
| `out_case*_ilp/allocation_case*_ilp_all.csv` | Combined optimized assignments for all days |
| `out_case*_ilp/rooms_used_per_day_case*_ilp.csv` | Room-slots used after optimization |
| `rooms_used_per_day_before_after_case*_ilp.csv` | Baseline vs optimized room usage |
| `case*_ilp_summary_by_day.csv` | Daily summary with runtime and timeout indicators |
| `timeouts_by_session.csv` | Sessions that reached the timeout threshold |

## Current Results

The included outputs cover 19 exam days.

| Case | Rooms before | Rooms after | Rooms saved | Reduction | Timeout sessions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Case 1 | 3,392 | 1,663 | 1,729 | 50.97% | 8 |
| Case 2 | 3,392 | 1,642 | 1,750 | 51.59% | 7 |

Case 2 achieves a slightly larger reduction because it can select from all valid rooms on the same campus instead of being limited to the rooms used in the original schedule.

## Notes

- Dates are normalized to ISO format `YYYY-MM-DD`.
- Campus labels are normalized to `CS1` and `CS2`.
- Each session has a solver time limit of 15 minutes.
- Infeasible sessions, if any, are written to `infeasible_sessions_case*_ilp.csv`.
- The reported room count is based on room-slots: a room used in different time sessions on the same day is counted once per session.
