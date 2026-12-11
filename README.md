# Northeast weather report

Fetches hourly forecasts, barometric pressure, and coastal conditions from the NOAA National Weather Service API for representative U.S. locations and writes a structured weather report.

## Run locally

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python src/main.py
```

The report is written to `output/northeast-report.json` as one top-level `report`
string containing the Hazards, Resort Conditions, and Sources sections. It is
generated from NOAA-derived rain, snowfall, and hourly forecast data by the Gemini
API through Vertex AI, with explicit attention to Killington, Stowe, Sugarbush,
Jay Peak, Stratton, and Mount Snow.

For local Gemini generation, authenticate with Application Default Credentials and set:

```powershell
$env:GOOGLE_CLOUD_PROJECT = "your-project-id"
$env:GOOGLE_CLOUD_LOCATION = "global"
gcloud auth application-default login
```

Without credentials, the pipeline still runs and writes a transparent fallback
briefing instead of fabricating weather commentary.

When `REPORT_BUCKET` is set, the job uploads `northeast-report.json` to that
Cloud Storage bucket. The runtime service account needs
`roles/storage.objectCreator` on the bucket.
