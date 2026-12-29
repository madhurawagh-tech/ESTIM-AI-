# ESTIM AI – AI-Based Construction Decision-Support System

Final-year Diploma project (Artificial Intelligence & Machine Learning)
RSM Polytechnic · [ESTIM AI] · 

## Overview
ESTIM AI predicts material quantities and construction cost for **Building** and **Road** projects from simple inputs such as area, floors, road length, soil type and construction quality. It uses a **Random Forest Regressor** trained on a synthetic dataset.

## Features
- AI cost estimation for buildings and roads (Random Forest)
- Rate index (DSR / SSR) adjustment slider
- Feature-importance chart showing which inputs drive the model
- What-If analysis with a downloadable comparison PDF
- Project history with PDF reports
- BuildConnect: professional profiles, work posts with live camera + GPS photos, messaging
- Tenders section
- Secure login with password validation

## Machine learning
| Item | Detail |
|---|---|
| Algorithm | Random Forest Regressor (scikit-learn) |
| Compared with | Decision Tree Regressor |
| Building model R² | 0.9465 |
| Road model R² | 0.9669 |
| Encoding | One-hot encoding (`pd.get_dummies`) |
| Scaling | StandardScaler on road outputs |
| Split | 80% train / 20% test |

## Dataset
The datasets (`building_dataset.csv`, `road_dataset.csv`, 3000 rows each) are **synthetic**. Quantities follow standard rule-of-thumb norms, and rates are approximate Maharashtra market rates listed in `rate_schedule.csv`. They are not real project records. Replace the rates with the Maharashtra PWD SSR / CPWD DSR for your circle and retrain for official use.

## Project structure
```
app.py                      Streamlit application
generate_datasets.py        Creates the CSV datasets
rate_schedule.csv           Material rates used for the dataset
train_models.py             Trains and saves the models
*.pkl, model_metrics.json   Trained models and scores
requirements.txt            Python dependencies
```

## Run locally
```
pip install -r requirements.txt
streamlit run app.py
```

## Retrain the models
Run `train_models.py` locally, or use the Google Colab notebook, then replace the `.pkl` files.

## Limitations
- Predictions are only reliable within the training ranges (building 300–10,000 sq ft, road 0.5–30 km).
- Synthetic data; the output is a decision-support estimate, not a quotation.
- The free hosting resets the SQLite database on restart.

## Tech stack
Python, Streamlit, scikit-learn, pandas, NumPy, SQLite, ReportLab

## Author
[Madhura Dhatrak] 
