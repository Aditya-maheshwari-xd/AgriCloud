# AgriCloud – Smart Farming Advisory System

A serverless backend on AWS that tells a farmer two things every day for each field:

1. **Should I irrigate today, and how much?** (soil water balance using FAO-56 crop coefficients)
2. **Is there a risk of fungal disease?** (leaf-wetness hours + the Smith Period rule for late blight)

When action is needed, the farmer gets an alert through Amazon SNS (email/SMS). A daily job exports all advisories to S3 as a CSV report.

## Architecture

```
 Sensor / mobile app
        │  HTTPS (JSON)
        ▼
  API Gateway ──► Lambda: fields.create / fields.get ──► DynamoDB  (Fields)
        │
        └──────► Lambda: readings.submit ──► irrigation + fungal models
                        │                        │
                        │                        ├──► DynamoDB (Readings, keyed by field + time)
                        │                        └──► SNS topic ──► email / SMS alert
                        ▼
                 Lambda: readings.latest (GET advisory)

  EventBridge (06:00 IST daily) ──► Lambda: report.handler ──► S3 (reports/YYYY-MM-DD.csv)

  CloudWatch: logs + X-Ray tracing for every Lambda, error alarm on the readings function
  IAM: each Lambda only gets the table/topic/bucket permissions it actually uses
```

Everything is defined in [`template.yaml`](template.yaml) (AWS SAM).

## API

| Method | Path | What it does |
|---|---|---|
| `POST` | `/fields` | Register a field (crop, growth stage, soil, root depth, latitude) |
| `GET` | `/fields/{fieldId}` | Get a field |
| `POST` | `/fields/{fieldId}/readings` | Submit today's readings, get the advisory back |
| `GET` | `/fields/{fieldId}/advisory` | Latest advisory for a field |

Example reading:

```json
{
  "t_min": 26, "t_max": 36,
  "soil_moisture_pct": 35,
  "rainfall_mm": 0,
  "forecast_rain_mm": 0,
  "hourly": [{"temp_c": 22, "humidity_pct": 95}, "... 24-48 hourly values ..."]
}
```

Example response (trimmed):

```json
{
  "advisory": {
    "irrigation": {"et0_mm": 5.54, "etc_mm": 6.37, "irrigate": true, "water_mm": 33.7,
                   "message": "Irrigate 34 mm today: the root zone will be 80% depleted by tomorrow."},
    "fungal": {"level": "HIGH", "score": 80, "wet_hours": 10, "smith_period": false,
               "advice": "Conditions favour infection. Apply a protective fungicide within 24 hours..."}
  },
  "alerted": true
}
```

## How the models work

**Irrigation** ([`src/agricloud/irrigation.py`](src/agricloud/irrigation.py))
- Reference evapotranspiration (ET0) from the **Hargreaves** equation – only needs min/max temperature and latitude, so cheap sensors are enough.
- Crop water use `ETc = Kc × ET0`, with Kc by crop and stage (rice, wheat, tomato, maize, potato, cotton).
- Soil water balance: available water depends on soil type × root depth. If tomorrow's deficit crosses 50% of available water, irrigate enough to refill. Only 80% of rainfall is counted as effective.
- Optional `forecast_rain_mm` (rain expected in the next 24 h): its effective part is subtracted first, so irrigation is skipped when the forecast rain will keep the field out of stress, and reduced when it only covers part of the deficit.

**Fungal risk** ([`src/agricloud/fungal.py`](src/agricloud/fungal.py))
- Counts hours in the last 24 h with humidity ≥ 90% (proxy for wet leaves), weighting hours at 15–28 °C higher.
- For potato and tomato, also checks the **Smith Period** (2 days with min temp ≥ 10 °C and ≥ 11 h of humidity ≥ 90%), the standard late-blight warning.
- Output: LOW / MODERATE / HIGH with a score from 0 to 100 and a concrete action.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

The handler tests use [moto](https://github.com/getmoto/moto) to mock DynamoDB, SNS and S3, so no AWS account is needed.

## Deploy

```bash
sam build
sam deploy --guided --parameter-overrides AlertEmail=you@example.com
```

Try it locally with the sample events:

```bash
sam local invoke CreateFieldFunction -e events/create_field.json
```

## Project structure

```
src/
  agricloud/      pure Python models (no AWS code, easy to test)
  handlers/       Lambda entry points + shared helpers
tests/            unit tests for models, moto tests for handlers
events/           sample API Gateway events
template.yaml     SAM infrastructure
```

## Possible next steps
- Fetch `forecast_rain_mm` automatically from a weather API instead of having the client send it
- Per-farmer SNS filtering so each farmer only gets alerts for their own fields
- Simple dashboard on top of the S3 reports (Athena + QuickSight)
