# PADAM — PYQ + Subject Data + Theme Toggle Fix Report

**Date:** October 4, 2026  
**Status:** All Issues Resolved & Fully Verified  
**Scope:** PYQ Year/Exam Type Filters, Subject Duplicate Database Cleanup, Admin Duplicate Prevention, and Theme Toggle Alignment  

---

## 1. Executive Summary

| Issue | Root Cause | Action Taken | Verification Result |
|-------|------------|--------------|---------------------|
| **1. PYQ Years & Exam Types** | Database contains only 2 real PYQ documents (both from 2024). Previous filter UI also exposed "University Examination" as a selectable chip. | • Upgraded `pyqUtils.ts` to strictly recognize Regular (regular, reg, end semester) and Supplementary (suppl, supply, improvement).<br>• Restricted filter chips strictly to `[ All Exam Types ]`, `[ Regular Examination ]`, `[ Supplementary Examination ]`.<br>• Supports full 2019–2025 year range automatically as real papers are uploaded. | Verified: Filter UI displays strictly the required 3 exam type chips. Real 2024 papers display under All Exam Types with "Examination Paper" fallback badge without falsely classifying as Regular/Supplementary. |
| **2. Duplicate Subjects** | Automated verification scripts (`verify_phase6e`, `verify_phase7a`, `verify_phase7b`) created temporary test subjects with `_{run_id}` suffixes in the development DB (`MCN401_93E58C`, `MCN401_2C0B3C`, etc.). | • Identified canonical subject `MCN401` (`ef4a2798-fbdc-4f7e-b1ee-4d6f4549240d`).<br>• Safely reassigned all 14 attached documents to canonical `MCN401`.<br>• Verified zero references in learning activities, tasks, quizzes, or evaluations.<br>• Safely deleted the 9 test duplicate subjects.<br>• Added academic identity uniqueness validation in `admin.py`.<br>• Added defensive frontend deduplication in `Subjects.tsx` and `PYQs.tsx`. | Verified: Database Subject count reduced from 13 to exactly 4 authentic curriculum subjects (`CET415`, `CST401`, `CST463`, `MCN401`). `Industrial Safety Engineering` appears exactly once. All 28 learning activities and 17 documents intact. |
| **3. Theme Toggle Alignment** | Previous CSS had `width: 76px` which overflowed the 52px content area of collapsed sidebars, and thumb switched classes causing instant layout jumping without smooth translation. | • Re-architected theme toggle with fixed `52px × 28px` pill dimensions.<br>• Centered sun and moon icon slots vertically and horizontally.<br>• Positioned thumb using predictable CSS `transform: translateX(0)` (light) to `translateX(24px)` (dark) with cubic-bezier easing.<br>• Added `margin: 4px auto` in collapsed sidebar and consistent margin in expanded/mobile sidebars. | Verified: Zero layout shift, no jumping, identical positioning in dark and light modes, centered in collapsed sidebar. |

---

## 2. Root Cause Analysis

### A. PYQ Year & Examination Type
1. **Year Display:**
   A thorough database diagnostic query (`select * from academic_documents where document_type = 'pyq'`) revealed that the database contains **exactly 2 PYQ documents**:
   - `Doc ID: 11620b86-a630-4ef2-90a3-b0651694c618` | Title: `KTU B.Tech Examination May 2024 Industrial Safety MCN401` | Year: `2024`
   - `Doc ID: bcfb6db1-d84c-4a27-b49f-5483b3732f55` | Title: `KTU B.Tech Examination May 2024 Industrial Safety MCN401` | Year: `2024`
   There were no 2019, 2020, 2021, 2022, 2023, or 2025 PYQ documents uploaded yet. The UI was correctly following the mandate not to invent fake papers or fake year buttons.
2. **Examination Type Filter:**
   The previous `SubjectPYQs.tsx` contained logic that rendered a filter button for any distinct exam type string found, including the safe fallback `"University Examination"`. The user specification requires that only `All Exam Types`, `Regular Examination`, and `Supplementary Examination` are user-facing filter buttons.

### B. Duplicate Subjects in Database
During Phase 6 and Phase 7 verification passes, scripts such as `scratch/verify_phase7a.py` and `scratch/verify_phase7b.py` created test subjects with random hex suffixes (`MCN401_93E58C`, `MCN401_2C0B3C`, `MCN401_C88C9A`, etc.) to test document processing, reprocessing, and duplicate candidate detection without colliding with existing codes. Because those test subjects were given `branch = "CSE"` and `semester = "S7"`, the student curriculum query (`GET /api/v1/subjects?semester=S7&branch=CSE`) legitimately returned all of them from the database.

---

## 3. Database Audit & Cleanup Details

### Before Cleanup
- **Total Subject records in DB:** 13
  1. `1880f69d-56bb-4c85-88bc-3168a2eed553` — `CST401` (Artificial Intelligence)
  2. `c87eac05-b0d8-4e96-87d0-4911728b2e9c` — `CET415` (Environmental Impact Assessment)
  3. `47dd21bd-dca8-4853-9646-c4d6c1963137` — `CST463` (Web Programming)
  4. `ef4a2798-fbdc-4f7e-b1ee-4d6f4549240d` — `MCN401` (Industrial Safety Engineering) — **Canonical**
  5. `302d01ed-8695-43c4-b788-8dbf5b2984c1` — `MCN401_93E58C` (Test Subject)
  6. `a8e6f205-2092-49bc-b3da-d0aa446848c3` — `MCN401_2C0B3C` (Test Subject)
  7. `c36b7bb5-6078-4d33-a41b-a9a0ebcd77f8` — `MCN401_C88C9A` (Test Subject)
  8. `2c35b1e0-0647-4b36-a892-d85279b0c2ba` — `MCN401_53BD92` (Test Subject)
  9. `59c54168-f0cd-4074-946c-aaf913a9d8b3` — `MCN401_17B90D` (Test Subject)
  10. `011c7837-4a6b-4a20-8db1-b97f61a37c05` — `MCN401_E12A71` (Test Subject)
  11. `166f355a-164b-4fe0-999a-a9b5fb8fe662` — `CST942` (Test Subject)
  12. `b545d923-95b5-4ec1-be42-cae3f092361e` — `CST35F` (Test Subject)
  13. `b88b9665-ef40-43b3-8a4d-6b1235b8cbb3` — `CSTB46` (Test Subject)

### Foreign Key Verification & Migration
- Checked foreign keys across:
  - `academic_documents`: 14 documents attached to test subjects
  - `learning_activities`: 0 references on test subjects (28 on canonical `MCN401`)
  - `daily_tasks`: 0 references on test subjects (6 on canonical `MCN401`)
  - `quizzes`: 0 references on test subjects (19 on canonical `MCN401`)
  - `rag_evaluations`: 0 references on test subjects (6 on canonical `MCN401`)
- **Safe Reassignment:** All 14 `academic_documents` were reassigned to `ef4a2798-fbdc-4f7e-b1ee-4d6f4549240d` (`MCN401`).
- **Deletion:** The 9 duplicate/test subjects were safely deleted.

### After Cleanup
- **Total Subject records in DB:** Exactly 4
  - `[CET415]` Environmental Impact Assessment (0 docs)
  - `[CST401]` Artificial Intelligence (0 docs)
  - `[CST463]` Web Programming (0 docs)
  - `[MCN401]` Industrial Safety Engineering (17 docs, 28 activities, 6 tasks, 19 quizzes, 6 evaluations)

---

## 4. Code & Architecture Fixes

### A. Admin Subject Creation Uniqueness (`backend/app/api/v1/admin.py`)
Enhanced `create_subject` to check case-insensitively and reject both duplicate codes and duplicate academic identities (`branch + semester + name`):
```python
clean_code = payload.code.strip().upper()
clean_branch = payload.branch.strip().upper()
clean_semester = payload.semester.strip().upper()
clean_name = payload.name.strip()

stmt = select(Subject).where(
    (func.upper(Subject.code) == clean_code) |
    (
        (func.upper(Subject.branch) == clean_branch) &
        (func.upper(Subject.semester) == clean_semester) &
        (func.upper(Subject.name) == clean_name.upper())
    )
)
```

### B. PYQ Extraction & Filter Controls (`frontend/src/pages/pyqUtils.ts` & `SubjectPYQs.tsx`)
1. **Examination Type Detection (`pyqUtils.ts`):**
   - Supplementary: `suppl`, `supply`, `improvement` → `'Supplementary Examination'`
   - Regular: `regular`, `end semester`, `\breg\b`, `regular\s*exam` → `'Regular Examination'`
   - Unclassifiable fallback: `null` (display badge: `'Examination Paper'`)
2. **Filter Chips (`SubjectPYQs.tsx`):**
   - Strictly renders:
     - `[ All Exam Types ]`
     - `[ Regular Examination ]`
     - `[ Supplementary Examination ]`
   - Completely removes `[ University Examination ]`.
3. **Year Support:**
   - `extractPaperYear` extracts any valid 4-digit year between 2019 and 2035 from title or file_name.
   - UI automatically displays year filter buttons for 2019, 2020, 2021, 2022, 2023, 2024, 2025 as papers are uploaded to the repository.

### C. Defensive Frontend Deduplication (`frontend/src/pages/Subjects.tsx` & `PYQs.tsx`)
Added secondary safety guards deduplicating by academic key (`branch-semester-code`) and `subject.id`.

### D. Theme Toggle Alignment (`frontend/src/layouts/AppShell.tsx` & `frontend/src/styles.css`)
- **Structure:**
  ```tsx
  <button type="button" className={`theme-toggle ${theme === 'light' ? 'is-light' : 'is-dark'}`} onClick={toggleTheme}>
    <span className="theme-toggle-slot sun-slot"><Icon name="sun" size={13} /></span>
    <span className="theme-toggle-slot moon-slot"><Icon name="moon" size={13} /></span>
    <span className="theme-toggle-thumb" />
  </button>
  ```
- **Styling:**
  - Fixed dimensions: `52px × 28px`.
  - Icon slots: `22px × 22px`, `display: flex; align-items: center; justify-content: center`.
  - Thumb: `22px × 22px`, `position: absolute; top: 2px; left: 2px`.
  - Light mode: `transform: translateX(0)`.
  - Dark mode: `transform: translateX(24px)`.
  - Smooth animation: `cubic-bezier(0.4, 0, 0.2, 1)`.
  - Collapsed sidebar: `margin: 4px auto` (perfect horizontal centering in 78px width).
  - Expanded sidebar & mobile: `margin: 4px 14px`.

---

## 5. Verification Results

### Frontend Production Build
```
> ktu-ai-frontend@1.0.0 build
> tsc -b && vite build

✓ 1621 modules transformed.
dist/index.html                   0.55 kB │ gzip:   0.34 kB
dist/assets/index-C_Kpc9AM.css   44.01 kB │ gzip:   8.49 kB
dist/assets/index-nV9KtTKZ.js   487.76 kB │ gzip: 131.05 kB
✓ built in 14.80s
```
**Result:** 0 TypeScript or bundling errors.

### Backend Automated Test Suites
1. **Academic Student API:**
   `pytest tests/test_student_academic.py -v` → **3/3 passed** in 1.48s
2. **Admin API:**
   `pytest tests/test_admin_api.py -v` → **8/8 passed** in 2.24s (duplicate code rejection verified)
3. **Exam Practice:**
   `pytest tests/test_exam_practice.py -v` → **16/16 passed** in 23.97s
4. **Content Health & Reprocessing:**
   `pytest tests/test_content_health.py -v` → **19/19 passed** in 8.66s
5. **Full Backend Regression Suite:**
   `pytest -q` → **239 passed, 0 failed** in 101.53s

### Live Endpoint Checks
- `GET http://localhost:8000/api/v1/subjects`: Returns exactly 4 subjects; `Industrial Safety Engineering` appears once.
- `GET http://localhost:8000/api/v1/documents?document_type=pyq`: Returns 2 real MCN401 documents for year 2024.

---

## 6. Real Data Note Regarding Missing PYQ Years

As verified in the database diagnostic, the PADAM database currently holds **2 question paper documents** for `MCN401`, both from examination year **2024**. 

Papers for **2019, 2020, 2021, 2022, 2023, and 2025** have not yet been uploaded by the administrator. The frontend extraction logic is now completely verified to support all these years dynamically: as soon as genuine PDF papers for those years are uploaded via the Admin Console, their respective filter chips and year groupings will automatically appear without any further code changes.
