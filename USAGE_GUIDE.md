# IntelliTier — Detailed Beginner's Usage Guide

Welcome to **IntelliTier** (*Intelligent Cloud Storage Tier Predictor Using Machine Learning*)!  
This guide is written for someone brand new to the project and walks you through **what the system does**, **how to run it**, **how to use every page in the web app**, and **how to troubleshoot common issues**.

---

## 1. What Does IntelliTier Do?

In cloud storage (like Google Cloud Storage, AWS S3, or Azure Blob Storage), keeping rarely used files in high-speed **HOT** storage wastes money, while moving critical files into deep **ARCHIVE** storage causes slow retrieval and high egress fees.

IntelliTier solves this using three layers working together:
1. **Machine Learning Layer (Authoritative for Trace Files):** An **XGBoost** classifier trained on 13,565 real file records (37 features each from the Google Thesios storage trace) predicts whether a file belongs in **HOT**, **COOL**, or **ARCHIVE** based on observed I/O behavior.
2. **Personalized Policy Engine (For New / Local Files):** New files on your computer do not have historical cloud trace logs. IntelliTier scores your stated **File Importance** and **Expected Usage Frequency**—with a built-in safety safeguard so `VERY IMPORTANT` files are never demoted below `COOL`.
3. **Generative AI Layer (Advisory Explainer Only):** Uses Google Gemini (when configured) or a grounded offline knowledge engine to explain *why* a tier was chosen, compare signals, and highlight trade-offs. **AI never overrides ML or policy decisions.**

### Storage Tiers at a Glance
| Tier | Best For | Access Speed | Storage Cost | Retrieval Cost |
| :--- | :--- | :--- | :--- | :--- |
| **HOT** | Frequently accessed, active workloads | Sub-millisecond / fastest | Highest ($/GB) | None / lowest |
| **COOL** | Infrequently accessed backups, intermittent pipelines | Fast | Moderate | Nominal per-GB fee |
| **ARCHIVE** | Long-term preservation, dormant data | Slower / cold retrieval | Lowest (up to 80–90% savings) | Highest retrieval fee |

---

## 2. Prerequisites & First-Time Setup

### Required Software
- **Python 3.10+**
- **Node.js `^20.19.0` or `>=22.12.0`** *(Note: Vite 8 / Rolldown will fail on Node `<20.19.0` such as `20.18.0`)*

### Optional: Configure Environment Variables
1. **Backend (`.env` in `StorageTier-AI/`):**  
   Copy `.env.example` to `.env` if you want live Google Gemini explanations:
   ```env
   AI_API_KEY=your_gemini_api_key_here
   GEMINI_API_KEY=your_gemini_api_key_here
   HOST=127.0.0.1
   PORT=8000
   ENVIRONMENT=development
   CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
   ```
   > **Note:** If you skip `.env` or omit the API key, the app still works completely—the AI Assistant automatically uses its built-in grounded local fallback.

2. **Frontend (`frontend/.env`):**  
   Only needed if your backend runs on a non-default URL (default is `VITE_API_BASE_URL=http://127.0.0.1:8000`).

### Install Dependencies (First Time Only)
From `StorageTier-AI/`:
```powershell
# 1. Install backend Python packages
pip install -r backend/requirements.txt

# 2. Install frontend Node packages
cd frontend
npm install
```

---

## 3. Starting and Stopping the Application

You need **two terminals** running at the same time (one for the FastAPI backend, one for the React/Vite frontend):

### Terminal 1 — Start the Backend (FastAPI)
From `StorageTier-AI/`:
```powershell
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```
- Backend API: `http://127.0.0.1:8000`
- Interactive Swagger API Docs: `http://127.0.0.1:8000/docs`

### Terminal 2 — Start the Frontend (React + Vite)
From `StorageTier-AI/frontend/`:
```powershell
npm run dev
```
- Web Application: `http://localhost:5173/`

### Verify Everything Is Connected
Open `http://localhost:5173/` in your browser and look at the **bottom-left card in the Sidebar**. It pings `/api/health` and displays the live backend connection status and active model name.

---

## 4. Step-by-Step Guide to Every Page

### 1. Dashboard (`/dashboard`)
Your high-level overview of the entire trace dataset:
- **Summary KPI Cards:** Total trace files (`13,565`), total I/O volume, average cache hit ratio, and dataset health metrics.
- **Storage Tier Distribution:** Donut/bar breakdown of **HOT**, **COOL**, and **ARCHIVE** counts and percentages.
- **Application & Access Pattern Charts:** Top active applications and I/O intensity zones across the trace.

---

### 2. Dataset Explorer (`/dataset`)
Best place to understand the data behind the predictions:
- **Provenance & Scope:** Explains the Google Thesios distributed storage trace, temporal boundaries, and research limitations (e.g., pseudo-labels derived via a Composite Storage Activity Index rather than vendor billing logs).
- **37-Feature Dictionary:** View how raw I/O events were aggregated into temporal, frequency, cache, and workload features.

---

### 3. File Explorer (`/files`)
Browse and inspect individual trace files:
1. Use the **Search box** to look up a file by its SHA-256 hash/filename.
2. Use the **Tier Filter** (`ALL`, `HOT`, `COOL`, `ARCHIVE`) to filter records.
3. Navigate pages with **server-side pagination**.
4. **Click any file row** to open the **File Detail Modal** and inspect all 37 engineered features (read/write counts, total I/O bytes, cache hit ratio, access recency windows, etc.).

---

### 4. Prediction (`/prediction`) — *Core Interactive Feature*
This page has **two distinct modes** depending on whether you are testing a historical cloud trace file or a brand-new file from your PC:

#### Mode 1: Dataset File (ML Behavioral Prediction)
Use this when you want to test the trained **XGBoost model** on a file from the trace:
1. Select **Dataset File** mode.
2. Pick or search for a file from the dataset.
3. Click **Predict Storage Tier** to run live inference via `POST /api/predict`.
4. View:
   - **Predicted Tier** (`HOT`, `COOL`, or `ARCHIVE`) and **probability/confidence bars** for all three classes.
   - *(Optional)* Compare the ML behavioral prediction against stated user preferences (**Signals Agreement Comparison**).
   - *(Optional)* Click **Explain with AI** to get an advisory explanation grounded in that file's actual telemetry features.

#### Mode 2: Local File Upload (Personalized Policy Recommendation)
Use this when you have a **new file on your computer** with no historical trace data:
1. Select **Upload Local File** mode.
2. Drop or choose any local file (document, image, archive, etc.).
   - Your browser computes its **SHA-256 hash**, file size, and MIME type **locally** (the file is not uploaded to external cloud storage, and the hash itself does not influence the tier).
3. Answer the two questionnaire fields:
   - **Importance:** `VERY IMPORTANT`, `IMPORTANT`, `MODERATELY USEFUL`, `LESS IMPORTANT`, or `LEAST IMPORTANT` (scored 5 down to 1).
   - **Expected Usage:** `VERY FREQUENTLY`, `FREQUENTLY`, `OCCASIONALLY`, `RARELY`, or `ALMOST NEVER` (scored 5 down to 1).
4. Submit to get your recommendation via `POST /api/recommendation/personalized`:
   - Priority Score = `(Importance Score + Usage Score) / 2`
   - `4.0 – 5.0` → **HOT**
   - `3.0 – 3.99` → **COOL**
   - `1.0 – 2.99` → **ARCHIVE**
   - **Safety Safeguard:** If Importance is `VERY IMPORTANT`, the minimum tier is locked to **COOL** (never demoted to `ARCHIVE`, even if usage is `RARELY` or `ALMOST NEVER`).
5. *(Optional)* Click **Explain Recommendation** (`POST /api/ai/explain-recommendation`) for an AI summary of why that tier fits your preferences.

---

### 5. ML Performance (`/models`)
Inspect how the machine learning models were evaluated:
- **Champion Model (XGBoost):** Test accuracy (**97.83%**), 5-fold cross-validation metrics, and per-tier precision/recall/F1.
- **Multi-Model Benchmark:** Compare Decision Tree, Random Forest, and XGBoost.
- **Feature Importance:** Inspect both XGBoost gain importance and permutation importance to see which of the 37 features drive tier decisions most strongly (e.g., recent access counts, I/O volume, cache behavior).

---

### 6. AI Assistant (`/ai-assistant`)
An interactive project-aware assistant (`POST /api/ai/chat`) where you can ask questions such as:
- *"Why does cache hit ratio matter for storage tiering?"*
- *"How are HOT, COOL, and ARCHIVE labels calculated?"*
- *"What are the top features driving XGBoost predictions?"*

It stays strictly grounded in the project's dataset, methodology, and model artifacts.

---

### 7. Optimization (`/optimization`)
Find potential cloud cost savings (`GET /api/optimization/candidates`):
- Surfaces files that appear misallocated (for example, files currently classified or behaving near **HOT** boundaries despite long inactivity gaps or low recent access counts).
- Lets you request an **advisory AI explanation** (`POST /api/ai/explain-optimization`) detailing migration benefits vs. retrieval-fee risks before moving a file.

---

### 8. How It Works (`/how-it-works`)
An interactive visual walkthrough of the full pipeline—from raw Google Thesios I/O event traces, to 37-feature aggregation, Composite Storage Activity Index ($S_i$) labeling, XGBoost training, and the dual ML + Personalized + Advisory AI architecture.

---

## 5. Useful Developer Commands & API Reference

### Test Suites
From `StorageTier-AI/`, you can run the included test scripts to verify backend endpoints and recommendation logic:
```powershell
python backend/test_backend.py
python test_personalized_recommendation.py
python test_prediction_redesign.py
python test_step3.py
python test_step4.py
python test_step5.py
```

### Key Backend Endpoints (Explore interactively at `http://127.0.0.1:8000/docs`)
| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Verifies backend status & loaded ML model |
| `GET` | `/api/dashboard/summary` | Aggregate dataset KPIs |
| `GET` | `/api/dashboard/tier-distribution` | Tier counts, top apps, access patterns |
| `GET` | `/api/files` | Paginated, searchable, filterable file list |
| `GET` | `/api/files/{filename}` | Full 37-feature record for a single file |
| `POST` | `/api/predict` | Live XGBoost prediction |
| `POST` | `/api/recommendation/personalized` | Rule-based personalized tier + safeguard |
| `GET` | `/api/models/performance` | Model evaluation & cross-validation stats |
| `GET` | `/api/models/feature-importance` | Gain & permutation feature rankings |
| `GET` | `/api/optimization/candidates` | Tier demotion / cost-saving candidates |
| `POST` | `/api/ai/chat` | Project-aware AI assistant |

---

## 6. Troubleshooting

- **Frontend fails with `Cannot find module '@rolldown/binding-win32-x64-msvc'` or `EBADENGINE`:**  
  Vite 8 requires **Node.js `^20.19.0` or `>=22.12.0`**. Switch to Node 22 (e.g., via `fnm use 22`) and run `npm install` (or `npm install @rolldown/binding-win32-x64-msvc --no-save`) inside `frontend/`.
- **Sidebar shows Backend Offline:**  
  Make sure `uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload` is running from `StorageTier-AI/` (not inside `backend/` or `frontend/`) so Python resolves `backend.main` and `models/` paths properly.
- **AI Assistant works without an API key?**  
  Yes! Without `GEMINI_API_KEY` in `.env`, the backend automatically uses its grounded offline explanation engine. Adding a valid Gemini API key in `.env` enables live LLM phrasing while keeping all tier decisions deterministic/ML-driven.
